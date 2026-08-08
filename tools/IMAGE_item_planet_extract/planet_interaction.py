"""
 PLANET INTERACTION
 Mouse event handlers and planet management mixin.

 Extracted from image_ITEM_planet_extract.py. This mixin provides:
   - Mouse event handlers: left/right/middle click, drag, wheel
   - Boundary tracing: left-press/drag/release to trace planet rim
   - Planet management: find, select, lock, create, move, resize, remove
   - Fine-tune dialog

 The main class inherits from this mixin; all methods use `self` as normal.

VERSION::20260808
"""

#region IMPORTS
# NumPy, Qt dialogs, OpenCV optional import
import numpy as np
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QSpinBox,
    QPushButton, QDialogButtonBox,
)
from PyQt5.QtCore import Qt

try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False
#endregion


class PlanetInteractionMixin:
    """Mixin providing mouse interaction and planet management methods."""

    #region MOUSE_LEFT
    # Left-click handlers: hint points, click queue, constrained circle creation

    def _on_preview_left_click(self, widget_x, widget_y):
        """Handle a left CLICK (press+release without significant drag).
        
        If a planet is selected, a short click does nothing here - the press
        handler already added the point to the planet's boundary trace and
        the release handler will fit the circle. The rim-trace takes
        priority to avoid kicking off an unrelated sweep.
        
        Otherwise this runs the legacy behavior: approve candidate, add
        positive constraint, or start a sweep detection at the click point.
        """
        if not self.current_image:
            return
        
        img_x, img_y = self._widget_to_image_coords(widget_x, widget_y)
        if img_x is None:
            return
        
        # Tracing a selected planet takes precedence - the drag handler
        # already recorded this point and the release handler will fit.
        if self.selected_center is not None:
            return
        
        # If worker is busy, queue the click for later
        if self._worker_busy:
            self._click_queue.append(("left", img_x, img_y))
            self._set_status(f"Processing... click queued ({len(self._click_queue)} pending)")
            return
        
        # If there's a current candidate being shown
        if self.current_candidate:
            cx, cy = self.current_candidate["center"]
            r = self.current_candidate["radius"]
            dist_from_center = np.sqrt((img_x - cx)**2 + (img_y - cy)**2)
            
            # Click INSIDE candidate = approve it
            if dist_from_center <= r:
                self._approve_candidate()
                return
            else:
                # Click OUTSIDE candidate but we have a candidate showing
                # This means user wants to expand - add as positive point
                self._add_positive_point(img_x, img_y)
                # Reject current candidate (too small) and find bigger ones
                self._reject_candidate_too_small()
                return
        
        # Check if clicking inside an existing detection - expand it
        for item in self.detected_items:
            cx, cy = item["center"]
            r = item["radius"]
            dist = np.sqrt((img_x - cx)**2 + (img_y - cy)**2)
            if dist <= r:
                self._expand_detection(item, img_x, img_y)
                return
        
        # Not inside existing detection - start new indication
        # Clear previous constraints and start fresh for this planet
        self._clear_indication_constraints()
        self._add_positive_point(img_x, img_y)
        self.hint_points.append((img_x, img_y))
        
        # Mark click location on preview immediately for visual feedback
        self._update_preview_with_circles()
        
        # Dispatch heavy sweep detection to worker thread
        self._start_sweep_detection_async(img_x, img_y)

    def _process_click_queue(self):
        """Process the next queued click if worker is free."""
        if self._worker_busy or not self._click_queue:
            return
        
        click_type, img_x, img_y = self._click_queue.pop(0)
        if click_type == "left":
            self._on_preview_left_click_from_queue(img_x, img_y)
        elif click_type == "right":
            self._on_preview_right_click_from_queue(img_x, img_y)
        
        # If more clicks queued, schedule next
        if self._click_queue:
            self._queue_timer.start(50)

    def _on_preview_left_click_from_queue(self, img_x, img_y):
        """Process a queued left click - simplified: just add planet at click location."""
        # For queued clicks, skip candidate/sweep logic - directly detect at point
        for item in self.detected_items:
            cx, cy = item["center"]
            r = item["radius"]
            dist = np.sqrt((img_x - cx)**2 + (img_y - cy)**2)
            if dist <= r:
                # Inside existing - skip (don't expand from queue)
                return
        
        # Try quick edge detection at this point
        created = self._detect_planet_by_edge_at_point(img_x, img_y)
        if not created:
            default_radius = max(self.min_radius_spin.value() * 2, 30)
            if not self._overlaps_existing(img_x, img_y, default_radius):
                self._add_detected_planet(img_x, img_y, default_radius)
        
        self._update_preview_with_circles()
        self._refresh_items_display()

#endregion
    def _on_preview_right_click_from_queue(self, img_x, img_y):
#region MOUSE_RIGHT
# Right-click handler: BAD point marking, candidate rejection
        """Process a queued right click."""
        self._add_negative_point(img_x, img_y)
        
        for i, item in enumerate(self.detected_items):
            cx, cy = item["center"]
            r = item["radius"]
            dist = np.sqrt((img_x - cx)**2 + (img_y - cy)**2)
            if dist <= r:
                self.rejected_regions.append({"center": (cx, cy), "radius": r, "reason": "user_rejected"})
                del self.detected_items[i]
                self._remove_from_column_lists(cx, cy)
                break
        
        self._save_detection_db()
        self._update_preview_with_circles()
        self._refresh_items_display()

    def _on_preview_right_click(self, widget_x, widget_y):
        """Handle right click on preview - ALWAYS adds a negative (BAD) point marker.
        If clicking inside a candidate circle, also rejects it as too big.
        If clicking inside an existing detection, removes it.
        Negative points are always saved and affect all future proposals.
        """
        if not self.current_image:
            return
        
        img_x, img_y = self._widget_to_image_coords(widget_x, widget_y)
        if img_x is None:
            return
        
        # ALWAYS add a negative point marker at the click location
        self._add_negative_point(img_x, img_y)
        
        # If there's a current candidate, check if click is inside it
        if self.current_candidate:
            cx, cy = self.current_candidate["center"]
            r = self.current_candidate["radius"]
            dist_from_center = np.sqrt((img_x - cx)**2 + (img_y - cy)**2)
            
            if dist_from_center <= r:
                # Click inside candidate = too big, find smaller
                self._reject_candidate_too_big()
            else:
                # Click outside candidate = reject entirely
                self._reject_candidate()
            self._update_preview_with_circles()
            return
        
        # Check if click is inside an existing detection - remove it
        for i, item in enumerate(self.detected_items):
            cx, cy = item["center"]
            r = item["radius"]
            dist = np.sqrt((img_x - cx)**2 + (img_y - cy)**2)
            if dist <= r:
                # Add to rejected regions so it won't be re-detected
                self.rejected_regions.append({
                    "center": (cx, cy),
                    "radius": r,
                    "reason": "user_rejected"
                })
                del self.detected_items[i]
                self._remove_from_column_lists(cx, cy)
                self._set_status(f"BAD point at ({img_x},{img_y}) + removed planet at ({cx},{cy})")
                self._save_detection_db()
                self._update_preview_with_circles()
                self._refresh_items_display()
                return
        
        # Click on empty space - negative point is still saved above
        neg_count = len(self.negative_points)
        self._set_status(f"BAD point marked at ({img_x},{img_y}) - {neg_count} negative points total")
        self._save_detection_db()
        self._update_preview_with_circles()

    # ------------------------------------------------------------------
    # Known-planet editing via middle-button + wheel
    # ------------------------------------------------------------------
    # Mouse model:
    #   - Middle press on empty space -> create a new known (locked) planet,
    #     auto-assign next letter, select it.
    #   - Middle press on existing planet -> select it (and lock if not
    #     already). Arms a potential drag.
    #   - Middle drag past a few pixels -> move the selected planet's center.
    #   - Middle release -> commit drag (persist to DB).
    #   - Wheel notch over a planet -> scale its radius (+/-1 px per notch)
    #     and select it.
    # The last planet interacted with is "selected"; Remove / Fine-Tune
    # buttons act on the selection.
    # ------------------------------------------------------------------

#endregion
    def _on_preview_middle_press(self, widget_x, widget_y):
#region MOUSE_MID
# Middle-click handlers: planet select, create, drag-move
        """Middle press: select planet under cursor or create new known planet."""
        if not self.current_image:
            return
        img_x, img_y = self._widget_to_image_coords(widget_x, widget_y)
        if img_x is None:
            return
        
        hit = self._find_planet_at(img_x, img_y)
        if hit is not None:
            # Existing planet: select + arm potential drag
            if not hit.get("locked"):
                self._lock_planet(hit)
            self._select_planet(hit["center"])
            self._mid_press_pos = (img_x, img_y)
            self._mid_drag_original_center = hit["center"]
            self._mid_drag_active = False
            self._save_detection_db()
            self._update_preview_with_circles()
            self._refresh_items_display()
            self._set_status(
                f"Selected planet {hit.get('letter','?')} at "
                f"({hit['center'][0]}, {hit['center'][1]}) r={hit['radius']}"
            )
        else:
            # Empty space: create new known planet at click
            r = self.min_radius_spin.value()
            new_item = self._create_known_planet_at(img_x, img_y, r)
            if new_item is not None:
                self._select_planet(new_item["center"])
                self._mid_press_pos = (img_x, img_y)
                self._mid_drag_original_center = new_item["center"]
                self._mid_drag_active = False
                self._save_detection_db()
                self._update_preview_with_circles()
                self._refresh_items_display()
                self._set_status(
                    f"Created known planet {new_item.get('letter','?')} at "
                    f"({img_x}, {img_y}) r={r}  "
                    f"[wheel=resize, mid-drag=move, right-click=delete]"
                )

    def _on_preview_middle_drag(self, widget_x, widget_y):
        """Middle drag: move the selected planet's center."""
        if self._mid_press_pos is None or self.selected_center is None:
            return
        img_x, img_y = self._widget_to_image_coords(widget_x, widget_y)
        if img_x is None:
            return
        # Engage drag only after threshold so a quick click doesn't move things
        if not self._mid_drag_active:
            px, py = self._mid_press_pos
            if abs(img_x - px) + abs(img_y - py) < self._MID_DRAG_THRESHOLD_PX:
                return
            self._mid_drag_active = True
        ox, oy = self._mid_drag_original_center
        px, py = self._mid_press_pos
        new_cx = ox + (img_x - px)
        new_cy = oy + (img_y - py)
        self._move_selected_planet(new_cx, new_cy, persist=False)
        self._update_preview_with_circles()

    def _on_preview_middle_release(self, widget_x, widget_y):
        """Middle release: commit any drag that happened."""
        if self._mid_drag_active and self.selected_center is not None:
            self._save_detection_db()
            item = self._find_planet_by_center(self.selected_center)
            if item is not None:
                self._set_status(
                    f"Moved planet {item.get('letter','?')} to "
                    f"({item['center'][0]}, {item['center'][1]})"
                )
            self._refresh_items_display()
        self._mid_drag_active = False
        self._mid_press_pos = None
        self._mid_drag_original_center = None

    # ------------------------------------------------------------------
    # Left-button rim-trace model (only active when a planet is selected):
    #   * press   -> start trace, record first rim sample.
    #   * drag    -> append rim samples (decimated by `_trace_min_spacing_px`).
    #   * release -> fit the smallest enclosing circle to ALL accumulated
    #                rim samples for this planet, capped so it never
    #                encompasses a BAD (negative) point.
    # With no planet selected these handlers no-op and the legacy click
    # semantics in `_on_preview_left_click` run instead.
    # ------------------------------------------------------------------
#endregion
    def _on_preview_left_press(self, widget_x, widget_y):
#region TRACE
# Left-drag boundary tracing: press/drag/release to trace planet rim
        if not self.current_image or self.selected_center is None:
            return
        item = self._find_planet_by_center(self.selected_center)
        if item is None:
            self.selected_center = None
            return
        img_x, img_y = self._widget_to_image_coords(widget_x, widget_y)
        if img_x is None:
            return
        bp = item.setdefault("boundary_points", [])
        bp.append((int(img_x), int(img_y)))
        self._tracing_planet_center = tuple(item["center"])
        self._update_preview_with_circles()
        self._set_status(
            f"Tracing rim of planet {item.get('letter','?')} - "
            f"drag along the edge, release to fit (C=clear)"
        )

    def _on_preview_left_drag(self, widget_x, widget_y):
        if self._tracing_planet_center is None or not self.current_image:
            return
        item = self._find_planet_by_center(self._tracing_planet_center)
        if item is None:
            self._tracing_planet_center = None
            return
        img_x, img_y = self._widget_to_image_coords(widget_x, widget_y)
        if img_x is None:
            return
        bp = item.setdefault("boundary_points", [])
        if bp:
            last_x, last_y = bp[-1]
            if (img_x - last_x) ** 2 + (img_y - last_y) ** 2 < self._trace_min_spacing_px ** 2:
                return  # too close to previous sample
        bp.append((int(img_x), int(img_y)))
        # Live-redraw every few samples for responsiveness without thrashing
        if len(bp) % 4 == 0:
            self._update_preview_with_circles()

    def _on_preview_left_release(self, widget_x, widget_y):
        if self._tracing_planet_center is None:
            return
        tracing_center = self._tracing_planet_center
        self._tracing_planet_center = None
        item = self._find_planet_by_center(tracing_center)
        if item is None:
            return
        bp = item.get("boundary_points") or []
        # A mere click (<=2 samples) isn't enough to fit - leave the planet
        # alone but keep the point so a second drag on the other rim is
        # cumulative.
        if len(bp) < 3:
            self._update_preview_with_circles()
            self._set_status(
                f"Planet {item.get('letter','?')}: {len(bp)} rim sample(s) "
                f"recorded - trace more before release"
            )
            return
        self._fit_selected_planet_to_boundary(item)

    def _fit_selected_planet_to_boundary(self, item):
        """Fit `item`'s circle to contain all of its `boundary_points`,
        capped so the circle does not encompass any negative_points.
        
        Algorithm:
          1. Require angular coverage >= 120 deg around the samples'
             centroid. A single arc on the top alone collapses
             minEnclosingCircle to that arc and misfits the planet; this
             forces the user to also trace the opposite side before we
             commit. Samples PERSIST across drags, so the user drags the
             top rim (transient status "need opposite side"), then drags
             the bottom rim, then release fits correctly.
          2. `cv2.minEnclosingCircle` over all rim samples -> (cx, cy), r.
          3. For each BAD point, compute its distance to (cx, cy). The max
             safe radius is `min(dist) - 2` (2 px margin). If the fitted r
             exceeds this, cap r to max_safe and warn - the BAD constraint
             is hard, so we lose some rim samples rather than cover a BAD.
          4. Persist new (cx, cy, r), re-crop the image, update
             locked_detections mirror, preview, and DB.
        """
        pts = item.get("boundary_points") or []
        if len(pts) < 3 or not self.current_image:
            return
        arr = np.asarray(pts, dtype=np.float32)
        
        # Fit once so we have a candidate circle center for the coverage check.
        (fx, fy), fr = cv2.minEnclosingCircle(arr)
        
        # --- angular-coverage gate ----------------------------------------
        # Measure angles from the FITTED center (not from the centroid of
        # the points). A one-sided arc trace gives samples that span a
        # narrow angle from the circle center, leaving a large gap; two
        # opposite arcs give near-full coverage. Require > 200 deg before
        # committing: a pure 180 deg arc is the boundary (a degenerate
        # diameter fit), so we round it up to be safely two-sided.
        angles = np.arctan2(arr[:, 1] - fy, arr[:, 0] - fx)
        angles_sorted = np.sort(angles)
        gaps = np.diff(angles_sorted)
        wrap_gap = 2 * np.pi - (angles_sorted[-1] - angles_sorted[0])
        max_gap = max(gaps.max() if len(gaps) else 0.0, wrap_gap)
        coverage_deg = float(np.degrees(2 * np.pi - max_gap))
        if coverage_deg < 200.0:
            letter = item.get("letter", "?")
            self._set_status(
                f"Planet {letter}: rim coverage {coverage_deg:.0f} deg "
                f"({len(pts)} samples) - trace the OPPOSITE side then "
                f"release again. C=clear."
            )
            self._update_preview_with_circles()
            return
        
        cx, cy, r = int(round(fx)), int(round(fy)), int(np.ceil(fr))
        
        # Clamp to image bounds
        W, H = self.current_image.width, self.current_image.height
        cx = max(0, min(W - 1, cx))
        cy = max(0, min(H - 1, cy))
        r = max(5, r)
        
        # Enforce BAD-point hard constraint
        warn_bad = False
        if self.negative_points:
            min_bad_dist = min(
                float(np.sqrt((nx - cx) ** 2 + (ny - cy) ** 2))
                for (nx, ny) in self.negative_points
            )
            max_safe_r = int(min_bad_dist) - 2
            if max_safe_r < 5:
                self._set_status(
                    "Cannot fit: BAD point too close to rim samples. "
                    "Press C to clear the trace or right-click to move the BAD.",
                    error=True,
                )
                return
            if r > max_safe_r:
                r = max_safe_r
                warn_bad = True
        
        # Apply fit to the item
        old_center = tuple(item["center"])
        old_r = item["radius"]
        pad = int(r * 0.1)
        x1 = max(0, cx - r - pad)
        y1 = max(0, cy - r - pad)
        x2 = min(W, cx + r + pad)
        y2 = min(H, cy + r + pad)
        item["center"] = (cx, cy)
        item["radius"] = r
        item["bbox"] = (x1, y1, x2, y2)
        item["image"] = self.current_image.crop((x1, y1, x2, y2))
        
        # Mirror onto locked_detections if this planet is locked
        for locked in self.locked_detections:
            if tuple(locked.get("center", ())) == old_center:
                locked["center"] = (cx, cy)
                locked["radius"] = r
                break
        
        # Selected-center pointer follows the fit
        if self.selected_center == old_center:
            self.selected_center = (cx, cy)
        
        self._save_detection_db()
        self._update_preview_with_circles()
        self._refresh_items_display()
        letter = item.get("letter", "?")
        if warn_bad:
            self._set_status(
                f"Fit planet {letter} to {len(pts)} rim samples: "
                f"r={old_r}->{r} (capped by BAD point)",
                error=True,
            )
        else:
            self._set_status(
                f"Fit planet {letter} to {len(pts)} rim samples: "
                f"({old_center[0]},{old_center[1]}) r={old_r} -> ({cx},{cy}) r={r}"
            )

    def _clear_selected_boundary_points(self):
        """Clear rim-trace samples on the currently-selected planet (C key)."""
        if self.selected_center is None:
            self._set_status("C pressed but no planet selected")
            return
        item = self._find_planet_by_center(self.selected_center)
        if item is None:
            return
        n = len(item.get("boundary_points") or [])
        item["boundary_points"] = []
        self._save_detection_db()
        self._update_preview_with_circles()
        self._set_status(
            f"Cleared {n} rim sample(s) on planet {item.get('letter','?')}"
        )

#endregion

#region WHEEL
# Mouse wheel: resize selected planet radius
    def _on_preview_wheel(self, widget_x, widget_y, steps):
        """Wheel over an existing planet: scale its radius. Selects it too.
        One notch = 1 px of radius change for pixel-precise sizing.
        """
        if not self.current_image:
            return
        img_x, img_y = self._widget_to_image_coords(widget_x, widget_y)
        if img_x is None:
            return
        
        # Prefer currently-selected planet if cursor is over/near it, so the
        # user can keep scrolling past the edge while resizing.
        item = None
        if self.selected_center is not None:
            sel = self._find_planet_by_center(self.selected_center)
            if sel is not None:
                cx, cy = sel["center"]
                if np.sqrt((img_x - cx) ** 2 + (img_y - cy) ** 2) <= sel["radius"] * 1.2:
                    item = sel
        if item is None:
            item = self._find_planet_at(img_x, img_y)
        if item is None:
            return
        
        new_r = max(5, int(item["radius"] + steps * 1))
        self._select_planet(item["center"])
        self._resize_selected_planet(new_r, persist=True)
        self._update_preview_with_circles()
        self._refresh_items_display()
        self._set_status(f"Resized planet {item.get('letter','?')} r={new_r}")

    # ---- helpers ----

#endregion

#region PLANET_MGR
# Planet management: find, select, lock, create, move, resize, remove, fine-tune
    def _find_planet_at(self, img_x, img_y):
        """Return the detected_items dict under (img_x, img_y) or None.
        Picks the smallest-radius match when circles overlap, since the user
        most likely meant the tighter one.
        """
        best = None
        for item in self.detected_items:
            cx, cy = item["center"]
            r = item["radius"]
            if np.sqrt((img_x - cx) ** 2 + (img_y - cy) ** 2) <= r:
                if best is None or r < best["radius"]:
                    best = item
        return best

    def _find_planet_by_center(self, center):
        if center is None:
            return None
        center = tuple(center)
        for item in self.detected_items:
            if item.get("center") == center:
                return item
        return None

    def _select_planet(self, center):
        """Mark a planet as selected. Does not mutate it."""
        self.selected_center = tuple(center) if center is not None else None

    def _lock_planet(self, item):
        """Mark an existing detected item as locked and register it in
        self.locked_detections (idempotent).
        """
        if item.get("locked") and any(
            tuple(l.get("center", ())) == item["center"] for l in self.locked_detections
        ):
            return
        item["locked"] = True
        cx, cy = item["center"]
        if not any(tuple(l.get("center", ())) == (cx, cy) for l in self.locked_detections):
            self.locked_detections.append({
                "center": (cx, cy),
                "radius": item["radius"],
                "name": item.get("name", ""),
                "letter": item.get("letter"),
            })

    def _create_known_planet_at(self, cx, cy, r):
        """Create a NEW locked planet at (cx, cy) with radius r, bypassing
        the auto-detection constraint/overlap filters because this is a
        deliberate user action. Returns the new detected_items entry.
        """
        if not self.current_image:
            return None
        W, H = self.current_image.width, self.current_image.height
        cx = max(0, min(W - 1, int(cx)))
        cy = max(0, min(H - 1, int(cy)))
        r = max(5, int(r))
        pad = int(r * 0.1)
        x1 = max(0, cx - r - pad)
        y1 = max(0, cy - r - pad)
        x2 = min(W, cx + r + pad)
        y2 = min(H, cy + r + pad)
        cell_img = self.current_image.crop((x1, y1, x2, y2))
        letter = self._next_letter()
        base_name = self._get_base_name_from_filename()
        idx = len(self.detected_items) + 1
        item = {
            "image": cell_img,
            "name": f"planet_{base_name}_{idx:02d}",
            "bbox": (x1, y1, x2, y2),
            "center": (cx, cy),
            "radius": r,
            "letter": letter,
            "ocr_text": "",
            "locked": True,
        }
        self.detected_items.append(item)
        self._lock_planet(item)
        return item

    def _move_selected_planet(self, new_cx, new_cy, persist=True):
        """Update selected planet's center and refresh its crop + locked entry."""
        if self.selected_center is None or not self.current_image:
            return
        item = self._find_planet_by_center(self.selected_center)
        if item is None:
            return
        old_center = item["center"]
        W, H = self.current_image.width, self.current_image.height
        new_cx = max(0, min(W - 1, int(new_cx)))
        new_cy = max(0, min(H - 1, int(new_cy)))
        r = item["radius"]
        pad = int(r * 0.1)
        x1 = max(0, new_cx - r - pad)
        y1 = max(0, new_cy - r - pad)
        x2 = min(W, new_cx + r + pad)
        y2 = min(H, new_cy + r + pad)
        item["center"] = (new_cx, new_cy)
        item["bbox"] = (x1, y1, x2, y2)
        item["image"] = self.current_image.crop((x1, y1, x2, y2))
        # Sync to locked_detections entry if present
        for l in self.locked_detections:
            if tuple(l.get("center", ())) == tuple(old_center):
                l["center"] = (new_cx, new_cy)
                l["radius"] = r
                break
        # Keep removed-centers trackers consistent (center is the key)
        if old_center in self._circle_removed_centers:
            self._circle_removed_centers.discard(old_center)
            self._circle_removed_centers.add((new_cx, new_cy))
        if old_center in self._bg_removed_centers:
            self._bg_removed_centers.discard(old_center)
            self._bg_removed_centers.add((new_cx, new_cy))
        # Move selection pointer with the planet
        self.selected_center = (new_cx, new_cy)
        if persist:
            self._save_detection_db()

    def _resize_selected_planet(self, new_r, persist=True):
        """Update selected planet's radius and recompute its crop."""
        if self.selected_center is None or not self.current_image:
            return
        item = self._find_planet_by_center(self.selected_center)
        if item is None:
            return
        new_r = max(5, int(new_r))
        cx, cy = item["center"]
        W, H = self.current_image.width, self.current_image.height
        pad = int(new_r * 0.1)
        x1 = max(0, cx - new_r - pad)
        y1 = max(0, cy - new_r - pad)
        x2 = min(W, cx + new_r + pad)
        y2 = min(H, cy + new_r + pad)
        item["radius"] = new_r
        item["bbox"] = (x1, y1, x2, y2)
        item["image"] = self.current_image.crop((x1, y1, x2, y2))
        for l in self.locked_detections:
            if tuple(l.get("center", ())) == (cx, cy):
                l["radius"] = new_r
                break
        if persist:
            self._save_detection_db()

    def _remove_selected_planet(self):
        """Remove the currently selected planet (triggered by a button)."""
        if self.selected_center is None:
            self._set_status("No planet selected")
            return
        item = self._find_planet_by_center(self.selected_center)
        if item is None:
            self.selected_center = None
            return
        cx, cy = item["center"]
        letter = item.get("letter", "?")
        self.detected_items = [x for x in self.detected_items
                                if x.get("center") != (cx, cy)]
        self.locked_detections = [l for l in self.locked_detections
                                   if tuple(l.get("center", ())) != (cx, cy)]
        self._remove_from_column_lists(cx, cy)
        self.selected_center = None
        self._save_detection_db()
        self._update_preview_with_circles()
        self._refresh_items_display()
        self._set_status(f"Removed planet {letter} at ({cx}, {cy})")

    def _fine_tune_selected_planet(self):
        """Open a small dialog to edit cx, cy, radius of the selected planet
        by exact integer values. Useful for pixel-precise annotation.
        """
        if self.selected_center is None:
            self._set_status("No planet selected - middle-click a planet first")
            return
        item = self._find_planet_by_center(self.selected_center)
        if item is None:
            self.selected_center = None
            self._set_status("Selected planet no longer exists")
            return
        from PyQt5.QtWidgets import QDialog, QDialogButtonBox, QFormLayout
        cx, cy = item["center"]
        r = item["radius"]
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Fine-Tune Planet {item.get('letter','?')}")
        form = QFormLayout(dlg)
        W = self.current_image.width if self.current_image else 99999
        H = self.current_image.height if self.current_image else 99999
        cx_spin = QSpinBox(); cx_spin.setRange(0, W); cx_spin.setValue(cx)
        cy_spin = QSpinBox(); cy_spin.setRange(0, H); cy_spin.setValue(cy)
        r_spin = QSpinBox(); r_spin.setRange(1, max(W, H)); r_spin.setValue(r)
        form.addRow("Center X:", cx_spin)
        form.addRow("Center Y:", cy_spin)
        form.addRow("Radius:", r_spin)
        bbox = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bbox.accepted.connect(dlg.accept)
        bbox.rejected.connect(dlg.reject)
        form.addRow(bbox)
        if dlg.exec_() != QDialog.Accepted:
            return
        new_cx, new_cy, new_r = cx_spin.value(), cy_spin.value(), r_spin.value()
        # Apply center then radius (both use selected_center, so update it)
        if (new_cx, new_cy) != (cx, cy):
            self._move_selected_planet(new_cx, new_cy, persist=False)
        if new_r != r:
            self._resize_selected_planet(new_r, persist=False)
        self._save_detection_db()
        self._update_preview_with_circles()
        self._refresh_items_display()
        self._set_status(
            f"Fine-tuned {item.get('letter','?')}: "
            f"({new_cx}, {new_cy}) r={new_r}"
        )

    def _remove_from_column_lists(self, cx, cy):
        """Remove item from circle and bg lists by center coordinates."""
        for i, item in enumerate(self.circle_items):
            if item.get("center") == (cx, cy):
                del self.circle_items[i]
                break
        for i, item in enumerate(self.bg_items):
            if item.get("center") == (cx, cy):
                del self.bg_items[i]
                break
#endregion
