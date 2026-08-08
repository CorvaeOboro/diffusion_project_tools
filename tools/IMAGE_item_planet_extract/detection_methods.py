"""
 DETECTION METHODS
 Pluggable planet detectors for benchmarking and sweeping.

 Each detector is a pure function:
     def detect(image_rgb: np.ndarray, params: dict) -> List[Tuple[int, int, int]]
 returning a list of (cx, cy, radius) circles in image-pixel coordinates.

 No UI dependencies. Safe to import from headless scripts. The detectors are
 named, registered in METHODS, and parameter-driven so hypersweep scripts
 can grid-search configurations.

 Current registry:
   "hough_sweep"     - multi-parameter Hough sweep (matches UI _detect_circles)
   "contour_multi"   - binary/adaptive/edge contour + circularity filter
   "hough_simple"    - single-pass Hough (baseline)

VERSION::20260808
"""

#region IMPORTS
# Typing, NumPy, optional OpenCV
from __future__ import annotations

from typing import Callable, Dict, List, Tuple, Any, Optional
import numpy as np

try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False
#endregion


#region UTIL
# Grayscale conversion and overlapping-circle filter
Circle = Tuple[int, int, int]  # (cx, cy, radius)
Detector = Callable[[np.ndarray, Dict[str, Any]], List[Circle]]


def _to_gray(image_rgb: np.ndarray) -> np.ndarray:
    if image_rgb.ndim == 2:
        return image_rgb
    if not CV2_AVAILABLE:
        # Luminance approximation without cv2
        return (0.299 * image_rgb[:, :, 0]
                + 0.587 * image_rgb[:, :, 1]
                + 0.114 * image_rgb[:, :, 2]).astype(np.uint8)
    return cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)


def _filter_overlapping(circles: List[Circle], overlap_ratio: float = 0.8) -> List[Circle]:
    """Keep larger circles, drop ones whose center is inside another kept circle
    or that overlap significantly.
    """
    if not circles:
        return []
    sorted_c = sorted(circles, key=lambda c: c[2], reverse=True)
    kept: List[Circle] = []
    for cx, cy, r in sorted_c:
        overlaps = False
        for fx, fy, fr in kept:
            d = float(np.hypot(cx - fx, cy - fy))
            if d < max(r, fr) * overlap_ratio:
                overlaps = True
                break
        if not overlaps:
            kept.append((cx, cy, r))
    return kept


#endregion

#region DETECTORS
# Pluggable detector implementations: hough_simple, hough_sweep, contour_multi
def detect_hough_simple(image_rgb: np.ndarray, params: Dict[str, Any]) -> List[Circle]:
    """Single-pass Hough circle detection - baseline."""
    if not CV2_AVAILABLE:
        return []
    gray = _to_gray(image_rgb)
    h, w = gray.shape
    
    blur = params.get("blur", 9)
    dp = params.get("dp", 1.0)
    param1 = params.get("param1", 100)
    param2 = params.get("param2", 30)
    min_radius = params.get("min_radius", 50)
    max_radius = params.get("max_radius", min(h, w) // 2)
    min_dist = params.get("min_dist", max(min_radius * 2, 30))
    
    blurred = cv2.GaussianBlur(gray, (blur, blur), 2)
    circles = cv2.HoughCircles(
        blurred, cv2.HOUGH_GRADIENT,
        dp=dp, minDist=min_dist,
        param1=param1, param2=param2,
        minRadius=min_radius, maxRadius=max_radius,
    )
    
    out: List[Circle] = []
    if circles is not None:
        for c in circles[0]:
            out.append((int(c[0]), int(c[1]), int(c[2])))
    return _filter_overlapping(out)


def detect_hough_sweep(image_rgb: np.ndarray, params: Dict[str, Any]) -> List[Circle]:
    """Multi-parameter Hough sweep - mirrors the UI's _detect_circles."""
    if not CV2_AVAILABLE:
        return []
    gray = _to_gray(image_rgb)
    h, w = gray.shape
    
    min_radius = params.get("min_radius", 50)
    max_radius = params.get("max_radius", min(h, w) // 2)
    base_thresh = params.get("threshold", 60)
    blur_sizes = params.get("blur_sizes", [(5, 5), (9, 9), (15, 15)])
    dp_values = params.get("dp_values", [1.0, 1.5])
    param1_values = params.get("param1_values", [50, 100, 150])
    param2_values = params.get("param2_values", [
        max(5, base_thresh - 20),
        max(5, base_thresh - 10),
        base_thresh,
        base_thresh + 15,
        base_thresh + 30,
    ])
    min_dist = params.get("min_dist", max(min_radius * 2, 30))
    use_edges = params.get("use_edges", True)
    
    all_circles: List[Circle] = []
    
    for bsz in blur_sizes:
        blurred = cv2.GaussianBlur(gray, tuple(bsz), 2)
        for dp in dp_values:
            for p1 in param1_values:
                for p2 in param2_values:
                    circles = cv2.HoughCircles(
                        blurred, cv2.HOUGH_GRADIENT,
                        dp=dp, minDist=min_dist,
                        param1=p1, param2=p2,
                        minRadius=min_radius, maxRadius=max_radius,
                    )
                    if circles is not None:
                        for c in circles[0]:
                            all_circles.append((int(c[0]), int(c[1]), int(c[2])))
    
    if use_edges:
        blurred = cv2.GaussianBlur(gray, (9, 9), 2)
        edges = cv2.Canny(blurred, 50, 150)
        edges_dilated = cv2.dilate(edges, None, iterations=1)
        for p2 in [10, 20, 30]:
            circles = cv2.HoughCircles(
                edges_dilated, cv2.HOUGH_GRADIENT,
                dp=1, minDist=min_dist,
                param1=50, param2=p2,
                minRadius=min_radius, maxRadius=max_radius,
            )
            if circles is not None:
                for c in circles[0]:
                    all_circles.append((int(c[0]), int(c[1]), int(c[2])))
    
    return _filter_overlapping(all_circles)


def detect_contour_multi(image_rgb: np.ndarray, params: Dict[str, Any]) -> List[Circle]:
    """Binary/adaptive/edge contour detection with circularity filter."""
    if not CV2_AVAILABLE:
        return []
    gray = _to_gray(image_rgb)
    h, w = gray.shape
    
    min_radius = params.get("min_radius", 50)
    max_radius = params.get("max_radius", min(h, w) // 2)
    thresh_val = params.get("threshold", 60)
    min_circularity = params.get("min_circularity", 0.5)
    
    min_area = np.pi * min_radius * min_radius * 0.5
    max_area = np.pi * max_radius * max_radius * 1.5
    
    _, binary_bright = cv2.threshold(gray, thresh_val, 255, cv2.THRESH_BINARY)
    _, binary_dark = cv2.threshold(gray, 255 - thresh_val, 255, cv2.THRESH_BINARY_INV)
    adaptive = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 51, 5,
    )
    edges = cv2.Canny(gray, 50, 150)
    edges_dilated = cv2.dilate(edges, None, iterations=2)
    
    all_circles: List[Circle] = []
    for binary in [binary_bright, binary_dark, adaptive, edges_dilated]:
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if not (min_area <= area <= max_area):
                continue
            (cx, cy), radius = cv2.minEnclosingCircle(cnt)
            if not (min_radius <= radius <= max_radius):
                continue
            perimeter = cv2.arcLength(cnt, True)
            if perimeter <= 0:
                continue
            circularity = 4 * np.pi * area / (perimeter * perimeter)
            if circularity < min_circularity:
                continue
            all_circles.append((int(cx), int(cy), int(radius)))
    
    return _filter_overlapping(all_circles)


#endregion

#region REGISTRY
# Method registry and dispatch function
METHODS: Dict[str, Detector] = {
    "hough_simple": detect_hough_simple,
    "hough_sweep": detect_hough_sweep,
    "contour_multi": detect_contour_multi,
}


def detect(method: str, image_rgb: np.ndarray, params: Optional[Dict[str, Any]] = None) -> List[Circle]:
    if method not in METHODS:
        raise ValueError(f"Unknown detection method '{method}'. Known: {sorted(METHODS)}")
    return METHODS[method](image_rgb, params or {})
#endregion
