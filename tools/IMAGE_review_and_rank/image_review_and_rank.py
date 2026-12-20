"""
IMAGE REVIEW AND RANK
Browse a folder of images with left/right arrows, move images into ranked
subfolders (01, 02, 03) using number keys. T key toggles a 3x3 tiled
texture-seamlessness preview.

VERSION:: 20261219
STATUS:: working
DESCRIPTIONSHORT:: Single-folder image review and ranking browser.
DESCRIPTIONLONG:: PyQt image review tool for browsing a folder with arrow keys, ranking images into numbered subfolders with number keys, and previewing texture seams in a 3x3 tiled mode.
NAMESHORT:: Image Rank
NAMELONG:: Image Review and Rank
"""

#region DOCS
# Workflow: choose an image folder, browse with the left and right arrow keys, press
# 1, 2, or 3 to move the current image into the corresponding numbered rank folder,
# and press T to toggle a 3x3 tiled texture-seamlessness preview.
#endregion

#region IMPORT
import os
from PyQt5.QtWidgets import QApplication, QMainWindow, QLabel, QFileDialog, QHBoxLayout, QWidget
from PyQt5.QtGui import QPixmap, QKeyEvent, QPainter
from PyQt5.QtCore import Qt
import qdarkstyle
#endregion

#region CONST
IMAGE_REVIEW_RANK_VALID_IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.bmp', '.webp')
#endregion

#region RANK
class MainWindow(QMainWindow):
    #region CONFIG
    def __init__(self, parent=None):
        super().__init__(parent)
        self.single_review_tiling_mode_enabled = False
        self.single_review_current_image_index = 0
        self.single_review_image_folder_path = ''
        self.single_review_image_file_names = []
        self.init_ui()

    def init_ui(self):
        self.setWindowTitle("Image Review and Rank --- LEFT RIGHT --- RANK 1 2 3 --- T = TILED MODE")
        self.setGeometry(100, 100, 800, 600)
        self.setStyleSheet("background-color: black;")
        self.single_review_central_widget = QWidget(self)
        self.setCentralWidget(self.single_review_central_widget)
        self.single_review_main_layout = QHBoxLayout(self.single_review_central_widget)
        self.single_review_image_preview_label = QLabel(self)
        self.single_review_tiled_preview_label = QLabel(self)
        self.single_review_main_layout.addWidget(self.single_review_image_preview_label)
        self.single_review_main_layout.addWidget(self.single_review_tiled_preview_label)
        self.single_review_tiled_preview_label.hide()
    #endregion

    #region INPUT
    def keyPressEvent(self, single_review_key_event: QKeyEvent):
        if single_review_key_event.key() in [Qt.Key_Right, Qt.Key_Left, Qt.Key_1, Qt.Key_2, Qt.Key_3, Qt.Key_T] and self.single_review_image_file_names:
            self.handle_key_event(single_review_key_event.key())

    def handle_key_event(self, single_review_pressed_key):
        if single_review_pressed_key == Qt.Key_Right:
            self.cycle_image(1)
        elif single_review_pressed_key == Qt.Key_Left:
            self.cycle_image(-1)
        elif single_review_pressed_key == Qt.Key_T:
            self.toggle_tiling_mode()
        elif single_review_pressed_key == Qt.Key_1:
            self.move_image_to_subfolder(str(1))
        elif single_review_pressed_key == Qt.Key_2:
            self.move_image_to_subfolder(str(2))
        elif single_review_pressed_key == Qt.Key_3:
            self.move_image_to_subfolder(str(3))

    def cycle_image(self, single_review_cycle_direction):
        self.single_review_current_image_index = (self.single_review_current_image_index + single_review_cycle_direction) % len(self.single_review_image_file_names)
        self.show_image()
    #endregion

    #region FILES
    def move_image_to_subfolder(self, single_review_rank_folder_name):
        single_review_rank_folder_path = os.path.join(self.single_review_image_folder_path, '0' + single_review_rank_folder_name)
        os.makedirs(single_review_rank_folder_path, exist_ok=True)
        single_review_current_image_path = os.path.join(self.single_review_image_folder_path, self.single_review_image_file_names[self.single_review_current_image_index])
        single_review_ranked_image_path = os.path.join(single_review_rank_folder_path, self.single_review_image_file_names[self.single_review_current_image_index])
        try:
            os.rename(single_review_current_image_path, single_review_ranked_image_path)
            self.single_review_image_file_names.pop(self.single_review_current_image_index)
            if self.single_review_current_image_index >= len(self.single_review_image_file_names):
                self.single_review_current_image_index = 0
            self.show_image()
        except OSError as single_review_image_move_error:
            print(f"Error moving file: {single_review_image_move_error}")

    def load_images(self, single_review_input_folder_path):
        self.single_review_image_folder_path = single_review_input_folder_path
        self.single_review_image_file_names = [
            single_review_image_file_name for single_review_image_file_name in os.listdir(single_review_input_folder_path)
            if single_review_image_file_name.lower().endswith(IMAGE_REVIEW_RANK_VALID_IMAGE_EXTENSIONS)
        ]
        self.single_review_current_image_index = 0
        self.show_image()
    #endregion

    #region RENDER
    def show_image(self):
        if self.single_review_image_file_names:
            single_review_current_image_path = os.path.join(self.single_review_image_folder_path, self.single_review_image_file_names[self.single_review_current_image_index])
            if os.path.exists(single_review_current_image_path):
                single_review_source_pixmap = QPixmap(single_review_current_image_path)
                if self.single_review_tiling_mode_enabled:
                    self.update_tiled_view()
                single_review_scaled_pixmap = single_review_source_pixmap.scaledToHeight(1024)
                self.single_review_image_preview_label.setPixmap(single_review_scaled_pixmap)
                self.single_review_image_preview_label.setAlignment(Qt.AlignCenter)
            else:
                print(f"Image not found: {single_review_current_image_path}")
        else:
            print("No images to display.")
    #endregion

    #region TILED
    def toggle_tiling_mode(self):
        self.single_review_tiling_mode_enabled = not self.single_review_tiling_mode_enabled
        if self.single_review_tiling_mode_enabled:
            self.single_review_tiled_preview_label.show()
            self.update_tiled_view()
        else:
            self.single_review_tiled_preview_label.hide()
        self.show_image()

    def update_tiled_view(self):
        if not self.single_review_image_file_names:
            return

        single_review_current_image_path = os.path.join(self.single_review_image_folder_path, self.single_review_image_file_names[self.single_review_current_image_index])
        single_review_source_pixmap = QPixmap(single_review_current_image_path)
        single_review_texture_tile_size = single_review_source_pixmap.size() / 3

        single_review_tiled_pixmap = QPixmap(single_review_texture_tile_size.width() * 3, single_review_texture_tile_size.height() * 3)
        single_review_tiled_painter = QPainter(single_review_tiled_pixmap)
        for single_review_tile_row_index in range(3):
            for single_review_tile_column_index in range(3):
                single_review_tiled_painter.drawPixmap(single_review_tile_column_index * single_review_texture_tile_size.width(), single_review_tile_row_index * single_review_texture_tile_size.height(), single_review_texture_tile_size.width(), single_review_texture_tile_size.height(), single_review_source_pixmap)
        single_review_tiled_painter.end()

        self.single_review_tiled_preview_label.setPixmap(single_review_tiled_pixmap)
    #endregion
#endregion

#region MAIN
if __name__ == '__main__':
    single_image_review_app = QApplication([])
    single_image_review_window = MainWindow()
    single_image_review_window.show()
    single_image_review_app.setStyleSheet(qdarkstyle.load_stylesheet_pyqt5())
    single_review_selected_folder_path = QFileDialog.getExistingDirectory(single_image_review_window, "Select Directory")
    if single_review_selected_folder_path:
        single_image_review_window.load_images(single_review_selected_folder_path)
    single_image_review_app.exec_()
#endregion
