# PLANET COMPOSITOR
# Simulate raw input images by placing isolated planet PNGs on a starfield
# with augmentations that target real-world detection failure cases.
#
# Input: folder of centered, opacity-isolated planet PNGs (from
# planet_2d_generator or Blender renders).
#
# Output:
#   <out>/raw/scene_NNNN.png        - composite scene
#   <out>/masks/scene_NNNN.png      - binary ground-truth mask
#   <out>/circles/scene_NNNN.png    - viz overlay (optional)
#   <out>/annotations.json          - same schema as export_dataset_pairs.py
#
# Augmentations: atmospheric glow, starfield, nebula, noise, blur, hue shift, grain.
#
# Usage:
#   python planet_compositor.py <planets_folder> <out_folder> \
#       --scenes 50 --size 1024 --planets-per-scene 3 5 --viz
#
# VERSION::20260808

#region IMPORTS
# Argparse, JSON, math, OS, random, typing, NumPy, PIL
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
#endregion


#region ASSET
# Planet asset loading and radius estimation
Circle = Tuple[int, int, int]


def _asset_radius(img: Image.Image) -> int:
    """Estimate the planet radius from an RGBA asset as half the smaller
    dimension of the alpha bbox.
    """
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    alpha = np.array(img.split()[-1])
    ys, xs = np.where(alpha > 10)
    if len(xs) == 0:
        return min(img.size) // 2
    bw = xs.max() - xs.min()
    bh = ys.max() - ys.min()
    return int(min(bw, bh) // 2)


def load_planet_assets(folder: str) -> List[Dict[str, Any]]:
    assets: List[Dict[str, Any]] = []
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith((".png", ".webp")):
            continue
        path = os.path.join(folder, name)
        try:
            img = Image.open(path).convert("RGBA")
        except Exception as e:
            print(f"  WARN: cannot open {path}: {e}")
            continue
        assets.append({
            "name": name,
            "path": path,
            "image": img,
            "radius": _asset_radius(img),
        })
    return assets

#endregion

#region BG
# Starfield and nebula background generation
def make_starfield(size_wh: Tuple[int, int], rng: random.Random,
                   density: float = 0.0008) -> Image.Image:
    """Black background with random stars."""
    w, h = size_wh
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    n_stars = int(w * h * density)
    np_rng = np.random.default_rng(rng.randint(0, 2**31 - 1))
    xs = np_rng.integers(0, w, size=n_stars)
    ys = np_rng.integers(0, h, size=n_stars)
    # Mostly dim stars, occasional bright one
    brightness = np_rng.integers(60, 256, size=n_stars)
    brightness = np.where(np_rng.random(n_stars) < 0.05, 255, brightness)
    arr[ys, xs, 0] = brightness
    arr[ys, xs, 1] = brightness
    arr[ys, xs, 2] = brightness
    img = Image.fromarray(arr)
    # Light glow on brightest stars
    img = img.filter(ImageFilter.GaussianBlur(radius=0.5))
    return img


def add_nebula(background: Image.Image, rng: random.Random,
               strength: float = 0.35) -> Image.Image:
    """Add colored low-frequency nebula cloud over the starfield."""
    w, h = background.size
    low_w = max(4, w // 32)
    low_h = max(4, h // 32)
    np_rng = np.random.default_rng(rng.randint(0, 2**31 - 1))
    noise = np_rng.random((low_h, low_w)).astype(np.float32)
    noise_img = Image.fromarray((noise * 255).astype(np.uint8), mode="L")
    noise_img = noise_img.resize((w, h), Image.BILINEAR).filter(
        ImageFilter.GaussianBlur(radius=40)
    )
    noise_arr = np.asarray(noise_img, dtype=np.float32) / 255.0
    # Bias toward upper half dark so not every pixel is filled
    noise_arr = np.power(noise_arr, 2.5)
    
    # Random nebula tint
    tint = np.array([
        rng.uniform(0.3, 0.9),
        rng.uniform(0.2, 0.7),
        rng.uniform(0.4, 1.0),
    ], dtype=np.float32)
    rng.shuffle(list(tint))  # does nothing for ndarray, keep deterministic
    
    bg = np.asarray(background, dtype=np.float32) / 255.0
    overlay = noise_arr[..., None] * tint[None, None, :] * strength
    out = np.clip(bg + overlay, 0, 1)
    return Image.fromarray((out * 255).astype(np.uint8), mode="RGB")

#endregion

#region PLACE
# Planet placement: scale, non-overlapping positions, atmospheric glow
def _random_scale_rotate(asset: Image.Image, rng: random.Random,
                         min_scale: float, max_scale: float) -> Tuple[Image.Image, float]:
    scale = rng.uniform(min_scale, max_scale)
    new_size = max(16, int(asset.size[0] * scale))
    resized = asset.resize((new_size, new_size), Image.LANCZOS)
    return resized, scale


def _pick_positions(
    n: int, canvas_size: Tuple[int, int], radii: List[int],
    rng: random.Random, max_tries: int = 500,
) -> List[Tuple[int, int]]:
    """Rejection-sample non-overlapping placements."""
    w, h = canvas_size
    positions: List[Tuple[int, int]] = []
    for i in range(n):
        r = radii[i]
        placed = False
        for _ in range(max_tries):
            cx = rng.randint(r + 5, max(r + 6, w - r - 5))
            cy = rng.randint(r + 5, max(r + 6, h - r - 5))
            ok = True
            for j, (px, py) in enumerate(positions):
                min_sep = r + radii[j] + 10
                if (cx - px) ** 2 + (cy - py) ** 2 < min_sep * min_sep:
                    ok = False
                    break
            if ok:
                positions.append((cx, cy))
                placed = True
                break
        if not placed:
            # Give up on this planet; caller will trim
            break
    return positions


def _atmospheric_glow(asset: Image.Image, rng: random.Random,
                      strength: float, color: Optional[Tuple[int, int, int]] = None
                      ) -> Image.Image:
    """Create an outer-glow layer larger than the planet. Returned image is
    the same size as `asset` but with glow extending outward via blur."""
    w, h = asset.size
    alpha = np.array(asset.split()[-1])
    # Larger canvas so blur can extend
    pad = int(min(w, h) * 0.6)
    big = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    # Solid tinted silhouette
    if color is None:
        color = (
            rng.randint(120, 255),
            rng.randint(120, 255),
            rng.randint(120, 255),
        )
    tint = Image.new("RGBA", asset.size, color + (255,))
    tint.putalpha(Image.fromarray(alpha))
    big.paste(tint, (pad, pad), tint)
    blur_r = int(min(w, h) * rng.uniform(0.20, 0.45))
    big = big.filter(ImageFilter.GaussianBlur(radius=blur_r))
    # Scale alpha by strength
    arr = np.array(big)
    arr[..., 3] = np.clip(arr[..., 3].astype(np.float32) * strength, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA"), pad


#endregion

#region COMPOSE
# Scene composition and post-process augmentations
def compose_scene(
    assets: List[Dict[str, Any]],
    canvas_size: Tuple[int, int],
    planets_per_scene: Tuple[int, int],
    scale_range: Tuple[float, float],
    glow_prob: float,
    nebula_prob: float,
    rng: random.Random,
) -> Tuple[Image.Image, List[Dict[str, Any]]]:
    """Compose a single synthetic scene. Returns (image, planet_records)."""
    w, h = canvas_size
    # Background
    bg = make_starfield(canvas_size, rng)
    if rng.random() < nebula_prob:
        bg = add_nebula(bg, rng)
    
    n = rng.randint(*planets_per_scene)
    chosen = rng.sample(assets, k=min(n, len(assets)))
    
    # Scale each planet and collect its final radius
    scaled: List[Tuple[Image.Image, int]] = []
    for a in chosen:
        img, scale = _random_scale_rotate(a["image"], rng, *scale_range)
        r = int(a["radius"] * scale)
        scaled.append((img, r))
    
    # Pick non-overlapping positions
    radii = [r for _, r in scaled]
    positions = _pick_positions(len(scaled), canvas_size, radii, rng)
    
    # Paste glow FIRST (behind), then planet
    scene = bg.convert("RGBA")
    planet_records: List[Dict[str, Any]] = []
    for idx, ((pimg, r), (cx, cy)) in enumerate(zip(scaled, positions)):
        # Atmospheric glow underlay (the main source of failure cases)
        if rng.random() < glow_prob:
            glow_strength = rng.uniform(0.3, 0.9)
            glow_img, pad = _atmospheric_glow(pimg, rng, glow_strength)
            gw, gh = glow_img.size
            gx = cx - gw // 2
            gy = cy - gh // 2
            scene.alpha_composite(glow_img, dest=(max(0, gx), max(0, gy)))
        
        pw, ph = pimg.size
        px = cx - pw // 2
        py = cy - ph // 2
        scene.alpha_composite(pimg, dest=(px, py))
        
        letter = chr(ord("A") + idx) if idx < 26 else f"P{idx+1}"
        planet_records.append({
            "letter": letter,
            "cx": cx, "cy": cy, "r": r,
            "name": f"synthetic_{letter}",
            "locked": True,
            "source_asset": chosen[idx]["name"],
        })
    
    scene = scene.convert("RGB")
    scene = _apply_scene_augmentations(scene, rng)
    return scene, planet_records


def _apply_scene_augmentations(img: Image.Image, rng: random.Random) -> Image.Image:
    """Blur / hue / noise / grain on the finished scene."""
    # Optional global blur
    if rng.random() < 0.3:
        img = img.filter(ImageFilter.GaussianBlur(radius=rng.uniform(0.3, 1.5)))
    
    arr = np.asarray(img, dtype=np.float32)
    
    # Hue shift via simple channel scaling in HSV would be nicer but expensive;
    # approximate with per-channel gain.
    if rng.random() < 0.5:
        gains = np.array([
            rng.uniform(0.9, 1.1),
            rng.uniform(0.9, 1.1),
            rng.uniform(0.9, 1.1),
        ], dtype=np.float32)
        arr = arr * gains[None, None, :]
    
    # Gaussian noise
    if rng.random() < 0.7:
        sigma = rng.uniform(2.0, 8.0)
        arr = arr + np.random.normal(0, sigma, arr.shape).astype(np.float32)
    
    # Film grain - sparse bright/dark specks
    if rng.random() < 0.4:
        h, w = arr.shape[:2]
        n = int(h * w * rng.uniform(0.0003, 0.0015))
        ys = np.random.randint(0, h, size=n)
        xs = np.random.randint(0, w, size=n)
        vals = np.random.choice([0.0, 255.0], size=n, p=[0.5, 0.5])
        for c in range(3):
            arr[ys, xs, c] = vals
    
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGB")

#endregion

#region OUTPUT
# Mask and visualization overlay output
def write_mask(size_wh: Tuple[int, int], planets: List[Dict[str, Any]], path: str) -> None:
    w, h = size_wh
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    for p in planets:
        cx, cy, r = p["cx"], p["cy"], p["r"]
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    mask.save(path, "PNG")


def write_viz(scene: Image.Image, planets: List[Dict[str, Any]], path: str) -> None:
    img = scene.convert("RGB").copy()
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 40)
    except Exception:
        font = ImageFont.load_default()
    for p in planets:
        cx, cy, r = p["cx"], p["cy"], p["r"]
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(0, 255, 255), width=4)
        letter = p["letter"]
        try:
            bbox = d.textbbox((0, 0), letter, font=font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
        except Exception:
            tw, th = 20, 20
        tx = cx - tw // 2
        ty = cy - th // 2
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
            d.text((tx + dx, ty + dy), letter, fill=(0, 0, 0), font=font)
        d.text((tx, ty), letter, fill=(255, 255, 0), font=font)
    img.save(path, "PNG")


#endregion

#region BATCH
# Dataset batch generation with annotations
def compose_dataset(
    planets_folder: str,
    out_folder: str,
    num_scenes: int = 50,
    canvas_size: Tuple[int, int] = (1024, 1024),
    planets_per_scene: Tuple[int, int] = (1, 5),
    scale_range: Tuple[float, float] = (0.15, 0.55),
    glow_prob: float = 0.6,
    nebula_prob: float = 0.4,
    write_viz_images: bool = False,
    seed: Optional[int] = None,
) -> None:
    assets = load_planet_assets(planets_folder)
    if not assets:
        raise ValueError(f"No planet PNGs found in {planets_folder}")
    print(f"Loaded {len(assets)} planet assets from {planets_folder}")
    
    raw_dir = os.path.join(out_folder, "raw")
    masks_dir = os.path.join(out_folder, "masks")
    viz_dir = os.path.join(out_folder, "circles")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(masks_dir, exist_ok=True)
    if write_viz_images:
        os.makedirs(viz_dir, exist_ok=True)
    
    rng = random.Random(seed)
    annotations: List[Dict[str, Any]] = []
    
    for i in range(num_scenes):
        scene, planets = compose_scene(
            assets, canvas_size, planets_per_scene, scale_range,
            glow_prob, nebula_prob, rng,
        )
        stem = f"scene_{i:04d}"
        raw_path = os.path.join(raw_dir, f"{stem}.png")
        mask_path = os.path.join(masks_dir, f"{stem}.png")
        scene.save(raw_path, "PNG")
        write_mask(canvas_size, planets, mask_path)
        if write_viz_images:
            write_viz(scene, planets, os.path.join(viz_dir, f"{stem}.png"))
        
        annotations.append({
            "image": f"{stem}.png",
            "width": canvas_size[0],
            "height": canvas_size[1],
            "planets": planets,
            "synthetic": True,
        })
        print(f"  {stem}.png  planets={len(planets)}")
    
    with open(os.path.join(out_folder, "annotations.json"), "w", encoding="utf-8") as f:
        json.dump(annotations, f, indent=2)
    print(f"\nWrote {num_scenes} scenes to {out_folder}")


#endregion

#region ENTRY
# CLI entry point
def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Composite synthetic raw-like scenes.")
    parser.add_argument("planets_folder", help="Folder of centered RGBA planet PNGs")
    parser.add_argument("out_folder", help="Destination dataset folder")
    parser.add_argument("--scenes", type=int, default=50)
    parser.add_argument("--size", type=int, nargs=2, default=[1024, 1024],
                        metavar=("W", "H"))
    parser.add_argument("--planets-per-scene", type=int, nargs=2, default=[1, 5],
                        metavar=("MIN", "MAX"))
    parser.add_argument("--scale-range", type=float, nargs=2, default=[0.15, 0.55],
                        metavar=("MIN", "MAX"))
    parser.add_argument("--glow-prob", type=float, default=0.6)
    parser.add_argument("--nebula-prob", type=float, default=0.4)
    parser.add_argument("--viz", action="store_true", help="Also write circles/ viz")
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args(argv)
    
    compose_dataset(
        planets_folder=args.planets_folder,
        out_folder=args.out_folder,
        num_scenes=args.scenes,
        canvas_size=tuple(args.size),
        planets_per_scene=tuple(args.planets_per_scene),
        scale_range=tuple(args.scale_range),
        glow_prob=args.glow_prob,
        nebula_prob=args.nebula_prob,
        write_viz_images=args.viz,
        seed=args.seed,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
#endregion
