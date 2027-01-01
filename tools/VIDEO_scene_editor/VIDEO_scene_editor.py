"""
VIDEO Scene Editor - sepearate an existing video into scene project structure for further review and editing

a video scene editor to separate , and edit a timeline , while previewing them as scene sections ,

pyscenedetect splits video into scenes . exporting out each video , a looping webp preview of the scene is saved
the timeline is shown with each of the scenes preview looping image side by side . under each of the preview image is a color coded section and is the length of the itme the scene occurs . the preview images are always the same size next to each other so some dynamic shifting is used so for example if a scene is very short but next to a longer scene the preview image will be on top of its timeline color coded seciton but might also be other the color coded area of the next scene , and then that scene looping preview image is next .

this acts as a dashboard to further develop the scenes as their own , mark them for replacement , or mark them for augmentation ( scene change? )
storing notes and folder setup to be condusive to comfyui workflow

VERSION:: 20261231
STATUS:: working
DESCRIPTIONSHORT:: Video scene detection and timeline editor with animated scene previews, statuses, notes, and JSON project persistence.
DESCRIPTIONLONG:: Dark-mode Tkinter video editor for loading a video, detecting scene boundaries with PySceneDetect or histogram fallback detection, scrubbing playback, generating looping WebP scene previews, reviewing scenes on a proportional color-coded timeline, marking scenes as keep, replace, or augment, editing notes, and persisting scene metadata in a JSON sidecar for downstream ComfyUI-oriented workflows.
NAMESHORT:: Scene Editor
NAMELONG:: VIDEO Scene Editor
"""

#region IMPORT
import importlib.util
import json
import os
import random
import time
import tkinter as tk
from dataclasses import dataclass, field
from tkinter import filedialog, ttk
from typing import Optional

import cv2
import numpy as np
from PIL import Image, ImageTk

VIDEO_SCENE_EDITOR_HAS_SCENEDETECT = importlib.util.find_spec("scenedetect") is not None
#endregion


#region CONST
VIDEO_SCENE_EDITOR_WINDOW_BG_COLOR = "#121212"
VIDEO_SCENE_EDITOR_INPUT_FIELD_BG_COLOR = "#000000"
VIDEO_SCENE_EDITOR_INPUT_FIELD_FG_COLOR = "#d3d3d3"
VIDEO_SCENE_EDITOR_INPUT_SELECT_BG_COLOR = "#3a5070"
VIDEO_SCENE_EDITOR_BUTTON_FG_COLOR = "#e8e8e8"
VIDEO_SCENE_EDITOR_BUTTON_CATEGORY_COLORS = {
    "transport": ("#3d5c42", "#4c7252", "#2e4732"),
    "analysis": ("#3a5070", "#486388", "#2c3e57"),
    "useredit": ("#57446e", "#6a5484", "#42344f"),
}
VIDEO_SCENE_EDITOR_RADIO_TEXT_COLOR = "#7cc4ff"
VIDEO_SCENE_EDITOR_STATIC_LABEL_FG_COLOR = "#b8b8b8"
VIDEO_SCENE_EDITOR_SCROLLBAR_SLIDER_COLOR = "#1e90ff"
VIDEO_SCENE_EDITOR_SCROLLBAR_SLIDER_ACTIVE_COLOR = "#4dabff"
VIDEO_SCENE_EDITOR_SCROLLBAR_TROUGH_COLOR = "#161616"
VIDEO_SCENE_EDITOR_TIMELINE_TEXT_COLOR = "#dddddd"
VIDEO_SCENE_EDITOR_EMPTY_TIMELINE_TEXT_COLOR = "#bbbbbb"
VIDEO_SCENE_EDITOR_STATUS_BADGE_COLORS = {
    "KEEP": "#2b3f5c",
    "REPLACE": "#5c2b2b",
    "AUGMENT": "#4a2b5c",
}
#endregion


#region MODEL
@dataclass
class VideoSceneEditorScene:
    index: int
    start_frame: int
    end_frame: int
    start_time: float
    end_time: float
    color: str = field(default_factory=lambda: VideoSceneEditorScene.random_color())
    status: str = "KEEP"  # KEEP | REPLACE | AUGMENT
    notes: str = ""
    preview_path: str = ""  # animated webp or static thumb

    @staticmethod
    def random_color() -> str:
        # Muted pastel colors for timeline blocks
        red_channel_value = random.randint(60, 180)
        green_channel_value = random.randint(60, 180)
        blue_channel_value = random.randint(60, 180)
        return f"#{red_channel_value:02x}{green_channel_value:02x}{blue_channel_value:02x}"


@dataclass
class VideoSceneEditorVideoState:
    path: str = ""
    capture: Optional[cv2.VideoCapture] = None
    frame_count: int = 0
    fps: float = 30.0
    width: int = 0
    height: int = 0
    current_frame_index: int = 0
#endregion


#region UI
class VideoSceneEditorApp:
    #region INIT
    def __init__(self, video_scene_editor_root_window: tk.Tk):
        self.video_scene_editor_root_window = video_scene_editor_root_window
        self.video_scene_editor_root_window.title("Video Scene Editor")

        # State
        self.video_state = VideoSceneEditorVideoState()
        self.video_playback_active = False
        self.playback_was_active_before_scrub = False
        self.video_editor_scenes: list[VideoSceneEditorScene] = []
        self.selected_scene_index: int = -1
        self.scene_preview_image_cache: dict[int, ImageTk.PhotoImage] = {}
        self.scene_animated_preview_cache: dict[int, dict] = {}
        self.video_scene_project_loaded = False

        # UI state vars
        self.editor_status_variable = tk.StringVar(value="Open a video to begin.")
        self.selected_scene_status_variable = tk.StringVar(value="KEEP")

        # Build UI
        self.configure_video_scene_editor_theme()
        self.build_video_scene_editor_ui()

        # Loop
        self.video_scene_editor_root_window.after(15, self.update_video_playback_loop)

    def configure_video_scene_editor_theme(self):
        video_scene_editor_ttk_style = ttk.Style(self.video_scene_editor_root_window)
        try:
            video_scene_editor_ttk_style.theme_use("clam")
        except Exception:
            pass

        video_scene_editor_ttk_style.configure("TFrame", background=VIDEO_SCENE_EDITOR_WINDOW_BG_COLOR)
        video_scene_editor_ttk_style.configure(
            "TLabel",
            background=VIDEO_SCENE_EDITOR_WINDOW_BG_COLOR,
            foreground=VIDEO_SCENE_EDITOR_STATIC_LABEL_FG_COLOR,
        )
        video_scene_editor_ttk_style.configure(
            "TRadiobutton",
            background=VIDEO_SCENE_EDITOR_WINDOW_BG_COLOR,
            foreground=VIDEO_SCENE_EDITOR_RADIO_TEXT_COLOR,
        )
        video_scene_editor_ttk_style.map(
            "TRadiobutton",
            background=[("active", VIDEO_SCENE_EDITOR_WINDOW_BG_COLOR)],
            foreground=[("active", VIDEO_SCENE_EDITOR_RADIO_TEXT_COLOR)],
        )
        video_scene_editor_ttk_style.configure(
            "TEntry",
            fieldbackground=VIDEO_SCENE_EDITOR_INPUT_FIELD_BG_COLOR,
            foreground=VIDEO_SCENE_EDITOR_INPUT_FIELD_FG_COLOR,
            insertcolor=VIDEO_SCENE_EDITOR_INPUT_FIELD_FG_COLOR,
        )
        video_scene_editor_ttk_style.map(
            "TEntry",
            fieldbackground=[("disabled", "#222222")],
            foreground=[("disabled", "#666666")],
        )
        video_scene_editor_ttk_style.configure(
            "TScale",
            background=VIDEO_SCENE_EDITOR_WINDOW_BG_COLOR,
            troughcolor="#333333",
        )

        for button_category_name, button_category_colors in VIDEO_SCENE_EDITOR_BUTTON_CATEGORY_COLORS.items():
            normal_color, active_color, pressed_color = button_category_colors
            button_style_name = f"{button_category_name}.TButton"
            video_scene_editor_ttk_style.configure(
                button_style_name,
                background=normal_color,
                foreground=VIDEO_SCENE_EDITOR_BUTTON_FG_COLOR,
                bordercolor="#222222",
                focusthickness=0,
                padding=(8, 3),
            )
            video_scene_editor_ttk_style.map(
                button_style_name,
                background=[("pressed", pressed_color), ("active", active_color), ("disabled", "#333333")],
                foreground=[("disabled", "#777777")],
            )
        video_scene_editor_ttk_style.configure("TButton", padding=(8, 3))

        # Scrollbars: dark trough, bright blue slider and arrows
        video_scene_editor_ttk_style.configure(
            "TScrollbar",
            background=VIDEO_SCENE_EDITOR_SCROLLBAR_SLIDER_COLOR,
            troughcolor=VIDEO_SCENE_EDITOR_SCROLLBAR_TROUGH_COLOR,
            arrowcolor=VIDEO_SCENE_EDITOR_SCROLLBAR_SLIDER_COLOR,
            bordercolor=VIDEO_SCENE_EDITOR_SCROLLBAR_TROUGH_COLOR,
            darkcolor=VIDEO_SCENE_EDITOR_SCROLLBAR_SLIDER_COLOR,
            lightcolor=VIDEO_SCENE_EDITOR_SCROLLBAR_SLIDER_COLOR,
        )
        video_scene_editor_ttk_style.map(
            "TScrollbar",
            background=[
                ("pressed", "#0f6fe0"),
                ("active", VIDEO_SCENE_EDITOR_SCROLLBAR_SLIDER_ACTIVE_COLOR),
                ("disabled", "#444444"),
            ],
            arrowcolor=[("disabled", "#444444")],
        )
    #endregion

    #region BUILD
    def build_video_scene_editor_ui(self):
        # Top: video area
        video_display_frame = ttk.Frame(self.video_scene_editor_root_window)
        video_display_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.video_display_canvas = tk.Canvas(video_display_frame, bg="black", highlightthickness=0)
        self.video_display_canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # Controls
        editor_controls_frame = ttk.Frame(self.video_scene_editor_root_window)
        editor_controls_frame.pack(side=tk.TOP, fill=tk.X)

        # Row 1: playback + file
        playback_controls_row = ttk.Frame(editor_controls_frame)
        playback_controls_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(6, 2))
        ttk.Button(
            playback_controls_row,
            text="Open Video",
            style="transport.TButton",
            command=self.open_video_file,
        ).pack(side=tk.LEFT, padx=4)
        ttk.Button(
            playback_controls_row,
            text="|<<",
            width=4,
            style="transport.TButton",
            command=self.show_previous_video_frame,
        ).pack(side=tk.LEFT, padx=4)
        self.play_pause_button = ttk.Button(
            playback_controls_row,
            text="Play",
            style="transport.TButton",
            command=self.toggle_video_playback,
        )
        self.play_pause_button.pack(side=tk.LEFT, padx=4)
        ttk.Button(
            playback_controls_row,
            text=">>|",
            width=4,
            style="transport.TButton",
            command=self.show_next_video_frame,
        ).pack(side=tk.LEFT, padx=4)
        ttk.Button(
            playback_controls_row,
            text="Detect Scenes",
            style="analysis.TButton",
            command=self.detect_video_scenes,
        ).pack(side=tk.LEFT, padx=(12, 4))
        ttk.Button(
            playback_controls_row,
            text="Generate Previews",
            style="analysis.TButton",
            command=self.generate_scene_previews,
        ).pack(side=tk.LEFT, padx=4)
        ttk.Label(playback_controls_row, textvariable=self.editor_status_variable).pack(side=tk.LEFT, padx=(12, 4))

        # Row 1.5: Scene Detection Settings
        scene_detection_settings_frame = ttk.Frame(editor_controls_frame)
        scene_detection_settings_frame.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(2, 2))

        # Detection method
        ttk.Label(scene_detection_settings_frame, text="Detection:").pack(side=tk.LEFT)
        self.scene_detection_method_variable = tk.StringVar(value="content")
        scene_detection_method_frame = ttk.Frame(scene_detection_settings_frame)
        scene_detection_method_frame.pack(side=tk.LEFT, padx=(4, 12))
        ttk.Radiobutton(
            scene_detection_method_frame,
            text="Content",
            value="content",
            variable=self.scene_detection_method_variable,
        ).pack(side=tk.LEFT)
        ttk.Radiobutton(
            scene_detection_method_frame,
            text="Threshold",
            value="threshold",
            variable=self.scene_detection_method_variable,
        ).pack(side=tk.LEFT)

        # Threshold setting
        ttk.Label(scene_detection_settings_frame, text="Threshold:").pack(side=tk.LEFT)
        self.scene_detection_threshold_variable = tk.StringVar(value="27.0")
        scene_detection_threshold_entry = self.create_video_scene_editor_validated_number_entry(
            scene_detection_settings_frame,
            self.scene_detection_threshold_variable,
            minimum_numeric_value=0.1,
            maximum_numeric_value=100.0,
            numeric_value_type=float,
            entry_width=6,
        )
        scene_detection_threshold_entry.pack(side=tk.LEFT, padx=(4, 12))

        # Min scene length
        ttk.Label(scene_detection_settings_frame, text="Min Length (s):").pack(side=tk.LEFT)
        self.minimum_scene_length_variable = tk.StringVar(value="1.0")
        minimum_scene_length_entry = self.create_video_scene_editor_validated_number_entry(
            scene_detection_settings_frame,
            self.minimum_scene_length_variable,
            minimum_numeric_value=0.0,
            maximum_numeric_value=600.0,
            numeric_value_type=float,
            entry_width=6,
        )
        minimum_scene_length_entry.pack(side=tk.LEFT, padx=(4, 12))

        # Downscale factor
        ttk.Label(scene_detection_settings_frame, text="Downscale:").pack(side=tk.LEFT)
        self.scene_detection_downscale_variable = tk.StringVar(value="1")
        scene_detection_downscale_entry = self.create_video_scene_editor_validated_number_entry(
            scene_detection_settings_frame,
            self.scene_detection_downscale_variable,
            minimum_numeric_value=1,
            maximum_numeric_value=8,
            numeric_value_type=int,
            entry_width=4,
        )
        scene_detection_downscale_entry.pack(side=tk.LEFT, padx=(4, 4))

        # Preset buttons for common scenarios
        ttk.Button(
            scene_detection_settings_frame,
            text="Music Video",
            style="useredit.TButton",
            command=self.apply_music_video_detection_preset,
            width=10,
        ).pack(side=tk.RIGHT, padx=2)
        ttk.Button(
            scene_detection_settings_frame,
            text="Film/TV",
            style="useredit.TButton",
            command=self.apply_film_tv_detection_preset,
            width=8,
        ).pack(side=tk.RIGHT, padx=2)
        ttk.Button(
            scene_detection_settings_frame,
            text="Default",
            style="useredit.TButton",
            command=self.apply_default_detection_preset,
            width=8,
        ).pack(side=tk.RIGHT, padx=2)

        # Row 2: timeline scrub + overlay
        timeline_scrub_row = ttk.Frame(editor_controls_frame)
        timeline_scrub_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(2, 2))
        self.video_timeline_scale = ttk.Scale(
            timeline_scrub_row,
            orient="horizontal",
            from_=0,
            to=100,
            command=self.on_timeline_scale_scrub,
        )
        self.video_timeline_scale.pack(side=tk.TOP, fill=tk.X)
        self.video_timeline_scale.bind("<Button-1>", self.on_timeline_scale_scrub_start)
        self.video_timeline_scale.bind("<ButtonRelease-1>", self.on_timeline_scale_scrub_end)

        # Timeline drawing canvas (scenes)
        self.video_scene_timeline_canvas = tk.Canvas(
            editor_controls_frame,
            height=110,
            bg="black",
            highlightthickness=0,
        )
        self.video_scene_timeline_canvas.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(2, 6))
        self.video_scene_timeline_canvas.bind("<Button-1>", self.on_scene_timeline_click)

        # Row 3: scene details/actions
        scene_details_row = ttk.Frame(editor_controls_frame)
        scene_details_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(0, 6))
        ttk.Label(scene_details_row, text="Scene:").pack(side=tk.LEFT)
        self.selected_scene_label = ttk.Label(scene_details_row, text="-")
        self.selected_scene_label.pack(side=tk.LEFT, padx=(4, 12))
        ttk.Label(scene_details_row, text="Status:").pack(side=tk.LEFT)
        for scene_status_value in ("KEEP", "REPLACE", "AUGMENT"):
            ttk.Radiobutton(
                scene_details_row,
                text=scene_status_value.title(),
                value=scene_status_value,
                variable=self.selected_scene_status_variable,
                command=self.on_selected_scene_status_changed,
            ).pack(side=tk.LEFT)
        ttk.Button(
            scene_details_row,
            text="Save Notes",
            style="useredit.TButton",
            command=self.save_selected_scene_notes,
        ).pack(side=tk.RIGHT, padx=4)

        # Row 4: notes box
        scene_notes_frame = ttk.Frame(editor_controls_frame)
        scene_notes_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=False, padx=6, pady=(0, 8))
        ttk.Label(scene_notes_frame, text="Notes:").pack(side=tk.TOP, anchor=tk.W)
        scene_notes_input_frame = ttk.Frame(scene_notes_frame)
        scene_notes_input_frame.pack(side=tk.TOP, fill=tk.X)
        self.scene_notes_text = tk.Text(
            scene_notes_input_frame,
            height=4,
            bg=VIDEO_SCENE_EDITOR_INPUT_FIELD_BG_COLOR,
            fg=VIDEO_SCENE_EDITOR_INPUT_FIELD_FG_COLOR,
            insertbackground=VIDEO_SCENE_EDITOR_INPUT_FIELD_FG_COLOR,
            selectbackground=VIDEO_SCENE_EDITOR_INPUT_SELECT_BG_COLOR,
            selectforeground=VIDEO_SCENE_EDITOR_INPUT_FIELD_FG_COLOR,
        )
        scene_notes_scrollbar = ttk.Scrollbar(
            scene_notes_input_frame,
            orient=tk.VERTICAL,
            command=self.scene_notes_text.yview,
        )
        self.scene_notes_text.configure(yscrollcommand=scene_notes_scrollbar.set)
        self.scene_notes_text.pack(side=tk.LEFT, fill=tk.X, expand=True)
        scene_notes_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
    #endregion

    #region STATUS
    def show_video_scene_editor_status(self, editor_status_message: str):
        self.editor_status_variable.set(editor_status_message)
        print(editor_status_message)
    #endregion

    #region VIDEO
    def open_video_file(self):
        selected_video_file_path = filedialog.askopenfilename(
            title="Select video",
            filetypes=[("Video", "*.mp4 *.avi *.mov *.mkv *.webm"), ("All", "*.*")],
        )
        if not selected_video_file_path:
            return
        self.video_scene_project_loaded = False
        self.load_video_file(selected_video_file_path)
        # Try load project sidecar
        self.load_scene_project()
        self.draw_scene_timeline()

    def load_video_file(self, video_file_path: str):
        # Release existing
        if self.video_state.capture is not None:
            try:
                self.video_state.capture.release()
            except Exception:
                pass
        video_capture = cv2.VideoCapture(video_file_path)
        if not video_capture.isOpened():
            self.show_video_scene_editor_status(f"Cannot open video: {video_file_path}")
            return
        self.video_state = VideoSceneEditorVideoState(path=video_file_path, capture=video_capture)
        self.video_state.frame_count = int(video_capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.video_state.fps = float(video_capture.get(cv2.CAP_PROP_FPS) or 30.0)
        self.video_state.width = int(video_capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        self.video_state.height = int(video_capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        self.video_state.current_frame_index = 0
        self.video_timeline_scale.config(to=max(self.video_state.frame_count - 1, 0))
        self.video_timeline_scale.set(0)
        self.video_playback_active = False
        self.play_pause_button.config(text="Play")
        self.show_video_scene_editor_status(
            f"Loaded: {os.path.basename(video_file_path)} | {self.video_state.frame_count} frames @ "
            f"{self.video_state.fps:.2f} fps ({self.video_state.width}x{self.video_state.height})"
        )
        # Reset scenes if no project
        if not self.video_scene_project_loaded:
            self.video_editor_scenes.clear()
            self.selected_scene_index = -1
            self.scene_preview_image_cache.clear()
            self.stop_all_scene_preview_animations()
            self.scene_animated_preview_cache.clear()
        # Show first frame
        self.show_current_video_frame()
    #endregion

    #region PLAYBK
    def toggle_video_playback(self):
        if not self.video_state.capture or not self.video_state.capture.isOpened():
            return
        self.video_playback_active = not self.video_playback_active
        self.play_pause_button.config(text="Pause" if self.video_playback_active else "Play")

    def show_previous_video_frame(self):
        if not self.video_state.capture:
            return
        self.video_state.current_frame_index = max(self.video_state.current_frame_index - 1, 0)
        self.video_timeline_scale.set(self.video_state.current_frame_index)
        self.show_current_video_frame()

    def show_next_video_frame(self):
        if not self.video_state.capture:
            return
        self.video_state.current_frame_index = min(
            self.video_state.current_frame_index + 1,
            max(self.video_state.frame_count - 1, 0),
        )
        self.video_timeline_scale.set(self.video_state.current_frame_index)
        self.show_current_video_frame()

    def on_timeline_scale_scrub(self, timeline_scale_value):
        if not self.video_state.capture:
            return
        try:
            self.video_state.current_frame_index = int(float(timeline_scale_value))
        except Exception:
            self.video_state.current_frame_index = 0
        self.show_current_video_frame()

    def on_timeline_scale_scrub_start(self, _scrub_start_event):
        self.playback_was_active_before_scrub = self.video_playback_active
        self.video_playback_active = False
        self.play_pause_button.config(text="Play")

    def on_timeline_scale_scrub_end(self, _scrub_end_event):
        if self.playback_was_active_before_scrub:
            self.video_playback_active = True
            self.play_pause_button.config(text="Pause")

    def update_video_playback_loop(self):
        if self.video_playback_active and self.video_state.capture and self.video_state.capture.isOpened():
            next_video_frame_index = self.video_state.current_frame_index + 1
            if next_video_frame_index >= self.video_state.frame_count:
                next_video_frame_index = 0
            self.video_state.current_frame_index = next_video_frame_index
            self.video_timeline_scale.set(self.video_state.current_frame_index)
            self.show_current_video_frame()
        self.video_scene_editor_root_window.after(15, self.update_video_playback_loop)

    def read_video_frame(self, video_frame_index: int) -> Optional[np.ndarray]:
        if not self.video_state.capture or not self.video_state.capture.isOpened():
            return None
        self.video_state.capture.set(cv2.CAP_PROP_POS_FRAMES, video_frame_index)
        frame_read_success, video_frame_array = self.video_state.capture.read()
        if not frame_read_success:
            return None
        return video_frame_array

    def show_current_video_frame(self):
        video_frame_array = self.read_video_frame(self.video_state.current_frame_index)
        if video_frame_array is None:
            return
        self.render_video_frame_on_canvas(video_frame_array)

    def render_video_frame_on_canvas(self, video_frame_array: np.ndarray):
        # Letterbox fit
        video_frame_rgb_array = cv2.cvtColor(video_frame_array, cv2.COLOR_BGR2RGB)
        canvas_pixel_width = max(self.video_display_canvas.winfo_width(), 1)
        canvas_pixel_height = max(self.video_display_canvas.winfo_height(), 1)
        video_frame_pixel_height, video_frame_pixel_width = video_frame_rgb_array.shape[:2]
        video_frame_render_scale = min(
            canvas_pixel_width / max(video_frame_pixel_width, 1),
            canvas_pixel_height / max(video_frame_pixel_height, 1),
        )
        rendered_frame_pixel_width = max(1, int(round(video_frame_pixel_width * video_frame_render_scale)))
        rendered_frame_pixel_height = max(1, int(round(video_frame_pixel_height * video_frame_render_scale)))
        rendered_frame_offset_x = (canvas_pixel_width - rendered_frame_pixel_width) // 2
        rendered_frame_offset_y = (canvas_pixel_height - rendered_frame_pixel_height) // 2
        letterboxed_canvas_image = Image.new("RGB", (canvas_pixel_width, canvas_pixel_height), (0, 0, 0))
        resized_frame_image = Image.fromarray(video_frame_rgb_array).resize(
            (rendered_frame_pixel_width, rendered_frame_pixel_height),
            Image.Resampling.LANCZOS,
        )
        letterboxed_canvas_image.paste(resized_frame_image, (rendered_frame_offset_x, rendered_frame_offset_y))
        video_display_photo_image = ImageTk.PhotoImage(image=letterboxed_canvas_image)
        self.video_display_canvas.imgtk = video_display_photo_image
        self.video_display_canvas.create_image(0, 0, anchor=tk.NW, image=video_display_photo_image)
    #endregion

    #region DETECT
    def detect_video_scenes(self):
        if not self.video_state.capture or not self.video_state.capture.isOpened():
            self.show_video_scene_editor_status("Open a video first.")
            return
        self.show_video_scene_editor_status("Detecting scenes...")
        scene_detection_start_time = time.time()
        if VIDEO_SCENE_EDITOR_HAS_SCENEDETECT:
            try:
                self.detect_scenes_with_pyscenedetect()
            except Exception as scene_detection_error:
                self.show_video_scene_editor_status(f"PySceneDetect failed ({scene_detection_error}); falling back...")
                self.detect_scenes_with_histogram_fallback()
        else:
            self.detect_scenes_with_histogram_fallback()
        scene_detection_elapsed_seconds = time.time() - scene_detection_start_time
        self.show_video_scene_editor_status(f"Detected {len(self.video_editor_scenes)} scenes in {scene_detection_elapsed_seconds:.2f}s")
        self.selected_scene_index = 0 if self.video_editor_scenes else -1
        self.load_selected_scene_into_ui()
        self.draw_scene_timeline()
        self.save_scene_project()

    def detect_scenes_with_pyscenedetect(self):
        # Get settings from UI (with safe parsing)
        try:
            scene_detection_method = self.scene_detection_method_variable.get()
        except Exception:
            scene_detection_method = "content"
        scene_detection_threshold = self._read_float_input_value(
            self.scene_detection_threshold_variable,
            default_numeric_value=27.0,
            minimum_numeric_value=0.1,
            maximum_numeric_value=100.0,
        )
        minimum_scene_length_seconds = self._read_float_input_value(
            self.minimum_scene_length_variable,
            default_numeric_value=1.0,
            minimum_numeric_value=0.0,
            maximum_numeric_value=600.0,
        )
        scene_detection_downscale_factor = self._read_integer_input_value(
            self.scene_detection_downscale_variable,
            default_numeric_value=1,
            minimum_numeric_value=1,
            maximum_numeric_value=8,
        )

        # Use PySceneDetect with configurable settings
        from scenedetect import SceneManager, VideoManager

        scene_video_manager = VideoManager([self.video_state.path])
        scene_manager = SceneManager()

        # Add appropriate detector based on method
        if scene_detection_method == "content":
            try:
                from scenedetect.detectors import ContentDetector
                scene_detector = ContentDetector(threshold=scene_detection_threshold)
                scene_manager.add_detector(scene_detector)
                self.show_video_scene_editor_status(f"Using ContentDetector (threshold={scene_detection_threshold})")
            except Exception as content_detector_error:
                self.show_video_scene_editor_status(
                    f"ContentDetector not available: {content_detector_error}; falling back to ThresholdDetector"
                )
                try:
                    from scenedetect.detectors import ThresholdDetector
                    scene_detector = ThresholdDetector(threshold=scene_detection_threshold)
                    scene_manager.add_detector(scene_detector)
                except Exception:
                    pass
        else:  # threshold method
            try:
                from scenedetect.detectors import ThresholdDetector
                scene_detector = ThresholdDetector(threshold=scene_detection_threshold)
                scene_manager.add_detector(scene_detector)
                self.show_video_scene_editor_status(f"Using ThresholdDetector (threshold={scene_detection_threshold})")
            except Exception as threshold_detector_error:
                self.show_video_scene_editor_status(
                    f"ThresholdDetector not available: {threshold_detector_error}; falling back to ContentDetector"
                )
                try:
                    from scenedetect.detectors import ContentDetector
                    scene_detector = ContentDetector(threshold=scene_detection_threshold)
                    scene_manager.add_detector(scene_detector)
                except Exception:
                    pass

        # Set downscale factor for performance if available
        try:
            if scene_detection_downscale_factor > 1:
                scene_video_manager.set_downscale_factor(scene_detection_downscale_factor)
                self.show_video_scene_editor_status(
                    f"Downscaling by factor of {scene_detection_downscale_factor} for faster processing"
                )
        except Exception:
            # older/newer versions may have different API; ignore if not supported
            pass

        scene_video_manager.start()
        try:
            scene_manager.detect_scenes(frame_source=scene_video_manager)
        except Exception:
            # If detection fails, release vm and raise to fallback in caller
            scene_video_manager.release()
            raise
        detected_scene_timecodes = scene_manager.get_scene_list()
        scene_video_manager.release()

        # Filter scenes by minimum length
        filtered_scene_timecodes = []
        for scene_start_timecode, scene_end_timecode in detected_scene_timecodes:
            scene_duration_seconds = scene_end_timecode.get_seconds() - scene_start_timecode.get_seconds()
            if scene_duration_seconds >= max(0.0, minimum_scene_length_seconds):
                filtered_scene_timecodes.append((scene_start_timecode, scene_end_timecode))

        if len(filtered_scene_timecodes) < len(detected_scene_timecodes):
            removed_scene_count = len(detected_scene_timecodes) - len(filtered_scene_timecodes)
            self.show_video_scene_editor_status(f"Filtered out {removed_scene_count} scenes shorter than {minimum_scene_length_seconds}s")

        # Convert to Scene objects
        detected_video_editor_scenes = []
        for detected_scene_index, scene_timecode_pair in enumerate(filtered_scene_timecodes):
            scene_start_timecode, scene_end_timecode = scene_timecode_pair
            # Convert timecodes to frames
            scene_start_frame = int(round(scene_start_timecode.get_frames()))
            scene_end_frame = int(round(scene_end_timecode.get_frames() - 1))
            scene_start_seconds = scene_start_timecode.get_seconds()
            scene_end_seconds = scene_end_timecode.get_seconds()
            if scene_end_frame < scene_start_frame:
                scene_end_frame = scene_start_frame
            detected_video_editor_scenes.append(
                VideoSceneEditorScene(
                    index=detected_scene_index,
                    start_frame=scene_start_frame,
                    end_frame=scene_end_frame,
                    start_time=scene_start_seconds,
                    end_time=scene_end_seconds,
                )
            )

        self.video_editor_scenes = detected_video_editor_scenes

    def detect_scenes_with_histogram_fallback(self):
        # Simple histogram-difference based scene cut with configurable threshold
        scene_detection_threshold = self._read_float_input_value(
            self.scene_detection_threshold_variable,
            default_numeric_value=27.0,
            minimum_numeric_value=0.1,
            maximum_numeric_value=100.0,
        )
        minimum_scene_length_seconds = self._read_float_input_value(
            self.minimum_scene_length_variable,
            default_numeric_value=1.0,
            minimum_numeric_value=0.0,
            maximum_numeric_value=600.0,
        )
        scene_detection_downscale_factor = self._read_integer_input_value(
            self.scene_detection_downscale_variable,
            default_numeric_value=1,
            minimum_numeric_value=1,
            maximum_numeric_value=8,
        )

        # Convert PySceneDetect threshold to histogram comparison threshold
        # Lower PySceneDetect threshold = higher sensitivity = lower histogram threshold
        histogram_difference_threshold = max(0.12, 1.0 - (scene_detection_threshold / 50.0))

        video_capture = cv2.VideoCapture(self.video_state.path)
        if not video_capture.isOpened():
            self.show_video_scene_editor_status("Fallback: cannot re-open video.")
            return

        total_video_frame_count = int(video_capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        video_frames_per_second = float(video_capture.get(cv2.CAP_PROP_FPS) or 30.0)
        previous_frame_histogram = None
        scene_cut_frame_positions = [0]

        # Adjust step size based on downscale factor
        base_histogram_step_size = max(total_video_frame_count // 600, 1)
        histogram_step_size = max(1, base_histogram_step_size * scene_detection_downscale_factor)

        self.show_video_scene_editor_status(
            f"Fallback detection: hist_thresh={histogram_difference_threshold:.3f}, step={histogram_step_size}"
        )

        histogram_frame_index = 0
        last_scene_cut_position = 0
        while True:
            histogram_sample_position = histogram_frame_index
            video_capture.set(cv2.CAP_PROP_POS_FRAMES, histogram_sample_position)
            frame_read_success, video_frame_array = video_capture.read()
            if not frame_read_success:
                break

            # Resize frame for faster processing
            grayscale_frame_array = cv2.cvtColor(video_frame_array, cv2.COLOR_BGR2GRAY)
            grayscale_frame_array = cv2.resize(grayscale_frame_array, (160, 90), interpolation=cv2.INTER_AREA)
            current_frame_histogram = cv2.calcHist([grayscale_frame_array], [0], None, [64], [0, 256])
            current_frame_histogram = cv2.normalize(current_frame_histogram, None).flatten()

            if previous_frame_histogram is not None:
                histogram_difference = float(
                    cv2.compareHist(previous_frame_histogram, current_frame_histogram, cv2.HISTCMP_BHATTACHARYYA)
                )
                if histogram_difference > histogram_difference_threshold:
                    # Check minimum scene length
                    last_scene_cut_seconds = last_scene_cut_position / max(video_frames_per_second, 1e-6)
                    current_sample_seconds = histogram_sample_position / max(video_frames_per_second, 1e-6)
                    if current_sample_seconds - last_scene_cut_seconds >= max(0.0, minimum_scene_length_seconds):
                        scene_cut_frame_positions.append(histogram_sample_position)
                        last_scene_cut_position = histogram_sample_position

            previous_frame_histogram = current_frame_histogram
            histogram_frame_index += histogram_step_size
            if histogram_frame_index >= total_video_frame_count:
                break

        video_capture.release()

        if scene_cut_frame_positions[-1] != total_video_frame_count - 1:
            scene_cut_frame_positions.append(total_video_frame_count - 1)

        # Build scenes from cuts
        detected_video_editor_scenes = []
        for detected_scene_index in range(len(scene_cut_frame_positions) - 1):
            scene_start_frame = scene_cut_frame_positions[detected_scene_index]
            scene_end_frame = scene_cut_frame_positions[detected_scene_index + 1]
            scene_start_seconds = scene_start_frame / max(video_frames_per_second, 1e-6)
            scene_end_seconds = scene_end_frame / max(video_frames_per_second, 1e-6)
            detected_video_editor_scenes.append(
                VideoSceneEditorScene(
                    index=detected_scene_index,
                    start_frame=scene_start_frame,
                    end_frame=scene_end_frame,
                    start_time=scene_start_seconds,
                    end_time=scene_end_seconds,
                )
            )

        self.video_editor_scenes = detected_video_editor_scenes
    #endregion

    #region PRESET
    def apply_music_video_detection_preset(self):
        """Preset for music videos with fast cuts"""
        try:
            self.scene_detection_method_variable.set("content")
            self.scene_detection_threshold_variable.set("15.0")  # Much lower threshold for fast cuts
            self.minimum_scene_length_variable.set("0.5")  # Allow shorter scenes
            self.scene_detection_downscale_variable.set("2")  # Faster processing
            self.show_video_scene_editor_status("Preset: Music Video (sensitive to fast cuts)")
        except Exception:
            pass

    def apply_film_tv_detection_preset(self):
        """Preset for films and TV shows with slower cuts"""
        try:
            self.scene_detection_method_variable.set("content")
            self.scene_detection_threshold_variable.set("30.0")  # Higher threshold for slower cuts
            self.minimum_scene_length_variable.set("2.0")  # Longer minimum scenes
            self.scene_detection_downscale_variable.set("1")  # Better accuracy
            self.show_video_scene_editor_status("Preset: Film/TV (less sensitive, longer scenes)")
        except Exception:
            pass

    def apply_default_detection_preset(self):
        """Default PySceneDetect settings"""
        try:
            self.scene_detection_method_variable.set("content")
            self.scene_detection_threshold_variable.set("27.0")  # PySceneDetect default
            self.minimum_scene_length_variable.set("1.0")  # Standard minimum
            self.scene_detection_downscale_variable.set("1")  # No downscaling
            self.show_video_scene_editor_status("Preset: Default PySceneDetect settings")
        except Exception:
            pass
    #endregion

    #region PREVIEW
    def get_scene_previews_directory(self) -> str:
        video_file_base_path = os.path.splitext(self.video_state.path)[0]
        scene_previews_directory_path = video_file_base_path + "_scene_previews"
        os.makedirs(scene_previews_directory_path, exist_ok=True)
        return scene_previews_directory_path

    def generate_scene_previews(self):
        if not self.video_editor_scenes:
            self.show_video_scene_editor_status("No scenes to preview.")
            return
        self.show_video_scene_editor_status("Generating animated previews...")
        generated_preview_count = 0
        for video_editor_scene in self.video_editor_scenes:
            try:
                scene_preview_output_path = os.path.join(
                    self.get_scene_previews_directory(),
                    f"scene_{video_editor_scene.index:04d}.webp",
                )
                if not os.path.exists(scene_preview_output_path):
                    self.create_scene_preview_webp(video_editor_scene, scene_preview_output_path)
                video_editor_scene.preview_path = scene_preview_output_path
                self.cache_scene_preview_thumbnail(video_editor_scene)
                generated_preview_count += 1
                if generated_preview_count % 5 == 0:
                    self.show_video_scene_editor_status(
                        f"Generated {generated_preview_count}/{len(self.video_editor_scenes)} previews..."
                    )
                    self.video_scene_editor_root_window.update_idletasks()
            except Exception as scene_preview_error:
                self.show_video_scene_editor_status(f"Preview failed for scene {video_editor_scene.index}: {scene_preview_error}")
        self.show_video_scene_editor_status(f"Previews ready: {generated_preview_count}/{len(self.video_editor_scenes)}")
        self.draw_scene_timeline()
        self.save_scene_project()

    def create_scene_preview_webp(self, video_editor_scene: VideoSceneEditorScene, scene_preview_output_path: str):
        # Sample up to 24 frames across the scene, save animated webp
        video_capture = cv2.VideoCapture(self.video_state.path)
        if not video_capture.isOpened():
            raise RuntimeError("Cannot open video for preview")
        scene_frame_total = max(1, video_editor_scene.end_frame - video_editor_scene.start_frame + 1)
        scene_preview_sample_count = min(24, scene_frame_total)
        scene_preview_pil_frames = []
        for scene_preview_sample_index in range(scene_preview_sample_count):
            sampled_frame_index = video_editor_scene.start_frame + int(
                round(scene_preview_sample_index * (scene_frame_total - 1) / max(scene_preview_sample_count - 1, 1))
            )
            video_capture.set(cv2.CAP_PROP_POS_FRAMES, sampled_frame_index)
            frame_read_success, video_frame_array = video_capture.read()
            if not frame_read_success:
                continue
            video_frame_rgb_array = cv2.cvtColor(video_frame_array, cv2.COLOR_BGR2RGB)
            scene_preview_pil_image = Image.fromarray(video_frame_rgb_array)
            # Scale down to fit small thumb animation
            scene_preview_width = 256
            scene_preview_height = max(
                1,
                int(round(scene_preview_width * (scene_preview_pil_image.height / max(scene_preview_pil_image.width, 1)))),
            )
            scene_preview_pil_image = scene_preview_pil_image.resize(
                (scene_preview_width, scene_preview_height),
                Image.Resampling.LANCZOS,
            )
            scene_preview_pil_frames.append(scene_preview_pil_image)
        video_capture.release()
        if not scene_preview_pil_frames:
            raise RuntimeError("No frames sampled for preview")
        # Save animated webp (loop forever)
        scene_preview_frame_durations = [100 for _preview_frame in scene_preview_pil_frames]
        scene_preview_frame_durations[0] = 300
        scene_preview_frame_durations[-1] = 300
        scene_preview_pil_frames[0].save(
            scene_preview_output_path,
            format="WEBP",
            save_all=True,
            append_images=scene_preview_pil_frames[1:],
            loop=0,
            duration=scene_preview_frame_durations,
            method=6,
            quality=85,
        )

    def cache_scene_preview_thumbnail(self, video_editor_scene: VideoSceneEditorScene):
        # Load preview as thumbnail for timeline - handle both static and animated
        try:
            if video_editor_scene.preview_path and os.path.exists(video_editor_scene.preview_path):
                scene_preview_image = Image.open(video_editor_scene.preview_path)

                # Check if it's animated
                if hasattr(scene_preview_image, "is_animated") and getattr(scene_preview_image, "is_animated", False):
                    # Load all frames for animation
                    animated_preview_photo_frames = []
                    try:
                        animated_preview_frame_count = getattr(scene_preview_image, "n_frames", 1)
                        for animated_frame_index in range(animated_preview_frame_count):
                            scene_preview_image.seek(animated_frame_index)
                            animated_preview_frame = scene_preview_image.copy().convert("RGB")
                            animated_preview_frame.thumbnail((120, 80), Image.Resampling.LANCZOS)
                            animated_preview_photo_frames.append(ImageTk.PhotoImage(animated_preview_frame))

                        # Stop and clear any existing animation for this index
                        if video_editor_scene.index in self.scene_animated_preview_cache:
                            existing_animation_data = self.scene_animated_preview_cache[video_editor_scene.index]
                            if existing_animation_data.get("after_id"):
                                try:
                                    self.video_scene_editor_root_window.after_cancel(existing_animation_data["after_id"])
                                except Exception:
                                    pass

                        # Store animation data
                        self.scene_animated_preview_cache[video_editor_scene.index] = {
                            "frames": animated_preview_photo_frames,
                            "current_frame": 0,
                            "after_id": None,
                            "duration": int(getattr(scene_preview_image, "info", {}).get("duration", 100)),
                        }

                        # Set first frame as initial thumbnail
                        if animated_preview_photo_frames:
                            self.scene_preview_image_cache[video_editor_scene.index] = animated_preview_photo_frames[0]

                    except Exception as animated_preview_error:
                        print(f"Error loading animated frames for scene {video_editor_scene.index}: {animated_preview_error}")
                        # Fallback to static first frame
                        scene_preview_image.seek(0)
                        static_preview_frame = scene_preview_image.convert("RGB")
                        static_preview_frame.thumbnail((120, 80), Image.Resampling.LANCZOS)
                        self.scene_preview_image_cache[video_editor_scene.index] = ImageTk.PhotoImage(static_preview_frame)
                else:
                    # Static image
                    static_preview_image = scene_preview_image.convert("RGB")
                    static_preview_image.thumbnail((120, 80), Image.Resampling.LANCZOS)
                    self.scene_preview_image_cache[video_editor_scene.index] = ImageTk.PhotoImage(static_preview_image)
        except Exception as scene_thumbnail_error:
            print(f"Error caching thumbnail for scene {video_editor_scene.index}: {scene_thumbnail_error}")

    def start_scene_preview_animation(self, scene_index: int):
        """Start animation for a specific scene thumbnail"""
        if scene_index not in self.scene_animated_preview_cache:
            return

        scene_animation_data = self.scene_animated_preview_cache[scene_index]

        # Cancel existing animation
        if scene_animation_data.get("after_id"):
            try:
                self.video_scene_editor_root_window.after_cancel(scene_animation_data["after_id"])
            except Exception:
                pass
            scene_animation_data["after_id"] = None

        # Start new animation cycle
        self.animate_scene_preview_frame(scene_index)

    def animate_scene_preview_frame(self, scene_index: int):
        """Animate a single frame for a scene thumbnail"""
        if scene_index not in self.scene_animated_preview_cache:
            return

        scene_animation_data = self.scene_animated_preview_cache[scene_index]
        animated_preview_frames = scene_animation_data.get("frames", [])

        if not animated_preview_frames:
            return

        # Update to next frame
        current_animated_frame_index = scene_animation_data.get("current_frame", 0)
        next_animated_frame_index = (current_animated_frame_index + 1) % len(animated_preview_frames)
        scene_animation_data["current_frame"] = next_animated_frame_index

        # Update the canvas image
        timeline_canvas_widget = self.video_scene_timeline_canvas
        if hasattr(timeline_canvas_widget, "scene_canvas_image_refs") and scene_index in timeline_canvas_widget.scene_canvas_image_refs:
            canvas_image_id = timeline_canvas_widget.scene_canvas_image_refs[scene_index]
            try:
                timeline_canvas_widget.itemconfig(canvas_image_id, image=animated_preview_frames[next_animated_frame_index])
                # Update cache for consistency
                self.scene_preview_image_cache[scene_index] = animated_preview_frames[next_animated_frame_index]
            except tk.TclError:
                # Image was deleted, stop animation
                scene_animation_data["after_id"] = None
                return

        # Schedule next frame
        animation_frame_duration = max(int(scene_animation_data.get("duration", 100)), 50)  # Minimum 50ms between frames
        try:
            scene_animation_data["after_id"] = self.video_scene_editor_root_window.after(
                animation_frame_duration,
                lambda: self.animate_scene_preview_frame(scene_index),
            )
        except Exception:
            scene_animation_data["after_id"] = None

    def start_visible_scene_preview_animations(self):
        """Start animations for all scenes that have animated thumbnails"""
        for scene_index in list(self.scene_animated_preview_cache.keys()):
            self.start_scene_preview_animation(scene_index)

    def stop_all_scene_preview_animations(self):
        """Stop all running animations"""
        for scene_animation_data in list(self.scene_animated_preview_cache.values()):
            if scene_animation_data.get("after_id"):
                try:
                    self.video_scene_editor_root_window.after_cancel(scene_animation_data["after_id"])
                except Exception:
                    pass
                scene_animation_data["after_id"] = None
    #endregion

    #region TIMELN
    def draw_scene_timeline(self):
        timeline_canvas_widget = self.video_scene_timeline_canvas
        timeline_canvas_widget.delete("all")
        timeline_canvas_width = max(timeline_canvas_widget.winfo_width(), 1)
        timeline_canvas_height = max(timeline_canvas_widget.winfo_height(), 1)
        # Background grid
        timeline_canvas_widget.create_rectangle(0, 0, timeline_canvas_width, timeline_canvas_height, fill="black", outline="")
        if not self.video_editor_scenes or self.video_state.frame_count <= 0:
            timeline_canvas_widget.create_text(
                timeline_canvas_width // 2,
                timeline_canvas_height // 2,
                text="No scenes. Click Detect Scenes.",
                fill=VIDEO_SCENE_EDITOR_EMPTY_TIMELINE_TEXT_COLOR,
            )
            return
        # Draw scene blocks proportionally
        timeline_horizontal_padding = 4
        timeline_scene_block_height = 24
        timeline_scene_block_y = timeline_horizontal_padding
        timeline_thumbnail_y = timeline_scene_block_y + timeline_scene_block_height + 4
        # clear previous image refs (we'll reassign)
        timeline_canvas_widget.scene_canvas_image_refs = {}
        for video_editor_scene in self.video_editor_scenes:
            scene_block_start_x = int(
                round((video_editor_scene.start_frame / max(self.video_state.frame_count, 1)) * (timeline_canvas_width - 2 * timeline_horizontal_padding))
            ) + timeline_horizontal_padding
            scene_block_end_x = int(
                round((video_editor_scene.end_frame / max(self.video_state.frame_count, 1)) * (timeline_canvas_width - 2 * timeline_horizontal_padding))
            ) + timeline_horizontal_padding
            if scene_block_end_x <= scene_block_start_x:
                scene_block_end_x = scene_block_start_x + 1
            # Block color
            timeline_canvas_widget.create_rectangle(
                scene_block_start_x,
                timeline_scene_block_y,
                scene_block_end_x,
                timeline_scene_block_y + timeline_scene_block_height,
                fill=video_editor_scene.color,
                outline="",
            )
            # Index label
            timeline_canvas_widget.create_text(
                scene_block_start_x + 4,
                timeline_scene_block_y + timeline_scene_block_height // 2,
                text=f"{video_editor_scene.index}",
                fill="black",
                anchor=tk.W,
            )
            # Status badge
            scene_status_badge_color = VIDEO_SCENE_EDITOR_STATUS_BADGE_COLORS.get(video_editor_scene.status, "#2b3f5c")
            timeline_canvas_widget.create_rectangle(
                scene_block_end_x - 38,
                timeline_scene_block_y + 4,
                scene_block_end_x - 4,
                timeline_scene_block_y + timeline_scene_block_height - 4,
                fill=scene_status_badge_color,
                outline="",
            )
            timeline_canvas_widget.create_text(
                scene_block_end_x - 21,
                timeline_scene_block_y + timeline_scene_block_height // 2,
                text=video_editor_scene.status[0],
                fill="white",
            )
            # Thumbnail (if any) centered above block region
            scene_thumbnail_image = self.scene_preview_image_cache.get(video_editor_scene.index)
            if not scene_thumbnail_image and video_editor_scene.preview_path:
                self.cache_scene_preview_thumbnail(video_editor_scene)
                scene_thumbnail_image = self.scene_preview_image_cache.get(video_editor_scene.index)
            if scene_thumbnail_image:
                scene_thumbnail_width = scene_thumbnail_image.width()
                scene_block_middle_x = (scene_block_start_x + scene_block_end_x) // 2
                scene_thumbnail_x = max(
                    timeline_horizontal_padding,
                    min(
                        timeline_canvas_width - timeline_horizontal_padding - scene_thumbnail_width,
                        scene_block_middle_x - scene_thumbnail_width // 2,
                    ),
                )
                canvas_image_id = timeline_canvas_widget.create_image(
                    scene_thumbnail_x,
                    timeline_thumbnail_y,
                    anchor=tk.NW,
                    image=scene_thumbnail_image,
                )

                # Store image reference for animation updates
                timeline_canvas_widget.scene_canvas_image_refs[video_editor_scene.index] = canvas_image_id

                # Start animation if this scene has animated frames
                if video_editor_scene.index in self.scene_animated_preview_cache:
                    self.start_scene_preview_animation(video_editor_scene.index)
        # Current playhead
        playhead_x = int(
            round(
                (self.video_state.current_frame_index / max(self.video_state.frame_count - 1, 1))
                * (timeline_canvas_width - 2 * timeline_horizontal_padding)
            )
        ) + timeline_horizontal_padding
        timeline_canvas_widget.create_line(playhead_x, 0, playhead_x, timeline_canvas_height, fill=VIDEO_SCENE_EDITOR_TIMELINE_TEXT_COLOR)

        # Start animations for all visible animated scenes
        self.start_visible_scene_preview_animations()

    def on_scene_timeline_click(self, timeline_click_event):
        if not self.video_editor_scenes:
            return
        timeline_canvas_widget = self.video_scene_timeline_canvas
        timeline_canvas_width = max(timeline_canvas_widget.winfo_width(), 1)
        timeline_horizontal_padding = 4
        relative_timeline_position = max(
            0.0,
            min(1.0, (timeline_click_event.x - timeline_horizontal_padding) / max(timeline_canvas_width - 2 * timeline_horizontal_padding, 1)),
        )
        clicked_video_frame_index = int(round(relative_timeline_position * (self.video_state.frame_count - 1)))
        # Jump to that frame
        self.video_state.current_frame_index = clicked_video_frame_index
        self.video_timeline_scale.set(self.video_state.current_frame_index)
        self.show_current_video_frame()
        # Also select containing scene
        for scene_list_index, video_editor_scene in enumerate(self.video_editor_scenes):
            if video_editor_scene.start_frame <= clicked_video_frame_index <= video_editor_scene.end_frame:
                self.selected_scene_index = scene_list_index
                break
        self.load_selected_scene_into_ui()

    def load_selected_scene_into_ui(self):
        if 0 <= self.selected_scene_index < len(self.video_editor_scenes):
            video_editor_scene = self.video_editor_scenes[self.selected_scene_index]
            self.selected_scene_label.config(
                text=(
                    f"#{video_editor_scene.index}  {video_editor_scene.start_time:.2f}s - {video_editor_scene.end_time:.2f}s  "
                    f"({video_editor_scene.end_frame - video_editor_scene.start_frame + 1} fr)"
                )
            )
            self.selected_scene_status_variable.set(video_editor_scene.status)
            self.scene_notes_text.delete("1.0", tk.END)
            self.scene_notes_text.insert("1.0", video_editor_scene.notes or "")
        else:
            self.selected_scene_label.config(text="-")
            self.scene_notes_text.delete("1.0", tk.END)

    def on_selected_scene_status_changed(self):
        if 0 <= self.selected_scene_index < len(self.video_editor_scenes):
            video_editor_scene = self.video_editor_scenes[self.selected_scene_index]
            video_editor_scene.status = self.selected_scene_status_variable.get()
            self.draw_scene_timeline()
            self.save_scene_project()

    def save_selected_scene_notes(self):
        if 0 <= self.selected_scene_index < len(self.video_editor_scenes):
            video_editor_scene = self.video_editor_scenes[self.selected_scene_index]
            video_editor_scene.notes = self.scene_notes_text.get("1.0", tk.END).strip()
            self.show_video_scene_editor_status(f"Notes saved for scene {video_editor_scene.index}.")
            self.save_scene_project()
    #endregion

    #region PROJECT
    def get_scene_project_file_path(self) -> str:
        video_file_base_path = os.path.splitext(self.video_state.path)[0]
        return video_file_base_path + ".scene_editor.json"

    def load_scene_project(self):
        self.video_scene_project_loaded = False
        scene_project_file_path = self.get_scene_project_file_path()
        if not os.path.exists(scene_project_file_path):
            return
        try:
            with open(scene_project_file_path, "r", encoding="utf-8") as scene_project_file:
                scene_project_data = json.load(scene_project_file)
            if scene_project_data.get("video_path") != self.video_state.path:
                return
            # Load scenes
            serialized_scene_entries = scene_project_data.get("scenes", [])
            self.video_editor_scenes = []
            for serialized_scene_entry in serialized_scene_entries:
                video_editor_scene = VideoSceneEditorScene(
                    index=int(serialized_scene_entry.get("index", 0)),
                    start_frame=int(serialized_scene_entry.get("start_frame", 0)),
                    end_frame=int(serialized_scene_entry.get("end_frame", 0)),
                    start_time=float(serialized_scene_entry.get("start_time", 0.0)),
                    end_time=float(serialized_scene_entry.get("end_time", 0.0)),
                    color=serialized_scene_entry.get("color", VideoSceneEditorScene.random_color()),
                    status=serialized_scene_entry.get("status", "KEEP"),
                    notes=serialized_scene_entry.get("notes", ""),
                    preview_path=serialized_scene_entry.get("preview_path", ""),
                )
                self.video_editor_scenes.append(video_editor_scene)
            # Cache thumbs
            self.scene_preview_image_cache.clear()
            self.stop_all_scene_preview_animations()
            for video_editor_scene in self.video_editor_scenes:
                if video_editor_scene.preview_path:
                    self.cache_scene_preview_thumbnail(video_editor_scene)
            self.selected_scene_index = 0 if self.video_editor_scenes else -1
            self.video_scene_project_loaded = True
            self.show_video_scene_editor_status("Project loaded.")
        except Exception as scene_project_load_error:
            self.show_video_scene_editor_status(f"Project load failed: {scene_project_load_error}")

    def save_scene_project(self):
        if not self.video_state.path:
            return
        scene_project_file_path = self.get_scene_project_file_path()
        try:
            scene_project_data = {
                "video_path": self.video_state.path,
                "frame_count": self.video_state.frame_count,
                "fps": self.video_state.fps,
                "scenes": [
                    {
                        "index": video_editor_scene.index,
                        "start_frame": video_editor_scene.start_frame,
                        "end_frame": video_editor_scene.end_frame,
                        "start_time": video_editor_scene.start_time,
                        "end_time": video_editor_scene.end_time,
                        "color": video_editor_scene.color,
                        "status": video_editor_scene.status,
                        "notes": video_editor_scene.notes,
                        "preview_path": video_editor_scene.preview_path,
                    }
                    for video_editor_scene in self.video_editor_scenes
                ],
            }
            with open(scene_project_file_path, "w", encoding="utf-8") as scene_project_file:
                json.dump(scene_project_data, scene_project_file, indent=2)
        except Exception as scene_project_save_error:
            self.show_video_scene_editor_status(f"Project save failed: {scene_project_save_error}")
    #endregion

    #region HELPERS
    @staticmethod
    def create_video_scene_editor_validated_number_entry(
        parent_widget,
        numeric_text_variable,
        minimum_numeric_value,
        maximum_numeric_value,
        numeric_value_type,
        entry_width=7,
    ):
        """Create a validated numeric input that commits on Return/focus-out and clamps out-of-range values."""
        def clamp_numeric_value(numeric_value):
            return min(max(numeric_value, minimum_numeric_value), maximum_numeric_value)

        try:
            initial_numeric_value = clamp_numeric_value(numeric_value_type(numeric_text_variable.get()))
        except (TypeError, ValueError, tk.TclError):
            initial_numeric_value = minimum_numeric_value

        last_valid_numeric_value = [initial_numeric_value]
        numeric_text_variable.set(f"{initial_numeric_value:g}")
        numeric_input_entry = ttk.Entry(parent_widget, textvariable=numeric_text_variable, width=entry_width)

        def sync_last_valid_numeric_value(*_trace_args):
            try:
                traced_numeric_value = numeric_value_type(str(numeric_text_variable.get()).strip())
            except (TypeError, ValueError, tk.TclError):
                return
            if minimum_numeric_value <= traced_numeric_value <= maximum_numeric_value:
                last_valid_numeric_value[0] = traced_numeric_value

        def commit_numeric_input(*_event_args):
            try:
                committed_numeric_value = numeric_value_type(str(numeric_text_variable.get()).strip())
            except (TypeError, ValueError, tk.TclError):
                numeric_text_variable.set(f"{last_valid_numeric_value[0]:g}")
                return
            committed_numeric_value = clamp_numeric_value(committed_numeric_value)
            last_valid_numeric_value[0] = committed_numeric_value
            numeric_text_variable.set(f"{committed_numeric_value:g}")

        numeric_text_variable.trace_add("write", sync_last_valid_numeric_value)
        numeric_input_entry.bind("<Return>", commit_numeric_input)
        numeric_input_entry.bind("<FocusOut>", commit_numeric_input)
        return numeric_input_entry

    @staticmethod
    def _read_integer_input_value(integer_text_variable, default_numeric_value, minimum_numeric_value, maximum_numeric_value):
        try:
            integer_input_value = int(integer_text_variable.get())
        except (TypeError, ValueError, tk.TclError):
            return default_numeric_value
        return max(minimum_numeric_value, min(maximum_numeric_value, integer_input_value))

    @staticmethod
    def _read_float_input_value(float_text_variable, default_numeric_value, minimum_numeric_value, maximum_numeric_value):
        try:
            float_input_value = float(float_text_variable.get())
        except (TypeError, ValueError, tk.TclError):
            return default_numeric_value
        return max(minimum_numeric_value, min(maximum_numeric_value, float_input_value))
    #endregion
#endregion


#region ENTRY
def run_video_scene_editor():
    video_scene_editor_root_window = tk.Tk()
    VideoSceneEditorApp(video_scene_editor_root_window)
    video_scene_editor_root_window.geometry("1280x800")
    video_scene_editor_root_window.minsize(900, 600)
    video_scene_editor_root_window.title("VIDEO Scene Editor")
    video_scene_editor_root_window.mainloop()


if __name__ == "__main__":
    run_video_scene_editor()
#endregion
