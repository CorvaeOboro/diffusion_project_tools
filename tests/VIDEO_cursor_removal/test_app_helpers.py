"""
Tests for VideoCursorRemovalApp helper methods that are pure logic:
_iou, _compute_orientation_bin, _frame_descriptor, _scene_similarity.

These methods only use ``self`` for dispatch — they don't depend on UI state —
so we call them as unbound methods with a dummy object.
"""
import pytest
import numpy as np
import cv2
from types import SimpleNamespace
from tools.VIDEO_cursor_removal import VideoCursorRemovalApp


# Reusable dummy that stands in for ``self`` (none of these helpers read self)
_DUMMY = SimpleNamespace()


# -----------------------------------------------------------------------
# _iou
# -----------------------------------------------------------------------
class TestIOU:
    """Intersection-over-union for (x, y, w, h) bboxes."""

    def test_identical_boxes(self):
        iou = VideoCursorRemovalApp._iou(_DUMMY, (10, 10, 50, 50), (10, 10, 50, 50))
        assert iou == pytest.approx(1.0)

    def test_no_overlap(self):
        iou = VideoCursorRemovalApp._iou(_DUMMY, (0, 0, 10, 10), (20, 20, 10, 10))
        assert iou == pytest.approx(0.0)

    def test_partial_overlap(self):
        # Box A: (0,0)-(10,10), Box B: (5,5)-(15,15)
        # Intersection: (5,5)-(10,10) = 5*5 = 25
        # Union: 100 + 100 - 25 = 175
        iou = VideoCursorRemovalApp._iou(_DUMMY, (0, 0, 10, 10), (5, 5, 10, 10))
        assert iou == pytest.approx(25.0 / 175.0)

    def test_one_inside_other(self):
        # Small box entirely inside large box
        # Intersection = small area = 4
        # Union = 100 + 4 - 4 = 100
        iou = VideoCursorRemovalApp._iou(_DUMMY, (0, 0, 10, 10), (3, 3, 2, 2))
        assert iou == pytest.approx(4.0 / 100.0)

    def test_zero_area_box(self):
        iou = VideoCursorRemovalApp._iou(_DUMMY, (0, 0, 0, 0), (0, 0, 10, 10))
        assert iou == pytest.approx(0.0)

    def test_touching_edges(self):
        # Adjacent boxes share an edge but no area
        iou = VideoCursorRemovalApp._iou(_DUMMY, (0, 0, 10, 10), (10, 0, 10, 10))
        assert iou == pytest.approx(0.0)

    def test_symmetric(self):
        a = (5, 10, 20, 30)
        b = (15, 20, 25, 35)
        assert VideoCursorRemovalApp._iou(_DUMMY, a, b) == pytest.approx(
            VideoCursorRemovalApp._iou(_DUMMY, b, a)
        )


# -----------------------------------------------------------------------
# _compute_orientation_bin
# -----------------------------------------------------------------------
class TestComputeOrientationBin:
    """Orientation binning via PCA on Canny edges."""

    def _make_line_image(self, angle_deg: float, size: int = 64) -> np.ndarray:
        """Draw a bright line at *angle_deg* on a black BGR image."""
        img = np.zeros((size, size, 3), dtype=np.uint8)
        cx, cy = size // 2, size // 2
        length = size // 3
        dx = int(length * np.cos(np.radians(angle_deg)))
        dy = int(length * np.sin(np.radians(angle_deg)))
        cv2.line(img, (cx - dx, cy - dy), (cx + dx, cy + dy), (255, 255, 255), 3)
        return img

    def test_horizontal_line_returns_right(self):
        img = self._make_line_image(0)
        result = VideoCursorRemovalApp._compute_orientation_bin(_DUMMY, img)
        assert result in ('right', 'left')  # PCA axis may flip

    def test_vertical_line_returns_left_or_up(self):
        img = self._make_line_image(90)
        result = VideoCursorRemovalApp._compute_orientation_bin(_DUMMY, img)
        assert result in ('left', 'up', 'down')  # near 90 deg

    def test_sparse_edges_default_right(self):
        # Nearly blank image — fewer than 50 edge points
        img = np.zeros((32, 32, 3), dtype=np.uint8)
        img[16, 16] = (255, 255, 255)  # single pixel
        result = VideoCursorRemovalApp._compute_orientation_bin(_DUMMY, img)
        assert result == 'right'  # default fallback

    def test_returns_valid_bin(self):
        img = self._make_line_image(45)
        result = VideoCursorRemovalApp._compute_orientation_bin(_DUMMY, img)
        assert result in ('right', 'down', 'left', 'up')


# -----------------------------------------------------------------------
# _frame_descriptor / _scene_similarity
# -----------------------------------------------------------------------
class TestSceneSimilarity:
    """Scene similarity via downscaled grayscale + HSV histogram."""

    def test_identical_frames_high_similarity(self):
        frame = np.random.randint(50, 200, (100, 200, 3), dtype=np.uint8)
        desc = VideoCursorRemovalApp._frame_descriptor(_DUMMY, frame)
        sim = VideoCursorRemovalApp._scene_similarity(_DUMMY, desc, desc)
        assert sim >= 0.95

    def test_different_frames_low_similarity(self):
        frame_a = np.zeros((100, 200, 3), dtype=np.uint8)
        frame_b = np.full((100, 200, 3), 255, dtype=np.uint8)
        desc_a = VideoCursorRemovalApp._frame_descriptor(_DUMMY, frame_a)
        desc_b = VideoCursorRemovalApp._frame_descriptor(_DUMMY, frame_b)
        sim = VideoCursorRemovalApp._scene_similarity(_DUMMY, desc_a, desc_b)
        assert sim < 0.75  # uniform colors still partially correlate via grayscale score

    def test_similarity_range_zero_to_one(self):
        frame = np.random.randint(0, 255, (80, 160, 3), dtype=np.uint8)
        desc = VideoCursorRemovalApp._frame_descriptor(_DUMMY, frame)
        sim = VideoCursorRemovalApp._scene_similarity(_DUMMY, desc, desc)
        assert 0.0 <= sim <= 1.0

    def test_slightly_noisy_frame_similar(self):
        base = np.full((100, 200, 3), 128, dtype=np.uint8)
        noisy = base.copy()
        noise = np.random.randint(-10, 10, base.shape, dtype=np.int16)
        noisy = np.clip(base.astype(np.int16) + noise, 0, 255).astype(np.uint8)
        desc_base = VideoCursorRemovalApp._frame_descriptor(_DUMMY, base)
        desc_noisy = VideoCursorRemovalApp._frame_descriptor(_DUMMY, noisy)
        sim = VideoCursorRemovalApp._scene_similarity(_DUMMY, desc_base, desc_noisy)
        assert sim > 0.5  # uniform-color frames have limited histogram variation

    def test_descriptor_returns_tuple_of_two_arrays(self):
        frame = np.zeros((64, 64, 3), dtype=np.uint8)
        desc = VideoCursorRemovalApp._frame_descriptor(_DUMMY, frame)
        assert isinstance(desc, tuple)
        assert len(desc) == 2
        assert isinstance(desc[0], np.ndarray)  # grayscale
        assert isinstance(desc[1], np.ndarray)  # histogram
