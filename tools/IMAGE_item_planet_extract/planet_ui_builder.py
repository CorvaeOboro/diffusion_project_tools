"""
 PLANET UI BUILDER
 UI construction mixin for ItemPlanetExtractUI.

 Extracted from image_ITEM_planet_extract.py. This mixin provides all UI
 building methods: _init_ui, _build_control_panel, _build_preview_panel,
 _build_items_panel, _build_status_bar, _init_menu, _check_dependencies.

 The main class inherits from this mixin; all methods use `self` as normal.

VERSION::20260808
"""

#region IMPORTS
# Qt widget, key sequence, and core imports
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QLabel, QLineEdit,
    QPushButton, QSpinBox, QCheckBox, QComboBox, QScrollArea, QSplitter,
    QFrame, QAction, QShortcut,
)
from PyQt5.QtGui import QKeySequence
from PyQt5.QtCore import Qt
#endregion


class PlanetUIBuilderMixin:
    """Mixin providing all UI building methods for the planet extraction tool."""

    #region UI_INIT
    # Top-level UI initialization and dependency check

    def _init_ui(self):
        """Initialize the main UI layout."""
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(10, 10, 10, 10)
        
        # Top control panel
        self._build_control_panel(main_layout)
        
        # Main content splitter
        splitter = QSplitter(Qt.Horizontal)
        main_layout.addWidget(splitter, 1)
        
        # Left panel - Image preview with detection overlay
        self._build_preview_panel(splitter)
        
        # Right panel - Detected items list
        self._build_items_panel(splitter)
        
        splitter.setSizes([700, 500])
        
        # Status bar
        self._build_status_bar(main_layout)
        
        # Menu
        self._init_menu()

#endregion
    def _build_control_panel(self, parent_layout):
#region UI_CTRL
# Control panel: paths, detection settings, output options, action buttons
        """Build the top control panel."""
        control_group = QGroupBox("Controls")
        control_layout = QVBoxLayout(control_group)
        
        # Row 1: Paths
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Output Folder:"))
        self.output_folder_edit = QLineEdit()
        self.output_folder_edit.setStyleSheet(f"background-color: black; color: white;")
        row1.addWidget(self.output_folder_edit, 1)
        
        browse_btn = QPushButton("Browse")
        browse_btn.setStyleSheet(f"background-color: {COLOR_BLUE}; color: white;")
        browse_btn.clicked.connect(self._browse_output_folder)
        row1.addWidget(browse_btn)
        control_layout.addLayout(row1)
        
        # Row 2: Detection settings for circles
        row2 = QHBoxLayout()
        
        row2.addWidget(QLabel("Detection:"))
        self.detection_combo = QComboBox()
        self.detection_combo.addItems(["Circle (Hough)", "Contour (Auto)", "Grid Split"])
        self.detection_combo.setFixedWidth(120)
        row2.addWidget(self.detection_combo)
        
        row2.addWidget(QLabel("Threshold:"))
        self.threshold_spin = QSpinBox()
        self.threshold_spin.setRange(1, 255)
        self.threshold_spin.setValue(60)  # Lower threshold for dark backgrounds
        self.threshold_spin.setFixedWidth(60)
        row2.addWidget(self.threshold_spin)
        
        row2.addWidget(QLabel("Min Radius:"))
        self.min_radius_spin = QSpinBox()
        self.min_radius_spin.setRange(10, 99999)
        # Default 30: benchmark hypersweep winner on synthetic dataset
        # (F1=0.539 vs 0.414 at min_radius=50). See benchmark_hough_sweep.md.
        self.min_radius_spin.setValue(30)
        self.min_radius_spin.setFixedWidth(60)
        row2.addWidget(self.min_radius_spin)
        
        # MAX planets cap + profile switch.
        # 0 = unlimited (default sweep). 1 = "single big planet" profile that
        # uses stricter params, a higher min-radius floor, and keeps only the
        # single highest-scoring circle. 2-3 = "few planets" profile.
        # >=4 = default sweep. Locked planets always count against the cap.
        row2.addWidget(QLabel("Max:"))
        self.max_planets_spin = QSpinBox()
        self.max_planets_spin.setRange(0, 999)
        self.max_planets_spin.setValue(0)
        self.max_planets_spin.setFixedWidth(60)
        self.max_planets_spin.setToolTip(
            "Max planets to detect. 0 = unlimited.\n"
            "1 picks a single-big-planet profile (stricter, larger min radius).\n"
            "2-3 picks a few-planets profile.\n"
            "Locked planets count against the cap."
        )
        row2.addWidget(self.max_planets_spin)
        
        row2.addWidget(QLabel("Grid Rows:"))
        self.grid_rows_spin = QSpinBox()
        self.grid_rows_spin.setRange(1, 10)
        self.grid_rows_spin.setValue(2)
        self.grid_rows_spin.setFixedWidth(50)
        row2.addWidget(self.grid_rows_spin)
        
        row2.addWidget(QLabel("Cols:"))
        self.grid_cols_spin = QSpinBox()
        self.grid_cols_spin.setRange(1, 10)
        self.grid_cols_spin.setValue(3)
        self.grid_cols_spin.setFixedWidth(50)
        row2.addWidget(self.grid_cols_spin)
        
        row2.addStretch()
        control_layout.addLayout(row2)
        
        # Row 2b: Output settings
        row2b = QHBoxLayout()
        
        row2b.addWidget(QLabel("Padding %:"))
        self.padding_spin = QSpinBox()
        self.padding_spin.setRange(0, 50)
        self.padding_spin.setValue(20)
        self.padding_spin.setFixedWidth(50)
        self.padding_spin.valueChanged.connect(self._on_padding_changed)
        row2b.addWidget(self.padding_spin)
        
        self.circular_mask_check = QCheckBox("Circular Mask")
        self.circular_mask_check.setChecked(True)
        self.circular_mask_check.setToolTip("Apply circular mask to output (recommended for planets)")
        row2b.addWidget(self.circular_mask_check)
        
        self.edge_gradient_check = QCheckBox("Edge Gradient")
        self.edge_gradient_check.setChecked(True)
        self.edge_gradient_check.setToolTip("Add black gradient edge fading inward")
        row2b.addWidget(self.edge_gradient_check)
        
        row2b.addWidget(QLabel("px:"))
        self.edge_gradient_spin = QSpinBox()
        self.edge_gradient_spin.setRange(1, 20)
        self.edge_gradient_spin.setValue(6)
        self.edge_gradient_spin.setFixedWidth(40)
        self.edge_gradient_spin.setToolTip("Edge gradient falloff in pixels")
        row2b.addWidget(self.edge_gradient_spin)
        
        self.feather_edge_check = QCheckBox("Feather Edge")
        self.feather_edge_check.setChecked(False)
        self.feather_edge_check.setToolTip("Soft feathered edge on circular mask")
        row2b.addWidget(self.feather_edge_check)
        
        row2b.addWidget(QLabel("Feather px:"))
        self.feather_spin = QSpinBox()
        self.feather_spin.setRange(0, 50)
        self.feather_spin.setValue(3)
        self.feather_spin.setFixedWidth(50)
        self.feather_spin.setToolTip("Feather radius in pixels")
        row2b.addWidget(self.feather_spin)
        
        row2b.addStretch()
        control_layout.addLayout(row2b)
        
        # Row 3: Naming and OCR
        row3 = QHBoxLayout()
        
        row3.addWidget(QLabel("Prefix:"))
        self.prefix_edit = QLineEdit()
        self.prefix_edit.setPlaceholderText("(uses filename)")
        self.prefix_edit.setFixedWidth(140)
        self.prefix_edit.setStyleSheet("background-color: black; color: white;")
        row3.addWidget(self.prefix_edit)
        
        row3.addWidget(QLabel("Suffix:"))
        self.suffix_edit = QLineEdit()
        self.suffix_edit.setFixedWidth(100)
        self.suffix_edit.setStyleSheet("background-color: black; color: white;")
        row3.addWidget(self.suffix_edit)
        
        row3.addWidget(QLabel("Theme:"))
        self.theme_edit = QLineEdit()
        self.theme_edit.setFixedWidth(150)
        self.theme_edit.setStyleSheet("background-color: black; color: white;")
        row3.addWidget(self.theme_edit)
        
        self.use_ocr_check = QCheckBox("Use OCR")
        self.use_ocr_check.setChecked(True)
        row3.addWidget(self.use_ocr_check)
        
        row3.addWidget(QLabel("OCR:"))
        self.ocr_combo = QComboBox()
        self.ocr_combo.addItems(["tesseract", "easyocr"])
        self.ocr_combo.setFixedWidth(100)
        row3.addWidget(self.ocr_combo)
        
        self.debug_check = QCheckBox("Debug")
        row3.addWidget(self.debug_check)
        
        row3.addStretch()
        control_layout.addLayout(row3)
        
        # Row 4: Action buttons
        row4 = QHBoxLayout()
        
        detect_btn = QPushButton("Detect Planets")
        detect_btn.setStyleSheet(f"background-color: {COLOR_PURPLE}; color: white;")
        detect_btn.clicked.connect(self._detect_items)
        row4.addWidget(detect_btn)
        
        ocr_btn = QPushButton("Run OCR")
        ocr_btn.setStyleSheet(f"background-color: {COLOR_PURPLE}; color: white;")
        ocr_btn.clicked.connect(self._run_ocr)
        row4.addWidget(ocr_btn)
        
        auto_btn = QPushButton("Auto Extract")
        auto_btn.setStyleSheet(f"background-color: {COLOR_PURPLE}; color: white;")
        auto_btn.clicked.connect(self._auto_extract)
        row4.addWidget(auto_btn)
        
        lock_all_btn = QPushButton("LOCK ALL")
        lock_all_btn.setStyleSheet(f"background-color: #226666; color: cyan; font-weight: bold;")
        lock_all_btn.setToolTip("Lock all detected planets - they will persist across re-detection")
        lock_all_btn.clicked.connect(self._lock_all_detections)
        row4.addWidget(lock_all_btn)
        
        # Selection-scoped buttons: act on the last planet the user interacted with
        # via middle-click / middle-drag / wheel.
        remove_sel_btn = QPushButton("Remove Selected")
        remove_sel_btn.setStyleSheet("background-color: #663322; color: white;")
        remove_sel_btn.setToolTip(
            "Remove the currently selected planet (last middle-clicked / wheel-scrolled)."
        )
        remove_sel_btn.clicked.connect(self._remove_selected_planet)
        row4.addWidget(remove_sel_btn)
        
        finetune_btn = QPushButton("Fine-Tune Selected")
        finetune_btn.setStyleSheet("background-color: #333366; color: white;")
        finetune_btn.setToolTip(
            "Open a dialog to edit center-x / center-y / radius of the selected planet."
        )
        finetune_btn.clicked.connect(self._fine_tune_selected_planet)
        row4.addWidget(finetune_btn)
        
        quick_btn = QPushButton("Quick Solve")
        quick_btn.setStyleSheet(f"background-color: {COLOR_BLUE}; color: white; font-weight: bold;")
        quick_btn.setToolTip("Auto-detect single planet filling most of the image")
        quick_btn.clicked.connect(self._quick_solve)
        row4.addWidget(quick_btn)
        
        export_btn = QPushButton("Export Planets")
        export_btn.setStyleSheet(f"background-color: {COLOR_GREEN}; color: white;")
        export_btn.clicked.connect(self._export_items)
        row4.addWidget(export_btn)
        
        completed_btn = QPushButton("Completed")
        completed_btn.setStyleSheet(f"background-color: {COLOR_GREEN}; color: white; font-weight: bold;")
        completed_btn.setToolTip("Move input image and data to 'completed' subfolder and clear canvas")
        completed_btn.clicked.connect(self._mark_completed)
        row4.addWidget(completed_btn)
        
        clear_btn = QPushButton("Clear")
        clear_btn.setStyleSheet(f"background-color: {COLOR_ORANGE}; color: white;")
        clear_btn.clicked.connect(self._clear_all)
        row4.addWidget(clear_btn)
        
        row4.addStretch()
        control_layout.addLayout(row4)
        
        parent_layout.addWidget(control_group)

#endregion
    def _build_preview_panel(self, splitter):
#region UI_PREVIEW
# Preview panel: clickable canvas, scroll area, info label
        """Build the left preview panel."""
        preview_group = QGroupBox("Source Image - Drag Drop Image Here")
        preview_layout = QVBoxLayout(preview_group)
        
        # Image label - make it clickable
        self.preview_label = ClickableLabel(self)
        self.preview_label.setAlignment(Qt.AlignCenter)
        self.preview_label.setMinimumSize(400, 400)
        self.preview_label.setStyleSheet(f"background-color: {COLOR_BG}; border: 2px dashed #444;")
        self.preview_label.setText("<font size=5 color=white>DRAG DROP IMAGE</font>")
        self.preview_label.left_clicked.connect(self._on_preview_left_click)
        self.preview_label.right_clicked.connect(self._on_preview_right_click)
        # Left drag traces the rim of the currently-selected planet
        self.preview_label.left_pressed.connect(self._on_preview_left_press)
        self.preview_label.left_dragged.connect(self._on_preview_left_drag)
        self.preview_label.left_released.connect(self._on_preview_left_release)
        # Middle-button + wheel drive known-planet editing
        self.preview_label.middle_pressed.connect(self._on_preview_middle_press)
        self.preview_label.middle_released.connect(self._on_preview_middle_release)
        self.preview_label.middle_dragged.connect(self._on_preview_middle_drag)
        self.preview_label.wheel_scrolled.connect(self._on_preview_wheel)
        
        # Keyboard shortcut: C clears boundary trace points on the selected
        # planet so the user can re-trace without deleting the planet itself.
        clear_trace_sc = QShortcut(QKeySequence("C"), self)
        clear_trace_sc.activated.connect(self._clear_selected_boundary_points)
        
        scroll = QScrollArea()
        scroll.setWidget(self.preview_label)
        scroll.setWidgetResizable(True)
        preview_layout.addWidget(scroll)
        
        # Info label
        self.info_label = QLabel("No image loaded")
        self.info_label.setStyleSheet(f"color: {COLOR_TEXT};")
        preview_layout.addWidget(self.info_label)
        
        splitter.addWidget(preview_group)

#endregion
    def _build_items_panel(self, splitter):
#region UI_ITEMS
# Items panel: two-column layout for circle-only and with-background
        """Build the right items panel with two columns for extraction types."""
        items_group = QGroupBox("Detected Planets")
        main_items_layout = QVBoxLayout(items_group)
        
        # Two column layout for Circle Only vs With Background
        columns_layout = QHBoxLayout()
        
        # Left column: Circle Only (transparent background)
        circle_group = QGroupBox("Circle Only (Transparent)")
        circle_layout = QVBoxLayout(circle_group)
        
        # Remove All button for circle column
        remove_circle_btn = QPushButton("Remove All Circle")
        remove_circle_btn.setStyleSheet(f"background-color: #662222; color: white;")
        remove_circle_btn.clicked.connect(self._remove_all_circle)
        circle_layout.addWidget(remove_circle_btn)
        
        self.circle_scroll = QScrollArea()
        self.circle_scroll.setWidgetResizable(True)
        self.circle_container = QWidget()
        self.circle_items_layout = QVBoxLayout(self.circle_container)
        self.circle_items_layout.setAlignment(Qt.AlignTop)
        self.circle_scroll.setWidget(self.circle_container)
        circle_layout.addWidget(self.circle_scroll)
        
        columns_layout.addWidget(circle_group)
        
        # Right column: With Background (preserves stars/rings/nebula)
        bg_group = QGroupBox("With Background (Stars/Rings)")
        bg_layout = QVBoxLayout(bg_group)
        
        # Remove All button for background column
        remove_bg_btn = QPushButton("Remove All Background")
        remove_bg_btn.setStyleSheet(f"background-color: #662222; color: white;")
        remove_bg_btn.clicked.connect(self._remove_all_background)
        bg_layout.addWidget(remove_bg_btn)
        
        self.bg_scroll = QScrollArea()
        self.bg_scroll.setWidgetResizable(True)
        self.bg_container = QWidget()
        self.bg_items_layout = QVBoxLayout(self.bg_container)
        self.bg_items_layout.setAlignment(Qt.AlignTop)
        self.bg_scroll.setWidget(self.bg_container)
        bg_layout.addWidget(self.bg_scroll)
        
        columns_layout.addWidget(bg_group)
        
        main_items_layout.addLayout(columns_layout)
        splitter.addWidget(items_group)

#endregion
    def _build_status_bar(self, parent_layout):
#region UI_STATUS
# Status bar and menu bar initialization
        """Build the status bar."""
        status_layout = QHBoxLayout()
        self.status_label = QLabel("Ready")
        self.status_label.setStyleSheet(f"color: {COLOR_TEXT};")
        status_layout.addWidget(self.status_label)
        
        status_layout.addStretch()
        
        self.dep_label = QLabel("")
        self.dep_label.setStyleSheet("color: #888;")
        status_layout.addWidget(self.dep_label)
        
        parent_layout.addLayout(status_layout)

    def _init_menu(self):
        """Initialize menu bar."""
        menu_bar = self.menuBar()
        file_menu = menu_bar.addMenu("File")
        
        open_action = QAction("Open Image", self)
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(self._open_file)
        file_menu.addAction(open_action)
        
        save_action = QAction("Export Planets", self)
        save_action.setShortcut("Ctrl+S")
        save_action.triggered.connect(self._export_items)
        file_menu.addAction(save_action)

    #endregion

    #region UI_DEPS
    # Dependency status check
    def _check_dependencies(self):
        """Check and display dependency status."""
        deps = []
        if CV2_AVAILABLE:
            deps.append("OpenCV: OK")
        else:
            deps.append("OpenCV: Missing")
        if OCR_AVAILABLE:
            deps.append("Tesseract: OK")
        else:
            deps.append("Tesseract: Missing")
        if EASYOCR_AVAILABLE:
            deps.append("EasyOCR: OK")
        else:
            deps.append("EasyOCR: Missing")
        self.dep_label.setText(" | ".join(deps))
#endregion
