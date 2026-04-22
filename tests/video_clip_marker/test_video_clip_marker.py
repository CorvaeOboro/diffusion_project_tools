"""
Tests for video_clip_marker.py:
- get_marker_json_path
- save_markers_to_json / load_markers_from_json
- get_update_delay_ms
- VIDEO_EXTENSIONS constant
- Navigation: prev_video / next_video index logic
"""
import os
import sys
import json
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock, patch, PropertyMock

# Mock tkinter and PIL before import
_mock_tk = MagicMock()
_mock_ttk = MagicMock()
_mock_filedialog = MagicMock()
_mock_pil = MagicMock()
_mock_pil_imagetk = MagicMock()

sys.modules.setdefault('tkinter', _mock_tk)
sys.modules.setdefault('tkinter.ttk', _mock_ttk)
sys.modules.setdefault('tkinter.filedialog', _mock_filedialog)
sys.modules.setdefault('PIL', _mock_pil)
sys.modules.setdefault('PIL.Image', _mock_pil)
sys.modules.setdefault('PIL.ImageTk', _mock_pil_imagetk)

from tools.video_clip_marker import (
    VIDEO_EXTENSIONS,
    CLIP_FRAME_COUNT,
    VideoReviewClipGenerator,
)


def _make_app():
    """Create a VideoReviewClipGenerator with fully mocked tkinter root."""
    mock_root = MagicMock()
    # Prevent __init__ from running the full UI setup by patching it
    with patch.object(VideoReviewClipGenerator, '__init__', lambda self, root: None):
        app = VideoReviewClipGenerator(mock_root)
    # Set up minimum attributes the methods need
    app.root = mock_root
    app.video_files = []
    app.current_video_index = 0
    app.cap = None
    app.frame_count = 0
    app.current_frame_index = 0
    app.is_playing = False
    app.was_playing = False
    app.fps = 30.0
    app.markers = []
    app.status_label = MagicMock()
    app.play_pause_btn = MagicMock()
    app.timeline_scale = MagicMock()
    app.marker_canvas = MagicMock()
    app.pre_seconds_var = MagicMock()
    app.pre_seconds_var.get.return_value = 0.0
    app.post_seconds_var = MagicMock()
    app.post_seconds_var.get.return_value = 2.0
    app.playback_speed_var = MagicMock()
    app.playback_speed_var.get.return_value = 1.0
    app.include_audio_var = MagicMock()
    app.include_audio_var.get.return_value = False
    app.speed_label = MagicMock()
    app.canvas = MagicMock()
    return app


# ==================== VIDEO_EXTENSIONS ====================

class TestVideoExtensions:
    def test_contains_common_formats(self):
        assert '.mp4' in VIDEO_EXTENSIONS
        assert '.avi' in VIDEO_EXTENSIONS
        assert '.mov' in VIDEO_EXTENSIONS
        assert '.mkv' in VIDEO_EXTENSIONS

    def test_is_tuple(self):
        assert isinstance(VIDEO_EXTENSIONS, tuple)


# ==================== get_marker_json_path ====================

class TestGetMarkerJsonPath:
    def test_generates_correct_path(self):
        app = _make_app()
        result = app.get_marker_json_path("/videos/myvideo.mp4")
        assert result == os.path.join("/videos", "myvideo_marker.json")

    def test_strips_extension(self):
        app = _make_app()
        result = app.get_marker_json_path("/path/to/clip.avi")
        assert result.endswith("clip_marker.json")
        assert ".avi" not in result

    def test_preserves_directory(self, tmp_path):
        app = _make_app()
        video = str(tmp_path / "test.mkv")
        result = app.get_marker_json_path(video)
        assert os.path.dirname(result) == str(tmp_path)


# ==================== save_markers_to_json / load_markers_from_json ====================

class TestMarkerPersistence:
    def test_save_creates_json_file(self, tmp_path):
        app = _make_app()
        video_path = str(tmp_path / "vid.mp4")
        app.markers = [5, 20, 100]
        app.save_markers_to_json(video_path)

        json_path = app.get_marker_json_path(video_path)
        assert os.path.exists(json_path)
        with open(json_path, 'r') as f:
            data = json.load(f)
        assert data['markers'] == [5, 20, 100]

    def test_load_reads_markers(self, tmp_path):
        app = _make_app()
        video_path = str(tmp_path / "vid.mp4")
        json_path = app.get_marker_json_path(video_path)
        with open(json_path, 'w') as f:
            json.dump({"markers": [30, 10, 50]}, f)

        app.load_markers_from_json(video_path)
        assert app.markers == [10, 30, 50]  # sorted

    def test_load_empty_when_no_file(self, tmp_path):
        app = _make_app()
        video_path = str(tmp_path / "nonexistent.mp4")
        app.load_markers_from_json(video_path)
        assert app.markers == []

    def test_load_handles_corrupt_json(self, tmp_path):
        app = _make_app()
        video_path = str(tmp_path / "vid.mp4")
        json_path = app.get_marker_json_path(video_path)
        with open(json_path, 'w') as f:
            f.write("{bad json!!!")
        app.load_markers_from_json(video_path)
        assert app.markers == []

    def test_roundtrip(self, tmp_path):
        app = _make_app()
        video_path = str(tmp_path / "vid.mp4")
        app.markers = [1, 50, 200]
        app.save_markers_to_json(video_path)

        app.markers = []
        app.load_markers_from_json(video_path)
        assert app.markers == [1, 50, 200]

    def test_save_empty_markers(self, tmp_path):
        app = _make_app()
        video_path = str(tmp_path / "vid.mp4")
        app.markers = []
        app.save_markers_to_json(video_path)

        json_path = app.get_marker_json_path(video_path)
        with open(json_path, 'r') as f:
            data = json.load(f)
        assert data['markers'] == []


# ==================== get_update_delay_ms ====================

class TestGetUpdateDelayMs:
    def test_default_30fps_1x_speed(self):
        app = _make_app()
        app.fps = 30.0
        app.playback_speed_var.get.return_value = 1.0
        delay = app.get_update_delay_ms()
        assert delay == 33  # 1000/30 ≈ 33

    def test_60fps_1x_speed(self):
        app = _make_app()
        app.fps = 60.0
        app.playback_speed_var.get.return_value = 1.0
        delay = app.get_update_delay_ms()
        assert delay == 17  # 1000/60 ≈ 17

    def test_30fps_2x_speed(self):
        app = _make_app()
        app.fps = 30.0
        app.playback_speed_var.get.return_value = 2.0
        delay = app.get_update_delay_ms()
        assert delay == 17  # 1000/60 ≈ 17

    def test_30fps_half_speed(self):
        app = _make_app()
        app.fps = 30.0
        app.playback_speed_var.get.return_value = 0.5
        delay = app.get_update_delay_ms()
        assert delay == 67  # 1000/15 ≈ 67

    def test_zero_fps_defaults(self):
        app = _make_app()
        app.fps = 0.0
        app.playback_speed_var.get.return_value = 1.0
        delay = app.get_update_delay_ms()
        assert delay == 33  # Falls back to 30fps

    def test_returns_at_least_1ms(self):
        app = _make_app()
        app.fps = 10000.0
        app.playback_speed_var.get.return_value = 3.0
        delay = app.get_update_delay_ms()
        assert delay >= 1


# ==================== Navigation ====================

class TestNavigation:
    def test_next_video_wraps(self):
        app = _make_app()
        app.video_files = ["a.mp4", "b.mp4", "c.mp4"]
        app.current_video_index = 2
        with patch.object(app, 'load_video'):
            app.next_video()
        assert app.current_video_index == 0

    def test_prev_video_wraps(self):
        app = _make_app()
        app.video_files = ["a.mp4", "b.mp4", "c.mp4"]
        app.current_video_index = 0
        with patch.object(app, 'load_video'):
            app.prev_video()
        assert app.current_video_index == 2

    def test_next_video_increments(self):
        app = _make_app()
        app.video_files = ["a.mp4", "b.mp4", "c.mp4"]
        app.current_video_index = 0
        with patch.object(app, 'load_video'):
            app.next_video()
        assert app.current_video_index == 1

    def test_prev_video_decrements(self):
        app = _make_app()
        app.video_files = ["a.mp4", "b.mp4", "c.mp4"]
        app.current_video_index = 1
        with patch.object(app, 'load_video'):
            app.prev_video()
        assert app.current_video_index == 0

    def test_next_no_files(self):
        app = _make_app()
        app.video_files = []
        app.next_video()  # Should not crash

    def test_prev_no_files(self):
        app = _make_app()
        app.video_files = []
        app.prev_video()  # Should not crash


# ==================== Toggle Play/Pause ====================

class TestTogglePlayPause:
    def test_play_to_pause(self):
        app = _make_app()
        app.is_playing = True
        app.toggle_play_pause()
        assert app.is_playing is False

    def test_pause_to_play(self):
        app = _make_app()
        app.is_playing = False
        app.toggle_play_pause()
        assert app.is_playing is True


# ==================== on_speed_change ====================

class TestOnSpeedChange:
    def test_sets_speed(self):
        app = _make_app()
        app.on_speed_change("2.0")
        app.playback_speed_var.set.assert_called_with(2.0)

    def test_clamps_low(self):
        app = _make_app()
        app.on_speed_change("0.1")
        app.playback_speed_var.set.assert_called_with(0.25)

    def test_clamps_high(self):
        app = _make_app()
        app.on_speed_change("10.0")
        app.playback_speed_var.set.assert_called_with(3.0)

    def test_invalid_value_defaults(self):
        app = _make_app()
        app.on_speed_change("not_a_number")
        app.playback_speed_var.set.assert_called_with(1.0)


# ==================== Scrub State ====================

class TestScrubState:
    def test_on_scrub_start_pauses(self):
        app = _make_app()
        app.is_playing = True
        app.on_scrub_start(MagicMock())
        assert app.is_playing is False
        assert app.was_playing is True

    def test_on_scrub_end_restores_play(self):
        app = _make_app()
        app.was_playing = True
        app.on_scrub_end(MagicMock())
        assert app.is_playing is True

    def test_on_scrub_end_stays_paused(self):
        app = _make_app()
        app.was_playing = False
        app.on_scrub_end(MagicMock())
        assert app.is_playing is False
