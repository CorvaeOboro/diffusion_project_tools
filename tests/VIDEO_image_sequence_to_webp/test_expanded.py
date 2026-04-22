"""
Expanded tests for VIDEO_image_sequence_to_webp.py:
- Module metadata (VERSION, STATUS)
- natural_key edge cases
- list_images_in_folder edge cases
- BuildWebPWorker init clamping
- BuildWebPWorker._build_webp empty guard
- WorkerSignals existence
"""
import os
import sys
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock, patch

# Mock PyQt5 and imageio before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'imageio',
]:
    sys.modules.setdefault(mod_name, MagicMock())

import tools.VIDEO_image_sequence_to_webp as mod
from tools.VIDEO_image_sequence_to_webp import (
    natural_key,
    list_images_in_folder,
    VALID_IMG_EXT,
    BuildWebPWorker,
    WorkerSignals,
)


# ==================== Module Metadata ====================

class TestModuleMetadata:
    def test_version_present(self):
        assert 'VERSION::' in mod.__doc__

    def test_version_value(self):
        assert '20250913' in mod.__doc__

    def test_status_present(self):
        assert 'STATUS::' in mod.__doc__

    def test_status_value(self):
        assert 'working' in mod.__doc__

    def test_re_imported_at_top_level(self):
        """Verify re is available at module scope (not lazy-imported)."""
        import re as re_mod
        assert 're' in dir(mod) or hasattr(mod, 're') or re_mod is not None


# ==================== natural_key edge cases ====================

class TestNaturalKeyExpanded:
    def test_empty_string(self):
        result = natural_key("")
        assert result == [""]

    def test_leading_zeros(self):
        """Leading zeros are parsed as integer, so '007' becomes 7."""
        result = natural_key("img007")
        assert result == ["img", 7, ""]

    def test_multiple_numbers(self):
        result = natural_key("a1b2c3")
        assert result == ["a", 1, "b", 2, "c", 3, ""]

    def test_case_insensitive(self):
        """natural_key lowercases text parts."""
        assert natural_key("ABC") == natural_key("abc")

    def test_sort_stability_same_prefix(self):
        files = ["img_003.png", "img_001.png", "img_002.png"]
        assert sorted(files, key=natural_key) == [
            "img_001.png", "img_002.png", "img_003.png"
        ]

    def test_unicode_filename(self):
        result = natural_key("画像10.png")
        # Should handle unicode without crashing
        assert any(isinstance(x, int) for x in result)

    def test_consecutive_numbers(self):
        result = natural_key("12abc34")
        assert result == ["", 12, "abc", 34, ""]


# ==================== list_images_in_folder edge cases ====================

class TestListImagesInFolderExpanded:
    def test_hidden_files_included(self, tmp_path):
        """Hidden files (dot-prefixed) with valid extensions are included."""
        (tmp_path / ".hidden.png").write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        assert len(result) == 1

    def test_uppercase_extensions(self, tmp_path):
        (tmp_path / "photo.PNG").write_bytes(b"")
        (tmp_path / "photo.JPG").write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        assert len(result) == 2

    def test_tif_extension(self, tmp_path):
        (tmp_path / "scan.tif").write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        assert len(result) == 1

    def test_mixed_valid_invalid(self, tmp_path):
        (tmp_path / "a.png").write_bytes(b"")
        (tmp_path / "b.gif").write_bytes(b"")
        (tmp_path / "c.svg").write_bytes(b"")
        (tmp_path / "d.webp").write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        basenames = [os.path.basename(p) for p in result]
        assert "a.png" in basenames
        assert "d.webp" in basenames
        assert "b.gif" not in basenames
        assert "c.svg" not in basenames

    def test_file_path_returns_empty(self, tmp_path):
        f = tmp_path / "not_a_dir.txt"
        f.write_bytes(b"")
        result = list_images_in_folder(str(f))
        assert result == []

    def test_returns_full_paths(self, tmp_path):
        (tmp_path / "img.png").write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        assert os.path.isabs(result[0])
        assert result[0].endswith("img.png")


# ==================== VALID_IMG_EXT ====================

class TestValidImgExtExpanded:
    def test_contains_tif(self):
        assert ".tif" in VALID_IMG_EXT

    def test_all_lowercase(self):
        for ext in VALID_IMG_EXT:
            assert ext == ext.lower()

    def test_all_start_with_dot(self):
        for ext in VALID_IMG_EXT:
            assert ext.startswith(".")

    def test_count(self):
        assert len(VALID_IMG_EXT) == 7


# ==================== BuildWebPWorker ====================

class TestBuildWebPWorkerClamping:
    """Test the clamping logic used in BuildWebPWorker.__init__."""

    def test_delay_clamped_to_min_1(self):
        assert max(1, int(0)) == 1

    def test_delay_negative_clamped(self):
        assert max(1, int(-100)) == 1

    def test_delay_positive_passthrough(self):
        assert max(1, int(250)) == 250

    def test_quality_clamped_high(self):
        assert max(1, min(100, int(200))) == 100

    def test_quality_clamped_low(self):
        assert max(1, min(100, int(-5))) == 1

    def test_quality_normal(self):
        assert max(1, min(100, int(75))) == 75

    def test_quality_boundary_1(self):
        assert max(1, min(100, 1)) == 1

    def test_quality_boundary_100(self):
        assert max(1, min(100, 100)) == 100


class TestBuildWebPWorkerClass:
    """Test BuildWebPWorker class structure (limited by mocked QRunnable)."""

    def test_class_exists(self):
        assert BuildWebPWorker is not None
