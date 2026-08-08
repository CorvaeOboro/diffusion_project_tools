"""
 PLANET IMAGE PROCESSING
 Image transform helpers for planet extraction.

 Extracted from image_ITEM_planet_extract.py to separate pure image
 processing logic from UI code. All functions are standalone and take
 explicit parameters instead of reading from UI widgets.

 Functions:
   synth_starry_pad          - Patch-fill OOB regions with dark-biased samples
   get_wide_bg_crop          - Wide crop preserving natural background
   create_square_with_background - Square image with natural background
   create_circular_square_image  - Square image with circular transparent mask
   apply_edge_gradient       - Black gradient edge fading inward
   create_preview_thumbnail  - Thumbnail with circular mask on colored canvas
   create_bg_preview_thumbnail - Simple thumbnail of original image

VERSION::20260808
"""

#region IMPORTS
# NumPy and PIL image libraries
from __future__ import annotations

import numpy as np
from PIL import Image

try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False


#endregion
#region IMG_PAD
# Synthetic starry padding: patch-fill OOB regions with dark-biased samples
def synth_starry_pad(arr, pad_L, pad_T, pad_R, pad_B,
                     planet_cx_out, planet_cy_out, planet_r, seed=0):
    """Patch-fill the pad region around `arr` with dark-biased samples
    from `arr` itself, then apply radial darkening from
    (planet_cx_out, planet_cy_out) in OUTPUT coordinates.

    Replaces the old `np.pad(..., mode='edge')` fallback, which smeared
    edge pixels - especially stars and planet rims - into horizontal and
    vertical streaks. The new fill:

      1. Builds a patch library from `arr` excluding the central planet
         disk, ranked by brightness; darker patches are preferentially
         sampled so the fill drifts toward empty starry / gaseous space
         rather than duplicating bright features.
      2. Tiles the hole with randomly-chosen, Gaussian-feathered patches
         for smooth seams - no straight-line artifacts.
      3. Multiplies OOB pixels by a radial falloff curve so the fill
         dims to roughly 35% brightness at ~3r from the planet center,
         biasing strongly against any residual bright fragments that
         could read as a second planet.

    `arr` is (H, W, 3) uint8 RGB. Returns (H+pT+pB, W+pL+pR, 3) uint8.
    `seed` makes the fill reproducible per planet.
    """
    arr = np.asarray(arr)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=-1)
    if arr.shape[2] == 4:
        arr = arr[:, :, :3]
    arr = arr.astype(np.float32)
    h, w = arr.shape[:2]
    out_h = h + pad_T + pad_B
    out_w = w + pad_L + pad_R
    out = np.zeros((out_h, out_w, 3), dtype=np.float32)
    out[pad_T:pad_T + h, pad_L:pad_L + w] = arr

    # Which pixels are OOB (to be synthesized + darkened)
    fill_mask = np.ones((out_h, out_w), dtype=bool)
    fill_mask[pad_T:pad_T + h, pad_L:pad_L + w] = False

    if not fill_mask.any():
        return arr.astype(np.uint8)

    rng = np.random.RandomState(int(seed) & 0xFFFFFFFF)
    patch = int(np.clip(planet_r * 0.3, 16, 48))

    # --- patch library: only sample outside planet disk in arr ---
    arr_cx, arr_cy = w // 2, h // 2
    excl_r = int(planet_r * 1.15)
    Y, X = np.ogrid[:h, :w]
    valid = ((X - arr_cx) ** 2 + (Y - arr_cy) ** 2) > excl_r * excl_r

    patches = []
    if h >= patch and w >= patch:
        for _ in range(600):
            py = rng.randint(0, h - patch + 1)
            px = rng.randint(0, w - patch + 1)
            if not valid[py:py + patch, px:px + patch].all():
                continue
            patches.append(arr[py:py + patch, px:px + patch])
            if len(patches) >= 120:
                break

    if not patches:
        # Not enough valid source - fall back to a dark fill + falloff
        mean_rgb = arr[valid].mean(axis=0) if valid.any() else np.array([12, 12, 14], np.float32)
        out[fill_mask] = mean_rgb * 0.35
    else:
        # Weight toward darker patches (3x darkest vs brightest)
        means = np.array([float(p.mean()) for p in patches])
        order = np.argsort(means)
        patches = [patches[i] for i in order]
        n = len(patches)
        weights = np.linspace(3.0, 0.5, n).astype(np.float64)
        weights /= weights.sum()

        # Gaussian feather for seam-free tiling
        yy, xx = np.meshgrid(np.arange(patch), np.arange(patch), indexing='ij')
        cp = (patch - 1) / 2.0
        sigma = patch / 2.5
        feather = np.exp(-(((xx - cp) ** 2 + (yy - cp) ** 2) / (2 * sigma * sigma))).astype(np.float32)

        synth = np.zeros_like(out)
        wsum = np.zeros((out_h, out_w), dtype=np.float32)
        step = max(4, patch // 2)
        # Only scatter patches whose centers land inside the fill region,
        # with a margin so seam feathering reaches into real pixels.
        margin = patch
        for y0 in range(-margin, out_h + margin, step):
            for x0 in range(-margin, out_w + margin, step):
                yc = y0 + patch // 2
                xc = x0 + patch // 2
                if not (0 <= yc < out_h and 0 <= xc < out_w):
                    continue
                # Only place a patch if its center is in OOB area
                # (no need to reconstruct known pixels).
                if not fill_mask[yc, xc]:
                    continue
                jy = y0 + rng.randint(-step // 2, step // 2 + 1)
                jx = x0 + rng.randint(-step // 2, step // 2 + 1)
                idx = int(rng.choice(n, p=weights))
                p = patches[idx]
                ty0 = max(0, jy); tx0 = max(0, jx)
                ty1 = min(out_h, jy + patch); tx1 = min(out_w, jx + patch)
                if ty1 <= ty0 or tx1 <= tx0:
                    continue
                sy0 = ty0 - jy; sx0 = tx0 - jx
                sy1 = sy0 + (ty1 - ty0); sx1 = sx0 + (tx1 - tx0)
                f = feather[sy0:sy1, sx0:sx1]
                synth[ty0:ty1, tx0:tx1] += p[sy0:sy1, sx0:sx1] * f[..., None]
                wsum[ty0:ty1, tx0:tx1] += f
        wsum_safe = np.maximum(wsum, 1e-6)
        synth = synth / wsum_safe[..., None]
        # Only write into OOB pixels; keep real pixels untouched.
        out[fill_mask] = synth[fill_mask]

    # --- radial darkening on OOB pixels ---
    Yo, Xo = np.meshgrid(np.arange(out_h), np.arange(out_w), indexing='ij')
    dist = np.sqrt((Xo - planet_cx_out) ** 2 + (Yo - planet_cy_out) ** 2)
    # Falloff: 1.0 at planet_r, ~0.35 at 3*planet_r, floor 0.25 beyond
    t = np.clip((dist - planet_r) / (2.0 * planet_r), 0.0, 1.0)
    falloff = 1.0 - 0.65 * t  # 1.0 -> 0.35
    falloff = np.maximum(falloff, 0.25)

    out_dark = out.copy()
    out_dark[fill_mask] = out[fill_mask] * falloff[fill_mask, None]
    return np.clip(out_dark, 0, 255).astype(np.uint8)


#endregion
#region IMG_CROP
# Wide background crop: extend outward until hitting another planet's edge
def get_wide_bg_crop(source_img, item, all_planets, debug=False):
    """Get a wide crop from source image that includes natural background.

    Limits extent based on distance to other planets so we don't include
    their circles. Fills OOB regions with synth_starry_pad.

    Args:
        source_img: PIL Image of the full source image
        item: dict with center (cx, cy) and radius
        all_planets: list of dicts with center and radius (all planets)
        debug: if True, print debug info
    """
    if not source_img:
        return item["image"]

    cx, cy = item.get("center", (0, 0))
    r = item.get("radius", 0)
    img_w, img_h = source_img.size

    # Start with a generous extent: radius * 2.5 (includes lots of background)
    max_extent = int(r * 2.5)

    # Limit by distance to other planets - don't include their circles
    for other in all_planets:
        other_center = other.get("center", (0, 0))
        other_r = other.get("radius", 0)
        if other_center == (cx, cy):
            continue
        ox, oy = other_center
        dist = np.sqrt((cx - ox) ** 2 + (cy - oy) ** 2)
        # Max extent toward this planet = distance minus their radius minus small gap
        safe_dist = dist - other_r - 10
        if safe_dist > r and safe_dist < max_extent:
            max_extent = int(safe_dist)

    # Ensure at least radius + 10% for minimum crop
    max_extent = max(max_extent, int(r * 1.1))

    # Desired symmetric bounds around the planet center (may be out of image)
    x1 = cx - max_extent
    y1 = cy - max_extent
    x2 = cx + max_extent
    y2 = cy + max_extent

    # Clamp to source bounds for actual cropping
    sx1 = max(0, x1)
    sy1 = max(0, y1)
    sx2 = min(img_w, x2)
    sy2 = min(img_h, y2)

    safe_img = source_img.crop((sx1, sy1, sx2, sy2))
    if safe_img.mode != "RGB":
        safe_img = safe_img.convert("RGB")

    pad_left = sx1 - x1
    pad_top = sy1 - y1
    pad_right = x2 - sx2
    pad_bottom = y2 - sy2

    if pad_left == 0 and pad_top == 0 and pad_right == 0 and pad_bottom == 0:
        wide_crop = safe_img
    else:
        arr = np.array(safe_img)
        # Planet center in output coords == (max_extent, max_extent) by symmetry
        filled = synth_starry_pad(
            arr, pad_left, pad_top, pad_right, pad_bottom,
            planet_cx_out=max_extent, planet_cy_out=max_extent,
            planet_r=r, seed=hash((cx, cy, r)) & 0xFFFFFFFF,
        )
        wide_crop = Image.fromarray(filled)

    if debug:
        print(
            f"Wide bg crop for ({cx},{cy}) r={r}: extent={max_extent}, "
            f"src=({sx1},{sy1},{sx2},{sy2}) "
            f"pad=(L{pad_left},T{pad_top},R{pad_right},B{pad_bottom}) "
            f"out={wide_crop.size}"
        )

    return wide_crop


#endregion
#region IMG_SQUARE
# Square with background: preserve original stars/rings/nebula
def create_square_with_background(source_img, padding_percent, radius=None):
    """Create a square image preserving the original background (stars/rings/nebula).
    Canvas size is computed from PLANET DIAMETER + padding (same as masked export)
    so the planet appears the same size in both export types.
    Fills with natural background from source, edge-extends only where needed.

    Args:
        source_img: PIL Image of the extracted planet with background (wide crop)
        padding_percent: Percentage of padding from planet circle edge (0.0 to 0.5)
        radius: Planet radius - used to compute canvas size from diameter

    Returns:
        PIL Image in RGB mode with background
    """
    if source_img.mode != "RGB":
        source_img = source_img.convert("RGB")

    w, h = source_img.size

    # Compute canvas size from planet DIAMETER + padding (matches masked export)
    if radius and radius > 0:
        diameter = radius * 2
        padded_size = int(diameter * (1 + 2 * padding_percent))
    else:
        # Fallback: use source image dimensions
        max_dim = max(w, h)
        padded_size = int(max_dim * (1 + 2 * padding_percent))

    # Ensure minimum size
    padded_size = max(padded_size, 32)

    # Source image center = planet center
    src_cx, src_cy = w // 2, h // 2

    # Calculate crop region from source to fill the canvas
    # We want padded_size centered on the planet center
    half = padded_size // 2

    # Coordinates in source image space
    crop_x1 = src_cx - half
    crop_y1 = src_cy - half
    crop_x2 = crop_x1 + padded_size
    crop_y2 = crop_y1 + padded_size

    # If the canvas fits entirely within the source, just crop
    if crop_x1 >= 0 and crop_y1 >= 0 and crop_x2 <= w and crop_y2 <= h:
        return source_img.crop((crop_x1, crop_y1, crop_x2, crop_y2))

    # Otherwise, crop what we can and edge-extend the rest
    # Clamp crop to source bounds
    safe_x1 = max(0, crop_x1)
    safe_y1 = max(0, crop_y1)
    safe_x2 = min(w, crop_x2)
    safe_y2 = min(h, crop_y2)

    cropped = source_img.crop((safe_x1, safe_y1, safe_x2, safe_y2))
    img_array = np.array(cropped)
    ch, cw = img_array.shape[:2]

    # Calculate padding needed on each side
    pad_left = safe_x1 - crop_x1
    pad_right = crop_x2 - safe_x2
    pad_top = safe_y1 - crop_y1
    pad_bottom = crop_y2 - safe_y2

    # Synthesize missing edges with dark-biased patch fill + radial
    # darkening. In practice this path is rarely hit, since
    # `get_wide_bg_crop` normally returns an already-symmetric crop
    # large enough to cover `padded_size`. It still matters when the
    # wide crop was capped short by a nearby planet at high padding %.
    if pad_left > 0 or pad_right > 0 or pad_top > 0 or pad_bottom > 0:
        # Planet center in the output is at the middle of `padded_size`.
        cx_out = padded_size // 2
        cy_out = padded_size // 2
        # Recover an approximate planet radius in the source: source
        # image's geometric center is the planet center, and `radius`
        # passed in is the source-space radius. Use it directly.
        r_for_fill = int(radius) if radius else max(16, min(ch, cw) // 2)
        filled = synth_starry_pad(
            img_array, pad_left, pad_top, pad_right, pad_bottom,
            planet_cx_out=cx_out, planet_cy_out=cy_out,
            planet_r=r_for_fill, seed=id(source_img) & 0xFFFFFFFF,
        )
        return Image.fromarray(filled)

    return Image.fromarray(img_array)


#endregion
#region IMG_CIRC
# Circular square image: circular mask with padding, feather, edge gradient
def create_circular_square_image(source_img, padding_percent, radius=None,
                                  circular_mask=True, feather_edge=False,
                                  feather_px=3, edge_gradient=False,
                                  edge_gradient_px=6):
    """Create a square image with circular mask, planet centered with padding.

    Args:
        source_img: PIL Image of the extracted planet
        padding_percent: Percentage of padding (0.0 to 0.5)
        radius: Optional detected radius for better masking
        circular_mask: Whether to apply circular mask (recommended for planets)
        feather_edge: Whether to apply soft feathered edge on circular mask
        feather_px: Feather radius in pixels
        edge_gradient: Whether to apply black gradient edge fading inward
        edge_gradient_px: Edge gradient falloff in pixels

    Returns:
        PIL Image in RGBA mode with circular transparent mask
    """
    # Convert to RGBA if needed
    if source_img.mode != "RGBA":
        source_img = source_img.convert("RGBA")

    img_array = np.array(source_img)
    h, w = img_array.shape[:2]

    # Determine the circle parameters
    cx, cy = w // 2, h // 2
    if radius is None:
        radius = min(w, h) // 2 - 2
    else:
        # Adjust radius relative to cropped image
        radius = min(radius, min(w, h) // 2 - 2)

    if circular_mask and CV2_AVAILABLE:
        # Create circular mask
        mask = np.zeros((h, w), dtype=np.uint8)
        cv2.circle(mask, (cx, cy), radius, 255, -1)

        # Apply feathering if enabled
        if feather_edge:
            if feather_px > 0:
                mask = cv2.GaussianBlur(mask, (feather_px * 2 + 1, feather_px * 2 + 1), 0)

        # Apply mask to alpha channel
        if img_array.shape[2] == 4:
            img_array[:, :, 3] = mask
        else:
            img_array = np.dstack([img_array[:, :, :3], mask])

    # Create PIL image with transparency
    masked_img = Image.fromarray(img_array, mode="RGBA")

    # Find bounding box of non-transparent content
    bbox = masked_img.getbbox()
    if bbox:
        content = masked_img.crop(bbox)
    else:
        content = masked_img

    # Calculate square size with padding
    content_w, content_h = content.size
    max_dim = max(content_w, content_h)

    # Add padding
    padded_size = int(max_dim * (1 + 2 * padding_percent))

    # Create transparent square canvas
    square_img = Image.new("RGBA", (padded_size, padded_size), (0, 0, 0, 0))

    # Center the content
    paste_x = (padded_size - content_w) // 2
    paste_y = (padded_size - content_h) // 2

    # Paste content onto square canvas
    square_img.paste(content, (paste_x, paste_y), content)

    # Apply optional inner gradient edge
    if edge_gradient and CV2_AVAILABLE:
        square_img = apply_edge_gradient(square_img, edge_gradient_px)

    return square_img


#endregion
#region IMG_GRAD
# Edge gradient: configurable black gradient fading inward
def apply_edge_gradient(img, num_pixels=6):
    """Apply a configurable black gradient edge fading inward on the object.

    Args:
        img: PIL Image in RGBA mode
        num_pixels: Edge gradient falloff in pixels

    Returns:
        PIL Image with gradient edge applied
    """
    img_array = np.array(img)
    h, w = img_array.shape[:2]

    if img_array.shape[2] != 4:
        return img

    alpha = img_array[:, :, 3]
    rgb = img_array[:, :, :3].astype(np.float32)

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))

    gradient_strength = np.ones((h, w), dtype=np.float32)

    for i in range(num_pixels):
        darkness = 0.2 + (0.75 * (i / max(1, num_pixels - 1)))
        eroded = cv2.erode(alpha, kernel, iterations=i + 1)
        edge_band = (alpha > 0) & (eroded == 0)
        gradient_strength[edge_band] = darkness

    for c in range(3):
        rgb[:, :, c] = rgb[:, :, c] * gradient_strength

    rgb = np.clip(rgb, 0, 255).astype(np.uint8)
    result = np.dstack([rgb, alpha])

    return Image.fromarray(result, mode="RGBA")


#endregion
#region IMG_THUMB
# Preview thumbnails: circular mask thumbnail and background thumbnail
def create_preview_thumbnail(source_img, bg_color, radius=None,
                              circular_mask=True, feather_edge=False,
                              feather_px=3):
    """Create a thumbnail with circular mask shown on colored canvas.

    Args:
        source_img: PIL Image of the item
        bg_color: Tuple (r, g, b) for background color
        radius: Optional detected radius for better masking
        circular_mask: Whether to apply circular mask
        feather_edge: Whether to apply soft feathered edge
        feather_px: Feather radius in pixels

    Returns:
        PIL Image in RGB mode with item on colored background
    """
    if source_img.mode != "RGBA":
        img = source_img.convert("RGBA")
    else:
        img = source_img.copy()

    img_array = np.array(img)
    h, w = img_array.shape[:2]

    if circular_mask and CV2_AVAILABLE:
        # Create circular mask
        cx, cy = w // 2, h // 2
        if radius is None:
            r = min(w, h) // 2 - 2
        else:
            r = min(radius, min(w, h) // 2 - 2)

        mask = np.zeros((h, w), dtype=np.uint8)
        cv2.circle(mask, (cx, cy), r, 255, -1)

        # Apply feathering
        if feather_edge:
            if feather_px > 0:
                mask = cv2.GaussianBlur(mask, (feather_px * 2 + 1, feather_px * 2 + 1), 0)

        if img_array.shape[2] == 4:
            img_array[:, :, 3] = mask
        else:
            img_array = np.dstack([img_array[:, :, :3], mask])

    masked_img = Image.fromarray(img_array, mode="RGBA")

    # Create thumbnail (2x size for UI display)
    masked_img.thumbnail((128, 128), Image.LANCZOS)

    # Create colored background canvas
    canvas = Image.new("RGB", masked_img.size, bg_color)

    # Composite the masked image onto the colored background
    canvas.paste(masked_img, (0, 0), masked_img)

    return canvas


def create_bg_preview_thumbnail(source_img, bg_color=None):
    """Create a thumbnail showing the original image with background (square crop).

    Args:
        source_img: PIL Image of the item
        bg_color: Unused (kept for API compatibility with create_preview_thumbnail)

    Returns:
        PIL Image in RGB mode
    """
    if source_img.mode != "RGB":
        img = source_img.convert("RGB")
    else:
        img = source_img.copy()

    # Create thumbnail
    img.thumbnail((128, 128), Image.LANCZOS)
    return img
#endregion
