"""
IMAGE REVIEW AND RANK PROJECT SCALE
Browse folders of images, move images into ranked folders with mouse clicks
Project scale review and ranking for diffusion projects
Supports animated webp with temp preview 
Set and Save Project settings

VERSION:: 20261219
STATUS:: working
DESCRIPTIONSHORT:: Multi-project image review and ranking browser.
DESCRIPTIONLONG:: PyQt image review tool for browsing category and item project folders, previewing static and animated images, ranking images into numbered subfolders with mouse clicks, lazy-loading animated WebP previews, opening files in Explorer, and saving reusable project settings.
NAMESHORT:: Review Rank
NAMELONG:: Image Review and Rank Multi Project
"""

#region DOCS
# Workflow: choose a project folder, browse category and item folders, then click image
# thumbnails to rank them into numbered subfolders. Left click moves to 01, right click
# moves to 02, and middle click reveals the file in Explorer. Project folder settings
# can be saved and restored by name.
# TODO: if a folder contains vertical-aspect-ratio images, adjust spacing once when the
# folder is loaded rather than dynamically; recalculate when a new folder is selected.
#endregion

#region IMPORT
import os
import sys
import json
import tempfile
import shutil
import subprocess
from PyQt5.QtWidgets import (QApplication, QMainWindow, QLabel, QVBoxLayout,
                             QWidget, QGridLayout, QScrollArea, QPushButton, QHBoxLayout,
                             QLineEdit, QFileDialog, QCheckBox, QFrame, QSizePolicy)
from PyQt5.QtGui import QPixmap, QFontMetrics, QImage, QMovie, QColor
from PyQt5.QtCore import (Qt, QThreadPool, QRunnable, pyqtSignal, QObject,
                          QSize, QEvent, QRect, QPoint, QTimer)
import qdarkstyle
#endregion

#region CONST
IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp')
#endregion

#region WORKER
class WorkerSignals(QObject):
    image_loading_finished = pyqtSignal()
    image_loading_error = pyqtSignal(tuple)
    image_loading_result = pyqtSignal(object)

class ImageLoader(QRunnable):
    """
    ImageLoader handles normal images and animated WebP/WebM.
    For animated images, just flag them; do not create temp files here.
    """
    def __init__(self, image_file_paths, thumbnail_width_px, thumbnail_height_px, animated_preview_temp_dir):
        super().__init__()
        self.image_file_paths = image_file_paths
        self.thumbnail_width_px = thumbnail_width_px
        self.thumbnail_height_px = thumbnail_height_px
        self.animated_preview_temp_dir = animated_preview_temp_dir
        self.signals = WorkerSignals()

    def run(self):
        loaded_image_results = []
        for image_file_path in self.image_file_paths:
            image_file_extension = os.path.splitext(image_file_path)[1].lower()
            if image_file_extension in ('.webp', '.webm'):
                loaded_image_results.append((image_file_path, None, True))  # (orig_path, None, is_animated)
            else:
                # Static image: create a thumbnail
                try:
                    source_image = QImage(image_file_path)
                    if source_image.isNull():
                        continue
                    scaled_thumbnail_image = source_image.scaled(
                        self.thumbnail_width_px,
                        self.thumbnail_height_px,
                        Qt.KeepAspectRatio,
                        Qt.SmoothTransformation
                    )
                    loaded_image_results.append((image_file_path, scaled_thumbnail_image, False))
                except Exception as image_load_error:
                    self.signals.image_loading_error.emit((image_load_error, image_file_path))

        self.signals.image_loading_result.emit(loaded_image_results)
        self.signals.image_loading_finished.emit()

#endregion

#region UI
class MainWindow(QMainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)

        # Settings file path
        self.image_review_settings_file_path = os.path.join(os.path.dirname(__file__), 'image_review_settings.json')
        
        # Basic config
        self.image_review_project_folder_path = os.getcwd()
        self.middle_folder_name = ''
        self.excluded_category_names = []
        self.excluded_item_name_prefix = '00_a'
        self.default_font_size_px = 12
        self.image_thumbnail_width_px = 200
        self.image_thumbnail_height_px = 200
        self.current_category_name = None
        self.current_item_name = None
        self.current_image_folder_path = ''
        self.current_project_settings_name = ''
        self.show_ranked_01_mode = False  # Toggle for showing 01 subfolders

        # Data structures
        self.current_image_file_paths = []
        self.image_thumbnail_labels = []       # holds references to labels that are currently displayed
        self.static_image_pixmap_cache = {}        # For static images: path -> QPixmap
        self.animated_webp_movies = {}        # For animated WebP: path -> QMovie or None
        self.item_buttons_by_name = {}  # ITEM buttons by name
        self.item_image_counts_by_name = {}  # Count images per ITEM
        self.image_loader_threadpool = QThreadPool()

        self.init_ui()

    def init_ui(self):
        self.setWindowTitle("Image Review and Rank --- LEFT CLICK = 1 --- RIGHT CLICK = 2")
        self.setGeometry(100, 100, 1200, 800)
        self.setStyleSheet("background-color: black;")

        self.image_review_central_widget = QWidget(self)
        self.setCentralWidget(self.image_review_central_widget)
        self.image_review_main_layout = QVBoxLayout(self.image_review_central_widget)
        self.image_review_main_layout.setContentsMargins(2, 2, 2, 2)
        self.image_review_main_layout.setSpacing(2)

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
        self.image_review_main_layout.addWidget(self.project_settings_widget)
        self.image_review_main_layout.addWidget(self.saved_projects_container)
        
        # Add a separator line
        settings_panel_separator = QFrame()
        settings_panel_separator.setFrameShape(QFrame.HLine)
        settings_panel_separator.setFrameShadow(QFrame.Sunken)
        settings_panel_separator.setStyleSheet("background-color: #404040; margin: 0;")
        settings_panel_separator.setMaximumHeight(1)
        self.image_review_main_layout.addWidget(settings_panel_separator)

        # Top panel for PROJECT folder selection
        self.project_folder_controls_widget = QWidget()
        self.project_folder_controls_layout = QHBoxLayout(self.project_folder_controls_widget)
        self.project_folder_controls_layout.setContentsMargins(0, 0, 0, 0)
        self.project_folder_controls_layout.setSpacing(2)
        self.project_folder_line_edit = QLineEdit()
        self.project_folder_line_edit.setPlaceholderText("Enter PROJECT folder path")
        self.project_folder_line_edit.setText(self.image_review_project_folder_path)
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
        self.image_review_main_layout.addWidget(self.project_folder_controls_widget)

        # Main horizontal layout for CATEGORY, ITEM, and images
        self.image_review_panels_layout = QHBoxLayout()
        self.image_review_main_layout.addLayout(self.image_review_panels_layout)

        # Left panel (CATEGORY)
        self.category_widget = QWidget()
        self.category_layout = QVBoxLayout()
        self.category_layout.setContentsMargins(0, 0, 0, 0)
        self.category_layout.setSpacing(1)
        self.category_widget.setLayout(self.category_layout)
        self.category_scroll_area = QScrollArea()
        self.category_scroll_area.setWidgetResizable(True)
        self.category_scroll_area.setWidget(self.category_widget)
        self.image_review_panels_layout.addWidget(self.category_scroll_area)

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
        self.image_review_panels_layout.addWidget(self.item_scroll_area)

        self.item_multiplier_line_edit = QLineEdit()
        self.item_multiplier_line_edit.setPlaceholderText("Multiplier (default 1.0)")
        self.item_multiplier_line_edit.setText("1.0")
        self.item_multiplier_line_edit.returnPressed.connect(self.adjust_sizes)
        self.item_layout.addWidget(self.item_multiplier_line_edit)

        # Right panel (images)
        self.image_grid_panel_widget = QWidget()
        self.image_grid_panel_layout = QVBoxLayout()
        self.image_grid_panel_layout.setContentsMargins(0, 0, 0, 0)
        self.image_grid_panel_layout.setSpacing(1)
        self.image_grid_panel_widget.setLayout(self.image_grid_panel_layout)
        self.image_review_panels_layout.addWidget(self.image_grid_panel_widget)

        self.image_grid_scroll_area = QScrollArea(self)
        self.image_grid_scroll_area.setWidgetResizable(True)
        self.image_grid_widget = QWidget()
        self.image_grid_layout = QGridLayout(self.image_grid_widget)
        self.image_grid_scroll_area.setWidget(self.image_grid_widget)
        self.image_grid_panel_layout.addWidget(self.image_grid_scroll_area)

        self.image_multiplier_line_edit = QLineEdit()
        self.image_multiplier_line_edit.setPlaceholderText("Multiplier (default 1.0)")
        self.image_multiplier_line_edit.setText("1.0")
        self.image_multiplier_line_edit.returnPressed.connect(self.adjust_sizes)
        self.image_grid_panel_layout.addWidget(self.image_multiplier_line_edit)

        #region HOVER
        filename_hover_row_layout = QHBoxLayout()
        filename_hover_row_layout.addStretch(1)
        self.filename_hover_label = QLabel("")
        self.filename_hover_label.setStyleSheet("color: #A0A0A0; background: transparent; font-size: 12px;")
        filename_hover_row_layout.addWidget(self.filename_hover_label)
        self.image_grid_panel_layout.addLayout(filename_hover_row_layout)
        #endregion

        # Connect scroll events to trigger lazy loading
        self.image_grid_scroll_area.verticalScrollBar().valueChanged.connect(self.update_visible_movies)
        self.image_grid_scroll_area.horizontalScrollBar().valueChanged.connect(self.update_visible_movies)

        # Load initial CATEGORY buttons
        self.load_categories()

    def _show_status(self, status_message, status_color="red", status_duration_ms=3000):
        status_message_label = QLabel(status_message)
        status_message_label.setStyleSheet(f"color: {status_color};")
        self.image_review_main_layout.addWidget(status_message_label)
        QTimer.singleShot(status_duration_ms, status_message_label.deleteLater)

    def _resolve_item_path(self, item_folder_name=None, include_gen_folder=None):
        """Build path: project folder / current category / [middle folder /] [item folder] [/ gen]."""
        resolved_item_path = os.path.join(self.image_review_project_folder_path, self.current_category_name)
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
        self.image_review_project_folder_path = self.project_folder_line_edit.text()
        if os.path.exists(self.image_review_project_folder_path):
            self.load_categories()
        else:
            self._show_status("The specified PROJECT folder does not exist.")

    def middle_folder_changed(self):
        self.middle_folder_name = self.middle_folder_line_edit.text()
        if self.current_category_name:
            selected_category_path = os.path.join(self.image_review_project_folder_path, self.current_category_name)
            self.load_items(selected_category_path)

    def browse_project_folder(self):
        selected_project_folder_path = QFileDialog.getExistingDirectory(self, "Select PROJECT Directory")
        if selected_project_folder_path:
            self.image_review_project_folder_path = selected_project_folder_path
            self.project_folder_line_edit.setText(self.image_review_project_folder_path)
            self.load_categories()

    def use_gen_folder_toggled(self, gen_folder_checked):
        # Reload items to update image counts and button colors
        if self.current_category_name:
            selected_category_path = os.path.join(self.image_review_project_folder_path, self.current_category_name)
            self.load_items(selected_category_path)
            # If an item is currently selected, reload images
            if self.current_item_name:
                self.load_images(self._resolve_item_path(self.current_item_name, include_gen_folder=False))

    #endregion

    #region LISTS
    def load_categories(self):
        # Clear existing CATEGORY buttons (except the lineEdit)
        for category_layout_index in reversed(range(self.category_layout.count() - 1)):
            category_layout_widget = self.category_layout.itemAt(category_layout_index).widget()
            if category_layout_widget is not None:
                category_layout_widget.deleteLater()

        category_folder_names = [
            category_folder_name for category_folder_name in os.listdir(self.image_review_project_folder_path)
            if os.path.isdir(os.path.join(self.image_review_project_folder_path, category_folder_name))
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
        selected_category_path = os.path.join(self.image_review_project_folder_path, selected_category_name)
        self.load_items(selected_category_path)

    def load_items(self, category_folder_path):
        for item_layout_index in reversed(range(self.item_layout.count() - 1)):
            item_layout_widget = self.item_layout.itemAt(item_layout_index).widget()
            if item_layout_widget is not None:
                item_layout_widget.deleteLater()

        self.item_buttons_by_name.clear()
        self.item_image_counts_by_name.clear()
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

            # Count images
            item_image_folder_path = self._resolve_item_path(item_folder_name)

            if os.path.exists(item_image_folder_path):
                item_image_count = len([
                    image_file_name for image_file_name in os.listdir(item_image_folder_path)
                    if os.path.isfile(os.path.join(item_image_folder_path, image_file_name)) 
                    and image_file_name.lower().endswith(IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS)
                ])
            else:
                item_image_count = 0

            self.item_image_counts_by_name[item_folder_name] = item_image_count

        self.adjust_sizes()

    def item_button_clicked(self):
        clicked_item_button = self.sender()
        selected_item_name = clicked_item_button.text()
        self.current_item_name = selected_item_name
        self.load_images(self._resolve_item_path(selected_item_name, include_gen_folder=False))

    #endregion

    #region OPEN
    def open_current_folder(self):
        """
        Opens file explorer to the current folder being viewed.
        """
        if not self.current_image_folder_path or not os.path.exists(self.current_image_folder_path):
            self._show_status("No folder is currently being viewed", status_color="orange")
            return
        
        try:
            # Windows: Use explorer.exe to open the folder
            subprocess.run(['explorer', os.path.normpath(self.current_image_folder_path)])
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
        
        # Reload current images if an item is selected
        if self.current_item_name and self.current_category_name:
            self.load_images(self._resolve_item_path(self.current_item_name, include_gen_folder=False))

    #endregion

    #region DISPLAY
    def load_images(self, item_base_path):
        # Determine base path based on gen folder checkbox
        if self.use_gen_folder_checkbox.isChecked():
            resolved_image_folder_path = os.path.join(item_base_path, 'gen')
            if not os.path.exists(resolved_image_folder_path):
                self._show_status(f"'gen' folder not found in {item_base_path}")
                return
        else:
            resolved_image_folder_path = item_base_path
        
        # If in 01 mode, look for 01 subfolder
        if self.show_ranked_01_mode:
            ranked_01_subfolder_path = os.path.join(resolved_image_folder_path, '01')
            if os.path.exists(ranked_01_subfolder_path):
                resolved_image_folder_path = ranked_01_subfolder_path
            else:
                # Show message that 01 folder doesn't exist
                self._show_status(f"'01' subfolder not found in {resolved_image_folder_path}", status_color="orange")

        self.current_image_folder_path = resolved_image_folder_path
        self.current_image_file_paths = [
            os.path.join(self.current_image_folder_path, image_file_name)
            for image_file_name in os.listdir(resolved_image_folder_path)
            if image_file_name.lower().endswith(IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS) and os.path.isfile(os.path.join(resolved_image_folder_path, image_file_name))
        ]
        self.display_images_async()

    def display_images_async(self):
        # Clear existing labels
        for grid_layout_index in reversed(range(self.image_grid_layout.count())):
            grid_layout_widget = self.image_grid_layout.itemAt(grid_layout_index).widget()
            if grid_layout_widget is not None:
                grid_layout_widget.deleteLater()

        self.image_thumbnail_labels = []
        self.static_image_pixmap_cache.clear()
        self.animated_webp_movies.clear()
        self.animated_temp_file_map = {}  # orig_path -> temp_path

        # Create/ensure temp dir exists (always use system temp, never project folder)
        animated_preview_temp_dir = os.path.join(tempfile.gettempdir(), 'image_review_temp_anim')
        os.makedirs(animated_preview_temp_dir, exist_ok=True)
        self.animated_preview_temp_dir_path = animated_preview_temp_dir

        # Start asynchronous load
        image_loader_worker = ImageLoader(self.current_image_file_paths, self.image_thumbnail_width_px, self.image_thumbnail_height_px, animated_preview_temp_dir)
        image_loader_worker.signals.image_loading_result.connect(self.on_images_loaded)
        self.image_loader_threadpool.start(image_loader_worker)

    def on_images_loaded(self, loaded_image_results):
        """
        loaded_image_results: list of (orig_path, thumbnail_or_animation_data, is_animated)
        For animated: (orig_path, temp_path, True)
        For static: (orig_path, thumbnail, False)
        """
        image_grid_column_count = max(1, self.image_grid_scroll_area.width() // (self.image_thumbnail_width_px + 20))

        for image_grid_index, (image_file_path, thumbnail_or_animation_data, is_animated_image) in enumerate(loaded_image_results):
            image_thumbnail_label = QLabel()
            image_thumbnail_label.setAlignment(Qt.AlignCenter)
            image_thumbnail_label.setObjectName(image_file_path)

            if is_animated_image:
                # We'll lazy-load the QMovie upon visibility
                self.animated_webp_movies[image_file_path] = None
                self.animated_temp_file_map[image_file_path] = None  # temp path will be set on demand
                # Placeholder gray
                animated_placeholder_image = QImage(self.image_thumbnail_width_px, self.image_thumbnail_height_px, QImage.Format_ARGB32)
                animated_placeholder_image.fill(QColor("darkGray"))
                image_thumbnail_label.setPixmap(QPixmap.fromImage(animated_placeholder_image))
            else:
                # Static image
                static_thumbnail_pixmap = QPixmap.fromImage(thumbnail_or_animation_data)
                image_thumbnail_label.setPixmap(static_thumbnail_pixmap)
                self.static_image_pixmap_cache[image_file_path] = static_thumbnail_pixmap

            self.image_grid_layout.addWidget(image_thumbnail_label, image_grid_index // image_grid_column_count, image_grid_index % image_grid_column_count)
            self.image_thumbnail_labels.append(image_thumbnail_label)

        # Event filter for clicks and mouse movement
        self.image_grid_widget.installEventFilter(self)
        self.image_grid_widget.setMouseTracking(True)
        for image_thumbnail_label in self.image_thumbnail_labels:
            image_thumbnail_label.setMouseTracking(True)

        # Update to start playing any visible animated images
        self.update_visible_movies()

    #endregion

    #region WEBP
    def update_visible_movies(self):
        """
        Called on scroll/resize. Start WebP animations that are visible, stop if out of view.
        """
        if not self.image_thumbnail_labels:
            return

        scroll_viewport = self.image_grid_scroll_area.viewport()
        visible_viewport_rect = scroll_viewport.rect()

        # We'll iterate over a copy of image_labels in case we remove from it
        for image_thumbnail_label in list(self.image_thumbnail_labels):
            # If label is already removed or invalid, skip
            if not image_thumbnail_label:
                continue

            # Check if label is valid (not deleted)
            try:
                image_label_position = image_thumbnail_label.mapTo(scroll_viewport, QPoint(0, 0))
            except RuntimeError:
                # Label is deleted
                if image_thumbnail_label in self.image_thumbnail_labels:
                    self.image_thumbnail_labels.remove(image_thumbnail_label)
                continue

            image_label_rect = QRect(image_label_position, image_thumbnail_label.size())

            if visible_viewport_rect.intersects(image_label_rect):
                self.ensure_webp_movie_started(image_thumbnail_label)
            else:
                self.stop_webp_movie(image_thumbnail_label)

    def ensure_webp_movie_started(self, image_thumbnail_label):
        """
        If label is for an animated image and we haven't started a QMovie yet, do so.
        Create temp file and QMovie only when needed.
        """
        image_file_path = image_thumbnail_label.objectName()
        if image_file_path not in self.animated_webp_movies:
            return  # not animated
        animated_temp_image_path = self.animated_temp_file_map.get(image_file_path)
        if animated_temp_image_path is None or not os.path.exists(animated_temp_image_path):
            # Create temp file for this image
            animated_image_file_name = os.path.basename(image_file_path)
            animated_preview_temp_dir = getattr(self, 'animated_preview_temp_dir_path', tempfile.gettempdir())
            animated_temp_image_path = os.path.join(animated_preview_temp_dir, animated_image_file_name)
            try:
                shutil.copy2(image_file_path, animated_temp_image_path)
            except Exception as animated_temp_copy_error:
                print(f"[ERROR] Could not create temp file for {image_file_path}: {animated_temp_copy_error}")
                return
            self.animated_temp_file_map[image_file_path] = animated_temp_image_path
        # Now temp_path exists
        if self.animated_webp_movies[image_file_path] is None:
            webp_movie = QMovie(animated_temp_image_path)
            if not webp_movie.isValid():
                return
            # Jump to frame 0 to measure original dimension
            webp_movie.jumpToFrame(0)
            webp_first_frame = webp_movie.currentImage()
            if not webp_first_frame.isNull():
                original_frame_width_px = webp_first_frame.width()
                original_frame_height_px = webp_first_frame.height()
                if original_frame_width_px and original_frame_height_px:
                    movie_scale_ratio = min(self.image_thumbnail_width_px / original_frame_width_px, self.image_thumbnail_height_px / original_frame_height_px)
                    scaled_movie_width_px = int(original_frame_width_px * movie_scale_ratio)
                    scaled_movie_height_px = int(original_frame_height_px * movie_scale_ratio)
                    webp_movie.setScaledSize(QSize(scaled_movie_width_px, scaled_movie_height_px))
            webp_movie.setProperty("loopCount", 0)
            self.animated_webp_movies[image_file_path] = webp_movie
            image_thumbnail_label.setMovie(webp_movie)
            webp_movie.start()
        else:
            # If movie exists but is not playing, start it
            webp_movie = self.animated_webp_movies[image_file_path]
            if image_thumbnail_label.movie() != webp_movie:
                image_thumbnail_label.setMovie(webp_movie)
            if webp_movie.state() != QMovie.Running:
                webp_movie.start()

    def stop_webp_movie(self, image_thumbnail_label):
        """
        Stop the movie if it's playing and detach from label.
        Also delete the temp file if present.
        """
        image_file_path = image_thumbnail_label.objectName()
        if image_file_path in self.animated_webp_movies:
            webp_movie = self.animated_webp_movies[image_file_path]
            if webp_movie:
                webp_movie.stop()
                image_thumbnail_label.setMovie(None)
                webp_movie.deleteLater()
                self.animated_webp_movies[image_file_path] = None
            # Remove temp file if exists
            animated_temp_image_path = self.animated_temp_file_map.get(image_file_path)
            if animated_temp_image_path and os.path.exists(animated_temp_image_path):
                try:
                    os.remove(animated_temp_image_path)
                except Exception:
                    pass
            self.animated_temp_file_map[image_file_path] = None

    #endregion

    #region EVENTS
    def eventFilter(self, event_source, filter_event):
        if filter_event.type() == QEvent.MouseButtonPress:
            if filter_event.button() in (Qt.LeftButton, Qt.RightButton, Qt.MiddleButton):
                mouse_event_position = filter_event.pos()
                event_child_widget = event_source.childAt(mouse_event_position)
                if isinstance(event_child_widget, QLabel):
                    image_file_path = event_child_widget.objectName()
                    if filter_event.button() == Qt.LeftButton:
                        self.move_image_to_subfolder(image_file_path, '01')
                    elif filter_event.button() == Qt.RightButton:
                        self.move_image_to_subfolder(image_file_path, '02')
                    elif filter_event.button() == Qt.MiddleButton:
                        self.reveal_in_explorer(image_file_path)
                    return True
        elif filter_event.type() == QEvent.MouseMove:
            # Mouse move: update filename label
            mouse_event_position = filter_event.pos()
            event_child_widget = event_source.childAt(mouse_event_position)
            if isinstance(event_child_widget, QLabel):
                image_file_path = event_child_widget.objectName()
                image_file_name = os.path.basename(image_file_path)
                self.filename_hover_label.setText(image_file_name)
            else:
                self.filename_hover_label.setText("")
        elif filter_event.type() == QEvent.Leave:
            # Mouse left the grid area
            self.filename_hover_label.setText("")
        return super().eventFilter(event_source, filter_event)

    def move_image_to_subfolder(self, image_file_path, rank_subfolder_name):
        """
        Unload QMovie and delete temp file before moving to avoid file-in-use errors.
        Also remove the label from self.image_thumbnail_labels so we don't reference a deleted label.
        """
        # 1) Stop/unload if it's animated
        if image_file_path in self.animated_webp_movies:
            webp_movie = self.animated_webp_movies[image_file_path]
            if webp_movie:
                webp_movie.stop()
            # Detach from label
            image_thumbnail_label = self.find_label_by_path(image_file_path)
            if image_thumbnail_label and image_thumbnail_label.movie() == webp_movie:
                image_thumbnail_label.setMovie(None)
            if webp_movie:
                webp_movie.deleteLater()
            self.animated_webp_movies[image_file_path] = None
        # Remove temp file if exists
        animated_temp_image_path = self.animated_temp_file_map.get(image_file_path)
        if animated_temp_image_path and os.path.exists(animated_temp_image_path):
            try:
                os.remove(animated_temp_image_path)
            except Exception:
                pass
        if image_file_path in self.animated_temp_file_map:
            del self.animated_temp_file_map[image_file_path]

        # Force Qt to release file handles
        QApplication.processEvents()

        # 2) Move (rename) the file
        rank_subfolder_path = os.path.join(os.path.dirname(image_file_path), rank_subfolder_name)
        os.makedirs(rank_subfolder_path, exist_ok=True)
        image_file_name = os.path.basename(image_file_path)
        moved_image_path = os.path.join(rank_subfolder_path, image_file_name)

        try:
            shutil.move(image_file_path, moved_image_path)
            self.current_image_file_paths.remove(image_file_path)

            # 3) Remove the label from the grid layout **and** from self.image_thumbnail_labels
            for grid_layout_index in range(self.image_grid_layout.count()):
                grid_image_widget = self.image_grid_layout.itemAt(grid_layout_index).widget()
                if grid_image_widget and grid_image_widget.objectName() == image_file_path:
                    if grid_image_widget in self.image_thumbnail_labels:
                        self.image_thumbnail_labels.remove(grid_image_widget)
                    grid_image_widget.deleteLater()
                    break

            # Update the ITEM button color
            self.update_item_button_color(self.current_item_name)


        except OSError as file_move_error:
            print(f"Error moving file: {file_move_error}")

    def find_label_by_path(self, image_file_path):
        for image_thumbnail_label in self.image_thumbnail_labels:
            if image_thumbnail_label.objectName() == image_file_path:
                return image_thumbnail_label
        return None

    def reveal_in_explorer(self, image_file_path):
        """
        Opens file explorer and selects the specified file.
        Works on Windows using explorer.exe /select.
        """
        if not os.path.exists(image_file_path):
            print(f"File not found: {image_file_path}")
            return
        
        try:
            # Windows: Use explorer.exe with /select to highlight the file
            subprocess.run(['explorer', '/select,', os.path.normpath(image_file_path)])
        except Exception as explorer_open_error:
            print(f"Error revealing file in explorer: {explorer_open_error}")

    #endregion

    #region COLORS
    def update_item_button_color(self, item_folder_name):
        item_button = self.item_buttons_by_name.get(item_folder_name)
        if item_button:
            item_image_folder_path = self._resolve_item_path(item_folder_name)

            if os.path.exists(item_image_folder_path):
                item_image_count = len([
                    image_file_name for image_file_name in os.listdir(item_image_folder_path)
                    if os.path.isfile(os.path.join(item_image_folder_path, image_file_name))
                    and image_file_name.lower().endswith(IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS)
                ])
            else:
                item_image_count = 0

            self.item_image_counts_by_name[item_folder_name] = item_image_count
            item_font_size_px = int(self.default_font_size_px * self.get_multiplier(self.item_multiplier_line_edit))
            self.set_item_button_style(item_button, item_image_count, item_font_size_px)

    def set_item_button_style(self, item_button, item_image_count, item_font_size_px):
        if item_image_count == 0:
            item_button_color = '#404040'  # dark grey instead of red
        elif item_image_count == 1:
            item_button_color = '#4287f5'  # blue for exactly 1 image
        elif item_image_count <= 5:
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
        image_size_multiplier = self.get_multiplier(self.image_multiplier_line_edit)

        category_font_size_px = int(self.default_font_size_px * category_font_multiplier)
        item_font_size_px = int(self.default_font_size_px * item_font_multiplier)

        self.image_thumbnail_width_px = int(200 * image_size_multiplier)
        self.image_thumbnail_height_px = int(200 * image_size_multiplier)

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
            item_image_count = self.item_image_counts_by_name.get(item_folder_name, 0)
            self.set_item_button_style(item_button, item_image_count, item_font_size_px)
            panel_button_font = item_button.font()
            panel_button_font_metrics = QFontMetrics(panel_button_font)
            panel_button_text_width_px = panel_button_font_metrics.horizontalAdvance(item_button.text())
            max_item_text_width_px = max(max_item_text_width_px, panel_button_text_width_px)

        # Set widths for panels
        panel_width_padding_px = 40
        self.category_scroll_area.setFixedWidth(max_category_text_width_px + panel_width_padding_px)
        self.item_scroll_area.setFixedWidth(max_item_text_width_px + panel_width_padding_px)

        # If images are loaded, re-display them (thumbnails)
        if self.current_image_file_paths:
            self.display_images_async()

    def get_multiplier(self, multiplier_line_edit):
        try:
            return float(multiplier_line_edit.text())
        except ValueError:
            return 1.0

    def resizeEvent(self, resize_event):
        super().resizeEvent(resize_event)
        if not hasattr(self, '_resize_timer'):
            self._resize_timer = QTimer()
            self._resize_timer.setSingleShot(True)
            self._resize_timer.timeout.connect(self._do_resize)
        self._resize_timer.start(200)  # 200ms debounce

    def _do_resize(self):
        self.adjust_sizes()
        self.update_visible_movies()

    #endregion

    #region SETTINGS
    def save_current_settings(self):
        project_settings_name = self.project_settings_name_input.text().strip()
        if not project_settings_name:
            self._show_status("Please enter a project name")
            return

        project_settings_mapping = {
            'project_folder': self.image_review_project_folder_path,
            'middle_folder': self.middle_folder_name,
            'image_width': self.image_thumbnail_width_px,
            'image_height': self.image_thumbnail_height_px,
            'category_multiplier': self.category_multiplier_line_edit.text(),
            'item_multiplier': self.item_multiplier_line_edit.text(),
            'image_multiplier': self.image_multiplier_line_edit.text(),
            'use_gen_folder': self.use_gen_folder_checkbox.isChecked()
        }

        try:
            # Load existing settings
            if os.path.exists(self.image_review_settings_file_path):
                with open(self.image_review_settings_file_path, 'r', encoding='utf-8') as settings_file_handle:
                    all_project_settings = json.load(settings_file_handle)
            else:
                all_project_settings = {}

            # Update with new settings
            all_project_settings[project_settings_name] = project_settings_mapping

            # Save back to file
            with open(self.image_review_settings_file_path, 'w', encoding='utf-8') as settings_file_handle:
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
            if os.path.exists(self.image_review_settings_file_path):
                with open(self.image_review_settings_file_path, 'r', encoding='utf-8') as settings_file_handle:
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
            with open(self.image_review_settings_file_path, 'r', encoding='utf-8') as settings_file_handle:
                all_project_settings = json.load(settings_file_handle)
            
            if project_settings_name in all_project_settings:
                project_settings_mapping = all_project_settings[project_settings_name]
                
                # Apply settings
                self.image_review_project_folder_path = project_settings_mapping['project_folder']
                self.middle_folder_name = project_settings_mapping['middle_folder']
                self.image_thumbnail_width_px = project_settings_mapping['image_width']
                self.image_thumbnail_height_px = project_settings_mapping['image_height']
                
                # Update UI elements
                self.project_folder_line_edit.setText(self.image_review_project_folder_path)
                self.middle_folder_line_edit.setText(self.middle_folder_name)
                self.category_multiplier_line_edit.setText(project_settings_mapping['category_multiplier'])
                self.item_multiplier_line_edit.setText(project_settings_mapping['item_multiplier'])
                self.image_multiplier_line_edit.setText(project_settings_mapping['image_multiplier'])
                self.use_gen_folder_checkbox.setChecked(project_settings_mapping['use_gen_folder'])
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
    image_review_app = QApplication(sys.argv)
    image_review_app.setStyleSheet(qdarkstyle.load_stylesheet_pyqt5())
    image_review_window = MainWindow()
    image_review_window.show()
    image_review_app.exec_()
#endregion
