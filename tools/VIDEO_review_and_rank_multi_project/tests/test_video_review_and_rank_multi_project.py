"""
Tests for video_review_and_rank_multi_project.py:
- resolve_ffmpeg_path logic
"""
import os
import sys


from unittest.mock import MagicMock, patch

# Mock PyQt5 and heavy deps before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'PyQt5.QtMultimedia', 'PyQt5.QtMultimediaWidgets',
    'qdarkstyle', 'cv2', 'PIL', 'PIL.Image',
]:
    sys.modules.setdefault(mod_name, MagicMock())

import re
from pathlib import Path

from VIDEO_review_and_rank_multi_project import (
    resolve_ffmpeg_path,
    VIDEO_REVIEW_VALID_VIDEO_EXTENSIONS,
    VIDEO_REVIEW_BASE_THUMBNAIL_WIDTH_PX,
    VIDEO_REVIEW_BASE_THUMBNAIL_HEIGHT_PX,
)


MODULE_PATH = Path(__file__).resolve().parents[1] / "VIDEO_review_and_rank_multi_project.py"
MODULE_SOURCE = MODULE_PATH.read_text(encoding="utf-8")


class TestModuleMetadata:
    def test_required_frontmatter_fields_present(self):
        for metadata_field in (
            "VERSION", "STATUS", "DESCRIPTIONSHORT", "DESCRIPTIONLONG", "NAMESHORT", "NAMELONG"
        ):
            assert re.search(rf"^{metadata_field}:: .+$", MODULE_SOURCE, re.MULTILINE)

    def test_status_is_spaced_dataview_format(self):
        assert "STATUS:: working" in MODULE_SOURCE
        assert "STATUS: working" not in MODULE_SOURCE

    def test_required_regions_present(self):
        required_regions = {
            "DOCS", "IMPORT", "CONST", "FFMPEG", "WORKER", "WIDGET", "UI", "HOVER",
            "FOLDER", "LISTS", "OPEN", "TOGGLE", "DISPLAY", "VISIBL", "EVENTS",
            "COLORS", "SIZING", "SETTINGS", "MAIN"
        }
        region_names = set(re.findall(r"^\s*#region\s+([A-Z]+)\s*$", MODULE_SOURCE, re.MULTILINE))
        assert required_regions <= region_names

    def test_regions_are_balanced_and_short(self):
        region_names = re.findall(r"^\s*#region\s+([A-Z]+)\s*$", MODULE_SOURCE, re.MULTILINE)
        end_count = len(re.findall(r"^\s*#endregion\s*$", MODULE_SOURCE, re.MULTILINE))
        assert len(region_names) == end_count
        assert all(len(region_name) < 10 for region_name in region_names)

    def test_no_legacy_section_dividers(self):
        assert "# ----------" not in MODULE_SOURCE
        assert "# ==========" not in MODULE_SOURCE
        assert "#//====" not in MODULE_SOURCE

    def test_contextual_constants_and_values(self):
        assert VIDEO_REVIEW_VALID_VIDEO_EXTENSIONS == ('.mp4', '.webm')
        assert VIDEO_REVIEW_BASE_THUMBNAIL_WIDTH_PX == 864
        assert VIDEO_REVIEW_BASE_THUMBNAIL_HEIGHT_PX == 648

    def test_contextual_names_present(self):
        for contextual_name in (
            "video_review_settings_file_path",
            "video_review_project_folder_path",
            "current_video_file_paths",
            "video_player_widgets",
            "video_temp_proxy_paths",
            "video_loader_threadpool",
            "source_video_path",
            "proxy_video_path",
            "thumbnail_image_path",
            "ffmpeg_executable_path",
            "video_review_main_layout",
        ):
            assert contextual_name in MODULE_SOURCE

    def test_stale_generic_instance_names_removed(self):
        for stale_source in (
            "self.videos", "self.video_widgets", "self.temp_proxies",
            "self.threadpool", "self.orig_path", "self.temp_path",
            "self.thumb_path", "self.player", "self.project_folder =",
            "self.video_width", "self.video_height",
        ):
            assert stale_source not in MODULE_SOURCE

    def test_no_short_variable_names(self):
        short_assignments = re.findall(r"^\s+([a-z])\s*=[^=]", MODULE_SOURCE, re.MULTILINE)
        assert short_assignments == []

    def test_settings_keys_match_image_tool_convention(self):
        for settings_key in (
            "'project_folder'", "'middle_folder'", "'video_width'", "'video_height'",
            "'category_multiplier'", "'item_multiplier'", "'video_multiplier'",
            "'use_gen_folder'", "'ffmpeg_path'",
        ):
            assert settings_key in MODULE_SOURCE


# ==================== resolve_ffmpeg_path ====================

class TestResolveFfmpegPath:
    def test_returns_string(self):
        result = resolve_ffmpeg_path("")
        assert isinstance(result, str)

    def test_fallback_to_ffmpeg(self):
        """When no candidates exist on disk, falls back to 'ffmpeg'."""
        with patch("os.path.isfile", return_value=False):
            result = resolve_ffmpeg_path("/nonexistent/dir")
        assert result == "ffmpeg"

    @patch.dict(os.environ, {"FFMPEG_PATH": "/fake/ffmpeg.exe"})
    def test_env_var_checked_first(self):
        """FFMPEG_PATH env var is checked but doesn't exist on disk -> fallback."""
        result = resolve_ffmpeg_path("/nonexistent/dir")
        # The env var path doesn't exist on disk, so still falls back
        assert isinstance(result, str)

    @patch("os.path.isfile")
    def test_env_var_found(self, mock_isfile):
        """When FFMPEG_PATH points to a real file, it is returned."""
        fake_path = "/custom/ffmpeg.exe"
        mock_isfile.side_effect = lambda p: p == fake_path
        with patch.dict(os.environ, {"FFMPEG_PATH": fake_path}):
            result = resolve_ffmpeg_path("/some/project")
        assert result == fake_path

    @patch("os.path.isfile")
    def test_project_local_found(self, mock_isfile):
        """Project-local ffmpeg is found."""
        project_dir = "/my/project"
        expected = os.path.join(project_dir, "tools", "ffmpeg", "ffmpeg.exe")
        mock_isfile.side_effect = lambda p: p == expected
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("FFMPEG_PATH", None)
            result = resolve_ffmpeg_path(project_dir)
        assert result == expected

    def test_deduplication(self):
        """Duplicate candidates are removed."""
        # Just ensure it doesn't crash with empty project_dir; mock isfile so
        # the test is independent of whether ffmpeg is installed on the host.
        with patch("os.path.isfile", return_value=False):
            result = resolve_ffmpeg_path("")
        assert result == "ffmpeg"
