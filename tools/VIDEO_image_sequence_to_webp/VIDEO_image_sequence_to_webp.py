"""
VIDEO image sequence to animated webp converter 

drag drop images and specify delay per frame , export to an animated webp a higher quality looping gif 
preview the frames in order , click drag to rearrange , reverse the order , limit max width / height ( proportional resize )

VERSION:: 20261212
STATUS:: working
DESCRIPTIONSHORT:: Convert an image sequence into an animated looping WebP.
DESCRIPTIONLONG:: Drag and drop images or folders to build a frame sequence, specify
per-frame delay, reorder frames by click-dragging thumbnails or keyboard shortcuts,
reverse the order, limit max width and height with proportional resize, preview the
animation live, and export a high quality animated WebP using a threaded worker.
NAMESHORT:: VIDEO_image_sequence_to_webp
NAMELONG:: Image Sequence to Animated WebP Converter
"""

#region DOCS
# WORKFLOW:
# - drag drop images and specify delay per frame, export an animated webp
#   (a higher quality looping gif)
# - preview frames in order, click-drag to rearrange, reverse the order,
#   limit max width / height with proportional resize
#endregion

import sys
import os
import re
from typing import List, Optional

import imageio
import numpy as np
from PIL import Image

from PyQt5.QtWidgets import (
    QApplication, QWidget, QLabel, QVBoxLayout, QHBoxLayout,
    QLineEdit, QPushButton, QProgressBar, QFileDialog, QSpinBox,
    QCheckBox, QListWidget, QListWidgetItem, QListView, QAbstractItemView, QShortcut
)
from PyQt5.QtCore import (
    Qt, QThreadPool, QRunnable, pyqtSignal, QObject, QSize, QTimer
)
from PyQt5.QtGui import (
    QDragEnterEvent, QDropEvent, QIcon, QPixmap, QImage, QImageReader, QColor, QPainter, QPen,
    QCursor, QKeySequence
)


#region CONFIG
WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"
)

WEBP_SEQUENCE_FRAME_THUMBNAIL_SIZE = 96
WEBP_SEQUENCE_ANIMATED_PREVIEW_SIZE = 220

PIL_LANCZOS_FILTER = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
#endregion


#region IMGUTIL
def natural_sort_key(filename_text: str):
    """Key function for natural file sorting (numbers in names).
    Example: img2 < img10 while still lexicographically reasonable.
    """
    return [
        int(name_part) if name_part.isdigit() else name_part.lower()
        for name_part in re.split(r'(\d+)', filename_text)
    ]


def list_images_in_folder(sequence_folder_path: str) -> List[str]:
    if not os.path.isdir(sequence_folder_path):
        return []
    all_folder_paths = [
        os.path.join(sequence_folder_path, image_folder_entry) for image_folder_entry in os.listdir(sequence_folder_path)]
    folder_image_paths = [
        candidate_frame_path for candidate_frame_path in all_folder_paths
        if os.path.splitext(candidate_frame_path)[1].lower() in WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS
        and os.path.isfile(candidate_frame_path)]
    folder_image_paths.sort(key=lambda candidate_frame_path: natural_sort_key(os.path.basename(candidate_frame_path)))
    return folder_image_paths


def fit_frame_size(frame_source_width: int, frame_source_height: int,
                   max_output_width: Optional[int], max_output_height: Optional[int]):
    """Proportionally fit (source_width, source_height) inside the enabled max bounds (downscale only)."""
    fit_resize_scale = 1.0
    if max_output_width:
        fit_resize_scale = min(fit_resize_scale, max_output_width / frame_source_width)
    if max_output_height:
        fit_resize_scale = min(fit_resize_scale, max_output_height / frame_source_height)
    return max(1, round(frame_source_width * fit_resize_scale)), max(1, round(frame_source_height * fit_resize_scale))


def load_frame_thumbnail(thumbnail_source_path: str, thumbnail_size: int = WEBP_SEQUENCE_FRAME_THUMBNAIL_SIZE) -> QPixmap:
    image_reader = QImageReader(thumbnail_source_path)
    image_reader.setAutoTransform(True)
    source_image_size = image_reader.size()
    if source_image_size.isValid():
        source_image_size.scale(thumbnail_size, thumbnail_size, Qt.KeepAspectRatio)
        image_reader.setScaledSize(source_image_size)
    frame_thumbnail_image = image_reader.read()
    if frame_thumbnail_image.isNull():
        # Fallback to Pillow for formats missing a Qt image plugin
        try:
            pil_fallback_image = Image.open(thumbnail_source_path).convert("RGBA")
            pil_fallback_image.thumbnail((thumbnail_size, thumbnail_size), PIL_LANCZOS_FILTER)
            rgba_pixel_bytes = pil_fallback_image.tobytes("raw", "RGBA")
            frame_thumbnail_image = QImage(
                rgba_pixel_bytes, pil_fallback_image.width, pil_fallback_image.height,
                pil_fallback_image.width * 4, QImage.Format_RGBA8888).copy()
        except Exception:
            placeholder_pixmap = QPixmap(thumbnail_size, thumbnail_size)
            placeholder_pixmap.fill(QColor("#3A2A2A"))
            return placeholder_pixmap
    return QPixmap.fromImage(frame_thumbnail_image)
#endregion


#region WORKER
class WebPBuildWorkerSignals(QObject):
    webp_build_progress = pyqtSignal(int, int, str)  # current frame, total frames, message
    webp_build_error = pyqtSignal(str)               # error text
    webp_build_finished = pyqtSignal(str)            # output path on completion


class BuildWebPWorker(QRunnable):
    def __init__(self, frame_image_paths: List[str], output_webp_path: str, frame_delay_ms: int,
                 webp_quality: int, webp_lossless: bool,
                 max_frame_width: Optional[int] = None, max_frame_height: Optional[int] = None):
        super().__init__()
        self.frame_image_paths = frame_image_paths
        self.output_webp_path = output_webp_path
        self.frame_delay_ms = max(1, int(frame_delay_ms))
        self.webp_quality = max(1, min(100, int(webp_quality)))
        self.webp_lossless = bool(webp_lossless)
        self.max_frame_width = max_frame_width
        self.max_frame_height = max_frame_height
        self.build_signals = WebPBuildWorkerSignals()

    def run(self):
        try:
            self._build_webp()
            self.build_signals.webp_build_finished.emit(self.output_webp_path)
        except Exception as worker_exception:
            self.build_signals.webp_build_error.emit(str(worker_exception))

    def _build_webp(self):
        frame_total = len(self.frame_image_paths)
        if frame_total == 0:
            raise ValueError("No images to process.")

        rgba_frames = []
        for frame_number, frame_path in enumerate(self.frame_image_paths, start=1):
            self.build_signals.webp_build_progress.emit(
                frame_number, frame_total,
                f"Reading {os.path.basename(frame_path)} ({frame_number}/{frame_total})")
            sequence_frame_image = Image.open(frame_path).convert("RGBA")
            if self.max_frame_width or self.max_frame_height:
                resized_frame_size = fit_frame_size(
                    sequence_frame_image.width, sequence_frame_image.height, self.max_frame_width, self.max_frame_height)
                if resized_frame_size != sequence_frame_image.size:
                    sequence_frame_image = sequence_frame_image.resize(resized_frame_size, PIL_LANCZOS_FILTER)
            rgba_frames.append(sequence_frame_image)

        sequence_frame_durations_ms = [self.frame_delay_ms for _ in rgba_frames]

        # Prefer Pillow save for full control, fallback to imageio if needed
        webp_output_folder = os.path.dirname(self.output_webp_path)
        if webp_output_folder and not os.path.exists(webp_output_folder):
            os.makedirs(webp_output_folder, exist_ok=True)

        # Try Pillow first (generally better for animated webp control)
        try:
            rgba_frames[0].save(
                self.output_webp_path,
                format="WEBP",
                save_all=True,
                append_images=rgba_frames[1:],
                loop=0,                    # infinite
                duration=sequence_frame_durations_ms,
                method=6,
                lossless=self.webp_lossless,
                quality=self.webp_quality,
            )
        except Exception:
            # Fallback to imageio if some Pillow builds lack expected args
            frame_arrays = [np.asarray(rgba_frame) for rgba_frame in rgba_frames]
            try:
                imageio.mimwrite(
                    self.output_webp_path,
                    frame_arrays,
                    format='webp',
                    duration=[frame_duration_ms / 1000.0 for frame_duration_ms in sequence_frame_durations_ms],  # seconds
                    loop=0,
                    lossless=self.webp_lossless,
                    quality=self.webp_quality,
                    method=6,
                )
            except TypeError:
                imageio.mimwrite(
                    self.output_webp_path,
                    frame_arrays,
                    format='webp',
                    duration=[frame_duration_ms / 1000.0 for frame_duration_ms in sequence_frame_durations_ms],
                    loop=0,
                    lossless=self.webp_lossless,
                    quality=self.webp_quality,
                )
#endregion


#region FRAMLIST
class FrameListWidget(QListWidget):
    """Thumbnail grid of frames.
    Internal reordering uses plain mouse press / move / release (no OS drag-and-drop, so no
    'forbidden' cursor). External file drops from the OS are forwarded via external_files_dropped.
    """
    external_files_dropped = pyqtSignal(list)
    reorder_requested = pyqtSignal(list, int)  # dragged rows, insertion row

    REORDER_AUTOSCROLL_MARGIN = 40

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.IconMode)
        self.setMovement(QListView.Static)
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setIconSize(QSize(WEBP_SEQUENCE_FRAME_THUMBNAIL_SIZE, WEBP_SEQUENCE_FRAME_THUMBNAIL_SIZE))
        self.setGridSize(QSize(WEBP_SEQUENCE_FRAME_THUMBNAIL_SIZE + 28, WEBP_SEQUENCE_FRAME_THUMBNAIL_SIZE + 36))
        self.setTextElideMode(Qt.ElideMiddle)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(False)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DropOnly)
        self._insertion_drop_row = -1
        self._mouse_press_pos = None
        self._pending_single_select_item = None
        self._reorder_drag_active = False
        self._autoscroll_timer = QTimer(self)
        self._autoscroll_timer.setInterval(30)
        self._autoscroll_timer.timeout.connect(self._autoscroll_step)

    def insert_row_at(self, viewport_position) -> int:
        """Insertion index for a viewport position in a left-to-right wrapping grid."""
        for frame_row_index in range(self.count()):
            item_visual_rect = self.visualItemRect(self.item(frame_row_index))
            if viewport_position.y() < item_visual_rect.top():
                return frame_row_index
            if (viewport_position.y() <= item_visual_rect.bottom()
                    and viewport_position.x() < item_visual_rect.center().x()):
                return frame_row_index
        return self.count()

    def _set_drop_row(self, drop_row_index: int):
        if drop_row_index != self._insertion_drop_row:
            self._insertion_drop_row = drop_row_index
            self.viewport().update()

    #region REORDER
    def mousePressEvent(self, mouse_event):
        self._mouse_press_pos = None
        self._pending_single_select_item = None
        if mouse_event.button() == Qt.LeftButton:
            pressed_item = self.itemAt(mouse_event.pos())
            if pressed_item is not None:
                self._mouse_press_pos = mouse_event.pos()
                # Keep a multi-selection intact so it can be dragged as a group
                if pressed_item.isSelected() and not (
                        mouse_event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)):
                    self._pending_single_select_item = pressed_item
                    return
        super().mousePressEvent(mouse_event)

    def mouseMoveEvent(self, mouse_event):
        if self._mouse_press_pos is not None and (mouse_event.buttons() & Qt.LeftButton):
            if (not self._reorder_drag_active
                    and (mouse_event.pos() - self._mouse_press_pos).manhattanLength()
                    >= QApplication.startDragDistance()):
                self._reorder_drag_active = True
                self.viewport().setCursor(Qt.ClosedHandCursor)
                self._autoscroll_timer.start()
            if self._reorder_drag_active:
                self._set_drop_row(self.insert_row_at(mouse_event.pos()))
            return
        super().mouseMoveEvent(mouse_event)

    def mouseReleaseEvent(self, mouse_event):
        if self._reorder_drag_active:
            insertion_target_row = self.insert_row_at(mouse_event.pos())
            dragged_row_numbers = sorted(self.row(list_item) for list_item in self.selectedItems())
            self._end_reorder_drag()
            if dragged_row_numbers:
                QTimer.singleShot(
                    0, lambda: self.reorder_requested.emit(dragged_row_numbers, insertion_target_row))
            return
        if self._pending_single_select_item is not None:
            self.clearSelection()
            self._pending_single_select_item.setSelected(True)
            self.setCurrentItem(self._pending_single_select_item)
        self._mouse_press_pos = None
        self._pending_single_select_item = None
        super().mouseReleaseEvent(mouse_event)

    def keyPressEvent(self, key_event):
        if self._reorder_drag_active and key_event.key() == Qt.Key_Escape:
            self._end_reorder_drag()
            return
        super().keyPressEvent(key_event)

    def _end_reorder_drag(self):
        self._reorder_drag_active = False
        self._mouse_press_pos = None
        self._pending_single_select_item = None
        self._autoscroll_timer.stop()
        self.viewport().unsetCursor()
        self._set_drop_row(-1)

    def _autoscroll_step(self):
        cursor_viewport_pos = self.viewport().mapFromGlobal(QCursor.pos())
        vertical_scrollbar = self.verticalScrollBar()
        if cursor_viewport_pos.y() < self.REORDER_AUTOSCROLL_MARGIN:
            vertical_scrollbar.setValue(vertical_scrollbar.value() - 12)
        elif cursor_viewport_pos.y() > self.viewport().height() - self.REORDER_AUTOSCROLL_MARGIN:
            vertical_scrollbar.setValue(vertical_scrollbar.value() + 12)
        self._set_drop_row(self.insert_row_at(cursor_viewport_pos))
    #endregion

    #region FILEDROP
    def dragEnterEvent(self, file_drag_event):
        if file_drag_event.mimeData().hasUrls():
            file_drag_event.setDropAction(Qt.CopyAction)
            file_drag_event.accept()
        else:
            file_drag_event.ignore()

    def dragMoveEvent(self, file_drag_event):
        self.dragEnterEvent(file_drag_event)

    def dropEvent(self, file_drop_event):
        if file_drop_event.mimeData().hasUrls():
            file_drop_event.setDropAction(Qt.CopyAction)
            file_drop_event.accept()
            dropped_file_paths = [dropped_mime_url.toLocalFile() for dropped_mime_url in file_drop_event.mimeData().urls()]
            QTimer.singleShot(0, lambda: self.external_files_dropped.emit(dropped_file_paths))
        else:
            file_drop_event.ignore()
    #endregion

    def paintEvent(self, paint_event):
        super().paintEvent(paint_event)
        if self._insertion_drop_row < 0 or self.count() == 0:
            return
        if self._insertion_drop_row < self.count():
            item_visual_rect = self.visualItemRect(self.item(self._insertion_drop_row))
            indicator_x = item_visual_rect.left() - 3
        else:
            item_visual_rect = self.visualItemRect(self.item(self.count() - 1))
            indicator_x = item_visual_rect.right() + 3
        indicator_painter = QPainter(self.viewport())
        indicator_painter.setPen(QPen(QColor("#5FA8D3"), 4))
        indicator_painter.drawLine(
            indicator_x, item_visual_rect.top() + 2, indicator_x, item_visual_rect.bottom() - 2)
        indicator_painter.end()
#endregion


#region GUI
class ImageSequenceToWebP(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Image Sequence -> Animated WebP")
        self.setAcceptDrops(True)
        self.resize(980, 780)

        self.setup_dark_theme()

        self.webp_build_threadpool = QThreadPool()

        # State ( base order , reverse is applied on top for preview + export )
        self.sequence_image_paths: List[str] = []
        self._thumbnail_icon_cache = {}

        sequence_root_layout = QVBoxLayout(self)

        #region DROPHELP
        self.drop_instruction_label = QLabel(
            "Drag & drop images or a folder here.\n"
            "Click-drag thumbnails to reorder (blue line = drop spot), or select and use the Move buttons / Ctrl+Arrows."
        )
        self.drop_instruction_label.setAlignment(Qt.AlignCenter)
        self.drop_instruction_label.setFrameStyle(QLabel.StyledPanel | QLabel.Raised)
        self.drop_instruction_label.setMinimumHeight(60)
        sequence_root_layout.addWidget(self.drop_instruction_label)

        self.selection_summary_label = QLabel("No images selected.")
        sequence_root_layout.addWidget(self.selection_summary_label)
        #endregion

        #region FILEBTNS
        sequence_file_buttons_row = QHBoxLayout()

        self.add_images_button = QPushButton("Add Images...")
        self.add_images_button.setObjectName("addButton")
        self.add_images_button.clicked.connect(self.add_images_dialog)
        sequence_file_buttons_row.addWidget(self.add_images_button)

        self.add_folder_button = QPushButton("Add Folder...")
        self.add_folder_button.setObjectName("addFolderButton")
        self.add_folder_button.clicked.connect(self.add_folder_dialog)
        sequence_file_buttons_row.addWidget(self.add_folder_button)

        self.sort_button = QPushButton("Sort by Name")
        self.sort_button.clicked.connect(self.sort_frames_by_name)
        sequence_file_buttons_row.addWidget(self.sort_button)

        self.remove_frames_button = QPushButton("Remove Selected")
        self.remove_frames_button.clicked.connect(self.remove_selected_frames)
        sequence_file_buttons_row.addWidget(self.remove_frames_button)

        self.clear_button = QPushButton("Clear")
        self.clear_button.clicked.connect(self.clear_all_frames)
        sequence_file_buttons_row.addWidget(self.clear_button)

        sequence_file_buttons_row.addSpacing(12)

        self.reverse_checkbox = QCheckBox("Reverse")
        self.reverse_checkbox.toggled.connect(self._on_reverse_toggled)
        sequence_file_buttons_row.addWidget(self.reverse_checkbox)

        sequence_file_buttons_row.addStretch(1)
        sequence_root_layout.addLayout(sequence_file_buttons_row)
        #endregion

        #region ORDER
        order_buttons_row = QHBoxLayout()
        order_buttons_row.addWidget(QLabel("Move selected:"))
        for move_button_text, button_tooltip, shortcut_keys, move_slot in (
            ("|< Start", "Move selected frames to the start (Ctrl+Home)", "Ctrl+Home",
             lambda: self.move_selected_frames_to(0)),
            ("< Back", "Move selected frames one step earlier (Ctrl+Left)", "Ctrl+Left",
             lambda: self.move_selected_frames(-1)),
            ("Forward >", "Move selected frames one step later (Ctrl+Right)", "Ctrl+Right",
             lambda: self.move_selected_frames(1)),
            ("End >|", "Move selected frames to the end (Ctrl+End)", "Ctrl+End",
             lambda: self.move_selected_frames_to(None)),
        ):
            move_button = QPushButton(move_button_text)
            move_button.setObjectName("moveButton")
            move_button.setToolTip(button_tooltip)
            move_button.clicked.connect(move_slot)
            order_buttons_row.addWidget(move_button)
            QShortcut(QKeySequence(shortcut_keys), self, activated=move_slot)
        order_buttons_row.addStretch(1)
        sequence_root_layout.addLayout(order_buttons_row)
        #endregion

        #region PREVIEW
        preview_row = QHBoxLayout()

        self.frame_preview_list = FrameListWidget()
        self.frame_preview_list.setMinimumHeight(260)
        self.frame_preview_list.external_files_dropped.connect(self._on_dropped_files)
        self.frame_preview_list.reorder_requested.connect(self._on_reorder_requested)
        preview_row.addWidget(self.frame_preview_list, 1)

        animated_preview_column = QVBoxLayout()
        self.animated_preview_label = QLabel("Animated preview")
        self.animated_preview_label.setObjectName("animLabel")
        self.animated_preview_label.setAlignment(Qt.AlignCenter)
        self.animated_preview_label.setFixedSize(WEBP_SEQUENCE_ANIMATED_PREVIEW_SIZE + 20, WEBP_SEQUENCE_ANIMATED_PREVIEW_SIZE + 20)
        animated_preview_column.addWidget(self.animated_preview_label)
        self.animated_preview_info = QLabel("")
        self.animated_preview_info.setObjectName("animInfo")
        self.animated_preview_info.setAlignment(Qt.AlignCenter)
        animated_preview_column.addWidget(self.animated_preview_info)
        self.anim_play_button = QPushButton("Pause")
        self.anim_play_button.clicked.connect(self._toggle_animated_preview)
        animated_preview_column.addWidget(self.anim_play_button)
        animated_preview_column.addStretch(1)
        preview_row.addLayout(animated_preview_column)

        sequence_root_layout.addLayout(preview_row, 1)

        self._animated_preview_cache = {}
        self._animated_preview_index = 0
        self._animated_preview_playing = True
        self.animated_preview_timer = QTimer(self)
        self.animated_preview_timer.timeout.connect(self._animated_preview_tick)
        #endregion

        #region ENCODE
        encoding_controls_row = QHBoxLayout()

        encoding_controls_row.addWidget(QLabel("Delay (ms) per frame:"))
        self.delay_spinbox = QSpinBox()
        self.delay_spinbox.setRange(1, 60000)
        self.delay_spinbox.setValue(100)
        self.delay_spinbox.valueChanged.connect(self._update_animated_preview_timer)
        encoding_controls_row.addWidget(self.delay_spinbox)

        encoding_controls_row.addSpacing(12)

        encoding_controls_row.addWidget(QLabel("Quality:"))
        self.quality_spinbox = QSpinBox()
        self.quality_spinbox.setRange(1, 100)
        self.quality_spinbox.setValue(100)
        encoding_controls_row.addWidget(self.quality_spinbox)

        self.lossless_checkbox = QCheckBox("Lossless")
        self.lossless_checkbox.setChecked(True)
        encoding_controls_row.addWidget(self.lossless_checkbox)

        encoding_controls_row.addStretch(1)
        sequence_root_layout.addLayout(encoding_controls_row)
        #endregion

        #region SIZING
        size_limits_row = QHBoxLayout()

        self.max_width_checkbox = QCheckBox("Max width:")
        self.max_width_spinbox = QSpinBox()
        self.max_width_spinbox.setRange(1, 16384)
        self.max_width_spinbox.setValue(1024)
        self.max_width_spinbox.setSuffix(" px")
        self.max_width_spinbox.setEnabled(False)
        self.max_width_checkbox.toggled.connect(self.max_width_spinbox.setEnabled)
        size_limits_row.addWidget(self.max_width_checkbox)
        size_limits_row.addWidget(self.max_width_spinbox)

        size_limits_row.addSpacing(12)

        self.max_height_checkbox = QCheckBox("Max height:")
        self.max_height_spinbox = QSpinBox()
        self.max_height_spinbox.setRange(1, 16384)
        self.max_height_spinbox.setValue(1024)
        self.max_height_spinbox.setSuffix(" px")
        self.max_height_spinbox.setEnabled(False)
        self.max_height_checkbox.toggled.connect(self.max_height_spinbox.setEnabled)
        size_limits_row.addWidget(self.max_height_checkbox)
        size_limits_row.addWidget(self.max_height_spinbox)

        size_limits_row.addStretch(1)
        sequence_root_layout.addLayout(size_limits_row)
        #endregion

        #region OUTPUT
        sequence_output_row = QHBoxLayout()
        self.output_path_edit = QLineEdit()
        self.output_path_edit.setPlaceholderText("Output .webp path (leave empty to choose on export)...")
        self.output_path_browse_button = QPushButton("Browse...")
        self.output_path_browse_button.setObjectName("outBrowseButton")
        self.output_path_browse_button.clicked.connect(self.browse_output_path)
        sequence_output_row.addWidget(self.output_path_edit)
        sequence_output_row.addWidget(self.output_path_browse_button)
        sequence_root_layout.addLayout(sequence_output_row)
        #endregion

        #region EXPORT
        export_row = QHBoxLayout()
        self.export_button = QPushButton("Build Animated WebP")
        self.export_button.setObjectName("exportButton")
        self.export_button.clicked.connect(self.export_animated_webp)
        self.webp_build_progress_bar = QProgressBar()
        self.webp_build_progress_bar.setRange(0, 100)
        self.webp_build_progress_bar.setValue(0)
        export_row.addWidget(self.export_button)
        export_row.addWidget(self.webp_build_progress_bar)
        sequence_root_layout.addLayout(export_row)

        self.webp_status_label = QLabel("")
        self.webp_status_label.setObjectName("statusLabel")
        sequence_root_layout.addWidget(self.webp_status_label)

        self._update_animated_preview_timer()
        #endregion
#endregion

    #region THEME
    def setup_dark_theme(self):
        """Apply a consistent dark mode palette and muted, varied button colors."""
        webp_dark_styles = """
            QWidget {
                background-color: #121212;
                color: #E0E0E0;
                font-size: 12pt;
            }
            QLabel#statusLabel {
                color: #A0A0A0;
                padding: 6px 4px;
            }
            QLabel#animLabel {
                background-color: #181818;
                color: #555555;
                padding: 4px;
            }
            QLabel#animInfo {
                color: #A0A0A0;
                font-size: 9pt;
                padding: 4px;
            }
            QLabel {
                background-color: #1E1E1E;
                border: 1px solid #2A2A2A;
                border-radius: 6px;
                padding: 8px;
            }
            QLineEdit {
                background-color: #1A1A1A;
                color: #E0E0E0;
                border: 1px solid #2C2C2C;
                border-radius: 6px;
                padding: 6px 8px;
                selection-background-color: #2E3A4A;
                selection-color: #FFFFFF;
            }
            QListWidget {
                background-color: #181818;
                border: 1px solid #2A2A2A;
                border-radius: 6px;
                padding: 6px;
                font-size: 9pt;
            }
            QListWidget::item {
                color: #C8C8C8;
                border-radius: 4px;
                padding: 2px;
            }
            QListWidget::item:selected {
                background-color: #2E3A4A;
                color: #FFFFFF;
            }
            QCheckBox {
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
            }
            QCheckBox::indicator:unchecked {
                border: 1px solid #3A3A3A;
                background: #1A1A1A;
                border-radius: 3px;
            }
            QCheckBox::indicator:checked {
                border: 1px solid #3A3A3A;
                background: #395B64; /* muted teal */
            }
            QSpinBox {
                background-color: #1A1A1A;
                color: #E0E0E0;
                border: 1px solid #2C2C2C;
                border-radius: 6px;
                padding: 4px 6px;
            }
            QSpinBox:disabled {
                color: #555555;
            }
            QSpinBox::up-button, QSpinBox::down-button {
                background-color: #222;
                border: 1px solid #2C2C2C;
                width: 16px;
            }
            QProgressBar {
                background-color: #1A1A1A;
                border: 1px solid #2C2C2C;
                border-radius: 6px;
                text-align: center;
                color: #B0B0B0;
                height: 22px;
            }
            QProgressBar::chunk {
                background-color: #446688; /* muted steel blue */
                border-radius: 6px;
            }
            QPushButton {
                background-color: #262626;
                color: #E0E0E0;
                border: 1px solid #3A3A3A;
                padding: 6px 12px;
                border-radius: 8px;
            }
            QPushButton:hover {
                filter: brightness(1.1);
            }
            QPushButton:pressed {
                filter: brightness(0.9);
            }
            /* Muted, varied button colors */
            QPushButton#addButton {
                background-color: #2D3B45; /* muted blue-gray */
                border-color: #3E4F59;
            }
            QPushButton#addButton:hover { background-color: #334451; }
            QPushButton#addButton:pressed { background-color: #293842; }

            QPushButton#addFolderButton {
                background-color: #343145; /* muted indigo */
                border-color: #45415A;
            }
            QPushButton#addFolderButton:hover { background-color: #3A3750; }
            QPushButton#addFolderButton:pressed { background-color: #2E2B41; }

            QPushButton#outBrowseButton {
                background-color: #3A4336; /* muted olive */
                border-color: #4A5546;
            }
            QPushButton#outBrowseButton:hover { background-color: #414B3D; }
            QPushButton#outBrowseButton:pressed { background-color: #353F33; }

            QPushButton#exportButton {
                background-color: #3E2F2F; /* muted maroon */
                border-color: #4E3E3E;
            }
            QPushButton#exportButton:hover { background-color: #453535; }
            QPushButton#exportButton:pressed { background-color: #372A2A; }

            QPushButton#moveButton {
                background-color: #2F3A3A; /* muted slate teal */
                border-color: #3F4C4C;
            }
            QPushButton#moveButton:hover { background-color: #354242; }
            QPushButton#moveButton:pressed { background-color: #2A3434; }
        """
        self.setStyleSheet(webp_dark_styles)

    def show_status(self, webp_status_message: str, status_level: str = "info"):
        """Inline status updates with subtle color cues; also prints to console."""
        webp_status_colors = {
            "info": "#A0A0A0",
            "warn": "#C9A227",
            "error": "#D96B6B",
            "ok": "#7CB342",
        }
        status_message_color = webp_status_colors.get(status_level, webp_status_colors["info"])
        self.webp_status_label.setText(webp_status_message)
        self.webp_status_label.setStyleSheet(f"color: {status_message_color};")
        print(webp_status_message)
    #endregion

    #region DROPS
    def dragEnterEvent(self, file_drag_event: QDragEnterEvent):
        if file_drag_event.mimeData().hasUrls():
            file_drag_event.acceptProposedAction()
        else:
            file_drag_event.ignore()

    def dropEvent(self, file_drop_event: QDropEvent):
        self._on_dropped_files([dropped_mime_url.toLocalFile() for dropped_mime_url in file_drop_event.mimeData().urls()])

    def _on_dropped_files(self, dropped_local_paths: List[str]):
        collected_image_paths = []
        for dropped_entry_path in dropped_local_paths:
            if os.path.isdir(dropped_entry_path):
                collected_image_paths.extend(list_images_in_folder(dropped_entry_path))
            elif (os.path.isfile(dropped_entry_path)
                  and os.path.splitext(dropped_entry_path)[1].lower() in WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS):
                collected_image_paths.append(dropped_entry_path)
            else:
                print(f"Skipping unsupported item: {dropped_entry_path}")
        added_frame_count = self._add_frame_paths(collected_image_paths)
        print(f"Added {added_frame_count} items via drag & drop.")
    #endregion

    #region ACTIONS
    def add_images_dialog(self):
        picked_image_paths, _ = QFileDialog.getOpenFileNames(
            self, "Select images", "",
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff);;All files (*.*)")
        if not picked_image_paths:
            return
        added_frame_count = self._add_frame_paths(picked_image_paths)
        print(f"Added {added_frame_count} images.")

    def add_folder_dialog(self):
        chosen_folder_path = QFileDialog.getExistingDirectory(self, "Select folder with images")
        if not chosen_folder_path:
            return
        added_frame_count = self._add_frame_paths(list_images_in_folder(chosen_folder_path))
        print(f"Added {added_frame_count} images from folder.")

    def sort_frames_by_name(self):
        self.sequence_image_paths.sort(key=lambda sequence_image_path: natural_sort_key(os.path.basename(sequence_image_path)))
        self._refresh_frame_preview()

    def remove_selected_frames(self):
        selected_frame_paths = {selected_list_item.data(Qt.UserRole) for selected_list_item in self.frame_preview_list.selectedItems()}
        if not selected_frame_paths:
            return
        self.sequence_image_paths = [sequence_image_path for sequence_image_path in self.sequence_image_paths if sequence_image_path not in selected_frame_paths]
        self._refresh_frame_preview()

    def clear_all_frames(self):
        self.sequence_image_paths = []
        self._refresh_frame_preview()

    def browse_output_path(self):
        chosen_save_path, _ = QFileDialog.getSaveFileName(self, "Save as", "", "WebP (*.webp)")
        if not chosen_save_path:
            return
        if not chosen_save_path.lower().endswith('.webp'):
            chosen_save_path += '.webp'
        self.output_path_edit.setText(chosen_save_path)

    def export_animated_webp(self):
        if not self.sequence_image_paths:
            self.show_status("No images selected. Add files or drop a folder.", status_level="warn")
            return

        output_webp_path = self.output_path_edit.text().strip()
        if not output_webp_path:
            chosen_save_path, _ = QFileDialog.getSaveFileName(
                self, "Save Animated WebP", "", "WebP (*.webp)")
            if not chosen_save_path:
                return
            if not chosen_save_path.lower().endswith('.webp'):
                chosen_save_path += '.webp'
            output_webp_path = chosen_save_path
            self.output_path_edit.setText(output_webp_path)

        frame_delay_ms = int(self.delay_spinbox.value())
        webp_quality = int(self.quality_spinbox.value())
        webp_lossless = bool(self.lossless_checkbox.isChecked())
        max_frame_width = int(self.max_width_spinbox.value()) if self.max_width_checkbox.isChecked() else None
        max_frame_height = int(self.max_height_spinbox.value()) if self.max_height_checkbox.isChecked() else None
        ordered_frame_paths = self._ordered_frame_paths()

        webp_build_worker = BuildWebPWorker(
            ordered_frame_paths, output_webp_path, frame_delay_ms,
            webp_quality, webp_lossless, max_frame_width, max_frame_height)
        webp_build_worker.build_signals.webp_build_progress.connect(self.on_worker_progress)
        webp_build_worker.build_signals.webp_build_error.connect(self.on_worker_error)
        webp_build_worker.build_signals.webp_build_finished.connect(self.on_worker_finished)

        # Prepare progress bar
        self.webp_build_progress_bar.setRange(0, len(ordered_frame_paths))
        self.webp_build_progress_bar.setValue(0)

        self.show_status(
            f"Starting build: {len(ordered_frame_paths)} frames -> {output_webp_path}"
            f" | delay={frame_delay_ms}ms quality={webp_quality} lossless={webp_lossless}"
            f" reverse={self.reverse_checkbox.isChecked()}"
            f" max_w={max_frame_width} max_h={max_frame_height}",
            status_level="info",
        )
        self.webp_build_threadpool.start(webp_build_worker)
    #endregion

    #region SLOTS
    def on_worker_progress(self, current_frame_number: int, worker_total_frames: int, worker_status_message: str):
        self.webp_build_progress_bar.setMaximum(worker_total_frames)
        self.webp_build_progress_bar.setValue(current_frame_number)
        if worker_status_message:
            self.show_status(worker_status_message, status_level="info")

    def on_worker_error(self, worker_error_message: str):
        self.show_status(f"ERROR: {worker_error_message}", status_level="error")

    def on_worker_finished(self, output_webp_path: str):
        self.webp_build_progress_bar.setValue(self.webp_build_progress_bar.maximum())
        self.show_status(f"Done. Created animated WebP: {output_webp_path}", status_level="ok")
    #endregion

    #region ORDER
    def _ordered_frame_paths(self) -> List[str]:
        """Final frame order as shown in the preview (base order, optionally reversed)."""
        return (list(reversed(self.sequence_image_paths)) if self.reverse_checkbox.isChecked()
                else list(self.sequence_image_paths))

    def _on_reverse_toggled(self, _checkbox_checked: bool):
        self._refresh_frame_preview()

    def _set_displayed_frame_order(self, displayed_frame_paths: List[str]):
        self.sequence_image_paths = (list(reversed(displayed_frame_paths)) if self.reverse_checkbox.isChecked()
                            else displayed_frame_paths)
        self._refresh_frame_preview()

    def _selected_frame_rows(self) -> List[int]:
        return sorted(self.frame_preview_list.row(list_item)
                      for list_item in self.frame_preview_list.selectedItems())

    def _on_reorder_requested(self, dragged_row_numbers: List[int], insertion_target_row: int):
        displayed_frame_paths = self._ordered_frame_paths()
        moving_frame_paths = [displayed_frame_paths[dragged_row_number] for dragged_row_number in dragged_row_numbers]
        dragged_row_set = set(dragged_row_numbers)
        remaining_frame_paths = [
            frame_path for frame_row_index, frame_path in enumerate(displayed_frame_paths)
            if frame_row_index not in dragged_row_set]
        adjusted_insert_row = insertion_target_row - sum(
            1 for dragged_row_number in dragged_row_numbers if dragged_row_number < insertion_target_row)
        self._set_displayed_frame_order(
            remaining_frame_paths[:adjusted_insert_row]
            + moving_frame_paths
            + remaining_frame_paths[adjusted_insert_row:])

    def move_selected_frames(self, row_delta: int):
        """Shift each selected frame one step earlier (-1) or later (+1)."""
        selected_rows = self._selected_frame_rows()
        displayed_frame_paths = self._ordered_frame_paths()
        if not selected_rows:
            return
        if row_delta < 0 and selected_rows[0] == 0:
            return
        if row_delta > 0 and selected_rows[-1] == len(displayed_frame_paths) - 1:
            return
        for selected_row in (selected_rows if row_delta < 0 else reversed(selected_rows)):
            displayed_frame_paths[selected_row], displayed_frame_paths[selected_row + row_delta] = (
                displayed_frame_paths[selected_row + row_delta], displayed_frame_paths[selected_row])
        self._set_displayed_frame_order(displayed_frame_paths)

    def move_selected_frames_to(self, insertion_target_row: Optional[int]):
        """Move selected frames to the start (0) or end (None)."""
        selected_rows = self._selected_frame_rows()
        if selected_rows:
            self._on_reorder_requested(
                selected_rows,
                self.frame_preview_list.count() if insertion_target_row is None else insertion_target_row)
    #endregion

    #region ANIM
    def _animated_preview_pixmap(self, frame_path: str) -> QPixmap:
        cached_pixmap = self._animated_preview_cache.get(frame_path)
        if cached_pixmap is None:
            cached_pixmap = load_frame_thumbnail(frame_path, WEBP_SEQUENCE_ANIMATED_PREVIEW_SIZE)
            self._animated_preview_cache[frame_path] = cached_pixmap
        return cached_pixmap

    def _update_animated_preview_timer(self, *_unused_args):
        self.animated_preview_timer.setInterval(int(self.delay_spinbox.value()))
        if self._animated_preview_playing and self.sequence_image_paths:
            self.animated_preview_timer.start()
        else:
            self.animated_preview_timer.stop()
        self._show_animated_preview_frame()

    def _toggle_animated_preview(self):
        self._animated_preview_playing = not self._animated_preview_playing
        self.anim_play_button.setText("Pause" if self._animated_preview_playing else "Play")
        self._update_animated_preview_timer()

    def _animated_preview_tick(self):
        if self.sequence_image_paths:
            self._animated_preview_index = (self._animated_preview_index + 1) % len(self.sequence_image_paths)
        self._show_animated_preview_frame()

    def _show_animated_preview_frame(self):
        ordered_frame_paths = self._ordered_frame_paths()
        if not ordered_frame_paths:
            self._animated_preview_index = 0
            self.animated_preview_label.setPixmap(QPixmap())
            self.animated_preview_label.setText("Animated preview")
            self.animated_preview_info.setText("")
            return
        self._animated_preview_index %= len(ordered_frame_paths)
        current_frame_path = ordered_frame_paths[self._animated_preview_index]
        self.animated_preview_label.setPixmap(self._animated_preview_pixmap(current_frame_path))
        frame_delay_ms = int(self.delay_spinbox.value())
        self.animated_preview_info.setText(
            f"Frame {self._animated_preview_index + 1}/{len(ordered_frame_paths)}\n"
            f"{frame_delay_ms} ms ({1000.0 / frame_delay_ms:.1f} fps)"
            f" | loop {len(ordered_frame_paths) * frame_delay_ms / 1000.0:.2f}s"
        )
    #endregion

    #region HELPERS
    def _add_frame_paths(self, new_image_paths: List[str]) -> int:
        """Append new (deduped, naturally sorted) paths after the existing order."""
        existing_image_path_set = set(self.sequence_image_paths)
        new_unique_image_paths = []
        for candidate_frame_path in new_image_paths:
            if candidate_frame_path not in existing_image_path_set:
                existing_image_path_set.add(candidate_frame_path)
                new_unique_image_paths.append(candidate_frame_path)
        new_unique_image_paths.sort(key=lambda sequence_image_path: natural_sort_key(os.path.basename(sequence_image_path)))
        self.sequence_image_paths.extend(new_unique_image_paths)
        self._refresh_frame_preview()
        return len(new_unique_image_paths)

    def _frame_thumbnail_icon(self, thumbnail_frame_path: str) -> QIcon:
        cached_icon = self._thumbnail_icon_cache.get(thumbnail_frame_path)
        if cached_icon is None:
            cached_icon = QIcon(load_frame_thumbnail(thumbnail_frame_path))
            self._thumbnail_icon_cache[thumbnail_frame_path] = cached_icon
        return cached_icon

    def _refresh_frame_preview(self):
        previously_selected_paths = {
            list_item.data(Qt.UserRole) for list_item in self.frame_preview_list.selectedItems()}
        self.frame_preview_list.clear()
        for frame_number, frame_path in enumerate(self._ordered_frame_paths(), start=1):
            preview_item = QListWidgetItem(
                self._frame_thumbnail_icon(frame_path), f"{frame_number}. {os.path.basename(frame_path)}")
            preview_item.setData(Qt.UserRole, frame_path)
            preview_item.setToolTip(f"Frame {frame_number}\n{frame_path}")
            self.frame_preview_list.addItem(preview_item)
            if frame_path in previously_selected_paths:
                preview_item.setSelected(True)
        currently_selected_items = self.frame_preview_list.selectedItems()
        if currently_selected_items:
            self.frame_preview_list.scrollToItem(currently_selected_items[0])
        self._update_selection_summary()
        self._update_animated_preview_timer()

    def _update_selection_summary(self):
        ordered_frame_paths = self._ordered_frame_paths()
        sequence_frame_count = len(ordered_frame_paths)
        if sequence_frame_count == 0:
            self.selection_summary_label.setText("No images selected.")
            return
        order_preview_text = ", ".join(os.path.basename(frame_path) for frame_path in ordered_frame_paths[:3])
        if sequence_frame_count > 3:
            order_preview_text += f" ... (+{sequence_frame_count - 3} more)"
        self.selection_summary_label.setText(f"Selected {sequence_frame_count} images. Order: {order_preview_text}")
    #endregion


#region MAIN
def main():
    webp_converter_app = QApplication(sys.argv)
    converter_window = ImageSequenceToWebP()
    converter_window.show()
    sys.exit(webp_converter_app.exec_())


if __name__ == "__main__":
    main()
#endregion
