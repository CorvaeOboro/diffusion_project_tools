"""
Tests for image_review_and_rank_multi_project.py:
- IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS constant
- Settings file structure logic
"""
import os
import sys
import json
import pytest


from unittest.mock import MagicMock

# Mock PyQt5 and heavy deps before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'PyQt5.QtMultimedia', 'PyQt5.QtMultimediaWidgets',
    'qdarkstyle', 'cv2', 'PIL', 'PIL.Image',
]:
    sys.modules.setdefault(mod_name, MagicMock())

from image_review_and_rank_multi_project import IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS


# ==================== Constants ====================

class TestConstants:
    def test_valid_image_exts_contains_jpg(self):
        assert '.jpg' in IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS

    def test_valid_image_exts_contains_jpeg(self):
        assert '.jpeg' in IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS

    def test_valid_image_exts_contains_png(self):
        assert '.png' in IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS

    def test_valid_image_exts_contains_webp(self):
        assert '.webp' in IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS

    def test_valid_image_exts_is_tuple(self):
        assert isinstance(IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS, tuple)


# ==================== Settings JSON structure ====================

class TestSettingsStructure:
    def test_save_load_round_trip(self, tmp_path):
        """Verify settings JSON can be saved and loaded."""
        settings_file = tmp_path / "settings.json"
        settings = {
            "test_project": {
                "project_folder": "/some/path",
                "middle_folder": "gen",
                "image_width": 200,
                "image_height": 200,
            }
        }
        settings_file.write_text(json.dumps(settings, indent=2))
        loaded = json.loads(settings_file.read_text())
        assert loaded["test_project"]["project_folder"] == "/some/path"
        assert loaded["test_project"]["image_width"] == 200

    def test_empty_settings_file(self, tmp_path):
        settings_file = tmp_path / "settings.json"
        settings_file.write_text("{}")
        loaded = json.loads(settings_file.read_text())
        assert loaded == {}
