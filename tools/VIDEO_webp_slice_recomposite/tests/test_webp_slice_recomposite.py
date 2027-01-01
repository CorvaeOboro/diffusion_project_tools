"""
Tests for VIDEO_webp_slice_recomposite.py pure slice-engine functions:
- norm_rect clamp/normalize
- collapse_band resolution (1-rect and 2-marker forms)
- in-place ops (erase / move / copy)
- local + full-span collapse geometry
- compute_output_size
- ops serialization round-trip
"""
import sys
import types
import pytest
import numpy as np
from unittest.mock import MagicMock

# Mock tkinter before import (headless safety; also avoids needing a display)
_mock_tk = types.ModuleType('tkinter')
for _name in ('Tk', 'Canvas', 'Listbox', 'DoubleVar', 'IntVar', 'BooleanVar', 'StringVar'):
    setattr(_mock_tk, _name, MagicMock())
for _name in ('TOP', 'BOTTOM', 'LEFT', 'RIGHT', 'BOTH', 'X', 'Y', 'NW', 'W', 'END', 'LAST'):
    setattr(_mock_tk, _name, _name.lower())
sys.modules.setdefault('tkinter', _mock_tk)
sys.modules.setdefault('tkinter.ttk', MagicMock())
sys.modules.setdefault('tkinter.filedialog', MagicMock())
sys.modules.setdefault('PIL.ImageTk', MagicMock())

from VIDEO_webp_slice_recomposite import (
    norm_rect,
    expand_rect_to_full_span,
    collapse_band,
    collapse_is_full_span,
    apply_inplace_op,
    apply_local_collapse,
    process_frame_rgba,
    compute_output_size,
    serialize_ops,
    deserialize_ops,
    OP_KIND_MOVE,
    OP_KIND_COPY,
    OP_KIND_ERASE,
    OP_KIND_COLLAPSE,
)

FILL = (0, 0, 0, 255)


def make_frame(h=10, w=10):
    """Distinct pixel value per row/col so cuts and moves are detectable."""
    img = np.zeros((h, w, 4), dtype=np.uint8)
    for y in range(h):
        img[y, :, 0] = y          # R = row index
    for x in range(w):
        img[:, x, 1] = x          # G = col index
    img[..., 3] = 255
    return img


# ---------------- norm_rect ----------------

def test_norm_rect_sorts_and_clamps():
    assert norm_rect((8, 9, 2, 1), 10, 10) == (2, 1, 8, 9)

def test_norm_rect_clamps_to_frame():
    assert norm_rect((-5, -5, 20, 20), 10, 10) == (0, 0, 10, 10)

def test_norm_rect_degenerate_returns_none():
    assert norm_rect((3, 3, 3, 8), 10, 10) is None
    assert norm_rect((3, 3, 8, 3), 10, 10) is None


# ---------------- expand_rect_to_full_span ----------------

def test_expand_full_width():
    assert expand_rect_to_full_span((5, 3, 20, 7), "x", 30, 30) == (0, 3, 30, 7)

def test_expand_full_height():
    assert expand_rect_to_full_span((5, 3, 20, 7), "y", 30, 30) == (5, 0, 20, 30)


# ---------------- collapse_band ----------------

def test_collapse_band_single_rect_vertical():
    op = {"kind": OP_KIND_COLLAPSE, "axis": "v", "rects": [(0, 3, 10, 6)], "direction": "up"}
    assert collapse_band(op, 10, 10) == ("v", 3, 6, 0, 10)

def test_collapse_band_two_markers_vertical():
    # upper marker bottom=3, lower marker top=7 -> band rows [3,7)
    op = {"kind": OP_KIND_COLLAPSE, "axis": "v",
          "rects": [(0, 0, 10, 3), (0, 7, 10, 10)], "direction": "up"}
    assert collapse_band(op, 10, 10) == ("v", 3, 7, 0, 10)

def test_collapse_band_two_markers_drawn_reversed():
    # Same markers drawn lower-first still resolve to the same band
    op = {"kind": OP_KIND_COLLAPSE, "axis": "v",
          "rects": [(0, 7, 10, 10), (0, 0, 10, 3)], "direction": "up"}
    assert collapse_band(op, 10, 10) == ("v", 3, 7, 0, 10)

def test_collapse_band_overlapping_markers_invalid():
    op = {"kind": OP_KIND_COLLAPSE, "axis": "v",
          "rects": [(0, 0, 10, 6), (0, 4, 10, 10)], "direction": "up"}
    assert collapse_band(op, 10, 10) is None

def test_collapse_band_horizontal():
    op = {"kind": OP_KIND_COLLAPSE, "axis": "h",
          "rects": [(0, 0, 4, 10), (8, 0, 10, 10)], "direction": "left"}
    assert collapse_band(op, 10, 10) == ("h", 4, 8, 0, 10)


# ---------------- full-span detection ----------------

def test_full_span_true():
    assert collapse_is_full_span(("v", 3, 6, 0, 10), 10, 10) is True

def test_full_span_false():
    # cols [10,20) of a 30-wide frame is clearly a partial span
    assert collapse_is_full_span(("v", 3, 6, 10, 20), 30, 30) is False

def test_full_span_tolerance():
    # 2px inside the edge still counts as full-span (drawn slightly inside)
    assert collapse_is_full_span(("v", 3, 6, 1, 511), 512, 512) is True


# ---------------- in-place ops ----------------

def test_erase_fills_rect():
    img = make_frame()
    apply_inplace_op(img, {"kind": OP_KIND_ERASE, "rects": [(2, 2, 5, 5)]}, FILL)
    assert (img[2:5, 2:5] == np.array(FILL, dtype=np.uint8)).all()
    assert img[0, 0, 0] == 0  # outside untouched (row 0 -> R=0 anyway)
    assert img[9, 9, 0] == 9  # outside untouched

def test_move_relocates_patch_and_fills_source():
    img = make_frame()
    apply_inplace_op(img, {"kind": OP_KIND_MOVE, "rects": [(0, 0, 2, 2)], "offset": (3, 3)}, FILL)
    # source cleared
    assert (img[0:2, 0:2] == np.array(FILL, dtype=np.uint8)).all()
    # patch landed at +3,+3 (pixel that was row0/col0 -> R=0,G=0)
    assert img[3, 3, 0] == 0 and img[3, 3, 1] == 0
    assert img[4, 4, 0] == 1 and img[4, 4, 1] == 1

def test_copy_leaves_source():
    img = make_frame()
    src = img[0:2, 0:2].copy()
    apply_inplace_op(img, {"kind": OP_KIND_COPY, "rects": [(0, 0, 2, 2)], "offset": (3, 3)}, FILL)
    assert (img[0:2, 0:2] == src).all()
    assert img[3, 3, 0] == 0 and img[3, 3, 1] == 0

def test_move_clips_offcanvas_destination():
    img = make_frame()
    apply_inplace_op(img, {"kind": OP_KIND_MOVE, "rects": [(0, 0, 3, 3)], "offset": (8, 8)}, FILL)
    # only the bottom-right 1x1 of the 3x3 patch fits at +8,+8
    assert img[9, 9, 0] == 1 and img[9, 9, 1] == 1


# ---------------- local collapse ----------------

def test_local_collapse_v_shifts_columns_up():
    img = make_frame()
    band = ("v", 3, 6, 2, 8)  # remove rows 3-5 within cols 2..7
    apply_local_collapse(img, band, "up", FILL)
    # row 3 within cols 2..7 now holds old row 6
    assert (img[3, 2:8, 0] == 6).all()
    # columns outside the range are untouched
    assert img[3, 0, 0] == 3
    # vacated bottom rows filled
    assert (img[7:10, 2:8] == np.array(FILL, dtype=np.uint8)).all()

def test_local_collapse_v_down():
    img = make_frame()
    band = ("v", 3, 6, 2, 8)
    apply_local_collapse(img, band, "down", FILL)
    # rows above slide down: old row 2 lands at row 5
    assert (img[5, 2:8, 0] == 2).all()
    # gap at top of the column range
    assert (img[0:3, 2:8] == np.array(FILL, dtype=np.uint8)).all()

def test_local_collapse_h_left():
    img = make_frame()
    band = ("h", 3, 6, 2, 8)  # remove cols 3-5 within rows 2..7
    apply_local_collapse(img, band, "left", FILL)
    # col 3 within rows 2..7 now holds old col 6
    assert (img[2:8, 3, 1] == 6).all()
    assert img[0, 3, 1] == 3  # rows outside range untouched
    assert (img[2:8, 7:10] == np.array(FILL, dtype=np.uint8)).all()


# ---------------- full pipeline ----------------

def test_full_collapse_shrinks_height():
    img = make_frame(10, 10)
    ops = [{"kind": OP_KIND_COLLAPSE, "axis": "v", "enabled": True,
            "rects": [(0, 0, 10, 3), (0, 7, 10, 10)], "direction": "up"}]
    out = process_frame_rgba(img, ops, FILL)
    assert out.shape == (6, 10, 4)
    # rows 0-2 kept, then rows 7-9 moved up
    assert (out[3, :, 0] == 7).all()
    assert (out[5, :, 0] == 9).all()

def test_full_collapse_shrinks_width():
    img = make_frame(10, 10)
    ops = [{"kind": OP_KIND_COLLAPSE, "axis": "h", "enabled": True,
            "rects": [(2, 0, 8, 10)], "direction": "left"}]
    out = process_frame_rgba(img, ops, FILL)
    assert out.shape == (10, 4, 4)
    assert (out[:, 2, 1] == 8).all()

def test_disabled_op_skipped():
    img = make_frame()
    ops = [{"kind": OP_KIND_ERASE, "enabled": False, "rects": [(0, 0, 5, 5)]}]
    out = process_frame_rgba(img, ops, FILL)
    assert (out == img).all()

def test_overlapping_bands_merged():
    img = make_frame(10, 10)
    ops = [
        {"kind": OP_KIND_COLLAPSE, "axis": "v", "enabled": True,
         "rects": [(0, 2, 10, 5)], "direction": "up"},
        {"kind": OP_KIND_COLLAPSE, "axis": "v", "enabled": True,
         "rects": [(0, 4, 10, 7)], "direction": "up"},
    ]
    out = process_frame_rgba(img, ops, FILL)
    # merged band = rows 2-6 removed -> 5 rows remain
    assert out.shape == (5, 10, 4)
    assert (out[2, :, 0] == 7).all()

def test_inplace_then_collapse_composes():
    img = make_frame(10, 10)
    ops = [
        {"kind": OP_KIND_ERASE, "enabled": True, "rects": [(0, 8, 10, 10)]},
        {"kind": OP_KIND_COLLAPSE, "axis": "v", "enabled": True,
         "rects": [(0, 3, 10, 6)], "direction": "up"},
    ]
    out = process_frame_rgba(img, ops, FILL)
    assert out.shape == (7, 10, 4)
    # erased rows 8,9 moved up to 5,6 and are still erased
    assert (out[5:7] == np.array(FILL, dtype=np.uint8)).all()


# ---------------- output size ----------------

def test_compute_output_size_vertical():
    ops = [{"kind": OP_KIND_COLLAPSE, "axis": "v", "enabled": True,
            "rects": [(0, 3, 10, 7)], "direction": "up"}]
    assert compute_output_size(10, 10, ops) == (10, 6)

def test_compute_output_size_both_axes():
    ops = [
        {"kind": OP_KIND_COLLAPSE, "axis": "v", "enabled": True,
         "rects": [(0, 3, 10, 7)], "direction": "up"},
        {"kind": OP_KIND_COLLAPSE, "axis": "h", "enabled": True,
         "rects": [(2, 0, 4, 10)], "direction": "left"},
    ]
    assert compute_output_size(10, 10, ops) == (8, 6)

def test_compute_output_size_ignores_local_and_disabled():
    ops = [
        {"kind": OP_KIND_COLLAPSE, "axis": "v", "enabled": True,
         "rects": [(10, 3, 20, 7)], "direction": "up"},        # local (cols 10-19 of 30)
        {"kind": OP_KIND_COLLAPSE, "axis": "v", "enabled": False,
         "rects": [(0, 1, 30, 4)], "direction": "up"},         # disabled
    ]
    assert compute_output_size(30, 30, ops) == (30, 30)


# ---------------- serialization ----------------

def test_ops_serialization_roundtrip():
    ops = [
        {"kind": OP_KIND_MOVE, "enabled": True, "rects": [(1, 2, 3, 4)], "offset": (5, -6)},
        {"kind": OP_KIND_COLLAPSE, "enabled": False, "axis": "v",
         "rects": [(0, 0, 10, 3), (0, 7, 10, 10)], "direction": "up"},
    ]
    data = serialize_ops(ops)
    loaded = deserialize_ops(data)
    assert loaded == ops
    # rects come back as tuples (JSON-safe)
    import json
    loaded2 = deserialize_ops(json.loads(json.dumps(data)))
    assert loaded2[0]["rects"][0] == (1, 2, 3, 4)
