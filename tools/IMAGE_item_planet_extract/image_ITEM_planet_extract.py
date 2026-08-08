"""
 IMAGE ITEM PLANET EXTRACT -
 circular planet detection and extraction from composite images
Drag an image onto the window to load, or use File menu
 Detects circular planet shapes on dark/space backgrounds using circle detection
 OCR reads planet names from text labels below each planet
 Auto-variant naming for duplicates, exports individual PNGs with metadata

 example input image = 6 planet samples labeled , 3x2 arrangment

VERSION::20260808
"""

#region IMPORTS
# UI, image, and utility libraries plus optional dependencies
# UI Libraries
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QLabel, QTextEdit, QAction, QFileDialog,
    QPushButton, QVBoxLayout, QHBoxLayout, QWidget, QScrollArea,
    QFrame, QSpinBox, QCheckBox, QComboBox, QLineEdit, QGroupBox,
    QSplitter, QListWidget, QListWidgetItem, QGridLayout, QShortcut
)
from PyQt5.QtGui import QPixmap, QDragEnterEvent, QDropEvent, QImage, QPainter, QPen, QColor, QFont, QKeySequence
from PyQt5.QtCore import Qt, QSize, QTimer

# Image Libraries
from PIL import Image
import numpy as np

# Utilities
import sys
import os
import re
import json
import shutil
from datetime import datetime

# Optional imports
try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False

try:
    import pytesseract
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False

try:
    import easyocr
    EASYOCR_AVAILABLE = True
except ImportError:
    EASYOCR_AVAILABLE = False

try:
    import qdarkstyle
    DARKSTYLE_AVAILABLE = True
except ImportError:
    DARKSTYLE_AVAILABLE = False

#region CONST
# Color constants matching other tools in the suite
COLOR_GREEN = "#2d4a3e"   # muted green - save/export
COLOR_BLUE = "#2d3e4a"    # muted blue - load/process
COLOR_PURPLE = "#3e2d4a"  # muted purple - extract/OCR
COLOR_ORANGE = "#4a3e2d"  # muted orange - settings
COLOR_BG = "#1a1a1a"
COLOR_TEXT = "#cccccc"
#endregion


from PyQt5.QtCore import pyqtSignal, QThread

# Extracted modules (see planet_*.py for implementations)
from planet_image_processing import (
    synth_starry_pad as _synth_starry_pad_fn,
    get_wide_bg_crop as _get_wide_bg_crop_fn,
    create_square_with_background as _create_square_with_background_fn,
    create_circular_square_image as _create_circular_square_image_fn,
    apply_edge_gradient as _apply_edge_gradient_fn,
    create_preview_thumbnail as _create_preview_thumbnail_fn,
    create_bg_preview_thumbnail as _create_bg_preview_thumbnail_fn,
)
from planet_detection_helpers import (
    hough_profile_for_max as _hough_profile_for_max_fn,
    score_circle_fit as _score_circle_fit_fn,
    refine_planet_fit as _refine_planet_fit_fn,
    filter_overlapping_circles as _filter_overlapping_circles_fn,
    index_to_letter as _index_to_letter_fn,
    next_letter as _next_letter_fn,
    detect_planet_by_edge as _detect_planet_by_edge_fn,
    sweep_detection as _sweep_detection_fn,
    expand_detection as _expand_detection_fn,
)
from planet_state import StateManager
from planet_export import ExportManager

# Mixin modules (see planet_*_mixin.py for implementations)
from planet_ui_builder import PlanetUIBuilderMixin
from planet_interaction import PlanetInteractionMixin
from planet_detection_controller import PlanetDetectionControllerMixin
from planet_column_ops import PlanetColumnOpsMixin
#endregion


#region WORKER
# Background worker thread for heavy CV processing on click events
class WorkerSignals(QThread):
    """Background worker thread for heavy CV processing on click events.
    Processes click actions without blocking the UI.
    """
    finished = pyqtSignal(dict)  # Emits result dict when done
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._task = None
        self._args = {}
    
    def setup(self, task, **kwargs):
        """Set up the task to run. task is a string identifier, kwargs are arguments."""
        self._task = task
        self._args = kwargs
    
    def run(self):
        """Run the heavy processing in background thread."""
        result = {"task": self._task, "args": self._args}
        try:
            if self._task == "sweep_detection":
                result["candidates"] = self._run_sweep_detection()
            elif self._task == "edge_detection":
                result["circle"] = self._run_edge_detection()
            elif self._task == "expand_detection":
                result["new_radius"] = self._run_expand_detection()
        except Exception as e:
            result["error"] = str(e)
        self.finished.emit(result)
    
    def _run_sweep_detection(self):
        """Run Hough sweep detection in background."""
        gray = self._args["gray"]
        hint_x = self._args["hint_x"]
        hint_y = self._args["hint_y"]
        min_radius = self._args["min_radius"]
        max_radius = self._args["max_radius"]
        base_thresh = self._args["base_thresh"]
        x1 = self._args["x1"]
        y1 = self._args["y1"]
        
        region = gray[y1:self._args["y2"], x1:self._args["x2"]]
        region_blurred = cv2.GaussianBlur(region, (9, 9), 2)
        
        thresholds = [
            max(5, base_thresh - 30),
            max(5, base_thresh - 15),
            base_thresh,
            base_thresh + 15,
            base_thresh + 30,
        ]
        
        candidates = []
        for thresh in thresholds:
            for dp in [1, 1.5]:
                for param1 in [50, 100]:
                    circles = cv2.HoughCircles(
                        region_blurred,
                        cv2.HOUGH_GRADIENT,
                        dp=dp,
                        minDist=min_radius,
                        param1=param1,
                        param2=thresh,
                        minRadius=min_radius,
                        maxRadius=max_radius
                    )
                    if circles is not None:
                        for c in circles[0]:
                            cx, cy, r = int(c[0]) + x1, int(c[1]) + y1, int(c[2])
                            dist = np.sqrt((cx - hint_x)**2 + (cy - hint_y)**2)
                            if dist > r + 50:
                                continue
                            score = (1.0 / (dist + 1)) * (r / 100.0)
                            candidates.append({
                                "center": (cx, cy),
                                "radius": r,
                                "score": score,
                                "threshold": thresh,
                                "dist_from_hint": dist
                            })
        
        # Deduplicate
        unique = []
        for cand in candidates:
            is_dup = False
            for existing in unique:
                ecx, ecy = existing["center"]
                ccx, ccy = cand["center"]
                dist = np.sqrt((ecx - ccx)**2 + (ecy - ccy)**2)
                if dist < 20 and abs(existing["radius"] - cand["radius"]) < 15:
                    if cand["score"] > existing["score"]:
                        unique.remove(existing)
                        unique.append(cand)
                    is_dup = True
                    break
            if not is_dup:
                unique.append(cand)
        
        unique.sort(key=lambda c: c["score"], reverse=True)
        return unique
    
    def _run_edge_detection(self):
        """Run edge-based planet detection in background."""
        gray = self._args["gray"]
        click_x = self._args["click_x"]
        click_y = self._args["click_y"]
        min_radius = self._args["min_radius"]
        max_radius = self._args["max_radius"]
        h, w = gray.shape
        
        edges = cv2.Canny(gray, 50, 150)
        
        best_radius = None
        for angle_step in range(0, 360, 15):
            angle_rad = np.radians(angle_step)
            for r in range(min_radius, min(max_radius, 500), 5):
                test_x = int(click_x + r * np.cos(angle_rad))
                test_y = int(click_y + r * np.sin(angle_rad))
                if 0 <= test_x < w and 0 <= test_y < h:
                    if edges[test_y, test_x] > 0:
                        if best_radius is None or r < best_radius:
                            best_radius = r
                        break
        return best_radius
    
    def _run_expand_detection(self):
        """Run expansion detection in background."""
        gray = self._args["gray"]
        cx = self._args["cx"]
        cy = self._args["cy"]
        old_r = self._args["old_r"]
        min_radius = self._args["min_radius"]
        max_radius = self._args["max_radius"]
        base_thresh = self._args["base_thresh"]
        h, w = gray.shape
        
        # Search outward from current radius using edge detection
        edges = cv2.Canny(cv2.GaussianBlur(gray, (9, 9), 2), 30, 100)
        
        best_r = old_r
        best_edge_count = 0
        for test_r in range(old_r + 5, min(max_radius, old_r * 3), 3):
            edge_count = 0
            for angle in range(0, 360, 10):
                tx = int(cx + test_r * np.cos(np.radians(angle)))
                ty = int(cy + test_r * np.sin(np.radians(angle)))
                if 0 <= tx < w and 0 <= ty < h and edges[ty, tx] > 0:
                    edge_count += 1
            if edge_count > best_edge_count:
                best_edge_count = edge_count
                best_r = test_r
        
        # Also try Hough in region around planet
        search_r = max_radius + 50
        rx1 = max(0, cx - search_r)
        ry1 = max(0, cy - search_r)
        rx2 = min(w, cx + search_r)
        ry2 = min(h, cy + search_r)
        region = gray[ry1:ry2, rx1:rx2]
        region_blurred = cv2.GaussianBlur(region, (9, 9), 2)
        
        for p2 in [max(5, base_thresh - 15), base_thresh, base_thresh + 15]:
            circles = cv2.HoughCircles(
                region_blurred, cv2.HOUGH_GRADIENT, dp=1,
                minDist=old_r, param1=100, param2=p2,
                minRadius=old_r + 5, maxRadius=max_radius
            )
            if circles is not None:
                for c in circles[0]:
                    hcx, hcy, hr = int(c[0]) + rx1, int(c[1]) + ry1, int(c[2])
                    dist = np.sqrt((hcx - cx)**2 + (hcy - cy)**2)
                    if dist < old_r * 0.5 and hr > best_r:
                        best_r = hr
        
        return best_r if best_r > old_r else None


#endregion

#region CANVAS
# Custom QLabel that emits click/drag/wheel signals for planet editing
class ClickableLabel(QLabel):
    """QLabel that emits signals on left, right, and middle click, plus
    middle-button drag and mouse-wheel events. Used as the canvas for
    known-planet editing: middle-click to create/select, middle-drag to
    move a known planet's center, wheel to scale its radius.
    """
    # Left button:
    #   * `left_pressed`  - on every press
    #   * `left_dragged`  - while left held and mouse moves
    #   * `left_released` - on every release
    #   * `left_clicked`  - ONLY on release when total drag stayed below a
    #                       small threshold (a true click, not a drag). This
    #                       preserves backward compatibility for handlers
    #                       that treat a click as a discrete action, while
    #                       letting new code opt into drag semantics via
    #                       left_pressed / left_dragged / left_released.
    left_clicked = pyqtSignal(int, int)
    left_pressed = pyqtSignal(int, int)
    left_dragged = pyqtSignal(int, int)
    left_released = pyqtSignal(int, int)
    right_clicked = pyqtSignal(int, int)
    middle_clicked = pyqtSignal(int, int)      # kept for backward compat (fires on press)
    middle_pressed = pyqtSignal(int, int)      # (x, y) widget coords
    middle_released = pyqtSignal(int, int)
    middle_dragged = pyqtSignal(int, int)      # only while middle button held
    wheel_scrolled = pyqtSignal(int, int, int) # (x, y, delta_steps) where delta_steps is +/-1 per notch
    
    # A release within this many pixels of the press is still considered a
    # click; anything further is a drag and NO `left_clicked` is emitted.
    LEFT_CLICK_TOLERANCE_PX = 5
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self._middle_held = False
        self._left_held = False
        self._left_press_xy = (0, 0)
        self._left_max_dist = 0
    
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._left_held = True
            self._left_press_xy = (event.x(), event.y())
            self._left_max_dist = 0
            self.left_pressed.emit(event.x(), event.y())
        elif event.button() == Qt.RightButton:
            self.right_clicked.emit(event.x(), event.y())
        elif event.button() == Qt.MiddleButton:
            self._middle_held = True
            self.middle_clicked.emit(event.x(), event.y())
            self.middle_pressed.emit(event.x(), event.y())
        super().mousePressEvent(event)
    
    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._left_held:
            self._left_held = False
            self.left_released.emit(event.x(), event.y())
            # Only emit the legacy click if the gesture was close to a point.
            if self._left_max_dist <= self.LEFT_CLICK_TOLERANCE_PX:
                self.left_clicked.emit(event.x(), event.y())
        elif event.button() == Qt.MiddleButton and self._middle_held:
            self._middle_held = False
            self.middle_released.emit(event.x(), event.y())
        super().mouseReleaseEvent(event)
    
    def mouseMoveEvent(self, event):
        if self._middle_held:
            self.middle_dragged.emit(event.x(), event.y())
        if self._left_held:
            dx = event.x() - self._left_press_xy[0]
            dy = event.y() - self._left_press_xy[1]
            d = (dx * dx + dy * dy) ** 0.5
            if d > self._left_max_dist:
                self._left_max_dist = d
            self.left_dragged.emit(event.x(), event.y())
        super().mouseMoveEvent(event)
    
    def wheelEvent(self, event):
        # Qt gives angleDelta in eighths of a degree; one notch = 120.
        steps = event.angleDelta().y() // 120
        if steps != 0:
            self.wheel_scrolled.emit(event.x(), event.y(), int(steps))
            event.accept()
            return
        super().wheelEvent(event)


#endregion

#region MAIN
# Main application window - composes mixins for UI, interaction, detection, columns
class ItemPlanetExtractUI(PlanetUIBuilderMixin, PlanetInteractionMixin, PlanetDetectionControllerMixin, PlanetColumnOpsMixin, QMainWindow):
    # State attributes managed by StateManager. After _bind_state() these
    # point to the same objects as self.state.xxx, so mutations are shared.
    #region INIT
    # Initialization and state binding

    def __init__(self):
        super().__init__()
        self.setWindowTitle("IMAGE ITEM PLANET EXTRACT")
        self.setGeometry(100, 50, 1400, 900)
        self.setAcceptDrops(True)

        # Extracted managers
        self.state = StateManager()
        self.export_mgr = ExportManager()

        # Image info (managed alongside state but set on load)
        self.current_image = None
        self.current_image_path = ""
        self.easyocr_reader = None

        # UI-only state (not part of StateManager)
        self._trace_min_spacing_px = 4  # drop duplicate samples closer than this
        self.display_scale = 1.0  # Scale factor for coordinate mapping
        self.display_offset = (0, 0)  # Offset for coordinate mapping
        self._mid_drag_active = False  # True once middle-drag exceeds threshold
        self._mid_press_pos = None  # (img_x, img_y) of middle press
        self._mid_drag_original_center = None  # (cx, cy) of the planet at press time
        self._MID_DRAG_THRESHOLD_PX = 4  # pixel movement before drag engages

        # Bind state from StateManager to self (shares object references)
        self._bind_state()

        # Background cycling for preview
        self.preview_bg_colors = [(0, 0, 0), (128, 128, 128), (255, 255, 255), (0, 255, 0)]
        self.preview_bg_index = 0
        self.preview_timer = QTimer()
        self.preview_timer.timeout.connect(self._cycle_preview_background)

        # Background worker thread for CV processing
        self._worker = WorkerSignals(self)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker_busy = False
        self._queue_timer = QTimer()
        self._queue_timer.setSingleShot(True)
        self._queue_timer.timeout.connect(self._process_click_queue)

        self._init_ui()
        self._check_dependencies()

    def _bind_state(self):
        """Bind StateManager state attributes to self (shares object references).

        Call this after StateManager.reset_session_state() creates new objects
        so that self.xxx and self.state.xxx point to the same data.
        """
        for attr in self._STATE_ATTRS:
            setattr(self, attr, getattr(self.state, attr))

    # Event handlers
    # Event handlers
    #endregion

    #region C_LOAD
    # Image loading, file I/O, drag-drop, display

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent):
        file_path = event.mimeData().urls()[0].toLocalFile()
        if file_path.lower().endswith(('.jpg', '.jpeg', '.bmp', '.png', '.webp')):
            self._load_image(file_path)

    def _open_file(self):
        file_name, _ = QFileDialog.getOpenFileName(
            self, "Open Image", "", "Image Files (*.jpg *.png *.jpeg *.bmp *.webp)"
        )
        if file_name:
            self._load_image(file_name)

    def _browse_output_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder")
        if folder:
            self.output_folder_edit.setText(folder)

    def _load_image(self, file_path):
        """Load and display an image."""
        try:
            self.current_image = Image.open(file_path).convert("RGB")
            self.current_image_path = file_path
            self.state.current_image = self.current_image
            self.state.current_image_path = file_path

            # Clear ALL cross-image state via StateManager (state-bleed guard:
            # constraints/locks/rejections from the previous image must never
            # leak into this one).
            self.state.reset_session_state()
            self._bind_state()

            # Load detection database for this image (locked/rejected regions)
            self._load_detection_db()
            
            # Display
            self._display_image(self.current_image)
            
            # Auto-set output folder to input folder + /wip
            input_folder = os.path.dirname(file_path)
            wip_folder = os.path.join(input_folder, "wip")
            self.output_folder_edit.setText(wip_folder)
            
            # Extract theme from filename
            self._extract_theme_from_filename(file_path)
            
            w, h = self.current_image.size
            self.info_label.setText(f"Loaded: {os.path.basename(file_path)} ({w}x{h})")
            self._set_status(f"Loaded image: {os.path.basename(file_path)}")
            
        except Exception as e:
            self._set_status(f"Error loading image: {e}", error=True)

    def _display_image(self, pil_image, circles=None, boxes=None, hints=None, locked_circles=None, candidate_circle=None, labels=None, selected_circle=None, boundary_point_groups=None):
        """Display PIL image in preview with optional overlays.
        
        `boundary_point_groups` is a list of `(points, is_active)` where
        `points` is a list of (x, y) rim samples for one planet and
        `is_active` marks the planet currently being traced.
        """
        # Convert to QPixmap
        img_array = np.array(pil_image)
        h, w, ch = img_array.shape
        bytes_per_line = ch * w
        qimg = QImage(img_array.data, w, h, bytes_per_line, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(qimg)
        
        # Draw unlocked circles in green
        if circles:
            painter = QPainter(pixmap)
            pen = QPen(QColor(0, 255, 0), 3)
            painter.setPen(pen)
            for (cx, cy, r) in circles:
                painter.drawEllipse(int(cx - r), int(cy - r), int(r * 2), int(r * 2))
            painter.end()
        
        # Draw locked circles in cyan (confirmed good)
        if locked_circles:
            painter = QPainter(pixmap)
            pen = QPen(QColor(0, 255, 255), 4)  # Cyan, thicker
            painter.setPen(pen)
            for (cx, cy, r) in locked_circles:
                painter.drawEllipse(int(cx - r), int(cy - r), int(r * 2), int(r * 2))
            painter.end()
        
        # Draw selected-planet highlight: magenta outer ring + center crosshair.
        # Drawn AFTER circles so it sits on top. Kept subtle (no fill) to avoid
        # obscuring pixel detail for the curator.
        if selected_circle is not None:
            sx, sy, sr = selected_circle
            painter = QPainter(pixmap)
            # Outer ring at r + 6 px, magenta, dashed
            pen = QPen(QColor(255, 0, 255), 3)
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            pad = 6
            painter.drawEllipse(int(sx - sr - pad), int(sy - sr - pad),
                                int((sr + pad) * 2), int((sr + pad) * 2))
            # Center crosshair
            pen2 = QPen(QColor(255, 0, 255), 2)
            pen2.setStyle(Qt.SolidLine)
            painter.setPen(pen2)
            painter.drawLine(int(sx - 10), int(sy), int(sx + 10), int(sy))
            painter.drawLine(int(sx), int(sy - 10), int(sx), int(sy + 10))
            painter.end()
        
        # Draw candidate circle in yellow (awaiting approval)
        if candidate_circle:
            painter = QPainter(pixmap)
            pen = QPen(QColor(255, 255, 0), 3)  # Yellow
            pen.setStyle(Qt.DashLine)  # Dashed to show it's a candidate
            painter.setPen(pen)
            cx, cy, r = candidate_circle
            painter.drawEllipse(int(cx - r), int(cy - r), int(r * 2), int(r * 2))
            painter.end()
        
        # Draw bounding boxes if provided
        if boxes:
            painter = QPainter(pixmap)
            pen = QPen(QColor(255, 255, 0), 2)
            painter.setPen(pen)
            for box in boxes:
                x1, y1, x2, y2 = box
                painter.drawRect(x1, y1, x2-x1, y2-y1)
            painter.end()
        
        # Draw hint points if provided
        if hints:
            painter = QPainter(pixmap)
            pen = QPen(QColor(255, 0, 255), 3)  # Magenta for hints
            painter.setPen(pen)
            for (hx, hy) in hints:
                # Draw crosshair
                painter.drawLine(hx - 10, hy, hx + 10, hy)
                painter.drawLine(hx, hy - 10, hx, hy + 10)
            painter.end()
        
        # Draw positive points (green +)
        if self.positive_points:
            painter = QPainter(pixmap)
            pen = QPen(QColor(0, 255, 0), 3)  # Green for positive
            painter.setPen(pen)
            for (px, py) in self.positive_points:
                painter.drawLine(px - 8, py, px + 8, py)
                painter.drawLine(px, py - 8, px, py + 8)
            painter.end()
        
        # Draw negative points (red X)
        if self.negative_points:
            painter = QPainter(pixmap)
            pen = QPen(QColor(255, 0, 0), 3)  # Red for negative/bad
            painter.setPen(pen)
            for (nx, ny) in self.negative_points:
                painter.drawLine(nx - 8, ny - 8, nx + 8, ny + 8)
                painter.drawLine(nx - 8, ny + 8, nx + 8, ny - 8)
            painter.end()
        
        # Draw rim-trace samples for each planet that has them.
        # Active-trace planet: bright yellow dots with a black outline.
        # Other planets: dimmer gold (shows persisted traces without
        # distracting from the active one).
        if boundary_point_groups:
            painter = QPainter(pixmap)
            outline_pen = QPen(QColor(0, 0, 0), 1)
            for (points, is_active) in boundary_point_groups:
                dot_pen = QPen(
                    QColor(255, 230, 0) if is_active else QColor(180, 150, 40),
                    2,
                )
                for (bx, by) in points:
                    # 3 px filled square with 1 px black outline
                    painter.setPen(outline_pen)
                    painter.drawRect(int(bx) - 2, int(by) - 2, 4, 4)
                    painter.setPen(dot_pen)
                    painter.drawPoint(int(bx), int(by))
                    painter.drawPoint(int(bx) + 1, int(by))
                    painter.drawPoint(int(bx), int(by) + 1)
                    painter.drawPoint(int(bx) + 1, int(by) + 1)
            painter.end()
        
        # Draw planet letter labels (A, B, C...) centered on each planet
        if labels:
            painter = QPainter(pixmap)
            for (cx, cy, r, letter, is_locked) in labels:
                # Font size scales with radius but capped for readability
                font_size = max(14, min(int(r * 0.5), 96))
                font = QFont("Arial", font_size)
                font.setBold(True)
                painter.setFont(font)
                metrics = painter.fontMetrics()
                text_w = metrics.horizontalAdvance(letter)
                text_h = metrics.ascent()
                tx = int(cx - text_w / 2)
                ty = int(cy + text_h / 2)
                # Black outline for legibility (draw 4 offset copies)
                painter.setPen(QPen(QColor(0, 0, 0), 1))
                for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                    painter.drawText(tx + dx, ty + dy, letter)
                # Fill: cyan if locked, yellow if not
                fill_color = QColor(0, 255, 255) if is_locked else QColor(255, 255, 0)
                painter.setPen(QPen(fill_color, 1))
                painter.drawText(tx, ty, letter)
            painter.end()
        
        # Scale to fit and track scale factor
        target_size = self.preview_label.size() * 0.95
        scaled = pixmap.scaled(
            target_size,
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation
        )
        
        # Calculate scale factor for coordinate mapping
        self.display_scale = scaled.width() / w
        # Calculate offset (centered in label)
        label_w = self.preview_label.width()
        label_h = self.preview_label.height()
        self.display_offset = (
            (label_w - scaled.width()) // 2,
            (label_h - scaled.height()) // 2
        )
        self.original_image_size = (w, h)
        
        self.preview_label.setPixmap(scaled)

    def _extract_theme_from_filename(self, filepath):
        """Extract theme words from filename."""
        filename = os.path.splitext(os.path.basename(filepath))[0]
        cleaned = re.sub(r'[_-]?(grid|composite|sheet|atlas|\d+x\d+|\d+)$', '', filename, flags=re.IGNORECASE)
        cleaned = re.sub(r'[_-]+', ' ', cleaned)
        if cleaned and not self.theme_edit.text():
            self.theme_edit.setText(cleaned.strip())

    #endregion

    #region C_DETECT
    # Planet detection: Hough, contour, grid, edge-fit scoring

    def _detect_items(self):
        """Detect planets in the image."""
        if not self.current_image:
            self._set_status("No image loaded", error=True)
            return
        
        method = self.detection_combo.currentText()
        
        if method == "Circle (Hough)" and CV2_AVAILABLE:
            self._detect_circles()
        elif method == "Contour (Auto)" and CV2_AVAILABLE:
            self._detect_contours()
        elif method == "Grid Split":
            self._detect_grid()
        else:
            if not CV2_AVAILABLE:
                self._set_status("OpenCV required for circle detection. Using grid split.", error=True)
            self._detect_grid()

    def _hough_profile_for_max(self, max_planets, base_thresh, user_min_radius, img_h, img_w):
        """Pick a Hough parameter profile keyed on the user's MAX planets setting.
        
        Profiles are hand-tuned first approximations for the three common cases:
        
          * 'single' (max == 1)
              Assumes the image has one dominant, relatively large planet.
              Uses a single heavy blur, strict `param2`, and raises the
              min-radius floor to ~`min(h,w)/8`, which stops the detector
              from ever returning multiple small circles inside the disk
              (the original "7 circles inside one planet" failure mode).
              `keep_fraction=0.85` keeps only the single dominant circle.
          * 'few' (2 <= max <= 3)
              Mid-ground: two blurs, narrower param grid, stricter
              keep_fraction=0.55.
          * 'default' (max == 0 or >= 4)
              The general-purpose profile that worked well on the real
              dataset (2 blurs x 2 dp x 2 param1 x 2 param2), keep_fraction=0.35.
        
        A follow-up task is to auto-derive these from
        `benchmark_hough_sweep.md` so the tool picks the best-scoring config
        from the synthetic dataset per planet-count bucket.
        """
        max_radius = min(img_h, img_w) // 2
        if max_planets == 1:
            # Big-planet floor: stop finding sub-circles inside the disk.
            min_r_floor = max(user_min_radius, min(img_h, img_w) // 8)
            return {
                "name": "single",
                "min_radius": min_r_floor,
                "max_radius": max_radius,
                "blur_sizes": [(9, 9)],
                "dp_values": [1.0],
                "param1_values": [100],
                "param2_values": [max(5, base_thresh + 20)],
                "keep_fraction": 0.85,
            }
        if max_planets in (2, 3):
            min_r_floor = max(user_min_radius, min(img_h, img_w) // 12)
            return {
                "name": "few",
                "min_radius": min_r_floor,
                "max_radius": max_radius,
                "blur_sizes": [(5, 5), (9, 9)],
                "dp_values": [1.0, 1.5],
                "param1_values": [100],
                "param2_values": [max(5, base_thresh + 10)],
                "keep_fraction": 0.55,
            }
        # 0 (unlimited) or >=4: the default general profile.
        return {
            "name": "default",
            "min_radius": user_min_radius,
            "max_radius": max_radius,
            "blur_sizes": [(5, 5), (9, 9)],
            "dp_values": [1.0, 1.5],
            "param1_values": [100, 150],
            "param2_values": [max(5, base_thresh), max(5, base_thresh + 15)],
            "keep_fraction": 0.35,
        }

    def _score_circle_fit(self, gray_f32, gx, gy, cx, cy, r):
        """Score a circle (cx, cy, r) by how well its rim aligns with a real
        image edge. Higher = better fit.
        
        Combines two signals sampled on N rim points:
          * `mag_mean`    - mean gradient magnitude along the rim (edge strength).
          * `radial_mean` - mean |cos(angle between gradient and radius)|
                            (how "circular" the rim is: true circular boundaries
                            have gradients pointing radially; a bar or a corner
                            that happens to touch the circle does not).
        Final score = mag_mean * (0.5 + 0.5 * radial_mean). Circles whose rim
        falls >40% off-image return 0.
        """
        if r < 3:
            return 0.0
        h, w = gray_f32.shape
        n = max(32, min(128, int(2 * np.pi * r)))
        angles = np.linspace(0, 2 * np.pi, n, endpoint=False)
        xs = cx + r * np.cos(angles)
        ys = cy + r * np.sin(angles)
        inside = (xs >= 1) & (xs < w - 1) & (ys >= 1) & (ys < h - 1)
        if inside.sum() < n * 0.6:
            return 0.0
        xs_i = np.clip(xs.astype(np.int32), 0, w - 1)
        ys_i = np.clip(ys.astype(np.int32), 0, h - 1)
        gx_rim = gx[ys_i, xs_i]
        gy_rim = gy[ys_i, xs_i]
        mag = np.sqrt(gx_rim * gx_rim + gy_rim * gy_rim)
        rx = np.cos(angles)
        ry = np.sin(angles)
        mag_safe = np.maximum(mag, 1e-6)
        radial_dot = np.abs((gx_rim * rx + gy_rim * ry) / mag_safe)
        mag_mean = float(mag[inside].mean())
        radial_mean = float(radial_dot[inside].mean())
        return mag_mean * (0.5 + 0.5 * radial_mean)

    def _refine_planet_fit(self, gray_f32, gx, gy, cx, cy, r,
                           r_jitter=8, center_jitter=3):
        """Greedy local search around (cx, cy, r) to maximize edge-fit score.
        
        Scans dx, dy in [-center_jitter, +center_jitter] and
        dr in [-r_jitter, +r_jitter] by 1 px and returns the best
        (cx, cy, r, score) that still satisfies negative-point constraints
        and stays in-image. Used both to tighten existing unlocked lettered
        planets and to snap fresh Hough candidates to the nearest real edge.
        """
        h, w = gray_f32.shape
        best = (cx, cy, r, self._score_circle_fit(gray_f32, gx, gy, cx, cy, r))
        for dx in range(-center_jitter, center_jitter + 1):
            ncx = cx + dx
            if not (0 <= ncx < w):
                continue
            for dy in range(-center_jitter, center_jitter + 1):
                ncy = cy + dy
                if not (0 <= ncy < h):
                    continue
                for dr in range(-r_jitter, r_jitter + 1):
                    nr = r + dr
                    if nr < 5:
                        continue
                    if not self._circle_satisfies_constraints(ncx, ncy, nr):
                        continue
                    s = self._score_circle_fit(gray_f32, gx, gy, ncx, ncy, nr)
                    if s > best[3]:
                        best = (ncx, ncy, nr, s)
        return best

    def _detect_circles(self):
        """Edge-fit-scored Hough planet detection.
        
        The previous implementation brute-force-swept dozens of Hough param
        combinations and kept the **largest** circle in each overlap cluster,
        which reliably picked oversized blobs that swallowed real planets.
        This version:
        
          1. Preserves locked planets unchanged.
          2. **Refines** each unlocked lettered planet already on the canvas
             via a small (dx, dy, dr) search that maximizes rim-edge score
             while respecting BAD (negative) points. So an existing planet
             grows / shrinks / nudges to fit its real contour instead of
             being replaced by a bad Hough guess.
          3. Runs a focused Hough sweep (2 blurs x 2 dp x 2 param1 x 2 param2
             = 16 configs, not 90), then **scores every candidate** by rim
             gradient magnitude and radial alignment.
          4. Rejects anything overlapping a preserved planet, containing a
             BAD point, or in a rejected region.
          5. Snaps each survivor to its local edge optimum, then
             **deduplicates by highest score, not by largest radius**.
        """
        if not CV2_AVAILABLE:
            self._detect_grid()
            return
        
        # Clear click-driven positive constraints / candidate state, but
        # DO NOT touch negative_points - those are the user's persistent
        # BAD markers and should keep constraining re-detection.
        self.positive_points = []
        self.min_radius_constraint = 0
        self.max_radius_constraint = 0
        self.current_hint_center = None
        self.current_candidate = None
        self.candidate_queue = []
        self.sweep_in_progress = False
        
        img_array = np.array(self.current_image)
        gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)
        gray_f32 = gray.astype(np.float32)
        gx = cv2.Sobel(gray_f32, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(gray_f32, cv2.CV_32F, 0, 1, ksize=3)
        h, w = gray.shape
        
        min_radius = max(5, self.min_radius_spin.value())
        max_radius = min(h, w) // 2
        base_thresh = self.threshold_spin.value()
        
        # MAX-planets-aware profile. Chooses Hough params, min-radius floor,
        # noise-suppression threshold, and a final "keep top-N by score" cap.
        # Profiles are hand-tuned first approximations; a follow-up task is
        # to drive them from `benchmark_hough_sweep.md` / the synthetic
        # dataset so the tool auto-picks the best-scoring config per case.
        max_planets = self.max_planets_spin.value()
        profile = self._hough_profile_for_max(max_planets, base_thresh, min_radius, h, w)
        min_radius = profile["min_radius"]
        max_radius = profile["max_radius"]
        min_dist = max(min_radius * 2, 30)
        
        if self.debug_check.isChecked():
            print(
                f"Hough profile '{profile['name']}' "
                f"(max_planets={max_planets}): min_r={min_radius} max_r={max_radius} "
                f"blur={profile['blur_sizes']} dp={profile['dp_values']} "
                f"p1={profile['param1_values']} p2={profile['param2_values']} "
                f"keep_fraction={profile['keep_fraction']}"
            )
        
        # --------------------------------------------------------------
        # Step 1 - preserve locked + refine existing unlocked lettered
        # --------------------------------------------------------------
        # Bring any DB-locked planets that aren't yet in detected_items in.
        self._restore_locked_detections()
        
        preserved = []          # (cx, cy, r, is_locked) for overlap checks
        kept_items = []
        for item in self.detected_items:
            cx, cy = item["center"]
            r = item["radius"]
            is_locked = bool(item.get("locked"))
            if not is_locked and item.get("letter"):
                ncx, ncy, nr, _s = self._refine_planet_fit(
                    gray_f32, gx, gy, cx, cy, r,
                    r_jitter=10, center_jitter=3,
                )
                if (ncx, ncy, nr) != (cx, cy, r):
                    pad = int(nr * 0.1)
                    x1 = max(0, ncx - nr - pad)
                    y1 = max(0, ncy - nr - pad)
                    x2 = min(w, ncx + nr + pad)
                    y2 = min(h, ncy + nr + pad)
                    item["center"] = (ncx, ncy)
                    item["radius"] = nr
                    item["bbox"] = (x1, y1, x2, y2)
                    item["image"] = self.current_image.crop((x1, y1, x2, y2))
                    cx, cy, r = ncx, ncy, nr
            preserved.append((cx, cy, r, is_locked))
            kept_items.append(item)
        refined_count = sum(
            1 for (pre, it) in zip(preserved, kept_items)
            if not it.get("locked") and it.get("letter")
        )
        self.detected_items = kept_items
        
        # --------------------------------------------------------------
        # Step 2 - focused Hough sweep (driven by profile)
        # --------------------------------------------------------------
        raw = []
        blur_sizes = profile["blur_sizes"]
        dp_values = profile["dp_values"]
        param1_values = profile["param1_values"]
        param2_values = profile["param2_values"]
        
        for blur_sz in blur_sizes:
            gb = cv2.GaussianBlur(gray, blur_sz, 2)
            for dp in dp_values:
                for p1 in param1_values:
                    for p2 in param2_values:
                        circles = cv2.HoughCircles(
                            gb, cv2.HOUGH_GRADIENT,
                            dp=dp, minDist=min_dist,
                            param1=p1, param2=p2,
                            minRadius=min_radius, maxRadius=max_radius,
                        )
                        if circles is not None:
                            for c in circles[0]:
                                raw.append((int(c[0]), int(c[1]), int(c[2])))
        
        if self.debug_check.isChecked():
            print(f"Hough sweep raw circles: {len(raw)}  (refined {refined_count} existing)")
        
        # --------------------------------------------------------------
        # Step 3 - score, reject, refine, dedupe-by-score
        # --------------------------------------------------------------
        scored = []
        for (cx, cy, r) in raw:
            if r < min_radius or r > max_radius:
                continue
            hits_preserved = False
            for (pcx, pcy, pr, _lk) in preserved:
                if np.sqrt((cx - pcx) ** 2 + (cy - pcy) ** 2) < max(r, pr) * 0.8:
                    hits_preserved = True
                    break
            if hits_preserved:
                continue
            if not self._circle_satisfies_constraints(cx, cy, r):
                continue
            if self._is_in_rejected_region(cx, cy, r):
                continue
            s = self._score_circle_fit(gray_f32, gx, gy, cx, cy, r)
            if s <= 0:
                continue
            scored.append((cx, cy, r, s))
        
        # Snap each survivor to the nearest local edge optimum.
        snapped = []
        for (cx, cy, r, s) in scored:
            rcx, rcy, rr, rs = self._refine_planet_fit(
                gray_f32, gx, gy, cx, cy, r,
                r_jitter=6, center_jitter=2,
            )
            snapped.append((rcx, rcy, rr, max(s, rs)))
        
        # Suppress weak noise. The keep fraction comes from the profile:
        # stricter for "single" (we only want the dominant circle) and
        # looser for default (we accept more valid circles).
        if snapped:
            max_s = max(c[3] for c in snapped)
            min_keep = max_s * profile["keep_fraction"]
            snapped = [c for c in snapped if c[3] >= min_keep]
        
        # Dedupe by highest score (NOT by largest radius).
        snapped.sort(key=lambda c: c[3], reverse=True)
        survivors = []
        for (cx, cy, r, s) in snapped:
            if any(
                np.sqrt((cx - fx) ** 2 + (cy - fy) ** 2) < max(r, fr) * 0.8
                for (fx, fy, fr, _fs) in survivors
            ):
                continue
            if any(
                np.sqrt((cx - pcx) ** 2 + (cy - pcy) ** 2) < max(r, pr) * 0.8
                for (pcx, pcy, pr, _lk) in preserved
            ):
                continue
            survivors.append((cx, cy, r, s))
        
        # Apply MAX cap. Locked + refined preserved planets already count
        # against the budget, so we can only add (max_planets - preserved)
        # new detections. max_planets == 0 disables the cap.
        capped_before = len(survivors)
        if max_planets > 0:
            budget = max(0, max_planets - len(preserved))
            survivors = survivors[:budget]
        
        if self.debug_check.isChecked():
            print(
                f"Hough scored {len(scored)} -> snapped {len(snapped)} -> "
                f"deduped {capped_before} -> after max-cap {len(survivors)} "
                f"(preserved {len(preserved)}, max_planets {max_planets})"
            )
        
        # --------------------------------------------------------------
        # Step 4 - commit: reading order, then add
        # --------------------------------------------------------------
        survivors.sort(key=lambda c: (c[1] // 100, c[0]))
        for (cx, cy, r, _s) in survivors:
            self._add_detected_planet(cx, cy, r)
        
        # Renumber unlocked items' names
        unlocked_idx = 1
        for item in self.detected_items:
            if not item.get("locked"):
                item["name"] = f"planet_{self._get_base_name_from_filename()}_{unlocked_idx:02d}"
                unlocked_idx += 1
        
        self._update_preview_with_circles()
        self._refresh_items_display()
        locked_count = len([i for i in self.detected_items if i.get("locked")])
        cap_note = f", cap {max_planets}" if max_planets > 0 else ""
        self._set_status(
            f"Detected {len(self.detected_items)} planets "
            f"({locked_count} locked, {refined_count} refined, "
            f"profile '{profile['name']}'{cap_note})"
        )

    def _restore_locked_detections(self):
        """Restore locked detections from database."""
        for locked in self.locked_detections:
            cx, cy = locked["center"]
            r = locked["radius"]
            name = locked.get("name", f"planet_locked")
            
            # Check if already in detected_items
            already_exists = False
            for item in self.detected_items:
                if item["center"] == (cx, cy):
                    already_exists = True
                    break
            
            if not already_exists:
                pad = int(r * 0.1)
                x1 = max(0, cx - r - pad)
                y1 = max(0, cy - r - pad)
                x2 = min(self.current_image.width, cx + r + pad)
                y2 = min(self.current_image.height, cy + r + pad)
                
                cell_img = self.current_image.crop((x1, y1, x2, y2))
                
                # Reuse saved letter if present, else assign next
                letter = locked.get("letter") or self._next_letter()
                
                key = f"{cx},{cy}"
                pending_bp = self._pending_boundary_points_by_center.pop(key, [])
                self.detected_items.append({
                    "image": cell_img,
                    "name": name,
                    "bbox": (x1, y1, x2, y2),
                    "center": (cx, cy),
                    "radius": r,
                    "letter": letter,
                    "ocr_text": "",
                    "locked": True,
                    "boundary_points": list(pending_bp),
                })

    def _filter_overlapping_circles(self, circles):
        """Filter out overlapping circles, keeping the larger ones. Also filters rejected regions."""
        if not circles:
            return []
        
        # Sort by radius descending (keep larger circles)
        sorted_circles = sorted(circles, key=lambda c: c[2], reverse=True)
        
        filtered = []
        for cx, cy, r in sorted_circles:
            # Skip if in rejected region
            if self._is_in_rejected_region(cx, cy, r):
                continue
            
            # Check if this circle overlaps with any already kept
            overlaps = False
            for fx, fy, fr in filtered:
                dist = np.sqrt((cx - fx)**2 + (cy - fy)**2)
                # If centers are closer than the larger radius, it's nested
                if dist < max(r, fr) * 0.8:
                    overlaps = True
                    break
            
            if not overlaps:
                filtered.append((cx, cy, r))
        
        return filtered

    def _detect_contours(self):
        """Contour-based detection for planets - works with various backgrounds."""
        if not CV2_AVAILABLE:
            self._detect_grid()
            return
        
        img_array = np.array(self.current_image)
        gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)
        
        min_radius = self.min_radius_spin.value()
        max_radius = min(gray.shape[0], gray.shape[1]) // 2  # No cap - use half image size
        min_area = np.pi * min_radius * min_radius * 0.5
        max_area = np.pi * max_radius * max_radius * 1.5
        
        all_circles = []
        
        # Try multiple thresholding approaches for different backgrounds
        thresh_val = self.threshold_spin.value()
        
        # 1. Binary threshold (for dark backgrounds with bright planets)
        _, binary_bright = cv2.threshold(gray, thresh_val, 255, cv2.THRESH_BINARY)
        
        # 2. Inverse threshold (for light backgrounds with dark planets)
        _, binary_dark = cv2.threshold(gray, 255 - thresh_val, 255, cv2.THRESH_BINARY_INV)
        
        # 3. Adaptive threshold (for varied lighting)
        adaptive = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                         cv2.THRESH_BINARY, 51, 5)
        
        # 4. Edge-based detection
        edges = cv2.Canny(gray, 50, 150)
        edges_dilated = cv2.dilate(edges, None, iterations=2)
        
        # Process each binary image
        for binary in [binary_bright, binary_dark, adaptive, edges_dilated]:
            contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            
            for cnt in contours:
                area = cv2.contourArea(cnt)
                if min_area <= area <= max_area:
                    (cx, cy), radius = cv2.minEnclosingCircle(cnt)
                    if min_radius <= radius <= max_radius:
                        perimeter = cv2.arcLength(cnt, True)
                        if perimeter > 0:
                            circularity = 4 * np.pi * area / (perimeter * perimeter)
                            if circularity > 0.5:  # Reasonably circular
                                all_circles.append((int(cx), int(cy), int(radius)))
        
        # Filter overlapping circles
        filtered_circles = self._filter_overlapping_circles(all_circles)
        
        self.detected_items = []
        self.name_counts = {}
        
        # First restore locked detections
        self._restore_locked_detections()
        
        # Sort by position
        filtered_circles.sort(key=lambda c: (c[1] // 100, c[0]))
        
        for idx, (cx, cy, r) in enumerate(filtered_circles):
            self._add_detected_planet(cx, cy, r)
        
        # Renumber unlocked items only
        unlocked_idx = 1
        for item in self.detected_items:
            if not item.get("locked"):
                item["name"] = f"planet_{self._get_base_name_from_filename()}_{unlocked_idx:02d}"
                unlocked_idx += 1
        
        self._update_preview_with_circles()
        self._refresh_items_display()
        locked_count = len([i for i in self.detected_items if i.get("locked")])
        self._set_status(f"Detected {len(self.detected_items)} planets ({locked_count} locked, contour)")

    def _detect_grid(self):
        """Simple grid-based detection."""
        rows = self.grid_rows_spin.value()
        cols = self.grid_cols_spin.value()
        w, h = self.current_image.size
        cell_w = w // cols
        cell_h = h // rows
        
        self.detected_items = []
        self.name_counts = {}
        
        for row in range(rows):
            for col in range(cols):
                x1 = col * cell_w
                y1 = row * cell_h
                x2 = x1 + cell_w
                y2 = y1 + cell_h
                
                cell_img = self.current_image.crop((x1, y1, x2, y2))
                idx = row * cols + col + 1
                
                # Estimate center and radius from cell
                cx = (x1 + x2) // 2
                cy = (y1 + y2) // 2
                r = min(cell_w, cell_h) // 2 - 10
                
                self.detected_items.append({
                    "image": cell_img,
                    "name": f"planet_{idx:02d}",
                    "bbox": (x1, y1, x2, y2),
                    "center": (cx, cy),
                    "radius": r,
                    "ocr_text": "",
                    "row": row,
                    "col": col
                })
        
        self._update_preview_with_circles()
        self._refresh_items_display()
        self._set_status(f"Detected {len(self.detected_items)} planets (grid {rows}x{cols})")

    #endregion

    #region C_STATE
    # State delegation: constraints, DB persistence, naming

    def _overlaps_existing(self, cx, cy, r, exclude_item=None):
        """Check if circle overlaps existing planets. Delegates to StateManager."""
        return self.state.overlaps_existing(cx, cy, r, exclude_item)

    def _is_in_rejected_region(self, cx, cy, r):
        """Check if detection is in rejected region. Delegates to StateManager."""
        return self.state.is_in_rejected_region(cx, cy, r)

    def _is_point_in_rejected_region(self, x, y):
        """Check if point is in rejected region. Delegates to StateManager."""
        return self.state.is_point_in_rejected_region(x, y)

    def _clear_indication_constraints(self):
        """Clear positive constraints. Delegates to StateManager, then rebinds."""
        self.state.clear_indication_constraints()
        self._bind_state()

    def _add_positive_point(self, x, y):
        """Add positive point. Delegates to StateManager, then rebinds."""
        self.state.add_positive_point(x, y, debug=self.debug_check.isChecked())
        self._bind_state()

    def _add_negative_point(self, x, y):
        """Add negative point. Delegates to StateManager, then rebinds."""
        self.state.add_negative_point(x, y, debug=self.debug_check.isChecked())
        self._bind_state()

    def _circle_satisfies_constraints(self, cx, cy, r):
        """Check if circle satisfies constraints. Delegates to StateManager."""
        return self.state.circle_satisfies_constraints(cx, cy, r)

    def _reject_candidate_too_small(self):
        """Reject current candidate because it's too small, find larger ones.
        The rejected radius becomes the NEW minimum - circle can only get bigger.
        """
        if not self.current_candidate:
            return
        
        old_r = self.current_candidate["radius"]
        
        # CRITICAL: The rejected circle was too small, so min radius MUST be larger
        self.min_radius_constraint = max(self.min_radius_constraint, old_r + 5)
        
        self._set_status(f"Too small (r={old_r}), expanding... need r>{self.min_radius_constraint:.0f}")
        
        # Filter queue - only keep candidates LARGER than what was rejected
        self.candidate_queue = [c for c in self.candidate_queue 
            if c["radius"] > old_r and self._circle_satisfies_constraints(c["center"][0], c["center"][1], c["radius"])]
        
        # Sort remaining by radius ascending (show smallest valid first for precision)
        self.candidate_queue.sort(key=lambda c: c["radius"])
        
        self.current_candidate = None
        self._show_next_candidate()
        
        # If no candidates left, re-run sweep with updated constraints
        if not self.current_candidate and self.current_hint_center:
            self._start_sweep_detection(self.current_hint_center[0], self.current_hint_center[1])
            
            # If still no candidates, create a constrained circle
            if not self.current_candidate and not self.candidate_queue:
                self._create_constrained_circle()

    def _reject_candidate_too_big(self):
        """Reject current candidate because it's too big, find smaller ones."""
        if not self.current_candidate:
            return
        
        old_r = self.current_candidate["radius"]
        self._set_status(f"Circle too big (r={old_r}), need r<{self.max_radius_constraint:.0f}")
        
        # Filter queue to only keep candidates that satisfy constraints
        self.candidate_queue = [c for c in self.candidate_queue if self._circle_satisfies_constraints(c["center"][0], c["center"][1], c["radius"])]
        
        self.current_candidate = None
        self._show_next_candidate()
        
        # If no candidates left, re-run sweep with updated constraints
        if not self.current_candidate and self.current_hint_center:
            self._start_sweep_detection(self.current_hint_center[0], self.current_hint_center[1])
            
            # If still no candidates, create a constrained circle
            if not self.current_candidate and not self.candidate_queue:
                self._create_constrained_circle()

    def _create_constrained_circle(self):
        """Create a circle that respects all learned constraints.
        Biases toward LARGER radius since user expansion clicks mean 'bigger'.
        """
        if not self.current_hint_center:
            return
        
        cx, cy = self.current_hint_center
        
        # Calculate valid radius range
        min_r = max(self.min_radius_spin.value(), self.min_radius_constraint)
        max_r = self.max_radius_constraint if self.max_radius_constraint > 0 else min(self.current_image.width, self.current_image.height) // 2
        
        if min_r >= max_r:
            # Try min_r + small buffer as a fallback
            target_r = int(min_r + 5)
            if self._circle_satisfies_constraints(cx, cy, target_r) and not self._overlaps_existing(cx, cy, target_r):
                self.current_candidate = {
                    "center": (cx, cy),
                    "radius": target_r,
                    "score": 1.0,
                    "threshold": 0,
                    "dist_from_hint": 0
                }
                self._set_status(f"Constrained circle r={target_r} (tight fit) | Click INSIDE=approve")
                self._update_preview_with_circles()
            else:
                self._set_status(f"Constraints conflict: need r>{min_r:.0f} but r<{max_r:.0f}. Right-click to add BAD points.")
            return
        
        # Bias toward LARGER radius (75% of range) since user is expanding
        target_r = int(min_r + (max_r - min_r) * 0.75)
        
        # Try the target, then try progressively smaller until one works
        for attempt_r in range(target_r, int(min_r), -5):
            if self._circle_satisfies_constraints(cx, cy, attempt_r) and not self._overlaps_existing(cx, cy, attempt_r):
                self.current_candidate = {
                    "center": (cx, cy),
                    "radius": attempt_r,
                    "score": 1.0,
                    "threshold": 0,
                    "dist_from_hint": 0
                }
                self._set_status(f"Constrained circle r={attempt_r} [r>{min_r:.0f}, r<{max_r:.0f}] | Click INSIDE=approve")
                self._update_preview_with_circles()
                return
        
        self._set_status(f"Cannot create valid circle. Constraints: r>{min_r:.0f}, r<{max_r:.0f}. Adjust BAD points.")

    def _save_detection_db(self):
        """Save detection database to JSON file for current image."""
        if not self.current_image_path:
            return
        
        # Create db path next to image
        base_path = os.path.splitext(self.current_image_path)[0]
        db_path = f"{base_path}_detection_db.json"
        self.detection_db_path = db_path
        
        # Persist boundary-trace points per planet (lettered or not).
        # Keyed by a stable (cx, cy) tuple so they survive re-detection that
        # preserves lettered planets.
        boundary_by_center = {}
        for item in self.detected_items:
            bp = item.get("boundary_points") or []
            if bp:
                c = tuple(item.get("center", (0, 0)))
                boundary_by_center[f"{c[0]},{c[1]}"] = [list(p) for p in bp]
        
        db_data = {
            "image_path": self.current_image_path,
            "locked_detections": self.locked_detections,
            "rejected_regions": self.rejected_regions,
            "hint_points": self.hint_points,
            "negative_points": self.negative_points,
            "boundary_points_by_center": boundary_by_center,
        }
        
        try:
            with open(db_path, "w", encoding="utf-8") as f:
                json.dump(db_data, f, indent=2)
            if self.debug_check.isChecked():
                print(f"Saved detection DB to {db_path}")
        except Exception as e:
            if self.debug_check.isChecked():
                print(f"Error saving detection DB: {e}")

    def _load_detection_db(self):
        """Load detection database from JSON file for current image."""
        if not self.current_image_path:
            return
        
        base_path = os.path.splitext(self.current_image_path)[0]
        db_path = f"{base_path}_detection_db.json"
        self.detection_db_path = db_path
        
        if os.path.exists(db_path):
            try:
                with open(db_path, "r", encoding="utf-8") as f:
                    db_data = json.load(f)
                
                self.locked_detections = db_data.get("locked_detections", [])
                self.rejected_regions = db_data.get("rejected_regions", [])
                self.hint_points = [(h[0], h[1]) for h in db_data.get("hint_points", [])]
                self.negative_points = [(p[0], p[1]) for p in db_data.get("negative_points", [])]
                # Restore boundary_points - these are attached to detected
                # planets later, once they're reconstituted from locked_detections.
                self._pending_boundary_points_by_center = {
                    k: [tuple(p) for p in v]
                    for k, v in db_data.get("boundary_points_by_center", {}).items()
                }
                
                # Convert locked detections back to tuples
                for locked in self.locked_detections:
                    if isinstance(locked.get("center"), list):
                        locked["center"] = tuple(locked["center"])
                
                for rejected in self.rejected_regions:
                    if isinstance(rejected.get("center"), list):
                        rejected["center"] = tuple(rejected["center"])
                
                if self.debug_check.isChecked():
                    print(f"Loaded detection DB: {len(self.locked_detections)} locked, {len(self.rejected_regions)} rejected")
                
                self._set_status(f"Loaded {len(self.locked_detections)} locked, {len(self.rejected_regions)} rejected detections")
            except Exception as e:
                if self.debug_check.isChecked():
                    print(f"Error loading detection DB: {e}")
        # No DB found: _load_image already initialized fresh empty state,
        # so nothing else to do here.

    def _next_letter(self):
        """Return the next unused planet letter (A,B,...,Z,AA,AB,...).
        Letters are unique across current detected_items.
        """
        used = {item.get("letter") for item in self.detected_items if item.get("letter")}
        i = 0
        while True:
            letter = self._index_to_letter(i)
            if letter not in used:
                return letter
            i += 1

    @staticmethod
    def _index_to_letter(i):
        """Convert 0->A, 1->B, ..., 25->Z, 26->AA, 27->AB, ..."""
        s = ""
        i = int(i)
        while True:
            s = chr(ord('A') + (i % 26)) + s
            i = i // 26 - 1
            if i < 0:
                break
        return s

    def _add_detected_planet(self, cx, cy, r, letter=None):
        """Add a new detected planet to the list. Checks constraints before adding."""
        # Final safety check - don't add if it contains negative points
        if not self._circle_satisfies_constraints(cx, cy, r):
            if self.debug_check.isChecked():
                print(f"Blocked planet at ({cx},{cy}) r={r} - fails constraints")
            return
        # Don't add if it overlaps existing
        if self._overlaps_existing(cx, cy, r):
            if self.debug_check.isChecked():
                print(f"Blocked planet at ({cx},{cy}) r={r} - overlaps existing")
            return
        pad = int(r * 0.1)
        x1 = max(0, cx - r - pad)
        y1 = max(0, cy - r - pad)
        x2 = min(self.current_image.width, cx + r + pad)
        y2 = min(self.current_image.height, cy + r + pad)
        
        cell_img = self.current_image.crop((x1, y1, x2, y2))
        idx = len(self.detected_items) + 1
        
        # Use filename as base name: planet_FILENAME_01
        base_name = self._get_base_name_from_filename()
        
        # Assign letter label (A, B, C, ...) if not provided (e.g. restored from DB)
        if letter is None:
            letter = self._next_letter()
        
        # Re-attach any DB-pending boundary points for this exact (cx, cy).
        key = f"{cx},{cy}"
        pending_bp = self._pending_boundary_points_by_center.pop(key, [])
        self.detected_items.append({
            "image": cell_img,
            "name": f"planet_{base_name}_{idx:02d}",
            "bbox": (x1, y1, x2, y2),
            "center": (cx, cy),
            "radius": r,
            "letter": letter,
            "ocr_text": "",
            "boundary_points": list(pending_bp),  # rim samples bound to this planet
        })

    def _get_base_name_from_filename(self):
        """Extract base name from input image filename for use as item name.
        Only allows azAZ09 characters for maximum filename safety."""
        if not self.current_image_path:
            return "planet"
        
        filename = os.path.splitext(os.path.basename(self.current_image_path))[0]
        # Clean to only azAZ09 characters
        cleaned = re.sub(r'[^a-zA-Z0-9]', '', filename)
        
        if cleaned:
            return cleaned
        return "planet"

    #endregion

    #region C_OCR
    # OCR text recognition and name assignment

    def _run_ocr(self):
        """Run OCR on the FULL source image to find text labels, then associate with detected planets."""
        if not self.current_image:
            self._set_status("No image loaded", error=True)
            return
        
        if not self.detected_items:
            self._set_status("No planets detected. Run detection first.", error=True)
            return
        
        if not self.use_ocr_check.isChecked():
            return
        
        engine = self.ocr_combo.currentText()
        
        if engine == "tesseract" and not OCR_AVAILABLE:
            self._set_status("Tesseract not installed", error=True)
            return
        if engine == "easyocr" and not EASYOCR_AVAILABLE:
            self._set_status("EasyOCR not installed", error=True)
            return
        
        self._set_status("Running OCR on full image...")
        QApplication.processEvents()
        
        # Initialize EasyOCR if needed
        if engine == "easyocr" and not self.easyocr_reader:
            self.easyocr_reader = easyocr.Reader(['en'], gpu=False)
        
        # Run OCR on the FULL source image
        text_regions = []
        
        try:
            img_array = np.array(self.current_image)
            
            if engine == "tesseract" and OCR_AVAILABLE:
                ocr_data = pytesseract.image_to_data(self.current_image, output_type=pytesseract.Output.DICT)
                for i, text in enumerate(ocr_data['text']):
                    text = text.strip()
                    if text and len(text) > 1:
                        x = ocr_data['left'][i]
                        y = ocr_data['top'][i]
                        w = ocr_data['width'][i]
                        h = ocr_data['height'][i]
                        x_center = x + w // 2
                        y_center = y + h // 2
                        text_regions.append({
                            "text": text,
                            "x_center": x_center,
                            "y_center": y_center,
                            "bbox": (x, y, x + w, y + h)
                        })
            else:
                results = self.easyocr_reader.readtext(img_array)
                for (bbox_points, text, conf) in results:
                    text = text.strip()
                    if text and len(text) > 1:
                        x1 = int(min(p[0] for p in bbox_points))
                        y1 = int(min(p[1] for p in bbox_points))
                        x2 = int(max(p[0] for p in bbox_points))
                        y2 = int(max(p[1] for p in bbox_points))
                        x_center = (x1 + x2) // 2
                        y_center = (y1 + y2) // 2
                        text_regions.append({
                            "text": text,
                            "x_center": x_center,
                            "y_center": y_center,
                            "bbox": (x1, y1, x2, y2)
                        })
            
            if self.debug_check.isChecked():
                print(f"Found {len(text_regions)} text regions: {[t['text'] for t in text_regions]}")
            
            # Associate text labels with planets (text usually below planet)
            for item in self.detected_items:
                item_cx = item["center"][0]
                item_cy = item["center"][1]
                item_r = item["radius"]
                item_bottom = item_cy + item_r
                
                best_match = None
                best_score = float('inf')
                
                for text_region in text_regions:
                    text_x = text_region["x_center"]
                    text_y = text_region["y_center"]
                    
                    # Text should be BELOW the planet
                    if text_y <= item_bottom:
                        continue
                    
                    x_dist = abs(text_x - item_cx)
                    y_dist = text_y - item_bottom
                    
                    score = x_dist * 2 + y_dist
                    
                    # Only consider if horizontally aligned
                    if x_dist < item_r * 1.5:
                        if score < best_score:
                            best_score = score
                            best_match = text_region
                
                if best_match:
                    item["ocr_text"] = best_match["text"]
                    item["text_bbox"] = best_match["bbox"]
                    clean = self._clean_ocr_text(best_match["text"])
                    if clean:
                        item["name"] = self._get_unique_name(clean)
                    
                    if self.debug_check.isChecked():
                        print(f"Matched planet at {item['center']} with text '{best_match['text']}'")
                        
        except Exception as e:
            if self.debug_check.isChecked():
                print(f"OCR error: {e}")
            self._set_status(f"OCR error: {e}", error=True)
            return
        
        self._refresh_items_display()
        self._set_status(f"OCR complete. Found {len(text_regions)} labels, matched to {len(self.detected_items)} planets")

    def _clean_ocr_text(self, text):
        """Clean OCR text for filename use. Delegates to StateManager."""
        return self.state.clean_ocr_text(text)

    def _get_unique_name(self, base_name):
        """Get unique name with variant suffix. Delegates to StateManager."""
        prefix = self.prefix_edit.text()
        suffix = self.suffix_edit.text()
        return self.state.get_unique_name(base_name, prefix=prefix, suffix=suffix)

    #endregion

    #region C_EXPORT
    # Export and auto-extract orchestration

    def _auto_extract(self):
        """Full automatic extraction."""
        self._detect_items()
        if self.use_ocr_check.isChecked():
            self._run_ocr()

    def _on_padding_changed(self, value):
        """Handle padding value change - refresh previews."""
        if self.circle_items or self.bg_items:
            self._refresh_items_display()

    def _export_items(self):
        """Export planets from both columns. Delegates to ExportManager."""
        if not self.circle_items and not self.bg_items:
            self._set_status("No planets to export", error=True)
            return

        output_folder = self.output_folder_edit.text()
        if not output_folder:
            self._set_status("No output folder specified", error=True)
            return

        padding_percent = self.padding_spin.value() / 100.0
        all_planets = list(self.detected_items) + list(self.locked_detections)

        exported_circle, exported_bg = self.export_mgr.export_items(
            circle_items=self.circle_items,
            bg_items=self.bg_items,
            output_folder=output_folder,
            source_image=self.current_image,
            all_planets=all_planets,
            padding_percent=padding_percent,
            circular_mask=self.circular_mask_check.isChecked(),
            feather_edge=self.feather_edge_check.isChecked(),
            feather_px=self.feather_spin.value(),
            edge_gradient=self.edge_gradient_check.isChecked(),
            edge_gradient_px=self.edge_gradient_spin.value(),
            theme_words=self.theme_edit.text(),
            detection_method=self.detection_combo.currentText(),
            source_image_path=self.current_image_path,
            debug=self.debug_check.isChecked(),
        )

        total = exported_circle + exported_bg
        self._set_status(f"Exported {exported_circle} masked + {exported_bg} opaque = {total} planets")


    def _get_unique_path(self, output_path):
        """Get unique file path. Delegates to ExportManager."""
        return self.export_mgr.get_unique_path(output_path)


    #endregion

    #region C_IMGPROC
    # Image processing delegations to planet_image_processing

    def _synth_starry_pad(self, arr, pad_L, pad_T, pad_R, pad_B,
                          planet_cx_out, planet_cy_out, planet_r, seed=0):
        """Patch-fill pad region. Delegates to planet_image_processing.synth_starry_pad."""
        return _synth_starry_pad_fn(arr, pad_L, pad_T, pad_R, pad_B,
                                    planet_cx_out, planet_cy_out, planet_r, seed)


    def _get_wide_bg_crop(self, item):
        """Get wide crop with natural background. Delegates to planet_image_processing."""
        all_planets = list(self.detected_items) + list(self.locked_detections)
        return _get_wide_bg_crop_fn(self.current_image, item, all_planets,
                                    debug=self.debug_check.isChecked())

    def _create_square_with_background(self, source_img, padding_percent, radius=None):
        """Create square with background. Delegates to planet_image_processing."""
        return _create_square_with_background_fn(source_img, padding_percent, radius)


    def _create_circular_square_image(self, source_img, padding_percent, radius=None):
        """Create square with circular mask. Delegates to planet_image_processing."""
        return _create_circular_square_image_fn(
            source_img, padding_percent, radius,
            circular_mask=self.circular_mask_check.isChecked(),
            feather_edge=self.feather_edge_check.isChecked(),
            feather_px=self.feather_spin.value(),
            edge_gradient=self.edge_gradient_check.isChecked(),
            edge_gradient_px=self.edge_gradient_spin.value(),
        )


    def _apply_edge_gradient(self, img):
        """Apply edge gradient. Delegates to planet_image_processing."""
        return _apply_edge_gradient_fn(img, self.edge_gradient_spin.value())


    def _create_preview_thumbnail(self, source_img, bg_color, radius=None):
        """Create preview thumbnail. Delegates to planet_image_processing."""
        return _create_preview_thumbnail_fn(
            source_img, bg_color, radius,
            circular_mask=self.circular_mask_check.isChecked(),
            feather_edge=self.feather_edge_check.isChecked(),
            feather_px=self.feather_spin.value(),
        )


    #endregion

    #region C_PREVIEW
    # Preview rendering, coordinate mapping, cached grayscale

    def _update_preview_with_circles(self):
        """Update preview with detection circles, locked circles, candidate,
        hint points, and a magenta highlight on the selected planet.
        """
        if not self.current_image:
            return
        circles = []
        locked_circles = []
        labels = []  # (cx, cy, r, letter, is_locked) for overlay text
        candidate_circle = None
        selected_circle = None
        
        if self.detected_items:
            for item in self.detected_items:
                if "center" in item:
                    cx, cy, r = item["center"][0], item["center"][1], item["radius"]
                    if item.get("locked"):
                        locked_circles.append((cx, cy, r))
                    else:
                        circles.append((cx, cy, r))
                    letter = item.get("letter")
                    if letter:
                        labels.append((cx, cy, r, letter, bool(item.get("locked"))))
                    if self.selected_center is not None and tuple(item["center"]) == self.selected_center:
                        selected_circle = (cx, cy, r)
        
        # Show current candidate in different color
        if self.current_candidate:
            candidate_circle = (
                self.current_candidate["center"][0],
                self.current_candidate["center"][1],
                self.current_candidate["radius"]
            )
        
        hints = self.hint_points if self.hint_points else None
        # Collect boundary-trace samples per planet so `_display_image` can
        # render them as small dots. The active-trace planet (if any) gets
        # a brighter color than the rest.
        boundary_point_groups = []
        for it in self.detected_items:
            bp = it.get("boundary_points") or []
            if bp:
                is_active = (
                    self._tracing_planet_center is not None
                    and tuple(it["center"]) == self._tracing_planet_center
                )
                boundary_point_groups.append((list(bp), is_active))
        self._display_image(
            self.current_image, circles=circles, locked_circles=locked_circles,
            hints=hints, candidate_circle=candidate_circle, labels=labels,
            selected_circle=selected_circle,
            boundary_point_groups=boundary_point_groups,
        )

    def _widget_to_image_coords(self, widget_x, widget_y):
        """Convert widget coordinates to original image coordinates."""
        if not hasattr(self, 'display_scale') or self.display_scale == 0:
            return None, None
        
        # Subtract offset and divide by scale
        img_x = int((widget_x - self.display_offset[0]) / self.display_scale)
        img_y = int((widget_y - self.display_offset[1]) / self.display_scale)
        
        # Check bounds
        if hasattr(self, 'original_image_size'):
            w, h = self.original_image_size
            if 0 <= img_x < w and 0 <= img_y < h:
                return img_x, img_y
        return None, None

    def _get_cached_gray(self):
        """Get cached grayscale image, recompute if image changed."""
        if self._cached_gray is None or self._cached_gray_path != self.current_image_path:
            img_array = np.array(self.current_image)
            self._cached_gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)
            self._cached_gray_path = self.current_image_path
        return self._cached_gray

    def _cycle_preview_background(self):
        """Cycle through background colors for item preview."""
        self.preview_bg_index = (self.preview_bg_index + 1) % len(self.preview_bg_colors)
        self._refresh_items_display()

    def _start_preview_cycling(self):
        """Start the background color cycling timer."""
        if not self.preview_timer.isActive():
            self.preview_timer.start(2000)

    def _stop_preview_cycling(self):
        """Stop the background color cycling timer."""
        self.preview_timer.stop()

    #endregion

    #region C_UTIL
    # Quick solve, completion, clear, status bar

    def _quick_solve(self):
        """Quick single-planet detection tuned for images where planet fills ~90% of frame.
        Uses aggressive parameters knowing there is only one circle to find.
        """
        if not self.current_image:
            self._set_status("No image loaded", error=True)
            return
        if not CV2_AVAILABLE:
            self._set_status("OpenCV required for Quick Solve", error=True)
            return
        
        img_array = np.array(self.current_image)
        gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)
        h, w = gray.shape
        
        # For single planet filling ~90% of image, expect radius ~ 40-48% of min dimension
        min_dim = min(h, w)
        expected_radius = int(min_dim * 0.45)
        min_r = int(min_dim * 0.15)
        max_r = int(min_dim * 0.50)
        
        best_circle = None
        best_score = -1
        
        # Sweep with parameters tuned for large single planet
        blur_sizes = [(5, 5), (9, 9), (15, 15)]
        dp_values = [1, 1.2, 1.5]
        param1_values = [30, 50, 80, 100, 150]
        param2_values = [15, 20, 30, 40, 50, 60]
        
        for blur_sz in blur_sizes:
            gray_blurred = cv2.GaussianBlur(gray, blur_sz, 2)
            for dp in dp_values:
                for p1 in param1_values:
                    for p2 in param2_values:
                        circles = cv2.HoughCircles(
                            gray_blurred,
                            cv2.HOUGH_GRADIENT,
                            dp=dp,
                            minDist=min_dim,
                            param1=p1,
                            param2=p2,
                            minRadius=min_r,
                            maxRadius=max_r
                        )
                        if circles is not None:
                            for c in circles[0]:
                                cx, cy, r = int(c[0]), int(c[1]), int(c[2])
                                # Score: prefer circles near image center with radius close to expected
                                dist_from_center = np.sqrt((cx - w/2)**2 + (cy - h/2)**2)
                                center_score = max(0, 1.0 - dist_from_center / (min_dim * 0.3))
                                radius_score = max(0, 1.0 - abs(r - expected_radius) / expected_radius)
                                score = center_score * 0.4 + radius_score * 0.6
                                if score > best_score:
                                    best_score = score
                                    best_circle = (cx, cy, r)
        
        if best_circle is None:
            # Fallback: assume planet is centered and spans most of image
            cx, cy = w // 2, h // 2
            # Use edge detection to estimate radius
            gray_blurred = cv2.GaussianBlur(gray, (9, 9), 2)
            edges = cv2.Canny(gray_blurred, 30, 100)
            # Search outward from center for edge concentration
            best_r = expected_radius
            best_edge_count = 0
            for test_r in range(min_r, max_r, 2):
                edge_count = 0
                for angle in range(0, 360, 5):
                    tx = int(cx + test_r * np.cos(np.radians(angle)))
                    ty = int(cy + test_r * np.sin(np.radians(angle)))
                    if 0 <= tx < w and 0 <= ty < h and edges[ty, tx] > 0:
                        edge_count += 1
                if edge_count > best_edge_count:
                    best_edge_count = edge_count
                    best_r = test_r
            best_circle = (cx, cy, best_r)
            if self.debug_check.isChecked():
                print(f"Quick Solve fallback: center=({cx},{cy}), r={best_r}, edge_hits={best_edge_count}")
        
        cx, cy, r = best_circle
        if self.debug_check.isChecked():
            print(f"Quick Solve: center=({cx},{cy}), radius={r}, score={best_score:.3f}")
        
        # Clear and add the single detection
        self.detected_items = []
        self.name_counts = {}
        self._restore_locked_detections()
        self._add_detected_planet(cx, cy, r)
        
        # Rename
        for item in self.detected_items:
            if not item.get("locked"):
                item["name"] = f"planet_{self._get_base_name_from_filename()}_01"
        
        self._update_preview_with_circles()
        self._refresh_items_display()
        self._set_status(f"Quick Solve: planet at ({cx},{cy}) radius={r}")

    def _mark_completed(self):
        """Move input image and its detection data to 'completed' subfolder, then clear canvas."""
        if not self.current_image_path or not os.path.exists(self.current_image_path):
            self._set_status("No image loaded to mark as completed", error=True)
            return
        
        # Create 'completed' subfolder next to the input image
        input_dir = os.path.dirname(self.current_image_path)
        completed_dir = os.path.join(input_dir, "completed")
        os.makedirs(completed_dir, exist_ok=True)
        
        moved_files = []
        
        # Move the input image
        src_image = self.current_image_path
        dst_image = os.path.join(completed_dir, os.path.basename(src_image))
        # Handle name collision
        if os.path.exists(dst_image):
            base, ext = os.path.splitext(os.path.basename(src_image))
            counter = 1
            while os.path.exists(dst_image):
                dst_image = os.path.join(completed_dir, f"{base}_{counter}{ext}")
                counter += 1
        try:
            shutil.move(src_image, dst_image)
            moved_files.append(os.path.basename(src_image))
        except Exception as e:
            self._set_status(f"Failed to move image: {e}", error=True)
            return
        
        # Move detection database if it exists
        if self.detection_db_path and os.path.exists(self.detection_db_path):
            src_db = self.detection_db_path
            dst_db = os.path.join(completed_dir, os.path.basename(src_db))
            try:
                shutil.move(src_db, dst_db)
                moved_files.append(os.path.basename(src_db))
            except Exception as e:
                if self.debug_check.isChecked():
                    print(f"Failed to move detection db: {e}")
        
        # Clear everything (state.reset_session_state via _clear_all + image refs)
        self._clear_all()
        self.current_image = None
        self.current_image_path = ""
        self.state.current_image = None
        self.state.current_image_path = ""
        self.detection_db_path = ""
        self.preview_label.setPixmap(QPixmap())
        self._stop_preview_cycling()
        self.state.reset_session_state()
        self._bind_state()
        self._refresh_items_display()
        if self.current_image:
            self._display_image(self.current_image)
        self._set_status("Cleared")


    def _set_status(self, message, error=False):
        """Update status bar."""
        color = "red" if error else COLOR_TEXT
        self.status_label.setStyleSheet(f"color: {color};")
        self.status_label.setText(message)


def main():
    app = QApplication(sys.argv)
    if DARKSTYLE_AVAILABLE:
        app.setStyleSheet(qdarkstyle.load_stylesheet_pyqt5())
    window = ItemPlanetExtractUI()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()

    #endregion
#endregion
