"""
Tests for tensor_namefix.py:
- flag_tensor_namefix_bad_filename rules (generic / version-only / fuzzy / copy-suffix / unique-id skips)
- make_tensor_namefix_filename_safe
- build_tensor_namefix_basename
- verify_tensor_namefix_hash_in_model_info
- get_tensor_namefix_sidecar_suffix
- build_tensor_namefix_unique_destination_path
- history load / append
- scan_tensor_namefix_flagged_safetensors
"""
import os
import sys
import pytest

from unittest.mock import MagicMock

# Mock tkinter so tests run in headless environments
sys.modules.setdefault('tkinter', MagicMock())
sys.modules.setdefault('tkinter.filedialog', MagicMock())
sys.modules.setdefault('tkinter.ttk', MagicMock())
sys.modules.setdefault('tkinter.scrolledtext', MagicMock())

from tensor_namefix import (
    TENSOR_NAMEFIX_SUFFIX,
    TENSOR_NAMEFIX_HISTORY_FILENAME,
    flag_tensor_namefix_bad_filename,
    strip_tensor_namefix_copy_suffix,
    make_tensor_namefix_filename_safe,
    build_tensor_namefix_basename,
    verify_tensor_namefix_hash_in_model_info,
    get_tensor_namefix_sidecar_suffix,
    build_tensor_namefix_unique_destination_path,
    find_tensor_namefix_sidecar_files,
    load_tensor_namefix_history,
    append_tensor_namefix_history,
    scan_tensor_namefix_flagged_safetensors,
    compute_tensor_namefix_sha256,
)


# ==================== flag_tensor_namefix_bad_filename ====================

class TestFlagBadName:
    @pytest.mark.parametrize("filename", [
        "V1.safetensors",
        "v2.safetensors",
        "V10.safetensors",
        "V3_1.safetensors",
        "V1 (3).safetensors",
        "V1 - Copy.safetensors",
        "model_copy2.safetensors",
        "trained_lora.safetensors",
        "Trained_LoRA_v1.safetensors",
        "lora.safetensors",
        "my_lora.safetensors",
        "model.safetensors",
        "ckpt.safetensors",
        "final (2).safetensors",
        "last_3.safetensors",
        "untitled.safetensors",
        "ep6.safetensors",
        "epoch_12.safetensors",
        "version2.safetensors",
        "1.safetensors",
        "a.safetensors",
        "output.safetensors",
        "traiend_lora.safetensors",  # fuzzy typo of trained_lora
        "lora-000006.TA_trained(5).safetensors",  # kohya + civitai tag + copy suffix
        "lora-000001.TA_trained.safetensors",
        "lora.TA_trained.safetensors",
        "V2 (2).safetensors",
        "V1_2 (5).safetensors",
        "V1 (6)_1.safetensors",      # copy suffix in middle of stem
        "v_1.safetensors",
        "1_2.safetensors",
    ])
    def test_flagged_names(self, filename):
        flagged, reason = flag_tensor_namefix_bad_filename(filename)
        assert flagged, f"expected {filename} to be flagged (reason: {reason})"

    @pytest.mark.parametrize("filename", [
        "V1_23092359688433834.safetensors",   # unique digit run
        "MyCoolPixelLora_v2.safetensors",     # descriptive + version
        "PixelArt_Style_LoRA_v1.2.safetensors",
        "abcdef0123456789ab.safetensors",     # hex-like id
        "some_model_NAMEFIX.safetensors",     # already fixed
        "Some_Descriptive_Name_For_A_Model_v1_extra_long.safetensors",
        "model.txt",                          # not a safetensors file
        "V1.png",
        "v67Macro_v1.safetensors",            # name starting with v-digits but descriptive
        "v67Y2KStyle_v1.safetensors",
        "V0idv1_k2.safetensors",
        "11xx_v2_epoch13.safetensors",
        "33_v1.safetensors",                  # pure number + version is descriptive
        "ABG (1).safetensors",                # abbreviation + copy suffix
    ])
    def test_not_flagged_names(self, filename):
        flagged, reason = flag_tensor_namefix_bad_filename(filename)
        assert not flagged, f"expected {filename} NOT to be flagged (reason: {reason})"

    def test_reason_is_nonempty_string(self):
        _, reason = flag_tensor_namefix_bad_filename("V1.safetensors")
        assert isinstance(reason, str) and reason


# ==================== strip_tensor_namefix_copy_suffix ====================

class TestStripCopySuffix:
    @pytest.mark.parametrize("stem,expected", [
        ("V1 (3)", "V1"),
        ("model (2)", "model"),
        ("V1 - Copy", "V1"),
        ("lora_copy", "lora"),
        ("name_copy2", "name"),
        ("plain_name", "plain_name"),
        ("V1 (3) (2)", "V1"),
    ])
    def test_strips_suffixes(self, stem, expected):
        assert strip_tensor_namefix_copy_suffix(stem) == expected


# ==================== make_tensor_namefix_filename_safe ====================

class TestMakeFilenameSafe:
    def test_removes_invalid_chars(self):
        assert make_tensor_namefix_filename_safe('a<b>c:d"e/f\\g|h?i*j') == 'abcdefghij'

    def test_spaces_become_underscores(self):
        assert make_tensor_namefix_filename_safe("My Cool Model") == "My_Cool_Model"

    def test_collapses_underscores(self):
        assert make_tensor_namefix_filename_safe("a__b___c") == "a_b_c"

    def test_strips_edges(self):
        assert make_tensor_namefix_filename_safe("  --name--  ") == "name"

    def test_truncates_long_names(self):
        long_name = "x" * 200
        assert len(make_tensor_namefix_filename_safe(long_name, maximum_filename_length=50)) <= 50

    def test_empty_result(self):
        assert make_tensor_namefix_filename_safe("///") == ""


# ==================== build_tensor_namefix_basename ====================

class TestBuildNamefixBasename:
    def test_combines_model_and_version(self, sample_model_info):
        base = build_tensor_namefix_basename(sample_model_info)
        assert base == "Test_Model_Name_v2.0" + TENSOR_NAMEFIX_SUFFIX

    def test_no_duplicate_version_in_name(self):
        info = {"model": {"name": "Model v2"}, "name": "v2"}
        base = build_tensor_namefix_basename(info)
        assert base == "Model_v2" + TENSOR_NAMEFIX_SUFFIX

    def test_missing_version_name(self):
        info = {"model": {"name": "Only Model"}}
        assert build_tensor_namefix_basename(info) == "Only_Model" + TENSOR_NAMEFIX_SUFFIX

    def test_empty_info_still_suffixed(self):
        base = build_tensor_namefix_basename({})
        assert base.endswith(TENSOR_NAMEFIX_SUFFIX)


# ==================== verify_tensor_namefix_hash_in_model_info ====================

class TestVerifyHashInModelInfo:
    def test_matching_hash(self, sample_model_info):
        assert verify_tensor_namefix_hash_in_model_info(sample_model_info, "abc123def456") is True

    def test_case_insensitive(self, sample_model_info):
        assert verify_tensor_namefix_hash_in_model_info(sample_model_info, "ABC123DEF456") is True

    def test_non_matching_hash(self, sample_model_info):
        assert verify_tensor_namefix_hash_in_model_info(sample_model_info, "deadbeef") is False

    def test_empty_info(self):
        assert verify_tensor_namefix_hash_in_model_info({}, "abc") is False
        assert verify_tensor_namefix_hash_in_model_info(None, "abc") is False

    def test_multiple_files(self):
        info = {"files": [
            {"hashes": {"SHA256": "aaa"}},
            {"hashes": {"SHA256": "bbb"}},
        ]}
        assert verify_tensor_namefix_hash_in_model_info(info, "bbb") is True


# ==================== sidecar / path helpers ====================

class TestSidecarHelpers:
    def test_sidecar_suffix_info(self):
        suffix = get_tensor_namefix_sidecar_suffix("/x/V1.civitai.info", "/x/V1.safetensors")
        assert suffix == ".civitai.info"

    def test_sidecar_suffix_preview(self):
        suffix = get_tensor_namefix_sidecar_suffix("/x/V1.preview.png", "/x/V1.safetensors")
        assert suffix == ".preview.png"

    def test_find_sidecars(self, tmp_dir):
        tensor = tmp_dir / "V1.safetensors"
        tensor.write_bytes(b"data")
        (tmp_dir / "V1.civitai.info").write_text("{}")
        (tmp_dir / "V1.preview.png").write_bytes(b"png")
        sidecars = find_tensor_namefix_sidecar_files(str(tensor))
        names = sorted(os.path.basename(s) for s in sidecars)
        assert names == ["V1.civitai.info", "V1.preview.png"]

    def test_find_sidecars_none(self, sample_safetensors_file):
        assert find_tensor_namefix_sidecar_files(sample_safetensors_file) == []

    def test_unique_dest_path_no_collision(self, tmp_dir):
        dest = build_tensor_namefix_unique_destination_path(str(tmp_dir), "file.safetensors")
        assert dest == str(tmp_dir / "file.safetensors")

    def test_unique_dest_path_collision(self, tmp_dir):
        (tmp_dir / "file.safetensors").write_bytes(b"x")
        dest = build_tensor_namefix_unique_destination_path(str(tmp_dir), "file.safetensors")
        assert dest == str(tmp_dir / "file_2.safetensors")


# ==================== history ====================

class TestHistory:
    def test_append_and_load(self, tmp_dir):
        root = str(tmp_dir)
        append_tensor_namefix_history(root, {"original_name": "V1.safetensors", "status": "renamed"})
        append_tensor_namefix_history(root, {"original_name": "v2.safetensors", "status": "no_match"})
        history = load_tensor_namefix_history(root)
        assert len(history) == 2
        assert history[0]["original_name"] == "V1.safetensors"
        assert history[1]["status"] == "no_match"
        assert "timestamp" in history[0]

    def test_load_missing_file(self, tmp_dir):
        assert load_tensor_namefix_history(str(tmp_dir)) == []

    def test_history_file_written(self, tmp_dir):
        append_tensor_namefix_history(str(tmp_dir), {"original_name": "x"})
        assert (tmp_dir / TENSOR_NAMEFIX_HISTORY_FILENAME).exists()


# ==================== scan_tensor_namefix_flagged_safetensors ====================

class TestScanFlagged:
    def test_flags_only_bad_safetensors(self, staged_project):
        flagged = scan_tensor_namefix_flagged_safetensors(staged_project)
        names = [os.path.basename(p) for p, _ in flagged]
        assert names == ["V1.safetensors"]
        assert flagged[0][1]

    def test_ignores_staging_folder(self, tmp_dir):
        staging = tmp_dir / "_NAMEFIX_staging"
        staging.mkdir()
        (staging / "V1.safetensors").write_bytes(b"x")
        (tmp_dir / "good_name_model_v3.safetensors").write_bytes(b"x")
        flagged = scan_tensor_namefix_flagged_safetensors(str(tmp_dir))
        assert flagged == []


# ==================== compute_tensor_namefix_sha256 ====================

class TestHash:
    def test_sha256_known_content(self, tmp_dir):
        import hashlib
        p = tmp_dir / "x.safetensors"
        p.write_bytes(b"hello world")
        assert compute_tensor_namefix_sha256(str(p)) == hashlib.sha256(b"hello world").hexdigest()
