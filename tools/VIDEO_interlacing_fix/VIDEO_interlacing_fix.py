"""
Video Interlacing Fix Tool

A phased, exploratory pipeline to diagnose and correct interlacing/temporal row-offset artifacts.

Design goals:
- Mirror the structure and UX patterns of VIDEO_cursor_removal.py (dark theme, Tkinter UI, top preview, action sections)
- Distinct phases with the ability to pause between them
- Produce and consume intermediate artifacts (frames, analysis reports, previews)
- Multiple strategies:
  * Classic deinterlacing (bob)
  * Motion-compensated interpolation using optical flow
  * Row-offset pattern detection and correction (replace from +/-1 frame, shift, or inpaint)
- Save all intermediates to disk for inspection and iterative tuning

STATUS:: ui working , however the technique is not good , we are not converging toward a single form only blending motion blur
VERSION:: 20270101
DESCRIPTIONSHORT:: Exploratory interlacing analysis and repair tool with row-offset correction, classic deinterlacing, optical-flow previews, intermediates, and export.
DESCRIPTIONLONG:: Dark-mode Tkinter video utility for diagnosing interlacing and temporal row-offset artifacts. It provides source, optical-flow, and fixed-frame previews; combing and vertical-edge analysis; periodic row-band detection; manual period, band, phase, and temporal-offset controls; bob, motion-compensated, weave-style, YADIF-lite, replace, shift, and inpaint repair strategies; frame and batch intermediates; and fixed-video export.
NAMESHORT:: Interlace Fix
NAMELONG:: VIDEO Interlacing Fix
"""

#region IMPORT
import glob
import json
import os
import sys
import time
import tkinter as tk
from dataclasses import dataclass
from tkinter import filedialog, ttk
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageTk
#endregion


#region CONST
VIDEO_INTERLACING_FIX_WINDOW_BG_COLOR = "#0b0b0b"
VIDEO_INTERLACING_FIX_PANEL_BG_COLOR = "#1a1a1a"
VIDEO_INTERLACING_FIX_INPUT_FIELD_BG_COLOR = "#000000"
VIDEO_INTERLACING_FIX_INPUT_FIELD_FG_COLOR = "#d3d3d3"
VIDEO_INTERLACING_FIX_INPUT_SELECT_BG_COLOR = "#3a5070"
VIDEO_INTERLACING_FIX_STATIC_LABEL_FG_COLOR = "#b8b8b8"
VIDEO_INTERLACING_FIX_BUTTON_FG_COLOR = "#e8e8e8"
VIDEO_INTERLACING_FIX_TOGGLE_TEXT_COLOR = "#7cc4ff"
VIDEO_INTERLACING_FIX_TOGGLE_ON_BG_COLOR = "#2e7d42"
VIDEO_INTERLACING_FIX_TOGGLE_ON_ACTIVE_BG_COLOR = "#379152"
VIDEO_INTERLACING_FIX_TOGGLE_OFF_BG_COLOR = "#7a3232"
VIDEO_INTERLACING_FIX_TOGGLE_OFF_ACTIVE_BG_COLOR = "#8f3d3d"
VIDEO_INTERLACING_FIX_SCROLLBAR_SLIDER_COLOR = "#1e90ff"
VIDEO_INTERLACING_FIX_SCROLLBAR_SLIDER_ACTIVE_COLOR = "#4dabff"
VIDEO_INTERLACING_FIX_SCROLLBAR_TROUGH_COLOR = "#161616"
VIDEO_INTERLACING_FIX_HEADER_FONT = ("Segoe UI", 14, "bold")
VIDEO_INTERLACING_FIX_SECTION_BLUE_COLOR = "#1890ff"
VIDEO_INTERLACING_FIX_SECTION_GREEN_COLOR = "#52c41a"
VIDEO_INTERLACING_FIX_SECTION_PURPLE_COLOR = "#9254de"
VIDEO_INTERLACING_FIX_BUTTON_CATEGORY_COLORS = {
    "transport": ("#3d5c42", "#4c7252", "#2e4732"),
    "analysis": ("#3a5070", "#486388", "#2c3e57"),
    "useredit": ("#57446e", "#6a5484", "#42344f"),
}
#endregion


#region LOG
class VideoInterlacingOutputMultiplexer:
    """
    Multiplex writes to multiple output streams, e.g., a Tkinter Text widget and a file/console.

    Example:
        log_buffer = io.StringIO()
        sys.stdout = OutputMultiplexer(TextRedirector(text_widget), log_buffer)
        print("Hello")  # Goes to both
    """

    def __init__(self, *output_streams):
        if not output_streams:
            raise ValueError("OutputMultiplexer requires at least one stream")
        for output_stream in output_streams:
            if not hasattr(output_stream, "write") or not hasattr(output_stream, "flush"):
                raise TypeError("All streams must have write() and flush() methods")
        self.output_streams = output_streams

    def write(self, output_data):
        output_text = str(output_data)
        for output_stream in self.output_streams:
            try:
                output_stream.write(output_text)
            except Exception as output_stream_error:
                sys.__stderr__.write(f"[OutputMultiplexer] Warning: {output_stream_error}\n")

    def flush(self):
        for output_stream in self.output_streams:
            try:
                output_stream.flush()
            except Exception as output_stream_error:
                sys.__stderr__.write(f"[OutputMultiplexer] Flush warning: {output_stream_error}\n")


class VideoInterlacingTextRedirector:
    def __init__(self, log_text_widget: tk.Text):
        self.log_text_widget = log_text_widget

    def write(self, output_text: str):
        self.log_text_widget.insert(tk.END, output_text)
        self.log_text_widget.see(tk.END)

    def flush(self):
        pass
#endregion


#region MODEL
@dataclass
class VideoInterlaceAnalysis:
    frame_index: int
    combing_score: float
    vertical_edge_score: float
    suspected_period: int  # e.g., every N rows pattern
    suspected_band_size: int  # size of row-chunk potentially offset
    suggested_offset: int  # temporal offset +/- frames for those bands
    band_phase: int  # starting row index within each period to target bands
#endregion


#region CORE
class VideoInterlacingVideoReader:
    def __init__(self, video_file_path: str):
        self.video_file_path = video_file_path
        self.video_capture = cv2.VideoCapture(video_file_path)
        if not self.video_capture.isOpened():
            print(f"[ERROR] Failed to open video: {video_file_path}")
        self.frame_count = int(self.video_capture.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
        self.frames_per_second = float(self.video_capture.get(cv2.CAP_PROP_FPS)) or 30.0
        self.frame_width = int(self.video_capture.get(cv2.CAP_PROP_FRAME_WIDTH)) or 0
        self.frame_height = int(self.video_capture.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 0

    def read_frame(self, video_frame_index: int) -> Optional[np.ndarray]:
        if video_frame_index < 0 or video_frame_index >= self.frame_count:
            return None
        self.video_capture.set(cv2.CAP_PROP_POS_FRAMES, video_frame_index)
        frame_read_success, video_frame_array = self.video_capture.read()
        if not frame_read_success:
            return None
        return video_frame_array

    def release(self):
        try:
            self.video_capture.release()
        except Exception:
            pass


def compute_interlacing_combing_score(video_frame_bgr: np.ndarray) -> float:
    """
    A simple combing metric: emphasize horizontal line differences between adjacent rows.
    Higher score indicates stronger interlacing artifacts.
    """
    grayscale_frame = cv2.cvtColor(video_frame_bgr, cv2.COLOR_BGR2GRAY)
    # Difference between even/odd lines
    adjacent_row_difference = np.abs(grayscale_frame[1::2, :] - grayscale_frame[0::2, :])  # row-wise diff
    combing_score = float(np.mean(adjacent_row_difference)) / 255.0
    return combing_score


def compute_interlacing_vertical_edge_score(video_frame_bgr: np.ndarray) -> float:
    grayscale_frame = cv2.cvtColor(video_frame_bgr, cv2.COLOR_BGR2GRAY)
    horizontal_sobel_gradient = cv2.Sobel(grayscale_frame, cv2.CV_32F, 1, 0, ksize=3)
    vertical_edge_score = float(np.mean(np.abs(horizontal_sobel_gradient))) / 255.0
    return vertical_edge_score


def detect_interlacing_row_offset_pattern(
    video_frame_bgr: np.ndarray,
    search_periods: List[int] = [4, 6, 8, 10, 12, 16, 20],
    band_sizes: List[int] = [1, 2, 3, 4],
    candidate_offsets: List[int] = [-2, -1, 1, 2],
) -> Tuple[int, int, int, int]:
    """
    Heuristic detection of periodic banding where specific row chunks are temporally misaligned.
    Returns (period, band_size, suggested_offset).
    """
    grayscale_frame = cv2.cvtColor(video_frame_bgr, cv2.COLOR_BGR2GRAY)
    frame_height, frame_width = grayscale_frame.shape
    best_periodicity_score = -1.0
    best_pattern_parameters = (0, 0, 0, 0)  # (period, band, phase, offset)

    # A simple periodicity score: average absolute difference between rows that should belong to same field
    vertical_sobel_gradient = cv2.Sobel(grayscale_frame, cv2.CV_32F, 0, 1, ksize=3)
    for search_period in search_periods:
        for search_band_size in band_sizes:
            # Try all phase shifts within period
            for search_phase in range(0, max(1, search_period)):
                candidate_mask_rows = np.zeros(frame_height, dtype=np.uint8)
                for band_start_row in range(search_phase, frame_height, search_period):
                    candidate_mask_rows[band_start_row:band_start_row + search_band_size] = 1
                candidate_mask = candidate_mask_rows.astype(bool)[:, None]
                # Evaluate gradient within masked rows
                try:
                    candidate_score = float(np.mean(np.abs(vertical_sobel_gradient[candidate_mask.repeat(frame_width, axis=1)])))
                except Exception:
                    continue
                if candidate_score > best_periodicity_score:
                    best_periodicity_score = candidate_score
                    best_pattern_parameters = (search_period, search_band_size, search_phase, 0)

    # Suggested offset: if combing is strong, recommend +/- 1 frame; we choose +1 by default.
    best_period, best_band_size, best_phase, _best_offset = best_pattern_parameters
    suggested_temporal_offset = 1 if best_periodicity_score > 5.0 else 0
    return best_period, best_band_size, best_phase, suggested_temporal_offset


def apply_video_interlacing_bob_deinterlace(video_frame_bgr: np.ndarray, field_mode: str = "even") -> np.ndarray:
    """Simple bob deinterlacing by doubling either even or odd fields."""
    frame_height, frame_width = video_frame_bgr.shape[:2]
    selected_field = video_frame_bgr[0::2, :, :] if field_mode == "even" else video_frame_bgr[1::2, :, :]
    deinterlaced_frame = cv2.resize(selected_field, (frame_width, frame_height), interpolation=cv2.INTER_CUBIC)
    return deinterlaced_frame


def apply_video_interlacing_motion_compensated_deinterlace(
    previous_frame_bgr: Optional[np.ndarray],
    current_frame_bgr: np.ndarray,
    next_frame_bgr: Optional[np.ndarray],
) -> np.ndarray:
    """
    Use optical flow between prev->cur and cur->next to guide interpolation. If neighbors missing, fallback to bob.
    """
    if previous_frame_bgr is None or next_frame_bgr is None:
        return apply_video_interlacing_bob_deinterlace(current_frame_bgr, field_mode="even")

    previous_gray_frame = cv2.cvtColor(previous_frame_bgr, cv2.COLOR_BGR2GRAY)
    current_gray_frame = cv2.cvtColor(current_frame_bgr, cv2.COLOR_BGR2GRAY)
    next_gray_frame = cv2.cvtColor(next_frame_bgr, cv2.COLOR_BGR2GRAY)

    # TV-L1 optical flow is robust and available in contrib as DualTVL1
    try:
        tvl1_optical_flow = cv2.optflow.DualTVL1OpticalFlow_create()
    except Exception:
        tvl1_optical_flow = None
    if tvl1_optical_flow is None:
        # Fallback Farneback
        forward_optical_flow = cv2.calcOpticalFlowFarneback(previous_gray_frame, current_gray_frame, None, 0.5, 3, 15, 3, 5, 1.2, 0)
        backward_optical_flow = cv2.calcOpticalFlowFarneback(current_gray_frame, next_gray_frame, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    else:
        forward_optical_flow = tvl1_optical_flow.calc(previous_gray_frame, current_gray_frame, None)
        backward_optical_flow = tvl1_optical_flow.calc(current_gray_frame, next_gray_frame, None)

    # Interpolate along flow from neighbors toward current
    frame_height, frame_width = current_gray_frame.shape
    optical_flow_grid_x, optical_flow_grid_y = np.meshgrid(np.arange(frame_width), np.arange(frame_height))

    def warp_neighbor_frame(neighbor_frame, optical_flow_field):
        remap_x_coordinates = (optical_flow_grid_x + optical_flow_field[..., 0]).astype(np.float32)
        remap_y_coordinates = (optical_flow_grid_y + optical_flow_field[..., 1]).astype(np.float32)
        return cv2.remap(
            neighbor_frame,
            remap_x_coordinates,
            remap_y_coordinates,
            interpolation=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REFLECT,
        )

    warped_previous_frame = warp_neighbor_frame(previous_frame_bgr, forward_optical_flow)
    warped_next_frame = warp_neighbor_frame(next_frame_bgr, backward_optical_flow)
    fused_neighbor_frame = cv2.addWeighted(warped_previous_frame, 0.5, warped_next_frame, 0.5, 0)

    # Merge fields from fused to restore missing lines more smoothly
    motion_compensated_frame = fused_neighbor_frame.copy()
    motion_compensated_frame[0::2, :, :] = current_frame_bgr[0::2, :, :]
    motion_compensated_frame[1::2, :, :] = fused_neighbor_frame[1::2, :, :]
    return motion_compensated_frame


def apply_interlacing_row_offset_fix(
    current_frame_bgr: np.ndarray,
    neighbor_frame_bgr: Optional[np.ndarray],
    row_pattern_period: int,
    row_band_size: int,
    temporal_offset: int,
    band_phase: int = 0,
    correction_strategy: str = "replace",
) -> np.ndarray:
    """
    Replace or interpolate specific row bands based on periodic pattern.
    strategy: 'replace' (use neighbor frame rows), 'shift' (vertical shift from same frame), 'inpaint' (nearest fill)
    """
    frame_height, frame_width = current_frame_bgr.shape[:2]
    corrected_frame = current_frame_bgr.copy()
    # If offset==0 and replace, return original (guard at call sites too)
    if temporal_offset == 0 and correction_strategy == "replace":
        return corrected_frame
    initial_band_phase = max(0, int(band_phase))
    for band_start_row in range(initial_band_phase, frame_height, max(1, row_pattern_period)):
        band_end_row = min(band_start_row + row_band_size, frame_height)
        if correction_strategy == "replace" and neighbor_frame_bgr is not None:
            corrected_frame[band_start_row:band_end_row, :, :] = neighbor_frame_bgr[band_start_row:band_end_row, :, :]
        elif correction_strategy == "shift":
            # Shift rows by 1 pixel up/down as a simple alignment proxy
            vertical_row_shift = -1 if temporal_offset < 0 else 1
            corrected_frame[band_start_row:band_end_row, :, :] = np.roll(
                current_frame_bgr[band_start_row:band_end_row, :, :],
                shift=vertical_row_shift,
                axis=0,
            )
        elif correction_strategy == "inpaint":
            # Build a mask and inpaint within the band using Telea
            inpaint_mask = np.zeros((frame_height, frame_width), dtype=np.uint8)
            inpaint_mask[band_start_row:band_end_row, :] = 255
            corrected_frame = cv2.inpaint(corrected_frame, inpaint_mask, 3, cv2.INPAINT_TELEA)
    return corrected_frame
#endregion


#region UI
class VideoInterlacingFixApp:
    #region INIT
    def __init__(self, interlacing_fix_root_window: tk.Tk):
        self.interlacing_fix_root_window = interlacing_fix_root_window
        self.interlacing_fix_root_window.title("Video Interlacing Fix - Analyze and Repair")

        # State
        self.video_file_path: Optional[str] = None
        self.video_reader: Optional[VideoInterlacingVideoReader] = None
        self.current_frame_index: int = 0
        self.current_frame_array: Optional[np.ndarray] = None
        self.video_playback_active: bool = False

        # Analysis cache and settings
        self.interlacing_analysis_cache: Dict[int, VideoInterlaceAnalysis] = {}
        self.period_setting_variable = tk.IntVar(value=10)
        self.band_size_setting_variable = tk.IntVar(value=2)
        self.temporal_offset_setting_variable = tk.IntVar(value=1)
        self.band_phase_setting_variable = tk.IntVar(value=0)
        self.fix_strategy_variable = tk.StringVar(value="replace")  # replace | shift | inpaint | bob | mci
        self.preview_mode_variable = tk.StringVar(value="SOURCE")  # SOURCE | FLOW | FIXED
        # Frame entry (1-based display)
        self.frame_number_entry_variable = tk.StringVar(value="1")
        # Overlay options
        self.show_band_overlay_variable = tk.BooleanVar(value=True)
        # Whether to use analyzed params instead of manual entries
        self.use_analysis_parameters_variable = tk.BooleanVar(value=False)
        self.display_scale_variable = tk.DoubleVar(value=0.5)

        # Export & intermediates
        self.output_directory_path: Optional[str] = None
        self.save_intermediates_variable = tk.BooleanVar(value=True)

        # UI build
        self.configure_interlacing_fix_theme()
        self.build_interlacing_fix_ui()
        # Wire console prints into GUI logs as well
        try:
            sys.stdout = VideoInterlacingOutputMultiplexer(
                VideoInterlacingTextRedirector(self.ensure_interlacing_log_text()),
                sys.__stdout__,
            )
        except Exception:
            pass
        print("[INIT] UI ready. Open a video to begin.")

    def configure_interlacing_fix_theme(self):
        interlacing_fix_ttk_style = ttk.Style(self.interlacing_fix_root_window)
        try:
            interlacing_fix_ttk_style.theme_use("clam")
        except Exception:
            pass
        interlacing_fix_ttk_style.configure("TFrame", background=VIDEO_INTERLACING_FIX_PANEL_BG_COLOR)
        interlacing_fix_ttk_style.configure("Dark.TFrame", background=VIDEO_INTERLACING_FIX_PANEL_BG_COLOR)
        interlacing_fix_ttk_style.configure(
            "TLabel",
            background=VIDEO_INTERLACING_FIX_PANEL_BG_COLOR,
            foreground=VIDEO_INTERLACING_FIX_STATIC_LABEL_FG_COLOR,
        )
        interlacing_fix_ttk_style.configure(
            "Dark.TLabel",
            background=VIDEO_INTERLACING_FIX_PANEL_BG_COLOR,
            foreground=VIDEO_INTERLACING_FIX_STATIC_LABEL_FG_COLOR,
        )
        interlacing_fix_ttk_style.configure(
            "Dark.TLabelframe",
            background=VIDEO_INTERLACING_FIX_PANEL_BG_COLOR,
            foreground=VIDEO_INTERLACING_FIX_STATIC_LABEL_FG_COLOR,
        )
        interlacing_fix_ttk_style.configure(
            "Dark.TLabelframe.Label",
            background=VIDEO_INTERLACING_FIX_PANEL_BG_COLOR,
            foreground=VIDEO_INTERLACING_FIX_STATIC_LABEL_FG_COLOR,
            font=VIDEO_INTERLACING_FIX_HEADER_FONT,
        )
        interlacing_fix_ttk_style.configure(
            "TEntry",
            fieldbackground=VIDEO_INTERLACING_FIX_INPUT_FIELD_BG_COLOR,
            foreground=VIDEO_INTERLACING_FIX_INPUT_FIELD_FG_COLOR,
            insertcolor=VIDEO_INTERLACING_FIX_INPUT_FIELD_FG_COLOR,
        )
        interlacing_fix_ttk_style.map(
            "TEntry",
            fieldbackground=[("disabled", "#222222")],
            foreground=[("disabled", "#666666")],
        )
        for button_category_name, button_category_colors in VIDEO_INTERLACING_FIX_BUTTON_CATEGORY_COLORS.items():
            normal_color, active_color, pressed_color = button_category_colors
            button_style_name = f"{button_category_name}.TButton"
            interlacing_fix_ttk_style.configure(
                button_style_name,
                background=normal_color,
                foreground=VIDEO_INTERLACING_FIX_BUTTON_FG_COLOR,
                bordercolor="#222222",
                focusthickness=0,
                padding=(8, 3),
            )
            interlacing_fix_ttk_style.map(
                button_style_name,
                background=[("pressed", pressed_color), ("active", active_color), ("disabled", "#333333")],
                foreground=[("disabled", "#777777")],
            )
        interlacing_fix_ttk_style.configure("TButton", padding=(8, 3))

        # Scrollbars: dark trough, bright blue slider and arrows
        interlacing_fix_ttk_style.configure(
            "TScrollbar",
            background=VIDEO_INTERLACING_FIX_SCROLLBAR_SLIDER_COLOR,
            troughcolor=VIDEO_INTERLACING_FIX_SCROLLBAR_TROUGH_COLOR,
            arrowcolor=VIDEO_INTERLACING_FIX_SCROLLBAR_SLIDER_COLOR,
            bordercolor=VIDEO_INTERLACING_FIX_SCROLLBAR_TROUGH_COLOR,
            darkcolor=VIDEO_INTERLACING_FIX_SCROLLBAR_SLIDER_COLOR,
            lightcolor=VIDEO_INTERLACING_FIX_SCROLLBAR_SLIDER_COLOR,
        )
        interlacing_fix_ttk_style.map(
            "TScrollbar",
            background=[
                ("pressed", "#0f6fe0"),
                ("active", VIDEO_INTERLACING_FIX_SCROLLBAR_SLIDER_ACTIVE_COLOR),
                ("disabled", "#444444"),
            ],
            arrowcolor=[("disabled", "#444444")],
        )
        self.interlacing_fix_root_window.configure(bg=VIDEO_INTERLACING_FIX_WINDOW_BG_COLOR)

    def create_interlacing_section_frame(self, parent_widget, section_title: str, section_accent_color: str):
        interlacing_section_frame = ttk.LabelFrame(parent_widget, text=section_title, style="Dark.TLabelframe")
        section_accent_strip = tk.Frame(interlacing_section_frame, bg=section_accent_color, height=2, bd=0, highlightthickness=0)
        section_accent_strip.pack(fill=tk.X)
        return interlacing_section_frame
    #endregion

    #region BUILD
    def build_interlacing_fix_ui(self):
        self.interlacing_fix_root_window.geometry("1280x820")

        main_interface_frame = ttk.Frame(self.interlacing_fix_root_window, style="Dark.TFrame")
        main_interface_frame.pack(fill=tk.BOTH, expand=True)

        # Row 0: Preview mode + frame entry
        preview_mode_row = ttk.Frame(main_interface_frame, style="Dark.TFrame")
        preview_mode_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(4, 0))
        ttk.Label(preview_mode_row, text="Preview:", style="Dark.TLabel").pack(side=tk.LEFT, padx=(2, 6))
        ttk.Button(preview_mode_row, text="SOURCE", command=lambda: self.set_interlacing_preview_mode("SOURCE"), style="analysis.TButton").pack(side=tk.LEFT, padx=4, pady=2)
        ttk.Button(preview_mode_row, text="FLOW", command=lambda: self.set_interlacing_preview_mode("FLOW"), style="analysis.TButton").pack(side=tk.LEFT, padx=4, pady=2)
        ttk.Button(preview_mode_row, text="FIXED", command=lambda: self.set_interlacing_preview_mode("FIXED"), style="analysis.TButton").pack(side=tk.LEFT, padx=4, pady=2)
        ttk.Label(preview_mode_row, text="Frame:", style="Dark.TLabel").pack(side=tk.LEFT, padx=(12, 4))
        frame_number_entry = ttk.Entry(preview_mode_row, textvariable=self.frame_number_entry_variable, width=8)
        frame_number_entry.pack(side=tk.LEFT, padx=4)
        frame_number_entry.bind("<Return>", self.jump_to_frame_number_entry)
        frame_number_entry.bind("<FocusOut>", self.jump_to_frame_number_entry)

        # Row 1: Playback controls
        playback_controls_row = ttk.Frame(main_interface_frame, style="Dark.TFrame")
        playback_controls_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(4, 0))
        ttk.Label(playback_controls_row, text="Controls:", style="Dark.TLabel").pack(side=tk.LEFT, padx=(2, 6))
        ttk.Button(playback_controls_row, text="Open Video", command=self.open_video_file, style="transport.TButton").pack(side=tk.LEFT, padx=4, pady=2)
        ttk.Button(playback_controls_row, text="Prev", command=self.show_previous_frame, style="transport.TButton").pack(side=tk.LEFT, padx=4, pady=2)
        ttk.Button(playback_controls_row, text="Play", command=self.start_video_playback, style="transport.TButton").pack(side=tk.LEFT, padx=4, pady=2)
        ttk.Button(playback_controls_row, text="Pause", command=self.pause_video_playback, style="transport.TButton").pack(side=tk.LEFT, padx=4, pady=2)
        ttk.Button(playback_controls_row, text="Next", command=self.show_next_frame, style="transport.TButton").pack(side=tk.LEFT, padx=4, pady=2)

        # Preview canvas
        video_preview_row = ttk.Frame(main_interface_frame, style="Dark.TFrame")
        video_preview_row.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=6, pady=(6, 0))
        self.video_preview_label = tk.Label(video_preview_row, background="#111111", bd=0, highlightthickness=0)
        self.video_preview_label.pack(side=tk.TOP, expand=True)

        # Controls grid
        controls_grid_frame = ttk.Frame(main_interface_frame, style="Dark.TFrame")
        controls_grid_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=False, padx=6, pady=(2, 4))
        for controls_grid_column_index in range(4):
            controls_grid_frame.columnconfigure(controls_grid_column_index, weight=1)

        def add_interlacing_controls_section(section_title: str, section_color: str, grid_row: int, grid_column: int):
            interlacing_section_frame = self.create_interlacing_section_frame(controls_grid_frame, section_title, section_color)
            interlacing_section_inner_frame = ttk.Frame(interlacing_section_frame, style="Dark.TFrame")
            interlacing_section_inner_frame.pack(fill=tk.X)
            interlacing_section_frame.grid(row=grid_row, column=grid_column, padx=6, pady=2, sticky="nsew")
            return interlacing_section_inner_frame

        view_section_inner_frame = add_interlacing_controls_section("VIEW", VIDEO_INTERLACING_FIX_SECTION_BLUE_COLOR, 0, 0)
        settings_section_inner_frame = add_interlacing_controls_section("SETTINGS", VIDEO_INTERLACING_FIX_SECTION_BLUE_COLOR, 0, 1)
        analysis_section_inner_frame = add_interlacing_controls_section("ANALYSIS", VIDEO_INTERLACING_FIX_SECTION_GREEN_COLOR, 0, 2)
        fix_section_inner_frame = add_interlacing_controls_section("FIX", VIDEO_INTERLACING_FIX_SECTION_PURPLE_COLOR, 0, 3)
        export_section_inner_frame = add_interlacing_controls_section("EXPORT", VIDEO_INTERLACING_FIX_SECTION_PURPLE_COLOR, 1, 0)
        batch_section_inner_frame = add_interlacing_controls_section("BATCH (ALL FRAMES)", VIDEO_INTERLACING_FIX_SECTION_GREEN_COLOR, 1, 1)
        logs_section_inner_frame = add_interlacing_controls_section("LOGS", VIDEO_INTERLACING_FIX_SECTION_BLUE_COLOR, 1, 2)

        # VIEW
        display_scale_entry = self.create_video_interlacing_validated_number_entry(
            view_section_inner_frame,
            self.display_scale_variable,
            minimum_numeric_value=0.25,
            maximum_numeric_value=2.0,
            numeric_value_type=float,
            entry_width=8,
        )
        display_scale_entry.bind("<Return>", lambda _event: self.read_current_frame_and_update_preview(), add="+")
        display_scale_entry.bind("<FocusOut>", lambda _event: self.read_current_frame_and_update_preview(), add="+")
        view_frame_entry = ttk.Entry(view_section_inner_frame, textvariable=self.frame_number_entry_variable, width=8)
        view_frame_entry.bind("<Return>", self.jump_to_frame_number_entry)
        view_frame_entry.bind("<FocusOut>", self.jump_to_frame_number_entry)
        self.place_interlacing_widgets_in_grid(
            [
                (ttk.Label(view_section_inner_frame, text="Display Scale (0.25..2.0)", style="Dark.TLabel"), 1),
                (display_scale_entry, 1),
                (ttk.Label(view_section_inner_frame, text="Frame (1-based)", style="Dark.TLabel"), 1),
                (view_frame_entry, 1),
                (
                    self.create_video_interlacing_state_toggle(
                        view_section_inner_frame,
                        "Show Band Overlay",
                        self.show_band_overlay_variable,
                        toggle_command=self.read_current_frame_and_update_preview,
                    ),
                    1,
                ),
            ]
        )

        # SETTINGS
        period_setting_entry = self.create_video_interlacing_validated_number_entry(
            settings_section_inner_frame,
            self.period_setting_variable,
            minimum_numeric_value=1,
            maximum_numeric_value=64,
            numeric_value_type=int,
            entry_width=6,
        )
        band_size_setting_entry = self.create_video_interlacing_validated_number_entry(
            settings_section_inner_frame,
            self.band_size_setting_variable,
            minimum_numeric_value=1,
            maximum_numeric_value=16,
            numeric_value_type=int,
            entry_width=6,
        )
        temporal_offset_setting_entry = self.create_video_interlacing_validated_number_entry(
            settings_section_inner_frame,
            self.temporal_offset_setting_variable,
            minimum_numeric_value=-4,
            maximum_numeric_value=4,
            numeric_value_type=int,
            entry_width=6,
        )
        band_phase_setting_entry = self.create_video_interlacing_validated_number_entry(
            settings_section_inner_frame,
            self.band_phase_setting_variable,
            minimum_numeric_value=0,
            maximum_numeric_value=63,
            numeric_value_type=int,
            entry_width=8,
        )
        for settings_numeric_entry in (period_setting_entry, band_size_setting_entry, temporal_offset_setting_entry, band_phase_setting_entry):
            settings_numeric_entry.bind("<Return>", lambda _event: self.read_current_frame_and_update_preview(), add="+")
            settings_numeric_entry.bind("<FocusOut>", lambda _event: self.read_current_frame_and_update_preview(), add="+")
        self.place_interlacing_widgets_in_grid(
            [
                (ttk.Label(settings_section_inner_frame, text="Default Period", style="Dark.TLabel"), 1),
                (period_setting_entry, 1),
                (ttk.Label(settings_section_inner_frame, text="Band Size", style="Dark.TLabel"), 1),
                (band_size_setting_entry, 1),
                (ttk.Label(settings_section_inner_frame, text="Offset (+/- frames)", style="Dark.TLabel"), 1),
                (temporal_offset_setting_entry, 1),
                (ttk.Label(settings_section_inner_frame, text="Band Phase (0..period-1)", style="Dark.TLabel"), 1),
                (band_phase_setting_entry, 1),
                (self.create_video_interlacing_state_toggle(settings_section_inner_frame, "Save Intermediates", self.save_intermediates_variable), 1),
                (
                    self.create_video_interlacing_state_toggle(
                        settings_section_inner_frame,
                        "Use Analysis Params",
                        self.use_analysis_parameters_variable,
                        toggle_command=self.read_current_frame_and_update_preview,
                    ),
                    1,
                ),
            ]
        )

        # ANALYSIS
        self.place_interlacing_widgets_in_grid(
            [
                (ttk.Button(analysis_section_inner_frame, text="Extract Frames", command=self.extract_video_frames, style="analysis.TButton"), 1),
                (ttk.Button(analysis_section_inner_frame, text="Analyze (Frame)", command=self.analyze_current_frame, style="analysis.TButton"), 1),
                (ttk.Button(analysis_section_inner_frame, text="Run Optical Flow (Frame)", command=self.compute_optical_flow_frame, style="analysis.TButton"), 1),
            ]
        )

        # FIX
        strategy_input_entry = ttk.Entry(fix_section_inner_frame, textvariable=self.fix_strategy_variable, width=12)
        fix_period_entry = self.create_video_interlacing_validated_number_entry(
            fix_section_inner_frame,
            self.period_setting_variable,
            minimum_numeric_value=1,
            maximum_numeric_value=64,
            numeric_value_type=int,
            entry_width=6,
        )
        fix_band_entry = self.create_video_interlacing_validated_number_entry(
            fix_section_inner_frame,
            self.band_size_setting_variable,
            minimum_numeric_value=1,
            maximum_numeric_value=16,
            numeric_value_type=int,
            entry_width=6,
        )
        fix_offset_entry = self.create_video_interlacing_validated_number_entry(
            fix_section_inner_frame,
            self.temporal_offset_setting_variable,
            minimum_numeric_value=-4,
            maximum_numeric_value=4,
            numeric_value_type=int,
            entry_width=6,
        )
        fix_phase_entry = self.create_video_interlacing_validated_number_entry(
            fix_section_inner_frame,
            self.band_phase_setting_variable,
            minimum_numeric_value=0,
            maximum_numeric_value=63,
            numeric_value_type=int,
            entry_width=6,
        )
        for fix_numeric_entry in (fix_period_entry, fix_band_entry, fix_offset_entry, fix_phase_entry):
            fix_numeric_entry.bind("<Return>", lambda _event: self.read_current_frame_and_update_preview(), add="+")
            fix_numeric_entry.bind("<FocusOut>", lambda _event: self.read_current_frame_and_update_preview(), add="+")
        self.place_interlacing_widgets_in_grid(
            [
                (ttk.Label(fix_section_inner_frame, text="Strategy", style="Dark.TLabel"), 1),
                (strategy_input_entry, 1),
                (ttk.Label(fix_section_inner_frame, text="Period", style="Dark.TLabel"), 1),
                (fix_period_entry, 1),
                (ttk.Label(fix_section_inner_frame, text="Band", style="Dark.TLabel"), 1),
                (fix_band_entry, 1),
                (ttk.Label(fix_section_inner_frame, text="Offset", style="Dark.TLabel"), 1),
                (fix_offset_entry, 1),
                (ttk.Label(fix_section_inner_frame, text="Phase", style="Dark.TLabel"), 1),
                (fix_phase_entry, 1),
                (ttk.Button(fix_section_inner_frame, text="Apply Fix (Frame)", command=self.apply_fix_current_frame, style="analysis.TButton"), 1),
            ]
        )

        # EXPORT
        self.place_interlacing_widgets_in_grid(
            [
                (ttk.Button(export_section_inner_frame, text="Set Output Folder", command=self.set_output_folder, style="transport.TButton"), 1),
                (ttk.Button(export_section_inner_frame, text="Export Fixed Video", command=self.export_fixed_video, style="transport.TButton"), 1),
            ]
        )

        # BATCH (ALL FRAMES)
        self.place_interlacing_widgets_in_grid(
            [
                (ttk.Button(batch_section_inner_frame, text="Analyze All", command=self.analyze_all_frames, style="analysis.TButton"), 1),
                (ttk.Button(batch_section_inner_frame, text="Run Optical Flow (All)", command=self.compute_optical_flow_all, style="analysis.TButton"), 1),
                (ttk.Button(batch_section_inner_frame, text="Apply Fix (All)", command=self.apply_fix_all_frames, style="analysis.TButton"), 1),
            ]
        )

        # LOGS
        processing_log_input_frame = ttk.Frame(logs_section_inner_frame, style="Dark.TFrame")
        processing_log_input_frame.pack(fill=tk.BOTH, expand=True)
        self.processing_log_text = tk.Text(
            processing_log_input_frame,
            height=10,
            bg=VIDEO_INTERLACING_FIX_INPUT_FIELD_BG_COLOR,
            fg=VIDEO_INTERLACING_FIX_INPUT_FIELD_FG_COLOR,
            insertbackground=VIDEO_INTERLACING_FIX_INPUT_FIELD_FG_COLOR,
            selectbackground=VIDEO_INTERLACING_FIX_INPUT_SELECT_BG_COLOR,
            selectforeground=VIDEO_INTERLACING_FIX_INPUT_FIELD_FG_COLOR,
        )
        processing_log_scrollbar = ttk.Scrollbar(
            processing_log_input_frame,
            orient=tk.VERTICAL,
            command=self.processing_log_text.yview,
        )
        self.processing_log_text.configure(yscrollcommand=processing_log_scrollbar.set)
        self.processing_log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        processing_log_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.interlacing_fix_root_window.after(33, self.update_video_playback_loop)

    @staticmethod
    def place_interlacing_widgets_in_grid(section_widget_entries, maximum_column_count=4):
        current_grid_row = 0
        current_grid_column = 0
        for section_widget, widget_column_span in section_widget_entries:
            section_widget.grid(row=current_grid_row, column=current_grid_column, padx=6, pady=2, sticky="w", columnspan=widget_column_span)
            current_grid_column += widget_column_span
            if current_grid_column >= maximum_column_count:
                current_grid_row += 1
                current_grid_column = 0
    #endregion

    #region PLAYBK
    def open_video_file(self):
        selected_video_file_path = filedialog.askopenfilename(
            title="Select Video",
            filetypes=[("Video", "*.mp4;*.mov;*.avi;*.mkv;*.webm"), ("All", "*.*")],
        )
        if not selected_video_file_path:
            return
        if self.video_reader:
            self.video_reader.release()
        self.video_reader = VideoInterlacingVideoReader(selected_video_file_path)
        self.video_file_path = selected_video_file_path
        self.current_frame_index = 0
        self.output_directory_path = os.path.join(os.path.dirname(selected_video_file_path), "interlace_fix")
        os.makedirs(self.output_directory_path, exist_ok=True)
        print(
            f"[VIDEO] Opened: {selected_video_file_path} ({self.video_reader.frame_width}x{self.video_reader.frame_height} @ "
            f"{self.video_reader.frames_per_second:.2f} fps, {self.video_reader.frame_count} frames)"
        )
        print(f"[OUT] Output folder: {self.output_directory_path}")
        self.read_current_frame_and_update_preview()

    def start_video_playback(self):
        if not self.video_reader:
            print("[WARN] Open a video first.")
            return
        self.video_playback_active = True
        print("[PLAY] Playing")

    def pause_video_playback(self):
        self.video_playback_active = False
        print("[PLAY] Paused")

    def show_next_frame(self):
        if not self.video_reader:
            return
        self.current_frame_index = min(self.current_frame_index + 1, self.video_reader.frame_count - 1)
        self.read_current_frame_and_update_preview()

    def show_previous_frame(self):
        if not self.video_reader:
            return
        self.current_frame_index = max(self.current_frame_index - 1, 0)
        self.read_current_frame_and_update_preview()

    def update_video_playback_loop(self):
        if self.video_playback_active and self.video_reader:
            self.current_frame_index = min(self.current_frame_index + 1, self.video_reader.frame_count - 1)
            self.read_current_frame_and_update_preview()
        playback_fps = self.video_reader.frames_per_second if self.video_reader else 30
        playback_interval_ms = int(1000 / max(playback_fps, 1))
        self.interlacing_fix_root_window.after(playback_interval_ms, self.update_video_playback_loop)

    def read_current_frame_and_update_preview(self):
        if not self.video_reader:
            return
        video_frame_array = self.video_reader.read_frame(self.current_frame_index)
        if video_frame_array is None:
            return
        self.current_frame_array = video_frame_array
        normalized_preview_mode = (self.preview_mode_variable.get() or "SOURCE").upper()
        if normalized_preview_mode == "SOURCE":
            preview_frame_array = video_frame_array
        elif normalized_preview_mode == "FLOW":
            preview_frame_array = self.visualize_flow_for_current_frame()
        elif normalized_preview_mode == "FIXED":
            preview_frame_array = self.preview_fixed_current_frame()
        else:
            preview_frame_array = video_frame_array
        self.show_frame_in_preview(preview_frame_array)

    def show_frame_in_preview(self, video_frame_bgr: np.ndarray):
        frame_height, frame_width = video_frame_bgr.shape[:2]
        # Optional band overlay
        preview_frame_array = video_frame_bgr
        if bool(self.show_band_overlay_variable.get()):
            overlay_period, overlay_band_size = self.get_current_period_band()
            if overlay_period > 0 and overlay_band_size > 0:
                band_overlay_mask = self.compute_band_overlay_mask(frame_height, frame_width, overlay_period, overlay_band_size)
                colored_overlay_frame = preview_frame_array.copy()
                colored_overlay_frame[band_overlay_mask] = (0, 0, 255)
                preview_frame_array = cv2.addWeighted(preview_frame_array, 0.7, colored_overlay_frame, 0.3, 0)
        display_scale_value = max(
            1e-6,
            self.read_float_input_value(
                self.display_scale_variable,
                default_numeric_value=0.5,
                minimum_numeric_value=0.25,
                maximum_numeric_value=2.0,
            ),
        )
        display_frame_width = max(1, int(frame_width * display_scale_value))
        display_frame_height = max(1, int(frame_height * display_scale_value))
        resized_preview_frame = cv2.resize(preview_frame_array, (display_frame_width, display_frame_height), interpolation=cv2.INTER_AREA)
        preview_rgb_frame = cv2.cvtColor(resized_preview_frame, cv2.COLOR_BGR2RGB)
        video_preview_photo_image = ImageTk.PhotoImage(Image.fromarray(preview_rgb_frame))
        self.video_preview_label.configure(image=video_preview_photo_image)
        self.video_preview_label.image = video_preview_photo_image

    def set_interlacing_preview_mode(self, preview_mode: str):
        normalized_preview_mode = (preview_mode or "SOURCE").upper()
        if normalized_preview_mode not in ("SOURCE", "FLOW", "FIXED"):
            normalized_preview_mode = "SOURCE"
        self.preview_mode_variable.set(normalized_preview_mode)
        self.read_current_frame_and_update_preview()

    def jump_to_frame_number_entry(self, _entry_event=None):
        if not self.video_reader:
            return
        frame_number_text = self.frame_number_entry_variable.get().strip()
        try:
            frame_number_value = int(float(frame_number_text))
        except Exception:
            # reset to current
            self.frame_number_entry_variable.set(str(self.current_frame_index + 1))
            return
        target_frame_index = max(1, frame_number_value) - 1
        target_frame_index = min(target_frame_index, max(0, self.video_reader.frame_count - 1))
        if target_frame_index != self.current_frame_index:
            self.current_frame_index = target_frame_index
            self.read_current_frame_and_update_preview()
    #endregion

    #region ANALYZ
    def extract_video_frames(self):
        if not self.video_reader:
            print("[WARN] Open a video first.")
            return
        extracted_frames_directory = os.path.join(self.output_directory_path or os.path.dirname(self.video_file_path), "frames")
        os.makedirs(extracted_frames_directory, exist_ok=True)
        print(f"[EXTRACT] Saving frames to: {extracted_frames_directory}")
        for video_frame_index in range(self.video_reader.frame_count):
            video_frame_array = self.video_reader.read_frame(video_frame_index)
            if video_frame_array is None:
                continue
            cv2.imwrite(os.path.join(extracted_frames_directory, f"frame_{video_frame_index:06d}.png"), video_frame_array)
            if video_frame_index % 50 == 0:
                print(f"  saved {video_frame_index}/{self.video_reader.frame_count}")
        print("[EXTRACT] Done.")

    def analyze_current_frame(self):
        if self.current_frame_array is None:
            print("[WARN] No frame.")
            return
        combing_score = compute_interlacing_combing_score(self.current_frame_array)
        vertical_edge_score = compute_interlacing_vertical_edge_score(self.current_frame_array)
        detected_period, detected_band_size, detected_phase, suggested_offset = detect_interlacing_row_offset_pattern(self.current_frame_array)
        frame_analysis_result = VideoInterlaceAnalysis(
            frame_index=self.current_frame_index,
            combing_score=combing_score,
            vertical_edge_score=vertical_edge_score,
            suspected_period=detected_period,
            suspected_band_size=detected_band_size,
            suggested_offset=suggested_offset,
            band_phase=detected_phase,
        )
        self.interlacing_analysis_cache[self.current_frame_index] = frame_analysis_result
        print(
            f"[ANALYZE] Frame {self.current_frame_index}: comb={combing_score:.4f}, vEdge={vertical_edge_score:.4f}, "
            f"period={detected_period}, band={detected_band_size}, sugOffset={suggested_offset}"
        )
        self.save_interlacing_analysis_cache()

    def compute_optical_flow_frame(self):
        if self.current_frame_array is None:
            print("[WARN] No frame.")
            return
        # Trigger computation and show visualization
        optical_flow_visualization = self.visualize_flow_for_current_frame(save_visualization=True)
        self.show_frame_in_preview(optical_flow_visualization)

    def analyze_all_frames(self):
        if not self.video_reader:
            print("[WARN] Open a video first.")
            return
        analysis_start_time = time.time()
        for video_frame_index in range(self.video_reader.frame_count):
            video_frame_array = self.video_reader.read_frame(video_frame_index)
            if video_frame_array is None:
                continue
            combing_score = compute_interlacing_combing_score(video_frame_array)
            vertical_edge_score = compute_interlacing_vertical_edge_score(video_frame_array)
            detected_period, detected_band_size, detected_phase, suggested_offset = detect_interlacing_row_offset_pattern(video_frame_array)
            self.interlacing_analysis_cache[video_frame_index] = VideoInterlaceAnalysis(
                video_frame_index,
                combing_score,
                vertical_edge_score,
                detected_period,
                detected_band_size,
                suggested_offset,
                detected_phase,
            )
            if video_frame_index % 50 == 0:
                print(f"  analyzed {video_frame_index}/{self.video_reader.frame_count}")
        self.save_interlacing_analysis_cache()
        print(f"[ANALYZE] Done in {time.time() - analysis_start_time:.2f}s. Cached {len(self.interlacing_analysis_cache)} frames.")

    def compute_optical_flow_all(self):
        if not self.video_reader:
            print("[WARN] Open a video first.")
            return
        optical_flow_directory = os.path.join(self.output_directory_path or os.path.dirname(self.video_file_path), "flow")
        os.makedirs(optical_flow_directory, exist_ok=True)
        print(f"[FLOW] Computing optical flow into: {optical_flow_directory}")
        previous_video_frame = None
        previous_video_frame_index = -1
        optical_flow_start_time = time.time()
        for video_frame_index in range(self.video_reader.frame_count):
            current_video_frame = self.video_reader.read_frame(video_frame_index)
            if current_video_frame is None:
                continue
            if previous_video_frame is not None:
                previous_gray_frame = cv2.cvtColor(previous_video_frame, cv2.COLOR_BGR2GRAY)
                current_gray_frame = cv2.cvtColor(current_video_frame, cv2.COLOR_BGR2GRAY)
                try:
                    tvl1_optical_flow = cv2.optflow.DualTVL1OpticalFlow_create()
                    optical_flow_field = tvl1_optical_flow.calc(previous_gray_frame, current_gray_frame, None)
                except Exception:
                    optical_flow_field = cv2.calcOpticalFlowFarneback(previous_gray_frame, current_gray_frame, None, 0.5, 3, 15, 3, 5, 1.2, 0)
                # Save flow as 2-channel .npy
                np.save(
                    os.path.join(optical_flow_directory, f"flow_{previous_video_frame_index:06d}_to_{video_frame_index:06d}.npy"),
                    optical_flow_field,
                )
            previous_video_frame = current_video_frame
            previous_video_frame_index = video_frame_index
            if video_frame_index % 50 == 0:
                print(f"  flow {video_frame_index}/{self.video_reader.frame_count}")
        print(f"[FLOW] Done in {time.time() - optical_flow_start_time:.2f}s")

    def save_interlacing_analysis_cache(self):
        if not self.video_file_path:
            return
        analysis_cache_file_path = os.path.join(self.output_directory_path or os.path.dirname(self.video_file_path), "analysis.jsonl")
        with open(analysis_cache_file_path, "w", encoding="utf-8") as analysis_cache_file:
            for analysis_frame_index in sorted(self.interlacing_analysis_cache.keys()):
                frame_analysis_result = self.interlacing_analysis_cache[analysis_frame_index]
                analysis_cache_file.write(json.dumps(frame_analysis_result.__dict__) + "\n")
        print(f"[SAVE] Analysis saved: {analysis_cache_file_path}")
    #endregion

    #region PREVW
    def visualize_flow_for_current_frame(self, save_visualization: bool = False) -> np.ndarray:
        if self.current_frame_array is None:
            return np.zeros((480, 640, 3), dtype=np.uint8)
        previous_frame, next_frame = self.get_neighbor_frames(self.current_frame_index)
        # Prefer flow cur->next if available, else prev->cur
        optical_flow_source_frame, optical_flow_target_frame = (
            (self.current_frame_array, next_frame) if next_frame is not None else (previous_frame, self.current_frame_array)
        )
        if optical_flow_source_frame is None or optical_flow_target_frame is None:
            return self.current_frame_array
        source_gray_frame = cv2.cvtColor(optical_flow_source_frame, cv2.COLOR_BGR2GRAY)
        target_gray_frame = cv2.cvtColor(optical_flow_target_frame, cv2.COLOR_BGR2GRAY)
        try:
            tvl1_optical_flow = cv2.optflow.DualTVL1OpticalFlow_create()
            optical_flow_field = tvl1_optical_flow.calc(source_gray_frame, target_gray_frame, None)
        except Exception:
            optical_flow_field = cv2.calcOpticalFlowFarneback(source_gray_frame, target_gray_frame, None, 0.5, 3, 15, 3, 5, 1.2, 0)
        # HSV visualization
        optical_flow_magnitude, optical_flow_angle = cv2.cartToPolar(optical_flow_field[..., 0], optical_flow_field[..., 1])
        optical_flow_hsv_image = np.zeros_like(optical_flow_source_frame)
        optical_flow_hsv_image[..., 1] = 255
        optical_flow_hsv_image[..., 0] = (optical_flow_angle * 180 / np.pi / 2).astype(np.uint8)
        normalized_flow_magnitude = np.clip(
            (optical_flow_magnitude / (np.percentile(optical_flow_magnitude, 95) + 1e-6)) * 255.0,
            0,
            255,
        ).astype(np.uint8)
        optical_flow_hsv_image[..., 2] = normalized_flow_magnitude
        optical_flow_visualization = cv2.cvtColor(optical_flow_hsv_image, cv2.COLOR_HSV2BGR)
        if save_visualization and (self.output_directory_path is not None):
            optical_flow_visualization_path = os.path.join(self.output_directory_path, f"flow_vis_{self.current_frame_index:06d}.png")
            try:
                cv2.imwrite(optical_flow_visualization_path, optical_flow_visualization)
                print(f"[FLOW] Saved flow vis: {optical_flow_visualization_path}")
            except Exception as optical_flow_save_error:
                print(f"[FLOW] Save flow vis failed: {optical_flow_save_error}")
        return optical_flow_visualization

    def preview_fixed_current_frame(self) -> np.ndarray:
        # Compute fixed version of current frame without saving
        if self.current_frame_array is None:
            return np.zeros((480, 640, 3), dtype=np.uint8)
        correction_strategy = self.fix_strategy_variable.get().strip().lower()
        previous_frame, next_frame = self.get_neighbor_frames(self.current_frame_index)
        if correction_strategy == "bob":
            return apply_video_interlacing_bob_deinterlace(self.current_frame_array, field_mode="even")
        if correction_strategy == "mci":
            return apply_video_interlacing_motion_compensated_deinterlace(previous_frame, self.current_frame_array, next_frame)
        if correction_strategy == "weave_even":
            return self.apply_video_interlacing_weave_deinterlace(previous_frame, self.current_frame_array, next_frame, dominant_field="even")
        if correction_strategy == "weave_odd":
            return self.apply_video_interlacing_weave_deinterlace(previous_frame, self.current_frame_array, next_frame, dominant_field="odd")
        if correction_strategy == "yadif":
            return self.apply_video_interlacing_yadif_lite_deinterlace(previous_frame, self.current_frame_array, next_frame)
        # Determine params (manual overrides by default)
        if bool(self.use_analysis_parameters_variable.get()) and (self.current_frame_index in self.interlacing_analysis_cache):
            current_frame_analysis = self.interlacing_analysis_cache[self.current_frame_index]
            row_pattern_period = current_frame_analysis.suspected_period
            row_band_size = current_frame_analysis.suspected_band_size
            temporal_offset = current_frame_analysis.suggested_offset
            band_phase = current_frame_analysis.band_phase
        else:
            row_pattern_period = self.read_integer_input_value(self.period_setting_variable, 10, 1, 64)
            row_band_size = self.read_integer_input_value(self.band_size_setting_variable, 2, 1, 16)
            temporal_offset = self.read_integer_input_value(self.temporal_offset_setting_variable, 1, -4, 4)
            band_phase = self.read_integer_input_value(self.band_phase_setting_variable, 0, 0, 63)
        # If offset==0 and strategy is replace, return original (no-op)
        if temporal_offset == 0 and correction_strategy == "replace":
            return self.current_frame_array.copy()
        neighbor_frame = previous_frame if temporal_offset < 0 else next_frame
        return apply_interlacing_row_offset_fix(
            self.current_frame_array,
            neighbor_frame,
            row_pattern_period,
            row_band_size,
            temporal_offset,
            band_phase,
            correction_strategy=("replace" if correction_strategy not in ("shift", "inpaint") else correction_strategy),
        )
    #endregion

    #region FIX
    def get_neighbor_frames(self, video_frame_index: int) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
        previous_frame = self.video_reader.read_frame(video_frame_index - 1) if (self.video_reader and video_frame_index - 1 >= 0) else None
        next_frame = self.video_reader.read_frame(video_frame_index + 1) if (
            self.video_reader and video_frame_index + 1 < (self.video_reader.frame_count if self.video_reader else 0)
        ) else None
        return previous_frame, next_frame

    def apply_fix_current_frame(self):
        if self.current_frame_array is None:
            print("[WARN] No frame.")
            return
        correction_strategy = self.fix_strategy_variable.get().strip().lower()
        previous_frame, next_frame = self.get_neighbor_frames(self.current_frame_index)
        fixed_frame_array = None
        if correction_strategy == "bob":
            fixed_frame_array = apply_video_interlacing_bob_deinterlace(self.current_frame_array, field_mode="even")
        elif correction_strategy == "mci":
            fixed_frame_array = apply_video_interlacing_motion_compensated_deinterlace(previous_frame, self.current_frame_array, next_frame)
        elif correction_strategy == "weave_even":
            fixed_frame_array = self.apply_video_interlacing_weave_deinterlace(previous_frame, self.current_frame_array, next_frame, dominant_field="even")
        elif correction_strategy == "weave_odd":
            fixed_frame_array = self.apply_video_interlacing_weave_deinterlace(previous_frame, self.current_frame_array, next_frame, dominant_field="odd")
        elif correction_strategy == "yadif":
            fixed_frame_array = self.apply_video_interlacing_yadif_lite_deinterlace(previous_frame, self.current_frame_array, next_frame)
        else:
            # Row-offset based
            if bool(self.use_analysis_parameters_variable.get()) and (self.current_frame_index in self.interlacing_analysis_cache):
                current_frame_analysis = self.interlacing_analysis_cache[self.current_frame_index]
                row_pattern_period = current_frame_analysis.suspected_period
                row_band_size = current_frame_analysis.suspected_band_size
                temporal_offset = current_frame_analysis.suggested_offset
                band_phase = current_frame_analysis.band_phase
            else:
                row_pattern_period = self.read_integer_input_value(self.period_setting_variable, 10, 1, 64)
                row_band_size = self.read_integer_input_value(self.band_size_setting_variable, 2, 1, 16)
                temporal_offset = self.read_integer_input_value(self.temporal_offset_setting_variable, 1, -4, 4)
                band_phase = self.read_integer_input_value(self.band_phase_setting_variable, 0, 0, 63)
            if temporal_offset == 0 and correction_strategy == "replace":
                fixed_frame_array = self.current_frame_array.copy()
                self.show_frame_in_preview(fixed_frame_array)
                if self.save_intermediates_variable.get() and self.output_directory_path:
                    fixed_frame_output_path = os.path.join(self.output_directory_path, f"fixed_frame_{self.current_frame_index:06d}.png")
                    cv2.imwrite(fixed_frame_output_path, fixed_frame_array)
                    print(f"[FIX] Saved {fixed_frame_output_path}")
                return
            neighbor_frame = previous_frame if temporal_offset < 0 else next_frame
            fixed_frame_array = apply_interlacing_row_offset_fix(
                self.current_frame_array,
                neighbor_frame,
                row_pattern_period,
                row_band_size,
                temporal_offset,
                band_phase,
                correction_strategy=("replace" if correction_strategy not in ("shift", "inpaint") else correction_strategy),
            )
        self.show_frame_in_preview(fixed_frame_array)
        if self.save_intermediates_variable.get() and self.output_directory_path:
            fixed_frame_output_path = os.path.join(self.output_directory_path, f"fixed_frame_{self.current_frame_index:06d}.png")
            cv2.imwrite(fixed_frame_output_path, fixed_frame_array)
            print(f"[FIX] Saved {fixed_frame_output_path}")
    #endregion

    #region ALGO
    def get_current_period_band(self) -> Tuple[int, int]:
        # For overlay, honor manual entries unless user explicitly asks to use analysis params
        if bool(self.use_analysis_parameters_variable.get()) and (self.current_frame_index in self.interlacing_analysis_cache):
            current_frame_analysis = self.interlacing_analysis_cache[self.current_frame_index]
            overlay_period, overlay_band_size = current_frame_analysis.suspected_period, current_frame_analysis.suspected_band_size
        else:
            overlay_period = self.read_integer_input_value(self.period_setting_variable, 10, 1, 64)
            overlay_band_size = self.read_integer_input_value(self.band_size_setting_variable, 2, 1, 16)
        return max(0, overlay_period), max(0, overlay_band_size)

    def compute_band_overlay_mask(self, frame_height: int, frame_width: int, row_pattern_period: int, row_band_size: int) -> np.ndarray:
        if bool(self.use_analysis_parameters_variable.get()) and (self.current_frame_index in self.interlacing_analysis_cache):
            overlay_band_phase = int(self.interlacing_analysis_cache[self.current_frame_index].band_phase)
        else:
            overlay_band_phase = self.read_integer_input_value(self.band_phase_setting_variable, 0, 0, 63)
        overlay_rows = np.zeros(frame_height, dtype=bool)
        for band_start_row in range(overlay_band_phase, frame_height, row_pattern_period):
            overlay_rows[band_start_row:band_start_row + row_band_size] = True
        band_overlay_mask = np.repeat(overlay_rows[:, None], frame_width, axis=1)
        return band_overlay_mask

    def ensure_interlacing_log_text(self) -> tk.Text:
        # Ensure log text exists before wiring OutputMultiplexer
        if not hasattr(self, "processing_log_text") or self.processing_log_text is None:
            # Create a minimal hidden text widget if needed (should not happen in normal flow)
            self.processing_log_text = tk.Text(self.interlacing_fix_root_window, height=1, width=1)
        return self.processing_log_text

    def spatially_interpolate_interlacing_line(self, video_frame_bgr: np.ndarray, target_row_index: int) -> np.ndarray:
        """Interpolate a single row y using its neighbors within the same frame."""
        frame_height, frame_width = video_frame_bgr.shape[:2]
        upper_neighbor_row = max(0, target_row_index - 1)
        lower_neighbor_row = min(frame_height - 1, target_row_index + 1)
        return (
            (video_frame_bgr[upper_neighbor_row, :, :].astype(np.uint16) + video_frame_bgr[lower_neighbor_row, :, :].astype(np.uint16)) // 2
        ).astype(np.uint8)

    def apply_video_interlacing_weave_deinterlace(
        self,
        previous_frame_bgr: Optional[np.ndarray],
        current_frame_bgr: np.ndarray,
        next_frame_bgr: Optional[np.ndarray],
        dominant_field: str = "even",
    ) -> np.ndarray:
        """
        Lightweight weave-style: trust dominant field in current frame, reconstruct the other field
        using temporal neighbors if available, else spatial interpolation.
        dominant: 'even' -> keep rows 0,2,4... from current; fill odd rows.
                  'odd'  -> keep rows 1,3,5... from current; fill even rows.
        """
        frame_height, frame_width = current_frame_bgr.shape[:2]
        deinterlaced_frame = current_frame_bgr.copy()
        fill_even_rows = (dominant_field == "odd")
        for target_row_index in range(0, frame_height):
            if (target_row_index % 2 == 0 and fill_even_rows) or (target_row_index % 2 == 1 and not fill_even_rows):
                # reconstruct row y
                if previous_frame_bgr is not None and next_frame_bgr is not None:
                    # temporal average for stability
                    deinterlaced_frame[target_row_index, :, :] = (
                        (previous_frame_bgr[target_row_index, :, :].astype(np.uint16) + next_frame_bgr[target_row_index, :, :].astype(np.uint16)) // 2
                    ).astype(np.uint8)
                elif previous_frame_bgr is not None:
                    deinterlaced_frame[target_row_index, :, :] = previous_frame_bgr[target_row_index, :, :]
                elif next_frame_bgr is not None:
                    deinterlaced_frame[target_row_index, :, :] = next_frame_bgr[target_row_index, :, :]
                else:
                    deinterlaced_frame[target_row_index, :, :] = self.spatially_interpolate_interlacing_line(current_frame_bgr, target_row_index)
        return deinterlaced_frame

    def apply_video_interlacing_yadif_lite_deinterlace(
        self,
        previous_frame_bgr: Optional[np.ndarray],
        current_frame_bgr: np.ndarray,
        next_frame_bgr: Optional[np.ndarray],
    ) -> np.ndarray:
        """
        Very simplified YADIF-like approach:
        - For each row that belongs to the 'missing' field (assume odd rows), choose between
          spatial interpolation and temporal interpolation based on motion consistency.
        - Motion consistency is approximated by comparing absolute differences between prev/next and current.
        This is a heuristic and meant for fast visual feedback, not full YADIF parity/phased logic.
        """
        frame_height, frame_width = current_frame_bgr.shape[:2]
        deinterlaced_frame = current_frame_bgr.copy()
        current_gray_frame = cv2.cvtColor(current_frame_bgr, cv2.COLOR_BGR2GRAY)
        previous_gray_frame = cv2.cvtColor(previous_frame_bgr, cv2.COLOR_BGR2GRAY) if previous_frame_bgr is not None else None
        next_gray_frame = cv2.cvtColor(next_frame_bgr, cv2.COLOR_BGR2GRAY) if next_frame_bgr is not None else None
        # Assume we reconstruct odd rows
        for target_row_index in range(1, frame_height, 2):
            # Temporal candidates
            temporal_candidate_accepted = False
            if previous_gray_frame is not None and next_gray_frame is not None:
                previous_row_difference = cv2.absdiff(previous_gray_frame[target_row_index, :], current_gray_frame[target_row_index, :]).astype(np.int16)
                next_row_difference = cv2.absdiff(next_gray_frame[target_row_index, :], current_gray_frame[target_row_index, :]).astype(np.int16)
                temporal_motion_score = np.mean(np.minimum(previous_row_difference, next_row_difference))
                # Low motion -> prefer temporal median/average
                if temporal_motion_score < 6.0:
                    temporal_candidate_accepted = True
                    # Use temporal median across BGR
                    deinterlaced_frame[target_row_index, :, :] = np.median(
                        np.stack(
                            [
                                previous_frame_bgr[target_row_index, :, :],
                                current_frame_bgr[target_row_index, :, :],
                                next_frame_bgr[target_row_index, :, :],
                            ],
                            axis=0,
                        ),
                        axis=0,
                    ).astype(np.uint8)
            if not temporal_candidate_accepted:
                deinterlaced_frame[target_row_index, :, :] = self.spatially_interpolate_interlacing_line(current_frame_bgr, target_row_index)
        return deinterlaced_frame
    #endregion

    #region BATCH
    def apply_fix_all_frames(self):
        if not self.video_reader:
            print("[WARN] Open a video first.")
            return
        os.makedirs(self.output_directory_path or os.path.dirname(self.video_file_path), exist_ok=True)
        fixed_frames_directory = os.path.join(self.output_directory_path, "fixed")
        os.makedirs(fixed_frames_directory, exist_ok=True)
        correction_strategy = self.fix_strategy_variable.get().strip().lower()
        batch_fix_start_time = time.time()
        for video_frame_index in range(self.video_reader.frame_count):
            current_video_frame = self.video_reader.read_frame(video_frame_index)
            if current_video_frame is None:
                continue
            previous_frame, next_frame = self.get_neighbor_frames(video_frame_index)
            if correction_strategy == "bob":
                fixed_frame_array = apply_video_interlacing_bob_deinterlace(current_video_frame, field_mode="even")
            elif correction_strategy == "mci":
                fixed_frame_array = apply_video_interlacing_motion_compensated_deinterlace(previous_frame, current_video_frame, next_frame)
            else:
                frame_analysis_result = self.interlacing_analysis_cache.get(video_frame_index)
                if frame_analysis_result is None:
                    row_pattern_period = self.read_integer_input_value(self.period_setting_variable, 10, 1, 64)
                    row_band_size = self.read_integer_input_value(self.band_size_setting_variable, 2, 1, 16)
                    temporal_offset = self.read_integer_input_value(self.temporal_offset_setting_variable, 1, -4, 4)
                else:
                    row_pattern_period = frame_analysis_result.suspected_period
                    row_band_size = frame_analysis_result.suspected_band_size
                    temporal_offset = frame_analysis_result.suggested_offset
                neighbor_frame = previous_frame if temporal_offset < 0 else next_frame
                fixed_frame_array = apply_interlacing_row_offset_fix(
                    current_video_frame,
                    neighbor_frame,
                    row_pattern_period,
                    row_band_size,
                    temporal_offset,
                    correction_strategy=("replace" if correction_strategy not in ("shift", "inpaint") else correction_strategy),
                )
            cv2.imwrite(os.path.join(fixed_frames_directory, f"frame_{video_frame_index:06d}.png"), fixed_frame_array)
            if video_frame_index % 50 == 0:
                print(f"  fixed {video_frame_index}/{self.video_reader.frame_count}")
        print(f"[FIX] Done in {time.time() - batch_fix_start_time:.2f}s. Saved to {fixed_frames_directory}")
    #endregion

    #region EXPORT
    def set_output_folder(self):
        selected_output_folder = filedialog.askdirectory(title="Select Output Folder")
        if not selected_output_folder:
            return
        self.output_directory_path = selected_output_folder
        print(f"[OUT] Output folder set to: {self.output_directory_path}")

    def export_fixed_video(self):
        if not self.video_reader:
            print("[WARN] Open a video first.")
            return
        fixed_frames_directory = os.path.join(self.output_directory_path or os.path.dirname(self.video_file_path), "fixed")
        fixed_frame_paths = sorted(glob.glob(os.path.join(fixed_frames_directory, "frame_*.png")))
        if not fixed_frame_paths:
            print(f"[EXPORT] No fixed frames found in {fixed_frames_directory}. Run 'Apply Fix (All)' first.")
            return
        fixed_video_output_path = filedialog.asksaveasfilename(
            title="Save Fixed Video As",
            defaultextension=".mp4",
            filetypes=[("MP4", "*.mp4"), ("All", "*.*")],
        )
        if not fixed_video_output_path:
            return
        # Use same resolution as video
        output_frame_width, output_frame_height = self.video_reader.frame_width, self.video_reader.frame_height
        video_writer_fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        fixed_video_writer = cv2.VideoWriter(
            fixed_video_output_path,
            video_writer_fourcc,
            self.video_reader.frames_per_second,
            (output_frame_width, output_frame_height),
        )
        for fixed_frame_index, fixed_frame_path in enumerate(fixed_frame_paths):
            fixed_frame_image = cv2.imread(fixed_frame_path, cv2.IMREAD_COLOR)
            if fixed_frame_image is None:
                continue
            if fixed_frame_image.shape[1] != output_frame_width or fixed_frame_image.shape[0] != output_frame_height:
                fixed_frame_image = cv2.resize(fixed_frame_image, (output_frame_width, output_frame_height), interpolation=cv2.INTER_AREA)
            fixed_video_writer.write(fixed_frame_image)
            if fixed_frame_index % 50 == 0:
                print(f"  wrote {fixed_frame_index}/{len(fixed_frame_paths)}")
        fixed_video_writer.release()
        print(f"[EXPORT] Wrote: {fixed_video_output_path}")
    #endregion

    #region HELPERS
    @staticmethod
    def create_video_interlacing_state_toggle(parent_widget, toggle_label_text, toggle_boolean_variable, toggle_command=None):
        """Create a red/green checkbox face whose color is synchronized by the variable trace."""
        def synchronize_toggle_color(*_trace_args):
            try:
                toggle_is_enabled = bool(toggle_boolean_variable.get())
            except (tk.TclError, TypeError, ValueError):
                toggle_is_enabled = False
            toggle_background_color = (
                VIDEO_INTERLACING_FIX_TOGGLE_ON_BG_COLOR
                if toggle_is_enabled
                else VIDEO_INTERLACING_FIX_TOGGLE_OFF_BG_COLOR
            )
            toggle_active_background_color = (
                VIDEO_INTERLACING_FIX_TOGGLE_ON_ACTIVE_BG_COLOR
                if toggle_is_enabled
                else VIDEO_INTERLACING_FIX_TOGGLE_OFF_ACTIVE_BG_COLOR
            )
            state_toggle_button.configure(
                bg=toggle_background_color,
                activebackground=toggle_active_background_color,
                fg=VIDEO_INTERLACING_FIX_TOGGLE_TEXT_COLOR,
                activeforeground=VIDEO_INTERLACING_FIX_TOGGLE_TEXT_COLOR,
                selectcolor=toggle_background_color,
            )

        state_toggle_button = tk.Checkbutton(
            parent_widget,
            text=toggle_label_text,
            variable=toggle_boolean_variable,
            command=toggle_command,
            indicatoron=False,
            bd=0,
            relief=tk.FLAT,
            overrelief=tk.FLAT,
            offrelief=tk.FLAT,
            padx=8,
            pady=2,
            cursor="hand2",
        )
        toggle_boolean_variable.trace_add("write", synchronize_toggle_color)
        synchronize_toggle_color()
        return state_toggle_button

    @staticmethod
    def create_video_interlacing_validated_number_entry(
        parent_widget,
        numeric_variable,
        minimum_numeric_value,
        maximum_numeric_value,
        numeric_value_type,
        entry_width=7,
    ):
        """Create a validated numeric input that commits on Return/focus-out and clamps out-of-range values."""
        def clamp_numeric_value(numeric_value):
            return min(max(numeric_value, minimum_numeric_value), maximum_numeric_value)

        try:
            initial_numeric_value = clamp_numeric_value(numeric_value_type(numeric_variable.get()))
        except (TypeError, ValueError, tk.TclError):
            initial_numeric_value = minimum_numeric_value

        last_valid_numeric_value = [initial_numeric_value]
        numeric_variable.set(initial_numeric_value)
        numeric_input_entry = ttk.Entry(parent_widget, textvariable=numeric_variable, width=entry_width)

        def sync_last_valid_numeric_value(*_trace_args):
            try:
                traced_numeric_value = numeric_value_type(str(numeric_variable.get()).strip())
            except (TypeError, ValueError, tk.TclError):
                return
            if minimum_numeric_value <= traced_numeric_value <= maximum_numeric_value:
                last_valid_numeric_value[0] = traced_numeric_value

        def commit_numeric_input(*_event_args):
            try:
                committed_numeric_value = numeric_value_type(str(numeric_variable.get()).strip())
            except (TypeError, ValueError, tk.TclError):
                numeric_variable.set(last_valid_numeric_value[0])
                return
            committed_numeric_value = clamp_numeric_value(committed_numeric_value)
            last_valid_numeric_value[0] = committed_numeric_value
            numeric_variable.set(committed_numeric_value)

        numeric_variable.trace_add("write", sync_last_valid_numeric_value)
        numeric_input_entry.bind("<Return>", commit_numeric_input)
        numeric_input_entry.bind("<FocusOut>", commit_numeric_input)
        return numeric_input_entry

    @staticmethod
    def read_integer_input_value(integer_variable, default_numeric_value, minimum_numeric_value, maximum_numeric_value):
        try:
            integer_input_value = int(integer_variable.get())
        except (TypeError, ValueError, tk.TclError):
            return default_numeric_value
        return max(minimum_numeric_value, min(maximum_numeric_value, integer_input_value))

    @staticmethod
    def read_float_input_value(float_variable, default_numeric_value, minimum_numeric_value, maximum_numeric_value):
        try:
            float_input_value = float(float_variable.get())
        except (TypeError, ValueError, tk.TclError):
            return default_numeric_value
        return max(minimum_numeric_value, min(maximum_numeric_value, float_input_value))
    #endregion
#endregion


#region ENTRY
def run_video_interlacing_fix():
    interlacing_fix_root_window = tk.Tk()
    VideoInterlacingFixApp(interlacing_fix_root_window)
    interlacing_fix_root_window.configure(bg=VIDEO_INTERLACING_FIX_WINDOW_BG_COLOR)
    interlacing_fix_root_window.mainloop()


if __name__ == "__main__":
    run_video_interlacing_fix()
#endregion
