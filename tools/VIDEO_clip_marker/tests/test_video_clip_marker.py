"""
Tests for video_clip_marker.py:
- get_marker_json_path
- save_markers_to_json / load_markers_from_json
- get_update_delay_ms
- CLIP_MARKER_VIDEO_EXTENSIONS constant
- Navigation: prev_video / next_video index logic
"""
import os
import sys
import json
import re
from pathlib import Path

from unittest.mock import MagicMock, patch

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

import cv2
import numpy as np

from VIDEO_clip_marker import (
    CLIP_MARKER_VIDEO_EXTENSIONS,
    CLIP_MARKER_DEFAULT_CLIP_FRAME_COUNT,
    CLIP_MARKER_PROXY_SIZES,
    VideoReviewClipGenerator,
    PreviewProxyBuilder,
    format_timecode,
    format_ruler_label,
    choose_tick_interval,
    get_proxy_path,
)


MODULE_PATH = Path(__file__).resolve().parents[1] / "VIDEO_clip_marker.py"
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
            "DOCS", "IMPORT", "CONST", "TIME", "PROXY", "CLIP", "UI", "UTIL",
            "FILES", "PREVIEW", "PLAYBK", "MARKS", "TLINE", "EXPORT", "LOOP", "MAIN"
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

    def test_contextual_constants_and_values(self):
        assert CLIP_MARKER_DEFAULT_CLIP_FRAME_COUNT == 73
        assert CLIP_MARKER_VIDEO_EXTENSIONS == ('.mp4', '.avi', '.mov', '.mkv')
        assert CLIP_MARKER_PROXY_SIZES["360p"] == 360

    def test_stale_generic_instance_names_removed(self):
        for stale_source in (
            "self.video_files", "self.current_frame_index", "self.marker_canvas",
            "self.preview_cap", "self.proxy_builder", "self.playback_speed_var"
        ):
            assert stale_source not in MODULE_SOURCE
        assert "self.clip_marker_frame_markers" in MODULE_SOURCE
        assert "self._clip_marker_last_frame" in MODULE_SOURCE


def _make_app():
    """Create a VideoReviewClipGenerator with fully mocked tkinter root."""
    mock_root = MagicMock()
    # Prevent __init__ from running the full UI setup by patching it
    with patch.object(VideoReviewClipGenerator, '__init__', lambda self, root: None):
        app = VideoReviewClipGenerator(mock_root)
    # Set up minimum attributes the methods need
    app.clip_marker_root_window = mock_root
    app.clip_marker_video_file_paths = []
    app.clip_marker_current_video_index = 0
    app.clip_marker_video_capture = None
    app.clip_marker_frame_count = 0
    app.clip_marker_current_frame_index = 0
    app.clip_marker_is_playing = False
    app.clip_marker_was_playing_before_scrub = False
    app.clip_marker_video_fps = 30.0
    app.clip_marker_frame_markers = []
    app.clip_marker_status_label = MagicMock()
    app.clip_marker_play_pause_button = MagicMock()
    app.clip_marker_timeline_canvas = MagicMock()
    app.clip_marker_pre_seconds_var = MagicMock()
    app.clip_marker_pre_seconds_var.get.return_value = 0.0
    app.clip_marker_post_seconds_var = MagicMock()
    app.clip_marker_post_seconds_var.get.return_value = 2.0
    app.clip_marker_playback_speed_var = MagicMock()
    app.clip_marker_playback_speed_var.get.return_value = 1.0
    app.clip_marker_include_audio_var = MagicMock()
    app.clip_marker_include_audio_var.get.return_value = False
    app.clip_marker_speed_label = MagicMock()
    app.clip_marker_video_canvas = MagicMock()
    app.clip_marker_timeline_canvas.winfo_width.return_value = 520
    app.clip_marker_timeline_canvas.winfo_height.return_value = 56
    app.clip_marker_time_label = MagicMock()
    app.clip_marker_frame_label = MagicMock()
    app.clip_marker_preview_capture = None
    app.clip_marker_proxy_builder = None
    app._clip_marker_last_read_frame_index = -2
    app._clip_marker_last_frame = None
    app._clip_marker_render_pending = False
    app._clip_marker_play_clock = None
    app._clip_marker_canvas_image_id = None
    return app


# ==================== CLIP_MARKER_VIDEO_EXTENSIONS ====================

class TestVideoExtensions:
    def test_contains_common_formats(self):
        assert '.mp4' in CLIP_MARKER_VIDEO_EXTENSIONS
        assert '.avi' in CLIP_MARKER_VIDEO_EXTENSIONS
        assert '.mov' in CLIP_MARKER_VIDEO_EXTENSIONS
        assert '.mkv' in CLIP_MARKER_VIDEO_EXTENSIONS

    def test_is_tuple(self):
        assert isinstance(CLIP_MARKER_VIDEO_EXTENSIONS, tuple)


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
        app.clip_marker_frame_markers = [5, 20, 100]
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
        assert app.clip_marker_frame_markers == [10, 30, 50]  # sorted

    def test_load_empty_when_no_file(self, tmp_path):
        app = _make_app()
        video_path = str(tmp_path / "nonexistent.mp4")
        app.load_markers_from_json(video_path)
        assert app.clip_marker_frame_markers == []

    def test_load_handles_corrupt_json(self, tmp_path):
        app = _make_app()
        video_path = str(tmp_path / "vid.mp4")
        json_path = app.get_marker_json_path(video_path)
        with open(json_path, 'w') as f:
            f.write("{bad json!!!")
        app.load_markers_from_json(video_path)
        assert app.clip_marker_frame_markers == []

    def test_roundtrip(self, tmp_path):
        app = _make_app()
        video_path = str(tmp_path / "vid.mp4")
        app.clip_marker_frame_markers = [1, 50, 200]
        app.save_markers_to_json(video_path)

        app.clip_marker_frame_markers = []
        app.load_markers_from_json(video_path)
        assert app.clip_marker_frame_markers == [1, 50, 200]

    def test_save_empty_markers(self, tmp_path):
        app = _make_app()
        video_path = str(tmp_path / "vid.mp4")
        app.clip_marker_frame_markers = []
        app.save_markers_to_json(video_path)

        json_path = app.get_marker_json_path(video_path)
        with open(json_path, 'r') as f:
            data = json.load(f)
        assert data['markers'] == []


# ==================== get_update_delay_ms ====================

class TestGetUpdateDelayMs:
    def test_default_30fps_1x_speed(self):
        app = _make_app()
        app.clip_marker_video_fps = 30.0
        app.clip_marker_playback_speed_var.get.return_value = 1.0
        delay = app.get_update_delay_ms()
        assert delay == 33  # 1000/30 ~= 33

    def test_60fps_1x_speed(self):
        app = _make_app()
        app.clip_marker_video_fps = 60.0
        app.clip_marker_playback_speed_var.get.return_value = 1.0
        delay = app.get_update_delay_ms()
        assert delay == 17  # 1000/60 ~= 17

    def test_30fps_2x_speed(self):
        app = _make_app()
        app.clip_marker_video_fps = 30.0
        app.clip_marker_playback_speed_var.get.return_value = 2.0
        delay = app.get_update_delay_ms()
        assert delay == 17  # 1000/60 ~= 17

    def test_30fps_half_speed(self):
        app = _make_app()
        app.clip_marker_video_fps = 30.0
        app.clip_marker_playback_speed_var.get.return_value = 0.5
        delay = app.get_update_delay_ms()
        assert delay == 67  # 1000/15 ~= 67

    def test_zero_fps_defaults(self):
        app = _make_app()
        app.clip_marker_video_fps = 0.0
        app.clip_marker_playback_speed_var.get.return_value = 1.0
        delay = app.get_update_delay_ms()
        assert delay == 33  # Falls back to 30fps

    def test_returns_at_least_1ms(self):
        app = _make_app()
        app.clip_marker_video_fps = 10000.0
        app.clip_marker_playback_speed_var.get.return_value = 3.0
        delay = app.get_update_delay_ms()
        assert delay >= 1


# ==================== Navigation ====================

class TestNavigation:
    def test_next_video_wraps(self):
        app = _make_app()
        app.clip_marker_video_file_paths = ["a.mp4", "b.mp4", "c.mp4"]
        app.clip_marker_current_video_index = 2
        with patch.object(app, 'load_video'):
            app.next_video()
        assert app.clip_marker_current_video_index == 0

    def test_prev_video_wraps(self):
        app = _make_app()
        app.clip_marker_video_file_paths = ["a.mp4", "b.mp4", "c.mp4"]
        app.clip_marker_current_video_index = 0
        with patch.object(app, 'load_video'):
            app.prev_video()
        assert app.clip_marker_current_video_index == 2

    def test_next_video_increments(self):
        app = _make_app()
        app.clip_marker_video_file_paths = ["a.mp4", "b.mp4", "c.mp4"]
        app.clip_marker_current_video_index = 0
        with patch.object(app, 'load_video'):
            app.next_video()
        assert app.clip_marker_current_video_index == 1

    def test_prev_video_decrements(self):
        app = _make_app()
        app.clip_marker_video_file_paths = ["a.mp4", "b.mp4", "c.mp4"]
        app.clip_marker_current_video_index = 1
        with patch.object(app, 'load_video'):
            app.prev_video()
        assert app.clip_marker_current_video_index == 0

    def test_next_no_files(self):
        app = _make_app()
        app.clip_marker_video_file_paths = []
        app.next_video()  # Should not crash

    def test_prev_no_files(self):
        app = _make_app()
        app.clip_marker_video_file_paths = []
        app.prev_video()  # Should not crash


# ==================== Toggle Play/Pause ====================

class TestTogglePlayPause:
    def test_play_to_pause(self):
        app = _make_app()
        app.clip_marker_is_playing = True
        app.toggle_play_pause()
        assert app.clip_marker_is_playing is False

    def test_pause_to_play(self):
        app = _make_app()
        app.clip_marker_is_playing = False
        app.toggle_play_pause()
        assert app.clip_marker_is_playing is True


# ==================== on_speed_change ====================

class TestOnSpeedChange:
    def test_sets_speed(self):
        app = _make_app()
        app.on_speed_change("2.0")
        app.clip_marker_playback_speed_var.set.assert_called_with(2.0)

    def test_clamps_low(self):
        app = _make_app()
        app.on_speed_change("0.1")
        app.clip_marker_playback_speed_var.set.assert_called_with(0.25)

    def test_clamps_high(self):
        app = _make_app()
        app.on_speed_change("10.0")
        app.clip_marker_playback_speed_var.set.assert_called_with(3.0)

    def test_invalid_value_defaults(self):
        app = _make_app()
        app.on_speed_change("not_a_number")
        app.clip_marker_playback_speed_var.set.assert_called_with(1.0)


# ==================== Scrub State ====================

class TestScrubState:
    def test_on_scrub_start_pauses(self):
        app = _make_app()
        app.clip_marker_is_playing = True
        app.on_scrub_start(MagicMock())
        assert app.clip_marker_is_playing is False
        assert app.clip_marker_was_playing_before_scrub is True

    def test_on_scrub_end_restores_play(self):
        app = _make_app()
        app.clip_marker_was_playing_before_scrub = True
        app.on_scrub_end(MagicMock())
        assert app.clip_marker_is_playing is True

    def test_on_scrub_end_stays_paused(self):
        app = _make_app()
        app.clip_marker_was_playing_before_scrub = False
        app.on_scrub_end(MagicMock())
        assert app.clip_marker_is_playing is False


# ==================== Time formatting / ruler ====================

class TestFormatting:
    def test_format_timecode(self):
        assert format_timecode(0) == "00:00:00.000"
        assert format_timecode(83.456) == "00:01:23.456"
        assert format_timecode(3723.5) == "01:02:03.500"

    def test_format_timecode_negative_clamped(self):
        assert format_timecode(-5) == "00:00:00.000"

    def test_ruler_label_seconds(self):
        assert format_ruler_label(75, 5) == "1:15"
        assert format_ruler_label(3725, 60) == "1:02:05"

    def test_ruler_label_subsecond(self):
        assert format_ruler_label(1.5, 0.5) == "0:01.5"
        assert format_ruler_label(1.9999, 0.1) == "0:02.0"

    def test_choose_tick_interval(self):
        assert choose_tick_interval(10, 1000) == 1  # 100 px/s
        assert choose_tick_interval(600, 1000) == 60
        assert choose_tick_interval(0, 1000) is None
        assert choose_tick_interval(10**7, 100) == 3600


# ==================== Timeline mapping ====================

class TestTimelineMapping:
    def test_roundtrip(self):
        app = _make_app()
        app.clip_marker_frame_count = 301
        for f in (0, 1, 150, 299, 300):
            assert app.x_to_frame(app.frame_to_x(f, 520), 520) == f

    def test_x_clamped(self):
        app = _make_app()
        app.clip_marker_frame_count = 100
        assert app.x_to_frame(-50, 520) == 0
        assert app.x_to_frame(5000, 520) == 99


# ==================== Seek / markers ====================

class TestSeekAndMarkers:
    def test_seek_clamps_and_schedules_render(self):
        app = _make_app()
        app.clip_marker_video_capture = MagicMock()
        app.clip_marker_frame_count = 100
        app.seek(500)
        assert app.clip_marker_current_frame_index == 99
        app.clip_marker_root_window.after_idle.assert_called_once()
        app.seek(-3)
        assert app.clip_marker_current_frame_index == 0
        app.clip_marker_root_window.after_idle.assert_called_once()  # coalesced while a render is pending

    def test_seek_without_video_noop(self):
        app = _make_app()
        app.seek(10)
        assert app.clip_marker_current_frame_index == 0

    def test_jump_marker(self):
        app = _make_app()
        app.clip_marker_frame_markers = [10, 50, 90]
        app.clip_marker_current_frame_index = 50
        with patch.object(app, 'seek') as seek:
            app.jump_marker(1)
            seek.assert_called_with(90)
            app.jump_marker(-1)
            seek.assert_called_with(10)

    def test_delete_marker_near_playhead(self, tmp_path):
        app = _make_app()
        app.clip_marker_video_capture = MagicMock()
        app.clip_marker_video_file_paths = [str(tmp_path / "v.mp4")]
        app.clip_marker_frame_count = 200
        app.clip_marker_frame_markers = [20, 100]
        app.clip_marker_current_frame_index = 105
        app.delete_marker()
        assert app.clip_marker_frame_markers == [20]

    def test_delete_marker_too_far(self, tmp_path):
        app = _make_app()
        app.clip_marker_video_capture = MagicMock()
        app.clip_marker_video_file_paths = [str(tmp_path / "v.mp4")]
        app.clip_marker_frame_markers = [20]
        app.clip_marker_current_frame_index = 150
        app.delete_marker()
        assert app.clip_marker_frame_markers == [20]


# ==================== Preview proxy ====================

def _write_test_video(path, frames=24, size=(320, 240), fps=24):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'MJPG'), fps, size)
    for i in range(frames):
        img = np.full((size[1], size[0], 3), i * 10 % 255, dtype=np.uint8)
        writer.write(img)
    writer.release()


class TestPreviewProxy:
    def test_proxy_path_changes_with_settings_and_mtime(self, tmp_path):
        src = tmp_path / "clip.avi"
        src.write_bytes(b"x")
        p1 = get_proxy_path(str(src), 360, clip_marker_proxy_cache_dir_path=str(tmp_path))
        assert p1 != get_proxy_path(str(src), 480, clip_marker_proxy_cache_dir_path=str(tmp_path))
        os.utime(src, ns=(1, 1))
        assert p1 != get_proxy_path(str(src), 360, clip_marker_proxy_cache_dir_path=str(tmp_path))
        assert p1.endswith(".avi")

    def test_builder_creates_downscaled_proxy_with_same_frame_count(self, tmp_path):
        src = tmp_path / "src.avi"
        _write_test_video(src, frames=24)
        proxy = str(tmp_path / "cache" / "proxy.avi")
        builder = PreviewProxyBuilder(str(src), proxy, clip_marker_proxy_max_height=120)
        builder.run()
        assert builder.clip_marker_build_error_message is None
        assert builder.clip_marker_build_finished and builder.clip_marker_build_progress_ratio == 1.0
        cap = cv2.VideoCapture(proxy)
        assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == 24
        assert int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) == 120
        assert int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) == 160
        cap.release()
        assert [f for f in os.listdir(tmp_path / "cache") if ".part" in f] == []

    def test_builder_cancelled_leaves_no_file(self, tmp_path):
        src = tmp_path / "src.avi"
        _write_test_video(src, frames=10)
        proxy = str(tmp_path / "proxy.avi")
        builder = PreviewProxyBuilder(str(src), proxy, clip_marker_proxy_max_height=120)
        builder.cancel()
        builder.run()
        assert builder.clip_marker_build_finished
        assert not os.path.exists(proxy)
        assert [f for f in os.listdir(tmp_path) if ".part" in f] == []

    def test_builder_bad_source_reports_error(self, tmp_path):
        builder = PreviewProxyBuilder(str(tmp_path / "missing.mp4"), str(tmp_path / "p.avi"), 120)
        builder.run()
        assert builder.clip_marker_build_finished and builder.clip_marker_build_error_message
