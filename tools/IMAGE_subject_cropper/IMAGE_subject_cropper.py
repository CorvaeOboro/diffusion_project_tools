"""
IMAGE SUBJECT CROPPER

Find the TARGET picture (a photo / render block) inside a screenshot full of text and UI,
and save just that region as a lossless PNG crop. The tool learns from your corrections
so batch runs over many screenshots get better over time.

How prediction works:
- Candidate regions are proposed with classical computer vision on a downscaled copy:
  flat-color regions (a displayed image's plain background), content blocks, dense texture,
  rectangular frames.
- Each candidate gets a feature vector (frame completeness on all four sides, color richness,
  text-likeness, border contrast, size, position, nesting, overlap with ignore regions ...).
- A scorer ranks candidates: built-in rules blended with a logistic-regression model trained
  on approved results (more approvals = more weight on the learned model).
- The winning box is snapped to the exact picture edges at full resolution.

Workflow (UI):
- GUIDE tool (T): drag a ROUGH box around the target. The guide is only a hint: the tool picks
  and snaps its own exact box (yellow "TOOL"), separate from your guide (cyan "GUIDE").
- IGNORE tool (I): drag over regions that are never the target. Ignore regions of approved
  screenshots are reused for others with the same pixel size (same page layout).
- PICK tool (P): click a gray candidate to use it as the guide.
- Right-click the tool's box to reject it, right-click an ignore region to delete it.
- Every guidance change is saved immediately to <image stem>.subject_crop.json next to the image.
- Approve (Enter) saves the crop and adds the screenshot to the training dataset; the model
  retrains, so later sessions with new screenshots start from improved predictions.

Training folder (beside the tool, also the place for a future neural-network model):
    training/subject_cropper_model.json         scorer weights
    training/dataset/<image hash>.json          approved example: final box, guide, ignore/rejected boxes, features
    training/dataset/images/<image hash>.<ext>  copy of the approved screenshot

Usage:
    python IMAGE_subject_cropper.py
    python IMAGE_subject_cropper.py --batch INPUT_FOLDER --output OUTPUT_FOLDER [--threshold 0.5]

Features:
- live preview of the tool's box, your guide, ignore regions and top candidates, crop preview
- guide / ignore / pick tools, reject, undo, keyboard shortcuts, optional exact-guide crop
- per-image sidecar JSON (autosaved), approval-based training dataset with image copies
- batch processing (UI or CLI) honoring sidecar guidance, CSV report, low-confidence review folder

TODO:
- optional deep-learning predictor plugged in beside the classical scorer
- per-site profiles (separate training folders) chosen automatically

STATUS::wip
VERSION::20261214
"""

import argparse
import csv
import hashlib
import json
import os
import queue
import shutil
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np
import tkinter as tk
from tkinter import filedialog, ttk
from PIL import Image, ImageTk


#region CONFIG
SUPPORTED_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
DEFAULT_TRAINING_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "training")
# training/subject_cropper_model.json + training/dataset/<hash>.json + training/dataset/images/<hash>.<ext>
TRAINING_MODEL_FILENAME = "subject_cropper_model.json"
DATASET_SUBFOLDER = "dataset"
DATASET_IMAGES_SUBFOLDER = "images"
# Version-1 single-file examples; migrated into the dataset folder on first load
TRAINING_EXAMPLES_FILENAME = "subject_cropper_examples.json"
# Per-image guidance + result, saved next to each screenshot: shot_001.png -> shot_001.subject_crop.json
SIDECAR_FILE_SUFFIX = ".subject_crop.json"
SIDECAR_VERSION = 1
BATCH_REPORT_FILENAME = "subject_cropper_report.csv"
LOW_CONFIDENCE_SUBFOLDER = "review_low_confidence"
CROP_FILENAME_SUFFIX = "_crop"

# Analysis runs on a copy whose longest side is at most this many pixels
ANALYSIS_MAX_SIDE_PX = 1024
# Local standard deviation (5x5 gray) above which a pixel counts as "content" (not flat UI/background)
FLAT_PIXEL_STD_THRESHOLD = 6.0
# Closing kernels used to merge content into blocks (small = tight blocks, large = merged layout areas)
PROPOSAL_CLOSING_KERNEL_SIZES = (3, 9, 21)
# Fraction of content pixels in a 15x15 window above which an area counts as dense texture (photo-like)
DENSE_TEXTURE_FRACTION = 0.6
MIN_CANDIDATE_SIDE_PX = 24
MIN_CANDIDATE_AREA_FRACTION = 0.004
MAX_CANDIDATE_AREA_FRACTION = 0.92
CANDIDATE_DUPLICATE_IOU = 0.97
# A box edge row/column with less content than this fraction is trimmed away
TIGHTEN_MIN_CONTENT_FRACTION = 0.02
# Margin trimming: edge rows/columns where at least this fraction of pixels match the page color
# (within the per-channel tolerance) are treated as captions/gaps, not part of the picture
BACKGROUND_MARGIN_FRACTION = 0.25
BACKGROUND_COLOR_TOLERANCE = 14
# Flat-color regions: neighbouring pixels differing by more than this (any channel) split regions.
# The background of a displayed image is one flat region whose bounding box is the image block.
FLAT_REGION_COLOR_STEP = 10
# Frame completeness: share of each box side where inside/outside pixels differ by more than this
FRAME_EDGE_STEP = 12
# A candidate strictly inside a framed block (completeness >= this, area <= the fraction) counts as nested
NESTING_FRAME_COMPLETENESS = 0.8
NESTING_MAX_AREA_FRACTION = 0.5
# Width of the rings used to compare a box's border with its surroundings
BORDER_RING_PX = 6
# Final box edges are snapped to the strongest edge line within this many full-res pixels
EDGE_SNAP_RADIUS_PX = 4

# Training
FEATURE_VERSION = 2
POSITIVE_MATCH_IOU = 0.7
NEGATIVE_MAX_IOU = 0.3
MAX_NEGATIVES_PER_IMAGE = 80
MIN_TARGET_IMAGES_TO_TRAIN = 2
# The learned model's blend weight is n / (n + this), n = images with a confirmed target
HEURISTIC_PRIOR_IMAGE_WEIGHT = 5.0
# Same layout = aspect ratio within this relative tolerance
LAYOUT_ASPECT_TOLERANCE = 0.03
# Candidates mostly covered by ignore regions (or matching a rejected box) are never picked
IGNORE_EXCLUSION_FRACTION = 0.5
REJECTED_EXCLUSION_IOU = 0.6
# Guidance: the user's guide box is rough. Candidates overlapping it by at least GUIDE_MIN_IOU are
# ranked by GUIDE_AGREEMENT_WEIGHT * overlap + (1 - weight) * target score; with no matching
# candidate the guide is snapped to picture edges searched within GUIDE_SNAP_FRACTION of its size.
GUIDE_MIN_IOU = 0.3
GUIDE_AGREEMENT_WEIGHT = 0.6
GUIDE_SNAP_FRACTION = 0.2

DEFAULT_CONFIDENCE_THRESHOLD = 0.5
DISPLAYED_CANDIDATE_COUNT = 8

UI_BACKGROUND_COLOR = "#101010"
PANEL_BACKGROUND_COLOR = "#1b1b1b"
TEXT_FOREGROUND_COLOR = "#dcdcdc"
ENTRY_BACKGROUND_COLOR = "#0f0f0f"
PREDICTED_BOX_COLOR = "#ffd23f"
GUIDE_BOX_COLOR = "#00e0ff"
APPROVED_BOX_COLOR = "#52c41a"
IGNORE_BOX_COLOR = "#ff4d4f"
CANDIDATE_BOX_COLOR = "#7a7a7a"
HEADER_FONT = ("Segoe UI", 12, "bold")
KEYBOARD_HINT_TEXT = ("T guide  |  I ignore  |  P pick  |  Enter approve + next  |  \u2190/\u2192 prev/next  |  "
                      "right-click: reject tool box / delete ignore  |  Ctrl+Z undo  |  Del clear guide")

#endregion


#region BOXUTIL
# Boxes are (x, y, width, height) tuples of ints

def box_area(box) -> int:
    return max(0, int(box[2])) * max(0, int(box[3]))


def box_intersection_area(first_box, second_box) -> int:
    overlap_width = min(first_box[0] + first_box[2], second_box[0] + second_box[2]) - max(first_box[0], second_box[0])
    overlap_height = min(first_box[1] + first_box[3], second_box[1] + second_box[3]) - max(first_box[1], second_box[1])
    return max(0, overlap_width) * max(0, overlap_height)


def box_iou(first_box, second_box) -> float:
    intersection_area = box_intersection_area(first_box, second_box)
    union_area = box_area(first_box) + box_area(second_box) - intersection_area
    return intersection_area / union_area if union_area > 0 else 0.0


def clamp_box(box, image_width: int, image_height: int):
    left = int(min(max(0, box[0]), max(0, image_width - 1)))
    top = int(min(max(0, box[1]), max(0, image_height - 1)))
    right = int(min(image_width, max(left + 1, box[0] + box[2])))
    bottom = int(min(image_height, max(top + 1, box[1] + box[3])))
    return left, top, right - left, bottom - top


def grow_box(box, margin_px: int, image_width: int, image_height: int):
    return clamp_box((box[0] - margin_px, box[1] - margin_px, box[2] + 2 * margin_px, box[3] + 2 * margin_px), image_width, image_height)


def scale_box(box, scale_factor: float):
    return (int(round(box[0] * scale_factor)), int(round(box[1] * scale_factor)),
            max(1, int(round(box[2] * scale_factor))), max(1, int(round(box[3] * scale_factor))))


def normalize_box(box, image_width: int, image_height: int):
    return (box[0] / image_width, box[1] / image_height, box[2] / image_width, box[3] / image_height)


def denormalize_box(normalized_box, image_width: int, image_height: int):
    return clamp_box((int(round(normalized_box[0] * image_width)), int(round(normalized_box[1] * image_height)),
                      int(round(normalized_box[2] * image_width)), int(round(normalized_box[3] * image_height))),
                     image_width, image_height)


def box_from_corners(first_x, first_y, second_x, second_y):
    return int(min(first_x, second_x)), int(min(first_y, second_y)), int(abs(second_x - first_x)), int(abs(second_y - first_y))


def box_edges(box) -> Tuple[int, int, int, int]:
    """(left, top, right, bottom) with exclusive right/bottom."""
    return box[0], box[1], box[0] + box[2], box[1] + box[3]


def box_contains_point(box, point_x, point_y) -> bool:
    return box[0] <= point_x < box[0] + box[2] and box[1] <= point_y < box[1] + box[3]

#endregion


#region IMGUTIL
def load_image_bgr(image_path: str) -> Optional[np.ndarray]:
    """Read any supported image (unicode-safe); transparent pixels are composited on white."""
    try:
        raw_bytes = np.fromfile(image_path, dtype=np.uint8)
    except OSError:
        return None
    decoded_image = cv2.imdecode(raw_bytes, cv2.IMREAD_UNCHANGED)
    if decoded_image is None:
        return None
    if decoded_image.ndim == 2:
        return cv2.cvtColor(decoded_image, cv2.COLOR_GRAY2BGR)
    if decoded_image.shape[2] == 4:
        alpha_channel = decoded_image[:, :, 3:4].astype(np.float32) / 255.0
        color_channels = decoded_image[:, :, :3].astype(np.float32)
        return (color_channels * alpha_channel + 255.0 * (1.0 - alpha_channel)).astype(np.uint8)
    return decoded_image[:, :, :3]


def save_png_image(output_path: str, image_bgr: np.ndarray) -> bool:
    encode_succeeded, encoded_png = cv2.imencode(".png", image_bgr)
    if not encode_succeeded:
        return False
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    encoded_png.tofile(output_path)
    return True


def image_content_hash(image_path: str) -> str:
    """Identity of a screenshot by content, so renamed/moved files keep their saved example."""
    content_hasher = hashlib.sha1()
    with open(image_path, "rb") as image_file:
        for file_chunk in iter(lambda: image_file.read(1 << 20), b""):
            content_hasher.update(file_chunk)
    return content_hasher.hexdigest()


def list_images_in_folder(folder_path: str) -> List[str]:
    return sorted(os.path.join(folder_path, file_name) for file_name in os.listdir(folder_path)
                  if file_name.lower().endswith(SUPPORTED_IMAGE_EXTENSIONS))


def crop_output_path(output_folder: str, image_path: str) -> str:
    image_stem = os.path.splitext(os.path.basename(image_path))[0]
    return os.path.join(output_folder, f"{image_stem}{CROP_FILENAME_SUFFIX}.png")


def crop_image(image_bgr: np.ndarray, box) -> np.ndarray:
    crop_left, crop_top, crop_width, crop_height = clamp_box(box, image_bgr.shape[1], image_bgr.shape[0])
    return image_bgr[crop_top:crop_top + crop_height, crop_left:crop_left + crop_width].copy()

#endregion


#region ANALYSIS
@dataclass
class AnalysisMaps:
    """Per-image maps computed once on the downscaled analysis copy and shared by all candidates."""
    analysis_scale: float  # analysis pixels per source pixel
    analysis_bgr: np.ndarray
    analysis_gray: np.ndarray
    content_mask: np.ndarray  # uint8 0/1: pixel is not flat
    edge_mask: np.ndarray  # uint8 0/1: Canny edge
    content_integral: np.ndarray
    edge_integral: np.ndarray
    saturation_integral: np.ndarray
    color_integral: np.ndarray

    @property
    def analysis_width(self) -> int:
        return self.analysis_gray.shape[1]

    @property
    def analysis_height(self) -> int:
        return self.analysis_gray.shape[0]


def integral_box_sum(integral_image: np.ndarray, box):
    box_left, box_top, box_width, box_height = box
    return (integral_image[box_top + box_height, box_left + box_width] - integral_image[box_top, box_left + box_width]
            - integral_image[box_top + box_height, box_left] + integral_image[box_top, box_left])


def compute_analysis_maps(image_bgr: np.ndarray) -> AnalysisMaps:
    source_height, source_width = image_bgr.shape[:2]
    analysis_scale = min(1.0, ANALYSIS_MAX_SIDE_PX / max(source_height, source_width))
    if analysis_scale < 1.0:
        analysis_size = (max(1, int(round(source_width * analysis_scale))), max(1, int(round(source_height * analysis_scale))))
        analysis_bgr = cv2.resize(image_bgr, analysis_size, interpolation=cv2.INTER_AREA)
    else:
        analysis_bgr = image_bgr.copy()
    analysis_gray = cv2.cvtColor(analysis_bgr, cv2.COLOR_BGR2GRAY)
    gray_float = analysis_gray.astype(np.float32)
    local_mean = cv2.boxFilter(gray_float, -1, (5, 5))
    local_mean_of_squares = cv2.boxFilter(gray_float * gray_float, -1, (5, 5))
    local_std = np.sqrt(np.maximum(local_mean_of_squares - local_mean * local_mean, 0.0))
    content_mask = (local_std > FLAT_PIXEL_STD_THRESHOLD).astype(np.uint8)
    edge_mask = (cv2.Canny(analysis_gray, 60, 160) > 0).astype(np.uint8)
    saturation_channel = cv2.cvtColor(analysis_bgr, cv2.COLOR_BGR2HSV)[:, :, 1]
    return AnalysisMaps(
        analysis_scale=analysis_scale,
        analysis_bgr=analysis_bgr,
        analysis_gray=analysis_gray,
        content_mask=content_mask,
        edge_mask=edge_mask,
        content_integral=cv2.integral(content_mask, sdepth=cv2.CV_64F),
        edge_integral=cv2.integral(edge_mask, sdepth=cv2.CV_64F),
        saturation_integral=cv2.integral(saturation_channel, sdepth=cv2.CV_64F),
        color_integral=cv2.integral(analysis_bgr, sdepth=cv2.CV_64F),
    )

#endregion


#region PROPOSE
def connected_component_boxes(binary_mask: np.ndarray) -> List[Tuple[int, int, int, int]]:
    component_count, _, component_stats, _ = cv2.connectedComponentsWithStats(binary_mask, connectivity=8)
    return [tuple(int(stat_value) for stat_value in component_stats[component_index, :4])
            for component_index in range(1, component_count)]


def tighten_box_to_content(content_mask: np.ndarray, box):
    """Trim box edges whose rows/columns hold (almost) no content pixels."""
    box_left, box_top, box_width, box_height = box
    box_content = content_mask[box_top:box_top + box_height, box_left:box_left + box_width]
    if box_content.size == 0:
        return box
    content_rows = np.flatnonzero(box_content.mean(axis=1) >= TIGHTEN_MIN_CONTENT_FRACTION)
    content_columns = np.flatnonzero(box_content.mean(axis=0) >= TIGHTEN_MIN_CONTENT_FRACTION)
    if content_rows.size == 0 or content_columns.size == 0:
        return box
    return (box_left + int(content_columns[0]), box_top + int(content_rows[0]),
            int(content_columns[-1] - content_columns[0] + 1), int(content_rows[-1] - content_rows[0] + 1))


def trim_background_margins(analysis_maps: AnalysisMaps, box):
    """
    Strip edge rows/columns that are mostly the surrounding page color (captions, text lines and
    gaps that got merged onto a picture). Photos have almost no page-colored pixels per row.
    """
    analysis_width, analysis_height = analysis_maps.analysis_width, analysis_maps.analysis_height
    box_left, box_top, box_width, box_height = box
    outer_ring_box = grow_box(box, BORDER_RING_PX, analysis_width, analysis_height)
    ring_pixels = np.concatenate([
        analysis_maps.analysis_bgr[outer_ring_box[1]:box_top, outer_ring_box[0]:outer_ring_box[0] + outer_ring_box[2]].reshape(-1, 3),
        analysis_maps.analysis_bgr[box_top + box_height:outer_ring_box[1] + outer_ring_box[3], outer_ring_box[0]:outer_ring_box[0] + outer_ring_box[2]].reshape(-1, 3),
        analysis_maps.analysis_bgr[box_top:box_top + box_height, outer_ring_box[0]:box_left].reshape(-1, 3),
        analysis_maps.analysis_bgr[box_top:box_top + box_height, box_left + box_width:outer_ring_box[0] + outer_ring_box[2]].reshape(-1, 3)])
    if len(ring_pixels) == 0:
        return box
    page_color = np.median(ring_pixels, axis=0)
    box_pixels = analysis_maps.analysis_bgr[box_top:box_top + box_height, box_left:box_left + box_width].astype(np.int16)
    page_colored_pixels = np.all(np.abs(box_pixels - page_color) < BACKGROUND_COLOR_TOLERANCE, axis=2)
    # A caption is separated from the picture by page-colored gap rows: keep the longest run of picture rows
    photo_row_run = longest_true_run(page_colored_pixels.mean(axis=1) < BACKGROUND_MARGIN_FRACTION)
    photo_column_run = longest_true_run(page_colored_pixels.mean(axis=0) < BACKGROUND_MARGIN_FRACTION)
    if photo_row_run is None or photo_column_run is None:
        return box
    return (box_left + photo_column_run[0], box_top + photo_row_run[0],
            photo_column_run[1] - photo_column_run[0], photo_row_run[1] - photo_row_run[0])


def longest_true_run(boolean_values: np.ndarray) -> Optional[Tuple[int, int]]:
    """[start, end) of the longest run of True values, or None."""
    padded_values = np.concatenate(([0], boolean_values.astype(np.int8), [0]))
    run_edges = np.flatnonzero(np.diff(padded_values))
    if run_edges.size == 0:
        return None
    run_starts, run_ends = run_edges[0::2], run_edges[1::2]
    longest_run_index = int(np.argmax(run_ends - run_starts))
    return int(run_starts[longest_run_index]), int(run_ends[longest_run_index])


def flat_region_boxes(analysis_maps: AnalysisMaps, minimum_region_pixels: int) -> List[Tuple[int, int, int, int]]:
    """Bounding boxes of large flat-color regions (e.g. the plain background of a displayed image)."""
    analysis_colors = analysis_maps.analysis_bgr.astype(np.int16)
    horizontal_steps = np.abs(np.diff(analysis_colors, axis=1)).max(axis=2) > FLAT_REGION_COLOR_STEP
    vertical_steps = np.abs(np.diff(analysis_colors, axis=0)).max(axis=2) > FLAT_REGION_COLOR_STEP
    color_edge_mask = np.zeros(analysis_maps.analysis_gray.shape, dtype=bool)
    color_edge_mask[:, 1:] |= horizontal_steps
    color_edge_mask[:, :-1] |= horizontal_steps
    color_edge_mask[1:, :] |= vertical_steps
    color_edge_mask[:-1, :] |= vertical_steps
    component_count, _, component_stats, _ = cv2.connectedComponentsWithStats((~color_edge_mask).astype(np.uint8), connectivity=4)
    return [tuple(int(stat_value) for stat_value in component_stats[component_index, :4]) for component_index in range(1, component_count)
            if component_stats[component_index, cv2.CC_STAT_AREA] >= minimum_region_pixels]


def propose_candidate_boxes(analysis_maps: AnalysisMaps) -> List[Tuple[int, int, int, int]]:
    """Candidate target boxes in analysis coordinates (deduplicated, size-filtered, tightened)."""
    analysis_width, analysis_height = analysis_maps.analysis_width, analysis_maps.analysis_height
    image_area = analysis_width * analysis_height
    raw_boxes: List[Tuple[Tuple[int, int, int, int], int]] = []  # (box, growth margin before tightening)
    for closing_kernel_size in PROPOSAL_CLOSING_KERNEL_SIZES:
        closing_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (closing_kernel_size, closing_kernel_size))
        closed_content = cv2.morphologyEx(analysis_maps.content_mask, cv2.MORPH_CLOSE, closing_kernel)
        raw_boxes.extend((component_box, 2) for component_box in connected_component_boxes(closed_content))
    content_density = cv2.boxFilter(analysis_maps.content_mask.astype(np.float32), -1, (15, 15))
    dense_texture_mask = (content_density > DENSE_TEXTURE_FRACTION).astype(np.uint8)
    dense_texture_mask = cv2.morphologyEx(dense_texture_mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)))
    raw_boxes.extend((component_box, 10) for component_box in connected_component_boxes(dense_texture_mask))
    edge_contours, _ = cv2.findContours(analysis_maps.edge_mask * 255, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for edge_contour in edge_contours:
        contour_box = cv2.boundingRect(edge_contour)
        if box_area(contour_box) < MIN_CANDIDATE_AREA_FRACTION * image_area:
            continue
        approximated_polygon = cv2.approxPolyDP(edge_contour, 0.02 * cv2.arcLength(edge_contour, True), True)
        if len(approximated_polygon) == 4:
            raw_boxes.append((tuple(int(value) for value in contour_box), 2))

    candidate_boxes: List[Tuple[int, int, int, int]] = []

    def keep_candidate(candidate_box):
        area_fraction = box_area(candidate_box) / image_area
        if (candidate_box[2] < MIN_CANDIDATE_SIDE_PX or candidate_box[3] < MIN_CANDIDATE_SIDE_PX
                or not MIN_CANDIDATE_AREA_FRACTION <= area_fraction <= MAX_CANDIDATE_AREA_FRACTION):
            return False
        if any(box_iou(candidate_box, kept_box) >= CANDIDATE_DUPLICATE_IOU for kept_box in candidate_boxes):
            return False
        candidate_boxes.append(candidate_box)
        return True

    # Flat regions first (they are pixel-exact and win near-duplicate ties). They are not tightened:
    # a mostly-plain image background has almost no "content" near its edges.
    for region_box in flat_region_boxes(analysis_maps, int(0.25 * MIN_CANDIDATE_AREA_FRACTION * image_area)):
        keep_candidate(grow_box(region_box, 1, analysis_width, analysis_height))
    for raw_box, growth_margin in raw_boxes:
        tightened_box = tighten_box_to_content(analysis_maps.content_mask, grow_box(raw_box, growth_margin, analysis_width, analysis_height))
        if keep_candidate(tightened_box):
            keep_candidate(trim_background_margins(analysis_maps, tightened_box))
    return candidate_boxes


def snap_box_to_edges(image_gray: np.ndarray, box, snap_radius_px: int = EDGE_SNAP_RADIUS_PX):
    """Move each box edge to the strongest straight intensity step nearby (pixel-exact crops)."""
    image_height, image_width = image_gray.shape[:2]
    gray_float = image_gray.astype(np.float32)
    box_left, box_top, box_width, box_height = clamp_box(box, image_width, image_height)
    box_right, box_bottom = box_left + box_width, box_top + box_height  # exclusive

    def strongest_boundary(current_boundary, boundary_limit, step_strength_at):
        candidate_boundaries = range(max(1, current_boundary - snap_radius_px), min(boundary_limit - 1, current_boundary + snap_radius_px) + 1)
        strengths = {candidate: step_strength_at(candidate) for candidate in candidate_boundaries}
        if not strengths:
            return current_boundary
        best_boundary = max(strengths, key=strengths.get)
        current_strength = strengths.get(current_boundary, 0.0)
        # Only move when there is a clear edge (photos on white backgrounds have none)
        if strengths[best_boundary] >= 12.0 and strengths[best_boundary] > 1.5 * current_strength:
            return best_boundary
        return current_boundary

    def column_step(boundary_column):
        return float(np.mean(np.abs(gray_float[box_top:box_bottom, boundary_column] - gray_float[box_top:box_bottom, boundary_column - 1])))

    def row_step(boundary_row):
        return float(np.mean(np.abs(gray_float[boundary_row, box_left:box_right] - gray_float[boundary_row - 1, box_left:box_right])))

    snapped_left = strongest_boundary(box_left, image_width, column_step)
    snapped_right = strongest_boundary(box_right, image_width, column_step)
    snapped_top = strongest_boundary(box_top, image_height, row_step)
    snapped_bottom = strongest_boundary(box_bottom, image_height, row_step)
    if snapped_right - snapped_left < 2 or snapped_bottom - snapped_top < 2:
        return box_left, box_top, box_width, box_height
    return snapped_left, snapped_top, snapped_right - snapped_left, snapped_bottom - snapped_top

#endregion


#region FEATURES
FEATURE_NAMES = (
    "area_fraction", "large_area_excess", "small_area_shortfall", "aspect_skew", "center_x", "center_y",
    "content_fraction", "edge_density", "mean_saturation", "color_richness", "gray_entropy", "two_tone_fraction",
    "outside_flat_fraction", "border_contrast", "page_margin_fraction", "frame_completeness", "touches_image_border",
    "nested_in_frame", "ignore_overlap", "layout_match", "rejected_overlap",
)


@dataclass
class CandidateContext:
    """Per-image hints in analysis coordinates (ignore/rejected) and normalized layout targets."""
    ignore_boxes: List[Tuple[int, int, int, int]] = field(default_factory=list)
    rejected_boxes: List[Tuple[int, int, int, int]] = field(default_factory=list)
    layout_target_boxes_normalized: List[Tuple[float, float, float, float]] = field(default_factory=list)


def frame_completeness(analysis_gray: np.ndarray, box) -> float:
    """
    How completely the box is framed: for each side, the share of positions where the pixel just
    inside differs from the pixel just outside AND the outside pixel matches that side's typical
    outside color (a uniform page, not more texture). Returns the weakest side (0 if a side is on
    the screenshot border). Image blocks on a page are framed on all four sides; text, UI and
    boxes cut from the inside of a picture are not.
    """
    image_height, image_width = analysis_gray.shape[:2]
    box_left, box_top, box_width, box_height = box
    box_right, box_bottom = box_left + box_width, box_top + box_height
    if box_left < 2 or box_top < 2 or box_right > image_width - 2 or box_bottom > image_height - 2 or box_width < 4 or box_height < 4:
        return 0.0
    gray_int = analysis_gray.astype(np.int16)
    side_pixel_pairs = (
        (gray_int[box_top:box_bottom, box_left + 1], gray_int[box_top:box_bottom, box_left - 2]),
        (gray_int[box_top:box_bottom, box_right - 2], gray_int[box_top:box_bottom, box_right + 1]),
        (gray_int[box_top + 1, box_left:box_right], gray_int[box_top - 2, box_left:box_right]),
        (gray_int[box_bottom - 2, box_left:box_right], gray_int[box_bottom + 1, box_left:box_right]),
    )
    return float(min(np.mean((np.abs(inside_pixels - outside_pixels) > FRAME_EDGE_STEP)
                             & (np.abs(outside_pixels - np.median(outside_pixels)) <= FRAME_EDGE_STEP))
                     for inside_pixels, outside_pixels in side_pixel_pairs))


def compute_candidate_features(analysis_maps: AnalysisMaps, box, candidate_context: CandidateContext) -> np.ndarray:
    analysis_width, analysis_height = analysis_maps.analysis_width, analysis_maps.analysis_height
    box = clamp_box(box, analysis_width, analysis_height)
    box_left, box_top, box_width, box_height = box
    candidate_area = box_area(box)
    area_fraction = candidate_area / (analysis_width * analysis_height)

    outer_ring_box = grow_box(box, BORDER_RING_PX, analysis_width, analysis_height)
    outer_ring_area = box_area(outer_ring_box) - candidate_area
    outer_ring_content = integral_box_sum(analysis_maps.content_integral, outer_ring_box) - integral_box_sum(analysis_maps.content_integral, box)
    outside_flat_fraction = 1.0 - outer_ring_content / outer_ring_area if outer_ring_area > 0 else 0.0
    inner_ring_margin = min(BORDER_RING_PX, box_width // 4, box_height // 4)
    inner_box = (box_left + inner_ring_margin, box_top + inner_ring_margin, box_width - 2 * inner_ring_margin, box_height - 2 * inner_ring_margin)
    inner_ring_area = candidate_area - box_area(inner_box)
    if outer_ring_area > 0 and inner_ring_area > 0:
        inner_ring_color = (integral_box_sum(analysis_maps.color_integral, box) - integral_box_sum(analysis_maps.color_integral, inner_box)) / inner_ring_area
        outer_ring_color = (integral_box_sum(analysis_maps.color_integral, outer_ring_box) - integral_box_sum(analysis_maps.color_integral, box)) / outer_ring_area
        border_contrast = float(np.mean(np.abs(inner_ring_color - outer_ring_color))) / 255.0
    else:
        border_contrast = 0.0

    # Pixel statistics on a nearest-neighbour sample (keeps exact text/antialias colors)
    sampled_crop = cv2.resize(analysis_maps.analysis_bgr[box_top:box_top + box_height, box_left:box_left + box_width], (48, 48),
                              interpolation=cv2.INTER_NEAREST)
    quantized_colors = (sampled_crop >> 4).astype(np.int32)
    color_codes = quantized_colors[:, :, 0] * 256 + quantized_colors[:, :, 1] * 16 + quantized_colors[:, :, 2]
    color_richness = min(1.0, len(np.unique(color_codes)) / 400.0)
    gray_histogram = np.bincount((cv2.cvtColor(sampled_crop, cv2.COLOR_BGR2GRAY) >> 3).ravel(), minlength=32).astype(np.float64)
    gray_probabilities = gray_histogram / gray_histogram.sum()
    nonzero_probabilities = gray_probabilities[gray_probabilities > 0]
    gray_entropy = float(-(nonzero_probabilities * np.log2(nonzero_probabilities)).sum()) / 5.0
    two_tone_fraction = float(np.sort(gray_probabilities)[-2:].sum())
    page_margin_fraction = 1.0 - box_area(trim_background_margins(analysis_maps, box)) / candidate_area
    touches_image_border = float(box_left <= 1 or box_top <= 1 or box_left + box_width >= analysis_width - 1
                                 or box_top + box_height >= analysis_height - 1)

    ignore_overlap = min(1.0, sum(box_intersection_area(box, ignore_box) for ignore_box in candidate_context.ignore_boxes) / max(1, candidate_area))
    rejected_overlap = max((box_iou(box, rejected_box) for rejected_box in candidate_context.rejected_boxes), default=0.0)
    normalized_candidate = normalize_box(box, analysis_width, analysis_height)
    layout_match = max((box_iou(normalized_candidate, layout_box) for layout_box in candidate_context.layout_target_boxes_normalized), default=0.0)

    return np.array([
        area_fraction,
        max(0.0, area_fraction - 0.5) * 2.0,
        max(0.0, 0.02 - area_fraction) * 50.0,
        min(1.0, abs(np.log(box_width / box_height)) / 2.0),
        (box_left + box_width / 2) / analysis_width,
        (box_top + box_height / 2) / analysis_height,
        integral_box_sum(analysis_maps.content_integral, box) / candidate_area,
        integral_box_sum(analysis_maps.edge_integral, box) / candidate_area,
        integral_box_sum(analysis_maps.saturation_integral, box) / candidate_area / 255.0,
        color_richness,
        gray_entropy,
        two_tone_fraction,
        outside_flat_fraction,
        border_contrast,
        page_margin_fraction,
        frame_completeness(analysis_maps.analysis_gray, box),
        touches_image_border,
        0.0,  # nested_in_frame: filled by compute_feature_matrix (needs the other candidates)
        ignore_overlap,
        layout_match,
        rejected_overlap,
    ], dtype=np.float64)

def compute_feature_matrix(analysis_maps: AnalysisMaps, boxes, candidate_context: CandidateContext) -> np.ndarray:
    """Feature rows for a set of boxes, including features that compare boxes with each other."""
    if not boxes:
        return np.zeros((0, len(FEATURE_NAMES)))
    feature_matrix = np.array([compute_candidate_features(analysis_maps, box, candidate_context) for box in boxes])
    frame_column, area_column = FEATURE_NAMES.index("frame_completeness"), FEATURE_NAMES.index("area_fraction")
    nested_column = FEATURE_NAMES.index("nested_in_frame")
    framed_blocks = [(box, feature_row[area_column]) for box, feature_row in zip(boxes, feature_matrix)
                     if feature_row[frame_column] >= NESTING_FRAME_COMPLETENESS and feature_row[area_column] <= NESTING_MAX_AREA_FRACTION]
    for box_index, box in enumerate(boxes):
        # Inside a smaller-than-half-page framed block = probably the subject *within* the displayed image
        feature_matrix[box_index, nested_column] = float(any(
            framed_box[0] + 2 <= box[0] and framed_box[1] + 2 <= box[1]
            and box[0] + box[2] + 2 <= framed_box[0] + framed_box[2] and box[1] + box[3] + 2 <= framed_box[1] + framed_box[3]
            and box_area(framed_box) >= 1.5 * box_area(box)
            for framed_box, _ in framed_blocks))
    return feature_matrix

#endregion


#region SCORER
# Hand-tuned prior: photo-like content (many colors, broad histogram) on flat surroundings,
# not two-tone text, not covering most of the page, never inside ignore/rejected regions.
HEURISTIC_FEATURE_WEIGHTS = {
    "area_fraction": 3.0, "large_area_excess": -6.0, "small_area_shortfall": -2.0, "aspect_skew": -1.5,
    "content_fraction": 1.5, "color_richness": 4.0, "gray_entropy": 2.0, "two_tone_fraction": -5.0,
    "outside_flat_fraction": 3.0, "border_contrast": 2.0, "mean_saturation": 1.0, "page_margin_fraction": -12.0,
    "frame_completeness": 6.0, "touches_image_border": -3.0, "nested_in_frame": -4.0,
    "ignore_overlap": -8.0, "layout_match": 3.0, "rejected_overlap": -10.0,
}
HEURISTIC_BIAS = -5.0


def sigmoid(values: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(values, -50, 50)))


class TargetScorer:
    """Heuristic prior blended with a logistic-regression model trained on saved examples."""

    def __init__(self):
        self.heuristic_weights = np.array([HEURISTIC_FEATURE_WEIGHTS.get(feature_name, 0.0) for feature_name in FEATURE_NAMES])
        self.learned_weights: Optional[np.ndarray] = None
        self.learned_bias = 0.0
        self.feature_means = np.zeros(len(FEATURE_NAMES))
        self.feature_stds = np.ones(len(FEATURE_NAMES))
        self.trained_image_count = 0

    @property
    def is_trained(self) -> bool:
        return self.learned_weights is not None

    @property
    def learned_blend_weight(self) -> float:
        if not self.is_trained:
            return 0.0
        return self.trained_image_count / (self.trained_image_count + HEURISTIC_PRIOR_IMAGE_WEIGHT)

    def heuristic_probabilities(self, feature_matrix: np.ndarray) -> np.ndarray:
        return sigmoid(feature_matrix @ self.heuristic_weights + HEURISTIC_BIAS)

    def learned_probabilities(self, feature_matrix: np.ndarray) -> np.ndarray:
        standardized_features = (feature_matrix - self.feature_means) / self.feature_stds
        return sigmoid(standardized_features @ self.learned_weights + self.learned_bias)

    def score(self, feature_matrix: np.ndarray) -> np.ndarray:
        feature_matrix = np.atleast_2d(feature_matrix)
        heuristic_scores = self.heuristic_probabilities(feature_matrix)
        if not self.is_trained:
            return heuristic_scores
        blend_weight = self.learned_blend_weight
        return blend_weight * self.learned_probabilities(feature_matrix) + (1.0 - blend_weight) * heuristic_scores

    def fit(self, feature_matrix: np.ndarray, labels: np.ndarray, trained_image_count: int,
            l2_strength: float = 0.01, iteration_count: int = 1500, learning_rate: float = 0.5) -> bool:
        """Balanced logistic regression by gradient descent. Returns False if one class is missing."""
        labels = np.asarray(labels, dtype=np.float64)
        positive_count, negative_count = int(labels.sum()), int(len(labels) - labels.sum())
        if positive_count == 0 or negative_count == 0:
            return False
        self.feature_means = feature_matrix.mean(axis=0)
        self.feature_stds = feature_matrix.std(axis=0)
        self.feature_stds[self.feature_stds < 1e-6] = 1.0
        standardized_features = (feature_matrix - self.feature_means) / self.feature_stds
        sample_weights = np.where(labels > 0.5, len(labels) / (2.0 * positive_count), len(labels) / (2.0 * negative_count))
        weights, bias = np.zeros(len(FEATURE_NAMES)), 0.0
        for _ in range(iteration_count):
            prediction_error = (sigmoid(standardized_features @ weights + bias) - labels) * sample_weights
            weights -= learning_rate * (standardized_features.T @ prediction_error / len(labels) + l2_strength * weights)
            bias -= learning_rate * float(prediction_error.mean())
        self.learned_weights, self.learned_bias = weights, bias
        self.trained_image_count = trained_image_count
        return True

    def to_dict(self) -> dict:
        return {
            "feature_version": FEATURE_VERSION, "feature_names": list(FEATURE_NAMES),
            "weights": None if self.learned_weights is None else self.learned_weights.tolist(),
            "bias": self.learned_bias, "means": self.feature_means.tolist(), "stds": self.feature_stds.tolist(),
            "trained_image_count": self.trained_image_count,
        }

    @classmethod
    def from_dict(cls, model_data: dict) -> "TargetScorer":
        loaded_scorer = cls()
        if model_data.get("feature_version") == FEATURE_VERSION and model_data.get("weights") is not None:
            loaded_scorer.learned_weights = np.array(model_data["weights"], dtype=np.float64)
            loaded_scorer.learned_bias = float(model_data["bias"])
            loaded_scorer.feature_means = np.array(model_data["means"], dtype=np.float64)
            loaded_scorer.feature_stds = np.array(model_data["stds"], dtype=np.float64)
            loaded_scorer.trained_image_count = int(model_data.get("trained_image_count", 0))
        return loaded_scorer

#endregion


#region SIDECAR
def tuple_box(box) -> Optional[Tuple[int, int, int, int]]:
    return tuple(int(value) for value in box) if box is not None else None


def write_json_atomically(json_path: str, json_data: dict):
    os.makedirs(os.path.dirname(os.path.abspath(json_path)), exist_ok=True)
    temporary_path = json_path + ".tmp"
    with open(temporary_path, "w", encoding="utf-8") as json_file:
        json.dump(json_data, json_file, indent=1)
    os.replace(temporary_path, json_path)


@dataclass
class ImageAnnotation:
    """
    Everything known about one screenshot, saved as <image stem>.subject_crop.json next to it.
    The guide box is the user's rough hint; result_box is the tool's own (exact) target box.
    """
    image_file: str
    image_hash: str = ""
    image_width: int = 0
    image_height: int = 0
    target_hint_box: Optional[Tuple[int, int, int, int]] = None
    ignore_boxes: List[Tuple[int, int, int, int]] = field(default_factory=list)
    rejected_boxes: List[Tuple[int, int, int, int]] = field(default_factory=list)
    result_box: Optional[Tuple[int, int, int, int]] = None
    result_score: float = 0.0
    result_source: str = ""  # predicted | guided | exact_guide | approved
    approved: bool = False
    updated_time: float = 0.0

    @property
    def has_guidance(self) -> bool:
        return bool(self.target_hint_box or self.ignore_boxes or self.rejected_boxes)

    def to_dict(self) -> dict:
        annotation_data = dict(self.__dict__)
        annotation_data["sidecar_version"] = SIDECAR_VERSION
        return annotation_data

    @classmethod
    def from_dict(cls, annotation_data: dict) -> "ImageAnnotation":
        loaded_annotation = cls(**{key: value for key, value in annotation_data.items() if key in cls.__dataclass_fields__})
        loaded_annotation.target_hint_box = tuple_box(loaded_annotation.target_hint_box)
        loaded_annotation.result_box = tuple_box(loaded_annotation.result_box)
        loaded_annotation.ignore_boxes = [tuple_box(ignore_box) for ignore_box in loaded_annotation.ignore_boxes]
        loaded_annotation.rejected_boxes = [tuple_box(rejected_box) for rejected_box in loaded_annotation.rejected_boxes]
        return loaded_annotation


def sidecar_path_for(image_path: str) -> str:
    return os.path.splitext(image_path)[0] + SIDECAR_FILE_SUFFIX


def load_sidecar(image_path: str) -> Optional[ImageAnnotation]:
    sidecar_path = sidecar_path_for(image_path)
    if not os.path.isfile(sidecar_path):
        return None
    try:
        with open(sidecar_path, encoding="utf-8") as sidecar_file:
            return ImageAnnotation.from_dict(json.load(sidecar_file))
    except (OSError, ValueError, TypeError):
        return None


def save_sidecar(image_path: str, image_annotation: ImageAnnotation):
    image_annotation.updated_time = time.time()
    write_json_atomically(sidecar_path_for(image_path), image_annotation.to_dict())

#endregion


#region STORE
@dataclass
class ImageExample:
    """One approved screenshot in the training dataset. Boxes are in full-resolution source pixels."""
    image_hash: str
    image_path: str
    image_width: int
    image_height: int
    target_box: Optional[Tuple[int, int, int, int]] = None  # approved final box
    target_hint_box: Optional[Tuple[int, int, int, int]] = None  # the rough guide that led to it
    ignore_boxes: List[Tuple[int, int, int, int]] = field(default_factory=list)
    rejected_boxes: List[Tuple[int, int, int, int]] = field(default_factory=list)
    target_source: str = "approved"  # approved | legacy_rough (migrated, refined on next refresh) | refined_legacy
    image_copy_file: str = ""  # file name inside dataset/images
    positive_features: List[List[float]] = field(default_factory=list)
    negative_features: List[List[float]] = field(default_factory=list)
    feature_version: int = FEATURE_VERSION
    updated_time: float = 0.0

    def to_dict(self) -> dict:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, example_data: dict) -> "ImageExample":
        loaded_example = cls(**{key: value for key, value in example_data.items() if key in cls.__dataclass_fields__})
        loaded_example.target_box = tuple_box(loaded_example.target_box)
        loaded_example.target_hint_box = tuple_box(loaded_example.target_hint_box)
        loaded_example.ignore_boxes = [tuple_box(ignore_box) for ignore_box in loaded_example.ignore_boxes]
        loaded_example.rejected_boxes = [tuple_box(rejected_box) for rejected_box in loaded_example.rejected_boxes]
        return loaded_example


class TrainingStore:
    """
    The training folder beside the tool:
        training/subject_cropper_model.json        current scorer weights
        training/dataset/<image hash>.json         one approved example (boxes, guidance, features)
        training/dataset/images/<image hash>.<ext> copy of the screenshot (for retraining / neural nets)
    """

    def __init__(self, training_folder: str = DEFAULT_TRAINING_FOLDER):
        self.training_folder = training_folder
        self.examples_by_hash: Dict[str, ImageExample] = {}
        self.scorer = TargetScorer()
        self._dirty_example_hashes: set = set()
        self._store_lock = threading.RLock()

    @property
    def dataset_folder(self) -> str:
        return os.path.join(self.training_folder, DATASET_SUBFOLDER)

    @property
    def dataset_images_folder(self) -> str:
        return os.path.join(self.dataset_folder, DATASET_IMAGES_SUBFOLDER)

    @property
    def model_path(self) -> str:
        return os.path.join(self.training_folder, TRAINING_MODEL_FILENAME)

    @property
    def legacy_examples_path(self) -> str:
        return os.path.join(self.training_folder, TRAINING_EXAMPLES_FILENAME)

    def example_json_path(self, image_hash: str) -> str:
        return os.path.join(self.dataset_folder, f"{image_hash}.json")

    def load(self) -> "TrainingStore":
        with self._store_lock:
            self.examples_by_hash, self._dirty_example_hashes = {}, set()
            if os.path.isdir(self.dataset_folder):
                for file_name in sorted(os.listdir(self.dataset_folder)):
                    if not file_name.endswith(".json"):
                        continue
                    try:
                        with open(os.path.join(self.dataset_folder, file_name), encoding="utf-8") as example_file:
                            loaded_example = ImageExample.from_dict(json.load(example_file))
                    except (OSError, ValueError, TypeError):
                        continue
                    self.examples_by_hash[loaded_example.image_hash] = loaded_example
            self._migrate_legacy_examples()
            self.scorer = TargetScorer()
            if os.path.isfile(self.model_path):
                with open(self.model_path, encoding="utf-8") as model_file:
                    self.scorer = TargetScorer.from_dict(json.load(model_file))
        return self

    def _migrate_legacy_examples(self):
        """Version-1 single-file examples: their target was the user's rough box, so keep it as the guide."""
        if not os.path.isfile(self.legacy_examples_path):
            return
        with open(self.legacy_examples_path, encoding="utf-8") as legacy_file:
            legacy_examples = json.load(legacy_file).get("examples", {})
        for legacy_hash, legacy_data in legacy_examples.items():
            if legacy_hash in self.examples_by_hash:
                continue
            migrated_example = ImageExample.from_dict(legacy_data)
            migrated_example.target_hint_box = migrated_example.target_box
            migrated_example.target_source = "legacy_rough" if migrated_example.target_box else "approved"
            migrated_example.feature_version = 0
            self.examples_by_hash[legacy_hash] = migrated_example
            self._dirty_example_hashes.add(legacy_hash)
        self.save()
        os.replace(self.legacy_examples_path, self.legacy_examples_path + ".migrated")

    def save(self):
        with self._store_lock:
            os.makedirs(self.dataset_folder, exist_ok=True)
            for dirty_hash in sorted(self._dirty_example_hashes):
                if dirty_hash in self.examples_by_hash:
                    write_json_atomically(self.example_json_path(dirty_hash), self.examples_by_hash[dirty_hash].to_dict())
            self._dirty_example_hashes.clear()
            write_json_atomically(self.model_path, self.scorer.to_dict())

    def _copy_image_into_dataset(self, image_example: ImageExample, source_image_path: str) -> bool:
        if not source_image_path or not os.path.isfile(source_image_path):
            return False
        copy_file_name = image_example.image_hash + os.path.splitext(source_image_path)[1].lower()
        copy_path = os.path.join(self.dataset_images_folder, copy_file_name)
        if not os.path.isfile(copy_path):
            os.makedirs(self.dataset_images_folder, exist_ok=True)
            shutil.copy2(source_image_path, copy_path)
        image_example.image_copy_file = copy_file_name
        return True

    def upsert_example(self, image_example: ImageExample, source_image_path: Optional[str] = None):
        with self._store_lock:
            previous_example = self.examples_by_hash.get(image_example.image_hash)
            if not image_example.image_copy_file and previous_example:
                image_example.image_copy_file = previous_example.image_copy_file
            has_dataset_copy = bool(image_example.image_copy_file) and os.path.isfile(
                os.path.join(self.dataset_images_folder, image_example.image_copy_file))
            if source_image_path and not has_dataset_copy:
                self._copy_image_into_dataset(image_example, source_image_path)
            image_example.updated_time = time.time()
            self.examples_by_hash[image_example.image_hash] = image_example
            self._dirty_example_hashes.add(image_example.image_hash)

    def adopt_image_for_example(self, image_hash: str, image_path: str) -> bool:
        """A screenshot matching an example that has no reachable image: copy it into the dataset."""
        with self._store_lock:
            image_example = self.examples_by_hash.get(image_hash)
            if image_example is None or self.example_image_path(image_example):
                return False
            if not self._copy_image_into_dataset(image_example, image_path):
                return False
            self._dirty_example_hashes.add(image_hash)
            return True

    def example_image_path(self, image_example: ImageExample) -> Optional[str]:
        if image_example.image_copy_file:
            copy_path = os.path.join(self.dataset_images_folder, image_example.image_copy_file)
            if os.path.isfile(copy_path):
                return copy_path
        return image_example.image_path if image_example.image_path and os.path.isfile(image_example.image_path) else None

    def remove_example(self, image_hash: str):
        with self._store_lock:
            removed_example = self.examples_by_hash.pop(image_hash, None)
            self._dirty_example_hashes.discard(image_hash)
            if removed_example is None:
                return
            for owned_path in (self.example_json_path(image_hash),
                               os.path.join(self.dataset_images_folder, removed_example.image_copy_file) if removed_example.image_copy_file else ""):
                if owned_path and os.path.isfile(owned_path):
                    os.remove(owned_path)

    def get_example(self, image_hash: Optional[str]) -> Optional[ImageExample]:
        return self.examples_by_hash.get(image_hash) if image_hash else None

    def stale_examples(self) -> List[ImageExample]:
        return [example for example in self.examples_by_hash.values() if example.feature_version != FEATURE_VERSION]

    @property
    def target_image_count(self) -> int:
        return sum(1 for example in self.examples_by_hash.values() if example.target_box and example.feature_version == FEATURE_VERSION)

    def ignore_boxes_for_size(self, image_width: int, image_height: int, exclude_hash: Optional[str] = None):
        """Ignore regions taught on other screenshots with the exact same pixel size (same page layout)."""
        with self._store_lock:
            return [ignore_box for example_hash, example in self.examples_by_hash.items()
                    if example_hash != exclude_hash and (example.image_width, example.image_height) == (image_width, image_height)
                    for ignore_box in example.ignore_boxes]

    def layout_targets_normalized(self, image_width: int, image_height: int, exclude_hash: Optional[str] = None):
        """Normalized approved target boxes from screenshots with the same aspect ratio."""
        target_aspect = image_width / image_height
        with self._store_lock:
            return [normalize_box(example.target_box, example.image_width, example.image_height)
                    for example_hash, example in self.examples_by_hash.items()
                    if example_hash != exclude_hash and example.target_box and example.target_source != "legacy_rough"
                    and abs(example.image_width / example.image_height - target_aspect) <= LAYOUT_ASPECT_TOLERANCE * target_aspect]

    def training_matrix(self) -> Tuple[np.ndarray, np.ndarray]:
        feature_rows, label_values = [], []
        with self._store_lock:
            for example in self.examples_by_hash.values():
                if example.feature_version != FEATURE_VERSION:
                    continue
                feature_rows.extend(example.positive_features)
                label_values.extend([1.0] * len(example.positive_features))
                feature_rows.extend(example.negative_features)
                label_values.extend([0.0] * len(example.negative_features))
        if not feature_rows:
            return np.zeros((0, len(FEATURE_NAMES))), np.zeros(0)
        return np.array(feature_rows, dtype=np.float64), np.array(label_values, dtype=np.float64)

    def retrain(self) -> bool:
        """Fit the learned model on all examples (needs MIN_TARGET_IMAGES_TO_TRAIN approved targets)."""
        if self.target_image_count < MIN_TARGET_IMAGES_TO_TRAIN:
            self.scorer = TargetScorer()
            return False
        feature_matrix, labels = self.training_matrix()
        retrained_scorer = TargetScorer()
        if not retrained_scorer.fit(feature_matrix, labels, self.target_image_count):
            return False
        self.scorer = retrained_scorer
        return True

#endregion


#region PREDICT
@dataclass
class TargetPrediction:
    target_box: Optional[Tuple[int, int, int, int]]  # full-res, None if nothing found
    target_score: float
    candidate_boxes: List[Tuple[int, int, int, int]]  # full-res, best first (excluded ones removed)
    candidate_scores: List[float]
    guided: bool = False  # True when a guide box steered the choice


class SubjectPredictor:
    def __init__(self, training_store: TrainingStore):
        self.training_store = training_store

    def _candidate_context(self, analysis_maps: AnalysisMaps, image_width: int, image_height: int, image_hash: Optional[str],
                           extra_ignore_boxes, rejected_boxes) -> CandidateContext:
        full_res_ignore_boxes = list(extra_ignore_boxes or []) + self.training_store.ignore_boxes_for_size(image_width, image_height, image_hash)
        return CandidateContext(
            ignore_boxes=[scale_box(ignore_box, analysis_maps.analysis_scale) for ignore_box in full_res_ignore_boxes],
            rejected_boxes=[scale_box(rejected_box, analysis_maps.analysis_scale) for rejected_box in (rejected_boxes or [])],
            layout_target_boxes_normalized=self.training_store.layout_targets_normalized(image_width, image_height, image_hash),
        )

    def _scored_candidates(self, analysis_maps: AnalysisMaps, candidate_context: CandidateContext, extra_analysis_boxes=()):
        analysis_boxes = propose_candidate_boxes(analysis_maps)
        for extra_analysis_box in extra_analysis_boxes:
            extra_analysis_box = clamp_box(extra_analysis_box, analysis_maps.analysis_width, analysis_maps.analysis_height)
            if not any(box_iou(extra_analysis_box, existing_box) >= CANDIDATE_DUPLICATE_IOU for existing_box in analysis_boxes):
                analysis_boxes.append(extra_analysis_box)
        if not analysis_boxes:
            return [], np.zeros((0, len(FEATURE_NAMES))), np.zeros(0)
        feature_matrix = compute_feature_matrix(analysis_maps, analysis_boxes, candidate_context)
        return analysis_boxes, feature_matrix, self.training_store.scorer.score(feature_matrix)

    def predict(self, image_bgr: np.ndarray, image_hash: Optional[str] = None, extra_ignore_boxes=None, rejected_boxes=None,
                analysis_maps: Optional[AnalysisMaps] = None, target_hint_box=None) -> TargetPrediction:
        """
        Best target box. With a target_hint_box (the user's rough guide) the candidate that best
        agrees with the guide AND looks like a target wins; the guide itself is never returned raw,
        it is snapped onto the real picture edges when no candidate matches.
        """
        image_height, image_width = image_bgr.shape[:2]
        image_gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
        analysis_maps = analysis_maps or compute_analysis_maps(image_bgr)
        candidate_context = self._candidate_context(analysis_maps, image_width, image_height, image_hash, extra_ignore_boxes, rejected_boxes)
        snapped_hint_box = None
        extra_analysis_boxes = []
        if target_hint_box is not None:
            target_hint_box = clamp_box(target_hint_box, image_width, image_height)
            guide_snap_radius = max(EDGE_SNAP_RADIUS_PX, int(GUIDE_SNAP_FRACTION * max(target_hint_box[2], target_hint_box[3])))
            snapped_hint_box = snap_box_to_edges(image_gray, target_hint_box, guide_snap_radius)
            # The raw guide is rough by definition: it only becomes a candidate once at least two of its
            # sides locked onto real picture edges
            moved_side_count = sum(abs(snapped_edge - hint_edge) > 0 for snapped_edge, hint_edge in zip(
                box_edges(snapped_hint_box), box_edges(target_hint_box)))
            if moved_side_count >= 2:
                extra_analysis_boxes = [scale_box(snapped_hint_box, analysis_maps.analysis_scale)]
        analysis_boxes, feature_matrix, candidate_scores = self._scored_candidates(analysis_maps, candidate_context, extra_analysis_boxes)
        ignore_column, rejected_column = FEATURE_NAMES.index("ignore_overlap"), FEATURE_NAMES.index("rejected_overlap")
        ranked_candidates = []
        for candidate_index in np.argsort(-candidate_scores):
            if (feature_matrix[candidate_index, ignore_column] >= IGNORE_EXCLUSION_FRACTION
                    or feature_matrix[candidate_index, rejected_column] >= REJECTED_EXCLUSION_IOU):
                continue
            full_res_box = clamp_box(scale_box(analysis_boxes[candidate_index], 1.0 / analysis_maps.analysis_scale), image_width, image_height)
            ranked_candidates.append((full_res_box, float(candidate_scores[candidate_index])))
        candidate_boxes = [candidate_box for candidate_box, _ in ranked_candidates]
        candidate_scores_list = [candidate_score for _, candidate_score in ranked_candidates]
        # Analysis boxes can be off by a few analysis pixels: search proportionally wider at full res
        snap_radius = EDGE_SNAP_RADIUS_PX + 3 * int(np.ceil(1.0 / analysis_maps.analysis_scale))
        if target_hint_box is not None:
            guided_choices = [(GUIDE_AGREEMENT_WEIGHT * box_iou(candidate_box, target_hint_box) + (1.0 - GUIDE_AGREEMENT_WEIGHT) * candidate_score,
                               candidate_box, candidate_score)
                              for candidate_box, candidate_score in ranked_candidates if box_iou(candidate_box, target_hint_box) >= GUIDE_MIN_IOU]
            if guided_choices:
                _, best_box, best_score = max(guided_choices, key=lambda guided_choice: guided_choice[0])
                return TargetPrediction(snap_box_to_edges(image_gray, best_box, snap_radius), best_score, candidate_boxes, candidate_scores_list, True)
            return TargetPrediction(snapped_hint_box, 0.0, candidate_boxes, candidate_scores_list, True)
        if not ranked_candidates:
            return TargetPrediction(None, 0.0, [], [])
        best_box, best_score = ranked_candidates[0]
        return TargetPrediction(snap_box_to_edges(image_gray, best_box, snap_radius), best_score, candidate_boxes, candidate_scores_list)

    def build_example(self, image_bgr: np.ndarray, image_hash: str, image_path: str, target_box=None,
                      ignore_boxes=None, rejected_boxes=None, target_hint_box=None) -> ImageExample:
        """Turn an approved screenshot (final box + guidance) into labeled feature rows."""
        image_height, image_width = image_bgr.shape[:2]
        analysis_maps = compute_analysis_maps(image_bgr)
        ignore_boxes, rejected_boxes = list(ignore_boxes or []), list(rejected_boxes or [])
        candidate_context = self._candidate_context(analysis_maps, image_width, image_height, image_hash, ignore_boxes, rejected_boxes)
        analysis_boxes, feature_matrix, candidate_scores = self._scored_candidates(analysis_maps, candidate_context)
        positive_rows: List[List[float]] = []
        negative_candidates: List[Tuple[float, List[float]]] = []
        analysis_target = scale_box(target_box, analysis_maps.analysis_scale) if target_box else None
        if analysis_target:
            positive_rows.append(compute_feature_matrix(analysis_maps, analysis_boxes + [analysis_target], candidate_context)[-1].tolist())
        for analysis_box, feature_row, candidate_score in zip(analysis_boxes, feature_matrix, candidate_scores):
            if analysis_target:
                overlap_with_target = box_iou(analysis_box, analysis_target)
                if overlap_with_target >= POSITIVE_MATCH_IOU:
                    positive_rows.append(feature_row.tolist())
                elif overlap_with_target <= NEGATIVE_MAX_IOU:
                    negative_candidates.append((float(candidate_score), feature_row.tolist()))
            elif (feature_row[FEATURE_NAMES.index("ignore_overlap")] >= IGNORE_EXCLUSION_FRACTION
                  or feature_row[FEATURE_NAMES.index("rejected_overlap")] >= REJECTED_EXCLUSION_IOU):
                negative_candidates.append((float(candidate_score), feature_row.tolist()))
        for rejected_box in rejected_boxes:
            analysis_rejected_box = scale_box(rejected_box, analysis_maps.analysis_scale)
            if analysis_target and box_iou(analysis_rejected_box, analysis_target) > NEGATIVE_MAX_IOU:
                continue
            negative_candidates.append((1.0, compute_feature_matrix(analysis_maps, analysis_boxes + [analysis_rejected_box], candidate_context)[-1].tolist()))
        # Keep the hardest negatives (highest current score) so mistakes weigh most
        negative_candidates.sort(key=lambda scored_row: -scored_row[0])
        return ImageExample(
            image_hash=image_hash, image_path=image_path, image_width=image_width, image_height=image_height,
            target_box=tuple_box(target_box), target_hint_box=tuple_box(target_hint_box),
            ignore_boxes=[tuple_box(ignore_box) for ignore_box in ignore_boxes],
            rejected_boxes=[tuple_box(rejected_box) for rejected_box in rejected_boxes],
            positive_features=positive_rows,
            negative_features=[feature_row for _, feature_row in negative_candidates[:MAX_NEGATIVES_PER_IMAGE]],
        )

    def refresh_stale_examples(self) -> int:
        """
        Recompute features of examples saved with an older feature set (or migrated) from their
        image copy. Migrated rough boxes are refined into exact boxes the same way guides are.
        Examples whose screenshot is unavailable stay stale until a matching image is opened.
        """
        refreshed_count = 0
        for stale_example in self.training_store.stale_examples():
            example_image_path = self.training_store.example_image_path(stale_example)
            example_image = load_image_bgr(example_image_path) if example_image_path else None
            if example_image is None:
                continue
            target_box, target_source = stale_example.target_box, stale_example.target_source
            if target_source == "legacy_rough" and stale_example.target_hint_box:
                target_box = self.predict(example_image, stale_example.image_hash, extra_ignore_boxes=stale_example.ignore_boxes,
                                          target_hint_box=stale_example.target_hint_box).target_box or target_box
                target_source = "refined_legacy"
            rebuilt_example = self.build_example(example_image, stale_example.image_hash, stale_example.image_path, target_box,
                                                 stale_example.ignore_boxes, stale_example.rejected_boxes, stale_example.target_hint_box)
            rebuilt_example.target_source = target_source
            rebuilt_example.image_copy_file = stale_example.image_copy_file
            self.training_store.upsert_example(rebuilt_example)
            refreshed_count += 1
        return refreshed_count

    def refresh_and_retrain(self) -> bool:
        """Bring stale examples up to date, retrain, and save. Returns True if the model was (re)trained."""
        self.refresh_stale_examples()
        model_retrained = self.training_store.retrain()
        self.training_store.save()
        return model_retrained

#endregion


#region BATCH
@dataclass
class BatchResult:
    image_path: str
    status: str  # saved | low_confidence | no_target | unreadable | error
    target_box: Optional[Tuple[int, int, int, int]] = None
    target_score: float = 0.0
    crop_path: str = ""
    message: str = ""


def annotation_for_image(image_path: str, image_hash: str, image_width: int, image_height: int,
                         training_store: TrainingStore) -> ImageAnnotation:
    """Sidecar for this exact image content, else one rebuilt from an approved dataset example, else empty."""
    image_annotation = load_sidecar(image_path)
    if image_annotation is not None and image_annotation.image_hash and image_annotation.image_hash != image_hash:
        image_annotation.approved, image_annotation.result_box, image_annotation.result_source = False, None, ""
    if image_annotation is None:
        image_annotation = ImageAnnotation(image_file=os.path.basename(image_path))
        saved_example = training_store.get_example(image_hash)
        if saved_example is not None:
            image_annotation.target_hint_box = saved_example.target_hint_box
            image_annotation.ignore_boxes = list(saved_example.ignore_boxes)
            image_annotation.rejected_boxes = list(saved_example.rejected_boxes)
            if saved_example.target_box and saved_example.target_source != "legacy_rough":
                image_annotation.result_box, image_annotation.result_score = saved_example.target_box, 1.0
                image_annotation.result_source, image_annotation.approved = "approved", True
    image_annotation.image_file = os.path.basename(image_path)
    image_annotation.image_hash, image_annotation.image_width, image_annotation.image_height = image_hash, image_width, image_height
    return image_annotation


def process_image_batch(image_paths: Sequence[str], output_folder: str, subject_predictor: SubjectPredictor,
                        confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
                        progress_callback: Optional[Callable[[int, int, BatchResult], None]] = None,
                        cancel_event: Optional[threading.Event] = None, write_sidecars: bool = True) -> List[BatchResult]:
    """
    Crop every image. Approved images reuse their approved box; others are predicted using any
    guidance in their sidecar. Confident crops go to output_folder, low-confidence ones to
    output_folder/review_low_confidence. Each image's sidecar JSON is updated with the result.
    Writes a CSV report and returns one BatchResult per processed image.
    """
    os.makedirs(output_folder, exist_ok=True)
    batch_results: List[BatchResult] = []
    for image_number, image_path in enumerate(image_paths):
        if cancel_event is not None and cancel_event.is_set():
            break
        try:
            source_image = load_image_bgr(image_path)
            if source_image is None:
                batch_result = BatchResult(image_path, "unreadable")
            else:
                image_hash = image_content_hash(image_path)
                image_annotation = annotation_for_image(image_path, image_hash, source_image.shape[1], source_image.shape[0],
                                                        subject_predictor.training_store)
                if image_annotation.approved and image_annotation.result_box:
                    target_box, target_score = image_annotation.result_box, 1.0
                else:
                    batch_prediction = subject_predictor.predict(
                        source_image, image_hash, extra_ignore_boxes=image_annotation.ignore_boxes,
                        rejected_boxes=image_annotation.rejected_boxes, target_hint_box=image_annotation.target_hint_box)
                    target_box, target_score = batch_prediction.target_box, batch_prediction.target_score
                    image_annotation.result_box, image_annotation.result_score = tuple_box(target_box), target_score
                    image_annotation.result_source = "guided" if batch_prediction.guided else "predicted"
                if write_sidecars:
                    save_sidecar(image_path, image_annotation)
                if target_box is None:
                    batch_result = BatchResult(image_path, "no_target")
                else:
                    is_confident = target_score >= confidence_threshold
                    destination_folder = output_folder if is_confident else os.path.join(output_folder, LOW_CONFIDENCE_SUBFOLDER)
                    crop_path = crop_output_path(destination_folder, image_path)
                    save_png_image(crop_path, crop_image(source_image, target_box))
                    batch_result = BatchResult(image_path, "saved" if is_confident else "low_confidence", tuple(target_box), target_score, crop_path)
        except Exception as batch_error:
            batch_result = BatchResult(image_path, "error", message=str(batch_error))
        batch_results.append(batch_result)
        if progress_callback is not None:
            progress_callback(image_number + 1, len(image_paths), batch_result)
    write_batch_report(os.path.join(output_folder, BATCH_REPORT_FILENAME), batch_results)
    return batch_results


def write_batch_report(report_path: str, batch_results: Sequence[BatchResult]):
    with open(report_path, "w", newline="", encoding="utf-8") as report_file:
        report_writer = csv.writer(report_file)
        report_writer.writerow(["image", "status", "x", "y", "width", "height", "score", "crop", "message"])
        for batch_result in batch_results:
            box_values = list(batch_result.target_box) if batch_result.target_box else ["", "", "", ""]
            report_writer.writerow([batch_result.image_path, batch_result.status, *box_values,
                                    f"{batch_result.target_score:.3f}", batch_result.crop_path, batch_result.message])

#endregion


#region UIAPP
class SubjectCropperApp:
    def __init__(self, tk_root: tk.Tk, training_folder: str = DEFAULT_TRAINING_FOLDER):
        self.root = tk_root
        self.root.title("Image Subject Cropper")
        self.training_store = TrainingStore(training_folder).load()
        self.subject_predictor = SubjectPredictor(self.training_store)

        self.image_paths: List[str] = []
        self.current_image_index = -1
        self.current_image_bgr: Optional[np.ndarray] = None
        self.current_image_hash: Optional[str] = None
        self.current_analysis_maps: Optional[AnalysisMaps] = None
        self.current_prediction: Optional[TargetPrediction] = None
        self.current_annotation: Optional[ImageAnnotation] = None
        self.undo_actions: List[Tuple[str, object]] = []
        self.image_states: Dict[str, str] = {}  # image path -> approved | guided | low_confidence

        self.display_scale = 1.0
        self.display_offset = (0, 0)
        self._canvas_photo = None
        self._crop_preview_photo = None
        self._drag_start_point: Optional[Tuple[int, int]] = None
        self._drag_rectangle_id = None

        self.tool_mode_var = tk.StringVar(value="guide")
        self.output_folder_var = tk.StringVar(value="")
        self.confidence_threshold_var = tk.DoubleVar(value=DEFAULT_CONFIDENCE_THRESHOLD)
        self.show_candidates_var = tk.BooleanVar(value=True)
        self.use_guide_exactly_var = tk.BooleanVar(value=False)
        self.status_text_var = tk.StringVar(value="Open a folder of screenshots to begin.")

        self._batch_thread: Optional[threading.Thread] = None
        self._batch_cancel_event = threading.Event()
        self._batch_message_queue: "queue.Queue[tuple]" = queue.Queue()

        self._setup_theme()
        self._build_ui()
        self.subject_predictor.refresh_and_retrain()
        self._refresh_model_status()
        self.root.after(100, self._pump_batch_messages)

    #region LAYOUT
    def _build_ui(self):
        self.root.geometry("1500x900")
        self.root.minsize(1000, 640)
        self.root.configure(bg=UI_BACKGROUND_COLOR)

        toolbar_frame = ttk.Frame(self.root, style="Dark.TFrame")
        toolbar_frame.pack(side=tk.TOP, fill=tk.X, padx=6, pady=4)
        for button_text, button_command, button_style in (
                ("Open Folder", self.open_folder, "Green.TButton"),
                ("Add Images", self.add_images, "Blue.TButton"),
                ("Output Folder", self.choose_output_folder, "Blue.TButton"),
                ("Batch Process All", self.start_batch, "Purple.TButton"),
                ("Cancel Batch", self.cancel_batch, "Blue.TButton"),
                ("Retrain Model", self.retrain_model, "Blue.TButton"),
                ("Training Folder", self.choose_training_folder, "Blue.TButton")):
            ttk.Button(toolbar_frame, text=button_text, command=button_command, style=button_style).pack(side=tk.LEFT, padx=3)
        ttk.Label(toolbar_frame, text="Output:", style="Dark.TLabel").pack(side=tk.LEFT, padx=(12, 3))
        tk.Entry(toolbar_frame, textvariable=self.output_folder_var, width=50, bg=ENTRY_BACKGROUND_COLOR, fg=TEXT_FOREGROUND_COLOR,
                 insertbackground=TEXT_FOREGROUND_COLOR).pack(side=tk.LEFT, fill=tk.X, expand=True)

        status_frame = ttk.Frame(self.root, style="Dark.TFrame")
        status_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 4))
        self.batch_progress_bar = ttk.Progressbar(status_frame, mode="determinate", maximum=1000, length=220)
        self.batch_progress_bar.pack(side=tk.RIGHT, padx=(6, 0))
        tk.Label(status_frame, textvariable=self.status_text_var, bg=UI_BACKGROUND_COLOR, fg="#aaaaaa", anchor="w").pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(self.root, text=KEYBOARD_HINT_TEXT, bg=UI_BACKGROUND_COLOR, fg="#666666").pack(side=tk.BOTTOM, anchor="w", padx=8)

        body_frame = ttk.Frame(self.root, style="Dark.TFrame")
        body_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # Left: image list
        list_frame = ttk.Frame(body_frame, style="Dark.TFrame", width=260)
        list_frame.pack(side=tk.LEFT, fill=tk.Y, padx=(6, 3), pady=4)
        list_frame.pack_propagate(False)
        tk.Label(list_frame, text="SCREENSHOTS", bg=UI_BACKGROUND_COLOR, fg="#1890ff", font=HEADER_FONT).pack(side=tk.TOP, anchor="w")
        tk.Label(list_frame, text="[x] approved  [g] guided  [?] check", bg=UI_BACKGROUND_COLOR, fg="#777777").pack(side=tk.TOP, anchor="w")
        self.image_listbox = tk.Listbox(list_frame, bg=ENTRY_BACKGROUND_COLOR, fg=TEXT_FOREGROUND_COLOR, selectbackground="#224b7b",
                                        activestyle="none", borderwidth=0, highlightthickness=0, exportselection=False)
        list_scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.image_listbox.yview)
        self.image_listbox.configure(yscrollcommand=list_scrollbar.set)
        list_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.image_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.image_listbox.bind("<<ListboxSelect>>", self._on_list_select)

        # Right: tools, crop preview, actions
        side_panel_frame = ttk.Frame(body_frame, style="Dark.TFrame", width=330)
        side_panel_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(3, 6), pady=4)
        side_panel_frame.pack_propagate(False)
        tk.Label(side_panel_frame, text="GUIDANCE", bg=UI_BACKGROUND_COLOR, fg="#1890ff", font=HEADER_FONT).pack(side=tk.TOP, anchor="w")
        for mode_value, mode_label in (("guide", "Guide box (T) - rough box around the target"),
                                       ("ignore", "Ignore region (I) - drag over non-targets"),
                                       ("pick", "Pick candidate (P) - click a gray box to guide")):
            ttk.Radiobutton(side_panel_frame, text=mode_label, value=mode_value, variable=self.tool_mode_var,
                            style="Dark.TRadiobutton").pack(side=tk.TOP, anchor="w")
        ttk.Checkbutton(side_panel_frame, text="Show candidates", variable=self.show_candidates_var, command=self._redraw_overlays,
                        style="Dark.TCheckbutton").pack(side=tk.TOP, anchor="w", pady=(4, 0))
        ttk.Checkbutton(side_panel_frame, text="Crop my guide box exactly (skip refinement)", variable=self.use_guide_exactly_var,
                        command=lambda: self.update_prediction(), style="Dark.TCheckbutton").pack(side=tk.TOP, anchor="w")
        threshold_row = ttk.Frame(side_panel_frame, style="Dark.TFrame")
        threshold_row.pack(side=tk.TOP, fill=tk.X, pady=(4, 0))
        ttk.Label(threshold_row, text="Batch confidence threshold", style="Dark.TLabel").pack(side=tk.LEFT)
        tk.Entry(threshold_row, textvariable=self.confidence_threshold_var, width=6, bg=ENTRY_BACKGROUND_COLOR, fg=TEXT_FOREGROUND_COLOR,
                 insertbackground=TEXT_FOREGROUND_COLOR).pack(side=tk.LEFT, padx=6)

        tk.Label(side_panel_frame, text="TOOL RESULT", bg=UI_BACKGROUND_COLOR, fg="#52c41a", font=HEADER_FONT).pack(side=tk.TOP, anchor="w", pady=(10, 0))
        self.crop_preview_canvas = tk.Canvas(side_panel_frame, width=300, height=260, bg="#111111", highlightthickness=0)
        self.crop_preview_canvas.pack(side=tk.TOP)
        self.prediction_info_label = tk.Label(side_panel_frame, text="", bg=UI_BACKGROUND_COLOR, fg=TEXT_FOREGROUND_COLOR,
                                              justify=tk.LEFT, anchor="w", wraplength=320)
        self.prediction_info_label.pack(side=tk.TOP, fill=tk.X, pady=4)

        for button_text, button_command, button_style in (
                ("Approve + Save Crop + Next (Enter)", self.approve_and_next, "Green.TButton"),
                ("Clear Guidance", self.clear_guidance, "Blue.TButton"),
                ("Forget Approval", self.forget_approval, "Blue.TButton")):
            ttk.Button(side_panel_frame, text=button_text, command=button_command, style=button_style).pack(side=tk.TOP, fill=tk.X, pady=2)
        navigation_row = ttk.Frame(side_panel_frame, style="Dark.TFrame")
        navigation_row.pack(side=tk.TOP, fill=tk.X, pady=2)
        ttk.Button(navigation_row, text="<< Prev", command=lambda: self.step_image(-1), style="Blue.TButton").pack(side=tk.LEFT, expand=True, fill=tk.X)
        ttk.Button(navigation_row, text="Next >>", command=lambda: self.step_image(1), style="Blue.TButton").pack(side=tk.LEFT, expand=True, fill=tk.X)
        self.model_status_label = tk.Label(side_panel_frame, text="", bg=UI_BACKGROUND_COLOR, fg="#999999", justify=tk.LEFT,
                                           anchor="w", wraplength=320)
        self.model_status_label.pack(side=tk.TOP, fill=tk.X, pady=(10, 0))

        # Center: screenshot canvas
        self.image_canvas = tk.Canvas(body_frame, bg="#0a0a0a", highlightthickness=0, cursor="crosshair")
        self.image_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, pady=4)
        self.image_canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.image_canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.image_canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        self.image_canvas.bind("<Button-3>", self._on_canvas_right_click)
        self.image_canvas.bind("<Configure>", lambda tk_event: self._render_canvas())

        for key_sequence, key_handler in (
                ("<t>", lambda tk_event: self.tool_mode_var.set("guide")),
                ("<i>", lambda tk_event: self.tool_mode_var.set("ignore")),
                ("<p>", lambda tk_event: self.tool_mode_var.set("pick")),
                ("<Return>", lambda tk_event: self.approve_and_next()),
                ("<Left>", lambda tk_event: self.step_image(-1)),
                ("<Right>", lambda tk_event: self.step_image(1)),
                ("<Control-z>", lambda tk_event: self.undo_last_action()),
                ("<Delete>", lambda tk_event: self.clear_target_hint()),
                ("<Escape>", lambda tk_event: self._cancel_drag())):
            self.root.bind(key_sequence, self._keyboard_handler(key_handler))

    def _keyboard_handler(self, key_handler):
        def handle_key_event(tk_event):
            if isinstance(tk_event.widget, (tk.Entry, ttk.Entry)):
                return None
            key_handler(tk_event)
            return "break"
        return handle_key_event

    #endregion

    #region FILES
    def open_folder(self):
        chosen_folder = filedialog.askdirectory(title="Select folder of screenshots")
        if chosen_folder:
            if not self.output_folder_var.get():
                self.output_folder_var.set(os.path.join(chosen_folder, "cropped"))
            self.load_image_paths(list_images_in_folder(chosen_folder))

    def add_images(self):
        chosen_paths = filedialog.askopenfilenames(title="Select screenshots",
                                                   filetypes=[("Images", " ".join(f"*{extension}" for extension in SUPPORTED_IMAGE_EXTENSIONS))])
        if chosen_paths:
            self.load_image_paths(self.image_paths + [path for path in chosen_paths if path not in self.image_paths])

    def choose_output_folder(self):
        chosen_folder = filedialog.askdirectory(title="Select output folder for crops")
        if chosen_folder:
            self.output_folder_var.set(chosen_folder)

    def choose_training_folder(self):
        chosen_folder = filedialog.askdirectory(title="Select training folder (dataset + model)")
        if chosen_folder:
            self.training_store = TrainingStore(chosen_folder).load()
            self.subject_predictor = SubjectPredictor(self.training_store)
            self.subject_predictor.refresh_and_retrain()
            self._refresh_model_status()
            self.show_image(self.current_image_index)

    def load_image_paths(self, image_paths: Sequence[str]):
        self.image_paths = list(image_paths)
        self.image_states = {}
        adopted_image_count = 0
        for image_path in self.image_paths:
            saved_annotation = load_sidecar(image_path)
            if saved_annotation is not None and (saved_annotation.approved or saved_annotation.has_guidance):
                self.image_states[image_path] = "approved" if saved_annotation.approved else "guided"
            try:
                image_hash = image_content_hash(image_path)
            except OSError:
                continue
            saved_example = self.training_store.get_example(image_hash)
            if saved_example is not None:
                self.image_states.setdefault(image_path, "approved")
                adopted_image_count += self.training_store.adopt_image_for_example(image_hash, image_path)
        if adopted_image_count:
            # Older examples whose screenshot was missing can now be refreshed and trained on
            self.subject_predictor.refresh_and_retrain()
            self._refresh_model_status()
        self._refresh_list_markers()
        approved_count = sum(1 for image_state in self.image_states.values() if image_state == "approved")
        self.status_text_var.set(f"Loaded {len(self.image_paths)} screenshot(s). {approved_count} approved.")
        self.show_image(0 if self.image_paths else -1)

    def _list_entry_text(self, image_path: str) -> str:
        image_marker = {"approved": "[x]", "guided": "[g]", "low_confidence": "[?]"}.get(self.image_states.get(image_path), "[ ]")
        return f"{image_marker} {os.path.basename(image_path)}"

    def _refresh_list_markers(self):
        self.image_listbox.delete(0, tk.END)
        for image_path in self.image_paths:
            self.image_listbox.insert(tk.END, self._list_entry_text(image_path))
        if 0 <= self.current_image_index < len(self.image_paths):
            self.image_listbox.selection_set(self.current_image_index)
            self.image_listbox.see(self.current_image_index)

    def _refresh_list_entry(self, image_index: int):
        if 0 <= image_index < len(self.image_paths):
            self.image_listbox.delete(image_index)
            self.image_listbox.insert(image_index, self._list_entry_text(self.image_paths[image_index]))
            if image_index == self.current_image_index:
                self.image_listbox.selection_set(image_index)

    def _on_list_select(self, tk_event=None):
        selected_indices = self.image_listbox.curselection()
        if selected_indices and selected_indices[0] != self.current_image_index:
            self.show_image(selected_indices[0])

    def step_image(self, index_delta: int):
        if self.image_paths:
            self.show_image(max(0, min(len(self.image_paths) - 1, self.current_image_index + index_delta)))

    @property
    def current_image_path(self) -> Optional[str]:
        return self.image_paths[self.current_image_index] if 0 <= self.current_image_index < len(self.image_paths) else None

    #endregion

    #region IMAGE
    def show_image(self, image_index: int):
        self._cancel_drag()
        self.current_image_index = image_index
        self.current_image_bgr = self.current_image_hash = self.current_analysis_maps = self.current_prediction = None
        self.current_annotation, self.undo_actions = None, []
        image_path = self.current_image_path
        if image_path is None:
            self._render_canvas()
            return
        self.current_image_bgr = load_image_bgr(image_path)
        if self.current_image_bgr is None:
            self.status_text_var.set(f"Cannot read {image_path}")
            self._render_canvas()
            return
        self.current_image_hash = image_content_hash(image_path)
        self.current_annotation = annotation_for_image(image_path, self.current_image_hash, self.current_image_bgr.shape[1],
                                                       self.current_image_bgr.shape[0], self.training_store)
        self.current_analysis_maps = compute_analysis_maps(self.current_image_bgr)
        self._refresh_list_markers()
        self.update_prediction(autosave=False)
        self.status_text_var.set(f"{image_index + 1}/{len(self.image_paths)}  {image_path}  "
                                 f"({self.current_image_bgr.shape[1]}x{self.current_image_bgr.shape[0]})"
                                 + ("  - approved" if self.current_annotation.approved else ""))

    def update_prediction(self, autosave: bool = True):
        """Re-run the tool with the current guidance; unapproved results follow the new prediction."""
        if self.current_image_bgr is None or self.current_annotation is None:
            return
        image_annotation = self.current_annotation
        self.current_prediction = self.subject_predictor.predict(
            self.current_image_bgr, self.current_image_hash, extra_ignore_boxes=image_annotation.ignore_boxes,
            rejected_boxes=image_annotation.rejected_boxes, analysis_maps=self.current_analysis_maps,
            target_hint_box=image_annotation.target_hint_box)
        if not image_annotation.approved:
            if self.use_guide_exactly_var.get() and image_annotation.target_hint_box:
                image_annotation.result_box, image_annotation.result_score = image_annotation.target_hint_box, 1.0
                image_annotation.result_source = "exact_guide"
            else:
                image_annotation.result_box = tuple_box(self.current_prediction.target_box)
                image_annotation.result_score = self.current_prediction.target_score
                image_annotation.result_source = "guided" if self.current_prediction.guided else "predicted"
        if autosave:
            self._autosave_annotation()
        self._render_canvas()

    def _autosave_annotation(self):
        """Write the sidecar JSON whenever there is something worth keeping (guidance or approval)."""
        image_path, image_annotation = self.current_image_path, self.current_annotation
        if image_path is None or image_annotation is None:
            return
        if image_annotation.has_guidance or image_annotation.approved or os.path.isfile(sidecar_path_for(image_path)):
            save_sidecar(image_path, image_annotation)
        if image_annotation.approved:
            self.image_states[image_path] = "approved"
        elif image_annotation.has_guidance:
            self.image_states[image_path] = "guided"
        elif self.image_states.get(image_path) in ("approved", "guided"):
            self.image_states.pop(image_path)
        self._refresh_list_entry(self.current_image_index)

    def final_target_box(self) -> Optional[Tuple[int, int, int, int]]:
        return self.current_annotation.result_box if self.current_annotation else None

    #endregion

    #region CANVAS
    def _render_canvas(self):
        self.image_canvas.delete("all")
        self._canvas_photo = None
        if self.current_image_bgr is None:
            self.image_canvas.create_text(20, 20, anchor="nw", fill="#777777", text="No screenshot loaded")
            self._render_crop_preview()
            return
        image_height, image_width = self.current_image_bgr.shape[:2]
        canvas_width, canvas_height = self.image_canvas.winfo_width(), self.image_canvas.winfo_height()
        if canvas_width <= 1 or canvas_height <= 1:
            canvas_width, canvas_height = 900, 700
        self.display_scale = min(canvas_width / image_width, canvas_height / image_height, 4.0)
        display_width, display_height = max(1, int(image_width * self.display_scale)), max(1, int(image_height * self.display_scale))
        self.display_offset = ((canvas_width - display_width) // 2 if canvas_width > display_width else 0,
                               (canvas_height - display_height) // 2 if canvas_height > display_height else 0)
        display_rgb = cv2.cvtColor(cv2.resize(self.current_image_bgr, (display_width, display_height), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
        self._canvas_photo = ImageTk.PhotoImage(Image.fromarray(display_rgb))
        self.image_canvas.create_image(*self.display_offset, anchor="nw", image=self._canvas_photo, tags="screenshot")
        self._redraw_overlays()

    def _image_box_to_canvas(self, box):
        offset_x, offset_y = self.display_offset
        return (offset_x + box[0] * self.display_scale, offset_y + box[1] * self.display_scale,
                offset_x + (box[0] + box[2]) * self.display_scale, offset_y + (box[1] + box[3]) * self.display_scale)

    def canvas_to_image_point(self, canvas_x: float, canvas_y: float) -> Tuple[int, int]:
        image_height, image_width = self.current_image_bgr.shape[:2]
        image_x = int((canvas_x - self.display_offset[0]) / self.display_scale)
        image_y = int((canvas_y - self.display_offset[1]) / self.display_scale)
        return min(max(0, image_x), image_width), min(max(0, image_y), image_height)

    def _draw_labeled_box(self, box, box_color: str, box_label: str, line_width: int = 2, dash_pattern=None, label_at_bottom: bool = False):
        canvas_box = self._image_box_to_canvas(box)
        self.image_canvas.create_rectangle(*canvas_box, outline=box_color, width=line_width, dash=dash_pattern, tags="overlay")
        label_y, label_anchor = (canvas_box[3] - 3, "sw") if label_at_bottom else (canvas_box[1] + 3, "nw")
        self.image_canvas.create_text(canvas_box[0] + 4, label_y, anchor=label_anchor, text=box_label, fill=box_color,
                                      font=("Segoe UI", 9, "bold"), tags="overlay")

    def _redraw_overlays(self):
        self.image_canvas.delete("overlay")
        if self.current_image_bgr is None or self.current_annotation is None:
            return
        image_annotation = self.current_annotation
        if self.show_candidates_var.get() and self.current_prediction:
            for candidate_box in self.current_prediction.candidate_boxes[:DISPLAYED_CANDIDATE_COUNT]:
                if image_annotation.result_box and box_iou(candidate_box, image_annotation.result_box) > 0.97:
                    continue
                self.image_canvas.create_rectangle(*self._image_box_to_canvas(candidate_box), outline=CANDIDATE_BOX_COLOR, dash=(3, 3), tags="overlay")
        for ignore_box in image_annotation.ignore_boxes:
            # Stipple fills are not rendered on Windows Tk, so the label carries the meaning
            self.image_canvas.create_rectangle(*self._image_box_to_canvas(ignore_box), fill=IGNORE_BOX_COLOR, stipple="gray25",
                                               outline="", tags="overlay")
            self._draw_labeled_box(ignore_box, IGNORE_BOX_COLOR, "IGNORE")
        for rejected_box in image_annotation.rejected_boxes:
            canvas_left, canvas_top, canvas_right, canvas_bottom = self._image_box_to_canvas(rejected_box)
            self.image_canvas.create_line(canvas_left, canvas_top, canvas_right, canvas_bottom, fill=IGNORE_BOX_COLOR, dash=(4, 4), tags="overlay")
            self.image_canvas.create_line(canvas_left, canvas_bottom, canvas_right, canvas_top, fill=IGNORE_BOX_COLOR, dash=(4, 4), tags="overlay")
        if image_annotation.target_hint_box:
            # Bottom label: the guide usually sits right inside the tool's box, whose label is at the top
            self._draw_labeled_box(image_annotation.target_hint_box, GUIDE_BOX_COLOR, "GUIDE", 2, (6, 4), label_at_bottom=True)
        if image_annotation.result_box:
            if image_annotation.approved:
                self._draw_labeled_box(image_annotation.result_box, APPROVED_BOX_COLOR, "APPROVED", 3)
            else:
                self._draw_labeled_box(image_annotation.result_box, PREDICTED_BOX_COLOR, "TOOL", 3)
        self._render_crop_preview()

    def _render_crop_preview(self):
        self.crop_preview_canvas.delete("all")
        self._crop_preview_photo = None
        target_box = self.final_target_box() if self.current_image_bgr is not None else None
        if target_box is None:
            self.crop_preview_canvas.create_text(150, 130, fill="#777777", text="no target")
            self.prediction_info_label.configure(text="")
            return
        cropped_target = crop_image(self.current_image_bgr, target_box)
        preview_scale = min(300 / cropped_target.shape[1], 260 / cropped_target.shape[0], 4.0)
        preview_size = (max(1, int(cropped_target.shape[1] * preview_scale)), max(1, int(cropped_target.shape[0] * preview_scale)))
        preview_rgb = cv2.cvtColor(cv2.resize(cropped_target, preview_size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
        self._crop_preview_photo = ImageTk.PhotoImage(Image.fromarray(preview_rgb))
        self.crop_preview_canvas.create_image(150, 130, image=self._crop_preview_photo)
        image_annotation = self.current_annotation
        source_text = {"approved": "Approved result",
                       "guided": f"Tool box refined from your guide (score {image_annotation.result_score:.2f})",
                       "exact_guide": "Your guide box, cropped exactly",
                       }.get(image_annotation.result_source, f"Tool prediction (score {image_annotation.result_score:.2f})")
        sidecar_state = "saved" if os.path.isfile(sidecar_path_for(self.current_image_path)) else "not saved (no guidance yet)"
        self.prediction_info_label.configure(
            text=f"{source_text}\nbox x={target_box[0]} y={target_box[1]}  {target_box[2]}x{target_box[3]}\n"
                 f"guide: {'yes' if image_annotation.target_hint_box else 'no'}   ignore regions: {len(image_annotation.ignore_boxes)}   "
                 f"rejected: {len(image_annotation.rejected_boxes)}\nsidecar: {sidecar_state}")

    #endregion

    #region TEACH
    def _on_canvas_press(self, tk_event):
        if self.current_image_bgr is None:
            return
        image_point = self.canvas_to_image_point(tk_event.x, tk_event.y)
        if self.tool_mode_var.get() == "pick":
            self.pick_candidate_at(*image_point)
            return
        self._drag_start_point = image_point
        drag_color = IGNORE_BOX_COLOR if self.tool_mode_var.get() == "ignore" else GUIDE_BOX_COLOR
        self._drag_rectangle_id = self.image_canvas.create_rectangle(tk_event.x, tk_event.y, tk_event.x, tk_event.y,
                                                                     outline=drag_color, width=2, dash=(5, 3))

    def _on_canvas_drag(self, tk_event):
        if self._drag_start_point is None or self._drag_rectangle_id is None:
            return
        start_canvas_x = self.display_offset[0] + self._drag_start_point[0] * self.display_scale
        start_canvas_y = self.display_offset[1] + self._drag_start_point[1] * self.display_scale
        self.image_canvas.coords(self._drag_rectangle_id, start_canvas_x, start_canvas_y, tk_event.x, tk_event.y)

    def _on_canvas_release(self, tk_event):
        if self._drag_start_point is None:
            return
        drawn_box = box_from_corners(*self._drag_start_point, *self.canvas_to_image_point(tk_event.x, tk_event.y))
        self._cancel_drag()
        if drawn_box[2] < 4 or drawn_box[3] < 4:
            return
        if self.tool_mode_var.get() == "ignore":
            self.add_ignore_box(drawn_box)
        else:
            self.set_target_hint(drawn_box)

    def _cancel_drag(self):
        if self._drag_rectangle_id is not None:
            self.image_canvas.delete(self._drag_rectangle_id)
        self._drag_start_point = self._drag_rectangle_id = None

    def _on_canvas_right_click(self, tk_event):
        if self.current_image_bgr is None:
            return
        self.reject_or_delete_at(*self.canvas_to_image_point(tk_event.x, tk_event.y))

    def _apply_guidance_change(self, undo_entry):
        """Any guidance edit invalidates an earlier approval: the result has to be approved again."""
        self.undo_actions.append(undo_entry)
        self.current_annotation.approved = False
        self.update_prediction()

    def set_target_hint(self, hint_box):
        if self.current_annotation is None:
            return
        previous_hint_box = self.current_annotation.target_hint_box
        self.current_annotation.target_hint_box = tuple_box(hint_box)
        self._apply_guidance_change(("hint", previous_hint_box))

    def clear_target_hint(self):
        if self.current_annotation is not None and self.current_annotation.target_hint_box is not None:
            self.set_target_hint(None)

    def add_ignore_box(self, ignore_box):
        if self.current_annotation is None:
            return
        self.current_annotation.ignore_boxes.append(tuple_box(ignore_box))
        self._apply_guidance_change(("ignore", tuple_box(ignore_box)))

    def pick_candidate_at(self, image_x: int, image_y: int):
        if not self.current_prediction:
            return
        containing_candidates = [candidate_box for candidate_box in self.current_prediction.candidate_boxes
                                 if box_contains_point(candidate_box, image_x, image_y)]
        if containing_candidates:
            self.set_target_hint(min(containing_candidates, key=box_area))

    def reject_or_delete_at(self, image_x: int, image_y: int):
        """Right-click: delete an ignore region, otherwise reject the tool's box under the cursor."""
        image_annotation = self.current_annotation
        if image_annotation is None:
            return
        clicked_ignore_boxes = [ignore_box for ignore_box in image_annotation.ignore_boxes if box_contains_point(ignore_box, image_x, image_y)]
        if clicked_ignore_boxes:
            smallest_ignore_box = min(clicked_ignore_boxes, key=box_area)
            image_annotation.ignore_boxes.remove(smallest_ignore_box)
            self._apply_guidance_change(("delete_ignore", smallest_ignore_box))
            return
        result_box = image_annotation.result_box
        if result_box is not None and box_contains_point(result_box, image_x, image_y):
            image_annotation.rejected_boxes.append(result_box)
            self._apply_guidance_change(("reject", result_box))

    def undo_last_action(self):
        if not self.undo_actions or self.current_annotation is None:
            return
        image_annotation = self.current_annotation
        action_kind, action_value = self.undo_actions.pop()
        if action_kind == "hint":
            image_annotation.target_hint_box = action_value
        elif action_kind == "ignore" and action_value in image_annotation.ignore_boxes:
            image_annotation.ignore_boxes.remove(action_value)
        elif action_kind == "delete_ignore":
            image_annotation.ignore_boxes.append(action_value)
        elif action_kind == "reject" and action_value in image_annotation.rejected_boxes:
            image_annotation.rejected_boxes.remove(action_value)
        image_annotation.approved = False
        self.update_prediction()

    def clear_guidance(self):
        if self.current_annotation is None:
            return
        self.current_annotation.target_hint_box = None
        self.current_annotation.ignore_boxes, self.current_annotation.rejected_boxes = [], []
        self.current_annotation.approved, self.undo_actions = False, []
        self.update_prediction()

    #endregion

    #region ACTIONS
    def approve_current(self) -> Optional[str]:
        """Save the crop of the tool's result, mark it approved, and add it to the training dataset."""
        target_box = self.final_target_box()
        image_path = self.current_image_path
        if self.current_image_bgr is None or target_box is None or image_path is None:
            self.status_text_var.set("Nothing to approve: draw a guide box around the target first.")
            return None
        output_folder = self.output_folder_var.get().strip() or os.path.join(os.path.dirname(image_path), "cropped")
        self.output_folder_var.set(output_folder)
        crop_path = crop_output_path(output_folder, image_path)
        if not save_png_image(crop_path, crop_image(self.current_image_bgr, target_box)):
            self.status_text_var.set(f"Failed to write {crop_path}")
            return None
        image_annotation = self.current_annotation
        image_annotation.result_box, image_annotation.approved, image_annotation.result_source = tuple_box(target_box), True, "approved"
        self._autosave_annotation()
        approved_example = self.subject_predictor.build_example(
            self.current_image_bgr, self.current_image_hash, image_path, target_box, image_annotation.ignore_boxes,
            image_annotation.rejected_boxes, image_annotation.target_hint_box)
        self.training_store.upsert_example(approved_example, source_image_path=image_path)
        model_retrained = self.training_store.retrain()
        self.training_store.save()
        self._refresh_model_status(model_retrained)
        self.status_text_var.set(f"Approved. Saved {crop_path}")
        return crop_path

    def approve_and_next(self):
        if self.approve_current() and self.current_image_index < len(self.image_paths) - 1:
            self.show_image(self.current_image_index + 1)
        else:
            self._redraw_overlays()

    def forget_approval(self):
        """Remove this screenshot from the training dataset; its guidance stays in the sidecar."""
        if self.current_annotation is None:
            return
        self.training_store.remove_example(self.current_image_hash)
        model_retrained = self.training_store.retrain()
        self.training_store.save()
        self.current_annotation.approved = False
        self._refresh_model_status(model_retrained)
        self.update_prediction()
        self.status_text_var.set("Approval removed from the training data.")

    def retrain_model(self):
        model_retrained = self.subject_predictor.refresh_and_retrain()
        self._refresh_model_status(model_retrained)
        self.update_prediction(autosave=False)
        if not model_retrained:
            self.status_text_var.set(f"Need at least {MIN_TARGET_IMAGES_TO_TRAIN} approved screenshots to train.")

    def _refresh_model_status(self, model_retrained: bool = False):
        training_store = self.training_store
        if training_store.scorer.is_trained:
            model_text = (f"Model: trained on {training_store.scorer.trained_image_count} approved screenshot(s), "
                          f"learned weight {training_store.scorer.learned_blend_weight:.0%}" + ("  (just retrained)" if model_retrained else ""))
        else:
            model_text = f"Model: built-in rules only (approve {MIN_TARGET_IMAGES_TO_TRAIN}+ results to train)"
        stale_count = len(training_store.stale_examples())
        stale_text = f"\n{stale_count} older example(s) wait for their screenshot to be opened" if stale_count else ""
        self.model_status_label.configure(
            text=f"{model_text}\nDataset: {len(training_store.examples_by_hash)} example(s){stale_text}\n"
                 f"Training folder: {training_store.training_folder}")

    #endregion

    #region BATCH
    def start_batch(self):
        if self._batch_thread is not None:
            self.status_text_var.set("A batch is already running.")
            return
        if not self.image_paths:
            self.status_text_var.set("Load screenshots first.")
            return
        output_folder = self.output_folder_var.get().strip() or os.path.join(os.path.dirname(self.image_paths[0]), "cropped")
        self.output_folder_var.set(output_folder)
        try:
            confidence_threshold = float(self.confidence_threshold_var.get())
        except (tk.TclError, ValueError):
            confidence_threshold = DEFAULT_CONFIDENCE_THRESHOLD
        batch_image_paths = list(self.image_paths)
        self._batch_cancel_event.clear()
        self.batch_progress_bar.configure(value=0)

        def batch_worker():
            batch_results = process_image_batch(
                batch_image_paths, output_folder, self.subject_predictor, confidence_threshold,
                progress_callback=lambda done_count, total_count, batch_result: self._batch_message_queue.put(("progress", done_count, total_count, batch_result)),
                cancel_event=self._batch_cancel_event)
            self._batch_message_queue.put(("finished", batch_results, output_folder))

        self._batch_thread = threading.Thread(target=batch_worker, daemon=True)
        self._batch_thread.start()
        self.status_text_var.set(f"Batch started: {len(batch_image_paths)} screenshot(s) -> {output_folder}")

    def cancel_batch(self):
        if self._batch_thread is not None:
            self._batch_cancel_event.set()
            self.status_text_var.set("Cancelling batch...")

    def _pump_batch_messages(self):
        try:
            while True:
                batch_message = self._batch_message_queue.get_nowait()
                if batch_message[0] == "progress":
                    _, done_count, total_count, batch_result = batch_message
                    self.batch_progress_bar.configure(value=int(1000 * done_count / max(1, total_count)))
                    self.status_text_var.set(f"Batch {done_count}/{total_count}: {os.path.basename(batch_result.image_path)} -> {batch_result.status}")
                    if batch_result.status in ("low_confidence", "no_target") and self.image_states.get(batch_result.image_path) != "approved":
                        self.image_states[batch_result.image_path] = "low_confidence"
                else:
                    _, batch_results, output_folder = batch_message
                    self._batch_thread = None
                    status_counts = {}
                    for batch_result in batch_results:
                        status_counts[batch_result.status] = status_counts.get(batch_result.status, 0) + 1
                    self._refresh_list_markers()
                    self.status_text_var.set(f"Batch done ({', '.join(f'{count} {status}' for status, count in sorted(status_counts.items()))}). "
                                             f"Report: {os.path.join(output_folder, BATCH_REPORT_FILENAME)}")
        except queue.Empty:
            pass
        self.root.after(100, self._pump_batch_messages)

    #endregion

    #region THEME
    def _setup_theme(self):
        ttk_style = ttk.Style(self.root)
        try:
            ttk_style.theme_use("clam")
        except tk.TclError:
            pass
        ttk_style.configure("Dark.TFrame", background=UI_BACKGROUND_COLOR)
        for style_name in ("Dark.TLabel", "Dark.TCheckbutton", "Dark.TRadiobutton"):
            ttk_style.configure(style_name, background=UI_BACKGROUND_COLOR, foreground=TEXT_FOREGROUND_COLOR)
            ttk_style.map(style_name, background=[("active", PANEL_BACKGROUND_COLOR)])
        for style_name, base_color, active_color in (("Blue.TButton", "#224b7b", "#2b5d9a"), ("Green.TButton", "#275e2a", "#2f7a34"),
                                                     ("Purple.TButton", "#4b2a7b", "#5e379c")):
            ttk_style.configure(style_name, background=base_color, foreground=TEXT_FOREGROUND_COLOR)
            ttk_style.map(style_name, background=[("active", active_color)])

    #endregion

#endregion


#region MAIN
def run_command_line_batch(input_folder: str, output_folder: str, training_folder: str, confidence_threshold: float) -> int:
    subject_predictor = SubjectPredictor(TrainingStore(training_folder).load())
    subject_predictor.refresh_and_retrain()
    image_paths = list_images_in_folder(input_folder)
    print(f"[BATCH] {len(image_paths)} screenshot(s) from {input_folder} -> {output_folder}")
    batch_results = process_image_batch(
        image_paths, output_folder, subject_predictor, confidence_threshold,
        progress_callback=lambda done_count, total_count, batch_result: print(
            f"[{done_count}/{total_count}] {batch_result.status:15s} {batch_result.target_score:.2f}  {os.path.basename(batch_result.image_path)}"))
    saved_count = sum(1 for batch_result in batch_results if batch_result.status == "saved")
    print(f"[BATCH] done: {saved_count} confident, {len(batch_results) - saved_count} need review. "
          f"Report: {os.path.join(output_folder, BATCH_REPORT_FILENAME)}")
    return 0


def main(argument_list: Optional[Sequence[str]] = None) -> int:
    argument_parser = argparse.ArgumentParser(description="Crop the target picture out of screenshots.")
    argument_parser.add_argument("--batch", metavar="INPUT_FOLDER", help="process a folder without the UI")
    argument_parser.add_argument("--output", metavar="OUTPUT_FOLDER", help="where crops are written (batch mode)")
    argument_parser.add_argument("--training-folder", default=DEFAULT_TRAINING_FOLDER, help="dataset + model folder")
    argument_parser.add_argument("--threshold", type=float, default=DEFAULT_CONFIDENCE_THRESHOLD, help="confidence threshold")
    parsed_arguments = argument_parser.parse_args(argument_list)
    if parsed_arguments.batch:
        return run_command_line_batch(parsed_arguments.batch, parsed_arguments.output or os.path.join(parsed_arguments.batch, "cropped"),
                                      parsed_arguments.training_folder, parsed_arguments.threshold)
    tk_root = tk.Tk()
    SubjectCropperApp(tk_root, parsed_arguments.training_folder)
    tk_root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
#endregion
