"""
 PLANET STATE
 State lifecycle, DB persistence, constraint system, and naming.

 Extracted from image_ITEM_planet_extract.py to separate state management
 from UI code. The StateManager class encapsulates all session-scoped
 state variables with explicit lifecycle methods.

 Classes:
   StateManager - Holds all session state, handles DB persistence,
                  constraint checking, and naming

VERSION::20260808
"""

#region IMPORTS
# OS, regex, JSON, NumPy, detection helper for next_letter
from __future__ import annotations

import os
import re
import json
import numpy as np

from planet_detection_helpers import next_letter
#endregion


class StateManager:
    """Manages all session-scoped state for the planet extraction tool.
#region ST_INIT
# State lifecycle: reset all session-scoped variables

    Provides:
      - reset_session_state(): Clear ALL state for a new image
      - save_detection_db() / load_detection_db(): JSON persistence
      - Constraint system: overlaps, rejected regions, positive/negative points
      - Naming: letter assignment, unique names, base name from filename
    """

    def __init__(self):
        self.reset_session_state()

        # Image info (set on load, not cleared by reset_session_state)
        self.current_image = None
        self.current_image_path = ""
        self.detection_db_path = ""

        # Cached grayscale (managed externally, not part of session state)
        self._cached_gray = None
        self._cached_gray_path = ""

    # ================================================================
    # STATE LIFECYCLE
    # ================================================================

    def reset_session_state(self):
        """Clear ALL session-scoped state variables.

        Called from _load_image (before _load_detection_db), _clear_all,
        and _mark_completed. This is the single source of truth for what
        state exists and ensures no state bleeds between images.
        """
        # Detected items and column lists
        self.detected_items = []
        self.circle_items = []
        self.bg_items = []
        self._circle_removed_centers = set()
        self._bg_removed_centers = set()
        self.name_counts = {}

        # Click hints and tracing
        self.hint_points = []
        self._tracing_planet_center = None
        self._pending_boundary_points_by_center = {}

        # Detection database (persisted per-image)
        self.locked_detections = []
        self.rejected_regions = []

        # Reactive detection system
        self.candidate_queue = []
        self.current_candidate = None
        self.region_weights = {}
        self.sweep_in_progress = False

        # Constraint learning system
        self.positive_points = []
        self.negative_points = []
        self.min_radius_constraint = 0
        self.max_radius_constraint = 0
        self.current_hint_center = None

        # Selection state
        self.selected_center = None

        # Click queue
        self._click_queue = []

        # Cached grayscale
        self._cached_gray = None
        self._cached_gray_path = ""

    # ================================================================
    # DB PERSISTENCE
    # ================================================================

#endregion
#region ST_DB
# DB persistence: save/load detection database JSON per image
    def save_detection_db(self, debug=False):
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
            if debug:
                print(f"Saved detection DB to {db_path}")
        except Exception as e:
            if debug:
                print(f"Error saving detection DB: {e}")

    def load_detection_db(self, debug=False):
        """Load detection database from JSON file for current image.

        Returns True if DB was loaded, False if no DB found or error.
        """
        if not self.current_image_path:
            return False

        base_path = os.path.splitext(self.current_image_path)[0]
        db_path = f"{base_path}_detection_db.json"
        self.detection_db_path = db_path

        if not os.path.exists(db_path):
            return False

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

            if debug:
                print(f"Loaded detection DB: {len(self.locked_detections)} locked, {len(self.rejected_regions)} rejected")

            return True

        except Exception as e:
            if debug:
                print(f"Error loading detection DB: {e}")
            return False

    # ================================================================
    # CONSTRAINT SYSTEM
    # ================================================================

#endregion
#region ST_CONSTR
# Constraint system: overlaps, rejected regions, positive/negative points
    def overlaps_existing(self, cx, cy, r, exclude_item=None):
        """Check if a circle at (cx, cy, r) overlaps any existing detected
        planet or locked detection.

        Args:
            cx, cy, r: Circle to check
            exclude_item: Item dict to skip (when checking against self)

        Returns:
            True if circle overlaps an existing planet
        """
        for item in self.detected_items:
            if exclude_item is not None and item is exclude_item:
                continue
            ex, ey = item["center"]
            er = item["radius"]
            dist = np.sqrt((cx - ex) ** 2 + (cy - ey) ** 2)
            # New circle's center inside existing circle
            if dist < er:
                return True
            # Existing circle's center inside new circle
            if dist < r:
                return True
            # Circles overlap significantly (distance < sum of radii * 0.7)
            if dist < (r + er) * 0.7:
                return True
        # Also check locked detections
        for locked in self.locked_detections:
            ex, ey = locked["center"]
            er = locked["radius"]
            dist = np.sqrt((cx - ex) ** 2 + (cy - ey) ** 2)
            if dist < er:
                return True
            if dist < r:
                return True
            if dist < (r + er) * 0.7:
                return True
        return False

    def is_in_rejected_region(self, cx, cy, r):
        """Check if a detection is in a previously rejected region."""
        for rejected in self.rejected_regions:
            rx, ry = rejected["center"]
            rr = rejected["radius"]
            dist = np.sqrt((cx - rx) ** 2 + (cy - ry) ** 2)
            # Consider rejected if centers are close and radii are similar
            if dist < max(r, rr) * 0.5 and abs(r - rr) < max(r, rr) * 0.3:
                return True
        return False

    def is_point_in_rejected_region(self, x, y):
        """Check if a point is inside any rejected region."""
        for rejected in self.rejected_regions:
            rx, ry = rejected["center"]
            rr = rejected["radius"]
            dist = np.sqrt((x - rx) ** 2 + (y - ry) ** 2)
            if dist <= rr:
                return True
        return False

    def clear_indication_constraints(self):
        """Clear positive constraints when starting a new planet indication.
        NEGATIVE POINTS ARE NEVER CLEARED - they persist across all indications.
        """
        self.positive_points = []
        # DO NOT clear negative_points - they are permanent BAD markers
        self.min_radius_constraint = 0
        self.max_radius_constraint = 0
        self.current_hint_center = None

    def add_positive_point(self, x, y, debug=False):
        """Add a positive point - this point MUST be inside the final circle."""
        self.positive_points.append((x, y))

        # Update hint center as average of all positive points
        if self.positive_points:
            avg_x = sum(p[0] for p in self.positive_points) / len(self.positive_points)
            avg_y = sum(p[1] for p in self.positive_points) / len(self.positive_points)
            self.current_hint_center = (int(avg_x), int(avg_y))

            # Update minimum radius - must include all positive points from center
            for px, py in self.positive_points:
                dist = np.sqrt((px - self.current_hint_center[0]) ** 2 + (py - self.current_hint_center[1]) ** 2)
                self.min_radius_constraint = max(self.min_radius_constraint, dist + 5)

        if debug:
            print(f"Added positive point ({x}, {y}), min_radius now {self.min_radius_constraint:.0f}")

    def add_negative_point(self, x, y, debug=False):
        """Add a negative point - this point must NOT be inside the final circle."""
        self.negative_points.append((x, y))

        # Update maximum radius constraint based on negative points
        if self.current_hint_center:
            cx, cy = self.current_hint_center
            dist = np.sqrt((x - cx) ** 2 + (y - cy) ** 2)
            if self.max_radius_constraint == 0:
                self.max_radius_constraint = dist - 5
            else:
                self.max_radius_constraint = min(self.max_radius_constraint, dist - 5)

        if debug:
            print(f"Added negative point ({x}, {y}), max_radius now {self.max_radius_constraint:.0f}")

    def circle_satisfies_constraints(self, cx, cy, r):
        """Check if a circle satisfies ALL positive and negative constraints.
        - ALL positive points must be INSIDE the circle
        - ALL negative points must be OUTSIDE the circle
        - Radius must be within min/max constraints
        - Circle must not overlap other detected planets
        """
        # All positive points must be inside the circle
        for px, py in self.positive_points:
            dist = np.sqrt((px - cx) ** 2 + (py - cy) ** 2)
            if dist > r:
                return False  # Positive point outside circle = bad

        # ALL negative points must be outside the circle (persistent bad markers)
        for nx, ny in self.negative_points:
            dist = np.sqrt((nx - cx) ** 2 + (ny - cy) ** 2)
            if dist < r:
                return False  # Negative point inside circle = bad

        # Check radius constraints
        if self.min_radius_constraint > 0 and r < self.min_radius_constraint:
            return False
        if self.max_radius_constraint > 0 and r > self.max_radius_constraint:
            return False

        return True

    def validate_circle(self, cx, cy, r, exclude_item=None):
        """Consolidated circle validation: checks overlaps, rejected regions,
        AND point constraints in one call.

        Returns (ok, reason) where reason is None if ok, or a string
        describing why the circle was rejected.
        """
        if self.overlaps_existing(cx, cy, r, exclude_item):
            return False, "overlaps existing planet"
        if self.is_in_rejected_region(cx, cy, r):
            return False, "in rejected region"
        if not self.circle_satisfies_constraints(cx, cy, r):
            return False, "fails point constraints"
        return True, None

    # ================================================================
    # NAMING
    # ================================================================

#endregion
#region ST_NAME
# Naming: letter assignment, base name from filename, unique names, OCR cleaning
    def get_next_letter(self):
        """Return the next unused planet letter (A,B,...,Z,AA,AB,...).
        Letters are unique across current detected_items.
        """
        used = {item.get("letter") for item in self.detected_items if item.get("letter")}
        return next_letter(used)

    def get_base_name_from_filename(self):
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

    def get_unique_name(self, base_name, prefix="", suffix=""):
        """Get unique name with variant suffix.

        Note: The first occurrence returns the name without a suffix.
        The second occurrence gets _v1, the third _v2, etc.
        (This matches the original behavior; see report issue m4.)
        """
        # If no prefix provided, use filename as base
        if not prefix:
            prefix = self.get_base_name_from_filename() + "_"

        full_name = f"{prefix}{base_name}{suffix}"

        if full_name not in self.name_counts:
            self.name_counts[full_name] = 1
            return full_name
        else:
            self.name_counts[full_name] += 1
            return f"{full_name}_v{self.name_counts[full_name]}"

    @staticmethod
    def clean_ocr_text(text):
        """Clean OCR text for filename use."""
        cleaned = re.sub(r'[^\w\s-]', '', text)
        cleaned = re.sub(r'\s+', '_', cleaned.strip())
        cleaned = cleaned.lower().strip('_')
        return cleaned
#endregion
