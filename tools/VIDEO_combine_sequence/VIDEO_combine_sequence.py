"""
VIDEO COMBINE SEQUENCE
Drag-and-drop video sequencing tool: add clips, preview thumbnails, reorder by
dragging, and combine into a single output video using the local ffmpeg.exe.

VERSION:: 20261226
STATUS:: working
DESCRIPTIONSHORT:: PyQt6 video combiner with thumbnail timeline and drag reorder via ffmpeg.
DESCRIPTIONLONG:: PyQt6 GUI that lets users add video files or folders, generates
ffmpeg-extracted thumbnail frames for each clip, supports drag-and-drop
reordering plus move up/down buttons, normalizes each clip to a uniform
resolution/framerate with silent-audio padding when needed, then concatenates
into a single output video using the local ffmpeg.exe in C:/tools.
NAMESHORT:: VIDEO_combine_sequence
NAMELONG:: Video Combine Sequence Tool
"""

#region DOCS
# WORKFLOW:
# - add video files (button, folder scan, or drag files/folders onto the list)
# - each clip gets a thumbnail extracted mid-video plus duration via ffprobe
# - reorder clips by dragging thumbnails, or use Move Up / Move Down buttons
# - press Combine: each clip is normalized to uniform size/fps/audio in a temp
#   folder, then concatenated with the ffmpeg concat demuxer into the output
# - ffprobe/ffmpeg resolved from FFMPEG_PATH env, C:/tools, or PATH
#endregion

#region IMPORT
import json
import os
import shutil
import subprocess
import sys
import tempfile

try:
    from PyQt6.QtWidgets import (
        QApplication, QAbstractItemView, QFileDialog, QFrame, QHBoxLayout,
        QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem,
        QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
        QVBoxLayout, QWidget,
    )
    from PyQt6.QtCore import QObject, QRunnable, QSize, Qt, QThread, QThreadPool, pyqtSignal
    from PyQt6.QtGui import QIcon, QImage, QPixmap
    VIDEO_COMBINE_SEQ_QT6 = True
except ImportError:
    # Fallback so the tool runs on the existing PyQt5 venv until PyQt6
    # can be installed (pip currently blocked). Enum names are unified
    # through the QtE namespace below.
    from PyQt5.QtWidgets import (
        QApplication, QAbstractItemView, QFileDialog, QFrame, QHBoxLayout,
        QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem,
        QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
        QVBoxLayout, QWidget,
    )
    from PyQt5.QtCore import QObject, QRunnable, QSize, Qt, QThread, QThreadPool, pyqtSignal
    from PyQt5.QtGui import QIcon, QImage, QPixmap
    VIDEO_COMBINE_SEQ_QT6 = False
#endregion

#region QTSHIM
# Normalized enum handles so the rest of the file uses PyQt6-style names
# regardless of which binding loaded.
class QtE:
    pass

if VIDEO_COMBINE_SEQ_QT6:
    QtE.UserRole = Qt.ItemDataRole.UserRole
    QtE.AlignCenter = Qt.AlignmentFlag.AlignCenter
    QtE.ElideMiddle = Qt.TextElideMode.ElideMiddle
    QtE.KeepAspectRatio = Qt.AspectRatioMode.KeepAspectRatio
    QtE.SmoothTransformation = Qt.TransformationMode.SmoothTransformation
    QtE.MoveAction = Qt.DropAction.MoveAction
    QtE.IgnoreAction = Qt.DropAction.IgnoreAction
    QtE.KeyDelete = Qt.Key.Key_Delete
    QtE.InternalMove = QAbstractItemView.DragDropMode.InternalMove
    QtE.ExtendedSelection = QAbstractItemView.SelectionMode.ExtendedSelection
    QtE.IconMode = QListView.ViewMode.IconMode
    QtE.Snap = QListView.Movement.Snap
    QtE.Adjust = QListView.ResizeMode.Adjust
    QtE.StyledPanel = QFrame.Shape.StyledPanel
    QtE.Sunken = QFrame.Shadow.Sunken
    QtE.Warning = QMessageBox.Icon.Warning
else:
    QtE.UserRole = Qt.UserRole
    QtE.AlignCenter = Qt.AlignCenter
    QtE.ElideMiddle = Qt.ElideMiddle
    QtE.KeepAspectRatio = Qt.KeepAspectRatio
    QtE.SmoothTransformation = Qt.SmoothTransformation
    QtE.MoveAction = Qt.MoveAction
    QtE.IgnoreAction = Qt.IgnoreAction
    QtE.KeyDelete = Qt.Key_Delete
    QtE.InternalMove = QAbstractItemView.InternalMove
    QtE.ExtendedSelection = QAbstractItemView.ExtendedSelection
    QtE.IconMode = QListView.IconMode
    QtE.Snap = QListView.Snap
    QtE.Adjust = QListView.Adjust
    QtE.StyledPanel = QFrame.StyledPanel
    QtE.Sunken = QFrame.Sunken
    QtE.Warning = QMessageBox.Warning
#endregion

#region CONST
VIDEO_COMBINE_SEQ_VIDEO_EXTENSIONS = (
    '.mp4', '.webm', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.ts', '.m4v', '.mpg', '.mpeg'
)
VIDEO_COMBINE_SEQ_THUMB_WIDTH_PX = 160
VIDEO_COMBINE_SEQ_THUMB_HEIGHT_PX = 90
VIDEO_COMBINE_SEQ_ITEM_HEIGHT_PX = VIDEO_COMBINE_SEQ_THUMB_HEIGHT_PX + 34
VIDEO_COMBINE_SEQ_DEFAULT_WIDTH = "1920"
VIDEO_COMBINE_SEQ_DEFAULT_HEIGHT = "1080"
VIDEO_COMBINE_SEQ_DEFAULT_FPS = "30"
VIDEO_COMBINE_SEQ_DEFAULT_CRF = "20"
#endregion

#region FFMPEG
def video_combine_seq_is_video(file_path):
    return file_path.lower().endswith(VIDEO_COMBINE_SEQ_VIDEO_EXTENSIONS)


def video_combine_seq_resolve_ffmpeg():
    """Resolve ffmpeg/ffprobe paths. Prefers FFMPEG_PATH env, then C:/tools,
    then PATH. Returns (ffmpeg_path, ffprobe_path)."""
    ffmpeg_env_path = os.environ.get("FFMPEG_PATH")
    ffmpeg_candidates = [
        ffmpeg_env_path,
        r"C:\tools\ffmpeg.exe",
        r"C:/tools/ffmpeg.exe",
        shutil.which("ffmpeg"),
    ]
    ffmpeg_path = "ffmpeg"
    for candidate in ffmpeg_candidates:
        if candidate and os.path.isfile(candidate):
            ffmpeg_path = candidate
            break

    if ffmpeg_path.lower().endswith("ffmpeg.exe"):
        ffprobe_path = ffmpeg_path[:-len("ffmpeg.exe")] + "ffprobe.exe"
        if not os.path.isfile(ffprobe_path):
            ffprobe_path = shutil.which("ffprobe") or "ffprobe"
    else:
        ffprobe_path = shutil.which("ffprobe") or "ffprobe"
    return ffmpeg_path, ffprobe_path


def video_combine_seq_resolve_ffplay(ffmpeg_path):
    if ffmpeg_path.lower().endswith("ffmpeg.exe"):
        ffplay_path = ffmpeg_path[:-len("ffmpeg.exe")] + "ffplay.exe"
        if os.path.isfile(ffplay_path):
            return ffplay_path
    return shutil.which("ffplay")


def video_combine_seq_subprocess_kwargs():
    """Spawn kwargs for ffmpeg/ffprobe children. On Windows: hidden console
    (no window flash / no attach to the tool console), detached stdin (kills
    ffmpeg's 'q'-key console handler), and below-normal CPU priority so a
    full-tilt encode can't starve the GUI thread into a 'Not Responding'
    ghost window. Encode still gets all idle CPU."""
    if os.name != "nt":
        return {}
    return {
        "creationflags": (
            subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
        ),
        "stdin": subprocess.DEVNULL,
    }


def video_combine_seq_probe_info(ffprobe_path, video_path):
    """Return dict with duration/width/height/has_audio. Empty on failure."""
    probe_command = [
        ffprobe_path, '-v', 'error', '-print_format', 'json',
        '-show_format', '-show_streams', video_path,
    ]
    probe_result = subprocess.run(
        probe_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True,
        **video_combine_seq_subprocess_kwargs(),
    )
    if probe_result.returncode != 0:
        return {}
    try:
        probe_data = json.loads(probe_result.stdout)
    except ValueError:
        return {}
    info = {"duration": 0.0, "width": 0, "height": 0, "has_audio": False}
    try:
        info["duration"] = float(probe_data.get("format", {}).get("duration", 0) or 0)
    except (TypeError, ValueError):
        pass
    for stream in probe_data.get("streams", []):
        if stream.get("codec_type") == "video":
            info["width"] = stream.get("width", 0)
            info["height"] = stream.get("height", 0)
        elif stream.get("codec_type") == "audio":
            info["has_audio"] = True
    return info


def video_combine_seq_run(ffmpeg_command):
    """Run a command silently; returns (ok, stderr_tail)."""
    result = subprocess.run(
        ffmpeg_command, capture_output=True, text=True,
        **video_combine_seq_subprocess_kwargs(),
    )
    return result.returncode == 0, (result.stderr or "")[-800:]


def video_combine_seq_concat_escape(file_path):
    """Escape a path for the ffmpeg concat demuxer list file."""
    return file_path.replace("\\", "/").replace("'", "'\\''")
#endregion

#region THUMB
class VideoSeqSignals(QObject):
    thumb_result = pyqtSignal(str, object)   # video path, QImage or None
    info_result = pyqtSignal(str, object)    # video path, info dict
    combine_log = pyqtSignal(str)
    combine_progress = pyqtSignal(int)
    combine_done = pyqtSignal(bool, str)


class VideoSeqThumbTask(QRunnable):
    """Probe one clip and extract a mid-video thumbnail via ffmpeg."""

    def __init__(self, video_path, ffmpeg_path, ffprobe_path, thumb_dir, signals):
        super().__init__()
        self.video_path = video_path
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path
        self.thumb_dir = thumb_dir
        self.signals = signals

    def run(self):
        info = video_combine_seq_probe_info(self.ffprobe_path, self.video_path)
        self.signals.info_result.emit(self.video_path, info)

        seek_seconds = 0.0
        if info.get("duration", 0) > 2:
            seek_seconds = info["duration"] * 0.5

        thumb_path = os.path.join(
            self.thumb_dir, "thumb_%08x.jpg" % (hash(self.video_path) & 0xFFFFFFFF)
        )
        thumb_command = [
            self.ffmpeg_path, '-y', '-ss', f"{seek_seconds:.3f}",
            '-i', self.video_path,
            '-frames:v', '1',
            '-vf', f"scale={VIDEO_COMBINE_SEQ_THUMB_WIDTH_PX}:-2",
            '-q:v', '3', thumb_path,
        ]
        ok, _ = video_combine_seq_run(thumb_command)
        thumb_image = QImage(thumb_path) if ok and os.path.isfile(thumb_path) else QImage()
        self.signals.thumb_result.emit(self.video_path, thumb_image)
#endregion

#region PIPE
def video_combine_seq_build_normalize_cmd(src, dst, width, height, fps, crf, has_audio, ffmpeg_path):
    """Build the per-clip normalization command. Clips lacking audio get a
    silent stereo track so every intermediate has uniform streams."""
    video_filter = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps}"
    )
    command = [ffmpeg_path, '-y', '-fflags', '+genpts', '-i', src]
    if not has_audio:
        command += [
            '-f', 'lavfi', '-i',
            'anullsrc=channel_layout=stereo:sample_rate=44100',
        ]
    command += ['-vf', video_filter]
    if has_audio:
        command += ['-map', '0:v', '-map', '0:a']
    else:
        command += ['-map', '0:v', '-map', '1:a', '-shortest']
    command += [
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf),
        '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-ar', '44100', '-ac', '2', '-b:a', '128k',
        '-movflags', '+faststart',
        dst,
    ]
    return command


def video_combine_seq_build_concat_cmd(list_path, output_path, ffmpeg_path):
    """Intermediates share codec/params, so stream copy is safe and fast."""
    return [
        ffmpeg_path, '-y', '-f', 'concat', '-safe', '0',
        '-i', list_path, '-c', 'copy',
        '-movflags', '+faststart',
        output_path,
    ]


def video_combine_seq_run_pipeline(video_paths, settings, log_cb, progress_cb, cancel_check):
    """Normalize each clip then concat. Returns (ok, message)."""
    ffmpeg_path = settings["ffmpeg_path"]
    ffprobe_path = settings["ffprobe_path"]
    output_path = settings["output_path"]
    temp_dir = tempfile.mkdtemp(prefix="vcs_norm_")
    total_steps = len(video_paths) + 1
    intermediates = []

    try:
        for index, video_path in enumerate(video_paths):
            if cancel_check():
                return False, "Cancelled by user."
            if not os.path.isfile(video_path):
                log_cb(f"ERROR: missing file, skipping: {video_path}")
                continue

            info = video_combine_seq_probe_info(ffprobe_path, video_path)
            has_audio = info.get("has_audio", False)
            norm_path = os.path.join(temp_dir, f"norm_{index:04d}.mp4")
            norm_cmd = video_combine_seq_build_normalize_cmd(
                video_path, norm_path,
                settings["width"], settings["height"], settings["fps"],
                settings["crf"], has_audio, ffmpeg_path,
            )
            log_cb(f"Normalizing {index + 1}/{len(video_paths)}: {os.path.basename(video_path)}")
            ok, err_tail = video_combine_seq_run(norm_cmd)
            if not ok:
                log_cb(f"ERROR normalizing {os.path.basename(video_path)}: {err_tail}")
                continue
            intermediates.append(norm_path)
            progress_cb((index + 1) * 100 // total_steps)

        if not intermediates:
            return False, "No clips were converted successfully."

        if cancel_check():
            return False, "Cancelled by user."

        list_path = os.path.join(temp_dir, "concat_list.txt")
        with open(list_path, "w", encoding="utf-8") as list_handle:
            for norm_path in intermediates:
                list_handle.write(f"file '{video_combine_seq_concat_escape(norm_path)}'\n")

        log_cb("Concatenating clips...")
        ok, err_tail = video_combine_seq_run(
            video_combine_seq_build_concat_cmd(list_path, output_path, ffmpeg_path)
        )
        if not ok:
            return False, f"Concat failed: {err_tail}"
        progress_cb(100)
        return True, output_path
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
#endregion

#region SAVE
def video_combine_seq_arrangement_data(video_paths, settings):
    """Serializable arrangement document: ordered clips + combine settings."""
    return {
        "app": "VIDEO_combine_sequence",
        "version": 1,
        "videos": list(video_paths),
        "settings": dict(settings),
    }


def video_combine_seq_save_arrangement(file_path, video_paths, settings):
    """Write the current arrangement to a .json file. Returns (ok, error)."""
    try:
        data = video_combine_seq_arrangement_data(video_paths, settings)
        with open(file_path, "w", encoding="utf-8") as file_handle:
            json.dump(data, file_handle, indent=2)
        return True, ""
    except OSError as save_error:
        return False, str(save_error)


def video_combine_seq_load_arrangement(file_path):
    """Read an arrangement .json. Returns (video_paths, settings_dict).
    Accepts both the document format and a plain list of paths."""
    with open(file_path, "r", encoding="utf-8") as file_handle:
        data = json.load(file_handle)
    if isinstance(data, list):
        video_paths = [p for p in data if isinstance(p, str)]
        return video_paths, {}
    if not isinstance(data, dict):
        raise ValueError("Unrecognized arrangement file format")
    video_paths = [
        p for p in data.get("videos", []) if isinstance(p, str)
    ]
    settings = data.get("settings", {})
    if not isinstance(settings, dict):
        settings = {}
    return video_paths, settings
#endregion

#region WORKER
class VideoSeqCombineThread(QThread):
    """Runs the normalize+concat pipeline off the GUI thread."""

    def __init__(self, video_paths, settings, signals, parent=None):
        super().__init__(parent)
        self.video_paths = list(video_paths)
        self.settings = dict(settings)
        self.signals = signals
        self.cancel_requested = False

    def request_cancel(self):
        self.cancel_requested = True

    def run(self):
        ok, message = video_combine_seq_run_pipeline(
            self.video_paths, self.settings,
            self.signals.combine_log.emit,
            self.signals.combine_progress.emit,
            lambda: self.cancel_requested,
        )
        self.signals.combine_done.emit(ok, message)
#endregion

#region WIDGET
class VideoSeqListWidget(QListWidget):
    """Icon-mode list supporting internal drag reorder plus external file drops."""

    files_dropped = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QtE.IconMode)
        self.setMovement(QtE.Snap)
        self.setResizeMode(QtE.Adjust)
        self.setDragDropMode(QtE.InternalMove)
        self.setDefaultDropAction(QtE.MoveAction)
        self.setSelectionMode(QtE.ExtendedSelection)
        self.setIconSize(QSize(VIDEO_COMBINE_SEQ_THUMB_WIDTH_PX,
                               VIDEO_COMBINE_SEQ_THUMB_HEIGHT_PX))
        self.setGridSize(QSize(VIDEO_COMBINE_SEQ_THUMB_WIDTH_PX + 16,
                               VIDEO_COMBINE_SEQ_ITEM_HEIGHT_PX))
        self.setSpacing(6)
        self.setWordWrap(True)
        self.setTextElideMode(QtE.ElideMiddle)
        self.setUniformItemSizes(True)
        self.setAcceptDrops(True)

    def _urls_to_videos(self, mime_data):
        video_paths = []
        if mime_data.hasUrls():
            for url in mime_data.urls():
                local_path = url.toLocalFile()
                if os.path.isdir(local_path):
                    for entry in sorted(os.listdir(local_path)):
                        entry_path = os.path.join(local_path, entry)
                        if video_combine_seq_is_video(entry_path):
                            video_paths.append(entry_path)
                elif video_combine_seq_is_video(local_path):
                    video_paths.append(local_path)
        return video_paths

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            video_paths = self._urls_to_videos(event.mimeData())
            if video_paths:
                self.files_dropped.emit(video_paths)
                event.acceptProposedAction()
                return
            event.setDropAction(QtE.IgnoreAction)
            event.accept()
            return
        super().dropEvent(event)

    def keyPressEvent(self, event):
        if event.key() == QtE.KeyDelete:
            window = self.window()
            if hasattr(window, "remove_selected"):
                window.remove_selected()
        else:
            super().keyPressEvent(event)
#endregion

#region UI
class VideoSeqWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        ffmpeg_path, ffprobe_path = video_combine_seq_resolve_ffmpeg()
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path
        self.signals = VideoSeqSignals()
        self.threadpool = QThreadPool()
        self.combine_thread = None
        self.thumb_dir = tempfile.mkdtemp(prefix="vcs_thumb_")
        self.items_by_path = {}
        self.info_by_path = {}

        self.setWindowTitle("Video Combine Sequence")
        self.resize(1100, 720)

        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)

        # --- Top button row ---
        button_row = QHBoxLayout()
        self.add_files_btn = QPushButton("Add Videos")
        self.add_folder_btn = QPushButton("Add Folder")
        self.remove_btn = QPushButton("Remove Selected")
        self.clear_btn = QPushButton("Clear")
        self.up_btn = QPushButton("Move Up")
        self.down_btn = QPushButton("Move Down")
        self.save_btn = QPushButton("Save")
        self.load_btn = QPushButton("Load")
        for btn in (self.add_files_btn, self.add_folder_btn, self.remove_btn,
                    self.clear_btn, self.up_btn, self.down_btn,
                    self.save_btn, self.load_btn):
            button_row.addWidget(btn)
        button_row.addStretch(1)
        main_layout.addLayout(button_row)

        # --- Thumbnail list ---
        self.video_list = VideoSeqListWidget()
        main_layout.addWidget(self.video_list, stretch=1)

        hint = QLabel("Drag thumbnails to reorder · Double-click to preview in ffplay · Delete key removes selected")
        hint.setAlignment(QtE.AlignCenter)
        main_layout.addWidget(hint)

        # --- Settings row ---
        settings_row = QHBoxLayout()
        settings_row.addWidget(QLabel("Size:"))
        self.width_edit = QLineEdit(VIDEO_COMBINE_SEQ_DEFAULT_WIDTH)
        self.width_edit.setFixedWidth(60)
        settings_row.addWidget(self.width_edit)
        settings_row.addWidget(QLabel("x"))
        self.height_edit = QLineEdit(VIDEO_COMBINE_SEQ_DEFAULT_HEIGHT)
        self.height_edit.setFixedWidth(60)
        settings_row.addWidget(self.height_edit)
        settings_row.addWidget(QLabel("FPS:"))
        self.fps_edit = QLineEdit(VIDEO_COMBINE_SEQ_DEFAULT_FPS)
        self.fps_edit.setFixedWidth(45)
        settings_row.addWidget(self.fps_edit)
        settings_row.addWidget(QLabel("CRF:"))
        self.crf_edit = QLineEdit(VIDEO_COMBINE_SEQ_DEFAULT_CRF)
        self.crf_edit.setFixedWidth(40)
        settings_row.addWidget(self.crf_edit)
        settings_row.addSpacing(12)
        settings_row.addWidget(QLabel("FFmpeg:"))
        self.ffmpeg_edit = QLineEdit(ffmpeg_path)
        settings_row.addWidget(self.ffmpeg_edit, stretch=1)
        self.ffmpeg_browse = QPushButton("Browse")
        settings_row.addWidget(self.ffmpeg_browse)
        main_layout.addLayout(settings_row)

        # --- Output row ---
        output_row = QHBoxLayout()
        output_row.addWidget(QLabel("Output:"))
        self.output_edit = QLineEdit()
        output_row.addWidget(self.output_edit, stretch=1)
        self.output_browse = QPushButton("Browse")
        output_row.addWidget(self.output_browse)
        self.combine_btn = QPushButton("Combine Videos")
        self.combine_btn.setMinimumHeight(28)
        output_row.addWidget(self.combine_btn)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        output_row.addWidget(self.cancel_btn)
        main_layout.addLayout(output_row)

        # --- Progress + log ---
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        main_layout.addWidget(self.progress_bar)
        self.log_widget = QPlainTextEdit()
        self.log_widget.setReadOnly(True)
        self.log_widget.setMaximumHeight(150)
        main_layout.addWidget(self.log_widget)

        # --- Wiring ---
        self.add_files_btn.clicked.connect(self.add_files_dialog)
        self.add_folder_btn.clicked.connect(self.add_folder_dialog)
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn.clicked.connect(self.clear_all)
        self.up_btn.clicked.connect(lambda: self.move_selected(-1))
        self.down_btn.clicked.connect(lambda: self.move_selected(1))
        self.save_btn.clicked.connect(self.save_arrangement)
        self.load_btn.clicked.connect(self.load_arrangement)
        self.ffmpeg_browse.clicked.connect(self.browse_ffmpeg)
        self.output_browse.clicked.connect(self.browse_output)
        self.combine_btn.clicked.connect(self.start_combine)
        self.cancel_btn.clicked.connect(self.cancel_combine)
        self.video_list.files_dropped.connect(self.add_video_paths)
        self.video_list.itemDoubleClicked.connect(self.preview_item)
        self.video_list.model().rowsMoved.connect(lambda *a: self.refresh_labels())
        self.signals.thumb_result.connect(self.on_thumb_result)
        self.signals.info_result.connect(self.on_info_result)
        self.signals.combine_log.connect(self.log_message)
        self.signals.combine_progress.connect(self.progress_bar.setValue)
        self.signals.combine_done.connect(self.on_combine_done)

        self._apply_dark_theme()
        self.log_message(f"Using ffmpeg: {ffmpeg_path}")
        self.log_message(f"Using ffprobe: {ffprobe_path}")
        if not VIDEO_COMBINE_SEQ_QT6:
            self.log_message("Note: PyQt6 not installed; running on PyQt5 fallback.")

    # ----- theme -----
    def _apply_dark_theme(self):
        self.setStyleSheet("""
            QMainWindow, QWidget { background:#2e2e2e; color:#ffffff; }
            QPushButton { background:#3e3e3e; color:#ffffff; border:1px solid #555;
                          padding:5px 10px; border-radius:3px; }
            QPushButton:hover { background:#4a4a4a; }
            QPushButton:disabled { color:#888; }
            QLineEdit { background:#3e3e3e; color:#ffffff; border:1px solid #555; padding:3px; }
            QPlainTextEdit { background:#242424; color:#dddddd; border:1px solid #555; }
            QListWidget { background:#262626; border:1px solid #555; }
            QProgressBar { background:#3e3e3e; border:1px solid #555; text-align:center; }
            QProgressBar::chunk { background:#5a7a9a; }
        """)

    # ----- logging -----
    def log_message(self, text):
        self.log_widget.appendPlainText(text)

    # ----- adding videos -----
    def add_files_dialog(self):
        filter_str = "Videos (*{}) ;;All Files (*)".format(
            " *".join(VIDEO_COMBINE_SEQ_VIDEO_EXTENSIONS))
        paths, _ = QFileDialog.getOpenFileNames(self, "Select Videos", "", filter_str)
        if paths:
            self.add_video_paths(paths)

    def add_folder_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Folder of Videos")
        if not folder:
            return
        paths = [
            os.path.join(folder, name) for name in sorted(os.listdir(folder))
            if video_combine_seq_is_video(name)
        ]
        if paths:
            self.add_video_paths(paths)
        else:
            self.log_message("No video files found in that folder.")

    def add_video_paths(self, paths):
        for video_path in paths:
            if not video_combine_seq_is_video(video_path):
                continue
            item = QListWidgetItem()
            item.setData(QtE.UserRole, video_path)
            item.setText(os.path.basename(video_path))
            item.setIcon(self._placeholder_icon())
            item.setSizeHint(QSize(VIDEO_COMBINE_SEQ_THUMB_WIDTH_PX + 8,
                                   VIDEO_COMBINE_SEQ_ITEM_HEIGHT_PX))
            item.setToolTip(video_path)
            self.video_list.addItem(item)
            self.items_by_path.setdefault(video_path, []).append(item)
            task = VideoSeqThumbTask(
                video_path, self.ffmpeg_edit.text().strip(),
                self.ffprobe_path, self.thumb_dir, self.signals)
            self.threadpool.start(task)
        self.refresh_labels()
        self._suggest_output_path()

    def _placeholder_icon(self):
        image = QImage(VIDEO_COMBINE_SEQ_THUMB_WIDTH_PX,
                       VIDEO_COMBINE_SEQ_THUMB_HEIGHT_PX,
                       QImage.Format.Format_RGB32 if VIDEO_COMBINE_SEQ_QT6 else QImage.Format_RGB32)
        image.fill(Qt.darkGray if not VIDEO_COMBINE_SEQ_QT6 else Qt.GlobalColor.darkGray)
        return QIcon(QPixmap.fromImage(image))

    # ----- item label / order -----
    def refresh_labels(self):
        for row in range(self.video_list.count()):
            item = self.video_list.item(row)
            video_path = item.data(QtE.UserRole)
            info = self.info_by_path.get(video_path, {})
            duration = info.get("duration", 0)
            label = f"{row + 1}. {os.path.basename(video_path)}"
            if duration:
                mins, secs = divmod(int(round(duration)), 60)
                label += f"\n{mins}:{secs:02d}"
            item.setText(label)

    def ordered_paths(self):
        return [
            self.video_list.item(row).data(QtE.UserRole)
            for row in range(self.video_list.count())
        ]

    # ----- signal handlers -----
    def on_thumb_result(self, video_path, thumb_image):
        items = self.items_by_path.get(video_path, [])
        if thumb_image.isNull():
            return
        pixmap = QPixmap.fromImage(thumb_image).scaled(
            VIDEO_COMBINE_SEQ_THUMB_WIDTH_PX, VIDEO_COMBINE_SEQ_THUMB_HEIGHT_PX,
            QtE.KeepAspectRatio, QtE.SmoothTransformation)
        for item in items:
            item.setIcon(QIcon(pixmap))

    def on_info_result(self, video_path, info):
        self.info_by_path[video_path] = info
        self.refresh_labels()

    # ----- list ops -----
    def remove_selected(self):
        for item in self.video_list.selectedItems():
            video_path = item.data(QtE.UserRole)
            items = self.items_by_path.get(video_path, [])
            if item in items:
                items.remove(item)
            self.video_list.takeItem(self.video_list.row(item))
        self.refresh_labels()

    def clear_all(self):
        self.video_list.clear()
        self.items_by_path.clear()
        self.info_by_path.clear()

    def move_selected(self, delta):
        selected_rows = sorted(
            (self.video_list.row(item) for item in self.video_list.selectedItems()),
            reverse=(delta > 0))
        for row in selected_rows:
            new_row = row + delta
            if new_row < 0 or new_row >= self.video_list.count():
                continue
            item = self.video_list.takeItem(row)
            self.video_list.insertItem(new_row, item)
            self.video_list.setCurrentItem(item)
        self.refresh_labels()

    # ----- save / load -----
    def _current_settings_snapshot(self):
        return {
            "width": self.width_edit.text(), "height": self.height_edit.text(),
            "fps": self.fps_edit.text(), "crf": self.crf_edit.text(),
            "ffmpeg_path": self.ffmpeg_edit.text(),
            "output_path": self.output_edit.text(),
        }

    def save_arrangement(self):
        video_paths = self.ordered_paths()
        if not video_paths:
            QMessageBox.warning(self, "Nothing to Save", "Add videos before saving an arrangement.")
            return
        default_path = self.output_edit.text().strip() or (
            os.path.join(os.path.dirname(video_paths[0]), "sequence.json")
        )
        if default_path.lower().endswith(".mp4"):
            default_path = default_path[:-4] + ".json"
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Save Arrangement", default_path, "Sequence (*.json)")
        if not file_path:
            return
        if not file_path.lower().endswith(".json"):
            file_path += ".json"
        ok, error_text = video_combine_seq_save_arrangement(
            file_path, video_paths, self._current_settings_snapshot())
        if ok:
            self.log_message(f"Saved arrangement ({len(video_paths)} clips) -> {file_path}")
        else:
            self.log_message(f"ERROR saving arrangement: {error_text}")

    def load_arrangement(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Load Arrangement", "", "Sequence (*.json);;All Files (*)")
        if not file_path:
            return
        try:
            video_paths, settings = video_combine_seq_load_arrangement(file_path)
        except (OSError, ValueError) as load_error:
            QMessageBox.warning(self, "Load Failed", f"Could not load arrangement:\n{load_error}")
            return
        if not video_paths:
            self.log_message("Arrangement contained no video paths.")
            return

        # Apply saved settings back onto the fields when present
        field_map = (
            ("width", self.width_edit), ("height", self.height_edit),
            ("fps", self.fps_edit), ("crf", self.crf_edit),
            ("ffmpeg_path", self.ffmpeg_edit), ("output_path", self.output_edit),
        )
        for key, widget in field_map:
            value = settings.get(key)
            if value not in (None, ""):
                widget.setText(str(value))

        missing = [p for p in video_paths if not os.path.isfile(p)]
        self.add_video_paths(video_paths)
        self.log_message(
            f"Loaded {len(video_paths)} clips from {file_path}"
            + (" (appended to current list)" if self.video_list.count() > len(video_paths) else ""))
        if missing:
            self.log_message(f"WARNING: {len(missing)} file(s) not found on disk:")
            for p in missing:
                self.log_message(f"  - {p}")

    # ----- preview -----
    def preview_item(self, item):
        video_path = item.data(QtE.UserRole)
        ffplay_path = video_combine_seq_resolve_ffplay(self.ffmpeg_edit.text().strip())
        if not ffplay_path:
            self.log_message("ffplay not found; cannot preview.")
            return
        popen_kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        subprocess.Popen([ffplay_path, '-autoexit', video_path], **popen_kwargs)

    # ----- path pickers -----
    def browse_ffmpeg(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select ffmpeg.exe", "", "ffmpeg (ffmpeg.exe);;All Files (*)")
        if path:
            self.ffmpeg_edit.setText(path)
            candidate = path[:-len("ffmpeg.exe")] + "ffprobe.exe" \
                if path.lower().endswith("ffmpeg.exe") else None
            if candidate and os.path.isfile(candidate):
                self.ffprobe_path = candidate

    def browse_output(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Combined Video", self.output_edit.text() or "combined_sequence.mp4",
            "MP4 Video (*.mp4)")
        if path:
            if not path.lower().endswith(".mp4"):
                path += ".mp4"
            self.output_edit.setText(path)

    def _suggest_output_path(self):
        if self.output_edit.text() or self.video_list.count() == 0:
            return
        first_path = self.video_list.item(0).data(QtE.UserRole)
        self.output_edit.setText(
            os.path.join(os.path.dirname(first_path), "combined_sequence.mp4"))

    # ----- combine -----
    def _validated_settings(self):
        try:
            width = int(self.width_edit.text())
            height = int(self.height_edit.text())
            fps = int(self.fps_edit.text())
            crf = int(self.crf_edit.text())
            if min(width, height, fps) <= 0 or not (0 <= crf <= 51):
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Invalid Settings",
                                "Width/Height/FPS must be positive integers; CRF 0-51.")
            return None
        output_path = self.output_edit.text().strip()
        if not output_path:
            QMessageBox.warning(self, "No Output", "Choose an output file path.")
            return None
        return {
            "ffmpeg_path": self.ffmpeg_edit.text().strip(),
            "ffprobe_path": self.ffprobe_path,
            "width": width, "height": height, "fps": fps, "crf": crf,
            "output_path": output_path,
        }

    def start_combine(self):
        video_paths = self.ordered_paths()
        if not video_paths:
            QMessageBox.warning(self, "No Videos", "Add at least one video first.")
            return
        settings = self._validated_settings()
        if settings is None:
            return

        self.combine_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress_bar.setValue(0)
        self.combine_thread = VideoSeqCombineThread(video_paths, settings, self.signals)
        self.combine_thread.start()
        self.log_message(f"Combining {len(video_paths)} clips -> {settings['output_path']}")

    def cancel_combine(self):
        if self.combine_thread is not None:
            self.combine_thread.request_cancel()
            self.log_message("Cancel requested; stopping after current clip...")

    def on_combine_done(self, ok, message):
        self.combine_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        if ok:
            self.log_message(f"Done! Output: {message}")
        else:
            self.log_message(f"FAILED: {message}")

    def closeEvent(self, event):
        if self.combine_thread is not None and self.combine_thread.isRunning():
            self.combine_thread.request_cancel()
            self.combine_thread.wait(3000)
        shutil.rmtree(self.thumb_dir, ignore_errors=True)
        super().closeEvent(event)
#endregion

#region MAIN
def main():
    app = QApplication(sys.argv)
    window = VideoSeqWindow()
    window.show()
    if VIDEO_COMBINE_SEQ_QT6:
        sys.exit(app.exec())
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
#endregion
