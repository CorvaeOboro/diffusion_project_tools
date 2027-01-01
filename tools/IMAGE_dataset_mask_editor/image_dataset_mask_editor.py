"""
IMAGE DATASET MASK EDITOR
A  tool for quickly creating and managing non-destructive inpaint masks for image datasets.

FEATURES:
- Browse to a folder of images
- Navigate images with arrow keys (Left/Right for previous/next)
- Paint transparent red overlay for "INPAINT REMOVE" areas
- Masks stored as binary black/white images in organized folder structure
- Each image gets a subfolder matching its filename
- Masks automatically saved and reloaded when navigating

FOLDER STRUCTURE:
source_folder/
  image1.png
  image1__png/
    inpaint_mask.png  (binary black/white mask)
  image1.jpg
  image1__jpg/
    inpaint_mask.png
  ...

The subfolder name includes the file extension so that two source images
sharing the same stem (e.g. image1.png and image1.jpg) do not collide on
the same inpaint_mask.png. Masks saved by older versions of this tool
under the legacy "image1/inpaint_mask.png" layout are still loaded as a
read-only fallback.

USAGE:
1. Click "Browse Folder" to select image dataset folder
2. Use Left/Right arrow keys to navigate images
3. Paint with left mouse button to mark areas for inpainting (red overlay)
4. Right-click (or press 'E' for sticky eraser mode) to erase masked areas
5. Masks auto-save when switching images
6. Press 'Ctrl+C' to clear current mask (confirms first)
7. Press 'Ctrl+S' to manually save current mask

VERSION::202600808
"""

#region IMPORTS
import sys
import os
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QFileDialog, QGraphicsView, QGraphicsScene,
    QGraphicsPixmapItem, QSlider, QGroupBox, QMessageBox
)
from PyQt5.QtGui import (
    QPixmap, QImage, QImageReader, QPainter, QColor, QPen, QBrush, QCursor
)
from PyQt5.QtCore import Qt, QRectF
import numpy as np
#endregion


#region CANVAS
class MaskEditorCanvas(QGraphicsView):
    """Canvas for displaying image and painting mask overlay"""

    #region INIT
    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = QGraphicsScene(self)
        self.setScene(self.scene)

        # Image and mask data
        self.current_image = None  # QImage
        self.current_mask = None   # QImage (grayscale)
        self.image_path = None
        self.dirty = False  # True when the in-memory mask has unsaved edits

        # Painting state
        self.is_painting = False
        self.brush_size = 20
        self.last_paint_pos = None
        self.eraser_mode = False  # when True, left-click paints white (keep)
        self.painting_erase = False  # whether the current stroke is an erase

        # Display items. The source image and the red mask overlay are kept
        # as two stacked QGraphicsPixmapItems so that painting only needs to
        # regenerate the small mask-overlay pixmap (update_mask_overlay)
        # instead of rebuilding a full-image numpy composite on every mouse
        # move (the old update_display path).
        self.image_item = None         # QGraphicsPixmapItem for the source
        self.mask_overlay_item = None  # QGraphicsPixmapItem for the red tint

        # Display settings
        self.setRenderHint(QPainter.Antialiasing)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setBackgroundBrush(Qt.black)
        self.setDragMode(QGraphicsView.NoDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)

        # Middle-button pan state
        self._pan_last = None
        self._zoom = 1.0
    #endregion

    #region LOAD
    # Image + mask loading, path resolution, and blank-mask creation.
    def load_image(self, image_path):
        """Load image and its associated mask if it exists.

        Returns True on success, False on failure. On failure all stale
        state (image, mask, path) is cleared so a subsequent save_mask()
        cannot write the previous image's mask to a new path.

        EXIF orientation is honored via QImageReader.setAutoTransform so
        camera JPEGs display (and are masked) in their intended orientation.
        """
        # Use QImageReader with auto-transform so EXIF orientation is applied.
        reader = QImageReader(image_path)
        reader.setAutoTransform(True)
        img = reader.read()
        if img.isNull():
            print(f"[ERROR] Failed to load image: {image_path} "
                  f"({reader.errorString()})")
            # Clear stale state so we never cross-save a previous mask.
            self.current_image = None
            self.current_mask = None
            self.image_path = None
            self.scene.clear()
            return False

        self.current_image = img
        self.image_path = image_path

        # Initialize or load mask. Try the current path scheme first, then
        # fall back to the legacy stem-only layout so masks saved by older
        # versions of this tool are still picked up.
        mask_path = self.get_mask_path(image_path)
        legacy_path = self.get_legacy_mask_path(image_path)
        loaded_mask = None
        for candidate in (mask_path, legacy_path):
            if not os.path.exists(candidate):
                continue
            m = QImage(candidate)
            # Validate: must be loadable and match the source image size,
            # otherwise the numpy reshape in update_display would misalign
            # or raise.
            if not m.isNull() and m.size() == self.current_image.size():
                loaded_mask = m.convertToFormat(QImage.Format_Grayscale8)
                print(f"[INFO] Loaded existing mask: {candidate}")
                break
            else:
                print(f"[WARN] Mask ignored (corrupt or size mismatch): {candidate}")

        if loaded_mask is not None:
            self.current_mask = loaded_mask
        else:
            self.current_mask = self._blank_mask(self.current_image.size())
            print(f"[INFO] Created new mask for: {image_path}")

        self.dirty = False  # fresh load, nothing unsaved
        self.update_display()
        return True

    @staticmethod
    def _blank_mask(size):
        """Create a new blank mask (white = keep, black = remove)."""
        mask = QImage(size, QImage.Format_Grayscale8)
        mask.fill(255)
        return mask

    def get_mask_path(self, image_path):
        """Get the mask file path for a given image.

        The subfolder name includes the file extension so that two source
        images sharing the same stem (e.g. ``img.png`` and ``img.jpg``) do
        not collide on the same ``inpaint_mask.png``. The suffix pattern
        ``name__ext`` also avoids a Windows file/folder name collision with
        the source file itself.
        """
        base_dir = os.path.dirname(image_path)
        filename = os.path.basename(image_path)
        name_without_ext, ext = os.path.splitext(filename)
        ext_no_dot = ext.lstrip('.').lower() or 'noext'

        # Create subfolder structure: image_name__ext/inpaint_mask.png
        mask_dir = os.path.join(base_dir, f"{name_without_ext}__{ext_no_dot}")
        mask_path = os.path.join(mask_dir, "inpaint_mask.png")

        return mask_path

    def get_legacy_mask_path(self, image_path):
        """Return the old-style mask path (stem-only subfolder).

        Used only as a read fallback so masks saved by previous versions
        of this tool are still loaded. New saves always use
        :meth:`get_mask_path`.
        """
        base_dir = os.path.dirname(image_path)
        name_without_ext = os.path.splitext(os.path.basename(image_path))[0]
        return os.path.join(base_dir, name_without_ext, "inpaint_mask.png")
    #endregion

    #region RENDER
    # Scene display: full rebuild (load) and lightweight overlay refresh (paint).
    def update_display(self):
        """Rebuild the scene from scratch.

        Called on image load / clear / resize-driven refresh. Creates (or
        resets) the two stacked pixmap items: the source image on the
        bottom and the red mask overlay on top, then fits the view. The
        per-stroke paint path uses :meth:`update_mask_overlay` instead,
        which only refreshes the overlay pixmap and does not touch the
        source image or call fitInView (avoiding jitter and a full-image
        composite rebuild on every mouse move).
        """
        self.scene.clear()
        self.image_item = None
        self.mask_overlay_item = None

        if self.current_image is None:
            return

        # Bottom layer: the source image (fully opaque).
        self.image_item = self.scene.addPixmap(
            QPixmap.fromImage(self.current_image)
        )

        # Top layer: the red mask overlay (semi-transparent where mask is
        # black). Created even if current_mask is None so the stacking order
        # is stable; update_mask_overlay fills it in.
        self.mask_overlay_item = self.scene.addPixmap(QPixmap())
        self.update_mask_overlay()

        self.setSceneRect(QRectF(0, 0,
                                 self.current_image.width(),
                                 self.current_image.height()))
        self.reset_zoom()

    def update_mask_overlay(self):
        """Refresh only the red mask overlay pixmap from the current mask.

        This is the hot path called from paint_mask / clear_mask. It builds
        an RGBA array where masked (black) pixels become semi-transparent
        red and unmasked pixels are fully transparent, then sets it on the
        overlay item. The source image item is never touched here.
        """
        if self.mask_overlay_item is None:
            return
        if self.current_mask is None:
            self.mask_overlay_item.setPixmap(QPixmap())
            return

        w = self.current_mask.width()
        h = self.current_mask.height()
        # Grayscale8 -> numpy (h, w, 1)
        mask_arr = self.qimage_to_numpy(
            self.current_mask.convertToFormat(QImage.Format_Grayscale8)
        )[:, :, 0]

        # Build RGBA overlay: red 50% where mask<128, transparent elsewhere.
        overlay = np.zeros((h, w, 4), dtype=np.uint8)
        remove = mask_arr < 128
        overlay[remove, 0] = 255  # R
        overlay[remove, 3] = 128  # ~50% alpha

        overlay_img = self.numpy_to_qimage(overlay)
        self.mask_overlay_item.setPixmap(QPixmap.fromImage(overlay_img))
    #endregion

    #region PAINT
    # Core mask painting: draws continuous strokes (paint) or recovery (erase).
    def paint_mask(self, pos, prev_pos=None, erase=False):
        """Paint on mask at given position.

        If prev_pos is supplied, a continuous stroke is drawn between the
        previous and current positions so that fast mouse drags produce a
        connected mask instead of a row of disconnected dots.

        When erase is True, white (keep) is painted instead of black
        (remove), recovering previously masked areas.
        """
        if self.current_mask is None:
            return

        # Map view positions to scene/image coordinates
        scene_pos = self.mapToScene(pos.toPoint())
        x = int(scene_pos.x())
        y = int(scene_pos.y())

        # Paint on mask: black = remove, white = keep (erase)
        color = QColor(255, 255, 255) if erase else QColor(0, 0, 0)
        painter = QPainter(self.current_mask)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setBrush(color)

        if prev_pos is not None:
            prev_scene = self.mapToScene(prev_pos.toPoint())
            x0 = int(prev_scene.x())
            y0 = int(prev_scene.y())
            # Draw a thick rounded line between the two samples so the
            # stroke stays continuous regardless of mouse sampling rate.
            pen = QPen(color, self.brush_size,
                       Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(pen)
            painter.drawLine(x0, y0, x, y)
        else:
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(
                x - self.brush_size // 2,
                y - self.brush_size // 2,
                self.brush_size,
                self.brush_size
            )
        painter.end()

        self.dirty = True
        self.update_mask_overlay()
    #endregion

    #region MOUSE
    # Mouse event handlers: paint on left/right, pan on middle.
    def mousePressEvent(self, event):
        """Handle mouse press for painting.

        Left button paints (or erases if eraser_mode is on). Right button
        always erases regardless of the current mode, as a quick modifier.
        Middle button starts a pan gesture.
        """
        if event.button() == Qt.LeftButton:
            self.is_painting = True
            self.painting_erase = self.eraser_mode
            self.paint_mask(event.pos(), prev_pos=None,
                            erase=self.painting_erase)
            self.last_paint_pos = event.pos()
        elif event.button() == Qt.RightButton:
            self.is_painting = True
            self.painting_erase = True
            self.paint_mask(event.pos(), prev_pos=None, erase=True)
            self.last_paint_pos = event.pos()
        elif event.button() == Qt.MiddleButton:
            self._pan_last = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        """Handle mouse move for painting / panning"""
        if self.is_painting and (event.buttons() & (Qt.LeftButton | Qt.RightButton)):
            # Pass the previous position so a continuous stroke is drawn
            # between the last sample and this one. Keep the erase state
            # chosen at press time so a drag stays consistent.
            self.paint_mask(event.pos(), prev_pos=self.last_paint_pos,
                            erase=self.painting_erase)
            self.last_paint_pos = event.pos()
        elif self._pan_last is not None and (event.buttons() & Qt.MiddleButton):
            delta = event.pos() - self._pan_last
            self._pan_last = event.pos()
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().value() - delta.y())
        else:
            # Update the brush-size cursor preview when not painting/panning.
            self._update_brush_cursor()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        """Handle mouse release"""
        if event.button() in (Qt.LeftButton, Qt.RightButton):
            self.is_painting = False
            self.painting_erase = False
            self.last_paint_pos = None
        elif event.button() == Qt.MiddleButton:
            self._pan_last = None
            self.unsetCursor()
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        """Clear the brush cursor when the pointer leaves the canvas."""
        self.unsetCursor()
        super().leaveEvent(event)
    #endregion

    #region CURSOR
    # Brush-size cursor preview: a zoom-scaled circle following the pointer.
    def _update_brush_cursor(self):
        """Set a cursor showing a circle the size of the current brush.

        The brush radius is in scene/image pixels; scale by the current
        zoom so the on-screen circle matches the actual paint footprint.
        """
        if self.current_mask is None:
            self.unsetCursor()
            return
        d = max(2, int(round(self.brush_size * self._zoom)))
        # Bounded so we don't build a huge pixmap for very large brushes.
        d = min(d, 256)
        pixmap = QPixmap(d, d)
        pixmap.fill(Qt.transparent)
        p = QPainter(pixmap)
        p.setRenderHint(QPainter.Antialiasing, True)
        # White fill + black outline so the circle is visible on both light
        # and dark image regions.
        p.setBrush(QBrush(QColor(255, 255, 255, 80)))
        p.setPen(QPen(QColor(0, 0, 0, 200), 1))
        p.drawEllipse(0, 0, d - 1, d - 1)
        p.end()
        self.setCursor(QCursor(pixmap))
    #endregion

    #region VIEW
    # Zoom, pan-reset, and resize handling for the graphics view.
    def wheelEvent(self, event):
        """Ctrl+wheel zooms; plain wheel scrolls (default)."""
        if event.modifiers() & Qt.ControlModifier:
            # angleDelta() is in 1/8-degree units; /120 gives notch steps.
            steps = event.angleDelta().y() / 120.0
            zoom = 1.0 + steps * 0.15
            self._zoom *= zoom
            self.scale(zoom, zoom)
            event.accept()
        else:
            super().wheelEvent(event)

    def reset_zoom(self):
        """Reset the view to fit the current scene (used on image load)."""
        if self.current_image is not None:
            self._zoom = 1.0
            self.resetTransform()
            self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)

    def resizeEvent(self, event):
        """Handle window resize.

        Only re-fits the view when the user has not zoomed in, so that a
        window resize does not destroy an intentional zoom level.
        """
        super().resizeEvent(event)
        if self.current_image is not None and self._zoom == 1.0:
            self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)
    #endregion

    #region SAVE
    # Mask persistence (atomic write) and full clear (reset to white).
    def save_mask(self):
        """Save current mask to disk.

        Only writes when the mask is dirty; returns True without doing
        anything if there are no unsaved edits (or if there is no mask to
        save). The dirty flag is cleared on a successful write.
        """
        if self.current_mask is None or self.image_path is None:
            return False
        if not self.dirty:
            return True  # nothing to do, treat as success

        mask_path = self.get_mask_path(self.image_path)
        mask_dir = os.path.dirname(mask_path)

        # Create directory if it doesn't exist
        try:
            os.makedirs(mask_dir, exist_ok=True)
        except OSError as e:
            print(f"[ERROR] Cannot create mask directory {mask_dir}: {e}")
            return False

        # Atomic write: save to a temp file first, then os.replace onto the
        # final path. This avoids leaving a truncated/corrupt mask PNG if the
        # process is killed or the disk fills mid-write.
        tmp_path = mask_path + ".tmp"
        success = self.current_mask.save(tmp_path, "PNG")
        if success:
            try:
                os.replace(tmp_path, mask_path)
            except OSError as e:
                print(f"[ERROR] Failed to finalize mask file: {e}")
                # Clean up the orphaned temp file if replace failed.
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                success = False

        if success:
            self.dirty = False
            print(f"[INFO] Saved mask: {mask_path}")
        else:
            print(f"[ERROR] Failed to save mask: {mask_path}")

        return success

    def clear_mask(self):
        """Clear current mask (reset to all white/keep)"""
        if self.current_mask is not None:
            self.current_mask.fill(255)
            self.dirty = True
            self.update_mask_overlay()
            print("[INFO] Mask cleared")
    #endregion

    #region CONV
    # QImage <-> numpy array conversion helpers (stride-safe).
    @staticmethod
    def qimage_to_numpy(qimage):
        """Convert a QImage to an (h, w, 4) uint8 numpy array (RGBA).

        Uses bytesPerLine (not width*4) as the row stride so the reshape is
        correct even when Qt pads rows, and copies the result so the buffer
        outlives the QImage.
        """
        qimage = qimage.convertToFormat(QImage.Format_RGBA8888)
        ptr = qimage.constBits()
        ptr.setsize(qimage.byteCount())
        h = qimage.height()
        w = qimage.width()
        bpl = qimage.bytesPerLine()
        arr = np.frombuffer(ptr, np.uint8).reshape(h, bpl)
        # bpl may be > w*4 if Qt padded the row; trim to the real pixels.
        return arr[:, :w * 4].reshape(h, w, 4).copy()

    @staticmethod
    def numpy_to_qimage(arr):
        """Convert an (h, w, 4) uint8 RGBA numpy array to a QImage.

        The array is forced C-contiguous before constructing the QImage so
        the stride assumption (4*w bytes per row) holds.
        """
        arr = np.ascontiguousarray(arr)
        h, w, c = arr.shape
        img = QImage(arr.data, w, h, 4 * w, QImage.Format_RGBA8888)
        return img.copy()
    #endregion
#endregion


#region WINDOW
class ImageDatasetMaskEditor(QMainWindow):
    """Main window for image dataset mask editor"""

    #region INIT
    # Supported image extensions (constant configuration, not per-instance).
    IMAGE_EXTENSIONS = frozenset({'.png', '.jpg', '.jpeg', '.bmp', '.tiff', '.webp'})

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Image Dataset Mask Editor - Inpaint Tool")
        self.resize(1200, 800)

        # Dataset state
        self.dataset_folder = None
        self.image_files = []
        self.current_index = -1

        self.init_ui()
        self.apply_dark_theme()

    def init_ui(self):
        """Initialize user interface"""
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout()
        central_widget.setLayout(main_layout)

        # Top controls
        controls_layout = QHBoxLayout()

        # Browse button
        self.browse_btn = QPushButton("Browse Folder")
        self.browse_btn.clicked.connect(self.browse_folder)
        controls_layout.addWidget(self.browse_btn)

        # Navigation buttons
        self.prev_btn = QPushButton("Previous (Left Arrow)")
        self.prev_btn.clicked.connect(self.previous_image)
        self.prev_btn.setEnabled(False)
        controls_layout.addWidget(self.prev_btn)

        self.next_btn = QPushButton("Next (Right Arrow)")
        self.next_btn.clicked.connect(self.next_image)
        self.next_btn.setEnabled(False)
        controls_layout.addWidget(self.next_btn)

        # Clear mask button
        self.clear_btn = QPushButton("Clear Mask (Ctrl+C)")
        self.clear_btn.clicked.connect(self.clear_mask)
        self.clear_btn.setEnabled(False)
        controls_layout.addWidget(self.clear_btn)

        # Save mask button
        self.save_btn = QPushButton("Save Mask (Ctrl+S)")
        self.save_btn.clicked.connect(self.save_mask)
        self.save_btn.setEnabled(False)
        controls_layout.addWidget(self.save_btn)

        # Eraser toggle button (also bound to 'E'). When checked, left-click
        # paints white (keep); right-click always erases regardless.
        self.eraser_btn = QPushButton("Eraser (E)")
        self.eraser_btn.setCheckable(True)
        self.eraser_btn.toggled.connect(self.toggle_eraser)
        self.eraser_btn.setEnabled(False)
        controls_layout.addWidget(self.eraser_btn)

        controls_layout.addStretch()
        main_layout.addLayout(controls_layout)

        # Info label
        self.info_label = QLabel("No folder selected. Click 'Browse Folder' to begin.")
        self.info_label.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(self.info_label)

        # Canvas
        self.canvas = MaskEditorCanvas(self)
        main_layout.addWidget(self.canvas)

        # Brush controls
        brush_group = QGroupBox("Brush Settings")
        brush_layout = QHBoxLayout()

        brush_layout.addWidget(QLabel("Brush Size:"))
        self.brush_slider = QSlider(Qt.Horizontal)
        self.brush_slider.setMinimum(5)
        self.brush_slider.setMaximum(100)
        self.brush_slider.setValue(20)
        self.brush_slider.valueChanged.connect(self.update_brush_size)
        brush_layout.addWidget(self.brush_slider)

        self.brush_size_label = QLabel("20")
        brush_layout.addWidget(self.brush_size_label)

        brush_group.setLayout(brush_layout)
        main_layout.addWidget(brush_group)

        # Status bar
        self.statusBar().showMessage("Ready")
    #endregion

    #region DATASET
    # Folder browsing, dataset loading, and current-image loading.
    def browse_folder(self):
        """Browse for dataset folder"""
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Image Dataset Folder",
            "",
            QFileDialog.ShowDirsOnly
        )

        if folder:
            self.load_dataset(folder)

    def load_dataset(self, folder):
        """Load all images from dataset folder"""
        self.dataset_folder = folder
        self.image_files = []

        # Find all image files
        for filename in sorted(os.listdir(folder)):
            filepath = os.path.join(folder, filename)
            if os.path.isfile(filepath):
                ext = os.path.splitext(filename)[1].lower()
                if ext in self.IMAGE_EXTENSIONS:
                    self.image_files.append(filepath)

        if self.image_files:
            self.current_index = 0
            self.load_current_image()
            self.prev_btn.setEnabled(True)
            self.next_btn.setEnabled(True)
            self.clear_btn.setEnabled(True)
            self.save_btn.setEnabled(True)
            self.eraser_btn.setEnabled(True)
            self.statusBar().showMessage(f"Loaded {len(self.image_files)} images from {folder}")
        else:
            self.info_label.setText(f"No images found in {folder}")
            self.statusBar().showMessage("No images found in selected folder")

    def load_current_image(self):
        """Load the current image and its mask"""
        if 0 <= self.current_index < len(self.image_files):
            image_path = self.image_files[self.current_index]
            success = self.canvas.load_image(image_path)

            if success:
                filename = os.path.basename(image_path)
                self.info_label.setText(
                    f"Image {self.current_index + 1} / {len(self.image_files)}: {filename}"
                )
                self.statusBar().showMessage(f"Loaded: {filename}")
            else:
                self.info_label.setText(
                    f"Image {self.current_index + 1} / {len(self.image_files)}: "
                    f"FAILED to load {os.path.basename(image_path)}"
                )
                self.statusBar().showMessage(f"Failed to load: {image_path}")

        # Keep the navigation buttons in sync with the actual index so
        # they are disabled at the ends instead of being silent no-ops.
        n = len(self.image_files)
        self.prev_btn.setEnabled(0 <= self.current_index - 1 < n)
        self.next_btn.setEnabled(0 <= self.current_index + 1 < n)
    #endregion

    #region NAV
    # Previous/next image navigation (saves current mask before switching).
    def previous_image(self):
        """Navigate to previous image"""
        if self.current_index > 0:
            # Save current mask before switching; abort navigation on
            # failure so the unsaved mask is not left behind silently.
            if not self.canvas.save_mask():
                if self.canvas.dirty:
                    self.statusBar().showMessage(
                        "Failed to save current mask - navigation aborted")
                    return
            self.current_index -= 1
            self.load_current_image()

    def next_image(self):
        """Navigate to next image"""
        if self.current_index < len(self.image_files) - 1:
            if not self.canvas.save_mask():
                if self.canvas.dirty:
                    self.statusBar().showMessage(
                        "Failed to save current mask - navigation aborted")
                    return
            self.current_index += 1
            self.load_current_image()
    #endregion

    #region MASKOPS
    # Mask operations triggered from the UI: clear, save, brush size, eraser.
    def clear_mask(self):
        """Clear current mask (with confirmation, since it is destructive)."""
        reply = QMessageBox.question(
            self,
            "Clear mask",
            "Reset the current mask to all-white (keep everything)?\n"
            "This discards all painted areas for the current image.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.canvas.clear_mask()
            self.statusBar().showMessage("Mask cleared")

    def save_mask(self):
        """Manually save current mask"""
        if self.canvas.save_mask():
            self.statusBar().showMessage("Mask saved successfully")
        else:
            self.statusBar().showMessage("Failed to save mask")

    def update_brush_size(self, value):
        """Update brush size"""
        self.canvas.brush_size = value
        self.brush_size_label.setText(str(value))
        self.canvas._update_brush_cursor()

    def toggle_eraser(self, checked):
        """Toggle eraser mode on the canvas and reflect it in the UI."""
        self.canvas.eraser_mode = checked
        self.eraser_btn.setText("Eraser On (E)" if checked else "Eraser (E)")
        self.statusBar().showMessage(
            "Eraser mode on" if checked else "Eraser mode off (painting)")
    #endregion

    #region KEYS
    # Keyboard shortcuts and window close handling.
    def keyPressEvent(self, event):
        """Handle keyboard shortcuts.

        Save/clear require Ctrl so that bare keypresses are not accidentally
        intercepted (and so future text-entry widgets keep working). Clear
        is destructive, so it asks for confirmation first. 'E' toggles the
        eraser.
        """
        if event.key() == Qt.Key_Left:
            self.previous_image()
        elif event.key() == Qt.Key_Right:
            self.next_image()
        elif event.key() == Qt.Key_S and (event.modifiers() & Qt.ControlModifier):
            self.save_mask()
        elif event.key() == Qt.Key_C and (event.modifiers() & Qt.ControlModifier):
            self.clear_mask()
        elif event.key() == Qt.Key_E and not (event.modifiers() & Qt.ControlModifier):
            self.eraser_btn.toggle()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        """Save the current mask (if dirty) before the window closes.

        Without this, any edits made on the last viewed image are lost
        because navigation is the only other trigger for save_mask.
        """
        if self.canvas is not None and self.canvas.dirty:
            if self.canvas.save_mask():
                event.accept()
            else:
                # Save failed - let the user decide whether to discard.
                reply = QMessageBox.warning(
                    self,
                    "Unsaved mask",
                    "The current mask could not be saved. Discard and close anyway?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if reply == QMessageBox.Yes:
                    event.accept()
                else:
                    event.ignore()
        else:
            event.accept()
    #endregion

    #region THEME
    # Dark stylesheet applied to the main window and child widgets.
    def apply_dark_theme(self):
        """Apply dark theme to the application"""
        dark_stylesheet = """
            QWidget {
                background-color: #181818;
                color: #e0e0e0;
            }
            QMainWindow {
                background-color: #181818;
            }
            QPushButton {
                background-color: #232323;
                color: #fafafa;
                border: 2px solid #444;
                border-radius: 6px;
                padding: 8px 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #333333;
                color: #ffffff;
            }
            QPushButton:pressed {
                background-color: #111111;
                color: #cccccc;
            }
            QPushButton:disabled {
                background-color: #1a1a1a;
                color: #666666;
                border: 2px solid #333;
            }
            QLabel {
                color: #e0e0e0;
            }
            QGroupBox {
                color: #e0e0e0;
                border: 1px solid #444;
                border-radius: 5px;
                margin-top: 10px;
                padding-top: 10px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px;
            }
            QSlider::groove:horizontal {
                border: 1px solid #444;
                height: 8px;
                background: #232323;
                margin: 2px 0;
                border-radius: 4px;
            }
            QSlider::handle:horizontal {
                background: #5fa87a;
                border: 1px solid #444;
                width: 18px;
                margin: -5px 0;
                border-radius: 9px;
            }
            QSlider::handle:horizontal:hover {
                background: #7ac99a;
            }
        """
        self.setStyleSheet(dark_stylesheet)
    #endregion
#endregion


#region ENTRY
def main():
    # Enable high-DPI scaling before constructing QApplication so pixmaps
    # stay sharp on 4K / scaled displays (PyQt5 < 5.14 requires this order).
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    editor = ImageDatasetMaskEditor()
    editor.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
#endregion
