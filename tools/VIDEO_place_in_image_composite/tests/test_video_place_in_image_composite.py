"""
Tests for video_place_in_image_composite.py:
- VideoCompositor initialization and callbacks
- auto_crop_frame logic
- export_animation precondition checks
"""
import os
import sys
import types
import pytest
import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock, patch

# Mock tkinter before import
_mock_tk = types.ModuleType('tkinter')
_mock_tk.Tk = MagicMock(return_value=MagicMock())
_mock_tk.Label = MagicMock(return_value=MagicMock())
_mock_tk.Entry = MagicMock(return_value=MagicMock())
_mock_tk.Button = MagicMock(return_value=MagicMock())
_mock_tk.Canvas = MagicMock(return_value=MagicMock())
_mock_tk.Text = MagicMock(return_value=MagicMock())
_mock_tk.Checkbutton = MagicMock(return_value=MagicMock())
_mock_tk.StringVar = MagicMock(return_value=MagicMock())
_mock_tk.BooleanVar = MagicMock(return_value=MagicMock())
_mock_tk.DoubleVar = MagicMock(return_value=MagicMock())
_mock_tk.END = "end"
_mock_tk.CENTER = "center"
_mock_tk.NORMAL = "normal"
_mock_tk.DISABLED = "disabled"
_mock_tk.__all__ = list(vars(_mock_tk).keys())
sys.modules['tkinter'] = _mock_tk
sys.modules['tkinter.filedialog'] = MagicMock()
sys.modules['tkinter.ttk'] = MagicMock()

# Mock PIL.ImageTk (needs display)
sys.modules.setdefault('PIL.ImageTk', MagicMock())

from tools.video_place_in_image_composite import VideoCompositor


# ==================== VideoCompositor init ====================

class TestVideoCompositorInit:
    def test_initial_state(self):
        vc = VideoCompositor()
        assert vc.input_image_cv is None
        assert vc.input_image_pil is None
        assert vc.first_frame_cv is None
        assert vc.bounding_box is None
        assert vc.homography is None
        assert vc.video_crop_box is None

    def test_set_callbacks(self):
        vc = VideoCompositor()
        cb1 = MagicMock()
        cb2 = MagicMock()
        vc.set_callbacks(progress_callback=cb1, refinement_complete_callback=cb2)
        assert vc.progress_callback is cb1
        assert vc.refinement_complete_callback is cb2

    def test_set_callbacks_none(self):
        vc = VideoCompositor()
        vc.set_callbacks()
        assert vc.progress_callback is None
        assert vc.refinement_complete_callback is None


# ==================== auto_crop_frame ====================

class TestAutoCropFrame:
    def test_all_black_returns_full(self):
        vc = VideoCompositor()
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        cropped, box = vc.auto_crop_frame(frame)
        # All black -> findNonZero returns None -> returns full frame
        assert cropped.shape == frame.shape
        assert box == (0, 0, 200, 100)

    def test_content_region(self):
        vc = VideoCompositor()
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        # Place white block at (50,20) size 30x40
        frame[20:60, 50:80] = 255
        cropped, box = vc.auto_crop_frame(frame)
        x, y, w, h = box
        assert x == 50
        assert y == 20
        assert w == 30
        assert h == 40
        assert cropped.shape == (40, 30, 3)

    def test_full_white_returns_full(self):
        vc = VideoCompositor()
        frame = np.ones((50, 80, 3), dtype=np.uint8) * 255
        cropped, box = vc.auto_crop_frame(frame)
        assert box == (0, 0, 80, 50)


# ==================== load_image ====================

class TestLoadImage:
    def test_invalid_path_raises(self):
        vc = VideoCompositor()
        with pytest.raises(ValueError, match="Invalid image path"):
            vc.load_image("/nonexistent/path.png")

    def test_load_resets_state(self, tmp_path):
        vc = VideoCompositor()
        # Create a minimal valid image file
        import cv2
        img = np.zeros((10, 10, 3), dtype=np.uint8)
        img_path = str(tmp_path / "test.png")
        cv2.imwrite(img_path, img)
        pil_img, shape = vc.load_image(img_path)
        assert vc.bounding_box is None
        assert vc.homography is None
        assert vc.input_image_cv is not None
        assert shape == (10, 10)


# ==================== export_animation preconditions ====================

class TestExportAnimationPreconditions:
    def test_no_homography_raises(self):
        vc = VideoCompositor()
        vc.input_image_cv = np.zeros((10, 10, 3), dtype=np.uint8)
        with pytest.raises(ValueError, match="No homography"):
            vc.export_animation("video.mp4", "out.webp")

    def test_no_image_raises(self):
        vc = VideoCompositor()
        vc.homography = np.eye(3, dtype=np.float32)
        with pytest.raises(ValueError, match="load an image"):
            vc.export_animation("video.mp4", "out.webp")


# ==================== find_match preconditions ====================

class TestFindMatchPreconditions:
    def test_no_image_raises(self):
        vc = VideoCompositor()
        with pytest.raises(ValueError, match="load an image"):
            vc.find_match("video.mp4")
