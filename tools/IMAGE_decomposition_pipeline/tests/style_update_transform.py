"""
One-shot style transformation for IMAGE_decomposition_pipeline.py (2027-01-01).

Kept as provenance: documents the exact identifier renames applied during the
code-style update and replaces the frontmatter. Region structure, the
placeholder-less f-string fixes, and the unused-variable fix are manual edits
on top of this pass.

Not part of the test suite - run once manually, then verify with
tests/verify_image_decomposition_pipeline.py.
"""

import re
from pathlib import Path


DECOMPOSITION_TOOL_DIRECTORY = Path(__file__).resolve().parents[1]
DECOMPOSITION_MODULE_PATH = DECOMPOSITION_TOOL_DIRECTORY / "IMAGE_decomposition_pipeline.py"

CONTEXTUAL_IDENTIFIER_RENAMES = {
    # comfyui endpoint constants
    "COMFYUI_API_URL": "IMAGE_DECOMPOSITION_COMFYUI_API_URL",
    "COMFYUI_UPLOAD_URL": "IMAGE_DECOMPOSITION_COMFYUI_UPLOAD_URL",
    "COMFYUI_PROMPT_URL": "IMAGE_DECOMPOSITION_COMFYUI_PROMPT_URL",
    "COMFYUI_HISTORY_URL": "IMAGE_DECOMPOSITION_COMFYUI_HISTORY_URL",
    "COMFYUI_VIEW_URL": "IMAGE_DECOMPOSITION_COMFYUI_VIEW_URL",
    # workflow path constants
    "WORKFLOWS_DIR": "IMAGE_DECOMPOSITION_WORKFLOWS_DIR",
    "WORKFLOW_SAM3": "IMAGE_DECOMPOSITION_WORKFLOW_SAM3",
    "WORKFLOW_INFILL": "IMAGE_DECOMPOSITION_WORKFLOW_INFILL",
    "WORKFLOW_MOONDREAM": "IMAGE_DECOMPOSITION_WORKFLOW_MOONDREAM",
    "HAS_CV2": "IMAGE_DECOMPOSITION_HAS_CV2",
    # classes
    "ComfyUIClient": "ImageDecompositionComfyUIClient",
    # module-level functions
    "load_workflow": "load_decomposition_workflow",
    "update_loadimage_node": "update_decomposition_loadimage_node",
    "extract_output_images": "extract_decomposition_output_images",
    "separate_masks_and_images": "separate_decomposition_masks_and_images",
    "split_character_masks": "split_decomposition_character_masks",
    "apply_mask_to_image": "apply_decomposition_mask_to_image",
    "save_prompt_file": "save_decomposition_prompt_file",
    "run_sam3_segmentation": "run_decomposition_sam3_segmentation",
    "run_background_infill": "run_decomposition_background_infill",
    "run_moondream_caption": "run_decomposition_moondream_caption",
    "combine_prompts": "combine_decomposition_prompts",
    "process_single_image": "process_decomposition_single_image",
    "_save_metadata": "_save_decomposition_metadata",
    "process_folder": "process_decomposition_folder",
    "main": "run_image_decomposition_cli",
}

# tiny loop variables - renamed with word boundaries; all occurrences are the
# same kind of loop item in every function they appear in
CONTEXTUAL_LOOP_VARIABLE_RENAMES = {
    "img": "image_item",
    "m": "mask_item",
}

NEW_FRONTMATTER = """STATUS:: untested
VERSION:: 20270101
DESCRIPTIONSHORT:: CLI pipeline that decomposes images into character layers plus background through a local ComfyUI server.
DESCRIPTIONLONG:: Command-line pipeline that runs SAM3 character segmentation, background infill, and Moondream VLM prompt generation workflows through the ComfyUI API: uploads a source image, extracts character masks, splits multi-character masks into individual components with OpenCV connected components, cuts out RGBA character layers, infills the background, generates text prompts for every layer, and writes a decomposed output folder with masks, prompts, and metadata JSON.
NAMESHORT:: Decomposition Pipeline
NAMELONG:: IMAGE Decomposition Pipeline"""


def apply_identifier_renames(source_text, rename_mapping):
    renamed_source_text = source_text
    rename_counts = {}
    for old_identifier, new_identifier in rename_mapping.items():
        identifier_pattern = re.compile(r"\b" + re.escape(old_identifier) + r"\b")
        renamed_source_text, replacement_count = identifier_pattern.subn(new_identifier, renamed_source_text)
        rename_counts[old_identifier] = replacement_count
    return renamed_source_text, rename_counts


def main():
    source_text = DECOMPOSITION_MODULE_PATH.read_text(encoding="utf-8")

    if "  VERSION::202600808" not in source_text:
        raise RuntimeError("frontmatter version anchor not found")
    source_text = source_text.replace("  VERSION::202600808", NEW_FRONTMATTER)

    # ordering note: WORKFLOW_SAM3/INFILL/MOONDREAM must be renamed before
    # nothing - they share no prefix with word-boundary conflicts. img/m loop
    # variables are renamed last so they cannot hit longer identifiers.
    source_text, identifier_counts = apply_identifier_renames(source_text, CONTEXTUAL_IDENTIFIER_RENAMES)
    zero_count_identifiers = [old_name for old_name, count in identifier_counts.items() if count == 0]
    if zero_count_identifiers:
        raise RuntimeError(f"identifier renames matched nothing: {zero_count_identifiers}")

    source_text, loop_variable_counts = apply_identifier_renames(source_text, CONTEXTUAL_LOOP_VARIABLE_RENAMES)
    zero_count_variables = [old_name for old_name, count in loop_variable_counts.items() if count == 0]
    if zero_count_variables:
        raise RuntimeError(f"loop variable renames matched nothing: {zero_count_variables}")

    DECOMPOSITION_MODULE_PATH.write_text(source_text, encoding="utf-8", newline="\n")

    print("identifier rename counts:")
    for old_identifier, replacement_count in sorted(identifier_counts.items()):
        print(f"  {old_identifier}: {replacement_count}")
    print("loop variable rename counts:")
    for old_variable, replacement_count in sorted(loop_variable_counts.items()):
        print(f"  {old_variable}: {replacement_count}")
    print("tool file rewritten")


if __name__ == "__main__":
    main()
