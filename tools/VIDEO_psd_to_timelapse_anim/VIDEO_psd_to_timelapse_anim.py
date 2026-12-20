"""
VIDEO PSD TO TIMELAPSE BATCH FOLDER
makes a timelapse video from PSD by layers 
for each PSD found create a temp resized version , then for each layer save a list of the visibility , hide all the layers then make visible one at compounding the layer stack 
opens ui if no cli args specified 

EXAMPLE: python video_psd_to_timelapse_anim.py --input="D:\\Input\\" --export_layered --make_gif
latest version uses instead the .jsx in  photoshop to export layers for speed 
previouly using psd-tools for 1000 pixel height psd of 600 layers was 1.5hour , 867 layers was 4hour , each layer iteration makes the process take longer ( starting at 3s per layer to 30s )
using the .jsx script in photoshop is now 2-3minutes for 600 layers and scales linearly

VERSION:: 20260623
STATUS:: working
DESCRIPTIONSHORT:: PSD layer timelapse animation batch exporter.
DESCRIPTIONLONG:: Creates timelapse webm/gif/webp animations from PSD layer stacks using Photoshop COM automation and a JSX export script: each PSD is resized to a temp copy, layers are exported as cumulative PNG frames, then frames are composed into videos with start/end holds, optional ping-pong looping, and similarity-based frame interpolation. Opens a Tkinter UI when no CLI arguments are given.
NAMESHORT:: PSD Timelapse
NAMELONG:: Video PSD to Timelapse Animation
"""

#region DOCS
# Workflow: for each PSD found, create a temp resized version, then export the
# compounding layer stack as frames and build the timelapse animation.
# EXAMPLE: python video_psd_to_timelapse_anim.py --input="D:\Input\\" --export_layered --make_gif
# The .jsx Photoshop export is much faster than the old psd-tools path: 1000px
# PSDs of 600 layers took 1.5 hours with psd-tools (scaling worse per layer),
# while the JSX export finishes in 2-3 minutes and scales linearly.
# TODO: add more input text fields on the ui to control the delays and speed.
# The end frame should be a little longer delay than the start.
# TODO: resolution is fixed to 1000 pixels; it should only reduce down to 1000
# pixels when over, and smaller images should not be resized.
#endregion

#region IMPORT
import os
import sys
import io
import argparse
import glob
import time
import traceback
from pathlib import Path

import numpy as np
import psutil
from PIL import Image
from moviepy.video.io.ImageSequenceClip import ImageSequenceClip
import pythoncom
import win32com.client
from win32com.client import GetActiveObject
from photoshop import Session

import tkinter as tk
from tkinter import filedialog

#endregion

#region CONST
TIMELAPSE_FIRST_FRAME_HOLD_TIME = 9
TIMELAPSE_LAST_FRAME_HOLD_TIME = 35
TIMELAPSE_GIF_SPEED = 130
TIMELAPSE_WEBM_FRAME_RATE = 5 # average layer totals around 300-600 , 450/ 10 = 45 seconds , targeting 20 second timeplapse 
# framerate of 6 = 865 layers in 30 seconds
TIMELAPSE_PHOTOSHOP_EXPORT_JSX = "video_psd_to_timelapse_export.jsx"

#endregion

#region CONSOLE
class TkinterConsole(io.StringIO):
    def __init__(self, timelapse_log_callback, *console_extra_args, **kwargs):
        super().__init__(*console_extra_args, **kwargs)
        self.timelapse_log_callback = timelapse_log_callback
    def write(self, console_output_text):
        if console_output_text.strip():
            self.timelapse_log_callback(console_output_text)
        super().write(console_output_text)
    def flush(self):
        pass

#endregion

#region ARGS
def parse_args():
    timelapse_cli_parser = argparse.ArgumentParser()
    timelapse_cli_parser.add_argument('--input', type=str, required=True, help='Path to the PSD file or directory containing PSD files')
    timelapse_cli_parser.add_argument('--max_size', type=int, default=1000, help='Maximum width or height of the image, keeping aspect ratio')
    timelapse_cli_parser.add_argument('--export_layered', action='store_true', default=True, help='Export images for each layer change')
    timelapse_cli_parser.add_argument('--make_gif', action='store_true', default=True, help='Generate a GIF showing the layer composition over time')
    timelapse_cli_parser.add_argument('--make_webm', action='store_true', default=True, help='Generate a WEBM video showing the layer composition over time')
    timelapse_cli_parser.add_argument('--loop_backward', action='store_true', help='Play the animation forwards then backwards')
    timelapse_cli_parser.add_argument('--reverse_order', nargs='?', const='true', default='true', help='Reverse frame sequencing so last exported frame becomes the first frame (default true). Use "--reverse_order false" to disable.')
    timelapse_cli_parser.add_argument('--frames_to_video', action='store_true', help='Process exported PNG frames to video/gif')
    timelapse_cli_parser.add_argument('--output_name', type=str, help='Name of the output file (without extension)')
    timelapse_cli_parser.add_argument('--file_type', type=str, default='webm', help='File type for frames_to_video mode')
    timelapse_cli_parser.add_argument('--export_layered_only', action='store_true', help='Only export layered images from PSDs, skipping animation/video phase')
    timelapse_cli_parser.add_argument('--jsx_path', type=str, default=None, help='Optional absolute/relative path to the Photoshop JSX export script to use')
    timelapse_cli_parser.add_argument('--delete_frames_mode', type=str, default='auto', choices=['auto', 'yes', 'no'], help='Frame cleanup behavior: auto deletes only for WEBP, yes always deletes, no never deletes')
    timelapse_cli_parser.add_argument('--keep_temp_psd', action='store_true', help='Keep the temporary resized PSD file instead of deleting it after successful export')
    parsed_cli_args = timelapse_cli_parser.parse_args()
    try:
        reverse_order_raw_text = str(getattr(parsed_cli_args, 'reverse_order', 'true')).strip().lower()
        parsed_cli_args.reverse_order = reverse_order_raw_text in ('1', 'true', 'yes', 'y', 'on')
    except Exception:
        parsed_cli_args.reverse_order = True
    return parsed_cli_args

def resolve_delete_frames_behavior(animation_file_type, delete_frames_mode='auto'):
    normalized_delete_frames_mode = str(delete_frames_mode or 'auto').lower().strip()
    if normalized_delete_frames_mode == 'yes':
        return True
    if normalized_delete_frames_mode == 'no':
        return False
    return str(animation_file_type).lower() == "webp"

#endregion

#region FRAMES
def extract_visible_layers(psd_layer, visible_layer_list):
    if psd_layer.is_visible():
        if psd_layer.is_group():
            for child_psd_layer in psd_layer:
                extract_visible_layers(child_psd_layer, visible_layer_list)
        else:
            visible_layer_list.append(psd_layer)

def images_are_similar(first_image_data, second_image_data, similarity_threshold=1):
    if first_image_data.size != second_image_data.size:
        return False
    first_image_array = np.asarray(first_image_data.convert("RGB"), dtype=np.int32)
    second_image_array = np.asarray(second_image_data.convert("RGB"), dtype=np.int32)
    mean_squared_error_value = float(np.mean((first_image_array - second_image_array) ** 2))
    return mean_squared_error_value < similarity_threshold

def unique_images_only(timelapse_frame_image_paths, similarity_threshold=1):
    unique_frame_image_paths = []
    previous_image_data = None
    for frame_image_path in timelapse_frame_image_paths:
        with Image.open(frame_image_path).convert('RGB') as current_frame_image:
            if previous_image_data is None or not images_are_similar(previous_image_data, current_frame_image, similarity_threshold):
                unique_frame_image_paths.append(frame_image_path)
            previous_image_data = current_frame_image.copy()
    return unique_frame_image_paths

def compute_frame_difference_score(frame_a, frame_b):
    try:
        if frame_a is None or frame_b is None:
            return 1.0
        if frame_a.shape != frame_b.shape:
            return 1.0
        first_frame_array = frame_a.astype(np.int16)
        second_frame_array = frame_b.astype(np.int16)
        frame_difference_ratio = np.mean(np.abs(first_frame_array - second_frame_array)) / 255.0
        return float(frame_difference_ratio)
    except Exception:
        return 1.0

def apply_similarity_interpolation(
    animation_frames,
    enabled=True,
    max_extra_frames=5,
    min_diff=0.01,
    max_diff=0.08,
):
    if not enabled:
        return animation_frames
    if animation_frames is None or len(animation_frames) < 2:
        return animation_frames
    if max_extra_frames is None or int(max_extra_frames) <= 0:
        return animation_frames

    min_difference_threshold = float(min_diff) if min_diff is not None else 0.0
    max_difference_threshold = float(max_diff) if max_diff is not None else min_difference_threshold
    if max_difference_threshold <= min_difference_threshold:
        max_difference_threshold = min_difference_threshold + 1e-6

    interpolated_frames = []
    max_extra_frame_count = int(max_extra_frames)
    for frame_pair_index in range(len(animation_frames) - 1):
        current_frame_array = animation_frames[frame_pair_index]
        next_frame_array = animation_frames[frame_pair_index + 1]
        interpolated_frames.append(current_frame_array)

        frame_difference_score = compute_frame_difference_score(current_frame_array, next_frame_array)
        interpolation_blend_ratio = (frame_difference_score - min_difference_threshold) / (max_difference_threshold - min_difference_threshold)
        interpolation_blend_ratio = max(0.0, min(1.0, interpolation_blend_ratio))
        interpolation_step_count = int(round(interpolation_blend_ratio * max_extra_frame_count))
        if interpolation_step_count <= 0:
            continue

        current_frame_float = current_frame_array.astype(np.float32)
        next_frame_float = next_frame_array.astype(np.float32)
        for interpolation_step_index in range(1, interpolation_step_count + 1):
            blend_alpha_ratio = interpolation_step_index / (interpolation_step_count + 1)
            blended_frame_array = (1.0 - blend_alpha_ratio) * current_frame_float + blend_alpha_ratio * next_frame_float
            interpolated_frames.append(np.clip(blended_frame_array, 0, 255).astype(np.uint8))

    interpolated_frames.append(animation_frames[-1])
    return interpolated_frames

#endregion

#region ANIM
def make_animation(
    frames_input_folder,
    animation_output_base_name,
    animation_file_extension,
    loop_backward,
    reverse_order=False,
    delete_frames=False,
    resize=False,
    max_size=1000,
    start_hold=None,
    end_hold=None,
    gif_fps=None,
    webm_fps=None,
    auto_longer_end=False,
    end_factor=1.5,
    enable_similarity_interpolation=True,
    interp_max_extra_frames=5,
    interp_min_diff=0.01,
    interp_max_diff=0.08,
):
    frames_input_folder = Path(frames_input_folder)  # Ensure frames_input_folder is a Path object
    timelapse_frame_image_paths = sorted(glob.glob(str(frames_input_folder / "psdtemp_*.png")))
    timelapse_frame_image_paths += sorted(glob.glob(str(frames_input_folder / "psdtemp_?????.png")))
    timelapse_frame_image_paths = sorted(list(set(timelapse_frame_image_paths)))
    if reverse_order:
        timelapse_frame_image_paths = list(reversed(timelapse_frame_image_paths))
    if not timelapse_frame_image_paths:
        print(f"[ERROR] No PNG frames found in {frames_input_folder}. Aborting animation.")
        return
    # If only one image, skip unique filtering
    if len(timelapse_frame_image_paths) == 1:
        unique_frame_image_paths = timelapse_frame_image_paths
    else:
        unique_frame_image_paths = unique_images_only(timelapse_frame_image_paths)
    # Optionally resize frames
    def resize_frame_np(frame_numpy_array, max_size):
        frame_pil_image = Image.fromarray(frame_numpy_array)
        frame_width_px, frame_height_px = frame_pil_image.size
        if max(frame_width_px, frame_height_px) > max_size:
            if frame_width_px >= frame_height_px:
                resized_width_px, resized_height_px = max_size, int(frame_height_px * max_size / frame_width_px)
            else:
                resized_width_px, resized_height_px = int(frame_width_px * max_size / frame_height_px), max_size
            frame_pil_image = frame_pil_image.resize((resized_width_px, resized_height_px), Image.LANCZOS)
        return np.array(frame_pil_image)
    animation_frame_arrays = [np.array(Image.open(frame_image_path).convert("RGB")) for frame_image_path in unique_frame_image_paths]
    if resize:
        animation_frame_arrays = [resize_frame_np(frame_numpy_array, max_size) for frame_numpy_array in animation_frame_arrays]
    if not animation_frame_arrays:
        print(f"[ERROR] No valid PNG frames found in {frames_input_folder}. Aborting animation.")
        return

    webp_animation_frames = animation_frame_arrays
    if animation_file_extension == "webp":
        webp_animation_frames = apply_similarity_interpolation(
            animation_frame_arrays,
            enabled=enable_similarity_interpolation,
            max_extra_frames=interp_max_extra_frames,
            min_diff=interp_min_diff,
            max_diff=interp_max_diff,
        )
    animation_output_path = str(frames_input_folder / f"{animation_output_base_name}.{animation_file_extension}")
    # Resolve timing parameters with fallbacks to module-level defaults
    resolved_start_hold = TIMELAPSE_FIRST_FRAME_HOLD_TIME if start_hold is None else int(max(0, start_hold))
    resolved_end_hold = TIMELAPSE_LAST_FRAME_HOLD_TIME if end_hold is None else int(max(0, end_hold))
    if auto_longer_end and resolved_end_hold <= resolved_start_hold:
        resolved_end_hold = int(max(resolved_end_hold, round(resolved_start_hold * end_factor)))
    resolved_gif_fps = TIMELAPSE_GIF_SPEED if gif_fps is None else max(1, int(gif_fps))
    resolved_webm_fps = TIMELAPSE_WEBM_FRAME_RATE if webm_fps is None else max(1, int(webm_fps))

    if animation_file_extension == "webp":
        # Special handling for webp: duplicate first and last frames for hold duration
        animation_frames_per_second = resolved_webm_fps
        pil_animation_frames = []
        webp_frame_durations_ms = []
        # Hold first frame
        for _ in range(resolved_start_hold):
            pil_animation_frames.append(Image.fromarray(webp_animation_frames[0]))
            webp_frame_durations_ms.append(int(250.0/animation_frames_per_second))
        # Middle frames
        for animation_frame_array in webp_animation_frames:
            pil_animation_frames.append(Image.fromarray(animation_frame_array))
            webp_frame_durations_ms.append(int(250.0/animation_frames_per_second))
        # Hold last frame
        for _ in range(resolved_end_hold):
            pil_animation_frames.append(Image.fromarray(webp_animation_frames[-1]))
            webp_frame_durations_ms.append(int(250.0/animation_frames_per_second))
        if loop_backward:
            # Add ping-pong effect (excluding last frame to avoid double hold)
            for animation_frame_array in webp_animation_frames[-2:0:-1]:
                pil_animation_frames.append(Image.fromarray(animation_frame_array))
                webp_frame_durations_ms.append(int(250.0/animation_frames_per_second))
        pil_animation_frames[0].save(
            animation_output_path,
            save_all=True,
            append_images=pil_animation_frames[1:],
            duration=webp_frame_durations_ms,
            loop=0,
            format="WEBP",
            quality=90,
            method=6
        )
    else:
        # Build padded frames for all formats (start/end hold)
        padded_animation_frames = [animation_frame_arrays[0]] * resolved_start_hold
        padded_animation_frames += animation_frame_arrays
        padded_animation_frames += [animation_frame_arrays[-1]] * resolved_end_hold
        if loop_backward:
            padded_animation_frames += padded_animation_frames[-2:0:-1]
        animation_frames_per_second = resolved_webm_fps if animation_file_extension == 'webm' else resolved_gif_fps
        image_sequence_clip = ImageSequenceClip(padded_animation_frames, fps=animation_frames_per_second)
        webm_bitrate = None
        webm_quality_preset = "high"
        if animation_file_extension == 'webm':
            if webm_quality_preset == "high":
                webm_bitrate = '5000k'
            elif webm_quality_preset == "medium":
                webm_bitrate = '3000k'
            elif webm_quality_preset == "low":
                webm_bitrate = '1000k'
        webm_codec_name = "libvpx"  # Google's VP8 codec for .webm output
        webm_crf_value = 10          # High-quality constant rate factor
        if animation_file_extension == "gif":
            image_sequence_clip.write_gif(animation_output_path, fps=resolved_gif_fps)
        elif animation_file_extension == "webm":
            image_sequence_clip.write_videofile(
                animation_output_path,
                codec=webm_codec_name,
                ffmpeg_params=["-crf", str(webm_crf_value)],
                bitrate=webm_bitrate,
                fps=animation_frames_per_second
            )
    print(f"Animation saved as {animation_output_path}")
    if delete_frames:
        for frame_image_path in timelapse_frame_image_paths:
            os.remove(frame_image_path)

#endregion

#region PSD
def should_process_psd_file(psd_source_file_path, animation_output_file_path):
    # Skip files within "backup" folders
    if "backup" in psd_source_file_path.parts:
        return False
    # Skip if the file name starts with 'PSDTEMP_'
    if psd_source_file_path.stem.startswith("PSDTEMP_"):
        return False
    # Get date modified of PSD file
    psd_modified_timestamp = os.path.getmtime(psd_source_file_path)
    # Check if the animation file exists and get its date modified
    if animation_output_file_path.exists():
        animation_modified_timestamp = os.path.getmtime(animation_output_file_path)
    else:
        animation_modified_timestamp = 0  # If file does not exist, force processing
    # Only process if PSD file is newer than the existing WEBM/GIF
    return psd_modified_timestamp > animation_modified_timestamp

#endregion

#region PSPROC
def _iter_photoshop_processes():
    try:
        for photoshop_process in psutil.process_iter(['name']):
            try:
                process_name = (photoshop_process.info.get('name') or '').lower()
                if process_name == 'photoshop.exe':
                    yield photoshop_process
            except Exception:
                continue
    except Exception:
        return

def _kill_photoshop_processes(timelapse_log_callback=None, photoshop_timeout_seconds=10.0):
    photoshop_processes = list(_iter_photoshop_processes())
    if not photoshop_processes:
        return

    for photoshop_process in photoshop_processes:
        try:
            photoshop_process.terminate()
        except Exception:
            pass

    termination_deadline = time.time() + float(photoshop_timeout_seconds)
    while time.time() < termination_deadline:
        any_process_running = False
        for photoshop_process in photoshop_processes:
            try:
                if photoshop_process.is_running():
                    any_process_running = True
                    break
            except Exception:
                continue
        if not any_process_running:
            return
        time.sleep(0.2)

    for photoshop_process in photoshop_processes:
        try:
            if photoshop_process.is_running():
                photoshop_process.kill()
        except Exception:
            pass

def _quit_photoshop_com(photoshop_app, photoshop_timeout_seconds=10.0):
    if photoshop_app is None:
        return
    try:
        photoshop_app.Quit()
    except Exception:
        return

    quit_deadline = time.time() + float(photoshop_timeout_seconds)
    while time.time() < quit_deadline:
        if not any(True for _ in _iter_photoshop_processes()):
            return
        time.sleep(0.2)

def _restart_photoshop_com(timelapse_log_callback=None, restart_wait_seconds=2.0):
    try:
        try:
            photoshop_app = win32com.client.GetActiveObject("Photoshop.Application")
        except Exception:
            photoshop_app = None
        _quit_photoshop_com(photoshop_app)
    except Exception:
        pass

    _kill_photoshop_processes(timelapse_log_callback=timelapse_log_callback)
    time.sleep(max(0.0, float(restart_wait_seconds)))

    photoshop_app = win32com.client.Dispatch("Photoshop.Application")
    try:
        photoshop_app.Visible = True
    except Exception:
        pass
    time.sleep(max(0.0, float(restart_wait_seconds)))
    return photoshop_app

def _ensure_photoshop_closed(timelapse_log_callback=None):
    try:
        try:
            photoshop_app = win32com.client.GetActiveObject("Photoshop.Application")
        except Exception:
            photoshop_app = None
        _quit_photoshop_com(photoshop_app)
    except Exception:
        pass

    try:
        _kill_photoshop_processes(timelapse_log_callback=timelapse_log_callback)
    except Exception:
        pass

#endregion

#region RESIZE
def resize_psd_via_photoshop(source_psd_path, maximum_dimension, timelapse_log_callback=None):
    for resize_attempt_index in range(2):
        try:
            resized_psd_filename = f"PSDTEMP_{os.path.basename(source_psd_path)}"
            print("resized_psd_filename " + resized_psd_filename)
            resized_psd_path = os.path.join(os.path.dirname(source_psd_path), resized_psd_filename)
            print("resized_psd_path " + resized_psd_path)
            if timelapse_log_callback:
                timelapse_log_callback(f"[COM] Attempting to open Photoshop and resize {source_psd_path}")
            with Session(auto_close=False) as photoshop_session:
                photoshop_document = photoshop_session.app.open(source_psd_path)
                psd_width_px = photoshop_document.width
                psd_height_px = photoshop_document.height
                psd_aspect_ratio = psd_width_px / psd_height_px
                if timelapse_log_callback:
                    timelapse_log_callback(f"Opened PSD: {source_psd_path} (width={psd_width_px}, height={psd_height_px})")
                if psd_width_px > psd_height_px:
                    resized_width = maximum_dimension
                    resized_height = maximum_dimension / psd_aspect_ratio
                else:
                    resized_height = maximum_dimension
                    resized_width = maximum_dimension * psd_aspect_ratio
                print(f"Calculated new dimensions: {resized_width}x{resized_height}")
                new_width_int = int(resized_width)
                new_height_int = int(resized_height)
                photoshop_document.ResizeImage(new_width_int, new_height_int)
                print("Resized image within Photoshop.")
                photoshop_save_options = photoshop_session.PhotoshopSaveOptions()
                photoshop_document.SaveAs(resized_psd_path, photoshop_save_options)
                print(f"Attempting to save resized PSD to: {resized_psd_path}")
                photoshop_document.Close()
                print("Closed Photoshop document.")
                if not os.path.exists(resized_psd_path):
                    print(f"ERROR: Resized PSD file not found at expected location: {resized_psd_path}")
                    if timelapse_log_callback:
                        timelapse_log_callback(f"[ERROR] Resized PSD file not found at expected location: {resized_psd_path}")
                    return None
                print(f"Resized PSD file saved successfully at: {resized_psd_path}")
                return resized_psd_path
        except Exception as resize_exception:
            resize_error_message = f"An error occurred while resizing the PSD: {resize_exception}\n"
            resize_error_message += traceback.format_exc()
            if timelapse_log_callback:
                timelapse_log_callback(resize_error_message)
            print(resize_error_message)
            if resize_attempt_index == 0:
                try:
                    if timelapse_log_callback:
                        timelapse_log_callback("[WARN] Resize failed. Restarting Photoshop and retrying once.")
                    _kill_photoshop_processes(timelapse_log_callback=timelapse_log_callback)
                    time.sleep(2)
                except Exception:
                    pass
                continue
            break

    try:
        com_diagnostic_message = "win32com.client module loaded.\n"
        try:
            active_photoshop_app = GetActiveObject('Photoshop.Application')
            com_diagnostic_message += f"GetActiveObject found Photoshop.Application: version={getattr(active_photoshop_app, 'Version', 'unknown')}, exe={getattr(active_photoshop_app, 'Path', 'unknown')}\n"
        except Exception as com_lookup_exception:
            com_diagnostic_message += f"GetActiveObject failed: {com_lookup_exception}\n"
        if timelapse_log_callback:
            timelapse_log_callback(com_diagnostic_message)
        print(com_diagnostic_message)
    except Exception as com_diagnostic_exception:
        com_diagnostic_failure_message = f"win32com diagnostics failed: {com_diagnostic_exception}\n"
        if timelapse_log_callback:
            timelapse_log_callback(com_diagnostic_failure_message)
        print(com_diagnostic_failure_message)
    return None

#endregion

#region JSX
def export_layers_with_photoshop_jsx(source_psd_path, jsx_path, frames_output_dir, timelapse_log_callback=print, close_photoshop_after=False):
    """
    Use Photoshop and the provided JSX script to export PSD layers.
    Args:
        source_psd_path: Path to the PSD file or directory
        jsx_path: Path to the JSX script (should be absolute)
        frames_output_dir: Directory to output exported layers
        timelapse_log_callback: Optional logger
    """
    com_initialized = False
    try:
        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
        com_initialized = True
    except Exception:
        try:
            pythoncom.CoInitialize()
            com_initialized = True
        except Exception:
            com_initialized = False
    source_psd_path = Path(source_psd_path)
    frames_output_dir = Path(frames_output_dir)
    if jsx_path:
        jsx_script_path = os.path.abspath(str(jsx_path))
    else:
        jsx_script_path = os.path.abspath(os.path.join(os.path.dirname(__file__), TIMELAPSE_PHOTOSHOP_EXPORT_JSX))

    if not os.path.exists(jsx_script_path):
        raise FileNotFoundError(f"Photoshop JSX export script not found: {jsx_script_path}")

    timelapse_log_callback(f"[Photoshop JSX Export][DEBUG] JSX path resolved to: {jsx_script_path}")
    timelapse_log_callback(f"[Photoshop JSX Export][DEBUG] Output dir: {Path(frames_output_dir).resolve()}")

    frames_output_dir.mkdir(parents=True, exist_ok=True)
    # If source_psd_path is a directory, find the first PSD file inside
    if source_psd_path.is_dir():
        timelapse_log_callback(f"[Photoshop JSX Export][DEBUG] Input is a directory. Searching for PSD file in {source_psd_path}")
        psd_file_candidates = list(source_psd_path.glob('*.psd'))
        if not psd_file_candidates:
            timelapse_log_callback(f"[Photoshop JSX Export][ERROR] No PSD file found in directory: {source_psd_path}")
            if com_initialized:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass
            return 0
        psd_source_file = psd_file_candidates[0]
        timelapse_log_callback(f"[Photoshop JSX Export] Using PSD file: {psd_source_file}")
    else:
        psd_source_file = source_psd_path
        timelapse_log_callback(f"[Photoshop JSX Export] Using PSD file: {psd_source_file}")
    try:
        timelapse_log_callback(f"[Photoshop JSX Export] Starting export for {psd_source_file} using {jsx_script_path}")
        for export_attempt_index in range(2):
            photoshop_app = None
            photoshop_document = None
            export_succeeded = False
            try:
                try:
                    photoshop_app = win32com.client.GetActiveObject("Photoshop.Application")
                except Exception:
                    photoshop_app = win32com.client.Dispatch("Photoshop.Application")
                try:
                    photoshop_app.Visible = True
                except Exception:
                    pass
                timelapse_log_callback("[Photoshop JSX Export] Waiting for Photoshop to load...")
                time.sleep(3)
                timelapse_log_callback(f"[Photoshop JSX Export] Opening PSD in Photoshop: {psd_source_file}")

                photoshop_document = photoshop_app.Open(str(psd_source_file))
                timelapse_log_callback("[Photoshop JSX Export] PSD opened successfully.")
                timelapse_log_callback("[Photoshop JSX Export] Waiting for PSD to finish loading...")
                time.sleep(2)

                timelapse_log_callback(f"[Photoshop JSX Export] Running JSX: {jsx_script_path}")

                def _to_js_string_value(jsx_path_input):
                    return str(Path(jsx_path_input).resolve()).replace('\\\\', '/').replace('\\', '/').replace('"', '\\\"')

                output_dir_js_string = _to_js_string_value(frames_output_dir)
                jsx_script_js_string = _to_js_string_value(jsx_script_path)
                jsx_wrapper_script = (
                    "var __timelapse_out=\"" + output_dir_js_string + "\";"
                    "var __timelapse_prefix=\"psdtemp_\";"
                    "var __timelapse_digits=5;"
                    "$.evalFile(\"" + jsx_script_js_string + "\");"
                )
                photoshop_app.DoJavaScript(jsx_wrapper_script)
                timelapse_log_callback("[Photoshop JSX Export] Waiting for export to complete...")
                for export_wait_iteration in range(60):
                    if any(frames_output_dir.glob("psdtemp_*.png")) or any(frames_output_dir.glob("psdtemp_?????.png")):
                        break
                    time.sleep(1)
                exported_frame_paths = list(frames_output_dir.glob("psdtemp_*.png"))
                exported_frame_paths += list(frames_output_dir.glob("psdtemp_?????.png"))
                exported_frame_paths = list({str(exported_frame_path) for exported_frame_path in exported_frame_paths})
                if not exported_frame_paths:
                    timelapse_log_callback(f"[Photoshop JSX Export][ERROR] Export finished but no psdtemp_*.png frames were found in {frames_output_dir}")
                    return 0
                timelapse_log_callback(f"[Photoshop JSX Export] Export completed. Exported frames: {len(exported_frame_paths)}")
                export_succeeded = True
                return len(exported_frame_paths)
            except Exception as export_exception:
                timelapse_log_callback(f"[Photoshop JSX Export][ERROR] Failed to open PSD or run JSX: {export_exception}")
                try:
                    timelapse_log_callback(traceback.format_exc())
                except Exception:
                    pass
                if export_attempt_index == 0:
                    try:
                        timelapse_log_callback("[WARN] Photoshop JSX export failed. Restarting Photoshop and retrying once.")
                        _restart_photoshop_com(timelapse_log_callback=timelapse_log_callback)
                    except Exception:
                        pass
                    continue
                return 0
            finally:
                if photoshop_document is not None:
                    try:
                        photoshop_document.Close(2)
                    except Exception:
                        try:
                            photoshop_document.Close()
                        except Exception:
                            pass
                if close_photoshop_after and export_succeeded and photoshop_app is not None:
                    try:
                        _ensure_photoshop_closed(timelapse_log_callback=timelapse_log_callback)
                    except Exception:
                        pass
    except Exception as export_exception:
        timelapse_log_callback(f"[Photoshop JSX Export][ERROR] Unexpected error: {export_exception}")
        try:
            timelapse_log_callback(traceback.format_exc())
        except Exception:
            pass
    finally:
        if com_initialized:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
    return 0

#endregion

#region BATCH
def process_psd_files(input_maximum_dimension, input_make_webm, input_make_gif, input_loop_backward, input_reverse_order, input_export_layered, psd_input_path, timelapse_progress_callback=None, timelapse_log_callback=None, jsx_path=None, delete_frames_mode='auto', keep_temp_psd=False):
    # Modularized to accept psd_input_path and callbacks for GUI/CLI
    psd_file_paths = [psd_file_candidate for psd_file_candidate in Path(psd_input_path).rglob("*.psd") if "backup" not in psd_file_candidate.parts] if Path(psd_input_path).is_dir() else [Path(psd_input_path)]
    total_psd_file_count = len(psd_file_paths)
    if timelapse_log_callback:
        timelapse_log_callback(f"Found {total_psd_file_count} PSD files to process.")
    for psd_file_index, psd_source_file_path in enumerate(psd_file_paths):
        try:
            if timelapse_log_callback:
                timelapse_log_callback(f"Processing {psd_source_file_path.name}")
            if timelapse_progress_callback:
                timelapse_progress_callback(psd_file_index, total_psd_file_count)
            # Debug: show all args
            if timelapse_log_callback:
                timelapse_log_callback(f"Args: max_dim={input_maximum_dimension}, webm={input_make_webm}, gif={input_make_gif}, loop={input_loop_backward}, layered={input_export_layered}")
            animation_file_type = "webm" if input_make_webm else "gif"
            timelapse_output_path = psd_source_file_path.parent / f"{psd_source_file_path.stem}_timelapse.{animation_file_type}"
            if should_process_psd_file(psd_source_file_path, timelapse_output_path):
                print(f"Processing PSD file: {psd_source_file_path}")
                resized_psd_path = resize_psd_via_photoshop(str(psd_source_file_path), input_maximum_dimension, timelapse_log_callback=timelapse_log_callback)
                if not resized_psd_path or not os.path.exists(resized_psd_path):
                    print(f"[ERROR] Could not resize {psd_source_file_path}. Skipping this file. (Check if Photoshop is installed and accessible)")
                    if timelapse_log_callback:
                        timelapse_log_callback(f"[ERROR] Could not resize {psd_source_file_path}. Skipping this file. (Check if Photoshop is installed and accessible)")
                    continue
                print(f"Resized PSD file saved at: {resized_psd_path}")
                time.sleep(2)  # Wait for the file save
                if input_export_layered:
                    resolved_jsx_path = Path(jsx_path).resolve() if jsx_path else (Path(__file__).resolve().parent / TIMELAPSE_PHOTOSHOP_EXPORT_JSX)
                    if timelapse_log_callback:
                        timelapse_log_callback(f"[INFO] Using JSX script: {resolved_jsx_path}")
                    exported_count = export_layers_with_photoshop_jsx(
                        source_psd_path=resized_psd_path,
                        jsx_path=resolved_jsx_path,
                        frames_output_dir=psd_source_file_path.parent,
                        timelapse_log_callback=timelapse_log_callback or print,
                        close_photoshop_after=True,
                    )
                    if exported_count and int(exported_count) > 0:
                        _ensure_photoshop_closed(timelapse_log_callback=timelapse_log_callback)
                        if not keep_temp_psd:
                            temp_psd_removed = False
                            for _ in range(40):
                                try:
                                    if not os.path.exists(resized_psd_path):
                                        temp_psd_removed = True
                                        break
                                    os.remove(resized_psd_path)
                                    temp_psd_removed = True
                                    break
                                except Exception:
                                    time.sleep(0.25)
                            if not temp_psd_removed and timelapse_log_callback:
                                timelapse_log_callback(f"[WARN] Could not delete temp PSD: {resized_psd_path}")
                            print("Layer images exported and temporary PSD file removed.")
                        else:
                            print(f"Layer images exported and temporary PSD file kept: {resized_psd_path}")
                    else:
                        export_error_message = f"[ERROR] Photoshop JSX export did not produce any frames for {psd_source_file_path}. Temp PSD kept at: {resized_psd_path}"
                        if timelapse_log_callback:
                            timelapse_log_callback(export_error_message)
                        print(export_error_message)
                        continue
                if input_make_gif or input_make_webm:
                    delete_frames_enabled = resolve_delete_frames_behavior(animation_file_type, delete_frames_mode=delete_frames_mode)
                    process_frames_to_video(
                        psd_source_file_path.parent,
                        f"{psd_source_file_path.stem}_timelapse",
                        animation_file_type=animation_file_type,
                        loop_backward=input_loop_backward,
                        timelapse_log_callback=timelapse_log_callback,
                        reverse_order=bool(input_reverse_order),
                        delete_frames=delete_frames_enabled,
                        resize=False,
                        max_size=input_maximum_dimension,
                    )
                    print(f"Animation created for file: {psd_source_file_path.name}")
            else:
                print(f"Skipping {psd_source_file_path} (up to date or in backup folder)")
        except Exception as psd_processing_exception:
            if timelapse_log_callback:
                timelapse_log_callback(f"Error: {psd_processing_exception}")
            print(f"An error occurred while processing {psd_source_file_path.name}: {psd_processing_exception}")
            continue
    if timelapse_progress_callback:
        timelapse_progress_callback(total_psd_file_count, total_psd_file_count)
    if timelapse_log_callback:
        timelapse_log_callback("All files processed.")

#endregion

#region CONV
def process_frames_to_video(
    frames_input_folder,
    output_name,
    animation_file_type="webm",
    loop_backward=False,
    timelapse_log_callback=None,
    reverse_order=False,
    delete_frames=False,
    resize=False,
    max_size=1000,
    start_hold=None,
    end_hold=None,
    gif_fps=None,
    webm_fps=None,
    auto_longer_end=False,
    end_factor=1.5,
    enable_similarity_interpolation=True,
    interp_max_extra_frames=5,
    interp_min_diff=0.01,
    interp_max_diff=0.08,
):
    """
    Recursively search for exported PNG frames (psdtemp_*.png) in frames_input_folder and subfolders, and process each set into a video/gif/webp.
    The output will be saved in the same folder as the PNG frames, with the given output_name and animation_file_type.
    Args:
        frames_input_folder: Folder containing exported PNG frames (e.g., psdtemp_*.png)
        output_name: Name of the output file (without extension)
        animation_file_type: 'webm', 'gif', or 'webp'
        loop_backward: Whether to ping-pong the animation
        timelapse_log_callback: Optional logging callback
        reverse_order: Whether to reverse the order of the frames
        delete_frames: Whether to delete the frames after processing
        resize: Whether to resize the frames
        max_size: Maximum size for resizing
    """
    frames_input_folder = str(frames_input_folder)
    found_any_frame_folder = False
    for walk_dir_path, walk_subdir_names, walk_file_names in os.walk(frames_input_folder):
        png_frame_paths = sorted(glob.glob(str(Path(walk_dir_path) / "psdtemp_*.png")))
        png_frame_paths += sorted(glob.glob(str(Path(walk_dir_path) / "psdtemp_?????.png")))
        png_frame_paths = sorted(list(set(png_frame_paths)))
        if png_frame_paths:
            found_any_frame_folder = True
            if reverse_order:
                png_frame_paths = list(reversed(png_frame_paths))
            animation_output_path = Path(walk_dir_path) / f"{output_name}.{animation_file_type}"
            if timelapse_log_callback:
                timelapse_log_callback(f"[INFO] Found {len(png_frame_paths)} PNG frames in {walk_dir_path}. Creating {animation_output_path.name} (reverse={reverse_order})...")
            else:
                print(f"[INFO] Found {len(png_frame_paths)} PNG frames in {walk_dir_path}. Creating {animation_output_path.name} (reverse={reverse_order})...")
            make_animation(
                Path(walk_dir_path),
                animation_output_path.stem,
                animation_file_type,
                loop_backward,
                reverse_order=reverse_order,
                delete_frames=delete_frames,
                resize=resize,
                max_size=max_size,
                start_hold=start_hold,
                end_hold=end_hold,
                gif_fps=gif_fps,
                webm_fps=webm_fps,
                auto_longer_end=auto_longer_end,
                end_factor=end_factor,
                enable_similarity_interpolation=enable_similarity_interpolation,
                interp_max_extra_frames=interp_max_extra_frames,
                interp_min_diff=interp_min_diff,
                interp_max_diff=interp_max_diff,
            )
            animation_complete_message = f"[INFO] Animation processing complete: {animation_output_path}"
            if timelapse_log_callback:
                timelapse_log_callback(animation_complete_message)
            print(animation_complete_message)
    if not found_any_frame_folder:
        no_frames_error_message = f"[ERROR] No PNG frames found recursively in {frames_input_folder}. Nothing to convert to {animation_file_type.upper()}."
        if timelapse_log_callback:
            timelapse_log_callback(no_frames_error_message)
        else:
            print(no_frames_error_message)

#endregion

#region LAYERS
def export_layered_images_only(psd_input_path, max_dimension=1000, timelapse_log_callback=None, jsx_path=None):
    """
    Only export layered images from PSDs, skipping animation/video phase.
    Args:
        psd_input_path: PSD file or folder
        max_dimension: Resize max dimension (if needed)
        timelapse_log_callback: Optional logging callback
    """
    if timelapse_log_callback is None:
        timelapse_log_callback = print
    psd_file_paths = [psd_file_candidate for psd_file_candidate in Path(psd_input_path).rglob("*.psd") if "backup" not in psd_file_candidate.parts] if Path(psd_input_path).is_dir() else [Path(psd_input_path)]
    for psd_source_file_path in psd_file_paths:
        print(f"Exporting layered images for {psd_source_file_path}")
        if timelapse_log_callback:
            timelapse_log_callback(f"[INFO] Exporting frames via Photoshop JSX for {psd_source_file_path}")
        resolved_jsx_path = Path(jsx_path).resolve() if jsx_path else (Path(__file__).resolve().parent / TIMELAPSE_PHOTOSHOP_EXPORT_JSX)
        if timelapse_log_callback:
            timelapse_log_callback(f"[INFO] Using JSX script: {resolved_jsx_path}")
        exported_count = export_layers_with_photoshop_jsx(
            source_psd_path=psd_source_file_path,
            jsx_path=resolved_jsx_path,
            frames_output_dir=psd_source_file_path.parent,
            timelapse_log_callback=timelapse_log_callback,
            close_photoshop_after=True,
        )
        if timelapse_log_callback:
            if exported_count and int(exported_count) > 0:
                timelapse_log_callback(f"Layer images exported for {psd_source_file_path}")
            else:
                timelapse_log_callback(f"[ERROR] No frames exported for {psd_source_file_path}")

#endregion

#region GUI
def run_gui():
    timelapse_gui_root = tk.Tk()
    timelapse_gui_root.title("PSD to Timelapse Anim")
    timelapse_gui_root.geometry("760x520")
    # Style
    gui_background_color = "#23272e"; gui_foreground_color = "#f0f0f0"; gui_button_background = "#2c313c"; gui_button_foreground = gui_foreground_color
    timelapse_gui_root.configure(bg=gui_background_color)

    # Folder path
    tk.Label(timelapse_gui_root, text="PSD Folder or File:", bg=gui_background_color, fg=gui_foreground_color).grid(row=0, column=0, padx=5, pady=5, sticky="w")
    psd_input_path_var = tk.StringVar()
    tk.Entry(timelapse_gui_root, textvariable=psd_input_path_var, width=50, bg=gui_background_color, fg=gui_foreground_color, insertbackground=gui_foreground_color).grid(row=0, column=1, padx=5, pady=5)
    def browse():
        selected_folder_path = filedialog.askdirectory()
        if selected_folder_path:
            psd_input_path_var.set(selected_folder_path)
    tk.Button(timelapse_gui_root, text="Browse", command=browse, bg=gui_button_background, fg=gui_button_foreground).grid(row=0, column=2, padx=5, pady=5)

    # Args options
    max_size_var = tk.IntVar(value=1000)
    resize_var = tk.BooleanVar(value=True)
    export_layered_var = tk.BooleanVar(value=True)
    make_gif_var = tk.BooleanVar(value=False)
    make_webm_var = tk.BooleanVar(value=False)
    make_webp_var = tk.BooleanVar(value=True)
    loop_backward_var = tk.BooleanVar(value=False)
    reverse_order_var = tk.BooleanVar(value=True)
    delete_frames_var = tk.BooleanVar(value=False)
    use_photoshop_jsx_var = tk.BooleanVar(value=True)

    # Timing controls
    start_hold_var = tk.IntVar(value=TIMELAPSE_FIRST_FRAME_HOLD_TIME)
    end_hold_var = tk.IntVar(value=TIMELAPSE_LAST_FRAME_HOLD_TIME)
    gif_fps_var = tk.IntVar(value=TIMELAPSE_GIF_SPEED)
    webm_fps_var = tk.IntVar(value=TIMELAPSE_WEBM_FRAME_RATE)
    auto_longer_end_var = tk.BooleanVar(value=True)
    end_factor_var = tk.DoubleVar(value=1.5)

    interp_enabled_var = tk.BooleanVar(value=True)
    interp_max_extra_var = tk.IntVar(value=5)
    interp_min_diff_var = tk.DoubleVar(value=0.01)
    interp_max_diff_var = tk.DoubleVar(value=0.08)

    # --- UI Layout ---
    # Row 1: Export Layered | Resize | Max Size label | Max Size input
    tk.Checkbutton(timelapse_gui_root, text="Export Layered", variable=export_layered_var, bg=gui_background_color, fg=gui_foreground_color, selectcolor=gui_background_color).grid(row=1, column=0, sticky="w")
    tk.Checkbutton(timelapse_gui_root, text="Resize", variable=resize_var, bg=gui_background_color, fg=gui_foreground_color, selectcolor=gui_background_color).grid(row=1, column=1, sticky="w")
    tk.Label(timelapse_gui_root, text="Max Size:", bg=gui_background_color, fg=gui_foreground_color).grid(row=1, column=2, padx=5, pady=5, sticky="e")
    tk.Entry(timelapse_gui_root, textvariable=max_size_var, width=8, bg=gui_background_color, fg=gui_foreground_color, insertbackground=gui_foreground_color).grid(row=1, column=3, sticky="w")

    # Row 2: Animation output checkboxes (WEBP, GIF, WEBM)
    tk.Checkbutton(timelapse_gui_root, text="Make WEBP", variable=make_webp_var, bg=gui_background_color, fg=gui_foreground_color, selectcolor=gui_background_color).grid(row=2, column=0, sticky="w")
    tk.Checkbutton(timelapse_gui_root, text="Make GIF", variable=make_gif_var, bg=gui_background_color, fg=gui_foreground_color, selectcolor=gui_background_color).grid(row=2, column=1, sticky="w")
    tk.Checkbutton(timelapse_gui_root, text="Make WEBM", variable=make_webm_var, bg=gui_background_color, fg=gui_foreground_color, selectcolor=gui_background_color).grid(row=2, column=2, sticky="w")

    # Row 3: Animated options (Reverse Order, Loop Backward, Delete Frames After)
    tk.Checkbutton(timelapse_gui_root, text="Reverse Order", variable=reverse_order_var, bg=gui_background_color, fg=gui_foreground_color, selectcolor=gui_background_color).grid(row=3, column=0, sticky="w")
    tk.Checkbutton(timelapse_gui_root, text="Loop Backward", variable=loop_backward_var, bg=gui_background_color, fg=gui_foreground_color, selectcolor=gui_background_color).grid(row=3, column=1, sticky="w")
    tk.Checkbutton(timelapse_gui_root, text="Delete Frames After", variable=delete_frames_var, bg=gui_background_color, fg=gui_foreground_color, selectcolor=gui_background_color).grid(row=3, column=2, sticky="w")

    # Row 4: Use Photoshop JSX export
    tk.Checkbutton(timelapse_gui_root, text="Use Photoshop JSX Export", variable=use_photoshop_jsx_var, bg=gui_background_color, fg=gui_foreground_color, selectcolor=gui_background_color).grid(row=4, column=0, sticky="w")
    tk.Checkbutton(timelapse_gui_root, text="Similarity Interpolation", variable=interp_enabled_var, bg=gui_background_color, fg=gui_foreground_color, selectcolor=gui_background_color).grid(row=4, column=1, sticky="w")
    tk.Label(timelapse_gui_root, text="Max Extra:", bg=gui_background_color, fg=gui_foreground_color).grid(row=4, column=2, padx=5, pady=5, sticky="e")
    tk.Entry(timelapse_gui_root, textvariable=interp_max_extra_var, width=8, bg=gui_background_color, fg=gui_foreground_color, insertbackground=gui_foreground_color).grid(row=4, column=3, sticky="w")

    # Row 5: Timing controls labels/entries
    tk.Label(timelapse_gui_root, text="Start Hold (frames):", bg=gui_background_color, fg=gui_foreground_color).grid(row=5, column=0, padx=5, pady=5, sticky="e")
    tk.Entry(timelapse_gui_root, textvariable=start_hold_var, width=8, bg=gui_background_color, fg=gui_foreground_color, insertbackground=gui_foreground_color).grid(row=5, column=1, sticky="w")
    tk.Label(timelapse_gui_root, text="End Hold (frames):", bg=gui_background_color, fg=gui_foreground_color).grid(row=5, column=2, padx=5, pady=5, sticky="e")
    tk.Entry(timelapse_gui_root, textvariable=end_hold_var, width=8, bg=gui_background_color, fg=gui_foreground_color, insertbackground=gui_foreground_color).grid(row=5, column=3, sticky="w")

    tk.Label(timelapse_gui_root, text="Interp Min Diff:", bg=gui_background_color, fg=gui_foreground_color).grid(row=5, column=4, padx=5, pady=5, sticky="e")
    tk.Entry(timelapse_gui_root, textvariable=interp_min_diff_var, width=8, bg=gui_background_color, fg=gui_foreground_color, insertbackground=gui_foreground_color).grid(row=5, column=5, sticky="w")

    tk.Label(timelapse_gui_root, text="GIF FPS:", bg=gui_background_color, fg=gui_foreground_color).grid(row=6, column=0, padx=5, pady=5, sticky="e")
    tk.Entry(timelapse_gui_root, textvariable=gif_fps_var, width=8, bg=gui_background_color, fg=gui_foreground_color, insertbackground=gui_foreground_color).grid(row=6, column=1, sticky="w")
    tk.Label(timelapse_gui_root, text="WEBM/WEBP FPS:", bg=gui_background_color, fg=gui_foreground_color).grid(row=6, column=2, padx=5, pady=5, sticky="e")
    tk.Entry(timelapse_gui_root, textvariable=webm_fps_var, width=8, bg=gui_background_color, fg=gui_foreground_color, insertbackground=gui_foreground_color).grid(row=6, column=3, sticky="w")

    tk.Label(timelapse_gui_root, text="Interp Max Diff:", bg=gui_background_color, fg=gui_foreground_color).grid(row=6, column=4, padx=5, pady=5, sticky="e")
    tk.Entry(timelapse_gui_root, textvariable=interp_max_diff_var, width=8, bg=gui_background_color, fg=gui_foreground_color, insertbackground=gui_foreground_color).grid(row=6, column=5, sticky="w")

    tk.Checkbutton(timelapse_gui_root, text="Auto longer End (>= Start x factor)", variable=auto_longer_end_var, bg=gui_background_color, fg=gui_foreground_color, selectcolor=gui_background_color).grid(row=7, column=0, columnspan=2, sticky="w")
    tk.Label(timelapse_gui_root, text="End Factor:", bg=gui_background_color, fg=gui_foreground_color).grid(row=7, column=2, padx=5, pady=5, sticky="e")
    tk.Entry(timelapse_gui_root, textvariable=end_factor_var, width=8, bg=gui_background_color, fg=gui_foreground_color, insertbackground=gui_foreground_color).grid(row=7, column=3, sticky="w")

    # Progress and log
    timelapse_progress_var = tk.DoubleVar()
    timelapse_progress_bar = tk.Scale(timelapse_gui_root, variable=timelapse_progress_var, from_=0, to=100, orient="horizontal", showvalue=False, length=400, bg=gui_background_color)
    timelapse_progress_bar.grid(row=8, column=0, columnspan=6, padx=5, pady=10)
    timelapse_log_text = tk.Text(timelapse_gui_root, height=10, bg="#181A1B", fg="#b0b0b0", wrap="word")
    timelapse_log_text.grid(row=9, column=0, columnspan=6, sticky="nsew", padx=5)
    timelapse_log_text.config(state="disabled")
    timelapse_gui_root.grid_rowconfigure(9, weight=1)
    timelapse_gui_root.grid_columnconfigure(1, weight=1)

    def append_log(gui_log_message_text):
        timelapse_log_text.config(state="normal")
        timelapse_log_text.insert("end", gui_log_message_text + "\n")
        timelapse_log_text.see("end")
        timelapse_log_text.config(state="disabled")

    def start():
        selected_input_path = psd_input_path_var.get()
        if not selected_input_path or not os.path.exists(selected_input_path):
            append_log("[ERROR] Please specify a valid PSD file or folder.")
            return
        # Detect if psdtemp_*.png frames exist (support both file and folder input)
        timelapse_input_path = selected_input_path
        input_is_file = os.path.isfile(timelapse_input_path)
        frames_folder_path = os.path.dirname(timelapse_input_path) if input_is_file else timelapse_input_path
        exported_frames_exist = bool(glob.glob(os.path.join(frames_folder_path, "psdtemp_*.png")))

        timelapse_base_name = None
        try:
            if input_is_file:
                timelapse_base_name = Path(timelapse_input_path).stem
            else:
                psd_file_candidates = list(Path(timelapse_input_path).glob("*.psd"))
                if len(psd_file_candidates) == 1:
                    timelapse_base_name = psd_file_candidates[0].stem
                else:
                    timelapse_base_name = Path(timelapse_input_path).name
        except Exception:
            timelapse_base_name = "timelapse"

        timelapse_output_name = f"{timelapse_base_name}_timelapse"
        export_layered = export_layered_var.get()
        make_webm = make_webm_var.get()
        make_gif = make_gif_var.get()
        make_webp = make_webp_var.get()
        loop_backward = loop_backward_var.get()
        reverse_order = reverse_order_var.get()
        delete_frames_enabled = delete_frames_var.get()
        resize = resize_var.get()
        max_size = max_size_var.get()
        use_photoshop_jsx = use_photoshop_jsx_var.get()
        # Collect timing values
        start_hold = start_hold_var.get()
        end_hold = end_hold_var.get()
        gif_fps = gif_fps_var.get()
        webm_fps = webm_fps_var.get()
        auto_longer_end = auto_longer_end_var.get()
        end_factor = float(end_factor_var.get()) if end_factor_var.get() else 1.5

        enable_similarity_interpolation = interp_enabled_var.get()
        interp_max_extra_frames = interp_max_extra_var.get()
        interp_min_diff = float(interp_min_diff_var.get()) if interp_min_diff_var.get() is not None else 0.01
        interp_max_diff = float(interp_max_diff_var.get()) if interp_max_diff_var.get() is not None else 0.08

        # Log all current UI states
        append_log("[UI] Start button pressed with the following settings:")
        append_log(f"[UI]   Path: {selected_input_path}")
        append_log(f"[UI]   Export Layered: {export_layered}")
        append_log(f"[UI]   Resize: {resize}")
        append_log(f"[UI]   Max Size: {max_size}")
        append_log(f"[UI]   Make WEBP: {make_webp}")
        append_log(f"[UI]   Make GIF: {make_gif}")
        append_log(f"[UI]   Make WEBM: {make_webm}")
        append_log(f"[UI]   Reverse Order: {reverse_order}")
        append_log(f"[UI]   Loop Backward: {loop_backward}")
        append_log(f"[UI]   Delete Frames After: {delete_frames_enabled}")
        append_log(f"[UI]   Use Photoshop JSX Export: {use_photoshop_jsx}")
        append_log(f"[UI]   Exported frames exist: {exported_frames_exist} (dir checked: {frames_folder_path})")
        append_log(f"[UI]   Start Hold: {start_hold} | End Hold: {end_hold} | Auto Longer End: {auto_longer_end} | End Factor: {end_factor}")
        append_log(f"[UI]   GIF FPS: {gif_fps} | WEBM/WEBP FPS: {webm_fps}")
        append_log(f"[UI]   Similarity Interpolation: {enable_similarity_interpolation} | Max Extra: {interp_max_extra_frames} | Min Diff: {interp_min_diff} | Max Diff: {interp_max_diff}")
        # Redirect stdout/stderr to GUI log
        sys.stdout = TkinterConsole(append_log)
        sys.stderr = TkinterConsole(append_log)
        # Disable UI
        for ui_child_widget in timelapse_gui_root.winfo_children():
            ui_child_widget.configure(state="disabled")
        # Run
        if (not export_layered):
            if exported_frames_exist and (make_webm or make_gif or make_webp):
                append_log(f"[INFO] Detected exported frames in {frames_folder_path}. Skipping Photoshop and processing frames directly.")
                requested_types = []
                if make_webm:
                    requested_types.append("webm")
                if make_gif:
                    requested_types.append("gif")
                if make_webp:
                    requested_types.append("webp")
                last_animation_file_type = requested_types[-1] if requested_types else None
                for animation_file_type in requested_types:
                    delete_frames_mode_value = 'yes' if bool(delete_frames_enabled) else 'auto'
                    should_delete_now = (animation_file_type == last_animation_file_type) and resolve_delete_frames_behavior(last_animation_file_type, delete_frames_mode=delete_frames_mode_value)
                    process_frames_to_video(frames_folder_path, timelapse_output_name, animation_file_type=animation_file_type, loop_backward=loop_backward, timelapse_log_callback=append_log, reverse_order=reverse_order, delete_frames=should_delete_now, resize=resize, max_size=max_size, start_hold=start_hold, end_hold=end_hold, gif_fps=gif_fps, webm_fps=webm_fps, auto_longer_end=auto_longer_end, end_factor=end_factor, enable_similarity_interpolation=enable_similarity_interpolation, interp_max_extra_frames=interp_max_extra_frames, interp_min_diff=interp_min_diff, interp_max_diff=interp_max_diff)
            else:
                append_log("[ERROR] No exported frames found (psdtemp_*.png) in the selected folder. Please export frames first or enable 'Export Layered'.")
        else:
            if use_photoshop_jsx:
                append_log("[INFO] Exporting using Photoshop JSX script...")
                jsx_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), TIMELAPSE_PHOTOSHOP_EXPORT_JSX)
                exported_count = export_layers_with_photoshop_jsx(timelapse_input_path, jsx_path, frames_folder_path, timelapse_log_callback=append_log, close_photoshop_after=True)
                exported_frames_exist = bool(glob.glob(os.path.join(frames_folder_path, "psdtemp_*.png")))
                if not exported_count or int(exported_count) <= 0 or not exported_frames_exist:
                    append_log("[ERROR] Export did not produce any psdtemp_*.png frames. Aborting animation creation.")
                    for ui_child_widget in timelapse_gui_root.winfo_children():
                        ui_child_widget.configure(state="normal")
                    return
            else:
                append_log("[INFO] Exporting layered images using psd-tools (no Photoshop dependency)...")
                export_layered_images_only(
                    selected_input_path,
                    max_dimension=max_size,
                    timelapse_log_callback=append_log
                )
                exported_frames_exist = bool(glob.glob(os.path.join(frames_folder_path, "psdtemp_*.png")))
                if not exported_frames_exist:
                    append_log("[ERROR] Export did not produce any psdtemp_*.png frames. Aborting animation creation.")
                    for ui_child_widget in timelapse_gui_root.winfo_children():
                        ui_child_widget.configure(state="normal")
                    return
            if make_webm or make_gif or make_webp:
                requested_types = []
                if make_webm:
                    requested_types.append("webm")
                if make_gif:
                    requested_types.append("gif")
                if make_webp:
                    requested_types.append("webp")
                last_animation_file_type = requested_types[-1] if requested_types else None
                for animation_file_type in requested_types:
                    delete_frames_mode_value = 'yes' if bool(delete_frames_enabled) else 'auto'
                    should_delete_now = (animation_file_type == last_animation_file_type) and resolve_delete_frames_behavior(last_animation_file_type, delete_frames_mode=delete_frames_mode_value)
                    process_frames_to_video(frames_folder_path, timelapse_output_name, animation_file_type=animation_file_type, loop_backward=loop_backward, timelapse_log_callback=append_log, reverse_order=reverse_order, delete_frames=should_delete_now, resize=resize, max_size=max_size, start_hold=start_hold, end_hold=end_hold, gif_fps=gif_fps, webm_fps=webm_fps, auto_longer_end=auto_longer_end, end_factor=end_factor, enable_similarity_interpolation=enable_similarity_interpolation, interp_max_extra_frames=interp_max_extra_frames, interp_min_diff=interp_min_diff, interp_max_diff=interp_max_diff)
        for ui_child_widget in timelapse_gui_root.winfo_children():
            ui_child_widget.configure(state="normal")
    tk.Button(timelapse_gui_root, text="Start", command=start, bg=gui_button_background, fg=gui_button_foreground).grid(row=10, column=1, pady=10)
    timelapse_gui_root.mainloop()

#endregion

#region MAIN
if __name__ == "__main__":
    if len(sys.argv) > 1:
        parsed_cli_args = parse_args()
        # Add CLI switches for new modes
        if hasattr(parsed_cli_args, "frames_to_video") and parsed_cli_args.frames_to_video:
            cli_delete_frames_enabled = resolve_delete_frames_behavior(getattr(parsed_cli_args, "file_type", "webm"), delete_frames_mode=getattr(parsed_cli_args, "delete_frames_mode", 'auto'))
            # Example usage: --frames_to_video --input path/to/frames --output_name mytimelapse --file_type webm
            process_frames_to_video(
                parsed_cli_args.input,
                getattr(parsed_cli_args, "output_name", "timelapse"),
                getattr(parsed_cli_args, "file_type", "webm"),
                getattr(parsed_cli_args, "loop_backward", False),
                reverse_order=getattr(parsed_cli_args, "reverse_order", True),
                delete_frames=cli_delete_frames_enabled
            )
        elif hasattr(parsed_cli_args, "export_layered_only") and parsed_cli_args.export_layered_only:
            export_layered_images_only(parsed_cli_args.input, parsed_cli_args.max_size, jsx_path=getattr(parsed_cli_args, "jsx_path", None))
        else:
            process_psd_files(
                parsed_cli_args.max_size,
                parsed_cli_args.make_webm,
                parsed_cli_args.make_gif,
                parsed_cli_args.loop_backward,
                getattr(parsed_cli_args, "reverse_order", True),
                parsed_cli_args.export_layered,
                parsed_cli_args.input,
                jsx_path=getattr(parsed_cli_args, "jsx_path", None),
                delete_frames_mode=getattr(parsed_cli_args, "delete_frames_mode", 'auto'),
                keep_temp_psd=getattr(parsed_cli_args, "keep_temp_psd", False)
            )
        print("---------COMPLETE--------")
    else:
        run_gui()
#endregion
