"""
Backend verification for the IMAGE_decomposition_pipeline style update.

Loads the original backup (IMAGE_decomposition_pipeline.py.bak_style_update)
and the updated module side by side, then proves behavior parity on
deterministic fixtures. The ComfyUI HTTP API is replaced with a stateful fake
server at the requests level, so the real client code, workflow loading,
mask splitting (real OpenCV connected components), compositing, and prompt
assembly all run end-to-end with no network.

Run manually (not pytest-collected):
    venv\Scripts\python.exe tools\IMAGE_decomposition_pipeline\tests\verify_image_decomposition_pipeline.py
"""

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import traceback
from datetime import datetime
from io import BytesIO

from PIL import Image

VERIFICATION_TOOL_DIRECTORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPDATED_MODULE_PATH = os.path.join(VERIFICATION_TOOL_DIRECTORY, "IMAGE_decomposition_pipeline.py")
BACKUP_MODULE_PATH = os.path.join(VERIFICATION_TOOL_DIRECTORY, "IMAGE_decomposition_pipeline.py.bak_style_update")
VERIFICATION_OUTPUT_ROOT = os.path.join(VERIFICATION_TOOL_DIRECTORY, "tests", "ui_test_output", "backend_verification")

verification_check_results = []
verification_case_directory = None


def record_verification_check(check_name, passed, details=""):
    verification_check_results.append({
        "check": check_name,
        "passed": bool(passed),
        "details": details,
    })
    status_text = "PASS" if passed else "FAIL"
    print(f"[{status_text}] {check_name}" + (f" - {details}" if details else ""))
    return passed


def load_decomposition_module(module_name, module_path):
    source_loader = importlib.machinery.SourceFileLoader(module_name, module_path)
    spec = importlib.util.spec_from_loader(module_name, source_loader)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def encode_image_png_bytes(pil_image):
    byte_buffer = BytesIO()
    pil_image.save(byte_buffer, format="PNG")
    return byte_buffer.getvalue()


def make_noise_rgb_image(width, height, color_seed):
    image = Image.new("RGB", (width, height))
    pixel_data = image.load()
    for y in range(height):
        for x in range(width):
            pixel_data[x, y] = (
                (x * 5 + color_seed * 3) % 256,
                (y * 9 + color_seed) % 256,
                (x + y * 2 + color_seed * 7) % 256,
            )
    return image


def make_two_blob_character_mask(width=64, height=48):
    """Binary mask with two well-separated white blobs -> 2 connected components."""
    import numpy as np
    mask_array = np.zeros((height, width), dtype=np.uint8)
    mask_array[8:20, 6:18] = 255
    mask_array[28:42, 38:58] = 255
    return Image.fromarray(mask_array, mode="L")


# ---------------------------------------------------------------------------
# stateful fake ComfyUI server
# ---------------------------------------------------------------------------

class FakeComfyUIResponse:
    def __init__(self, status_code=200, json_data=None, content=b""):
        self.status_code = status_code
        self._json_data = json_data
        self.content = content

    def json(self):
        if self._json_data is None:
            raise ValueError("no json")
        return self._json_data


class FakeComfyUIServer:
    """Scripted replacement for the ComfyUI HTTP endpoints. Prompt submissions
    are answered in order: 1=SAM3, 2=infill, 3+=moondream text outputs."""

    def __init__(self, download_image_map, fail_first_prompt=False):
        self.download_image_map = download_image_map
        self.fail_first_prompt = fail_first_prompt
        self.prompt_submission_count = 0
        self.upload_counter = 0
        self.request_log = []

    def _history_for_prompt(self, prompt_sequence_number):
        if prompt_sequence_number == 1:
            return {
                "outputs": {
                    "sam3_mask_node": {"images": [{"filename": "sam3_character_mask_001.png", "subfolder": ""}]},
                    "sam3_cutout_node": {"images": [{"filename": "sam3_character_cutout.png", "subfolder": ""}]},
                }
            }
        if prompt_sequence_number == 2:
            return {
                "outputs": {
                    "infill_save_node": {"images": [{"filename": "infill_background_result.png", "subfolder": ""}]},
                    "infill_mask_node": {"images": [{"filename": "infill_background_mask.png", "subfolder": ""}]},
                }
            }
        return {
            "outputs": {
                "moondream_node": {"text": [{"text": f"a synthetic caption for prompt {prompt_sequence_number}"}]},
            }
        }

    def get(self, url, params=None, timeout=None):
        self.request_log.append(("GET", url))
        if url.endswith("/system_stats"):
            return FakeComfyUIResponse(json_data={"system": "ok"})
        if "/history/" in url:
            prompt_id = url.rsplit("/", 1)[-1]
            sequence_number = int(prompt_id.rsplit("-", 1)[-1])
            return FakeComfyUIResponse(json_data={prompt_id: self._history_for_prompt(sequence_number)})
        if url.endswith("/view"):
            filename = (params or {}).get("filename", "")
            image = self.download_image_map.get(filename)
            if image is None:
                return FakeComfyUIResponse(status_code=404)
            return FakeComfyUIResponse(content=encode_image_png_bytes(image))
        return FakeComfyUIResponse(status_code=404)

    def post(self, url, files=None, json=None):
        self.request_log.append(("POST", url))
        if url.endswith("/upload/image"):
            self.upload_counter += 1
            return FakeComfyUIResponse(json_data={"name": f"upload_{self.upload_counter}.png"})
        if url.endswith("/prompt"):
            self.prompt_submission_count += 1
            if self.fail_first_prompt and self.prompt_submission_count == 1:
                return FakeComfyUIResponse(json_data={"error": {"message": "synthetic validation failure"}})
            return FakeComfyUIResponse(json_data={"prompt_id": f"prompt-{self.prompt_submission_count}"})
        return FakeComfyUIResponse(status_code=404)


def write_synthetic_api_workflows(workflow_directory):
    """Synthetic API-format workflow files mirroring the three pipeline roles."""
    os.makedirs(workflow_directory, exist_ok=True)
    sam3_workflow = {
        "1": {"class_type": "LoadImage", "inputs": {"image": "placeholder.png"}},
        "2": {"class_type": "SAM3Segment", "inputs": {"image": ["1", 0]}},
    }
    infill_workflow = {
        "1": {"class_type": "LoadImage", "inputs": {"image": "placeholder.png"}},
        "2": {"class_type": "LoadImage", "inputs": {"image": "mask_placeholder.png"}},
        "3": {"class_type": "Infill", "inputs": {"image": ["1", 0], "mask": ["2", 0]}},
    }
    moondream_workflow = {
        "1": {"class_type": "LoadImage", "inputs": {"image": "placeholder.png"}},
        "2": {"class_type": "Moondream", "inputs": {"image": ["1", 0]}},
    }
    workflow_paths = {}
    for workflow_filename, workflow_data in (
        ("sam3_segment_characters.json", sam3_workflow),
        ("infill_background_clean.json", infill_workflow),
        ("moondream_generate_prompt.json", moondream_workflow),
    ):
        workflow_path = os.path.join(workflow_directory, workflow_filename)
        with open(workflow_path, "w") as workflow_file:
            json.dump(workflow_data, workflow_file)
        workflow_paths[workflow_filename] = workflow_path
    return workflow_paths


def collect_output_tree(output_directory):
    """Hash-compare-friendly snapshot of every file under a directory."""
    file_snapshot = {}
    for directory_root, _subdirs, filenames in os.walk(output_directory):
        for filename in sorted(filenames):
            file_path = os.path.join(directory_root, filename)
            relative_path = os.path.relpath(file_path, output_directory).replace("\\", "/")
            with open(file_path, "rb") as snapshot_file:
                file_snapshot[relative_path] = snapshot_file.read()
    return file_snapshot


def normalize_pipeline_stdout(stdout_text, fixture_directory):
    normalized = stdout_text.replace(fixture_directory, "<FIXTURE>")
    normalized = normalized.replace(fixture_directory.replace("\\", "/"), "<FIXTURE>")
    # timing values vary between runs
    import re
    normalized = re.sub(r"\(\d+s\)", "(<N>s)", normalized)
    normalized = re.sub(r"Completed in \d+s", "Completed in <N>s", normalized)
    normalized = re.sub(r"Total time: [\d.]+s", "Total time: <N>s", normalized)
    normalized = re.sub(r'"total_time": [\d.]+', '"total_time": <N>', normalized)
    return normalized


def normalize_metadata_json(metadata_bytes, fixture_directory):
    metadata = json.loads(metadata_bytes.decode("utf-8"))
    metadata.pop("timestamp", None)
    metadata.pop("total_time", None)
    if metadata.get("source_image"):
        metadata["source_image"] = os.path.basename(metadata["source_image"])
    if metadata.get("output_dir"):
        metadata["output_dir"] = "<OUTPUT_DIR>"
    for character_entry in metadata.get("characters", []):
        for path_field in ("image_path", "mask_path"):
            if character_entry.get(path_field):
                character_entry[path_field] = os.path.basename(character_entry[path_field])
    background_entry = metadata.get("background") or {}
    for path_field in ("image_path", "mask_path"):
        if background_entry.get(path_field):
            background_entry[path_field] = os.path.basename(background_entry[path_field])
    return metadata


def run_verification():
    global verification_case_directory

    timestamp_text = datetime.now().strftime("%Y%m%d%H%M%S")
    verification_case_directory = os.path.join(VERIFICATION_OUTPUT_ROOT, f"decomposition_case_{timestamp_text}")
    os.makedirs(verification_case_directory, exist_ok=True)

    backup_module = load_decomposition_module("decomposition_backup", BACKUP_MODULE_PATH)
    updated_module = load_decomposition_module("decomposition_updated", UPDATED_MODULE_PATH)

    backup_names = {
        "client": "ComfyUIClient",
        "load_workflow": "load_workflow",
        "update_loadimage": "update_loadimage_node",
        "extract": "extract_output_images",
        "separate": "separate_masks_and_images",
        "split": "split_character_masks",
        "apply_mask": "apply_mask_to_image",
        "combine": "combine_prompts",
        "process_single": "process_single_image",
        "cli": "main",
        "workflow_sam3": "WORKFLOW_SAM3",
        "workflow_infill": "WORKFLOW_INFILL",
        "workflow_moondream": "WORKFLOW_MOONDREAM",
    }
    updated_names = {
        "client": "ImageDecompositionComfyUIClient",
        "load_workflow": "load_decomposition_workflow",
        "update_loadimage": "update_decomposition_loadimage_node",
        "extract": "extract_decomposition_output_images",
        "separate": "separate_decomposition_masks_and_images",
        "split": "split_decomposition_character_masks",
        "apply_mask": "apply_decomposition_mask_to_image",
        "combine": "combine_decomposition_prompts",
        "process_single": "process_decomposition_single_image",
        "cli": "run_image_decomposition_cli",
        "workflow_sam3": "IMAGE_DECOMPOSITION_WORKFLOW_SAM3",
        "workflow_infill": "IMAGE_DECOMPOSITION_WORKFLOW_INFILL",
        "workflow_moondream": "IMAGE_DECOMPOSITION_WORKFLOW_MOONDREAM",
    }

    # -- 1. pure helper parity ---------------------------------------------------
    synthetic_api_workflow = {
        "1": {"class_type": "LoadImage", "inputs": {"image": "old.png"}},
        "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}},
    }
    backup_updated_workflow = getattr(backup_module, backup_names["update_loadimage"])(synthetic_api_workflow, "new_upload.png")
    updated_updated_workflow = getattr(updated_module, updated_names["update_loadimage"])(synthetic_api_workflow, "new_upload.png")
    original_untouched = synthetic_api_workflow["1"]["inputs"]["image"] == "old.png"
    record_verification_check(
        "update_loadimage_node parity + deepcopy",
        backup_updated_workflow == updated_updated_workflow and backup_updated_workflow["1"]["inputs"]["image"] == "new_upload.png" and original_untouched,
    )

    classification_input = [
        {"filename": "output_image.png", "image": "A"},
        {"filename": "output_Mask.png", "image": "B"},
        {"filename": "plain.png", "image": "C"},
        {"filename": "alpha_mask_layer.png", "image": "D"},
    ]
    backup_images, backup_masks = getattr(backup_module, backup_names["separate"])(classification_input)
    updated_images, updated_masks = getattr(updated_module, updated_names["separate"])(classification_input)
    record_verification_check(
        "separate_masks_and_images parity",
        backup_images == updated_images and backup_masks == updated_masks and len(updated_masks) == 2 and len(updated_images) == 2,
    )

    two_blob_mask = make_two_blob_character_mask()
    backup_characters = getattr(backup_module, backup_names["split"])(two_blob_mask.copy())
    updated_characters = getattr(updated_module, updated_names["split"])(two_blob_mask.copy())
    split_count_parity = len(backup_characters) == len(updated_characters) == 2
    split_bytes_parity = all(
        encode_image_png_bytes(backup_mask) == encode_image_png_bytes(updated_mask)
        for (_backup_index, backup_mask), (_updated_index, updated_mask) in zip(backup_characters, updated_characters)
    )
    record_verification_check(
        "split_character_masks parity (real cv2 connected components)",
        split_count_parity and split_bytes_parity,
        f"characters detected: {len(updated_characters)}",
    )

    # blob areas are 144px and 280px of 3072 total: 6% threshold filters the
    # smaller one, so both implementations must keep exactly one character
    backup_filtered_count = len(getattr(backup_module, backup_names["split"])(two_blob_mask.copy(), min_area_ratio=0.06))
    updated_filtered_count = len(getattr(updated_module, updated_names["split"])(two_blob_mask.copy(), min_area_ratio=0.06))
    record_verification_check(
        "split_character_masks min-area filtering",
        backup_filtered_count == updated_filtered_count == 1,
        f"characters above 6% area: {updated_filtered_count}",
    )

    source_image = make_noise_rgb_image(64, 48, 4)
    backup_rgba = getattr(backup_module, backup_names["apply_mask"])(source_image.copy(), two_blob_mask.copy())
    updated_rgba = getattr(updated_module, updated_names["apply_mask"])(source_image.copy(), two_blob_mask.copy())
    record_verification_check(
        "apply_mask_to_image byte parity",
        encode_image_png_bytes(backup_rgba) == encode_image_png_bytes(updated_rgba) and updated_rgba.mode == "RGBA",
    )

    prompt_dict = {"node1": "  first caption  ", "node2": "", "node3": "second caption"}
    backup_combined = getattr(backup_module, backup_names["combine"])(dict(prompt_dict))
    updated_combined = getattr(updated_module, updated_names["combine"])(dict(prompt_dict))
    record_verification_check(
        "combine_prompts parity",
        backup_combined == updated_combined == "first caption. second caption",
        repr(updated_combined),
    )

    # -- 2. load_workflow format detection parity ----------------------------------
    workflow_fixtures_dir = os.path.join(verification_case_directory, "workflow_format_fixtures")
    os.makedirs(workflow_fixtures_dir, exist_ok=True)
    api_format_path = os.path.join(workflow_fixtures_dir, "api_format.json")
    with open(api_format_path, "w") as api_format_file:
        json.dump(synthetic_api_workflow, api_format_file)
    wrapped_format_path = os.path.join(workflow_fixtures_dir, "wrapped_format.json")
    with open(wrapped_format_path, "w") as wrapped_format_file:
        json.dump({"workflow": synthetic_api_workflow, "extra_meta": 1}, wrapped_format_file)
    ui_format_path = os.path.join(workflow_fixtures_dir, "ui_format.json")
    with open(ui_format_path, "w") as ui_format_file:
        json.dump({"nodes": [{"id": 1}]}, ui_format_file)

    load_parity = True
    load_details = []
    for fixture_path, expectation in (
        (api_format_path, "direct api"),
        (wrapped_format_path, "workflow key"),
        (ui_format_path, "ui format rejected"),
    ):
        backup_loaded, _backup_meta = getattr(backup_module, backup_names["load_workflow"])(fixture_path)
        updated_loaded, _updated_meta = getattr(updated_module, updated_names["load_workflow"])(fixture_path)
        if backup_loaded != updated_loaded:
            load_parity = False
        load_details.append(f"{expectation}: {'None' if updated_loaded is None else 'loaded'}")
    record_verification_check(
        "load_workflow format detection parity",
        load_parity,
        ", ".join(load_details),
    )

    # -- 3. api client parity with fake server ---------------------------------------
    import requests as real_requests_module

    client_download_fixtures = {
        "sam3_character_mask_001.png": make_two_blob_character_mask(),
    }
    original_requests_get = real_requests_module.get
    original_requests_post = real_requests_module.post

    def exercise_client(module, client_class_name):
        fake_server = FakeComfyUIServer(client_download_fixtures)
        real_requests_module.get = fake_server.get
        real_requests_module.post = fake_server.post
        try:
            client = getattr(module, client_class_name)()
            outcomes = {}
            outcomes["check_connection"] = client.check_connection()
            upload_fixture_path = os.path.join(verification_case_directory, "upload_source.png")
            make_noise_rgb_image(16, 16, 2).save(upload_fixture_path)
            outcomes["upload_image"] = client.upload_image(upload_fixture_path)
            outcomes["upload_pil_image"] = client.upload_pil_image(make_noise_rgb_image(8, 8, 1))
            outcomes["queue_prompt"] = client.queue_prompt({"1": {}})
            history_wait = client.wait_for_completion("prompt-1", timeout=10)
            outcomes["wait_for_completion_keys"] = sorted((history_wait or {}).keys())
            outcomes["get_text_output"] = client.get_text_output({"outputs": {"n": {"text": [{"text": "hello"}]}}})
            downloaded = client.download_image("sam3_character_mask_001.png")
            outcomes["download_bytes"] = encode_image_png_bytes(downloaded) if downloaded else None
            return outcomes
        finally:
            real_requests_module.get = original_requests_get
            real_requests_module.post = original_requests_post

    with contextlib.redirect_stdout(io.StringIO()) as backup_client_stdout:
        backup_client_outcomes = exercise_client(backup_module, backup_names["client"])
    with contextlib.redirect_stdout(io.StringIO()) as updated_client_stdout:
        updated_client_outcomes = exercise_client(updated_module, updated_names["client"])
    record_verification_check(
        "api client behavior parity (fake server)",
        backup_client_outcomes == updated_client_outcomes,
        f"upload: {updated_client_outcomes['upload_image']}, pil upload: {updated_client_outcomes['upload_pil_image']}",
    )
    record_verification_check(
        "api client stdout parity",
        backup_client_stdout.getvalue() == updated_client_stdout.getvalue(),
    )

    # -- 4. full pipeline end-to-end parity ---------------------------------------------
    character_mask_fixture = make_two_blob_character_mask()
    pipeline_download_fixtures = {
        "sam3_character_mask_001.png": character_mask_fixture,
        "sam3_character_cutout.png": make_noise_rgb_image(64, 48, 5).convert("RGBA"),
        "infill_background_result.png": make_noise_rgb_image(64, 48, 8),
        "infill_background_mask.png": make_two_blob_character_mask().point(lambda p: 255 - p),
    }

    def run_full_pipeline(module, names, fixture_directory):
        os.makedirs(fixture_directory, exist_ok=True)
        workflow_paths = write_synthetic_api_workflows(os.path.join(fixture_directory, "workflows"))
        setattr(module, names["workflow_sam3"], workflow_paths["sam3_segment_characters.json"])
        setattr(module, names["workflow_infill"], workflow_paths["infill_background_clean.json"])
        setattr(module, names["workflow_moondream"], workflow_paths["moondream_generate_prompt.json"])

        source_image_path = os.path.join(fixture_directory, "source_image.png")
        make_noise_rgb_image(64, 48, 5).save(source_image_path)

        fake_server = FakeComfyUIServer(pipeline_download_fixtures)
        real_requests_module.get = fake_server.get
        real_requests_module.post = fake_server.post
        try:
            client = getattr(module, names["client"])()
            stdout_capture = io.StringIO()
            with contextlib.redirect_stdout(stdout_capture):
                metadata_result = getattr(module, names["process_single"])(client, source_image_path)
        finally:
            real_requests_module.get = original_requests_get
            real_requests_module.post = original_requests_post

        output_directory = os.path.join(fixture_directory, "source_image_decomposed")
        file_tree = collect_output_tree(output_directory)
        return metadata_result, file_tree, stdout_capture.getvalue(), fake_server.prompt_submission_count

    backup_metadata, backup_tree, backup_stdout, backup_prompt_count = run_full_pipeline(
        backup_module, backup_names, os.path.join(verification_case_directory, "backup_pipeline")
    )
    updated_metadata, updated_tree, updated_stdout, updated_prompt_count = run_full_pipeline(
        updated_module, updated_names, os.path.join(verification_case_directory, "updated_pipeline")
    )

    backup_fixture_dir = os.path.join(verification_case_directory, "backup_pipeline")
    updated_fixture_dir = os.path.join(verification_case_directory, "updated_pipeline")

    # compare file trees: metadata.json normalized, everything else byte-exact
    tree_keys_parity = sorted(backup_tree.keys()) == sorted(updated_tree.keys())
    byte_mismatches = []

    def normalize_tree_file_bytes(tree_key, file_bytes):
        # combined_prompt.txt embeds a Generated timestamp - inherently
        # non-deterministic in both implementations, normalize it out
        if tree_key == "prompts/combined_prompt.txt":
            import re
            text_content = file_bytes.decode("utf-8")
            text_content = re.sub(r"Generated: [^\n]+", "Generated: <TIMESTAMP>", text_content)
            return text_content.encode("utf-8")
        return file_bytes

    for tree_key in sorted(backup_tree.keys()):
        if tree_key == "metadata.json":
            continue
        if normalize_tree_file_bytes(tree_key, backup_tree[tree_key]) != normalize_tree_file_bytes(tree_key, updated_tree.get(tree_key, b"")):
            byte_mismatches.append(tree_key)
    record_verification_check(
        "pipeline output tree byte parity",
        tree_keys_parity and not byte_mismatches,
        f"files: {sorted(backup_tree.keys())}" + (f", mismatches: {byte_mismatches}" if byte_mismatches else ""),
    )

    backup_metadata_normalized = normalize_metadata_json(backup_tree["metadata.json"], backup_fixture_dir)
    updated_metadata_normalized = normalize_metadata_json(updated_tree["metadata.json"], updated_fixture_dir)
    record_verification_check(
        "pipeline metadata.json parity",
        backup_metadata_normalized == updated_metadata_normalized,
        f"steps: {json.dumps(updated_metadata_normalized.get('steps', {}))}",
    )

    record_verification_check(
        "pipeline stdout parity",
        normalize_pipeline_stdout(backup_stdout, backup_fixture_dir) == normalize_pipeline_stdout(updated_stdout, updated_fixture_dir),
        f"stdout lines: {len(backup_stdout.splitlines())}, prompts submitted: {updated_prompt_count}",
    )

    # semantic expectations on the updated pipeline output
    expected_output_files = {
        "character_mask_combined.png",
        "character_0.png", "character_0_mask.png",
        "character_1.png", "character_1_mask.png",
        "background.png", "background_mask.png",
        "prompts/character_0_prompt.txt",
        "prompts/character_1_prompt.txt",
        "prompts/background_prompt.txt",
        "prompts/combined_prompt.txt",
        "metadata.json",
    }
    record_verification_check(
        "pipeline produces documented output structure",
        expected_output_files.issubset(set(updated_tree.keys())),
        f"missing: {sorted(expected_output_files - set(updated_tree.keys()))}",
    )
    two_characters_detected = "character_1.png" in updated_tree
    record_verification_check(
        "two characters split from combined mask",
        two_characters_detected and updated_metadata_normalized["steps"].get("sam3_segmentation") == "success",
    )
    character_zero_alpha = Image.open(BytesIO(updated_tree["character_0.png"]))
    record_verification_check(
        "character cutouts are RGBA with transparency",
        character_zero_alpha.mode == "RGBA" and character_zero_alpha.getpixel((0, 0))[3] == 0,
        f"corner alpha: {character_zero_alpha.getpixel((0, 0))[3]}",
    )
    prompt_text = updated_tree["prompts/character_0_prompt.txt"].decode("utf-8")
    record_verification_check(
        "moondream captions written to prompt files",
        "a synthetic caption" in prompt_text,
        repr(prompt_text[:60]),
    )

    # -- 5. pipeline failure-path parity -------------------------------------------------
    def run_failing_pipeline(module, names, fixture_directory):
        os.makedirs(fixture_directory, exist_ok=True)
        workflow_paths = write_synthetic_api_workflows(os.path.join(fixture_directory, "workflows"))
        setattr(module, names["workflow_sam3"], workflow_paths["sam3_segment_characters.json"])
        source_image_path = os.path.join(fixture_directory, "source_image.png")
        make_noise_rgb_image(64, 48, 5).save(source_image_path)
        failing_server = FakeComfyUIServer(pipeline_download_fixtures, fail_first_prompt=True)
        real_requests_module.get = failing_server.get
        real_requests_module.post = failing_server.post
        try:
            client = getattr(module, names["client"])()
            stdout_capture = io.StringIO()
            with contextlib.redirect_stdout(stdout_capture):
                result = getattr(module, names["process_single"])(client, source_image_path)
        finally:
            real_requests_module.get = original_requests_get
            real_requests_module.post = original_requests_post
        output_directory = os.path.join(fixture_directory, "source_image_decomposed")
        metadata_path = os.path.join(output_directory, "metadata.json")
        failure_metadata = None
        if os.path.exists(metadata_path):
            with open(metadata_path, "r") as metadata_file:
                failure_metadata = json.load(metadata_file)
        return result, failure_metadata, stdout_capture.getvalue()

    backup_fail_result, backup_fail_metadata, backup_fail_stdout = run_failing_pipeline(
        backup_module, backup_names, os.path.join(verification_case_directory, "backup_failing")
    )
    updated_fail_result, updated_fail_metadata, updated_fail_stdout = run_failing_pipeline(
        updated_module, updated_names, os.path.join(verification_case_directory, "updated_failing")
    )
    failure_parity = (
        backup_fail_result is None and updated_fail_result is None
        and backup_fail_metadata["steps"] == updated_fail_metadata["steps"] == {"sam3_segmentation": "failed"}
    )
    record_verification_check(
        "pipeline failure-path parity (queue error)",
        failure_parity,
        f"steps: {json.dumps(updated_fail_metadata['steps'])}",
    )

    # -- 6. cli error paths ----------------------------------------------------------------
    def exercise_cli(module, cli_function_name, argv_list):
        cli_function = getattr(module, cli_function_name)
        original_argv = sys.argv
        sys.argv = ["image_decomposition_pipeline.py"] + argv_list
        stdout_capture = io.StringIO()
        exit_code = None
        try:
            with contextlib.redirect_stdout(stdout_capture):
                try:
                    cli_function()
                except SystemExit as system_exit:
                    exit_code = system_exit.code
        finally:
            sys.argv = original_argv
        return exit_code, stdout_capture.getvalue()

    backup_exit, backup_cli_stdout = exercise_cli(backup_module, backup_names["cli"], [])
    updated_exit, updated_cli_stdout = exercise_cli(updated_module, updated_names["cli"], [])
    cli_help_parity = backup_exit == updated_exit == 1 and "Must specify --image or --folder" in updated_cli_stdout
    record_verification_check(
        "cli missing-args exit parity",
        cli_help_parity,
        f"exit code: {updated_exit}",
    )

    # no-server connection failure: point at a port nothing listens on, requests stay real
    backup_exit_conn, backup_conn_stdout = exercise_cli(
        backup_module, backup_names["cli"], ["--image", "x.png", "--comfyui-url", "http://127.0.0.1:59999"]
    )
    updated_exit_conn, updated_conn_stdout = exercise_cli(
        updated_module, updated_names["cli"], ["--image", "x.png", "--comfyui-url", "http://127.0.0.1:59999"]
    )
    conn_failure_parity = (
        backup_exit_conn == updated_exit_conn == 1
        and "Cannot connect to ComfyUI" in updated_conn_stdout
    )
    record_verification_check(
        "cli no-server exit parity",
        conn_failure_parity,
        f"exit code: {updated_exit_conn}",
    )

    # -- report ----------------------------------------------------------------------------
    passed_count = sum(1 for check in verification_check_results if check["passed"])
    failed_count = sum(1 for check in verification_check_results if not check["passed"])
    verification_report = {
        "tool": "IMAGE_decomposition_pipeline",
        "case_directory": verification_case_directory,
        "timestamp": timestamp_text,
        "passed": passed_count,
        "failed": failed_count,
        "checks": verification_check_results,
        "notes": [
            "ComfyUI HTTP API replaced with a stateful fake server at the requests level - no network used",
            "workflow JSONs are synthetic API-format fixtures; the real workflows/ subfolder does not exist in the tool directory (pre-existing)",
            "mask splitting verified with real OpenCV connected components on synthetic two-blob masks",
        ],
    }
    report_path = os.path.join(verification_case_directory, "decomposition_verification_report.json")
    with open(report_path, "w") as report_file:
        json.dump(verification_report, report_file, indent=2)
    print(f"\nreport: {report_path}")
    print(f"result: {passed_count} passed, {failed_count} failed")
    return failed_count == 0


if __name__ == "__main__":
    try:
        verification_success = run_verification()
    except Exception:
        traceback.print_exc()
        verification_success = False
    sys.exit(0 if verification_success else 1)
