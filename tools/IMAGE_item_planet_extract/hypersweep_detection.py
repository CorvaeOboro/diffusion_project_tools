"""
 HYPERSWEEP DETECTION
 Grid-search detector parameters against the benchmark.

 Runs `detection_benchmark.evaluate` across a Cartesian product of parameter
 values and ranks configurations by mean_matched_iou * f1.

 Sweep spec is a JSON object mapping parameter name -> list of values, e.g.:
   { "min_radius": [30, 50, 80],
     "threshold":  [40, 60, 90] }

 Usage:
   python hypersweep_detection.py <dataset> <out_folder> \
       --method hough_sweep --sweep sweep.json --top 20

VERSION::20260808
"""

#region IMPORTS
# Argparse, itertools, JSON, OS, time, typing, detection_benchmark, detection_methods
from __future__ import annotations

import argparse
import itertools
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

try:
    from .detection_benchmark import evaluate, write_markdown as write_bench_md, _image_f1, _percentile
    from .detection_methods import METHODS
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from detection_benchmark import evaluate, write_markdown as write_bench_md, _image_f1, _percentile  # type: ignore
    from detection_methods import METHODS  # type: ignore
#endregion


#region SWEEP
# Grid expansion, hypersweep execution, and parameter sensitivity analysis
def _expand_grid(sweep: Dict[str, List[Any]]) -> List[Dict[str, Any]]:
    """Cartesian product of a parameter grid."""
    if not sweep:
        return [{}]
    keys = list(sweep.keys())
    values = [sweep[k] for k in keys]
    combos: List[Dict[str, Any]] = []
    for combo in itertools.product(*values):
        combos.append(dict(zip(keys, combo)))
    return combos


def hypersweep(
    dataset_folder: str,
    method: str,
    sweep: Dict[str, List[Any]],
    iou_threshold: float = 0.5,
    base_params: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Run evaluate() for every parameter combo. Returns list of result dicts
    sorted best-first by (f1, mean_matched_iou).
    """
    base = dict(base_params or {})
    combos = _expand_grid(sweep)
    print(f"Hypersweep: {len(combos)} configurations on method={method}")
    
    results: List[Dict[str, Any]] = []
    for i, combo in enumerate(combos, start=1):
        params = {**base, **combo}
        t0 = time.time()
        try:
            rep = evaluate(dataset_folder, method, params, iou_threshold)
        except Exception as e:
            print(f"  [{i}/{len(combos)}] ERROR {combo}: {e}")
            continue
        dt = time.time() - t0
        summary = {
            "combo": combo,
            "params": params,
            "precision": rep["precision"],
            "recall": rep["recall"],
            "f1": rep["f1"],
            "mean_matched_iou": rep["mean_matched_iou"],
            "tp": rep["tp"], "fp": rep["fp"], "fn": rep["fn"],
            "seconds": round(dt, 2),
        }
        results.append(summary)
        print(
            f"  [{i}/{len(combos)}] {combo} -> "
            f"f1={rep['f1']:.3f} iou={rep['mean_matched_iou']:.3f} "
            f"P={rep['precision']:.3f} R={rep['recall']:.3f} ({dt:.1f}s)"
        )
    
    # Rank by F1 then mean IoU
    results.sort(key=lambda r: (r["f1"], r["mean_matched_iou"]), reverse=True)
    return results


def _parameter_sensitivity(sweep, results):
    """For each swept parameter, mean/best F1 per value + overall spread.
    Parameters with high spread are the ones that actually matter.
    """
    out = []
    for key, values in sweep.items():
        if not isinstance(values, list) or len(values) < 2:
            continue
        per_value = {json.dumps(v): [] for v in values}
        for r in results:
            v = r.get("combo", {}).get(key)
            k = json.dumps(v)
            if k in per_value:
                per_value[k].append(r.get("f1", 0.0))
        rows = []
        for v in values:
            k = json.dumps(v)
            f1s = per_value.get(k, [])
            if f1s:
                rows.append({
                    "value": v,
                    "count": len(f1s),
                    "mean_f1": sum(f1s) / len(f1s),
                    "best_f1": max(f1s),
                })
        if rows:
            hi = max(r["mean_f1"] for r in rows)
            lo = min(r["mean_f1"] for r in rows)
            out.append({"param": key, "rows": rows, "spread": hi - lo})
    out.sort(key=lambda x: x["spread"], reverse=True)
    return out


#endregion

#region REPORT
# Markdown report: winner, distribution, parameter sensitivity, worked example
def write_hypersweep_markdown(dataset_folder, method, iou_threshold, sweep,
                              base_params, results, md_path,
                              rerun_best_for_example=True):
    """Write a markdown report: high-level (winner), mid-level (distribution
    and parameter sensitivity), low-level (winning config re-run with a
    pixel-granular best-planet example).
    """
    total = len(results)
    f1s = [r["f1"] for r in results]
    ious = [r["mean_matched_iou"] for r in results]
    times = [r.get("seconds", 0) for r in results]
    
    f1_mean = sum(f1s) / total if total else 0.0
    f1_median = _percentile(f1s, 0.5)
    f1_best = max(f1s) if f1s else 0.0
    f1_worst = min(f1s) if f1s else 0.0
    iou_mean = sum(ious) / total if total else 0.0
    iou_median = _percentile(ious, 0.5)
    total_time = sum(times)
    
    best = results[0] if results else None
    worst = results[-1] if results else None
    sensitivity = _parameter_sensitivity(sweep, results)
    
    best_report = None
    best_example = None
    best_image = None
    if rerun_best_for_example and best is not None:
        try:
            best_report = evaluate(dataset_folder, method,
                                    best.get("params", {}), iou_threshold)
        except Exception as e:
            print(f"  (could not re-run best for example: {e})")
    if best_report:
        for img in best_report.get("per_image", []):
            for p in img.get("per_planet", []):
                if p.get("matched"):
                    if best_example is None or p["iou"] > best_example["iou"]:
                        best_example = {**p, "image": img["image"]}
        def _score(im):
            return (_image_f1(im.get("tp", 0), im.get("fp", 0), im.get("fn", 0)),
                    sum(p.get("iou", 0) for p in im.get("per_planet", []) if p.get("matched")))
        pi = best_report.get("per_image", [])
        if pi:
            best_image = max(pi, key=_score)
    
    L = []
    L.append(f"# Hyperparameter Sweep Report: `{method}`")
    L.append("")
    L.append("Three levels of detail:")
    L.append("")
    L.append("1. **High-level** - what the sweep found and which config wins.")
    L.append("2. **Mid-level** - distribution across configurations and parameter sensitivity.")
    L.append("3. **Low-level** - the winning config re-run with one pixel-accurate example planet.")
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 1. High-level summary")
    L.append("")
    L.append(f"- **Method:** `{method}`")
    L.append(f"- **Base params:** `{json.dumps(base_params) if base_params else '(none)'}`")
    axes = ", ".join(f"`{k}` ({len(v)} values)" for k, v in sweep.items() if isinstance(v, list))
    L.append(f"- **Swept axes:** {axes or '(none)'}")
    L.append(f"- **Total configurations evaluated:** {total}")
    L.append(f"- **IoU threshold (TP cutoff):** `{iou_threshold}`")
    L.append(f"- **Total sweep time:** {total_time:.1f}s")
    L.append("")
    if best is not None:
        L.append("### Winning configuration")
        L.append("")
        L.append(f"- **combo:** `{json.dumps(best.get('combo', {}))}`")
        L.append(f"- **full params:** `{json.dumps(best.get('params', {}))}`")
        L.append(f"- **F1:** **{best['f1']:.3f}** "
                 f".  meanIoU: **{best['mean_matched_iou']:.3f}**"
                 f"  .  P: {best.get('precision',0):.3f}  "
                 f".  R: {best.get('recall',0):.3f}")
        L.append(f"- **TP/FP/FN:** {best.get('tp',0)} / {best.get('fp',0)} / {best.get('fn',0)}")
        L.append("")
    L.append("---")
    L.append("")
    L.append("## 2. Mid-level: distribution and parameter sensitivity")
    L.append("")
    L.append("### F1 distribution across configurations")
    L.append("")
    L.append(f"- mean F1: **{f1_mean:.3f}**")
    L.append(f"- median F1: **{f1_median:.3f}**")
    L.append(f"- best F1: **{f1_best:.3f}**")
    L.append(f"- worst F1: **{f1_worst:.3f}**")
    L.append(f"- spread (best - worst): **{(f1_best - f1_worst):.3f}**")
    L.append("")
    L.append("### Mean matched IoU distribution")
    L.append("")
    L.append(f"- mean: **{iou_mean:.3f}**  .  median: **{iou_median:.3f}**")
    L.append("")
    top_n = min(10, total)
    L.append(f"### Top {top_n} configurations")
    L.append("")
    L.append("| # | F1 | meanIoU | P | R | TP/FP/FN | seconds | combo |")
    L.append("|---|---|---|---|---|---|---|---|")
    for i, r in enumerate(results[:top_n], start=1):
        L.append(f"| {i} | {r['f1']:.3f} | {r['mean_matched_iou']:.3f} | "
                 f"{r.get('precision',0):.3f} | {r.get('recall',0):.3f} | "
                 f"{r.get('tp',0)}/{r.get('fp',0)}/{r.get('fn',0)} | "
                 f"{r.get('seconds',0):.1f} | `{json.dumps(r.get('combo', {}))}` |")
    L.append("")
    if worst is not None and worst is not best:
        L.append("### Worst configuration (for contrast)")
        L.append("")
        L.append(f"- combo: `{json.dumps(worst.get('combo', {}))}`")
        L.append(f"- F1: **{worst['f1']:.3f}**  "
                 f".  meanIoU: **{worst['mean_matched_iou']:.3f}**")
        L.append("")
    if sensitivity:
        L.append("### Parameter sensitivity (high spread = matters most)")
        L.append("")
        L.append("| param | spread of mean F1 | per-value mean F1 (best first) |")
        L.append("|---|---|---|")
        for s in sensitivity:
            rows = sorted(s["rows"], key=lambda r: r["mean_f1"], reverse=True)
            per_val = "  ".join(
                f"`{json.dumps(r['value'])}`={r['mean_f1']:.3f}" for r in rows
            )
            L.append(f"| `{s['param']}` | {s['spread']:.3f} | {per_val} |")
        L.append("")
    L.append("---")
    L.append("")
    L.append("## 3. Low-level: winning config, one fully worked example")
    L.append("")
    if best_report is None:
        L.append("_Best config was not re-run for per-image detail._")
    else:
        rep_f1 = best_report.get("f1", 0.0)
        rep_iou = best_report.get("mean_matched_iou", 0.0)
        L.append(f"The winning config was re-run against the dataset to collect per-image detail.")
        L.append("")
        L.append(f"- dataset: **{best_report.get('num_images', 0)}** images, "
                 f"**{best_report.get('tp', 0) + best_report.get('fn', 0)}** GT planets")
        L.append(f"- F1 = **{rep_f1:.3f}**  .  meanIoU = **{rep_iou:.3f}**")
        L.append(f"- TP/FP/FN = **{best_report.get('tp', 0)}** / "
                 f"**{best_report.get('fp', 0)}** / **{best_report.get('fn', 0)}**")
        L.append("")
        if best_example is not None:
            gt = best_example["gt"]; pr = best_example["pred"]
            dx = pr[0] - gt[0]; dy = pr[1] - gt[1]; dr = pr[2] - gt[2]
            dist = (dx * dx + dy * dy) ** 0.5
            L.append("### Best single detection produced by the winning config")
            L.append("")
            L.append(f"- **Image:** `{best_example['image']}`")
            L.append(f"- **Planet label:** `{best_example.get('letter', '?')}`")
            L.append(f"- **Ground truth:** center=`({gt[0]}, {gt[1]})`, radius=`{gt[2]}`")
            L.append(f"- **Prediction:**  center=`({pr[0]}, {pr[1]})`, radius=`{pr[2]}`")
            L.append(f"- **Center error:** dx=`{dx}`, dy=`{dy}`, |d|=`{dist:.2f}` px")
            L.append(f"- **Radius error:** dr=`{dr}` px")
            L.append(f"- **IoU:** **{best_example['iou']:.4f}**")
            L.append("")
        if best_image is not None:
            bf1 = _image_f1(best_image.get("tp", 0),
                            best_image.get("fp", 0),
                            best_image.get("fn", 0))
            L.append(f"### Best image under the winning config: `{best_image['image']}`")
            L.append("")
            L.append(f"- gt={best_image.get('gt_count', 0)}  "
                     f"pred={best_image.get('pred_count', 0)}  "
                     f"TP/FP/FN = **{best_image.get('tp', 0)}** / "
                     f"**{best_image.get('fp', 0)}** / **{best_image.get('fn', 0)}**"
                     f"  F1 = **{bf1:.3f}**")
            L.append("")
            L.append("| letter | matched | IoU | gt (cx, cy, r) | pred (cx, cy, r) |")
            L.append("|---|---|---|---|---|")
            for p in best_image.get("per_planet", []):
                gt = p["gt"]; pr = p.get("pred")
                pr_s = f"({pr[0]}, {pr[1]}, {pr[2]})" if pr else "-"
                L.append(f"| {p.get('letter','?')} | "
                         f"{'Y' if p.get('matched') else 'N'} | "
                         f"{p.get('iou', 0):.3f} | "
                         f"({gt[0]}, {gt[1]}, {gt[2]}) | {pr_s} |")
            L.append("")
    L.append("---")
    L.append("")
    L.append("## Scope and caveats")
    L.append("")
    L.append(f"- The sweep explored {total} point(s) in the Cartesian product of the axes listed above.")
    L.append("- Ranking is by F1 first, then by mean matched IoU as the tie-breaker.")
    L.append("- Parameter sensitivity is computed by averaging F1 over all combos that "
             "share a given value for one axis; high spread means varying that axis alone "
             "changes the score a lot, so it is a meaningful knob.")
    L.append("- The low-level example re-runs the detector with the winning config on "
             "the dataset to collect per-image / per-planet detail that is not captured "
             "in the sweep's aggregate metrics.")
    L.append("")
    
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))


#endregion

#region ENTRY
# CLI entry point
def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Grid-search detector parameters.")
    parser.add_argument("dataset_folder", help="Folder with raw/ + annotations.json")
    parser.add_argument("out_folder", help="Folder to write sweep results")
    parser.add_argument("--method", default="hough_sweep", choices=sorted(METHODS.keys()))
    parser.add_argument("--sweep", required=True,
                        help="Path to JSON grid spec, or inline JSON string")
    parser.add_argument("--base", default=None,
                        help="Base params JSON applied before each combo override")
    parser.add_argument("--iou", type=float, default=0.5)
    parser.add_argument("--top", type=int, default=20,
                        help="Print top-N configurations at the end")
    args = parser.parse_args(argv)
    
    # Load sweep
    sweep_raw = args.sweep
    if os.path.exists(sweep_raw):
        with open(sweep_raw, "r", encoding="utf-8") as f:
            sweep = json.load(f)
    else:
        sweep = json.loads(sweep_raw)
    
    base_params: Dict[str, Any] = {}
    if args.base:
        if os.path.exists(args.base):
            with open(args.base, "r", encoding="utf-8") as f:
                base_params = json.load(f)
        else:
            base_params = json.loads(args.base)
    
    os.makedirs(args.out_folder, exist_ok=True)
    
    results = hypersweep(
        args.dataset_folder, args.method, sweep,
        iou_threshold=args.iou, base_params=base_params,
    )
    
    out_json = os.path.join(args.out_folder, f"hypersweep_{args.method}.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump({
            "method": args.method,
            "iou_threshold": args.iou,
            "base_params": base_params,
            "sweep": sweep,
            "results": results,
        }, f, indent=2)
    
    out_md = os.path.join(args.out_folder, f"hypersweep_{args.method}.md")
    write_hypersweep_markdown(
        dataset_folder=args.dataset_folder,
        method=args.method,
        iou_threshold=args.iou,
        sweep=sweep,
        base_params=base_params,
        results=results,
        md_path=out_md,
    )
    
    print("\n===== TOP CONFIGURATIONS =====")
    for r in results[: args.top]:
        print(f"  f1={r['f1']:.3f} iou={r['mean_matched_iou']:.3f} "
              f"TP/FP/FN={r['tp']}/{r['fp']}/{r['fn']}  {r['combo']}")
    print(f"\nfull results: {out_json}")
    print(f"markdown:     {out_md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
#endregion
