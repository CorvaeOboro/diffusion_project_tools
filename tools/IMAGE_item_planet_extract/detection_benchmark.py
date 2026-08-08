"""
 DETECTION BENCHMARK
 Headlessly evaluate a detector against an annotations dataset.

 Consumes:
   <dataset>/raw/<image>
   <dataset>/annotations.json

 Writes:
   <out>/benchmark_<method>.json  - per-image + aggregate metrics
   <out>/per_planet_<method>.csv  - (optional) flat per-planet row dump

 Metrics:
   - Circle IoU: treats each circle as a filled disk; IoU is intersection
     area / union area.
   - Greedy one-to-one matching: predicted circles are matched to GT circles
     at IoU >= iou_threshold in descending-IoU order.
   - TP / FP / FN, precision, recall, F1, mean matched IoU.

 Usage:
   python detection_benchmark.py <dataset_folder> <out_folder> \
       --method hough_sweep --iou 0.5 --csv

VERSION::20260808
"""

#region IMPORTS
# Argparse, CSV, JSON, OS, typing, NumPy, PIL, detection_methods
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

try:
    from .detection_methods import detect, METHODS
except ImportError:
    # Allow running as a standalone script
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from detection_methods import detect, METHODS  # type: ignore
#endregion


#region METRICS
# Circle IoU (analytical disk intersection) and greedy one-to-one matching
Circle = Tuple[int, int, int]  # (cx, cy, r)


def circle_iou(a: Circle, b: Circle) -> float:
    """Analytical IoU of two filled disks in the plane."""
    ax, ay, ar = a
    bx, by, br = b
    d = float(np.hypot(ax - bx, ay - by))
    if ar <= 0 or br <= 0:
        return 0.0
    # Disjoint
    if d >= ar + br:
        return 0.0
    # One contains the other
    if d + min(ar, br) <= max(ar, br):
        small = min(ar, br)
        large = max(ar, br)
        inter = np.pi * small * small
        union = np.pi * large * large
        return float(inter / union)
    # Lens area formula
    ar2, br2 = ar * ar, br * br
    alpha = np.arccos(np.clip((d * d + ar2 - br2) / (2 * d * ar), -1, 1))
    beta = np.arccos(np.clip((d * d + br2 - ar2) / (2 * d * br), -1, 1))
    inter = ar2 * alpha + br2 * beta \
        - 0.5 * (ar2 * np.sin(2 * alpha) + br2 * np.sin(2 * beta))
    union = np.pi * ar2 + np.pi * br2 - inter
    if union <= 0:
        return 0.0
    return float(max(0.0, min(1.0, inter / union)))


def match_circles(
    gt: List[Circle], pred: List[Circle], iou_threshold: float,
) -> Tuple[List[Tuple[int, int, float]], List[int], List[int]]:
    """Greedy one-to-one matching by descending IoU.
    
    Returns:
        matches: list of (gt_idx, pred_idx, iou)
        unmatched_gt_indices
        unmatched_pred_indices
    """
    pairs: List[Tuple[float, int, int]] = []
    for gi, g in enumerate(gt):
        for pi, p in enumerate(pred):
            iou = circle_iou(g, p)
            if iou >= iou_threshold:
                pairs.append((iou, gi, pi))
    pairs.sort(reverse=True)
    
    used_gt, used_pred = set(), set()
    matches: List[Tuple[int, int, float]] = []
    for iou, gi, pi in pairs:
        if gi in used_gt or pi in used_pred:
            continue
        used_gt.add(gi)
        used_pred.add(pi)
        matches.append((gi, pi, iou))
    
    unmatched_gt = [i for i in range(len(gt)) if i not in used_gt]
    unmatched_pred = [i for i in range(len(pred)) if i not in used_pred]
    return matches, unmatched_gt, unmatched_pred

#endregion

#region EVAL
# Dataset loading and full-dataset evaluation against ground truth
def load_annotations(dataset_folder: str) -> List[Dict[str, Any]]:
    ann_path = os.path.join(dataset_folder, "annotations.json")
    if not os.path.exists(ann_path):
        raise FileNotFoundError(f"annotations.json not found in {dataset_folder}")
    with open(ann_path, "r", encoding="utf-8") as f:
        return json.load(f)


def evaluate(
    dataset_folder: str,
    method: str,
    params: Optional[Dict[str, Any]] = None,
    iou_threshold: float = 0.5,
) -> Dict[str, Any]:
    """Run the detector on every annotated image. Returns aggregated results."""
    params = params or {}
    annotations = load_annotations(dataset_folder)
    raw_dir = os.path.join(dataset_folder, "raw")
    
    per_image: List[Dict[str, Any]] = []
    total_tp = total_fp = total_fn = 0
    iou_sum = 0.0
    iou_count = 0
    
    for ann in annotations:
        image_name = ann["image"]
        image_path = os.path.join(raw_dir, image_name)
        if not os.path.exists(image_path):
            print(f"  WARN: missing {image_path}, skipping")
            continue
        
        try:
            with Image.open(image_path) as im:
                img_rgb = np.array(im.convert("RGB"))
        except Exception as e:
            print(f"  ERROR loading {image_path}: {e}")
            continue
        
        gt: List[Circle] = [(int(p["cx"]), int(p["cy"]), int(p["r"])) for p in ann.get("planets", [])]
        pred: List[Circle] = detect(method, img_rgb, params)
        
        matches, unmatched_gt, unmatched_pred = match_circles(gt, pred, iou_threshold)
        tp = len(matches)
        fn = len(unmatched_gt)
        fp = len(unmatched_pred)
        total_tp += tp
        total_fp += fp
        total_fn += fn
        
        per_planet = []
        matched_gt = {gi: (pi, iou) for gi, pi, iou in matches}
        for gi, p in enumerate(ann.get("planets", [])):
            if gi in matched_gt:
                pi, iou = matched_gt[gi]
                pc = pred[pi]
                per_planet.append({
                    "letter": p.get("letter"),
                    "gt": [p["cx"], p["cy"], p["r"]],
                    "pred": [pc[0], pc[1], pc[2]],
                    "iou": iou,
                    "matched": True,
                })
                iou_sum += iou
                iou_count += 1
            else:
                per_planet.append({
                    "letter": p.get("letter"),
                    "gt": [p["cx"], p["cy"], p["r"]],
                    "pred": None,
                    "iou": 0.0,
                    "matched": False,
                })
        
        false_positives = [list(pred[pi]) for pi in unmatched_pred]
        
        per_image.append({
            "image": image_name,
            "gt_count": len(gt),
            "pred_count": len(pred),
            "tp": tp, "fp": fp, "fn": fn,
            "per_planet": per_planet,
            "false_positives": false_positives,
        })
        print(f"  {image_name}: gt={len(gt)} pred={len(pred)} tp={tp} fp={fp} fn={fn}")
    
    precision = total_tp / (total_tp + total_fp) if (total_tp + total_fp) else 0.0
    recall = total_tp / (total_tp + total_fn) if (total_tp + total_fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    mean_iou = iou_sum / iou_count if iou_count else 0.0
    
    return {
        "method": method,
        "params": params,
        "iou_threshold": iou_threshold,
        "num_images": len(per_image),
        "tp": total_tp, "fp": total_fp, "fn": total_fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "mean_matched_iou": mean_iou,
        "per_image": per_image,
    }


def _image_f1(tp: int, fp: int, fn: int) -> float:
    if tp == 0:
        return 0.0
    p = tp / (tp + fp) if (tp + fp) else 0.0
    r = tp / (tp + fn) if (tp + fn) else 0.0
    return 2 * p * r / (p + r) if (p + r) else 0.0


#endregion

#region REPORT
# Per-image F1, percentiles, size buckets, IoU histogram, markdown + CSV output
def _percentile(values: List[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    frac = k - lo
    return s[lo] * (1 - frac) + s[hi] * frac


def _size_buckets(radii: List[float], n: int = 6) -> List[tuple]:
    """Return a list of (lo, hi) edges covering observed radii in `n` bins.
    Falls back to a fixed default if input is empty or degenerate.
    """
    if not radii:
        return [(0, 20), (20, 40), (40, 60), (60, 80), (80, 120)]
    lo, hi = min(radii), max(radii)
    if hi - lo < 1:
        hi = lo + 1
    # Round bucket edges to whole pixels, slightly widen outer edges
    import math
    lo_r = max(0, int(math.floor(lo)))
    hi_r = int(math.ceil(hi)) + 1
    step = max(1, (hi_r - lo_r) // n)
    edges = [lo_r + i * step for i in range(n)]
    edges.append(max(hi_r, edges[-1] + step))
    return list(zip(edges[:-1], edges[1:]))


def _gt_size_table(per_image: List[Dict[str, Any]]) -> str:
    """Build a markdown table with matched/missed counts per GT-radius bucket.
    Reveals size-dependent failure modes (e.g., detector misses small planets).
    """
    # Collect all GT radii with match status
    records = []
    for img in per_image:
        for p in img.get("per_planet", []):
            gt = p.get("gt")
            if not gt:
                continue
            records.append((float(gt[2]), bool(p.get("matched"))))
    if not records:
        return "_No ground-truth planets._"
    
    radii = [r for r, _ in records]
    buckets = _size_buckets(radii)
    # Tally per bucket
    rows = []
    for lo, hi in buckets:
        in_bucket = [m for r, m in records if lo <= r < hi]
        if not in_bucket:
            continue
        total = len(in_bucket)
        matched = sum(1 for m in in_bucket if m)
        missed = total - matched
        recall = matched / total if total else 0.0
        rows.append((lo, hi, total, matched, missed, recall))
    if not rows:
        return "_No matched buckets to report._"
    
    lines = []
    lines.append("| GT radius (px) | GT count | matched (TP) | missed (FN) | recall |")
    lines.append("|---|---|---|---|---|")
    for lo, hi, total, matched, missed, recall in rows:
        # bar visualizing recall
        bar_len = int(round(20 * recall))
        bar = "#" * bar_len + "." * (20 - bar_len)
        lines.append(f"| {lo}-{hi} | {total} | {matched} | {missed} | "
                     f"`{bar}` {recall:.2f} |")
    # Identify the weakest bucket for a one-line interpretation
    worst = min(rows, key=lambda x: x[5])
    best = max(rows, key=lambda x: x[5])
    lines.append("")
    lines.append(f"_Weakest size bucket: **{worst[0]}-{worst[1]} px** "
                 f"(recall **{worst[5]:.2f}**, missed {worst[4]}/{worst[2]}). "
                 f"Strongest: **{best[0]}-{best[1]} px** (recall {best[5]:.2f})._")
    return "\n".join(lines)


def _iou_histogram(ious: List[float], buckets: int = 10) -> str:
    """Return a small ASCII histogram string of matched IoU values."""
    if not ious:
        return "  (no matched detections)"
    # Buckets from 0.0 to 1.0
    counts = [0] * buckets
    for v in ious:
        b = min(buckets - 1, max(0, int(v * buckets)))
        counts[b] += 1
    max_c = max(counts) or 1
    lines = []
    for i, c in enumerate(counts):
        lo = i / buckets
        hi = (i + 1) / buckets
        bar = "#" * int(round(30 * c / max_c))
        lines.append(f"  {lo:.1f}-{hi:.1f} | {bar:<30} {c}")
    return "\n".join(lines)


def write_markdown(report: Dict[str, Any], md_path: str) -> None:
    """Write a human-readable Markdown report covering high-level summary,
    per-image distribution, and a granular example of the best detection.
    
    The report is designed to give a newcomer three levels of understanding
    in one document: overall verdict, dataset-scale behavior, and one
    pixel-accurate worked example.
    """
    per_image = report.get("per_image", [])
    method = report.get("method", "?")
    params = report.get("params", {}) or {}
    iou_thr = report.get("iou_threshold", 0.5)
    num_images = report.get("num_images", len(per_image))
    tp = report.get("tp", 0)
    fp = report.get("fp", 0)
    fn = report.get("fn", 0)
    precision = report.get("precision", 0.0)
    recall = report.get("recall", 0.0)
    f1 = report.get("f1", 0.0)
    mean_iou = report.get("mean_matched_iou", 0.0)
    
    # Collect matched IoUs and per-image F1s
    all_ious: List[float] = []
    per_image_f1: List[float] = []
    best_match: Optional[Dict[str, Any]] = None  # single planet with highest IoU
    worst_matched: Optional[Dict[str, Any]] = None  # lowest-IoU matched planet
    zero_tp_images: List[str] = []
    perfect_images: List[str] = []
    
    for img in per_image:
        img_f1 = _image_f1(img.get("tp", 0), img.get("fp", 0), img.get("fn", 0))
        per_image_f1.append(img_f1)
        if img.get("tp", 0) == 0 and img.get("gt_count", 0) > 0:
            zero_tp_images.append(img["image"])
        if (img.get("fp", 0) == 0 and img.get("fn", 0) == 0
                and img.get("gt_count", 0) > 0):
            perfect_images.append(img["image"])
        for p in img.get("per_planet", []):
            if p.get("matched") and p.get("iou") is not None:
                all_ious.append(float(p["iou"]))
                if best_match is None or p["iou"] > best_match["iou"]:
                    best_match = {**p, "image": img["image"]}
                if worst_matched is None or p["iou"] < worst_matched["iou"]:
                    worst_matched = {**p, "image": img["image"]}
    
    # Best and worst image by F1 (tie-broken by matched IoU sum)
    def img_score(img):
        return (_image_f1(img.get("tp", 0), img.get("fp", 0), img.get("fn", 0)),
                sum(p.get("iou", 0) for p in img.get("per_planet", []) if p.get("matched")))
    best_img = max(per_image, key=img_score) if per_image else None
    worst_img = min(per_image, key=img_score) if per_image else None
    
    mean_f1 = sum(per_image_f1) / len(per_image_f1) if per_image_f1 else 0.0
    median_f1 = _percentile(per_image_f1, 0.5)
    
    iou_min = min(all_ious) if all_ious else 0.0
    iou_max = max(all_ious) if all_ious else 0.0
    iou_median = _percentile(all_ious, 0.5)
    iou_mean = sum(all_ious) / len(all_ious) if all_ious else 0.0
    
    total_gt = tp + fn
    total_pred = tp + fp
    
    # Interpretation sentence
    if f1 >= 0.9:
        verdict = "The detector is performing well on this dataset."
    elif f1 >= 0.7:
        verdict = "The detector is usable but misses or mislocates a notable fraction of planets."
    elif f1 >= 0.4:
        verdict = "The detector catches some planets but is unreliable at this IoU threshold."
    else:
        verdict = "The detector largely fails on this dataset at this IoU threshold - tuning or a different method is needed."
    
    # ---- Compose markdown ----
    L = []
    L.append(f"# Detection Benchmark Report: `{method}`")
    L.append("")
    L.append(f"_Generated from `{os.path.basename(md_path).replace('.md', '.json')}`._")
    L.append("")
    L.append("This report covers three levels of detail:")
    L.append("")
    L.append("1. **High-level** - one-line verdict and headline metrics.")
    L.append("2. **Mid-level** - distribution across the dataset "
             "(per-image F1, IoU spread, failure modes).")
    L.append("3. **Low-level** - one fully worked example planet at pixel granularity.")
    L.append("")
    L.append("---")
    L.append("")
    
    # ---- High level ----
    L.append("## 1. High-level summary")
    L.append("")
    L.append(f"- **Method:** `{method}`")
    if params:
        L.append(f"- **Params:** `{json.dumps(params)}`")
    else:
        L.append(f"- **Params:** (defaults)")
    L.append(f"- **IoU threshold (TP cutoff):** `{iou_thr}`")
    L.append(f"- **Dataset:** {num_images} images, {total_gt} ground-truth planets")
    L.append(f"- **Predictions made:** {total_pred}")
    L.append(f"- **True / False positives / False negatives:** **{tp}** / **{fp}** / **{fn}**")
    L.append(f"- **Precision:** **{precision:.3f}**  .  **Recall:** **{recall:.3f}**  .  **F1:** **{f1:.3f}**")
    L.append(f"- **Mean matched IoU:** **{mean_iou:.3f}**")
    L.append("")
    L.append(f"> {verdict}")
    L.append("")
    L.append("---")
    L.append("")
    
    # ---- Mid level ----
    L.append("## 2. Mid-level: distribution across the dataset")
    L.append("")
    L.append("### Per-image F1")
    L.append("")
    L.append(f"- Mean F1 across images: **{mean_f1:.3f}**")
    L.append(f"- Median F1 across images: **{median_f1:.3f}**")
    L.append(f"- Images with F1 = 1.0 (perfect): **{len(perfect_images)}** / {num_images}")
    L.append(f"- Images with 0 true positives: **{len(zero_tp_images)}** / {num_images}")
    L.append("")
    L.append("### Matched-IoU distribution (only TP detections)")
    L.append("")
    if all_ious:
        L.append(f"- count={len(all_ious)}  min={iou_min:.3f}  "
                 f"median={iou_median:.3f}  mean={iou_mean:.3f}  max={iou_max:.3f}")
        L.append("")
        L.append("```")
        L.append(_iou_histogram(all_ious))
        L.append("```")
    else:
        L.append("_No true positives - no IoU distribution to show._")
    L.append("")
    
    # Failure modes
    L.append("### Failure modes")
    L.append("")
    if zero_tp_images:
        L.append(f"- **{len(zero_tp_images)} image(s) had zero true positives.** Example(s): "
                 + ", ".join(f"`{n}`" for n in zero_tp_images[:5])
                 + ("..." if len(zero_tp_images) > 5 else ""))
    if fp > 0:
        L.append(f"- **{fp} false positive(s)** - circles found that did not match any GT planet at IoU >= {iou_thr}.")
    if fn > 0:
        L.append(f"- **{fn} false negative(s)** - ground-truth planets that were missed or matched at IoU < {iou_thr}.")
    if not zero_tp_images and fp == 0 and fn == 0:
        L.append("- No failures at this IoU threshold.")
    L.append("")
    
    # Size-dependent failure breakdown - surfaces whether small or large
    # planets are being missed.
    L.append("### Recall by ground-truth planet size")
    L.append("")
    L.append("Breakdown of GT planets bucketed by radius, showing how often "
             "the detector matched them at IoU >= "
             f"`{iou_thr}`. A big gap between buckets points to a "
             "size-dependent failure mode (e.g., missing small planets).")
    L.append("")
    L.append(_gt_size_table(per_image))
    L.append("")
    L.append("---")
    L.append("")
    
    # ---- Low level: best example ----
    L.append("## 3. Low-level: worked examples at pixel granularity")
    L.append("")
    
    if best_match is not None:
        gt = best_match["gt"]
        pr = best_match["pred"]
        # Pixel-level geometry of the match
        dx = pr[0] - gt[0]
        dy = pr[1] - gt[1]
        dr = pr[2] - gt[2]
        dist_centers = (dx * dx + dy * dy) ** 0.5
        L.append("### Best single detection")
        L.append("")
        L.append(f"- **Image:** `{best_match['image']}`")
        L.append(f"- **Planet label:** `{best_match.get('letter', '?')}`  (name: `{best_match.get('name', '?')}`)")
        L.append(f"- **Ground truth:** center=`({gt[0]}, {gt[1]})`, radius=`{gt[2]}`")
        L.append(f"- **Prediction:**  center=`({pr[0]}, {pr[1]})`, radius=`{pr[2]}`")
        L.append(f"- **Center error:** dx=`{dx}`, dy=`{dy}`, |d|=`{dist_centers:.2f}` px")
        L.append(f"- **Radius error:** dr=`{dr}` px (pred {'larger' if dr > 0 else 'smaller' if dr < 0 else 'equal'})")
        L.append(f"- **IoU:** **{best_match['iou']:.4f}**")
        L.append("")
        L.append("Interpretation: the detector locked onto this planet within "
                 f"`{dist_centers:.2f}` pixels of the true center and with a radius error of "
                 f"`{abs(dr)}` px. IoU >= {iou_thr} is the threshold to count as a true positive; "
                 f"this detection is well above that, giving a nearly one-to-one overlap.")
        L.append("")
    
    # Best image breakdown
    if best_img is not None:
        bf1 = _image_f1(best_img.get("tp", 0), best_img.get("fp", 0), best_img.get("fn", 0))
        L.append(f"### Best image: `{best_img['image']}`")
        L.append("")
        L.append(f"- gt={best_img.get('gt_count',0)}  pred={best_img.get('pred_count',0)}  "
                 f"TP/FP/FN = **{best_img.get('tp',0)}** / **{best_img.get('fp',0)}** / **{best_img.get('fn',0)}**"
                 f"  F1 = **{bf1:.3f}**")
        L.append("")
        L.append("| letter | matched | IoU | gt (cx, cy, r) | pred (cx, cy, r) |")
        L.append("|---|---|---|---|---|")
        for p in best_img.get("per_planet", []):
            gt = p["gt"]
            pr = p.get("pred")
            pr_s = f"({pr[0]}, {pr[1]}, {pr[2]})" if pr else "-"
            L.append(f"| {p.get('letter','?')} | {'Y' if p.get('matched') else 'N'} | "
                     f"{p.get('iou', 0):.3f} | ({gt[0]}, {gt[1]}, {gt[2]}) | {pr_s} |")
        fps = best_img.get("false_positives", [])
        if fps:
            L.append("")
            L.append(f"**False positives on this image ({len(fps)}):**")
            for c in fps[:10]:
                L.append(f"- center=({c[0]}, {c[1]}), radius={c[2]}")
            if len(fps) > 10:
                L.append(f"- ... and {len(fps) - 10} more")
        L.append("")
    
    # Worst image breakdown
    if worst_img is not None and (not best_img or worst_img["image"] != best_img["image"]):
        wf1 = _image_f1(worst_img.get("tp", 0), worst_img.get("fp", 0), worst_img.get("fn", 0))
        L.append(f"### Worst image: `{worst_img['image']}`")
        L.append("")
        L.append(f"- gt={worst_img.get('gt_count',0)}  pred={worst_img.get('pred_count',0)}  "
                 f"TP/FP/FN = **{worst_img.get('tp',0)}** / **{worst_img.get('fp',0)}** / **{worst_img.get('fn',0)}**"
                 f"  F1 = **{wf1:.3f}**")
        L.append("")
        L.append("| letter | matched | IoU | gt (cx, cy, r) | pred (cx, cy, r) |")
        L.append("|---|---|---|---|---|")
        for p in worst_img.get("per_planet", []):
            gt = p["gt"]
            pr = p.get("pred")
            pr_s = f"({pr[0]}, {pr[1]}, {pr[2]})" if pr else "-"
            L.append(f"| {p.get('letter','?')} | {'Y' if p.get('matched') else 'N'} | "
                     f"{p.get('iou', 0):.3f} | ({gt[0]}, {gt[1]}, {gt[2]}) | {pr_s} |")
        fps = worst_img.get("false_positives", [])
        if fps:
            L.append("")
            L.append(f"**False positives on this image ({len(fps)}):**")
            for c in fps[:10]:
                L.append(f"- center=({c[0]}, {c[1]}), radius={c[2]}")
            if len(fps) > 10:
                L.append(f"- ... and {len(fps) - 10} more")
        L.append("")
    
    # ---- Scope ----
    L.append("---")
    L.append("")
    L.append("## Scope and caveats")
    L.append("")
    L.append(f"- Matching is greedy one-to-one by descending IoU at threshold `{iou_thr}`; "
             "a planet matched at IoU below this counts as both a false positive and a false negative.")
    L.append("- IoU is computed analytically on the two disks (not via raster masks), "
             "so it is exact to float precision.")
    L.append("- Ground truth comes from the `annotations.json` in the dataset; synthetic "
             "datasets have pixel-perfect GT while real-image GT depends on the curator's "
             "locked detections in the extractor UI.")
    L.append(f"- This run used method `{method}` with the above params only; "
             "see the hypersweep report for comparative performance across parameter grids.")
    L.append("")
    
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))


def write_csv(report: Dict[str, Any], csv_path: str) -> None:
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["image", "letter", "matched", "iou",
                    "gt_cx", "gt_cy", "gt_r",
                    "pred_cx", "pred_cy", "pred_r"])
        for img in report["per_image"]:
            for p in img["per_planet"]:
                gt = p["gt"]
                pr = p["pred"] or [None, None, None]
                w.writerow([img["image"], p.get("letter"), p["matched"],
                            f"{p['iou']:.4f}",
                            gt[0], gt[1], gt[2],
                            pr[0], pr[1], pr[2]])

#endregion

#region ENTRY
# CLI entry point
def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark a planet detector.")
    parser.add_argument("dataset_folder", help="Folder containing raw/ + annotations.json")
    parser.add_argument("out_folder", help="Folder to write benchmark results")
    parser.add_argument("--method", default="hough_sweep", choices=sorted(METHODS.keys()))
    parser.add_argument("--iou", type=float, default=0.5,
                        help="IoU threshold for a detection to count as TP")
    parser.add_argument("--params", default=None,
                        help="Optional JSON string of detector params")
    parser.add_argument("--csv", action="store_true", help="Also write per-planet CSV")
    args = parser.parse_args(argv)
    
    params: Dict[str, Any] = {}
    if args.params:
        params = json.loads(args.params)
    
    os.makedirs(args.out_folder, exist_ok=True)
    
    report = evaluate(args.dataset_folder, args.method, params, args.iou)
    
    out_json = os.path.join(args.out_folder, f"benchmark_{args.method}.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    
    out_md = os.path.join(args.out_folder, f"benchmark_{args.method}.md")
    write_markdown(report, out_md)
    
    print("\n===== SUMMARY =====")
    print(f"method:  {report['method']}")
    print(f"images:  {report['num_images']}")
    print(f"TP/FP/FN: {report['tp']}/{report['fp']}/{report['fn']}")
    print(f"precision: {report['precision']:.3f}")
    print(f"recall:    {report['recall']:.3f}")
    print(f"F1:        {report['f1']:.3f}")
    print(f"mean matched IoU: {report['mean_matched_iou']:.3f}")
    print(f"report:    {out_json}")
    print(f"markdown:  {out_md}")
    
    if args.csv:
        csv_path = os.path.join(args.out_folder, f"per_planet_{args.method}.csv")
        write_csv(report, csv_path)
        print(f"csv:       {csv_path}")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
#endregion
