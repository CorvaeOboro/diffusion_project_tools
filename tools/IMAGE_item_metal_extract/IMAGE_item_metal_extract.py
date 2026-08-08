"""
 IMAGE ITEM METAL EXTRACT - 
 subject detection and extraction from composite images
Drag an image onto the window to load, or use File menu
 Detects individual items on white/grey backgrounds using contour detection
 OCR reads item names from text labels below each item
 Auto-variant naming for duplicates, exports individual PNGs with metadata

 example input image = 6 metal samples labeled , 3x2 arrangment 

VERSION::20260808
"""

#region IMPORTS
# UI, image, and utility libraries plus optional dependencies
# UI Libraries
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QLabel, QAction, QFileDialog,
    QPushButton, QVBoxLayout, QHBoxLayout, QWidget, QScrollArea,
    QFrame, QSpinBox, QCheckBox, QComboBox, QLineEdit, QGroupBox,
    QSplitter
)
from PyQt5.QtGui import QPixmap, QDragEnterEvent, QDropEvent, QImage, QPainter, QPen, QColor
from PyQt5.QtCore import Qt, QTimer

# Image Libraries
from PIL import Image
import numpy as np

# Utilities
import sys
import os
import re
import json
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
#endregion

#region CONST
# Color constants matching other tools in the suite
# Color constants matching other tools
COLOR_GREEN = "#2d4a3e"   # muted green - save/export
COLOR_BLUE = "#2d3e4a"    # muted blue - load/process
COLOR_PURPLE = "#3e2d4a"  # muted purple - extract/OCR
COLOR_ORANGE = "#4a3e2d"  # muted orange - settings
COLOR_BG = "#1a1a1a"
COLOR_TEXT = "#cccccc"
#endregion


class ItemMetalExtractUI(QMainWindow):
    #region INIT
    # Initialization and dependency check

    def __init__(self):
        super().__init__()
        self.setWindowTitle("IMAGE ITEM METAL EXTRACT")
        self.setGeometry(100, 50, 1400, 900)
        self.setAcceptDrops(True)
        
        # Data storage
        self.current_image = None
        self.current_image_path = ""
        self.detected_items = []  # List of dicts: {image, name, bbox, ocr_text, mask}
        self.name_counts = {}
        self.easyocr_reader = None
        self.thumb_labels = []  # Thumbnail QLabels for cycling without rebuilding
        
        # Background cycling for preview
        self.preview_bg_colors = [(0, 0, 0), (128, 128, 128), (255, 255, 255), (0, 255, 0)]
        self.preview_bg_index = 0
        self.preview_timer = QTimer()
        self.preview_timer.timeout.connect(self._cycle_preview_background)
        
        self._init_ui()
        self._check_dependencies()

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

    # Event handlers
    #endregion

    #region C_LOAD
    # Image loading, file I/O, drag-drop, display

    def _load_image(self, file_path):
        """Load and display an image."""
        try:
            self.current_image = Image.open(file_path).convert("RGB")
            self.current_image_path = file_path
            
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

    def _display_image(self, pil_image, boxes=None):
        """Display PIL image in preview with optional bounding boxes."""
        # Convert to QPixmap
        img_array = np.array(pil_image)
        h, w, ch = img_array.shape
        bytes_per_line = ch * w
        qimg = QImage(img_array.data, w, h, bytes_per_line, QImage.Format_RGB888)
        # Copy to detach from the numpy buffer (avoids dangling pointer if
        # img_array is garbage-collected before the pixmap is consumed)
        qimg = qimg.copy()
        pixmap = QPixmap.fromImage(qimg)
        
        # Draw bounding boxes if provided
        if boxes:
            painter = QPainter(pixmap)
            pen = QPen(QColor(0, 255, 0), 3)
            painter.setPen(pen)
            for box in boxes:
                x1, y1, x2, y2 = box
                painter.drawRect(x1, y1, x2-x1, y2-y1)
            painter.end()
        
        # Scale to fit
        scaled = pixmap.scaled(
            self.preview_label.size() * 0.95,
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation
        )
        self.preview_label.setPixmap(scaled)

    def _extract_theme_from_filename(self, filepath):
        """Extract theme words from filename."""
        filename = os.path.splitext(os.path.basename(filepath))[0]
        cleaned = re.sub(r'[_-]?(grid|composite|sheet|atlas|\d+x\d+|\d+)$', '', filename, flags=re.IGNORECASE)
        cleaned = re.sub(r'[_-]+', ' ', cleaned)
        if cleaned and not self.theme_edit.text():
            self.theme_edit.setText(cleaned.strip())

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

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent):
        urls = event.mimeData().urls()
        if not urls:
            event.ignore()
            return
        file_path = urls[0].toLocalFile()
        if file_path.lower().endswith(('.jpg', '.jpeg', '.bmp', '.png', '.webp')):
            self._load_image(file_path)
    #endregion

    #region C_DETECT
    # Item detection: grid, contour, color threshold

    def _detect_items(self):
        """Detect items in the image."""
        if not self.current_image:
            self._set_status("No image loaded", error=True)
            return
        
        method = self.detection_combo.currentText()
        
        if method == "Grid Split":
            self._detect_grid()
        elif method == "Contour (Auto)" and CV2_AVAILABLE:
            self._detect_contours()
        elif method == "Color Threshold" and CV2_AVAILABLE:
            self._detect_threshold()
        else:
            if not CV2_AVAILABLE:
                self._set_status("OpenCV required for contour detection. Using grid split.", error=True)
            self._detect_grid()

    def _detect_grid(self):
        """Simple grid-based detection."""
        rows = self.grid_rows_spin.value()
        cols = self.grid_cols_spin.value()
        w, h = self.current_image.size

        self.detected_items = []
        self.name_counts = {}

        for row in range(rows):
            for col in range(cols):
                # Use rounded boundaries so remainder pixels are distributed
                # across cells instead of being dropped from the last row/col.
                x1 = round(col * w / cols)
                y1 = round(row * h / rows)
                x2 = round((col + 1) * w / cols)
                y2 = round((row + 1) * h / rows)

                cell_img = self.current_image.crop((x1, y1, x2, y2))
                idx = row * cols + col + 1

                self.detected_items.append({
                    "image": cell_img,
                    "name": f"item_{idx:02d}",
                    "original_name": f"item_{idx:02d}",
                    "bbox": (x1, y1, x2, y2),
                    "ocr_text": "",
                    "row": row,
                    "col": col
                })
        
        self._update_preview_with_boxes()
        self._refresh_items_display()
        self._set_status(f"Detected {len(self.detected_items)} items (grid {rows}x{cols})")

    def _detect_contours(self):
        """Contour-based detection for items on white/grey background."""
        if not CV2_AVAILABLE:
            self._detect_grid()
            return
        
        img_array = np.array(self.current_image)
        gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)
        
        # Threshold to find non-white areas
        thresh_val = self.threshold_spin.value()
        _, binary = cv2.threshold(gray, thresh_val, 255, cv2.THRESH_BINARY_INV)
        
        # Find contours
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        min_area = self.min_area_spin.value()
        self.detected_items = []
        self.name_counts = {}
        
        # Sort contours by position (top-left to bottom-right)
        bboxes = []
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area >= min_area:
                x, y, w, h = cv2.boundingRect(cnt)
                bboxes.append((x, y, x+w, y+h, cnt))

        # Sort by row then column. Row bucket is derived from the median item
        # height so items taller than the old hardcoded 100px don't split across
        # buckets and break reading order.
        if bboxes:
            median_h = sorted(b[3] - b[1] for b in bboxes)[len(bboxes) // 2]
            row_bucket = max(median_h, 1)
        else:
            row_bucket = 100
        bboxes.sort(key=lambda b: (b[1] // row_bucket, b[0]))
        
        for idx, (x1, y1, x2, y2, cnt) in enumerate(bboxes):
            # Add padding
            pad = 10
            x1 = max(0, x1 - pad)
            y1 = max(0, y1 - pad)
            x2 = min(self.current_image.width, x2 + pad)
            y2 = min(self.current_image.height, y2 + pad)
            
            cell_img = self.current_image.crop((x1, y1, x2, y2))
            
            self.detected_items.append({
                "image": cell_img,
                "name": f"item_{idx+1:02d}",
                "original_name": f"item_{idx+1:02d}",
                "bbox": (x1, y1, x2, y2),
                "ocr_text": "",
                "contour": cnt
            })
        
        self._update_preview_with_boxes()
        self._refresh_items_display()
        self._set_status(f"Detected {len(self.detected_items)} items (contour)")

    def _detect_threshold(self):
        """Color threshold detection using HSV color space.

        Unlike the grayscale contour method, this detects items based on
        color saturation and value, making it better for items whose
        brightness is similar to the background but have distinct color.
        """
        if not CV2_AVAILABLE:
            self._detect_grid()
            return

        img_array = np.array(self.current_image)
        hsv = cv2.cvtColor(img_array, cv2.COLOR_RGB2HSV)

        # Saturation channel: grey/white background has very low saturation.
        # Value channel: white background has very high value.
        # Items are either colored (high saturation) or darker (lower value).
        thresh_val = self.threshold_spin.value()
        sat = hsv[:, :, 1]
        val = hsv[:, :, 2]
        # Foreground = colored pixels (sat > 30) OR dark pixels (val < thresh_val)
        binary = cv2.bitwise_or(
            cv2.threshold(sat, 30, 255, cv2.THRESH_BINARY)[1],
            cv2.threshold(val, thresh_val, 255, cv2.THRESH_BINARY_INV)[1]
        )

        # Morphological cleanup to consolidate item regions
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=2)

        # Find contours on the color-based mask
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        min_area = self.min_area_spin.value()
        self.detected_items = []
        self.name_counts = {}

        bboxes = []
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area >= min_area:
                x, y, w, h = cv2.boundingRect(cnt)
                bboxes.append((x, y, x + w, y + h, cnt))

        # Sort by row then column (same adaptive bucketing as contour)
        if bboxes:
            median_h = sorted(b[3] - b[1] for b in bboxes)[len(bboxes) // 2]
            row_bucket = max(median_h, 1)
        else:
            row_bucket = 100
        bboxes.sort(key=lambda b: (b[1] // row_bucket, b[0]))

        for idx, (x1, y1, x2, y2, cnt) in enumerate(bboxes):
            pad = 10
            x1 = max(0, x1 - pad)
            y1 = max(0, y1 - pad)
            x2 = min(self.current_image.width, x2 + pad)
            y2 = min(self.current_image.height, y2 + pad)

            cell_img = self.current_image.crop((x1, y1, x2, y2))

            self.detected_items.append({
                "image": cell_img,
                "name": f"item_{idx+1:02d}",
                "original_name": f"item_{idx+1:02d}",
                "bbox": (x1, y1, x2, y2),
                "ocr_text": "",
                "contour": cnt
            })

        self._update_preview_with_boxes()
        self._refresh_items_display()
        self._set_status(f"Detected {len(self.detected_items)} items (color threshold)")
    #endregion

    #region C_OCR
    # OCR text recognition and label matching

    def _run_ocr(self):
        """Run OCR on the FULL source image to find text labels, then associate with detected items."""
        if not self.current_image:
            self._set_status("No image loaded", error=True)
            return
        
        if not self.detected_items:
            self._set_status("No items detected. Run detection first.", error=True)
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

        # Run OCR on the FULL source image to get all text regions with positions
        text_regions = []  # List of (text, x_center, y_center, bbox)

        try:
            # Initialize EasyOCR if needed (inside try so init errors are reported)
            if engine == "easyocr" and not self.easyocr_reader:
                self.easyocr_reader = easyocr.Reader(['en'], gpu=False)

            img_array = np.array(self.current_image)
            
            if engine == "tesseract" and OCR_AVAILABLE:
                # Use pytesseract with bounding box data
                ocr_data = pytesseract.image_to_data(self.current_image, output_type=pytesseract.Output.DICT)
                for i, text in enumerate(ocr_data['text']):
                    text = text.strip()
                    if text and len(text) > 1:  # Skip single chars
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
                # Use EasyOCR
                results = self.easyocr_reader.readtext(img_array)
                for (bbox_points, text, conf) in results:
                    text = text.strip()
                    if text and len(text) > 1:
                        # bbox_points is [[x1,y1], [x2,y1], [x2,y2], [x1,y2]]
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

            # Reset naming state and clear stale OCR results from previous runs.
            # This prevents _vN suffixes from accumulating across repeated OCR runs
            # and ensures unmatched items don't keep labels from a prior pass.
            self.name_counts = {}
            for item in self.detected_items:
                item["ocr_text"] = ""
                item.pop("text_bbox", None)
                item["name"] = item.get("original_name", item["name"])

            # Associate each text label with the nearest item ABOVE it
            # Text labels are below items, so we find items where item.y2 < text.y_center
            for item in self.detected_items:
                item_bbox = item["bbox"]
                item_x_center = (item_bbox[0] + item_bbox[2]) // 2
                item_y_bottom = item_bbox[3]  # Bottom of item
                
                best_match = None
                best_score = float('inf')
                
                for text_region in text_regions:
                    text_x = text_region["x_center"]
                    text_y = text_region["y_center"]
                    
                    # Text should be BELOW the item (text_y > item_y_bottom)
                    if text_y <= item_y_bottom:
                        continue
                    
                    # Calculate horizontal distance (should be small - text centered under item)
                    x_dist = abs(text_x - item_x_center)
                    
                    # Calculate vertical distance (text should be close below item)
                    y_dist = text_y - item_y_bottom
                    
                    # Score: prefer close horizontal alignment and close vertical distance
                    # Weight horizontal more heavily since text should be centered
                    score = x_dist * 2 + y_dist
                    
                    # Only consider if horizontally aligned (within item width)
                    item_width = item_bbox[2] - item_bbox[0]
                    if x_dist < item_width * 0.75:  # Allow some tolerance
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
                        print(f"Matched item at {item_bbox} with text '{best_match['text']}'")
                else:
                    if self.debug_check.isChecked():
                        print(f"No OCR match for item at {item_bbox} (kept name '{item['name']}')")
        except Exception as e:
            if self.debug_check.isChecked():
                print(f"OCR error: {e}")
            self._set_status(f"OCR error: {e}", error=True)
            return
        
        self._refresh_items_display()
        self._set_status(f"OCR complete. Found {len(text_regions)} labels, matched to {len(self.detected_items)} items")

    def _clean_ocr_text(self, text):
        """Clean OCR text for filename use."""
        cleaned = re.sub(r'[^\w\s-]', '', text)
        cleaned = re.sub(r'\s+', '_', cleaned.strip())
        cleaned = cleaned.lower().strip('_')
        return cleaned
    #endregion

    #region C_NAME
    # Unique name generation and manual rename sync

    def _get_unique_name(self, base_name):
        """Get unique name with variant suffix.

        First occurrence gets no suffix. Subsequent duplicates get _v1, _v2, ...
        so variant numbering is consistent (first duplicate is _v1, not _v2).
        """
        prefix = self.prefix_edit.text()
        suffix = self.suffix_edit.text()
        full_name = f"{prefix}{base_name}{suffix}"

        if full_name not in self.name_counts:
            self.name_counts[full_name] = 1
            return full_name
        else:
            self.name_counts[full_name] += 1
            return f"{full_name}_v{self.name_counts[full_name] - 1}"

    def _update_item_name(self, idx, new_name):
        """Update item name and keep name_counts in sync.

        Decrements the count for the old name so a subsequent OCR run won't
        produce a colliding variant suffix.
        """
        if 0 <= idx < len(self.detected_items):
            old_name = self.detected_items[idx]["name"]
            if old_name in self.name_counts:
                self.name_counts[old_name] -= 1
                if self.name_counts[old_name] <= 0:
                    del self.name_counts[old_name]
            self.detected_items[idx]["name"] = new_name
            self.name_counts[new_name] = self.name_counts.get(new_name, 0) + 1
    #endregion

    #region C_MASK
    # Alpha mask computation, transparent square, edge gradient

    def _compute_alpha_mask(self, img_array, threshold):
        """Compute alpha mask for background removal.

        Uses flood fill from corners/edges to identify connected background,
        preserving white areas within the object. Applies morphological cleanup,
        connected-components analysis, and bright-edge artifact removal.

        Args:
            img_array: numpy array of the image (HxWxC, C>=3)
            threshold: brightness threshold for background detection (0-255)

        Returns:
            alpha: uint8 numpy array (HxW) with 255 for foreground, 0 for background
        """
        h, w = img_array.shape[:2]

        if CV2_AVAILABLE and len(img_array.shape) == 3 and img_array.shape[2] >= 3:
            rgb = img_array[:, :, :3]
            r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
            is_light = (r > threshold) & (g > threshold) & (b > threshold)

            # Create binary image for flood fill (light pixels = 255)
            light_binary = (is_light * 255).astype(np.uint8)
            flood_mask = np.zeros((h + 2, w + 2), dtype=np.uint8)

            # Flood fill from corners
            corners = [(0, 0), (w-1, 0), (0, h-1), (w-1, h-1)]
            for cx, cy in corners:
                if light_binary[cy, cx] == 255:
                    flood_mask[:] = 0
                    cv2.floodFill(light_binary, flood_mask, (cx, cy), 128)

            # Flood fill from edges (adaptive step based on image size)
            x_step = max(1, w // 10)
            for x in range(0, w, x_step):
                if light_binary[0, x] == 255:
                    flood_mask[:] = 0
                    cv2.floodFill(light_binary, flood_mask, (x, 0), 128)
                if light_binary[h-1, x] == 255:
                    flood_mask[:] = 0
                    cv2.floodFill(light_binary, flood_mask, (x, h-1), 128)
            y_step = max(1, h // 10)
            for y in range(0, h, y_step):
                if light_binary[y, 0] == 255:
                    flood_mask[:] = 0
                    cv2.floodFill(light_binary, flood_mask, (0, y), 128)
                if light_binary[y, w-1] == 255:
                    flood_mask[:] = 0
                    cv2.floodFill(light_binary, flood_mask, (w-1, y), 128)

            # Background is where flood fill marked (value 128)
            background_mask = (light_binary == 128).astype(np.uint8) * 255

            # Morphological cleanup
            kernel_small = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
            background_mask = cv2.dilate(background_mask, kernel_small, iterations=2)
            background_mask = cv2.erode(background_mask, kernel_small, iterations=1)
            background_mask = cv2.GaussianBlur(background_mask, (3, 3), 0)
            _, background_mask = cv2.threshold(background_mask, 127, 255, cv2.THRESH_BINARY)

            # Alpha: 255 for foreground, 0 for background
            alpha = 255 - background_mask

            # Remove small floating islands - keep only largest connected component
            num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(alpha, connectivity=8)
            if num_labels > 1:
                areas = stats[1:, cv2.CC_STAT_AREA]
                if len(areas) > 0:
                    largest_label = 1 + np.argmax(areas)
                    alpha = np.where(labels == largest_label, 255, 0).astype(np.uint8)

            # Remove bright outer edge artifacts
            alpha_eroded = cv2.erode(alpha, kernel_small, iterations=1)
            edge_pixels = (alpha > 0) & (alpha_eroded == 0)
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            bright_edge = edge_pixels & (gray > threshold - 10)
            alpha[bright_edge] = 0

            # Final cleanup
            alpha = cv2.GaussianBlur(alpha, (3, 3), 0)
            _, alpha = cv2.threshold(alpha, 127, 255, cv2.THRESH_BINARY)

            return alpha

        elif len(img_array.shape) == 3 and img_array.shape[2] >= 3:
            # Fallback without OpenCV - simple threshold
            r, g, b = img_array[:, :, 0], img_array[:, :, 1], img_array[:, :, 2]
            is_background = (r > threshold) & (g > threshold) & (b > threshold)
            return np.where(is_background, 0, 255).astype(np.uint8)

        else:
            # Can't process, return fully opaque
            return np.full((h, w), 255, dtype=np.uint8)

    @staticmethod
    def _apply_alpha(img_array, alpha):
        """Apply alpha channel to an image array, returning RGBA."""
        if img_array.shape[2] == 4:
            img_array[:, :, 3] = alpha
        else:
            img_array = np.dstack([img_array[:, :, :3], alpha])
        return img_array

    def _create_transparent_square_image(self, source_img, padding_percent):
        """Create a square image with transparent background, item centered with padding.
        
        Uses flood fill from corners to identify background, preserving white areas
        within the object. Applies morphological cleanup to remove halos.
        
        Args:
            source_img: PIL Image of the extracted item
            padding_percent: Percentage of padding (0.0 to 0.5)
        
        Returns:
            PIL Image in RGBA mode with transparent background
        """
        # Convert to RGBA if needed
        if source_img.mode != "RGBA":
            source_img = source_img.convert("RGBA")

        img_array = np.array(source_img)
        threshold = self.threshold_spin.value()

        # Compute alpha mask using the shared helper
        alpha = self._compute_alpha_mask(img_array, threshold)
        img_array = self._apply_alpha(img_array, alpha)

        # Create PIL image with transparency
        masked_img = Image.fromarray(img_array, mode="RGBA")
        
        # Find bounding box of non-transparent content
        bbox = masked_img.getbbox()
        if bbox:
            # Crop to content
            content = masked_img.crop(bbox)
        else:
            content = masked_img
        
        # Calculate square size with padding
        content_w, content_h = content.size
        max_dim = max(content_w, content_h)
        
        # Add padding
        padded_size = int(max_dim * (1 + 2 * padding_percent))
        
        # Create transparent square canvas
        square_img = Image.new("RGBA", (padded_size, padded_size), (0, 0, 0, 0))
        
        # Center the content
        paste_x = (padded_size - content_w) // 2
        paste_y = (padded_size - content_h) // 2
        
        # Paste content onto square canvas
        square_img.paste(content, (paste_x, paste_y), content)
        
        # Apply optional inner gradient edge (3px black fading inward)
        if self.edge_gradient_check.isChecked() and CV2_AVAILABLE:
            square_img = self._apply_edge_gradient(square_img)
        
        return square_img

    def _apply_edge_gradient(self, img):
        """Apply a configurable black gradient edge fading inward on the object.
        
        Creates a darkening effect at the edges of the object to give it
        more definition and separate it from any background.
        
        Args:
            img: PIL Image in RGBA mode
        
        Returns:
            PIL Image with gradient edge applied
        """
        img_array = np.array(img)
        h, w = img_array.shape[:2]
        
        if img_array.shape[2] != 4:
            return img
        
        alpha = img_array[:,:,3]
        rgb = img_array[:,:,:3].astype(np.float32)
        
        # Get configurable pixel falloff
        num_pixels = self.edge_gradient_spin.value()
        
        # Create distance map from edge of object
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        
        # Create gradient layers (configurable pixels inward)
        gradient_strength = np.ones((h, w), dtype=np.float32)
        
        # Generate darkness values from outer (darkest) to inner (lightest)
        for i in range(num_pixels):
            # Linear interpolation from 0.2 (outer, darkest) to 0.95 (inner, lightest)
            darkness = 0.2 + (0.75 * (i / max(1, num_pixels - 1)))
            eroded = cv2.erode(alpha, kernel, iterations=i+1)
            edge_band = (alpha > 0) & (eroded == 0)
            gradient_strength[edge_band] = darkness
        
        # Apply darkening to RGB channels where alpha > 0
        for c in range(3):
            rgb[:,:,c] = rgb[:,:,c] * gradient_strength
        
        # Reconstruct image
        rgb = np.clip(rgb, 0, 255).astype(np.uint8)
        result = np.dstack([rgb, alpha])
        
        return Image.fromarray(result, mode="RGBA")
    #endregion

    #region C_EXPORT
    # Export items as PNGs, auto-extract, clear all

    def _export_items(self):
        """Export detected items as square PNGs with transparent background."""
        if not self.detected_items:
            self._set_status("No items to export", error=True)
            return
        
        output_folder = self.output_folder_edit.text()
        if not output_folder:
            self._set_status("No output folder specified", error=True)
            return
        
        os.makedirs(output_folder, exist_ok=True)
        padding_percent = self.padding_spin.value() / 100.0
        
        exported = []
        for item in self.detected_items:
            safe_name = re.sub(r'[<>:"/\\|?*]', '_', item["name"])
            if not safe_name:
                safe_name = f"item_{item['bbox'][0]}_{item['bbox'][1]}"
            
            output_path = os.path.join(output_folder, f"{safe_name}.png")
            
            if os.path.exists(output_path):
                base, ext = os.path.splitext(output_path)
                counter = 1
                while os.path.exists(f"{base}_{counter}{ext}"):
                    counter += 1
                output_path = f"{base}_{counter}{ext}"
            
            try:
                # Create transparent, square, centered output image
                final_img = self._create_transparent_square_image(item["image"], padding_percent)
                final_img.save(output_path, "PNG")
                exported.append({
                    "name": item["name"],
                    "file": os.path.basename(output_path),
                    "ocr_text": item.get("ocr_text", ""),
                    "bbox": item["bbox"],
                    "output_size": final_img.size[0]
                })
            except Exception as e:
                if self.debug_check.isChecked():
                    print(f"Error saving: {e}")
        
        # Save log (guarded independently so a log write failure doesn't
        # mask the fact that the PNGs were already written)
        log_path = os.path.join(output_folder, "extraction_log.json")
        log_data = {
            "source_image": self.current_image_path,
            "extraction_date": datetime.now().isoformat(),
            "theme_words": self.theme_edit.text(),
            "detection_method": self.detection_combo.currentText(),
            "items": exported
        }

        try:
            with open(log_path, "w", encoding="utf-8") as f:
                json.dump(log_data, f, indent=2)
        except Exception as e:
            if self.debug_check.isChecked():
                print(f"Error writing log: {e}")
            self._set_status(f"Exported {len(exported)} items (log write failed: {e})", error=True)
            return

        self._set_status(f"Exported {len(exported)} items to {output_folder}")

    def _auto_extract(self):
        """Full automatic extraction."""
        self._detect_items()
        if self.detected_items and self.use_ocr_check.isChecked():
            self._run_ocr()

    def _clear_all(self):
        """Clear all data."""
        self._stop_preview_cycling()
        self.detected_items = []
        self.name_counts = {}
        self._refresh_items_display()
        if self.current_image:
            self._display_image(self.current_image)
        self._set_status("Cleared")
    #endregion

    #region C_PREVIEW
    # Preview thumbnails, background cycling, box overlay

    def _create_preview_thumbnail(self, source_img, bg_color):
        """Create a thumbnail with transparent background shown on colored canvas.
        
        Uses flood fill from edges to identify background, preserving white areas
        within the object. Same algorithm as export but for preview.
        
        Args:
            source_img: PIL Image of the item
            bg_color: Tuple (r, g, b) for background color
        
        Returns:
            PIL Image in RGB mode with item on colored background
        """
        # Create transparent version
        if source_img.mode != "RGBA":
            img = source_img.convert("RGBA")
        else:
            img = source_img.copy()

        img_array = np.array(img)
        threshold = self.threshold_spin.value()

        # Compute alpha mask using the shared helper
        alpha = self._compute_alpha_mask(img_array, threshold)
        img_array = self._apply_alpha(img_array, alpha)

        masked_img = Image.fromarray(img_array, mode="RGBA")
        
        # Create thumbnail (2x size for UI display)
        masked_img.thumbnail((128, 128), Image.LANCZOS)
        
        # Create colored background canvas
        canvas = Image.new("RGB", masked_img.size, bg_color)
        
        # Composite the masked image onto the colored background
        canvas.paste(masked_img, (0, 0), masked_img)
        
        return canvas

    def _update_preview_with_boxes(self):
        """Update preview with detection boxes."""
        if not self.current_image or not self.detected_items:
            return
        boxes = [item["bbox"] for item in self.detected_items]
        self._display_image(self.current_image, boxes)

    def _update_thumbnail_pixmaps(self):
        """Update only the thumbnail pixmaps without rebuilding the item list.

        This avoids destroying the QLineEdit name fields during background cycling.
        """
        bg_color = self.preview_bg_colors[self.preview_bg_index]
        for idx, thumb_label in enumerate(self.thumb_labels):
            if idx >= len(self.detected_items):
                break
            thumb = self._create_preview_thumbnail(self.detected_items[idx]["image"], bg_color)
            thumb_array = np.array(thumb)
            h, w, ch = thumb_array.shape
            qimg = QImage(thumb_array.data, w, h, ch * w, QImage.Format_RGB888)
            qimg = qimg.copy()  # detach from numpy buffer
            thumb_label.setPixmap(QPixmap.fromImage(qimg))

    def _cycle_preview_background(self):
        """Cycle through background colors for item preview.

        Skips cycling while a name field has focus to avoid destroying
        the QLineEdit the user is actively editing.
        """
        # Don't cycle while the user is typing in a name field
        focus_widget = QApplication.focusWidget()
        if isinstance(focus_widget, QLineEdit):
            return

        self.preview_bg_index = (self.preview_bg_index + 1) % len(self.preview_bg_colors)
        self._update_thumbnail_pixmaps()

    def _start_preview_cycling(self):
        """Start the background color cycling timer."""
        if not self.preview_timer.isActive():
            self.preview_timer.start(2000)  # 2 second interval

    def _stop_preview_cycling(self):
        """Stop the background color cycling timer."""
        self.preview_timer.stop()
    #endregion

    #region UI_BUILD
    # UI construction: panels, controls, menu, layout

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

    def _build_control_panel(self, parent_layout):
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
        
        # Row 2: Detection settings
        row2 = QHBoxLayout()
        
        row2.addWidget(QLabel("Detection:"))
        self.detection_combo = QComboBox()
        self.detection_combo.addItems(["Contour (Auto)", "Grid Split", "Color Threshold"])
        self.detection_combo.setFixedWidth(120)
        row2.addWidget(self.detection_combo)
        
        row2.addWidget(QLabel("Threshold:"))
        self.threshold_spin = QSpinBox()
        self.threshold_spin.setRange(1, 255)
        self.threshold_spin.setValue(240)
        self.threshold_spin.setFixedWidth(60)
        row2.addWidget(self.threshold_spin)
        
        row2.addWidget(QLabel("Min Area:"))
        self.min_area_spin = QSpinBox()
        self.min_area_spin.setRange(100, 100000)
        self.min_area_spin.setValue(5000)
        self.min_area_spin.setFixedWidth(80)
        row2.addWidget(self.min_area_spin)
        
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
        
        row2.addWidget(QLabel("Padding %:"))
        self.padding_spin = QSpinBox()
        self.padding_spin.setRange(0, 50)
        self.padding_spin.setValue(15)
        self.padding_spin.setFixedWidth(50)
        row2.addWidget(self.padding_spin)
        
        self.edge_gradient_check = QCheckBox("Edge Gradient")
        self.edge_gradient_check.setChecked(True)
        self.edge_gradient_check.setToolTip("Add black gradient edge fading inward")
        row2.addWidget(self.edge_gradient_check)
        
        row2.addWidget(QLabel("px:"))
        self.edge_gradient_spin = QSpinBox()
        self.edge_gradient_spin.setRange(1, 20)
        self.edge_gradient_spin.setValue(6)
        self.edge_gradient_spin.setFixedWidth(40)
        self.edge_gradient_spin.setToolTip("Edge gradient falloff in pixels")
        row2.addWidget(self.edge_gradient_spin)
        
        row2.addStretch()
        control_layout.addLayout(row2)
        
        # Row 3: Naming and OCR
        row3 = QHBoxLayout()
        
        row3.addWidget(QLabel("Prefix:"))
        self.prefix_edit = QLineEdit("item_metal_ingot_")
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
        
        detect_btn = QPushButton("Detect Items")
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
        
        export_btn = QPushButton("Export Items")
        export_btn.setStyleSheet(f"background-color: {COLOR_GREEN}; color: white;")
        export_btn.clicked.connect(self._export_items)
        row4.addWidget(export_btn)
        
        clear_btn = QPushButton("Clear")
        clear_btn.setStyleSheet(f"background-color: {COLOR_ORANGE}; color: white;")
        clear_btn.clicked.connect(self._clear_all)
        row4.addWidget(clear_btn)
        
        row4.addStretch()
        control_layout.addLayout(row4)
        
        parent_layout.addWidget(control_group)

    def _build_preview_panel(self, splitter):
        """Build the left preview panel."""
        preview_group = QGroupBox("Source Image - Drag Drop Image Here")
        preview_layout = QVBoxLayout(preview_group)
        
        # Image label
        self.preview_label = QLabel()
        self.preview_label.setAlignment(Qt.AlignCenter)
        self.preview_label.setMinimumSize(400, 400)
        self.preview_label.setStyleSheet(f"background-color: {COLOR_BG}; border: 2px dashed #444;")
        self.preview_label.setText("<font size=5 color=white>DRAG DROP IMAGE</font>")
        
        scroll = QScrollArea()
        scroll.setWidget(self.preview_label)
        scroll.setWidgetResizable(True)
        preview_layout.addWidget(scroll)
        
        # Info label
        self.info_label = QLabel("No image loaded")
        self.info_label.setStyleSheet(f"color: {COLOR_TEXT};")
        preview_layout.addWidget(self.info_label)
        
        splitter.addWidget(preview_group)

    def _build_items_panel(self, splitter):
        """Build the right items panel."""
        items_group = QGroupBox("Detected Items")
        items_layout = QVBoxLayout(items_group)
        
        # Scrollable list of items
        self.items_scroll = QScrollArea()
        self.items_scroll.setWidgetResizable(True)
        self.items_container = QWidget()
        self.items_layout = QVBoxLayout(self.items_container)
        self.items_layout.setAlignment(Qt.AlignTop)
        self.items_scroll.setWidget(self.items_container)
        
        items_layout.addWidget(self.items_scroll)
        splitter.addWidget(items_group)

    def _build_status_bar(self, parent_layout):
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
        
        save_action = QAction("Export Items", self)
        save_action.setShortcut("Ctrl+S")
        save_action.triggered.connect(self._export_items)
        file_menu.addAction(save_action)
    #endregion

    #region UI_STATUS
    # Status bar updates and items list refresh

    def _set_status(self, message, error=False):
        """Update status bar."""
        color = "red" if error else COLOR_TEXT
        self.status_label.setStyleSheet(f"color: {color};")
        self.status_label.setText(message)

    def _refresh_items_display(self):
        """Refresh the items list display with cycling background preview."""
        # Clear existing
        while self.items_layout.count():
            child = self.items_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        # Reset thumbnail label references
        self.thumb_labels = []

        if not self.detected_items:
            label = QLabel("No items detected")
            label.setStyleSheet(f"color: {COLOR_TEXT};")
            self.items_layout.addWidget(label)
            self._stop_preview_cycling()
            return

        # Start cycling if we have items
        self._start_preview_cycling()

        # Get current background color for preview
        bg_color = self.preview_bg_colors[self.preview_bg_index]

        for idx, item in enumerate(self.detected_items):
            frame = QFrame()
            frame.setFrameStyle(QFrame.Box)
            frame.setStyleSheet(f"background-color: #2a2a2a; border: 1px solid #444;")
            layout = QHBoxLayout(frame)

            # Create thumbnail with transparent background on colored canvas
            thumb = self._create_preview_thumbnail(item["image"], bg_color)
            thumb_array = np.array(thumb)
            h, w, ch = thumb_array.shape
            qimg = QImage(thumb_array.data, w, h, ch * w, QImage.Format_RGB888)
            qimg = qimg.copy()  # detach from numpy buffer
            pixmap = QPixmap.fromImage(qimg)

            thumb_label = QLabel()
            thumb_label.setPixmap(pixmap)
            layout.addWidget(thumb_label)
            self.thumb_labels.append(thumb_label)

            # Info
            info_layout = QVBoxLayout()

            name_edit = QLineEdit(item["name"])
            name_edit.setStyleSheet("background-color: black; color: white;")
            name_edit.textChanged.connect(lambda t, i=idx: self._update_item_name(i, t))
            info_layout.addWidget(name_edit)

            if item["ocr_text"]:
                ocr_label = QLabel(f"OCR: {item['ocr_text']}")
                ocr_label.setStyleSheet("color: #888;")
                info_layout.addWidget(ocr_label)

            bbox = item["bbox"]
            pos_label = QLabel(f"Pos: ({bbox[0]}, {bbox[1]}) Size: {bbox[2]-bbox[0]}x{bbox[3]-bbox[1]}")
            pos_label.setStyleSheet("color: #666;")
            info_layout.addWidget(pos_label)

            layout.addLayout(info_layout, 1)
            self.items_layout.addWidget(frame)
    #endregion


#region ENTRY
# Application entry point
def main():
    app = QApplication(sys.argv)
    if DARKSTYLE_AVAILABLE:
        app.setStyleSheet(qdarkstyle.load_stylesheet_pyqt5())
    window = ItemMetalExtractUI()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
#endregion
