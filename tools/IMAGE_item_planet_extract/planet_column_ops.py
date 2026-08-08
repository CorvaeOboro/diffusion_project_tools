"""
 PLANET COLUMN OPS
 Column display and item operations mixin for ItemPlanetExtractUI.

 Extracted from image_ITEM_planet_extract.py. This mixin provides:
   - Display refresh: _refresh_items_display, _refresh_column
   - Column item operations: _update_column_item_name, _resize_column_item,
     _lock_column_item, _lock_all_detections, _remove_column_item
   - Bulk operations: _remove_all_circle, _remove_all_background
   - Item name update: _update_item_name

 The main class inherits from this mixin; all methods use `self` as normal.

VERSION::20260808
"""

#region IMPORTS
# NumPy, Qt widgets, PIL image, Qt image/pixmap
import numpy as np
from PyQt5.QtWidgets import (
    QFrame, QLabel, QLineEdit, QPushButton, QVBoxLayout, QHBoxLayout,
)
from PyQt5.QtCore import Qt
from PIL import Image
from PyQt5.QtGui import QImage, QPixmap
#endregion


class PlanetColumnOpsMixin:
    """Mixin providing column display and item operation methods."""

    #region COL_REFRESH
    # Display refresh: rebuild column item cards from detected items

    def _refresh_items_display(self):
        """Refresh both columns with cycling background preview.
        Syncs detected_items to column lists - adds new, removes deleted, updates existing.
        Respects intentional removals - won't re-add items user explicitly removed.
        """
        if self.detected_items:
            # Build set of detected centers for quick lookup
            detected_centers = {item["center"] for item in self.detected_items}
            circle_centers = {item["center"] for item in self.circle_items}
            bg_centers = {item["center"] for item in self.bg_items}
            
            # Clean up removed-centers tracking: only keep centers still in detected_items
            self._circle_removed_centers &= detected_centers
            self._bg_removed_centers &= detected_centers
            
            # Add any NEW detected items not yet in column lists
            # BUT skip items that were intentionally removed by user
            for det_item in self.detected_items:
                center = det_item["center"]
                if center not in circle_centers and center not in self._circle_removed_centers:
                    self.circle_items.append(det_item.copy())
                if center not in bg_centers and center not in self._bg_removed_centers:
                    self.bg_items.append(det_item.copy())
            
            # Remove column items that are no longer in detected_items
            self.circle_items = [item for item in self.circle_items if item["center"] in detected_centers]
            self.bg_items = [item for item in self.bg_items if item["center"] in detected_centers]
            
            # Sync locked status, radius, and letter from detected_items to column lists
            for det_item in self.detected_items:
                cx, cy = det_item.get("center", (0, 0))
                for col_item in self.circle_items + self.bg_items:
                    if col_item.get("center") == (cx, cy):
                        col_item["locked"] = det_item.get("locked", False)
                        col_item["radius"] = det_item.get("radius", 0)
                        col_item["letter"] = det_item.get("letter")
                        col_item["image"] = det_item.get("image")
                        col_item["bbox"] = det_item.get("bbox")
        
        # Refresh both columns
        self._refresh_column(self.circle_items_layout, self.circle_items, "circle")
        self._refresh_column(self.bg_items_layout, self.bg_items, "bg")
        
        # Start/stop cycling based on whether we have items
        if self.circle_items or self.bg_items:
            self._start_preview_cycling()
        else:
            self._stop_preview_cycling()

    def _refresh_column(self, layout, items_list, column_type):
        """Refresh a single column of items."""
        # Clear existing
        while layout.count():
            child = layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        
        if not items_list:
            label = QLabel("No planets")
            label.setStyleSheet(f"color: {COLOR_TEXT};")
            layout.addWidget(label)
            return
        
        bg_color = self.preview_bg_colors[self.preview_bg_index]
        
        for idx, item in enumerate(items_list):
            frame = QFrame()
            frame.setFrameStyle(QFrame.Box)
            is_locked = item.get("locked", False)
            if is_locked:
                frame.setStyleSheet(f"background-color: #1a3333; border: 2px solid cyan;")
            else:
                frame.setStyleSheet(f"background-color: #2a2a2a; border: 1px solid #444;")
            item_layout = QHBoxLayout(frame)
            
            # Create thumbnail - circle column shows masked, bg column shows original
            if column_type == "circle":
                thumb = self._create_preview_thumbnail(item["image"], bg_color, item.get("radius"))
            else:
                # Show original with background
                thumb = self._create_bg_preview_thumbnail(item["image"], bg_color)
            
            thumb_array = np.array(thumb)
            h, w, ch = thumb_array.shape
            qimg = QImage(thumb_array.data, w, h, ch * w, QImage.Format_RGB888)
            pixmap = QPixmap.fromImage(qimg)
            
            thumb_label = QLabel()
            thumb_label.setPixmap(pixmap)
            item_layout.addWidget(thumb_label)
            
            # Info
            info_layout = QVBoxLayout()
            
            # Letter + name on one row
            name_row = QHBoxLayout()
            name_row.setSpacing(4)
            letter = item.get("letter", "")
            if letter:
                letter_label = QLabel(letter)
                letter_label.setFixedWidth(28)
                letter_color = "cyan" if is_locked else "yellow"
                letter_label.setStyleSheet(f"color: {letter_color}; font-weight: bold; font-size: 14px;")
                letter_label.setAlignment(Qt.AlignCenter)
                name_row.addWidget(letter_label)
            
            name_edit = QLineEdit(item["name"])
            name_edit.setStyleSheet("background-color: black; color: white;")
            name_edit.textChanged.connect(lambda t, i=idx, c=column_type: self._update_column_item_name(i, t, c))
            name_row.addWidget(name_edit, 1)
            info_layout.addLayout(name_row)
            
            if "center" in item and "radius" in item:
                pos_label = QLabel(f"R: {item['radius']}")
            else:
                pos_label = QLabel("")
            pos_label.setStyleSheet("color: #666;")
            info_layout.addWidget(pos_label)
            
            item_layout.addLayout(info_layout, 1)
            
            # Button container
            btn_layout = QVBoxLayout()
            btn_layout.setSpacing(2)
            
            # Size adjustment row
            size_row = QHBoxLayout()
            size_row.setSpacing(1)
            
            # SMALLER button
            smaller_btn = QPushButton("-")
            smaller_btn.setFixedSize(20, 20)
            smaller_btn.setStyleSheet(f"background-color: #4a3e2d; color: white; font-weight: bold;")
            smaller_btn.setToolTip("Shrink circle by 10px")
            smaller_btn.clicked.connect(lambda checked, i=idx, c=column_type: self._resize_column_item(i, c, -10))
            size_row.addWidget(smaller_btn)
            
            # BIGGER button
            bigger_btn = QPushButton("+")
            bigger_btn.setFixedSize(20, 20)
            bigger_btn.setStyleSheet(f"background-color: #2d4a3e; color: white; font-weight: bold;")
            bigger_btn.setToolTip("Grow circle by 10px")
            bigger_btn.clicked.connect(lambda checked, i=idx, c=column_type: self._resize_column_item(i, c, 10))
            size_row.addWidget(bigger_btn)
            
            btn_layout.addLayout(size_row)
            
            # LOCK button - toggles between locked (cyan) and unlocked (gray)
            is_locked = item.get("locked", False)
            lock_btn = QPushButton("LOCKED" if is_locked else "LOCK")
            lock_btn.setFixedSize(42, 20)
            if is_locked:
                lock_btn.setStyleSheet(f"background-color: #226666; color: cyan; font-weight: bold; font-size: 9px;")
                lock_btn.setToolTip("Locked - click to unlock (re-detect may refine it)")
            else:
                lock_btn.setStyleSheet(f"background-color: #444444; color: white; font-size: 9px;")
                lock_btn.setToolTip("Unlocked - click to lock as ground truth")
            lock_btn.clicked.connect(lambda checked, i=idx, c=column_type: self._lock_column_item(i, c))
            btn_layout.addWidget(lock_btn)
            
            # X button - fully delete this planet (canvas circle + both columns)
            remove_btn = QPushButton("X")
            remove_btn.setFixedSize(42, 20)
            remove_btn.setStyleSheet(f"background-color: #662222; color: white; font-weight: bold; font-size: 9px;")
            remove_btn.setToolTip("Delete this planet (removes circle from canvas and both lists)")
            remove_btn.clicked.connect(lambda checked, i=idx, c=column_type: self._remove_column_item(i, c))
            btn_layout.addWidget(remove_btn)
            
            item_layout.addLayout(btn_layout)
            
            layout.addWidget(frame)

    def _create_bg_preview_thumbnail(self, source_img, bg_color=None):
        """Create BG preview thumbnail. Delegates to planet_image_processing."""
        return _create_bg_preview_thumbnail_fn(source_img, bg_color)

#endregion

    #region COL_OPS
    # Column item operations: rename, resize, lock/unlock, delete
    def _update_column_item_name(self, idx, new_name, column_type):
        """Update item name in specific column."""
        if column_type == "circle":
            if 0 <= idx < len(self.circle_items):
                self.circle_items[idx]["name"] = new_name
        else:
            if 0 <= idx < len(self.bg_items):
                self.bg_items[idx]["name"] = new_name

    def _resize_column_item(self, idx, column_type, delta):
        """Resize a planet circle by delta pixels from the item card buttons."""
        items_list = self.circle_items if column_type == "circle" else self.bg_items
        
        if 0 > idx or idx >= len(items_list):
            return
        
        item = items_list[idx]
        cx, cy = item.get("center", (0, 0))
        old_r = item.get("radius", 0)
        new_r = max(self.min_radius_spin.value(), old_r + delta)
        
        if new_r == old_r:
            return
        
        # Check overlap with other planets
        for det_item in self.detected_items:
            if det_item.get("center") == (cx, cy):
                continue
            ox, oy = det_item["center"]
            o_r = det_item["radius"]
            dist = np.sqrt((cx - ox)**2 + (cy - oy)**2)
            max_allowed = dist - o_r - 5
            if max_allowed > 0 and new_r > max_allowed:
                new_r = int(max_allowed)
        
        # Check negative points
        for nx, ny in self.negative_points:
            dist = np.sqrt((nx - cx)**2 + (ny - cy)**2)
            if dist > 0 and new_r >= dist:
                new_r = int(dist - 2)
        
        if new_r <= self.min_radius_spin.value() or new_r == old_r:
            self._set_status(f"Cannot resize further - constrained by other planets or BAD points")
            return
        
        # Update in detected_items
        for det_item in self.detected_items:
            if det_item.get("center") == (cx, cy):
                det_item["radius"] = new_r
                # Re-crop image
                pad = int(new_r * 0.1)
                x1 = max(0, cx - new_r - pad)
                y1 = max(0, cy - new_r - pad)
                x2 = min(self.current_image.width, cx + new_r + pad)
                y2 = min(self.current_image.height, cy + new_r + pad)
                det_item["image"] = self.current_image.crop((x1, y1, x2, y2))
                det_item["bbox"] = (x1, y1, x2, y2)
                break
        
        # Also update locked_detections if this planet is locked
        for locked in self.locked_detections:
            if locked.get("center") == (cx, cy):
                locked["radius"] = new_r
                break
        
        direction = "Grew" if delta > 0 else "Shrank"
        self._set_status(f"{direction} planet at ({cx},{cy}) from r={old_r} to r={new_r}")
        self._save_detection_db()
        self._update_preview_with_circles()
        self._refresh_items_display()

    def _lock_column_item(self, idx, column_type):
        """Toggle the lock state for this planet.
        
        If currently unlocked -> lock (persists through re-detection, shown
        in cyan). If currently locked -> unlock (green again, subject to
        re-detection refinement). The change is mirrored onto the twin entry
        in the other column, onto `detected_items`, and onto
        `locked_detections` for DB persistence.
        """
        items_list = self.circle_items if column_type == "circle" else self.bg_items
        if not (0 <= idx < len(items_list)):
            return
        item = items_list[idx]
        cx, cy = item.get("center", (0, 0))
        r = item.get("radius", 0)
        new_locked = not item.get("locked", False)
        
        # Mirror to this item, its twin column entry, and detected_items
        item["locked"] = new_locked
        other = self.bg_items if column_type == "circle" else self.circle_items
        for oi in other:
            if oi.get("center") == (cx, cy):
                oi["locked"] = new_locked
                break
        for det_item in self.detected_items:
            if det_item.get("center") == (cx, cy):
                det_item["locked"] = new_locked
                break
        
        # Sync the locked_detections DB list
        if new_locked:
            if not any(l.get("center") == (cx, cy) for l in self.locked_detections):
                self.locked_detections.append({
                    "center": (cx, cy),
                    "radius": r,
                    "name": item.get("name", "planet"),
                    "letter": item.get("letter"),
                })
        else:
            self.locked_detections = [
                l for l in self.locked_detections
                if l.get("center") != (cx, cy)
            ]
        
        self._save_detection_db()
        self._update_preview_with_circles()
        self._refresh_items_display()
        verb = "Locked" if new_locked else "Unlocked"
        self._set_status(f"{verb} planet {item.get('letter','?')} at ({cx}, {cy})")

    def _lock_all_detections(self):
        """Lock all detected planets so they persist across re-detection."""
        if not self.detected_items:
            self._set_status("No planets to lock")
            return
        
        locked_count = 0
        for item in self.detected_items:
            if item.get("locked"):
                continue
            
            item["locked"] = True
            cx, cy = item.get("center", (0, 0))
            r = item.get("radius", 0)
            
            # Add to locked_detections for persistence
            already_locked = False
            for locked in self.locked_detections:
                if locked.get("center") == (cx, cy):
                    already_locked = True
                    break
            
            if not already_locked:
                self.locked_detections.append({
                    "center": (cx, cy),
                    "radius": r,
                    "name": item.get("name", "planet"),
                    "letter": item.get("letter")
                })
                locked_count += 1
        
        # Also lock items in column lists
        for col_item in self.circle_items + self.bg_items:
            col_item["locked"] = True
        
        self._save_detection_db()
        self._update_preview_with_circles()
        self._refresh_items_display()
        self._set_status(f"Locked {locked_count} planets - will persist across re-detection")

    def _remove_column_item(self, idx, column_type):
        """Fully delete this planet.
        
        Earlier this method only removed the planet from one column list,
        which left the circle still visible on the canvas (because
        `detected_items` was untouched). X in the UI now deletes the planet
        everywhere: both column lists, `detected_items`, `locked_detections`,
        the selection, and the canvas overlay.
        """
        items_list = self.circle_items if column_type == "circle" else self.bg_items
        if not (0 <= idx < len(items_list)):
            return
        item = items_list[idx]
        center = item.get("center")
        letter = item.get("letter", "?")
        if center is None:
            return
        
        # Remove from both column lists by center key
        self.circle_items = [i for i in self.circle_items if i.get("center") != center]
        self.bg_items = [i for i in self.bg_items if i.get("center") != center]
        # Remember the intent so auto-refresh doesn't re-add it.
        self._circle_removed_centers.add(center)
        self._bg_removed_centers.add(center)
        # Remove from detected_items + locked_detections
        self.detected_items = [
            i for i in self.detected_items if i.get("center") != center
        ]
        self.locked_detections = [
            l for l in self.locked_detections if l.get("center") != center
        ]
        if self.selected_center == center:
            self.selected_center = None
        
        self._save_detection_db()
        self._update_preview_with_circles()
        self._refresh_items_display()
        self._set_status(f"Deleted planet {letter} at {center}")

#endregion

#region COL_BULK
# Bulk column operations: remove all circle, remove all background
    def _remove_all_circle(self):
        """Remove all items from circle-only column."""
        # Track all current centers as intentionally removed
        self._circle_removed_centers = {item["center"] for item in self.circle_items}
        self.circle_items = []
        self._refresh_items_display()
        self._set_status("Removed all circle-only extractions")

    def _remove_all_background(self):
        """Remove all items from with-background column."""
        # Track all current centers as intentionally removed
        self._bg_removed_centers = {item["center"] for item in self.bg_items}
        self.bg_items = []
        self._refresh_items_display()
        self._set_status("Removed all with-background extractions")

#endregion

#region COL_NAME
# Update item name in detected_items list
    def _update_item_name(self, idx, new_name):
        """Update item name."""
        if 0 <= idx < len(self.detected_items):
            self.detected_items[idx]["name"] = new_name
#endregion
