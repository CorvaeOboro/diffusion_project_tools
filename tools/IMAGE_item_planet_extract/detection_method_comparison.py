"""
 DETECTION METHOD COMPARISON

 Runs every detection method (or a user-specified subset) from
 detection_methods.METHODS against the same dataset and emits:
   - comparison_<timestamp>.json  : aggregate + per-image records per method
   - comparison_<timestamp>.md    : ranked human-readable report with a
                                    "who catches what the others miss" diff
                                    and a size-bucket recall comparison.

 Usage:
   python detection_method_comparison.py <dataset_folder> <out_folder>
   python detection_method_comparison.py <dataset_folder> <out_folder> \
       --methods hough_sweep contour_multi --iou 0.5

 The "unique-catches" analysis identifies planets that only one method
 matched - these are the discriminating examples that reveal each method's
 unique strengths. Planets that NO method caught are the hardest cases,
 good candidates for manual inspection or for targeting with new methods.

VERSION::20260808
"""

#region IMPORTS
# Argparse, JSON, OS, time, typing, detection_benchmark, detection_methods
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

try:
    from .detection_benchmark import evaluate, _image_f1, _percentile, _gt_size_table
    from .detection_methods import METHODS
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from detection_benchmark import evaluate, _image_f1, _percentile, _gt_size_table  # type: ignore
    from detection_methods import METHODS  # type: ignore
#endregion


#region RUN
# Run all methods on the dataset and collect per-GT match status
def _gt_key(image: str, gt: List[int]) -> str:
    """Stable per-GT-planet identifier: image + rounded center + radius."""
    return f"{image}|{int(gt[0])},{int(gt[1])},{int(gt[2])}"


def _run_all(dataset_folder: str, methods: List[str], iou_threshold: float,
             params_by_method: Optional[Dict[str, Dict[str, Any]]] = None,
             ) -> Dict[str, Any]:
    """Run every method, capture per-GT match status keyed by GT identity."""
    params_by_method = params_by_method or {}
    reports: Dict[str, Dict[str, Any]] = {}
    # Map: gt_key -> {method: matched (bool)}
    gt_match_map: Dict[str, Dict[str, bool]] = {}
    gt_info: Dict[str, Dict[str, Any]] = {}  # gt_key -> {image, letter, gt}
    
    for method in methods:
        print(f"\n--- method: {method} ---")
        t0 = time.time()
        rep = evaluate(dataset_folder, method, params_by_method.get(method, {}),
                       iou_threshold)
        rep["seconds"] = time.time() - t0
        reports[method] = rep
        for img in rep.get("per_image", []):
            for p in img.get("per_planet", []):
                gt = p.get("gt")
                if not gt:
                    continue
                key = _gt_key(img["image"], gt)
                gt_match_map.setdefault(key, {})[method] = bool(p.get("matched"))
                gt_info.setdefault(key, {
                    "image": img["image"],
                    "letter": p.get("letter"),
                    "gt": gt,
                })
    return {
        "reports": reports,
        "gt_match_map": gt_match_map,
        "gt_info": gt_info,
    }

#endregion

#region ANALYSIS
# Unique-catch classification and per-method size-bucket recall
def _unique_catches(gt_match_map: Dict[str, Dict[str, bool]],
                    methods: List[str],
                    ) -> Dict[str, Any]:
    """Classify each GT planet by which methods matched it.
    
    Returns counts for:
      - all_methods : matched by every method (easy planets)
      - none        : matched by no method (hardest planets)
      - unique_to[m]: matched ONLY by method m (m's strength)
    """
    all_set: List[str] = []
    none_set: List[str] = []
    unique_to: Dict[str, List[str]] = {m: [] for m in methods}
    for key, matches in gt_match_map.items():
        matched_methods = [m for m in methods if matches.get(m)]
        if len(matched_methods) == len(methods):
            all_set.append(key)
        elif not matched_methods:
            none_set.append(key)
        elif len(matched_methods) == 1:
            unique_to[matched_methods[0]].append(key)
    return {"all": all_set, "none": none_set, "unique_to": unique_to}


def _size_bucket_recall_by_method(reports: Dict[str, Dict[str, Any]],
                                   methods: List[str]) -> Tuple[List[Tuple[int, int]], Dict[str, List[float]]]:
    """Compute per-method recall within shared GT radius buckets.
    Uses the first method's GT population to define the buckets, which is
    safe because GT is identical across methods on the same dataset.
    """
    from detection_benchmark import _size_buckets  # local import avoids circular at module load
    # Gather all GT radii from the first method's report
    first = reports[methods[0]]
    radii = []
    for img in first.get("per_image", []):
        for p in img.get("per_planet", []):
            gt = p.get("gt")
            if gt:
                radii.append(float(gt[2]))
    buckets = _size_buckets(radii)
    
    # For each method, tally matched/total per bucket
    per_method_recall: Dict[str, List[float]] = {m: [0.0] * len(buckets) for m in methods}
    per_method_counts: Dict[str, List[Tuple[int, int]]] = {m: [(0, 0)] * len(buckets) for m in methods}
    for m in methods:
        rep = reports[m]
        tallies = [[0, 0] for _ in buckets]  # [matched, total]
        for img in rep.get("per_image", []):
            for p in img.get("per_planet", []):
                gt = p.get("gt")
                if not gt:
                    continue
                r = float(gt[2])
                for i, (lo, hi) in enumerate(buckets):
                    if lo <= r < hi:
                        tallies[i][1] += 1
                        if p.get("matched"):
                            tallies[i][0] += 1
                        break
        per_method_recall[m] = [
            (matched / total) if total else 0.0
            for matched, total in tallies
        ]
        per_method_counts[m] = [(matched, total) for matched, total in tallies]
    return buckets, per_method_recall

#endregion

#region REPORT
# Ranked markdown report: per-method comparison, unique catches, worked examples
def write_comparison_markdown(result: Dict[str, Any],
                               methods: List[str],
                               iou_threshold: float,
                               md_path: str) -> None:
    reports = result["reports"]
    gt_match_map = result["gt_match_map"]
    gt_info = result["gt_info"]
    
    # Ranking by F1, tie-break by mean IoU
    ranked = sorted(methods,
                    key=lambda m: (reports[m]["f1"], reports[m]["mean_matched_iou"]),
                    reverse=True)
    winner = ranked[0]
    
    unique = _unique_catches(gt_match_map, methods)
    buckets, per_method_recall = _size_bucket_recall_by_method(reports, methods)
    
    L: List[str] = []
    L.append("# Detection Method Comparison Report")
    L.append("")
    L.append("Three levels of detail, same spectrum as the per-method report:")
    L.append("")
    L.append("1. **High-level** - ranking and headline F1/P/R/IoU per method.")
    L.append("2. **Mid-level** - per-bucket recall comparison and "
             "\"who catches what the others miss\".")
    L.append("3. **Low-level** - one fully worked example planet each for: "
             "what every method nails, what only the winner catches, and what "
             "no method catches.")
    L.append("")
    L.append("---")
    L.append("")
    
    # ---- High-level ----
    L.append("## 1. High-level ranking")
    L.append("")
    L.append(f"- **Dataset:** `{os.path.basename(os.path.dirname(md_path))}`"
             f"  .  **IoU threshold:** `{iou_threshold}`")
    L.append(f"- **Winner:** `{winner}` with F1 = "
             f"**{reports[winner]['f1']:.3f}**")
    L.append("")
    L.append("| rank | method | F1 | P | R | meanIoU | TP | FP | FN | seconds |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for i, m in enumerate(ranked, start=1):
        r = reports[m]
        L.append(f"| {i} | `{m}` | **{r['f1']:.3f}** | {r['precision']:.3f} | "
                 f"{r['recall']:.3f} | {r['mean_matched_iou']:.3f} | "
                 f"{r['tp']} | {r['fp']} | {r['fn']} | {r.get('seconds',0):.1f} |")
    L.append("")
    L.append("---")
    L.append("")
    
    # ---- Mid-level ----
    L.append("## 2. Mid-level: where methods agree and disagree")
    L.append("")
    
    # Size-bucket recall comparison
    L.append("### Recall by GT planet radius, per method")
    L.append("")
    header = "| GT radius (px) | count | " + " | ".join(f"`{m}`" for m in methods) + " |"
    sep = "|---|---|" + "|".join(["---"] * len(methods)) + "|"
    L.append(header)
    L.append(sep)
    # Determine counts from first method's tallies (same GT)
    # Re-run tally to get total count in each bucket
    radii_all = [float(p["gt"][2]) for img in reports[methods[0]].get("per_image", [])
                 for p in img.get("per_planet", []) if p.get("gt")]
    for i, (lo, hi) in enumerate(buckets):
        total_in_bucket = sum(1 for r in radii_all if lo <= r < hi)
        if total_in_bucket == 0:
            continue
        cells = " | ".join(f"{per_method_recall[m][i]:.2f}" for m in methods)
        L.append(f"| {lo}-{hi} | {total_in_bucket} | {cells} |")
    L.append("")
    
    # Unique catches summary
    total_gt = len(gt_match_map)
    L.append("### Who catches what the others miss")
    L.append("")
    L.append(f"- Total unique GT planets across dataset: **{total_gt}**")
    L.append(f"- **Caught by ALL methods** (easy): **{len(unique['all'])}** "
             f"({100 * len(unique['all']) / total_gt:.1f}%)")
    L.append(f"- **Caught by NO method** (hardest): **{len(unique['none'])}** "
             f"({100 * len(unique['none']) / total_gt:.1f}%)")
    L.append("")
    L.append("Per-method unique catches (planet caught by only this method):")
    L.append("")
    L.append("| method | unique catches | share of that method's TP |")
    L.append("|---|---|---|")
    for m in methods:
        tp = reports[m]["tp"]
        u = len(unique["unique_to"][m])
        share = (u / tp) if tp else 0.0
        L.append(f"| `{m}` | {u} | {share:.2%} |")
    L.append("")
    L.append("_Interpretation: a high unique-catch count means that method "
             "has a distinct strength the others lack. A low count means it "
             "is redundant with the rest. The 'caught by NO method' set is "
             "the hardest slice of the dataset - worth manual inspection._")
    L.append("")
    L.append("---")
    L.append("")
    
    # ---- Low level: worked examples ----
    L.append("## 3. Low-level: one worked example per category")
    L.append("")
    
    def _example_from_keys(keys: List[str], limit: int = 5) -> List[str]:
        lines = []
        if not keys:
            lines.append("_(none)_")
            return lines
        for k in keys[:limit]:
            info = gt_info[k]
            gt = info["gt"]
            lines.append(f"- `{info['image']}` planet `{info.get('letter','?')}` "
                         f"center=({gt[0]}, {gt[1]}) r={gt[2]}")
        if len(keys) > limit:
            lines.append(f"- ... and {len(keys) - limit} more")
        return lines
    
    L.append(f"### Caught by every method ({len(unique['all'])} planets)")
    L.append("")
    L.extend(_example_from_keys(unique["all"]))
    L.append("")
    
    for m in methods:
        ku = unique["unique_to"][m]
        L.append(f"### Only `{m}` caught these ({len(ku)} planets)")
        L.append("")
        L.extend(_example_from_keys(ku))
        L.append("")
    
    L.append(f"### Caught by NO method (hardest, {len(unique['none'])} planets)")
    L.append("")
    L.extend(_example_from_keys(unique["none"], limit=10))
    L.append("")
    
    # Pixel-granular best single detection across all methods
    best_detection: Optional[Dict[str, Any]] = None
    best_method_for_planet: Optional[str] = None
    for m in methods:
        for img in reports[m].get("per_image", []):
            for p in img.get("per_planet", []):
                if p.get("matched") and p.get("iou") is not None:
                    if best_detection is None or p["iou"] > best_detection["iou"]:
                        best_detection = {**p, "image": img["image"]}
                        best_method_for_planet = m
    if best_detection is not None:
        gt = best_detection["gt"]; pr = best_detection["pred"]
        dx = pr[0] - gt[0]; dy = pr[1] - gt[1]; dr = pr[2] - gt[2]
        dist = (dx * dx + dy * dy) ** 0.5
        L.append(f"### Tightest detection across all methods: `{best_method_for_planet}`")
        L.append("")
        L.append(f"- **Image:** `{best_detection['image']}`")
        L.append(f"- **Planet label:** `{best_detection.get('letter','?')}`")
        L.append(f"- **Ground truth:** center=`({gt[0]}, {gt[1]})`, radius=`{gt[2]}`")
        L.append(f"- **Prediction:**  center=`({pr[0]}, {pr[1]})`, radius=`{pr[2]}`")
        L.append(f"- **Center error:** |d|=`{dist:.2f}` px  .  **Radius error:** `{dr}` px")
        L.append(f"- **IoU:** **{best_detection['iou']:.4f}**")
        L.append("")
    
    L.append("---")
    L.append("")
    L.append("## Scope and caveats")
    L.append("")
    L.append("- All methods were run with default params (unless overridden via "
             "`--method-params`); tuning each method via hypersweep first would "
             "change the ranking.")
    L.append("- The 'caught by' analysis treats a GT planet as caught if any "
             f"prediction matched it at IoU >= `{iou_threshold}`.")
    L.append("- Unique catches are computed per-planet, not per-image: one "
             "method scoring a TP on a planet the others missed contributes to "
             "its unique count even if another method scored TPs elsewhere in "
             "the same image.")
    L.append("- GT identity is defined by `(image, rounded center, radius)`; "
             "this is stable under the current synthetic GT but may collide if "
             "two real annotations land on the same pixel.")
    L.append("")
    
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))

#endregion

#region ENTRY
# CLI entry point
def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Compare multiple detection methods on one dataset.")
    parser.add_argument("dataset_folder", help="Folder with raw/ + annotations.json")
    parser.add_argument("out_folder", help="Folder to write comparison results")
    parser.add_argument("--methods", nargs="+", default=None,
                        help=f"Methods to compare (default: all). Choices: {sorted(METHODS.keys())}")
    parser.add_argument("--iou", type=float, default=0.5)
    parser.add_argument("--method-params", default=None,
                        help="JSON mapping of method -> params dict, or a file path")
    args = parser.parse_args(argv)
    
    methods = args.methods or sorted(METHODS.keys())
    # Validate
    bad = [m for m in methods if m not in METHODS]
    if bad:
        parser.error(f"unknown methods: {bad}  (choices: {sorted(METHODS.keys())})")
    
    params_by_method: Dict[str, Dict[str, Any]] = {}
    if args.method_params:
        if os.path.exists(args.method_params):
            with open(args.method_params, "r", encoding="utf-8") as f:
                params_by_method = json.load(f)
        else:
            params_by_method = json.loads(args.method_params)
    
    os.makedirs(args.out_folder, exist_ok=True)
    
    result = _run_all(args.dataset_folder, methods, args.iou, params_by_method)
    
    out_json = os.path.join(args.out_folder, "comparison.json")
    with open(out_json, "w", encoding="utf-8") as f:
        # Strip heavy per_image from each report for the top-level JSON
        # (still available if user re-runs benchmark for a specific method)
        payload = {
            "iou_threshold": args.iou,
            "methods": methods,
            "aggregate": {m: {k: v for k, v in r.items() if k != "per_image"}
                          for m, r in result["reports"].items()},
            "unique_catches": _unique_catches(result["gt_match_map"], methods),
        }
        json.dump(payload, f, indent=2)
    
    out_md = os.path.join(args.out_folder, "comparison.md")
    write_comparison_markdown(result, methods, args.iou, out_md)
    
    print("\n===== COMPARISON SUMMARY =====")
    ranked = sorted(methods,
                    key=lambda m: (result["reports"][m]["f1"],
                                   result["reports"][m]["mean_matched_iou"]),
                    reverse=True)
    for i, m in enumerate(ranked, start=1):
        r = result["reports"][m]
        print(f"  {i}. {m:15s}  F1={r['f1']:.3f}  P={r['precision']:.3f}  "
              f"R={r['recall']:.3f}  IoU={r['mean_matched_iou']:.3f}")
    print(f"\nreport:    {out_json}")
    print(f"markdown:  {out_md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
#endregion
