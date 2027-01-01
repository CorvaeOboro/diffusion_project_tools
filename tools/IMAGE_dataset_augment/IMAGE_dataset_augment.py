"""
IMAGE DATASET AUGMENT
 
Unified GUI combining three legacy image dataset augmentation tools:

    1. COLLAGE        - randomized layered composite of many images (dataset expansion)
    2. TEXTURER       - overlays texture maps onto each image (multiply/overlay blend)
    3. NORMALIZE      - per-image CLAHE normalization + tonal/contrast/sharpen pass
 
Output for every mode is written to the chosen Output folder. If no Output folder
is supplied, an "<input>_output" sibling folder is created automatically.

VERSION:: 20261228
STATUS:: working
DESCRIPTIONSHORT:: Unified image dataset augmentation GUI for collage, texture overlay, and normalization batch workflows.
DESCRIPTIONLONG:: tool combining randomized multi-image collage generation, texture-map overlay augmentation, and per-image CLAHE normalization with shared brightness, contrast, noise, hue, sharpening, batch progress, cancellation, and automatic output-folder handling.
NAMESHORT:: Dataset Augment
NAMELONG:: Image Dataset Augment
"""

#region IMPORT
import os
import sys
import glob
import importlib
import random
import datetime
import threading
import traceback
from pathlib import Path

import numpy as np
import colorsys
import cv2
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

import tkinter as tk
from tkinter import ttk, filedialog, scrolledtext

# Optional dependencies used only by the TEXTURER mode.
try:
    import blend_modes
    DATASET_AUGMENT_HAS_BLEND_MODES = True
except Exception:
    DATASET_AUGMENT_HAS_BLEND_MODES = False

try:
    # scipy >= 1.14 removed scipy.ndimage.filters; gaussian_filter lives in scipy.ndimage
    importlib.import_module('scipy.ndimage')
    DATASET_AUGMENT_HAS_SCIPY = True
except Exception:
    DATASET_AUGMENT_HAS_SCIPY = False
#endregion


#region IMGUTIL

rgb_to_hsv = np.vectorize(colorsys.rgb_to_hsv)
hsv_to_rgb = np.vectorize(colorsys.hsv_to_rgb)


def add_pepper(source_pil_image, noise_amount):
    """Add salt-and-pepper noise to a PIL image."""
    noise_output_array = np.copy(np.array(source_pil_image))
    salt_pixel_count = np.ceil(noise_amount * noise_output_array.size * 0.5)
    salt_coordinate_arrays = [
        np.random.randint(0, dimension_size - 1, int(salt_pixel_count))
        for dimension_size in noise_output_array.shape
    ]
    noise_output_array[tuple(salt_coordinate_arrays)] = 1
    pepper_pixel_count = np.ceil(noise_amount * noise_output_array.size * 0.5)
    pepper_coordinate_arrays = [
        np.random.randint(0, dimension_size - 1, int(pepper_pixel_count))
        for dimension_size in noise_output_array.shape
    ]
    noise_output_array[tuple(pepper_coordinate_arrays)] = 0
    return Image.fromarray(noise_output_array)


def shift_hue(source_rgba_array, target_hue_normalized):
    red_channel_array, green_channel_array, blue_channel_array, alpha_channel_array = np.rollaxis(source_rgba_array, axis=-1)
    hue_channel_array, saturation_channel_array, value_channel_array = rgb_to_hsv(
        red_channel_array,
        green_channel_array,
        blue_channel_array,
    )
    hue_channel_array = target_hue_normalized
    red_channel_array, green_channel_array, blue_channel_array = hsv_to_rgb(
        hue_channel_array,
        saturation_channel_array,
        value_channel_array,
    )
    shifted_rgba_array = np.dstack((red_channel_array, green_channel_array, blue_channel_array, alpha_channel_array))
    return shifted_rgba_array


def colorize(source_pil_image, target_hue_degrees):
    """Shift hue of PIL image to ``target_hue_degrees`` in degrees (0-360)."""
    rgba_source_image = source_pil_image.convert('RGBA')
    rgba_source_array = np.asarray(rgba_source_image).astype('float')
    shifted_rgba_array = shift_hue(rgba_source_array, target_hue_degrees / 360.0)
    return Image.fromarray(shifted_rgba_array.astype('uint8'), 'RGBA')


def colorize_rgb(source_pil_image, local_random_seed, rgb_opacity_min=0.9, rgb_opacity_max=1.1):
    """Multiply each channel by a random factor seeded from ``local_random_seed``."""
    rgba_source_image = source_pil_image.convert('RGBA')
    rgba_source_array = np.asarray(rgba_source_image).astype('float')
    red_channel_array, green_channel_array, blue_channel_array, alpha_channel_array = np.rollaxis(rgba_source_array, axis=-1)
    random.seed(local_random_seed * 44)
    red_channel_array = red_channel_array * random.uniform(rgb_opacity_min, rgb_opacity_max)
    random.seed(local_random_seed * 55)
    green_channel_array = green_channel_array * random.uniform(rgb_opacity_min, rgb_opacity_max)
    random.seed(local_random_seed * 66)
    blue_channel_array = blue_channel_array * random.uniform(rgb_opacity_min, rgb_opacity_max)
    colorized_rgba_array = np.dstack((red_channel_array, green_channel_array, blue_channel_array, alpha_channel_array))
    colorized_rgba_array = np.clip(colorized_rgba_array, 0, 255)
    return Image.fromarray(colorized_rgba_array.astype('uint8'), 'RGBA')


def augment_brightness(source_image_for_augmentation, brightness_multiplier):
    brightness_enhancer = ImageEnhance.Brightness(source_image_for_augmentation)
    return brightness_enhancer.enhance(brightness_multiplier)


def normalization_clahe(source_pil_image):
    """CLAHE normalize PIL image (returns RGB PIL image)."""
    rgba_source_image = source_pil_image.convert('RGBA')
    rgba_source_array = np.asarray(rgba_source_image).astype('uint8')
    source_bgr_array = cv2.cvtColor(rgba_source_array, cv2.COLOR_RGBA2BGR)
    source_lab_array = cv2.cvtColor(source_bgr_array, cv2.COLOR_BGR2LAB)
    clahe_processor = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    source_lab_array[..., 0] = clahe_processor.apply(source_lab_array[..., 0])
    normalized_bgr_array = cv2.cvtColor(source_lab_array, cv2.COLOR_LAB2BGR)
    normalized_rgb_array = cv2.cvtColor(normalized_bgr_array, cv2.COLOR_BGR2RGB)
    return Image.fromarray(normalized_rgb_array)


def automatic_brightness_and_contrast(input_pil_image, clip_hist_percent=1, resolution=256):
    """Automatic brightness/contrast via histogram clipping."""
    rgba_input_image = input_pil_image.convert('RGBA')
    rgba_input_array = np.asarray(rgba_input_image).astype('uint8')
    input_bgr_array = cv2.cvtColor(rgba_input_array, cv2.COLOR_RGBA2BGR)
    grayscale_image_array = cv2.cvtColor(input_bgr_array, cv2.COLOR_BGR2GRAY)

    grayscale_histogram = cv2.calcHist([grayscale_image_array], [0], None, [resolution], [0, resolution])
    histogram_bin_count = len(grayscale_histogram)

    cumulative_histogram = [float(grayscale_histogram[0])]
    for histogram_bin_index in range(1, histogram_bin_count):
        cumulative_histogram.append(cumulative_histogram[histogram_bin_index - 1] + float(grayscale_histogram[histogram_bin_index]))

    maximum_cumulative_count = cumulative_histogram[-1]
    if maximum_cumulative_count <= 0:
        return rgba_input_image.convert('RGB')
    clipped_histogram_count = clip_hist_percent * (maximum_cumulative_count / 100.0) / 2.0

    minimum_gray_level = 0
    while minimum_gray_level < histogram_bin_count - 1 and cumulative_histogram[minimum_gray_level] < clipped_histogram_count:
        minimum_gray_level += 1

    maximum_gray_level = histogram_bin_count - 1
    while maximum_gray_level > 0 and cumulative_histogram[maximum_gray_level] >= (maximum_cumulative_count - clipped_histogram_count):
        maximum_gray_level -= 1

    gray_level_span = max(1, (maximum_gray_level - minimum_gray_level))
    contrast_scale_alpha = 255 / gray_level_span
    brightness_offset_beta = -minimum_gray_level * contrast_scale_alpha

    automatic_result_array = cv2.convertScaleAbs(input_bgr_array, alpha=contrast_scale_alpha, beta=brightness_offset_beta)
    return Image.fromarray(cv2.cvtColor(automatic_result_array, cv2.COLOR_BGR2RGB))


def list_images(image_folder_path):
    """Return sorted list of jpg/png files in ``image_folder_path``."""
    image_file_paths = (
        glob.glob(os.path.join(image_folder_path, "*.jpg"))
        + glob.glob(os.path.join(image_folder_path, "*.jpeg"))
        + glob.glob(os.path.join(image_folder_path, "*.png"))
    )
    return sorted(image_file_paths)


def ensure_output_dir(input_image_dir, output_image_dir):
    if output_image_dir and output_image_dir.strip():
        resolved_output_dir = output_image_dir
    else:
        resolved_input_dir = os.path.abspath(input_image_dir.rstrip('/\\'))
        resolved_output_dir = os.path.join(
            os.path.dirname(resolved_input_dir),
            os.path.basename(resolved_input_dir) + "_output",
        )
    os.makedirs(resolved_output_dir, exist_ok=True)
    return resolved_output_dir


def current_seed():
    current_datetime = datetime.datetime.now()
    return int(current_datetime.strftime("%Y%m%d%H%M%S") + "00")


#endregion


#region COLLAGE
# Random multi-layer composite mode.

def run_collage(
    input_image_dir,
    output_image_dir,
    resolution=1024,
    iterations=200,
    layers_min=9,
    layers_max=14,
    opacity_min=0.20,
    opacity_max=0.25,
    mirror_x=False,
    hue_random=False,
    noise_blend_max=0.01,
    normalize_clahe_amount=0.2,
    normalize_final_blend=0.7,
    brightness_final=0.6,
    contrast_final=1.5,
    saturation_final=1.5,
    progress_callback=None,
    should_stop=None,
):
    """Generate ``iterations`` randomized layered collage images."""
    collage_output_dir = ensure_output_dir(input_image_dir, output_image_dir)
    collage_source_image_paths = list_images(input_image_dir)
    if not collage_source_image_paths:
        print(f"[COLLAGE] No images found in: {input_image_dir}")
        return 0

    collage_random_seed = current_seed()
    print(f"[COLLAGE] input={input_image_dir}")
    print(f"[COLLAGE] output={collage_output_dir}")
    print(f"[COLLAGE] resolution={resolution}  iterations={iterations}  layers={layers_min}-{layers_max}")
    print(f"[COLLAGE] mirror_x={mirror_x}  hue_random={hue_random}")

    produced_collage_image_count = 0
    for collage_iteration_index in range(iterations):
        if should_stop and should_stop():
            print("[COLLAGE] Cancelled.")
            break
        collage_random_seed += 1
        random.seed(collage_iteration_index + collage_random_seed)
        collage_base_image_path = collage_source_image_paths[random.randrange(len(collage_source_image_paths))]
        try:
            composite_base_image = Image.open(collage_base_image_path).convert('RGBA')
        except Exception as image_open_error:
            print(f"[COLLAGE] Skipping unreadable base {collage_base_image_path}: {image_open_error}")
            continue

        collage_layer_count = random.randrange(layers_min, layers_max + 1)
        for _ in range(collage_layer_count):
            collage_random_seed += 1
            random.seed(collage_iteration_index + collage_random_seed)
            collage_layer_image_path = collage_source_image_paths[random.randrange(len(collage_source_image_paths))]
            try:
                collage_layer_image = Image.open(collage_layer_image_path).convert('RGBA')
            except Exception as image_open_error:
                print(f"[COLLAGE] Skipping unreadable layer {collage_layer_image_path}: {image_open_error}")
                continue

            if hue_random:
                collage_layer_image = colorize_rgb(collage_layer_image, collage_random_seed)
                collage_layer_image = colorize(collage_layer_image, random.randrange(360))

            if mirror_x and random.random() > 0.5:
                collage_layer_image = ImageOps.mirror(collage_layer_image)

            random.seed(collage_random_seed * 11)
            collage_layer_image = augment_brightness(collage_layer_image, random.random())

            random.seed(collage_random_seed * 222)
            collage_noise_amount_random = random.random()
            random.seed(collage_random_seed * 333)
            collage_noise_blend_amount_random = random.random() * noise_blend_max
            noise_augmented_layer_image = add_pepper(collage_layer_image, collage_noise_amount_random)
            collage_layer_image = Image.blend(collage_layer_image, noise_augmented_layer_image, collage_noise_blend_amount_random)

            collage_layer_image = collage_layer_image.resize((resolution, resolution)).convert('RGBA')
            composite_base_image = composite_base_image.resize((resolution, resolution)).convert('RGBA')

            collage_layer_opacity = random.uniform(opacity_min, opacity_max)
            composite_base_image = Image.blend(composite_base_image, collage_layer_image, collage_layer_opacity)

            pre_normalization_composite = composite_base_image
            clahe_normalized_composite = normalization_clahe(composite_base_image).convert('RGBA')
            clahe_blended_composite = Image.blend(pre_normalization_composite, clahe_normalized_composite, normalize_clahe_amount)
            collage_layer_opacity = random.uniform(opacity_min, opacity_max)
            composite_base_image = Image.blend(composite_base_image, clahe_blended_composite, collage_layer_opacity)

        # Final pass
        sharpened_composite_image = composite_base_image.filter(ImageFilter.SHARPEN)
        auto_normalized_composite = automatic_brightness_and_contrast(sharpened_composite_image, 1, resolution=resolution).convert('RGBA')
        composite_base_image = Image.blend(sharpened_composite_image, auto_normalized_composite, normalize_final_blend)
        composite_base_image = ImageEnhance.Brightness(composite_base_image).enhance(brightness_final)
        composite_base_image = ImageEnhance.Contrast(composite_base_image).enhance(contrast_final)
        composite_base_image = ImageEnhance.Color(composite_base_image).enhance(saturation_final)
        composite_base_image = composite_base_image.filter(ImageFilter.SHARPEN)

        collage_output_image_path = os.path.join(collage_output_dir, f"{collage_random_seed}.png")
        composite_base_image.convert('RGB').save(collage_output_image_path)
        produced_collage_image_count += 1
        print(f"[COLLAGE] {collage_iteration_index + 1}/{iterations} -> {collage_output_image_path}")
        if progress_callback:
            progress_callback("Collage", collage_iteration_index + 1, iterations)

    print(f"[COLLAGE] Done. {produced_collage_image_count} images written to {collage_output_dir}")
    return produced_collage_image_count


#endregion


#region TEXTURE
# Multiply/overlay each image with each texture.

def run_texturer(
    input_image_dir,
    texture_image_dir,
    output_image_dir,
    resolution=1024,
    opacity_min=0.25,
    opacity_max=0.40,
    noise_blend_max=0.01,
    normalize_clahe_amount=0.2,
    progress_callback=None,
    should_stop=None,
):
    """Overlay every texture in ``texture_image_dir`` onto every image in ``input_image_dir``."""
    if not DATASET_AUGMENT_HAS_BLEND_MODES or not DATASET_AUGMENT_HAS_SCIPY:
        missing_texturer_packages = []
        if not DATASET_AUGMENT_HAS_BLEND_MODES:
            missing_texturer_packages.append("blend_modes")
        if not DATASET_AUGMENT_HAS_SCIPY:
            missing_texturer_packages.append("scipy")
        print(f"[TEXTURER] Missing required packages: {', '.join(missing_texturer_packages)}. Install with pip.")
        return 0

    texturer_output_dir = ensure_output_dir(input_image_dir, output_image_dir)
    texturer_source_image_paths = list_images(input_image_dir)
    texture_image_paths = list_images(texture_image_dir) if texture_image_dir else []
    if not texturer_source_image_paths:
        print(f"[TEXTURER] No images found in: {input_image_dir}")
        return 0
    if not texture_image_paths:
        print(f"[TEXTURER] No textures found in: {texture_image_dir}")
        return 0

    print(f"[TEXTURER] {len(texturer_source_image_paths)} images x {len(texture_image_paths)} textures")
    print(f"[TEXTURER] output={texturer_output_dir}  resolution={resolution}")

    texturer_random_seed = current_seed()
    texturer_total_output_count = len(texturer_source_image_paths) * len(texture_image_paths)
    produced_texturer_image_count = 0
    texturer_processed_counter = 0

    for texturer_source_image_path in texturer_source_image_paths:
        if should_stop and should_stop():
            print("[TEXTURER] Cancelled.")
            break
        try:
            texturer_base_source_image = Image.open(texturer_source_image_path).convert('RGBA')
        except Exception as image_open_error:
            print(f"[TEXTURER] Skipping {texturer_source_image_path}: {image_open_error}")
            texturer_processed_counter += len(texture_image_paths)
            continue

        for texture_image_path in texture_image_paths:
            if should_stop and should_stop():
                break
            texturer_random_seed += 1
            random.seed(texturer_random_seed)
            texturer_processed_counter += 1
            try:
                texture_overlay_image = Image.open(texture_image_path).convert('RGBA')
            except Exception as image_open_error:
                print(f"[TEXTURER] Skipping texture {texture_image_path}: {image_open_error}")
                continue

            texturer_augmented_image = colorize_rgb(texturer_base_source_image, texturer_random_seed)

            random.seed(texturer_random_seed * 11)
            texturer_augmented_image = augment_brightness(texturer_augmented_image, random.random())

            random.seed(texturer_random_seed * 222)
            texturer_noise_amount_random = random.random()
            random.seed(texturer_random_seed * 333)
            texturer_noise_blend_amount_random = random.random() * noise_blend_max
            noise_augmented_texturer_image = add_pepper(texturer_augmented_image, texturer_noise_amount_random)
            texturer_augmented_image = Image.blend(texturer_augmented_image, noise_augmented_texturer_image, texturer_noise_blend_amount_random)

            texturer_augmented_image = texturer_augmented_image.resize((resolution, resolution)).convert('RGBA')
            texturer_composite_base_image = texturer_base_source_image.resize((resolution, resolution)).convert('RGBA')
            texturer_blend_opacity = random.uniform(opacity_min, opacity_max)
            texturer_composite_base_image = Image.blend(texturer_composite_base_image, texturer_augmented_image, texturer_blend_opacity)

            pre_normalization_texturer_image = texturer_composite_base_image
            clahe_normalized_texturer_image = normalization_clahe(texturer_composite_base_image).convert('RGBA')
            clahe_blended_texturer_image = Image.blend(pre_normalization_texturer_image, clahe_normalized_texturer_image, normalize_clahe_amount)
            texturer_blend_opacity = random.uniform(opacity_min, opacity_max)
            texturer_composite_base_image = Image.blend(texturer_composite_base_image, clahe_blended_texturer_image, texturer_blend_opacity)

            texturer_composite_base_image = texturer_composite_base_image.filter(ImageFilter.SHARPEN)
            auto_normalized_texturer_image = automatic_brightness_and_contrast(texturer_composite_base_image, 1, resolution=resolution).convert('RGBA')
            texturer_composite_base_image = Image.blend(texturer_composite_base_image, auto_normalized_texturer_image, 1.0)
            texturer_composite_base_image = texturer_composite_base_image.filter(ImageFilter.SHARPEN)

            # Texture overlay
            texture_overlay_image = texture_overlay_image.resize((resolution, resolution)).convert('RGBA')
            composite_base_array = np.array(texturer_composite_base_image).astype(float)
            texture_image_array = np.array(texture_overlay_image).astype(float)

            multiply_texture_blend_array = blend_modes.multiply(composite_base_array, texture_image_array, 0.1)
            overlay_texture_blend_array = blend_modes.overlay(multiply_texture_blend_array, texture_image_array, 1.0)
            final_texture_blend_array = blend_modes.multiply(overlay_texture_blend_array, texture_image_array, 0.2)

            texturer_output_image = Image.fromarray(np.uint8(np.clip(final_texture_blend_array, 0, 255)))
            texturer_output_filename = f"{Path(texturer_source_image_path).stem}_{Path(texture_image_path).stem}.png"
            texturer_output_path = os.path.join(texturer_output_dir, texturer_output_filename)
            texturer_output_image.convert('RGB').save(texturer_output_path)
            produced_texturer_image_count += 1
            print(f"[TEXTURER] {texturer_processed_counter}/{texturer_total_output_count} -> {texturer_output_path}")
            if progress_callback:
                progress_callback("Texturer", texturer_processed_counter, texturer_total_output_count)

    print(f"[TEXTURER] Done. {produced_texturer_image_count} images written to {texturer_output_dir}")
    return produced_texturer_image_count


#endregion


#region NORMAL
# Per-image CLAHE and tonal normalization mode.

def run_normalize(
    input_image_dir,
    output_image_dir,
    resolution=1024,
    opacity_min=0.25,
    opacity_max=0.40,
    noise_blend_max=0.01,
    normalize_clahe_amount=0.5,
    brightness_final=0.8,
    contrast_final=1.2,
    saturation_final=1.0,
    progress_callback=None,
    should_stop=None,
):
    """Apply CLAHE normalization + tonal pass to every image in ``input_image_dir``."""
    normalize_output_dir = ensure_output_dir(input_image_dir, output_image_dir)
    normalize_source_image_paths = list_images(input_image_dir)
    if not normalize_source_image_paths:
        print(f"[NORMALIZE] No images found in: {input_image_dir}")
        return 0

    print(f"[NORMALIZE] {len(normalize_source_image_paths)} images -> {normalize_output_dir}  resolution={resolution}")

    normalize_random_seed = current_seed()
    normalize_total_image_count = len(normalize_source_image_paths)
    produced_normalize_image_count = 0

    for normalize_image_index, normalize_source_image_path in enumerate(normalize_source_image_paths, start=1):
        if should_stop and should_stop():
            print("[NORMALIZE] Cancelled.")
            break
        normalize_random_seed += 1
        random.seed(normalize_random_seed)
        try:
            normalize_augmented_image = Image.open(normalize_source_image_path).convert('RGBA')
        except Exception as image_open_error:
            print(f"[NORMALIZE] Skipping {normalize_source_image_path}: {image_open_error}")
            continue

        normalize_augmented_image = colorize_rgb(normalize_augmented_image, normalize_random_seed)

        random.seed(normalize_random_seed * 11)
        normalize_augmented_image = augment_brightness(normalize_augmented_image, random.random())

        random.seed(normalize_random_seed * 222)
        normalize_noise_amount_random = random.random()
        random.seed(normalize_random_seed * 333)
        normalize_noise_blend_amount_random = random.random() * noise_blend_max
        noise_augmented_normalize_image = add_pepper(normalize_augmented_image, normalize_noise_amount_random)
        normalize_augmented_image = Image.blend(normalize_augmented_image, noise_augmented_normalize_image, normalize_noise_blend_amount_random)

        normalize_augmented_image = normalize_augmented_image.resize((resolution, resolution)).convert('RGBA')

        normalize_composite_base_image = Image.open(normalize_source_image_path).convert('RGBA').resize((resolution, resolution))
        normalize_blend_opacity = random.uniform(opacity_min, opacity_max)
        normalize_composite_base_image = Image.blend(normalize_composite_base_image, normalize_augmented_image, normalize_blend_opacity)

        pre_normalization_normalize_image = normalize_composite_base_image
        clahe_normalized_normalize_image = normalization_clahe(normalize_composite_base_image).convert('RGBA')
        clahe_blended_normalize_image = Image.blend(pre_normalization_normalize_image, clahe_normalized_normalize_image, normalize_clahe_amount)
        normalize_blend_opacity = random.uniform(opacity_min, opacity_max)
        normalize_composite_base_image = Image.blend(normalize_composite_base_image, clahe_blended_normalize_image, normalize_blend_opacity)

        sharpened_normalize_image = normalize_composite_base_image.filter(ImageFilter.SHARPEN)
        auto_normalized_normalize_image = automatic_brightness_and_contrast(sharpened_normalize_image, 1, resolution=resolution).convert('RGBA')
        normalize_composite_base_image = Image.blend(sharpened_normalize_image, auto_normalized_normalize_image, 1.0)
        normalize_composite_base_image = ImageEnhance.Brightness(normalize_composite_base_image).enhance(brightness_final)
        normalize_composite_base_image = ImageEnhance.Contrast(normalize_composite_base_image).enhance(contrast_final)
        normalize_composite_base_image = ImageEnhance.Color(normalize_composite_base_image).enhance(saturation_final)
        normalize_composite_base_image = normalize_composite_base_image.filter(ImageFilter.SHARPEN)

        normalize_output_image_path = os.path.join(normalize_output_dir, f"{Path(normalize_source_image_path).stem}.png")
        normalize_composite_base_image.convert('RGB').save(normalize_output_image_path)
        produced_normalize_image_count += 1
        print(f"[NORMALIZE] {normalize_image_index}/{normalize_total_image_count} -> {normalize_output_image_path}")
        if progress_callback:
            progress_callback("Normalize", normalize_image_index, normalize_total_image_count)

    print(f"[NORMALIZE] Done. {produced_normalize_image_count} images written to {normalize_output_dir}")
    return produced_normalize_image_count


#endregion


#region LOG

class TextRedirector:
    def __init__(self, log_text_widget):
        self.augmentation_log_text_widget = log_text_widget

    def write(self, output_text):
        if not output_text:
            return
        try:
            self.augmentation_log_text_widget.configure(state='normal')
            self.augmentation_log_text_widget.insert('end', output_text)
            self.augmentation_log_text_widget.see('end')
            self.augmentation_log_text_widget.configure(state='disabled')
        except Exception:
            pass

    def flush(self):
        pass


class OutputMultiplexer:
    def __init__(self, *output_streams):
        self.output_stream_list = [output_stream for output_stream in output_streams if output_stream is not None]

    def write(self, output_text_data):
        if not isinstance(output_text_data, str):
            output_text_data = str(output_text_data)
        for output_stream in self.output_stream_list:
            try:
                output_stream.write(output_text_data)
            except Exception:
                pass

    def flush(self):
        for output_stream in self.output_stream_list:
            try:
                output_stream.flush()
            except Exception:
                pass


#endregion


#region UI

DATASET_AUGMENT_WINDOW_BG_COLOR = '#23272e'
DATASET_AUGMENT_TEXT_COLOR = '#e6e6e6'
DATASET_AUGMENT_STATIC_TEXT_COLOR = '#b8b8b8'
DATASET_AUGMENT_PANEL_BG_COLOR = '#181a1b'
DATASET_AUGMENT_INPUT_BG_COLOR = '#000000'
DATASET_AUGMENT_INPUT_FG_COLOR = '#d3d3d3'
DATASET_AUGMENT_BUTTON_BG_COLOR = '#444444'
DATASET_AUGMENT_BUTTON_ACTIVE_BG_COLOR = '#666666'
DATASET_AUGMENT_TOGGLE_TEXT_COLOR = '#7cc4ff'
DATASET_AUGMENT_TOGGLE_ON_BG_COLOR = '#2e7d42'
DATASET_AUGMENT_TOGGLE_OFF_BG_COLOR = '#7a3232'


class ImageDatasetAugmentUI:
    #region INIT
    def __init__(self):
        self.dataset_augment_root_window = tk.Tk()
        self.dataset_augment_root_window.title("Image Dataset Augment - Collage / Texturer / Normalize")
        self.dataset_augment_root_window.geometry("780x720")
        self.dataset_augment_root_window.configure(bg=DATASET_AUGMENT_WINDOW_BG_COLOR)

        self._augmentation_worker_stop_requested = False
        self._augmentation_worker_thread = None

        self._build_ui()
    #endregion

    #region BUILD
    def _build_ui(self):
        path_entry_style = {
            'bg': DATASET_AUGMENT_INPUT_BG_COLOR,
            'fg': DATASET_AUGMENT_INPUT_FG_COLOR,
            'insertbackground': DATASET_AUGMENT_INPUT_FG_COLOR,
            'highlightbackground': '#444444',
            'highlightcolor': '#444444',
            'selectbackground': '#3a5070',
            'selectforeground': DATASET_AUGMENT_INPUT_FG_COLOR,
        }

        # Folder path selection
        folder_paths_frame = tk.LabelFrame(
            self.dataset_augment_root_window,
            text="Folders",
            bg=DATASET_AUGMENT_WINDOW_BG_COLOR,
            fg=DATASET_AUGMENT_STATIC_TEXT_COLOR,
            padx=10,
            pady=8,
            labelanchor='nw',
        )
        folder_paths_frame.pack(fill='x', padx=10, pady=(10, 5))
        folder_paths_frame.columnconfigure(1, weight=1)

        self.input_folder_entry = self._add_path_row(folder_paths_frame, 0, "Input Folder:", path_entry_style)
        self.texture_folder_entry = self._add_path_row(folder_paths_frame, 1, "Texture Folder (texturer):", path_entry_style)
        self.output_folder_entry = self._add_path_row(folder_paths_frame, 2, "Output Folder (optional):", path_entry_style)

        # Augmentation parameters
        augmentation_parameters_frame = tk.LabelFrame(
            self.dataset_augment_root_window,
            text="Parameters",
            bg=DATASET_AUGMENT_WINDOW_BG_COLOR,
            fg=DATASET_AUGMENT_STATIC_TEXT_COLOR,
            padx=10,
            pady=8,
            labelanchor='nw',
        )
        augmentation_parameters_frame.pack(fill='x', padx=10, pady=5)
        for parameter_column_index in range(6):
            augmentation_parameters_frame.columnconfigure(parameter_column_index, weight=1 if parameter_column_index % 2 else 0)

        tk.Label(augmentation_parameters_frame, text="Resolution:", bg=DATASET_AUGMENT_WINDOW_BG_COLOR, fg=DATASET_AUGMENT_STATIC_TEXT_COLOR).grid(row=0, column=0, sticky='w', padx=(0, 4))
        self.resolution_input_variable = tk.IntVar(value=1024)
        tk.Entry(augmentation_parameters_frame, textvariable=self.resolution_input_variable, width=8, **path_entry_style).grid(row=0, column=1, sticky='w')

        tk.Label(augmentation_parameters_frame, text="Iterations (collage):", bg=DATASET_AUGMENT_WINDOW_BG_COLOR, fg=DATASET_AUGMENT_STATIC_TEXT_COLOR).grid(row=0, column=2, sticky='w', padx=(20, 4))
        self.iterations_input_variable = tk.IntVar(value=200)
        tk.Entry(augmentation_parameters_frame, textvariable=self.iterations_input_variable, width=8, **path_entry_style).grid(row=0, column=3, sticky='w')

        tk.Label(augmentation_parameters_frame, text="Layers min/max:", bg=DATASET_AUGMENT_WINDOW_BG_COLOR, fg=DATASET_AUGMENT_STATIC_TEXT_COLOR).grid(row=0, column=4, sticky='w', padx=(20, 4))
        layer_range_frame = tk.Frame(augmentation_parameters_frame, bg=DATASET_AUGMENT_WINDOW_BG_COLOR)
        layer_range_frame.grid(row=0, column=5, sticky='w')
        self.layers_min_input_variable = tk.IntVar(value=9)
        self.layers_max_input_variable = tk.IntVar(value=14)
        tk.Entry(layer_range_frame, textvariable=self.layers_min_input_variable, width=4, **path_entry_style).pack(side='left')
        tk.Label(layer_range_frame, text=" - ", bg=DATASET_AUGMENT_WINDOW_BG_COLOR, fg=DATASET_AUGMENT_STATIC_TEXT_COLOR).pack(side='left')
        tk.Entry(layer_range_frame, textvariable=self.layers_max_input_variable, width=4, **path_entry_style).pack(side='left')

        self.mirror_random_enabled_variable = tk.BooleanVar(value=False)
        self.hue_random_enabled_variable = tk.BooleanVar(value=False)
        mirror_random_toggle_widget = self._create_augmentation_state_toggle(
            augmentation_parameters_frame,
            "Mirror X (random horizontal flips)",
            self.mirror_random_enabled_variable,
        )
        mirror_random_toggle_widget.grid(row=1, column=0, columnspan=3, sticky='w', pady=(6, 0))
        hue_random_toggle_widget = self._create_augmentation_state_toggle(
            augmentation_parameters_frame,
            "Random hue shifting (collage)",
            self.hue_random_enabled_variable,
        )
        hue_random_toggle_widget.grid(row=1, column=3, columnspan=3, sticky='w', pady=(6, 0))

        # Run buttons
        run_buttons_frame = tk.Frame(self.dataset_augment_root_window, bg=DATASET_AUGMENT_WINDOW_BG_COLOR, padx=10, pady=5)
        run_buttons_frame.pack(fill='x')
        for run_button_column_index in range(4):
            run_buttons_frame.columnconfigure(run_button_column_index, weight=1, uniform='run')

        self.collage_run_button = tk.Button(
            run_buttons_frame,
            text="Run Collage",
            command=self.start_collage,
            bg='#3a5070',
            fg='#e8e8e8',
            activebackground='#486388',
            activeforeground='#e8e8e8',
        )
        self.collage_run_button.grid(row=0, column=0, sticky='ew', padx=(0, 3))

        self.texturer_run_button = tk.Button(
            run_buttons_frame,
            text="Run Texturer",
            command=self.start_texturer,
            bg='#3a5070',
            fg='#e8e8e8',
            activebackground='#486388',
            activeforeground='#e8e8e8',
        )
        self.texturer_run_button.grid(row=0, column=1, sticky='ew', padx=3)

        self.normalize_run_button = tk.Button(
            run_buttons_frame,
            text="Run Normalize",
            command=self.start_normalize,
            bg='#3a5070',
            fg='#e8e8e8',
            activebackground='#486388',
            activeforeground='#e8e8e8',
        )
        self.normalize_run_button.grid(row=0, column=2, sticky='ew', padx=3)

        self.cancel_run_button = tk.Button(
            run_buttons_frame,
            text="Cancel",
            command=self.cancel,
            bg='#7a3232',
            fg='#e8e8e8',
            activebackground='#8f4343',
            activeforeground='#e8e8e8',
            state='disabled',
        )
        self.cancel_run_button.grid(row=0, column=3, sticky='ew', padx=(3, 0))

        # Progress readout
        self.augmentation_progressbar = ttk.Progressbar(self.dataset_augment_root_window, orient='horizontal', length=600, mode='determinate')
        self.augmentation_progressbar.pack(pady=(10, 0), padx=10, fill='x')
        self.augmentation_progress_label = tk.Label(
            self.dataset_augment_root_window,
            text="",
            bg=DATASET_AUGMENT_WINDOW_BG_COLOR,
            fg=DATASET_AUGMENT_STATIC_TEXT_COLOR,
        )
        self.augmentation_progress_label.pack()

        # Log output
        tk.Label(
            self.dataset_augment_root_window,
            text="Log:",
            bg=DATASET_AUGMENT_WINDOW_BG_COLOR,
            fg=DATASET_AUGMENT_STATIC_TEXT_COLOR,
        ).pack(anchor='w', padx=12, pady=(6, 0))
        self.augmentation_log_text_widget = scrolledtext.ScrolledText(
            self.dataset_augment_root_window,
            wrap=tk.WORD,
            height=22,
            font=("Consolas", 10),
            bg=DATASET_AUGMENT_INPUT_BG_COLOR,
            fg=DATASET_AUGMENT_INPUT_FG_COLOR,
            insertbackground=DATASET_AUGMENT_INPUT_FG_COLOR,
            selectbackground='#3a5070',
            selectforeground=DATASET_AUGMENT_INPUT_FG_COLOR,
        )
        self.augmentation_log_text_widget.pack(expand=True, fill='both', padx=10, pady=(0, 10))
        self.augmentation_log_text_widget.configure(state='disabled')

    def _add_path_row(self, parent_frame, grid_row_index, path_label_text, path_entry_style):
        tk.Label(
            parent_frame,
            text=path_label_text,
            bg=DATASET_AUGMENT_WINDOW_BG_COLOR,
            fg=DATASET_AUGMENT_STATIC_TEXT_COLOR,
        ).grid(row=grid_row_index, column=0, sticky='w', padx=(0, 6), pady=2)
        path_entry_widget = tk.Entry(parent_frame, **path_entry_style)
        path_entry_widget.grid(row=grid_row_index, column=1, sticky='ew', padx=(0, 6), pady=2)
        browse_button_widget = tk.Button(
            parent_frame,
            text="Browse",
            command=lambda target_entry_widget=path_entry_widget: self._browse_into(target_entry_widget),
            bg='#3d5c42',
            fg='#e8e8e8',
            activebackground='#4c7252',
            activeforeground='#e8e8e8',
        )
        browse_button_widget.grid(row=grid_row_index, column=2, sticky='w', pady=2)
        return path_entry_widget

    def _browse_into(self, target_entry_widget):
        selected_folder_path = filedialog.askdirectory()
        if selected_folder_path:
            target_entry_widget.delete(0, tk.END)
            target_entry_widget.insert(0, selected_folder_path)

    #endregion

    #region HELPERS
    @staticmethod
    def _create_augmentation_state_toggle(parent_frame, toggle_label_text, toggle_boolean_variable):
        """Create a solid red/green toggle face whose color is trace-synchronized."""
        augmentation_toggle_widget = tk.Checkbutton(
            parent_frame,
            text=toggle_label_text,
            variable=toggle_boolean_variable,
            indicatoron=False,
            bg=DATASET_AUGMENT_TOGGLE_OFF_BG_COLOR,
            fg=DATASET_AUGMENT_TOGGLE_TEXT_COLOR,
            activebackground=DATASET_AUGMENT_TOGGLE_OFF_BG_COLOR,
            activeforeground=DATASET_AUGMENT_TOGGLE_TEXT_COLOR,
            selectcolor=DATASET_AUGMENT_TOGGLE_ON_BG_COLOR,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=3,
            bd=1,
            relief=tk.RAISED,
            cursor="hand2",
        )

        def refresh_augmentation_toggle_face(*_trace_args):
            augmentation_toggle_is_on = bool(toggle_boolean_variable.get())
            augmentation_toggle_face_color = (
                DATASET_AUGMENT_TOGGLE_ON_BG_COLOR
                if augmentation_toggle_is_on
                else DATASET_AUGMENT_TOGGLE_OFF_BG_COLOR
            )
            augmentation_toggle_widget.configure(
                bg=augmentation_toggle_face_color,
                activebackground=augmentation_toggle_face_color,
            )

        toggle_boolean_variable.trace_add("write", refresh_augmentation_toggle_face)
        augmentation_toggle_widget.after_idle(refresh_augmentation_toggle_face)
        return augmentation_toggle_widget

    def _set_buttons_running(self, buttons_are_running):
        run_button_state = 'disabled' if buttons_are_running else 'normal'
        for run_button_widget in (self.collage_run_button, self.texturer_run_button, self.normalize_run_button):
            run_button_widget.config(state=run_button_state)
        self.cancel_run_button.config(state='normal' if buttons_are_running else 'disabled')

    def _prepare_for_run(self):
        self.augmentation_log_text_widget.configure(state='normal')
        self.augmentation_log_text_widget.delete(1.0, tk.END)
        self.augmentation_log_text_widget.configure(state='disabled')
        self.augmentation_progressbar['value'] = 0
        self.augmentation_progress_label.config(text="")
        self._augmentation_worker_stop_requested = False
        self._set_buttons_running(True)

    def _update_progress(self, progress_stage_name, progress_current_count, progress_total_count):
        def update_progress_ui():
            progress_percent = (progress_current_count / progress_total_count * 100.0) if progress_total_count > 0 else 0.0
            self.augmentation_progressbar['value'] = progress_percent
            self.augmentation_progress_label.config(
                text=f"{progress_stage_name}: {progress_current_count}/{progress_total_count} ({progress_percent:.1f}%)"
            )
        self.dataset_augment_root_window.after(0, update_progress_ui)

    def _should_stop(self):
        return self._augmentation_worker_stop_requested

    def cancel(self):
        self._augmentation_worker_stop_requested = True
        print("[CANCEL] Cancellation requested...")

    #endregion

    #region LAUNCH
    def _validate_input(self):
        input_folder_path = self.input_folder_entry.get().strip()
        if not input_folder_path or not os.path.isdir(input_folder_path):
            print("[ERROR] Please select a valid input folder.")
            return None
        return input_folder_path

    def start_collage(self):
        input_image_dir = self._validate_input()
        if not input_image_dir:
            return
        self._prepare_for_run()
        self._augmentation_worker_thread = threading.Thread(target=self._run_collage_thread,
                                        args=(input_image_dir,), daemon=True)
        self._augmentation_worker_thread.start()

    def start_texturer(self):
        input_image_dir = self._validate_input()
        if not input_image_dir:
            return
        texture_image_dir = self.texture_folder_entry.get().strip()
        if not texture_image_dir or not os.path.isdir(texture_image_dir):
            print("[ERROR] Please select a valid texture folder for Texturer mode.")
            return
        self._prepare_for_run()
        self._augmentation_worker_thread = threading.Thread(target=self._run_texturer_thread,
                                        args=(input_image_dir, texture_image_dir), daemon=True)
        self._augmentation_worker_thread.start()

    def start_normalize(self):
        input_image_dir = self._validate_input()
        if not input_image_dir:
            return
        self._prepare_for_run()
        self._augmentation_worker_thread = threading.Thread(target=self._run_normalize_thread,
                                        args=(input_image_dir,), daemon=True)
        self._augmentation_worker_thread.start()

    #endregion

    #region WORKER
    def _redirect_stdout(self):
        original_stdout_stream = sys.stdout
        sys.stdout = OutputMultiplexer(TextRedirector(self.augmentation_log_text_widget), original_stdout_stream)
        return original_stdout_stream

    def _restore_stdout(self, original_stdout_stream):
        sys.stdout = original_stdout_stream

    def _finish(self):
        def finish_worker_ui():
            self._set_buttons_running(False)
            self.augmentation_progress_label.config(text=self.augmentation_progress_label.cget('text') + "  [done]")
        self.dataset_augment_root_window.after(0, finish_worker_ui)

    def _common_kwargs(self):
        return dict(
            resolution=max(16, int(self.resolution_input_variable.get())),
            progress_callback=self._update_progress,
            should_stop=self._should_stop,
        )

    def _run_collage_thread(self, input_image_dir):
        original_stdout_stream = self._redirect_stdout()
        try:
            run_collage(
                input_image_dir=input_image_dir,
                output_image_dir=self.output_folder_entry.get().strip(),
                iterations=max(1, int(self.iterations_input_variable.get())),
                layers_min=max(1, int(self.layers_min_input_variable.get())),
                layers_max=max(1, int(self.layers_max_input_variable.get())),
                mirror_x=bool(self.mirror_random_enabled_variable.get()),
                hue_random=bool(self.hue_random_enabled_variable.get()),
                **self._common_kwargs(),
            )
        except Exception:
            print("[COLLAGE] ERROR:\n" + traceback.format_exc())
        finally:
            self._restore_stdout(original_stdout_stream)
            self._finish()

    def _run_texturer_thread(self, input_image_dir, texture_image_dir):
        original_stdout_stream = self._redirect_stdout()
        try:
            run_texturer(
                input_image_dir=input_image_dir,
                texture_image_dir=texture_image_dir,
                output_image_dir=self.output_folder_entry.get().strip(),
                **self._common_kwargs(),
            )
        except Exception:
            print("[TEXTURER] ERROR:\n" + traceback.format_exc())
        finally:
            self._restore_stdout(original_stdout_stream)
            self._finish()

    def _run_normalize_thread(self, input_image_dir):
        original_stdout_stream = self._redirect_stdout()
        try:
            run_normalize(
                input_image_dir=input_image_dir,
                output_image_dir=self.output_folder_entry.get().strip(),
                **self._common_kwargs(),
            )
        except Exception:
            print("[NORMALIZE] ERROR:\n" + traceback.format_exc())
        finally:
            self._restore_stdout(original_stdout_stream)
            self._finish()

    def run(self):
        self.dataset_augment_root_window.mainloop()
    #endregion


#endregion


#region ENTRY

if __name__ == "__main__":
    dataset_augment_application = ImageDatasetAugmentUI()
    dataset_augment_application.run()
#endregion
