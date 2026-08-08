"""
 PLANET DETECTION HELPERS
 Pure detection helper functions for planet extraction.

 Extracted from image_ITEM_planet_extract.py to separate pure CV logic
 from UI code. All functions are standalone and take explicit parameters.

 Functions:
   hough_profile_for_max    - Pick Hough parameters based on max-planets setting
   score_circle_fit         - Score circle by rim edge alignment
   refine_planet_fit        - Local search to maximize edge-fit score
   filter_overlapping_circles - Remove nested/overlapping circles
   index_to_letter          - Convert 0->A, 1->B, ..., 26->AA, ...
   next_letter              - Return next unused planet letter
   detect_planet_by_edge    - Edge-based planet detection at a point
   sweep_detection          - Hough sweep detection at a hint point
   expand_detection         - Expand circle radius using edge detection

VERSION::20260808
"""

#region IMPORTS
# NumPy and OpenCV optional import
from __future__ import annotations

import numpy as np

try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False
#endregion


#region DET_HOUGH
# Hough profile selection: parameter sets keyed on max planets setting
def hough_profile_for_max(max_planets, base_thresh, user_min_radius, img_h, img_w):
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


#endregion
#region DET_SCORE
# Circle fit scoring: rim edge alignment via gradient magnitude + radiality
def score_circle_fit(gray_f32, gx, gy, cx, cy, r):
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


#endregion
#region DET_REFINE
# Greedy local search to maximize edge-fit score around a candidate
def refine_planet_fit(gray_f32, gx, gy, cx, cy, r,
                      r_jitter=8, center_jitter=3,
                      constraint_check=None):
    """Greedy local search around (cx, cy, r) that maximizes
    `_score_circle_fit`. Returns (ncx, ncy, nr, score).

    `constraint_check(cx, cy, r) -> bool` is optional; if provided,
    candidates failing it are skipped (used to respect BAD points
    during refinement).
    """
    h, w = gray_f32.shape
    best = (cx, cy, r, score_circle_fit(gray_f32, gx, gy, cx, cy, r))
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
                if constraint_check is not None and not constraint_check(ncx, ncy, nr):
                    continue
                s = score_circle_fit(gray_f32, gx, gy, ncx, ncy, nr)
                if s > best[3]:
                    best = (ncx, ncy, nr, s)
    return best


#endregion
#region DET_FILTER
# Filter overlapping circles: keep larger, reject nested
def filter_overlapping_circles(circles):
    """Filter out nested/overlapping circles, keeping the first (largest).

    Args:
        circles: List of (cx, cy, r) tuples

    Returns:
        Filtered list with no nested circles
    """
    filtered = []
    for cx, cy, r in circles:
        overlaps = False
        for fx, fy, fr in filtered:
            dist = np.sqrt((cx - fx) ** 2 + (cy - fy) ** 2)
            # If centers are closer than the larger radius, it's nested
            if dist < max(r, fr) * 0.8:
                overlaps = True
                break

        if not overlaps:
            filtered.append((cx, cy, r))

    return filtered


#endregion
#region DET_NAMING
# Letter helpers: index-to-letter and next unused letter
def index_to_letter(i):
    """Convert 0->A, 1->B, ..., 25->Z, 26->AA, 27->AB, ..."""
    s = ""
    i = int(i)
    while True:
        s = chr(ord('A') + (i % 26)) + s
        i = i // 26 - 1
        if i < 0:
            break
    return s


def next_letter(used_letters):
    """Return the next unused planet letter (A,B,...,Z,AA,AB,...).

    Args:
        used_letters: Set of already-used letters

    Returns:
        Next available letter string
    """
    i = 0
    while True:
        letter = index_to_letter(i)
        if letter not in used_letters:
            return letter
        i += 1


#endregion
#region DET_EDGE
# Edge-based detection: find planet radius via Canny edge on radial spokes
def detect_planet_by_edge(gray, click_x, click_y, min_radius, max_radius):
    """Try to detect planet using edge-based method when Hough fails.

    Searches outward from click point at multiple angles to find the
    nearest edge pixel, returning the smallest radius found.

    Args:
        gray: Grayscale numpy array
        click_x, click_y: Click coordinates
        min_radius: Minimum radius to consider
        max_radius: Maximum radius to consider

    Returns:
        Best radius found, or None if no edge detected
    """
    if not CV2_AVAILABLE:
        return None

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


#endregion
#region DET_SWEEP
# Hough sweep detection: multi-threshold parameter grid search
def sweep_detection(gray, hint_x, hint_y, min_radius, max_radius,
                    base_thresh, x1, y1, x2, y2):
    """Run Hough sweep detection in a region around a hint point.

    Sweeps multiple threshold/dp/param1 combinations and scores candidates
    by proximity to hint and radius. Deduplicates by center proximity.

    Args:
        gray: Full grayscale numpy array
        hint_x, hint_y: Hint point coordinates (where user clicked)
        min_radius, max_radius: Radius bounds
        base_thresh: Base Hough param2 threshold
        x1, y1, x2, y2: Region bounds to search within

    Returns:
        List of candidate dicts sorted by score (descending):
        [{center, radius, score, threshold, dist_from_hint}, ...]
    """
    region = gray[y1:y2, x1:x2]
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
                        dist = np.sqrt((cx - hint_x) ** 2 + (cy - hint_y) ** 2)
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
            dist = np.sqrt((ecx - ccx) ** 2 + (ecy - ccy) ** 2)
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


#endregion
#region DET_EXPAND
# Expand detection: grow radius via edge count + Hough confirmation
def expand_detection(gray, cx, cy, old_r, min_radius, max_radius, base_thresh):
    """Expand planet radius using edge detection.

    Searches outward from current radius using edge detection, then
    tries Hough in the region around the planet.

    Args:
        gray: Full grayscale numpy array
        cx, cy: Planet center
        old_r: Current radius
        min_radius, max_radius: Radius bounds
        base_thresh: Base Hough param2 threshold

    Returns:
        New radius if found and larger than old_r, else None
    """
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
            region_blurred,
            cv2.HOUGH_GRADIENT,
            dp=1,
            minDist=min_radius,
            param1=100,
            param2=p2,
            minRadius=old_r,
            maxRadius=max_radius
        )
        if circles is not None:
            for c in circles[0]:
                hcx = int(c[0]) + rx1
                hcy = int(c[1]) + ry1
                hr = int(c[2])
                dist = np.sqrt((hcx - cx) ** 2 + (hcy - cy) ** 2)
                if dist < old_r * 0.5 and hr > best_r:
                    best_r = hr

    return best_r if best_r > old_r else None
#endregion
