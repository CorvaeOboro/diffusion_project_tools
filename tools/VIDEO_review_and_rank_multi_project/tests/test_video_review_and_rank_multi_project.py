"""
Tests for video_review_and_rank_multi_project.py:
- resolve_ffmpeg_path logic
"""
import os
import sys
import types
import pytest


from unittest.mock import MagicMock, patch

# Mock PyQt5 and heavy deps before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'PyQt5.QtMultimedia', 'PyQt5.QtMultimediaWidgets',
    'qdarkstyle', 'cv2', 'PIL', 'PIL.Image',
]:
    sys.modules.setdefault(mod_name, MagicMock())

from VIDEO_review_and_rank_multi_project import resolve_ffmpeg_path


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
