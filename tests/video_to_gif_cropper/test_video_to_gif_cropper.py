"""
Tests for video_to_gif_cropper.py:
- Constants (VIDEO_EXTENSIONS, DEFAULT_*)
- _compute_diff logic (extracted)
- apply_crop logic (extracted)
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

# Mock tkinter before import
_mock_tk = types.ModuleType('tkinter')
_mock_tk.Tk = MagicMock(return_value=MagicMock())
_mock_tk.Canvas = MagicMock(return_value=MagicMock())
_mock_tk.DoubleVar = MagicMock(return_value=MagicMock())
_mock_tk.IntVar = MagicMock(return_value=MagicMock())
_mock_tk.BooleanVar = MagicMock(return_value=MagicMock())
_mock_tk.StringVar = MagicMock(return_value=MagicMock())
_mock_tk.TOP = "top"
_mock_tk.BOTTOM = "bottom"
_mock_tk.LEFT = "left"
_mock_tk.RIGHT = "right"
_mock_tk.BOTH = "both"
_mock_tk.X = "x"
_mock_tk.NW = "nw"
_mock_tk.W = "w"
_mock_tk.END = "end"
_mock_tk.__all__ = list(vars(_mock_tk).keys())
sys.modules['tkinter'] = _mock_tk
sys.modules['tkinter.ttk'] = MagicMock()
sys.modules['tkinter.filedialog'] = MagicMock()
sys.modules.setdefault('PIL.ImageTk', MagicMock())

from tools.video_to_gif_cropper import (
    VIDEO_EXTENSIONS,
    DEFAULT_THRESHOLD,
    DEFAULT_DELAY_MS,
    DEFAULT_FIRST_DELAY_MS,
    DEFAULT_LAST_DELAY_MS,
    DEFAULT_GIF_COLORS,
    DEFAULT_GIF_OPTIMIZE,
    DEFAULT_GIF_DITHER,
    DEFAULT_WEBP_QUALITY,
    DEFAULT_WEBP_LOSSLESS,
)


# ---- Extracted pure logic for testing ----

def compute_diff(img_a, img_b):
    """Extracted from VideoToGifCropper._compute_diff."""
    import cv2
    if img_a is None or img_b is None:
        return 1.0
    a = cv2.cvtColor(img_a, cv2.COLOR_BGR2GRAY)
    b = cv2.cvtColor(img_b, cv2.COLOR_BGR2GRAY)
    target = (96, 96)
    a = cv2.resize(a, target, interpolation=cv2.INTER_AREA)
    b = cv2.resize(b, target, interpolation=cv2.INTER_AREA)
    a = a.astype(np.float32) / 255.0
    b = b.astype(np.float32) / 255.0
    diff = np.abs(a - b).mean()
    return float(diff)


def apply_crop(frame, crop_rect):
    """Extracted from VideoToGifCropper.apply_crop."""
    if crop_rect is None:
        return frame
    x0, y0, x1, y1 = crop_rect
    x0 = max(0, min(frame.shape[1] - 1, x0))
    x1 = max(1, min(frame.shape[1], x1))
    y0 = max(0, min(frame.shape[0] - 1, y0))
    y1 = max(1, min(frame.shape[0], y1))
    if x1 <= x0 + 1 or y1 <= y0 + 1:
        return frame
    return frame[y0:y1, x0:x1]


# ==================== Constants ====================

class TestConstants:
    def test_video_extensions(self):
        assert ".mp4" in VIDEO_EXTENSIONS
        assert ".avi" in VIDEO_EXTENSIONS
        assert ".mov" in VIDEO_EXTENSIONS
        assert ".mkv" in VIDEO_EXTENSIONS
        assert ".webm" in VIDEO_EXTENSIONS

    def test_default_threshold(self):
        assert DEFAULT_THRESHOLD == 0.002

    def test_default_delay_ms(self):
        assert DEFAULT_DELAY_MS == 33

    def test_default_first_delay_ms(self):
        assert DEFAULT_FIRST_DELAY_MS == 0

    def test_default_last_delay_ms(self):
        assert DEFAULT_LAST_DELAY_MS == 0

    def test_default_gif_colors(self):
        assert DEFAULT_GIF_COLORS == 256

    def test_default_gif_optimize(self):
        assert DEFAULT_GIF_OPTIMIZE is False

    def test_default_gif_dither(self):
        assert DEFAULT_GIF_DITHER is False

    def test_default_webp_quality(self):
        assert DEFAULT_WEBP_QUALITY == 95

    def test_default_webp_lossless(self):
        assert DEFAULT_WEBP_LOSSLESS is True


# ==================== compute_diff ====================

class TestComputeDiff:
    def test_identical_frames(self):
        a = np.ones((100, 100, 3), dtype=np.uint8) * 128
        assert compute_diff(a, a.copy()) == 0.0

    def test_completely_different(self):
        a = np.zeros((100, 100, 3), dtype=np.uint8)
        b = np.ones((100, 100, 3), dtype=np.uint8) * 255
        score = compute_diff(a, b)
        assert abs(score - 1.0) < 0.01

    def test_none_returns_1(self):
        a = np.zeros((10, 10, 3), dtype=np.uint8)
        assert compute_diff(None, a) == 1.0
        assert compute_diff(a, None) == 1.0

    def test_partial_difference(self):
        a = np.zeros((100, 100, 3), dtype=np.uint8)
        b = np.zeros((100, 100, 3), dtype=np.uint8)
        b[0:50, :, :] = 255
        score = compute_diff(a, b)
        assert 0.0 < score < 1.0


# ==================== apply_crop ====================

class TestApplyCrop:
    def test_no_crop_returns_full(self):
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        result = apply_crop(frame, None)
        assert result.shape == frame.shape

    def test_valid_crop(self):
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        result = apply_crop(frame, (10, 20, 50, 80))
        assert result.shape == (60, 40, 3)

    def test_crop_clamps_to_frame(self):
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        result = apply_crop(frame, (0, 0, 300, 150))
        assert result.shape[0] <= 100
        assert result.shape[1] <= 200

    def test_tiny_crop_returns_full(self):
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        # Too small a crop region
        result = apply_crop(frame, (50, 50, 51, 51))
        assert result.shape == frame.shape
