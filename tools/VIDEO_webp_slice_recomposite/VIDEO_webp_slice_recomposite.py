#region DOCSTR
"""
VIDEO WEBP SLICE RECOMPOSITE
Animated WebP region editor , cut a subsection of an existing animated image 
UI tool to mark regions to be preserved , the output creates a bounding box encompassing marked objects 
with option to expand an axis to the originals bounds . 

example = a wide aspect ratio animated image contains two objects , the user draws regions around them , the output is cropped 
this has been useful for isometric arpg game recordings keeping the player and boss in minimally vertical image , 
and for tutorials when wide short images are favored being less disruptive to basic text ( markdown , forumns , posts , wiki ) 

WORKFLOW
 1. Open an animated .webp (or .gif) file.
 2. Scrub / play the animation on the canvas.
 3. Pick an operation type, then left-drag bounding boxes on the canvas.
 4. Toggle "Preview result" to see the processed frame, then Export WebP.

OPERATION TYPES
 - Move    : cut the pixels inside a rect, paste them at (dx, dy).
 - Copy    : same as move but leaves the source pixels intact.
 - Erase   : fill a rect with the fill color.
 - Collapse: remove the band between two marker rects (or a single band rect)
             and slide one side over to close the gap.
       * Collapse V removes a horizontal band. If the band spans the full
         frame width, the output canvas shrinks (square -> wide rectangle).
         If the band only covers part of the width, just those columns shift
         and the vacated strip is filled with the fill color.
       * Collapse H is the same on the horizontal axis.
       * Two rects: the band is the gap between their inner edges (upper rect
         bottom -> lower rect top for V). One rect: the rect IS the band.

PIPELINE ORDER (all rects are stored in SOURCE frame coordinates)
 1. In-place ops (move / copy / erase) run in list order on the source canvas.
 2. Local collapses (partial span) shift their columns/rows in place.
 3. Full-span collapses remove their bands all at once; band coordinates are
    evaluated on the source image so overlapping bands merge predictably.

MOUSE
 - Left-drag   : draw a region for the current operation type. Rects snap to
                 the frame edges, and drags that start outside the image (or
                 even outside the canvas) are clamped to the frame bounds.
 - Middle-drag : move the rect / band under the cursor.
 - Right-click : select the operation under the cursor in the list.
 - Delete key  : delete selected op.  Esc: cancel pending collapse rect.
 - Space       : play / pause.       Left/Right arrows: step frames.

AUTO EXPAND
 The "Auto expand to full span" toggle (on by default) stretches each drawn
 region to the full frame on the axis perpendicular to the slice: collapse-V
 and the in-place ops get infinite width, collapse-H gets infinite height.
 This makes full-width band cuts (which shrink the output) one quick drag.

VERSION::20261027
STATUS::wip
TODO:
- corner/edge drag handles to resize existing rects (currently middle-drag
  moves a rect; to resize, redraw it)
- optional feather/blend at collapse seams to hide the join line
- per-op fill color override
- batch: apply saved op-stack JSON to a folder of webps
"""
#endregion

#region IMPORTS
import os
import json
import copy
import threading
import tkinter as tk
from tkinter import ttk, filedialog

import numpy as np
from PIL import Image, ImageTk
#endregion

#region CONST
ANIM_EXTENSIONS = (".webp", ".gif")

DEFAULT_WEBP_QUALITY = 80
DEFAULT_WEBP_LOSSLESS = False
DEFAULT_WEBP_METHOD = 6        # 0..6, higher = smaller file but slower encode

# Memory safety: stop accumulating decoded output frames past ~2 GB.
MAX_EXPORT_BYTES = 2 * 1024 * 1024 * 1024
# Warn (but still load) when decoded source frames would exceed ~1.5 GB.
WARN_LOAD_BYTES = 1536 * 1024 * 1024

MIN_PLAYBACK_MS = 15           # clamp per-frame delay for playback sanity
PROC_CACHE_LIMIT = 60          # processed preview frames kept in memory
FULL_SPAN_TOL = 2              # px tolerance for a band to count as full-span

OP_KIND_MOVE = "move"
OP_KIND_COPY = "copy"
OP_KIND_ERASE = "erase"
OP_KIND_COLLAPSE = "collapse"

# Muted per-kind overlay colors (dark-UI friendly).
OP_COLORS = {
    OP_KIND_MOVE: "#4aa3d8",     # muted cyan-blue
    OP_KIND_COPY: "#3fbf9a",     # muted teal
    OP_KIND_ERASE: "#d8574a",    # muted red
    OP_KIND_COLLAPSE: "#d8893a", # muted orange
}
PENDING_COLOR = "#e0c040"        # pending first collapse rect (yellow)
BAND_FILL = "#8a3a2e"            # stippled fill showing the removed band
SELECT_COLOR = "#f0f0f0"

FILL_PRESETS = {
    "Black": (0, 0, 0, 255),
    "Transparent": (0, 0, 0, 0),
    "White": (255, 255, 255, 255),
    "Green (chroma)": (0, 255, 0, 255),
}
#endregion

#region OPSMODEL
# Pure slice-engine functions. No tkinter here so they stay unit-testable.
# Frames are numpy RGBA arrays (h, w, 4). Rects are (x0, y0, x1, y1) ints in
# SOURCE frame coordinates. An op is a plain dict:
#   {"kind": "move"|"copy"|"erase", "enabled": True,
#    "rects": [rect], "offset": (dx, dy)}
#   {"kind": "collapse", "enabled": True, "axis": "v"|"h",
#    "rects": [rect] or [rectA, rectB], "direction": "up"|"down"|"left"|"right"}

#region GEOMETRY
# Rect normalize/clamp, full-span expansion, collapse band resolution.
def norm_rect(raw_rect, frame_w, frame_h):
    """Normalize (sort corners, int, clamp to frame). None if degenerate."""
    x0, y0, x1, y1 = raw_rect
    x0, x1 = sorted((int(round(x0)), int(round(x1))))
    y0, y1 = sorted((int(round(y0)), int(round(y1))))
    x0 = max(0, min(frame_w, x0))
    x1 = max(0, min(frame_w, x1))
    y0 = max(0, min(frame_h, y0))
    y1 = max(0, min(frame_h, y1))
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None
    return (x0, y0, x1, y1)


def expand_rect_to_full_span(src_rect, perp_axis, frame_w, frame_h):
    """Expand a rect's perpendicular range to the full frame.
    perp_axis 'x': force x-range to [0, frame_w)  (collapse-V default)
    perp_axis 'y': force y-range to [0, frame_h)  (collapse-H default)"""
    x0, y0, x1, y1 = src_rect
    if perp_axis == "y":
        return (x0, 0, x1, frame_h)
    return (0, y0, frame_w, y1)


def collapse_band(collapse_op, frame_w, frame_h):
    """Resolve a collapse op to (band_axis, cut_lo, cut_hi, span_lo, span_hi)
    or None if invalid.
    axis 'v': rows [cut_lo,cut_hi) are removed within cols [span_lo,span_hi).
    axis 'h': cols [cut_lo,cut_hi) are removed within rows [span_lo,span_hi).
    With two marker rects the band is the gap between their inner edges and
    the perpendicular range is the intersection of their other spans.
    """
    if collapse_op.get("kind") != OP_KIND_COLLAPSE:
        return None
    band_axis = collapse_op.get("axis", "v")
    normed_rects = [norm_rect(rect_item, frame_w, frame_h) for rect_item in collapse_op.get("rects", [])]
    normed_rects = [rect_item for rect_item in normed_rects if rect_item]
    if not normed_rects:
        return None
    if len(normed_rects) == 1:
        x0, y0, x1, y1 = normed_rects[0]
        if band_axis == "v":
            return ("v", y0, y1, x0, x1)
        return ("h", x0, x1, y0, y1)
    marker_a, marker_b = normed_rects[0], normed_rects[1]
    if band_axis == "v":
        upper_marker, lower_marker = sorted(
            (marker_a, marker_b), key=lambda rect_item: (rect_item[1] + rect_item[3]) / 2.0)
        cut_lo, cut_hi = upper_marker[3], lower_marker[1]   # upper.bottom -> lower.top
        span_lo, span_hi = max(marker_a[0], marker_b[0]), min(marker_a[2], marker_b[2])
    else:
        left_marker, right_marker = sorted(
            (marker_a, marker_b), key=lambda rect_item: (rect_item[0] + rect_item[2]) / 2.0)
        cut_lo, cut_hi = left_marker[2], right_marker[0]    # left.right -> right.left
        span_lo, span_hi = max(marker_a[1], marker_b[1]), min(marker_a[3], marker_b[3])
    if cut_hi - cut_lo < 1 or span_hi - span_lo < 1:
        return None
    return (band_axis, cut_lo, cut_hi, span_lo, span_hi)


def collapse_is_full_span(band_tuple, frame_w, frame_h):
    """A band counts as full-span when its perpendicular range covers the
    whole frame (within FULL_SPAN_TOL px), meaning the canvas can shrink."""
    if band_tuple is None:
        return False
    band_axis, _cut_lo, _cut_hi, span_lo, span_hi = band_tuple
    perp_extent = frame_w if band_axis == "v" else frame_h
    return span_lo <= FULL_SPAN_TOL and span_hi >= perp_extent - FULL_SPAN_TOL
#endregion

#region PIPELINE
# Per-frame op stack: in-place ops -> local collapses -> full-span cuts.
def apply_inplace_op(frame_img, inplace_op, fill_rgba):
    """Apply a move / copy / erase op in place on an RGBA numpy frame."""
    inplace_rects = inplace_op.get("rects", [])
    if not inplace_rects:
        return
    inplace_rect = norm_rect(inplace_rects[0], frame_img.shape[1], frame_img.shape[0])
    if inplace_rect is None:
        return
    x0, y0, x1, y1 = inplace_rect
    inplace_kind = inplace_op.get("kind")
    if inplace_kind == OP_KIND_ERASE:
        frame_img[y0:y1, x0:x1] = fill_rgba
        return
    if inplace_kind not in (OP_KIND_MOVE, OP_KIND_COPY):
        return
    offset_dx, offset_dy = inplace_op.get("offset", (0, 0))
    offset_dx, offset_dy = int(round(offset_dx)), int(round(offset_dy))
    if offset_dx == 0 and offset_dy == 0:
        if inplace_kind == OP_KIND_MOVE:
            frame_img[y0:y1, x0:x1] = fill_rgba
        return
    cut_patch = frame_img[y0:y1, x0:x1].copy()
    if inplace_kind == OP_KIND_MOVE:
        frame_img[y0:y1, x0:x1] = fill_rgba
    # Paste at offset, clipped to the canvas.
    dst_x0, dst_y0 = x0 + offset_dx, y0 + offset_dy
    dst_x1, dst_y1 = dst_x0 + cut_patch.shape[1], dst_y0 + cut_patch.shape[0]
    clip_x0, clip_y0 = max(0, dst_x0), max(0, dst_y0)
    clip_x1, clip_y1 = min(frame_img.shape[1], dst_x1), min(frame_img.shape[0], dst_y1)
    if clip_x1 <= clip_x0 or clip_y1 <= clip_y0:
        return
    frame_img[clip_y0:clip_y1, clip_x0:clip_x1] = cut_patch[clip_y0 - dst_y0:clip_y1 - dst_y0, clip_x0 - dst_x0:clip_x1 - dst_x0]


def apply_local_collapse(frame_img, band_tuple, slide_dir, fill_rgba):
    """In-place partial-span collapse: inside the band's perpendicular range,
    the far side slides over the band and the vacated strip is filled."""
    band_axis, cut_lo, cut_hi, span_lo, span_hi = band_tuple
    gap_px = cut_hi - cut_lo
    if band_axis == "v":
        kept_seg = np.concatenate([frame_img[:cut_lo, span_lo:span_hi], frame_img[cut_hi:, span_lo:span_hi]], axis=0)
        fill_pad = np.empty((gap_px, span_hi - span_lo, frame_img.shape[2]), dtype=frame_img.dtype)
        fill_pad[...] = fill_rgba
        if slide_dir == "down":
            frame_img[:, span_lo:span_hi] = np.concatenate([fill_pad, kept_seg], axis=0)
        else:  # "up": lower part moves up, gap left at the bottom
            frame_img[:, span_lo:span_hi] = np.concatenate([kept_seg, fill_pad], axis=0)
    else:
        kept_seg = np.concatenate([frame_img[span_lo:span_hi, :cut_lo], frame_img[span_lo:span_hi, cut_hi:]], axis=1)
        fill_pad = np.empty((span_hi - span_lo, gap_px, frame_img.shape[2]), dtype=frame_img.dtype)
        fill_pad[...] = fill_rgba
        if slide_dir == "right":
            frame_img[span_lo:span_hi, :] = np.concatenate([fill_pad, kept_seg], axis=1)
        else:  # "left": right part moves left, gap left at the right edge
            frame_img[span_lo:span_hi, :] = np.concatenate([kept_seg, fill_pad], axis=1)


def _kept_indices(axis_len, cut_bands):
    """Boolean keep-mask for an axis given a list of (cut_lo, cut_hi) bands."""
    keep_mask = np.ones(axis_len, dtype=bool)
    for band_lo, band_hi in cut_bands:
        band_lo = max(0, min(axis_len, int(band_lo)))
        band_hi = max(0, min(axis_len, int(band_hi)))
        if band_hi > band_lo:
            keep_mask[band_lo:band_hi] = False
    return np.nonzero(keep_mask)[0]


def process_frame_rgba(frame_rgba, op_stack, fill_rgba=(0, 0, 0, 255)):
    """Run the full op stack on one RGBA numpy frame, return a new array.

    Order: in-place ops (list order) -> local collapses (list order) ->
    all full-span collapse bands applied together in source coordinates.
    """
    work_img = frame_rgba.copy()
    frame_h, frame_w = work_img.shape[0], work_img.shape[1]
    local_cut_bands = []
    v_cut_bands = []
    h_cut_bands = []
    for stack_op in op_stack:
        if not stack_op.get("enabled", True):
            continue
        stack_op_kind = stack_op.get("kind")
        if stack_op_kind in (OP_KIND_MOVE, OP_KIND_COPY, OP_KIND_ERASE):
            apply_inplace_op(work_img, stack_op, fill_rgba)
        elif stack_op_kind == OP_KIND_COLLAPSE:
            band_tuple = collapse_band(stack_op, frame_w, frame_h)
            if band_tuple is None:
                continue
            if collapse_is_full_span(band_tuple, frame_w, frame_h):
                (v_cut_bands if band_tuple[0] == "v" else h_cut_bands).append((band_tuple[1], band_tuple[2]))
            else:
                local_cut_bands.append((band_tuple, stack_op.get("direction", "up" if band_tuple[0] == "v" else "left")))
    for band_tuple, slide_dir in local_cut_bands:
        apply_local_collapse(work_img, band_tuple, slide_dir, fill_rgba)
    if v_cut_bands:
        work_img = work_img[_kept_indices(work_img.shape[0], v_cut_bands), :, :]
    if h_cut_bands:
        work_img = work_img[:, _kept_indices(work_img.shape[1], h_cut_bands), :]
    return work_img


def compute_output_size(frame_w, frame_h, op_stack):
    """Output (w, h) after all enabled full-span collapses (source coords)."""
    v_cut_bands, h_cut_bands = [], []
    for stack_op in op_stack:
        if not stack_op.get("enabled", True) or stack_op.get("kind") != OP_KIND_COLLAPSE:
            continue
        band_tuple = collapse_band(stack_op, frame_w, frame_h)
        if band_tuple is None or not collapse_is_full_span(band_tuple, frame_w, frame_h):
            continue
        (v_cut_bands if band_tuple[0] == "v" else h_cut_bands).append((band_tuple[1], band_tuple[2]))
    out_h = max(1, frame_h - (frame_h - len(_kept_indices(frame_h, v_cut_bands))))
    out_w = max(1, frame_w - (frame_w - len(_kept_indices(frame_w, h_cut_bands))))
    return (out_w, out_h)
#endregion

#region OPLABEL
def op_label(label_op, op_index, frame_w, frame_h):
    """Human-readable listbox text for one op."""
    label_kind = label_op.get("kind", "?")
    is_enabled = label_op.get("enabled", True)
    off_tag = "" if is_enabled else "(off) "
    if label_kind == OP_KIND_COLLAPSE:
        band_tuple = collapse_band(label_op, frame_w, frame_h)
        axis_tag = {"v": "V", "h": "H"}.get(label_op.get("axis", "v"), "?")
        if band_tuple is None:
            return f"{op_index}. {off_tag}Collapse-{axis_tag} INVALID (markers overlap?)"
        _ax, cut_lo, cut_hi, span_lo, span_hi = band_tuple
        span_tag = "FULL" if collapse_is_full_span(band_tuple, frame_w, frame_h) else "local"
        if band_tuple[0] == "v":
            geom_txt = f"rows[{cut_lo},{cut_hi}) cols[{span_lo},{span_hi})"
        else:
            geom_txt = f"cols[{cut_lo},{cut_hi}) rows[{span_lo},{span_hi})"
        return f"{op_index}. {off_tag}Collapse-{axis_tag} {label_op.get('direction','up')} {geom_txt} {span_tag}"
    label_rects = label_op.get("rects", [])
    first_rect = label_rects[0] if label_rects else (0, 0, 0, 0)
    if label_kind == OP_KIND_ERASE:
        return f"{op_index}. {off_tag}Erase ({first_rect[0]},{first_rect[1]})-({first_rect[2]},{first_rect[3]})"
    off_dx, off_dy = label_op.get("offset", (0, 0))
    return f"{op_index}. {off_tag}{label_kind.title()} ({first_rect[0]},{first_rect[1]})-({first_rect[2]},{first_rect[3]}) -> +{off_dx},+{off_dy}"
#endregion

#region RIFFPARSE
def read_webp_anim_info(webp_path):
    """Parse a WebP RIFF container directly for per-frame durations + loop.

    Pillow's im.info['duration'] is unreliable for animated WebP (often None),
    so we walk the chunks ourselves: ANIM holds the loop count and every ANMF
    frame chunk stores a 3-byte little-endian duration in ms at payload +12.
    Returns (durations_ms | None, loop)."""
    try:
        with open(webp_path, "rb") as riff_file:
            riff_bytes = riff_file.read()
    except Exception:
        return None, 0
    if len(riff_bytes) < 12 or riff_bytes[0:4] != b"RIFF" or riff_bytes[8:12] != b"WEBP":
        return None, 0
    frame_durations_ms = []
    loop_count = 0
    chunk_pos = 12
    riff_len = len(riff_bytes)
    while chunk_pos + 8 <= riff_len:
        chunk_fourcc = riff_bytes[chunk_pos:chunk_pos + 4]
        chunk_size = int.from_bytes(riff_bytes[chunk_pos + 4:chunk_pos + 8], "little")
        payload_pos = chunk_pos + 8
        if chunk_fourcc == b"ANIM" and chunk_size >= 6:
            loop_count = int.from_bytes(riff_bytes[payload_pos + 4:payload_pos + 6], "little")
        elif chunk_fourcc == b"ANMF" and chunk_size >= 16:
            frame_durations_ms.append(
                riff_bytes[payload_pos + 12] | (riff_bytes[payload_pos + 13] << 8) | (riff_bytes[payload_pos + 14] << 16))
        chunk_pos = payload_pos + chunk_size + (chunk_size & 1)  # RIFF chunks are even-aligned
    return (frame_durations_ms or None), loop_count
#endregion

#region OPSIO
def serialize_ops(op_stack):
    return {"version": 1, "ops": copy.deepcopy(op_stack)}


def deserialize_ops(ops_data):
    raw_ops = ops_data.get("ops", []) if isinstance(ops_data, dict) else []
    clean_ops = []
    for raw_op in raw_ops:
        if not isinstance(raw_op, dict) or "kind" not in raw_op:
            continue
        clean_op = dict(raw_op)
        clean_op["enabled"] = bool(clean_op.get("enabled", True))
        clean_op["rects"] = [tuple(int(coord_v) for coord_v in rect_item) for rect_item in clean_op.get("rects", [])]
        if "offset" in clean_op:
            clean_op["offset"] = tuple(int(coord_v) for coord_v in clean_op["offset"])
        clean_ops.append(clean_op)
    return clean_ops
#endregion
#endregion

#region APP
class WebPSliceRecomposite:
    """Main window/controller: canvas, op stack UI, playback, export."""

    #region STATE
    def __init__(self, tk_root):
        self.tk_root = tk_root
        self.tk_root.title("WebP Slice Recomposite")
        self.tk_root.geometry("1280x840")
        self._setup_dark_theme()

        # --- Animation state ---
        self.src_frames = []            # list of RGBA np arrays (source)
        self.frame_durations = []         # per-frame ms
        self.loop_count = 0
        self.anim_path = None
        self.current_frame_index = 0
        self.is_playing = False
        self._play_after_id = None

        # --- Op stack ---
        self.op_stack = []               # list of op dicts
        self.op_stack_rev = 0            # bumped on any op change (cache key part)
        self.preview_frame_cache = {}   # {(op_stack_rev, frame_idx): np RGBA processed}
        self.pending_marker_rect = None    # first rect of a two-rect collapse
        self.preview_enabled_var = tk.BooleanVar(value=False)

        # --- Canvas render mapping ---
        self.render_scale = 1.0
        self.render_offset = (0, 0)
        self.render_size = (0, 0)
        self.draw_drag_start = None      # canvas coords while left-dragging
        self.draw_rubber_rect_id = None
        self.move_drag_hit = None       # (op_idx, drag_part, rect_i) for middle-drag
        self.move_drag_start = None
        self.move_drag_orig_rects = None

        # --- Export state ---
        self.is_exporting = False
        self.export_cancel_requested = False
        self.export_thread = None

        self._build_ui()
        self._bind_keys()
    #endregion

    #region THEME
    def _setup_dark_theme(self):
        ttk_style = ttk.Style(self.tk_root)
        ttk_style.theme_use("clam")
        ttk_style.configure(
            ".",
            background="black",
            foreground="white",
            fieldbackground="black",
            highlightthickness=0,
        )
        ttk_style.configure("TFrame", background="black")
        ttk_style.configure("TLabel", background="black", foreground="white")
        ttk_style.configure("TButton", background="black", foreground="white")
        ttk_style.configure("TScale", background="black", troughcolor="#333333")
        ttk_style.configure("TLabelframe", background="black", foreground="#c0c0c0", bordercolor="#333333")
        ttk_style.configure("TLabelframe.Label", background="black", foreground="#c0c0c0")
        ttk_style.configure("TRadiobutton", background="black", foreground="white")
        ttk_style.configure("TCheckbutton", background="black", foreground="white")
        ttk_style.configure("TCombobox", fieldbackground="#1a1a1a", foreground="white")
        ttk_style.map("TButton", background=[("active", "#444444")], foreground=[("active", "white")])
        ttk_style.map("TRadiobutton", background=[("active", "black")])
        ttk_style.map("TCheckbutton", background=[("active", "black")])

        # Categorized button styles (muted colors, matches repo convention)
        ttk_style.configure("Green.TButton", background="#335d3a", foreground="white")
        ttk_style.map("Green.TButton", background=[("active", "#3e6b45")])
        ttk_style.configure("Blue.TButton", background="#2b3f5c", foreground="white")
        ttk_style.map("Blue.TButton", background=[("active", "#34506f")])
        ttk_style.configure("Purple.TButton", background="#4a2b5c", foreground="white")
        ttk_style.map("Purple.TButton", background=[("active", "#57356d")])
        ttk_style.configure("Red.TButton", background="#5c2b2b", foreground="white")
        ttk_style.map("Red.TButton", background=[("active", "#6f3434")])

    #endregion

    #region UIBUILD
    def _build_ui(self):
        #region LAYOUT
        self.status_label = ttk.Label(self.tk_root, text="Open an animated WebP to begin.")
        self.status_label.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=4)

        main_panel = ttk.Frame(self.tk_root)
        main_panel.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # Right side panel (fixed width)
        side_panel = ttk.Frame(main_panel, width=320)
        side_panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 4))
        side_panel.pack_propagate(False)

        # Canvas area
        self.canvas = tk.Canvas(main_panel, bg="black", highlightthickness=0, cursor="cross")
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.canvas.bind("<ButtonPress-1>", self.on_canvas_press)
        self.canvas.bind("<B1-Motion>", self.on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_canvas_release)
        self.canvas.bind("<ButtonPress-2>", self.on_canvas_move_press)
        self.canvas.bind("<B2-Motion>", self.on_canvas_move_drag)
        self.canvas.bind("<ButtonRelease-2>", self.on_canvas_move_release)
        self.canvas.bind("<ButtonPress-3>", self.on_canvas_right_click)
        self.canvas.bind("<Configure>", lambda _e: self.show_frame())
        #endregion

        #region UIFILE
        file_labelframe = ttk.LabelFrame(side_panel, text=" File ")
        file_labelframe.pack(side=tk.TOP, fill=tk.X, padx=4, pady=4)
        self.btn_open = ttk.Button(file_labelframe, text="Open WebP / GIF", style="Green.TButton", command=self.open_file)
        self.btn_open.pack(side=tk.TOP, fill=tk.X, padx=4, pady=4)
        self.lbl_file = ttk.Label(file_labelframe, text="(no file)", wraplength=290)
        self.lbl_file.pack(side=tk.TOP, fill=tk.X, padx=4, pady=(0, 4))
        #endregion

        #region UIPLAY
        playback_labelframe = ttk.LabelFrame(side_panel, text=" Playback ")
        playback_labelframe.pack(side=tk.TOP, fill=tk.X, padx=4, pady=4)
        play_button_row = ttk.Frame(playback_labelframe)
        play_button_row.pack(side=tk.TOP, fill=tk.X, padx=4, pady=2)
        ttk.Button(play_button_row, text="|<<", width=4, style="Blue.TButton", command=self.prev_frame).pack(side=tk.LEFT, padx=2)
        self.btn_play = ttk.Button(play_button_row, text="Play", style="Blue.TButton", command=self.toggle_play_pause)
        self.btn_play.pack(side=tk.LEFT, padx=2, fill=tk.X, expand=True)
        ttk.Button(play_button_row, text=">>|", width=4, style="Blue.TButton", command=self.next_frame).pack(side=tk.LEFT, padx=2)
        self.timeline_scale = ttk.Scale(playback_labelframe, orient="horizontal", from_=0, to=0, command=self.on_scrub)
        self.timeline_scale.pack(side=tk.TOP, fill=tk.X, padx=4, pady=2)
        self.timeline_scale.bind("<ButtonPress-1>", self.on_scrub_start)
        self.timeline_scale.bind("<ButtonRelease-1>", self.on_scrub_end)
        self.lbl_frame = ttk.Label(playback_labelframe, text="frame -/-  (0.000s)")
        self.lbl_frame.pack(side=tk.TOP, anchor=tk.W, padx=4, pady=(0, 4))
        self._scrub_was_playing = False
        #endregion

        #region UINEWOP
        newop_labelframe = ttk.LabelFrame(side_panel, text=" New Slice Operation ")
        newop_labelframe.pack(side=tk.TOP, fill=tk.X, padx=4, pady=4)
        self.op_kind_var = tk.StringVar(value=OP_KIND_COLLAPSE + "_v")
        op_kind_choices = [
            ("Collapse V (cut rows)", OP_KIND_COLLAPSE + "_v"),
            ("Collapse H (cut cols)", OP_KIND_COLLAPSE + "_h"),
            ("Move region", OP_KIND_MOVE),
            ("Copy region", OP_KIND_COPY),
            ("Erase region", OP_KIND_ERASE),
        ]
        for kind_label, kind_value in op_kind_choices:
            ttk.Radiobutton(newop_labelframe, text=kind_label, value=kind_value, variable=self.op_kind_var,
                            command=self._on_kind_changed).pack(side=tk.TOP, anchor=tk.W, padx=6)
        direction_row = ttk.Frame(newop_labelframe)
        direction_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=2)
        ttk.Label(direction_row, text="Direction:").pack(side=tk.LEFT)
        self.direction_var = tk.StringVar(value="up")
        self.direction_combo = ttk.Combobox(direction_row, textvariable=self.direction_var, width=16, state="readonly")
        self.direction_combo.pack(side=tk.LEFT, padx=4)
        self._refresh_direction_choices()
        self.single_band_var = tk.BooleanVar(value=False)
        self.single_band_check = ttk.Checkbutton(
            newop_labelframe, text="Single rect = band (else draw 2 marker rects)",
            variable=self.single_band_var)
        self.single_band_check.pack(side=tk.TOP, anchor=tk.W, padx=6)
        self.auto_fullspan_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            newop_labelframe, text="Auto expand to full span (infinite width/height)",
            variable=self.auto_fullspan_var).pack(side=tk.TOP, anchor=tk.W, padx=6)
        offset_row = ttk.Frame(newop_labelframe)
        offset_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=2)
        ttk.Label(offset_row, text="dx:").pack(side=tk.LEFT)
        self.offset_dx_var = tk.IntVar(value=0)
        ttk.Entry(offset_row, width=6, textvariable=self.offset_dx_var).pack(side=tk.LEFT, padx=2)
        ttk.Label(offset_row, text="dy:").pack(side=tk.LEFT)
        self.offset_dy_var = tk.IntVar(value=0)
        ttk.Entry(offset_row, width=6, textvariable=self.offset_dy_var).pack(side=tk.LEFT, padx=2)
        fill_row = ttk.Frame(newop_labelframe)
        fill_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=2)
        ttk.Label(fill_row, text="Fill:").pack(side=tk.LEFT)
        self.fill_preset_var = tk.StringVar(value="Black")
        ttk.Combobox(fill_row, textvariable=self.fill_preset_var, width=16, state="readonly",
                     values=list(FILL_PRESETS.keys())).pack(side=tk.LEFT, padx=4)
        ttk.Label(newop_labelframe, foreground="#909090", wraplength=290, justify=tk.LEFT,
                  text="Left-drag draws a region. Collapse: drag the two marker rects "
                       "(upper edge + lower region); the gap between them is removed.").pack(
            side=tk.TOP, anchor=tk.W, padx=6, pady=(0, 4))
        #endregion

        #region UIOPS
        oplist_labelframe = ttk.LabelFrame(side_panel, text=" Operation Stack (applied top->bottom) ")
        oplist_labelframe.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.op_listbox = tk.Listbox(
            oplist_labelframe, height=8, bg="#232323", fg="#e0e0e0",
            selectbackground="#444444", highlightthickness=0,
            activestyle="none", exportselection=False)
        self.op_listbox.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.op_listbox.bind("<<ListboxSelect>>", lambda _e: self.show_frame())
        self.op_listbox.bind("<Double-Button-1>", lambda _e: self.toggle_selected_op())
        ops_button_row = ttk.Frame(oplist_labelframe)
        ops_button_row.pack(side=tk.TOP, fill=tk.X, padx=4, pady=(0, 4))
        ttk.Button(ops_button_row, text="Up", width=5, style="Blue.TButton", command=lambda: self.move_selected_op(-1)).pack(side=tk.LEFT, padx=1)
        ttk.Button(ops_button_row, text="Down", width=5, style="Blue.TButton", command=lambda: self.move_selected_op(1)).pack(side=tk.LEFT, padx=1)
        ttk.Button(ops_button_row, text="On/Off", width=6, style="Blue.TButton", command=self.toggle_selected_op).pack(side=tk.LEFT, padx=1)
        ttk.Button(ops_button_row, text="Del", width=5, style="Red.TButton", command=self.delete_selected_op).pack(side=tk.LEFT, padx=1)
        ttk.Button(ops_button_row, text="Clear", width=6, style="Red.TButton", command=self.clear_ops).pack(side=tk.LEFT, padx=1)
        #endregion

        #region UIVIEW
        view_labelframe = ttk.LabelFrame(side_panel, text=" View ")
        view_labelframe.pack(side=tk.TOP, fill=tk.X, padx=4, pady=4)
        ttk.Checkbutton(view_labelframe, text="Preview processed result",
                        variable=self.preview_enabled_var, command=self._on_preview_toggled).pack(
            side=tk.TOP, anchor=tk.W, padx=6, pady=2)
        self.lbl_outsize = ttk.Label(view_labelframe, text="Output size: -")
        self.lbl_outsize.pack(side=tk.TOP, anchor=tk.W, padx=6, pady=(0, 4))
        #endregion

        #region UIEXPORT
        export_labelframe = ttk.LabelFrame(side_panel, text=" Export / Ops ")
        export_labelframe.pack(side=tk.TOP, fill=tk.X, padx=4, pady=4)
        quality_row = ttk.Frame(export_labelframe)
        quality_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=2)
        ttk.Label(quality_row, text="WebP quality:").pack(side=tk.LEFT)
        self.webp_quality_var = tk.IntVar(value=DEFAULT_WEBP_QUALITY)
        ttk.Entry(quality_row, width=5, textvariable=self.webp_quality_var).pack(side=tk.LEFT, padx=2)
        self.webp_lossless_var = tk.BooleanVar(value=DEFAULT_WEBP_LOSSLESS)
        ttk.Checkbutton(quality_row, text="Lossless", variable=self.webp_lossless_var).pack(side=tk.LEFT, padx=4)
        ttk.Label(quality_row, text="Effort(0-6):").pack(side=tk.LEFT)
        self.webp_method_var = tk.IntVar(value=DEFAULT_WEBP_METHOD)
        ttk.Entry(quality_row, width=4, textvariable=self.webp_method_var).pack(side=tk.LEFT, padx=2)
        self.btn_export = ttk.Button(export_labelframe, text="Export WebP", style="Purple.TButton", command=self.export_webp)
        self.btn_export.pack(side=tk.TOP, fill=tk.X, padx=6, pady=4)
        ops_io_row = ttk.Frame(export_labelframe)
        ops_io_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(0, 4))
        ttk.Button(ops_io_row, text="Save Ops JSON", style="Blue.TButton", command=self.save_ops_json).pack(side=tk.LEFT, padx=2, fill=tk.X, expand=True)
        ttk.Button(ops_io_row, text="Load Ops JSON", style="Blue.TButton", command=self.load_ops_json).pack(side=tk.LEFT, padx=2, fill=tk.X, expand=True)
        #endregion
    #endregion

    #region KEYBIND
    def _bind_keys(self):
        self.tk_root.bind("<space>", lambda _e: self.toggle_play_pause())
        self.tk_root.bind("<Left>", lambda _e: self.prev_frame())
        self.tk_root.bind("<Right>", lambda _e: self.next_frame())
        self.tk_root.bind("<Delete>", lambda _e: self.delete_selected_op())
        self.tk_root.bind("<Escape>", lambda _e: self._cancel_pending())
    #endregion

    #region FILEIO
    # Open dialog + decode animation into RGBA numpy frames.
    def open_file(self):
        picked_path = filedialog.askopenfilename(
            title="Select animated WebP",
            filetypes=[("Animated", "*.webp *.gif"), ("WebP", "*.webp"), ("All", "*.*")])
        if picked_path:
            self.load_animation(picked_path)

    def load_animation(self, anim_file_path):
        if not anim_file_path.lower().endswith(ANIM_EXTENSIONS):
            self.status("Unsupported file type (expected .webp or .gif).")
            return
        try:
            src_pil_img = Image.open(anim_file_path)
        except Exception as open_err:
            self.status(f"Cannot open: {open_err}")
            return
        src_frame_count = getattr(src_pil_img, "n_frames", 1)
        decoded_frames, decoded_durations = [], []
        try:
            for decode_frame_i in range(src_frame_count):
                src_pil_img.seek(decode_frame_i)
                decoded_durations.append(max(1, int(src_pil_img.info.get("duration", 100))))
                decoded_frames.append(np.array(src_pil_img.convert("RGBA")))
        except Exception as decode_err:
            self.status(f"Failed decoding frames: {decode_err}")
            return
        if not decoded_frames:
            self.status("No frames decoded.")
            return
        # Pillow's per-frame duration info is unreliable for WebP — parse the
        # RIFF container for ground truth when we can.
        if anim_file_path.lower().endswith(".webp"):
            riff_durations, riff_loop = read_webp_anim_info(anim_file_path)
            if riff_durations and len(riff_durations) == src_frame_count:
                decoded_durations = riff_durations
            anim_loop = riff_loop
        else:
            anim_loop = int(src_pil_img.info.get("loop", 0))
        decoded_bytes = sum(frame_item.nbytes for frame_item in decoded_frames)
        self.src_frames = decoded_frames
        self.frame_durations = decoded_durations
        self.loop_count = anim_loop
        self.anim_path = anim_file_path
        self.current_frame_index = 0
        self.is_playing = False
        self.btn_play.config(text="Play")
        self.pending_marker_rect = None
        self.preview_frame_cache.clear()
        self.op_stack_rev += 1
        self.timeline_scale.config(to=max(len(decoded_frames) - 1, 0))
        self.timeline_scale.set(0)
        frame_w, frame_h = decoded_frames[0].shape[1], decoded_frames[0].shape[0]
        anim_total_ms = sum(decoded_durations)
        self.lbl_file.config(
            text=f"{os.path.basename(anim_file_path)}\n{frame_w}x{frame_h} | {src_frame_count} frames | "
                 f"{anim_total_ms/1000.0:.2f}s | loop={'inf' if self.loop_count == 0 else self.loop_count} | "
                 f"{decoded_bytes/(1024*1024):.0f} MB decoded")
        if decoded_bytes > WARN_LOAD_BYTES:
            self.status(f"WARNING: {decoded_bytes/(1024*1024*1024):.1f} GB decoded — exports may be slow.")
        else:
            self.status(f"Loaded {os.path.basename(anim_file_path)} ({src_frame_count} frames). Ops kept from previous file.")
        self._update_outsize_label()
        self.refresh_op_list()
        self.show_frame()
    #endregion

    #region OPSTACK
    # Op list widget: selection, reorder, enable/delete, pending marker state.
    def _on_kind_changed(self):
        self._cancel_pending()
        self._refresh_direction_choices()

    def _refresh_direction_choices(self):
        sel_op_kind = self.op_kind_var.get()
        if sel_op_kind.endswith("_v"):
            self.direction_combo.config(values=["up", "down"])
            if self.direction_var.get() not in ("up", "down"):
                self.direction_var.set("up")
        elif sel_op_kind.endswith("_h"):
            self.direction_combo.config(values=["left", "right"])
            if self.direction_var.get() not in ("left", "right"):
                self.direction_var.set("left")
        else:
            self.direction_combo.config(values=["up", "down", "left", "right"])

    def _current_fill(self):
        return FILL_PRESETS.get(self.fill_preset_var.get(), (0, 0, 0, 255))

    def _cancel_pending(self):
        if self.pending_marker_rect is not None:
            self.pending_marker_rect = None
            self.status("Pending collapse marker cleared.")
            self.show_frame()

    def refresh_op_list(self):
        prev_sel_index = self._selected_op_index()
        self.op_listbox.delete(0, tk.END)
        frame_w, frame_h = self._source_wh()
        for list_i, list_op in enumerate(self.op_stack):
            self.op_listbox.insert(tk.END, op_label(list_op, list_i + 1, frame_w, frame_h))
            if not list_op.get("enabled", True):
                self.op_listbox.itemconfig(list_i, fg="#707070")
        if prev_sel_index is not None and 0 <= prev_sel_index < len(self.op_stack):
            self.op_listbox.selection_set(prev_sel_index)
        self._update_outsize_label()

    def _update_outsize_label(self):
        frame_w, frame_h = self._source_wh()
        if frame_w == 0:
            self.lbl_outsize.config(text="Output size: -")
            return
        out_w, out_h = compute_output_size(frame_w, frame_h, self.op_stack)
        self.lbl_outsize.config(text=f"Output size: {out_w}x{out_h} (source {frame_w}x{frame_h})")

    def _source_wh(self):
        if not self.src_frames:
            return (0, 0)
        return (self.src_frames[0].shape[1], self.src_frames[0].shape[0])

    def _selected_op_index(self):
        listbox_sel = self.op_listbox.curselection()
        return listbox_sel[0] if listbox_sel else None

    def _ops_changed(self):
        self.op_stack_rev += 1
        self.preview_frame_cache.clear()
        self.refresh_op_list()
        self.show_frame()

    def toggle_selected_op(self):
        sel_op_index = self._selected_op_index()
        if sel_op_index is None or not (0 <= sel_op_index < len(self.op_stack)):
            return
        self.op_stack[sel_op_index]["enabled"] = not self.op_stack[sel_op_index].get("enabled", True)
        self._ops_changed()

    def delete_selected_op(self):
        sel_op_index = self._selected_op_index()
        if sel_op_index is None or not (0 <= sel_op_index < len(self.op_stack)):
            return
        del self.op_stack[sel_op_index]
        self._ops_changed()

    def move_selected_op(self, move_delta):
        sel_op_index = self._selected_op_index()
        if sel_op_index is None:
            return
        swap_op_index = sel_op_index + move_delta
        if not (0 <= sel_op_index < len(self.op_stack)) or not (0 <= swap_op_index < len(self.op_stack)):
            return
        self.op_stack[sel_op_index], self.op_stack[swap_op_index] = self.op_stack[swap_op_index], self.op_stack[sel_op_index]
        self._ops_changed()
        self.op_listbox.selection_clear(0, tk.END)
        self.op_listbox.selection_set(swap_op_index)

    def clear_ops(self):
        self.op_stack.clear()
        self.pending_marker_rect = None
        self._ops_changed()
    #endregion

    #region COORDMAP
    # Canvas <-> frame coordinate mapping (letterbox offset, scale, edge snap).
    def canvas_to_frame_rect(self, canvas_rect):
        frame_w, frame_h = self._source_wh()
        if frame_w == 0:
            return None
        canvas_w = max(self.canvas.winfo_width(), 1)
        canvas_h = max(self.canvas.winfo_height(), 1)
        x0, y0, x1, y1 = canvas_rect
        x0 = max(0, min(canvas_w, x0)); x1 = max(0, min(canvas_w, x1))
        y0 = max(0, min(canvas_h, y0)); y1 = max(0, min(canvas_h, y1))
        if x1 - x0 < 3 or y1 - y0 < 3:
            return None
        img_off_x, img_off_y = self.render_offset
        view_scale = self.render_scale if self.render_scale != 0 else 1.0
        render_w, render_h = self.render_size
        img_x0 = max(0, min(render_w, x0 - img_off_x)); img_x1 = max(0, min(render_w, x1 - img_off_x))
        img_y0 = max(0, min(render_h, y0 - img_off_y)); img_y1 = max(0, min(render_h, y1 - img_off_y))
        # Edge snap (canvas px): a rect drawn almost edge-to-edge is meant to
        # span the whole frame, which is what makes a collapse shrink output.
        edge_snap_px = 6
        if img_x0 <= edge_snap_px:
            img_x0 = 0
        if img_x1 >= render_w - edge_snap_px:
            img_x1 = render_w
        if img_y0 <= edge_snap_px:
            img_y0 = 0
        if img_y1 >= render_h - edge_snap_px:
            img_y1 = render_h
        frame_x0 = int(round(img_x0 / view_scale)); frame_y0 = int(round(img_y0 / view_scale))
        frame_x1 = int(round(img_x1 / view_scale)); frame_y1 = int(round(img_y1 / view_scale))
        return norm_rect((frame_x0, frame_y0, frame_x1, frame_y1), frame_w, frame_h)

    def canvas_to_frame_point(self, canvas_x, canvas_y):
        img_off_x, img_off_y = self.render_offset
        view_scale = self.render_scale if self.render_scale != 0 else 1.0
        return ((canvas_x - img_off_x) / view_scale, (canvas_y - img_off_y) / view_scale)

    def frame_to_canvas_rect(self, frame_rect):
        frame_x0, frame_y0, frame_x1, frame_y1 = frame_rect
        img_off_x, img_off_y = self.render_offset
        view_scale = self.render_scale
        return (int(round(img_off_x + frame_x0 * view_scale)), int(round(img_off_y + frame_y0 * view_scale)),
                int(round(img_off_x + frame_x1 * view_scale)), int(round(img_off_y + frame_y1 * view_scale)))
    #endregion

    #region MOUSE
    # Left-drag region drawing: rubber band, image clamp, commit to op stack.
    def on_canvas_press(self, event):
        if not self.src_frames or self.preview_enabled_var.get():
            return
        self.draw_drag_start = (event.x, event.y)
        if self.draw_rubber_rect_id is not None:
            self.canvas.delete(self.draw_rubber_rect_id)
            self.draw_rubber_rect_id = None

    def _canvas_image_bounds(self):
        """Rendered image rect in canvas coords (letterbox-aware)."""
        img_off_x, img_off_y = self.render_offset
        render_w, render_h = self.render_size
        return (img_off_x, img_off_y, img_off_x + render_w, img_off_y + render_h)

    def on_canvas_drag(self, event):
        if not self.src_frames or self.preview_enabled_var.get():
            return
        # If the press began outside the canvas/widget, adopt the first tracked
        # motion point as the drag start so the selection still works.
        if self.draw_drag_start is None:
            self.draw_drag_start = (event.x, event.y)
        x0, y0 = self.draw_drag_start
        x1, y1 = event.x, event.y
        # Clamp the rubber band to the rendered image so the user sees the
        # snapping live instead of a rect dangling over the letterbox.
        bound_x0, bound_y0, bound_x1, bound_y1 = self._canvas_image_bounds()
        x0 = max(bound_x0, min(bound_x1, x0)); x1 = max(bound_x0, min(bound_x1, x1))
        y0 = max(bound_y0, min(bound_y1, y0)); y1 = max(bound_y0, min(bound_y1, y1))
        rubber_color = OP_COLORS.get(OP_KIND_COLLAPSE if self.op_kind_var.get().startswith("collapse") else self.op_kind_var.get(), "#ffffff")
        if self.draw_rubber_rect_id is None:
            self.draw_rubber_rect_id = self.canvas.create_rectangle(x0, y0, x1, y1, outline=rubber_color, width=2)
        else:
            self.canvas.coords(self.draw_rubber_rect_id, x0, y0, x1, y1)
            self.canvas.itemconfig(self.draw_rubber_rect_id, outline=rubber_color)

    def _expand_drawn_rect(self, drawn_rect):
        """Apply the 'Auto expand to full span' toggle to a drawn rect."""
        if not self.auto_fullspan_var.get():
            return drawn_rect
        frame_w, frame_h = self._source_wh()
        if frame_w == 0:
            return drawn_rect
        # Collapse H spans vertically; everything else expands to full width.
        perp_axis = "y" if self.op_kind_var.get().endswith("_h") else "x"
        return expand_rect_to_full_span(drawn_rect, perp_axis, frame_w, frame_h)

    def on_canvas_release(self, event):
        if not self.draw_drag_start:
            return
        drawn_canvas_rect = (self.draw_drag_start[0], self.draw_drag_start[1], event.x, event.y)
        self.draw_drag_start = None
        if self.draw_rubber_rect_id is not None:
            self.canvas.delete(self.draw_rubber_rect_id)
            self.draw_rubber_rect_id = None
        drawn_frame_rect = self.canvas_to_frame_rect(drawn_canvas_rect)
        if drawn_frame_rect is None:
            return
        drawn_frame_rect = self._expand_drawn_rect(drawn_frame_rect)
        sel_op_kind = self.op_kind_var.get()
        if sel_op_kind in (OP_KIND_MOVE, OP_KIND_COPY):
            try:
                offset_dx, offset_dy = int(self.offset_dx_var.get()), int(self.offset_dy_var.get())
            except Exception:
                offset_dx, offset_dy = 0, 0
            self.op_stack.append({"kind": sel_op_kind, "enabled": True, "rects": [drawn_frame_rect], "offset": (offset_dx, offset_dy)})
            self._ops_changed()
            self.status(f"Added {sel_op_kind} op {drawn_frame_rect} -> +{offset_dx},+{offset_dy}")
        elif sel_op_kind == OP_KIND_ERASE:
            self.op_stack.append({"kind": OP_KIND_ERASE, "enabled": True, "rects": [drawn_frame_rect]})
            self._ops_changed()
            self.status(f"Added erase op {drawn_frame_rect}")
        else:
            collapse_axis = "v" if sel_op_kind.endswith("_v") else "h"
            if self.single_band_var.get():
                self.op_stack.append({"kind": OP_KIND_COLLAPSE, "enabled": True, "axis": collapse_axis,
                                 "rects": [drawn_frame_rect], "direction": self.direction_var.get()})
                self._ops_changed()
                self.status(f"Added collapse-{collapse_axis} band rect {drawn_frame_rect}")
            else:
                if self.pending_marker_rect is None:
                    self.pending_marker_rect = drawn_frame_rect
                    self.status("Collapse: first marker set — drag the second region.")
                    self.show_frame()
                else:
                    self.op_stack.append({"kind": OP_KIND_COLLAPSE, "enabled": True, "axis": collapse_axis,
                                     "rects": [self.pending_marker_rect, drawn_frame_rect],
                                     "direction": self.direction_var.get()})
                    self.pending_marker_rect = None
                    self._ops_changed()
                    self.status("Added collapse op (band = gap between markers).")
    #endregion

    #region DRAGMOVE
    # Middle-drag moves rects/bands; right-click selects op under cursor.
    def _hit_test(self, hit_frame_x, hit_frame_y):
        """Return (op_idx, drag_part, rect_i) for the topmost hit. drag_part is
        'rect' (marker/region) or 'band' (collapse cut area)."""
        frame_w, frame_h = self._source_wh()
        for hit_op_i in range(len(self.op_stack) - 1, -1, -1):
            hit_op = self.op_stack[hit_op_i]
            if not hit_op.get("enabled", True):
                continue
            if hit_op.get("kind") == OP_KIND_COLLAPSE:
                for hit_rect_i, marker_rect in enumerate(hit_op.get("rects", [])):
                    x0, y0, x1, y1 = marker_rect
                    if x0 <= hit_frame_x <= x1 and y0 <= hit_frame_y <= y1:
                        return (hit_op_i, "rect", hit_rect_i)
                band_tuple = collapse_band(hit_op, frame_w, frame_h)
                if band_tuple:
                    band_axis, cut_lo, cut_hi, span_lo, span_hi = band_tuple
                    if band_axis == "v" and span_lo <= hit_frame_x <= span_hi and cut_lo <= hit_frame_y <= cut_hi:
                        return (hit_op_i, "band", 0)
                    if band_axis == "h" and cut_lo <= hit_frame_x <= cut_hi and span_lo <= hit_frame_y <= span_hi:
                        return (hit_op_i, "band", 0)
            else:
                for hit_rect_i, marker_rect in enumerate(hit_op.get("rects", [])):
                    x0, y0, x1, y1 = marker_rect
                    if x0 <= hit_frame_x <= x1 and y0 <= hit_frame_y <= y1:
                        return (hit_op_i, "rect", hit_rect_i)
        return None

    def on_canvas_move_press(self, event):
        if not self.src_frames or self.preview_enabled_var.get():
            return
        press_frame_x, press_frame_y = self.canvas_to_frame_point(event.x, event.y)
        move_hit = self._hit_test(press_frame_x, press_frame_y)
        if move_hit is None:
            return
        self.move_drag_hit = move_hit
        self.move_drag_start = (press_frame_x, press_frame_y)
        self.move_drag_orig_rects = list(self.op_stack[move_hit[0]].get("rects", []))
        self.op_listbox.selection_clear(0, tk.END)
        self.op_listbox.selection_set(move_hit[0])

    def on_canvas_move_drag(self, event):
        if self.move_drag_hit is None or self.move_drag_start is None:
            return
        move_op_index, drag_part, drag_rect_i = self.move_drag_hit
        if not (0 <= move_op_index < len(self.op_stack)):
            return
        drag_frame_x, drag_frame_y = self.canvas_to_frame_point(event.x, event.y)
        delta_fx = int(round(drag_frame_x - self.move_drag_start[0]))
        delta_fy = int(round(drag_frame_y - self.move_drag_start[1]))
        frame_w, frame_h = self._source_wh()
        move_op = self.op_stack[move_op_index]
        orig_rects = self.move_drag_orig_rects
        if drag_part == "band":
            # Translate the whole collapse op along its axis only, clamped so
            # every marker rect stays fully inside the frame (gap preserved).
            move_axis = move_op.get("axis", "v")
            axis_delta = delta_fy if move_axis == "v" else delta_fx
            if move_axis == "v":
                shift_min = max(-rect_item[1] for rect_item in orig_rects)
                shift_max = min(frame_h - rect_item[3] for rect_item in orig_rects)
                clamped_shift = max(shift_min, min(shift_max, axis_delta))
                move_op["rects"] = [(x0, y0 + clamped_shift, x1, y1 + clamped_shift) for (x0, y0, x1, y1) in orig_rects]
            else:
                shift_min = max(-rect_item[0] for rect_item in orig_rects)
                shift_max = min(frame_w - rect_item[2] for rect_item in orig_rects)
                clamped_shift = max(shift_min, min(shift_max, axis_delta))
                move_op["rects"] = [(x0 + clamped_shift, y0, x1 + clamped_shift, y1) for (x0, y0, x1, y1) in orig_rects]
        else:
            x0, y0, x1, y1 = orig_rects[drag_rect_i]
            rect_w, rect_h = x1 - x0, y1 - y0
            new_x0 = max(0, min(frame_w - rect_w, x0 + delta_fx))
            new_y0 = max(0, min(frame_h - rect_h, y0 + delta_fy))
            moved_rects = list(orig_rects)
            moved_rects[drag_rect_i] = (new_x0, new_y0, new_x0 + rect_w, new_y0 + rect_h)
            move_op["rects"] = moved_rects
        self.op_stack_rev += 1
        self.preview_frame_cache.clear()
        self.show_frame()

    def on_canvas_move_release(self, _event):
        if self.move_drag_hit is not None:
            self._ops_changed()
            self.status("Region moved.")
        self.move_drag_hit = None
        self.move_drag_start = None
        self.move_drag_orig_rects = None

    def on_canvas_right_click(self, event):
        if not self.src_frames:
            return
        click_frame_x, click_frame_y = self.canvas_to_frame_point(event.x, event.y)
        pick_hit = self._hit_test(click_frame_x, click_frame_y)
        if pick_hit is not None:
            self.op_listbox.selection_clear(0, tk.END)
            self.op_listbox.selection_set(pick_hit[0])
            self.show_frame()
    #endregion

    #region DISPLAY
    # Frame fetch (source or processed) + letterboxed canvas render.
    def _processed_frame(self, frame_index):
        cache_key = (self.op_stack_rev, frame_index)
        if cache_key in self.preview_frame_cache:
            return self.preview_frame_cache[cache_key]
        processed_arr = process_frame_rgba(self.src_frames[frame_index], self.op_stack, self._current_fill())
        if len(self.preview_frame_cache) >= PROC_CACHE_LIMIT:
            self.preview_frame_cache.clear()
        self.preview_frame_cache[cache_key] = processed_arr
        return processed_arr

    def _display_array(self):
        if not self.src_frames:
            return None
        disp_frame_index = min(self.current_frame_index, len(self.src_frames) - 1)
        if self.preview_enabled_var.get():
            try:
                return self._processed_frame(disp_frame_index)
            except Exception as preview_err:
                self.status(f"Preview error: {preview_err}")
                return self.src_frames[disp_frame_index]
        return self.src_frames[disp_frame_index]

    def show_frame(self):
        disp_arr = self._display_array()
        if disp_arr is None:
            return
        canvas_w = max(self.canvas.winfo_width(), 1)
        canvas_h = max(self.canvas.winfo_height(), 1)
        frame_h, frame_w = disp_arr.shape[0], disp_arr.shape[1]
        view_scale = min(canvas_w / max(frame_w, 1), canvas_h / max(frame_h, 1))
        render_w = max(1, int(round(frame_w * view_scale)))
        render_h = max(1, int(round(frame_h * view_scale)))
        img_off_x = (canvas_w - render_w) // 2
        img_off_y = (canvas_h - render_h) // 2
        self.render_scale = view_scale
        self.render_offset = (img_off_x, img_off_y)
        self.render_size = (render_w, render_h)
        canvas_bg_img = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 255))
        scaled_pil_frame = Image.fromarray(disp_arr, "RGBA").resize((render_w, render_h), Image.Resampling.LANCZOS)
        canvas_bg_img.alpha_composite(scaled_pil_frame, (img_off_x, img_off_y))
        tk_photo_img = ImageTk.PhotoImage(image=canvas_bg_img.convert("RGB"))
        self.canvas.imgtk = tk_photo_img
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor=tk.NW, image=tk_photo_img)
        if not self.preview_enabled_var.get():
            self._draw_op_overlays()
        self._update_frame_label()

    #region OVERLAYS
    # Op rects, collapse bands, direction arrows, pending marker.
    def _draw_op_overlays(self):
        frame_w, frame_h = self._source_wh()
        sel_op_index = self._selected_op_index()
        for ov_i, ov_op in enumerate(self.op_stack):
            op_color = OP_COLORS.get(ov_op.get("kind") if ov_op.get("kind") != OP_KIND_COLLAPSE else OP_KIND_COLLAPSE, "#ffffff")
            line_width = 3 if ov_i == sel_op_index else 1
            op_enabled = ov_op.get("enabled", True)
            dash_pattern = None if op_enabled else (2, 4)
            if ov_op.get("kind") == OP_KIND_COLLAPSE:
                for marker_rect in ov_op.get("rects", []):
                    cx0, cy0, cx1, cy1 = self.frame_to_canvas_rect(marker_rect)
                    self.canvas.create_rectangle(cx0, cy0, cx1, cy1, outline=op_color, width=line_width, dash=(4, 3))
                band_tuple = collapse_band(ov_op, frame_w, frame_h)
                if band_tuple is not None:
                    band_axis, cut_lo, cut_hi, span_lo, span_hi = band_tuple
                    if band_axis == "v":
                        band_canvas_rect = self.frame_to_canvas_rect((span_lo, cut_lo, span_hi, cut_hi))
                    else:
                        band_canvas_rect = self.frame_to_canvas_rect((cut_lo, span_lo, cut_hi, span_hi))
                    self.canvas.create_rectangle(*band_canvas_rect, outline=op_color, width=line_width,
                                                 fill=BAND_FILL, stipple="gray50")
                    self._draw_collapse_arrow(band_tuple, ov_op.get("direction", "up" if band_tuple[0] == "v" else "left"), op_color)
            else:
                op_rects = ov_op.get("rects", [])
                if not op_rects:
                    continue
                cx0, cy0, cx1, cy1 = self.frame_to_canvas_rect(op_rects[0])
                self.canvas.create_rectangle(cx0, cy0, cx1, cy1, outline=op_color, width=line_width)
                if ov_op.get("kind") in (OP_KIND_MOVE, OP_KIND_COPY):
                    off_dx, off_dy = ov_op.get("offset", (0, 0))
                    view_scale = self.render_scale
                    dest_canvas_rect = (cx0 + off_dx * view_scale, cy0 + off_dy * view_scale,
                                        cx1 + off_dx * view_scale, cy1 + off_dy * view_scale)
                    self.canvas.create_rectangle(*[int(round(coord_v)) for coord_v in dest_canvas_rect],
                                                 outline=op_color, width=line_width, dash=(5, 3))
                    self.canvas.create_line((cx0 + cx1) / 2, (cy0 + cy1) / 2,
                                            (dest_canvas_rect[0] + dest_canvas_rect[2]) / 2, (dest_canvas_rect[1] + dest_canvas_rect[3]) / 2,
                                            fill=op_color, arrow=tk.LAST, width=line_width)
        if self.pending_marker_rect is not None:
            cx0, cy0, cx1, cy1 = self.frame_to_canvas_rect(self.pending_marker_rect)
            self.canvas.create_rectangle(cx0, cy0, cx1, cy1, outline=PENDING_COLOR, width=2, dash=(4, 3))
            self.canvas.create_text(cx0 + 4, cy0 + 4, anchor=tk.NW, fill=PENDING_COLOR,
                                    text="marker 1 — draw second region")

    def _draw_collapse_arrow(self, band_tuple, slide_dir, arrow_color):
        band_axis, cut_lo, cut_hi, span_lo, span_hi = band_tuple
        view_scale = self.render_scale
        img_off_x, img_off_y = self.render_offset
        span_mid_px = ((span_lo + span_hi) / 2) * view_scale
        if band_axis == "v":
            arrow_cx = img_off_x + span_mid_px
            band_cy_lo, band_cy_hi = img_off_y + cut_lo * view_scale, img_off_y + cut_hi * view_scale
            if slide_dir == "down":
                arrow_y_from, arrow_y_to = band_cy_lo - 14, band_cy_hi
            else:
                arrow_y_from, arrow_y_to = band_cy_hi + 14, band_cy_lo
            self.canvas.create_line(arrow_cx, arrow_y_from, arrow_cx, arrow_y_to, fill=arrow_color, width=2, arrow=tk.LAST)
        else:
            arrow_cy = img_off_y + span_mid_px
            band_cx_lo, band_cx_hi = img_off_x + cut_lo * view_scale, img_off_x + cut_hi * view_scale
            if slide_dir == "right":
                arrow_x_from, arrow_x_to = band_cx_lo - 14, band_cx_hi
            else:
                arrow_x_from, arrow_x_to = band_cx_hi + 14, band_cx_lo
            self.canvas.create_line(arrow_x_from, arrow_cy, arrow_x_to, arrow_cy, fill=arrow_color, width=2, arrow=tk.LAST)
    #endregion

    def _update_frame_label(self):
        if not self.src_frames:
            self.lbl_frame.config(text="frame -/-")
            return
        disp_frame_index = min(self.current_frame_index, len(self.src_frames) - 1)
        playhead_sec = sum(self.frame_durations[:disp_frame_index]) / 1000.0
        self.lbl_frame.config(text=f"frame {disp_frame_index + 1}/{len(self.src_frames)}  ({playhead_sec:.3f}s)")
    #endregion

    #region PLAYBACK
    # Timer-driven play loop, scrub slider, frame stepping.
    def on_scrub(self, scrub_value):
        if not self.src_frames:
            return
        self.current_frame_index = int(float(scrub_value))
        self.show_frame()

    def on_scrub_start(self, _e):
        self._scrub_was_playing = self.is_playing
        self._set_playing(False)

    def on_scrub_end(self, _e):
        if self._scrub_was_playing:
            self._set_playing(True)

    def _set_playing(self, want_playing):
        self.is_playing = want_playing
        self.btn_play.config(text="Pause" if want_playing else "Play")
        if want_playing:
            self._schedule_tick()
        elif self._play_after_id is not None:
            try:
                self.tk_root.after_cancel(self._play_after_id)
            except Exception:
                pass
            self._play_after_id = None

    def toggle_play_pause(self):
        if not self.src_frames:
            return
        self._set_playing(not self.is_playing)

    def _schedule_tick(self):
        tick_ms = MIN_PLAYBACK_MS
        if self.frame_durations:
            frame_index = min(self.current_frame_index, len(self.frame_durations) - 1)
            tick_ms = max(MIN_PLAYBACK_MS, self.frame_durations[frame_index])
        self._play_after_id = self.tk_root.after(tick_ms, self._play_tick)

    def _play_tick(self):
        self._play_after_id = None
        if not self.is_playing or not self.src_frames:
            return
        self.current_frame_index = (self.current_frame_index + 1) % len(self.src_frames)
        self.timeline_scale.set(self.current_frame_index)
        self.show_frame()
        self._schedule_tick()

    def prev_frame(self):
        if not self.src_frames:
            return
        self.current_frame_index = max(0, self.current_frame_index - 1)
        self.timeline_scale.set(self.current_frame_index)
        self.show_frame()

    def next_frame(self):
        if not self.src_frames:
            return
        self.current_frame_index = min(len(self.src_frames) - 1, self.current_frame_index + 1)
        self.timeline_scale.set(self.current_frame_index)
        self.show_frame()
    #endregion

    #region PREVIEW
    def _on_preview_toggled(self):
        if self.preview_enabled_var.get():
            self.pending_marker_rect = None
        self.show_frame()
    #endregion

    #region OPSJSON
    # Save / load the op stack as JSON.
    def save_ops_json(self):
        if not self.op_stack:
            self.status("No ops to save.")
            return
        ops_save_path = filedialog.asksaveasfilename(
            defaultextension=".json", filetypes=[("Op stack", "*.json")],
            title="Save operation stack")
        if not ops_save_path:
            return
        try:
            ops_save_data = serialize_ops(self.op_stack)
            ops_save_data["source"] = self.anim_path
            ops_save_data["source_size"] = list(self._source_wh())
            with open(ops_save_path, "w", encoding="utf-8") as ops_file:
                json.dump(ops_save_data, ops_file, indent=2)
            self.status(f"Ops saved: {ops_save_path}")
        except Exception as save_err:
            self.status(f"Save ops failed: {save_err}")

    def load_ops_json(self):
        ops_load_path = filedialog.askopenfilename(
            filetypes=[("Op stack", "*.json")], title="Load operation stack")
        if not ops_load_path:
            return
        try:
            with open(ops_load_path, "r", encoding="utf-8") as ops_file:
                ops_load_data = json.load(ops_file)
            self.op_stack = deserialize_ops(ops_load_data)
            self.pending_marker_rect = None
            self._ops_changed()
            self.status(f"Loaded {len(self.op_stack)} ops from {os.path.basename(ops_load_path)}")
        except Exception as load_err:
            self.status(f"Load ops failed: {load_err}")
    #endregion

    #region EXPORT
    # Background-thread frame processing + WebP encode, with cancel.
    def _post(self, ui_callback):
        try:
            self.tk_root.after(0, ui_callback)
        except Exception:
            pass

    def _post_status(self, status_msg):
        self._post(lambda: self.status(status_msg))

    def export_webp(self):
        if self.is_exporting:
            self.export_cancel_requested = True
            self.status("Cancelling export...")
            return
        if not self.src_frames:
            self.status("No animation loaded.")
            return
        if not self.op_stack:
            self.status("No operations — output would equal input. Add ops or just re-save?")
            return
        out_base_name = os.path.splitext(os.path.basename(self.anim_path))[0] if self.anim_path else "out"
        out_init_dir = os.path.dirname(self.anim_path) if self.anim_path else ""
        export_path = filedialog.asksaveasfilename(
            defaultextension=".webp", initialdir=out_init_dir, initialfile=f"{out_base_name}_spliced.webp",
            filetypes=[("WebP", "*.webp")], title="Save processed animation as...")
        if not export_path:
            return
        if not export_path.lower().endswith(".webp"):
            export_path += ".webp"
        export_params = {
            "ops": copy.deepcopy(self.op_stack),
            "fill": self._current_fill(),
            "loop": self.loop_count,
            "durations": list(self.frame_durations),
            "quality": max(1, min(100, int(self.webp_quality_var.get()))),
            "lossless": bool(self.webp_lossless_var.get()),
            "method": max(0, min(6, int(self.webp_method_var.get()))),
        }
        self.is_exporting = True
        self.export_cancel_requested = False
        self.btn_export.config(text="Cancel Export")
        self.export_thread = threading.Thread(
            target=self._export_worker, args=(export_path, export_params), daemon=True)
        self.export_thread.start()

    def _export_worker(self, export_path, export_params):
        try:
            out_pil_frames = []
            out_total_bytes = 0
            src_frame_count = len(self.src_frames)
            for export_i, src_frame_arr in enumerate(self.src_frames):
                if self.export_cancel_requested:
                    self._post_status("Export cancelled by user.")
                    return
                processed_arr = process_frame_rgba(src_frame_arr, export_params["ops"], export_params["fill"])
                out_total_bytes += processed_arr.nbytes
                if out_total_bytes > MAX_EXPORT_BYTES:
                    self._post_status(
                        f"Memory limit at {export_i}/{src_frame_count} frames; exporting what was collected.")
                    break
                out_pil_frames.append(Image.fromarray(processed_arr, "RGBA"))
                if export_i % 10 == 0 or export_i == src_frame_count - 1:
                    self._post_status(f"Processing frames... {export_i + 1}/{src_frame_count}")
            if not out_pil_frames:
                self._post_status("No frames produced.")
                return
            out_durations = export_params["durations"][:len(out_pil_frames)]
            if len(out_durations) < len(out_pil_frames):
                out_durations += [out_durations[-1] if out_durations else 100] * (len(out_pil_frames) - len(out_durations))
            self._post_status(f"Encoding {len(out_pil_frames)} frames to WebP...")
            out_pil_frames[0].save(
                export_path,
                format="WEBP",
                save_all=True,
                append_images=out_pil_frames[1:],
                duration=out_durations,
                loop=export_params["loop"],
                quality=export_params["quality"],
                method=export_params["method"],
                lossless=export_params["lossless"],
            )
            out_size_mb = os.path.getsize(export_path) / (1024 * 1024)
            out_w, out_h = out_pil_frames[0].size
            self._post_status(
                f"Saved: {export_path} | {len(out_pil_frames)} frames | {out_w}x{out_h} | {out_size_mb:.1f} MB")
        except Exception as export_err:
            self._post_status(f"Export failed: {export_err}")
        finally:
            self._post(self._finish_export)

    def _finish_export(self):
        self.is_exporting = False
        self.export_cancel_requested = False
        self.btn_export.config(text="Export WebP")
    #endregion

    #region MISC
    def status(self, status_msg):
        print(status_msg)
        self.status_label.config(text=status_msg)
    #endregion
#endregion

#region ENTRY
def main():
    app_root = tk.Tk()
    WebPSliceRecomposite(app_root)
    app_root.mainloop()


if __name__ == "__main__":
    main()
#endregion
