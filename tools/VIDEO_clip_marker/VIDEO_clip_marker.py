"""
VERSION:: 20261219
STATUS:: working
DESCRIPTIONSHORT:: Video timeline marker review and clip export tool.
DESCRIPTIONLONG:: Tkinter and OpenCV video browser for scrubbing videos, placing frame markers, exporting pre/post marker clips, and using cached all-intra preview proxies for fast random seeking.
NAMESHORT:: Clip Marker
NAMELONG:: Video Clip Marker
"""

#region DOCS
# Workflow: select a video folder, scrub with the timeline or hotkeys, add frame
# markers, then export clips around markers using configured pre/post seconds and
# optional ffmpeg audio muxing. Preview proxies are per-video all-intra MJPEG AVI
# files cached in the system temp directory so random seeks stay fast. Marker
# sidecars use <video>_marker.json and retain the {"markers": [...]} format.
#endregion

#region IMPORT
import os
import json
import time
import hashlib
import tempfile
import threading
import cv2
import tkinter as tk
from tkinter import ttk
from tkinter import filedialog
from PIL import Image, ImageTk
import subprocess
import shutil
#endregion

#region CONST
# Constants
CLIP_MARKER_DEFAULT_CLIP_FRAME_COUNT = 73  # Default number of frames for each extracted clip (used for initial assumptions)
CLIP_MARKER_VIDEO_EXTENSIONS = ('.mp4', '.avi', '.mov', '.mkv')  # Extend as needed

# Preview proxy: a small all-intra MJPEG AVI decoded 1:1 from the source (same frame indices),
# so random seeks while scrubbing are cheap instead of decoding from the previous keyframe.
CLIP_MARKER_PROXY_CACHE_DIR = os.path.join(tempfile.gettempdir(), "VIDEO_clip_marker_preview_cache")
CLIP_MARKER_PROXY_SIZES = {"Off": 0, "240p": 240, "360p": 360, "480p": 480, "720p": 720}
CLIP_MARKER_PROXY_DEFAULT_SIZE = "360p"
CLIP_MARKER_PROXY_JPEG_QUALITY = 60
CLIP_MARKER_PROXY_FORMAT_VERSION = 1

# Timeline layout
CLIP_MARKER_TIMELINE_HEIGHT = 56
CLIP_MARKER_TIMELINE_PAD = 10
CLIP_MARKER_RULER_HEIGHT = 16
CLIP_MARKER_TICK_INTERVALS = (0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600)

CLIP_MARKER_PLAYHEAD_COLOR = "#00d0ff"
CLIP_MARKER_HINT_TEXT = ("Space play/pause  |  \u2190/\u2192 frame  |  Shift+\u2190/\u2192 1s  |  Home/End  |  "
             "M add marker  |  Del remove marker  |  [ ] prev/next marker  |  right-click marker to remove")

#endregion

#region TIME


def format_timecode(clip_marker_timecode_seconds):
    """Format seconds as HH:MM:SS.mmm."""
    clip_marker_timecode_total_milliseconds = int(round(max(0.0, float(clip_marker_timecode_seconds)) * 1000))
    clip_marker_timecode_hours, clip_marker_timecode_remaining_milliseconds = divmod(clip_marker_timecode_total_milliseconds, 3600000)
    clip_marker_timecode_minutes, clip_marker_timecode_remaining_milliseconds = divmod(clip_marker_timecode_remaining_milliseconds, 60000)
    clip_marker_timecode_seconds_part, clip_marker_timecode_milliseconds_part = divmod(clip_marker_timecode_remaining_milliseconds, 1000)
    return f"{clip_marker_timecode_hours:02d}:{clip_marker_timecode_minutes:02d}:{clip_marker_timecode_seconds_part:02d}.{clip_marker_timecode_milliseconds_part:03d}"


def format_ruler_label(ruler_label_seconds, ruler_tick_interval_seconds):
    """Compact ruler label: m:ss (or h:mm:ss), with tenths when ticks are sub-second."""
    ruler_label_seconds = max(0.0, float(ruler_label_seconds))
    if ruler_tick_interval_seconds < 1:
        ruler_label_whole_seconds, ruler_label_tenths = divmod(int(round(ruler_label_seconds * 10)), 10)
    else:
        ruler_label_whole_seconds, ruler_label_tenths = int(round(ruler_label_seconds)), None
    ruler_label_hours, ruler_label_remaining_seconds = divmod(ruler_label_whole_seconds, 3600)
    ruler_label_minutes, ruler_label_seconds_part = divmod(ruler_label_remaining_seconds, 60)
    ruler_label_text = f"{ruler_label_hours}:{ruler_label_minutes:02d}:{ruler_label_seconds_part:02d}" if ruler_label_hours else f"{ruler_label_minutes}:{ruler_label_seconds_part:02d}"
    return ruler_label_text if ruler_label_tenths is None else f"{ruler_label_text}.{ruler_label_tenths}"


def choose_tick_interval(timeline_duration_seconds, timeline_width_px, minimum_label_spacing_px=90):
    """Pick the smallest 'nice' tick interval (seconds) whose labels are at least minimum_label_spacing_px apart."""
    if timeline_duration_seconds <= 0 or timeline_width_px <= 0:
        return None
    timeline_pixels_per_second = timeline_width_px / timeline_duration_seconds
    for candidate_tick_interval_seconds in CLIP_MARKER_TICK_INTERVALS:
        if candidate_tick_interval_seconds * timeline_pixels_per_second >= minimum_label_spacing_px:
            return candidate_tick_interval_seconds
    return CLIP_MARKER_TICK_INTERVALS[-1]

#endregion

#region PROXY


def get_proxy_path(clip_marker_source_video_path, clip_marker_proxy_max_height, clip_marker_proxy_cache_dir_path=CLIP_MARKER_PROXY_CACHE_DIR):
    """Cache path for a preview proxy; keyed on source path, mtime, size and proxy settings."""
    source_file_stat = os.stat(clip_marker_source_video_path)
    proxy_cache_key_text = (f"{os.path.abspath(clip_marker_source_video_path)}|{source_file_stat.st_mtime_ns}|{source_file_stat.st_size}|"
           f"{clip_marker_proxy_max_height}|{CLIP_MARKER_PROXY_JPEG_QUALITY}|v{CLIP_MARKER_PROXY_FORMAT_VERSION}")
    proxy_cache_digest = hashlib.sha1(proxy_cache_key_text.encode("utf-8")).hexdigest()[:16]
    source_video_base_name = os.path.splitext(os.path.basename(clip_marker_source_video_path))[0][:40]
    return os.path.join(clip_marker_proxy_cache_dir_path, f"{source_video_base_name}_{clip_marker_proxy_max_height}p_{proxy_cache_digest}.avi")


class PreviewProxyBuilder(threading.Thread):
    """
    Background thread that decodes the source once and writes a downscaled MJPEG AVI.
    Every MJPEG frame is a keyframe, so seeking in the proxy is near-instant.
    Writes to a temp file and renames on success so partial proxies are never used.
    """

    def __init__(self, clip_marker_source_video_path, clip_marker_proxy_file_path, clip_marker_proxy_max_height, clip_marker_proxy_jpeg_quality=CLIP_MARKER_PROXY_JPEG_QUALITY):
        super().__init__(daemon=True)
        self.clip_marker_source_video_path = clip_marker_source_video_path
        self.clip_marker_proxy_file_path = clip_marker_proxy_file_path
        self.clip_marker_proxy_max_height = clip_marker_proxy_max_height
        self.clip_marker_proxy_jpeg_quality = clip_marker_proxy_jpeg_quality
        self.clip_marker_cancel_event = threading.Event()
        self.clip_marker_build_progress_ratio = 0.0
        self.clip_marker_frames_written_count = 0
        self.clip_marker_build_error_message = None
        self.clip_marker_build_finished = False

    def cancel(self):
        self.clip_marker_cancel_event.set()

    def run(self):
        temporary_proxy_output_path = f"{os.path.splitext(self.clip_marker_proxy_file_path)[0]}.part{os.getpid()}_{threading.get_ident()}.avi"
        source_video_capture = proxy_video_writer = None
        try:
            os.makedirs(os.path.dirname(self.clip_marker_proxy_file_path), exist_ok=True)
            source_video_capture = cv2.VideoCapture(self.clip_marker_source_video_path)
            if not source_video_capture.isOpened():
                raise RuntimeError("cannot open source")
            source_total_frame_count = max(1, int(source_video_capture.get(cv2.CAP_PROP_FRAME_COUNT)))
            source_video_fps = source_video_capture.get(cv2.CAP_PROP_FPS) or 30.0
            proxy_output_frame_size = None
            while not self.clip_marker_cancel_event.is_set():
                frame_read_success, decoded_video_frame = source_video_capture.read()
                if not frame_read_success:
                    break
                if proxy_output_frame_size is None:
                    # Size from the first decoded frame (handles rotation metadata)
                    source_frame_height_px, source_frame_width_px = decoded_video_frame.shape[:2]
                    proxy_resize_scale = min(1.0, self.clip_marker_proxy_max_height / max(source_frame_height_px, 1))
                    proxy_output_frame_size = (max(2, int(round(source_frame_width_px * proxy_resize_scale / 2)) * 2), max(2, int(round(source_frame_height_px * proxy_resize_scale / 2)) * 2))
                    proxy_video_writer = cv2.VideoWriter(temporary_proxy_output_path, cv2.VideoWriter_fourcc(*'MJPG'), source_video_fps, proxy_output_frame_size)
                    if not proxy_video_writer.isOpened():
                        raise RuntimeError("cannot create proxy writer")
                    proxy_video_writer.set(cv2.VIDEOWRITER_PROP_QUALITY, self.clip_marker_proxy_jpeg_quality)
                if (decoded_video_frame.shape[1], decoded_video_frame.shape[0]) != proxy_output_frame_size:
                    decoded_video_frame = cv2.resize(decoded_video_frame, proxy_output_frame_size, interpolation=cv2.INTER_AREA)
                proxy_video_writer.write(decoded_video_frame)
                self.clip_marker_frames_written_count += 1
                self.clip_marker_build_progress_ratio = min(1.0, self.clip_marker_frames_written_count / source_total_frame_count)
            if self.clip_marker_frames_written_count == 0 and not self.clip_marker_cancel_event.is_set():
                raise RuntimeError("no frames decoded")
        except Exception as proxy_build_exception:
            self.clip_marker_build_error_message = str(proxy_build_exception)
        finally:
            if proxy_video_writer is not None:
                proxy_video_writer.release()
            if source_video_capture is not None:
                source_video_capture.release()

        try:
            if self.clip_marker_build_error_message or self.clip_marker_cancel_event.is_set():
                if os.path.exists(temporary_proxy_output_path):
                    os.remove(temporary_proxy_output_path)
            else:
                os.replace(temporary_proxy_output_path, self.clip_marker_proxy_file_path)
                self.clip_marker_build_progress_ratio = 1.0
        except OSError as proxy_build_exception:
            self.clip_marker_build_error_message = self.clip_marker_build_error_message or str(proxy_build_exception)
        self.clip_marker_build_finished = True

#endregion

#region CLIP


class VideoReviewClipGenerator:
    #region UI
    def __init__(self, clip_marker_root_window):
        self.clip_marker_root_window = clip_marker_root_window
        self.clip_marker_root_window.title("Video Review - Set Marker - Export Clip Generator ")
        self.clip_marker_root_window.geometry("1280x860")
        self.clip_marker_root_window.minsize(800, 560)

        # --- Create and configure  ttk widgets ---
        clip_marker_ttk_style = ttk.Style(self.clip_marker_root_window)
        clip_marker_ttk_style.theme_use('clam')  # or another theme that supports overrides

        # General style for :
        clip_marker_ttk_style.configure(
            ".",
            background="black",
            foreground="white",
            fieldbackground="black",
            highlightthickness=0
        )
        clip_marker_ttk_style.configure("TFrame",
            background="black"
        )
        clip_marker_ttk_style.configure("TLabel",
            background="black",
            foreground="white"
        )
        clip_marker_ttk_style.configure("TButton",
            background="black",
            foreground="white"
        )
        clip_marker_ttk_style.configure("TScale",
            background="black",
            troughcolor="#333333"
        )
        clip_marker_ttk_style.configure("TEntry", insertcolor="white")
        clip_marker_ttk_style.configure("Time.TLabel", font=("Consolas", 18, "bold"), foreground=CLIP_MARKER_PLAYHEAD_COLOR)
        clip_marker_ttk_style.configure("Info.TLabel", font=("Consolas", 10), foreground="#bbbbbb")
        clip_marker_ttk_style.configure("Hint.TLabel", foreground="#777777")
        clip_marker_ttk_style.map("TButton",
                  background=[("active", "#444444")],
                  foreground=[("active", "white")])
        clip_marker_ttk_style.map("TCheckbutton", background=[("active", "#222222")])
        clip_marker_ttk_style.map("TCombobox",
                  fieldbackground=[("readonly", "black")],
                  foreground=[("readonly", "white")],
                  selectbackground=[("readonly", "black")],
                  selectforeground=[("readonly", "white")])
        self.clip_marker_root_window.option_add("*TCombobox*Listbox.background", "black")
        self.clip_marker_root_window.option_add("*TCombobox*Listbox.foreground", "white")

        # Main frames
        self.clip_marker_video_frame = ttk.Frame(self.clip_marker_root_window)
        self.clip_marker_video_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # Canvas for the video display
        self.clip_marker_video_canvas = tk.Canvas(self.clip_marker_video_frame, bg="black", highlightthickness=0)
        self.clip_marker_video_canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.clip_marker_video_canvas.bind("<Configure>", lambda canvas_configure_event: self._redisplay_last_frame())
        self.clip_marker_video_canvas.bind("<Button-1>", lambda canvas_click_event: self.clip_marker_root_window.focus_set())

        # Controls frame at bottom
        self.clip_marker_controls_frame = ttk.Frame(self.clip_marker_root_window)
        self.clip_marker_controls_frame.pack(side=tk.BOTTOM, fill=tk.X)

        # Info bar: playhead time, frame info, preview status
        self.clip_marker_info_frame = ttk.Frame(self.clip_marker_controls_frame)
        self.clip_marker_info_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(6, 0))
        self.clip_marker_time_label = ttk.Label(self.clip_marker_info_frame, text=f"{format_timecode(0)} / {format_timecode(0)}",
                                    style="Time.TLabel")
        self.clip_marker_time_label.pack(side=tk.LEFT)
        self.clip_marker_frame_label = ttk.Label(self.clip_marker_info_frame, text="Frame - / -", style="Info.TLabel")
        self.clip_marker_frame_label.pack(side=tk.LEFT, padx=(16, 0))
        self.clip_marker_preview_status_label = ttk.Label(self.clip_marker_info_frame, text="Preview: -", style="Info.TLabel")
        self.clip_marker_preview_status_label.pack(side=tk.RIGHT)

        # Timeline frame
        self.clip_marker_timeline_frame = ttk.Frame(self.clip_marker_controls_frame)
        self.clip_marker_timeline_frame.pack(side=tk.TOP, fill=tk.X, padx=5, pady=5)

        # Timeline canvas: time ruler, marker regions, marker lines and the playhead.
        # Click/drag to scrub, right-click a marker to remove it.
        self.clip_marker_timeline_canvas = tk.Canvas(self.clip_marker_timeline_frame, height=CLIP_MARKER_TIMELINE_HEIGHT, bg="black",
                                       highlightthickness=0, cursor="sb_h_double_arrow")
        self.clip_marker_timeline_canvas.pack(side=tk.TOP, fill=tk.X)
        self.clip_marker_timeline_canvas.bind("<Button-1>", self._on_timeline_press)
        self.clip_marker_timeline_canvas.bind("<B1-Motion>", self._on_timeline_drag)
        self.clip_marker_timeline_canvas.bind("<ButtonRelease-1>", self.on_scrub_end)
        self.clip_marker_timeline_canvas.bind("<Button-3>", self._on_timeline_right_click)
        self.clip_marker_timeline_canvas.bind("<Motion>", self._on_timeline_hover)
        self.clip_marker_timeline_canvas.bind("<Leave>", lambda timeline_leave_event: self.clip_marker_timeline_canvas.delete("hover"))

        # Buttons frame
        self.clip_marker_button_frame = ttk.Frame(self.clip_marker_controls_frame)
        self.clip_marker_button_frame.pack(side=tk.TOP, fill=tk.X, padx=5, pady=2)

        clip_marker_button_definitions = [
            ("clip_marker_select_folder_button", "Select Folder", self.select_folder),
            ("clip_marker_previous_video_button", "Previous", self.prev_video),
            ("clip_marker_play_pause_button", "Play", self.toggle_play_pause),
            ("clip_marker_next_video_button", "Next", self.next_video),
            ("clip_marker_add_marker_button", "Add Marker (M)", self.add_marker),
            ("clip_marker_delete_marker_button", "Delete Marker (Del)", self.delete_marker),
            ("clip_marker_export_clips_button", "Export Clips", self.export_clips),
        ]
        for clip_marker_button_column_index, (clip_marker_button_attribute_name, clip_marker_button_text, clip_marker_button_command) in enumerate(clip_marker_button_definitions):
            clip_marker_button_widget = ttk.Button(self.clip_marker_button_frame, text=clip_marker_button_text, command=clip_marker_button_command, takefocus=False)
            clip_marker_button_widget.grid(row=0, column=clip_marker_button_column_index, padx=5, pady=5)
            setattr(self, clip_marker_button_attribute_name, clip_marker_button_widget)
        self.clip_marker_button_frame.columnconfigure(len(clip_marker_button_definitions), weight=1)
        self.clip_marker_clear_cache_button = ttk.Button(self.clip_marker_button_frame, text="Clear Preview Cache",
                                          command=self.clear_preview_cache, takefocus=False)
        self.clip_marker_clear_cache_button.grid(row=0, column=len(clip_marker_button_definitions) + 1, padx=5, pady=5, sticky=tk.E)

        # Settings frame (clip range, audio export, preview proxy, playback speed)
        self.clip_marker_settings_frame = ttk.Frame(self.clip_marker_controls_frame)
        self.clip_marker_settings_frame.pack(side=tk.TOP, fill=tk.X, padx=5, pady=5)

        # Clip pre/post seconds
        ttk.Label(self.clip_marker_settings_frame, text="Clip pre (s):").grid(row=0, column=0, sticky=tk.E, padx=(0,4))
        self.clip_marker_pre_seconds_var = tk.DoubleVar(value=0.0)
        self.clip_marker_pre_seconds_entry = ttk.Entry(self.clip_marker_settings_frame, textvariable=self.clip_marker_pre_seconds_var, width=6)
        self.clip_marker_pre_seconds_entry.grid(row=0, column=1, sticky=tk.W, padx=(0,10))

        ttk.Label(self.clip_marker_settings_frame, text="Clip post (s):").grid(row=0, column=2, sticky=tk.E, padx=(0,4))
        # Default post seconds based on CLIP_MARKER_DEFAULT_CLIP_FRAME_COUNT and an assumed 30 fps until actual fps is known
        self.clip_marker_post_seconds_var = tk.DoubleVar(value=max(1.0, CLIP_MARKER_DEFAULT_CLIP_FRAME_COUNT / 30.0))
        self.clip_marker_post_seconds_entry = ttk.Entry(self.clip_marker_settings_frame, textvariable=self.clip_marker_post_seconds_var, width=6)
        self.clip_marker_post_seconds_entry.grid(row=0, column=3, sticky=tk.W, padx=(0,10))

        # Redraw highlight regions when clip range changes
        self.clip_marker_pre_seconds_var.trace_add("write", lambda *trace_args: self.draw_timeline_markers())
        self.clip_marker_post_seconds_var.trace_add("write", lambda *trace_args: self.draw_timeline_markers())
        for clip_marker_time_range_entry in (self.clip_marker_pre_seconds_entry, self.clip_marker_post_seconds_entry):
            clip_marker_time_range_entry.bind("<Return>", lambda time_entry_return_event: self.clip_marker_root_window.focus_set())

        # Include audio checkbox
        self.clip_marker_include_audio_var = tk.BooleanVar(value=False)
        self.clip_marker_include_audio_checkbutton = ttk.Checkbutton(self.clip_marker_settings_frame, text="Include audio in export",
                                                 variable=self.clip_marker_include_audio_var, takefocus=False)
        self.clip_marker_include_audio_checkbutton.grid(row=0, column=4, sticky=tk.W, padx=(0,10))

        # Preview proxy size
        ttk.Label(self.clip_marker_settings_frame, text="Preview proxy:").grid(row=0, column=5, sticky=tk.E, padx=(0,4))
        self.clip_marker_proxy_size_var = tk.StringVar(value=CLIP_MARKER_PROXY_DEFAULT_SIZE)
        self.clip_marker_proxy_size_combobox = ttk.Combobox(self.clip_marker_settings_frame, textvariable=self.clip_marker_proxy_size_var,
                                        values=list(CLIP_MARKER_PROXY_SIZES), state="readonly", width=6, takefocus=False)
        self.clip_marker_proxy_size_combobox.grid(row=0, column=6, sticky=tk.W, padx=(0,10))
        self.clip_marker_proxy_size_combobox.bind("<<ComboboxSelected>>", self._on_proxy_size_change)

        # Playback speed control
        ttk.Label(self.clip_marker_settings_frame, text="Playback speed:").grid(row=0, column=7, sticky=tk.E, padx=(0,4))
        self.clip_marker_playback_speed_var = tk.DoubleVar(value=1.0)
        self.clip_marker_playback_speed_scale = ttk.Scale(
            self.clip_marker_settings_frame,
            from_=0.25,
            to=3.0,
            orient="horizontal",
            command=self.on_speed_change,
            value=1.0,
            takefocus=False
        )
        self.clip_marker_playback_speed_scale.grid(row=0, column=8, sticky=tk.EW)
        self.clip_marker_settings_frame.columnconfigure(8, weight=1)
        self.clip_marker_speed_label = ttk.Label(self.clip_marker_settings_frame, text="1.00x")
        self.clip_marker_speed_label.grid(row=0, column=9, sticky=tk.W, padx=(6,0))

        # Status bar
        self.clip_marker_status_frame = ttk.Frame(self.clip_marker_controls_frame)
        self.clip_marker_status_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(0, 6))
        self.clip_marker_status_label = ttk.Label(self.clip_marker_status_frame, text="No folder selected.")
        self.clip_marker_status_label.pack(side=tk.LEFT)
        ttk.Label(self.clip_marker_status_frame, text=CLIP_MARKER_HINT_TEXT, style="Hint.TLabel").pack(side=tk.RIGHT)

        # Video/marker tracking
        self.clip_marker_video_file_paths = []
        self.clip_marker_current_video_index = 0
        self.clip_marker_video_capture = None
        self.clip_marker_frame_count = 0
        self.clip_marker_current_frame_index = 0
        self.clip_marker_is_playing = False
        self.clip_marker_was_playing_before_scrub = False  # track old state during scrubs
        self.clip_marker_video_fps = 30.0
        self.clip_marker_frame_markers = []

        # Preview / rendering state
        self.clip_marker_preview_capture = None
        self.clip_marker_proxy_builder = None
        self._clip_marker_last_read_frame_index = -2
        self._clip_marker_last_frame = None
        self._clip_marker_render_pending = False
        self._clip_marker_play_clock = None
        self._clip_marker_canvas_image_id = None

        # Hotkeys (ignored while typing in an entry)
        self._bind_key('<m>', lambda key_binding_event: self.add_marker())
        self._bind_key('<space>', lambda key_binding_event: self.toggle_play_pause())
        self._bind_key('<Left>', lambda key_binding_event: self.step_frames(-1))
        self._bind_key('<Right>', lambda key_binding_event: self.step_frames(1))
        self._bind_key('<Shift-Left>', lambda key_binding_event: self.step_frames(-int(round(self.clip_marker_video_fps or 30))))
        self._bind_key('<Shift-Right>', lambda key_binding_event: self.step_frames(int(round(self.clip_marker_video_fps or 30))))
        self._bind_key('<Home>', lambda key_binding_event: self.seek(0))
        self._bind_key('<End>', lambda key_binding_event: self.seek(self.clip_marker_frame_count - 1))
        self._bind_key('<Delete>', lambda key_binding_event: self.delete_marker())
        self._bind_key('<bracketleft>', lambda key_binding_event: self.jump_marker(-1))
        self._bind_key('<bracketright>', lambda key_binding_event: self.jump_marker(1))

        self.clip_marker_root_window.protocol("WM_DELETE_WINDOW", self.on_close)

        # Keep updating frames
        self.update_video()

        # Redraw markers on resize
        self.clip_marker_timeline_canvas.bind("<Configure>", lambda timeline_configure_event: self.draw_timeline_markers())

    #endregion

    #region UTIL
    def _bind_key(self, key_event_sequence, key_event_handler):
        def _callback(bound_key_event):
            if isinstance(bound_key_event.widget, (tk.Entry, ttk.Entry)):
                return None
            key_event_handler(bound_key_event)
            return "break"
        self.clip_marker_root_window.bind(key_event_sequence, _callback)

    @staticmethod
    def _get_float(float_variable, fallback_float_value=0.0):
        try:
            return float(float_variable.get())
        except Exception:
            return fallback_float_value

    def _current_video_path(self):
        return self.clip_marker_video_file_paths[self.clip_marker_current_video_index] if self.clip_marker_video_file_paths else None

    #endregion

    #region FILES
    def select_folder(self):
        selected_video_folder_path = filedialog.askdirectory()
        if selected_video_folder_path:
            # Gather all valid videos in the folder
            self.clip_marker_video_file_paths = [
                os.path.join(selected_video_folder_path, video_file_name)
                for video_file_name in os.listdir(selected_video_folder_path)
                if video_file_name.lower().endswith(CLIP_MARKER_VIDEO_EXTENSIONS)
            ]
            self.clip_marker_video_file_paths.sort()

            if not self.clip_marker_video_file_paths:
                self.clip_marker_status_label.config(text="No video files found in the folder.")
                return

            self.clip_marker_current_video_index = 0
            self.load_video(self.clip_marker_video_file_paths[self.clip_marker_current_video_index])

    def load_video(self, loaded_video_path):
        """Load a new video, release old capture, read marker data, reset timeline."""
        self.release_video()
        self.clip_marker_video_capture = cv2.VideoCapture(loaded_video_path)
        if not self.clip_marker_video_capture.isOpened():
            self.clip_marker_status_label.config(text=f"Cannot open video: {loaded_video_path}")
            self.clip_marker_video_capture = None
            return

        self.clip_marker_frame_count = int(self.clip_marker_video_capture.get(cv2.CAP_PROP_FRAME_COUNT))
        self.clip_marker_video_fps = self.clip_marker_video_capture.get(cv2.CAP_PROP_FPS) or 30.0
        self.clip_marker_current_frame_index = 0
        self.clip_marker_is_playing = False
        self.clip_marker_play_pause_button.config(text="Play")
        self._clip_marker_last_read_frame_index = -2
        self._clip_marker_last_frame = None
        self._clip_marker_play_clock = None

        # Adjust default post seconds to match actual fps when first loading a video, if user hasn't changed it
        try:
            if hasattr(self, 'clip_marker_post_seconds_var') and self.clip_marker_post_seconds_var.get() == max(1.0, CLIP_MARKER_DEFAULT_CLIP_FRAME_COUNT / 30.0):
                self.clip_marker_post_seconds_var.set(max(1.0, CLIP_MARKER_DEFAULT_CLIP_FRAME_COUNT / max(self.clip_marker_video_fps, 1e-6)))
        except Exception:
            pass

        # Load markers
        self.load_markers_from_json(loaded_video_path)

        loaded_video_file_name = os.path.basename(loaded_video_path)
        loaded_video_width_px = int(self.clip_marker_video_capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        loaded_video_height_px = int(self.clip_marker_video_capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.clip_marker_status_label.config(
            text=f"Loaded: {loaded_video_file_name}  ({self.clip_marker_current_video_index + 1}/{len(self.clip_marker_video_file_paths)})  {loaded_video_width_px}x{loaded_video_height_px}")

        self._start_preview_proxy(loaded_video_path)
        self.draw_timeline_markers()
        self.seek(0)

    def release_video(self):
        self._stop_proxy_builder()
        self._close_preview_cap()
        if self.clip_marker_video_capture and self.clip_marker_video_capture.isOpened():
            self.clip_marker_video_capture.release()
        self.clip_marker_video_capture = None
        self.clip_marker_is_playing = False

    def prev_video(self):
        if not self.clip_marker_video_file_paths:
            return
        self.clip_marker_current_video_index = (self.clip_marker_current_video_index - 1) % len(self.clip_marker_video_file_paths)
        self.load_video(self.clip_marker_video_file_paths[self.clip_marker_current_video_index])

    def next_video(self):
        if not self.clip_marker_video_file_paths:
            return
        self.clip_marker_current_video_index = (self.clip_marker_current_video_index + 1) % len(self.clip_marker_video_file_paths)
        self.load_video(self.clip_marker_video_file_paths[self.clip_marker_current_video_index])

    def on_close(self):
        self.release_video()
        self.clip_marker_root_window.destroy()

    #endregion

    #region PREVIEW
    def _set_preview_status(self, preview_status_text):
        self.clip_marker_preview_status_label.config(text=preview_status_text)

    def _start_preview_proxy(self, clip_marker_source_video_path):
        """Use a cached proxy if present, otherwise build one in the background."""
        self._stop_proxy_builder()
        self._close_preview_cap()
        selected_proxy_max_height = CLIP_MARKER_PROXY_SIZES.get(self.clip_marker_proxy_size_var.get(), 0)
        if not selected_proxy_max_height:
            self._set_preview_status("Preview: source (proxy off)")
            return
        try:
            generated_proxy_path = get_proxy_path(clip_marker_source_video_path, selected_proxy_max_height)
        except OSError as proxy_path_exception:
            self._set_preview_status(f"Preview: source (proxy error: {proxy_path_exception})")
            return
        if os.path.exists(generated_proxy_path):
            self._open_preview_cap(generated_proxy_path)
            return
        clip_marker_preview_proxy_builder = PreviewProxyBuilder(clip_marker_source_video_path, generated_proxy_path, selected_proxy_max_height)
        self.clip_marker_proxy_builder = clip_marker_preview_proxy_builder
        clip_marker_preview_proxy_builder.start()
        self._set_preview_status("Preview: building proxy 0%")
        self.clip_marker_root_window.after(200, lambda: self._poll_proxy_builder(clip_marker_preview_proxy_builder))

    def _poll_proxy_builder(self, clip_marker_preview_proxy_builder):
        if clip_marker_preview_proxy_builder is not self.clip_marker_proxy_builder:
            return
        if not clip_marker_preview_proxy_builder.clip_marker_build_finished:
            self._set_preview_status(f"Preview: building {clip_marker_preview_proxy_builder.clip_marker_proxy_max_height}p proxy {clip_marker_preview_proxy_builder.clip_marker_build_progress_ratio * 100:.0f}%")
            self.clip_marker_root_window.after(200, lambda: self._poll_proxy_builder(clip_marker_preview_proxy_builder))
            return
        self.clip_marker_proxy_builder = None
        if clip_marker_preview_proxy_builder.clip_marker_build_error_message:
            self._set_preview_status(f"Preview: source (proxy failed: {clip_marker_preview_proxy_builder.clip_marker_build_error_message})")
            print(f"Preview proxy failed for {clip_marker_preview_proxy_builder.clip_marker_source_video_path}: {clip_marker_preview_proxy_builder.clip_marker_build_error_message}")
        elif clip_marker_preview_proxy_builder.clip_marker_source_video_path == self._current_video_path():
            self._open_preview_cap(clip_marker_preview_proxy_builder.clip_marker_proxy_file_path)

    def _open_preview_cap(self, preview_proxy_path):
        preview_video_capture = cv2.VideoCapture(preview_proxy_path)
        if not preview_video_capture.isOpened():
            self._set_preview_status("Preview: source (cannot open proxy)")
            return
        self.clip_marker_preview_capture = preview_video_capture
        self._clip_marker_last_read_frame_index = -2
        # The proxy holds exactly the frames cv2 can decode; trust it over the container's estimate
        proxy_decoded_frame_count = int(preview_video_capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if proxy_decoded_frame_count > 0 and proxy_decoded_frame_count != self.clip_marker_frame_count:
            print(f"Frame count corrected from {self.clip_marker_frame_count} to {proxy_decoded_frame_count} (proxy)")
            self.clip_marker_frame_count = proxy_decoded_frame_count
            self.clip_marker_current_frame_index = min(self.clip_marker_current_frame_index, proxy_decoded_frame_count - 1)
            self.draw_timeline_markers()
            self.update_time_display()
        self._set_preview_status(f"Preview: {int(preview_video_capture.get(cv2.CAP_PROP_FRAME_HEIGHT))}p proxy (fast scrub)")

    def _close_preview_cap(self):
        if self.clip_marker_preview_capture is not None:
            self.clip_marker_preview_capture.release()
        self.clip_marker_preview_capture = None
        self._clip_marker_last_read_frame_index = -2

    def _stop_proxy_builder(self):
        if self.clip_marker_proxy_builder is not None:
            self.clip_marker_proxy_builder.cancel()
        self.clip_marker_proxy_builder = None

    def _on_proxy_size_change(self, proxy_size_change_event=None):
        self.clip_marker_root_window.focus_set()
        current_source_video_path = self._current_video_path()
        if self.clip_marker_video_capture and current_source_video_path:
            self._start_preview_proxy(current_source_video_path)

    def clear_preview_cache(self):
        """Delete cached proxy files, then rebuild the proxy for the current video."""
        self._stop_proxy_builder()
        self._close_preview_cap()
        removed_proxy_file_count = 0
        if os.path.isdir(CLIP_MARKER_PROXY_CACHE_DIR):
            for cached_proxy_file_name in os.listdir(CLIP_MARKER_PROXY_CACHE_DIR):
                if cached_proxy_file_name.lower().endswith(".avi"):
                    try:
                        os.remove(os.path.join(CLIP_MARKER_PROXY_CACHE_DIR, cached_proxy_file_name))
                        removed_proxy_file_count += 1
                    except OSError:
                        pass
        self.clip_marker_status_label.config(text=f"Cleared {removed_proxy_file_count} cached preview file(s) from {CLIP_MARKER_PROXY_CACHE_DIR}")
        current_source_video_path = self._current_video_path()
        if self.clip_marker_video_capture and current_source_video_path:
            self._start_preview_proxy(current_source_video_path)

    #endregion

    #region PLAYBACK
    def toggle_play_pause(self):
        """Toggle between playing and paused states."""
        self._clip_marker_play_clock = None
        if self.clip_marker_is_playing:
            # Currently playing -> pause
            self.clip_marker_is_playing = False
            self.clip_marker_play_pause_button.config(text="Play")
        else:
            # Currently paused -> play
            self.clip_marker_is_playing = True
            self.clip_marker_play_pause_button.config(text="Pause")

    def seek(self, clip_marker_target_frame_index):
        """Move the playhead to clip_marker_target_frame_index; the frame itself is rendered on idle (coalesces rapid seeks)."""
        if not self.clip_marker_video_capture or self.clip_marker_frame_count <= 0:
            return
        self.clip_marker_current_frame_index = max(0, min(int(clip_marker_target_frame_index), self.clip_marker_frame_count - 1))
        self._clip_marker_play_clock = None
        self._update_playhead()
        self.update_time_display()
        if not self._clip_marker_render_pending:
            self._clip_marker_render_pending = True
            self.clip_marker_root_window.after_idle(self._render_current_frame)

    def _render_current_frame(self):
        self._clip_marker_render_pending = False
        current_video_frame = self._read_frame(self.clip_marker_current_frame_index)
        if current_video_frame is not None:
            self.display_frame(current_video_frame)

    def step_frames(self, frame_step_delta):
        if self.clip_marker_is_playing:
            self.toggle_play_pause()
        self.seek(self.clip_marker_current_frame_index + frame_step_delta)

    def on_scrub(self, timeline_frame_value):
        """Called continuously as the user drags on the timeline."""
        self.seek(int(float(timeline_frame_value)))

    def on_scrub_start(self, timeline_scrub_event):
        """User clicked on the timeline: remember if we were playing, then pause."""
        self.clip_marker_was_playing_before_scrub = self.clip_marker_is_playing
        self.clip_marker_is_playing = False
        self.clip_marker_play_pause_button.config(text="Play")

    def on_scrub_end(self, timeline_scrub_event):
        """User released the mouse on the timeline: restore playing state if was playing."""
        self._clip_marker_play_clock = None
        if self.clip_marker_was_playing_before_scrub:
            self.clip_marker_is_playing = True
            self.clip_marker_play_pause_button.config(text="Pause")
        self.clip_marker_was_playing_before_scrub = False

    def _on_timeline_press(self, timeline_press_event):
        self.clip_marker_root_window.focus_set()
        self.on_scrub_start(timeline_press_event)
        self._on_timeline_drag(timeline_press_event)

    def _on_timeline_drag(self, timeline_drag_event):
        if self.clip_marker_frame_count <= 0:
            return
        self.on_scrub(self.x_to_frame(timeline_drag_event.x, self.clip_marker_timeline_canvas.winfo_width()))
        self._on_timeline_hover(timeline_drag_event)

    def _on_timeline_right_click(self, timeline_right_click_event):
        """Remove the marker closest to the click, if within a few pixels."""
        if not self.clip_marker_frame_markers or self.clip_marker_frame_count <= 0:
            return
        timeline_width_px = self.clip_marker_timeline_canvas.winfo_width()
        nearest_marker_frame = min(self.clip_marker_frame_markers, key=lambda marker_frame: abs(self.frame_to_x(marker_frame, timeline_width_px) - timeline_right_click_event.x))
        if abs(self.frame_to_x(nearest_marker_frame, timeline_width_px) - timeline_right_click_event.x) <= 8:
            self._remove_marker(nearest_marker_frame)

    def _on_timeline_hover(self, timeline_hover_event):
        clip_marker_timeline_canvas = self.clip_marker_timeline_canvas
        clip_marker_timeline_canvas.delete("hover")
        if self.clip_marker_frame_count <= 0:
            return
        timeline_width_px, timeline_height_px = clip_marker_timeline_canvas.winfo_width(), clip_marker_timeline_canvas.winfo_height()
        clip_marker_hover_frame_index = self.x_to_frame(timeline_hover_event.x, timeline_width_px)
        hover_x_coordinate = self.frame_to_x(clip_marker_hover_frame_index, timeline_width_px)
        clip_marker_timeline_canvas.create_line(hover_x_coordinate, CLIP_MARKER_RULER_HEIGHT, hover_x_coordinate, timeline_height_px, fill="#888888", dash=(2, 2), tags="hover")
        hover_text_on_right_side = hover_x_coordinate > timeline_width_px / 2
        clip_marker_timeline_canvas.create_text(hover_x_coordinate - 5 if hover_text_on_right_side else hover_x_coordinate + 5, timeline_height_px - 4, anchor="se" if hover_text_on_right_side else "sw",
                      text=f"{format_timecode(clip_marker_hover_frame_index / max(self.clip_marker_video_fps, 1e-6))}  f{clip_marker_hover_frame_index}",
                      fill="#cccccc", font=("Consolas", 8), tags="hover")
        clip_marker_timeline_canvas.tag_raise("playhead")

    #endregion

    #region MARKS
    def load_markers_from_json(self, clip_marker_source_video_path):
        """Load markers from <basename>_marker.json if it exists."""
        self.clip_marker_frame_markers = []
        marker_json_path = self.get_marker_json_path(clip_marker_source_video_path)
        if os.path.exists(marker_json_path):
            try:
                with open(marker_json_path, 'r') as marker_json_file:
                    marker_json_data = json.load(marker_json_file)
                self.clip_marker_frame_markers = marker_json_data.get('markers', [])
                self.clip_marker_frame_markers.sort()
                print(f"Loaded markers: {self.clip_marker_frame_markers} from {marker_json_path}")
            except Exception as marker_json_load_exception:
                print(f"Error loading markers: {marker_json_load_exception}")
        else:
            print(f"No markers found for {clip_marker_source_video_path}. Starting empty.")
        self.draw_timeline_markers()

    def save_markers_to_json(self, clip_marker_source_video_path):
        """Save markers to <basename>_marker.json."""
        marker_json_path = self.get_marker_json_path(clip_marker_source_video_path)
        marker_json_data = {'markers': self.clip_marker_frame_markers}
        try:
            with open(marker_json_path, 'w') as marker_json_file:
                json.dump(marker_json_data, marker_json_file, indent=2)
            print(f"Saved markers to {marker_json_path}: {self.clip_marker_frame_markers}")
        except Exception as marker_json_save_exception:
            print(f"Error saving markers: {marker_json_save_exception}")

    def get_marker_json_path(self, clip_marker_source_video_path):
        """Generate a path to store marker data (e.g., MyVideo_marker.json)."""
        video_folder_path = os.path.dirname(clip_marker_source_video_path)
        clip_marker_video_base_name = os.path.splitext(os.path.basename(clip_marker_source_video_path))[0]
        return os.path.join(video_folder_path, f"{clip_marker_video_base_name}_marker.json")

    def add_marker(self):
        """Add a marker at the current frame. Immediately save to JSON."""
        if not self.clip_marker_video_capture or not self.clip_marker_video_capture.isOpened():
            return
        new_marker_frame_index = self.clip_marker_current_frame_index
        if new_marker_frame_index not in self.clip_marker_frame_markers:
            self.clip_marker_frame_markers.append(new_marker_frame_index)
            self.clip_marker_frame_markers.sort()
            print(f"Marker added at frame {new_marker_frame_index}")
            current_source_video_path = self.clip_marker_video_file_paths[self.clip_marker_current_video_index]
            self.save_markers_to_json(current_source_video_path)
            self.draw_timeline_markers()
            self.update_time_display()

    def delete_marker(self):
        """Remove the marker nearest the playhead (within half a second)."""
        if not self.clip_marker_video_capture or not self.clip_marker_frame_markers:
            return
        nearest_marker_frame = min(self.clip_marker_frame_markers, key=lambda marker_frame: abs(marker_frame - self.clip_marker_current_frame_index))
        if abs(nearest_marker_frame - self.clip_marker_current_frame_index) > max(1, int(round(self.clip_marker_video_fps * 0.5))):
            self.clip_marker_status_label.config(text="No marker near the playhead to delete.")
            return
        self._remove_marker(nearest_marker_frame)

    def _remove_marker(self, target_marker_frame):
        self.clip_marker_frame_markers.remove(target_marker_frame)
        print(f"Marker removed at frame {target_marker_frame}")
        self.save_markers_to_json(self._current_video_path())
        self.draw_timeline_markers()
        self.update_time_display()

    def jump_marker(self, marker_jump_direction):
        """Seek to the next (direction > 0) or previous marker."""
        current_marker_frame_position = self.clip_marker_current_frame_index
        if marker_jump_direction > 0:
            marker_jump_candidates = [candidate_marker_frame for candidate_marker_frame in self.clip_marker_frame_markers if candidate_marker_frame > current_marker_frame_position]
            target_marker_frame = marker_jump_candidates[0] if marker_jump_candidates else None
        else:
            marker_jump_candidates = [candidate_marker_frame for candidate_marker_frame in self.clip_marker_frame_markers if candidate_marker_frame < current_marker_frame_position]
            target_marker_frame = marker_jump_candidates[-1] if marker_jump_candidates else None
        if target_marker_frame is not None:
            if self.clip_marker_is_playing:
                self.toggle_play_pause()
            self.seek(target_marker_frame)

    #endregion

    #region TIMELINE
    def frame_to_x(self, timeline_frame_index, timeline_width_px):
        timeline_usable_width_px = max(1, timeline_width_px - 2 * CLIP_MARKER_TIMELINE_PAD)
        timeline_position_fraction = timeline_frame_index / (self.clip_marker_frame_count - 1) if self.clip_marker_frame_count > 1 else 0.0
        return CLIP_MARKER_TIMELINE_PAD + timeline_position_fraction * timeline_usable_width_px

    def x_to_frame(self, x, timeline_width_px):
        timeline_usable_width_px = max(1, timeline_width_px - 2 * CLIP_MARKER_TIMELINE_PAD)
        timeline_position_fraction = min(1.0, max(0.0, (x - CLIP_MARKER_TIMELINE_PAD) / timeline_usable_width_px))
        return int(round(timeline_position_fraction * max(self.clip_marker_frame_count - 1, 0)))

    def draw_timeline_markers(self):
        """Draw the time ruler, markers with highlight regions (pre/post seconds) and the playhead."""
        clip_marker_timeline_canvas = self.clip_marker_timeline_canvas
        clip_marker_timeline_canvas.delete("all")
        if self.clip_marker_frame_count <= 0:
            return

        timeline_width_px = clip_marker_timeline_canvas.winfo_width()
        timeline_height_px = clip_marker_timeline_canvas.winfo_height()
        if timeline_width_px <= 2 * CLIP_MARKER_TIMELINE_PAD:
            return
        timeline_video_fps = max(self.clip_marker_video_fps, 1e-6)
        timeline_track_top_y = CLIP_MARKER_RULER_HEIGHT + 2

        # Track background
        clip_marker_timeline_canvas.create_rectangle(CLIP_MARKER_TIMELINE_PAD, timeline_track_top_y, timeline_width_px - CLIP_MARKER_TIMELINE_PAD, timeline_height_px - 1,
                           fill="#181818", outline="#333333")

        # Time ruler
        timeline_last_frame_index = max(self.clip_marker_frame_count - 1, 0)
        ruler_tick_interval_seconds = choose_tick_interval(timeline_last_frame_index / timeline_video_fps, timeline_width_px - 2 * CLIP_MARKER_TIMELINE_PAD)
        if ruler_tick_interval_seconds:
            minor_tick_interval_seconds = ruler_tick_interval_seconds / 5
            timeline_pixels_per_second = (timeline_width_px - 2 * CLIP_MARKER_TIMELINE_PAD) / max(timeline_last_frame_index / timeline_video_fps, 1e-6)
            if minor_tick_interval_seconds * timeline_pixels_per_second >= 6:
                ruler_tick_index = 0
                while ruler_tick_index * minor_tick_interval_seconds * timeline_video_fps <= timeline_last_frame_index:
                    if ruler_tick_index % 5:
                        x = self.frame_to_x(ruler_tick_index * minor_tick_interval_seconds * timeline_video_fps, timeline_width_px)
                        clip_marker_timeline_canvas.create_line(x, CLIP_MARKER_RULER_HEIGHT - 4, x, CLIP_MARKER_RULER_HEIGHT, fill="#444444")
                    ruler_tick_index += 1
            ruler_tick_index = 0
            while ruler_tick_index * ruler_tick_interval_seconds * timeline_video_fps <= timeline_last_frame_index:
                x = self.frame_to_x(ruler_tick_index * ruler_tick_interval_seconds * timeline_video_fps, timeline_width_px)
                clip_marker_timeline_canvas.create_line(x, CLIP_MARKER_RULER_HEIGHT - 9, x, CLIP_MARKER_RULER_HEIGHT, fill="#777777")
                if x + 40 < timeline_width_px:
                    clip_marker_timeline_canvas.create_text(x + 3, 0, anchor="nw", text=format_ruler_label(ruler_tick_index * ruler_tick_interval_seconds, ruler_tick_interval_seconds),
                                  fill="#999999", font=("Consolas", 8))
                ruler_tick_index += 1

        # Compute highlight length based on pre/post seconds settings
        clip_pre_seconds = max(0.0, self._get_float(self.clip_marker_pre_seconds_var, 0.0))
        clip_post_seconds = max(0.0, self._get_float(self.clip_marker_post_seconds_var, CLIP_MARKER_DEFAULT_CLIP_FRAME_COUNT / timeline_video_fps))
        clip_pre_frame_count = int(round(clip_pre_seconds * timeline_video_fps))
        clip_post_frame_count = int(round(clip_post_seconds * timeline_video_fps))

        for marker_export_index, marker_frame_index in enumerate(self.clip_marker_frame_markers):
            # Marker x position (red vertical line)
            x_marker = self.frame_to_x(marker_frame_index, timeline_width_px)

            # Highlight region from (marker - pre) to (marker + post)
            marker_clip_start_frame = max(marker_frame_index - clip_pre_frame_count, 0)
            marker_clip_end_frame = min(marker_frame_index + clip_post_frame_count, timeline_last_frame_index)
            x_start = self.frame_to_x(marker_clip_start_frame, timeline_width_px)
            x_end = self.frame_to_x(marker_clip_end_frame, timeline_width_px)

            # Draw the highlight rectangle first (e.g. orange stipple)
            if x_end > x_start:
                clip_marker_timeline_canvas.create_rectangle(
                    x_start, timeline_track_top_y + 1, x_end, timeline_height_px - 2,
                    fill="orange",
                    stipple="gray50",  # pseudo-transparency
                    outline=""
                )

            # Draw the red marker line on top, with its export index
            clip_marker_timeline_canvas.create_line(x_marker, timeline_track_top_y, x_marker, timeline_height_px, fill="red", width=2)
            clip_marker_timeline_canvas.create_text(x_marker + 3, timeline_track_top_y + 1, anchor="nw", text=str(marker_export_index),
                          fill="white", font=("Consolas", 8, "bold"))

        self._update_playhead()

    def _update_playhead(self):
        clip_marker_timeline_canvas = self.clip_marker_timeline_canvas
        clip_marker_timeline_canvas.delete("playhead")
        if self.clip_marker_frame_count <= 0:
            return
        playhead_x_coordinate = self.frame_to_x(self.clip_marker_current_frame_index, clip_marker_timeline_canvas.winfo_width())
        timeline_height_px = clip_marker_timeline_canvas.winfo_height()
        clip_marker_timeline_canvas.create_line(playhead_x_coordinate, CLIP_MARKER_RULER_HEIGHT - 4, playhead_x_coordinate, timeline_height_px, fill=CLIP_MARKER_PLAYHEAD_COLOR, width=2, tags="playhead")
        clip_marker_timeline_canvas.create_polygon(playhead_x_coordinate - 6, CLIP_MARKER_RULER_HEIGHT - 10, playhead_x_coordinate + 6, CLIP_MARKER_RULER_HEIGHT - 10, playhead_x_coordinate, CLIP_MARKER_RULER_HEIGHT - 2,
                         fill=CLIP_MARKER_PLAYHEAD_COLOR, outline="", tags="playhead")

    def update_time_display(self):
        """Show current playhead time / duration and frame info."""
        playback_video_fps = self.clip_marker_video_fps if self.clip_marker_video_fps and self.clip_marker_video_fps > 0 else 30.0
        clip_marker_video_duration_seconds = self.clip_marker_frame_count / playback_video_fps if self.clip_marker_frame_count > 0 else 0.0
        self.clip_marker_time_label.config(
            text=f"{format_timecode(self.clip_marker_current_frame_index / playback_video_fps)} / {format_timecode(clip_marker_video_duration_seconds)}")
        self.clip_marker_frame_label.config(
            text=f"Frame {self.clip_marker_current_frame_index} / {max(self.clip_marker_frame_count - 1, 0)}   "
                 f"{playback_video_fps:.3f} fps   Markers: {len(self.clip_marker_frame_markers)}")

    #endregion

    #region EXPORT
    def export_clips(self):
        """Export clips for each marker using configured pre/post seconds and optional audio."""
        if not self.clip_marker_video_file_paths:
            return
        export_source_video_path = self.clip_marker_video_file_paths[self.clip_marker_current_video_index]
        if not os.path.exists(export_source_video_path):
            print("Video file does not exist for exporting clips.")
            return

        # Save current markers
        self.save_markers_to_json(export_source_video_path)

        export_base_file_name = os.path.splitext(os.path.basename(export_source_video_path))[0]
        export_output_folder_path = os.path.dirname(export_source_video_path)

        # Reopen for exporting
        export_video_capture = cv2.VideoCapture(export_source_video_path)
        if not export_video_capture.isOpened():
            print("Could not open video for exporting clips.")
            return

        export_video_fps = export_video_capture.get(cv2.CAP_PROP_FPS) or self.clip_marker_video_fps
        export_frame_width_px = int(export_video_capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        export_frame_height_px = int(export_video_capture.get(cv2.CAP_PROP_FRAME_HEIGHT))

        # Compute pre/post frames from settings
        export_pre_seconds = max(0.0, self._get_float(self.clip_marker_pre_seconds_var, 0.0))
        export_post_seconds = max(0.0, self._get_float(self.clip_marker_post_seconds_var, CLIP_MARKER_DEFAULT_CLIP_FRAME_COUNT / max(export_video_fps, 1e-6)))
        export_pre_frame_count = int(round(export_pre_seconds * max(export_video_fps, 1e-6)))
        export_post_frame_count = int(round(export_post_seconds * max(export_video_fps, 1e-6)))

        for marker_export_index, current_marker_frame in enumerate(self.clip_marker_frame_markers):
            self.clip_marker_status_label.config(text=f"Exporting clip {marker_export_index + 1}/{len(self.clip_marker_frame_markers)}...")
            self.clip_marker_root_window.update_idletasks()
            export_clip_file_name = f"{export_base_file_name}_marker{marker_export_index}.mp4"
            export_clip_file_path = os.path.join(export_output_folder_path, export_clip_file_name)

            # Determine start and end frames based on pre/post settings
            export_start_frame = max(current_marker_frame - export_pre_frame_count, 0)
            export_end_frame = min(current_marker_frame + export_post_frame_count, self.clip_marker_frame_count - 1)

            export_video_fourcc = cv2.VideoWriter_fourcc(*'mp4v')
            export_video_writer = cv2.VideoWriter(export_clip_file_path, export_video_fourcc, export_video_fps, (export_frame_width_px, export_frame_height_px))

            export_video_capture.set(cv2.CAP_PROP_POS_FRAMES, export_start_frame)

            export_frames_written_count = 0
            export_total_frames_to_write = (export_end_frame - export_start_frame) + 1
            while export_frames_written_count < export_total_frames_to_write:
                export_frame_read_success, export_video_frame = export_video_capture.read()
                if not export_frame_read_success:
                    break
                export_video_writer.write(export_video_frame)
                export_frames_written_count += 1

            export_video_writer.release()
            print(f"Exported clip (video): {export_clip_file_path} | frames {export_start_frame}-{export_end_frame}")

            # If requested, attempt to include audio using ffmpeg
            if self.clip_marker_include_audio_var.get():
                self._mux_audio_segment(export_source_video_path, export_clip_file_path, export_start_frame, export_end_frame, export_video_fps)

        export_video_capture.release()
        print("All clips exported.")
        self.clip_marker_status_label.config(text=f"Exported {len(self.clip_marker_frame_markers)} clip(s) to {export_output_folder_path}")

    #endregion

    #region LOOP
    def update_video(self):
        """
        Called repeatedly to advance playback. Uses a wall clock so playback stays real-time:
        if decoding falls behind, intermediate frames are skipped instead of slowing down.
        """
        playback_update_delay_ms = 30
        if self.clip_marker_is_playing and self.clip_marker_video_capture and self.clip_marker_frame_count > 0:
            playback_video_fps = self.clip_marker_video_fps if self.clip_marker_video_fps and self.clip_marker_video_fps > 0 else 30.0
            playback_frame_rate = playback_video_fps * max(0.25, min(3.0, self._get_float(self.clip_marker_playback_speed_var, 1.0)))
            playback_now_timestamp = time.perf_counter()
            if self._clip_marker_play_clock is None:
                self._clip_marker_play_clock = (playback_now_timestamp, self.clip_marker_current_frame_index)
            playback_clock_start_time, playback_clock_start_frame = self._clip_marker_play_clock
            target_playback_frame_index = playback_clock_start_frame + int((playback_now_timestamp - playback_clock_start_time) * playback_frame_rate)
            if target_playback_frame_index >= self.clip_marker_frame_count:
                # Loop back to start
                target_playback_frame_index = 0
                self._clip_marker_play_clock = (playback_now_timestamp, 0)

            if target_playback_frame_index != self.clip_marker_current_frame_index:
                active_video_capture = self.clip_marker_preview_capture if self.clip_marker_preview_capture is not None else self.clip_marker_video_capture
                playback_skip_frame_count = target_playback_frame_index - self.clip_marker_current_frame_index - 1
                if 0 < playback_skip_frame_count <= 8 and self._clip_marker_last_read_frame_index == self.clip_marker_current_frame_index:
                    for skipped_frame_index in range(playback_skip_frame_count):
                        active_video_capture.grab()
                    self._clip_marker_last_read_frame_index += playback_skip_frame_count
                playback_video_frame = self._read_frame(target_playback_frame_index)
                if playback_video_frame is None and target_playback_frame_index > 0:
                    # Container reported more frames than decodable: loop back to start
                    target_playback_frame_index = 0
                    self._clip_marker_play_clock = (time.perf_counter(), 0)
                    playback_video_frame = self._read_frame(0)
                self.clip_marker_current_frame_index = target_playback_frame_index
                if playback_video_frame is not None:
                    self.display_frame(playback_video_frame)
                self._update_playhead()
                self.update_time_display()

            playback_clock_start_time, playback_clock_start_frame = self._clip_marker_play_clock
            next_frame_due_timestamp = playback_clock_start_time + (self.clip_marker_current_frame_index - playback_clock_start_frame + 1) / playback_frame_rate
            playback_update_delay_ms = int(max(1, min(250, (next_frame_due_timestamp - time.perf_counter()) * 1000)))

        self.clip_marker_root_window.after(playback_update_delay_ms, self.update_video)

    def on_speed_change(self, playback_speed_value):
        """Callback when playback speed slider moves."""
        try:
            clamped_playback_speed = float(playback_speed_value)
        except Exception:
            clamped_playback_speed = 1.0
        clamped_playback_speed = max(0.25, min(3.0, clamped_playback_speed))
        self.clip_marker_playback_speed_var.set(clamped_playback_speed)
        self.clip_marker_speed_label.config(text=f"{clamped_playback_speed:0.2f}x")
        self._clip_marker_play_clock = None

    def get_update_delay_ms(self):
        """Compute the delay in ms between frames based on fps and playback speed."""
        playback_video_fps = self.clip_marker_video_fps if self.clip_marker_video_fps and self.clip_marker_video_fps > 0 else 30.0
        clip_marker_playback_speed_multiplier = self.clip_marker_playback_speed_var.get() if hasattr(self, 'clip_marker_playback_speed_var') else 1.0
        effective_playback_fps = max(1e-3, playback_video_fps * max(0.25, min(3.0, clip_marker_playback_speed_multiplier)))
        playback_update_delay_ms = int(max(1, round(1000.0 / effective_playback_fps)))
        return playback_update_delay_ms

    def _mux_audio_segment(self, clip_marker_source_video_path, exported_clip_video_path, audio_start_frame, audio_end_frame, source_video_fps):
        """
        Use ffmpeg (if available) to mux the corresponding audio segment from the source
        into the clip video. If ffmpeg is not found, print a message and skip.
        """
        ffmpeg_executable_path = shutil.which("ffmpeg")
        if not ffmpeg_executable_path:
            print("ffmpeg not found in PATH. Skipping audio muxing for:", exported_clip_video_path)
            return

        audio_start_time_seconds = max(0.0, float(audio_start_frame) / max(source_video_fps, 1e-6))
        # end frame is inclusive, add one frame for end timestamp
        audio_end_time_seconds = float(audio_end_frame + 1) / max(source_video_fps, 1e-6)

        temporary_audio_file_path = exported_clip_video_path.replace('.mp4', '.__temp_audio.m4a')
        temporary_muxed_video_path = exported_clip_video_path.replace('.mp4', '.__temp_muxed.mp4')

        # Extract audio segment from source
        ffmpeg_extract_command = [
            ffmpeg_executable_path,
            '-y',
            '-ss', f"{audio_start_time_seconds:.6f}",
            '-to', f"{audio_end_time_seconds:.6f}",
            '-i', clip_marker_source_video_path,
            '-vn',
            '-acodec', 'copy',
            temporary_audio_file_path
        ]

        # Mux with the video clip
        ffmpeg_mux_command = [
            ffmpeg_executable_path,
            '-y',
            '-i', exported_clip_video_path,
            '-i', temporary_audio_file_path,
            '-c:v', 'copy',
            '-c:a', 'aac',
            '-shortest',
            temporary_muxed_video_path
        ]

        try:
            subprocess.run(ffmpeg_extract_command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            subprocess.run(ffmpeg_mux_command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            # Replace original clip with muxed version
            os.replace(temporary_muxed_video_path, exported_clip_video_path)
            if os.path.exists(temporary_audio_file_path):
                try:
                    os.remove(temporary_audio_file_path)
                except Exception:
                    pass
            print(f"Added audio to clip: {exported_clip_video_path}")
        except subprocess.CalledProcessError as ffmpeg_mux_exception:
            print(f"ffmpeg error during audio muxing: {ffmpeg_mux_exception}")
            # Cleanup temp files if exist
            for temporary_output_file_path in (temporary_audio_file_path, temporary_muxed_video_path):
                if os.path.exists(temporary_output_file_path):
                    try:
                        os.remove(temporary_output_file_path)
                    except Exception:
                        pass

    def _read_frame(self, clip_marker_target_frame_index):
        """
        Read a frame from the preview proxy (or the source if no proxy yet).
        Sequential reads skip the seek; the last frame is cached for redraws.
        """
        if clip_marker_target_frame_index == self._clip_marker_last_read_frame_index and self._clip_marker_last_frame is not None:
            return self._clip_marker_last_frame
        active_video_capture = self.clip_marker_preview_capture if self.clip_marker_preview_capture is not None else self.clip_marker_video_capture
        if active_video_capture is None:
            return None
        if clip_marker_target_frame_index != self._clip_marker_last_read_frame_index + 1:
            active_video_capture.set(cv2.CAP_PROP_POS_FRAMES, clip_marker_target_frame_index)
        frame_read_success, decoded_video_frame = active_video_capture.read()
        if not frame_read_success:
            self._clip_marker_last_read_frame_index = -2
            return None
        self._clip_marker_last_read_frame_index = clip_marker_target_frame_index
        self._clip_marker_last_frame = decoded_video_frame
        return decoded_video_frame

    def _redisplay_last_frame(self):
        if self._clip_marker_last_frame is not None:
            self.display_frame(self._clip_marker_last_frame)
        else:
            self.clip_marker_video_canvas.delete("all")
            self._clip_marker_canvas_image_id = None
            self.clip_marker_video_canvas.create_text(self.clip_marker_video_canvas.winfo_width() // 2, self.clip_marker_video_canvas.winfo_height() // 2,
                                    text="Select a folder of videos to begin", fill="#666666",
                                    font=("Segoe UI", 14))

    def display_frame(self, source_video_frame=None):
        """
        Display a single frame on the canvas, scaled to fit the canvas while keeping aspect ratio.
        If frame is None, read the frame at the current index.
        """
        if source_video_frame is None:
            source_video_frame = self._read_frame(self.clip_marker_current_frame_index)
            if source_video_frame is None:
                return

        video_canvas_width_px = self.clip_marker_video_canvas.winfo_width()
        video_canvas_height_px = self.clip_marker_video_canvas.winfo_height()
        if video_canvas_width_px > 1 and video_canvas_height_px > 1:
            source_frame_height_px, source_frame_width_px = source_video_frame.shape[:2]
            canvas_scale_factor = min(video_canvas_width_px / source_frame_width_px, video_canvas_height_px / source_frame_height_px)
            scaled_frame_size = (max(1, int(source_frame_width_px * canvas_scale_factor)), max(1, int(source_frame_height_px * canvas_scale_factor)))
            if scaled_frame_size != (source_frame_width_px, source_frame_height_px):
                resize_interpolation_mode = cv2.INTER_AREA if canvas_scale_factor < 1 else cv2.INTER_LINEAR
                source_video_frame = cv2.resize(source_video_frame, scaled_frame_size, interpolation=resize_interpolation_mode)

        # Convert to RGB, then to ImageTk
        tkinter_photo_image = ImageTk.PhotoImage(image=Image.fromarray(cv2.cvtColor(source_video_frame, cv2.COLOR_BGR2RGB)))
        self.clip_marker_video_canvas.clip_marker_photo_image_reference = tkinter_photo_image  # keep reference

        # Reuse a single canvas item instead of stacking a new image every frame
        clip_marker_canvas_center_x, clip_marker_canvas_center_y = video_canvas_width_px // 2, video_canvas_height_px // 2
        if self._clip_marker_canvas_image_id is None:
            self.clip_marker_video_canvas.delete("all")
            self._clip_marker_canvas_image_id = self.clip_marker_video_canvas.create_image(clip_marker_canvas_center_x, clip_marker_canvas_center_y, anchor=tk.CENTER, image=tkinter_photo_image)
        else:
            self.clip_marker_video_canvas.itemconfig(self._clip_marker_canvas_image_id, image=tkinter_photo_image)
            self.clip_marker_video_canvas.coords(self._clip_marker_canvas_image_id, clip_marker_canvas_center_x, clip_marker_canvas_center_y)

    #endregion
#endregion

#region MAIN


def main():
    clip_marker_root_window = tk.Tk()
    clip_marker_root_window.clip_marker_app_window = VideoReviewClipGenerator(clip_marker_root_window)
    clip_marker_root_window.mainloop()

if __name__ == "__main__":
    main()
#endregion
