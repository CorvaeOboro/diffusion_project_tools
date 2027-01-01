"""
VIDEO animated webp to png frame extractor

drag drop animated .webp files ( or pick them ) and extract every unique frame to a lossless png
frames are saved as <name>_00000.png , <name>_00001.png , ... using the original frame index
duplicate frames ( identical pixels , regardless of timing ) are only written once

VERSION::20261212
STATUS::working
"""

import sys
import os
import hashlib
from typing import List, Callable

import numpy as np
from PIL import Image, ImageSequence

from PyQt5.QtWidgets import (
    QApplication, QWidget, QLabel, QVBoxLayout, QHBoxLayout,
    QLineEdit, QPushButton, QProgressBar, QFileDialog, QListWidget,
    QListWidgetItem, QAbstractItemView, QSpinBox
)
from PyQt5.QtCore import (
    Qt, QThreadPool, QRunnable, pyqtSignal, QObject
)
from PyQt5.QtGui import QDragEnterEvent, QDropEvent


#region CONFIG
VALID_WEBP_EXTENSIONS = (".webp",)

# Default mean per-channel pixel difference below which two frames count as
# duplicates (0 = exact match; ~3 absorbs lossy webp compression noise)
DEFAULT_DEDUPE_TOLERANCE = 0
DEDUPE_TOLERANCE_MIN = 0
DEDUPE_TOLERANCE_MAX = 64
#endregion


#region EXTRACT
def extract_frames(input_webp_path: str, output_folder_path: str, dedupe_tolerance: float = DEFAULT_DEDUPE_TOLERANCE,
                   progress_callback: Callable[[int, int, str], None] = None) -> List[str]:
    """Extract unique frames of an animated webp to <stem>_NNNNN.png in output_folder_path.
    dedupe_tolerance: mean absolute per-channel pixel difference below which two frames
    count as duplicates (0 = exact match; small values like 3 absorb lossy noise).
    Returns the list of files written.
    """
    output_filename_stem = os.path.splitext(os.path.basename(input_webp_path))[0]
    source_webp_image = Image.open(input_webp_path)
    decoded_frame_total = getattr(source_webp_image, "n_frames", 1)

    seen_frame_hashes = set()
    kept_frame_arrays = []  # int16 pixel arrays of written frames (used when dedupe_tolerance > 0)
    written_png_paths = []
    for decoded_frame_index, decoded_frame in enumerate(ImageSequence.Iterator(source_webp_image)):
        if progress_callback:
            progress_callback(
                decoded_frame_index + 1, decoded_frame_total,
                f"{os.path.basename(input_webp_path)}: frame {decoded_frame_index + 1}/{decoded_frame_total}")
        rgba_frame_image = decoded_frame.convert("RGBA")
        if dedupe_tolerance <= 0:
            frame_hash_digest = hashlib.md5(rgba_frame_image.tobytes()).digest()
            if frame_hash_digest in seen_frame_hashes:
                continue
            seen_frame_hashes.add(frame_hash_digest)
        else:
            frame_pixel_array = np.asarray(rgba_frame_image, dtype=np.int16)
            if any(np.abs(frame_pixel_array - kept_frame_array).mean() <= dedupe_tolerance
                   for kept_frame_array in kept_frame_arrays):
                continue
            kept_frame_arrays.append(frame_pixel_array)
        output_png_filename = f"{output_filename_stem}_{decoded_frame_index:05d}.png"
        output_png_path = os.path.join(output_folder_path, output_png_filename)
        rgba_frame_image.save(output_png_path, format="PNG")
        written_png_paths.append(output_png_path)
    return written_png_paths
#endregion


#region WORKER
class ExtractionWorkerSignals(QObject):
    progress = pyqtSignal(int, int, str)  # frames processed, total frames, status message
    error = pyqtSignal(str)               # error text
    finished = pyqtSignal(str)            # summary message on completion


class ExtractFramesWorker(QRunnable):
    def __init__(self, input_webp_paths: List[str], output_folder_path: str,
                 dedupe_tolerance: float = DEFAULT_DEDUPE_TOLERANCE):
        super().__init__()
        self.input_webp_paths = input_webp_paths
        self.output_folder_path = output_folder_path
        self.dedupe_tolerance = dedupe_tolerance
        self.signals = ExtractionWorkerSignals()
        self._frames_processed_count = 0
        self._frames_total_count = 0

    def run(self):
        try:
            extraction_summary = self._extract_all_inputs()
            self.signals.finished.emit(extraction_summary)
        except Exception as worker_exception:
            self.signals.error.emit(str(worker_exception))

    def _extract_all_inputs(self) -> str:
        # Count total frames first so the progress bar is meaningful
        frame_counts_per_input = []
        for input_webp_path in self.input_webp_paths:
            try:
                frame_counts_per_input.append(getattr(Image.open(input_webp_path), "n_frames", 1))
            except Exception:
                frame_counts_per_input.append(0)
        self._frames_total_count = sum(frame_counts_per_input)
        self._frames_processed_count = 0

        summary_lines = []
        for input_webp_path in self.input_webp_paths:
            input_filename_stem = os.path.splitext(os.path.basename(input_webp_path))[0]
            file_output_folder = os.path.join(self.output_folder_path, input_filename_stem)
            os.makedirs(file_output_folder, exist_ok=True)

            def frame_progress_callback(frames_done, frames_in_file, status_message):
                self._frames_processed_count += 1
                self.signals.progress.emit(self._frames_processed_count, self._frames_total_count, status_message)

            written_png_paths = extract_frames(
                input_webp_path, file_output_folder, self.dedupe_tolerance, frame_progress_callback)
            input_frame_total = getattr(Image.open(input_webp_path), "n_frames", 1)
            summary_lines.append(
                f"{os.path.basename(input_webp_path)}: {input_frame_total} frames -> {len(written_png_paths)} unique pngs")
        return " | ".join(summary_lines)
#endregion


#region GUI
class WebPToPNGExtractor(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Animated WebP -> PNG Frames")
        self.setAcceptDrops(True)
        self.resize(720, 420)

        self.setup_dark_theme()

        self.threadpool = QThreadPool()

        self.selected_webp_paths: List[str] = []

        root_layout = QVBoxLayout(self)

        self.instruction_label = QLabel(
            "Drag & drop animated .webp files here.\n"
            "Each file is extracted to a subfolder named after it;\n"
            "unique frames only, saved as <name>_00000.png etc."
        )
        self.instruction_label.setAlignment(Qt.AlignCenter)
        self.instruction_label.setFrameStyle(QLabel.StyledPanel | QLabel.Raised)
        self.instruction_label.setMinimumHeight(80)
        root_layout.addWidget(self.instruction_label)

        # Picked files list + controls
        file_buttons_row = QHBoxLayout()
        self.add_files_button = QPushButton("Add WebP files...")
        self.add_files_button.setObjectName("addButton")
        self.add_files_button.clicked.connect(self.add_files_dialog)
        file_buttons_row.addWidget(self.add_files_button)
        self.clear_files_button = QPushButton("Clear")
        self.clear_files_button.clicked.connect(self.clear_files)
        file_buttons_row.addWidget(self.clear_files_button)
        file_buttons_row.addStretch(1)
        root_layout.addLayout(file_buttons_row)

        self.input_files_list = QListWidget()
        self.input_files_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.input_files_list.setMinimumHeight(80)
        self.input_files_list.setMaximumHeight(120)
        root_layout.addWidget(self.input_files_list)

        self.files_summary_label = QLabel("No files selected.")
        root_layout.addWidget(self.files_summary_label)

        # Dedupe tolerance row
        tolerance_row = QHBoxLayout()
        tolerance_row.addWidget(QLabel(f"Duplicate tolerance ({DEDUPE_TOLERANCE_MIN}-{DEDUPE_TOLERANCE_MAX}):"))
        self.tolerance_spinbox = QSpinBox()
        self.tolerance_spinbox.setRange(DEDUPE_TOLERANCE_MIN, DEDUPE_TOLERANCE_MAX)
        self.tolerance_spinbox.setValue(DEFAULT_DEDUPE_TOLERANCE)
        self.tolerance_spinbox.setToolTip(
            "Mean pixel difference under which frames count as duplicates.\n"
            "0 = exact match only. ~3 absorbs lossy webp compression noise."
        )
        tolerance_row.addWidget(self.tolerance_spinbox)
        tolerance_row.addStretch(1)
        root_layout.addLayout(tolerance_row)

        # Output folder row
        output_row = QHBoxLayout()
        self.output_folder_edit = QLineEdit()
        self.output_folder_edit.setPlaceholderText("Output folder (leave empty to choose on extract)...")
        self.browse_output_button = QPushButton("Browse...")
        self.browse_output_button.setObjectName("outBrowseButton")
        self.browse_output_button.clicked.connect(self.browse_output_folder)
        output_row.addWidget(self.output_folder_edit)
        output_row.addWidget(self.browse_output_button)
        root_layout.addLayout(output_row)

        # Extract + progress
        bottom_row = QHBoxLayout()
        self.extract_button = QPushButton("Extract Frames")
        self.extract_button.setObjectName("exportButton")
        self.extract_button.clicked.connect(self.start_extraction)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        bottom_row.addWidget(self.extract_button)
        bottom_row.addWidget(self.progress_bar)
        root_layout.addLayout(bottom_row)

        self.status_label = QLabel("")
        self.status_label.setObjectName("statusLabel")
        root_layout.addWidget(self.status_label)
#endregion

    #region THEME
    def setup_dark_theme(self):
        """Apply a consistent dark mode palette and muted, varied button colors."""
        dark_styles = """
            QWidget {
                background-color: #121212;
                color: #E0E0E0;
                font-size: 12pt;
            }
            QLabel#statusLabel {
                color: #A0A0A0;
                padding: 6px 4px;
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
                padding: 4px;
            }
            QListWidget::item {
                color: #C8C8C8;
            }
            QListWidget::item:selected {
                background-color: #2E3A4A;
                color: #FFFFFF;
            }
            QSpinBox {
                background-color: #1A1A1A;
                color: #E0E0E0;
                border: 1px solid #2C2C2C;
                border-radius: 6px;
                padding: 4px 6px;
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
            QPushButton#addButton {
                background-color: #2D3B45; /* muted blue-gray */
                border-color: #3E4F59;
            }
            QPushButton#addButton:hover { background-color: #334451; }
            QPushButton#addButton:pressed { background-color: #293842; }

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
        """
        self.setStyleSheet(dark_styles)

    def show_status(self, status_message: str, level: str = "info"):
        status_colors = {
            "info": "#A0A0A0",
            "warn": "#C9A227",
            "error": "#D96B6B",
            "ok": "#7CB342",
        }
        message_color = status_colors.get(level, status_colors["info"])
        self.status_label.setText(status_message)
        self.status_label.setStyleSheet(f"color: {message_color};")
        print(status_message)
    #endregion

    #region DROPS
    def dragEnterEvent(self, drag_event: QDragEnterEvent):
        if drag_event.mimeData().hasUrls():
            drag_event.acceptProposedAction()
        else:
            drag_event.ignore()

    def dropEvent(self, drop_event: QDropEvent):
        added_file_count = 0
        for dropped_url in drop_event.mimeData().urls():
            dropped_local_path = dropped_url.toLocalFile()
            if os.path.isdir(dropped_local_path):
                folder_webp_paths = [
                    os.path.join(dropped_local_path, folder_entry)
                    for folder_entry in os.listdir(dropped_local_path)
                    if os.path.splitext(folder_entry)[1].lower() in VALID_WEBP_EXTENSIONS]
                added_file_count += self._add_files(folder_webp_paths)
            elif (os.path.isfile(dropped_local_path)
                  and os.path.splitext(dropped_local_path)[1].lower() in VALID_WEBP_EXTENSIONS):
                added_file_count += self._add_files([dropped_local_path])
            else:
                print(f"Skipping unsupported item: {dropped_local_path}")
        print(f"Added {added_file_count} files via drag & drop.")
    #endregion

    #region ACTIONS
    def add_files_dialog(self):
        picked_file_paths, _ = QFileDialog.getOpenFileNames(
            self, "Select animated webp files", "", "WebP (*.webp);;All files (*.*)")
        if picked_file_paths:
            print(f"Added {self._add_files(picked_file_paths)} files.")

    def clear_files(self):
        self.selected_webp_paths = []
        self._refresh_file_list()

    def browse_output_folder(self):
        chosen_folder = QFileDialog.getExistingDirectory(self, "Select output folder")
        if chosen_folder:
            self.output_folder_edit.setText(chosen_folder)

    def start_extraction(self):
        if not self.selected_webp_paths:
            self.show_status("No files selected. Drop .webp files or use 'Add WebP files'.", level="warn")
            return

        output_folder_path = self.output_folder_edit.text().strip()
        if not output_folder_path:
            output_folder_path = QFileDialog.getExistingDirectory(self, "Select output folder")
            if not output_folder_path:
                return
            self.output_folder_edit.setText(output_folder_path)

        extraction_worker = ExtractFramesWorker(
            list(self.selected_webp_paths), output_folder_path, float(self.tolerance_spinbox.value()))
        extraction_worker.signals.progress.connect(self.on_worker_progress)
        extraction_worker.signals.error.connect(self.on_worker_error)
        extraction_worker.signals.finished.connect(self.on_worker_finished)

        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.show_status(
            f"Extracting {len(self.selected_webp_paths)} file(s) -> {output_folder_path}", level="info")
        self.threadpool.start(extraction_worker)
    #endregion

    #region SLOTS
    def on_worker_progress(self, frames_processed: int, frames_total: int, status_message: str):
        self.progress_bar.setMaximum(max(1, frames_total))
        self.progress_bar.setValue(frames_processed)
        if status_message:
            self.show_status(status_message, level="info")

    def on_worker_error(self, error_message: str):
        self.show_status(f"ERROR: {error_message}", level="error")

    def on_worker_finished(self, extraction_summary: str):
        self.progress_bar.setValue(self.progress_bar.maximum())
        self.show_status(f"Done. {extraction_summary}", level="ok")
    #endregion

    #region HELPERS
    def _add_files(self, candidate_webp_paths: List[str]) -> int:
        existing_path_set = set(self.selected_webp_paths)
        new_unique_paths = [
            candidate_path for candidate_path in candidate_webp_paths
            if candidate_path not in existing_path_set and not existing_path_set.add(candidate_path)]
        self.selected_webp_paths.extend(new_unique_paths)
        self._refresh_file_list()
        return len(new_unique_paths)

    def _refresh_file_list(self):
        self.input_files_list.clear()
        for selected_webp_path in self.selected_webp_paths:
            QListWidgetItem(os.path.basename(selected_webp_path), self.input_files_list)
        selected_file_count = len(self.selected_webp_paths)
        self.files_summary_label.setText(
            f"{selected_file_count} file(s) selected." if selected_file_count else "No files selected.")
    #endregion


#region MAIN
def main():
    app = QApplication(sys.argv)
    extractor_window = WebPToPNGExtractor()
    extractor_window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
#endregion
