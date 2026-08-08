"""
 PLANET DETECTION CONTROLLER
 Detection and candidate system mixin.

 Extracted from image_ITEM_planet_extract.py. This mixin provides:
   - Click-driven detection: _detect_planet_at_hint, edge fallback
   - Async sweep detection: _start_sweep_detection_async, _on_worker_finished
   - Result handlers: _handle_sweep/edge/expand_results
   - Sync sweep: _start_sweep_detection
   - Candidate queue: _show_next_candidate, _approve/reject_candidate
   - Constraint-based fallback: _reject_candidate_too_small/big,
     _create_constrained_circle
   - Expand detection: _expand_detection, _add_region_weight

 The main class inherits from this mixin; all methods use `self` as normal.

VERSION::20260808
"""

#region IMPORTS
# NumPy and OpenCV optional import
import numpy as np

try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False
#endregion


class PlanetDetectionControllerMixin:
    """Mixin providing detection and candidate management methods."""

    #region DET_HINT
    # Click-driven detection at hint point: Hough + edge fallback

    def _detect_planet_at_hint(self, hint_x, hint_y):
        """Detect a planet centered around a hint point. Returns True if found."""
        if not CV2_AVAILABLE:
            return False
        
        gray = self._get_cached_gray()
        h, w = gray.shape
        
        min_radius = self.min_radius_spin.value()
        max_radius = min(h, w) // 2
        
        # Search in a region around the hint
        search_radius = max_radius + 50
        x1 = max(0, hint_x - search_radius)
        y1 = max(0, hint_y - search_radius)
        x2 = min(w, hint_x + search_radius)
        y2 = min(h, hint_y + search_radius)
        
        # Extract region
        region = gray[y1:y2, x1:x2]
        region_blurred = cv2.GaussianBlur(region, (9, 9), 2)
        
        # Try multiple threshold values for better detection
        thresholds_to_try = [
            max(10, self.threshold_spin.value() - 20),
            max(10, self.threshold_spin.value() - 10),
            self.threshold_spin.value(),
            self.threshold_spin.value() + 10,
        ]
        
        best_circle = None
        best_dist = float('inf')
        
        for thresh in thresholds_to_try:
            circles = cv2.HoughCircles(
                region_blurred,
                cv2.HOUGH_GRADIENT,
                dp=1,
                minDist=min_radius,
                param1=100,
                param2=thresh,
                minRadius=min_radius,
                maxRadius=max_radius
            )
            
            if circles is not None:
                circles = np.uint16(np.around(circles))
                hint_rx = hint_x - x1
                hint_ry = hint_y - y1
                
                for c in circles[0]:
                    cx, cy, r = c[0], c[1], c[2]
                    dist = np.sqrt((cx - hint_rx)**2 + (cy - hint_ry)**2)
                    # Prefer circles closer to click point
                    if dist < best_dist and dist < r * 0.8:
                        # Check not in rejected regions
                        img_cx, img_cy = cx + x1, cy + y1
                        if not self._is_in_rejected_region(img_cx, img_cy, r):
                            best_dist = dist
                            best_circle = (img_cx, img_cy, r)
        
        if best_circle:
            cx, cy, r = best_circle
            if not self._overlaps_existing(cx, cy, r):
                self._add_detected_planet(int(cx), int(cy), int(r))
                return True
        
        return False

    def _detect_planet_by_edge_at_point(self, click_x, click_y):
        """Try edge-based detection when Hough fails. Uses planet_detection_helpers."""
        if not CV2_AVAILABLE:
            return False

        gray = self._get_cached_gray()
        h, w = gray.shape

        min_radius = self.min_radius_spin.value()
        max_radius = min(h, w) // 2

        best_radius = _detect_planet_by_edge_fn(gray, click_x, click_y, min_radius, max_radius)

        if best_radius and best_radius >= min_radius:
            if not self._overlaps_existing(click_x, click_y, best_radius):
                if not self._is_in_rejected_region(click_x, click_y, best_radius):
                    self._add_detected_planet(click_x, click_y, best_radius)
                    return True

        return False

#endregion

    #region DET_ASYNC
    # Async sweep detection: worker thread dispatch and result handling
    def _start_sweep_detection_async(self, hint_x, hint_y):
        """Start sweep detection in background thread. UI stays responsive."""
        if not CV2_AVAILABLE:
            return
        
        # Quick validation on main thread
        for item in self.detected_items:
            cx, cy = item["center"]
            r = item["radius"]
            dist = np.sqrt((hint_x - cx)**2 + (hint_y - cy)**2)
            if dist <= r:
                self._set_status(f"Location already has a detected planet. Click elsewhere.")
                return
        
        if self._is_point_in_rejected_region(hint_x, hint_y):
            self._set_status(f"Location was previously rejected. Click elsewhere.")
            return
        
        self.sweep_in_progress = True
        self.candidate_queue = []
        self._worker_busy = True
        self._set_status(f"Detecting at ({hint_x}, {hint_y})...")
        
        gray = self._get_cached_gray()
        h, w = gray.shape
        min_radius = self.min_radius_spin.value()
        max_radius = min(h, w) // 2
        base_thresh = self.threshold_spin.value()
        
        search_radius = max_radius + 50
        x1 = max(0, hint_x - search_radius)
        y1 = max(0, hint_y - search_radius)
        x2 = min(w, hint_x + search_radius)
        y2 = min(h, hint_y + search_radius)
        
        # Ensure previous worker run is fully complete before restarting
        if self._worker.isRunning():
            self._worker.wait(500)
        
        self._worker.setup("sweep_detection",
            gray=gray, hint_x=hint_x, hint_y=hint_y,
            min_radius=min_radius, max_radius=max_radius,
            base_thresh=base_thresh,
            x1=x1, y1=y1, x2=x2, y2=y2
        )
        self._worker.start()

    def _on_worker_finished(self, result):
        """Handle results from background worker thread."""
        self._worker_busy = False
        task = result.get("task", "")
        
        if "error" in result:
            if self.debug_check.isChecked():
                print(f"Worker error ({task}): {result['error']}")
            self._set_status(f"Detection error: {result['error']}", error=True)
            self._process_queued_clicks()
            return
        
        if task == "sweep_detection":
            self._handle_sweep_results(result)
        elif task == "edge_detection":
            self._handle_edge_results(result)
        elif task == "expand_detection":
            self._handle_expand_results(result)
        
        # Process any queued clicks
        self._process_queued_clicks()

    def _process_queued_clicks(self):
        """Trigger processing of queued clicks after worker finishes."""
        if self._click_queue:
            self._queue_timer.start(50)

    def _handle_sweep_results(self, result):
        """Handle sweep detection results from worker - filter and show candidates."""
        candidates = result.get("candidates", [])
        args = result.get("args", {})
        hint_x = args.get("hint_x", 0)
        hint_y = args.get("hint_y", 0)
        
        # Filter candidates against current state (overlaps, constraints, rejected regions)
        valid = []
        for cand in candidates:
            cx, cy = cand["center"]
            r = cand["radius"]
            if self._is_in_rejected_region(cx, cy, r):
                continue
            if self._overlaps_existing(cx, cy, r):
                continue
            if not self._circle_satisfies_constraints(cx, cy, r):
                continue
            valid.append(cand)
        
        self.candidate_queue = valid
        
        if self.debug_check.isChecked():
            print(f"Sweep: {len(candidates)} raw -> {len(valid)} valid candidates near ({hint_x}, {hint_y})")
        
        if not valid:
            # Fallback: try edge detection at hint point
            created = self._detect_planet_by_edge_at_point(hint_x, hint_y)
            if not created:
                # A user left-click asserts "a planet MUST exist here". Always
                # produce SOME circle so the user can refine via expand/resize
                # rather than silently dropping the click.
                self.current_hint_center = (hint_x, hint_y)
                # Try progressively smaller default radii until one doesn't overlap
                base_default = max(
                    self.min_radius_spin.value() * 2,
                    int(self.min_radius_constraint) + 10,
                )
                added = False
                for r_try in range(base_default, self.min_radius_spin.value() - 1, -5):
                    if r_try < self.min_radius_spin.value():
                        break
                    if not self._overlaps_existing(hint_x, hint_y, r_try):
                        self._add_detected_planet(hint_x, hint_y, r_try)
                        self._set_status(
                            f"Created circle at ({hint_x}, {hint_y}) r={r_try} - click to expand, right-click bad areas"
                        )
                        added = True
                        break
                if not added:
                    # Still overlapping everywhere - surface a constrained proposal
                    # rather than silently dropping the user's click.
                    self._create_constrained_circle()
                    if not self.current_candidate:
                        self._set_status(
                            f"Click at ({hint_x}, {hint_y}) could not be resolved - overlaps existing/locked planets."
                        )
            self.sweep_in_progress = False
        else:
            self._show_next_candidate()
        
        self._update_preview_with_circles()
        self._refresh_items_display()

    def _handle_edge_results(self, result):
        """Handle edge detection results from worker."""
        args = result.get("args", {})
        click_x = args.get("click_x", 0)
        click_y = args.get("click_y", 0)
        best_radius = result.get("circle")
        min_radius = args.get("min_radius", 20)
        
        if best_radius and best_radius >= min_radius:
            if not self._overlaps_existing(click_x, click_y, best_radius):
                if not self._is_in_rejected_region(click_x, click_y, best_radius):
                    self._add_detected_planet(click_x, click_y, best_radius)
        
        self._update_preview_with_circles()
        self._refresh_items_display()

    def _handle_expand_results(self, result):
        """Handle expand detection results from worker."""
        args = result.get("args", {})
        cx = args.get("cx", 0)
        cy = args.get("cy", 0)
        old_r = args.get("old_r", 0)
        new_r = result.get("new_radius")
        
        if new_r and new_r > old_r:
            # Check constraints before applying
            if self._circle_satisfies_constraints(cx, cy, new_r):
                if not self._overlaps_existing(cx, cy, new_r):
                    self._add_detected_planet(cx, cy, new_r)
                    self._set_status(f"Expanded planet at ({cx},{cy}) r={old_r}->{new_r}")
                else:
                    self._add_detected_planet(cx, cy, old_r)
                    self._set_status(f"Cannot expand - would overlap. Restored r={old_r}")
            else:
                self._add_detected_planet(cx, cy, old_r)
                self._set_status(f"Cannot expand - constraint violation. Restored r={old_r}")
        else:
            # No expansion found - try constrained circle
            if self.current_hint_center:
                self._create_constrained_circle()
            if not self.current_candidate:
                self._add_detected_planet(cx, cy, old_r)
                self._set_status(f"No expansion found - restored r={old_r}")
        
        self._update_preview_with_circles()
        self._refresh_items_display()

#endregion

    #region DET_SYNC
    # Synchronous sweep detection: full Hough parameter grid search
    def _start_sweep_detection(self, hint_x, hint_y):
        """Start reactive threshold sweep detection at a hint location (synchronous version).
        Used by reject_candidate_too_small and other methods that need immediate results.
        """
        if not CV2_AVAILABLE:
            return
        
        for item in self.detected_items:
            cx, cy = item["center"]
            r = item["radius"]
            dist = np.sqrt((hint_x - cx)**2 + (hint_y - cy)**2)
            if dist <= r:
                self._set_status(f"Location already has a detected planet. Click elsewhere.")
                return
        
        if self._is_point_in_rejected_region(hint_x, hint_y):
            self._set_status(f"Location was previously rejected. Click elsewhere.")
            return
        
        self.sweep_in_progress = True
        self.candidate_queue = []
        
        gray = self._get_cached_gray()
        h, w = gray.shape
        
        min_radius = self.min_radius_spin.value()
        max_radius = min(h, w) // 2
        
        search_radius = max_radius + 50
        x1 = max(0, hint_x - search_radius)
        y1 = max(0, hint_y - search_radius)
        x2 = min(w, hint_x + search_radius)
        y2 = min(h, hint_y + search_radius)
        
        region = gray[y1:y2, x1:x2]
        region_blurred = cv2.GaussianBlur(region, (9, 9), 2)
        
        base_thresh = self.threshold_spin.value()
        thresholds = [
            max(5, base_thresh - 20),
            max(5, base_thresh - 10),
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
                            
                            if self._is_in_rejected_region(cx, cy, r):
                                continue
                            if self._overlaps_existing(cx, cy, r):
                                continue
                            if not self._circle_satisfies_constraints(cx, cy, r):
                                continue
                            if dist > r + 50:
                                continue
                            
                            region_key = (cx // 50, cy // 50)
                            weight = self.region_weights.get(region_key, 0.5)
                            score = (1.0 / (dist + 1)) * weight * (r / 100.0)
                            
                            candidates.append({
                                "center": (cx, cy),
                                "radius": r,
                                "score": score,
                                "threshold": thresh,
                                "dist_from_hint": dist
                            })
        
        # Deduplicate
        unique_candidates = []
        for cand in candidates:
            is_duplicate = False
            for existing in unique_candidates:
                ecx, ecy = existing["center"]
                ccx, ccy = cand["center"]
                dist = np.sqrt((ecx - ccx)**2 + (ecy - ccy)**2)
                if dist < 20 and abs(existing["radius"] - cand["radius"]) < 15:
                    if cand["score"] > existing["score"]:
                        unique_candidates.remove(existing)
                        unique_candidates.append(cand)
                    is_duplicate = True
                    break
            if not is_duplicate:
                unique_candidates.append(cand)
        
        unique_candidates.sort(key=lambda c: c["score"], reverse=True)
        
        self.candidate_queue = unique_candidates
        
        if self.debug_check.isChecked():
            print(f"Sweep detection found {len(unique_candidates)} candidates near ({hint_x}, {hint_y})")
        
        if not unique_candidates:
            self._set_status(f"No circles detected at ({hint_x}, {hint_y}). Try adjusting threshold or click elsewhere.")
            self.sweep_in_progress = False
            return
        
#endregion
        self._show_next_candidate()

    #region CANDIDATE
    # Candidate queue: show next, approve, reject, region weighting
    def _show_next_candidate(self):
        """Show the next candidate from the queue."""
        # Filter out candidates that now overlap with existing detections or rejected regions
        while self.candidate_queue:
            cand = self.candidate_queue[0]
            cx, cy = cand["center"]
            r = cand["radius"]
            
            # Skip if now overlaps existing, is in rejected region, or fails constraints
            if self._overlaps_existing(cx, cy, r) or self._is_in_rejected_region(cx, cy, r):
                self.candidate_queue.pop(0)
                continue
            if not self._circle_satisfies_constraints(cx, cy, r):
                self.candidate_queue.pop(0)
                continue
            break
        
        if not self.candidate_queue:
            self.current_candidate = None
            self.sweep_in_progress = False
            self._set_status("No more candidates. Click elsewhere or adjust settings.")
            self._update_preview_with_circles()
            return
        
        self.current_candidate = self.candidate_queue.pop(0)
        cx, cy = self.current_candidate["center"]
        r = self.current_candidate["radius"]
        thresh = self.current_candidate["threshold"]
        remaining = len(self.candidate_queue)
        
        # Build constraint info for status
        constraint_info = ""
        if self.min_radius_constraint > 0 or self.max_radius_constraint > 0:
            constraint_info = f" [constraints: r>{self.min_radius_constraint:.0f}" if self.min_radius_constraint > 0 else " [constraints:"
            if self.max_radius_constraint > 0:
                constraint_info += f" r<{self.max_radius_constraint:.0f}"
            constraint_info += "]"
        
        self._set_status(f"Candidate r={r}{constraint_info} | Click INSIDE=approve, OUTSIDE=expand | Right-click INSIDE=shrink | {remaining} more")
        self._update_preview_with_circles()

    def _approve_candidate(self):
        """Approve the current candidate and add it as a detection."""
        if not self.current_candidate:
            return
        
        cx, cy = self.current_candidate["center"]
        r = self.current_candidate["radius"]
        
        # Add to detected items
        self._add_detected_planet(cx, cy, r)
        
        # Increase region weight for future detections
        self._add_region_weight(cx, cy, 0.5)
        
        self._set_status(f"Approved planet at ({cx}, {cy}) radius {r}")
        
        # Clear candidate and show next
        self.current_candidate = None
        self._show_next_candidate()
        self._refresh_items_display()

    def _reject_candidate(self):
        """Reject the current candidate and show next."""
        if not self.current_candidate:
            return
        
        cx, cy = self.current_candidate["center"]
        r = self.current_candidate["radius"]
        
        # Add to rejected regions
        self.rejected_regions.append({
            "center": (cx, cy),
            "radius": r,
            "reason": "candidate_rejected"
        })
        
        # Decrease region weight
        self._add_region_weight(cx, cy, -0.3)
        
        self._set_status(f"Rejected candidate at ({cx}, {cy})")
        self._save_detection_db()
        
        # Show next candidate
        self.current_candidate = None
        self._show_next_candidate()

    def _add_region_weight(self, x, y, delta):
        """Add weight to a region for probability accumulation."""
        region_key = (x // 50, y // 50)
        current = self.region_weights.get(region_key, 0.5)
        self.region_weights[region_key] = max(0.1, min(2.0, current + delta))

#endregion

    #region DET_EXPAND
    # Expand detection: grow radius via edge count + Hough confirmation
    def _expand_detection(self, item, click_x, click_y):
        """Remove existing detection and start new sweep with LARGER constraints.
        Left-clicking inside an existing circle always means 'make it bigger'.
        Preserves cumulative min_radius - it can only grow, never shrink.
        Uses async worker for heavy detection.
        """
        cx, cy = item["center"]
        old_r = item["radius"]
        
        # Remove the existing detection
        if item in self.detected_items:
            self.detected_items.remove(item)
        self._remove_from_column_lists(cx, cy)
        
        # Preserve existing positive points, add new ones
        # DO NOT clear constraints - cumulative expansion
        self._add_positive_point(cx, cy)
        self._add_positive_point(click_x, click_y)
        
        # The old radius is now the MINIMUM - circle can only get bigger
        self.min_radius_constraint = max(self.min_radius_constraint, old_r + 5)
        
        # Find max safe radius (can't overlap other planets or negative points)
        max_safe = min(self.current_image.width, self.current_image.height) // 2
        for other in self.detected_items:
            ox, oy = other["center"]
            o_r = other["radius"]
            dist = np.sqrt((cx - ox)**2 + (cy - oy)**2)
            max_before_overlap = dist - o_r - 5
            if max_before_overlap > 0:
                max_safe = min(max_safe, max_before_overlap)
        
        # Also constrain by negative points
        for nx, ny in self.negative_points:
            dist = np.sqrt((nx - cx)**2 + (ny - cy)**2)
            if dist > 0:
                max_safe = min(max_safe, dist - 2)
        
        if max_safe > self.min_radius_constraint:
            self.max_radius_constraint = max_safe
        
        self._set_status(f"Expanding from r={old_r}...")
        
        # Update preview immediately for visual feedback
        self._update_preview_with_circles()
        
        # Dispatch expansion to async worker
        if self._worker_busy:
            # Worker busy - just do sync sweep
            self._start_sweep_detection(cx, cy)
            if not self.current_candidate and not self.candidate_queue:
                self._create_constrained_circle()
            self._update_preview_with_circles()
            self._refresh_items_display()
        else:
            self._start_sweep_detection_async(cx, cy)
#endregion
