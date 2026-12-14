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

# Constants
CLIP_FRAME_COUNT = 73  # Default number of frames for each extracted clip (used for initial assumptions)
VIDEO_EXTENSIONS = ('.mp4', '.avi', '.mov', '.mkv')  # Extend as needed

# Preview proxy: a small all-intra MJPEG AVI decoded 1:1 from the source (same frame indices),
# so random seeks while scrubbing are cheap instead of decoding from the previous keyframe.
PROXY_CACHE_DIR = os.path.join(tempfile.gettempdir(), "VIDEO_clip_marker_preview_cache")
PROXY_SIZES = {"Off": 0, "240p": 240, "360p": 360, "480p": 480, "720p": 720}
PROXY_DEFAULT = "360p"
PROXY_JPEG_QUALITY = 60
PROXY_VERSION = 1

# Timeline layout
TIMELINE_HEIGHT = 56
TIMELINE_PAD = 10
RULER_HEIGHT = 16
TICK_INTERVALS = (0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600)

PLAYHEAD_COLOR = "#00d0ff"
HINT_TEXT = ("Space play/pause  |  \u2190/\u2192 frame  |  Shift+\u2190/\u2192 1s  |  Home/End  |  "
             "M add marker  |  Del remove marker  |  [ ] prev/next marker  |  right-click marker to remove")


def format_timecode(seconds):
    """Format seconds as HH:MM:SS.mmm."""
    total_ms = int(round(max(0.0, float(seconds)) * 1000))
    h, rem = divmod(total_ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def format_ruler_label(seconds, interval):
    """Compact ruler label: m:ss (or h:mm:ss), with tenths when ticks are sub-second."""
    seconds = max(0.0, float(seconds))
    if interval < 1:
        whole, tenths = divmod(int(round(seconds * 10)), 10)
    else:
        whole, tenths = int(round(seconds)), None
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    text = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    return text if tenths is None else f"{text}.{tenths}"


def choose_tick_interval(duration, width_px, min_px=90):
    """Pick the smallest 'nice' tick interval (seconds) whose labels are at least min_px apart."""
    if duration <= 0 or width_px <= 0:
        return None
    px_per_sec = width_px / duration
    for interval in TICK_INTERVALS:
        if interval * px_per_sec >= min_px:
            return interval
    return TICK_INTERVALS[-1]


def get_proxy_path(video_path, max_height, cache_dir=PROXY_CACHE_DIR):
    """Cache path for a preview proxy; keyed on source path, mtime, size and proxy settings."""
    st = os.stat(video_path)
    key = (f"{os.path.abspath(video_path)}|{st.st_mtime_ns}|{st.st_size}|"
           f"{max_height}|{PROXY_JPEG_QUALITY}|v{PROXY_VERSION}")
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    base = os.path.splitext(os.path.basename(video_path))[0][:40]
    return os.path.join(cache_dir, f"{base}_{max_height}p_{digest}.avi")


class PreviewProxyBuilder(threading.Thread):
    """
    Background thread that decodes the source once and writes a downscaled MJPEG AVI.
    Every MJPEG frame is a keyframe, so seeking in the proxy is near-instant.
    Writes to a temp file and renames on success so partial proxies are never used.
    """

    def __init__(self, source_path, proxy_path, max_height, quality=PROXY_JPEG_QUALITY):
        super().__init__(daemon=True)
        self.source_path = source_path
        self.proxy_path = proxy_path
        self.max_height = max_height
        self.quality = quality
        self.cancel_event = threading.Event()
        self.progress = 0.0
        self.frames_written = 0
        self.error = None
        self.done = False

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        tmp_path = f"{os.path.splitext(self.proxy_path)[0]}.part{os.getpid()}_{threading.get_ident()}.avi"
        cap = writer = None
        try:
            os.makedirs(os.path.dirname(self.proxy_path), exist_ok=True)
            cap = cv2.VideoCapture(self.source_path)
            if not cap.isOpened():
                raise RuntimeError("cannot open source")
            total = max(1, int(cap.get(cv2.CAP_PROP_FRAME_COUNT)))
            fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
            size = None
            while not self.cancel_event.is_set():
                ret, frame = cap.read()
                if not ret:
                    break
                if size is None:
                    # Size from the first decoded frame (handles rotation metadata)
                    src_h, src_w = frame.shape[:2]
                    scale = min(1.0, self.max_height / max(src_h, 1))
                    size = (max(2, int(round(src_w * scale / 2)) * 2), max(2, int(round(src_h * scale / 2)) * 2))
                    writer = cv2.VideoWriter(tmp_path, cv2.VideoWriter_fourcc(*'MJPG'), fps, size)
                    if not writer.isOpened():
                        raise RuntimeError("cannot create proxy writer")
                    writer.set(cv2.VIDEOWRITER_PROP_QUALITY, self.quality)
                if (frame.shape[1], frame.shape[0]) != size:
                    frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
                writer.write(frame)
                self.frames_written += 1
                self.progress = min(1.0, self.frames_written / total)
            if self.frames_written == 0 and not self.cancel_event.is_set():
                raise RuntimeError("no frames decoded")
        except Exception as e:
            self.error = str(e)
        finally:
            if writer is not None:
                writer.release()
            if cap is not None:
                cap.release()

        try:
            if self.error or self.cancel_event.is_set():
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            else:
                os.replace(tmp_path, self.proxy_path)
                self.progress = 1.0
        except OSError as e:
            self.error = self.error or str(e)
        self.done = True


class VideoReviewClipGenerator:
    def __init__(self, root):
        self.root = root
        self.root.title("Video Review - Set Marker - Export Clip Generator ")
        self.root.geometry("1280x860")
        self.root.minsize(800, 560)

        # --- Create and configure  ttk widgets ---
        style = ttk.Style(self.root)
        style.theme_use('clam')  # or another theme that supports overrides

        # General style for :
        style.configure(
            ".",
            background="black",
            foreground="white",
            fieldbackground="black",
            highlightthickness=0
        )
        style.configure("TFrame",
            background="black"
        )
        style.configure("TLabel",
            background="black",
            foreground="white"
        )
        style.configure("TButton",
            background="black",
            foreground="white"
        )
        style.configure("TScale",
            background="black",
            troughcolor="#333333"
        )
        style.configure("TEntry", insertcolor="white")
        style.configure("Time.TLabel", font=("Consolas", 18, "bold"), foreground=PLAYHEAD_COLOR)
        style.configure("Info.TLabel", font=("Consolas", 10), foreground="#bbbbbb")
        style.configure("Hint.TLabel", foreground="#777777")
        style.map("TButton",
                  background=[("active", "#444444")],
                  foreground=[("active", "white")])
        style.map("TCheckbutton", background=[("active", "#222222")])
        style.map("TCombobox",
                  fieldbackground=[("readonly", "black")],
                  foreground=[("readonly", "white")],
                  selectbackground=[("readonly", "black")],
                  selectforeground=[("readonly", "white")])
        self.root.option_add("*TCombobox*Listbox.background", "black")
        self.root.option_add("*TCombobox*Listbox.foreground", "white")

        # Main frames
        self.video_frame = ttk.Frame(self.root)
        self.video_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # Canvas for the video display
        self.canvas = tk.Canvas(self.video_frame, bg="black", highlightthickness=0)
        self.canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.canvas.bind("<Configure>", lambda e: self._redisplay_last_frame())
        self.canvas.bind("<Button-1>", lambda e: self.root.focus_set())

        # Controls frame at bottom
        self.controls_frame = ttk.Frame(self.root)
        self.controls_frame.pack(side=tk.BOTTOM, fill=tk.X)

        # Info bar: playhead time, frame info, preview status
        self.info_frame = ttk.Frame(self.controls_frame)
        self.info_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(6, 0))
        self.time_label = ttk.Label(self.info_frame, text=f"{format_timecode(0)} / {format_timecode(0)}",
                                    style="Time.TLabel")
        self.time_label.pack(side=tk.LEFT)
        self.frame_label = ttk.Label(self.info_frame, text="Frame - / -", style="Info.TLabel")
        self.frame_label.pack(side=tk.LEFT, padx=(16, 0))
        self.preview_status_label = ttk.Label(self.info_frame, text="Preview: -", style="Info.TLabel")
        self.preview_status_label.pack(side=tk.RIGHT)

        # Timeline frame
        self.timeline_frame = ttk.Frame(self.controls_frame)
        self.timeline_frame.pack(side=tk.TOP, fill=tk.X, padx=5, pady=5)

        # Timeline canvas: time ruler, marker regions, marker lines and the playhead.
        # Click/drag to scrub, right-click a marker to remove it.
        self.marker_canvas = tk.Canvas(self.timeline_frame, height=TIMELINE_HEIGHT, bg="black",
                                       highlightthickness=0, cursor="sb_h_double_arrow")
        self.marker_canvas.pack(side=tk.TOP, fill=tk.X)
        self.marker_canvas.bind("<Button-1>", self._on_timeline_press)
        self.marker_canvas.bind("<B1-Motion>", self._on_timeline_drag)
        self.marker_canvas.bind("<ButtonRelease-1>", self.on_scrub_end)
        self.marker_canvas.bind("<Button-3>", self._on_timeline_right_click)
        self.marker_canvas.bind("<Motion>", self._on_timeline_hover)
        self.marker_canvas.bind("<Leave>", lambda e: self.marker_canvas.delete("hover"))

        # Buttons frame
        self.button_frame = ttk.Frame(self.controls_frame)
        self.button_frame.pack(side=tk.TOP, fill=tk.X, padx=5, pady=2)

        buttons = [
            ("select_folder_btn", "Select Folder", self.select_folder),
            ("prev_btn", "Previous", self.prev_video),
            ("play_pause_btn", "Play", self.toggle_play_pause),
            ("next_btn", "Next", self.next_video),
            ("marker_btn", "Add Marker (M)", self.add_marker),
            ("delete_marker_btn", "Delete Marker (Del)", self.delete_marker),
            ("export_btn", "Export Clips", self.export_clips),
        ]
        for col, (attr, text, cmd) in enumerate(buttons):
            btn = ttk.Button(self.button_frame, text=text, command=cmd, takefocus=False)
            btn.grid(row=0, column=col, padx=5, pady=5)
            setattr(self, attr, btn)
        self.button_frame.columnconfigure(len(buttons), weight=1)
        self.clear_cache_btn = ttk.Button(self.button_frame, text="Clear Preview Cache",
                                          command=self.clear_preview_cache, takefocus=False)
        self.clear_cache_btn.grid(row=0, column=len(buttons) + 1, padx=5, pady=5, sticky=tk.E)

        # Settings frame (clip range, audio export, preview proxy, playback speed)
        self.settings_frame = ttk.Frame(self.controls_frame)
        self.settings_frame.pack(side=tk.TOP, fill=tk.X, padx=5, pady=5)

        # Clip pre/post seconds
        ttk.Label(self.settings_frame, text="Clip pre (s):").grid(row=0, column=0, sticky=tk.E, padx=(0,4))
        self.pre_seconds_var = tk.DoubleVar(value=0.0)
        self.pre_entry = ttk.Entry(self.settings_frame, textvariable=self.pre_seconds_var, width=6)
        self.pre_entry.grid(row=0, column=1, sticky=tk.W, padx=(0,10))

        ttk.Label(self.settings_frame, text="Clip post (s):").grid(row=0, column=2, sticky=tk.E, padx=(0,4))
        # Default post seconds based on CLIP_FRAME_COUNT and an assumed 30 fps until actual fps is known
        self.post_seconds_var = tk.DoubleVar(value=max(1.0, CLIP_FRAME_COUNT / 30.0))
        self.post_entry = ttk.Entry(self.settings_frame, textvariable=self.post_seconds_var, width=6)
        self.post_entry.grid(row=0, column=3, sticky=tk.W, padx=(0,10))

        # Redraw highlight regions when clip range changes
        self.pre_seconds_var.trace_add("write", lambda *a: self.draw_timeline_markers())
        self.post_seconds_var.trace_add("write", lambda *a: self.draw_timeline_markers())
        for entry in (self.pre_entry, self.post_entry):
            entry.bind("<Return>", lambda e: self.root.focus_set())

        # Include audio checkbox
        self.include_audio_var = tk.BooleanVar(value=False)
        self.include_audio_chk = ttk.Checkbutton(self.settings_frame, text="Include audio in export",
                                                 variable=self.include_audio_var, takefocus=False)
        self.include_audio_chk.grid(row=0, column=4, sticky=tk.W, padx=(0,10))

        # Preview proxy size
        ttk.Label(self.settings_frame, text="Preview proxy:").grid(row=0, column=5, sticky=tk.E, padx=(0,4))
        self.proxy_size_var = tk.StringVar(value=PROXY_DEFAULT)
        self.proxy_combo = ttk.Combobox(self.settings_frame, textvariable=self.proxy_size_var,
                                        values=list(PROXY_SIZES), state="readonly", width=6, takefocus=False)
        self.proxy_combo.grid(row=0, column=6, sticky=tk.W, padx=(0,10))
        self.proxy_combo.bind("<<ComboboxSelected>>", self._on_proxy_size_change)

        # Playback speed control
        ttk.Label(self.settings_frame, text="Playback speed:").grid(row=0, column=7, sticky=tk.E, padx=(0,4))
        self.playback_speed_var = tk.DoubleVar(value=1.0)
        self.playback_speed_scale = ttk.Scale(
            self.settings_frame,
            from_=0.25,
            to=3.0,
            orient="horizontal",
            command=self.on_speed_change,
            value=1.0,
            takefocus=False
        )
        self.playback_speed_scale.grid(row=0, column=8, sticky=tk.EW)
        self.settings_frame.columnconfigure(8, weight=1)
        self.speed_label = ttk.Label(self.settings_frame, text="1.00x")
        self.speed_label.grid(row=0, column=9, sticky=tk.W, padx=(6,0))

        # Status bar
        self.status_frame = ttk.Frame(self.controls_frame)
        self.status_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(0, 6))
        self.status_label = ttk.Label(self.status_frame, text="No folder selected.")
        self.status_label.pack(side=tk.LEFT)
        ttk.Label(self.status_frame, text=HINT_TEXT, style="Hint.TLabel").pack(side=tk.RIGHT)

        # Video/marker tracking
        self.video_files = []
        self.current_video_index = 0
        self.cap = None
        self.frame_count = 0
        self.current_frame_index = 0
        self.is_playing = False
        self.was_playing = False  # track old state during scrubs
        self.fps = 30.0
        self.markers = []

        # Preview / rendering state
        self.preview_cap = None
        self.proxy_builder = None
        self._last_read_index = -2
        self._last_frame = None
        self._render_pending = False
        self._play_clock = None
        self._canvas_image_id = None

        # Hotkeys (ignored while typing in an entry)
        self._bind_key('<m>', lambda e: self.add_marker())
        self._bind_key('<space>', lambda e: self.toggle_play_pause())
        self._bind_key('<Left>', lambda e: self.step_frames(-1))
        self._bind_key('<Right>', lambda e: self.step_frames(1))
        self._bind_key('<Shift-Left>', lambda e: self.step_frames(-int(round(self.fps or 30))))
        self._bind_key('<Shift-Right>', lambda e: self.step_frames(int(round(self.fps or 30))))
        self._bind_key('<Home>', lambda e: self.seek(0))
        self._bind_key('<End>', lambda e: self.seek(self.frame_count - 1))
        self._bind_key('<Delete>', lambda e: self.delete_marker())
        self._bind_key('<bracketleft>', lambda e: self.jump_marker(-1))
        self._bind_key('<bracketright>', lambda e: self.jump_marker(1))

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        # Keep updating frames
        self.update_video()

        # Redraw markers on resize
        self.marker_canvas.bind("<Configure>", lambda e: self.draw_timeline_markers())

    def _bind_key(self, sequence, handler):
        def _callback(event):
            if isinstance(event.widget, (tk.Entry, ttk.Entry)):
                return None
            handler(event)
            return "break"
        self.root.bind(sequence, _callback)

    @staticmethod
    def _get_float(var, default=0.0):
        try:
            return float(var.get())
        except Exception:
            return default

    def _current_video_path(self):
        return self.video_files[self.current_video_index] if self.video_files else None

    # --------------------------------------------------------------------------
    # Video/File Management
    # --------------------------------------------------------------------------
    def select_folder(self):
        folder_selected = filedialog.askdirectory()
        if folder_selected:
            # Gather all valid videos in the folder
            self.video_files = [
                os.path.join(folder_selected, f)
                for f in os.listdir(folder_selected)
                if f.lower().endswith(VIDEO_EXTENSIONS)
            ]
            self.video_files.sort()

            if not self.video_files:
                self.status_label.config(text="No video files found in the folder.")
                return

            self.current_video_index = 0
            self.load_video(self.video_files[self.current_video_index])

    def load_video(self, video_path):
        """Load a new video, release old capture, read marker data, reset timeline."""
        self.release_video()
        self.cap = cv2.VideoCapture(video_path)
        if not self.cap.isOpened():
            self.status_label.config(text=f"Cannot open video: {video_path}")
            self.cap = None
            return

        self.frame_count = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.current_frame_index = 0
        self.is_playing = False
        self.play_pause_btn.config(text="Play")
        self._last_read_index = -2
        self._last_frame = None
        self._play_clock = None

        # Adjust default post seconds to match actual fps when first loading a video, if user hasn't changed it
        try:
            if hasattr(self, 'post_seconds_var') and self.post_seconds_var.get() == max(1.0, CLIP_FRAME_COUNT / 30.0):
                self.post_seconds_var.set(max(1.0, CLIP_FRAME_COUNT / max(self.fps, 1e-6)))
        except Exception:
            pass

        # Load markers
        self.load_markers_from_json(video_path)

        filename = os.path.basename(video_path)
        width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.status_label.config(
            text=f"Loaded: {filename}  ({self.current_video_index + 1}/{len(self.video_files)})  {width}x{height}")

        self._start_preview_proxy(video_path)
        self.draw_timeline_markers()
        self.seek(0)

    def release_video(self):
        self._stop_proxy_builder()
        self._close_preview_cap()
        if self.cap and self.cap.isOpened():
            self.cap.release()
        self.cap = None
        self.is_playing = False

    def prev_video(self):
        if not self.video_files:
            return
        self.current_video_index = (self.current_video_index - 1) % len(self.video_files)
        self.load_video(self.video_files[self.current_video_index])

    def next_video(self):
        if not self.video_files:
            return
        self.current_video_index = (self.current_video_index + 1) % len(self.video_files)
        self.load_video(self.video_files[self.current_video_index])

    def on_close(self):
        self.release_video()
        self.root.destroy()

    # --------------------------------------------------------------------------
    # Preview Proxy (fast scrubbing)
    # --------------------------------------------------------------------------
    def _set_preview_status(self, text):
        self.preview_status_label.config(text=text)

    def _start_preview_proxy(self, video_path):
        """Use a cached proxy if present, otherwise build one in the background."""
        self._stop_proxy_builder()
        self._close_preview_cap()
        max_height = PROXY_SIZES.get(self.proxy_size_var.get(), 0)
        if not max_height:
            self._set_preview_status("Preview: source (proxy off)")
            return
        try:
            proxy_path = get_proxy_path(video_path, max_height)
        except OSError as e:
            self._set_preview_status(f"Preview: source (proxy error: {e})")
            return
        if os.path.exists(proxy_path):
            self._open_preview_cap(proxy_path)
            return
        builder = PreviewProxyBuilder(video_path, proxy_path, max_height)
        self.proxy_builder = builder
        builder.start()
        self._set_preview_status("Preview: building proxy 0%")
        self.root.after(200, lambda: self._poll_proxy_builder(builder))

    def _poll_proxy_builder(self, builder):
        if builder is not self.proxy_builder:
            return
        if not builder.done:
            self._set_preview_status(f"Preview: building {builder.max_height}p proxy {builder.progress * 100:.0f}%")
            self.root.after(200, lambda: self._poll_proxy_builder(builder))
            return
        self.proxy_builder = None
        if builder.error:
            self._set_preview_status(f"Preview: source (proxy failed: {builder.error})")
            print(f"Preview proxy failed for {builder.source_path}: {builder.error}")
        elif builder.source_path == self._current_video_path():
            self._open_preview_cap(builder.proxy_path)

    def _open_preview_cap(self, proxy_path):
        cap = cv2.VideoCapture(proxy_path)
        if not cap.isOpened():
            self._set_preview_status("Preview: source (cannot open proxy)")
            return
        self.preview_cap = cap
        self._last_read_index = -2
        # The proxy holds exactly the frames cv2 can decode; trust it over the container's estimate
        proxy_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if proxy_frames > 0 and proxy_frames != self.frame_count:
            print(f"Frame count corrected from {self.frame_count} to {proxy_frames} (proxy)")
            self.frame_count = proxy_frames
            self.current_frame_index = min(self.current_frame_index, proxy_frames - 1)
            self.draw_timeline_markers()
            self.update_time_display()
        self._set_preview_status(f"Preview: {int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))}p proxy (fast scrub)")

    def _close_preview_cap(self):
        if self.preview_cap is not None:
            self.preview_cap.release()
        self.preview_cap = None
        self._last_read_index = -2

    def _stop_proxy_builder(self):
        if self.proxy_builder is not None:
            self.proxy_builder.cancel()
        self.proxy_builder = None

    def _on_proxy_size_change(self, event=None):
        self.root.focus_set()
        video_path = self._current_video_path()
        if self.cap and video_path:
            self._start_preview_proxy(video_path)

    def clear_preview_cache(self):
        """Delete cached proxy files, then rebuild the proxy for the current video."""
        self._stop_proxy_builder()
        self._close_preview_cap()
        removed = 0
        if os.path.isdir(PROXY_CACHE_DIR):
            for name in os.listdir(PROXY_CACHE_DIR):
                if name.lower().endswith(".avi"):
                    try:
                        os.remove(os.path.join(PROXY_CACHE_DIR, name))
                        removed += 1
                    except OSError:
                        pass
        self.status_label.config(text=f"Cleared {removed} cached preview file(s) from {PROXY_CACHE_DIR}")
        video_path = self._current_video_path()
        if self.cap and video_path:
            self._start_preview_proxy(video_path)

    # --------------------------------------------------------------------------
    # Play/Pause, Seeking and Scrubbing
    # --------------------------------------------------------------------------
    def toggle_play_pause(self):
        """Toggle between playing and paused states."""
        self._play_clock = None
        if self.is_playing:
            # Currently playing -> pause
            self.is_playing = False
            self.play_pause_btn.config(text="Play")
        else:
            # Currently paused -> play
            self.is_playing = True
            self.play_pause_btn.config(text="Pause")

    def seek(self, frame_idx):
        """Move the playhead to frame_idx; the frame itself is rendered on idle (coalesces rapid seeks)."""
        if not self.cap or self.frame_count <= 0:
            return
        self.current_frame_index = max(0, min(int(frame_idx), self.frame_count - 1))
        self._play_clock = None
        self._update_playhead()
        self.update_time_display()
        if not self._render_pending:
            self._render_pending = True
            self.root.after_idle(self._render_current_frame)

    def _render_current_frame(self):
        self._render_pending = False
        frame = self._read_frame(self.current_frame_index)
        if frame is not None:
            self.display_frame(frame)

    def step_frames(self, delta):
        if self.is_playing:
            self.toggle_play_pause()
        self.seek(self.current_frame_index + delta)

    def on_scrub(self, value):
        """Called continuously as the user drags on the timeline."""
        self.seek(int(float(value)))

    def on_scrub_start(self, event):
        """User clicked on the timeline: remember if we were playing, then pause."""
        self.was_playing = self.is_playing
        self.is_playing = False
        self.play_pause_btn.config(text="Play")

    def on_scrub_end(self, event):
        """User released the mouse on the timeline: restore playing state if was playing."""
        self._play_clock = None
        if self.was_playing:
            self.is_playing = True
            self.play_pause_btn.config(text="Pause")
        self.was_playing = False

    def _on_timeline_press(self, event):
        self.root.focus_set()
        self.on_scrub_start(event)
        self._on_timeline_drag(event)

    def _on_timeline_drag(self, event):
        if self.frame_count <= 0:
            return
        self.on_scrub(self.x_to_frame(event.x, self.marker_canvas.winfo_width()))
        self._on_timeline_hover(event)

    def _on_timeline_right_click(self, event):
        """Remove the marker closest to the click, if within a few pixels."""
        if not self.markers or self.frame_count <= 0:
            return
        width = self.marker_canvas.winfo_width()
        nearest = min(self.markers, key=lambda m: abs(self.frame_to_x(m, width) - event.x))
        if abs(self.frame_to_x(nearest, width) - event.x) <= 8:
            self._remove_marker(nearest)

    def _on_timeline_hover(self, event):
        c = self.marker_canvas
        c.delete("hover")
        if self.frame_count <= 0:
            return
        width, height = c.winfo_width(), c.winfo_height()
        frame = self.x_to_frame(event.x, width)
        x = self.frame_to_x(frame, width)
        c.create_line(x, RULER_HEIGHT, x, height, fill="#888888", dash=(2, 2), tags="hover")
        right_side = x > width / 2
        c.create_text(x - 5 if right_side else x + 5, height - 4, anchor="se" if right_side else "sw",
                      text=f"{format_timecode(frame / max(self.fps, 1e-6))}  f{frame}",
                      fill="#cccccc", font=("Consolas", 8), tags="hover")
        c.tag_raise("playhead")

    # --------------------------------------------------------------------------
    # Marker Management
    # --------------------------------------------------------------------------
    def load_markers_from_json(self, video_path):
        """Load markers from <basename>_marker.json if it exists."""
        self.markers = []
        json_path = self.get_marker_json_path(video_path)
        if os.path.exists(json_path):
            try:
                with open(json_path, 'r') as f:
                    data = json.load(f)
                self.markers = data.get('markers', [])
                self.markers.sort()
                print(f"Loaded markers: {self.markers} from {json_path}")
            except Exception as e:
                print(f"Error loading markers: {e}")
        else:
            print(f"No markers found for {video_path}. Starting empty.")
        self.draw_timeline_markers()

    def save_markers_to_json(self, video_path):
        """Save markers to <basename>_marker.json."""
        json_path = self.get_marker_json_path(video_path)
        data = {'markers': self.markers}
        try:
            with open(json_path, 'w') as f:
                json.dump(data, f, indent=2)
            print(f"Saved markers to {json_path}: {self.markers}")
        except Exception as e:
            print(f"Error saving markers: {e}")

    def get_marker_json_path(self, video_path):
        """Generate a path to store marker data (e.g., MyVideo_marker.json)."""
        folder = os.path.dirname(video_path)
        base_name = os.path.splitext(os.path.basename(video_path))[0]
        return os.path.join(folder, f"{base_name}_marker.json")

    def add_marker(self):
        """Add a marker at the current frame. Immediately save to JSON."""
        if not self.cap or not self.cap.isOpened():
            return
        frame_idx = self.current_frame_index
        if frame_idx not in self.markers:
            self.markers.append(frame_idx)
            self.markers.sort()
            print(f"Marker added at frame {frame_idx}")
            video_path = self.video_files[self.current_video_index]
            self.save_markers_to_json(video_path)
            self.draw_timeline_markers()
            self.update_time_display()

    def delete_marker(self):
        """Remove the marker nearest the playhead (within half a second)."""
        if not self.cap or not self.markers:
            return
        nearest = min(self.markers, key=lambda m: abs(m - self.current_frame_index))
        if abs(nearest - self.current_frame_index) > max(1, int(round(self.fps * 0.5))):
            self.status_label.config(text="No marker near the playhead to delete.")
            return
        self._remove_marker(nearest)

    def _remove_marker(self, marker_frame):
        self.markers.remove(marker_frame)
        print(f"Marker removed at frame {marker_frame}")
        self.save_markers_to_json(self._current_video_path())
        self.draw_timeline_markers()
        self.update_time_display()

    def jump_marker(self, direction):
        """Seek to the next (direction > 0) or previous marker."""
        cur = self.current_frame_index
        if direction > 0:
            candidates = [m for m in self.markers if m > cur]
            target = candidates[0] if candidates else None
        else:
            candidates = [m for m in self.markers if m < cur]
            target = candidates[-1] if candidates else None
        if target is not None:
            if self.is_playing:
                self.toggle_play_pause()
            self.seek(target)

    # --------------------------------------------------------------------------
    # Timeline / Marker Visualization
    # --------------------------------------------------------------------------
    def frame_to_x(self, frame, width):
        usable = max(1, width - 2 * TIMELINE_PAD)
        frac = frame / (self.frame_count - 1) if self.frame_count > 1 else 0.0
        return TIMELINE_PAD + frac * usable

    def x_to_frame(self, x, width):
        usable = max(1, width - 2 * TIMELINE_PAD)
        frac = min(1.0, max(0.0, (x - TIMELINE_PAD) / usable))
        return int(round(frac * max(self.frame_count - 1, 0)))

    def draw_timeline_markers(self):
        """Draw the time ruler, markers with highlight regions (pre/post seconds) and the playhead."""
        c = self.marker_canvas
        c.delete("all")
        if self.frame_count <= 0:
            return

        width = c.winfo_width()
        height = c.winfo_height()
        if width <= 2 * TIMELINE_PAD:
            return
        fps = max(self.fps, 1e-6)
        track_top = RULER_HEIGHT + 2

        # Track background
        c.create_rectangle(TIMELINE_PAD, track_top, width - TIMELINE_PAD, height - 1,
                           fill="#181818", outline="#333333")

        # Time ruler
        last_frame = max(self.frame_count - 1, 0)
        interval = choose_tick_interval(last_frame / fps, width - 2 * TIMELINE_PAD)
        if interval:
            minor = interval / 5
            px_per_sec = (width - 2 * TIMELINE_PAD) / max(last_frame / fps, 1e-6)
            if minor * px_per_sec >= 6:
                k = 0
                while k * minor * fps <= last_frame:
                    if k % 5:
                        x = self.frame_to_x(k * minor * fps, width)
                        c.create_line(x, RULER_HEIGHT - 4, x, RULER_HEIGHT, fill="#444444")
                    k += 1
            k = 0
            while k * interval * fps <= last_frame:
                x = self.frame_to_x(k * interval * fps, width)
                c.create_line(x, RULER_HEIGHT - 9, x, RULER_HEIGHT, fill="#777777")
                if x + 40 < width:
                    c.create_text(x + 3, 0, anchor="nw", text=format_ruler_label(k * interval, interval),
                                  fill="#999999", font=("Consolas", 8))
                k += 1

        # Compute highlight length based on pre/post seconds settings
        pre_s = max(0.0, self._get_float(self.pre_seconds_var, 0.0))
        post_s = max(0.0, self._get_float(self.post_seconds_var, CLIP_FRAME_COUNT / fps))
        pre_frames = int(round(pre_s * fps))
        post_frames = int(round(post_s * fps))

        for i, m in enumerate(self.markers):
            # Marker x position (red vertical line)
            x_marker = self.frame_to_x(m, width)

            # Highlight region from (marker - pre) to (marker + post)
            m_start = max(m - pre_frames, 0)
            m_end = min(m + post_frames, last_frame)
            x_start = self.frame_to_x(m_start, width)
            x_end = self.frame_to_x(m_end, width)

            # Draw the highlight rectangle first (e.g. orange stipple)
            if x_end > x_start:
                c.create_rectangle(
                    x_start, track_top + 1, x_end, height - 2,
                    fill="orange",
                    stipple="gray50",  # pseudo-transparency
                    outline=""
                )

            # Draw the red marker line on top, with its export index
            c.create_line(x_marker, track_top, x_marker, height, fill="red", width=2)
            c.create_text(x_marker + 3, track_top + 1, anchor="nw", text=str(i),
                          fill="white", font=("Consolas", 8, "bold"))

        self._update_playhead()

    def _update_playhead(self):
        c = self.marker_canvas
        c.delete("playhead")
        if self.frame_count <= 0:
            return
        x = self.frame_to_x(self.current_frame_index, c.winfo_width())
        height = c.winfo_height()
        c.create_line(x, RULER_HEIGHT - 4, x, height, fill=PLAYHEAD_COLOR, width=2, tags="playhead")
        c.create_polygon(x - 6, RULER_HEIGHT - 10, x + 6, RULER_HEIGHT - 10, x, RULER_HEIGHT - 2,
                         fill=PLAYHEAD_COLOR, outline="", tags="playhead")

    def update_time_display(self):
        """Show current playhead time / duration and frame info."""
        fps = self.fps if self.fps and self.fps > 0 else 30.0
        duration = self.frame_count / fps if self.frame_count > 0 else 0.0
        self.time_label.config(
            text=f"{format_timecode(self.current_frame_index / fps)} / {format_timecode(duration)}")
        self.frame_label.config(
            text=f"Frame {self.current_frame_index} / {max(self.frame_count - 1, 0)}   "
                 f"{fps:.3f} fps   Markers: {len(self.markers)}")

    # --------------------------------------------------------------------------
    # Clip Export
    # --------------------------------------------------------------------------
    def export_clips(self):
        """Export clips for each marker using configured pre/post seconds and optional audio."""
        if not self.video_files:
            return
        video_path = self.video_files[self.current_video_index]
        if not os.path.exists(video_path):
            print("Video file does not exist for exporting clips.")
            return

        # Save current markers
        self.save_markers_to_json(video_path)

        base_name = os.path.splitext(os.path.basename(video_path))[0]
        output_folder = os.path.dirname(video_path)

        # Reopen for exporting
        cap_export = cv2.VideoCapture(video_path)
        if not cap_export.isOpened():
            print("Could not open video for exporting clips.")
            return

        fps = cap_export.get(cv2.CAP_PROP_FPS) or self.fps
        width = int(cap_export.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap_export.get(cv2.CAP_PROP_FRAME_HEIGHT))

        # Compute pre/post frames from settings
        pre_s = max(0.0, self._get_float(self.pre_seconds_var, 0.0))
        post_s = max(0.0, self._get_float(self.post_seconds_var, CLIP_FRAME_COUNT / max(fps, 1e-6)))
        pre_frames = int(round(pre_s * max(fps, 1e-6)))
        post_frames = int(round(post_s * max(fps, 1e-6)))

        for i, marker_frame in enumerate(self.markers):
            self.status_label.config(text=f"Exporting clip {i + 1}/{len(self.markers)}...")
            self.root.update_idletasks()
            clip_name = f"{base_name}_marker{i}.mp4"
            clip_path = os.path.join(output_folder, clip_name)

            # Determine start and end frames based on pre/post settings
            start_frame = max(marker_frame - pre_frames, 0)
            end_frame = min(marker_frame + post_frames, self.frame_count - 1)

            fourcc = cv2.VideoWriter_fourcc(*'mp4v')
            out = cv2.VideoWriter(clip_path, fourcc, fps, (width, height))

            cap_export.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

            frames_written = 0
            total_to_write = (end_frame - start_frame) + 1
            while frames_written < total_to_write:
                ret, frame = cap_export.read()
                if not ret:
                    break
                out.write(frame)
                frames_written += 1

            out.release()
            print(f"Exported clip (video): {clip_path} | frames {start_frame}-{end_frame}")

            # If requested, attempt to include audio using ffmpeg
            if self.include_audio_var.get():
                self._mux_audio_segment(video_path, clip_path, start_frame, end_frame, fps)

        cap_export.release()
        print("All clips exported.")
        self.status_label.config(text=f"Exported {len(self.markers)} clip(s) to {output_folder}")

    # --------------------------------------------------------------------------
    # Video Looping and Display
    # --------------------------------------------------------------------------
    def update_video(self):
        """
        Called repeatedly to advance playback. Uses a wall clock so playback stays real-time:
        if decoding falls behind, intermediate frames are skipped instead of slowing down.
        """
        delay = 30
        if self.is_playing and self.cap and self.frame_count > 0:
            fps = self.fps if self.fps and self.fps > 0 else 30.0
            rate = fps * max(0.25, min(3.0, self._get_float(self.playback_speed_var, 1.0)))
            now = time.perf_counter()
            if self._play_clock is None:
                self._play_clock = (now, self.current_frame_index)
            t0, f0 = self._play_clock
            target = f0 + int((now - t0) * rate)
            if target >= self.frame_count:
                # Loop back to start
                target = 0
                self._play_clock = (now, 0)

            if target != self.current_frame_index:
                cap = self.preview_cap if self.preview_cap is not None else self.cap
                skip = target - self.current_frame_index - 1
                if 0 < skip <= 8 and self._last_read_index == self.current_frame_index:
                    for _ in range(skip):
                        cap.grab()
                    self._last_read_index += skip
                frame = self._read_frame(target)
                if frame is None and target > 0:
                    # Container reported more frames than decodable: loop back to start
                    target = 0
                    self._play_clock = (time.perf_counter(), 0)
                    frame = self._read_frame(0)
                self.current_frame_index = target
                if frame is not None:
                    self.display_frame(frame)
                self._update_playhead()
                self.update_time_display()

            t0, f0 = self._play_clock
            next_due = t0 + (self.current_frame_index - f0 + 1) / rate
            delay = int(max(1, min(250, (next_due - time.perf_counter()) * 1000)))

        self.root.after(delay, self.update_video)

    def on_speed_change(self, value):
        """Callback when playback speed slider moves."""
        try:
            speed = float(value)
        except Exception:
            speed = 1.0
        speed = max(0.25, min(3.0, speed))
        self.playback_speed_var.set(speed)
        self.speed_label.config(text=f"{speed:0.2f}x")
        self._play_clock = None

    def get_update_delay_ms(self):
        """Compute the delay in ms between frames based on fps and playback speed."""
        fps = self.fps if self.fps and self.fps > 0 else 30.0
        speed = self.playback_speed_var.get() if hasattr(self, 'playback_speed_var') else 1.0
        effective_fps = max(1e-3, fps * max(0.25, min(3.0, speed)))
        delay = int(max(1, round(1000.0 / effective_fps)))
        return delay

    def _mux_audio_segment(self, source_video, clip_video_path, start_frame, end_frame, fps):
        """
        Use ffmpeg (if available) to mux the corresponding audio segment from the source
        into the clip video. If ffmpeg is not found, print a message and skip.
        """
        ffmpeg_path = shutil.which("ffmpeg")
        if not ffmpeg_path:
            print("ffmpeg not found in PATH. Skipping audio muxing for:", clip_video_path)
            return

        start_time = max(0.0, float(start_frame) / max(fps, 1e-6))
        # end frame is inclusive, add one frame for end timestamp
        end_time = float(end_frame + 1) / max(fps, 1e-6)

        temp_audio = clip_video_path.replace('.mp4', '.__temp_audio.m4a')
        temp_muxed = clip_video_path.replace('.mp4', '.__temp_muxed.mp4')

        # Extract audio segment from source
        extract_cmd = [
            ffmpeg_path,
            '-y',
            '-ss', f"{start_time:.6f}",
            '-to', f"{end_time:.6f}",
            '-i', source_video,
            '-vn',
            '-acodec', 'copy',
            temp_audio
        ]

        # Mux with the video clip
        mux_cmd = [
            ffmpeg_path,
            '-y',
            '-i', clip_video_path,
            '-i', temp_audio,
            '-c:v', 'copy',
            '-c:a', 'aac',
            '-shortest',
            temp_muxed
        ]

        try:
            subprocess.run(extract_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            subprocess.run(mux_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            # Replace original clip with muxed version
            os.replace(temp_muxed, clip_video_path)
            if os.path.exists(temp_audio):
                try:
                    os.remove(temp_audio)
                except Exception:
                    pass
            print(f"Added audio to clip: {clip_video_path}")
        except subprocess.CalledProcessError as e:
            print(f"ffmpeg error during audio muxing: {e}")
            # Cleanup temp files if exist
            for p in (temp_audio, temp_muxed):
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except Exception:
                        pass

    def _read_frame(self, frame_idx):
        """
        Read a frame from the preview proxy (or the source if no proxy yet).
        Sequential reads skip the seek; the last frame is cached for redraws.
        """
        if frame_idx == self._last_read_index and self._last_frame is not None:
            return self._last_frame
        cap = self.preview_cap if self.preview_cap is not None else self.cap
        if cap is None:
            return None
        if frame_idx != self._last_read_index + 1:
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ret, frame = cap.read()
        if not ret:
            self._last_read_index = -2
            return None
        self._last_read_index = frame_idx
        self._last_frame = frame
        return frame

    def _redisplay_last_frame(self):
        if self._last_frame is not None:
            self.display_frame(self._last_frame)
        else:
            self.canvas.delete("all")
            self._canvas_image_id = None
            self.canvas.create_text(self.canvas.winfo_width() // 2, self.canvas.winfo_height() // 2,
                                    text="Select a folder of videos to begin", fill="#666666",
                                    font=("Segoe UI", 14))

    def display_frame(self, frame=None):
        """
        Display a single frame on the canvas, scaled to fit the canvas while keeping aspect ratio.
        If frame is None, read the frame at the current index.
        """
        if frame is None:
            frame = self._read_frame(self.current_frame_index)
            if frame is None:
                return

        canvas_w = self.canvas.winfo_width()
        canvas_h = self.canvas.winfo_height()
        if canvas_w > 1 and canvas_h > 1:
            src_h, src_w = frame.shape[:2]
            scale = min(canvas_w / src_w, canvas_h / src_h)
            new_size = (max(1, int(src_w * scale)), max(1, int(src_h * scale)))
            if new_size != (src_w, src_h):
                interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
                frame = cv2.resize(frame, new_size, interpolation=interp)

        # Convert to RGB, then to ImageTk
        imgtk = ImageTk.PhotoImage(image=Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
        self.canvas.imgtk = imgtk  # keep reference

        # Reuse a single canvas item instead of stacking a new image every frame
        cx, cy = canvas_w // 2, canvas_h // 2
        if self._canvas_image_id is None:
            self.canvas.delete("all")
            self._canvas_image_id = self.canvas.create_image(cx, cy, anchor=tk.CENTER, image=imgtk)
        else:
            self.canvas.itemconfig(self._canvas_image_id, image=imgtk)
            self.canvas.coords(self._canvas_image_id, cx, cy)


def main():
    root = tk.Tk()
    app = VideoReviewClipGenerator(root)
    root.mainloop()

if __name__ == "__main__":
    main()
