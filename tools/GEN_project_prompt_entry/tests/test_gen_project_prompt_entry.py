"""
Tests for gen_project_prompt_entry.py:
- create_md_files_for_psd logic (extracted)
- Prompt file list constants
- Entry name validation regex
- PROMPT_TYPES and PROMPT_WIDGET_CONFIG config dicts
- Module metadata (VERSION, STATUS)
- Simplify prompt regex
"""
import os
import sys
import re
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from tools.gen_project_prompt_entry import ItemDataEntryUI


# ---- Extracted pure logic for testing ----

MD_FILES = [
    "prompt_sd15.md",
    "prompt_sd15_negative.md",
    "prompt_sdxl.md",
    "prompt_sdxl_negative.md",
    "prompt_flux.md",
    "prompt_video.md",
    "prompt_video_wan22.md",
    "prompt_florence.md",
]

ENTRY_NAME_PATTERN = re.compile(r'^[\w\- ]+$')


def create_md_files_for_psd(psd_file, directory):
    """Extracted from ItemDataEntryUI.create_md_files_for_psd."""
    base_name = os.path.splitext(psd_file)[0]
    subfolder_path = os.path.join(directory, base_name)
    if not os.path.exists(subfolder_path):
        os.makedirs(subfolder_path)
    prompt_folder = os.path.join(subfolder_path, "prompt")
    if not os.path.exists(prompt_folder):
        os.makedirs(prompt_folder)
    for md_file in MD_FILES:
        md_path = os.path.join(prompt_folder, md_file)
        if not os.path.exists(md_path):
            with open(md_path, 'w', encoding='utf-8') as f:
                pass


# ==================== MD file constants ====================

class TestMdFileConstants:
    def test_md_file_count(self):
        assert len(MD_FILES) == 8

    def test_sdxl_positive_present(self):
        assert "prompt_sdxl.md" in MD_FILES

    def test_sdxl_negative_present(self):
        assert "prompt_sdxl_negative.md" in MD_FILES

    def test_sd15_positive_present(self):
        assert "prompt_sd15.md" in MD_FILES

    def test_flux_present(self):
        assert "prompt_flux.md" in MD_FILES

    def test_video_present(self):
        assert "prompt_video.md" in MD_FILES

    def test_video_wan22_present(self):
        assert "prompt_video_wan22.md" in MD_FILES

    def test_florence_present(self):
        assert "prompt_florence.md" in MD_FILES


# ==================== Entry name validation ====================

class TestEntryNameValidation:
    def test_valid_alphanumeric(self):
        assert ENTRY_NAME_PATTERN.match("MyEntry123")

    def test_valid_with_dash(self):
        assert ENTRY_NAME_PATTERN.match("my-entry")

    def test_valid_with_underscore(self):
        assert ENTRY_NAME_PATTERN.match("my_entry")

    def test_valid_with_space(self):
        assert ENTRY_NAME_PATTERN.match("my entry")

    def test_invalid_special_chars(self):
        assert not ENTRY_NAME_PATTERN.match("my@entry!")

    def test_empty_string_invalid(self):
        assert not ENTRY_NAME_PATTERN.match("")


# ==================== create_md_files_for_psd ====================

class TestCreateMdFilesForPsd:
    def test_creates_subfolder(self, tmp_path):
        create_md_files_for_psd("test_item.psd", str(tmp_path))
        assert (tmp_path / "test_item").is_dir()

    def test_creates_prompt_folder(self, tmp_path):
        create_md_files_for_psd("test_item.psd", str(tmp_path))
        assert (tmp_path / "test_item" / "prompt").is_dir()

    def test_creates_all_md_files(self, tmp_path):
        create_md_files_for_psd("test_item.psd", str(tmp_path))
        prompt_dir = tmp_path / "test_item" / "prompt"
        for md_file in MD_FILES:
            assert (prompt_dir / md_file).exists()

    def test_md_files_are_empty(self, tmp_path):
        create_md_files_for_psd("test_item.psd", str(tmp_path))
        prompt_dir = tmp_path / "test_item" / "prompt"
        for md_file in MD_FILES:
            assert (prompt_dir / md_file).stat().st_size == 0

    def test_does_not_overwrite_existing(self, tmp_path):
        create_md_files_for_psd("test_item.psd", str(tmp_path))
        # Write content to one file
        target = tmp_path / "test_item" / "prompt" / "prompt_sdxl.md"
        target.write_text("existing content")
        # Run again
        create_md_files_for_psd("test_item.psd", str(tmp_path))
        assert target.read_text() == "existing content"

    def test_png_extension(self, tmp_path):
        create_md_files_for_psd("item.png", str(tmp_path))
        assert (tmp_path / "item" / "prompt").is_dir()


# ==================== PROMPT_TYPES config ====================

class TestPromptTypes:
    def test_prompt_types_count(self):
        assert len(ItemDataEntryUI.PROMPT_TYPES) == 8

    def test_all_keys_present(self):
        expected_keys = {"sdxl_pos", "sdxl_neg", "sd15_pos", "sd15_neg", "flux", "video", "video_wan22", "florence"}
        assert set(ItemDataEntryUI.PROMPT_TYPES.keys()) == expected_keys

    def test_each_value_is_3_tuple(self):
        for key, val in ItemDataEntryUI.PROMPT_TYPES.items():
            assert isinstance(val, tuple) and len(val) == 3, f"{key} should map to a 3-tuple"

    def test_filenames_end_with_md(self):
        for key, (filename, _, _) in ItemDataEntryUI.PROMPT_TYPES.items():
            assert filename.endswith(".md"), f"{key} filename '{filename}' should end with .md"

    def test_content_keys_end_with_content(self):
        for key, (_, content_key, _) in ItemDataEntryUI.PROMPT_TYPES.items():
            assert content_key.endswith("_content"), f"{key} content_key '{content_key}' should end with _content"

    def test_path_keys_end_with_path(self):
        for key, (_, _, path_key) in ItemDataEntryUI.PROMPT_TYPES.items():
            assert path_key.endswith("_path"), f"{key} path_key '{path_key}' should end with _path"

    def test_filenames_match_md_files_list(self):
        prompt_type_filenames = sorted(fn for fn, _, _ in ItemDataEntryUI.PROMPT_TYPES.values())
        assert prompt_type_filenames == sorted(MD_FILES)


# ==================== PROMPT_WIDGET_CONFIG ====================

class TestPromptWidgetConfig:
    def test_widget_config_count(self):
        assert len(ItemDataEntryUI.PROMPT_WIDGET_CONFIG) == 8

    def test_each_entry_is_3_tuple(self):
        for entry in ItemDataEntryUI.PROMPT_WIDGET_CONFIG:
            assert isinstance(entry, tuple) and len(entry) == 3

    def test_all_md_keys_in_prompt_types(self):
        for md_key, _, _ in ItemDataEntryUI.PROMPT_WIDGET_CONFIG:
            assert md_key in ItemDataEntryUI.PROMPT_TYPES, f"Widget config key '{md_key}' not in PROMPT_TYPES"

    def test_bg_colors_are_hex(self):
        for _, _, bg in ItemDataEntryUI.PROMPT_WIDGET_CONFIG:
            assert bg.startswith("#") and len(bg) == 7, f"bg_color '{bg}' should be a 7-char hex color"

    def test_labels_non_empty(self):
        for _, label, _ in ItemDataEntryUI.PROMPT_WIDGET_CONFIG:
            assert label and isinstance(label, str)

    def test_widget_config_keys_match_prompt_types_keys(self):
        widget_keys = [k for k, _, _ in ItemDataEntryUI.PROMPT_WIDGET_CONFIG]
        assert set(widget_keys) == set(ItemDataEntryUI.PROMPT_TYPES.keys())


# ==================== Module metadata ====================

class TestModuleMetadata:
    def test_version_present(self):
        import tools.gen_project_prompt_entry as mod
        assert "VERSION::" in mod.__doc__

    def test_status_present(self):
        import tools.gen_project_prompt_entry as mod
        assert "STATUS::active" in mod.__doc__


# ==================== Simplify prompt regex ====================

SIMPLIFY_PATTERN = re.compile(r"\([^\s:()]+:[0-9.]+\)")

class TestSimplifyPromptRegex:
    def test_removes_strength_pattern(self):
        result = SIMPLIFY_PATTERN.sub("", "(berry:1.3) hello")
        assert result == " hello"

    def test_removes_decimal_strength(self):
        result = SIMPLIFY_PATTERN.sub("", "(word:0.9)")
        assert result == ""

    def test_preserves_normal_parens(self):
        text = "(normal text) stays"
        result = SIMPLIFY_PATTERN.sub("", text)
        assert result == text

    def test_multiple_patterns(self):
        result = SIMPLIFY_PATTERN.sub("", "(a:1.0) and (b:0.5) end")
        assert result == " and  end"
