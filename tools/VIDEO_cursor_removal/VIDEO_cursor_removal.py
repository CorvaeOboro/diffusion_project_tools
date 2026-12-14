"""
VIDEO cursor removal 

a generalized cursor remover for videos 
example = in a ultima video the cursor is a gauntlet that has multiple variations ( directional )
tinted red in war mode and angled based on area of the screen . 
a system to match the gauntlet based on reference images 
as well as track it in the scene to create a mask that could be used for video inpainting
or if the shot is static a "last uncovered frame" would suffice .
the system needs to be flexible because of different scaled video footage , or zooming 
, and possible compression or low quality capture . 
in this example we can provide some example images of the gauntlet  images as guidance 

TODO:
add temporal confidence , we know the mouse likely wont jump across the screen unless scene change
add guidance confidence ( extremely high ) if the user has corrected the detection
include the recording of frames where no cursor was detected as its own classification , so it doesnt always compute non detected frames
decrease confidence of detection when near marked good frames , more likely a flase positive if we know the cursor wasnt seen recently 
add a re view toggle to each pass , so for example we can flag poorly inpainted frames that need to be replaced , 
for each scene that has static background , we could predict the highest unchanged pixel across frames ,

STATUS::wip
VERSION::20251002
"""

import os
import sys
import cv2
import time
import glob
import hashlib
import tempfile
import threading
import numpy as np
from dataclasses import dataclass
from typing import Any, List, Tuple, Optional, Dict
import tkinter as tk
from tkinter import ttk, filedialog
from PIL import Image, ImageTk
import json
import queue
import traceback
from tkinter import messagebox


UI_BACKGROUND_COLOR = "#0b0b0b"
PANEL_BACKGROUND_COLOR = "#1a1a1a"
TEXT_FOREGROUND_COLOR = "#dcdcdc"
ENTRY_BACKGROUND_COLOR = "#0f0f0f"
ENTRY_FOREGROUND_COLOR = "#dcdcdc"
HEADER_BLUE = "#1890ff"
HEADER_GREEN = "#52c41a"
HEADER_PURPLE = "#9254de"
HEADER_FONT = ("Segoe UI", 14, "bold")
PLAYHEAD_COLOR = "#00d0ff"

# Preview proxy: a small all-intra MJPEG AVI decoded 1:1 from the source (same frame indices),
# used only for display while playing/scrubbing. Detection/masks/inpaint always use the source.
PREVIEW_PROXY_CACHE_DIR = os.path.join(tempfile.gettempdir(), "VIDEO_cursor_removal_preview_cache")
PREVIEW_PROXY_SIZES = {"Off": 0, "240p": 240, "360p": 360, "480p": 480, "720p": 720}
PREVIEW_PROXY_DEFAULT = "480p"
PREVIEW_PROXY_JPEG_QUALITY = 60
PREVIEW_PROXY_VERSION = 1

# Timeline layout: time ruler on top, then one status lane per row
TIMELINE_RULER_HEIGHT = 16
TIMELINE_LANE_HEIGHT = 8
TIMELINE_LANE_GAP = 2
TIMELINE_LEFT_GUTTER = 44   # gutter for lane labels
TIMELINE_RIGHT_GUTTER = 10
TIMELINE_LANES = (
    ("good", "GOOD", "#006400"),
    ("det", "DET", "#daa520"),
    ("mask", "MASK", "#1890ff"),
    ("ip", "INP", "#9254de"),
    ("total", "DONE", "#52c41a"),
)
TIMELINE_HEIGHT = TIMELINE_RULER_HEIGHT + 2 + len(TIMELINE_LANES) * (TIMELINE_LANE_HEIGHT + TIMELINE_LANE_GAP)
TIMELINE_TICK_INTERVALS = (0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600)
KEYBOARD_HINT_TEXT = ("Space play  |  \u2190/\u2192 frame  |  Shift+\u2190/\u2192 1s  |  N next to review  |  "
             "G good (no cursor)  |  Shift+G good run  |  B wrong box")
REVIEW_FRAME_COLOR = "#7a2e2e"     # scanned, but no cursor found and not confirmed good
SIDEBAR_WIDTH = 380
MIN_SAMPLE_COUNT = 3


#region DATA
@dataclass
class DetectionResult:
    frame_index: int
    bbox: Tuple[int, int, int, int]  # x, y, w, h
    score: float
    template_name: str

@dataclass
class TrackPoint:
    frame_index: int
    bbox: Tuple[int, int, int, int]
    score: float

#endregion


#region IMGUTIL
def imread_grayscale(image_path: str) -> Optional[np.ndarray]:
    grayscale_image = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
    if grayscale_image is None:
        print(f"[WARN] Failed to read template: {image_path}")
    return grayscale_image

def draw_bbox(image_bgr: np.ndarray, bbox: Tuple[int, int, int, int], color=(0, 255, 0), label: Optional[str] = None):
    bbox_x, bbox_y, bbox_width, bbox_height = bbox
    cv2.rectangle(image_bgr, (bbox_x, bbox_y), (bbox_x + bbox_width, bbox_y + bbox_height), color, 2)
    if label:
        cv2.putText(image_bgr, label, (bbox_x, bbox_y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)

def create_mask_from_bbox(mask_shape: Tuple[int, int], bbox: Tuple[int, int, int, int], dilation: int = 3) -> np.ndarray:
    mask_height, mask_width = mask_shape
    bbox_mask = np.zeros((mask_height, mask_width), dtype=np.uint8)
    bbox_x, bbox_y, bbox_width, bbox_height = bbox
    clamped_left, clamped_top = max(0, bbox_x), max(0, bbox_y)
    clamped_right, clamped_bottom = min(mask_width, bbox_x + bbox_width), min(mask_height, bbox_y + bbox_height)
    bbox_mask[clamped_top:clamped_bottom, clamped_left:clamped_right] = 255
    if dilation > 0:
        dilation_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dilation, dilation))
        bbox_mask = cv2.dilate(bbox_mask, dilation_kernel, iterations=1)
    return bbox_mask

def inpaint_frame(frame_bgr: np.ndarray, inpaint_mask: np.ndarray, inpaint_method: str = "telea", inpaint_radius: int = 3) -> np.ndarray:
    opencv_inpaint_flag = cv2.INPAINT_TELEA if inpaint_method == "telea" else cv2.INPAINT_NS
    return cv2.inpaint(frame_bgr, (inpaint_mask > 0).astype(np.uint8) * 255, inpaint_radius, opencv_inpaint_flag)

#endregion


#region TMPLMATCH
class MultiScaleTemplateMatcher:
    def __init__(self, templates: Dict[str, np.ndarray], scales: List[float]):
        self.cursor_template_images = templates  # name -> grayscale image
        self.template_match_scales = scales
        self._scaled_template_cache: List[Tuple[str, float, np.ndarray, Tuple[int,int]]] = []
        self._build_cache()

    def _build_cache(self):
        self._scaled_template_cache.clear()
        for template_name, template_gray in self.cursor_template_images.items():
            if template_gray is None or template_gray.size == 0:
                continue
            for scale_factor in self.template_match_scales:
                template_height, template_width = template_gray.shape[:2]
                scaled_template_height = max(1, int(template_height * scale_factor))
                scaled_template_width = max(1, int(template_width * scale_factor))
                if scaled_template_height < 3 or scaled_template_width < 3:
                    continue
                try:
                    scaled_template_image = cv2.resize(
                        template_gray, (scaled_template_width, scaled_template_height),
                        interpolation=cv2.INTER_AREA)
                except Exception:
                    continue
                self._scaled_template_cache.append(
                    (template_name, scale_factor, scaled_template_image,
                     (scaled_template_width, scaled_template_height)))

    def refresh_templates(self, templates: Dict[str, np.ndarray]):
        self.cursor_template_images = templates
        self._build_cache()

    def detect(self, frame_gray: np.ndarray, method=cv2.TM_CCOEFF_NORMED, threshold: float = 0.75, parallel: bool = False, workers: int = 0, early_stop_at: float = 0.985) -> Optional[DetectionResult]:
        if not self._scaled_template_cache:
            return None
        best: Optional[DetectionResult] = None

        def eval_one(cache_entry: Tuple[str, float, np.ndarray, Tuple[int,int]]):
            template_name, scale_factor, scaled_template_image, (scaled_width, scaled_height) = cache_entry
            try:
                match_result = cv2.matchTemplate(frame_gray, scaled_template_image, method)
                min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(match_result)
                match_score = max_val if method in (cv2.TM_CCOEFF, cv2.TM_CCOEFF_NORMED) else 1.0 - min_val
                if match_score < threshold:
                    return None
                match_location = max_loc if method in (cv2.TM_CCOEFF, cv2.TM_CCOEFF_NORMED) else min_loc
                return DetectionResult(
                    frame_index=-1,
                    bbox=(int(match_location[0]), int(match_location[1]), scaled_width, scaled_height),
                    score=float(match_score),
                    template_name=f"{template_name}@{scale_factor:.2f}")
            except Exception:
                return None

        if parallel:
            try:
                import concurrent.futures
                max_worker_threads = workers if workers and workers > 0 else max(1, min(32, (os.cpu_count() or 4)))
                with concurrent.futures.ThreadPoolExecutor(max_workers=max_worker_threads) as thread_pool:
                    for candidate_detection in thread_pool.map(eval_one, self._scaled_template_cache):
                        if candidate_detection is None:
                            continue
                        if (best is None) or (candidate_detection.score > best.score):
                            best = candidate_detection
            except Exception:
                # Fallback to sequential
                for cache_entry in self._scaled_template_cache:
                    candidate_detection = eval_one(cache_entry)
                    if candidate_detection is not None and ((best is None) or candidate_detection.score > best.score):
                        best = candidate_detection
        else:
            for cache_entry in self._scaled_template_cache:
                candidate_detection = eval_one(cache_entry)
                if candidate_detection is not None and ((best is None) or candidate_detection.score > best.score):
                    best = candidate_detection
                # Early stop on very confident match
                if best is not None and best.score >= early_stop_at:
                    break
        return best

class GpuTemplateMatcher:
    def __init__(self, templates: Dict[str, np.ndarray], scales: List[float]):
        self.template_match_scales = scales
        self.cuda_device_available = hasattr(cv2, 'cuda') and cv2.cuda.getCudaEnabledDeviceCount() > 0
        self.gpu_template_mats: List[Tuple[str, float, Any, Tuple[int,int]]] = []  # (name, scale, GpuMat, (tw,th))
        if self.cuda_device_available:
            self._upload_templates(templates)

    def _upload_templates(self, templates: Dict[str, np.ndarray]):
        self.gpu_template_mats.clear()
        for template_name, template_gray in templates.items():
            for scale_factor in self.template_match_scales:
                scaled_template_image = cv2.resize(
                    template_gray,
                    (max(1, int(template_gray.shape[1] * scale_factor)),
                     max(1, int(template_gray.shape[0] * scale_factor))),
                    interpolation=cv2.INTER_AREA)
                if scaled_template_image.size == 0:
                    continue
                gpu_template_mat = cv2.cuda_GpuMat()
                gpu_template_mat.upload(scaled_template_image)
                self.gpu_template_mats.append(
                    (template_name, scale_factor, gpu_template_mat,
                     (scaled_template_image.shape[1], scaled_template_image.shape[0])))

    def refresh_templates(self, templates: Dict[str, np.ndarray]):
        if not self.cuda_device_available:
            return
        self._upload_templates(templates)

    def detect(self, frame_gray: np.ndarray, threshold: float = 0.75) -> Optional[DetectionResult]:
        if not self.cuda_device_available or not self.gpu_template_mats:
            return None
        gpu_frame_mat = cv2.cuda_GpuMat()
        gpu_frame_mat.upload(frame_gray)
        best: Optional[DetectionResult] = None
        best_score_value = -1.0
        # Create matcher once per frame
        gpu_matcher = cv2.cuda.createTemplateMatching(gpu_frame_mat.type(), cv2.TM_CCOEFF_NORMED)
        for template_name, scale_factor, gpu_template_mat, (template_width, template_height) in self.gpu_template_mats:
            match_result_gpu = gpu_matcher.match(gpu_frame_mat, gpu_template_mat)
            # Download only max location
            match_result_host = match_result_gpu.download()
            min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(match_result_host)
            if max_val >= threshold and max_val > best_score_value:
                match_x, match_y = max_loc
                best = DetectionResult(
                    frame_index=-1,
                    bbox=(match_x, match_y, template_width, template_height),
                    score=float(max_val),
                    template_name=f"{template_name}@{scale_factor:.2f}")
                best_score_value = max_val
        return best

#endregion


#region VIDEO
class VideoReader:
    def __init__(self, video_path: str):
        self.source_video_path = video_path
        self.video_capture = cv2.VideoCapture(video_path)
        if not self.video_capture.isOpened():
            print(f"[ERROR] Failed to open video: {video_path}")
        self.frame_count = int(self.video_capture.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
        self.frames_per_second = float(self.video_capture.get(cv2.CAP_PROP_FPS)) or 30.0
        self.frame_width = int(self.video_capture.get(cv2.CAP_PROP_FRAME_WIDTH)) or 0
        self.frame_height = int(self.video_capture.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 0
        self._next_decode_index = -1  # index the decoder will return on the next read()

    def read_frame(self, frame_index: int) -> Optional[np.ndarray]:
        if frame_index < 0 or frame_index >= self.frame_count:
            return None
        # Sequential reads skip the (slow) seek; short forward gaps are skipped with grab()
        frames_to_skip = frame_index - self._next_decode_index
        if self._next_decode_index < 0 or frames_to_skip < 0 or frames_to_skip > 8:
            self.video_capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
        else:
            for _skipped_frame in range(frames_to_skip):
                self.video_capture.grab()
        read_succeeded, decoded_frame = self.video_capture.read()
        if not read_succeeded:
            self._next_decode_index = -1
            return None
        self._next_decode_index = frame_index + 1
        return decoded_frame

    def release(self):
        try:
            self.video_capture.release()
        except Exception:
            pass

def build_tracker() -> Optional[cv2.Tracker]:
    # Prefer CSRT if available
    if hasattr(cv2, 'TrackerCSRT_create'):
        return cv2.TrackerCSRT_create()
    if hasattr(cv2, 'legacy') and hasattr(cv2.legacy, 'TrackerCSRT_create'):
        return cv2.legacy.TrackerCSRT_create()
    # Fallbacks
    if hasattr(cv2, 'TrackerKCF_create'):
        return cv2.TrackerKCF_create()
    if hasattr(cv2, 'legacy') and hasattr(cv2.legacy, 'TrackerKCF_create'):
        return cv2.legacy.TrackerKCF_create()
    print("[WARN] No supported OpenCV tracker found. Tracking disabled.")
    return None

#endregion


#region TLPROXY
def format_timecode(seconds: float) -> str:
    """Format seconds as HH:MM:SS.mmm."""
    total_milliseconds = int(round(max(0.0, float(seconds)) * 1000))
    timecode_hours, remaining_ms = divmod(total_milliseconds, 3600000)
    timecode_minutes, remaining_ms = divmod(remaining_ms, 60000)
    timecode_seconds, timecode_millis = divmod(remaining_ms, 1000)
    return f"{timecode_hours:02d}:{timecode_minutes:02d}:{timecode_seconds:02d}.{timecode_millis:03d}"

def format_ruler_label(seconds: float, tick_interval: float) -> str:
    """Compact ruler label: m:ss (or h:mm:ss), with tenths when ticks are sub-second."""
    seconds = max(0.0, float(seconds))
    if tick_interval < 1:
        whole_seconds, tenth_digit = divmod(int(round(seconds * 10)), 10)
    else:
        whole_seconds, tenth_digit = int(round(seconds)), None
    label_hours, remaining_seconds = divmod(whole_seconds, 3600)
    label_minutes, label_seconds = divmod(remaining_seconds, 60)
    label_text = f"{label_hours}:{label_minutes:02d}:{label_seconds:02d}" if label_hours else f"{label_minutes}:{label_seconds:02d}"
    return label_text if tenth_digit is None else f"{label_text}.{tenth_digit}"

def choose_tick_interval(duration: float, ruler_width_px: float, min_label_spacing_px: float = 90) -> Optional[float]:
    """Pick the smallest 'nice' tick interval (seconds) whose labels are at least min_label_spacing_px apart."""
    if duration <= 0 or ruler_width_px <= 0:
        return None
    pixels_per_second = ruler_width_px / duration
    for tick_interval in TIMELINE_TICK_INTERVALS:
        if tick_interval * pixels_per_second >= min_label_spacing_px:
            return tick_interval
    return TIMELINE_TICK_INTERVALS[-1]

def frames_to_pixel_runs(marked_frame_indices, total_frame_count: int, timeline_column_count: int) -> List[Tuple[int, int]]:
    """
    Collapse a set of frame indices into [start, end) pixel-column runs for a timeline
    `timeline_column_count` px wide. A column is covered if any frame mapped into it is in the set.
    Lets the timeline draw a handful of rectangles instead of one canvas item per frame.
    """
    if total_frame_count <= 0 or timeline_column_count <= 0:
        return []
    valid_frame_indices = np.fromiter(
        (frame_index for frame_index in marked_frame_indices if 0 <= frame_index < total_frame_count),
        dtype=np.int64)
    if valid_frame_indices.size == 0:
        return []
    frame_present_flags = np.zeros(total_frame_count, dtype=np.int32)
    frame_present_flags[valid_frame_indices] = 1
    cumulative_frame_counts = np.concatenate(([0], np.cumsum(frame_present_flags)))
    column_indices = np.arange(timeline_column_count, dtype=np.int64)
    column_start_frames = (column_indices * total_frame_count) // timeline_column_count
    column_end_frames = np.maximum(column_start_frames + 1, ((column_indices + 1) * total_frame_count) // timeline_column_count)
    covered_column_flags = (cumulative_frame_counts[column_end_frames] - cumulative_frame_counts[column_start_frames]) > 0
    coverage_edge_flags = np.diff(np.concatenate(([0], covered_column_flags.astype(np.int8), [0])))
    return list(zip(
        np.flatnonzero(coverage_edge_flags == 1).tolist(),
        np.flatnonzero(coverage_edge_flags == -1).tolist()))

def workflow_state(has_video_loaded: bool, sample_count: int, total_frame_count: int,
                   detected_frames: set, no_detection_frames: set, good_frames: set,
                   masked_frames: set, inpainted_frames: set) -> Tuple[int, str]:
    """
    Decide which pipeline step the user is on and what to tell them to do next.
    Returns (step, hint); step 0 = open a video, 1..6 = workflow steps.
    """
    if not has_video_loaded:
        return 0, "Click 'Open Video' to load a video."
    if sample_count == 0:
        return 1, ("Step 1 - Teach the cursor: find a frame where the cursor is visible and LEFT-CLICK on it. "
                   "The box under the mouse is what gets saved (mouse wheel resizes it).")
    scanned_frames = detected_frames | no_detection_frames | good_frames
    unscanned_frame_count = max(0, total_frame_count - len(scanned_frames))
    if sample_count < MIN_SAMPLE_COUNT and not (detected_frames | no_detection_frames):
        return 1, (f"Step 1 - {sample_count}/{MIN_SAMPLE_COUNT} samples. Click the cursor in a few more frames "
                   "(different shapes / backgrounds), or go ahead and Run Detection.")
    if unscanned_frame_count > 0:
        return 2, (f"Step 2 - Run Detection: {unscanned_frame_count} frame(s) not scanned yet. "
                   "Runs in the background; the timeline fills in as it goes.")
    review_frames = no_detection_frames - good_frames - detected_frames
    if review_frames:
        return 3, (f"Step 3 - Review {len(review_frames)} frame(s) where no cursor was found (red on the timeline). "
                   "Press N to jump to one, LEFT-CLICK the cursor if it is there, or press G if there is none.")
    frames_needing_masks = detected_frames - good_frames
    if frames_needing_masks - masked_frames:
        return 4, f"Step 4 - Build masks for {len(frames_needing_masks - masked_frames)} detected frame(s)."
    frames_needing_inpaint = set(range(total_frame_count)) - good_frames
    if frames_needing_inpaint - inpainted_frames:
        return 5, f"Step 5 - Inpaint {len(frames_needing_inpaint - inpainted_frames)} frame(s)."
    return 6, "Step 6 - All frames processed. Check INPAINT preview, then export."

class UiLogTee:
    """Mirrors writes to the original stream and queues them for the in-app log panel (thread-safe)."""

    def __init__(self, original_stream, log_queue: "queue.Queue[str]"):
        self.original_stream = original_stream
        self.log_queue = log_queue

    def write(self, written_text):
        if self.original_stream is not None:
            try:
                self.original_stream.write(written_text)
            except Exception:
                pass
        if written_text:
            self.log_queue.put(written_text)

    def flush(self):
        if self.original_stream is not None:
            try:
                self.original_stream.flush()
            except Exception:
                pass

def get_preview_proxy_path(video_path: str, proxy_max_height: int, cache_dir: str = PREVIEW_PROXY_CACHE_DIR) -> str:
    """Cache path for a preview proxy; keyed on source path, mtime, size and proxy settings."""
    video_file_stat = os.stat(video_path)
    cache_key_string = (f"{os.path.abspath(video_path)}|{video_file_stat.st_mtime_ns}|{video_file_stat.st_size}|"
                        f"{proxy_max_height}|{PREVIEW_PROXY_JPEG_QUALITY}|v{PREVIEW_PROXY_VERSION}")
    cache_key_digest = hashlib.sha1(cache_key_string.encode("utf-8")).hexdigest()[:16]
    video_name_stem = os.path.splitext(os.path.basename(video_path))[0][:40]
    return os.path.join(cache_dir, f"{video_name_stem}_{proxy_max_height}p_{cache_key_digest}.avi")

class PreviewProxyBuilder(threading.Thread):
    """
    Background thread that decodes the source once and writes a downscaled MJPEG AVI.
    Every MJPEG frame is a keyframe, so seeking in the proxy is near-instant.
    Writes to a temp file and renames on success so partial proxies are never used.
    """

    def __init__(self, source_path: str, proxy_path: str, proxy_max_height: int, jpeg_quality: int = PREVIEW_PROXY_JPEG_QUALITY):
        super().__init__(daemon=True)
        self.input_video_path = source_path
        self.output_proxy_path = proxy_path
        self.proxy_max_height = proxy_max_height
        self.jpeg_quality = jpeg_quality
        self.cancel_requested = threading.Event()
        self.build_progress = 0.0
        self.proxy_frames_written = 0
        self.build_error: Optional[str] = None
        self.build_done = False

    def cancel(self):
        self.cancel_requested.set()

    def run(self):
        temp_proxy_path = f"{os.path.splitext(self.output_proxy_path)[0]}.part{os.getpid()}_{threading.get_ident()}.avi"
        source_capture = proxy_writer = None
        try:
            os.makedirs(os.path.dirname(self.output_proxy_path), exist_ok=True)
            source_capture = cv2.VideoCapture(self.input_video_path)
            if not source_capture.isOpened():
                raise RuntimeError("cannot open source")
            source_frame_total = max(1, int(source_capture.get(cv2.CAP_PROP_FRAME_COUNT)))
            source_fps = source_capture.get(cv2.CAP_PROP_FPS) or 30.0
            proxy_frame_size = None
            while not self.cancel_requested.is_set():
                read_succeeded, source_frame = source_capture.read()
                if not read_succeeded:
                    break
                if proxy_frame_size is None:
                    # Size from the first decoded frame (handles rotation metadata)
                    source_frame_height, source_frame_width = source_frame.shape[:2]
                    downscale_factor = min(1.0, self.proxy_max_height / max(source_frame_height, 1))
                    proxy_frame_size = (
                        max(2, int(round(source_frame_width * downscale_factor / 2)) * 2),
                        max(2, int(round(source_frame_height * downscale_factor / 2)) * 2))
                    proxy_writer = cv2.VideoWriter(
                        temp_proxy_path, cv2.VideoWriter_fourcc(*'MJPG'), source_fps, proxy_frame_size)
                    if not proxy_writer.isOpened():
                        raise RuntimeError("cannot create proxy writer")
                    proxy_writer.set(cv2.VIDEOWRITER_PROP_QUALITY, self.jpeg_quality)
                if (source_frame.shape[1], source_frame.shape[0]) != proxy_frame_size:
                    source_frame = cv2.resize(source_frame, proxy_frame_size, interpolation=cv2.INTER_AREA)
                proxy_writer.write(source_frame)
                self.proxy_frames_written += 1
                self.build_progress = min(1.0, self.proxy_frames_written / source_frame_total)
            if self.proxy_frames_written == 0 and not self.cancel_requested.is_set():
                raise RuntimeError("no frames decoded")
        except Exception as build_exception:
            self.build_error = str(build_exception)
        finally:
            if proxy_writer is not None:
                proxy_writer.release()
            if source_capture is not None:
                source_capture.release()

        try:
            if self.build_error or self.cancel_requested.is_set():
                if os.path.exists(temp_proxy_path):
                    os.remove(temp_proxy_path)
            else:
                os.replace(temp_proxy_path, self.output_proxy_path)
                self.build_progress = 1.0
        except OSError as replace_exception:
            self.build_error = self.build_error or str(replace_exception)
        self.build_done = True

#endregion


#region UIAPP
class VideoCursorRemovalApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Video Cursor Removal - Review, Detect, Track")

        # State
        self.source_video_path: Optional[str] = None
        self.source_video_reader: Optional[VideoReader] = None
        self.current_frame_index: int = 0
        self.current_frame_bgr: Optional[np.ndarray] = None
        self.is_playing: bool = False

        self.cursor_template_images: Dict[str, np.ndarray] = {}
        self.template_match_scales = [0.5, 0.75, 1.0, 1.25, 1.5]
        self.template_matcher = MultiScaleTemplateMatcher(self.cursor_template_images, scales=self.template_match_scales)
        # GPU/Parallel detection toggles
        self.use_gpu_var = tk.BooleanVar(value=(hasattr(cv2, 'cuda') and cv2.cuda.getCudaEnabledDeviceCount() > 0))
        self.gpu_template_matcher = GpuTemplateMatcher(self.cursor_template_images, scales=self.template_match_scales) if self.use_gpu_var.get() else None
        self.use_parallel_var = tk.BooleanVar(value=True)
        self.detect_downscale_var = tk.DoubleVar(value=1.0)  # e.g., 0.75 for speed
        self.last_detection: Optional[DetectionResult] = None
        self.track_points: Dict[int, TrackPoint] = {}  # frame_index -> track point
        self.show_detection_var = tk.BooleanVar(value=True)
        self.show_tracking_var = tk.BooleanVar(value=True)
        self.show_mask_var = tk.BooleanVar(value=True)

        self.match_threshold_var = tk.DoubleVar(value=0.85)
        self.mask_dilation_var = tk.IntVar(value=5)
        self.inpaint_method_var = tk.StringVar(value="telea")
        self.inpaint_radius_var = tk.IntVar(value=3)
        # Temporal inpaint settings
        self.temporal_scene_threshold_var = tk.DoubleVar(value=0.90)
        self.temporal_max_search_var = tk.IntVar(value=120)
        # Frame jump UI state (1-based display)
        self.frame_entry_var = tk.StringVar(value="1")
        # Saved data usage
        self.use_saved_data_var = tk.BooleanVar(value=True)
        self.frame_detections_cache: Dict[int, Dict[str, Any]] = {}
        # Auto-save preview results
        self.auto_save_preview_var = tk.BooleanVar(value=True)
        # Debug logging toggle
        self.debug_logging_var = tk.BooleanVar(value=False)
        # Frames marked as good (skip processing)
        self.good_frame_indices: set[int] = set()
        # Last preview bbox for interactions
        self.last_preview_bbox: Optional[Tuple[int,int,int,int]] = None
        # Cache of bad detections loaded from bad_detections.jsonl: frame -> list of dicts
        self.bad_detection_records: Dict[int, List[Dict[str, Any]]] = {}
        # View toggles for cached artifacts
        self.view_cached_mask_var = tk.BooleanVar(value=False)
        self.view_cached_inpaint_var = tk.BooleanVar(value=False)
        # Preview mode (SOURCE, DETECTION, MASK, INPAINT)
        self.preview_mode_var = tk.StringVar(value="SOURCE")

        # Guidance/dataset state
        self.guidance_mode_var = tk.BooleanVar(value=False)
        self.crop_width_var = tk.IntVar(value=85)
        self.crop_height_var = tk.IntVar(value=85)
        self.add_to_templates_var = tk.BooleanVar(value=True)
        self.dataset_folder: Optional[str] = None
        self.dataset_path_var = tk.StringVar(value="")
        self.display_scale_factor: float = 1.0
        self.display_size: Tuple[int, int] = (0, 0)
        self.display_offset: Tuple[int, int] = (0, 0)  # image position inside the video canvas
        self.display_user_scale_var = tk.DoubleVar(value=0.5)  # 75% default
        self.fit_to_window_var = tk.BooleanVar(value=True)  # overrides display_user_scale
        self._last_presented_frame: Optional[np.ndarray] = None  # last composed full-size view, re-presented on resize
        self._canvas_image_item_id = None

        # Preset / trueform learning
        self.active_preset_var = tk.StringVar(value="default_gauntlet")
        self.use_trueform_mask_var = tk.BooleanVar(value=True)
        self.template_presets: Dict[str, List[np.ndarray]] = {}
        self.trueform_templates: Dict[str, Dict[str, np.ndarray]] = {}  # name -> { 'median': np.ndarray, 'mask': np.ndarray }
        # Overlay mask video
        self.overlay_mask_enabled_var = tk.BooleanVar(value=False)
        self.mask_overlay_path_var = tk.StringVar(value="")
        self.mask_overlay_video_reader: Optional[VideoReader] = None

        # Preview proxy / playback / scrub state
        self.proxy_size_var = tk.StringVar(value=PREVIEW_PROXY_DEFAULT)
        self.proxy_video_reader: Optional[VideoReader] = None
        self.preview_proxy_builder: Optional[PreviewProxyBuilder] = None
        self._playback_clock: Optional[Tuple[float, int]] = None
        self._is_scrubbing = False
        self._was_playing_before_scrub = False
        self._render_after_job = None
        self._render_full_requested = False
        # Cached status sets for the timeline (det, mask, inpaint) so redraws don't hit disk
        self._timeline_status_sets: Tuple[set, set, set] = (set(), set(), set())
        # Frames the detection pass scanned without finding a cursor (persisted; reviewed in step 3)
        self.no_detection_frame_indices: set[int] = set()

        # Background task (detect / masks / inpaint / export ...): one at a time, own VideoReader
        self.active_task: Optional[Dict[str, Any]] = None
        self._active_task_thread: Optional[threading.Thread] = None
        self._worker_video_reader: Optional[VideoReader] = None
        self._progress_labels_dirty = False
        self._last_progress_refresh = 0.0
        # Serializes detections.jsonl / bad_detections.jsonl appends and rewrites across threads
        self._jsonl_lock = threading.RLock()

        # Async live detection for the preview (latest request wins)
        self._live_detection_cache: Dict[int, Optional[DetectionResult]] = {}
        self._live_lock = threading.Lock()
        self._live_pending_request: Optional[Tuple[int, np.ndarray]] = None
        self._live_worker_busy = False
        self._live_result_queue: "queue.Queue[Tuple[int, Optional[DetectionResult]]]" = queue.Queue()
        self._live_status_text = ""

        # In-app log: mirror stdout/stderr into the log panel
        self._ui_log_queue: "queue.Queue[str]" = queue.Queue()
        self._original_stdout, self._original_stderr = sys.stdout, sys.stderr
        sys.stdout = UiLogTee(self._original_stdout, self._ui_log_queue)
        sys.stderr = UiLogTee(self._original_stderr, self._ui_log_queue)

        self._setup_theme()
        self._build_ui()
        self._setup_logging()
        # General OpenCV runtime optimizations
        try:
            cv2.setUseOptimized(True)
            cv2.setNumThreads(max(1, os.cpu_count() or 1))
            try:
                cv2.ocl.setUseOpenCL(True)
            except Exception:
                pass
        except Exception:
            pass

    # UI
    def _build_ui(self):
        self.root.geometry("1500x940")
        self.root.minsize(1100, 700)

        main_frame = ttk.Frame(self.root, style="Dark.TFrame")
        main_frame.pack(fill=tk.BOTH, expand=True)

        # Advanced settings (collapsible, hidden by default) live at the very bottom
        advanced_bar_frame = ttk.Frame(main_frame, style="Dark.TFrame")
        advanced_bar_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 4))
        self.advanced_toggle_button = ttk.Button(advanced_bar_frame, text="Show advanced settings \u25be", command=self._toggle_advanced,
                                       style="Blue.TButton")
        self.advanced_toggle_button.pack(side=tk.LEFT)
        self.advanced_controls_frame = ttk.Frame(main_frame, style="Dark.TFrame")  # packed by _toggle_advanced

        body_frame = ttk.Frame(main_frame, style="Dark.TFrame")
        body_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # Right: workflow sidebar
        sidebar_frame = ttk.Frame(body_frame, style="Dark.TFrame", width=SIDEBAR_WIDTH)
        sidebar_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 6), pady=4)
        sidebar_frame.pack_propagate(False)
        tk.Label(sidebar_frame, text="WORKFLOW", bg=PANEL_BACKGROUND_COLOR, fg=HEADER_BLUE, font=HEADER_FONT).pack(side=tk.TOP, anchor="w")
        self.workflow_hint_label = tk.Label(sidebar_frame, text="Click 'Open Video' to load a video.", bg="#16324f", fg="#ffffff",
                                   font=("Segoe UI", 10, "bold"), justify=tk.LEFT, anchor="w",
                                   wraplength=SIDEBAR_WIDTH - 20, padx=8, pady=6)
        self.workflow_hint_label.pack(side=tk.TOP, fill=tk.X, pady=(2, 4))

        # Background task progress (hidden while idle)
        self.task_progress_frame = ttk.Frame(sidebar_frame, style="Dark.TFrame")
        self.task_progress_label = tk.Label(self.task_progress_frame, text="", bg=PANEL_BACKGROUND_COLOR, fg=TEXT_FOREGROUND_COLOR, anchor="w", justify=tk.LEFT,
                                   wraplength=SIDEBAR_WIDTH - 90)
        self.task_progress_label.pack(side=tk.TOP, fill=tk.X)
        task_row_frame = ttk.Frame(self.task_progress_frame, style="Dark.TFrame")
        task_row_frame.pack(side=tk.TOP, fill=tk.X)
        self.task_progress_bar = ttk.Progressbar(task_row_frame, mode="determinate", maximum=1000)
        self.task_progress_bar.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(task_row_frame, text="Cancel", command=self._cancel_task, style="Purple.TButton").pack(side=tk.RIGHT, padx=(6, 0))
        self._task_anchor_frame = tk.Frame(sidebar_frame, height=0, bg=PANEL_BACKGROUND_COLOR)  # task_frame is packed after this
        self._task_anchor_frame.pack(side=tk.TOP, fill=tk.X)

        self.workflow_step_widgets: Dict[int, Dict[str, Any]] = {}
        step_card_1 = self._step_card(sidebar_frame, 1, "Teach the cursor")
        thumbnail_row_frame = ttk.Frame(step_card_1["step_body_frame"], style="Dark.TFrame")
        thumbnail_row_frame.pack(side=tk.TOP, fill=tk.X, pady=(2, 2))
        self.thumbnail_canvas = tk.Canvas(thumbnail_row_frame, height=44, bg=ENTRY_BACKGROUND_COLOR, highlightthickness=0)
        self.thumbnail_canvas.pack(side=tk.TOP, fill=tk.X)
        self.thumbnail_canvas.bind("<Button-3>", self._on_thumb_right_click)
        self.thumbnail_canvas.bind("<Configure>", lambda tk_event: self._draw_thumbnails())
        self._thumbnail_canvas_items: List[Tuple[int, int, str]] = []  # (x0, x1, template name)
        self._thumbnail_photo_refs: List[Any] = []
        self._step_buttons(step_card_1, [("Open Samples Folder", self.open_samples_folder),
                                ("Use Other Folder...", self.open_templates_folder)])
        step_card_2 = self._step_card(sidebar_frame, 2, "Detect cursor in all frames")
        self._step_buttons(step_card_2, [("Run Detection", lambda: self.compute_and_save_detections(retry_none=False)),
                                ("Retry 'no cursor' frames", lambda: self.compute_and_save_detections(retry_none=True))])
        step_card_3 = self._step_card(sidebar_frame, 3, "Review frames without a cursor")
        self._step_buttons(step_card_3, [("Next to Review (N)", self.next_missing_detection),
                                ("Good: no cursor (G)", self.toggle_current_frame_good)])
        self._step_buttons(step_card_3, [("Good until next cursor (Shift+G)", self.mark_good_run),
                                ("All unreviewed \u2192 good", self.mark_all_review_good)])
        step_card_4 = self._step_card(sidebar_frame, 4, "Build masks")
        self._step_buttons(step_card_4, [("Build Masks", self.compute_and_save_masks_from_detections)])
        step_card_5 = self._step_card(sidebar_frame, 5, "Inpaint")
        self._step_buttons(step_card_5, [("Inpaint All", self.compute_all_uncached_inpaint),
                                ("Inpaint This Frame", self.inpaint_current_frame)])
        step_card_6 = self._step_card(sidebar_frame, 6, "Export")
        self._step_buttons(step_card_6, [("Export Inpainted Video", self.export_inpaint_video),
                                ("Export Mask Video", self.export_mask_video)])

        self.progress_summary_label = tk.Label(sidebar_frame, text="", bg=PANEL_BACKGROUND_COLOR, fg="#999999", font=("Consolas", 8),
                                       justify=tk.LEFT, anchor="w", wraplength=SIDEBAR_WIDTH - 10)
        self.progress_summary_label.pack(side=tk.TOP, fill=tk.X, pady=(6, 2))

        tk.Label(sidebar_frame, text="Log", bg=PANEL_BACKGROUND_COLOR, fg="#888888").pack(side=tk.TOP, anchor="w")
        sidebar_log_frame = ttk.Frame(sidebar_frame, style="Dark.TFrame")
        sidebar_log_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.log_text_widget = tk.Text(sidebar_log_frame, height=6, bg=ENTRY_BACKGROUND_COLOR, fg="#a8a8a8", insertbackground=ENTRY_FOREGROUND_COLOR,
                                 font=("Consolas", 8), wrap=tk.WORD, state=tk.DISABLED, borderwidth=0)
        log_scrollbar = ttk.Scrollbar(sidebar_log_frame, orient=tk.VERTICAL, command=self.log_text_widget.yview)
        self.log_text_widget.configure(yscrollcommand=log_scrollbar.set)
        log_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text_widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Left: preview, timeline, transport
        left_column_frame = ttk.Frame(body_frame, style="Dark.TFrame")
        left_column_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Row 0: Preview mode bar (top-most)
        preview_mode_row = ttk.Frame(left_column_frame, style="Dark.TFrame")
        preview_mode_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(4, 0))
        ttk.Label(preview_mode_row, text="Preview:", style="Dark.TLabel").pack(side=tk.LEFT, padx=(2,6))
        self.preview_mode_buttons: Dict[str, ttk.Button] = {}
        for mode in ("SOURCE", "DETECTION", "MASK", "INPAINT"):
            preview_mode_button = ttk.Button(preview_mode_row, text=mode, command=lambda preview_mode_name=mode: self.set_preview_mode(preview_mode_name), style="Blue.TButton")
            preview_mode_button.pack(side=tk.LEFT, padx=4, pady=4)
            self.preview_mode_buttons[mode] = preview_mode_button
        self.preview_status_label = ttk.Label(preview_mode_row, text="Preview: -", style="Dark.TLabel")
        self.preview_status_label.pack(side=tk.RIGHT, padx=(4,2))

        # Transport + timeline + time readout at the bottom of the left column
        playback_row_frame = ttk.Frame(left_column_frame, style="Dark.TFrame")
        playback_row_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(4, 3))
        transport_buttons_frame = ttk.Frame(playback_row_frame, style="Dark.TFrame")
        transport_buttons_frame.pack(side=tk.TOP)
        ttk.Button(transport_buttons_frame, text="Open Video", command=self.open_video, style="Green.TButton").pack(side=tk.LEFT, padx=6, pady=1)
        ttk.Button(transport_buttons_frame, text="<< Prev", command=self.prev_frame, style="Blue.TButton").pack(side=tk.LEFT, padx=6, pady=1)
        self.play_pause_button = ttk.Button(transport_buttons_frame, text="Play", command=self.toggle_play_pause, style="Blue.TButton")
        self.play_pause_button.pack(side=tk.LEFT, padx=6, pady=1)
        ttk.Button(transport_buttons_frame, text="Next >>", command=self.next_frame, style="Blue.TButton").pack(side=tk.LEFT, padx=6, pady=1)
        ttk.Button(transport_buttons_frame, text="Next to Review (N)", command=self.next_missing_detection, style="Blue.TButton").pack(side=tk.LEFT, padx=6, pady=1)
        # Dynamic frame entry (1-based)
        tk.Label(transport_buttons_frame, text="Frame:", bg=PANEL_BACKGROUND_COLOR, fg=TEXT_FOREGROUND_COLOR).pack(side=tk.LEFT, padx=(12,4))
        frame_number_entry = tk.Entry(transport_buttons_frame, textvariable=self.frame_entry_var, width=8, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        frame_number_entry.pack(side=tk.LEFT, padx=4)
        frame_number_entry.bind('<Return>', lambda tk_event: (self._jump_to_frame_from_entry(), self.root.focus_set()))
        frame_number_entry.bind('<FocusOut>', lambda tk_event: self._jump_to_frame_from_entry())

        # Timeline: time ruler + status lanes (good/det/mask/inpaint/done) + playhead.
        # Click/drag to scrub (fast proxy preview while dragging, full processing on release).
        self.timeline_ruler_canvas = tk.Canvas(left_column_frame, height=TIMELINE_HEIGHT, bg=UI_BACKGROUND_COLOR, highlightthickness=0,
                                         cursor="sb_h_double_arrow")
        self.timeline_ruler_canvas.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(2, 2))
        self.timeline_ruler_canvas.bind('<Button-1>', self._on_timeline_press)
        self.timeline_ruler_canvas.bind('<B1-Motion>', self._on_timeline_drag)
        self.timeline_ruler_canvas.bind('<ButtonRelease-1>', self._on_timeline_release)
        self.timeline_ruler_canvas.bind('<Motion>', self._on_timeline_hover)
        self.timeline_ruler_canvas.bind('<Leave>', lambda tk_event: self.timeline_ruler_canvas.delete("hover"))
        self.timeline_ruler_canvas.bind('<Configure>', lambda tk_event: self._draw_timeline())

        # Time readout: playhead time / duration, frame and per-frame status flags
        timecode_row_frame = ttk.Frame(left_column_frame, style="Dark.TFrame")
        timecode_row_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=(4, 0))
        self.timecode_label = tk.Label(timecode_row_frame, text=f"{format_timecode(0)} / {format_timecode(0)}",
                                   bg=PANEL_BACKGROUND_COLOR, fg=PLAYHEAD_COLOR, font=("Consolas", 16, "bold"))
        self.timecode_label.pack(side=tk.LEFT)
        self.frame_position_label = tk.Label(timecode_row_frame, text="Frame - / -", bg=PANEL_BACKGROUND_COLOR, fg="#bbbbbb", font=("Consolas", 10))
        self.frame_position_label.pack(side=tk.LEFT, padx=(16, 0))
        tk.Label(left_column_frame, text=KEYBOARD_HINT_TEXT, bg=PANEL_BACKGROUND_COLOR, fg="#777777").pack(side=tk.BOTTOM, anchor="e", padx=10)

        # Video canvas: fills the remaining space; image is fit + centered.
        # Left-click = "the cursor is here" (saves a sample + marks this frame), right-click a box = wrong detection.
        self.video_canvas = tk.Canvas(left_column_frame, bg="#111111", highlightthickness=0, cursor="crosshair")
        self.video_canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=6, pady=(4, 0))
        self.video_canvas.bind("<Button-1>", self.on_canvas_click)
        # Right-click to mark BAD detection on current frame if clicking inside detection region
        self.video_canvas.bind("<Button-3>", self.on_right_click)
        self.video_canvas.bind("<Motion>", self._on_canvas_hover)
        self.video_canvas.bind("<Leave>", lambda tk_event: self.video_canvas.delete("hover"))
        self.video_canvas.bind("<MouseWheel>", self._on_canvas_wheel)
        self.video_canvas.bind("<Configure>", lambda tk_event: self._present(self._last_presented_frame))

        # Advanced settings (collapsible)
        advanced_grid_frame = self.advanced_controls_frame
        for grid_column_index in range(4):
            advanced_grid_frame.columnconfigure(grid_column_index, weight=1)

        # Helper to create a section cell
        def add_section(title: str, color: str, grid_row: int, grid_col: int):
            section_frame = self._section(advanced_grid_frame, title, color)
            section_inner_frame = ttk.Frame(section_frame, style="Dark.TFrame")
            section_inner_frame.pack(fill=tk.X)
            section_frame.grid(row=grid_row, column=grid_col, padx=6, pady=1, sticky="nsew")
            return section_inner_frame

        # Row 0
        view_inner = add_section("VIEW", HEADER_BLUE, 0, 0)
        settings_inner = add_section("SETTINGS (General)", HEADER_BLUE, 0, 1)
        dataset_inner = add_section("DATASET", HEADER_GREEN, 0, 2)
        training_inner = add_section("TRAINING", HEADER_GREEN, 0, 3)

        # Row 1
        detection_inner = add_section("DETECTION", HEADER_BLUE, 1, 0)
        mask_inner = add_section("MASK", HEADER_BLUE, 1, 1)
        inpaint_inner = add_section("INPAINT", HEADER_PURPLE, 1, 2)
        final_inner = add_section("FINAL", HEADER_PURPLE, 1, 3)

        # Grid placement helper - returns a place_widget() closure for a given parent frame
        def _grid_placer(parent, max_columns=4, pady=2):
            state = [0, 0]  # [row, col]
            def place_widget(placed_widget, column_span=1):
                placed_widget.grid(row=state[0], column=state[1], padx=6, pady=pady, sticky="w", columnspan=column_span)
                state[1] += column_span
                if state[1] >= max_columns:
                    state[0] += 1; state[1] = 0
            return place_widget

        # VIEW
        view_placer = _grid_placer(view_inner)
        view_section = view_inner
        view_placer(ttk.Checkbutton(view_section, text="Fit to Window", variable=self.fit_to_window_var,
                               command=lambda: self._present(self._last_presented_frame), style="Dark.TCheckbutton"))
        view_placer(ttk.Label(view_section, text="Display Scale", style="Dark.TLabel"))
        display_scale_entry = tk.Entry(view_section, textvariable=self.display_user_scale_var, width=5, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        display_scale_entry.bind('<Return>', lambda tk_event: self._present(self._last_presented_frame))
        display_scale_entry.bind('<FocusOut>', lambda tk_event: self._present(self._last_presented_frame))
        view_placer(display_scale_entry)
        view_placer(ttk.Checkbutton(view_section, text="Show Detection", variable=self.show_detection_var, style="Dark.TCheckbutton"))
        view_placer(ttk.Checkbutton(view_section, text="Show Tracking", variable=self.show_tracking_var, style="Dark.TCheckbutton"))
        view_placer(ttk.Checkbutton(view_section, text="Show Mask", variable=self.show_mask_var, style="Dark.TCheckbutton"))
        view_placer(ttk.Checkbutton(view_section, text="Overlay Saved Mask", variable=self.overlay_mask_enabled_var, style="Dark.TCheckbutton"))
        view_placer(ttk.Button(view_section, text="Load Mask Video", command=self.load_mask_overlay_video, style="Blue.TButton"))
        view_placer(ttk.Label(view_section, text="Preview Proxy", style="Dark.TLabel"))
        preview_proxy_combo = ttk.Combobox(view_section, textvariable=self.proxy_size_var, values=list(PREVIEW_PROXY_SIZES),
                                   state="readonly", width=6)
        preview_proxy_combo.bind("<<ComboboxSelected>>", self._on_proxy_size_change)
        view_placer(preview_proxy_combo)
        view_placer(ttk.Button(view_section, text="Clear Preview Cache", command=self.clear_preview_cache, style="Blue.TButton"))

        # SETTINGS (General)
        settings_placer = _grid_placer(settings_inner)
        settings_section = settings_inner
        settings_placer(ttk.Checkbutton(settings_section, text="Use GPU", variable=self.use_gpu_var, command=self._toggle_gpu, style="Dark.TCheckbutton"))
        settings_placer(ttk.Checkbutton(settings_section, text="Use Parallel", variable=self.use_parallel_var, style="Dark.TCheckbutton"))
        settings_placer(ttk.Checkbutton(settings_section, text="Use Saved Data", variable=self.use_saved_data_var, style="Dark.TCheckbutton"))
        settings_placer(ttk.Label(settings_section, text="Detect Scale", style="Dark.TLabel"))
        detect_scale_entry = tk.Entry(settings_section, textvariable=self.detect_downscale_var, width=5, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        detect_scale_entry.bind('<Return>', lambda tk_event: self._invalidate_live_detections())
        settings_placer(detect_scale_entry)
        settings_placer(ttk.Checkbutton(settings_section, text="Auto-Save Preview", variable=self.auto_save_preview_var, style="Dark.TCheckbutton"))
        settings_placer(ttk.Checkbutton(settings_section, text="Debug Log", variable=self.debug_logging_var, style="Dark.TCheckbutton"))

        # DATASET
        dataset_placer = _grid_placer(dataset_inner)
        dataset_section = dataset_inner
        dataset_placer(ttk.Label(dataset_section, text="Dataset Folder", style="Dark.TLabel"))
        dataset_path_entry = tk.Entry(dataset_section, textvariable=self.dataset_path_var, width=28, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        dataset_placer(dataset_path_entry, column_span=2)
        dataset_placer(ttk.Button(dataset_section, text="Browse", command=self.set_dataset_folder, style="Blue.TButton"))
        dataset_placer(ttk.Button(dataset_section, text="Reload Dataset", command=self.reload_dataset_from_path, style="Blue.TButton"))
        dataset_placer(ttk.Button(dataset_section, text="Harvest Samples", command=self.harvest_samples_from_video, style="Green.TButton"))
        dataset_placer(ttk.Label(dataset_section, text="Sample W/H", style="Dark.TLabel"))
        crop_width_entry = tk.Entry(dataset_section, textvariable=self.crop_width_var, width=5, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        dataset_placer(crop_width_entry)
        crop_height_entry = tk.Entry(dataset_section, textvariable=self.crop_height_var, width=5, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        dataset_placer(crop_height_entry)

        # TRAINING
        training_placer = _grid_placer(training_inner)
        training_section = training_inner
        training_placer(ttk.Label(training_section, text="Active Preset", style="Dark.TLabel"))
        active_preset_entry = tk.Entry(training_section, textvariable=self.active_preset_var, width=16, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        training_placer(active_preset_entry)
        training_placer(ttk.Checkbutton(training_section, text="Use Trueform Mask", variable=self.use_trueform_mask_var, style="Dark.TCheckbutton"))
        training_placer(ttk.Button(training_section, text="Build Trueform", command=self.build_trueform_for_active, style="Green.TButton"))
        training_placer(ttk.Button(training_section, text="Add Crop to Preset", command=self.add_guided_crop_to_preset, style="Green.TButton"))

        # DETECTION
        detection_placer = _grid_placer(detection_inner)
        detection_section = detection_inner
        detection_placer(ttk.Label(detection_section, text="Threshold", style="Dark.TLabel"))
        threshold_entry = tk.Entry(detection_section, textvariable=self.match_threshold_var, width=6, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        threshold_entry.bind('<Return>', lambda tk_event: (self._invalidate_live_detections(), self._read_and_show()))
        threshold_entry.bind('<FocusOut>', lambda tk_event: (self._invalidate_live_detections(), self._read_and_show()))
        detection_placer(threshold_entry)
        detection_placer(ttk.Button(detection_section, text="Detect (Frame)", command=self.detect_current_frame, style="Blue.TButton"))
        detection_placer(ttk.Button(detection_section, text="Start Track", command=self.start_tracking_from_here, style="Green.TButton"))
        detection_placer(ttk.Button(detection_section, text="Clear Tracks", command=self.clear_tracks, style="Green.TButton"))

        # MASK
        mask_placer = _grid_placer(mask_inner)
        mask_section = mask_inner
        mask_placer(ttk.Label(mask_section, text="Dilation", style="Dark.TLabel"))
        dilation_entry = tk.Entry(mask_section, textvariable=self.mask_dilation_var, width=5, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        mask_placer(dilation_entry)
        mask_placer(ttk.Button(mask_section, text="Mark Frame Good", command=self.mark_current_frame_good, style="Green.TButton"))
        mask_placer(ttk.Button(mask_section, text="Unmark Frame Good", command=self.unmark_current_frame_good, style="Green.TButton"))

        # INPAINT (per-frame)
        inpaint_placer = _grid_placer(inpaint_inner)
        inpaint_section = inpaint_inner
        inpaint_placer(ttk.Button(inpaint_section, text="Inpaint (Temporal)", command=self.inpaint_current_frame_temporal, style="Green.TButton"))
        inpaint_placer(ttk.Label(inpaint_section, text="Method", style="Dark.TLabel"))
        inpaint_method_entry = tk.Entry(inpaint_section, textvariable=self.inpaint_method_var, width=8, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        inpaint_placer(inpaint_method_entry)
        inpaint_placer(ttk.Label(inpaint_section, text="Radius", style="Dark.TLabel"))
        inpaint_radius_entry = tk.Entry(inpaint_section, textvariable=self.inpaint_radius_var, width=5, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        inpaint_placer(inpaint_radius_entry)
        inpaint_placer(ttk.Label(inpaint_section, text="Scene Thresh", style="Dark.TLabel"))
        scene_threshold_entry = tk.Entry(inpaint_section, textvariable=self.temporal_scene_threshold_var, width=6, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        inpaint_placer(scene_threshold_entry)
        inpaint_placer(ttk.Label(inpaint_section, text="Max Search", style="Dark.TLabel"))
        max_search_entry = tk.Entry(inpaint_section, textvariable=self.temporal_max_search_var, width=6, bg=ENTRY_BACKGROUND_COLOR, fg=ENTRY_FOREGROUND_COLOR, insertbackground=ENTRY_FOREGROUND_COLOR)
        inpaint_placer(max_search_entry)

        # FINAL (exports)
        final_placer = _grid_placer(final_inner, pady=1)
        final_section = final_inner
        final_placer(ttk.Button(final_section, text="Export Mask Video", command=self.export_mask_video, style="Blue.TButton"))
        final_placer(ttk.Button(final_section, text="Export Inpainted Video", command=self.export_inpaint_video, style="Blue.TButton"))

        # Buttons/checkboxes shouldn't keep keyboard focus, so Space/arrows always reach the hotkeys
        def _no_focus(widget):
            for child in widget.winfo_children():
                if isinstance(child, (ttk.Button, ttk.Checkbutton, ttk.Combobox)):
                    child.configure(takefocus=False)
                _no_focus(child)
        _no_focus(main_frame)

        # Hotkeys (ignored while typing in an entry / text box)
        self._bind_key('<space>', lambda tk_event: self.toggle_play_pause())
        self._bind_key('<Left>', lambda tk_event: self.step_frames(-1))
        self._bind_key('<Right>', lambda tk_event: self.step_frames(1))
        self._bind_key('<Shift-Left>', lambda tk_event: self.step_frames(-self._fps_int()))
        self._bind_key('<Shift-Right>', lambda tk_event: self.step_frames(self._fps_int()))
        self._bind_key('<Home>', lambda tk_event: self.seek(0))
        self._bind_key('<End>', lambda tk_event: self.seek((self.source_video_reader.frame_count - 1) if self.source_video_reader else 0))
        self._bind_key('<n>', lambda tk_event: self.next_missing_detection())
        self._bind_key('<g>', lambda tk_event: self.toggle_current_frame_good())
        self._bind_key('<G>', lambda tk_event: self.mark_good_run())
        self._bind_key('<b>', lambda tk_event: self.mark_current_detection_bad())
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._highlight_mode_button()
        self._refresh_workflow()
        self.root.after(33, self._update_loop)
        self.root.after(5000, self._progress_loop)
        self.root.after(50, self._pump_log_queue)

    #region SIDEBAR
    def _step_card(self, parent, step_number: int, title: str) -> Dict[str, Any]:
        step_card_frame = tk.Frame(parent, bg="#202020", highlightthickness=1, highlightbackground="#333333")
        step_card_frame.pack(side=tk.TOP, fill=tk.X, pady=2)
        step_header_label = tk.Label(step_card_frame, text=f"{step_number}. {title}", bg="#202020", fg="#888888", font=("Segoe UI", 10, "bold"), anchor="w")
        step_header_label.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(3, 0))
        step_status_label = tk.Label(step_card_frame, text="", bg="#202020", fg="#aaaaaa", font=("Segoe UI", 9), anchor="w", justify=tk.LEFT,
                          wraplength=SIDEBAR_WIDTH - 30)
        step_status_label.pack(side=tk.TOP, fill=tk.X, padx=6)
        step_body_frame = tk.Frame(step_card_frame, bg="#202020")
        step_body_frame.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(0, 4))
        step_widgets = {"step_card_frame": step_card_frame, "step_header_label": step_header_label, "step_status_label": step_status_label, "step_body_frame": step_body_frame}
        self.workflow_step_widgets[step_number] = step_widgets
        return step_widgets

    def _step_buttons(self, step: Dict[str, Any], buttons: List[Tuple[str, Any]]):
        button_row_frame = tk.Frame(step["step_body_frame"], bg="#202020")
        button_row_frame.pack(side=tk.TOP, fill=tk.X, pady=1)
        for button_text, button_command in buttons:
            ttk.Button(button_row_frame, text=button_text, command=button_command, style="Blue.TButton").pack(side=tk.LEFT, padx=(0, 4))

    def _toggle_advanced(self):
        if self.advanced_controls_frame.winfo_ismapped():
            self.advanced_controls_frame.pack_forget()
            self.advanced_toggle_button.configure(text="Show advanced settings \u25be")
        else:
            self.advanced_controls_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(1, 2), before=self.advanced_toggle_button.master)
            self.advanced_toggle_button.configure(text="Hide advanced settings \u25b4")

    def _refresh_workflow(self):
        """Update step statuses, highlight the current step and show what to do next."""
        if not hasattr(self, "workflow_step_widgets"):
            return
        total = int(self.source_video_reader.frame_count) if self.source_video_reader else 0
        detected_frame_set, masked_frame_set, inpainted_frame_set = self._timeline_status_sets
        good_frame_set = set(self.good_frame_indices)
        no_detection_frame_set = set(self.no_detection_frame_indices)
        workflow_step, workflow_hint = workflow_state(self.source_video_reader is not None, len(self.cursor_template_images), total, detected_frame_set, no_detection_frame_set, good_frame_set, masked_frame_set, inpainted_frame_set)
        if self.active_task is not None:
            workflow_hint = f"Working: {self.active_task['title']}... You can keep reviewing frames meanwhile."
        self.workflow_hint_label.configure(text=workflow_hint)
        scanned_frame_set = detected_frame_set | no_detection_frame_set | good_frame_set
        review_frame_set = no_detection_frame_set - good_frame_set - detected_frame_set
        step_status_texts = {
            1: (f"{len(self.cursor_template_images)} sample(s)" + (f" in {self.dataset_folder}" if self.dataset_folder else "") +
                ".  Left-click the cursor in the video to add one; right-click a thumbnail to remove it."),
            2: (f"Cursor found: {len(detected_frame_set - good_frame_set)}   no cursor: {len(no_detection_frame_set - good_frame_set - detected_frame_set)}   "
                f"not scanned: {max(0, total - len(scanned_frame_set))}"),
            3: f"{len(review_frame_set)} to review   {len(good_frame_set)} marked good (no cursor)",
            4: f"{len(masked_frame_set & (detected_frame_set - good_frame_set))} / {len(detected_frame_set - good_frame_set)} masks built",
            5: f"{len(inpainted_frame_set)} / {max(0, total - len(good_frame_set))} frames inpainted",
            6: "Writes cached inpainted frames (source frames for GOOD / missing ones).",
        }
        for step_number, step_widgets in self.workflow_step_widgets.items():
            step_widgets["step_status_label"].configure(text=step_status_texts.get(step_number, ""))
            if step_number == workflow_step:
                step_widgets["step_header_label"].configure(fg=PLAYHEAD_COLOR)
                step_widgets["step_card_frame"].configure(highlightbackground=PLAYHEAD_COLOR)
            else:
                step_widgets["step_header_label"].configure(fg=HEADER_GREEN if step_number < workflow_step else "#888888")
                step_widgets["step_card_frame"].configure(highlightbackground="#333333")
        self._draw_thumbnails()

    def _draw_thumbnails(self):
        thumb_canvas_widget = self.thumbnail_canvas
        thumb_canvas_widget.delete("all")
        self._thumbnail_canvas_items, self._thumbnail_photo_refs = [], []
        sorted_template_names = sorted(self.cursor_template_images.keys(), key=lambda template_name: self._template_mtime(template_name), reverse=True)
        thumb_x_offset = 2
        for template_name in sorted_template_names:
            template_image = self.cursor_template_images[template_name]
            template_height, template_width = template_image.shape[:2]
            thumb_scale = 40.0 / max(template_height, 1)
            thumb_width = max(4, int(template_width * thumb_scale))
            if thumb_x_offset + thumb_width > thumb_canvas_widget.winfo_width() and thumb_x_offset > 2:
                thumb_canvas_widget.create_text(thumb_x_offset + 2, 22, anchor="w", text=f"+{len(sorted_template_names) - len(self._thumbnail_canvas_items)}", fill="#888888")
                break
            thumb_photo = ImageTk.PhotoImage(Image.fromarray(cv2.resize(template_image, (thumb_width, 40), interpolation=cv2.INTER_AREA)))
            thumb_canvas_widget.create_image(thumb_x_offset, 2, anchor="nw", image=thumb_photo)
            self._thumbnail_photo_refs.append(thumb_photo)
            self._thumbnail_canvas_items.append((thumb_x_offset, thumb_x_offset + thumb_width, template_name))
            thumb_x_offset += thumb_width + 3
        if not sorted_template_names:
            thumb_canvas_widget.create_text(6, 22, anchor="w", text="No samples yet - left-click the cursor in the video",
                          fill="#777777", font=("Segoe UI", 8))

    def _template_mtime(self, template_name: str) -> float:
        try:
            return os.path.getmtime(os.path.join(self.dataset_folder or "", template_name))
        except OSError:
            return 0.0

    def _on_thumb_right_click(self, event):
        """Remove a sample (deletes the image file from the samples folder)."""
        for thumb_x0, thumb_x1, template_name in self._thumbnail_canvas_items:
            if thumb_x0 <= event.x <= thumb_x1:
                sample_file_path = os.path.join(self.dataset_folder or "", template_name)
                try:
                    if os.path.isfile(sample_file_path):
                        os.remove(sample_file_path)
                    print(f"[DATASET] Removed sample {template_name}")
                except OSError as remove_error:
                    print(f"[DATASET] Failed to remove sample {template_name}: {remove_error}")
                self.cursor_template_images.pop(template_name, None)
                self._templates_changed()
                return

    def open_samples_folder(self):
        if not self.dataset_folder:
            print("[DATASET] Open a video first.")
            return
        os.makedirs(self.dataset_folder, exist_ok=True)
        try:
            os.startfile(self.dataset_folder)  # type: ignore[attr-defined]
        except Exception as open_error:
            print(f"[DATASET] Cannot open folder: {open_error}")

    def _highlight_mode_button(self):
        current_mode = (self.preview_mode_var.get() or "SOURCE").upper()
        for mode, mode_button_widget in getattr(self, "preview_mode_buttons", {}).items():
            mode_button_widget.configure(style="Green.TButton" if mode == current_mode else "Blue.TButton")

    def _bind_key(self, sequence: str, handler):
        def _callback(event):
            if isinstance(event.widget, (tk.Entry, ttk.Entry, tk.Text)):
                return None
            handler(event)
            return "break"
        self.root.bind(sequence, _callback)

    def _fps_int(self) -> int:
        return max(1, int(round(self.source_video_reader.frames_per_second))) if self.source_video_reader else 30

    def _setup_logging(self):
        
        print("[INIT] UI ready. Use Open Video to begin.")

    def _pump_log_queue(self):
        """Main-thread UI pump: drains the log queue, applies async live detections, polls the background task."""
        queued_log_lines = []
        try:
            while len(queued_log_lines) < 500:
                queued_log_lines.append(self._ui_log_queue.get_nowait())
        except queue.Empty:
            pass
        if queued_log_lines:
            log_text = self.log_text_widget
            log_text.configure(state=tk.NORMAL)
            log_text.insert(tk.END, "".join(queued_log_lines))
            excess_line_count = int(log_text.index("end-1c").split(".")[0]) - 1000
            if excess_line_count > 0:
                log_text.delete("1.0", f"{excess_line_count}.0")
            log_text.see(tk.END)
            log_text.configure(state=tk.DISABLED)

        needs_rerender = False
        try:
            while True:
                frame_index, live_detection = self._live_result_queue.get_nowait()
                if len(self._live_detection_cache) > 5000:
                    self._live_detection_cache.clear()
                self._live_detection_cache[frame_index] = live_detection
                needs_rerender = needs_rerender or frame_index == self.current_frame_index
        except queue.Empty:
            pass
        if needs_rerender and not self.is_playing and not self._is_scrubbing:
            self._request_render(full_quality_render=True)

        if self.active_task is not None:
            self._poll_task()
        self.root.after(50, self._pump_log_queue)

    #endregion

    #region VIDEOIO
    def open_video(self):
        if self.active_task is not None:
            print("[VIDEO] Wait for (or cancel) the running task before opening another video.")
            return
        video_path = filedialog.askopenfilename(title="Select Video", filetypes=[("Video", "*.mp4;*.mov;*.avi;*.mkv;*.webm"), ("All", "*.*")])
        if not video_path:
            return
        self.pause()
        self._stop_proxy_builder()
        self._close_preview_reader()
        if self.source_video_reader:
            self.source_video_reader.release()
        self.source_video_reader = VideoReader(video_path)
        self.source_video_path = video_path
        self.current_frame_index = 0
        self.track_points.clear()
        self.last_detection = None
        self.frame_detections_cache.clear()
        self._invalidate_live_detections()
        self._timeline_status_sets = (set(), set(), set())
        self._start_preview_proxy(video_path)
        print(f"[VIDEO] Opened: {video_path} ({self.source_video_reader.frame_width}x{self.source_video_reader.frame_height} @ {self.source_video_reader.frames_per_second:.2f} fps, {self.source_video_reader.frame_count} frames)")
        # Default dataset directory to <video_dir>/cursor
        default_dataset_folder = os.path.join(os.path.dirname(video_path), "cursor")
        self.dataset_folder = default_dataset_folder
        self.dataset_path_var.set(default_dataset_folder)
        if os.path.isdir(default_dataset_folder):
            self._load_dataset_to_templates(default_dataset_folder)
        else:
            self.cursor_template_images.clear()
            self._templates_changed(reload_matchers=True)
            print(f"[DATASET] No samples yet. Clicked cursor samples will be saved to: {default_dataset_folder}")
        # Load any saved good frames for this video
        self._load_good_frames()
        self._load_no_detection_frames()
        # Load bad detections (per-bbox) cache
        self._load_bad_detections_cache()
        # Initial progress update
        self._update_progress_labels()
        self._read_and_show()

    def open_templates_folder(self):
        # Backward-compatible manual load, but templates == dataset
        chosen_dataset_folder = filedialog.askdirectory(title="Select Dataset/Templates Folder")
        if not chosen_dataset_folder:
            return
        self.dataset_folder = chosen_dataset_folder
        self.dataset_path_var.set(chosen_dataset_folder)
        self._load_dataset_to_templates(chosen_dataset_folder)

    #endregion

    #region PLAYBACK
    def play(self):
        if not self.source_video_reader:
            print("[WARN] Open a video first.")
            return
        self.is_playing = True
        self._playback_clock = None
        self.play_pause_button.configure(text="Pause")
        print("[PLAY] Playing")

    def pause(self):
        was_playing = self.is_playing
        self.is_playing = False
        self._playback_clock = None
        self.play_pause_button.configure(text="Play")
        if was_playing:
            print("[PLAY] Paused")
            # Playback shows fast proxy frames; process the frame we stopped on at full quality
            self._request_render(full_quality_render=True)

    def toggle_play_pause(self):
        if self.is_playing:
            self.pause()
        else:
            self.play()

    def seek(self, frame_index: int, full_quality_render: bool = True):
        """Move the playhead; rendering is coalesced on idle (fast proxy frame if full_quality_render=False)."""
        if not self.source_video_reader or self.source_video_reader.frame_count <= 0:
            return
        self.current_frame_index = max(0, min(int(frame_index), self.source_video_reader.frame_count - 1))
        self._playback_clock = None
        self._update_playhead()
        self._update_time_display()
        self._request_render(full_quality_render=full_quality_render)

    def step_frames(self, frame_delta: int):
        if self.is_playing:
            self.is_playing = False
            self.play_pause_button.configure(text="Play")
        self.seek(self.current_frame_index + frame_delta)

    def _request_render(self, full_quality_render: bool):
        self._render_full_requested = self._render_full_requested or full_quality_render
        if self._render_after_job is None:
            self._render_after_job = self.root.after_idle(self._do_render)

    def _do_render(self):
        self._render_after_job = None
        render_full_quality, self._render_full_requested = self._render_full_requested, False
        if render_full_quality:
            self._read_and_show()
        else:
            self._show_fast()

    def on_close(self):
        self.is_playing = False
        if self.active_task is not None:
            self.active_task["cancel"].set()
            if self._active_task_thread is not None:
                self._active_task_thread.join(timeout=5)
        self._stop_proxy_builder()
        self._close_preview_reader()
        if self.source_video_reader:
            self.source_video_reader.release()
        sys.stdout, sys.stderr = self._original_stdout, self._original_stderr
        self.root.destroy()

    #endregion

    #region TASKS
    def _start_task(self, task_title: str, worker_function, *worker_args) -> bool:
        """Run worker_function(*worker_args) on a worker thread with its own VideoReader. One task at a time."""
        if not self.source_video_reader or not self.source_video_path:
            print("[TASK] Open a video first.")
            return False
        if self.active_task is not None:
            print(f"[TASK] Busy with '{self.active_task['title']}'. Wait or press Cancel.")
            return False
        self.pause()
        task_state = {"title": task_title, "cancel": threading.Event(), "done": 0, "total": 0, "text": "",
                "started": time.perf_counter(), "finished": False}
        self.active_task = task_state

        def task_runner():
            video_reader = None
            try:
                video_reader = VideoReader(self.source_video_path)
                self._worker_video_reader = video_reader
                worker_function(*worker_args)
            except Exception:
                print(f"[TASK] '{task_title}' failed:\n{traceback.format_exc()}")
            finally:
                self._worker_video_reader = None
                if video_reader is not None:
                    video_reader.release()
                task_state["finished"] = True

        self._active_task_thread = threading.Thread(target=task_runner, daemon=True)
        self._active_task_thread.start()
        self.task_progress_frame.pack(side=tk.TOP, fill=tk.X, pady=(0, 4), after=self._task_anchor_frame)
        self.task_progress_bar.configure(value=0)
        self.task_progress_label.configure(text=f"{task_title}...")
        print(f"[TASK] Started: {task_title}")
        self._refresh_workflow()
        return True

    def _task_tick(self, frames_done: int, frames_total: int, status_text: str = "") -> bool:
        """Called from the worker to report progress. Returns True if the task should stop."""
        active_task_state = self.active_task
        if active_task_state is None:
            return True
        active_task_state["done"], active_task_state["total"], active_task_state["text"] = frames_done, frames_total, status_text
        return active_task_state["cancel"].is_set()

    def _cancel_task(self):
        if self.active_task is not None:
            self.active_task["cancel"].set()
            self.task_progress_label.configure(text=f"Cancelling {self.active_task['title']}...")

    def _in_worker(self) -> bool:
        return self._active_task_thread is not None and threading.current_thread() is self._active_task_thread

    def _active_video_reader(self) -> Optional[VideoReader]:
        """VideoReader for the calling thread (workers never share the UI's capture)."""
        if self._in_worker() and self._worker_video_reader is not None:
            return self._worker_video_reader
        return self.source_video_reader

    def _poll_task(self):
        active_task_state = self.active_task
        if active_task_state is None:
            return
        if active_task_state["total"] > 0:
            completion_fraction = active_task_state["done"] / active_task_state["total"]
            self.task_progress_bar.configure(value=int(completion_fraction * 1000))
            elapsed = time.perf_counter() - active_task_state["started"]
            eta_seconds = (elapsed / completion_fraction - elapsed) if completion_fraction > 0.002 else 0
            eta_text = f"  ~{format_timecode(eta_seconds)[:8]} left" if eta_seconds > 0 else ""
            self.task_progress_label.configure(
                text=f"{active_task_state['title']}: {active_task_state['done']}/{active_task_state['total']} ({completion_fraction * 100:.0f}%){eta_text}" +
                     (f"\n{active_task_state['text']}" if active_task_state['text'] else ""))
        # Live-refresh counts / timeline while the task writes results
        if (self._progress_labels_dirty or active_task_state["finished"]) and time.perf_counter() - self._last_progress_refresh > 1.5:
            self._update_progress_labels()
        if active_task_state["finished"]:
            self.active_task = None
            self._active_task_thread = None
            self.task_progress_frame.pack_forget()
            was_cancelled = active_task_state["cancel"].is_set()
            print(f"[TASK] {'Cancelled' if was_cancelled else 'Finished'}: {active_task_state['title']} "
                  f"({time.perf_counter() - active_task_state['started']:.1f}s)")
            self.frame_detections_cache.clear()
            self._update_progress_labels()
            self._request_render(full_quality_render=True)

    #endregion

    #region PROXY
    def _set_preview_status(self, status_text: str):
        self.preview_status_label.configure(text=status_text)

    def _start_preview_proxy(self, video_path: str):
        """Use a cached proxy if present, otherwise build one in the background."""
        self._stop_proxy_builder()
        self._close_preview_reader()
        proxy_max_height = PREVIEW_PROXY_SIZES.get(self.proxy_size_var.get(), 0)
        if not proxy_max_height:
            self._set_preview_status("Preview: source (proxy off)")
            return
        try:
            proxy_path = get_preview_proxy_path(video_path, proxy_max_height)
        except OSError as proxy_error:
            self._set_preview_status(f"Preview: source (proxy error: {proxy_error})")
            return
        if os.path.exists(proxy_path):
            self._open_preview_reader(proxy_path)
            return
        builder = PreviewProxyBuilder(video_path, proxy_path, proxy_max_height)
        self.preview_proxy_builder = builder
        builder.start()
        self._set_preview_status("Preview: building proxy 0%")
        self.root.after(250, lambda: self._poll_proxy_builder(builder))

    def _poll_proxy_builder(self, builder: PreviewProxyBuilder):
        if builder is not self.preview_proxy_builder:
            return
        if not builder.build_done:
            self._set_preview_status(f"Preview: building {builder.proxy_max_height}p proxy {builder.build_progress * 100:.0f}%")
            self.root.after(250, lambda: self._poll_proxy_builder(builder))
            return
        self.preview_proxy_builder = None
        if builder.build_error:
            self._set_preview_status(f"Preview: source (proxy failed: {builder.build_error})")
            print(f"[PROXY] Failed for {builder.input_video_path}: {builder.build_error}")
        elif builder.input_video_path == self.source_video_path:
            self._open_preview_reader(builder.output_proxy_path)

    def _open_preview_reader(self, proxy_path: str):
        opened_proxy_reader = VideoReader(proxy_path)
        if opened_proxy_reader.frame_count <= 0:
            opened_proxy_reader.release()
            self._set_preview_status("Preview: source (cannot open proxy)")
            return
        self.proxy_video_reader = opened_proxy_reader
        # The proxy holds exactly the frames cv2 can decode; trust it if the container over-reports
        if self.source_video_reader and opened_proxy_reader.frame_count < self.source_video_reader.frame_count:
            print(f"[PROXY] Frame count corrected from {self.source_video_reader.frame_count} to {opened_proxy_reader.frame_count}")
            self.source_video_reader.frame_count = opened_proxy_reader.frame_count
            self.current_frame_index = min(self.current_frame_index, opened_proxy_reader.frame_count - 1)
            self._draw_timeline()
        self._set_preview_status(f"Preview: {opened_proxy_reader.frame_height}p proxy (fast scrub)")
        print(f"[PROXY] Using preview proxy: {proxy_path}")

    def _close_preview_reader(self):
        if self.proxy_video_reader is not None:
            self.proxy_video_reader.release()
        self.proxy_video_reader = None

    def _stop_proxy_builder(self):
        if self.preview_proxy_builder is not None:
            self.preview_proxy_builder.cancel()
        self.preview_proxy_builder = None

    def _on_proxy_size_change(self, event=None):
        self.root.focus_set()
        if self.source_video_reader and self.source_video_path:
            self._start_preview_proxy(self.source_video_path)

    def clear_preview_cache(self):
        """Delete cached proxy files, then rebuild for the current video."""
        self._stop_proxy_builder()
        self._close_preview_reader()
        removed_cache_count = 0
        if os.path.isdir(PREVIEW_PROXY_CACHE_DIR):
            for cache_filename in os.listdir(PREVIEW_PROXY_CACHE_DIR):
                if cache_filename.lower().endswith(".avi"):
                    try:
                        os.remove(os.path.join(PREVIEW_PROXY_CACHE_DIR, cache_filename))
                        removed_cache_count += 1
                    except OSError:
                        pass
        print(f"[PROXY] Cleared {removed_cache_count} cached preview file(s) from {PREVIEW_PROXY_CACHE_DIR}")
        if self.source_video_reader and self.source_video_path:
            self._start_preview_proxy(self.source_video_path)

    def _show_fast(self):
        """
        Lightweight display-only render used while playing/scrubbing: proxy frame (or cached
        mask/inpaint PNG at reduced decode size) + cached detection bbox. No live detection,
        no autosave. The full-resolution frame is processed by _read_and_show() once settled.
        """
        if not self.source_video_reader:
            return
        frame_index = self.current_frame_index
        preview_mode_name = (self.preview_mode_var.get() or "SOURCE").upper()
        self._live_status_text = ""
        display_frame = None
        if preview_mode_name == "INPAINT":
            inpainted_png_path = self._inpainted_path_for_frame(frame_index)
            if inpainted_png_path and os.path.isfile(inpainted_png_path):
                display_frame = cv2.imread(inpainted_png_path, cv2.IMREAD_REDUCED_COLOR_2)
        elif preview_mode_name == "MASK":
            mask_png_path = self._mask_path_for_frame(frame_index)
            if mask_png_path and os.path.isfile(mask_png_path):
                mask_image = cv2.imread(mask_png_path, cv2.IMREAD_REDUCED_GRAYSCALE_2)
                if mask_image is not None:
                    display_frame = cv2.cvtColor(mask_image, cv2.COLOR_GRAY2BGR)
        if display_frame is None:
            display_video_reader = self.proxy_video_reader if self.proxy_video_reader is not None else self.source_video_reader
            display_frame = display_video_reader.read_frame(frame_index)
            if display_frame is None:
                return
            if preview_mode_name in ("SOURCE", "DETECTION"):
                proxy_to_source_scale = display_frame.shape[1] / max(1, self.source_video_reader.frame_width)  # proxy -> source scale
                if frame_index in self.good_frame_indices:
                    cv2.putText(display_frame, "GOOD (skipped)", (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 200, 0), 2, cv2.LINE_AA)
                elif self.use_saved_data_var.get() and (preview_mode_name == "DETECTION" or self.show_detection_var.get()):
                    self._load_detections_cache()
                    cached_detection = self.frame_detections_cache.get(frame_index)
                    if cached_detection is not None:
                        try:
                            cached_bbox = tuple(int(bbox_component) for bbox_component in cached_detection.get('bbox', [0, 0, 0, 0]))
                            if not self._is_bad_candidate(frame_index, cached_bbox):  # type: ignore[arg-type]
                                draw_bbox(display_frame, tuple(int(round(bbox_component * proxy_to_source_scale)) for bbox_component in cached_bbox), (0, 255, 255), "DET")  # type: ignore[arg-type]
                        except Exception:
                            pass
        # Same on-screen size as the full render so click mapping and layout stay stable
        self._present(display_frame)
        # The displayed frame is a proxy; don't let frame-dependent tools act on a stale full-res frame
        self.current_frame_bgr = None
        self.last_preview_bbox = None
        try:
            self.frame_entry_var.set(str(frame_index + 1))
        except Exception:
            pass

    def _display_scale_for(self, source_frame_width: int, source_frame_height: int) -> float:
        if self.fit_to_window_var.get():
            canvas_width, canvas_height = self.video_canvas.winfo_width(), self.video_canvas.winfo_height()
            if canvas_width > 1 and canvas_height > 1:
                return max(0.01, min(canvas_width / max(source_frame_width, 1), canvas_height / max(source_frame_height, 1), 3.0))
        try:
            return max(0.01, float(self.display_user_scale_var.get()))
        except Exception:
            return 0.5

    def _present(self, composed_frame: Optional[np.ndarray]):
        """
        Show a composed view (any size; proxy/reduced images are stretched to source size) fit and
        centered in the video canvas. Keeps display_scale/offset in *source* pixels for click mapping.
        """
        if composed_frame is None or not self.source_video_reader:
            return
        self._last_presented_frame = composed_frame
        display_scale = self._display_scale_for(self.source_video_reader.frame_width, self.source_video_reader.frame_height)
        display_width, display_height = max(1, int(self.source_video_reader.frame_width * display_scale)), max(1, int(self.source_video_reader.frame_height * display_scale))
        resize_interpolation = cv2.INTER_AREA if composed_frame.shape[1] > display_width else cv2.INTER_LINEAR
        resized_frame = cv2.resize(composed_frame, (display_width, display_height), interpolation=resize_interpolation)
        tk_photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(resized_frame, cv2.COLOR_BGR2RGB)))
        canvas_width, canvas_height = self.video_canvas.winfo_width(), self.video_canvas.winfo_height()
        offset_x, offset_y = max(0, (canvas_width - display_width) // 2), max(0, (canvas_height - display_height) // 2)
        self.display_scale_factor = display_scale
        self.display_size = (display_width, display_height)
        self.display_offset = (offset_x, offset_y)
        self.video_canvas.image = tk_photo  # keep reference
        if self._canvas_image_item_id is None:
            self._canvas_image_item_id = self.video_canvas.create_image(offset_x, offset_y, anchor=tk.NW, image=tk_photo)
        else:
            self.video_canvas.itemconfig(self._canvas_image_item_id, image=tk_photo)
            self.video_canvas.coords(self._canvas_image_item_id, offset_x, offset_y)
        self.video_canvas.tag_raise("hover")

    def _canvas_to_frame(self, canvas_x: int, canvas_y: int) -> Optional[Tuple[int, int]]:
        """Map a canvas click to source-frame pixel coords (None if outside the image)."""
        image_offset_x, image_offset_y = self.display_offset
        display_width, display_height = self.display_size
        if not (image_offset_x <= canvas_x < image_offset_x + display_width and image_offset_y <= canvas_y < image_offset_y + display_height):
            return None
        display_scale = self.display_scale_factor if self.display_scale_factor > 0 else 1.0
        return int((canvas_x - image_offset_x) / display_scale), int((canvas_y - image_offset_y) / display_scale)

    def _on_canvas_hover(self, event):
        """Preview the sample box that a left-click would save."""
        canvas_widget = self.video_canvas
        canvas_widget.delete("hover")
        if not self.source_video_reader or self._canvas_to_frame(event.x, event.y) is None:
            return
        display_scale = self.display_scale_factor
        box_half_width, box_half_height = max(8, int(self.crop_width_var.get())) * display_scale / 2, max(8, int(self.crop_height_var.get())) * display_scale / 2
        canvas_widget.create_rectangle(event.x - box_half_width, event.y - box_half_height, event.x + box_half_width, event.y + box_half_height, outline="#00ff88",
                           dash=(4, 3), tags="hover")
        canvas_widget.create_text(event.x - box_half_width, event.y - box_half_height - 3, anchor="sw", fill="#00ff88", font=("Segoe UI", 8), tags="hover",
                      text=f"click = cursor here  ({int(self.crop_width_var.get())}x{int(self.crop_height_var.get())}, wheel resizes)")

    def _on_canvas_wheel(self, event):
        size_step = 4 if event.delta > 0 else -4
        for crop_size_var in (self.crop_width_var, self.crop_height_var):
            try:
                crop_size_var.set(max(12, min(400, int(crop_size_var.get()) + size_step)))
            except Exception:
                crop_size_var.set(85)
        self._on_canvas_hover(event)

    def _ensure_full_frame(self) -> bool:
        """Frame-dependent tools need the full-resolution frame (playback/scrub only shows the proxy)."""
        if not self.source_video_reader:
            return False
        if self.is_playing:
            self.is_playing = False
            self._playback_clock = None
            self.play_pause_button.configure(text="Play")
        if self.current_frame_bgr is None:
            self.current_frame_bgr = self.source_video_reader.read_frame(self.current_frame_index)
        return self.current_frame_bgr is not None

    def next_frame(self):
        if not self.source_video_reader:
            return
        self.current_frame_index = (self.current_frame_index + 1) % self.source_video_reader.frame_count
        self._read_and_show()

    def prev_frame(self):
        if not self.source_video_reader:
            return
        self.current_frame_index = max(0, self.current_frame_index - 1)
        self._read_and_show()

    def _update_loop(self):
        """
        Playback tick. Uses a wall clock so playback stays real-time: if decoding falls
        behind, intermediate frames are skipped instead of slowing down. Frames come from
        the fast proxy path; full processing happens when playback pauses.
        """
        next_tick_ms = 30
        if self.is_playing and self.source_video_reader and self.source_video_reader.frame_count > 0:
            playback_fps = self.source_video_reader.frames_per_second if self.source_video_reader.frames_per_second > 0 else 30.0
            now_seconds = time.perf_counter()
            if self._playback_clock is None:
                self._playback_clock = (now_seconds, self.current_frame_index)
            clock_start_time, clock_start_frame = self._playback_clock
            target_frame_index = clock_start_frame + int((now_seconds - clock_start_time) * playback_fps)
            if target_frame_index >= self.source_video_reader.frame_count:
                # Loop playback
                target_frame_index = 0
                self._playback_clock = (now_seconds, 0)
            if target_frame_index != self.current_frame_index:
                self.current_frame_index = target_frame_index
                self._show_fast()
                self._update_playhead()
                self._update_time_display()
            clock_start_time, clock_start_frame = self._playback_clock
            next_frame_due = clock_start_time + (self.current_frame_index - clock_start_frame + 1) / playback_fps
            next_tick_ms = int(max(1, min(250, (next_frame_due - time.perf_counter()) * 1000)))
        self.root.after(next_tick_ms, self._update_loop)

    def _progress_loop(self):
        """Periodically refresh progress counts (reads cache files), skipped while playing/scrubbing."""
        if not self.is_playing and not self._is_scrubbing:
            try:
                self._update_progress_labels()
            except Exception as progress_error:
                print(f"[UI] Progress update skipped: {progress_error}")
        self.root.after(5000, self._progress_loop)

    def _read_and_show(self):
        render_start_time = time.time()
        if not self.source_video_reader:
            return
        source_frame = self.source_video_reader.read_frame(self.current_frame_index)
        if source_frame is None:
            return
        self._live_status_text = ""
        self.debug_log(f"[PREVIEW] Frame {self.current_frame_index}: begin")
        self.current_frame_bgr = source_frame
        display_frame = source_frame.copy()

        # Apply preview mode shortcuts first
        preview_mode_name = (self.preview_mode_var.get() or "SOURCE").upper()
        if preview_mode_name == "INPAINT":
            inpainted_png_path = self._inpainted_path_for_frame(self.current_frame_index)
            if inpainted_png_path and os.path.isfile(inpainted_png_path):
                inpainted_frame_image = cv2.imread(inpainted_png_path, cv2.IMREAD_COLOR)
                if inpainted_frame_image is not None and inpainted_frame_image.shape[:2] == (self.source_video_reader.frame_height, self.source_video_reader.frame_width):
                    display_frame = inpainted_frame_image.copy()
            # In non-SOURCE modes, skip overlays entirely
            detection_bbox = None; detection_score = None
        elif preview_mode_name == "MASK":
            mask_png_path = self._mask_path_for_frame(self.current_frame_index)
            if mask_png_path and os.path.isfile(mask_png_path):
                mask_image = cv2.imread(mask_png_path, cv2.IMREAD_GRAYSCALE)
                if mask_image is not None and mask_image.shape[:2] == (self.source_video_reader.frame_height, self.source_video_reader.frame_width):
                    display_frame = cv2.cvtColor(mask_image, cv2.COLOR_GRAY2BGR)
            detection_bbox = None; detection_score = None
        else:
            # default SOURCE/DETECTION handled below; we allow detection bbox for DETECTION
            pass

        # If frame is marked good, skip detection/mask overlays and label the frame (SOURCE/DETECTION only)
        if preview_mode_name in ("SOURCE", "DETECTION") and self.current_frame_index in self.good_frame_indices:
            cv2.putText(display_frame, "GOOD (skipped)", (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 200, 0), 2, cv2.LINE_AA)
            detection_bbox = None
            detection_score = None
        elif preview_mode_name in ("SOURCE", "DETECTION"):
            # Live detection preview and pixel mask overlay using current dataset/trueforms
            detection_bbox = None
            detection_score = None
            # In DETECTION mode, we still allow bbox but ignore mask overlay and autosave
            if (preview_mode_name == "DETECTION") or (self.show_detection_var.get() or self.show_mask_var.get()):
                # Prefer saved detections for current frame
                live_detection = None
                detection_label = "DET"
                if self.use_saved_data_var.get():
                    self._load_detections_cache()
                    if self.current_frame_index in self.frame_detections_cache:
                        cached_detection = self.frame_detections_cache[self.current_frame_index]
                        detection_bbox = tuple(cached_detection.get('bbox', [0,0,0,0]))  # type: ignore
                        detection_score = cached_detection.get('score', None)
                        if cached_detection.get('source') == 'guided':
                            detection_label = "YOU"
                    else:
                        # Live detection runs on a background thread; the frame re-renders when it is ready
                        live_detection = self._live_detection(self.current_frame_index, source_frame)
                        detection_label = "LIVE"
                else:
                    live_detection = self._live_detection(self.current_frame_index, source_frame)
                    detection_label = "LIVE"
                if live_detection is not None:
                    # If this frame has bad detections, ignore overlapping candidate
                    if self._is_bad_candidate(self.current_frame_index, live_detection.bbox):
                        live_detection = None
                if live_detection is not None:
                    detection_bbox = live_detection.bbox
                    detection_score = live_detection.score
                if detection_bbox is not None:
                    draw_bbox(display_frame, detection_bbox, (0, 255, 255), f"{detection_label} {detection_score:.2f}" if detection_score is not None else detection_label)
        # Overlay mask (trueform preferred) - only in SOURCE mode, no auto-inpaint
        saved_preview_artifacts = False
        if preview_mode_name == "SOURCE" and (self.current_frame_index not in self.good_frame_indices) and self.show_mask_var.get() and detection_bbox is not None:
            # Prefer saved mask for current frame
            cursor_mask = None
            used_detection: Optional[DetectionResult] = None
            if self.use_saved_data_var.get():
                mask_load_start = time.time()
                cursor_mask = self._load_saved_mask_for_frame(self.current_frame_index)
                self.debug_log(f"[PREVIEW] load saved mask took {(time.time()-mask_load_start)*1000:.1f} ms")
            if cursor_mask is None:
                # Compute on the fly
                if self.use_saved_data_var.get() and (self.current_frame_index in self.frame_detections_cache):
                    try:
                        cached_bbox = tuple(self.frame_detections_cache[self.current_frame_index].get('bbox', [0,0,0,0]))  # type: ignore
                    except Exception:
                        cached_bbox = None
                    if cached_bbox is not None and not self._is_bad_candidate(self.current_frame_index, cached_bbox):
                        cursor_mask = self._build_mask_from_bbox(cached_bbox)
                if cursor_mask is None:
                    cached_live_detection = self._live_detection_cache.get(self.current_frame_index)
                    if cached_live_detection is not None and not self._is_bad_candidate(self.current_frame_index, cached_live_detection.bbox):
                        used_detection = cached_live_detection
                        cursor_mask = self._build_mask_from_bbox(cached_live_detection.bbox)
            # Overlay only
            if cursor_mask is not None:
                colored_overlay = display_frame.copy()
                colored_overlay[cursor_mask > 0] = (0, 0, 255)
                display_frame = cv2.addWeighted(display_frame, 0.7, colored_overlay, 0.3, 0)
                # Optional auto-save of preview outputs (not while a background task owns the cache files)
                if self.auto_save_preview_var.get() and self.active_task is None:
                    try:
                        self._ensure_output_dirs()
                        # Save detection record if missing and we have a live det
                        if detection_bbox is not None and used_detection is not None:
                            self._load_detections_cache()
                            if (self.current_frame_index not in self.frame_detections_cache):
                                self._append_detection_jsonl(used_detection, self.current_frame_index)
                                saved_preview_artifacts = True
                        # Save mask PNG if not exists
                        mask_png_path = self._mask_path_for_frame(self.current_frame_index)
                        if mask_png_path and not os.path.isfile(mask_png_path):
                            cv2.imwrite(mask_png_path, cursor_mask)
                            self.debug_log("[PREVIEW] autosave mask write")
                            saved_preview_artifacts = True
                    except Exception as save_error:
                        self.debug_log(f"[PREVIEW] autosave preview failed: {save_error}")

        # Optional overlay of a saved mask video for review
        if self.overlay_mask_enabled_var.get() and self.mask_overlay_video_reader is not None:
            if 0 <= self.current_frame_index < self.mask_overlay_video_reader.frame_count:
                overlay_mask_frame = self.mask_overlay_video_reader.read_frame(self.current_frame_index)
                if overlay_mask_frame is not None:
                    # Accept grayscale or BGR; derive mask
                    if len(overlay_mask_frame.shape) == 3:
                        overlay_gray = cv2.cvtColor(overlay_mask_frame, cv2.COLOR_BGR2GRAY)
                    else:
                        overlay_gray = overlay_mask_frame
                    overlay_mask = (overlay_gray > 0).astype(np.uint8)
                    colored_overlay = display_frame.copy()
                    colored_overlay[overlay_mask > 0] = (0, 0, 255)
                    display_frame = cv2.addWeighted(display_frame, 0.6, colored_overlay, 0.4, 0)

        # Update canvas (fit + centered, consistent click mapping)
        self._present(display_frame)

        if self.source_video_reader:
            # Keep frame entry synced (1-based)
            try:
                self.frame_entry_var.set(str(self.current_frame_index + 1))
            except Exception:
                pass
            # If anything was saved, refresh progress label
            if saved_preview_artifacts:
                try:
                    self._update_progress_labels()
                except Exception:
                    pass
        # Remember last preview bbox for interactions
        self.last_preview_bbox = detection_bbox
        self._update_playhead()
        self._update_time_display()
        self.debug_log(f"[PREVIEW] total took {(time.time()-render_start_time)*1000:.1f} ms")

    def set_preview_mode(self, mode_name: str):
        new_mode_name = (mode_name or "SOURCE").upper()
        if new_mode_name not in ("SOURCE", "DETECTION", "MASK", "INPAINT"):
            new_mode_name = "SOURCE"
        self.preview_mode_var.set(new_mode_name)
        # Keep legacy booleans in sync (so existing code paths work)
        if new_mode_name == "INPAINT":
            self.view_cached_inpaint_var.set(True)
            self.view_cached_mask_var.set(False)
        elif new_mode_name == "MASK":
            self.view_cached_inpaint_var.set(False)
            self.view_cached_mask_var.set(True)
        else:
            self.view_cached_inpaint_var.set(False)
            self.view_cached_mask_var.set(False)
        self._highlight_mode_button()
        # Redraw
        self._read_and_show()

    #endregion

    #region LIVEDET
    def _live_detection(self, frame_index: int, frame_bgr: np.ndarray) -> Optional[DetectionResult]:
        """Cached async detection for the preview; schedules one if missing and returns None meanwhile."""
        self._live_status_text = ""
        if not self.cursor_template_images:
            return None
        if frame_index in self._live_detection_cache:
            return self._live_detection_cache[frame_index]
        if self.active_task is not None:
            self._live_status_text = "live detection paused while a task runs"
            return None
        self._live_status_text = "detecting..."
        with self._live_lock:
            self._live_pending_request = (frame_index, frame_bgr.copy())
            if self._live_worker_busy:
                return None
            self._live_worker_busy = True
        threading.Thread(target=self._live_worker, daemon=True).start()
        return None

    def _live_worker(self):
        while True:
            with self._live_lock:
                pending_live_request, self._live_pending_request = self._live_pending_request, None
                if pending_live_request is None:
                    self._live_worker_busy = False
                    return
            frame_index, frame = pending_live_request
            try:
                live_detection_result = self._detect_bbox(frame, requested_frame_index=frame_index)
            except Exception as live_detection_error:
                print(f"[LIVE] detection failed at frame {frame_index}: {live_detection_error}")
                live_detection_result = None
            self._live_result_queue.put((frame_index, live_detection_result))

    def _invalidate_live_detections(self):
        self._live_detection_cache.clear()

    def _jump_to_frame_from_entry(self):
        if not self.source_video_reader:
            return
        frame_entry_text = self.frame_entry_var.get().strip()
        try:
            requested_frame_number = int(float(frame_entry_text))  # tolerate "10.0"
        except Exception:
            # reset to current
            self.frame_entry_var.set(str(self.current_frame_index + 1))
            return
        # Convert to 0-based index
        target_frame_index = max(1, requested_frame_number) - 1
        target_frame_index = min(target_frame_index, max(0, self.source_video_reader.frame_count - 1))
        if target_frame_index != self.current_frame_index:
            self.current_frame_index = target_frame_index
            self._read_and_show()

    def load_mask_overlay_video(self):
        mask_video_path = filedialog.askopenfilename(title="Select Mask Video", filetypes=[("Video", "*.mp4;*.avi;*.mkv;*.mov;*.webm"), ("All", "*.*")])
        if not mask_video_path:
            return
        try:
            self.mask_overlay_video_reader = VideoReader(mask_video_path)
            self.mask_overlay_path_var.set(mask_video_path)
            print(f"[OVERLAY] Loaded mask overlay video: {mask_video_path}")
        except Exception as overlay_load_error:
            self.mask_overlay_video_reader = None
            self.mask_overlay_path_var.set("")
            print(f"[OVERLAY] Failed to load overlay video: {overlay_load_error}")

    #endregion

    #region DETECT
    def _detect_bbox(self, frame_bgr: np.ndarray, requested_frame_index: Optional[int] = None,
                     prev_bbox: Optional[Tuple[int, int, int, int]] = None) -> Optional[DetectionResult]:
        """
        Detect the cursor in frame_bgr. requested_frame_index defaults to the UI frame; prev_bbox (e.g. the
        previous frame's detection in a batch pass) is searched first as a small ROI.
        """
        if not self.cursor_template_images:
            return None
        frame_index = self.current_frame_index if requested_frame_index is None else requested_frame_index
        # Convert to grayscale and optionally downscale for speed
        full_gray_frame = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        detect_scale_factor = max(0.1, float(self.detect_downscale_var.get()))
        if detect_scale_factor != 1.0:
            downscaled_size = (max(1, int(full_gray_frame.shape[1]*detect_scale_factor)), max(1, int(full_gray_frame.shape[0]*detect_scale_factor)))
            detect_gray_frame = cv2.resize(full_gray_frame, downscaled_size, interpolation=cv2.INTER_AREA)
        else:
            detect_gray_frame = full_gray_frame
        match_threshold = float(self.match_threshold_var.get())

        # Optional ROI search using cached detection for this frame or last live detection
        detection_result: Optional[DetectionResult] = None
        roi_search_image = detect_gray_frame
        roi_offset = (0, 0)
        use_roi_search = False
        # Try to use cached bbox for current frame
        self._load_detections_cache()
        cached_bbox = None
        if self.use_saved_data_var.get() and (frame_index in self.frame_detections_cache):
            try:
                cached_bbox_list = self.frame_detections_cache[frame_index].get('bbox', [0,0,0,0])
                cached_bbox = (int(cached_bbox_list[0]), int(cached_bbox_list[1]), int(cached_bbox_list[2]), int(cached_bbox_list[3]))
            except Exception:
                cached_bbox = None
        roi_source_bbox = cached_bbox if cached_bbox is not None else prev_bbox
        if roi_source_bbox is None and requested_frame_index is None and self.last_detection is not None:
            roi_source_bbox = self.last_detection.bbox
        if roi_source_bbox is not None:
            x, y, w, h = roi_source_bbox
            roi_scaled_x = int(x * detect_scale_factor); roi_scaled_y = int(y * detect_scale_factor); roi_scaled_width = int(max(8, w * detect_scale_factor)); roi_scaled_height = int(max(8, h * detect_scale_factor))
            roi_margin = int(0.75 * max(roi_scaled_width, roi_scaled_height))
            roi_x0 = max(0, roi_scaled_x - roi_margin)
            roi_y0 = max(0, roi_scaled_y - roi_margin)
            roi_x1 = min(detect_gray_frame.shape[1], roi_scaled_x + roi_scaled_width + roi_margin)
            roi_y1 = min(detect_gray_frame.shape[0], roi_scaled_y + roi_scaled_height + roi_margin)
            if roi_x1 - roi_x0 >= 8 and roi_y1 - roi_y0 >= 8:
                roi_search_image = detect_gray_frame[roi_y0:roi_y1, roi_x0:roi_x1]
                roi_offset = (roi_x0, roi_y0)
                use_roi_search = True

        def run_detect_local(search_image: np.ndarray) -> Optional[DetectionResult]:
            local_detection = None
            if self.use_gpu_var.get() and self.gpu_template_matcher is not None:
                local_detection = self.gpu_template_matcher.detect(search_image, threshold=match_threshold)
            if local_detection is None:
                local_detection = self.template_matcher.detect(
                    search_image,
                    threshold=match_threshold,
                    parallel=bool(self.use_parallel_var.get()),
                    workers=os.cpu_count() or 0,
                )
            return local_detection

        # Try ROI first
        if use_roi_search:
            detection_result = run_detect_local(roi_search_image)
            if detection_result is not None:
                roi_offset_x, roi_offset_y = roi_offset
                x, y, w, h = detection_result.bbox
                detection_result = DetectionResult(
                    frame_index=frame_index,
                    bbox=(x + roi_offset_x, y + roi_offset_y, w, h),
                    score=detection_result.score,
                    template_name=detection_result.template_name,
                )
        # Fallback to full frame
        if detection_result is None:
            detection_result = run_detect_local(detect_gray_frame)
            if detection_result is not None:
                detection_result.frame_index = frame_index
        if detection_result is None:
            return None
        # Rescale bbox to original image coordinates if downscaled
        if detect_scale_factor != 1.0:
            x, y, w, h = detection_result.bbox
            inverse_scale = 1.0 / detect_scale_factor
            detection_result = DetectionResult(
                frame_index=detection_result.frame_index,
                bbox=(int(x*inverse_scale), int(y*inverse_scale), int(w*inverse_scale), int(h*inverse_scale)),
                score=detection_result.score,
                template_name=detection_result.template_name,
            )
        return detection_result

    def detect_current_frame(self):
        if not self._ensure_full_frame():
            print("[WARN] Open a video and move to a frame.")
            return
        if not self.cursor_template_images:
            print("[WARN] No cursor samples yet: left-click the cursor in the video first.")
            return
        detection_result = self._detect_bbox(self.current_frame_bgr)
        if detection_result is None:
            print(f"[DETECT] No match at frame {self.current_frame_index}.")
            self.last_detection = None
        else:
            detection_result.frame_index = self.current_frame_index
            self.last_detection = detection_result
            print(f"[DETECT] Frame {self.current_frame_index}: bbox={detection_result.bbox} score={detection_result.score:.3f} tmpl={detection_result.template_name}")
        self._read_and_show()

    def start_tracking_from_here(self):
        if not self._ensure_full_frame():
            print("[WARN] Open a video and move to a frame.")
            return
        self._start_task("Tracking", self._run_tracking, self.current_frame_index, self.current_frame_bgr.copy())

    def _run_tracking(self, start_frame_index: int, start_frame: np.ndarray):
        # Determine initial bbox
        initial_bbox = None
        if start_frame_index in self.track_points:
            initial_bbox = self.track_points[start_frame_index].bbox
        elif self.last_detection and self.last_detection.frame_index == start_frame_index:
            initial_bbox = self.last_detection.bbox
        if initial_bbox is None:
            print("[TRACK] Need a detection at current frame first (or existing track). Run Detect.")
            return

        cursor_tracker = build_tracker()
        if cursor_tracker is None:
            return

        x, y, w, h = initial_bbox
        tracker_ok = cursor_tracker.init(start_frame, (x, y, w, h))
        if tracker_ok is False:
            print("[TRACK] Failed to initialize tracker.")
            return

        print(f"[TRACK] Tracking started at frame {start_frame_index} with bbox={initial_bbox}")

        # Track forward until the end
        video_reader = self._active_video_reader()
        total_frame_count = self.source_video_reader.frame_count
        for frame_index in range(start_frame_index, total_frame_count):
            if self._task_tick(frame_index - start_frame_index, total_frame_count - start_frame_index):
                break
            tracked_frame = video_reader.read_frame(frame_index)
            if tracked_frame is None:
                break
            tracker_ok, tracked_bbox = cursor_tracker.update(tracked_frame)
            if not tracker_ok:
                print(f"[TRACK] Lost at frame {frame_index}")
                break
            x, y, w, h = [int(bbox_component) for bbox_component in tracked_bbox]
            self.track_points[frame_index] = TrackPoint(frame_index=frame_index, bbox=(x, y, w, h), score=1.0)
            if frame_index % 50 == 0:
                print(f"[TRACK] ... at frame {frame_index}")

        print(f"[TRACK] Tracking done. Tracked {len(self.track_points)} frames.")

    def clear_tracks(self):
        self.track_points.clear()
        print("[TRACK] Cleared all tracks.")
        self._read_and_show()

    #endregion

    #region EXPORT
    def export_mask_video(self):
        if not self.source_video_reader:
            print("[WARN] Open a video first.")
            return
        output_video_path = filedialog.asksaveasfilename(defaultextension=".mp4", filetypes=[("MP4", "*.mp4"), ("AVI", "*.avi"), ("All", "*.*")], title="Save Mask Video")
        if not output_video_path:
            return
        self._start_task("Exporting mask video", self._run_export_mask, output_video_path)

    def _run_export_mask(self, output_video_path: str):
        video_fourcc = cv2.VideoWriter_fourcc(*('mp4v' if output_video_path.lower().endswith('.mp4') else 'XVID'))
        mask_video_writer = cv2.VideoWriter(output_video_path, video_fourcc, self.source_video_reader.frames_per_second, (self.source_video_reader.frame_width, self.source_video_reader.frame_height), isColor=False)
        if not mask_video_writer.isOpened():
            print(f"[ERROR] Failed to open writer: {output_video_path}")
            return

        print(f"[EXPORT] Writing mask video to {output_video_path}")
        export_chunk_size = 64
        total_frame_count = self.source_video_reader.frame_count
        video_reader = self._active_video_reader()
        for chunk_start in range(0, total_frame_count, export_chunk_size):
            if self._task_tick(chunk_start, total_frame_count):
                break
            chunk_end = min(total_frame_count, chunk_start + export_chunk_size)
            chunk_frames = [video_reader.read_frame(export_frame_index) for export_frame_index in range(chunk_start, chunk_end)]
            chunk_frame_indices = list(range(chunk_start, chunk_end))
            if self.use_parallel_var.get():
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=max(2, (os.cpu_count() or 4)//2)) as mask_executor:
                    computed_masks = list(mask_executor.map(self._make_mask_for_frame_or_saved, chunk_frame_indices, chunk_frames))
            else:
                computed_masks = [self._make_mask_for_frame_or_saved(export_frame_index, chunk_frame) for export_frame_index, chunk_frame in zip(chunk_frame_indices, chunk_frames)]
            for export_frame_index, computed_mask in zip(chunk_frame_indices, computed_masks):
                # Skip masks for good frames
                if export_frame_index in self.good_frame_indices:
                    output_mask_frame = np.zeros((self.source_video_reader.frame_height, self.source_video_reader.frame_width), dtype=np.uint8)
                else:
                    output_mask_frame = computed_mask if computed_mask is not None else np.zeros((self.source_video_reader.frame_height, self.source_video_reader.frame_width), dtype=np.uint8)
                mask_video_writer.write(output_mask_frame)
                if export_frame_index % 100 == 0:
                    print(f"[EXPORT] Mask frame {export_frame_index}/{total_frame_count}")
        mask_video_writer.release()
        print(f"[EXPORT] Mask video written: {output_video_path}")
        self._update_progress_labels()

    def export_inpaint_video(self):
        if not self.source_video_reader:
            print("[WARN] Open a video first.")
            return
        output_video_path = filedialog.asksaveasfilename(defaultextension=".mp4", filetypes=[("MP4", "*.mp4"), ("AVI", "*.avi"), ("All", "*.*")], title="Save Inpainted Video")
        if not output_video_path:
            return
        self._start_task("Exporting inpainted video", self._run_export_inpaint, output_video_path)

    def _run_export_inpaint(self, output_video_path: str):
        video_fourcc = cv2.VideoWriter_fourcc(*('mp4v' if output_video_path.lower().endswith('.mp4') else 'XVID'))
        inpaint_video_writer = cv2.VideoWriter(output_video_path, video_fourcc, self.source_video_reader.frames_per_second, (self.source_video_reader.frame_width, self.source_video_reader.frame_height), isColor=True)
        if not inpaint_video_writer.isOpened():
            print(f"[ERROR] Failed to open writer: {output_video_path}")
            return

        print(f"[EXPORT] Writing final inpainted video from cached frames to {output_video_path}")
        total_frame_count = int(self.source_video_reader.frame_count)
        video_reader = self._active_video_reader()
        for export_frame_index in range(total_frame_count):
            if self._task_tick(export_frame_index, total_frame_count):
                break
            # Use source for good frames
            if export_frame_index in self.good_frame_indices:
                source_frame = video_reader.read_frame(export_frame_index)
                if source_frame is not None:
                    inpaint_video_writer.write(source_frame)
                else:
                    # Write a black frame if read fails
                    inpaint_video_writer.write(np.zeros((self.source_video_reader.frame_height, self.source_video_reader.frame_width, 3), dtype=np.uint8))
                if export_frame_index % 100 == 0:
                    print(f"[EXPORT] Frame {export_frame_index}/{total_frame_count} (GOOD)")
                continue
            # Use cached inpainted frame
            inpainted_frame_path = self._inpainted_path_for_frame(export_frame_index)
            if inpainted_frame_path and os.path.isfile(inpainted_frame_path):
                inpainted_image = cv2.imread(inpainted_frame_path, cv2.IMREAD_COLOR)
                if inpainted_image is None or inpainted_image.shape[:2] != (self.source_video_reader.frame_height, self.source_video_reader.frame_width):
                    # Fallback to source dimensions
                    source_fallback_frame = video_reader.read_frame(export_frame_index)
                    if source_fallback_frame is None:
                        source_fallback_frame = np.zeros((self.source_video_reader.frame_height, self.source_video_reader.frame_width, 3), dtype=np.uint8)
                    if inpainted_image is not None and inpainted_image.shape[:2] != (self.source_video_reader.frame_height, self.source_video_reader.frame_width):
                        inpainted_image = cv2.resize(inpainted_image, (self.source_video_reader.frame_width, self.source_video_reader.frame_height), interpolation=cv2.INTER_AREA)
                    output_frame = inpainted_image if inpainted_image is not None else source_fallback_frame
                else:
                    output_frame = inpainted_image
                inpaint_video_writer.write(output_frame)
            else:
                # If missing, fallback to source frame
                source_frame = video_reader.read_frame(export_frame_index)
                if source_frame is None:
                    source_frame = np.zeros((self.source_video_reader.frame_height, self.source_video_reader.frame_width, 3), dtype=np.uint8)
                inpaint_video_writer.write(source_frame)
            if export_frame_index % 100 == 0:
                print(f"[EXPORT] Frame {export_frame_index}/{total_frame_count}")
        inpaint_video_writer.release()
        print("[EXPORT] Final inpainted video complete.")

    def next_missing_detection(self):
        """Jump to the next frame needing review: scanned with no cursor found (or, if none, unscanned)."""
        if not self.source_video_reader:
            print("[WARN] Open a video first.")
            return
        total_frame_count = int(self.source_video_reader.frame_count)
        detected_frame_set, _, _ = self._timeline_status_sets
        good_frame_set = self.good_frame_indices
        review_frame_set = self.no_detection_frame_indices - good_frame_set - detected_frame_set
        search_start_index = self.current_frame_index
        for frame_predicate, reason_label in ((lambda candidate_index: candidate_index in review_frame_set, "no cursor found"),
                              (lambda candidate_index: candidate_index not in detected_frame_set and candidate_index not in good_frame_set and candidate_index not in self.no_detection_frame_indices,
                               "not scanned yet")):
            for search_offset in range(1, total_frame_count + 1):
                frame_index = (search_start_index + search_offset) % total_frame_count
                if frame_predicate(frame_index):
                    self.seek(frame_index)
                    print(f"[NAV] Frame {frame_index + 1}: {reason_label}. Left-click the cursor if visible, or press G if there is none.")
                    return
        print("[NAV] Nothing left to review: every frame has a detection or is marked good.")

    def toggle_current_frame_good(self):
        """G: mark this frame as 'no cursor' (good), or unmark it if already good."""
        if not self.source_video_reader:
            return
        if self.current_frame_index in self.good_frame_indices:
            self.unmark_current_frame_good()
        else:
            self.mark_current_frame_good()
        self._request_render(full_quality_render=True)

    def mark_good_run(self):
        """Shift+G: mark this frame and the following run of scanned 'no cursor' frames as good."""
        if not self.source_video_reader:
            return
        detected_frame_set, _, _ = self._timeline_status_sets
        total_frame_count = int(self.source_video_reader.frame_count)
        frame_index = self.current_frame_index
        if frame_index in detected_frame_set:
            print("[GOOD] This frame has a detection; right-click the box first if it is wrong.")
            return
        added_frame_indices = []
        while frame_index < total_frame_count and frame_index not in detected_frame_set and (frame_index == self.current_frame_index or frame_index in self.no_detection_frame_indices or frame_index in self.good_frame_indices):
            if frame_index not in self.good_frame_indices:
                added_frame_indices.append(frame_index)
            frame_index += 1
        self.good_frame_indices.update(added_frame_indices)
        self._save_good_frames()
        print(f"[GOOD] Marked {len(added_frame_indices)} frame(s) good: {self.current_frame_index + 1}..{frame_index}"
              + ("" if frame_index >= total_frame_count or frame_index in detected_frame_set else f" (stopped at unscanned frame {frame_index + 1})"))
        self._update_progress_labels()
        self.seek(min(frame_index, total_frame_count - 1))

    def mark_all_review_good(self):
        """Accept every scanned frame where no cursor was found as good."""
        if not self.source_video_reader:
            return
        detected_frame_set, _, _ = self._timeline_status_sets
        review_frame_set = self.no_detection_frame_indices - self.good_frame_indices - detected_frame_set
        if not review_frame_set:
            print("[GOOD] Nothing to review.")
            return
        if not messagebox.askyesno("Mark frames good",
                                   f"Mark all {len(review_frame_set)} frame(s) where no cursor was found as GOOD (no cursor)?\n\n"
                                   "Frames with a missed cursor would then keep it. You can unmark single frames with G."):
            return
        self.good_frame_indices.update(review_frame_set)
        self._save_good_frames()
        print(f"[GOOD] Marked {len(review_frame_set)} unreviewed frame(s) good.")
        self._update_progress_labels()
        self._request_render(full_quality_render=True)

    def mark_current_detection_bad(self):
        """B: the box on this frame is wrong (same as right-clicking it)."""
        preview_bbox = self.last_preview_bbox
        if preview_bbox is None:
            print("[BAD] No detection box on this frame.")
            return
        display_scale = self.display_scale_factor or 1.0
        display_offset_x, display_offset_y = self.display_offset
        bbox_center_x, bbox_center_y = preview_bbox[0] + preview_bbox[2] / 2, preview_bbox[1] + preview_bbox[3] / 2
        self.on_right_click(type("E", (), {"x": int(display_offset_x + bbox_center_x * display_scale), "y": int(display_offset_y + bbox_center_y * display_scale)})())

    #endregion

    #region NODETECT
    def _no_detection_path(self) -> Optional[str]:
        root = self._output_root()
        return os.path.join(root, "detections", "no_detection_frames.json") if root else None

    def _load_no_detection_frames(self):
        self.no_detection_frame_indices = set()
        no_detection_json_path = self._no_detection_path()
        if no_detection_json_path and os.path.isfile(no_detection_json_path):
            try:
                with open(no_detection_json_path, 'r', encoding='utf-8') as json_file:
                    self.no_detection_frame_indices = set(int(saved_frame_number) for saved_frame_number in json.load(json_file))
            except Exception as load_error:
                print(f"[CACHE] Failed to load no-detection frames: {load_error}")

    def _save_no_detection_frames(self):
        no_detection_json_path = self._no_detection_path()
        if not no_detection_json_path:
            return
        try:
            os.makedirs(os.path.dirname(no_detection_json_path), exist_ok=True)
            with open(no_detection_json_path, 'w', encoding='utf-8') as json_file:
                json.dump(sorted(self.no_detection_frame_indices), json_file)
        except Exception as save_error:
            print(f"[CACHE] Failed to save no-detection frames: {save_error}")

    def compute_all_uncached_inpaint(self):
        if not self.source_video_reader:
            print("[WARN] Open a video first.")
            return
        self._start_task("Inpainting", self._run_inpaint_all)

    def _run_inpaint_all(self):
        inpaint_method = (self.inpaint_method_var.get() or 'telea').strip().lower()
        inpaint_radius = int(self.inpaint_radius_var.get())
        total_frame_count = int(self.source_video_reader.frame_count)
        video_reader = self._active_video_reader()
        print(f"[BATCH] Computing inpaint for uncached frames using method={inpaint_method}, radius={inpaint_radius}")
        for inpaint_frame_index in range(total_frame_count):
            if self._task_tick(inpaint_frame_index, total_frame_count):
                break
            # Skip frames marked good
            if inpaint_frame_index in self.good_frame_indices:
                continue
            output_png_path = self._inpainted_path_for_frame(inpaint_frame_index)
            if output_png_path and os.path.isfile(output_png_path):
                continue
            source_frame = video_reader.read_frame(inpaint_frame_index)
            if source_frame is None:
                continue
            cursor_mask = self._make_mask_for_frame_or_saved(inpaint_frame_index, source_frame)
            try:
                if cursor_mask is None or not np.any(cursor_mask > 0):
                    # Fallback: save original to avoid reprocessing repeatedly
                    if output_png_path:
                        cv2.imwrite(output_png_path, source_frame)
                else:
                    if inpaint_method == 'temporal':
                        inpainted_frame = self._compute_temporal_fill(
                            inpaint_frame_index,
                            source_frame,
                            cursor_mask,
                            max_search=int(self.temporal_max_search_var.get()),
                            scene_thresh=float(self.temporal_scene_threshold_var.get()),
                        )
                        if inpainted_frame is None:
                            inpainted_frame = inpaint_frame(source_frame, cursor_mask, inpaint_method='telea', inpaint_radius=inpaint_radius)
                    else:
                        inpainted_frame = inpaint_frame(source_frame, cursor_mask, inpaint_method=inpaint_method, inpaint_radius=inpaint_radius)
                    if output_png_path:
                        cv2.imwrite(output_png_path, inpainted_frame)
            except Exception as inpaint_error:
                print(f"[BATCH] Inpaint failed at frame {inpaint_frame_index}: {inpaint_error}")
            if inpaint_frame_index % 50 == 0:
                self._progress_labels_dirty = True
        print("[BATCH] Inpaint batch complete.")
        self._update_progress_labels()

    #endregion

    #region INPAINT
    def _inpainted_path_for_frame(self, frame_index: int) -> Optional[str]:
        root = self._output_root()
        if root is None:
            return None
        inpainted_dir_path = os.path.join(root, "inpainted")
        os.makedirs(inpainted_dir_path, exist_ok=True)
        return os.path.join(inpainted_dir_path, f"{frame_index:06d}.png")

    def inpaint_current_frame(self):
        if not self._ensure_full_frame():
            print("[INPAINT] Open a video and move to a frame.")
            return
        frame_index = self.current_frame_index
        output_png_path = self._inpainted_path_for_frame(frame_index)
        if output_png_path is None:
            print("[INPAINT] No output path available.")
            return
        source_frame = self.current_frame_bgr
        # If marked good, just store original frame
        if frame_index in self.good_frame_indices:
            try:
                cv2.imwrite(output_png_path, source_frame)
                print(f"[INPAINT] Saved original frame as inpainted (GOOD): {output_png_path}")
            except Exception as save_error:
                print(f"[INPAINT] Failed to save inpainted frame: {save_error}")
            self._update_progress_labels()
            if self.view_cached_inpaint_var.get():
                self._read_and_show()
            return
        # Build or load mask
        cursor_mask = self._load_saved_mask_for_frame(frame_index)
        if cursor_mask is None:
            # Compute on the fly
            live_detection = None
            if self.use_saved_data_var.get():
                self._load_detections_cache()
                if frame_index in self.frame_detections_cache:
                    try:
                        cached_bbox = tuple(self.frame_detections_cache[frame_index].get('bbox', [0,0,0,0]))  # type: ignore
                    except Exception:
                        cached_bbox = None
                    if cached_bbox is not None and not self._is_bad_candidate(frame_index, cached_bbox):
                        cursor_mask = self._build_mask_from_bbox(cached_bbox)
            if cursor_mask is None:
                live_detection = self._detect_bbox(source_frame)
                if live_detection is not None and not self._is_bad_candidate(frame_index, live_detection.bbox):
                    cursor_mask = self._build_mask_from_bbox(live_detection.bbox)
        if cursor_mask is None:
            print("[INPAINT] No mask available; saving original frame.")
            try:
                cv2.imwrite(output_png_path, source_frame)
            except Exception as save_error:
                print(f"[INPAINT] Failed to save frame: {save_error}")
            self._update_progress_labels()
            if self.view_cached_inpaint_var.get():
                self._read_and_show()
            return
        # Inpaint and save
        inpaint_method = self.inpaint_method_var.get().strip().lower()
        inpaint_radius = int(self.inpaint_radius_var.get())
        try:
            if inpaint_method == 'temporal':
                temporal_fill_start = time.time()
                inpainted_frame = self._compute_temporal_fill(
                    frame_index,
                    source_frame,
                    cursor_mask,
                    max_search=int(self.temporal_max_search_var.get()),
                    scene_thresh=float(self.temporal_scene_threshold_var.get()),
                )
                self.debug_log(f"[INPAINT] temporal fill took {(time.time()-temporal_fill_start)*1000:.1f} ms")
                # Fallback if temporal didn't fill everything
                if inpainted_frame is None:
                    inpainted_frame = inpaint_frame(source_frame, cursor_mask, inpaint_method='telea', inpaint_radius=inpaint_radius)
            else:
                inpainted_frame = inpaint_frame(source_frame, cursor_mask, inpaint_method=inpaint_method, inpaint_radius=inpaint_radius)
            cv2.imwrite(output_png_path, inpainted_frame)
            print(f"[INPAINT] Saved inpainted frame: {output_png_path}")
        except Exception as save_error:
            print(f"[INPAINT] Inpaint failed: {save_error}")
        self._update_progress_labels()
        if self.view_cached_inpaint_var.get():
            self._read_and_show()

    def inpaint_current_frame_temporal(self):
        """Convenience trigger: set method to 'temporal' and inpaint this frame."""
        try:
            self.inpaint_method_var.set('temporal')
        except Exception:
            pass
        self.inpaint_current_frame()

    def _compute_temporal_fill(self, frame_index: int, frame_bgr: np.ndarray, cursor_mask: np.ndarray, max_search: int = 120, scene_thresh: float = 0.90) -> Optional[np.ndarray]:
        """
        Composite the masked region from neighboring frames that belong to the same scene.
        Strategy:
          1) Search backward up to max_search frames, picking frames with high scene similarity.
          2) Copy pixels only from regions that are not masked in the candidate frame.
          3) If region not fully filled, search forward similarly.
          4) Return frame with filled pixels; if nothing filled, return None.
        """
        frame_pixel_height, frame_pixel_width = frame_bgr.shape[:2]
        composite_frame = frame_bgr.copy()
        pixels_to_fill = (cursor_mask > 0)
        if not np.any(pixels_to_fill):
            return composite_frame
        # Precompute reference descriptor for scene matching
        reference_descriptor = self._frame_descriptor(frame_bgr)
        # Backward search
        any_pixels_filled = False
        video_reader = self._active_video_reader()
        def try_composite_from(candidate_frame_index: int) -> bool:
            nonlocal composite_frame, pixels_to_fill
            candidate_frame = video_reader.read_frame(candidate_frame_index)
            if candidate_frame is None:
                return False
            # Scene check
            scene_similarity_score = self._scene_similarity(reference_descriptor, self._frame_descriptor(candidate_frame))
            if scene_similarity_score < scene_thresh:
                return False
            # Respect candidate's saved mask (avoid copying its corrupted pixels)
            candidate_mask = self._load_saved_mask_for_frame(candidate_frame_index)
            valid_pixels = np.ones((frame_pixel_height, frame_pixel_width), dtype=bool) if candidate_mask is None else (candidate_mask == 0)
            # Copy only where we still need fill and candidate is valid
            fill_selection = pixels_to_fill & valid_pixels
            if not np.any(fill_selection):
                return False
            composite_frame[fill_selection] = candidate_frame[fill_selection]
            pixels_to_fill[fill_selection] = False
            return True
        # Backward
        for search_step in range(1, max_search+1):
            candidate_index = frame_index - search_step
            if candidate_index < 0:
                break
            if try_composite_from(candidate_index):
                any_pixels_filled = True
            if not np.any(pixels_to_fill):
                break
        # Forward if needed
        if np.any(pixels_to_fill):
            for search_step in range(1, max_search+1):
                candidate_index = frame_index + search_step
                if self.source_video_reader and candidate_index >= self.source_video_reader.frame_count:
                    break
                if try_composite_from(candidate_index):
                    any_pixels_filled = True
                if not np.any(pixels_to_fill):
                    break
        if any_pixels_filled:
            # For any remaining holes, do a small Telea pass on the result
            remaining_hole_mask = (pixels_to_fill.astype(np.uint8) * 255)
            try:
                telea_result = inpaint_frame(composite_frame, remaining_hole_mask, inpaint_method='telea', inpaint_radius=2)
            except Exception:
                telea_result = composite_frame
            return telea_result
        return None

    def _frame_descriptor(self, img_bgr: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Return downscaled grayscale and color histogram as a scene descriptor."""
        try:
            downscaled_frame = cv2.resize(img_bgr, (128, 72), interpolation=cv2.INTER_AREA)
        except Exception:
            orig_height, orig_width = img_bgr.shape[:2]
            downscaled_frame = cv2.resize(img_bgr, (max(16, orig_width//10), max(16, orig_height//10)), interpolation=cv2.INTER_AREA)
        gray_descriptor = cv2.cvtColor(downscaled_frame, cv2.COLOR_BGR2GRAY)
        gray_descriptor = cv2.GaussianBlur(gray_descriptor, (5,5), 0)
        # Color histogram in HSV for robustness
        hsv_descriptor = cv2.cvtColor(downscaled_frame, cv2.COLOR_BGR2HSV)
        color_histogram = cv2.calcHist([hsv_descriptor], [0,1], None, [16,16], [0,180, 0,256])
        cv2.normalize(color_histogram, color_histogram, alpha=0, beta=1, norm_type=cv2.NORM_MINMAX)
        return gray_descriptor, color_histogram

    def _scene_similarity(self, ref_desc: Tuple[np.ndarray, np.ndarray], cand_desc: Tuple[np.ndarray, np.ndarray]) -> float:
        """Combine grayscale MSE-based score and HSV histogram correlation to estimate scene similarity (0..1)."""
        try:
            reference_gray, reference_histogram = ref_desc
            candidate_gray, candidate_histogram = cand_desc
            # Histogram correlation in [0..1]
            histogram_correlation = float(cv2.compareHist(reference_histogram, candidate_histogram, cv2.HISTCMP_CORREL))
            histogram_correlation = max(0.0, min(1.0, histogram_correlation))
            # Grayscale similarity via normalized MSE -> convert to score in [0..1]
            gray_difference = cv2.absdiff(reference_gray, candidate_gray)
            mean_squared_error = float(np.mean(gray_difference.astype(np.float32)**2))
            # Normalize roughly by 255^2
            normalized_mse = mean_squared_error / (255.0*255.0)
            grayscale_similarity = max(0.0, 1.0 - normalized_mse*10.0)  # tolerate some noise
            # Combine (weighted)
            combined_similarity = 0.6*histogram_correlation + 0.4*grayscale_similarity
            return max(0.0, min(1.0, combined_similarity))
        except Exception:
            return 0.0

    #endregion

    #region STEPS
    def compute_and_save_detections(self, retry_none: bool = False):
        """
        Scan frames for the cursor in the background. Default: frames never scanned.
        retry_none=True re-scans frames where no cursor was found (e.g. after adding samples).
        """
        if not self.source_video_reader:
            print("[STEP] Open a video first.")
            return
        if not self.cursor_template_images:
            print("[STEP] No cursor samples yet. Left-click the cursor in the video first (step 1).")
            messagebox.showinfo("No cursor samples",
                                "The detector needs examples first.\n\nFind a frame where the cursor is visible and "
                                "left-click on it. Add a few samples from different frames, then run detection.")
            return
        self._load_detections_cache()
        detected_frame_indices = set(self.frame_detections_cache)
        total_frame_count = int(self.source_video_reader.frame_count)
        if retry_none:
            frames_to_scan = sorted(self.no_detection_frame_indices - self.good_frame_indices - detected_frame_indices)
        else:
            frames_to_scan = [frame_index for frame_index in range(total_frame_count)
                      if frame_index not in self.good_frame_indices and frame_index not in detected_frame_indices and frame_index not in self.no_detection_frame_indices]
        if not frames_to_scan:
            print("[STEP] Nothing to scan." + ("" if retry_none else " Use 'Retry no cursor frames' to re-scan misses."))
            return
        self._start_task("Detecting cursor", self._run_detections, frames_to_scan)

    def _run_detections(self, frames_to_scan: List[int]):
        detections_dir, _ = self._ensure_output_dirs()
        print(f"[STEP] Scanning {len(frames_to_scan)} frame(s) for the cursor -> {detections_dir}")
        video_reader = self._active_video_reader()
        found_count = 0
        previous_frame_index, previous_bbox = -2, None
        for scan_counter, frame_index in enumerate(frames_to_scan):
            if self._task_tick(scan_counter, len(frames_to_scan), f"found the cursor in {found_count} frame(s)"):
                break
            source_frame = video_reader.read_frame(frame_index)
            if source_frame is None:
                continue
            # Search around the previous frame's detection first (cursor rarely jumps)
            prior_bbox = previous_bbox if previous_frame_index == frame_index - 1 else None
            if prior_bbox is None and (frame_index - 1) in self.frame_detections_cache:
                try:
                    prior_bbox = tuple(int(bbox_component) for bbox_component in self.frame_detections_cache[frame_index - 1].get('bbox', [0, 0, 0, 0]))  # type: ignore[assignment]
                except Exception:
                    prior_bbox = None
            detection_result = self._detect_bbox(source_frame, requested_frame_index=frame_index, prev_bbox=prior_bbox)
            if detection_result is not None:
                # Skip detections that overlap any known bad bbox for this frame
                if self._is_bad_candidate(frame_index, detection_result.bbox):
                    detection_result = None
            if detection_result is not None:
                self._append_detection_jsonl(detection_result, frame_index)
                self.frame_detections_cache[frame_index] = {'frame': frame_index, 'bbox': list(detection_result.bbox), 'score': detection_result.score}
                self.no_detection_frame_indices.discard(frame_index)
                found_count += 1
            else:
                self.no_detection_frame_indices.add(frame_index)
            previous_frame_index, previous_bbox = frame_index, (detection_result.bbox if detection_result is not None else None)
            if scan_counter % 100 == 0:
                self._save_no_detection_frames()
                self._progress_labels_dirty = True
        self._save_no_detection_frames()
        print(f"[STEP] Detection pass done: cursor found in {found_count} of {len(frames_to_scan)} scanned frame(s).")
        self._update_progress_labels()

    def compute_and_save_masks_from_detections(self):
        if not self.source_video_reader:
            print("[STEP] Open a video first.")
            return
        self._start_task("Building masks", self._run_masks)

    def _run_masks(self):
        detections_dir, masks_dir = self._ensure_output_dirs()
        # Load detections
        self.frame_detections_cache.clear()
        self._load_detections_cache()
        print(f"[STEP] Computing masks to {masks_dir}...")
        total_frame_count = self.source_video_reader.frame_count
        video_reader = self._active_video_reader()
        built_count = 0
        for frame_index in range(total_frame_count):
            if self._task_tick(frame_index, total_frame_count, f"{built_count} mask(s) built"):
                break
            if frame_index in self.good_frame_indices or frame_index in self.no_detection_frame_indices:
                continue
            mask_png_path = self._mask_path_for_frame(frame_index)
            if mask_png_path and os.path.isfile(mask_png_path):
                continue  # skip existing
            source_frame = video_reader.read_frame(frame_index)
            if source_frame is None:
                continue
            detected_bbox = None
            if frame_index in self.frame_detections_cache:
                cached_detection = self.frame_detections_cache[frame_index]
                try:
                    detected_bbox = tuple(cached_detection.get('bbox', [0,0,0,0]))  # type: ignore
                except Exception:
                    detected_bbox = None
                # Skip if bbox matches a known bad detection
                if detected_bbox is not None and self._is_bad_candidate(frame_index, detected_bbox):
                    detected_bbox = None
            else:
                detection_result = self._detect_bbox(source_frame, requested_frame_index=frame_index)
                detected_bbox = detection_result.bbox if detection_result is not None else None
                if detected_bbox is not None and self._is_bad_candidate(frame_index, detected_bbox):
                    detected_bbox = None
            if detected_bbox is None:
                continue
            cursor_mask = self._build_mask_from_bbox(detected_bbox, source_frame)
            built_count += 1
            # Save mask
            if mask_png_path:
                try:
                    cv2.imwrite(mask_png_path, cursor_mask)
                except Exception as save_error:
                    print(f"[STEP] Failed to save mask for frame {frame_index}: {save_error}")
            if frame_index % 100 == 0:
                self._progress_labels_dirty = True
        print(f"[STEP] Masks saved ({built_count} new).")
        self._update_progress_labels()

    #endregion

    #region PERSIST
    def _output_root(self) -> Optional[str]:
        if not self.source_video_path:
            return None
        video_base_name = os.path.splitext(os.path.basename(self.source_video_path))[0]
        cache_root_path = os.path.join(os.path.dirname(self.source_video_path), "cursor_cache", video_base_name)
        return cache_root_path

    def _ensure_output_dirs(self) -> Tuple[str, str]:
        cache_root_path = self._output_root()
        if cache_root_path is None:
            raise RuntimeError("No video loaded")
        detections_dir = os.path.join(cache_root_path, "detections")
        masks_dir = os.path.join(cache_root_path, "masks")
        os.makedirs(detections_dir, exist_ok=True)
        os.makedirs(masks_dir, exist_ok=True)
        return detections_dir, masks_dir

    def _detections_jsonl_path(self) -> Optional[str]:
        cache_root_path = self._output_root()
        return os.path.join(cache_root_path, "detections", "detections.jsonl") if cache_root_path else None

    def _mask_path_for_frame(self, frame_index: int) -> Optional[str]:
        cache_root_path = self._output_root()
        if cache_root_path is None:
            return None
        return os.path.join(cache_root_path, "masks", f"{frame_index:06d}.png")

    def _load_detections_cache(self):
        # Load JSONL detections into in-memory dict once per session
        if self.frame_detections_cache:
            return
        detections_jsonl_path = self._detections_jsonl_path()
        if detections_jsonl_path and os.path.isfile(detections_jsonl_path):
            try:
                with open(detections_jsonl_path, 'r', encoding='utf-8') as jsonl_file:
                    for jsonl_line in jsonl_file:
                        try:
                            detection_record = json.loads(jsonl_line)
                            frame_index = int(detection_record.get('frame', -1))
                            if frame_index >= 0:
                                self.frame_detections_cache[frame_index] = detection_record
                        except Exception:
                            continue
                print(f"[CACHE] Loaded {len(self.frame_detections_cache)} detections from {detections_jsonl_path}")
            except Exception as load_error:
                print(f"[CACHE] Failed to load detections: {load_error}")

    def _append_detection_jsonl(self, detection_result: DetectionResult, frame_index: int):
        return self._append_detection_jsonl_ex(detection_result, frame_index, source="auto")

    def _append_detection_jsonl_ex(self, detection_result: DetectionResult, frame_index: int, source: str = "auto"):
        detections_jsonl_path = self._detections_jsonl_path()
        if not detections_jsonl_path:
            return
        detection_record = {
            'frame': int(frame_index),
            'bbox': [int(detection_result.bbox[0]), int(detection_result.bbox[1]), int(detection_result.bbox[2]), int(detection_result.bbox[3])],
            'score': float(detection_result.score),
            'template': getattr(detection_result, 'template_name', detection_result.template_name if hasattr(detection_result, 'template_name') else ""),
            'source': source
        }
        try:
            os.makedirs(os.path.dirname(detections_jsonl_path), exist_ok=True)
            with self._jsonl_lock, open(detections_jsonl_path, 'a', encoding='utf-8') as jsonl_file:
                jsonl_file.write(json.dumps(detection_record) + "\n")
        except Exception as append_error:
            print(f"[CACHE] Failed to append detection: {append_error}")

    def _bad_detections_jsonl_path(self) -> Optional[str]:
        cache_root_path = self._output_root()
        return os.path.join(cache_root_path, "detections", "bad_detections.jsonl") if cache_root_path else None

    def _append_bad_detection(self, frame_index: int, bbox: Tuple[int,int,int,int], score: Optional[float]=None, template: str="", source: str="bad_click"):
        bad_detections_jsonl_path = self._bad_detections_jsonl_path()
        if not bad_detections_jsonl_path:
            return
        bad_detection_record = {
            'frame': int(frame_index),
            'bbox': [int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3])],
            'score': float(score) if score is not None else None,
            'template': template,
            'source': source
        }
        try:
            os.makedirs(os.path.dirname(bad_detections_jsonl_path), exist_ok=True)
            with self._jsonl_lock, open(bad_detections_jsonl_path, 'a', encoding='utf-8') as jsonl_file:
                jsonl_file.write(json.dumps(bad_detection_record) + "\n")
        except Exception as append_error:
            print(f"[BAD] Failed to append bad detection: {append_error}")

    def _load_bad_detections_cache(self):
        self.bad_detection_records.clear()
        bad_detections_jsonl_path = self._bad_detections_jsonl_path()
        if bad_detections_jsonl_path and os.path.isfile(bad_detections_jsonl_path):
            try:
                with open(bad_detections_jsonl_path, 'r', encoding='utf-8') as jsonl_file:
                    for jsonl_line in jsonl_file:
                        try:
                            bad_record = json.loads(jsonl_line)
                            frame_index = int(bad_record.get('frame', -1))
                            if frame_index >= 0:
                                self.bad_detection_records.setdefault(frame_index, []).append(bad_record)
                        except Exception:
                            continue
                print(f"[BAD] Loaded bad detections for {len(self.bad_detection_records)} frames")
            except Exception as load_error:
                print(f"[BAD] Failed to load bad detections: {load_error}")

    def _iou(self, bbox_a: Tuple[int,int,int,int], bbox_b: Tuple[int,int,int,int]) -> float:
        a_x, a_y, a_width, a_height = bbox_a
        b_x, b_y, b_width, b_height = bbox_b
        a_right, a_bottom = a_x+a_width, a_y+a_height
        b_right, b_bottom = b_x+b_width, b_y+b_height
        intersection_width = max(0, min(a_right, b_right) - max(a_x, b_x))
        intersection_height = max(0, min(a_bottom, b_bottom) - max(a_y, b_y))
        intersection_area = intersection_width * intersection_height
        union_area = a_width*a_height + b_width*b_height - intersection_area
        return float(intersection_area) / float(union_area) if union_area > 0 else 0.0

    def _is_bad_candidate(self, frame_index: int, candidate_bbox: Tuple[int,int,int,int]) -> bool:
        bad_records = self.bad_detection_records.get(frame_index, [])
        for bad_record in bad_records:
            bad_bbox_list = bad_record.get('bbox', [0,0,0,0])
            try:
                bad_bbox = (int(bad_bbox_list[0]), int(bad_bbox_list[1]), int(bad_bbox_list[2]), int(bad_bbox_list[3]))
            except Exception:
                continue
            if self._iou(candidate_bbox, bad_bbox) > 0.3:
                return True
        return False

    def _load_saved_mask_for_frame(self, frame_index: int) -> Optional[np.ndarray]:
        mask_png_path = self._mask_path_for_frame(frame_index)
        if mask_png_path and os.path.isfile(mask_png_path):
            saved_mask_image = cv2.imread(mask_png_path, cv2.IMREAD_GRAYSCALE)
            if saved_mask_image is not None and self.source_video_reader and saved_mask_image.shape[:2] == (self.source_video_reader.frame_height, self.source_video_reader.frame_width):
                return (saved_mask_image > 0).astype(np.uint8) * 255
        return None

    #endregion

    #region PROGRESS
    def _update_progress_labels(self):
        # Widgets are main-thread only: workers just flag a refresh for the UI pump
        if threading.current_thread() is not threading.main_thread():
            self._progress_labels_dirty = True
            return
        self._progress_labels_dirty = False
        self._last_progress_refresh = time.perf_counter()
        if not getattr(self, 'progress_summary_label', None) or not self.source_video_reader:
            self._refresh_workflow()
            return
        total_frame_count = int(self.source_video_reader.frame_count)
        # Detections count (unique frames in JSONL)
        detection_count = 0
        detected_frame_set = set()
        detections_jsonl_path = self._detections_jsonl_path()
        if detections_jsonl_path and os.path.isfile(detections_jsonl_path):
            try:
                seen_frame_indices = set()
                with open(detections_jsonl_path, 'r', encoding='utf-8') as jsonl_file:
                    for jsonl_line in jsonl_file:
                        try:
                            detection_record = json.loads(jsonl_line)
                            frame_index = int(detection_record.get('frame', -1))
                            if 0 <= frame_index < total_frame_count:
                                seen_frame_indices.add(frame_index)
                        except Exception:
                            continue
                detection_count = len(seen_frame_indices)
                detected_frame_set = seen_frame_indices
            except Exception:
                detection_count = 0
        # Masks count
        mask_count = 0
        mask_frame_set = set()
        cache_root_path = self._output_root()
        if cache_root_path:
            masks_dir = os.path.join(cache_root_path, "masks")
            if os.path.isdir(masks_dir):
                mask_png_files = glob.glob(os.path.join(masks_dir, "*.png"))
                mask_count = len(mask_png_files)
                try:
                    mask_frame_set = set(int(os.path.splitext(os.path.basename(mask_png_file))[0]) for mask_png_file in mask_png_files)
                except Exception:
                    mask_frame_set = set()
        # Inpainted count (optional future)
        inpainted_count = 0
        inpainted_frame_set = set()
        if cache_root_path:
            inpainted_dir = os.path.join(cache_root_path, "inpainted")
            if os.path.isdir(inpainted_dir):
                inpainted_png_files = glob.glob(os.path.join(inpainted_dir, "*.png"))
                inpainted_count = len(inpainted_png_files)
                try:
                    inpainted_frame_set = set(int(os.path.splitext(os.path.basename(inpainted_png_file))[0]) for inpainted_png_file in inpainted_png_files)
                except Exception:
                    inpainted_frame_set = set()
        percent_of_total = lambda count_value: int(round((count_value / total_frame_count) * 100)) if total_frame_count > 0 else 0
        combined_frame_set = set(self.good_frame_indices) | detected_frame_set | mask_frame_set
        combined_count = len(combined_frame_set)
        summary_text = (
            f"Combined+Good: {combined_count}/{total_frame_count} ({percent_of_total(combined_count)}%)   "
            f"Detections: {detection_count}/{total_frame_count} ({percent_of_total(detection_count)}%)\nMasks: {mask_count}/{total_frame_count} ({percent_of_total(mask_count)}%)   Inpainted: {inpainted_count}/{total_frame_count} ({percent_of_total(inpainted_count)}%)"
        )
        try:
            self.progress_summary_label.configure(text=summary_text)
        except Exception:
            pass
        # Update timeline visualization
        try:
            self._update_timeline(detected_frame_set, mask_frame_set, inpainted_frame_set)
        except Exception as timeline_update_error:
            self.debug_log(f"[UI] Timeline update skipped: {timeline_update_error}")

    def _update_timeline(self, detected_frame_set: set, mask_frame_set: set, inpainted_frame_set: set):
        self._timeline_status_sets = (detected_frame_set, mask_frame_set, inpainted_frame_set)
        self._draw_timeline()
        self._update_time_display()
        self._refresh_workflow()

    #endregion

    #region TIMELINE
    def _timeline_usable_width(self, width: int) -> int:
        return max(1, width - TIMELINE_LEFT_GUTTER - TIMELINE_RIGHT_GUTTER)

    def _timeline_frame_to_x(self, frame_position: float, width: int) -> float:
        """Left edge of a frame's slot; lanes give each frame an equal-width slot."""
        total_frame_count = max(1, self.source_video_reader.frame_count if self.source_video_reader else 1)
        return TIMELINE_LEFT_GUTTER + frame_position * self._timeline_usable_width(width) / total_frame_count

    def _timeline_x_to_frame(self, x: float, width: int) -> int:
        total_frame_count = max(1, self.source_video_reader.frame_count if self.source_video_reader else 1)
        computed_frame_index = int((x - TIMELINE_LEFT_GUTTER) * total_frame_count / self._timeline_usable_width(width))
        return max(0, min(computed_frame_index, total_frame_count - 1))

    def _draw_timeline(self):
        ruler_canvas = self.timeline_ruler_canvas
        ruler_canvas.delete("all")
        if not self.source_video_reader or self.source_video_reader.frame_count <= 0:
            return
        canvas_width = ruler_canvas.winfo_width()
        if canvas_width <= TIMELINE_LEFT_GUTTER + TIMELINE_RIGHT_GUTTER:
            return
        total_frame_count = int(self.source_video_reader.frame_count)
        video_fps = self.source_video_reader.frames_per_second if self.source_video_reader.frames_per_second > 0 else 30.0
        usable_width_px = self._timeline_usable_width(canvas_width)

        # Time ruler
        video_duration_seconds = total_frame_count / video_fps
        tick_interval = choose_tick_interval(video_duration_seconds, usable_width_px)
        if tick_interval:
            minor_tick_seconds = tick_interval / 5
            if minor_tick_seconds * usable_width_px / video_duration_seconds >= 6:
                tick_index = 0
                while tick_index * minor_tick_seconds < video_duration_seconds:
                    if tick_index % 5:
                        x = self._timeline_frame_to_x(tick_index * minor_tick_seconds * video_fps, canvas_width)
                        ruler_canvas.create_line(x, TIMELINE_RULER_HEIGHT - 4, x, TIMELINE_RULER_HEIGHT, fill="#444444")
                    tick_index += 1
            tick_index = 0
            while tick_index * tick_interval < video_duration_seconds:
                x = self._timeline_frame_to_x(tick_index * tick_interval * video_fps, canvas_width)
                ruler_canvas.create_line(x, TIMELINE_RULER_HEIGHT - 9, x, TIMELINE_RULER_HEIGHT, fill="#777777")
                if x + 40 < canvas_width:
                    ruler_canvas.create_text(x + 3, 0, anchor="nw", text=format_ruler_label(tick_index * tick_interval, tick_interval),
                                  fill="#999999", font=("Consolas", 8))
                tick_index += 1

        # Status lanes, drawn as merged pixel runs (a few items instead of one per frame)
        detected_frame_set, mask_frame_set, inpainted_frame_set = self._timeline_status_sets
        good_frame_set = set(self.good_frame_indices)
        lane_frame_sets = {
            "good": good_frame_set,
            "det": detected_frame_set,
            "mask": mask_frame_set,
            "ip": inpainted_frame_set,
            "total": good_frame_set | (detected_frame_set & mask_frame_set & inpainted_frame_set),
        }
        for lane_row, (lane_key, lane_label, lane_color) in enumerate(TIMELINE_LANES):
            y0 = TIMELINE_RULER_HEIGHT + 2 + lane_row * (TIMELINE_LANE_HEIGHT + TIMELINE_LANE_GAP)
            ruler_canvas.create_text(4, y0 + TIMELINE_LANE_HEIGHT / 2, anchor="w", text=lane_label, fill=lane_color, font=("Consolas", 7, "bold"))
            ruler_canvas.create_rectangle(TIMELINE_LEFT_GUTTER, y0, TIMELINE_LEFT_GUTTER + usable_width_px, y0 + TIMELINE_LANE_HEIGHT, fill="#141414", outline="")
            if lane_key == "det":
                # Scanned but no cursor found (and not confirmed good): needs review
                for run_start_px, run_end_px in frames_to_pixel_runs(self.no_detection_frame_indices - good_frame_set - detected_frame_set, total_frame_count, usable_width_px):
                    ruler_canvas.create_rectangle(TIMELINE_LEFT_GUTTER + run_start_px, y0, TIMELINE_LEFT_GUTTER + run_end_px, y0 + TIMELINE_LANE_HEIGHT, fill=REVIEW_FRAME_COLOR, outline="")
            for run_start_px, run_end_px in frames_to_pixel_runs(lane_frame_sets[lane_key], total_frame_count, usable_width_px):
                ruler_canvas.create_rectangle(TIMELINE_LEFT_GUTTER + run_start_px, y0, TIMELINE_LEFT_GUTTER + run_end_px, y0 + TIMELINE_LANE_HEIGHT, fill=lane_color, outline="")
        self._update_playhead()

    def _update_playhead(self):
        ruler_canvas = self.timeline_ruler_canvas
        ruler_canvas.delete("playhead")
        if not self.source_video_reader or self.source_video_reader.frame_count <= 0:
            return
        canvas_width, canvas_height = ruler_canvas.winfo_width(), ruler_canvas.winfo_height()
        frame_slot_width = self._timeline_usable_width(canvas_width) / max(1, self.source_video_reader.frame_count)
        x = self._timeline_frame_to_x(self.current_frame_index, canvas_width) + frame_slot_width / 2
        ruler_canvas.create_line(x, TIMELINE_RULER_HEIGHT - 4, x, canvas_height, fill=PLAYHEAD_COLOR, width=2, tags="playhead")
        ruler_canvas.create_polygon(x - 6, TIMELINE_RULER_HEIGHT - 10, x + 6, TIMELINE_RULER_HEIGHT - 10, x, TIMELINE_RULER_HEIGHT - 2,
                         fill=PLAYHEAD_COLOR, outline="", tags="playhead")

    def _update_time_display(self):
        if not self.source_video_reader:
            return
        video_fps = self.source_video_reader.frames_per_second if self.source_video_reader.frames_per_second > 0 else 30.0
        total_frame_count = int(self.source_video_reader.frame_count)
        frame_index = self.current_frame_index
        self.timecode_label.configure(text=f"{format_timecode(frame_index / video_fps)} / {format_timecode(total_frame_count / video_fps)}")
        detected_frame_set, mask_frame_set, inpainted_frame_set = self._timeline_status_sets
        status_flags = [flag_name for flag_name, flag_set in (("GOOD", self.good_frame_indices), ("DET", detected_frame_set), ("MASK", mask_frame_set), ("INP", inpainted_frame_set))
                 if frame_index in flag_set]
        if frame_index in self.no_detection_frame_indices and frame_index not in self.good_frame_indices and frame_index not in detected_frame_set:
            status_flags.append("NO CURSOR FOUND - review")
        live_status_suffix = f"   {self._live_status_text}" if self._live_status_text else ""
        self.frame_position_label.configure(
            text=f"Frame {frame_index + 1} / {total_frame_count}   {video_fps:.3f} fps   [{' '.join(status_flags) if status_flags else 'not scanned'}]{live_status_suffix}")

    def _on_timeline_press(self, event):
        if not self.source_video_reader:
            return
        self.root.focus_set()
        self._was_playing_before_scrub = self.is_playing
        self.is_playing = False
        self._is_scrubbing = True
        self._on_timeline_drag(event)

    def _on_timeline_drag(self, event):
        if not self.source_video_reader or not self._is_scrubbing:
            return
        self.seek(self._timeline_x_to_frame(event.x, self.timeline_ruler_canvas.winfo_width()), full_quality_render=False)
        self._on_timeline_hover(event)

    def _on_timeline_release(self, event):
        if not self._is_scrubbing:
            return
        self._is_scrubbing = False
        if self._was_playing_before_scrub:
            self.play()
        else:
            self.play_pause_button.configure(text="Play")
            self._request_render(full_quality_render=True)

    def _on_timeline_hover(self, event):
        ruler_canvas = self.timeline_ruler_canvas
        ruler_canvas.delete("hover")
        if not self.source_video_reader or self.source_video_reader.frame_count <= 0 or event.x < TIMELINE_LEFT_GUTTER:
            return
        canvas_width, canvas_height = ruler_canvas.winfo_width(), ruler_canvas.winfo_height()
        hover_frame_index = self._timeline_x_to_frame(event.x, canvas_width)
        frame_slot_width = self._timeline_usable_width(canvas_width) / max(1, self.source_video_reader.frame_count)
        x = self._timeline_frame_to_x(hover_frame_index, canvas_width) + frame_slot_width / 2
        ruler_canvas.create_line(x, TIMELINE_RULER_HEIGHT, x, canvas_height, fill="#aaaaaa", dash=(2, 2), tags="hover")
        tooltip_on_right = x > canvas_width / 2
        video_fps = self.source_video_reader.frames_per_second if self.source_video_reader.frames_per_second > 0 else 30.0
        tooltip_text_id = ruler_canvas.create_text(x - 6 if tooltip_on_right else x + 6, 1, anchor="ne" if tooltip_on_right else "nw",
                            text=f"{format_timecode(hover_frame_index / video_fps)}  #{hover_frame_index + 1}",
                            fill="#ffffff", font=("Consolas", 8), tags="hover")
        tooltip_x0, tooltip_y0, tooltip_x1, tooltip_y1 = ruler_canvas.bbox(tooltip_text_id)
        ruler_canvas.tag_lower(ruler_canvas.create_rectangle(tooltip_x0 - 2, tooltip_y0, tooltip_x1 + 2, tooltip_y1, fill="#333333", outline="", tags="hover"), tooltip_text_id)
        ruler_canvas.tag_raise("playhead")

    def _make_mask_for_frame_or_saved(self, frame_index: int, frame_bgr: Optional[np.ndarray]) -> Optional[np.ndarray]:
        # Prefer saved mask
        if self.use_saved_data_var.get():
            saved_mask = self._load_saved_mask_for_frame(frame_index)
            if saved_mask is not None:
                return saved_mask
        # Skip computation for good frames
        if frame_index in self.good_frame_indices:
            return np.zeros((self.source_video_reader.frame_height, self.source_video_reader.frame_width), dtype=np.uint8)
        return self._make_mask_for_frame(frame_bgr, frame_index)

    def _make_mask_for_frame(self, frame_bgr: Optional[np.ndarray], frame_index: Optional[int] = None) -> Optional[np.ndarray]:
        """Detect cursor in frame and build a mask from the detection bbox."""
        if frame_bgr is None or not self.source_video_reader:
            return None
        if frame_index is not None and frame_index in self.no_detection_frame_indices:
            return None  # already scanned: no cursor
        detection_result = self._detect_bbox(frame_bgr, requested_frame_index=frame_index)
        if detection_result is None:
            return None
        return self._build_mask_from_bbox(detection_result.bbox, frame_bgr)

    #endregion

    #region GOODMARK
    def _good_frames_path(self) -> Optional[str]:
        root = self._output_root()
        if not root:
            return None
        return os.path.join(root, "good_frames.json")

    def _load_good_frames(self):
        self.good_frame_indices.clear()
        good_frames_json_path = self._good_frames_path()
        if good_frames_json_path and os.path.isfile(good_frames_json_path):
            try:
                with open(good_frames_json_path, 'r', encoding='utf-8') as json_file:
                    saved_frame_list = json.load(json_file)
                    if isinstance(saved_frame_list, list):
                        self.good_frame_indices = set(int(saved_frame_number) for saved_frame_number in saved_frame_list)
                print(f"[GOOD] Loaded {len(self.good_frame_indices)} good frames")
            except Exception as load_error:
                print(f"[GOOD] Failed to load good frames: {load_error}")

    def _save_good_frames(self):
        good_frames_json_path = self._good_frames_path()
        if not good_frames_json_path:
            return
        try:
            os.makedirs(os.path.dirname(good_frames_json_path), exist_ok=True)
            with open(good_frames_json_path, 'w', encoding='utf-8') as json_file:
                json.dump(sorted(list(self.good_frame_indices)), json_file)
        except Exception as save_error:
            print(f"[GOOD] Failed to save good frames: {save_error}")

    def on_right_click(self, event):
        # Map click to frame coords
        if not self.source_video_reader:
            return
        handler_start_time = time.time()
        canvas_point = self._canvas_to_frame(event.x, event.y)
        if canvas_point is None:
            return
        x_frame, y_frame = canvas_point
        preview_bbox = self.last_preview_bbox
        if preview_bbox is None:
            print("[BAD] Right-click a detection box (yellow) to mark it as wrong.")
        if preview_bbox is not None:
            x, y, w, h = preview_bbox
            if not (x <= x_frame < x + w and y <= y_frame < y + h):
                print("[BAD] Right-click inside the yellow box to mark it as wrong.")
            if x <= x_frame < x + w and y <= y_frame < y + h:
                # Remove matching detection(s) from detections.jsonl by overlap and append to bad_detections.jsonl
                detections_jsonl_path = self._detections_jsonl_path()
                self._live_detection_cache.pop(self.current_frame_index, None)
                if detections_jsonl_path and os.path.isfile(detections_jsonl_path):
                    try:
                        io_start_time = time.time()
                        self._jsonl_lock.acquire()
                        with open(detections_jsonl_path, 'r', encoding='utf-8') as jsonl_file:
                            jsonl_lines = jsonl_file.readlines()
                        self.debug_log(f"[BAD] read detections.jsonl took {(time.time()-io_start_time)*1000:.1f} ms")
                        kept_lines = []
                        removed_any_detection = False
                        for jsonl_line in jsonl_lines:
                            try:
                                detection_record = json.loads(jsonl_line)
                                if int(detection_record.get('frame', -1)) == self.current_frame_index:
                                    recorded_bbox = detection_record.get('bbox', [0,0,0,0])
                                    recorded_bbox_tuple = (int(recorded_bbox[0]), int(recorded_bbox[1]), int(recorded_bbox[2]), int(recorded_bbox[3]))
                                    if self._iou(recorded_bbox_tuple, preview_bbox) > 0.3:
                                        # Move to bad file
                                        self._append_bad_detection(self.current_frame_index, recorded_bbox_tuple, detection_record.get('score', None), detection_record.get('template', ''), source="bad_click")
                                        removed_any_detection = True
                                        continue
                                kept_lines.append(jsonl_line)
                            except Exception:
                                kept_lines.append(jsonl_line)
                        if removed_any_detection:
                            io_start_time = time.time()
                            with open(detections_jsonl_path, 'w', encoding='utf-8') as jsonl_file:
                                jsonl_file.writelines(kept_lines)
                            self.debug_log(f"[BAD] rewrite detections.jsonl took {(time.time()-io_start_time)*1000:.1f} ms")
                            # Clear caches and reload
                            self.frame_detections_cache.clear()
                            self._load_bad_detections_cache()
                            # Remove any saved mask for this frame so it won't be used
                            mask_png_path = self._mask_path_for_frame(self.current_frame_index)
                            if mask_png_path and os.path.isfile(mask_png_path):
                                try:
                                    io_start_time = time.time()
                                    os.remove(mask_png_path)
                                    self.debug_log(f"[BAD] remove mask took {(time.time()-io_start_time)*1000:.1f} ms")
                                    print(f"[BAD] Deleted saved mask for frame {self.current_frame_index}")
                                except Exception as bad_mark_error:
                                    print(f"[BAD] Failed to delete mask: {bad_mark_error}")
                            print(f"[BAD] Removed detection(s) at frame {self.current_frame_index} and recorded as bad.")
                            try:
                                self._update_progress_labels()
                            except Exception:
                                pass
                        else:
                            # If no record existed yet (live-only), still record as bad with the clicked bbox
                            self._append_bad_detection(self.current_frame_index, preview_bbox, None, "", source="bad_click")
                            print(f"[BAD] Marked live detection at frame {self.current_frame_index} as bad.")
                    except Exception as bad_mark_error:
                        print(f"[BAD] Failed to update bad detections: {bad_mark_error}")
                    finally:
                        self._jsonl_lock.release()
                else:
                    # No detections file yet; just record bad
                    self._append_bad_detection(self.current_frame_index, preview_bbox, None, "", source="bad_click")
                    print(f"[BAD] Marked live detection at frame {self.current_frame_index} as bad.")
                self._load_bad_detections_cache()
                # The frame now has no valid cursor: queue it for review (click the real cursor, or G)
                self.no_detection_frame_indices.add(self.current_frame_index)
                self._save_no_detection_frames()
                try:
                    self._update_progress_labels()
                except Exception:
                    pass
                self._read_and_show()
        self.debug_log(f"[BAD] right-click handler total took {(time.time()-handler_start_time)*1000:.1f} ms")

    #endregion

    #region DEBUG
    def debug_log(self, log_message: str):
        if self.debug_logging_var.get():
            try:
                print(log_message)
            except Exception:
                pass

    def mark_current_frame_good(self):
        if not self.source_video_reader:
            print("[GOOD] Open a video first.")
            return
        frame_index = self.current_frame_index
        self.good_frame_indices.add(frame_index)
        self._save_good_frames()
        # Remove any detections for this frame and mark them bad
        detections_jsonl_path = self._detections_jsonl_path()
        if detections_jsonl_path and os.path.isfile(detections_jsonl_path):
            try:
                self._jsonl_lock.acquire()
                with open(detections_jsonl_path, 'r', encoding='utf-8') as jsonl_file:
                    jsonl_lines = jsonl_file.readlines()
                kept_lines = []
                removed_count = 0
                for jsonl_line in jsonl_lines:
                    try:
                        detection_record = json.loads(jsonl_line)
                        if int(detection_record.get('frame', -1)) == frame_index:
                            recorded_bbox = detection_record.get('bbox', [0,0,0,0])
                            try:
                                recorded_bbox_tuple = (int(recorded_bbox[0]), int(recorded_bbox[1]), int(recorded_bbox[2]), int(recorded_bbox[3]))
                            except Exception:
                                recorded_bbox_tuple = (0,0,0,0)
                            self._append_bad_detection(frame_index, recorded_bbox_tuple, detection_record.get('score', None), detection_record.get('template', ''), source="auto_good")
                            removed_count += 1
                            continue
                    except Exception:
                        pass
                    kept_lines.append(jsonl_line)
                with open(detections_jsonl_path, 'w', encoding='utf-8') as jsonl_file:
                    jsonl_file.writelines(kept_lines)
                if removed_count:
                    print(f"[GOOD] Removed {removed_count} detection(s) at frame {frame_index} and recorded as bad.")
                # Invalidate cached detections memory
                try:
                    if frame_index in self.frame_detections_cache:
                        del self.frame_detections_cache[frame_index]
                except Exception:
                    self.frame_detections_cache = {}
            except Exception as cache_update_error:
                print(f"[GOOD] Failed to update detections: {cache_update_error}")
            finally:
                self._jsonl_lock.release()
        # Remove mask cache for this frame
        mask_png_path = self._mask_path_for_frame(frame_index)
        if mask_png_path and os.path.isfile(mask_png_path):
            try:
                os.remove(mask_png_path)
                print(f"[GOOD] Removed mask cache for frame {frame_index}.")
            except Exception as cache_update_error:
                print(f"[GOOD] Failed to remove mask cache: {cache_update_error}")
        print(f"[GOOD] Marked frame {frame_index} as good (skipped).")
        # Update progress and refresh preview quickly
        try:
            self._update_progress_labels()
        except Exception:
            pass

    def unmark_current_frame_good(self):
        if not self.source_video_reader:
            print("[GOOD] Open a video first.")
            return
        if self.current_frame_index in self.good_frame_indices:
            self.good_frame_indices.remove(self.current_frame_index)
            self._save_good_frames()
            print(f"[GOOD] Unmarked frame {self.current_frame_index}.")
        else:
            print(f"[GOOD] Frame {self.current_frame_index} was not marked.")
        # Avoid immediate preview refresh
        try:
            self._update_progress_labels()
        except Exception:
            pass

    #endregion

    #region DATASET
    def set_dataset_folder(self):
        dataset_folder_path = filedialog.askdirectory(title="Select Dataset Folder")
        if not dataset_folder_path:
            return
        self.dataset_folder = dataset_folder_path
        self.dataset_path_var.set(dataset_folder_path)
        self._load_dataset_to_templates(dataset_folder_path)
        print(f"[GUIDE] Dataset folder set to: {dataset_folder_path}")

    def reload_dataset_from_path(self):
        dataset_folder_path = self.dataset_path_var.get().strip()
        if not dataset_folder_path:
            print("[DATASET] Enter a dataset path.")
            return
        self.dataset_folder = dataset_folder_path
        self._load_dataset_to_templates(dataset_folder_path)

    def on_canvas_click(self, event):
        """Left-click on the video = 'the cursor is here': saves a sample and marks this frame."""
        self.root.focus_set()
        if not self.source_video_reader:
            print("[GUIDE] Open a video first.")
            return
        # Ignore clicks outside the image area
        canvas_point = self._canvas_to_frame(event.x, event.y)
        if canvas_point is None:
            return
        if not self._ensure_full_frame():
            return
        self._apply_guidance(*canvas_point)

    def _apply_guidance(self, x: int, y: int):
        frame_pixel_height, frame_pixel_width = (self.source_video_reader.frame_height, self.source_video_reader.frame_width) if self.source_video_reader else (0, 0)
        crop_width_px = max(8, int(self.crop_width_var.get()))
        crop_height_px = max(8, int(self.crop_height_var.get()))
        crop_x0 = int(x - crop_width_px // 2)
        crop_y0 = int(y - crop_height_px // 2)
        # Clamp bbox within frame
        crop_x0 = max(0, min(crop_x0, frame_pixel_width - crop_width_px))
        crop_y0 = max(0, min(crop_y0, frame_pixel_height - crop_height_px))
        guided_bbox = (crop_x0, crop_y0, crop_width_px, crop_height_px)

        # Set detection for current frame
        guided_detection = DetectionResult(frame_index=self.current_frame_index, bbox=guided_bbox, score=1.0, template_name="guided")
        self.last_detection = guided_detection
        # Also seed track at this frame
        self.track_points[self.current_frame_index] = TrackPoint(frame_index=self.current_frame_index, bbox=guided_bbox, score=1.0)
        print(f"[GUIDE] Guided bbox at frame {self.current_frame_index}: {guided_bbox}")

        # Store last guided bbox for explicit actions
        self.last_guided_bbox = guided_bbox

        # Save the crop once as a sample and add it to the in-memory templates
        cursor_crop = self.current_frame_bgr[crop_y0:crop_y0+crop_height_px, crop_x0:crop_x0+crop_width_px]
        if self.add_to_templates_var.get():
            self._add_crop_to_templates(cursor_crop)
        elif self.dataset_folder:
            self._save_crop_to_dataset(cursor_crop)

        # The user says the cursor is here: no longer 'good' / 'no cursor found'
        frame_index = self.current_frame_index
        if frame_index in self.good_frame_indices:
            self.good_frame_indices.discard(frame_index)
            self._save_good_frames()
        if frame_index in self.no_detection_frame_indices:
            self.no_detection_frame_indices.discard(frame_index)
            self._save_no_detection_frames()

        # Persist guided detection and mask immediately
        try:
            self._ensure_output_dirs()
            self._append_detection_jsonl_ex(guided_detection, frame_index, source="guided")
            # Build a mask for the guided bbox (trueform preferred)
            guided_mask = self._build_mask_from_bbox(guided_bbox)
            mask_png_path = self._mask_path_for_frame(frame_index)
            if mask_png_path:
                cv2.imwrite(mask_png_path, guided_mask)
            # Invalidate cached detections memory so preview can pick up
            self.frame_detections_cache.clear()
            self._update_progress_labels()
            print(f"[GUIDE] Frame {frame_index + 1}: cursor marked at {guided_bbox} ({len(self.cursor_template_images)} sample(s)).")
        except Exception as persist_error:
            print(f"[GUIDE] Failed to persist guided detection/mask: {persist_error}")

        self._read_and_show()

    def _save_crop_to_dataset(self, crop_image: np.ndarray) -> Optional[str]:
        if self.dataset_folder is None:
            print("[GUIDE] Dataset folder not set.")
            return None
        timestamp_ms = int(time.time()*1000)
        crop_base_name = f"cursor_f{self.current_frame_index:06d}_w{crop_image.shape[1]}_h{crop_image.shape[0]}_{timestamp_ms}"
        crop_png_path = os.path.join(self.dataset_folder, crop_base_name + ".png")
        try:
            os.makedirs(self.dataset_folder, exist_ok=True)
        except OSError as folder_create_error:
            print(f"[GUIDE] Cannot create dataset folder {self.dataset_folder}: {folder_create_error}")
            return None
        save_succeeded = cv2.imwrite(crop_png_path, crop_image)
        if save_succeeded:
            print(f"[GUIDE] Saved crop: {crop_png_path}")
            return crop_png_path
        else:
            print(f"[GUIDE] Failed to save crop: {crop_png_path}")
            return None

    def _add_crop_to_templates(self, crop_image: np.ndarray) -> Optional[str]:
        # Keep templates and dataset unified: write to dataset, then add in memory (no full reload)
        saved_crop_path = self._save_crop_to_dataset(crop_image)
        if saved_crop_path:
            crop_file_name = os.path.basename(saved_crop_path)
            self.cursor_template_images[crop_file_name] = cv2.cvtColor(crop_image, cv2.COLOR_BGR2GRAY)
            self._templates_changed()
            return crop_file_name
        return None

    def _templates_changed(self, reload_matchers: bool = True):
        """Templates were added/removed: refresh matchers, drop stale live detections, update the sidebar."""
        if reload_matchers:
            try:
                self.template_matcher.refresh_templates(self.cursor_template_images)
            except Exception:
                pass
            if self.use_gpu_var.get() and self.gpu_template_matcher is not None:
                self.gpu_template_matcher.refresh_templates(self.cursor_template_images)
        self._invalidate_live_detections()
        self._refresh_workflow()

    #endregion

    #region TRUEFORM
    def _ensure_preset(self, preset_name: str):
        if preset_name not in self.template_presets:
            self.template_presets[preset_name] = []

    def add_guided_crop_to_preset(self):
        preset_name = self.active_preset_var.get().strip()
        if not preset_name:
            print("[PRESET] Enter a preset name first.")
            return
        if not hasattr(self, 'last_guided_bbox') or self.current_frame_bgr is None:
            print("[PRESET] No guided bbox yet. Use Guide Cursor and click on the video.")
            return
        x0, y0, w, h = self.last_guided_bbox
        guided_crop = self.current_frame_bgr[y0:y0+h, x0:x0+w].copy()
        self._ensure_preset(preset_name)
        self.template_presets[preset_name].append(guided_crop)
        print(f"[PRESET] Added crop to preset '{preset_name}'. Total: {len(self.template_presets[preset_name])}")

    def build_trueform_for_active(self):
        preset_name = self.active_preset_var.get().strip()
        if not preset_name:
            print("[PRESET] Enter a preset name first.")
            return
        if not self.dataset_folder:
            print("[PRESET] Set Dataset Folder first. Trueform builds from all images in that folder.")
            return
        dataset_crops = self._load_crops_from_dataset()
        if len(dataset_crops) < 2:
            print(f"[PRESET] Need at least 2 images in dataset folder to build trueform. Found {len(dataset_crops)}")
            return
        # Cluster by orientation bins to separate shape variants (e.g., right/up/down)
        orientation_bins: Dict[str, List[np.ndarray]] = { 'right': [], 'down': [], 'left': [], 'up': [] }
        for crop_image in dataset_crops:
            orientation_bin_name = self._compute_orientation_bin(crop_image)
            orientation_bins[orientation_bin_name].append(crop_image)
        built_any_trueform = False
        for orientation_bin_name, bin_crop_images in orientation_bins.items():
            if len(bin_crop_images) < 2:
                continue
            print(f"[PRESET] Building trueform for bin '{orientation_bin_name}' with {len(bin_crop_images)} images...")
            median_trueform_image, trueform_mask = self._compute_trueform_enhanced(bin_crop_images)
            # Refine mask with GrabCut using median as image prior
            trueform_mask = self._refine_mask_grabcut(median_trueform_image, trueform_mask)
            # Crop to mask bounding box for a tight trueform
            mask_ys, mask_xs = np.where(trueform_mask > 0)
            if len(mask_xs) > 0 and len(mask_ys) > 0:
                crop_x0, crop_x1 = mask_xs.min(), mask_xs.max()+1
                crop_y0, crop_y1 = mask_ys.min(), mask_ys.max()+1
                median_trueform_image = median_trueform_image[crop_y0:crop_y1, crop_x0:crop_x1]
                trueform_mask = trueform_mask[crop_y0:crop_y1, crop_x0:crop_x1]
            template_key = f"{preset_name}_{orientation_bin_name}"
            self.trueform_templates[template_key] = { 'median': median_trueform_image, 'mask': trueform_mask }
            trueform_png_path = self._save_trueform_rgba(template_key, median_trueform_image, trueform_mask)
            if trueform_png_path:
                print(f"[PRESET] Saved trueform: {trueform_png_path}")
                built_any_trueform = True
        if not built_any_trueform:
            print("[PRESET] Not enough images per orientation bin to build any trueforms. Collect more varied samples.")

    def _compute_trueform_enhanced(self, crop_images: List[np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
        # Determine reference size (median) and align all crops to first reference using ECC
        crop_heights = [crop_image.shape[0] for crop_image in crop_images]
        crop_widths = [crop_image.shape[1] for crop_image in crop_images]
        reference_height = int(np.median(crop_heights))
        reference_width = int(np.median(crop_widths))
        reference_image = cv2.resize(crop_images[0], (reference_width, reference_height), interpolation=cv2.INTER_AREA)
        aligned_crops = [self._align_to_reference(reference_image, cv2.resize(crop_image, (reference_width, reference_height), interpolation=cv2.INTER_AREA)) for crop_image in crop_images]
        aligned_stack = np.stack(aligned_crops, axis=0).astype(np.float32)  # N,H,W,3
        # Median image
        median_image = np.median(aligned_stack, axis=0).astype(np.uint8)
        # Robust variation (MAD) per pixel
        per_pixel_median = np.median(aligned_stack, axis=0)
        per_pixel_mad = np.median(np.abs(aligned_stack - per_pixel_median), axis=0)
        mad_grayscale = np.mean(per_pixel_mad, axis=2)
        # Edge consensus
        edge_maps = []
        for aligned_image in aligned_crops:
            edge_gray = cv2.cvtColor(aligned_image.astype(np.uint8), cv2.COLOR_BGR2GRAY)
            edge_map = cv2.Canny(edge_gray, 50, 150)
            edge_maps.append((edge_map > 0).astype(np.float32))
        edge_sum_map = np.sum(np.stack(edge_maps, axis=0), axis=0)  # H,W
        edge_consensus = edge_sum_map / max(1, len(edge_maps))
        # Normalize MAD via robust scaling
        mad_q1, mad_q3 = np.percentile(mad_grayscale, [25, 75])
        mad_iqr = max(1e-6, mad_q3 - mad_q1)
        mad_normalized = np.clip((mad_grayscale - mad_q1) / mad_iqr, 0, 3.0) / 3.0  # 0..1
        # Combine: prefer low MAD (stable across samples) and high edge consensus (consistent edges)
        foreground_probability = (1.0 - mad_normalized) * (edge_consensus ** 0.7)
        # Threshold adaptively
        probability_threshold = max(0.2, np.percentile(foreground_probability, 70) * 0.7)
        trueform_mask = (foreground_probability > probability_threshold).astype(np.uint8) * 255
        # Cleanup
        trueform_mask = cv2.medianBlur(trueform_mask, 3)
        morph_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3,3))
        trueform_mask = cv2.morphologyEx(trueform_mask, cv2.MORPH_OPEN, morph_kernel, iterations=1)
        trueform_mask = cv2.morphologyEx(trueform_mask, cv2.MORPH_CLOSE, morph_kernel, iterations=1)
        return median_image, trueform_mask

    def _build_mask_from_bbox(self, bbox: Tuple[int,int,int,int], source_frame: Optional[np.ndarray] = None) -> np.ndarray:
        """Build a full-frame mask from a bbox, using trueform mask if available, else dilated bbox.
        source_frame: the frame the bbox belongs to (defaults to the UI's current frame)."""
        trueform_mask = self._get_trueform_mask_for_bbox(bbox, source_frame)
        if trueform_mask is None:
            return create_mask_from_bbox((self.source_video_reader.frame_height, self.source_video_reader.frame_width), bbox, self.mask_dilation_var.get())
        output_mask = np.zeros((self.source_video_reader.frame_height, self.source_video_reader.frame_width), dtype=np.uint8)
        x, y, w, h = bbox
        resized_trueform_mask = cv2.resize(trueform_mask, (w, h), interpolation=cv2.INTER_NEAREST)
        output_mask[y:y+h, x:x+w] = (resized_trueform_mask > 0).astype(np.uint8) * 255
        return output_mask

    def _get_trueform_mask_for_bbox(self, bbox: Tuple[int,int,int,int], frame_bgr: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
        if not self.use_trueform_mask_var.get():
            return None
        preset_name = self.active_preset_var.get().strip()
        if not preset_name:
            return None
        # Try exact preset match first
        if preset_name in self.trueform_templates:
            return self.trueform_templates[preset_name]['mask']
        # Otherwise select the variant that best matches current frame crop via template matching
        return self._select_best_trueform_by_match(preset_name, bbox, frame_bgr)

    def _compute_orientation_bin(self, crop_image: np.ndarray) -> str:
        # Use edge orientation via PCA to determine primary direction, map to bins
        edge_gray = cv2.cvtColor(crop_image, cv2.COLOR_BGR2GRAY)
        edge_map = cv2.Canny(edge_gray, 50, 150)
        edge_ys, edge_xs = np.where(edge_map > 0)
        if len(edge_xs) < 50:
            return 'right'  # default
        edge_points = np.column_stack((edge_xs, edge_ys)).astype(np.float32)
        edge_points -= edge_points.mean(axis=0)
        edge_covariance = np.cov(edge_points, rowvar=False)
        eigenvalues, eigenvectors = np.linalg.eig(edge_covariance)
        principal_vector = eigenvectors[:, np.argmax(eigenvalues)]
        orientation_angle = np.degrees(np.arctan2(principal_vector[1], principal_vector[0])) % 180.0
        # Map angle to bins (range is [0, 180))
        if orientation_angle < 22.5 or orientation_angle >= 157.5:
            return 'right'
        elif 22.5 <= orientation_angle < 67.5:
            return 'down'
        elif 67.5 <= orientation_angle < 112.5:
            return 'left'
        else:
            return 'up'

    def _align_to_reference(self, reference_image: np.ndarray, input_image: np.ndarray) -> np.ndarray:
        # Robust ECC alignment with fallbacks and normalization to avoid NaNs.
        reference_gray = cv2.cvtColor(reference_image, cv2.COLOR_BGR2GRAY)
        input_gray = cv2.cvtColor(input_image, cv2.COLOR_BGR2GRAY)
        # Normalize to [0,1] float32 and blur slightly to reduce noise
        reference_float = cv2.GaussianBlur(reference_gray, (3,3), 0).astype(np.float32) / 255.0
        input_float = cv2.GaussianBlur(input_gray, (3,3), 0).astype(np.float32) / 255.0
        # Replace any NaNs/Infs just in case
        reference_float = np.nan_to_num(reference_float, nan=0.0, posinf=1.0, neginf=0.0)
        input_float = np.nan_to_num(input_float, nan=0.0, posinf=1.0, neginf=0.0)
        # Try Euclidean first, then translation
        for warp_mode in (cv2.MOTION_EUCLIDEAN, cv2.MOTION_TRANSLATION):
            warp_matrix = np.eye(2, 3, dtype=np.float32)
            try:
                criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 150, 1e-6)
                _, warp_matrix = cv2.findTransformECC(reference_float, input_float, warp_matrix, warp_mode, criteria)
                if not np.isfinite(warp_matrix).all():
                    raise ValueError("warp_matrix not finite")
                aligned_image = cv2.warpAffine(input_image, warp_matrix, (reference_image.shape[1], reference_image.shape[0]), flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REFLECT)
                return aligned_image
            except Exception as ecc_error:
                print(f"[PRESET] ECC alignment failed ({'EUCLIDEAN' if warp_mode==cv2.MOTION_EUCLIDEAN else 'TRANSLATION'}): {ecc_error}")
                continue
        # Fallback: return original resized image if alignment fails
        return input_image

    def harvest_samples_from_video(self):
        if not self.source_video_reader:
            print("[HARVEST] Open a video and move to a frame to start harvesting.")
            return
        if not self.dataset_folder:
            print("[HARVEST] Set Dataset Folder first.")
            return
        if not self.cursor_template_images:
            print("[HARVEST] Add cursor samples first (left-click the cursor) to enable detection-based harvesting.")
            return
        self._start_task("Harvesting samples", self._run_harvest)

    def _run_harvest(self):
        max_samples_per_run = 200
        frame_step = 3  # sample every N frames for speed
        saved_count = 0
        video_reader = self._active_video_reader()
        total_frame_count = self.source_video_reader.frame_count
        print(f"[HARVEST] Scanning frames every {frame_step} frames for detections (threshold={float(self.match_threshold_var.get()):.2f})...")
        for frame_index in range(0, total_frame_count, frame_step):
            if self._task_tick(frame_index, total_frame_count, f"{saved_count} sample(s) saved"):
                break
            source_frame = video_reader.read_frame(frame_index)
            if source_frame is None:
                continue
            gray_frame = cv2.cvtColor(source_frame, cv2.COLOR_BGR2GRAY)
            detection_result = self.template_matcher.detect(gray_frame, threshold=float(self.match_threshold_var.get()))
            if detection_result is None:
                continue
            x, y, w, h = detection_result.bbox
            # Pad slightly
            crop_padding = int(0.1 * max(w, h))
            crop_x0 = max(0, x - crop_padding)
            crop_y0 = max(0, y - crop_padding)
            crop_x1 = min(self.source_video_reader.frame_width, x + w + crop_padding)
            crop_y1 = min(self.source_video_reader.frame_height, y + h + crop_padding)
            cursor_crop = source_frame[crop_y0:crop_y1, crop_x0:crop_x1]
            if cursor_crop.size == 0:
                continue
            self._save_crop_to_dataset(cursor_crop)
            saved_count += 1
            if saved_count % 25 == 0:
                print(f"[HARVEST] Saved {saved_count} crops so far...")
            if saved_count >= max_samples_per_run:
                break
        print(f"[HARVEST] Done. Saved {saved_count} crops to dataset: {self.dataset_folder} (use Reload Dataset to use them)")

    def _refine_mask_grabcut(self, image_bgr: np.ndarray, init_mask: np.ndarray) -> np.ndarray:
        # Prepare GrabCut mask
        mask_height, mask_width = init_mask.shape[:2]
        grabcut_mask = np.full((mask_height, mask_width), cv2.GC_PR_BGD, dtype=np.uint8)
        grabcut_mask[init_mask > 0] = cv2.GC_PR_FGD
        # Seed a confident fg core by eroding
        morph_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3,3))
        foreground_core = cv2.erode((init_mask > 0).astype(np.uint8), morph_kernel, iterations=1)
        grabcut_mask[foreground_core > 0] = cv2.GC_FGD
        background_model = np.zeros((1, 65), np.float64)
        foreground_model = np.zeros((1, 65), np.float64)
        try:
            cv2.grabCut(image_bgr, grabcut_mask, None, background_model, foreground_model, 3, cv2.GC_INIT_WITH_MASK)
            refined_mask = np.where((grabcut_mask == cv2.GC_FGD) | (grabcut_mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
            refined_mask = cv2.morphologyEx(refined_mask, cv2.MORPH_OPEN, morph_kernel, iterations=1)
            refined_mask = cv2.morphologyEx(refined_mask, cv2.MORPH_CLOSE, morph_kernel, iterations=1)
            return refined_mask
        except Exception as grabcut_error:
            print(f"[PRESET] GrabCut refinement failed: {grabcut_error}")
            return init_mask

    def _select_best_trueform_by_match(self, base_name: str, bbox: Tuple[int,int,int,int],
                                       frame_bgr: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
        source_frame = frame_bgr if frame_bgr is not None else self.current_frame_bgr
        if source_frame is None:
            return None
        x, y, w, h = bbox
        cursor_crop = source_frame[y:y+h, x:x+w]
        if cursor_crop.size == 0:
            return None
        crop_grayscale = cv2.cvtColor(cursor_crop, cv2.COLOR_BGR2GRAY)
        best_match_score = -1.0
        best_trueform_mask = None
        for template_key, template_data in self.trueform_templates.items():
            if not (template_key == base_name or template_key.startswith(base_name + "_")):
                continue
            median_image = template_data['median']
            trueform_mask = template_data['mask']
            if median_image is None or trueform_mask is None:
                continue
            median_gray = cv2.cvtColor(median_image, cv2.COLOR_BGR2GRAY)
            median_resized = cv2.resize(median_gray, (w, h), interpolation=cv2.INTER_AREA)
            # Use normalized cross-correlation
            try:
                match_result = cv2.matchTemplate(crop_grayscale, median_resized, cv2.TM_CCOEFF_NORMED)
                _, match_score, _, _ = cv2.minMaxLoc(match_result)
                if match_score > best_match_score:
                    best_match_score = match_score
                    best_trueform_mask = cv2.resize(trueform_mask, (w, h), interpolation=cv2.INTER_NEAREST)
            except Exception:
                continue
        return best_trueform_mask

    def _load_crops_from_dataset(self) -> List[np.ndarray]:
        crop_images: List[np.ndarray] = []
        if not self.dataset_folder:
            return crop_images
        image_glob_patterns = ["*.png", "*.jpg", "*.jpeg", "*.bmp", "*.webp"]
        image_file_paths: List[str] = []
        for glob_pattern in image_glob_patterns:
            image_file_paths.extend(glob.glob(os.path.join(self.dataset_folder, glob_pattern)))
        if not image_file_paths:
            print(f"[PRESET] No images found in dataset folder: {self.dataset_folder}")
            return crop_images
        for image_file_path in image_file_paths:
            crop_image = cv2.imread(image_file_path, cv2.IMREAD_COLOR)
            if crop_image is None:
                print(f"[PRESET] Failed to read: {image_file_path}")
                continue
            crop_images.append(crop_image)
        print(f"[PRESET] Loaded {len(crop_images)} images from dataset for trueform build.")
        return crop_images

    def _save_trueform_rgba(self, template_key: str, median_img_bgr: np.ndarray, trueform_mask: np.ndarray) -> Optional[str]:
        if self.dataset_folder is None:
            return None
        # Ensure output dir
        trueform_output_dir = os.path.join(self.dataset_folder, "trueforms")
        os.makedirs(trueform_output_dir, exist_ok=True)
        # Convert BGR to RGBA
        rgb_channels = cv2.cvtColor(median_img_bgr, cv2.COLOR_BGR2RGB)
        alpha_channel = (trueform_mask > 0).astype(np.uint8) * 255
        rgba_image = np.dstack([rgb_channels, alpha_channel])
        trueform_png_path = os.path.join(trueform_output_dir, f"{template_key}_trueform.png")
        # cv2.imwrite expects BGR(A); convert back to BGRA
        bgra_image = cv2.cvtColor(rgba_image, cv2.COLOR_RGBA2BGRA)
        save_succeeded = cv2.imwrite(trueform_png_path, bgra_image)
        return trueform_png_path if save_succeeded else None

    def _load_dataset_to_templates(self, folder: str):
        self.cursor_template_images.clear()
        loaded_count = 0
        for image_glob in ("*.png", "*.jpg", "*.jpeg", "*.bmp", "*.webp"):
            for image_path in glob.glob(os.path.join(folder, image_glob)):
                image_name = os.path.basename(image_path)
                template_image = imread_grayscale(image_path)
                if template_image is None:
                    continue
                self.cursor_template_images[image_name] = template_image
                loaded_count += 1
        print(f"[DATASET] Loaded {loaded_count} images from {folder} into templates.")
        # Refresh CPU matcher cache
        try:
            self.template_matcher.refresh_templates(self.cursor_template_images)
        except Exception:
            pass
        # Refresh GPU templates if enabled
        if self.use_gpu_var.get():
            if self.gpu_template_matcher is None:
                self.gpu_template_matcher = GpuTemplateMatcher(self.cursor_template_images, scales=self.template_match_scales)
            else:
                self.gpu_template_matcher.refresh_templates(self.cursor_template_images)
        self._templates_changed(reload_matchers=False)

    def _toggle_gpu(self):
        gpu_enabled = self.use_gpu_var.get()
        if gpu_enabled and (self.gpu_template_matcher is None):
            self.gpu_template_matcher = GpuTemplateMatcher(self.cursor_template_images, scales=self.template_match_scales)
            if not self.gpu_template_matcher.cuda_device_available:
                print("[GPU] CUDA not available; falling back to CPU.")
                self.use_gpu_var.set(False)
                self.gpu_template_matcher = None
            else:
                print("[GPU] Enabled CUDA template matching.")
        elif not gpu_enabled:
            self.gpu_template_matcher = None
            print("[GPU] Disabled; using CPU.")

    #endregion

    #region THEME
    def _setup_theme(self):
 
        self.root.configure(bg=UI_BACKGROUND_COLOR)
        ttk_style = ttk.Style(self.root)
        try:
            ttk_style.theme_use('clam')
        except Exception:
            pass
        ttk_style.configure("Dark.TFrame", background=PANEL_BACKGROUND_COLOR)
        ttk_style.configure("Dark.TLabelframe", background=PANEL_BACKGROUND_COLOR, foreground=TEXT_FOREGROUND_COLOR)
        ttk_style.configure("Dark.TLabel", background=PANEL_BACKGROUND_COLOR, foreground=TEXT_FOREGROUND_COLOR)
        ttk_style.configure("Dark.TCheckbutton", background=PANEL_BACKGROUND_COLOR, foreground=TEXT_FOREGROUND_COLOR)
        ttk_style.map("TCombobox",
                  fieldbackground=[("readonly", ENTRY_BACKGROUND_COLOR)],
                  foreground=[("readonly", ENTRY_FOREGROUND_COLOR)],
                  selectbackground=[("readonly", ENTRY_BACKGROUND_COLOR)],
                  selectforeground=[("readonly", ENTRY_FOREGROUND_COLOR)])
        self.root.option_add("*TCombobox*Listbox.background", ENTRY_BACKGROUND_COLOR)
        self.root.option_add("*TCombobox*Listbox.foreground", ENTRY_FOREGROUND_COLOR)
        # Buttons
        ttk_style.configure("Blue.TButton", background="#224b7b", foreground=TEXT_FOREGROUND_COLOR)
        ttk_style.map("Blue.TButton", background=[('active', '#2b5d9a')])
        ttk_style.configure("Green.TButton", background="#275e2a", foreground=TEXT_FOREGROUND_COLOR)
        ttk_style.map("Green.TButton", background=[('active', '#2f7a34')])
        ttk_style.configure("Purple.TButton", background="#4b2a7b", foreground=TEXT_FOREGROUND_COLOR)
        ttk_style.map("Purple.TButton", background=[('active', '#5e379c')])

    def _section(self, parent, section_title: str, header_color: str) -> ttk.Frame:
        section_frame = ttk.Frame(parent, style="Dark.TFrame")
        section_header = tk.Label(section_frame, text=section_title, bg=PANEL_BACKGROUND_COLOR, fg=header_color, font=HEADER_FONT)
        section_header.pack(side=tk.TOP, padx=6, pady=(6, 1))
        return section_frame

#endregion
#endregion


#region MAIN
def main():
    tk_root = tk.Tk()

    try:
        ttk_style = ttk.Style(tk_root)
        if "vista" in ttk_style.theme_names():
            ttk_style.theme_use("vista")
    except Exception:
        pass
    VideoCursorRemovalApp(tk_root)
    tk_root.mainloop()

if __name__ == "__main__":
    main()
#endregion
