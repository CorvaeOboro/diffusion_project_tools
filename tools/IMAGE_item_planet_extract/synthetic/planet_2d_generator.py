# PLANET 2D GENERATOR
# Procedurally generate centered, opacity-isolated 2D planet PNGs for the compositor.
#
# Each output is a square RGBA PNG with:
#   - transparent background
#   - planet centered and tangent to the image circle (padding configurable)
#   - no atmosphere / outer-glow (added by the compositor, not here)
#
# Methods: "gradient", "bands" (gas-giant), "rocky" (cratered).
# Optional rings (ellipse annulus) can be added on top.
#
# Usage:
#   python planet_2d_generator.py <out_folder> --count 32 --size 512
#
# VERSION::20260808

#region IMPORTS
# Argparse, math, random, typing, NumPy, PIL
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
#endregion


#region UTIL
# Geometry, noise, lighting, alpha mask, and color palette helpers
def _radial_distance(size: int) -> np.ndarray:
    """Return HxW float array of distance-from-center normalized to [0,1] at
    the inscribed circle radius.
    """
    y, x = np.ogrid[:size, :size]
    cy = cx = (size - 1) / 2.0
    r_max = (size - 1) / 2.0
    return np.sqrt((x - cx) ** 2 + (y - cy) ** 2) / r_max


def _value_noise(size: int, scale: int, rng: random.Random) -> np.ndarray:
    """Cheap value noise: low-res uniform noise upsampled with bilinear."""
    low = max(2, size // max(1, scale))
    seed = rng.random()
    np_rng = np.random.default_rng(int(seed * 2**31))
    base = np_rng.random((low, low)).astype(np.float32)
    img = Image.fromarray((base * 255).astype(np.uint8), mode="L")
    img = img.resize((size, size), Image.BILINEAR)
    return np.asarray(img, dtype=np.float32) / 255.0


def _fbm(size: int, octaves: int, rng: random.Random) -> np.ndarray:
    """Simple fractal-sum noise in [0,1]."""
    result = np.zeros((size, size), dtype=np.float32)
    amp = 1.0
    total = 0.0
    scale = 8
    for _ in range(octaves):
        result += amp * _value_noise(size, scale, rng)
        total += amp
        amp *= 0.5
        scale = max(1, scale // 2)
    result /= max(total, 1e-6)
    # Normalize
    mn, mx = float(result.min()), float(result.max())
    if mx > mn:
        result = (result - mn) / (mx - mn)
    return result


def _shade_terminator(size: int, light_angle_deg: float, softness: float = 0.35) -> np.ndarray:
    """Return a HxW [0,1] lighting multiplier with a smooth day/night terminator.
    Light direction is from `light_angle_deg` (0 = +x, 90 = +y).
    """
    y, x = np.ogrid[:size, :size]
    cy = cx = (size - 1) / 2.0
    nx = (x - cx) / ((size - 1) / 2.0)
    ny = (y - cy) / ((size - 1) / 2.0)
    theta = math.radians(light_angle_deg)
    lx, ly = math.cos(theta), math.sin(theta)
    dot = nx * lx + ny * ly  # [-1, 1]
    # Smoothstep around 0 with configurable softness
    t = np.clip((dot + softness) / (2 * softness), 0.0, 1.0)
    t = t * t * (3 - 2 * t)
    # Blend between ambient (dark side) and lit
    ambient = 0.15
    return (ambient + (1.0 - ambient) * t).astype(np.float32)


def _apply_circle_alpha(rgba: np.ndarray, radius_frac: float = 0.96) -> np.ndarray:
    """Force the alpha channel to a hard circle at radius_frac of the image."""
    size = rgba.shape[0]
    r = _radial_distance(size)
    alpha = (r <= radius_frac).astype(np.float32) * 255.0
    rgba[:, :, 3] = alpha.astype(np.uint8)
    return rgba


def _random_palette(rng: random.Random) -> Tuple[np.ndarray, np.ndarray]:
    """Return (center_rgb, edge_rgb) colors as float32 arrays in [0,1]."""
    # Base hue families common to planets
    palettes = [
        # reddish rocky
        ((0.85, 0.55, 0.35), (0.40, 0.20, 0.10)),
        # earthlike blue/green
        ((0.30, 0.55, 0.85), (0.10, 0.25, 0.45)),
        # gas-giant tan
        ((0.90, 0.80, 0.55), (0.50, 0.35, 0.15)),
        # icy blue
        ((0.85, 0.92, 1.00), (0.35, 0.55, 0.75)),
        # purple/violet
        ((0.70, 0.45, 0.80), (0.25, 0.10, 0.35)),
        # sulfur yellow
        ((0.95, 0.85, 0.40), (0.45, 0.35, 0.10)),
    ]
    c, e = rng.choice(palettes)
    # Jitter
    def jitter(color):
        return tuple(max(0.0, min(1.0, v + rng.uniform(-0.05, 0.05))) for v in color)
    return np.array(jitter(c), dtype=np.float32), np.array(jitter(e), dtype=np.float32)


#endregion

#region GEN
# Main planet generation and ring overlay
def generate_planet(
    size: int = 512,
    method: str = "gradient",
    seed: Optional[int] = None,
    radius_frac: float = 0.96,
    light_angle_deg: Optional[float] = None,
    add_rings: bool = False,
) -> Tuple[Image.Image, Dict[str, Any]]:
    """Generate a single planet RGBA PIL image + metadata dict."""
    rng = random.Random(seed)
    
    # Base colors
    c_center, c_edge = _random_palette(rng)
    
    # Radial distance [0,1]
    r = _radial_distance(size).astype(np.float32)
    
    # Base gradient (center-to-edge)
    grad = np.clip(r, 0, 1)[..., None]  # HxWx1
    base = c_center[None, None, :] * (1 - grad) + c_edge[None, None, :] * grad
    
    # Method-specific detail
    if method == "bands":
        band_noise = _fbm(size, octaves=4, rng=rng)
        # Stretch horizontally to make bands
        band_noise = np.asarray(
            Image.fromarray((band_noise * 255).astype(np.uint8), mode="L")
            .resize((size, max(2, size // 8)), Image.BILINEAR)
            .resize((size, size), Image.BILINEAR),
            dtype=np.float32,
        ) / 255.0
        base = base * (0.75 + 0.5 * band_noise[..., None])
    elif method == "rocky":
        noise = _fbm(size, octaves=5, rng=rng)
        base = base * (0.7 + 0.6 * noise[..., None])
    # else: plain gradient
    
    # Lighting
    if light_angle_deg is None:
        light_angle_deg = rng.uniform(0, 360)
    shade = _shade_terminator(size, light_angle_deg)[..., None]
    lit = np.clip(base * shade, 0, 1)
    
    # Assemble RGBA
    rgba = np.zeros((size, size, 4), dtype=np.uint8)
    rgba[:, :, :3] = (lit * 255).astype(np.uint8)
    rgba = _apply_circle_alpha(rgba, radius_frac=radius_frac)
    
    img = Image.fromarray(rgba, mode="RGBA")
    
    # Optional rings
    if add_rings:
        img = _draw_rings(img, rng, radius_frac)
    
    meta = {
        "size": size,
        "method": method,
        "seed": seed,
        "radius_px": int(size * radius_frac / 2.0),
        "center_px": [size // 2, size // 2],
        "light_angle_deg": light_angle_deg,
        "has_rings": add_rings,
        "center_color": c_center.tolist(),
        "edge_color": c_edge.tolist(),
    }
    return img, meta


def _draw_rings(img: Image.Image, rng: random.Random, radius_frac: float) -> Image.Image:
    """Overlay a simple elliptical ring system around the planet."""
    size = img.size[0]
    planet_r = size * radius_frac / 2.0
    # Ring inner/outer radii
    ring_in = planet_r * rng.uniform(1.15, 1.35)
    ring_out = ring_in * rng.uniform(1.15, 1.60)
    # Tilt (ellipse aspect)
    tilt = rng.uniform(0.10, 0.45)
    # Color: muted tan / gray
    ring_rgb = tuple(int(255 * c) for c in (
        rng.uniform(0.55, 0.90),
        rng.uniform(0.50, 0.80),
        rng.uniform(0.40, 0.70),
    ))
    
    ring_layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ring_layer)
    cx = cy = size // 2
    
    d.ellipse(
        [cx - ring_out, cy - ring_out * tilt, cx + ring_out, cy + ring_out * tilt],
        fill=ring_rgb + (200,),
    )
    d.ellipse(
        [cx - ring_in, cy - ring_in * tilt, cx + ring_in, cy + ring_in * tilt],
        fill=(0, 0, 0, 0),
    )
    ring_layer = ring_layer.filter(ImageFilter.GaussianBlur(radius=1.2))
    
    # Occlude the back half of the ring by the planet (rings appear to go
    # behind the planet on the top half and in front on the bottom)
    back = ring_layer.copy()
    # Cut the bottom half from the back layer
    mask_back = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask_back).rectangle([0, 0, size, cy], fill=255)
    back.putalpha(Image.eval(
        Image.merge("LA", (back.split()[3], mask_back)).split()[0]
        .point(lambda v: v), lambda v: v,
    ))
    
    # Simpler: paste entire ring then re-paste planet on top
    combined = Image.alpha_composite(ring_layer, img)
    return combined


#endregion

#region BATCH
# Batch generation with manifest output
def generate_batch(
    out_folder: str,
    count: int = 16,
    size: int = 512,
    method: str = "gradient",
    rings_prob: float = 0.15,
    seed: Optional[int] = None,
) -> None:
    os.makedirs(out_folder, exist_ok=True)
    rng = random.Random(seed)
    manifest: List[Dict[str, Any]] = []
    for i in range(count):
        s = rng.randint(0, 2**31 - 1)
        has_rings = rng.random() < rings_prob
        img, meta = generate_planet(
            size=size, method=method, seed=s,
            add_rings=has_rings,
        )
        name = f"planet_{method}_{i:04d}.png"
        img.save(os.path.join(out_folder, name), "PNG")
        meta["file"] = name
        manifest.append(meta)
        print(f"  {name}  rings={has_rings}  light={meta['light_angle_deg']:.0f}deg")
    
    with open(os.path.join(out_folder, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"count": count, "size": size, "method": method, "items": manifest}, f, indent=2)
    print(f"\nWrote {count} planets to {out_folder}")


#endregion

#region ENTRY
# CLI entry point
def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate procedural 2D planet PNGs.")
    parser.add_argument("out_folder", help="Destination folder")
    parser.add_argument("--count", type=int, default=16)
    parser.add_argument("--size", type=int, default=512)
    parser.add_argument("--method", default="gradient",
                        choices=["gradient", "bands", "rocky"])
    parser.add_argument("--rings-prob", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args(argv)
    
    generate_batch(
        out_folder=args.out_folder,
        count=args.count,
        size=args.size,
        method=args.method,
        rings_prob=args.rings_prob,
        seed=args.seed,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
#endregion
