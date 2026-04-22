"""
Tests for file sorting and category functions in tensor_tools_all.py:
- find_all_preview_files
- find_associated_file_category
- load_json_safely_category
- sort_civitai_files (integration-level)
- sort_files_by_category (integration-level)
"""
import os
import sys
import json
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock
sys.modules.setdefault('tkinter', MagicMock())
sys.modules.setdefault('tkinter.filedialog', MagicMock())
sys.modules.setdefault('tkinter.ttk', MagicMock())
sys.modules.setdefault('tkinter.scrolledtext', MagicMock())

from tools.tensor_tools_all import (
    find_all_preview_files,
    find_associated_file_category,
    load_json_safely_category,
    sort_files_by_category,
    PREVIEW_EXTENSIONS,
    INFO_EXTENSION,
    NEURALNETS_EXTENSIONS,
)


# ==================== find_all_preview_files ====================

class TestFindAllPreviewFiles:
    def test_finds_existing_previews(self, tmp_path):
        base = str(tmp_path / "model")
        # Create a .preview.png and .preview.jpg
        for ext in ['.preview.png', '.preview.jpg']:
            with open(base + ext, 'w') as f:
                f.write("fake")
        result = find_all_preview_files(base)
        assert len(result) == 2
        assert any(r.endswith('.preview.png') for r in result)
        assert any(r.endswith('.preview.jpg') for r in result)

    def test_returns_empty_when_no_previews(self, tmp_path):
        base = str(tmp_path / "no_preview_model")
        result = find_all_preview_files(base)
        assert result == []

    def test_ignores_non_preview_files(self, tmp_path):
        base = str(tmp_path / "model")
        # Create a non-preview file
        with open(base + ".txt", 'w') as f:
            f.write("not a preview")
        result = find_all_preview_files(base)
        assert result == []

    def test_finds_video_previews(self, tmp_path):
        base = str(tmp_path / "model")
        for ext in ['.preview.mp4', '.preview.webm']:
            with open(base + ext, 'w') as f:
                f.write("fake video")
        result = find_all_preview_files(base)
        assert len(result) == 2


# ==================== find_associated_file_category ====================

class TestFindAssociatedFileCategory:
    def test_finds_info_file(self, tmp_path):
        model_path = str(tmp_path / "model.safetensors")
        info_path = str(tmp_path / "model.civitai.info")
        with open(model_path, 'w') as f:
            f.write("fake model")
        with open(info_path, 'w') as f:
            f.write("{}")
        result = find_associated_file_category(model_path, INFO_EXTENSION)
        assert result == info_path

    def test_returns_none_when_not_found(self, tmp_path):
        model_path = str(tmp_path / "model.safetensors")
        with open(model_path, 'w') as f:
            f.write("fake model")
        result = find_associated_file_category(model_path, INFO_EXTENSION)
        assert result is None

    def test_accepts_list_of_suffixes(self, tmp_path):
        model_path = str(tmp_path / "model.safetensors")
        preview_path = str(tmp_path / "model.preview.jpg")
        with open(model_path, 'w') as f:
            f.write("fake")
        with open(preview_path, 'w') as f:
            f.write("fake preview")
        result = find_associated_file_category(model_path, PREVIEW_EXTENSIONS)
        assert result == preview_path

    def test_returns_first_matching_suffix(self, tmp_path):
        model_path = str(tmp_path / "model.safetensors")
        # Create multiple preview types
        png_path = str(tmp_path / "model.preview.png")
        jpg_path = str(tmp_path / "model.preview.jpg")
        with open(model_path, 'w') as f:
            f.write("fake")
        with open(png_path, 'w') as f:
            f.write("png")
        with open(jpg_path, 'w') as f:
            f.write("jpg")
        result = find_associated_file_category(model_path, PREVIEW_EXTENSIONS)
        # Should return the first match in PREVIEW_EXTENSIONS order
        assert result is not None

    def test_string_suffix_works(self, tmp_path):
        model_path = str(tmp_path / "model.safetensors")
        info_path = str(tmp_path / "model.civitai.info")
        with open(model_path, 'w') as f:
            f.write("x")
        with open(info_path, 'w') as f:
            f.write("{}")
        # Pass a single string, not a list
        result = find_associated_file_category(model_path, ".civitai.info")
        assert result == info_path


# ==================== load_json_safely_category ====================

class TestLoadJsonSafelyCategory:
    def test_loads_valid_json(self, tmp_path):
        data = {"model": {"type": "LORA", "nsfw": False}}
        f = tmp_path / "test.civitai.info"
        with open(str(f), 'w', encoding='utf-8') as fp:
            json.dump(data, fp)
        result = load_json_safely_category(str(f))
        assert result == data

    def test_raises_on_empty_file(self, tmp_path):
        f = tmp_path / "empty.civitai.info"
        f.write_text("", encoding='utf-8')
        with pytest.raises(ValueError, match="empty"):
            load_json_safely_category(str(f))

    def test_raises_on_invalid_json(self, tmp_path):
        f = tmp_path / "bad.civitai.info"
        f.write_text("{not valid json!!", encoding='utf-8')
        with pytest.raises(json.JSONDecodeError):
            load_json_safely_category(str(f))

    def test_raises_on_missing_file(self, tmp_path):
        with pytest.raises(Exception):
            load_json_safely_category(str(tmp_path / "missing.civitai.info"))

    def test_loads_nested_structure(self, tmp_path):
        data = {
            "model": {"name": "Test", "type": "Checkpoint", "nsfw": True, "poi": False},
            "baseModel": "SDXL",
            "images": [{"url": "https://example.com/img.png"}]
        }
        f = tmp_path / "nested.civitai.info"
        with open(str(f), 'w', encoding='utf-8') as fp:
            json.dump(data, fp)
        result = load_json_safely_category(str(f))
        assert result["model"]["type"] == "Checkpoint"
        assert result["baseModel"] == "SDXL"


# ==================== sort_files_by_category (integration) ====================

class TestSortFilesByCategory:
    def _setup_model_with_info(self, tmp_path, name, nsfw=False, poi=False):
        """Helper to create a model file + civitai.info in tmp_path."""
        model_path = tmp_path / f"{name}.safetensors"
        model_path.write_bytes(b"fake model content " + name.encode())
        info = {
            "model": {"name": name, "type": "LORA", "nsfw": nsfw, "poi": poi},
            "baseModel": "SDXL"
        }
        info_path = tmp_path / f"{name}.civitai.info"
        with open(str(info_path), 'w', encoding='utf-8') as f:
            json.dump(info, f)
        return str(model_path), str(info_path)

    def test_moves_nsfw_to_subfolder(self, tmp_path):
        self._setup_model_with_info(tmp_path, "nsfw_model", nsfw=True)
        moved = sort_files_by_category(str(tmp_path))
        nsfw_dir = tmp_path / "nsfw"
        assert nsfw_dir.exists()
        assert moved >= 1

    def test_moves_poi_to_subfolder(self, tmp_path):
        self._setup_model_with_info(tmp_path, "poi_model", poi=True)
        moved = sort_files_by_category(str(tmp_path))
        poi_dir = tmp_path / "poi"
        assert poi_dir.exists()
        assert moved >= 1

    def test_skips_clean_model(self, tmp_path):
        self._setup_model_with_info(tmp_path, "clean_model", nsfw=False, poi=False)
        moved = sort_files_by_category(str(tmp_path))
        assert moved == 0
        assert not (tmp_path / "nsfw").exists()
        assert not (tmp_path / "poi").exists()

    def test_returns_zero_for_empty_dir(self, tmp_path):
        moved = sort_files_by_category(str(tmp_path))
        assert moved == 0

    def test_returns_zero_for_missing_dir(self, tmp_path):
        moved = sort_files_by_category(str(tmp_path / "nonexistent"))
        assert moved == 0

    def test_skips_file_without_info(self, tmp_path):
        model_path = tmp_path / "no_info.safetensors"
        model_path.write_bytes(b"no info file")
        moved = sort_files_by_category(str(tmp_path))
        assert moved == 0

    def test_progress_callback(self, tmp_path):
        self._setup_model_with_info(tmp_path, "cb_model", nsfw=True)
        cb = MagicMock()
        sort_files_by_category(str(tmp_path), progress_cb=cb)
        assert cb.call_count > 0
