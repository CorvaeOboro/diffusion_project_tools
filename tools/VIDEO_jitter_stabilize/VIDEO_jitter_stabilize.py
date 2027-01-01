"""
VIDEO jitter stabilize

Frontmatter / Goal:
- Targeted stabilization for short, repeated jitter bursts (e.g., Ultima Online rubberband when server snaps player back while spellcasting).
- We do NOT perform full-sequence stabilization; instead we detect only bad frames that jitter and apply per-frame translation fixes relative to nearby good frames.
- Modular technique-based approach:
  - Analyze motion per frame (global translation) using phase correlation.
  - Detect jitter events by comparing per-frame motion to local median and sign flips.
  - Mark frames as good (skip) or bad (fix candidates). Manual overrides allowed.
  - Stabilize only bad frames by offsetting them to match the local stable reference.

Usage outline:
1) Open Video
2) Compute Motion (builds dx/dy/mag per frame)
3) Detect Jitter (marks bad frames; you can mark good frames manually too)
4) Stabilize Uncached (only bad frames, produces stabilized PNGs)
5) Export Stabilized Video (uses cached stabilized frames where available; good frames use original)

STATUS:: untested
VERSION:: 20270101
DESCRIPTIONSHORT:: Targeted video jitter detection and per-frame stabilization with motion analysis, frame tagging, cached stabilized frames, and export.
DESCRIPTIONLONG:: Dark-mode Tkinter utility for detecting short repeated jitter bursts in gameplay or other video footage. It computes per-frame phase-correlation motion, flags bad jitter frames against local motion statistics, supports manual good-frame overrides, stabilizes only uncached bad frames into a per-video cache, previews source, motion, or stabilized frames, and exports a final video that mixes stabilized frames with untouched source frames.
NAMESHORT:: Jitter Stabilize
NAMELONG:: VIDEO Jitter Stabilize
"""

#region IMPORT
import json
import math
import os
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Dict, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageTk
#endregion


#region CONST
VIDEO_JITTER_STABILIZE_WINDOW_BG_COLOR = "#0b0b0b"
VIDEO_JITTER_STABILIZE_PANEL_BG_COLOR = "#1a1a1a"
VIDEO_JITTER_STABILIZE_INPUT_FIELD_BG_COLOR = "#000000"
VIDEO_JITTER_STABILIZE_INPUT_FIELD_FG_COLOR = "#d3d3d3"
VIDEO_JITTER_STABILIZE_INPUT_SELECT_BG_COLOR = "#3a5070"
VIDEO_JITTER_STABILIZE_STATIC_LABEL_FG_COLOR = "#b8b8b8"
VIDEO_JITTER_STABILIZE_BUTTON_FG_COLOR = "#e8e8e8"
VIDEO_JITTER_STABILIZE_RADIO_TEXT_COLOR = "#7cc4ff"
VIDEO_JITTER_STABILIZE_TOGGLE_TEXT_COLOR = "#7cc4ff"
VIDEO_JITTER_STABILIZE_TOGGLE_ON_BG_COLOR = "#2e7d42"
VIDEO_JITTER_STABILIZE_TOGGLE_ON_ACTIVE_BG_COLOR = "#379152"
VIDEO_JITTER_STABILIZE_TOGGLE_OFF_BG_COLOR = "#7a3232"
VIDEO_JITTER_STABILIZE_TOGGLE_OFF_ACTIVE_BG_COLOR = "#8f3d3d"
VIDEO_JITTER_STABILIZE_SCROLLBAR_SLIDER_COLOR = "#1e90ff"
VIDEO_JITTER_STABILIZE_SCROLLBAR_SLIDER_ACTIVE_COLOR = "#4dabff"
VIDEO_JITTER_STABILIZE_SCROLLBAR_TROUGH_COLOR = "#161616"
VIDEO_JITTER_STABILIZE_HEADER_FONT = ("Segoe UI", 14, "bold")
VIDEO_JITTER_STABILIZE_SECTION_BLUE_COLOR = "#1890ff"
VIDEO_JITTER_STABILIZE_SECTION_GREEN_COLOR = "#52c41a"
VIDEO_JITTER_STABILIZE_SECTION_PURPLE_COLOR = "#9254de"
VIDEO_JITTER_STABILIZE_TIMELINE_BAD_FRAME_COLOR = "#cc3333"
VIDEO_JITTER_STABILIZE_TIMELINE_PLAYHEAD_COLOR = "#66aaff"
VIDEO_JITTER_STABILIZE_BUTTON_CATEGORY_COLORS = {
    "transport": ("#3d5c42", "#4c7252", "#2e4732"),
    "analysis": ("#3a5070", "#486388", "#2c3e57"),
    "useredit": ("#57446e", "#6a5484", "#42344f"),
}
#endregion


#region CORE
class VideoJitterVideoReader:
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


def create_video_jitter_hann_window(window_shape: Tuple[int, int]) -> np.ndarray:
    window_height, window_width = window_shape
    vertical_hann_window = np.hanning(max(1, window_height))
    horizontal_hann_window = np.hanning(max(1, window_width))
    return np.outer(vertical_hann_window, horizontal_hann_window).astype(np.float32)


def estimate_video_jitter_translation(previous_gray_frame: np.ndarray, current_gray_frame: np.ndarray) -> Tuple[float, float, float]:
    """
    Estimate global translation (dx, dy) using phase correlation.
    Returns (dx, dy, response). Positive dx means current shifted to the right vs prev.
    """
    if previous_gray_frame is None or current_gray_frame is None:
        return 0.0, 0.0, 0.0
    if previous_gray_frame.shape != current_gray_frame.shape:
        current_gray_frame = cv2.resize(
            current_gray_frame,
            (previous_gray_frame.shape[1], previous_gray_frame.shape[0]),
            interpolation=cv2.INTER_AREA,
        )
    previous_float_frame = previous_gray_frame.astype(np.float32)
    current_float_frame = current_gray_frame.astype(np.float32)
    phase_correlation_window = create_video_jitter_hann_window(previous_float_frame.shape)
    (horizontal_shift, vertical_shift), phase_correlation_response = cv2.phaseCorrelate(
        previous_float_frame * phase_correlation_window,
        current_float_frame * phase_correlation_window,
    )
    # phaseCorrelate returns shift (x, y) as floats
    horizontal_translation = float(horizontal_shift)
    vertical_translation = float(vertical_shift)
    return horizontal_translation, vertical_translation, float(phase_correlation_response)


def warp_video_jitter_frame_by_translation(video_frame_array: np.ndarray, horizontal_shift: float, vertical_shift: float) -> np.ndarray:
    video_frame_height, video_frame_width = video_frame_array.shape[:2]
    translation_matrix = np.array([[1, 0, horizontal_shift], [0, 1, vertical_shift]], dtype=np.float32)
    return cv2.warpAffine(
        video_frame_array,
        translation_matrix,
        (video_frame_width, video_frame_height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
#endregion


#region UI
class VideoJitterStabilizeApp:
    #region INIT
    def __init__(self, jitter_stabilize_root_window: tk.Tk):
        self.jitter_stabilize_root_window = jitter_stabilize_root_window
        self.jitter_stabilize_root_window.title("Video Jitter Stabilize - Targeted")

        # State
        self.video_file_path: Optional[str] = None
        self.video_reader: Optional[VideoJitterVideoReader] = None
        self.current_frame_index: int = 0
        self.current_frame_array: Optional[np.ndarray] = None
        self.video_playback_active: bool = False

        # Motion / detection state
        self.frame_motion_profiles: Dict[int, Dict[str, float]] = {}  # frame -> {dx, dy, mag, resp}
        self.bad_frame_indices: set[int] = set()
        self.good_frame_indices: set[int] = set()

        # UI variables
        self.display_scale_variable = tk.DoubleVar(value=0.75)
        self.preview_mode_variable = tk.StringVar(value="SOURCE")  # SOURCE, MOTION, STABILIZED
        self.frame_number_entry_variable = tk.StringVar(value="1")
        self.current_frame_info_variable = tk.StringVar(value="Frame: -")

        # Detection parameters
        self.motion_window_variable = tk.IntVar(value=9)  # local median window
        self.magnitude_threshold_variable = tk.DoubleVar(value=1.2)  # absolute magnitude threshold (pixels)
        self.deviation_factor_variable = tk.DoubleVar(value=2.5)  # how many times local MAD to flag
        self.sign_flip_check_variable = tk.BooleanVar(value=True)  # if direction flips vs neighbors
        self.minimum_response_variable = tk.DoubleVar(value=0.02)  # min phase corr response to trust

        # Stabilization parameters
        self.stabilization_reference_radius_variable = tk.IntVar(value=5)  # frames radius for reference median
        self.maximum_shift_cap_variable = tk.DoubleVar(value=12.0)  # cap applied shift

        # Internal display mapping
        self.display_scale_factor: float = 1.0
        self.display_size_pixels: Tuple[int, int] = (0, 0)
        self.display_offset_pixels: Tuple[int, int] = (0, 0)

        self.configure_jitter_stabilize_theme()
        self.build_jitter_stabilize_ui()

        try:
            cv2.setUseOptimized(True)
            cv2.setNumThreads(max(1, os.cpu_count() or 1))
            try:
                cv2.ocl.setUseOpenCL(True)
            except Exception:
                pass
        except Exception:
            pass

        self.log_video_jitter_message("[INIT] UI ready. Open a video to begin.")
        self.jitter_stabilize_root_window.after(33, self.update_video_playback_loop)

    def configure_jitter_stabilize_theme(self):
        jitter_stabilize_ttk_style = ttk.Style(self.jitter_stabilize_root_window)
        try:
            jitter_stabilize_ttk_style.theme_use("clam")
        except Exception:
            pass

        jitter_stabilize_ttk_style.configure("TFrame", background=VIDEO_JITTER_STABILIZE_PANEL_BG_COLOR)
        jitter_stabilize_ttk_style.configure("Dark.TFrame", background=VIDEO_JITTER_STABILIZE_PANEL_BG_COLOR)
        jitter_stabilize_ttk_style.configure(
            "TLabel",
            background=VIDEO_JITTER_STABILIZE_PANEL_BG_COLOR,
            foreground=VIDEO_JITTER_STABILIZE_STATIC_LABEL_FG_COLOR,
        )
        jitter_stabilize_ttk_style.configure(
            "Dark.TLabel",
            background=VIDEO_JITTER_STABILIZE_PANEL_BG_COLOR,
            foreground=VIDEO_JITTER_STABILIZE_STATIC_LABEL_FG_COLOR,
        )
        jitter_stabilize_ttk_style.configure(
            "Dark.TLabelframe",
            background=VIDEO_JITTER_STABILIZE_PANEL_BG_COLOR,
            foreground=VIDEO_JITTER_STABILIZE_STATIC_LABEL_FG_COLOR,
        )
        jitter_stabilize_ttk_style.configure(
            "Dark.TLabelframe.Label",
            background=VIDEO_JITTER_STABILIZE_PANEL_BG_COLOR,
            foreground=VIDEO_JITTER_STABILIZE_STATIC_LABEL_FG_COLOR,
            font=VIDEO_JITTER_STABILIZE_HEADER_FONT,
        )
        jitter_stabilize_ttk_style.configure(
            "TEntry",
            fieldbackground=VIDEO_JITTER_STABILIZE_INPUT_FIELD_BG_COLOR,
            foreground=VIDEO_JITTER_STABILIZE_INPUT_FIELD_FG_COLOR,
            insertcolor=VIDEO_JITTER_STABILIZE_INPUT_FIELD_FG_COLOR,
        )
        jitter_stabilize_ttk_style.map(
            "TEntry",
            fieldbackground=[("disabled", "#222222")],
            foreground=[("disabled", "#666666")],
        )

        for button_category_name, button_category_colors in VIDEO_JITTER_STABILIZE_BUTTON_CATEGORY_COLORS.items():
            normal_color, active_color, pressed_color = button_category_colors
            button_style_name = f"{button_category_name}.TButton"
            jitter_stabilize_ttk_style.configure(
                button_style_name,
                background=normal_color,
                foreground=VIDEO_JITTER_STABILIZE_BUTTON_FG_COLOR,
                bordercolor="#222222",
                focusthickness=0,
                padding=(8, 3),
            )
            jitter_stabilize_ttk_style.map(
                button_style_name,
                background=[("pressed", pressed_color), ("active", active_color), ("disabled", "#333333")],
                foreground=[("disabled", "#777777")],
            )
        jitter_stabilize_ttk_style.configure("TButton", padding=(8, 3))

        # Scrollbars: dark trough, bright blue slider and arrows
        jitter_stabilize_ttk_style.configure(
            "TScrollbar",
            background=VIDEO_JITTER_STABILIZE_SCROLLBAR_SLIDER_COLOR,
            troughcolor=VIDEO_JITTER_STABILIZE_SCROLLBAR_TROUGH_COLOR,
            arrowcolor=VIDEO_JITTER_STABILIZE_SCROLLBAR_SLIDER_COLOR,
            bordercolor=VIDEO_JITTER_STABILIZE_SCROLLBAR_TROUGH_COLOR,
            darkcolor=VIDEO_JITTER_STABILIZE_SCROLLBAR_SLIDER_COLOR,
            lightcolor=VIDEO_JITTER_STABILIZE_SCROLLBAR_SLIDER_COLOR,
        )
        jitter_stabilize_ttk_style.map(
            "TScrollbar",
            background=[
                ("pressed", "#0f6fe0"),
                ("active", VIDEO_JITTER_STABILIZE_SCROLLBAR_SLIDER_ACTIVE_COLOR),
                ("disabled", "#444444"),
            ],
            arrowcolor=[("disabled", "#444444")],
        )
        self.jitter_stabilize_root_window.configure(bg=VIDEO_JITTER_STABILIZE_WINDOW_BG_COLOR)

    def create_jitter_section_frame(self, parent_widget, section_title: str, section_accent_color: str):
        jitter_section_frame = ttk.LabelFrame(parent_widget, text=section_title, style="Dark.TLabelframe")
        section_accent_strip = tk.Frame(jitter_section_frame, bg=section_accent_color, height=2, bd=0, highlightthickness=0)
        section_accent_strip.pack(fill=tk.X)
        return jitter_section_frame
    #endregion

    #region BUILD
    def build_jitter_stabilize_ui(self):
        self.jitter_stabilize_root_window.geometry("1280x800")
        main_interface_frame = ttk.Frame(self.jitter_stabilize_root_window, style="Dark.TFrame")
        main_interface_frame.pack(fill=tk.BOTH, expand=True)

        # Top bar: preview modes
        preview_mode_row = ttk.Frame(main_interface_frame, style="Dark.TFrame")
        preview_mode_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(4, 0))
        ttk.Label(preview_mode_row, text="Preview:", style="Dark.TLabel").pack(side=tk.LEFT, padx=(2, 6))
        ttk.Button(
            preview_mode_row,
            text="SOURCE",
            command=lambda: self.set_jitter_preview_mode("SOURCE"),
            style="analysis.TButton",
        ).pack(side=tk.LEFT, padx=4, pady=4)
        ttk.Button(
            preview_mode_row,
            text="MOTION",
            command=lambda: self.set_jitter_preview_mode("MOTION"),
            style="analysis.TButton",
        ).pack(side=tk.LEFT, padx=4, pady=4)
        ttk.Button(
            preview_mode_row,
            text="STABILIZED",
            command=lambda: self.set_jitter_preview_mode("STABILIZED"),
            style="analysis.TButton",
        ).pack(side=tk.LEFT, padx=4, pady=4)

        # Progress compact label
        progress_row = ttk.Frame(main_interface_frame, style="Dark.TFrame")
        progress_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(2, 2))
        ttk.Label(progress_row, text="Progress:", style="Dark.TLabel").pack(side=tk.LEFT, padx=(2, 6))
        self.jitter_progress_label = ttk.Label(progress_row, text="Motion: 0/0 | Bad: 0 | Stabilized: 0", style="Dark.TLabel")
        self.jitter_progress_label.pack(side=tk.LEFT, padx=(0, 4))
        ttk.Label(progress_row, textvariable=self.current_frame_info_variable, style="Dark.TLabel").pack(side=tk.RIGHT, padx=(4, 2))

        # Timeline canvas
        timeline_top_separator = ttk.Separator(main_interface_frame, orient=tk.HORIZONTAL)
        timeline_top_separator.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(0, 2))
        self.jitter_timeline_canvas = tk.Canvas(
            main_interface_frame,
            height=56,
            bg=VIDEO_JITTER_STABILIZE_WINDOW_BG_COLOR,
            highlightthickness=0,
        )
        self.jitter_timeline_canvas.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(0, 2))
        self.jitter_timeline_canvas.bind("<Button-1>", self.on_jitter_timeline_click)
        timeline_bottom_separator = ttk.Separator(main_interface_frame, orient=tk.HORIZONTAL)
        timeline_bottom_separator.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(0, 4))

        # Video preview
        video_preview_row = ttk.Frame(main_interface_frame, style="Dark.TFrame")
        video_preview_row.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=6, pady=(6, 0))
        self.video_preview_label = tk.Label(video_preview_row, background="#111111", bd=0, highlightthickness=0)
        self.video_preview_label.pack(side=tk.TOP, expand=True)
        self.video_preview_label.bind("<Button-3>", self.toggle_good_bad_at_cursor)

        # Playback controls
        playback_controls_row = ttk.Frame(main_interface_frame, style="Dark.TFrame")
        playback_controls_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(6, 3))
        playback_controls_inner_frame = ttk.Frame(playback_controls_row, style="Dark.TFrame")
        playback_controls_inner_frame.pack(side=tk.TOP)
        ttk.Button(
            playback_controls_inner_frame,
            text="Open Video",
            command=self.open_video_file,
            style="transport.TButton",
        ).pack(side=tk.LEFT, padx=6, pady=1)
        ttk.Button(
            playback_controls_inner_frame,
            text="<< Prev",
            command=self.show_previous_frame,
            style="transport.TButton",
        ).pack(side=tk.LEFT, padx=6, pady=1)
        ttk.Button(
            playback_controls_inner_frame,
            text="Play",
            command=self.start_video_playback,
            style="transport.TButton",
        ).pack(side=tk.LEFT, padx=6, pady=1)
        ttk.Button(
            playback_controls_inner_frame,
            text="Pause",
            command=self.pause_video_playback,
            style="transport.TButton",
        ).pack(side=tk.LEFT, padx=6, pady=1)
        ttk.Button(
            playback_controls_inner_frame,
            text="Next >>",
            command=self.show_next_frame,
            style="transport.TButton",
        ).pack(side=tk.LEFT, padx=6, pady=1)
        ttk.Label(playback_controls_inner_frame, text="Frame:", style="Dark.TLabel").pack(side=tk.LEFT, padx=(12, 4))
        frame_number_entry = ttk.Entry(
            playback_controls_inner_frame,
            textvariable=self.frame_number_entry_variable,
            width=8,
        )
        frame_number_entry.pack(side=tk.LEFT, padx=4)
        frame_number_entry.bind("<Return>", self.jump_to_frame_number_entry)
        frame_number_entry.bind("<FocusOut>", self.jump_to_frame_number_entry)

        # Controls grid
        controls_grid_frame = ttk.Frame(main_interface_frame, style="Dark.TFrame")
        controls_grid_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=False, padx=6, pady=(1, 2))
        for controls_grid_column_index in range(4):
            controls_grid_frame.columnconfigure(controls_grid_column_index, weight=1)

        def add_jitter_controls_section(section_title: str, section_color: str, grid_row: int, grid_column: int):
            jitter_section_frame = self.create_jitter_section_frame(controls_grid_frame, section_title, section_color)
            jitter_section_inner_frame = ttk.Frame(jitter_section_frame, style="Dark.TFrame")
            jitter_section_inner_frame.pack(fill=tk.X)
            jitter_section_frame.grid(row=grid_row, column=grid_column, padx=6, pady=1, sticky="nsew")
            return jitter_section_inner_frame

        view_section_inner_frame = add_jitter_controls_section("VIEW", VIDEO_JITTER_STABILIZE_SECTION_BLUE_COLOR, 0, 0)
        detection_section_inner_frame = add_jitter_controls_section("DETECTION", VIDEO_JITTER_STABILIZE_SECTION_BLUE_COLOR, 0, 1)
        stabilize_section_inner_frame = add_jitter_controls_section("STABILIZE", VIDEO_JITTER_STABILIZE_SECTION_PURPLE_COLOR, 0, 2)
        final_section_inner_frame = add_jitter_controls_section("FINAL", VIDEO_JITTER_STABILIZE_SECTION_PURPLE_COLOR, 0, 3)

        # VIEW
        view_grid_row, view_grid_column, view_max_column = 0, 0, 4

        def place_view_widget(view_widget, colspan=1):
            nonlocal view_grid_row, view_grid_column
            view_widget.grid(row=view_grid_row, column=view_grid_column, padx=6, pady=2, sticky="w", columnspan=colspan)
            view_grid_column += colspan
            if view_grid_column >= view_max_column:
                view_grid_row += 1
                view_grid_column = 0

        place_view_widget(ttk.Label(view_section_inner_frame, text="Display Scale (0.25..2.0)", style="Dark.TLabel"))
        display_scale_entry = self.create_video_jitter_validated_number_entry(
            view_section_inner_frame,
            self.display_scale_variable,
            minimum_numeric_value=0.25,
            maximum_numeric_value=2.0,
            numeric_value_type=float,
            entry_width=7,
        )
        display_scale_entry.bind("<Return>", lambda _event: self.read_current_frame_and_update_preview(), add="+")
        display_scale_entry.bind("<FocusOut>", lambda _event: self.read_current_frame_and_update_preview(), add="+")
        place_view_widget(display_scale_entry)
        place_view_widget(ttk.Button(view_section_inner_frame, text="SOURCE", command=lambda: self.set_jitter_preview_mode("SOURCE"), style="analysis.TButton"))
        place_view_widget(ttk.Button(view_section_inner_frame, text="MOTION", command=lambda: self.set_jitter_preview_mode("MOTION"), style="analysis.TButton"))
        place_view_widget(ttk.Button(view_section_inner_frame, text="STABILIZED", command=lambda: self.set_jitter_preview_mode("STABILIZED"), style="analysis.TButton"))

        # DETECTION
        detection_grid_row, detection_grid_column, detection_max_column = 0, 0, 4

        def place_detection_widget(detection_widget, colspan=1):
            nonlocal detection_grid_row, detection_grid_column
            detection_widget.grid(row=detection_grid_row, column=detection_grid_column, padx=6, pady=2, sticky="w", columnspan=colspan)
            detection_grid_column += colspan
            if detection_grid_column >= detection_max_column:
                detection_grid_row += 1
                detection_grid_column = 0

        place_detection_widget(ttk.Label(detection_section_inner_frame, text="Window (median)", style="Dark.TLabel"))
        place_detection_widget(
            self.create_video_jitter_validated_number_entry(
                detection_section_inner_frame,
                self.motion_window_variable,
                minimum_numeric_value=3,
                maximum_numeric_value=99,
                numeric_value_type=int,
                entry_width=6,
            )
        )
        place_detection_widget(ttk.Label(detection_section_inner_frame, text="Mag Thresh (px)", style="Dark.TLabel"))
        place_detection_widget(
            self.create_video_jitter_validated_number_entry(
                detection_section_inner_frame,
                self.magnitude_threshold_variable,
                minimum_numeric_value=0.0,
                maximum_numeric_value=100.0,
                numeric_value_type=float,
                entry_width=6,
            )
        )
        place_detection_widget(ttk.Label(detection_section_inner_frame, text="Dev Factor", style="Dark.TLabel"))
        place_detection_widget(
            self.create_video_jitter_validated_number_entry(
                detection_section_inner_frame,
                self.deviation_factor_variable,
                minimum_numeric_value=0.1,
                maximum_numeric_value=50.0,
                numeric_value_type=float,
                entry_width=6,
            )
        )
        place_detection_widget(
            self.create_video_jitter_state_toggle(
                detection_section_inner_frame,
                "Sign Flip Check",
                self.sign_flip_check_variable,
            )
        )
        place_detection_widget(ttk.Label(detection_section_inner_frame, text="Min Response", style="Dark.TLabel"))
        place_detection_widget(
            self.create_video_jitter_validated_number_entry(
                detection_section_inner_frame,
                self.minimum_response_variable,
                minimum_numeric_value=0.0,
                maximum_numeric_value=1.0,
                numeric_value_type=float,
                entry_width=6,
            )
        )
        place_detection_widget(ttk.Button(detection_section_inner_frame, text="Compute Motion", command=self.compute_motion_profile, style="analysis.TButton"))
        place_detection_widget(ttk.Button(detection_section_inner_frame, text="Detect Jitter", command=self.detect_jitter_events, style="analysis.TButton"))
        place_detection_widget(ttk.Button(detection_section_inner_frame, text="Mark Frame Good", command=self.mark_current_frame_good, style="useredit.TButton"))
        place_detection_widget(ttk.Button(detection_section_inner_frame, text="Unmark Frame Good", command=self.unmark_current_frame_good, style="useredit.TButton"))

        # STABILIZE
        stabilize_grid_row, stabilize_grid_column, stabilize_max_column = 0, 0, 4

        def place_stabilize_widget(stabilize_widget, colspan=1):
            nonlocal stabilize_grid_row, stabilize_grid_column
            stabilize_widget.grid(row=stabilize_grid_row, column=stabilize_grid_column, padx=6, pady=2, sticky="w", columnspan=colspan)
            stabilize_grid_column += colspan
            if stabilize_grid_column >= stabilize_max_column:
                stabilize_grid_row += 1
                stabilize_grid_column = 0

        place_stabilize_widget(ttk.Label(stabilize_section_inner_frame, text="Ref Radius", style="Dark.TLabel"))
        place_stabilize_widget(
            self.create_video_jitter_validated_number_entry(
                stabilize_section_inner_frame,
                self.stabilization_reference_radius_variable,
                minimum_numeric_value=1,
                maximum_numeric_value=100,
                numeric_value_type=int,
                entry_width=6,
            )
        )
        place_stabilize_widget(ttk.Label(stabilize_section_inner_frame, text="Max Shift Cap", style="Dark.TLabel"))
        place_stabilize_widget(
            self.create_video_jitter_validated_number_entry(
                stabilize_section_inner_frame,
                self.maximum_shift_cap_variable,
                minimum_numeric_value=0.1,
                maximum_numeric_value=500.0,
                numeric_value_type=float,
                entry_width=6,
            )
        )
        place_stabilize_widget(ttk.Button(stabilize_section_inner_frame, text="Stabilize This Frame", command=self.stabilize_current_frame, style="analysis.TButton"))
        place_stabilize_widget(
            ttk.Button(stabilize_section_inner_frame, text="Stabilize Uncached (Bad)", command=self.batch_stabilize_uncached_bad_frames, style="analysis.TButton"),
            colspan=2,
        )

        # FINAL
        final_grid_row, final_grid_column, final_max_column = 0, 0, 4

        def place_final_widget(final_widget, colspan=1):
            nonlocal final_grid_row, final_grid_column
            final_widget.grid(row=final_grid_row, column=final_grid_column, padx=6, pady=2, sticky="w", columnspan=colspan)
            final_grid_column += colspan
            if final_grid_column >= final_max_column:
                final_grid_row += 1
                final_grid_column = 0

        place_final_widget(ttk.Button(final_section_inner_frame, text="Export Stabilized Video", command=self.export_stabilized_video, style="transport.TButton"))

        # Info/log
        processing_log_frame = ttk.LabelFrame(main_interface_frame, text="Info", style="Dark.TLabelframe")
        processing_log_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=False, padx=6, pady=(2, 1))
        processing_log_input_frame = ttk.Frame(processing_log_frame, style="Dark.TFrame")
        processing_log_input_frame.pack(fill=tk.BOTH, expand=True)
        self.processing_log_text = tk.Text(
            processing_log_input_frame,
            height=7,
            bg=VIDEO_JITTER_STABILIZE_INPUT_FIELD_BG_COLOR,
            fg=VIDEO_JITTER_STABILIZE_INPUT_FIELD_FG_COLOR,
            insertbackground=VIDEO_JITTER_STABILIZE_INPUT_FIELD_FG_COLOR,
            selectbackground=VIDEO_JITTER_STABILIZE_INPUT_SELECT_BG_COLOR,
            selectforeground=VIDEO_JITTER_STABILIZE_INPUT_FIELD_FG_COLOR,
        )
        processing_log_scrollbar = ttk.Scrollbar(
            processing_log_input_frame,
            orient=tk.VERTICAL,
            command=self.processing_log_text.yview,
        )
        self.processing_log_text.configure(yscrollcommand=processing_log_scrollbar.set)
        self.processing_log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        processing_log_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
    #endregion

    #region LOG
    def log_video_jitter_message(self, log_message: str):
        print(log_message)
        if hasattr(self, "processing_log_text"):
            self.processing_log_text.insert(tk.END, log_message + "\n")
            self.processing_log_text.see(tk.END)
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
        self.video_reader = VideoJitterVideoReader(selected_video_file_path)
        if not self.video_reader.video_capture.isOpened():
            self.log_video_jitter_message(f"[ERROR] Failed to open video: {selected_video_file_path}")
            self.video_reader = None
            return
        self.video_file_path = selected_video_file_path
        self.current_frame_index = 0
        self.current_frame_array = None
        self.video_playback_active = False
        self.frame_motion_profiles.clear()
        self.bad_frame_indices.clear()
        self.load_good_frame_indices()
        self.load_motion_cache()
        self.load_bad_frame_indices_cache()
        self.read_current_frame_and_update_preview()
        self.log_video_jitter_message(
            f"[VIDEO] Opened: {selected_video_file_path} ({self.video_reader.frame_width}x{self.video_reader.frame_height} @ "
            f"{self.video_reader.frames_per_second:.2f} fps, {self.video_reader.frame_count} frames)"
        )
        self.update_jitter_progress_label()

    def start_video_playback(self):
        if not self.video_reader:
            self.log_video_jitter_message("[WARN] Open a video first.")
            return
        self.video_playback_active = True
        self.log_video_jitter_message("[PLAY] Playing")

    def pause_video_playback(self):
        self.video_playback_active = False
        self.log_video_jitter_message("[PLAY] Paused")

    def show_next_frame(self):
        if not self.video_reader:
            return
        self.current_frame_index = (self.current_frame_index + 1) % self.video_reader.frame_count
        self.read_current_frame_and_update_preview()

    def show_previous_frame(self):
        if not self.video_reader:
            return
        self.current_frame_index = max(self.current_frame_index - 1, 0)
        self.read_current_frame_and_update_preview()

    def update_video_playback_loop(self):
        if self.video_playback_active and self.video_reader:
            self.current_frame_index += 1
            if self.current_frame_index >= self.video_reader.frame_count:
                self.current_frame_index = 0
            self.read_current_frame_and_update_preview()
        playback_fps = self.video_reader.frames_per_second if self.video_reader else 30.0
        playback_interval_ms = max(1, int(1000 / max(playback_fps, 1.0)))
        self.jitter_stabilize_root_window.after(playback_interval_ms, self.update_video_playback_loop)

    def jump_to_frame_number_entry(self, _entry_event=None):
        if not self.video_reader:
            return
        frame_number_text = self.frame_number_entry_variable.get().strip()
        try:
            frame_number_value = int(float(frame_number_text))
        except Exception:
            self.frame_number_entry_variable.set(str(self.current_frame_index + 1))
            return
        target_frame_index = max(1, frame_number_value) - 1
        target_frame_index = min(target_frame_index, max(0, self.video_reader.frame_count - 1))
        if target_frame_index != self.current_frame_index:
            self.current_frame_index = target_frame_index
            self.read_current_frame_and_update_preview()
        else:
            self.frame_number_entry_variable.set(str(self.current_frame_index + 1))
    #endregion

    #region PREVW
    def set_jitter_preview_mode(self, preview_mode: str):
        normalized_preview_mode = (preview_mode or "SOURCE").upper()
        if normalized_preview_mode not in ("SOURCE", "MOTION", "STABILIZED"):
            normalized_preview_mode = "SOURCE"
        self.preview_mode_variable.set(normalized_preview_mode)
        self.read_current_frame_and_update_preview()

    def read_current_frame_and_update_preview(self):
        if not self.video_reader:
            return
        video_frame_array = self.video_reader.read_frame(self.current_frame_index)
        if video_frame_array is None:
            return
        self.current_frame_array = video_frame_array
        preview_frame_array = video_frame_array.copy()
        normalized_preview_mode = (self.preview_mode_variable.get() or "SOURCE").upper()

        if normalized_preview_mode == "MOTION":
            # Visualize motion magnitude and direction overlay
            current_motion_profile = self.frame_motion_profiles.get(self.current_frame_index, None)
            if current_motion_profile is not None:
                motion_dx = current_motion_profile.get("dx", 0.0)
                motion_dy = current_motion_profile.get("dy", 0.0)
                motion_magnitude = current_motion_profile.get("mag", 0.0)
                motion_response = current_motion_profile.get("resp", 0.0)
                preview_frame_height, preview_frame_width = preview_frame_array.shape[:2]
                preview_center_x, preview_center_y = preview_frame_width // 2, preview_frame_height // 2
                motion_arrow_end_x = int(preview_center_x + motion_dx * 10)
                motion_arrow_end_y = int(preview_center_y + motion_dy * 10)
                cv2.arrowedLine(
                    preview_frame_array,
                    (preview_center_x, preview_center_y),
                    (motion_arrow_end_x, motion_arrow_end_y),
                    (0, 255, 255),
                    2,
                    tipLength=0.2,
                )
                motion_overlay_label = f"dx={motion_dx:.2f} dy={motion_dy:.2f} | mag={motion_magnitude:.2f} resp={motion_response:.3f}"
                cv2.putText(
                    preview_frame_array,
                    motion_overlay_label,
                    (12, 28),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.8,
                    (0, 220, 220),
                    2,
                    cv2.LINE_AA,
                )
            if self.current_frame_index in self.bad_frame_indices:
                cv2.putText(preview_frame_array, "BAD", (12, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2, cv2.LINE_AA)
            if self.current_frame_index in self.good_frame_indices:
                cv2.putText(preview_frame_array, "GOOD", (12, 92), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 200, 0), 2, cv2.LINE_AA)
        elif normalized_preview_mode == "STABILIZED":
            stabilized_frame_path = self.get_stabilized_frame_path(self.current_frame_index)
            if stabilized_frame_path and os.path.isfile(stabilized_frame_path):
                stabilized_frame_image = cv2.imread(stabilized_frame_path, cv2.IMREAD_COLOR)
                if stabilized_frame_image is not None and stabilized_frame_image.shape[:2] == (
                    self.video_reader.frame_height,
                    self.video_reader.frame_width,
                ):
                    preview_frame_array = stabilized_frame_image
                elif stabilized_frame_image is not None:
                    preview_frame_array = cv2.resize(
                        stabilized_frame_image,
                        (self.video_reader.frame_width, self.video_reader.frame_height),
                        interpolation=cv2.INTER_AREA,
                    )
        else:
            # SOURCE
            if self.current_frame_index in self.bad_frame_indices:
                cv2.putText(preview_frame_array, "BAD (candidate)", (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2, cv2.LINE_AA)
            if self.current_frame_index in self.good_frame_indices:
                cv2.putText(preview_frame_array, "GOOD (skip)", (12, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 200, 0), 2, cv2.LINE_AA)

        # Update preview with user scale
        preview_frame_height, preview_frame_width = preview_frame_array.shape[:2]
        display_scale_value = max(
            0.01,
            self.read_float_input_value(
                self.display_scale_variable,
                default_numeric_value=0.75,
                minimum_numeric_value=0.25,
                maximum_numeric_value=2.0,
            ),
        )
        display_frame_width = max(1, int(preview_frame_width * display_scale_value))
        display_frame_height = max(1, int(preview_frame_height * display_scale_value))
        resized_preview_frame = cv2.resize(preview_frame_array, (display_frame_width, display_frame_height), interpolation=cv2.INTER_AREA)
        preview_rgb_frame = cv2.cvtColor(resized_preview_frame, cv2.COLOR_BGR2RGB)
        video_preview_photo_image = ImageTk.PhotoImage(Image.fromarray(preview_rgb_frame))
        self.display_scale_factor = display_scale_value
        self.display_size_pixels = (display_frame_width, display_frame_height)
        self.display_offset_pixels = (0, 0)
        self.video_preview_label.configure(image=video_preview_photo_image)
        self.video_preview_label.image = video_preview_photo_image

        # Info and timeline
        current_frame_info_text = f"Frame: {self.current_frame_index + 1}/{self.video_reader.frame_count}"
        current_motion_profile = self.frame_motion_profiles.get(self.current_frame_index)
        if current_motion_profile:
            current_frame_info_text += (
                f" | dx={current_motion_profile['dx']:.3f} dy={current_motion_profile['dy']:.3f} "
                f"mag={current_motion_profile['mag']:.3f} resp={current_motion_profile['resp']:.3f}"
            )
        self.current_frame_info_variable.set(current_frame_info_text)
        self.frame_number_entry_variable.set(str(self.current_frame_index + 1))
        self.draw_jitter_timeline()

    def toggle_good_bad_at_cursor(self, _cursor_event):
        if not self.video_reader:
            return
        current_frame_index = self.current_frame_index
        if current_frame_index in self.good_frame_indices:
            self.good_frame_indices.discard(current_frame_index)
            self.log_video_jitter_message(f"[TAG] Unmarked GOOD at {current_frame_index}")
        elif current_frame_index in self.bad_frame_indices:
            self.bad_frame_indices.discard(current_frame_index)
            self.log_video_jitter_message(f"[TAG] Unmarked BAD at {current_frame_index}")
        else:
            # Default mark as GOOD when right-clicking
            self.good_frame_indices.add(current_frame_index)
            self.log_video_jitter_message(f"[TAG] Marked GOOD at {current_frame_index}")
        self.save_good_frame_indices()
        self.save_bad_frame_indices_cache()
        self.read_current_frame_and_update_preview()
    #endregion

    #region TIMELN
    def on_jitter_timeline_click(self, timeline_click_event):
        if not self.video_reader:
            return
        timeline_pixel_width = max(1, self.jitter_timeline_canvas.winfo_width())
        timeline_click_x = int(timeline_click_event.x)
        relative_timeline_position = timeline_click_x / timeline_pixel_width
        target_frame_index = int(relative_timeline_position * (self.video_reader.frame_count - 1))
        self.current_frame_index = max(0, min(target_frame_index, self.video_reader.frame_count - 1))
        self.read_current_frame_and_update_preview()

    def draw_jitter_timeline(self):
        timeline_canvas_widget = self.jitter_timeline_canvas
        timeline_canvas_widget.delete("all")
        if not self.video_reader:
            return
        timeline_pixel_width = max(1, timeline_canvas_widget.winfo_width())
        timeline_pixel_height = max(1, timeline_canvas_widget.winfo_height())
        total_frame_count = max(1, self.video_reader.frame_count)
        timeline_frame_denominator = max(total_frame_count - 1, 1)
        # Background
        timeline_canvas_widget.create_rectangle(
            0,
            0,
            timeline_pixel_width,
            timeline_pixel_height,
            fill=VIDEO_JITTER_STABILIZE_WINDOW_BG_COLOR,
            outline="",
        )
        # Draw bad frames as red bars
        for bad_frame_index in self.bad_frame_indices:
            bad_frame_x = int((bad_frame_index / timeline_frame_denominator) * timeline_pixel_width)
            timeline_canvas_widget.create_line(
                bad_frame_x,
                0,
                bad_frame_x,
                timeline_pixel_height,
                fill=VIDEO_JITTER_STABILIZE_TIMELINE_BAD_FRAME_COLOR,
            )
        # Current frame
        current_frame_x = int((self.current_frame_index / timeline_frame_denominator) * timeline_pixel_width)
        timeline_canvas_widget.create_line(
            current_frame_x,
            0,
            current_frame_x,
            timeline_pixel_height,
            fill=VIDEO_JITTER_STABILIZE_TIMELINE_PLAYHEAD_COLOR,
        )
    #endregion

    #region CACHE
    def get_jitter_output_root_directory(self) -> Optional[str]:
        if not self.video_file_path:
            return None
        jitter_output_root_directory = os.path.join(os.path.dirname(self.video_file_path), "jitter")
        os.makedirs(jitter_output_root_directory, exist_ok=True)
        return jitter_output_root_directory

    def get_motion_cache_file_path(self) -> Optional[str]:
        jitter_output_root_directory = self.get_jitter_output_root_directory()
        return None if jitter_output_root_directory is None else os.path.join(jitter_output_root_directory, "motion.json")

    def get_bad_frames_cache_file_path(self) -> Optional[str]:
        jitter_output_root_directory = self.get_jitter_output_root_directory()
        return None if jitter_output_root_directory is None else os.path.join(jitter_output_root_directory, "bad_frames.json")

    def get_good_frames_cache_file_path(self) -> Optional[str]:
        jitter_output_root_directory = self.get_jitter_output_root_directory()
        return None if jitter_output_root_directory is None else os.path.join(jitter_output_root_directory, "good_frames.json")

    def get_stabilized_frames_directory(self) -> Optional[str]:
        jitter_output_root_directory = self.get_jitter_output_root_directory()
        if jitter_output_root_directory is None:
            return None
        stabilized_frames_directory = os.path.join(jitter_output_root_directory, "stabilized")
        os.makedirs(stabilized_frames_directory, exist_ok=True)
        return stabilized_frames_directory

    def get_stabilized_frame_path(self, video_frame_index: int) -> Optional[str]:
        stabilized_frames_directory = self.get_stabilized_frames_directory()
        return None if stabilized_frames_directory is None else os.path.join(stabilized_frames_directory, f"{video_frame_index:06d}.png")

    def update_jitter_progress_label(self):
        if not self.video_reader:
            self.jitter_progress_label.config(text="Motion: 0/0 | Bad: 0 | Stabilized: 0")
            return
        total_frame_count = self.video_reader.frame_count
        computed_motion_count = len(self.frame_motion_profiles)
        bad_frame_count = len(self.bad_frame_indices)
        stabilized_frame_count = 0
        stabilized_frames_directory = self.get_stabilized_frames_directory()
        if stabilized_frames_directory and os.path.isdir(stabilized_frames_directory):
            try:
                stabilized_frame_count = len([
                    stabilized_file_name
                    for stabilized_file_name in os.listdir(stabilized_frames_directory)
                    if stabilized_file_name.lower().endswith(".png")
                ])
            except Exception:
                stabilized_frame_count = 0
        self.jitter_progress_label.config(
            text=f"Motion: {computed_motion_count}/{total_frame_count} | Bad: {bad_frame_count} | Stabilized: {stabilized_frame_count}"
        )
    #endregion

    #region TAGS
    def mark_current_frame_good(self):
        if not self.video_reader:
            return
        current_frame_index = self.current_frame_index
        self.good_frame_indices.add(current_frame_index)
        if current_frame_index in self.bad_frame_indices:
            self.bad_frame_indices.discard(current_frame_index)
        self.save_good_frame_indices()
        self.save_bad_frame_indices_cache()
        self.log_video_jitter_message(f"[TAG] Marked GOOD at {current_frame_index}")
        self.read_current_frame_and_update_preview()

    def unmark_current_frame_good(self):
        if not self.video_reader:
            return
        current_frame_index = self.current_frame_index
        self.good_frame_indices.discard(current_frame_index)
        self.save_good_frame_indices()
        self.log_video_jitter_message(f"[TAG] Unmarked GOOD at {current_frame_index}")
        self.read_current_frame_and_update_preview()

    def save_good_frame_indices(self):
        good_frames_cache_file_path = self.get_good_frames_cache_file_path()
        if not good_frames_cache_file_path:
            return
        try:
            with open(good_frames_cache_file_path, "w", encoding="utf-8") as good_frames_cache_file:
                json.dump(sorted(list(self.good_frame_indices)), good_frames_cache_file)
        except Exception as good_frames_save_error:
            self.log_video_jitter_message(f"[SAVE] Failed to save good frames: {good_frames_save_error}")

    def load_good_frame_indices(self):
        self.good_frame_indices.clear()
        good_frames_cache_file_path = self.get_good_frames_cache_file_path()
        if not good_frames_cache_file_path or not os.path.isfile(good_frames_cache_file_path):
            return
        try:
            with open(good_frames_cache_file_path, "r", encoding="utf-8") as good_frames_cache_file:
                serialized_good_frame_indices = json.load(good_frames_cache_file)
            self.good_frame_indices = set(int(good_frame_index) for good_frame_index in serialized_good_frame_indices)
        except Exception as good_frames_load_error:
            self.log_video_jitter_message(f"[LOAD] Failed to load good frames: {good_frames_load_error}")

    def save_bad_frame_indices_cache(self):
        bad_frames_cache_file_path = self.get_bad_frames_cache_file_path()
        if not bad_frames_cache_file_path:
            return
        try:
            with open(bad_frames_cache_file_path, "w", encoding="utf-8") as bad_frames_cache_file:
                json.dump(sorted(list(self.bad_frame_indices)), bad_frames_cache_file)
        except Exception as bad_frames_save_error:
            self.log_video_jitter_message(f"[SAVE] Failed to save bad frames: {bad_frames_save_error}")

    def load_bad_frame_indices_cache(self):
        self.bad_frame_indices.clear()
        bad_frames_cache_file_path = self.get_bad_frames_cache_file_path()
        if not bad_frames_cache_file_path or not os.path.isfile(bad_frames_cache_file_path):
            return
        try:
            with open(bad_frames_cache_file_path, "r", encoding="utf-8") as bad_frames_cache_file:
                serialized_bad_frame_indices = json.load(bad_frames_cache_file)
            self.bad_frame_indices = set(int(bad_frame_index) for bad_frame_index in serialized_bad_frame_indices)
        except Exception as bad_frames_load_error:
            self.log_video_jitter_message(f"[LOAD] Failed to load bad frames: {bad_frames_load_error}")
    #endregion

    #region MOTION
    def get_motion_profile_for_frame(self, video_frame_index: int) -> Optional[Dict[str, float]]:
        return self.frame_motion_profiles.get(video_frame_index)

    def compute_motion_profile(self):
        if not self.video_reader:
            self.log_video_jitter_message("[WARN] Open a video first.")
            return
        self.log_video_jitter_message("[MOTION] Computing per-frame phase correlation motion...")
        total_frame_count = self.video_reader.frame_count
        first_video_frame = self.video_reader.read_frame(0)
        if first_video_frame is None:
            self.log_video_jitter_message("[MOTION] Failed to read frame 0")
            return
        previous_gray_frame = cv2.cvtColor(first_video_frame, cv2.COLOR_BGR2GRAY)
        self.frame_motion_profiles[0] = {"dx": 0.0, "dy": 0.0, "mag": 0.0, "resp": 1.0}
        for video_frame_index in range(1, total_frame_count):
            video_frame_array = self.video_reader.read_frame(video_frame_index)
            if video_frame_array is None:
                continue
            current_gray_frame = cv2.cvtColor(video_frame_array, cv2.COLOR_BGR2GRAY)
            motion_dx, motion_dy, motion_response = estimate_video_jitter_translation(previous_gray_frame, current_gray_frame)
            motion_magnitude = float(math.hypot(motion_dx, motion_dy))
            self.frame_motion_profiles[video_frame_index] = {
                "dx": motion_dx,
                "dy": motion_dy,
                "mag": motion_magnitude,
                "resp": motion_response,
            }
            previous_gray_frame = current_gray_frame
            if video_frame_index % 100 == 0:
                self.log_video_jitter_message(f"[MOTION] {video_frame_index}/{total_frame_count}")
        self.save_motion_cache()
        self.update_jitter_progress_label()
        self.log_video_jitter_message("[MOTION] Done.")
        self.read_current_frame_and_update_preview()

    def save_motion_cache(self):
        motion_cache_file_path = self.get_motion_cache_file_path()
        if not motion_cache_file_path:
            return
        try:
            with open(motion_cache_file_path, "w", encoding="utf-8") as motion_cache_file:
                json.dump(self.frame_motion_profiles, motion_cache_file)
        except Exception as motion_cache_save_error:
            self.log_video_jitter_message(f"[SAVE] Failed to save motion: {motion_cache_save_error}")

    def load_motion_cache(self):
        self.frame_motion_profiles.clear()
        motion_cache_file_path = self.get_motion_cache_file_path()
        if not motion_cache_file_path or not os.path.isfile(motion_cache_file_path):
            return
        try:
            with open(motion_cache_file_path, "r", encoding="utf-8") as motion_cache_file:
                serialized_motion_profiles = json.load(motion_cache_file)
            # keys may be strings
            self.frame_motion_profiles = {
                int(serialized_frame_index): {
                    "dx": float(serialized_motion_profile.get("dx", 0.0)),
                    "dy": float(serialized_motion_profile.get("dy", 0.0)),
                    "mag": float(serialized_motion_profile.get("mag", 0.0)),
                    "resp": float(serialized_motion_profile.get("resp", 0.0)),
                }
                for serialized_frame_index, serialized_motion_profile in serialized_motion_profiles.items()
            }
            self.log_video_jitter_message(f"[MOTION] Loaded cached motion for {len(self.frame_motion_profiles)} frames")
        except Exception as motion_cache_load_error:
            self.log_video_jitter_message(f"[LOAD] Failed to load motion: {motion_cache_load_error}")
    #endregion

    #region DETECT
    def detect_jitter_events(self):
        if not self.video_reader:
            self.log_video_jitter_message("[WARN] Open a video first.")
            return
        if not self.frame_motion_profiles:
            self.log_video_jitter_message("[DETECT] Motion profile empty; run Compute Motion first.")
            return
        self.log_video_jitter_message("[DETECT] Detecting jitter frames...")
        motion_window_size = max(
            3,
            int(
                self.read_integer_input_value(
                    self.motion_window_variable,
                    default_numeric_value=9,
                    minimum_numeric_value=3,
                    maximum_numeric_value=99,
                )
            ) | 1,
        )  # odd
        magnitude_threshold = self.read_float_input_value(
            self.magnitude_threshold_variable,
            default_numeric_value=1.2,
            minimum_numeric_value=0.0,
            maximum_numeric_value=100.0,
        )
        deviation_factor = self.read_float_input_value(
            self.deviation_factor_variable,
            default_numeric_value=2.5,
            minimum_numeric_value=0.1,
            maximum_numeric_value=50.0,
        )
        sign_flip_check_enabled = bool(self.sign_flip_check_variable.get())
        minimum_response_value = self.read_float_input_value(
            self.minimum_response_variable,
            default_numeric_value=0.02,
            minimum_numeric_value=0.0,
            maximum_numeric_value=1.0,
        )
        total_frame_count = self.video_reader.frame_count

        def compute_local_motion_statistics(center_frame_index: int) -> Tuple[float, float, float, float]:
            local_window_start_index = max(0, center_frame_index - motion_window_size // 2)
            local_window_end_index = min(total_frame_count, center_frame_index + motion_window_size // 2 + 1)
            local_motion_magnitudes = [
                self.frame_motion_profiles[local_frame_index]["mag"]
                for local_frame_index in range(local_window_start_index, local_window_end_index)
                if local_frame_index in self.frame_motion_profiles
                and self.frame_motion_profiles[local_frame_index]["resp"] >= minimum_response_value
            ]
            local_motion_dx_values = [
                self.frame_motion_profiles[local_frame_index]["dx"]
                for local_frame_index in range(local_window_start_index, local_window_end_index)
                if local_frame_index in self.frame_motion_profiles
                and self.frame_motion_profiles[local_frame_index]["resp"] >= minimum_response_value
            ]
            local_motion_dy_values = [
                self.frame_motion_profiles[local_frame_index]["dy"]
                for local_frame_index in range(local_window_start_index, local_window_end_index)
                if local_frame_index in self.frame_motion_profiles
                and self.frame_motion_profiles[local_frame_index]["resp"] >= minimum_response_value
            ]
            if not local_motion_magnitudes:
                return 0.0, 0.0, 0.0, 0.0
            median_motion_magnitude = float(np.median(local_motion_magnitudes))
            median_absolute_deviation = float(np.median(np.abs(np.array(local_motion_magnitudes) - median_motion_magnitude))) + 1e-6
            median_motion_dx = float(np.median(local_motion_dx_values)) if local_motion_dx_values else 0.0
            median_motion_dy = float(np.median(local_motion_dy_values)) if local_motion_dy_values else 0.0
            return median_motion_magnitude, median_absolute_deviation, median_motion_dx, median_motion_dy

        detected_bad_frame_indices = set()
        for video_frame_index in range(total_frame_count):
            current_motion_profile = self.frame_motion_profiles.get(video_frame_index)
            if not current_motion_profile:
                continue
            if current_motion_profile["resp"] < minimum_response_value:
                continue
            median_motion_magnitude, median_absolute_deviation, _median_motion_dx, _median_motion_dy = compute_local_motion_statistics(video_frame_index)
            # deviation score
            motion_deviation_score = (current_motion_profile["mag"] - median_motion_magnitude) / (
                median_absolute_deviation if median_absolute_deviation > 0 else 1.0
            )
            if current_motion_profile["mag"] > magnitude_threshold and motion_deviation_score > deviation_factor:
                if sign_flip_check_enabled:
                    # Compare with neighbor directions: flag if sign flip
                    previous_motion_profile = self.frame_motion_profiles.get(max(0, video_frame_index - 1))
                    next_motion_profile = self.frame_motion_profiles.get(min(total_frame_count - 1, video_frame_index + 1))

                    def compute_motion_sign(sign_input_value):
                        return 1 if sign_input_value > 0 else (-1 if sign_input_value < 0 else 0)

                    if previous_motion_profile and next_motion_profile:
                        horizontal_sign_flip_score = (
                            compute_motion_sign(previous_motion_profile["dx"])
                            + compute_motion_sign(next_motion_profile["dx"])
                            - 2 * compute_motion_sign(current_motion_profile["dx"])
                        )
                        vertical_sign_flip_score = (
                            compute_motion_sign(previous_motion_profile["dy"])
                            + compute_motion_sign(next_motion_profile["dy"])
                            - 2 * compute_motion_sign(current_motion_profile["dy"])
                        )
                        if horizontal_sign_flip_score == 0 and vertical_sign_flip_score == 0:
                            # no clear flip; still accept because deviation is high
                            pass
                detected_bad_frame_indices.add(video_frame_index)
        # Remove any frames user marked as good
        detected_bad_frame_indices -= self.good_frame_indices
        self.bad_frame_indices = detected_bad_frame_indices
        self.save_bad_frame_indices_cache()
        self.log_video_jitter_message(f"[DETECT] Found {len(self.bad_frame_indices)} jitter frames.")
        self.update_jitter_progress_label()
        self.read_current_frame_and_update_preview()
    #endregion

    #region STABIL
    def compute_reference_motion(self, video_frame_index: int, reference_radius: int) -> Tuple[float, float]:
        total_frame_count = self.video_reader.frame_count if self.video_reader else 0
        reference_window_start_index = max(0, video_frame_index - reference_radius)
        reference_window_end_index = min(total_frame_count, video_frame_index + reference_radius + 1)
        reference_motion_dx_values, reference_motion_dy_values = [], []
        for reference_frame_index in range(reference_window_start_index, reference_window_end_index):
            if reference_frame_index in self.bad_frame_indices:
                continue
            reference_motion_profile = self.frame_motion_profiles.get(reference_frame_index)
            if not reference_motion_profile:
                continue
            reference_motion_dx_values.append(reference_motion_profile["dx"])
            reference_motion_dy_values.append(reference_motion_profile["dy"])
        if not reference_motion_dx_values:
            # fallback to zero reference
            return 0.0, 0.0
        return float(np.median(reference_motion_dx_values)), float(np.median(reference_motion_dy_values))

    def compute_stabilized_frame(self, video_frame_index: int, video_frame_array: np.ndarray) -> Optional[np.ndarray]:
        if not self.video_reader:
            return None
        if video_frame_index in self.good_frame_indices:
            return video_frame_array
        current_motion_profile = self.frame_motion_profiles.get(video_frame_index)
        if not current_motion_profile:
            return video_frame_array
        stabilization_reference_radius = max(
            1,
            self.read_integer_input_value(
                self.stabilization_reference_radius_variable,
                default_numeric_value=5,
                minimum_numeric_value=1,
                maximum_numeric_value=100,
            ),
        )
        reference_motion_dx, reference_motion_dy = self.compute_reference_motion(video_frame_index, stabilization_reference_radius)
        maximum_shift_cap_value = self.read_float_input_value(
            self.maximum_shift_cap_variable,
            default_numeric_value=12.0,
            minimum_numeric_value=0.1,
            maximum_numeric_value=500.0,
        )
        # Shift needed to align to reference (negate the deviation)
        stabilization_shift_dx = float(np.clip(reference_motion_dx - current_motion_profile["dx"], -maximum_shift_cap_value, maximum_shift_cap_value))
        stabilization_shift_dy = float(np.clip(reference_motion_dy - current_motion_profile["dy"], -maximum_shift_cap_value, maximum_shift_cap_value))
        if abs(stabilization_shift_dx) < 0.05 and abs(stabilization_shift_dy) < 0.05:
            return video_frame_array
        return warp_video_jitter_frame_by_translation(video_frame_array, stabilization_shift_dx, stabilization_shift_dy)

    def stabilize_current_frame(self):
        if not self.video_reader or self.current_frame_array is None:
            self.log_video_jitter_message("[STAB] Open a video and move to a frame.")
            return
        current_frame_index = self.current_frame_index
        stabilized_frame_output_path = self.get_stabilized_frame_path(current_frame_index)
        if not stabilized_frame_output_path:
            self.log_video_jitter_message("[STAB] No output path available.")
            return
        source_frame_array = self.current_frame_array
        try:
            stabilized_frame_array = self.compute_stabilized_frame(current_frame_index, source_frame_array)
            if stabilized_frame_array is None:
                stabilized_frame_array = source_frame_array
            cv2.imwrite(stabilized_frame_output_path, stabilized_frame_array)
            self.log_video_jitter_message(f"[STAB] Saved stabilized frame: {stabilized_frame_output_path}")
            self.update_jitter_progress_label()
            self.read_current_frame_and_update_preview()
        except Exception as stabilization_error:
            self.log_video_jitter_message(f"[STAB] Failed: {stabilization_error}")

    def batch_stabilize_uncached_bad_frames(self):
        if not self.video_reader:
            self.log_video_jitter_message("[STAB] Open a video first.")
            return
        self.log_video_jitter_message("[STAB] Stabilizing uncached BAD frames...")
        total_frame_count = self.video_reader.frame_count
        for video_frame_index in sorted(list(self.bad_frame_indices)):
            stabilized_frame_output_path = self.get_stabilized_frame_path(video_frame_index)
            if not stabilized_frame_output_path or os.path.isfile(stabilized_frame_output_path):
                continue
            source_frame_array = self.video_reader.read_frame(video_frame_index)
            if source_frame_array is None:
                continue
            try:
                stabilized_frame_array = self.compute_stabilized_frame(video_frame_index, source_frame_array)
                if stabilized_frame_array is None:
                    stabilized_frame_array = source_frame_array
                cv2.imwrite(stabilized_frame_output_path, stabilized_frame_array)
            except Exception as stabilization_error:
                self.log_video_jitter_message(f"[STAB] Failed at {video_frame_index}: {stabilization_error}")
            if video_frame_index % 100 == 0:
                self.log_video_jitter_message(f"[STAB] ... {video_frame_index}/{total_frame_count}")
        self.log_video_jitter_message("[STAB] Done.")
        self.update_jitter_progress_label()
        self.read_current_frame_and_update_preview()
    #endregion

    #region EXPORT
    def export_stabilized_video(self):
        if not self.video_reader:
            self.log_video_jitter_message("[WARN] Open a video first.")
            return
        stabilized_video_output_path = filedialog.asksaveasfilename(
            defaultextension=".mp4",
            filetypes=[("MP4", "*.mp4"), ("AVI", "*.avi"), ("All", "*.*")],
            title="Save Stabilized Video",
        )
        if not stabilized_video_output_path:
            return
        video_writer_fourcc = cv2.VideoWriter_fourcc(*("mp4v" if stabilized_video_output_path.lower().endswith(".mp4") else "XVID"))
        stabilized_video_writer = cv2.VideoWriter(
            stabilized_video_output_path,
            video_writer_fourcc,
            self.video_reader.frames_per_second,
            (self.video_reader.frame_width, self.video_reader.frame_height),
            isColor=True,
        )
        if not stabilized_video_writer.isOpened():
            self.log_video_jitter_message(f"[ERROR] Failed to open writer: {stabilized_video_output_path}")
            return
        self.log_video_jitter_message(f"[EXPORT] Writing stabilized video to {stabilized_video_output_path}")
        total_frame_count = int(self.video_reader.frame_count)
        for video_frame_index in range(total_frame_count):
            stabilized_frame_path = self.get_stabilized_frame_path(video_frame_index)
            output_frame_array = None
            if stabilized_frame_path and os.path.isfile(stabilized_frame_path):
                stabilized_frame_image = cv2.imread(stabilized_frame_path, cv2.IMREAD_COLOR)
                if stabilized_frame_image is not None and stabilized_frame_image.shape[:2] == (
                    self.video_reader.frame_height,
                    self.video_reader.frame_width,
                ):
                    output_frame_array = stabilized_frame_image
                elif stabilized_frame_image is not None:
                    output_frame_array = cv2.resize(
                        stabilized_frame_image,
                        (self.video_reader.frame_width, self.video_reader.frame_height),
                        interpolation=cv2.INTER_AREA,
                    )
            if output_frame_array is None:
                output_frame_array = self.video_reader.read_frame(video_frame_index)
                if output_frame_array is None:
                    output_frame_array = np.zeros((self.video_reader.frame_height, self.video_reader.frame_width, 3), dtype=np.uint8)
            stabilized_video_writer.write(output_frame_array)
            if video_frame_index % 100 == 0:
                self.log_video_jitter_message(f"[EXPORT] Frame {video_frame_index}/{total_frame_count}")
        stabilized_video_writer.release()
        self.log_video_jitter_message("[EXPORT] Done.")
    #endregion

    #region HELPERS
    @staticmethod
    def create_video_jitter_state_toggle(parent_widget, toggle_label_text, toggle_boolean_variable):
        """Create a red/green checkbox face whose color is synchronized by the variable trace."""
        def synchronize_toggle_color(*_trace_args):
            try:
                toggle_is_enabled = bool(toggle_boolean_variable.get())
            except (tk.TclError, TypeError, ValueError):
                toggle_is_enabled = False
            toggle_background_color = (
                VIDEO_JITTER_STABILIZE_TOGGLE_ON_BG_COLOR
                if toggle_is_enabled
                else VIDEO_JITTER_STABILIZE_TOGGLE_OFF_BG_COLOR
            )
            toggle_active_background_color = (
                VIDEO_JITTER_STABILIZE_TOGGLE_ON_ACTIVE_BG_COLOR
                if toggle_is_enabled
                else VIDEO_JITTER_STABILIZE_TOGGLE_OFF_ACTIVE_BG_COLOR
            )
            state_toggle_button.configure(
                bg=toggle_background_color,
                activebackground=toggle_active_background_color,
                fg=VIDEO_JITTER_STABILIZE_TOGGLE_TEXT_COLOR,
                activeforeground=VIDEO_JITTER_STABILIZE_TOGGLE_TEXT_COLOR,
                selectcolor=toggle_background_color,
            )

        state_toggle_button = tk.Checkbutton(
            parent_widget,
            text=toggle_label_text,
            variable=toggle_boolean_variable,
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
    def create_video_jitter_validated_number_entry(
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
def run_video_jitter_stabilize():
    jitter_stabilize_root_window = tk.Tk()
    VideoJitterStabilizeApp(jitter_stabilize_root_window)
    jitter_stabilize_root_window.mainloop()


if __name__ == "__main__":
    run_video_jitter_stabilize()
#endregion
