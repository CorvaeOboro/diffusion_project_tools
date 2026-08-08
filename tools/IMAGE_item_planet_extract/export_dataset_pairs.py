"""
 EXPORT DATASET PAIRS
 Build a detection-benchmark dataset from approved planet extractions.

 Scans a folder for image files that have an accompanying
 <image>_detection_db.json file (produced by image_ITEM_planet_extract) and
 writes a canonical dataset:

     <out>/
         raw/<image>.<ext>          - copy of the source image
         masks/<image>.png          - binary mask (white = planet, black = bg)
         circles/<image>.png        - visualization with circles + letters (optional)
         annotations.json           - array of per-image records

 Each annotations.json record:
     {
       "image": "<basename>.<ext>",
       "width": <int>, "height": <int>,
       "planets": [
         {"letter": "A", "cx": <int>, "cy": <int>, "r": <int>,
          "name": "<str>", "locked": <bool>}
       ]
     }

 Only LOCKED detections are exported (user-approved ground truth).
 If no image has locked detections the script still emits an empty
 annotations.json so a downstream test harness can detect that.

 Usage:
     python export_dataset_pairs.py <input_folder> <output_folder> [--viz]

 The --viz flag additionally writes circles/<image>.png with the planet
 circles and letters drawn on top, useful for visual sanity checks.

VERSION::20260808
"""

#region IMPORTS
# Argparse, JSON, OS, shutil, typing, PIL, NumPy, optional OpenCV
import argparse
import json
import os
import shutil
import sys
from typing import List, Dict, Any, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont
import numpy as np

try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False
#endregion


#region SCAN
# Find image/DB pairs and load locked planets from detection DB
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


def find_image_db_pairs(input_folder: str) -> List[Tuple[str, str]]:
    """Find (image_path, db_path) pairs in input_folder.
    Recursively scans and matches <name>.<ext> to <name>_detection_db.json.
    Returns list of tuples. Images without a DB are skipped.
    """
    pairs: List[Tuple[str, str]] = []
    for root, _dirs, files in os.walk(input_folder):
        for fname in files:
            lower = fname.lower()
            if not lower.endswith(IMAGE_EXTENSIONS):
                continue
            image_path = os.path.join(root, fname)
            base, _ext = os.path.splitext(image_path)
            db_path = f"{base}_detection_db.json"
            if os.path.exists(db_path):
                pairs.append((image_path, db_path))
    return pairs


def load_locked_planets(db_path: str) -> List[Dict[str, Any]]:
    """Load locked detections from a detection DB file.
    Returns a list of dicts with keys: cx, cy, r, letter, name, locked.
    """
    try:
        with open(db_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"  WARN: failed to read {db_path}: {e}")
        return []
    
    locked = data.get("locked_detections", [])
    planets: List[Dict[str, Any]] = []
    for i, entry in enumerate(locked):
        center = entry.get("center")
        if not center or len(center) != 2:
            continue
        cx, cy = int(center[0]), int(center[1])
        r = int(entry.get("radius", 0))
        if r <= 0:
            continue
        letter = entry.get("letter")
        if not letter:
            # Fallback assignment: A, B, C...
            letter = chr(ord("A") + i) if i < 26 else f"P{i+1}"
        planets.append({
            "cx": cx,
            "cy": cy,
            "r": r,
            "letter": letter,
            "name": entry.get("name", f"planet_{letter}"),
            "locked": True,
        })
    return planets


#endregion

#region OUTPUT
# Binary mask and visualization PNG writers
def write_mask(width: int, height: int, planets: List[Dict[str, Any]], out_path: str) -> None:
    """Write a binary mask PNG. White = planet interior, black = background."""
    mask = np.zeros((height, width), dtype=np.uint8)
    if CV2_AVAILABLE:
        for p in planets:
            cv2.circle(mask, (p["cx"], p["cy"]), p["r"], 255, thickness=-1)
    else:
        # Pure-PIL fallback
        img = Image.fromarray(mask, mode="L")
        draw = ImageDraw.Draw(img)
        for p in planets:
            cx, cy, r = p["cx"], p["cy"], p["r"]
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
        img.save(out_path, "PNG")
        return
    Image.fromarray(mask, mode="L").save(out_path, "PNG")


def write_visualization(source_path: str, planets: List[Dict[str, Any]], out_path: str) -> None:
    """Write a visualization PNG with circles + letters drawn on the source image."""
    try:
        img = Image.open(source_path).convert("RGB")
    except Exception as e:
        print(f"  WARN: viz skipped for {source_path}: {e}")
        return
    draw = ImageDraw.Draw(img)
    # Try to load a TTF, fall back to default
    font: Optional[ImageFont.ImageFont] = None
    try:
        font = ImageFont.truetype("arial.ttf", 48)
    except Exception:
        font = ImageFont.load_default()
    
    for p in planets:
        cx, cy, r = p["cx"], p["cy"], p["r"]
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(0, 255, 255), width=4)
        letter = p["letter"]
        # Rough text centering
        try:
            bbox = draw.textbbox((0, 0), letter, font=font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
        except Exception:
            tw, th = 20, 20
        tx = cx - tw // 2
        ty = cy - th // 2
        # Outline + fill
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
            draw.text((tx + dx, ty + dy), letter, fill=(0, 0, 0), font=font)
        draw.text((tx, ty), letter, fill=(255, 255, 0), font=font)
    
    img.save(out_path, "PNG")


#endregion

#region EXPORT
# Main export: copy raw, write masks, optional viz, annotations JSON
def export_dataset(input_folder: str, output_folder: str, write_viz: bool = False) -> Dict[str, Any]:
    """Export dataset pairs. Returns the annotations list written to disk."""
    input_folder = os.path.abspath(input_folder)
    output_folder = os.path.abspath(output_folder)
    
    if not os.path.isdir(input_folder):
        raise ValueError(f"Input folder does not exist: {input_folder}")
    
    raw_dir = os.path.join(output_folder, "raw")
    masks_dir = os.path.join(output_folder, "masks")
    viz_dir = os.path.join(output_folder, "circles")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(masks_dir, exist_ok=True)
    if write_viz:
        os.makedirs(viz_dir, exist_ok=True)
    
    pairs = find_image_db_pairs(input_folder)
    print(f"Found {len(pairs)} image/DB pairs in {input_folder}")
    
    annotations: List[Dict[str, Any]] = []
    skipped_no_locks = 0
    
    for image_path, db_path in pairs:
        planets = load_locked_planets(db_path)
        if not planets:
            skipped_no_locks += 1
            print(f"  skip (no locked planets): {os.path.basename(image_path)}")
            continue
        
        try:
            with Image.open(image_path) as im:
                width, height = im.size
        except Exception as e:
            print(f"  ERROR reading {image_path}: {e}")
            continue
        
        base_name = os.path.basename(image_path)
        stem = os.path.splitext(base_name)[0]
        
        # Copy raw
        raw_out = os.path.join(raw_dir, base_name)
        if os.path.abspath(raw_out) != os.path.abspath(image_path):
            shutil.copy2(image_path, raw_out)
        
        # Write mask
        mask_out = os.path.join(masks_dir, f"{stem}.png")
        write_mask(width, height, planets, mask_out)
        
        # Optional visualization
        if write_viz:
            viz_out = os.path.join(viz_dir, f"{stem}.png")
            write_visualization(image_path, planets, viz_out)
        
        annotations.append({
            "image": base_name,
            "width": width,
            "height": height,
            "planets": planets,
        })
        print(f"  ok: {base_name} ({len(planets)} planets)")
    
    ann_path = os.path.join(output_folder, "annotations.json")
    with open(ann_path, "w", encoding="utf-8") as f:
        json.dump(annotations, f, indent=2)
    
    print(f"\nWrote {len(annotations)} annotations to {ann_path}")
    print(f"Skipped {skipped_no_locks} images with no locked planets")
    print(f"Raw: {raw_dir}")
    print(f"Masks: {masks_dir}")
    if write_viz:
        print(f"Viz: {viz_dir}")
    
    return {
        "annotations_path": ann_path,
        "count": len(annotations),
        "skipped_no_locks": skipped_no_locks,
    }


#endregion

#region ENTRY
# CLI entry point
def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export approved planet detections as a benchmark dataset."
    )
    parser.add_argument("input_folder", help="Folder containing image + _detection_db.json pairs")
    parser.add_argument("output_folder", help="Destination folder for the dataset")
    parser.add_argument("--viz", action="store_true",
                        help="Also write circles/<image>.png visualizations")
    args = parser.parse_args(argv)
    
    try:
        export_dataset(args.input_folder, args.output_folder, write_viz=args.viz)
    except Exception as e:
        print(f"ERROR: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
#endregion
