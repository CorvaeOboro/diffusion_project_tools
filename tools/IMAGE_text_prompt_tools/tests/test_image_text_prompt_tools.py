"""
Tests for image_text_prompt_tools.py - pure logic, tested against the REAL module
functions (no copies, no mocks):
  decode_exif_usercomment_bytes / parse_a1111_parameters_text /
  reconstruct_a1111_parameters_text / simplify_prompt_text / balance_prompt_text /
  build_a1111_parameters_text / extract_image_generation_data (synthetic files)
"""
import os
import sys

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if TOOL_DIR not in sys.path:
    sys.path.insert(0, TOOL_DIR)

import image_text_prompt_tools as prompt_tools_module  # noqa: E402


# ==================== decode_exif_usercomment_bytes ====================

def _make_usercomment(text, endianness="be", with_prefix=True):
    if endianness == "be":
        payload = text.encode("utf-16-be")
    elif endianness == "le":
        payload = text.encode("utf-16-le")
    else:
        payload = text.encode("ascii")
    if with_prefix:
        return b"UNICODE\x00" + payload
    return payload


def test_decode_usercomment_big_endian_with_prefix():
    raw_bytes = _make_usercomment("hello prompt", "be")
    assert prompt_tools_module.decode_exif_usercomment_bytes(raw_bytes) == "hello prompt"


def test_decode_usercomment_little_endian_with_prefix():
    raw_bytes = _make_usercomment("hello prompt", "le")
    assert prompt_tools_module.decode_exif_usercomment_bytes(raw_bytes) == "hello prompt"


def test_decode_usercomment_ascii():
    raw_bytes = b"ASCII\x00\x00\x00plain text comment"
    assert prompt_tools_module.decode_exif_usercomment_bytes(raw_bytes) == "plain text comment"


def test_decode_usercomment_empty_and_none():
    assert prompt_tools_module.decode_exif_usercomment_bytes(b"") == ""
    assert prompt_tools_module.decode_exif_usercomment_bytes(None) == ""


def test_decode_usercomment_strips_trailing_nulls():
    raw_bytes = _make_usercomment("padded", "be") + b"\x00\x00\x00\x00"
    assert prompt_tools_module.decode_exif_usercomment_bytes(raw_bytes) == "padded"


# ==================== parse_a1111_parameters_text ====================

FULL_PARAMETERS_SAMPLE = (
    "masterpiece, a cat sitting on a mat, detailed fur\n"
    "Negative prompt: blurry, low quality, worst quality\n"
    "Steps: 20, Sampler: Euler a, CFG scale: 7, Seed: 12345, Size: 512x512, "
    "Lora hashes: \"loraA: abcdef\", TI hashes: \"tiX: 123abc\", Version: v1.6"
)


def test_parse_a1111_full_parameters():
    parsed_parts = prompt_tools_module.parse_a1111_parameters_text(FULL_PARAMETERS_SAMPLE)
    assert parsed_parts["prompt"] == "masterpiece, a cat sitting on a mat, detailed fur"
    assert parsed_parts["negative_prompt"] == "blurry, low quality, worst quality"
    assert "loraA" in parsed_parts["lora_hashes"]
    assert "tiX" in parsed_parts["ti_hashes"]
    assert parsed_parts["params_tail"].startswith("Steps: 20")


def test_parse_a1111_prompt_only():
    parsed_parts = prompt_tools_module.parse_a1111_parameters_text("just a prompt")
    assert parsed_parts["prompt"] == "just a prompt"
    assert parsed_parts["negative_prompt"] == ""


def test_parse_a1111_null_characters_removed():
    parsed_parts = prompt_tools_module.parse_a1111_parameters_text("a\x00cat\x00")
    assert "\x00" not in parsed_parts["prompt"]


def test_parse_a1111_multiline_prompt():
    multiline_parameters = "line one\nline two\nNegative prompt: bad\nSteps: 20"
    parsed_parts = prompt_tools_module.parse_a1111_parameters_text(multiline_parameters)
    assert "line one" in parsed_parts["prompt"]
    assert "line two" in parsed_parts["prompt"]
    assert parsed_parts["negative_prompt"] == "bad"


def test_parse_a1111_empty_string():
    parsed_parts = prompt_tools_module.parse_a1111_parameters_text("")
    assert parsed_parts["prompt"] == ""
    assert parsed_parts["negative_prompt"] == ""


def test_parse_a1111_positive_is_everything_before_negative_marker():
    """the positive prompt is the first block of the raw text and ends where
    'Negative prompt' starts - the exact semantics the user described"""
    sample = "PART ONE\nPART TWO\nNegative prompt: bad\nSteps: 20"
    parsed_parts = prompt_tools_module.parse_a1111_parameters_text(sample)
    assert parsed_parts["prompt"] == "PART ONE\nPART TWO"
    assert "Steps" not in parsed_parts["prompt"]
    assert "bad" not in parsed_parts["prompt"]


def test_parse_a1111_multiline_negative_with_capitalized_colon_lines():
    """regression: the old regex ended the negative at ANY capitalized 'Label:'
    line, truncating real multi-line negatives like this one"""
    sample = "cat\nNegative prompt: bad quality\nNote: extra bad\nmore bad\nSteps: 20"
    parsed_parts = prompt_tools_module.parse_a1111_parameters_text(sample)
    assert parsed_parts["negative_prompt"] == "bad quality\nNote: extra bad\nmore bad"
    assert parsed_parts["prompt"] == "cat"


def test_parse_a1111_positive_never_contains_negative_or_params():
    """the positive extraction must stop at the negative marker even when the
    positive itself is long and structured with its own 'Label:' lines"""
    structured_positive = "TITLE LINE\nSubject: a cat\nComposition: close-up\nAesthetic: moody"
    sample = f"{structured_positive}\nNegative prompt: bad\nSteps: 20, Sampler: euler"
    parsed_parts = prompt_tools_module.parse_a1111_parameters_text(sample)
    assert parsed_parts["prompt"] == structured_positive


def test_parse_a1111_no_negative_marker_positive_ends_at_steps():
    sample = "just a positive\nsecond line\nSteps: 20, Sampler: euler"
    parsed_parts = prompt_tools_module.parse_a1111_parameters_text(sample)
    assert parsed_parts["prompt"] == "just a positive\nsecond line"
    assert parsed_parts["negative_prompt"] == ""


def test_reconstruct_multiline_negative_roundtrip():
    """regression: replacing a multi-line negative must not duplicate or
    truncate the capitalized-label lines inside it"""
    sample = "cat\nNegative prompt: bad quality\nNote: extra bad\nmore bad\nSteps: 20, Seed: 1"
    reconstructed = prompt_tools_module.reconstruct_a1111_parameters_text(
        sample, "cat", "completely new negative", "", ""
    )
    reparsed = prompt_tools_module.parse_a1111_parameters_text(reconstructed)
    assert reparsed["negative_prompt"] == "completely new negative"
    assert "Note: extra bad" not in reconstructed, "old negative lines must be gone"
    assert "Steps: 20" in reconstructed


def test_reconstruct_preserves_standard_format():
    """a replaced negative keeps the standard 'Negative prompt: value' spacing
    and the newline before Steps: exactly once"""
    sample = "cat\nNegative prompt: bad\nSteps: 20"
    reconstructed = prompt_tools_module.reconstruct_a1111_parameters_text(
        sample, "cat", "newbad", "", ""
    )
    assert "Negative prompt: newbad\nSteps: 20" in reconstructed


# ==================== reconstruct_a1111_parameters_text ====================

def test_reconstruct_replaces_all_fields():
    reconstructed = prompt_tools_module.reconstruct_a1111_parameters_text(
        FULL_PARAMETERS_SAMPLE, "NEW PROMPT", "NEW NEG", "loraZ: 999", "tiY: 888"
    )
    reparsed = prompt_tools_module.parse_a1111_parameters_text(reconstructed)
    assert reparsed["prompt"] == "NEW PROMPT"
    assert reparsed["negative_prompt"] == "NEW NEG"
    assert reparsed["lora_hashes"] == "loraZ: 999"
    assert reparsed["ti_hashes"] == "tiY: 888"
    # untouched metadata survives
    assert "Steps: 20" in reconstructed
    assert "Euler a" in reconstructed


def test_reconstruct_appends_missing_fields():
    reconstructed = prompt_tools_module.reconstruct_a1111_parameters_text(
        "only a prompt", "P", "N", "L", "T"
    )
    assert "Negative prompt: N" in reconstructed
    assert "Lora hashes: L" in reconstructed
    assert "TI hashes: T" in reconstructed


def test_reconstruct_roundtrip_preserves_params():
    reconstructed = prompt_tools_module.reconstruct_a1111_parameters_text(
        FULL_PARAMETERS_SAMPLE, "x", "y", "z", "w"
    )
    assert "Seed: 12345" in reconstructed
    assert "Version: v1.6" in reconstructed


def test_reconstruct_backslash_in_value_not_corrupted():
    """Regression test: the original implementation interpolated '\\1' + value
    as a regex replacement string, so values containing backslashes or starting
    with digits were corrupted or raised errors."""
    reconstructed = prompt_tools_module.reconstruct_a1111_parameters_text(
        FULL_PARAMETERS_SAMPLE, "prompt", "C:\\Users\\path\\lora", "lora", "ti"
    )
    assert "C:\\Users\\path\\lora" in reconstructed


def test_reconstruct_value_starting_with_digit_not_corrupted():
    """Regression: '\\1' followed by a digit forms an invalid/ambiguous group
    reference in the original implementation."""
    reconstructed = prompt_tools_module.reconstruct_a1111_parameters_text(
        FULL_PARAMETERS_SAMPLE, "prompt", "123startsdigit", "lora", "ti"
    )
    assert "123startsdigit" in reconstructed


# ==================== simplify_prompt_text ====================

def test_simplify_removes_weight_syntax():
    assert prompt_tools_module.simplify_prompt_text("(cat:1.3), dog") == "cat, dog"


def test_simplify_removes_plain_parentheses():
    assert prompt_tools_module.simplify_prompt_text("(cat), (dog)") == "cat, dog"


def test_simplify_removes_square_brackets():
    assert prompt_tools_module.simplify_prompt_text("[bird], cat") == "bird, cat"


def test_simplify_nested_groups():
    result = prompt_tools_module.simplify_prompt_text("((cat:1.2):1.3)")
    assert result == "cat"


def test_simplify_collapses_empty_segments():
    result = prompt_tools_module.simplify_prompt_text("cat,, , dog")
    assert result == "cat, dog"


def test_simplify_keeps_lora_tags():
    result = prompt_tools_module.simplify_prompt_text("cat, <lora:style:0.8>")
    assert "<lora:style:0.8>" in result


# ==================== balance_prompt_text ====================

def test_balance_removes_duplicate_segments():
    result = prompt_tools_module.balance_prompt_text("cat, dog, cat")
    assert result.count("cat") == 1
    assert "dog" in result


def test_balance_dedupe_is_emphasis_insensitive():
    result = prompt_tools_module.balance_prompt_text("(cat:1.2), cat")
    assert result.count("cat") == 1


def test_balance_removes_duplicate_lora_tags():
    result = prompt_tools_module.balance_prompt_text(
        "cat, <lora:style:0.8>, dog, <lora:style:0.8>"
    )
    assert result.count("<lora:style:0.8>") == 1


def test_balance_clamps_excessive_weights():
    result = prompt_tools_module.balance_prompt_text("(cat:2.5)")
    assert ":2.5" not in result
    assert f":{prompt_tools_module.BALANCE_MAX_EMPHASIS_WEIGHT:g}" in result


def test_balance_keeps_reasonable_weights():
    result = prompt_tools_module.balance_prompt_text("(cat:1.2)")
    assert "(cat:1.2)" in result


def test_balance_order_preserved_first_occurrence():
    result = prompt_tools_module.balance_prompt_text("zebra, apple, zebra")
    assert result.index("zebra") < result.index("apple")


# ==================== build_a1111_parameters_text ====================

def test_build_parameters_text_full():
    composed = prompt_tools_module.build_a1111_parameters_text(
        "cat prompt", "bad things", "Steps: 20, Sampler: euler"
    )
    assert composed.startswith("cat prompt")
    assert "Negative prompt: bad things" in composed
    assert "Steps: 20" in composed


def test_build_parameters_text_no_negative():
    composed = prompt_tools_module.build_a1111_parameters_text("cat prompt", "", "Steps: 1")
    assert "Negative prompt:" not in composed


# ==================== extract_image_generation_data (synthetic files) ====================

@pytest.fixture
def png_with_parameters(tmp_path):
    png_file_path = tmp_path / "synthetic_a1111.png"
    source_image = Image.new("RGB", (32, 32), (100, 50, 200))
    png_metadata = PngInfo()
    png_metadata.add_text("parameters", FULL_PARAMETERS_SAMPLE)
    source_image.save(str(png_file_path), "PNG", pnginfo=png_metadata)
    return str(png_file_path)


def test_extract_from_png_parameters(png_with_parameters):
    extracted = prompt_tools_module.extract_image_generation_data(png_with_parameters)
    assert extracted["source"] == "png-parameters"
    assert "masterpiece" in extracted["prompt"]
    assert "blurry" in extracted["negative_prompt"]
    assert "loraA" in extracted["lora_hashes"]


def test_extract_from_plain_png_returns_none(tmp_path):
    plain_png_path = tmp_path / "plain.png"
    Image.new("RGB", (32, 32)).save(str(plain_png_path), "PNG")
    extracted = prompt_tools_module.extract_image_generation_data(str(plain_png_path))
    assert extracted["source"] == "none"
    assert extracted["prompt"] == ""


def test_extract_from_plain_jpg_returns_none(tmp_path):
    plain_jpg_path = tmp_path / "plain.jpg"
    Image.new("RGB", (32, 32)).save(str(plain_jpg_path), "JPEG")
    extracted = prompt_tools_module.extract_image_generation_data(str(plain_jpg_path))
    assert extracted["source"] == "none"


def test_extract_missing_file_returns_none(tmp_path):
    extracted = prompt_tools_module.extract_image_generation_data(
        str(tmp_path / "does_not_exist.jpg")
    )
    assert extracted["source"] == "none"
