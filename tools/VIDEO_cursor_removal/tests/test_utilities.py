"""
Tests for pure utility functions: create_mask_from_bbox, draw_bbox, imread_grayscale, inpaint_frame.
"""
import os
import pytest
import numpy as np
import cv2
from VIDEO_cursor_removal import (
    create_mask_from_bbox,
    draw_bbox,
    imread_grayscale,
    inpaint_frame,
)


# -----------------------------------------------------------------------
# create_mask_from_bbox
# -----------------------------------------------------------------------
class TestCreateMaskFromBbox:
    def test_basic_shape(self):
        mask = create_mask_from_bbox((100, 200), (10, 10, 30, 30), dilation=0)
        assert mask.shape == (100, 200)
        assert mask.dtype == np.uint8

    def test_bbox_region_filled(self):
        mask = create_mask_from_bbox((100, 200), (50, 25, 40, 30), dilation=0)
        # Center of bbox should be white
        assert mask[40, 70] == 255
        # Outside bbox should be black
        assert mask[0, 0] == 0
        assert mask[99, 199] == 0

    def test_entire_bbox_filled_no_dilation(self):
        mask = create_mask_from_bbox((50, 50), (10, 10, 20, 20), dilation=0)
        roi = mask[10:30, 10:30]
        assert np.all(roi == 255), "Entire bbox region should be 255"
        # Outside should be zero
        assert mask[0, 0] == 0
        assert mask[49, 49] == 0

    def test_dilation_expands_mask(self):
        mask_no_dil = create_mask_from_bbox((100, 100), (40, 40, 20, 20), dilation=0)
        mask_dil = create_mask_from_bbox((100, 100), (40, 40, 20, 20), dilation=7)
        # Dilated mask should have more non-zero pixels
        assert np.count_nonzero(mask_dil) > np.count_nonzero(mask_no_dil)

    def test_bbox_at_origin(self):
        mask = create_mask_from_bbox((50, 50), (0, 0, 10, 10), dilation=0)
        assert mask[0, 0] == 255
        assert mask[9, 9] == 255
        assert mask[10, 10] == 0

    def test_bbox_clamped_to_frame(self):
        """Bbox extending beyond frame edges should be clamped, not crash."""
        mask = create_mask_from_bbox((50, 50), (40, 40, 30, 30), dilation=0)
        assert mask.shape == (50, 50)
        assert mask[45, 45] == 255  # inside clamped region

    def test_negative_bbox_coords(self):
        """Negative bbox coordinates should be clamped to 0."""
        mask = create_mask_from_bbox((50, 50), (-5, -5, 20, 20), dilation=0)
        assert mask.shape == (50, 50)
        assert mask[0, 0] == 255  # clamped origin
        assert mask[14, 14] == 255  # inside the valid part

    def test_zero_dilation(self):
        mask = create_mask_from_bbox((30, 30), (5, 5, 10, 10), dilation=0)
        # No dilation - boundary pixels should be exact
        assert mask[5, 5] == 255
        assert mask[14, 14] == 255
        assert mask[4, 5] == 0  # just outside top edge

    def test_all_black_when_bbox_outside_frame(self):
        """Bbox entirely outside the frame should produce an all-black mask."""
        mask = create_mask_from_bbox((50, 50), (100, 100, 10, 10), dilation=0)
        assert np.count_nonzero(mask) == 0


# -----------------------------------------------------------------------
# draw_bbox
# -----------------------------------------------------------------------
class TestDrawBbox:
    def test_draws_rectangle(self, sample_bgr_frame):
        vis = sample_bgr_frame.copy()
        draw_bbox(vis, (10, 10, 30, 30), color=(0, 255, 0))
        # The rectangle border should have green pixels
        assert tuple(vis[10, 10]) == (0, 255, 0)

    def test_with_label(self, sample_bgr_frame):
        """Should not crash when label is provided."""
        vis = sample_bgr_frame.copy()
        draw_bbox(vis, (10, 20, 30, 30), color=(255, 0, 0), label="TEST 0.95")
        # Just verify it didn't crash; visual correctness is hard to assert

    def test_without_label(self, sample_bgr_frame):
        vis = sample_bgr_frame.copy()
        draw_bbox(vis, (5, 5, 20, 20))
        # Default color is green
        assert vis[5, 5][1] == 255


# -----------------------------------------------------------------------
# imread_grayscale
# -----------------------------------------------------------------------
class TestImreadGrayscale:
    def test_reads_valid_image(self, sample_png):
        img = imread_grayscale(sample_png)
        assert img is not None
        assert img.ndim == 2  # grayscale
        assert img.shape == (10, 10)

    def test_returns_none_for_missing_file(self):
        img = imread_grayscale("/nonexistent/path/image.png")
        assert img is None

    def test_returns_none_for_non_image_file(self, tmp_dir):
        txt_path = os.path.join(str(tmp_dir), "not_an_image.txt")
        with open(txt_path, 'w') as f:
            f.write("hello")
        img = imread_grayscale(txt_path)
        assert img is None


# -----------------------------------------------------------------------
# inpaint_frame
# -----------------------------------------------------------------------
class TestInpaintFrame:
    def test_telea_method(self):
        frame = np.zeros((50, 50, 3), dtype=np.uint8)
        frame[20:30, 20:30] = (0, 0, 255)  # red square
        mask = np.zeros((50, 50), dtype=np.uint8)
        mask[20:30, 20:30] = 255
        result = inpaint_frame(frame, mask, inpaint_method="telea", inpaint_radius=3)
        assert result.shape == frame.shape
        # Inpainted region should no longer be pure red
        assert not np.array_equal(result[25, 25], [0, 0, 255])

    def test_ns_method(self):
        frame = np.full((30, 30, 3), 128, dtype=np.uint8)
        mask = np.zeros((30, 30), dtype=np.uint8)
        mask[10:20, 10:20] = 255
        result = inpaint_frame(frame, mask, inpaint_method="ns", inpaint_radius=5)
        assert result.shape == frame.shape

    def test_empty_mask_returns_original(self):
        frame = np.random.randint(0, 255, (40, 40, 3), dtype=np.uint8)
        mask = np.zeros((40, 40), dtype=np.uint8)
        result = inpaint_frame(frame, mask)
        np.testing.assert_array_equal(result, frame)
