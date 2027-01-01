"""
IMAGE DECOMPOSITION PIPELINE
Full pipeline for decomposing images into character layers and background using ComfyUI.

PIPELINE STEPS:
1. SAM3 Segmentation: Detect and extract characters from image using GroundingDINO + SAM
2. Background Infill: Fill the background where characters were removed
3. Moondream VLM: Generate text prompts for each extracted layer (characters + background)

OUTPUT STRUCTURE:
  original_image.png
  original_image_decomposed/
    character_0.png          (RGBA cutout)
    character_0_mask.png     (binary mask)
    character_1.png          (RGBA cutout)
    character_1_mask.png     (binary mask)
    background.png           (infilled background)
    background_mask.png      (background mask)
    prompts/
      character_0_prompt.txt
      character_1_prompt.txt
      background_prompt.txt
      combined_prompt.txt
    metadata.json            (pipeline metadata)

USAGE:
  python image_decomposition_pipeline.py --image path/to/image.png
  python image_decomposition_pipeline.py --folder path/to/folder
  python image_decomposition_pipeline.py --image path/to/image.png --comfyui-url http://127.0.0.1:8188

STATUS:: untested
VERSION:: 20270101
DESCRIPTIONSHORT:: CLI pipeline that decomposes images into character layers plus background through a local ComfyUI server.
DESCRIPTIONLONG:: Command-line pipeline that runs SAM3 character segmentation, background infill, and Moondream VLM prompt generation workflows through the ComfyUI API: uploads a source image, extracts character masks, splits multi-character masks into individual components with OpenCV connected components, cuts out RGBA character layers, infills the background, generates text prompts for every layer, and writes a decomposed output folder with masks, prompts, and metadata JSON.
NAMESHORT:: Decomposition Pipeline
NAMELONG:: IMAGE Decomposition Pipeline
"""

#region IMPORT

import sys
import os
import json
import time
import copy
import argparse
import numpy as np
from datetime import datetime
from io import BytesIO
from PIL import Image

try:
    import cv2
    IMAGE_DECOMPOSITION_HAS_CV2 = True
except ImportError:
    IMAGE_DECOMPOSITION_HAS_CV2 = False

import requests
#endregion


#region CONST

# ComfyUI API Configuration
IMAGE_DECOMPOSITION_COMFYUI_API_URL = "http://127.0.0.1:8188"
IMAGE_DECOMPOSITION_COMFYUI_UPLOAD_URL = f"{IMAGE_DECOMPOSITION_COMFYUI_API_URL}/upload/image"
IMAGE_DECOMPOSITION_COMFYUI_PROMPT_URL = f"{IMAGE_DECOMPOSITION_COMFYUI_API_URL}/prompt"
IMAGE_DECOMPOSITION_COMFYUI_HISTORY_URL = f"{IMAGE_DECOMPOSITION_COMFYUI_API_URL}/history"
IMAGE_DECOMPOSITION_COMFYUI_VIEW_URL = f"{IMAGE_DECOMPOSITION_COMFYUI_API_URL}/view"

# Workflow file paths
IMAGE_DECOMPOSITION_WORKFLOWS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "workflows")
IMAGE_DECOMPOSITION_WORKFLOW_SAM3 = os.path.join(IMAGE_DECOMPOSITION_WORKFLOWS_DIR, "sam3_segment_characters.json")
IMAGE_DECOMPOSITION_WORKFLOW_INFILL = os.path.join(IMAGE_DECOMPOSITION_WORKFLOWS_DIR, "infill_background_clean.json")
IMAGE_DECOMPOSITION_WORKFLOW_MOONDREAM = os.path.join(IMAGE_DECOMPOSITION_WORKFLOWS_DIR, "moondream_generate_prompt.json")
#endregion


#region API

class ImageDecompositionComfyUIClient:
    """Client for interacting with ComfyUI API"""

    def __init__(self, api_url=IMAGE_DECOMPOSITION_COMFYUI_API_URL):
        self.api_url = api_url
        self.upload_url = f"{api_url}/upload/image"
        self.prompt_url = f"{api_url}/prompt"
        self.history_url = f"{api_url}/history"
        self.view_url = f"{api_url}/view"

    def check_connection(self):
        """Check if ComfyUI server is running"""
        try:
            response = requests.get(f"{self.api_url}/system_stats", timeout=5)
            return response.status_code == 200
        except Exception:
            return False

    def upload_image(self, image_path):
        """Upload image to ComfyUI and return the filename"""
        try:
            with open(image_path, "rb") as f:
                files = {"image": f}
                response = requests.post(self.upload_url, files=files)
                if response.status_code == 200:
                    result = response.json()
                    return result.get("name", None)
        except Exception as e:
            print(f"  Error uploading image: {e}")
        return None

    def upload_pil_image(self, pil_image, filename="temp_upload.png"):
        """Upload a PIL Image to ComfyUI"""
        try:
            buffer = BytesIO()
            pil_image.save(buffer, format="PNG")
            buffer.seek(0)
            files = {"image": (filename, buffer, "image/png")}
            response = requests.post(self.upload_url, files=files)
            if response.status_code == 200:
                result = response.json()
                return result.get("name", None)
        except Exception as e:
            print(f"  Error uploading PIL image: {e}")
        return None

    def queue_prompt(self, workflow):
        """Queue a workflow prompt and return the prompt ID or error"""
        try:
            payload = {"prompt": workflow}
            response = requests.post(self.prompt_url, json=payload)
            result = response.json()

            if "error" in result:
                error_info = result["error"]
                error_msg = f"ComfyUI Error: {error_info.get('message', 'Unknown error')}"
                if "details" in error_info:
                    error_msg += f"\n  Details: {error_info['details']}"
                return {"error": error_msg}

            if response.status_code == 200:
                return {"prompt_id": result.get("prompt_id")}
            else:
                return {"error": f"HTTP {response.status_code}: {result}"}

        except Exception as e:
            return {"error": f"Exception queuing prompt: {str(e)}"}

    def get_history(self, prompt_id):
        """Get execution history for a prompt ID"""
        try:
            response = requests.get(f"{self.history_url}/{prompt_id}")
            if response.status_code == 200:
                return response.json()
        except Exception as e:
            print(f"  Error getting history: {e}")
        return None

    def download_image(self, filename, subfolder="", folder_type="output"):
        """Download an image from ComfyUI output"""
        try:
            params = {
                "filename": filename,
                "subfolder": subfolder,
                "type": folder_type,
            }
            response = requests.get(self.view_url, params=params)
            if response.status_code == 200:
                return Image.open(BytesIO(response.content))
        except Exception as e:
            print(f"  Error downloading image: {e}")
        return None

    def wait_for_completion(self, prompt_id, timeout=300, log_prefix=""):
        """Wait for a prompt to complete execution"""
        start_time = time.time()
        while time.time() - start_time < timeout:
            history = self.get_history(prompt_id)
            if history and prompt_id in history:
                elapsed = int(time.time() - start_time)
                print(f"  {log_prefix}Completed in {elapsed}s")
                return history[prompt_id]
            elapsed = int(time.time() - start_time)
            if elapsed % 5 == 0 and elapsed > 0:
                print(f"  {log_prefix}Processing... ({elapsed}s)")
            time.sleep(1)
        return None

    def get_text_output(self, history_data):
        """Extract text/string outputs from history data (for Moondream text outputs)"""
        texts = {}
        outputs = history_data.get("outputs", {})
        for node_id, node_output in outputs.items():
            if "text" in node_output:
                for text_data in node_output["text"]:
                    text_value = text_data.get("text", "") if isinstance(text_data, dict) else str(text_data)
                    texts[node_id] = text_value
            elif "gifs" in node_output:
                # Some text outputs come as display items
                pass
        return texts
#endregion


#region UTIL

def load_decomposition_workflow(workflow_path):
    """Load a workflow JSON file and return the workflow dict"""
    with open(workflow_path, "r") as f:
        data = json.load(f)

    if "workflow" in data:
        return data["workflow"], data
    elif "nodes" in data and isinstance(data["nodes"], list):
        # UI format - would need conversion, not supported in pipeline
        print(f"  ERROR: Workflow {workflow_path} is in UI format. Need API format.")
        return None, data
    else:
        return data, data


def update_decomposition_loadimage_node(workflow, image_filename):
    """Update all LoadImage nodes in a workflow with the given image filename"""
    workflow = copy.deepcopy(workflow)
    for node_id, node_data in workflow.items():
        if isinstance(node_data, dict) and node_data.get("class_type") == "LoadImage":
            if "inputs" in node_data:
                node_data["inputs"]["image"] = image_filename
    return workflow


def extract_decomposition_output_images(history_data, api_client):
    """Extract all output images from history data"""
    results = []
    outputs = history_data.get("outputs", {})
    for node_id, node_output in outputs.items():
        if "images" in node_output:
            for img_data in node_output["images"]:
                filename = img_data.get("filename")
                subfolder = img_data.get("subfolder", "")
                if filename:
                    image = api_client.download_image(filename, subfolder)
                    if image:
                        results.append({
                            "node_id": node_id,
                            "filename": filename,
                            "image": image,
                        })
    return results


def separate_decomposition_masks_and_images(output_images):
    """Separate output images into masks and regular images based on filename"""
    masks = []
    images = []
    for item in output_images:
        fname = item["filename"].lower()
        if "mask" in fname:
            masks.append(item)
        else:
            images.append(item)
    return images, masks


def split_decomposition_character_masks(mask_image, min_area_ratio=0.01):
    """
    Split a multi-character mask into individual character masks using connected components.
    Returns list of (index, mask_pil) tuples.
    """
    mask_gray = mask_image.convert("L")
    mask_np = np.array(mask_gray)

    # Threshold to binary
    _, binary = cv2.threshold(mask_np, 127, 255, cv2.THRESH_BINARY)

    # Find connected components
    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(binary, connectivity=8)

    total_area = mask_np.shape[0] * mask_np.shape[1]
    min_area = total_area * min_area_ratio

    characters = []
    char_index = 0
    for i in range(1, num_labels):  # Skip background (0)
        area = stats[i, cv2.CC_STAT_AREA]
        if area < min_area:
            continue

        char_mask = np.zeros_like(mask_np)
        char_mask[labels == i] = 255
        char_mask_pil = Image.fromarray(char_mask, mode="L")
        characters.append((char_index, char_mask_pil))
        char_index += 1

    return characters


def apply_decomposition_mask_to_image(image, mask):
    """Apply a mask to an image, producing an RGBA result with transparency"""
    rgba = image.convert("RGBA")
    mask_l = mask.convert("L")
    rgba.putalpha(mask_l)
    return rgba


def save_decomposition_prompt_file(filepath, prompt_text):
    """Save a prompt text to a file"""
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(prompt_text)
#endregion


#region STEPS

def run_decomposition_sam3_segmentation(api_client, image_filename, log_prefix=""):
    """Step 1: Run SAM3 segmentation workflow to detect and extract characters"""
    print(f"\n{'='*60}")
    print("STEP 1: SAM3 Character Segmentation")
    print(f"{'='*60}")

    workflow, meta = load_decomposition_workflow(IMAGE_DECOMPOSITION_WORKFLOW_SAM3)
    if not workflow:
        return None

    workflow = update_decomposition_loadimage_node(workflow, image_filename)

    print(f"  {log_prefix}Queuing SAM3 segmentation workflow...")
    result = api_client.queue_prompt(workflow)

    if "error" in result:
        print(f"  ERROR: {result['error']}")
        return None

    prompt_id = result["prompt_id"]
    print(f"  {log_prefix}Prompt ID: {prompt_id}")

    history = api_client.wait_for_completion(prompt_id, timeout=300, log_prefix=log_prefix)
    if not history:
        print("  ERROR: Timeout waiting for SAM3 segmentation")
        return None

    output_images = extract_decomposition_output_images(history, api_client)
    images, masks = separate_decomposition_masks_and_images(output_images)

    print(f"  {log_prefix}Extracted {len(images)} images and {len(masks)} masks")

    # Find the character mask
    character_mask = None
    character_cutout = None
    for mask_item in masks:
        if "character" in mask_item["filename"].lower() and "visual" not in mask_item["filename"].lower():
            character_mask = mask_item["image"]
            print(f"  {log_prefix}Found character mask: {mask_item['filename']}")
    for image_item in images:
        if "character" in image_item["filename"].lower() or "cutout" in image_item["filename"].lower():
            character_cutout = image_item["image"]
            print(f"  {log_prefix}Found character cutout: {image_item['filename']}")

    return {
        "character_mask": character_mask,
        "character_cutout": character_cutout,
        "all_masks": masks,
        "all_images": images,
    }


def run_decomposition_background_infill(api_client, image_filename, mask_filename, log_prefix=""):
    """Step 2: Run background infill workflow to fill where characters were"""
    print(f"\n{'='*60}")
    print("STEP 2: Background Infill")
    print(f"{'='*60}")

    workflow, meta = load_decomposition_workflow(IMAGE_DECOMPOSITION_WORKFLOW_INFILL)
    if not workflow:
        return None

    # Update both LoadImage nodes: node 1 = original image, node 2 = character mask
    workflow = copy.deepcopy(workflow)
    for node_id, node_data in workflow.items():
        if isinstance(node_data, dict) and node_data.get("class_type") == "LoadImage":
            if "inputs" in node_data:
                # First LoadImage gets the original, second gets the mask
                if node_id == "1":
                    node_data["inputs"]["image"] = image_filename
                    print(f"  {log_prefix}Set node {node_id} (original image) to: {image_filename}")
                elif node_id == "2":
                    node_data["inputs"]["image"] = mask_filename
                    print(f"  {log_prefix}Set node {node_id} (character mask) to: {mask_filename}")

    print(f"  {log_prefix}Queuing background infill workflow...")
    result = api_client.queue_prompt(workflow)

    if "error" in result:
        print(f"  ERROR: {result['error']}")
        return None

    prompt_id = result["prompt_id"]
    print(f"  {log_prefix}Prompt ID: {prompt_id}")

    history = api_client.wait_for_completion(prompt_id, timeout=600, log_prefix=log_prefix)
    if not history:
        print("  ERROR: Timeout waiting for background infill")
        return None

    output_images = extract_decomposition_output_images(history, api_client)
    images, masks = separate_decomposition_masks_and_images(output_images)

    print(f"  {log_prefix}Extracted {len(images)} images and {len(masks)} masks")

    background_image = None
    background_mask = None
    for image_item in images:
        if "background" in image_item["filename"].lower() or "infill" in image_item["filename"].lower():
            background_image = image_item["image"]
            print(f"  {log_prefix}Found background image: {image_item['filename']}")
    for mask_item in masks:
        if "background" in mask_item["filename"].lower():
            background_mask = mask_item["image"]
            print(f"  {log_prefix}Found background mask: {mask_item['filename']}")

    return {
        "background_image": background_image,
        "background_mask": background_mask,
    }


def run_decomposition_moondream_caption(api_client, image_filename, log_prefix=""):
    """Step 3: Run Moondream VLM to generate a text prompt from an image"""
    print(f"\n{'='*60}")
    print("STEP 3: Moondream VLM Prompt Generation")
    print(f"{'='*60}")

    workflow, meta = load_decomposition_workflow(IMAGE_DECOMPOSITION_WORKFLOW_MOONDREAM)
    if not workflow:
        return None

    workflow = update_decomposition_loadimage_node(workflow, image_filename)

    print(f"  {log_prefix}Queuing Moondream caption workflow...")
    result = api_client.queue_prompt(workflow)

    if "error" in result:
        print(f"  ERROR: {result['error']}")
        return None

    prompt_id = result["prompt_id"]
    print(f"  {log_prefix}Prompt ID: {prompt_id}")

    history = api_client.wait_for_completion(prompt_id, timeout=120, log_prefix=log_prefix)
    if not history:
        print("  ERROR: Timeout waiting for Moondream caption")
        return None

    # Try to extract text outputs
    text_outputs = api_client.get_text_output(history)

    # Also check for output images that might contain text (some Moondream nodes output as preview)
    _ = extract_decomposition_output_images(history, api_client)

    prompts = {}
    for node_id, text in text_outputs.items():
        prompts[node_id] = text
        print(f"  {log_prefix}Node {node_id}: {text[:100]}...")

    # If no text outputs found, try to get from output node mapping
    if not prompts and meta:
        output_nodes = meta.get("output_nodes", {})
        for name, node_id in output_nodes.items():
            if node_id in text_outputs:
                prompts[name] = text_outputs[node_id]

    return prompts


def combine_decomposition_prompts(prompts_dict):
    """Combine multiple Moondream prompt outputs into a single comprehensive prompt"""
    parts = []
    for key, text in prompts_dict.items():
        text = text.strip()
        if text:
            parts.append(text)

    if not parts:
        return ""

    combined = ". ".join(parts)
    return combined
#endregion


#region PIPELINE

def process_decomposition_single_image(api_client, image_path, output_base_dir=None):
    """
    Run the full decomposition pipeline on a single image.

    Args:
        api_client: ImageDecompositionComfyUIClient instance
        image_path: Path to the source image
        output_base_dir: Base directory for output (defaults to image's directory)

    Returns:
        dict with results or None on failure
    """
    image_name = os.path.splitext(os.path.basename(image_path))[0]
    image_dir = os.path.dirname(os.path.abspath(image_path))

    if output_base_dir is None:
        output_base_dir = image_dir

    # Create output subfolder: original_name_decomposed/
    output_dir = os.path.join(output_base_dir, f"{image_name}_decomposed")
    prompts_dir = os.path.join(output_dir, "prompts")
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(prompts_dir, exist_ok=True)

    print(f"\n{'#'*60}")
    print(f"# Processing: {os.path.basename(image_path)}")
    print(f"# Output: {output_dir}")
    print(f"{'#'*60}")

    start_time = time.time()
    metadata = {
        "source_image": os.path.abspath(image_path),
        "output_dir": output_dir,
        "timestamp": datetime.now().isoformat(),
        "steps": {},
    }

    # --- Step 1: SAM3 Segmentation ---
    print("\n  Uploading source image to ComfyUI...")
    uploaded_filename = api_client.upload_image(image_path)
    if not uploaded_filename:
        print("  ERROR: Failed to upload source image")
        return None
    print(f"  Uploaded as: {uploaded_filename}")

    sam_result = run_decomposition_sam3_segmentation(api_client, uploaded_filename, log_prefix="[SAM3] ")
    if not sam_result or not sam_result["character_mask"]:
        print("  ERROR: SAM3 segmentation failed or no character mask returned")
        metadata["steps"]["sam3_segmentation"] = "failed"
        _save_decomposition_metadata(output_dir, metadata)
        return None

    metadata["steps"]["sam3_segmentation"] = "success"

    # Save character mask
    char_mask_path = os.path.join(output_dir, "character_mask_combined.png")
    sam_result["character_mask"].save(char_mask_path)
    print(f"  Saved combined character mask: {char_mask_path}")

    # Split mask into individual characters using connected components
    if IMAGE_DECOMPOSITION_HAS_CV2:
        individual_masks = split_decomposition_character_masks(sam_result["character_mask"])
        print(f"  Detected {len(individual_masks)} individual character(s) via connected components")
    else:
        print("  WARNING: cv2 not available, treating mask as single character")
        individual_masks = [(0, sam_result["character_mask"])]

    # Load original image for cutting out individual characters
    original_image = Image.open(image_path)

    # Save each character
    character_files = []
    for char_idx, char_mask in individual_masks:
        char_name = f"character_{char_idx}"
        char_rgba = apply_decomposition_mask_to_image(original_image, char_mask)

        char_img_path = os.path.join(output_dir, f"{char_name}.png")
        char_mask_path = os.path.join(output_dir, f"{char_name}_mask.png")

        char_rgba.save(char_img_path)
        char_mask.save(char_mask_path)

        character_files.append({
            "name": char_name,
            "image_path": char_img_path,
            "mask_path": char_mask_path,
            "index": char_idx,
        })
        print(f"  Saved {char_name}: {char_img_path}")

    # --- Step 2: Background Infill ---
    # Upload the character mask for the infill workflow
    print("\n  Uploading character mask for infill...")
    mask_uploaded = api_client.upload_pil_image(sam_result["character_mask"], filename=f"{image_name}_char_mask.png")
    if not mask_uploaded:
        print("  ERROR: Failed to upload character mask")
        metadata["steps"]["background_infill"] = "failed"
        _save_decomposition_metadata(output_dir, metadata)
        return None
    print(f"  Uploaded mask as: {mask_uploaded}")

    infill_result = run_decomposition_background_infill(api_client, uploaded_filename, mask_uploaded, log_prefix="[Infill] ")
    if not infill_result or not infill_result["background_image"]:
        print("  ERROR: Background infill failed")
        metadata["steps"]["background_infill"] = "failed"
        _save_decomposition_metadata(output_dir, metadata)
        return None

    metadata["steps"]["background_infill"] = "success"

    # Save background
    bg_path = os.path.join(output_dir, "background.png")
    infill_result["background_image"].save(bg_path)
    print(f"  Saved background: {bg_path}")

    bg_mask_path = None
    if infill_result["background_mask"]:
        bg_mask_path = os.path.join(output_dir, "background_mask.png")
        infill_result["background_mask"].save(bg_mask_path)
        print(f"  Saved background mask: {bg_mask_path}")

    # --- Step 3: Moondream VLM Prompts ---
    all_prompts = {}

    # Generate prompts for each character
    for char_info in character_files:
        print(f"\n  Generating prompt for {char_info['name']}...")
        char_uploaded = api_client.upload_pil_image(
            Image.open(char_info["image_path"]),
            filename=f"{char_info['name']}.png"
        )
        if not char_uploaded:
            print(f"  WARNING: Failed to upload {char_info['name']} for captioning")
            continue

        prompts = run_decomposition_moondream_caption(api_client, char_uploaded, log_prefix=f"[{char_info['name']}] ")
        if prompts:
            combined = combine_decomposition_prompts(prompts)
            prompt_path = os.path.join(prompts_dir, f"{char_info['name']}_prompt.txt")
            save_decomposition_prompt_file(prompt_path, combined)
            all_prompts[char_info["name"]] = combined
            print(f"  Saved prompt: {prompt_path}")
            print(f"  Prompt: {combined[:200]}...")
        else:
            print(f"  WARNING: No prompt generated for {char_info['name']}")
            # Try fallback: check if Moondream outputs came as images with text
            all_prompts[char_info["name"]] = ""

    # Generate prompt for background
    print("\n  Generating prompt for background...")
    bg_uploaded = api_client.upload_pil_image(
        infill_result["background_image"],
        filename="background.png"
    )
    if bg_uploaded:
        bg_prompts = run_decomposition_moondream_caption(api_client, bg_uploaded, log_prefix="[background] ")
        if bg_prompts:
            combined_bg = combine_decomposition_prompts(bg_prompts)
            bg_prompt_path = os.path.join(prompts_dir, "background_prompt.txt")
            save_decomposition_prompt_file(bg_prompt_path, combined_bg)
            all_prompts["background"] = combined_bg
            print(f"  Saved background prompt: {bg_prompt_path}")
            print(f"  Prompt: {combined_bg[:200]}...")
        else:
            print("  WARNING: No prompt generated for background")
            all_prompts["background"] = ""

    # Save combined prompt
    combined_all = "\n\n--- IMAGE DECOMPOSITION PROMPTS ---\n\n"
    combined_all += f"Source: {os.path.basename(image_path)}\n"
    combined_all += f"Generated: {datetime.now().isoformat()}\n\n"
    for name, prompt in all_prompts.items():
        combined_all += f"=== {name.upper()} ===\n{prompt}\n\n"

    combined_path = os.path.join(prompts_dir, "combined_prompt.txt")
    save_decomposition_prompt_file(combined_path, combined_all)
    print(f"\n  Saved combined prompts: {combined_path}")

    metadata["steps"]["moondream_prompts"] = "success"
    metadata["characters"] = character_files
    metadata["background"] = {
        "image_path": bg_path,
        "mask_path": bg_mask_path,
    }
    metadata["prompts"] = all_prompts
    metadata["total_time"] = time.time() - start_time

    _save_decomposition_metadata(output_dir, metadata)

    elapsed = time.time() - start_time
    print(f"\n{'='*60}")
    print(f"PIPELINE COMPLETE: {os.path.basename(image_path)}")
    print(f"  Characters found: {len(character_files)}")
    print(f"  Total time: {elapsed:.1f}s")
    print(f"  Output: {output_dir}")
    print(f"{'='*60}")

    return metadata


def _save_decomposition_metadata(output_dir, metadata):
    """Save metadata JSON to output directory"""
    meta_path = os.path.join(output_dir, "metadata.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)


def process_decomposition_folder(api_client, folder_path, extensions=None):
    """Process all images in a folder"""
    if extensions is None:
        extensions = [".png", ".jpg", ".jpeg", ".bmp", ".webp"]

    images = []
    for fname in sorted(os.listdir(folder_path)):
        ext = os.path.splitext(fname)[1].lower()
        if ext in extensions:
            images.append(os.path.join(folder_path, fname))

    if not images:
        print(f"No images found in: {folder_path}")
        return

    print(f"\nFound {len(images)} image(s) to process")

    results = []
    for i, img_path in enumerate(images):
        print(f"\n[{i+1}/{len(images)}] Processing: {os.path.basename(img_path)}")
        try:
            result = process_decomposition_single_image(api_client, img_path)
            if result:
                results.append(result)
        except Exception as e:
            print(f"  ERROR processing {img_path}: {e}")
            import traceback
            traceback.print_exc()

    print(f"\n{'='*60}")
    print(f"BATCH COMPLETE: {len(results)}/{len(images)} succeeded")
    print(f"{'='*60}")
    return results
#endregion


#region ENTRY

def run_image_decomposition_cli():
    parser = argparse.ArgumentParser(
        description="Image Decomposition Pipeline - Segment characters, infill background, generate VLM prompts"
    )
    parser.add_argument("--image", type=str, help="Path to a single image to process")
    parser.add_argument("--folder", type=str, help="Path to a folder of images to process")
    parser.add_argument("--comfyui-url", type=str, default=IMAGE_DECOMPOSITION_COMFYUI_API_URL,
                        help=f"ComfyUI API URL (default: {IMAGE_DECOMPOSITION_COMFYUI_API_URL})")
    parser.add_argument("--output-dir", type=str, default=None,
                        help="Base output directory (default: same as input image)")

    args = parser.parse_args()

    if not args.image and not args.folder:
        parser.print_help()
        print("\nERROR: Must specify --image or --folder")
        sys.exit(1)

    # Initialize API client
    api_client = ImageDecompositionComfyUIClient(args.comfyui_url)

    # Check connection
    print(f"Checking ComfyUI connection at {args.comfyui_url}...")
    if not api_client.check_connection():
        print(f"ERROR: Cannot connect to ComfyUI at {args.comfyui_url}")
        print("Make sure ComfyUI server is running.")
        sys.exit(1)
    print("Connected to ComfyUI.")

    # Check workflow files exist
    for wf_path, wf_name in [
        (IMAGE_DECOMPOSITION_WORKFLOW_SAM3, "SAM3 Segment Characters"),
        (IMAGE_DECOMPOSITION_WORKFLOW_INFILL, "Infill Background Clean"),
        (IMAGE_DECOMPOSITION_WORKFLOW_MOONDREAM, "Moondream Generate Prompt"),
    ]:
        if not os.path.exists(wf_path):
            print(f"ERROR: Workflow file not found: {wf_path}")
            print(f"  Required for: {wf_name}")
            sys.exit(1)

    # Process
    if args.image:
        if not os.path.exists(args.image):
            print(f"ERROR: Image not found: {args.image}")
            sys.exit(1)
        process_decomposition_single_image(api_client, args.image, args.output_dir)

    if args.folder:
        if not os.path.isdir(args.folder):
            print(f"ERROR: Folder not found: {args.folder}")
            sys.exit(1)
        process_decomposition_folder(api_client, args.folder)


if __name__ == "__main__":
    run_image_decomposition_cli()
#endregion
