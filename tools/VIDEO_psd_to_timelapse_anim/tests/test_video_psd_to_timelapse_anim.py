"""
Tests for video_psd_to_timelapse_anim.py:
- resolve_delete_frames_behavior
- compute_frame_difference_score
- apply_similarity_interpolation
- TkinterConsole
- should_process_psd_file logic (extracted)
- Constants
"""
import os
import sys
import types
import pytest
import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock

# Mock heavy dependencies before import
_mock_tk = types.ModuleType('tkinter')
_mock_tk.Tk = MagicMock(return_value=MagicMock())
_mock_tk.Label = MagicMock(return_value=MagicMock())
_mock_tk.Entry = MagicMock(return_value=MagicMock())
_mock_tk.Button = MagicMock(return_value=MagicMock())
_mock_tk.StringVar = MagicMock(return_value=MagicMock())
_mock_tk.END = "end"
_mock_tk.__all__ = list(vars(_mock_tk).keys())
sys.modules['tkinter'] = _mock_tk
sys.modules['tkinter.filedialog'] = MagicMock()
sys.modules['tkinter.ttk'] = MagicMock()
sys.modules.setdefault('psd_tools', MagicMock())
sys.modules.setdefault('moviepy', MagicMock())
sys.modules.setdefault('moviepy.video', MagicMock())
sys.modules.setdefault('moviepy.video.io', MagicMock())
sys.modules.setdefault('moviepy.video.io.ImageSequenceClip', MagicMock())
sys.modules.setdefault('win32com', MagicMock())
sys.modules.setdefault('win32com.client', MagicMock())
sys.modules.setdefault('psutil', MagicMock())
sys.modules.setdefault('pythoncom', MagicMock())
sys.modules.setdefault('photoshop', MagicMock())
sys.modules.setdefault('photoshop.api', MagicMock())
sys.modules.setdefault('photoshop.api.constants', MagicMock())
sys.modules.setdefault('photoshop.api.enumerations', MagicMock())

from tools.video_psd_to_timelapse_anim import (
    resolve_delete_frames_behavior,
    compute_frame_difference_score,
    apply_similarity_interpolation,
    images_are_similar,
    TkinterConsole,
    FIRST_FRAME_HOLD_TIME,
    LAST_FRAME_HOLD_TIME,
    GIF_SPEED,
    WEBM_FRAME_RATE,
    PHOTOSHOP_EXPORT_JSX,
)
from PIL import Image


# ==================== resolve_delete_frames_behavior ====================

class TestResolveDeleteFramesBehavior:
    def test_yes_always_true(self):
        assert resolve_delete_frames_behavior("webp", "yes") is True
        assert resolve_delete_frames_behavior("gif", "yes") is True
        assert resolve_delete_frames_behavior("webm", "yes") is True

    def test_no_always_false(self):
        assert resolve_delete_frames_behavior("webp", "no") is False
        assert resolve_delete_frames_behavior("gif", "no") is False

    def test_auto_webp_true(self):
        assert resolve_delete_frames_behavior("webp", "auto") is True

    def test_auto_gif_false(self):
        assert resolve_delete_frames_behavior("gif", "auto") is False

    def test_auto_webm_false(self):
        assert resolve_delete_frames_behavior("webm", "auto") is False

    def test_auto_default(self):
        assert resolve_delete_frames_behavior("webp") is True

    def test_none_mode_defaults_auto(self):
        assert resolve_delete_frames_behavior("webp", None) is True
        assert resolve_delete_frames_behavior("gif", None) is False


# ==================== compute_frame_difference_score ====================

class TestComputeFrameDifferenceScore:
    def test_identical_frames(self):
        a = np.ones((10, 10, 3), dtype=np.uint8) * 128
        score = compute_frame_difference_score(a, a.copy())
        assert score == 0.0

    def test_completely_different(self):
        a = np.zeros((10, 10, 3), dtype=np.uint8)
        b = np.ones((10, 10, 3), dtype=np.uint8) * 255
        score = compute_frame_difference_score(a, b)
        assert abs(score - 1.0) < 0.01

    def test_none_frame_returns_1(self):
        a = np.zeros((10, 10, 3), dtype=np.uint8)
        assert compute_frame_difference_score(None, a) == 1.0
        assert compute_frame_difference_score(a, None) == 1.0
        assert compute_frame_difference_score(None, None) == 1.0

    def test_different_shapes_returns_1(self):
        a = np.zeros((10, 10, 3), dtype=np.uint8)
        b = np.zeros((20, 20, 3), dtype=np.uint8)
        assert compute_frame_difference_score(a, b) == 1.0

    def test_partial_difference(self):
        a = np.zeros((10, 10, 3), dtype=np.uint8)
        b = np.zeros((10, 10, 3), dtype=np.uint8)
        b[0:5, :, :] = 255
        score = compute_frame_difference_score(a, b)
        assert 0.0 < score < 1.0


# ==================== apply_similarity_interpolation ====================

class TestApplySimilarityInterpolation:
    def test_disabled_returns_input(self):
        frames = [np.zeros((5, 5, 3), dtype=np.uint8)]
        result = apply_similarity_interpolation(frames, enabled=False)
        assert result is frames

    def test_none_returns_none(self):
        result = apply_similarity_interpolation(None)
        assert result is None

    def test_single_frame_returns_same(self):
        frames = [np.zeros((5, 5, 3), dtype=np.uint8)]
        result = apply_similarity_interpolation(frames)
        assert result is frames

    def test_identical_frames_no_interpolation(self):
        f = np.ones((5, 5, 3), dtype=np.uint8) * 128
        frames = [f.copy(), f.copy()]
        result = apply_similarity_interpolation(frames, max_extra_frames=5, min_diff=0.01, max_diff=0.08)
        # Identical -> diff=0 -> no extra frames, just original 2
        assert len(result) == 2

    def test_different_frames_adds_interpolation(self):
        a = np.zeros((5, 5, 3), dtype=np.uint8)
        b = np.ones((5, 5, 3), dtype=np.uint8) * 255
        frames = [a, b]
        result = apply_similarity_interpolation(frames, max_extra_frames=3, min_diff=0.0, max_diff=0.5)
        # Should have more than 2 frames due to interpolation
        assert len(result) > 2

    def test_zero_max_extra_returns_same(self):
        a = np.zeros((5, 5, 3), dtype=np.uint8)
        b = np.ones((5, 5, 3), dtype=np.uint8) * 255
        frames = [a, b]
        result = apply_similarity_interpolation(frames, max_extra_frames=0)
        assert result is frames


# ==================== TkinterConsole ====================

class TestTkinterConsole:
    def test_write_calls_callback(self):
        cb = MagicMock()
        console = TkinterConsole(cb)
        console.write("hello")
        cb.assert_called_once_with("hello")

    def test_write_empty_ignored(self):
        cb = MagicMock()
        console = TkinterConsole(cb)
        console.write("   ")
        cb.assert_not_called()

    def test_flush_no_error(self):
        cb = MagicMock()
        console = TkinterConsole(cb)
        console.flush()  # Should not raise


# ==================== Constants ====================

class TestConstants:
    def test_first_frame_hold_time(self):
        assert FIRST_FRAME_HOLD_TIME == 9

    def test_last_frame_hold_time(self):
        assert LAST_FRAME_HOLD_TIME == 35

    def test_gif_speed(self):
        assert GIF_SPEED == 130

    def test_webm_frame_rate(self):
        assert WEBM_FRAME_RATE == 5

    def test_jsx_filename(self):
        assert PHOTOSHOP_EXPORT_JSX == "video_psd_to_timelapse_export.jsx"


# ==================== images_are_similar (numpy MSE) ====================

class TestImagesAreSimilar:
    def test_identical_images_similar(self):
        img = Image.new("RGB", (10, 10), (128, 128, 128))
        assert images_are_similar(img, img.copy()) is True

    def test_completely_different_not_similar(self):
        img1 = Image.new("RGB", (10, 10), (0, 0, 0))
        img2 = Image.new("RGB", (10, 10), (255, 255, 255))
        assert images_are_similar(img1, img2) is False

    def test_different_sizes_not_similar(self):
        img1 = Image.new("RGB", (10, 10), (0, 0, 0))
        img2 = Image.new("RGB", (20, 20), (0, 0, 0))
        assert images_are_similar(img1, img2) is False

    def test_threshold_controls_sensitivity(self):
        img1 = Image.new("RGB", (10, 10), (100, 100, 100))
        img2 = Image.new("RGB", (10, 10), (101, 101, 101))
        # MSE = 1, so threshold=2 -> similar, threshold=0.5 -> not similar
        assert images_are_similar(img1, img2, threshold=2) is True
        assert images_are_similar(img1, img2, threshold=0.5) is False

    def test_rgba_input_handled(self):
        img1 = Image.new("RGBA", (10, 10), (128, 128, 128, 255))
        img2 = Image.new("RGBA", (10, 10), (128, 128, 128, 0))
        # Both convert to RGB first, so alpha difference is ignored
        assert images_are_similar(img1, img2) is True


# ==================== Module Metadata ====================

class TestModuleMetadata:
    def test_version_in_docstring(self):
        import tools.video_psd_to_timelapse_anim as mod
        assert "VERSION::" in mod.__doc__

    def test_status_in_docstring(self):
        import tools.video_psd_to_timelapse_anim as mod
        assert "STATUS::" in mod.__doc__
