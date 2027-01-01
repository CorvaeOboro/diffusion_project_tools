"""
LORA PROJECT STRUCTURE GENERATOR
Generate project folder structures from LoRA .info files with image download and prompt extraction

Workflow:
1. Scans input folder for .safetensors files (LoRA models)
2. For each LoRA, creates a matching named project folder
3. Copies the .civitai.info file if it exists
4. Extracts prompts directly from .info file metadata
5. Downloads example images from URLs in the .info file (with 2s delay between downloads)
6. Falls back to image metadata extraction if info doesn't contain prompts
7. Saves each prompt to separate plain text files: prompt_flux.md, prompt_flux_02.md, etc.

Features:
- dual-source prompt extraction (info file first, then image metadata)
- Automatic LoRA tag injection (<lora:name:0.8> added if not present)
- Clean prompt output (text only, no headers or metadata)
- Separate file for each prompt for easy use
- Supports both .civitai.info naming conventions
- download delays (2 seconds between requests)
- error handling with detailed logging
- Progress tracking with real-time updates

Usage:
- Select an input folder containing LoRA files (.safetensors, .pt, .ckpt)
- Tool will create project structure with images and prompts
- Progress is shown in real-time with detailed logging

STATUS:: working
VERSION:: 20270101
DESCRIPTIONSHORT:: Generate project folder structures from LoRA civitai info files with image download and prompt extraction.
DESCRIPTIONLONG:: Tkinter desktop utility that scans input folders for LoRA model files, detects Wan2.2 HIGH/LOW pairs, creates matching project folders, copies civitai info metadata, downloads example images with polite delays, extracts prompts from info metadata or embedded media metadata, injects LoRA tags, saves clean per-prompt markdown files, creates cover images, extracts I2V input frames, and remembers reusable operation settings.
NAMESHORT:: Structure Generator
NAMELONG:: LORA Project Structure Generator
"""

#region IMPORT
import os
import queue
import sys
import json
import time
import shutil
import requests
import re
from pathlib import Path
from typing import Optional, Dict, Any, List
import tkinter as tk
from tkinter import filedialog, ttk
from threading import Thread

from PIL import Image

# Try to import sd-parsers for prompt extraction
try:
    from sd_parsers import parse_image
    LORA_PROJECT_STRUCTURE_SD_PARSERS_AVAILABLE = True
except ImportError:
    LORA_PROJECT_STRUCTURE_SD_PARSERS_AVAILABLE = False
    print("Warning: sd-parsers not available. Prompt extraction will be limited.")
#endregion


#region CONST
# Constants
LORA_PROJECT_STRUCTURE_MODEL_EXTENSIONS = ['.safetensors', '.pt', '.ckpt']
LORA_PROJECT_STRUCTURE_INFO_EXTENSION = '.civitai.info'
LORA_PROJECT_STRUCTURE_DOWNLOAD_DELAY_SECONDS = 2.0  # seconds between downloads (be nice to servers)
LORA_PROJECT_STRUCTURE_MAX_IMAGES_PER_LORA = 10  # maximum images to download per LoRA
LORA_PROJECT_STRUCTURE_IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.gif'}
LORA_PROJECT_STRUCTURE_VIDEO_EXTENSIONS = {'.mp4', '.webm', '.mov', '.avi', '.mkv'}

# Settings file for saved operations
LORA_PROJECT_STRUCTURE_SETTINGS_FILE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lora_project_structure_settings.json')
LORA_PROJECT_STRUCTURE_MAX_SAVED_OPERATIONS = 8

# Dark-theme widget colors: inputs are pure black with light grey text;
# buttons use muted colors grouped by category.
LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR = '#121212'
LORA_PROJECT_STRUCTURE_INPUT_FIELD_BG_COLOR = '#000000'
LORA_PROJECT_STRUCTURE_INPUT_FIELD_FG_COLOR = '#d3d3d3'
LORA_PROJECT_STRUCTURE_INPUT_SELECT_BG_COLOR = '#3a5070'
LORA_PROJECT_STRUCTURE_BUTTON_FG_COLOR = '#e8e8e8'
LORA_PROJECT_STRUCTURE_BUTTON_CATEGORY_COLORS = {
    'transport': ('#3d5c42', '#4c7252', '#2e4732'),
    'analysis': ('#3a5070', '#486388', '#2c3e57'),
    'useredit': ('#57446e', '#6a5484', '#42344f'),
}
LORA_PROJECT_STRUCTURE_TOGGLE_TEXT_COLOR = '#7cc4ff'
LORA_PROJECT_STRUCTURE_TOGGLE_ON_BG_COLOR = '#2e7d42'
LORA_PROJECT_STRUCTURE_TOGGLE_OFF_BG_COLOR = '#7a3232'
LORA_PROJECT_STRUCTURE_STATIC_LABEL_FG_COLOR = '#b8b8b8'
LORA_PROJECT_STRUCTURE_MUTED_LABEL_FG_COLOR = '#8f8f8f'
LORA_PROJECT_STRUCTURE_TITLE_LABEL_FG_COLOR = '#e8e8e8'
LORA_PROJECT_STRUCTURE_SCROLLBAR_SLIDER_COLOR = '#1e90ff'
LORA_PROJECT_STRUCTURE_SCROLLBAR_SLIDER_ACTIVE_COLOR = '#4dabff'
LORA_PROJECT_STRUCTURE_SCROLLBAR_TROUGH_COLOR = '#161616'
LORA_PROJECT_STRUCTURE_PROGRESSBAR_TROUGH_COLOR = '#000000'
#endregion


#region SETTINGS
def load_lora_structure_settings():
    """Load saved operations from settings.json."""
    if os.path.exists(LORA_PROJECT_STRUCTURE_SETTINGS_FILE_PATH):
        try:
            with open(LORA_PROJECT_STRUCTURE_SETTINGS_FILE_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"Warning: Could not load settings: {e}")
    return []


def save_lora_structure_settings(data):
    """Save operations to settings.json."""
    try:
        with open(LORA_PROJECT_STRUCTURE_SETTINGS_FILE_PATH, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print(f"Warning: Could not save settings: {e}")


def add_lora_structure_saved_operation(input_folder, output_folder, wan22_mode, i2v_mode=False, model_affix="flux"):
    """Add a new operation to settings, avoiding duplicates and limiting count."""
    settings = load_lora_structure_settings()
    # Remove existing duplicate
    settings = [
        s for s in settings
        if not (
            s.get('input_folder') == input_folder
            and s.get('output_folder') == output_folder
            and s.get('wan22_mode') == wan22_mode
            and s.get('i2v_mode') == i2v_mode
            and s.get('model_affix', 'flux') == model_affix
        )
    ]
    # Add new entry at the beginning
    settings.insert(0, {
        'input_folder': input_folder,
        'output_folder': output_folder,
        'wan22_mode': wan22_mode,
        'i2v_mode': i2v_mode,
        'model_affix': model_affix,
    })
    # Limit max saved
    if len(settings) > LORA_PROJECT_STRUCTURE_MAX_SAVED_OPERATIONS:
        settings = settings[:LORA_PROJECT_STRUCTURE_MAX_SAVED_OPERATIONS]
    save_lora_structure_settings(settings)
    return settings


#endregion


#region WAN22
# Wan2.2 LoRA pair detection - improved separator-aware matching
LORA_PROJECT_STRUCTURE_WAN22_DEFAULT_STRENGTH = 0.9

def is_lora_structure_high_variant(text: str) -> bool:
    """Check if text contains HIGH variant keywords using separator-aware matching."""
    text_lower = text.lower()
    # Convert separators to spaces for word boundary detection
    text_spaced = ' ' + text_lower.replace('_', ' ').replace('-', ' ') + ' '
    high_keywords = ['highnoise', 'highres', 'highfreq', 'high noise', 'high']
    for kw in high_keywords:
        if f' {kw} ' in text_spaced:
            return True
    # Check for abbreviated suffix patterns: _h_, -h-, _h. or ending with _h or -h
    if re.search(r'[\s_-]h[\s_.-]', text_lower) or re.search(r'[\s_-]h$', text_lower):
        return True
    return False

def is_lora_structure_low_variant(text: str) -> bool:
    """Check if text contains LOW variant keywords using separator-aware matching."""
    text_lower = text.lower()
    # Convert separators to spaces for word boundary detection
    text_spaced = ' ' + text_lower.replace('_', ' ').replace('-', ' ') + ' '
    low_keywords = ['lownoise', 'lowres', 'lowfreq', 'low noise', 'low']
    for kw in low_keywords:
        if f' {kw} ' in text_spaced:
            return True
    # Check for abbreviated suffix patterns: _l_, -l-, _l. or ending with _l or -l
    if re.search(r'[\s_-]l[\s_.-]', text_lower) or re.search(r'[\s_-]l$', text_lower):
        return True
    return False

def normalize_lora_structure_separators(text: str) -> str:
    """Normalize all separators (spaces, underscores, hyphens) to underscores for uniform comparison."""
    result = text.replace(" ", "_").replace("-", "_")
    while "__" in result:
        result = result.replace("__", "_")
    return result.strip("_")

def remove_lora_structure_variant_keywords(text: str) -> str:
    """Remove HIGH/LOW variant keywords to get the base pattern."""
    result = text
    removal_patterns = [
        r'[_\s-]?highnoise[_\s-]?', r'[_\s-]?highres[_\s-]?', r'[_\s-]?highfreq[_\s-]?',
        r'[_\s-]?lownoise[_\s-]?', r'[_\s-]?lowres[_\s-]?', r'[_\s-]?lowfreq[_\s-]?',
        r'[_\s-]?high[_\s-]?noise[_\s-]?', r'[_\s-]?low[_\s-]?noise[_\s-]?',
        r'[_\s-]high(?=[_\s-]|$)', r'[_\s-]low(?=[_\s-]|$)',
        r'^high[_\s-]', r'^low[_\s-]',
        r'[_\s-]h(?=[_\s.-]|$)', r'[_\s-]l(?=[_\s.-]|$)',
    ]
    for pattern in removal_patterns:
        result = re.sub(pattern, ' ', result, flags=re.IGNORECASE)
    result = result.replace("_", " ").replace("-", " ")
    while "  " in result:
        result = result.replace("  ", " ")
    result = result.strip()
    return normalize_lora_structure_separators(result)
#endregion


#region UTIL
def sanitize_lora_structure_folder_name(name: str) -> str:
    """
    Sanitize a string for use as a folder name.
    - Replace spaces, dashes, periods with underscores
    - Remove any other punctuation/symbols (keep only a-z A-Z 0-9 _)
    - Collapse multiple underscores into one
    - Strip leading/trailing underscores
    """
    # Replace spaces, dashes, periods with underscores
    name = re.sub(r'[\s\-\.]+', '_', name)
    # Remove any character that's not alphanumeric or underscore
    name = re.sub(r'[^a-zA-Z0-9_]', '', name)
    # Collapse multiple underscores
    name = re.sub(r'_+', '_', name)
    # Strip leading/trailing underscores
    name = name.strip('_')
    return name

#endregion


#region COVER
def create_lora_structure_cover_image(project_path: Path, folder_name: str) -> bool:
    """
    Create a cover image for the project folder.
    Priority:
    1. Extract middle frame from video files (example_*.mp4, etc.)
    2. Use existing image files (example_*.png, example_*.jpg, etc.)
    3. Use images from gen/01 subfolder if available

    Cover is saved as {folder_name}.png in the project root.
    Returns True if cover was created, False otherwise.
    """
    cover_path = project_path / f"{folder_name}.png"

    # Skip if cover already exists
    if cover_path.exists():
        print(f"  Cover already exists: {cover_path.name}")
        return True

    # Collect all potential source files
    video_files = []
    image_files = []

    # Check example_* files in project root
    for f in project_path.iterdir():
        if f.is_file() and f.stem.startswith('example_'):
            ext = f.suffix.lower()
            if ext in LORA_PROJECT_STRUCTURE_VIDEO_EXTENSIONS:
                video_files.append(f)
            elif ext in LORA_PROJECT_STRUCTURE_IMAGE_EXTENSIONS:
                image_files.append(f)

    # Check gen/01 subfolder
    gen_folder = project_path / "gen" / "01"
    if gen_folder.exists():
        for f in gen_folder.iterdir():
            if f.is_file():
                ext = f.suffix.lower()
                if ext in LORA_PROJECT_STRUCTURE_VIDEO_EXTENSIONS:
                    video_files.append(f)
                elif ext in LORA_PROJECT_STRUCTURE_IMAGE_EXTENSIONS:
                    image_files.append(f)

    # Sort files to get consistent ordering
    video_files.sort(key=lambda x: x.name)
    image_files.sort(key=lambda x: x.name)

    # Priority 1: Extract frame from first video
    if video_files:
        source_video = video_files[0]
        print(f"  Extracting cover from video: {source_video.name}")
        if extract_lora_structure_video_frame(source_video, cover_path):
            print(f"  Created cover: {cover_path.name}")
            return True
        else:
            print("  Failed to extract frame from video")

    # Priority 2: Copy first image as cover
    if image_files:
        source_image = image_files[0]
        print(f"  Using image as cover: {source_image.name}")
        try:
            # Open and save as PNG to ensure consistent format
            img = Image.open(source_image)
            img.save(cover_path, 'PNG')
            print(f"  Created cover: {cover_path.name}")
            return True
        except Exception as e:
            print(f"  Failed to create cover from image: {e}")

    print("  No suitable media found for cover image")
    return False

def extract_lora_structure_video_frame(video_path: Path, output_path: Path, position: float = 0.5) -> bool:
    """
    Extract a frame from a video file at the specified position (0.0 to 1.0).
    Uses OpenCV if available, otherwise tries ffmpeg.

    Args:
        video_path: Path to the video file
        output_path: Path to save the extracted frame
        position: Position in video (0.0 = start, 0.5 = middle, 1.0 = end)

    Returns True if successful, False otherwise.
    """
    # Try OpenCV first
    try:
        import cv2
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            raise Exception("Could not open video")

        # Get total frame count and calculate target frame
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if total_frames <= 0:
            raise Exception("Could not get frame count")

        target_frame = int(total_frames * position)
        target_frame = max(0, min(target_frame, total_frames - 1))

        # Seek to target frame
        cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)
        ret, frame = cap.read()
        cap.release()

        if not ret or frame is None:
            raise Exception("Could not read frame")

        # Convert BGR to RGB and save
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img = Image.fromarray(frame_rgb)
        img.save(output_path, 'PNG')
        return True

    except ImportError:
        pass  # OpenCV not available, try ffmpeg
    except Exception as e:
        print(f"    OpenCV extraction failed: {e}")

    # Try ffmpeg as fallback
    try:
        import subprocess

        # Get video duration using ffprobe
        probe_cmd = [
            'ffprobe', '-v', 'error',
            '-show_entries', 'format=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1',
            str(video_path)
        ]
        result = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            raise Exception("ffprobe failed")

        duration = float(result.stdout.strip())
        seek_time = duration * position

        # Extract frame using ffmpeg
        ffmpeg_cmd = [
            'ffmpeg', '-y',
            '-ss', str(seek_time),
            '-i', str(video_path),
            '-vframes', '1',
            '-q:v', '2',
            str(output_path)
        ]
        result = subprocess.run(ffmpeg_cmd, capture_output=True, text=True, timeout=60)

        if result.returncode == 0 and output_path.exists():
            return True
        else:
            raise Exception(f"ffmpeg failed: {result.stderr}")

    except FileNotFoundError:
        print("    ffmpeg not found in PATH")
    except Exception as e:
        print(f"    ffmpeg extraction failed: {e}")

    return False


#endregion


#region INPUT
def find_lora_structure_preview_files(lora_path: Path) -> List[Path]:
    """Find preview files associated with a LoRA file in the same directory."""
    previews = []
    parent = lora_path.parent
    stem = lora_path.stem

    all_extensions = LORA_PROJECT_STRUCTURE_IMAGE_EXTENSIONS | LORA_PROJECT_STRUCTURE_VIDEO_EXTENSIONS

    for f in parent.iterdir():
        if not f.is_file():
            continue
        ext = f.suffix.lower()
        if ext not in all_extensions:
            continue

        f_stem_lower = f.stem.lower()
        stem_lower = stem.lower()

        # Match: stem.preview.ext or stem.preview01.ext etc.
        if f_stem_lower.startswith(stem_lower) and '.preview' in f_stem_lower:
            previews.append(f)
        # Match: exactly stem.ext (but not the lora file itself)
        elif f_stem_lower == stem_lower and f.resolve() != lora_path.resolve():
            previews.append(f)

    # Remove duplicates while preserving order
    seen = set()
    unique = []
    for p in previews:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            unique.append(p)

    unique.sort(key=lambda x: x.name.lower())
    return unique


def extract_lora_structure_input_images(project_path: Path, lora_path: Path) -> int:
    """
    Find preview files next to the LoRA and copy/extract them into project_path/input/.
    For videos, extracts the first frame as PNG.
    Returns the number of images copied/extracted.
    """
    input_folder = project_path / "input"
    input_folder.mkdir(exist_ok=True)

    previews = find_lora_structure_preview_files(lora_path)
    if not previews:
        print("  No preview files found next to LoRA")
        return 0

    print(f"  Found {len(previews)} preview file(s) for I2V input")

    count = 0
    for idx, preview in enumerate(previews, 1):
        ext = preview.suffix.lower()

        if ext in LORA_PROJECT_STRUCTURE_VIDEO_EXTENSIONS:
            output_path = input_folder / f"input_{idx:02d}.png"
            if extract_lora_structure_video_frame(preview, output_path, position=0.0):
                print(f"    Extracted frame: {output_path.name} <- {preview.name}")
                count += 1
            else:
                print(f"    Failed to extract frame from: {preview.name}")
        elif ext in LORA_PROJECT_STRUCTURE_IMAGE_EXTENSIONS:
            output_path = input_folder / f"input_{idx:02d}{ext}"
            try:
                shutil.copy2(preview, output_path)
                print(f"    Copied: {output_path.name} <- {preview.name}")
                count += 1
            except Exception as e:
                print(f"    Failed to copy preview: {e}")

    print(f"  I2V input: {count} image(s) in {input_folder}")
    return count


#endregion


#region DOWNLOAD
def get_lora_structure_extension_from_url(url: str) -> Optional[str]:
    """Extract file extension from URL."""
    # Support images and videos
    match = re.search(r'\.(png|jpe?g|gif|webp|bmp|mp4|webm|mov|avi|mkv)(?:\?|$)', url, re.IGNORECASE)
    if match:
        ext = match.group(1).lower()
        if ext == 'jpg':
            ext = 'jpeg'
        return f'.{ext}'
    return None

def get_lora_structure_extension_from_content_type(content_type: str) -> Optional[str]:
    """Determine file extension from HTTP content-type header."""
    content_type = content_type.lower()
    # Image types
    if 'png' in content_type:
        return '.png'
    elif 'jpeg' in content_type or 'jpg' in content_type:
        return '.jpeg'
    elif 'gif' in content_type:
        return '.gif'
    elif 'webp' in content_type:
        return '.webp'
    # Video types
    elif 'mp4' in content_type:
        return '.mp4'
    elif 'webm' in content_type:
        return '.webm'
    elif 'quicktime' in content_type:
        return '.mov'
    elif 'x-msvideo' in content_type:
        return '.avi'
    elif 'x-matroska' in content_type:
        return '.mkv'
    return None

def identify_lora_structure_media_extension(file_path: str) -> Optional[str]:
    """Check file header to determine actual image/video type."""
    try:
        with open(file_path, 'rb') as f:
            header = f.read(32)

        # Image types
        if header[:8] == b'\x89PNG\r\n\x1a\n':
            return '.png'
        elif header[:3] == b'\xff\xd8\xff':
            return '.jpeg'
        elif header[:6] in (b'GIF87a', b'GIF89a'):
            return '.gif'
        elif header[:4] == b'RIFF' and header[8:12] == b'WEBP':
            return '.webp'
        # Video types - MP4/MOV (ftyp box)
        elif header[4:8] == b'ftyp':
            # Check for specific MP4/MOV variants
            brand = header[8:12]
            if brand in (b'isom', b'mp41', b'mp42', b'avc1', b'M4V '):
                return '.mp4'
            elif brand in (b'qt  ', b'MSNV'):
                return '.mov'
            else:
                return '.mp4'  # Default to mp4 for ftyp
        # WebM/MKV (EBML header)
        elif header[:4] == b'\x1a\x45\xdf\xa3':
            # Could be webm or mkv, check further or default to webm
            return '.webm'
        # AVI
        elif header[:4] == b'RIFF' and header[8:12] == b'AVI ':
            return '.avi'
    except Exception as e:
        print(f"Error checking file header: {e}")

    return None

def download_lora_structure_media(url: str, save_path: str, progress_callback=None) -> Optional[str]:
    """Download an image or video from URL and save with correct extension."""
    headers = {'User-Agent': 'Mozilla/5.0'}
    temp_path = save_path + '.tmp'  # Define temp_path at the start

    try:
        with requests.get(url, headers=headers, stream=True) as r:
            r.raise_for_status()

            # Try to determine the correct extension
            content_type = r.headers.get('content-type', '').lower()
            url_ext = get_lora_structure_extension_from_url(url)
            content_type_ext = get_lora_structure_extension_from_content_type(content_type)

            # Save the file with a temporary extension
            total_size = int(r.headers.get('content-length', 0))

            with open(temp_path, 'wb') as f:
                bytes_downloaded = 0
                for chunk in r.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        bytes_downloaded += len(chunk)
                        if progress_callback:
                            progress_callback(bytes_downloaded, total_size)

            # Check the file header
            header_ext = identify_lora_structure_media_extension(temp_path)

            # Determine final extension (prioritize header check > content-type > url extension)
            final_ext = header_ext or content_type_ext or url_ext or '.bin'
            final_path = os.path.splitext(save_path)[0] + final_ext

            # Remove any existing file with the same name
            if os.path.exists(final_path):
                os.remove(final_path)

            # Rename to final path
            os.rename(temp_path, final_path)
            print(f"  Saved media: {os.path.basename(final_path)}")
            return final_path

    except requests.RequestException as e:
        print(f"Error downloading from {url}: {e}")
        if os.path.exists(temp_path):
            os.remove(temp_path)
        return None
    except Exception as e:
        print(f"Error processing download: {e}")
        if os.path.exists(temp_path):
            os.remove(temp_path)
        return None

#endregion


#region PROMPT
def extract_lora_structure_embedded_prompt(file_path: str) -> Dict[str, str]:
    """
    Extract prompt from embedded JSON metadata in any media file (images, videos).
    Searches for ComfyUI/WanVideo style JSON with positive_prompt or prompt fields.
    """
    result = {
        'prompt': '',
        'negative_prompt': ''
    }

    try:
        # Read file in binary mode and search for JSON patterns
        with open(file_path, 'rb') as f:
            # Read last 50KB where metadata is usually stored (especially in MP4)
            f.seek(0, 2)  # Go to end
            file_size = f.tell()
            read_size = min(file_size, 50000)  # Read up to 50KB from end
            f.seek(max(0, file_size - read_size))
            raw_data = f.read()

        # Try to decode as text, ignoring errors
        text_data = raw_data.decode('utf-8', errors='ignore')

        # Search for positive_prompt in ComfyUI/WanVideo format
        # Pattern: "positive_prompt": "..."
        positive_match = re.search(r'"positive_prompt"\s*:\s*"([^"]*)"', text_data)
        if positive_match:
            result['prompt'] = positive_match.group(1)
            print("    Found embedded positive_prompt in file")

        # Also try standard "prompt" field if positive_prompt not found
        if not result['prompt']:
            prompt_match = re.search(r'"prompt"\s*:\s*"([^"]*)"', text_data)
            if prompt_match:
                result['prompt'] = prompt_match.group(1)
                print("    Found embedded prompt in file")

        # Search for negative_prompt
        negative_match = re.search(r'"negative_prompt"\s*:\s*"([^"]*)"', text_data)
        if negative_match:
            result['negative_prompt'] = negative_match.group(1)

    except Exception as e:
        print(f"    Error extracting embedded prompt: {e}")

    return result

def extract_lora_structure_prompt_from_media(file_path: str) -> Dict[str, str]:
    """Extract prompt from any media file - images or videos."""
    result = {
        'prompt': '',
        'negative_prompt': '',
        'parameters': ''
    }

    # Check file extension
    ext = os.path.splitext(file_path)[1].lower()
    is_video = ext in ['.mp4', '.webm', '.mov', '.avi', '.mkv']

    # For videos, go straight to embedded extraction
    if is_video:
        embedded = extract_lora_structure_embedded_prompt(file_path)
        result['prompt'] = embedded['prompt']
        result['negative_prompt'] = embedded['negative_prompt']
        return result

    # For images, try standard methods first then fall back to embedded
    # Try sd-parsers first
    if LORA_PROJECT_STRUCTURE_SD_PARSERS_AVAILABLE:
        try:
            parsed = parse_image(file_path)
            if parsed:
                if isinstance(parsed, dict):
                    result['prompt'] = str(parsed.get('prompt', ''))
                    result['negative_prompt'] = str(parsed.get('negative_prompt', ''))
                    result['parameters'] = str(parsed.get('parameters', ''))
                elif isinstance(parsed, str):
                    result['parameters'] = parsed
                    result['prompt'], result['negative_prompt'] = parse_lora_structure_parameters_string(parsed)
        except Exception as e:
            print(f"    sd-parsers extraction failed: {e}")

    # Fallback: Direct PIL metadata reading
    if not result['prompt']:
        try:
            img = Image.open(file_path)

            # PNG text chunks
            if hasattr(img, 'text'):
                text_data = img.text
                if 'parameters' in text_data:
                    result['parameters'] = text_data['parameters']
                    result['prompt'], result['negative_prompt'] = parse_lora_structure_parameters_string(text_data['parameters'])
                elif 'prompt' in text_data:
                    result['prompt'] = text_data['prompt']
                if 'negative_prompt' in text_data:
                    result['negative_prompt'] = text_data['negative_prompt']

            # Check img.info for other metadata
            if not result['prompt'] and hasattr(img, 'info'):
                info_data = img.info
                if 'parameters' in info_data:
                    result['parameters'] = info_data['parameters']
                    result['prompt'], result['negative_prompt'] = parse_lora_structure_parameters_string(info_data['parameters'])

        except Exception as e:
            print(f"    PIL extraction failed: {e}")

    # Final fallback: Try embedded extraction for images too
    if not result['prompt']:
        embedded = extract_lora_structure_embedded_prompt(file_path)
        if embedded['prompt']:
            result['prompt'] = embedded['prompt']
            result['negative_prompt'] = embedded['negative_prompt']

    return result

def extract_lora_structure_prompt_from_image(image_path: str) -> Dict[str, str]:
    """Extract prompt metadata from image file using sd-parsers and fallback methods."""
    result = {
        'prompt': '',
        'negative_prompt': '',
        'parameters': ''
    }

    # Try sd-parsers first
    if LORA_PROJECT_STRUCTURE_SD_PARSERS_AVAILABLE:
        try:
            parsed = parse_image(image_path)
            if parsed:
                # sd-parsers returns different formats depending on the source
                if isinstance(parsed, dict):
                    result['prompt'] = str(parsed.get('prompt', ''))
                    result['negative_prompt'] = str(parsed.get('negative_prompt', ''))
                    result['parameters'] = str(parsed.get('parameters', ''))
                elif isinstance(parsed, str):
                    result['parameters'] = parsed
                    # Try to parse the string
                    result['prompt'], result['negative_prompt'] = parse_lora_structure_parameters_string(parsed)
        except Exception as e:
            print(f"sd-parsers extraction failed: {e}")

    # Fallback: Direct PIL metadata reading
    if not result['prompt']:
        try:
            img = Image.open(image_path)

            # PNG text chunks
            if hasattr(img, 'text'):
                text_data = img.text
                if 'parameters' in text_data:
                    result['parameters'] = text_data['parameters']
                    result['prompt'], result['negative_prompt'] = parse_lora_structure_parameters_string(text_data['parameters'])
                elif 'prompt' in text_data:
                    result['prompt'] = text_data['prompt']
                if 'negative_prompt' in text_data:
                    result['negative_prompt'] = text_data['negative_prompt']

            # Check img.info for other metadata
            if not result['prompt'] and hasattr(img, 'info'):
                info_data = img.info
                if 'parameters' in info_data:
                    result['parameters'] = info_data['parameters']
                    result['prompt'], result['negative_prompt'] = parse_lora_structure_parameters_string(info_data['parameters'])

        except Exception as e:
            print(f"PIL extraction failed: {e}")

    return result

def parse_lora_structure_parameters_string(parameters: str) -> tuple:
    """Parse A1111-style parameters string to extract prompt and negative prompt."""
    if not parameters:
        return '', ''

    # Remove null characters
    parameters = parameters.replace('\x00', '')

    # Extract positive prompt (everything before "Negative prompt:")
    prompt_match = re.search(r'^(.*?)(?=\nNegative prompt:|$)', parameters, re.DOTALL)
    prompt = prompt_match.group(1).strip() if prompt_match else parameters.strip()

    # Extract negative prompt
    negative_match = re.search(r'Negative prompt:\s*(.*?)(?=\n[A-Za-z ]+:|$)', parameters, re.DOTALL)
    negative_prompt = negative_match.group(1).strip() if negative_match else ''

    return prompt, negative_prompt

#endregion


#region PROJECT
def find_lora_structure_model_files(input_folder: str) -> List[Path]:
    """Find all LoRA files in the input folder."""
    lora_files = []
    input_path = Path(input_folder)

    for root, dirs, files in os.walk(input_path):
        for filename in files:
            if any(filename.lower().endswith(ext) for ext in LORA_PROJECT_STRUCTURE_MODEL_EXTENSIONS):
                lora_files.append(Path(root) / filename)

    return lora_files

def extract_lora_structure_wan22_info(stem: str) -> Optional[Dict[str, str]]:
    """
    Extract HIGH/LOW info from a filename stem using separator-aware matching.
    Returns dict with: variant ('high'/'low'), base_name
    Or None if no HIGH/LOW pattern found.
    """
    file_is_high = is_lora_structure_high_variant(stem)
    file_is_low = is_lora_structure_low_variant(stem)

    # Must be exactly one variant type
    if not file_is_high and not file_is_low:
        return None

    # Get base name by removing variant keywords
    base_name = remove_lora_structure_variant_keywords(stem)

    # If base_name is empty after removal, use original stem
    if not base_name:
        base_name = stem

    if file_is_high:
        return {
            'variant': 'high',
            'base_name': base_name
        }
    else:
        return {
            'variant': 'low',
            'base_name': base_name
        }

def find_lora_structure_wan22_pairs(lora_files: List[Path], include_singletons: bool = True) -> List[Dict[str, Any]]:
    """
    Find Wan2.2 LoRA pairs and singletons from a list of LoRA files.
    Pairs are identified by matching names with HIGH/LOW keywords anywhere in the name.

    Args:
        lora_files: List of LoRA file paths
        include_singletons: If True, also include LoRAs without a detected pair

    Returns a list of dicts with:
        - base_name: The common base name
        - high_path: Path to the HIGH variant (may be None)
        - low_path: Path to the LOW variant (may be None)
        - high_name: Filename stem of HIGH variant (may be None)
        - low_name: Filename stem of LOW variant (may be None)
        - is_pair: True if both HIGH and LOW found
    """
    # First pass: extract info from all files
    file_info = {}
    for lora_path in lora_files:
        stem = lora_path.stem
        info = extract_lora_structure_wan22_info(stem)
        file_info[lora_path] = {
            'stem': stem,
            'wan22_info': info,
            'path': lora_path
        }

    # Group by normalized base name for pairing
    # Create a normalization key that ignores high/low and case
    base_groups = {}
    for lora_path, info in file_info.items():
        if info['wan22_info']:
            # Use the extracted base_name as grouping key
            base_key = info['wan22_info']['base_name'].lower()
        else:
            # No high/low detected - use stem as-is (normalized)
            base_key = info['stem'].lower()

        if base_key not in base_groups:
            base_groups[base_key] = {'high': None, 'low': None, 'other': []}

        if info['wan22_info']:
            variant = info['wan22_info']['variant']
            if variant == 'high' and base_groups[base_key]['high'] is None:
                base_groups[base_key]['high'] = lora_path
            elif variant == 'low' and base_groups[base_key]['low'] is None:
                base_groups[base_key]['low'] = lora_path
            else:
                base_groups[base_key]['other'].append(lora_path)
        else:
            base_groups[base_key]['other'].append(lora_path)

    # Build result list
    pairs = []
    used_files = set()

    for base_key, group in base_groups.items():
        high_path = group['high']
        low_path = group['low']

        # Determine if this is a pair
        if high_path and low_path:
            # Found a pair
            high_info = file_info[high_path]
            low_info = file_info[low_path]
            base_name = high_info['wan22_info']['base_name']

            pairs.append({
                'base_name': base_name,
                'high_path': high_path,
                'low_path': low_path,
                'high_name': high_info['stem'],
                'low_name': low_info['stem'],
                'is_pair': True
            })
            used_files.add(high_path)
            used_files.add(low_path)

        elif high_path and not low_path:
            # Only HIGH found
            high_info = file_info[high_path]
            base_name = high_info['wan22_info']['base_name']

            pairs.append({
                'base_name': base_name,
                'high_path': high_path,
                'low_path': None,
                'high_name': high_info['stem'],
                'low_name': None,
                'is_pair': False
            })
            used_files.add(high_path)

        elif low_path and not high_path:
            # Only LOW found
            low_info = file_info[low_path]
            base_name = low_info['wan22_info']['base_name']

            pairs.append({
                'base_name': base_name,
                'high_path': None,
                'low_path': low_path,
                'high_name': None,
                'low_name': low_info['stem'],
                'is_pair': False
            })
            used_files.add(low_path)

        # Handle 'other' files (no high/low detected) as singletons
        if include_singletons:
            for other_path in group['other']:
                if other_path not in used_files:
                    other_info = file_info[other_path]
                    pairs.append({
                        'base_name': other_info['stem'],
                        'high_path': None,
                        'low_path': None,
                        'high_name': None,
                        'low_name': None,
                        'single_path': other_path,
                        'single_name': other_info['stem'],
                        'is_pair': False
                    })
                    used_files.add(other_path)

    return pairs

def create_lora_structure_wan22_project(pair_info: Dict[str, Any], output_folder: str,
                                    progress_callback=None, i2v_mode=False) -> bool:
    """
    Create project folder structure for a Wan2.2 LoRA pair or singleton.
    Creates a single project folder named after the base name.
    Skips if project already exists with any variant (high/low).
    """
    base_name = pair_info['base_name']
    high_path = pair_info.get('high_path')
    low_path = pair_info.get('low_path')
    high_name = pair_info.get('high_name')
    low_name = pair_info.get('low_name')
    single_path = pair_info.get('single_path')
    single_name = pair_info.get('single_name')
    is_pair = pair_info.get('is_pair', False)

    # Sanitize folder name
    folder_name = sanitize_lora_structure_folder_name(base_name)
    project_path = Path(output_folder) / folder_name

    print(f"\n{'='*80}")
    if is_pair:
        print(f"Processing Wan2.2 Pair: {base_name}")
        print(f"  HIGH: {high_name}")
        print(f"  LOW:  {low_name}")
    elif high_name or low_name:
        variant = 'HIGH' if high_name else 'LOW'
        name = high_name if high_name else low_name
        print(f"Processing Wan2.2 Single ({variant}): {base_name}")
        print(f"  {variant}: {name}")
    else:
        print(f"Processing Wan2.2 Singleton: {base_name}")
        print(f"  File: {single_name}")
    print(f"{'='*80}")

    # Check if project folder already exists with content (skip existing)
    if project_path.exists():
        # Check if prompt folder exists with any prompt files (indicates completed project)
        prompt_folder = project_path / "prompt"
        if prompt_folder.exists():
            existing_prompts = list(prompt_folder.glob("prompt_video_wan22*.md"))
            if existing_prompts:
                print(f"  SKIPPED: Project already exists with {len(existing_prompts)} prompt file(s)")
                print(f"  Location: {project_path}")
                return True  # Return True as this is not an error

        # Check for any example images (another indicator of completed project)
        existing_images = list(project_path.glob("example_*"))
        if existing_images:
            print(f"  SKIPPED: Project already exists with {len(existing_images)} example image(s)")
            print(f"  Location: {project_path}")
            return True

        # Check for .civitai.info file
        existing_info = list(project_path.glob(f"*{LORA_PROJECT_STRUCTURE_INFO_EXTENSION}"))
        if existing_info:
            print("  SKIPPED: Project already exists with .civitai.info file")
            print(f"  Location: {project_path}")
            return True

    try:
        # Create main project folder
        project_path.mkdir(parents=True, exist_ok=True)
        print(f"Created project folder: {project_path}")

        # Load info from available files (prefer HIGH > LOW > single)
        info_data = None
        info_source = None

        if high_path:
            info_data = load_lora_structure_info_file(high_path)
            if info_data:
                info_source = high_name

        if not info_data and low_path:
            info_data = load_lora_structure_info_file(low_path)
            if info_data:
                info_source = low_name

        if not info_data and single_path:
            info_data = load_lora_structure_info_file(single_path)
            if info_data:
                info_source = single_name

        # Copy .info file if it exists
        if info_data:
            info_dest = project_path / f"{base_name}{LORA_PROJECT_STRUCTURE_INFO_EXTENSION}"
            with open(info_dest, 'w', encoding='utf-8') as f:
                json.dump(info_data, f, indent=2)
            print(f"Copied .info file from {info_source}")

        # Create prompt subfolder
        prompt_folder = project_path / "prompt"
        prompt_folder.mkdir(exist_ok=True)

        # Determine which LoRA name to use in the tag (prefer HIGH > LOW > single)
        lora_tag_name = high_name or low_name or single_name

        # Extract prompts from info file and download images
        prompts_saved = 0

        if info_data and 'images' in info_data:
            images = info_data['images'][:LORA_PROJECT_STRUCTURE_MAX_IMAGES_PER_LORA]
            print(f"Found {len(images)} example images in info file")

            all_prompts = []

            for idx, image_info in enumerate(images, 1):
                url = image_info.get('url')
                if not url:
                    continue

                # Extract prompt from info file metadata
                prompt = ""
                negative_prompt = ""
                meta = image_info.get('meta', {})

                if meta and 'prompt' in meta:
                    prompt = meta.get('prompt', '')
                    negative_prompt = meta.get('negativePrompt', '')
                    print(f"\n  [{idx}/{len(images)}] Found prompt in info: {prompt[:80]}...")
                else:
                    print(f"\n  [{idx}/{len(images)}] No prompt in info metadata")

                # Download image
                print(f"  Downloading image from: {url[:80]}...")
                image_filename = f"example_{idx:02d}"
                image_path = project_path / image_filename

                if idx > 1:
                    print(f"  Waiting {LORA_PROJECT_STRUCTURE_DOWNLOAD_DELAY_SECONDS}s before download...")
                    time.sleep(LORA_PROJECT_STRUCTURE_DOWNLOAD_DELAY_SECONDS)

                downloaded_path = download_lora_structure_media(url, str(image_path))

                if downloaded_path:
                    print(f"  Saved: {Path(downloaded_path).name}")

                    # If no prompt in info, try extracting from downloaded media
                    if not prompt:
                        print("  Extracting prompt from media file...")
                        prompt_data = extract_lora_structure_prompt_from_media(downloaded_path)
                        prompt = prompt_data['prompt']
                        negative_prompt = prompt_data['negative_prompt']

                        if prompt:
                            print(f"  Found prompt in image: {prompt[:80]}...")
                        else:
                            print("  No prompt metadata found")

                    if prompt:
                        all_prompts.append({
                            'image': Path(downloaded_path).name,
                            'prompt': prompt,
                            'negative_prompt': negative_prompt,
                            'meta': meta
                        })
                else:
                    print("  Failed to download image")
                    if prompt:
                        all_prompts.append({
                            'image': f"example_{idx:02d} (download failed)",
                            'prompt': prompt,
                            'negative_prompt': negative_prompt,
                            'meta': meta
                        })

            # Save prompts to prompt_video_wan22.md files
            lora_tag = f"<lora:{lora_tag_name}:{LORA_PROJECT_STRUCTURE_WAN22_DEFAULT_STRENGTH}>"

            if all_prompts:
                print(f"\n  Saving {len(all_prompts)} prompts to Wan2.2 format...")

                for idx, prompt_info in enumerate(all_prompts, 1):
                    # Create filename: prompt_video_wan22.md for first, prompt_video_wan22_02.md, etc.
                    if idx == 1:
                        prompt_filename = "prompt_video_wan22.md"
                    else:
                        prompt_filename = f"prompt_video_wan22_{idx:02d}.md"

                    prompt_file = prompt_folder / prompt_filename

                    # Get the original prompt
                    original_prompt = prompt_info['prompt']

                    # Check if LoRA tag already exists
                    lora_pattern = rf'<lora:{re.escape(lora_tag_name)}:[\d\.]+>'
                    if not re.search(lora_pattern, original_prompt, re.IGNORECASE):
                        # Append the LoRA tag
                        if original_prompt.strip():
                            final_prompt = f"{original_prompt.strip()} {lora_tag}"
                        else:
                            final_prompt = lora_tag
                        print(f"  + Added LoRA tag: {lora_tag}")
                    else:
                        final_prompt = original_prompt

                    # Write only the prompt text
                    with open(prompt_file, 'w', encoding='utf-8') as f:
                        f.write(final_prompt)

                    print(f"  Saved: {prompt_filename}")
                    prompts_saved += 1

                print(f"\nSaved {prompts_saved} prompt files to /prompt/ folder")
            else:
                # No prompts found, but still create prompt file with just the LoRA tag
                print("\n  No prompts found, creating prompt file with LoRA tag only...")
                prompt_filename = "prompt_video_wan22.md"
                prompt_file = prompt_folder / prompt_filename

                with open(prompt_file, 'w', encoding='utf-8') as f:
                    f.write(lora_tag)

                print(f"  Saved: {prompt_filename} (LoRA tag only: {lora_tag})")
                prompts_saved = 1
        else:
            # No info file, but still create prompt file with just the LoRA tag
            print("  No .info file found, creating prompt file with LoRA tag only...")
            lora_tag = f"<lora:{lora_tag_name}:{LORA_PROJECT_STRUCTURE_WAN22_DEFAULT_STRENGTH}>"
            prompt_filename = "prompt_video_wan22.md"
            prompt_file = prompt_folder / prompt_filename

            with open(prompt_file, 'w', encoding='utf-8') as f:
                f.write(lora_tag)

            print(f"  Saved: {prompt_filename} (LoRA tag only: {lora_tag})")

        # Create cover image from available media
        print("\n  Creating cover image...")
        create_lora_structure_cover_image(project_path, folder_name)

        # I2V workflow: extract input images from preview files
        if i2v_mode:
            print("\n  [I2V] Extracting input images from LoRA previews...")
            source_path = high_path or low_path or single_path
            if source_path:
                extract_lora_structure_input_images(project_path, source_path)

        print("Project structure created successfully")
        return True

    except Exception as e:
        print(f"Error creating project structure: {e}")
        return False

def process_lora_structure_wan22_folder(input_folder: str, output_folder: str, progress_callback=None, i2v_mode=False):
    """Process Wan2.2 LoRA pairs and singletons, create project structures."""
    print(f"\n{'='*80}")
    print("WAN2.2 LORA PROJECT STRUCTURE GENERATOR")
    print(f"{'='*80}")
    print(f"Input folder: {input_folder}")
    print(f"Output folder: {output_folder}")
    print("Mode: Wan2.2 LoRA Pairs + Singletons")
    print(f"{'='*80}\n")

    # Find all LoRA files
    lora_files = find_lora_structure_model_files(input_folder)
    print(f"Found {len(lora_files)} LoRA files total")

    if not lora_files:
        print("No LoRA files found in input folder!")
        return

    # Find pairs and singletons
    entries = find_lora_structure_wan22_pairs(lora_files, include_singletons=True)

    # Count pairs vs singletons
    pair_count = sum(1 for e in entries if e.get('is_pair', False))
    partial_count = sum(1 for e in entries if not e.get('is_pair', False) and (e.get('high_name') or e.get('low_name')))
    singleton_count = sum(1 for e in entries if not e.get('is_pair', False) and not e.get('high_name') and not e.get('low_name'))

    print("\nDetected:")
    print(f"  - {pair_count} complete pairs (HIGH + LOW)")
    print(f"  - {partial_count} partial pairs (HIGH or LOW only)")
    print(f"  - {singleton_count} singletons (no HIGH/LOW pattern)")
    print(f"  - {len(entries)} total projects to create\n")

    if not entries:
        print("No LoRAs found to process!")
        return

    # List all detected entries
    print("Detected LoRAs:")
    for entry in entries:
        if entry.get('is_pair'):
            print(f"  [PAIR] {entry['base_name']}: {entry['high_name']} + {entry['low_name']}")
        elif entry.get('high_name'):
            print(f"  [HIGH] {entry['base_name']}: {entry['high_name']}")
        elif entry.get('low_name'):
            print(f"  [LOW]  {entry['base_name']}: {entry['low_name']}")
        else:
            print(f"  [SINGLE] {entry['base_name']}")
    print()

    # Create output folder
    Path(output_folder).mkdir(parents=True, exist_ok=True)

    # Process each entry (pair or singleton)
    success_count = 0
    for idx, entry in enumerate(entries, 1):
        if progress_callback:
            progress_callback(f"Processing {idx}/{len(entries)}: {entry['base_name']}",
                            idx, len(entries))

        if create_lora_structure_wan22_project(entry, output_folder, progress_callback, i2v_mode=i2v_mode):
            success_count += 1

    print(f"\n{'='*80}")
    print("PROCESSING COMPLETE")
    print(f"{'='*80}")
    print(f"Successfully processed: {success_count}/{len(entries)} LoRAs")
    print(f"Output location: {output_folder}")
    print(f"{'='*80}\n")

def load_lora_structure_info_file(lora_path: Path) -> Optional[Dict[str, Any]]:
    """Load the .civitai.info file for a LoRA if it exists."""
    # Try both naming conventions:
    # 1. filename.civitai.info (without the .safetensors extension)
    # 2. filename.safetensors.civitai.info (with the extension)

    # First try: base name + .civitai.info (most common)
    info_path_base = lora_path.parent / (lora_path.stem + LORA_PROJECT_STRUCTURE_INFO_EXTENSION)

    # Second try: full name + .civitai.info
    info_path_full = lora_path.with_suffix(lora_path.suffix + LORA_PROJECT_STRUCTURE_INFO_EXTENSION)

    # Try base name first (most common convention)
    if info_path_base.exists():
        try:
            with open(info_path_base, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading info file {info_path_base}: {e}")

    # Try full name as fallback
    elif info_path_full.exists():
        try:
            with open(info_path_full, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading info file {info_path_full}: {e}")

    return None

def ensure_lora_structure_tag_in_prompt(prompt: str, lora_name: str, default_strength: float = 0.8) -> str:
    """
    Ensure the LoRA tag is present in the prompt.
    If not found, append it to the end.

    Args:
        prompt: The prompt text
        lora_name: The LoRA filename (without extension)
        default_strength: Default strength value if adding tag (default: 0.8)

    Returns:
        Prompt with LoRA tag included
    """
    # Check if LoRA tag already exists in prompt (case insensitive)
    lora_pattern = rf'<lora:{re.escape(lora_name)}:[\d\.]+>'

    if re.search(lora_pattern, prompt, re.IGNORECASE):
        # LoRA tag already exists
        return prompt

    # Add LoRA tag to the end of the prompt
    lora_tag = f"<lora:{lora_name}:{default_strength}>"

    # Add with proper spacing
    if prompt.strip():
        return f"{prompt.strip()}, {lora_tag}"
    else:
        return lora_tag

def create_lora_structure_project(lora_path: Path, output_folder: str, info_data: Optional[Dict],
                            progress_callback=None, i2v_mode=False, model_affix="flux") -> bool:
    """
    Create project folder structure for a LoRA.
    Skips if project already exists with content.
    """
    # Sanitize the model affix for use in filenames (remove spaces/special chars)
    safe_affix = re.sub(r'[^a-zA-Z0-9_-]', '', model_affix).strip() or "flux"

    # Create project folder with LoRA name (without extension), sanitized
    project_name = lora_path.stem
    folder_name = sanitize_lora_structure_folder_name(project_name)
    project_path = Path(output_folder) / folder_name

    print(f"\n{'='*80}")
    print(f"Processing: {project_name}")
    print(f"{'='*80}")

    # Check if project folder already exists with content (skip existing)
    if project_path.exists():
        # Check if prompt folder exists with any prompt files (indicates completed project)
        prompt_folder = project_path / "prompt"
        if prompt_folder.exists():
            existing_prompts = list(prompt_folder.glob(f"prompt_{safe_affix}*.md"))
            if existing_prompts:
                print(f"  SKIPPED: Project already exists with {len(existing_prompts)} prompt file(s)")
                print(f"  Location: {project_path}")
                return True  # Return True as this is not an error

        # Check for any example images (another indicator of completed project)
        existing_images = list(project_path.glob("example_*"))
        if existing_images:
            print(f"  SKIPPED: Project already exists with {len(existing_images)} example image(s)")
            print(f"  Location: {project_path}")
            return True

        # Check for .civitai.info file
        existing_info = list(project_path.glob(f"*{LORA_PROJECT_STRUCTURE_INFO_EXTENSION}"))
        if existing_info:
            print("  SKIPPED: Project already exists with .civitai.info file")
            print(f"  Location: {project_path}")
            return True

    try:
        # Create main project folder
        project_path.mkdir(parents=True, exist_ok=True)
        print(f"Created project folder: {project_path}")

        # Copy .info file if it exists
        if info_data:
            info_dest = project_path / f"{project_name}{LORA_PROJECT_STRUCTURE_INFO_EXTENSION}"
            with open(info_dest, 'w', encoding='utf-8') as f:
                json.dump(info_data, f, indent=2)
            print("Copied .info file to project")

        # Create prompt subfolder
        prompt_folder = project_path / "prompt"
        prompt_folder.mkdir(exist_ok=True)

        # Extract prompts from info file and download images
        if info_data and 'images' in info_data:
            images = info_data['images'][:LORA_PROJECT_STRUCTURE_MAX_IMAGES_PER_LORA]  # Limit images
            print(f"Found {len(images)} example images in info file")

            all_prompts = []

            for idx, image_info in enumerate(images, 1):
                url = image_info.get('url')
                if not url:
                    continue

                # Extract prompt from info file metadata first
                prompt = ""
                negative_prompt = ""
                meta = image_info.get('meta', {})

                if meta and 'prompt' in meta:
                    prompt = meta.get('prompt', '')
                    negative_prompt = meta.get('negativePrompt', '')
                    print(f"\n  [{idx}/{len(images)}] Found prompt in info: {prompt[:80]}...")
                else:
                    print(f"\n  [{idx}/{len(images)}] No prompt in info metadata")

                # Download image
                print(f"  Downloading image from: {url[:80]}...")
                image_filename = f"example_{idx:02d}"
                image_path = project_path / image_filename

                # Add delay before download to be respectful to servers
                if idx > 1:  # Don't delay on first image
                    print(f"  Waiting {LORA_PROJECT_STRUCTURE_DOWNLOAD_DELAY_SECONDS}s before download...")
                    time.sleep(LORA_PROJECT_STRUCTURE_DOWNLOAD_DELAY_SECONDS)

                downloaded_path = download_lora_structure_media(url, str(image_path))

                if downloaded_path:
                    print(f"  Saved: {Path(downloaded_path).name}")

                    # If no prompt in info, try extracting from downloaded media
                    if not prompt:
                        print("  Extracting prompt from media file...")
                        prompt_data = extract_lora_structure_prompt_from_media(downloaded_path)
                        prompt = prompt_data['prompt']
                        negative_prompt = prompt_data['negative_prompt']

                        if prompt:
                            print(f"  Found prompt in image: {prompt[:80]}...")
                        else:
                            print("  No prompt metadata found")

                    # Store prompt if we have one
                    if prompt:
                        all_prompts.append({
                            'image': Path(downloaded_path).name,
                            'prompt': prompt,
                            'negative_prompt': negative_prompt,
                            'meta': meta  # Store full metadata for reference
                        })
                else:
                    print("  Failed to download image")
                    # Still save prompt if we have it from info
                    if prompt:
                        all_prompts.append({
                            'image': f"example_{idx:02d} (download failed)",
                            'prompt': prompt,
                            'negative_prompt': negative_prompt,
                            'meta': meta
                        })

            # Save each prompt to separate prompt_<affix> files
            if all_prompts:
                print(f"\n  Saving {len(all_prompts)} prompts to separate files...")

                for idx, prompt_info in enumerate(all_prompts, 1):
                    # Create filename: prompt_<affix>.md for first, prompt_<affix>_02.md, etc. for rest
                    if idx == 1:
                        prompt_filename = f"prompt_{safe_affix}.md"
                    else:
                        prompt_filename = f"prompt_{safe_affix}_{idx:02d}.md"

                    prompt_file = prompt_folder / prompt_filename

                    # Ensure LoRA tag is in the prompt
                    original_prompt = prompt_info['prompt']
                    final_prompt = ensure_lora_structure_tag_in_prompt(original_prompt, project_name)

                    # Log if we added the tag
                    if final_prompt != original_prompt:
                        print("  + Added LoRA tag to prompt")

                    # Write only the prompt text, nothing else
                    with open(prompt_file, 'w', encoding='utf-8') as f:
                        f.write(final_prompt)

                    print(f"  Saved: {prompt_filename}")

                print(f"\nSaved {len(all_prompts)} prompt files to /prompt/ folder")
            else:
                print("\nNo prompts found in info file or images")
        else:
            print(f"No .info file or no images found for {project_name}")

        # Create cover image from available media
        print("\n  Creating cover image...")
        create_lora_structure_cover_image(project_path, folder_name)

        # I2V workflow: extract input images from preview files
        if i2v_mode:
            print("\n  [I2V] Extracting input images from LoRA previews...")
            extract_lora_structure_input_images(project_path, lora_path)

        print("Project structure created successfully")
        return True

    except Exception as e:
        print(f"Error creating project structure: {e}")
        return False

def process_lora_structure_folder(input_folder: str, output_folder: str, progress_callback=None, i2v_mode=False, model_affix="flux"):
    """Process all LoRA files in input folder and create project structures."""
    print(f"\n{'='*80}")
    print("LORA PROJECT STRUCTURE GENERATOR")
    print(f"{'='*80}")
    print(f"Input folder: {input_folder}")
    print(f"Output folder: {output_folder}")
    print(f"Model affix: {model_affix}")
    print(f"sd-parsers available: {LORA_PROJECT_STRUCTURE_SD_PARSERS_AVAILABLE}")
    print(f"{'='*80}\n")

    # Find all LoRA files
    lora_files = find_lora_structure_model_files(input_folder)
    print(f"Found {len(lora_files)} LoRA files to process\n")

    if not lora_files:
        print("No LoRA files found in input folder!")
        return

    # Create output folder
    Path(output_folder).mkdir(parents=True, exist_ok=True)

    # Process each LoRA
    success_count = 0
    for idx, lora_path in enumerate(lora_files, 1):
        if progress_callback:
            progress_callback(f"Processing {idx}/{len(lora_files)}: {lora_path.name}",
                            idx, len(lora_files))

        # Load .info file
        info_data = load_lora_structure_info_file(lora_path)

        # Create project structure
        if create_lora_structure_project(lora_path, output_folder, info_data, progress_callback, i2v_mode=i2v_mode,
                                    model_affix=model_affix):
            success_count += 1

    print(f"\n{'='*80}")
    print("PROCESSING COMPLETE")
    print(f"{'='*80}")
    print(f"Successfully processed: {success_count}/{len(lora_files)} LoRAs")
    print(f"Output location: {output_folder}")
    print(f"{'='*80}\n")

#endregion


#region LOG
class LoraProjectStructureTextRedirector:
    """Thread-safe stdout sink that queues text for the Tk main thread."""

    def __init__(self, log_text_widget):
        self.log_text_widget = log_text_widget
        self.pending_log_text_queue = queue.Queue()

    def write(self, output_text):
        self.pending_log_text_queue.put(str(output_text))

    def flush(self):
        pass

    def flush_pending_output(self):
        """Write queued text to the log widget. Must run in the Tk main thread."""
        pending_output_parts = []
        while True:
            try:
                pending_output_parts.append(self.pending_log_text_queue.get_nowait())
            except queue.Empty:
                break
        if not pending_output_parts:
            return
        self.log_text_widget.insert(tk.END, ''.join(pending_output_parts))
        self.log_text_widget.see(tk.END)


class LoraProjectStructureOutputMultiplexer:
    """Stream multiplexer that redirects output to multiple destinations."""

    def __init__(self, *output_streams):
        if not output_streams:
            raise ValueError("At least one output stream must be provided")
        self.output_streams = output_streams

    def write(self, output_text):
        if not isinstance(output_text, str):
            output_text = str(output_text)
        for output_stream in self.output_streams:
            try:
                output_stream.write(output_text)
            except Exception as stream_write_error:
                print(
                    f"Warning: Failed to write to stream {output_stream}: {stream_write_error}",
                    file=sys.__stderr__,
                )

    def flush(self):
        for output_stream in self.output_streams:
            try:
                output_stream.flush()
            except Exception as stream_flush_error:
                print(
                    f"Warning: Failed to flush stream {output_stream}: {stream_flush_error}",
                    file=sys.__stderr__,
                )
#endregion


#region UI
class LoraProjectStructureGeneratorGUI:
    """GUI for LoRA project structure generator."""

    #region INIT
    def __init__(self):
        self.lora_structure_root_window = tk.Tk()
        self.lora_structure_root_window.title("LoRA Project Structure Generator")
        self.lora_structure_root_window.geometry("900x700")
        self.lora_structure_root_window.configure(bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR)

        self.input_folder_path_variable = tk.StringVar()
        self.output_folder_path_variable = tk.StringVar()
        self.wan22_mode_variable = tk.BooleanVar(value=False)
        self.i2v_mode_variable = tk.BooleanVar(value=False)
        self.model_affix_variable = tk.StringVar(value="flux")
        self.saved_operations_frame = None
        self.lora_structure_progress_label = None
        self.lora_structure_progress_bar = None
        self.generate_projects_button = None
        self.lora_structure_log_text_widget = None
        self.lora_structure_text_redirector = None

        self.configure_lora_structure_ui_styles()
        self.build_lora_structure_ui()
        self.poll_lora_structure_log_queue()
    #endregion

    #region STYLE
    def configure_lora_structure_ui_styles(self):
        """Configure the clam ttk theme and project dark widget colors."""
        lora_structure_ttk_style = ttk.Style(self.lora_structure_root_window)
        lora_structure_ttk_style.theme_use('clam')
        lora_structure_ttk_style.configure(
            'TFrame',
            background=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
        )
        lora_structure_ttk_style.configure(
            'TLabel',
            background=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
            foreground=LORA_PROJECT_STRUCTURE_STATIC_LABEL_FG_COLOR,
        )
        lora_structure_ttk_style.configure(
            'TEntry',
            fieldbackground=LORA_PROJECT_STRUCTURE_INPUT_FIELD_BG_COLOR,
            foreground=LORA_PROJECT_STRUCTURE_INPUT_FIELD_FG_COLOR,
            insertcolor=LORA_PROJECT_STRUCTURE_INPUT_FIELD_FG_COLOR,
        )
        lora_structure_ttk_style.map(
            'TEntry',
            fieldbackground=[('disabled', '#222222')],
            foreground=[('disabled', '#666666')],
        )

        for button_category_name, button_category_colors in LORA_PROJECT_STRUCTURE_BUTTON_CATEGORY_COLORS.items():
            normal_color, active_color, pressed_color = button_category_colors
            button_style_name = f'{button_category_name}.TButton'
            lora_structure_ttk_style.configure(
                button_style_name,
                background=normal_color,
                foreground=LORA_PROJECT_STRUCTURE_BUTTON_FG_COLOR,
                bordercolor='#222222',
                focusthickness=0,
                padding=(8, 3),
            )
            lora_structure_ttk_style.map(
                button_style_name,
                background=[('pressed', pressed_color), ('active', active_color), ('disabled', '#333333')],
                foreground=[('disabled', '#777777')],
            )

        lora_structure_ttk_style.configure(
            'TProgressbar',
            troughcolor=LORA_PROJECT_STRUCTURE_PROGRESSBAR_TROUGH_COLOR,
            background=LORA_PROJECT_STRUCTURE_SCROLLBAR_SLIDER_COLOR,
            bordercolor='#222222',
            lightcolor=LORA_PROJECT_STRUCTURE_SCROLLBAR_SLIDER_COLOR,
            darkcolor=LORA_PROJECT_STRUCTURE_SCROLLBAR_SLIDER_COLOR,
        )
        lora_structure_ttk_style.configure(
            'TScrollbar',
            background=LORA_PROJECT_STRUCTURE_SCROLLBAR_SLIDER_COLOR,
            troughcolor=LORA_PROJECT_STRUCTURE_SCROLLBAR_TROUGH_COLOR,
            arrowcolor=LORA_PROJECT_STRUCTURE_SCROLLBAR_SLIDER_COLOR,
            bordercolor=LORA_PROJECT_STRUCTURE_SCROLLBAR_TROUGH_COLOR,
            darkcolor=LORA_PROJECT_STRUCTURE_SCROLLBAR_SLIDER_COLOR,
            lightcolor=LORA_PROJECT_STRUCTURE_SCROLLBAR_SLIDER_COLOR,
        )
        lora_structure_ttk_style.map(
            'TScrollbar',
            background=[
                ('pressed', '#0f6fe0'),
                ('active', LORA_PROJECT_STRUCTURE_SCROLLBAR_SLIDER_ACTIVE_COLOR),
                ('disabled', '#444444'),
            ],
            arrowcolor=[('disabled', '#444444')],
        )

    @staticmethod
    def create_lora_structure_state_toggle(parent_widget, toggle_text, toggle_bool_variable):
        """Create a solid red/green toggle face driven by the variable trace."""
        lora_structure_toggle_widget = tk.Checkbutton(
            parent_widget,
            text=toggle_text,
            variable=toggle_bool_variable,
            indicatoron=False,
            bg=LORA_PROJECT_STRUCTURE_TOGGLE_OFF_BG_COLOR,
            fg=LORA_PROJECT_STRUCTURE_TOGGLE_TEXT_COLOR,
            activebackground=LORA_PROJECT_STRUCTURE_TOGGLE_OFF_BG_COLOR,
            activeforeground=LORA_PROJECT_STRUCTURE_TOGGLE_TEXT_COLOR,
            selectcolor=LORA_PROJECT_STRUCTURE_TOGGLE_ON_BG_COLOR,
            font=('Segoe UI', 9, 'bold'),
            padx=10,
            pady=3,
            bd=1,
            relief=tk.RAISED,
            cursor='hand2',
        )

        def refresh_lora_structure_toggle_face(*_trace_args):
            lora_structure_toggle_is_on = bool(toggle_bool_variable.get())
            lora_structure_toggle_widget.configure(
                bg=LORA_PROJECT_STRUCTURE_TOGGLE_ON_BG_COLOR if lora_structure_toggle_is_on else LORA_PROJECT_STRUCTURE_TOGGLE_OFF_BG_COLOR,
                activebackground=LORA_PROJECT_STRUCTURE_TOGGLE_ON_BG_COLOR if lora_structure_toggle_is_on else LORA_PROJECT_STRUCTURE_TOGGLE_OFF_BG_COLOR,
            )

        toggle_bool_variable.trace_add('write', refresh_lora_structure_toggle_face)
        lora_structure_toggle_widget.after_idle(refresh_lora_structure_toggle_face)
        return lora_structure_toggle_widget
    #endregion

    #region BUILD
    def build_lora_structure_ui(self):
        """Setup the GUI layout."""
        # Title
        title_label = tk.Label(
            self.lora_structure_root_window,
            text="LoRA Project Structure Generator",
            font=("Arial", 16, "bold"),
            bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
            fg=LORA_PROJECT_STRUCTURE_TITLE_LABEL_FG_COLOR,
        )
        title_label.pack(pady=10)

        # Description
        description_label = tk.Label(
            self.lora_structure_root_window,
            text="Generate project folders from LoRA .info files with image downloads and prompt extraction",
            font=("Arial", 10),
            bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
            fg=LORA_PROJECT_STRUCTURE_STATIC_LABEL_FG_COLOR,
        )
        description_label.pack(pady=5)

        # Input folder selection
        input_folder_frame = tk.Frame(self.lora_structure_root_window, bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR)
        input_folder_frame.pack(pady=10, padx=20, fill='x')

        input_folder_label = tk.Label(
            input_folder_frame,
            text="Input Folder (LoRAs):",
            bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
            fg=LORA_PROJECT_STRUCTURE_STATIC_LABEL_FG_COLOR,
            width=20,
            anchor='w',
        )
        input_folder_label.pack(side='left')
        input_folder_entry = ttk.Entry(
            input_folder_frame,
            textvariable=self.input_folder_path_variable,
            width=50,
        )
        input_folder_entry.pack(side='left', padx=5)
        browse_input_button = ttk.Button(
            input_folder_frame,
            text="Browse",
            command=self.browse_lora_structure_input_folder,
            style='transport.TButton',
        )
        browse_input_button.pack(side='left')

        # Output folder selection
        output_folder_frame = tk.Frame(self.lora_structure_root_window, bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR)
        output_folder_frame.pack(pady=10, padx=20, fill='x')

        output_folder_label = tk.Label(
            output_folder_frame,
            text="Output Folder (Projects):",
            bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
            fg=LORA_PROJECT_STRUCTURE_STATIC_LABEL_FG_COLOR,
            width=20,
            anchor='w',
        )
        output_folder_label.pack(side='left')
        output_folder_entry = ttk.Entry(
            output_folder_frame,
            textvariable=self.output_folder_path_variable,
            width=50,
        )
        output_folder_entry.pack(side='left', padx=5)
        browse_output_button = ttk.Button(
            output_folder_frame,
            text="Browse",
            command=self.browse_lora_structure_output_folder,
            style='transport.TButton',
        )
        browse_output_button.pack(side='left')

        # Mode selection frame
        mode_selection_frame = tk.Frame(self.lora_structure_root_window, bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR)
        mode_selection_frame.pack(pady=10, padx=20, fill='x')

        self.wan22_mode_toggle_widget = self.create_lora_structure_state_toggle(
            mode_selection_frame,
            "Wan2.2 LoRA Pairs Mode (detects HIGH/LOW pairs, creates single project per pair)",
            self.wan22_mode_variable,
        )
        self.wan22_mode_toggle_widget.pack(side='left')

        # I2V mode selection frame
        i2v_mode_frame = tk.Frame(self.lora_structure_root_window, bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR)
        i2v_mode_frame.pack(pady=5, padx=20, fill='x')

        self.i2v_mode_toggle_widget = self.create_lora_structure_state_toggle(
            i2v_mode_frame,
            "I2V Workflow Mode (creates input/ folder from LoRA preview images/videos)",
            self.i2v_mode_variable,
        )
        self.i2v_mode_toggle_widget.pack(side='left')

        # Model affix input (used as the prompt filename affix in standard mode)
        affix_input_frame = tk.Frame(self.lora_structure_root_window, bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR)
        affix_input_frame.pack(pady=5, padx=20, fill='x')

        affix_input_label = tk.Label(
            affix_input_frame,
            text="Model Affix (prompt filename):",
            bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
            fg=LORA_PROJECT_STRUCTURE_STATIC_LABEL_FG_COLOR,
            width=28,
            anchor='w',
        )
        affix_input_label.pack(side='left')
        model_affix_entry = ttk.Entry(
            affix_input_frame,
            textvariable=self.model_affix_variable,
            width=20,
        )
        model_affix_entry.pack(side='left', padx=5)
        affix_hint_label = tk.Label(
            affix_input_frame,
            text="(e.g. flux, krea2) - used in standard mode for prompt_<affix>.md filenames",
            bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
            fg=LORA_PROJECT_STRUCTURE_MUTED_LABEL_FG_COLOR,
            font=("Arial", 9),
        )
        affix_hint_label.pack(side='left', padx=5)

        # Saved operations
        saved_operations_label_frame = tk.LabelFrame(
            self.lora_structure_root_window,
            text="Saved Operations",
            bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
            fg=LORA_PROJECT_STRUCTURE_STATIC_LABEL_FG_COLOR,
            font=("Arial", 10, "bold"),
        )
        saved_operations_label_frame.pack(pady=10, padx=20, fill='x')
        self.saved_operations_frame = saved_operations_label_frame
        self.refresh_saved_operations_ui()

        # Progress bar
        progress_frame = tk.Frame(self.lora_structure_root_window, bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR)
        progress_frame.pack(pady=10, padx=20, fill='x')

        self.lora_structure_progress_label = tk.Label(
            progress_frame,
            text="Ready",
            bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
            fg=LORA_PROJECT_STRUCTURE_STATIC_LABEL_FG_COLOR,
        )
        self.lora_structure_progress_label.pack()

        self.lora_structure_progress_bar = ttk.Progressbar(progress_frame, mode='determinate', length=800)
        self.lora_structure_progress_bar.pack(pady=5)

        # Generate button
        self.generate_projects_button = ttk.Button(
            self.lora_structure_root_window,
            text="Generate Project Structures",
            command=self.start_lora_structure_generation,
            style='analysis.TButton',
        )
        self.generate_projects_button.pack(pady=20)

        # Log area
        log_area_frame = tk.Frame(self.lora_structure_root_window, bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR)
        log_area_frame.pack(pady=10, padx=20, fill='both', expand=True)

        log_area_label = tk.Label(
            log_area_frame,
            text="Log:",
            bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
            fg=LORA_PROJECT_STRUCTURE_STATIC_LABEL_FG_COLOR,
            anchor='w',
        )
        log_area_label.pack()

        log_text_frame = tk.Frame(log_area_frame, bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR)
        log_text_frame.pack(fill='both', expand=True)
        self.lora_structure_log_text_widget = tk.Text(
            log_text_frame,
            height=20,
            wrap=tk.WORD,
            bg=LORA_PROJECT_STRUCTURE_INPUT_FIELD_BG_COLOR,
            fg=LORA_PROJECT_STRUCTURE_INPUT_FIELD_FG_COLOR,
            insertbackground=LORA_PROJECT_STRUCTURE_INPUT_FIELD_FG_COLOR,
            selectbackground=LORA_PROJECT_STRUCTURE_INPUT_SELECT_BG_COLOR,
            selectforeground='#ffffff',
            highlightthickness=0,
            relief=tk.FLAT,
            font=("Consolas", 9),
        )
        log_text_scrollbar = ttk.Scrollbar(
            log_text_frame,
            orient=tk.VERTICAL,
            command=self.lora_structure_log_text_widget.yview,
        )
        self.lora_structure_log_text_widget.configure(yscrollcommand=log_text_scrollbar.set)
        log_text_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.lora_structure_log_text_widget.pack(side=tk.LEFT, expand=True, fill='both')

        # Redirect stdout to the visible log while preserving console output
        self.lora_structure_text_redirector = LoraProjectStructureTextRedirector(self.lora_structure_log_text_widget)
        sys.stdout = LoraProjectStructureOutputMultiplexer(
            self.lora_structure_text_redirector,
            sys.stdout,
        )
    #endregion

    #region OPS
    def poll_lora_structure_log_queue(self):
        """Drain queued worker-thread log text on the Tk main thread."""
        if self.lora_structure_text_redirector is not None:
            self.lora_structure_text_redirector.flush_pending_output()
        self.lora_structure_root_window.after(50, self.poll_lora_structure_log_queue)

    def browse_lora_structure_input_folder(self):
        """Browse for input folder."""
        selected_input_folder = filedialog.askdirectory(title="Select Input Folder (containing LoRAs)")
        if selected_input_folder:
            self.input_folder_path_variable.set(selected_input_folder)

    def browse_lora_structure_output_folder(self):
        """Browse for output folder."""
        selected_output_folder = filedialog.askdirectory(title="Select Output Folder (for project structures)")
        if selected_output_folder:
            self.output_folder_path_variable.set(selected_output_folder)

    def update_lora_structure_progress(self, progress_message_text, current_progress_count, total_progress_count):
        """Update progress bar and label (safe to call from the worker thread)."""
        def apply_progress_update():
            self.lora_structure_progress_label.config(text=progress_message_text)
            self.lora_structure_progress_bar['value'] = (current_progress_count / total_progress_count) * 100
        self.lora_structure_root_window.after(0, apply_progress_update)

    def start_lora_structure_generation(self):
        """Start the generation process in a separate thread."""
        input_folder_path = self.input_folder_path_variable.get()
        output_folder_path = self.output_folder_path_variable.get()

        if not input_folder_path or not output_folder_path:
            print("ERROR: Please select both input and output folders!")
            return

        if not os.path.exists(input_folder_path):
            print(f"ERROR: Input folder does not exist: {input_folder_path}")
            return

        # Save operation for quick relaunch
        add_lora_structure_saved_operation(
            input_folder_path,
            output_folder_path,
            self.wan22_mode_variable.get(),
            self.i2v_mode_variable.get(),
            model_affix=self.model_affix_variable.get(),
        )
        self.refresh_saved_operations_ui()

        # Disable button during processing
        self.generate_projects_button.state(['disabled'])
        self.lora_structure_progress_bar['value'] = 0

        # Run in separate thread
        generation_worker_thread = Thread(
            target=self.run_lora_structure_generation_worker,
            args=(input_folder_path, output_folder_path, self.i2v_mode_variable.get(), self.model_affix_variable.get()),
        )
        generation_worker_thread.daemon = True
        generation_worker_thread.start()

    def run_lora_structure_generation_worker(self, input_folder_path, output_folder_path, i2v_mode_enabled, model_affix_name="flux"):
        """Run the generation process."""
        try:
            if self.wan22_mode_variable.get():
                # Wan2.2 LoRA pairs mode
                process_lora_structure_wan22_folder(
                    input_folder_path,
                    output_folder_path,
                    self.update_lora_structure_progress,
                    i2v_mode=i2v_mode_enabled,
                )
            else:
                # Standard mode
                process_lora_structure_folder(
                    input_folder_path,
                    output_folder_path,
                    self.update_lora_structure_progress,
                    i2v_mode=i2v_mode_enabled,
                    model_affix=model_affix_name,
                )
        except Exception as generation_error:
            print(f"\nERROR: {generation_error}")
            import traceback
            traceback.print_exc()
        finally:
            def apply_generation_completion():
                self.generate_projects_button.state(['!disabled'])
                self.lora_structure_progress_label.config(text="Complete!")
            self.lora_structure_root_window.after(0, apply_generation_completion)

    def refresh_saved_operations_ui(self):
        """Rebuild the saved operations UI list."""
        if not self.saved_operations_frame:
            return
        for saved_ops_child_widget in self.saved_operations_frame.winfo_children():
            saved_ops_child_widget.destroy()

        saved_operation_entries = load_lora_structure_settings()
        if not saved_operation_entries:
            empty_saved_ops_label = tk.Label(
                self.saved_operations_frame,
                text="No saved operations yet. Run a generation to save one.",
                bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
                fg=LORA_PROJECT_STRUCTURE_MUTED_LABEL_FG_COLOR,
                font=("Arial", 9),
            )
            empty_saved_ops_label.pack(pady=5)
            return

        for saved_operation_index, saved_operation_entry in enumerate(saved_operation_entries):
            saved_operation_row = tk.Frame(self.saved_operations_frame, bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR)
            saved_operation_row.pack(fill='x', pady=2)

            entry_input_folder = saved_operation_entry.get('input_folder', '')
            entry_output_folder = saved_operation_entry.get('output_folder', '')
            entry_wan22_mode = saved_operation_entry.get('wan22_mode', False)
            entry_i2v_mode = saved_operation_entry.get('i2v_mode', False)
            entry_model_affix = saved_operation_entry.get('model_affix', 'flux')
            entry_mode_suffix_text = ""
            if entry_wan22_mode:
                entry_mode_suffix_text += " [Wan2.2]"
            if entry_i2v_mode:
                entry_mode_suffix_text += " [I2V]"
            entry_mode_suffix_text += f" [{entry_model_affix}]"

            display_input_folder = (entry_input_folder[:28] + '...') if len(entry_input_folder) > 31 else entry_input_folder
            display_output_folder = (entry_output_folder[:28] + '...') if len(entry_output_folder) > 31 else entry_output_folder

            saved_operation_label_text = f"{saved_operation_index + 1}. {display_input_folder}  ->  {display_output_folder}{entry_mode_suffix_text}"
            saved_operation_label = tk.Label(
                saved_operation_row,
                text=saved_operation_label_text,
                bg=LORA_PROJECT_STRUCTURE_WINDOW_BG_COLOR,
                fg=LORA_PROJECT_STRUCTURE_STATIC_LABEL_FG_COLOR,
                font=("Consolas", 9),
                anchor='w',
            )
            saved_operation_label.pack(side='left', fill='x', expand=True)

            relaunch_operation_button = ttk.Button(
                saved_operation_row,
                text="Relaunch",
                command=lambda entry_to_relaunch=saved_operation_entry: self.relaunch_saved_operation(entry_to_relaunch),
                style='transport.TButton',
            )
            relaunch_operation_button.pack(side='right', padx=5)

    def relaunch_saved_operation(self, saved_operation_entry):
        """Relaunch a saved operation."""
        input_folder_path = saved_operation_entry.get('input_folder', '')
        output_folder_path = saved_operation_entry.get('output_folder', '')
        entry_wan22_mode = saved_operation_entry.get('wan22_mode', False)
        entry_i2v_mode = saved_operation_entry.get('i2v_mode', False)
        entry_model_affix = saved_operation_entry.get('model_affix', 'flux')

        if not input_folder_path or not output_folder_path:
            print("ERROR: Saved operation is missing folder paths.")
            return

        if not os.path.exists(input_folder_path):
            print(f"ERROR: Saved input folder no longer exists: {input_folder_path}")
            return

        if not os.path.exists(output_folder_path):
            print(f"ERROR: Saved output folder no longer exists: {output_folder_path}")
            return

        self.input_folder_path_variable.set(input_folder_path)
        self.output_folder_path_variable.set(output_folder_path)
        self.wan22_mode_variable.set(entry_wan22_mode)
        self.i2v_mode_variable.set(entry_i2v_mode)
        self.model_affix_variable.set(entry_model_affix)

        relaunch_mode_labels = []
        if entry_wan22_mode:
            relaunch_mode_labels.append("Wan2.2 mode")
        if entry_i2v_mode:
            relaunch_mode_labels.append("I2V mode")
        relaunch_mode_labels.append(f"affix={entry_model_affix}")
        relaunch_mode_text = f" ({', '.join(relaunch_mode_labels)})" if relaunch_mode_labels else ""

        print(f"Relaunching: {input_folder_path} -> {output_folder_path}{relaunch_mode_text}")
        self.start_lora_structure_generation()
    #endregion

    def run(self):
        """Start the GUI main loop."""
        self.lora_structure_root_window.mainloop()
#endregion


#region ENTRY
def run_lora_project_structure_gui():
    lora_structure_application = LoraProjectStructureGeneratorGUI()
    lora_structure_application.run()


if __name__ == "__main__":
    run_lora_project_structure_gui()
#endregion
