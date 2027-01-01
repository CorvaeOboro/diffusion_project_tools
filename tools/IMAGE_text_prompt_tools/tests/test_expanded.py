"""
Expanded tests for image_text_prompt_tools.py - extraction against synthetic
civitai-style jpeg fixtures (fully made-up content, generated locally by
civitai_fixture_builder) and UI-independent MainWindow behavior via a real
offscreen QApplication.
"""
import os
import sys

import pytest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOL_DIR = os.path.dirname(TESTS_DIR)
for importable_dir in (TOOL_DIR, TESTS_DIR):
    if importable_dir not in sys.path:
        sys.path.insert(0, importable_dir)

import image_text_prompt_tools as prompt_tools_module  # noqa: E402
import civitai_fixture_builder as fixture_builder  # noqa: E402

FIXTURES_DIR = os.path.join(TESTS_DIR, "fixtures")
NEWER_FIXTURE_PATH, OLDER_FIXTURE_PATH = fixture_builder.ensure_synthetic_fixtures(FIXTURES_DIR)

# distinctive made-up phrases embedded in the synthetic prompt by the builder
SYNTHETIC_PROMPT_FRAGMENTS = fixture_builder.DEMO_NEWER_FRAGMENTS


# ==================== synthetic civitai fixture extraction ====================

def test_fixture_files_exist():
    assert os.path.isfile(NEWER_FIXTURE_PATH), "synthetic newer fixture missing"
    assert os.path.isfile(OLDER_FIXTURE_PATH), "synthetic older fixture missing"


def test_extract_newer_fixture_full_prompt():
    extracted = prompt_tools_module.extract_image_generation_data(NEWER_FIXTURE_PATH)
    assert extracted["source"] == "jpeg-exif-civitai"
    assert len(extracted["prompt"]) > 2900, "prompt must not be truncated"
    for fragment in SYNTHETIC_PROMPT_FRAGMENTS:
        assert fragment in extracted["prompt"], f"missing prompt fragment {fragment!r}"


def test_extract_newer_fixture_civitai_json():
    extracted = prompt_tools_module.extract_image_generation_data(NEWER_FIXTURE_PATH)
    civitai_metadata = extracted["civitai_metadata"]
    assert civitai_metadata is not None
    assert civitai_metadata["seed"] == fixture_builder.DEMO_NEWER_SEED
    assert civitai_metadata["steps"] == fixture_builder.DEMO_NEWER_STEPS
    assert fixture_builder.DEMO_NEWER_FRAGMENTS[0] in civitai_metadata["prompt"]


def test_extract_older_fixture():
    extracted = prompt_tools_module.extract_image_generation_data(OLDER_FIXTURE_PATH)
    assert extracted["source"] == "jpeg-exif-civitai"
    assert extracted["prompt"].startswith(fixture_builder.DEMO_OLDER_SPACED_TITLE)
    assert extracted["civitai_metadata"]["seed"] == fixture_builder.DEMO_OLDER_SEED


def test_extract_fixture_named_resources():
    """the 'Civitai resources' array carries real model names/versions/weights -
    the metadata json's own resources only have anonymous modelVersionIds."""
    extracted = prompt_tools_module.extract_image_generation_data(NEWER_FIXTURE_PATH)
    resources_list = extracted["civitai_resources"]
    assert len(resources_list) == 4
    resource_types = [resource_entry["type"] for resource_entry in resources_list]
    assert "checkpoint" in resource_types
    lora_entries = [r for r in resources_list if r["type"] == "lora"]
    assert len(lora_entries) == 3
    assert all("modelName" in r and r["modelName"] for r in resources_list)
    assert any(r.get("weight") == 1.5 for r in lora_entries)


def test_extract_fixture_params_tail():
    extracted = prompt_tools_module.extract_image_generation_data(NEWER_FIXTURE_PATH)
    assert extracted["params_tail"].startswith("Steps: 15")
    assert "Sampler: euler" in extracted["params_tail"]


def test_extract_fixture_raw_text_is_plaintext():
    """the utf-16be decode must produce clean text - no null bytes or garbage prefix"""
    extracted = prompt_tools_module.extract_image_generation_data(NEWER_FIXTURE_PATH)
    assert "\x00" not in extracted["raw_text"]
    assert extracted["raw_text"].lstrip().startswith("DEMO IMAGE")


# ==================== convert pipeline round-trip ====================

def test_convert_roundtrip_png_carrying_parameters(tmp_path):
    """simulate what CONVERT does: build a1111 text from extracted civitai data,
    write it into a png, extract it back - the data must survive the bridge."""
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo

    extracted = prompt_tools_module.extract_image_generation_data(NEWER_FIXTURE_PATH)
    composed_parameters = prompt_tools_module.build_a1111_parameters_text(
        extracted["prompt"], extracted["negative_prompt"], extracted["params_tail"]
    )
    converted_png_path = tmp_path / "converted.png"
    bridge_image = Image.new("RGB", (16, 16), (10, 20, 30))
    png_metadata = PngInfo()
    png_metadata.add_text("parameters", composed_parameters)
    bridge_image.save(str(converted_png_path), "PNG", pnginfo=png_metadata)

    reextracted = prompt_tools_module.extract_image_generation_data(str(converted_png_path))
    assert reextracted["source"] == "png-parameters"
    for fragment in SYNTHETIC_PROMPT_FRAGMENTS:
        assert fragment in reextracted["prompt"]
    assert "Steps: 15" in reextracted["raw_text"]


# ==================== UI-independent MainWindow logic ====================

@pytest.fixture(scope="module")
def qt_application():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtWidgets import QApplication

    application = QApplication.instance() or QApplication([])
    yield application


@pytest.fixture
def main_window(qt_application):
    window = prompt_tools_module.MainWindow()
    yield window
    window.close()
    window.deleteLater()


def test_window_loads_civitai_jpg_and_fills_fields(main_window):
    main_window.load_image_file(NEWER_FIXTURE_PATH)
    assert main_window.extracted_generation_data["source"] == "jpeg-exif-civitai"
    prompt_in_edit_area = main_window.prompt_edit_textbox.toPlainText()
    assert fixture_builder.DEMO_NEWER_FRAGMENTS[0] in prompt_in_edit_area
    assert "civitai" in main_window.metadata_source_label.text()


def test_window_copy_to_area_no_leading_comma(main_window):
    """original bug: COPY TO AREA always joined with ' , ' producing a leading
    comma when the work area was empty."""
    main_window.prompt_edit_textbox.setPlainText("")
    main_window.extracted_generation_data = prompt_tools_module.extract_image_generation_data(
        NEWER_FIXTURE_PATH
    )
    main_window.copy_extracted_into_work_area()
    combined_text = main_window.prompt_edit_textbox.toPlainText()
    assert not combined_text.startswith(",")
    assert not combined_text.startswith(" ,")


def test_window_copy_to_area_appends(main_window):
    main_window.prompt_edit_textbox.setPlainText("existing segment")
    main_window.extracted_generation_data = prompt_tools_module.extract_image_generation_data(
        NEWER_FIXTURE_PATH
    )
    main_window.copy_extracted_into_work_area()
    combined_text = main_window.prompt_edit_textbox.toPlainText()
    assert combined_text.startswith("existing segment")
    assert fixture_builder.DEMO_NEWER_FRAGMENTS[0] in combined_text


def test_window_simplify_button_flow(main_window):
    main_window.prompt_edit_textbox.setPlainText("(cat:1.3), (dog), cat")
    main_window.run_simplify_operation()
    assert main_window.prompt_output_textbox.toPlainText() == "cat, dog, cat"


def test_window_balance_button_flow(main_window):
    main_window.prompt_edit_textbox.setPlainText("(cat:1.3), dog, cat")
    main_window.run_balance_operation()
    output_text = main_window.prompt_output_textbox.toPlainText()
    assert output_text.count("cat") == 1


def test_window_second_load_refreshes_work_area(main_window):
    """dragging a new image must REPLACE the work areas - users expect drag-drop
    to show the new image, not silently keep the old image's prompts (the exact
    bug reported: 'kept the older in the lower area, like its compounding').
    COPY TO AREA is the explicit combine mechanism."""
    main_window.load_image_file(OLDER_FIXTURE_PATH)
    assert fixture_builder.DEMO_OLDER_SPACED_TITLE in main_window.prompt_edit_textbox.toPlainText()
    main_window.load_image_file(NEWER_FIXTURE_PATH)
    refreshed_text = main_window.prompt_edit_textbox.toPlainText()
    assert fixture_builder.DEMO_NEWER_FRAGMENTS[0] in refreshed_text
    assert fixture_builder.DEMO_OLDER_SPACED_TITLE not in refreshed_text


def test_window_load_image_without_metadata_clears_fields(main_window, tmp_path):
    """dragging a metadata-less image after a civitai one must clear the areas,
    not leave the previous image's prompts looking like they belong to it"""
    from PIL import Image

    main_window.load_image_file(NEWER_FIXTURE_PATH)
    assert main_window.prompt_edit_textbox.toPlainText().strip()

    plain_png_path = tmp_path / "plain.png"
    Image.new("RGB", (16, 16)).save(str(plain_png_path), "PNG")
    main_window.load_image_file(str(plain_png_path))
    assert main_window.prompt_edit_textbox.toPlainText() == ""
    assert main_window.negative_edit_textbox.toPlainText() == ""


def test_window_save_metadata_writes_edited_copy(main_window, tmp_path):
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo

    source_png_path = tmp_path / "source.png"
    source_image = Image.new("RGB", (16, 16))
    png_metadata = PngInfo()
    png_metadata.add_text(
        "parameters", "original prompt\nNegative prompt: original neg\nSteps: 20"
    )
    source_image.save(str(source_png_path), "PNG", pnginfo=png_metadata)

    main_window.load_image_file(str(source_png_path))
    main_window.prompt_edit_textbox.setPlainText("EDITED PROMPT")
    main_window.save_edited_metadata_to_png_copy()

    edited_copy_path = str(tmp_path / "source_edited.png")
    assert os.path.isfile(edited_copy_path)
    reextracted = prompt_tools_module.extract_image_generation_data(edited_copy_path)
    assert reextracted["prompt"] == "EDITED PROMPT"
    assert "original neg" in reextracted["negative_prompt"]
    # original file untouched
    original_check = prompt_tools_module.extract_image_generation_data(str(source_png_path))
    assert original_check["prompt"] == "original prompt"
