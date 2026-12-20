"""
VIDEO REVIEW AND RANK
Browse folders of videos, move videos into ranked folders with mouse clicks
Project-scale review and ranking for stable diffusion video projects

VERSION:: 20251002
STATUS:: working
DESCRIPTIONSHORT:: Multi-project video review and ranking browser.
DESCRIPTIONLONG:: PyQt video review tool for browsing category and item project folders, previewing videos as thumbnails with hover playback through ffmpeg-generated MPEG-1 proxies, ranking videos into numbered subfolders with mouse clicks, opening files in Explorer, and saving reusable project settings.
NAMESHORT:: Video Review
NAMELONG:: Video Review and Rank Multi Project
"""

#region DOCS
# Workflow: choose a project folder, browse category and item folders, then hover
# video thumbnails to play them and click to rank them into numbered subfolders.
# Left click moves to 01, right click moves to 02, and middle click reveals the
# file in Explorer. Project folder settings can be saved and restored by name.
# Temp caching: only ffmpeg proxy copies are locked during playback, originals are
# never locked. Proxies are MPEG-1/MP2 .mpg files because DirectShow decodes them
# natively on Windows without third-party codecs.
#endregion

#region IMPORT
import os
import sys
import json
import threading
import shutil
import subprocess
from PyQt5.QtWidgets import (QApplication, QMainWindow, QLabel, QVBoxLayout,
                             QWidget, QGridLayout, QScrollArea, QPushButton, QHBoxLayout,
                             QLineEdit, QFileDialog, QCheckBox, QFrame, QSizePolicy)

from PyQt5.QtCore import (Qt, QThreadPool, QRunnable, pyqtSignal, QObject,
                          QEvent, QUrl, QRect, QPoint, QTimer)
import qdarkstyle
import cv2
from PIL import Image
from PyQt5.QtGui import QPixmap, QFontMetrics


try:
    from PyQt5.QtMultimedia import QMediaPlayer, QMediaContent
    from PyQt5.QtMultimediaWidgets import QVideoWidget
    QT_MULTIMEDIA_AVAILABLE = True
except ImportError:
    QT_MULTIMEDIA_AVAILABLE = False
#endregion

#region CONST
VIDEO_REVIEW_VALID_VIDEO_EXTENSIONS = ('.mp4', '.webm')
VIDEO_REVIEW_BASE_THUMBNAIL_WIDTH_PX = 864
VIDEO_REVIEW_BASE_THUMBNAIL_HEIGHT_PX = 648
#endregion

#region FFMPEG
def resolve_ffmpeg_path(ffmpeg_project_dir: str) -> str:
    """
    Attempt to resolve a usable ffmpeg executable path with clear debug output.
    Priority:
    1) Env var FFMPEG_PATH if valid
    2) Common project-local folders (tools/ffmpeg, ffmpeg/bin)
    3) Common system locations (C:\\ffmpeg\\bin, Program Files)
    4) Fallback to just 'ffmpeg' (PATH)
    Returns the path string (may be just 'ffmpeg').
    """
    ffmpeg_candidate_paths = []
    ffmpeg_env_path = os.environ.get("FFMPEG_PATH")
    if ffmpeg_env_path:
        ffmpeg_candidate_paths.append(ffmpeg_env_path)

    if ffmpeg_project_dir:
        ffmpeg_candidate_paths.extend([
            os.path.join(ffmpeg_project_dir, "tools", "ffmpeg", "ffmpeg.exe"),
            os.path.join(ffmpeg_project_dir, "tools", "ffmpeg", "bin", "ffmpeg.exe"),
            os.path.join(ffmpeg_project_dir, "ffmpeg", "bin", "ffmpeg.exe"),
        ])

    # System locations - C:/tools/ffmpeg.exe is the user's standard install spot
    ffmpeg_candidate_paths.extend([
        r"C:\tools\ffmpeg.exe",
        r"C:/tools/ffmpeg.exe",
        r"C:\\ffmpeg\\bin\\ffmpeg.exe",
        r"C:\\Program Files\\ffmpeg\\bin\\ffmpeg.exe",
        r"C:\\Program Files (x86)\\ffmpeg\\bin\\ffmpeg.exe",
    ])

    # Deduplicate while preserving order
    seen_ffmpeg_candidates = set()
    unique_ffmpeg_candidates = []
    for ffmpeg_candidate_path in ffmpeg_candidate_paths:
        if ffmpeg_candidate_path and ffmpeg_candidate_path not in seen_ffmpeg_candidates:
            unique_ffmpeg_candidates.append(ffmpeg_candidate_path)
            seen_ffmpeg_candidates.add(ffmpeg_candidate_path)

    print("[DEBUG] Attempting to resolve ffmpeg path. Candidates:")
    for ffmpeg_candidate_path in unique_ffmpeg_candidates:
        print(f"[DEBUG]  - {ffmpeg_candidate_path}")

    for ffmpeg_candidate_path in unique_ffmpeg_candidates:
        if os.path.isfile(ffmpeg_candidate_path):
            print(f"[DEBUG] Using ffmpeg at: {ffmpeg_candidate_path}")
            return ffmpeg_candidate_path

    print("[DEBUG] Falling back to 'ffmpeg' from PATH.")
    return "ffmpeg"
#endregion

#region WORKER
class WorkerSignals(QObject):
    video_loading_finished = pyqtSignal()
    video_loading_error = pyqtSignal(tuple)
    video_loading_result = pyqtSignal(object)

class VideoLoader(QRunnable):
    """
    Loads video paths and creates temp proxies and thumbnails for only those needed (visible in UI).
    """
    # Ensure only one ffmpeg runs at a time across all workers
    _video_loader_ffmpeg_lock = threading.Lock()

    def __init__(self, video_file_paths, proxy_temp_dir_path, ffmpeg_executable_path: str):
        super().__init__()
        self.video_file_paths = video_file_paths
        self.proxy_temp_dir_path = proxy_temp_dir_path
        self.signals = WorkerSignals()
        self.ffmpeg_executable_path = ffmpeg_executable_path or "ffmpeg"

    def run(self):
        loaded_video_results = []
        for video_file_path in self.video_file_paths:
            try:
                proxy_video_path = self.create_temp_proxy(video_file_path)
                thumbnail_image_path = self.create_thumbnail(video_file_path)
                loaded_video_results.append((video_file_path, proxy_video_path, thumbnail_image_path))
            except Exception as video_load_error:
                self.signals.video_loading_error.emit((video_load_error, video_file_path))
        self.signals.video_loading_result.emit(loaded_video_results)
        self.signals.video_loading_finished.emit()

    def create_temp_proxy(self, video_file_path):
        video_base_name = os.path.splitext(os.path.basename(video_file_path))[0]
        # MPEG-1 video + MP2 audio in an .mpg container. This is the MOST
        # compatible format for PyQt5's QMediaPlayer on Windows: DirectShow
        # decodes MPEG-1/MP2 natively with no third-party codecs required.
        # H.264/AAC .mp4 proxies fail with DirectShow error 0x80040266
        # ("no suitable decompressor") on machines lacking an H.264 DShow filter.
        proxy_video_path = os.path.join(self.proxy_temp_dir_path, video_base_name + "_proxy.mpg")
        if os.path.exists(proxy_video_path) and os.path.getsize(proxy_video_path) > 0:
            print(f"[DEBUG] Proxy exists, skipping: {proxy_video_path}")
            return proxy_video_path
        # Convert to a small, fast-playback MPEG-1 proxy using ffmpeg
        if os.path.basename(self.ffmpeg_executable_path).lower() == "ffmpeg" and os.path.sep not in self.ffmpeg_executable_path:
            print("[DEBUG] ffmpeg will be resolved via PATH: 'ffmpeg'")
        else:
            print(f"[DEBUG] Using explicit ffmpeg path: {self.ffmpeg_executable_path}")
        if not (os.path.sep not in self.ffmpeg_executable_path) and not os.path.isfile(self.ffmpeg_executable_path):
            print(f"[ERROR] ffmpeg path not found: {self.ffmpeg_executable_path}")
            raise FileNotFoundError(f"ffmpeg not found at {self.ffmpeg_executable_path}")

        ffmpeg_proxy_command = [
            self.ffmpeg_executable_path, "-y", "-i", video_file_path,
            "-c:v", "mpeg1video", "-q:v", "5",
            "-c:a", "mp2", "-b:a", "192k",
            "-vf", "scale=960:720:force_original_aspect_ratio=decrease",
            proxy_video_path
        ]
        print(f"[DEBUG] Running ffmpeg for proxy: {' '.join(ffmpeg_proxy_command)}")
        try:
            # Serialize all ffmpeg invocations
            with VideoLoader._video_loader_ffmpeg_lock:
                ffmpeg_process_result = subprocess.run(ffmpeg_proxy_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            print(f"[DEBUG] ffmpeg stdout: {ffmpeg_process_result.stdout.decode('utf-8', errors='ignore')}")
            print(f"[DEBUG] ffmpeg stderr: {ffmpeg_process_result.stderr.decode('utf-8', errors='ignore')}")
            # Verify output exists and is non-empty
            if not os.path.exists(proxy_video_path) or os.path.getsize(proxy_video_path) == 0:
                raise RuntimeError(f"ffmpeg reported success but output not found or empty: {proxy_video_path}")
        except subprocess.CalledProcessError as ffmpeg_process_error:
            print(f"[ERROR] ffmpeg failed for {video_file_path}: {ffmpeg_process_error.stderr.decode('utf-8', errors='ignore')}")
            raise
        except FileNotFoundError as ffmpeg_missing_error:
            print(f"[ERROR] ffmpeg executable not found: {self.ffmpeg_executable_path}. Error: {ffmpeg_missing_error}")
            raise
        return proxy_video_path

    def create_thumbnail(self, video_file_path):
        video_base_name = os.path.splitext(os.path.basename(video_file_path))[0]
        thumbnail_image_path = os.path.join(self.proxy_temp_dir_path, video_base_name + "_thumb.jpg")
        if os.path.exists(thumbnail_image_path) and os.path.getsize(thumbnail_image_path) > 0:
            print(f"[DEBUG] Thumbnail exists, skipping: {thumbnail_image_path}")
            return thumbnail_image_path
        try:
            video_capture = cv2.VideoCapture(video_file_path)
            frame_read_success, captured_frame = video_capture.read()
            video_capture.release()
            if frame_read_success and captured_frame is not None:
                rgb_frame_array = cv2.cvtColor(captured_frame, cv2.COLOR_BGR2RGB)
                thumbnail_pil_image = Image.fromarray(rgb_frame_array)
                # Compute scale to fit base thumbnail size while keeping aspect ratio
                thumbnail_target_width_px, thumbnail_target_height_px = VIDEO_REVIEW_BASE_THUMBNAIL_WIDTH_PX, VIDEO_REVIEW_BASE_THUMBNAIL_HEIGHT_PX
                source_width_px, source_height_px = thumbnail_pil_image.size
                thumbnail_scale_ratio = min(thumbnail_target_width_px / source_width_px, thumbnail_target_height_px / source_height_px)
                scaled_width_px = int(source_width_px * thumbnail_scale_ratio)
                scaled_height_px = int(source_height_px * thumbnail_scale_ratio)
                thumbnail_pil_image = thumbnail_pil_image.resize((scaled_width_px, scaled_height_px), Image.LANCZOS)
                padded_thumbnail_image = Image.new("RGB", (thumbnail_target_width_px, thumbnail_target_height_px), (0, 0, 0))
                padded_thumbnail_image.paste(thumbnail_pil_image, ((thumbnail_target_width_px - scaled_width_px) // 2, (thumbnail_target_height_px - scaled_height_px) // 2))
                padded_thumbnail_image.save(thumbnail_image_path, "JPEG")
                return thumbnail_image_path
        except Exception as thumbnail_create_error:
            print(f"[ERROR] Failed to create thumbnail for {video_file_path}: {thumbnail_create_error}")
        return None
#endregion

#region WIDGET
class VideoWidget(QWidget):
    """
    Widget that shows a thumbnail by default and plays a video from a temp proxy on hover (QMediaPlayer/QVideoWidget, MPEG-1/MP2 mpg).
    """
    def __init__(self, source_video_path, proxy_video_path, thumbnail_image_path, display_width_px, display_height_px, parent=None):
        super().__init__(parent)
        self.source_video_path = source_video_path
        self.proxy_video_path = proxy_video_path
        self.thumbnail_image_path = thumbnail_image_path
        self.video_display_width_px = display_width_px
        self.video_display_height_px = display_height_px
        self.video_widget_layout = QVBoxLayout(self)
        self.video_widget_layout.setContentsMargins(0, 0, 0, 0)
        self.video_widget_layout.setSpacing(0)
        self.setLayout(self.video_widget_layout)

        self.video_thumbnail_label = QLabel(self)
        self.video_thumbnail_label.setAlignment(Qt.AlignCenter)
        self.video_thumbnail_label.setFixedSize(self.video_display_width_px, self.video_display_height_px)
        if self.thumbnail_image_path and os.path.exists(self.thumbnail_image_path):
            thumbnail_pixmap = QPixmap(self.thumbnail_image_path)
            thumbnail_pixmap = thumbnail_pixmap.scaled(self.video_display_width_px, self.video_display_height_px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.video_thumbnail_label.setPixmap(thumbnail_pixmap)
        else:
            self.video_thumbnail_label.setText("No thumbnail")
        self.video_widget_layout.addWidget(self.video_thumbnail_label)

        self.video_output_widget = None
        self.media_player = None
        self.setFixedSize(self.video_display_width_px, self.video_display_height_px)
        self.setMouseTracking(True)

    def enterEvent(self, enter_event):
        print(f"[DEBUG] enterEvent for {self.source_video_path}")
        print(f"[DEBUG] Temp proxy: {self.proxy_video_path}")
        if not self.proxy_video_path or not os.path.exists(self.proxy_video_path):
            print(f"[ERROR] Temp video file does not exist: {self.proxy_video_path}")
        else:
            print(f"[DEBUG] Temp video file exists, size: {os.path.getsize(self.proxy_video_path)} bytes")
        if QT_MULTIMEDIA_AVAILABLE and self.proxy_video_path and os.path.exists(self.proxy_video_path):
            if not self.video_output_widget:
                print(f"[DEBUG] Creating QVideoWidget and QMediaPlayer for {self.proxy_video_path}")
                self.video_output_widget = QVideoWidget(self)
                self.video_output_widget.setFixedSize(self.video_display_width_px, self.video_display_height_px)
                self.video_widget_layout.addWidget(self.video_output_widget)
                self.media_player = QMediaPlayer(self)
                self.media_player.setVideoOutput(self.video_output_widget)
                self.media_player.setMedia(QMediaContent(QUrl.fromLocalFile(self.proxy_video_path)))
                self.media_player.setVolume(100)
                self.media_player.error.connect(self._on_player_error)
                self.media_player.stateChanged.connect(self._on_player_state_changed)
                self.media_player.mediaStatusChanged.connect(self._on_media_status_changed)
            self.video_thumbnail_label.hide()
            self.video_output_widget.show()
            self.video_output_widget.raise_()
            print(f"[DEBUG] Calling player.play() for {self.proxy_video_path}")
            self.media_player.play()

    def _on_player_error(self, player_error_code):
        print(f"[PLAYER ERROR] {self.media_player.errorString()} (code: {player_error_code}) for file: {self.proxy_video_path}")

    def _on_player_state_changed(self, player_state):
        print(f"[PLAYER STATE] State changed to {player_state} for file: {self.proxy_video_path}")

    def _on_media_status_changed(self, media_status):
        # Loop video if at end
        if media_status == QMediaPlayer.EndOfMedia:
            print(f"[DEBUG] Looping video for {self.proxy_video_path}")
            self.media_player.setPosition(0)
            self.media_player.play()

    def stop_playback(self):
        if self.media_player and self.video_output_widget:
            self.media_player.pause()
            self.video_output_widget.hide()
            self.video_thumbnail_label.show()

    def leaveEvent(self, leave_event):
        self.stop_playback()
#endregion

#region UI
class MainWindow(QMainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)

        # Settings file path
        self.video_review_settings_file_path = os.path.join(os.path.dirname(__file__), 'video_review_settings.json')

        # Basic config
        self.video_review_project_folder_path = os.getcwd()
        self.middle_folder_name = ''
        self.excluded_category_names = []
        self.excluded_item_name_prefix = '00_'
        self.default_font_size_px = 12
        self.video_thumbnail_width_px = VIDEO_REVIEW_BASE_THUMBNAIL_WIDTH_PX
        self.video_thumbnail_height_px = VIDEO_REVIEW_BASE_THUMBNAIL_HEIGHT_PX
        self.current_category_name = None
        self.current_item_name = None
        self.current_video_folder_path = ''
        self.current_project_settings_name = ''
        self.show_ranked_01_mode = False  # Toggle for showing 01 subfolders

        # Data structures
        self.current_video_file_paths = []
        self.video_player_widgets = []       # holds references to VideoWidgets that are currently displayed
        self.video_temp_proxy_paths = {}     # source_video_path -> proxy_video_path
        self.item_buttons_by_name = {}       # ITEM buttons by name
        self.item_video_counts_by_name = {}  # Count videos per ITEM
        self.video_loader_threadpool = QThreadPool()

        self.init_ui()

    def init_ui(self):
        self.setWindowTitle("Video Review and Rank --- LEFT CLICK = 1 --- RIGHT CLICK = 2")
        self.setGeometry(100, 100, 1200, 800)
        self.setStyleSheet("background-color: black;")

        self.video_review_central_widget = QWidget(self)
        self.setCentralWidget(self.video_review_central_widget)
        self.video_review_main_layout = QVBoxLayout(self.video_review_central_widget)
        self.video_review_main_layout.setContentsMargins(2, 2, 2, 2)
        self.video_review_main_layout.setSpacing(2)

        # Project settings panel at the very top
        self.project_settings_widget = QWidget()
        self.project_settings_layout = QHBoxLayout(self.project_settings_widget)
        self.project_settings_layout.setContentsMargins(0, 0, 0, 0)
        self.project_settings_layout.setSpacing(2)

        # Project name input
        self.project_settings_name_input = QLineEdit()
        self.project_settings_name_input.setPlaceholderText("Project Settings Name")
        self.project_settings_name_input.setText(self.current_project_settings_name)

        # Save settings button
        self.save_settings_button = QPushButton("Save Settings")
        self.save_settings_button.clicked.connect(self.save_current_settings)

        # Add to settings layout
        self.project_settings_layout.addWidget(self.project_settings_name_input)
        self.project_settings_layout.addWidget(self.save_settings_button)

        # Project buttons container
        self.saved_projects_container = QFrame()
        self.saved_projects_layout = QHBoxLayout(self.saved_projects_container)
        self.saved_projects_layout.setContentsMargins(0, 0, 0, 0)
        self.saved_projects_layout.setSpacing(2)
        self.load_project_buttons()

        # Add settings widgets to main layout
        self.video_review_main_layout.addWidget(self.project_settings_widget)
        self.video_review_main_layout.addWidget(self.saved_projects_container)

        # Add a separator line
        settings_panel_separator = QFrame()
        settings_panel_separator.setFrameShape(QFrame.HLine)
        settings_panel_separator.setFrameShadow(QFrame.Sunken)
        settings_panel_separator.setStyleSheet("background-color: #404040; margin: 0;")
        settings_panel_separator.setMaximumHeight(1)
        self.video_review_main_layout.addWidget(settings_panel_separator)

        # Top panel for PROJECT folder selection
        self.project_folder_controls_widget = QWidget()
        self.project_folder_controls_layout = QHBoxLayout(self.project_folder_controls_widget)
        self.project_folder_controls_layout.setContentsMargins(0, 0, 0, 0)
        self.project_folder_controls_layout.setSpacing(2)
        self.project_folder_line_edit = QLineEdit()
        self.project_folder_line_edit.setPlaceholderText("Enter PROJECT folder path")
        self.project_folder_line_edit.setText(self.video_review_project_folder_path)
        self.project_folder_line_edit.returnPressed.connect(self.project_folder_changed)

        self.middle_folder_line_edit = QLineEdit()
        self.middle_folder_line_edit.setPlaceholderText("Enter optional middle folder name")
        self.middle_folder_line_edit.returnPressed.connect(self.middle_folder_changed)

        self.use_gen_folder_checkbox = QCheckBox("Use 'gen' folder")
        self.use_gen_folder_checkbox.setChecked(True)
        self.use_gen_folder_checkbox.toggled.connect(self.use_gen_folder_toggled)

        self.browse_project_folder_button = QPushButton("Browse")
        self.browse_project_folder_button.clicked.connect(self.browse_project_folder)

        self.toggle_01_button = QPushButton("Show 01")
        self.toggle_01_button.setCheckable(True)
        self.toggle_01_button.setStyleSheet("""
            QPushButton {
                background-color: #2a2a2a;
                border: 1px solid #404040;
                padding: 4px 12px;
                color: #c0c0c0;
            }
            QPushButton:checked {
                background-color: #4287f5;
                color: white;
            }
            QPushButton:hover {
                background-color: #404040;
            }
        """)
        self.toggle_01_button.clicked.connect(self.toggle_01_mode)

        self.open_current_folder_button = QPushButton("Open Folder")
        self.open_current_folder_button.setStyleSheet("""
            QPushButton {
                background-color: #2a2a2a;
                border: 1px solid #404040;
                padding: 4px 12px;
                color: #c0c0c0;
            }
            QPushButton:hover {
                background-color: #404040;
            }
        """)
        self.open_current_folder_button.clicked.connect(self.open_current_folder)

        # Add widgets to the top layout
        self.project_folder_controls_layout.addWidget(self.project_folder_line_edit)
        self.project_folder_controls_layout.addWidget(self.middle_folder_line_edit)
        self.project_folder_controls_layout.addWidget(self.use_gen_folder_checkbox)
        self.project_folder_controls_layout.addWidget(self.browse_project_folder_button)
        self.project_folder_controls_layout.addWidget(self.toggle_01_button)
        self.project_folder_controls_layout.addWidget(self.open_current_folder_button)
        self.video_review_main_layout.addWidget(self.project_folder_controls_widget)

        # ffmpeg path selection
        self.ffmpeg_controls_layout = QHBoxLayout()
        self.ffmpeg_path_line_edit = QLineEdit()
        self.ffmpeg_path_line_edit.setPlaceholderText("Path to ffmpeg.exe (optional)")
        # Pre-resolve default
        try:
            default_ffmpeg_path = resolve_ffmpeg_path(self.video_review_project_folder_path)
        except Exception:
            default_ffmpeg_path = "ffmpeg"
        self.ffmpeg_path_line_edit.setText(default_ffmpeg_path)
        self.browse_ffmpeg_button = QPushButton("FFmpeg...")
        self.browse_ffmpeg_button.clicked.connect(self.browse_ffmpeg_exe)
        self.ffmpeg_controls_layout.addWidget(QLabel("ffmpeg:"))
        self.ffmpeg_controls_layout.addWidget(self.ffmpeg_path_line_edit)
        self.ffmpeg_controls_layout.addWidget(self.browse_ffmpeg_button)
        self.video_review_main_layout.addLayout(self.ffmpeg_controls_layout)

        # Main horizontal layout for CATEGORY, ITEM, and videos
        self.video_review_panels_layout = QHBoxLayout()
        self.video_review_main_layout.addLayout(self.video_review_panels_layout)

        # Left panel (CATEGORY)
        self.category_widget = QWidget()
        self.category_layout = QVBoxLayout()
        self.category_layout.setContentsMargins(0, 0, 0, 0)
        self.category_layout.setSpacing(1)
        self.category_widget.setLayout(self.category_layout)
        self.category_scroll_area = QScrollArea()
        self.category_scroll_area.setWidgetResizable(True)
        self.category_scroll_area.setWidget(self.category_widget)
        self.video_review_panels_layout.addWidget(self.category_scroll_area)

        self.category_multiplier_line_edit = QLineEdit()
        self.category_multiplier_line_edit.setPlaceholderText("Multiplier (default 1.0)")
        self.category_multiplier_line_edit.setText("1.0")
        self.category_multiplier_line_edit.returnPressed.connect(self.adjust_sizes)
        self.category_layout.addWidget(self.category_multiplier_line_edit)

        # Middle panel (ITEM)
        self.item_widget = QWidget()
        self.item_layout = QVBoxLayout()
        self.item_layout.setContentsMargins(0, 0, 0, 0)
        self.item_layout.setSpacing(1)
        self.item_widget.setLayout(self.item_layout)
        self.item_scroll_area = QScrollArea()
        self.item_scroll_area.setWidgetResizable(True)
        self.item_scroll_area.setWidget(self.item_widget)
        self.video_review_panels_layout.addWidget(self.item_scroll_area)

        self.item_multiplier_line_edit = QLineEdit()
        self.item_multiplier_line_edit.setPlaceholderText("Multiplier (default 1.0)")
        self.item_multiplier_line_edit.setText("1.0")
        self.item_multiplier_line_edit.returnPressed.connect(self.adjust_sizes)
        self.item_layout.addWidget(self.item_multiplier_line_edit)

        # Right panel (videos)
        self.video_grid_panel_widget = QWidget()
        self.video_grid_panel_layout = QVBoxLayout()
        self.video_grid_panel_layout.setContentsMargins(0, 0, 0, 0)
        self.video_grid_panel_layout.setSpacing(1)
        self.video_grid_panel_widget.setLayout(self.video_grid_panel_layout)
        self.video_review_panels_layout.addWidget(self.video_grid_panel_widget)

        self.video_grid_scroll_area = QScrollArea(self)
        self.video_grid_scroll_area.setWidgetResizable(True)
        self.video_grid_widget = QWidget()
        self.video_grid_layout = QGridLayout(self.video_grid_widget)
        self.video_grid_scroll_area.setWidget(self.video_grid_widget)
        self.video_grid_panel_layout.addWidget(self.video_grid_scroll_area)

        self.video_multiplier_line_edit = QLineEdit()
        self.video_multiplier_line_edit.setPlaceholderText("Multiplier (default 1.0)")
        self.video_multiplier_line_edit.setText("1.0")
        self.video_multiplier_line_edit.returnPressed.connect(self.adjust_sizes)
        self.video_grid_panel_layout.addWidget(self.video_multiplier_line_edit)

        #region HOVER
        filename_hover_row_layout = QHBoxLayout()
        filename_hover_row_layout.addStretch(1)
        self.filename_hover_label = QLabel("")
        self.filename_hover_label.setStyleSheet("color: #A0A0A0; background: transparent; font-size: 12px;")
        filename_hover_row_layout.addWidget(self.filename_hover_label)
        self.video_grid_panel_layout.addLayout(filename_hover_row_layout)
        #endregion

        # Connect scroll events to pause offscreen playback
        self.video_grid_scroll_area.verticalScrollBar().valueChanged.connect(self.update_visible_video_players)
        self.video_grid_scroll_area.horizontalScrollBar().valueChanged.connect(self.update_visible_video_players)

        # Load initial CATEGORY buttons
        self.load_categories()

    def _show_status(self, status_message, status_color="red", status_duration_ms=3000):
        status_message_label = QLabel(status_message)
        status_message_label.setStyleSheet(f"color: {status_color};")
        self.video_review_main_layout.addWidget(status_message_label)
        QTimer.singleShot(status_duration_ms, status_message_label.deleteLater)

    def _resolve_item_path(self, item_folder_name=None, include_gen_folder=None):
        """Build path: project folder / current category / [middle folder /] [item folder] [/ gen]."""
        resolved_item_path = os.path.join(self.video_review_project_folder_path, self.current_category_name)
        if self.middle_folder_name:
            resolved_item_path = os.path.join(resolved_item_path, self.middle_folder_name)
        if item_folder_name:
            resolved_item_path = os.path.join(resolved_item_path, item_folder_name)
        if include_gen_folder is None:
            include_gen_folder = self.use_gen_folder_checkbox.isChecked()
        if include_gen_folder:
            resolved_item_path = os.path.join(resolved_item_path, 'gen')
        return resolved_item_path

    #region FOLDER
    def project_folder_changed(self):
        self.video_review_project_folder_path = self.project_folder_line_edit.text()
        if os.path.exists(self.video_review_project_folder_path):
            self.load_categories()
        else:
            self._show_status("The specified PROJECT folder does not exist.")

    def middle_folder_changed(self):
        self.middle_folder_name = self.middle_folder_line_edit.text()
        if self.current_category_name:
            selected_category_path = os.path.join(self.video_review_project_folder_path, self.current_category_name)
            self.load_items(selected_category_path)

    def browse_project_folder(self):
        selected_project_folder_path = QFileDialog.getExistingDirectory(self, "Select PROJECT Directory")
        if selected_project_folder_path:
            self.video_review_project_folder_path = selected_project_folder_path
            self.project_folder_line_edit.setText(self.video_review_project_folder_path)
            self.load_categories()

    def browse_ffmpeg_exe(self):
        selected_ffmpeg_path, _unused_filter = QFileDialog.getOpenFileName(self, "Select ffmpeg.exe", self.video_review_project_folder_path, "Executable (ffmpeg.exe)")
        if selected_ffmpeg_path:
            self.ffmpeg_path_line_edit.setText(selected_ffmpeg_path)

    def use_gen_folder_toggled(self, gen_folder_checked):
        # Reload items to update video counts and button colors
        if self.current_category_name:
            selected_category_path = os.path.join(self.video_review_project_folder_path, self.current_category_name)
            self.load_items(selected_category_path)
            # If an item is currently selected, reload videos
            if self.current_item_name:
                self.load_videos(self._resolve_item_path(self.current_item_name, include_gen_folder=False))

    #endregion

    #region LISTS
    def load_categories(self):
        # Clear existing CATEGORY buttons (except the lineEdit)
        for category_layout_index in reversed(range(self.category_layout.count() - 1)):
            category_layout_widget = self.category_layout.itemAt(category_layout_index).widget()
            if category_layout_widget is not None:
                category_layout_widget.deleteLater()

        category_folder_names = [
            category_folder_name for category_folder_name in os.listdir(self.video_review_project_folder_path)
            if os.path.isdir(os.path.join(self.video_review_project_folder_path, category_folder_name))
            and category_folder_name not in self.excluded_category_names
        ]
        category_folder_names.sort()

        self.category_button_widgets = []
        for category_folder_name in category_folder_names:
            category_button = QPushButton(category_folder_name)
            category_button.clicked.connect(self.category_button_clicked)
            # Set size policy to expand vertically to fill available space
            category_button.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
            self.category_layout.insertWidget(self.category_layout.count() - 1, category_button, 1)  # stretch factor 1
            self.category_button_widgets.append(category_button)

        self.adjust_sizes()

    def category_button_clicked(self):
        clicked_category_button = self.sender()
        selected_category_name = clicked_category_button.text()
        self.current_category_name = selected_category_name
        selected_category_path = os.path.join(self.video_review_project_folder_path, selected_category_name)
        self.load_items(selected_category_path)

    def load_items(self, category_folder_path):
        for item_layout_index in reversed(range(self.item_layout.count() - 1)):
            item_layout_widget = self.item_layout.itemAt(item_layout_index).widget()
            if item_layout_widget is not None:
                item_layout_widget.deleteLater()

        self.item_buttons_by_name.clear()
        self.item_video_counts_by_name.clear()
        self.item_button_widgets = []

        if self.middle_folder_name:
            item_parent_folder_path = os.path.join(category_folder_path, self.middle_folder_name)
        else:
            item_parent_folder_path = category_folder_path

        if not os.path.exists(item_parent_folder_path):
            self._show_status(f"Item folder not found in {item_parent_folder_path}")
            return

        item_folder_names = [
            item_folder_name for item_folder_name in os.listdir(item_parent_folder_path)
            if os.path.isdir(os.path.join(item_parent_folder_path, item_folder_name))
            and not item_folder_name.startswith(self.excluded_item_name_prefix)
        ]
        item_folder_names.sort()

        for item_folder_name in item_folder_names:
            item_button = QPushButton(item_folder_name)
            item_button.clicked.connect(self.item_button_clicked)
            # Set size policy to expand vertically to fill available space
            item_button.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
            self.item_layout.insertWidget(self.item_layout.count() - 1, item_button, 1)  # stretch factor 1
            self.item_button_widgets.append(item_button)
            self.item_buttons_by_name[item_folder_name] = item_button

            # Count videos
            item_video_folder_path = self._resolve_item_path(item_folder_name)

            if os.path.exists(item_video_folder_path):
                item_video_count = len([
                    video_file_name for video_file_name in os.listdir(item_video_folder_path)
                    if os.path.isfile(os.path.join(item_video_folder_path, video_file_name))
                    and video_file_name.lower().endswith(VIDEO_REVIEW_VALID_VIDEO_EXTENSIONS)
                ])
            else:
                item_video_count = 0

            self.item_video_counts_by_name[item_folder_name] = item_video_count

        self.adjust_sizes()

    def item_button_clicked(self):
        clicked_item_button = self.sender()
        selected_item_name = clicked_item_button.text()
        self.current_item_name = selected_item_name
        self.load_videos(self._resolve_item_path(selected_item_name, include_gen_folder=False))

    #endregion

    #region OPEN
    def open_current_folder(self):
        """
        Opens file explorer to the current folder being viewed.
        """
        if not self.current_video_folder_path or not os.path.exists(self.current_video_folder_path):
            self._show_status("No folder is currently being viewed", status_color="orange")
            return

        try:
            # Windows: Use explorer.exe to open the folder
            subprocess.run(['explorer', os.path.normpath(self.current_video_folder_path)])
        except Exception as folder_open_error:
            self._show_status(f"Error opening folder: {str(folder_open_error)}")

    #endregion

    #region TOGGLE
    def toggle_01_mode(self):
        self.show_ranked_01_mode = self.toggle_01_button.isChecked()

        # Update button text
        if self.show_ranked_01_mode:
            self.toggle_01_button.setText("Show All")
        else:
            self.toggle_01_button.setText("Show 01")

        # Reload current videos if an item is selected
        if self.current_item_name and self.current_category_name:
            self.load_videos(self._resolve_item_path(self.current_item_name, include_gen_folder=False))

    #endregion

    #region DISPLAY
    def load_videos(self, item_base_path):
        # Determine base path based on gen folder checkbox
        if self.use_gen_folder_checkbox.isChecked():
            resolved_video_folder_path = os.path.join(item_base_path, 'gen')
            if not os.path.exists(resolved_video_folder_path):
                self._show_status(f"'gen' folder not found in {item_base_path}")
                return
        else:
            resolved_video_folder_path = item_base_path

        # If in 01 mode, look for 01 subfolder
        if self.show_ranked_01_mode:
            ranked_01_subfolder_path = os.path.join(resolved_video_folder_path, '01')
            if os.path.exists(ranked_01_subfolder_path):
                resolved_video_folder_path = ranked_01_subfolder_path
            else:
                # Show message that 01 folder doesn't exist
                self._show_status(f"'01' subfolder not found in {resolved_video_folder_path}", status_color="orange")

        self.current_video_folder_path = resolved_video_folder_path
        self.current_video_file_paths = [
            os.path.join(self.current_video_folder_path, video_file_name)
            for video_file_name in os.listdir(resolved_video_folder_path)
            if video_file_name.lower().endswith(VIDEO_REVIEW_VALID_VIDEO_EXTENSIONS) and os.path.isfile(os.path.join(resolved_video_folder_path, video_file_name))
        ]
        self.display_videos_async()

    def display_videos_async(self):
        # Stop and clean up old widgets before reloading so proxies stay cached
        for video_player_widget in self.video_player_widgets:
            video_player_widget.stop_playback()
            video_player_widget.setParent(None)
            video_player_widget.deleteLater()
        self.video_player_widgets = []
        for grid_layout_index in reversed(range(self.video_grid_layout.count())):
            grid_layout_widget = self.video_grid_layout.itemAt(grid_layout_index).widget()
            if grid_layout_widget is not None:
                grid_layout_widget.deleteLater()

        # Use a persistent temp/ folder in the video folder so proxies are reused
        self.proxy_temp_dir_path = os.path.join(self.current_video_folder_path, 'temp')
        os.makedirs(self.proxy_temp_dir_path, exist_ok=True)
        self.video_temp_proxy_paths.clear()

        ffmpeg_executable_path = (self.ffmpeg_path_line_edit.text().strip() if hasattr(self, 'ffmpeg_path_line_edit') else "") or resolve_ffmpeg_path(self.video_review_project_folder_path)
        print(f"[DEBUG] display_videos_async using ffmpeg: {ffmpeg_executable_path}")
        video_loader_worker = VideoLoader(self.current_video_file_paths, self.proxy_temp_dir_path, ffmpeg_executable_path)
        video_loader_worker.signals.video_loading_result.connect(self.on_videos_loaded)
        self.video_loader_threadpool.start(video_loader_worker)

    def on_videos_loaded(self, loaded_video_results):
        self.video_temp_proxy_paths = {source_video_path: proxy_video_path for source_video_path, proxy_video_path, thumbnail_image_path in loaded_video_results}
        video_grid_column_count = max(1, self.video_grid_scroll_area.width() // (self.video_thumbnail_width_px + 20))
        for video_grid_index, (source_video_path, proxy_video_path, thumbnail_image_path) in enumerate(loaded_video_results):
            video_player_widget = VideoWidget(source_video_path, proxy_video_path, thumbnail_image_path, self.video_thumbnail_width_px, self.video_thumbnail_height_px)
            video_player_widget.installEventFilter(self)
            self.video_grid_layout.addWidget(video_player_widget, video_grid_index // video_grid_column_count, video_grid_index % video_grid_column_count)
            self.video_player_widgets.append(video_player_widget)

    #endregion

    #region VISIBL
    def update_visible_video_players(self):
        """
        Called on scroll. Pause playback for any video widget scrolled out of view.
        """
        if not self.video_player_widgets:
            return

        scroll_viewport = self.video_grid_scroll_area.viewport()
        visible_viewport_rect = scroll_viewport.rect()

        for video_player_widget in list(self.video_player_widgets):
            try:
                video_widget_position = video_player_widget.mapTo(scroll_viewport, QPoint(0, 0))
            except RuntimeError:
                # Widget is deleted
                if video_player_widget in self.video_player_widgets:
                    self.video_player_widgets.remove(video_player_widget)
                continue

            video_widget_rect = QRect(video_widget_position, video_player_widget.size())
            if not visible_viewport_rect.intersects(video_widget_rect):
                video_player_widget.stop_playback()

    #endregion

    #region EVENTS
    def eventFilter(self, event_source, filter_event):
        if isinstance(event_source, VideoWidget):
            if filter_event.type() == QEvent.Enter:
                self.filename_hover_label.setText(os.path.basename(event_source.source_video_path))
            elif filter_event.type() == QEvent.Leave:
                self.filename_hover_label.setText("")
            elif filter_event.type() == QEvent.MouseButtonPress:
                if filter_event.button() == Qt.LeftButton:
                    self.move_video_to_subfolder(event_source.source_video_path, "01")
                elif filter_event.button() == Qt.RightButton:
                    self.move_video_to_subfolder(event_source.source_video_path, "02")
                elif filter_event.button() == Qt.MiddleButton:
                    self.reveal_in_explorer(event_source.source_video_path)
        return super().eventFilter(event_source, filter_event)

    def move_video_to_subfolder(self, source_video_path, rank_subfolder_name):
        """
        Stop playback before moving to avoid file-in-use errors, then move the
        original video into the ranked subfolder next to its current location.
        """
        # 1) Stop playback on the widget if it is playing
        video_player_widget = self.find_widget_by_path(source_video_path)
        if video_player_widget:
            video_player_widget.stop_playback()

        # Remove temp proxy for this video if it exists (it is useless after the move)
        proxy_video_path = self.video_temp_proxy_paths.get(source_video_path)
        if proxy_video_path and os.path.exists(proxy_video_path):
            try:
                os.remove(proxy_video_path)
            except Exception:
                pass
        if source_video_path in self.video_temp_proxy_paths:
            del self.video_temp_proxy_paths[source_video_path]

        # Force Qt to release file handles
        QApplication.processEvents()

        # 2) Move the file into a ranked subfolder next to the video
        rank_subfolder_path = os.path.join(os.path.dirname(source_video_path), rank_subfolder_name)
        os.makedirs(rank_subfolder_path, exist_ok=True)
        video_file_name = os.path.basename(source_video_path)
        moved_video_path = os.path.join(rank_subfolder_path, video_file_name)

        try:
            shutil.move(source_video_path, moved_video_path)
            if source_video_path in self.current_video_file_paths:
                self.current_video_file_paths.remove(source_video_path)

            # 3) Remove the widget from the grid layout and from self.video_player_widgets
            if video_player_widget:
                if video_player_widget in self.video_player_widgets:
                    self.video_player_widgets.remove(video_player_widget)
                self.video_grid_layout.removeWidget(video_player_widget)
                video_player_widget.deleteLater()

            # Update the ITEM button color
            self.update_item_button_color(self.current_item_name)

        except OSError as file_move_error:
            print(f"Error moving file: {file_move_error}")

    def find_widget_by_path(self, source_video_path):
        for video_player_widget in self.video_player_widgets:
            if video_player_widget.source_video_path == source_video_path:
                return video_player_widget
        return None

    def reveal_in_explorer(self, source_video_path):
        """
        Opens file explorer and selects the specified file.
        Works on Windows using explorer.exe /select.
        """
        if not os.path.exists(source_video_path):
            print(f"File not found: {source_video_path}")
            return

        try:
            # Windows: Use explorer.exe with /select to highlight the file
            subprocess.run(['explorer', '/select,', os.path.normpath(source_video_path)])
        except Exception as explorer_open_error:
            print(f"Error revealing file in explorer: {explorer_open_error}")

    #endregion

    #region COLORS
    def update_item_button_color(self, item_folder_name):
        item_button = self.item_buttons_by_name.get(item_folder_name)
        if item_button:
            item_video_folder_path = self._resolve_item_path(item_folder_name)

            if os.path.exists(item_video_folder_path):
                item_video_count = len([
                    video_file_name for video_file_name in os.listdir(item_video_folder_path)
                    if os.path.isfile(os.path.join(item_video_folder_path, video_file_name))
                    and video_file_name.lower().endswith(VIDEO_REVIEW_VALID_VIDEO_EXTENSIONS)
                ])
            else:
                item_video_count = 0

            self.item_video_counts_by_name[item_folder_name] = item_video_count
            item_font_size_px = int(self.default_font_size_px * self.get_multiplier(self.item_multiplier_line_edit))
            self.set_item_button_style(item_button, item_video_count, item_font_size_px)

    def set_item_button_style(self, item_button, item_video_count, item_font_size_px):
        if item_video_count == 0:
            item_button_color = '#404040'  # dark grey instead of red
        elif item_video_count == 1:
            item_button_color = '#4287f5'  # blue for exactly 1 video
        elif item_video_count <= 5:
            item_button_color = 'orange'
        else:
            item_button_color = 'green'
        item_button.setStyleSheet(f"""
            QPushButton {{
                font-size: {item_font_size_px}px;
                color: {item_button_color};
                padding: 2px 10px;
                text-align: left;
                border: none;
                background-color: transparent;
            }}
            QPushButton:hover {{
                background-color: rgba(255, 255, 255, 0.1);
            }}
        """)

    #endregion

    #region SIZING
    def adjust_sizes(self):
        category_font_multiplier = self.get_multiplier(self.category_multiplier_line_edit)
        item_font_multiplier = self.get_multiplier(self.item_multiplier_line_edit)
        video_size_multiplier = self.get_multiplier(self.video_multiplier_line_edit)

        category_font_size_px = int(self.default_font_size_px * category_font_multiplier)
        item_font_size_px = int(self.default_font_size_px * item_font_multiplier)

        self.video_thumbnail_width_px = int(VIDEO_REVIEW_BASE_THUMBNAIL_WIDTH_PX * video_size_multiplier)
        self.video_thumbnail_height_px = int(VIDEO_REVIEW_BASE_THUMBNAIL_HEIGHT_PX * video_size_multiplier)

        # CATEGORY buttons
        max_category_text_width_px = 0
        for category_layout_index in range(self.category_layout.count() - 1):
            category_button_widget = self.category_layout.itemAt(category_layout_index).widget()
            if isinstance(category_button_widget, QPushButton):
                category_button_widget.setStyleSheet(f"font-size: {category_font_size_px}px;")
                panel_button_font = category_button_widget.font()
                panel_button_font_metrics = QFontMetrics(panel_button_font)
                panel_button_text_width_px = panel_button_font_metrics.horizontalAdvance(category_button_widget.text())
                max_category_text_width_px = max(max_category_text_width_px, panel_button_text_width_px)

        # ITEM buttons
        max_item_text_width_px = 0
        for item_folder_name, item_button in self.item_buttons_by_name.items():
            item_video_count = self.item_video_counts_by_name.get(item_folder_name, 0)
            self.set_item_button_style(item_button, item_video_count, item_font_size_px)
            panel_button_font = item_button.font()
            panel_button_font_metrics = QFontMetrics(panel_button_font)
            panel_button_text_width_px = panel_button_font_metrics.horizontalAdvance(item_button.text())
            max_item_text_width_px = max(max_item_text_width_px, panel_button_text_width_px)

        # Set widths for panels
        panel_width_padding_px = 40
        self.category_scroll_area.setFixedWidth(max_category_text_width_px + panel_width_padding_px)
        self.item_scroll_area.setFixedWidth(max_item_text_width_px + panel_width_padding_px)

        # If videos are loaded, re-display them so the multiplier takes effect
        if self.current_video_file_paths:
            self.display_videos_async()

    def get_multiplier(self, multiplier_line_edit):
        try:
            return float(multiplier_line_edit.text())
        except ValueError:
            return 1.0

    def resizeEvent(self, resize_event):
        super().resizeEvent(resize_event)
        if not hasattr(self, '_video_review_resize_timer'):
            self._video_review_resize_timer = QTimer()
            self._video_review_resize_timer.setSingleShot(True)
            self._video_review_resize_timer.timeout.connect(self._do_resize)
        self._video_review_resize_timer.start(200)  # 200ms debounce

    def _do_resize(self):
        self.adjust_sizes()
        self.update_visible_video_players()

    #endregion

    #region SETTINGS
    def save_current_settings(self):
        project_settings_name = self.project_settings_name_input.text().strip()
        if not project_settings_name:
            self._show_status("Please enter a project name")
            return

        project_settings_mapping = {
            'project_folder': self.video_review_project_folder_path,
            'middle_folder': self.middle_folder_name,
            'video_width': self.video_thumbnail_width_px,
            'video_height': self.video_thumbnail_height_px,
            'category_multiplier': self.category_multiplier_line_edit.text(),
            'item_multiplier': self.item_multiplier_line_edit.text(),
            'video_multiplier': self.video_multiplier_line_edit.text(),
            'use_gen_folder': self.use_gen_folder_checkbox.isChecked(),
            'ffmpeg_path': self.ffmpeg_path_line_edit.text()
        }

        try:
            # Load existing settings
            if os.path.exists(self.video_review_settings_file_path):
                with open(self.video_review_settings_file_path, 'r', encoding='utf-8') as settings_file_handle:
                    all_project_settings = json.load(settings_file_handle)
            else:
                all_project_settings = {}

            # Update with new settings
            all_project_settings[project_settings_name] = project_settings_mapping

            # Save back to file
            with open(self.video_review_settings_file_path, 'w', encoding='utf-8') as settings_file_handle:
                json.dump(all_project_settings, settings_file_handle, indent=4)

            # Refresh project buttons
            self.load_project_buttons()

            self._show_status(f"Settings saved as '{project_settings_name}'", status_color="green")

        except Exception as settings_save_error:
            self._show_status(f"Error saving settings: {str(settings_save_error)}")

    def load_project_buttons(self):
        # Clear existing buttons
        for project_layout_index in reversed(range(self.saved_projects_layout.count())):
            project_layout_widget = self.saved_projects_layout.itemAt(project_layout_index).widget()
            if project_layout_widget:
                project_layout_widget.deleteLater()

        # Add label
        saved_projects_label = QLabel("Saved Projects:")
        saved_projects_label.setStyleSheet("color: #808080;")
        self.saved_projects_layout.addWidget(saved_projects_label)

        try:
            if os.path.exists(self.video_review_settings_file_path):
                with open(self.video_review_settings_file_path, 'r', encoding='utf-8') as settings_file_handle:
                    all_project_settings = json.load(settings_file_handle)

                for project_settings_name in all_project_settings:
                    project_settings_button = QPushButton(project_settings_name)
                    project_settings_button.setStyleSheet("""
                        QPushButton {
                            background-color: #2a2a2a;
                            border: none;
                            padding: 2px 10px;
                            color: #c0c0c0;
                        }
                        QPushButton:hover {
                            background-color: #404040;
                        }
                    """)
                    project_settings_button.clicked.connect(lambda project_button_checked, saved_project_name=project_settings_name: self.load_project_settings(saved_project_name))
                    self.saved_projects_layout.addWidget(project_settings_button)
        except Exception as project_buttons_load_error:
            print(f"Error loading project buttons: {project_buttons_load_error}")

    def load_project_settings(self, project_settings_name):
        try:
            with open(self.video_review_settings_file_path, 'r', encoding='utf-8') as settings_file_handle:
                all_project_settings = json.load(settings_file_handle)

            if project_settings_name in all_project_settings:
                project_settings_mapping = all_project_settings[project_settings_name]

                # Apply settings
                self.video_review_project_folder_path = project_settings_mapping['project_folder']
                self.middle_folder_name = project_settings_mapping['middle_folder']
                self.video_thumbnail_width_px = project_settings_mapping['video_width']
                self.video_thumbnail_height_px = project_settings_mapping['video_height']

                # Update UI elements
                self.project_folder_line_edit.setText(self.video_review_project_folder_path)
                self.middle_folder_line_edit.setText(self.middle_folder_name)
                self.category_multiplier_line_edit.setText(project_settings_mapping['category_multiplier'])
                self.item_multiplier_line_edit.setText(project_settings_mapping['item_multiplier'])
                self.video_multiplier_line_edit.setText(project_settings_mapping['video_multiplier'])
                self.use_gen_folder_checkbox.setChecked(project_settings_mapping['use_gen_folder'])
                if project_settings_mapping.get('ffmpeg_path'):
                    self.ffmpeg_path_line_edit.setText(project_settings_mapping['ffmpeg_path'])
                self.project_settings_name_input.setText(project_settings_name)
                self.current_project_settings_name = project_settings_name

                # Reload UI
                self.load_categories()

                self._show_status(f"Loaded settings from '{project_settings_name}'", status_color="green")

        except Exception as settings_load_error:
            self._show_status(f"Error loading settings: {str(settings_load_error)}")

    #endregion

#endregion

#region MAIN
if __name__ == '__main__':
    video_review_app = QApplication(sys.argv)
    video_review_window = MainWindow()
    video_review_window.show()
    video_review_app.setStyleSheet(qdarkstyle.load_stylesheet_pyqt5())
    video_review_app.exec_()
#endregion
