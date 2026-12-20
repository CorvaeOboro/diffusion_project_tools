"""
Tests for VIDEO_image_sequence_to_webp.py:
- natural_sort_key sorting
- list_images_in_folder
- WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS constant
"""
import os
import sys


from unittest.mock import MagicMock

# Mock PyQt5 and imageio before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'imageio',
]:
    sys.modules.setdefault(mod_name, MagicMock())

from VIDEO_image_sequence_to_webp import (
    natural_sort_key,
    list_images_in_folder,
    WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS,
)


# ==================== WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS ====================

class TestValidImgExt:
    def test_contains_png(self):
        assert ".png" in WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS

    def test_contains_jpg(self):
        assert ".jpg" in WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS

    def test_contains_jpeg(self):
        assert ".jpeg" in WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS

    def test_contains_webp(self):
        assert ".webp" in WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS

    def test_contains_bmp(self):
        assert ".bmp" in WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS

    def test_contains_tiff(self):
        assert ".tiff" in WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS

    def test_is_tuple(self):
        assert isinstance(WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS, tuple)


# ==================== natural_sort_key ====================

class TestNaturalKey:
    def test_simple_string(self):
        result = natural_sort_key("abc")
        assert result == ["abc"]

    def test_string_with_number(self):
        result = natural_sort_key("img10")
        assert result == ["img", 10, ""]

    def test_natural_sort_order(self):
        files = ["img10.png", "img2.png", "img1.png"]
        sorted_files = sorted(files, key=natural_sort_key)
        assert sorted_files == ["img1.png", "img2.png", "img10.png"]

    def test_no_numbers(self):
        result = natural_sort_key("abc.png")
        assert all(isinstance(x, str) for x in result)

    def test_only_number(self):
        result = natural_sort_key("123")
        assert result == ["", 123, ""]

    def test_mixed_sorting(self):
        files = ["frame100", "frame10", "frame1", "frame20"]
        sorted_files = sorted(files, key=natural_sort_key)
        assert sorted_files == ["frame1", "frame10", "frame20", "frame100"]


# ==================== list_images_in_folder ====================

class TestListImagesInFolder:
    def test_nonexistent_folder(self):
        result = list_images_in_folder("/nonexistent/path")
        assert result == []

    def test_empty_folder(self, tmp_path):
        result = list_images_in_folder(str(tmp_path))
        assert result == []

    def test_finds_images(self, tmp_path):
        (tmp_path / "a.png").write_bytes(b"")
        (tmp_path / "b.jpg").write_bytes(b"")
        (tmp_path / "c.txt").write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        basenames = [os.path.basename(p) for p in result]
        assert "a.png" in basenames
        assert "b.jpg" in basenames
        assert "c.txt" not in basenames

    def test_natural_sort_order(self, tmp_path):
        for name in ["frame10.png", "frame2.png", "frame1.png"]:
            (tmp_path / name).write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        basenames = [os.path.basename(p) for p in result]
        assert basenames == ["frame1.png", "frame2.png", "frame10.png"]

    def test_ignores_directories(self, tmp_path):
        (tmp_path / "subdir").mkdir()
        (tmp_path / "img.png").write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        assert len(result) == 1
