"""
GEN Input Prompt Entry UI for Diffusion Project

A GUI tool for managing and organizing projects with multiple Stable Diffusion prompt files.
a visual interface for prompt entry and review.

    - Visual dashboard displaying item PSD/PNG preview and their associated prompts in prompt subfolder
    - prompt .md text files for :
        * SDXL positive + negative , SD1.5 positive + negative  Flux , Krea2 , Video , Video Wan22 , Florence2 generated
    - Support for both flat and hierarchical file organization
    - Supports PSD, PSB, and PNG files (PNG files can be used without a PSD if in item folder)
    - Supports ITEM folders with only a prompt subfolder (no PSD/PNG required)

TypeA Project Structure psds/pngs are in main folder :
    project_folder/
    |-- item_example.psd                     # Source PSD file (or .png)
    |-- item_example/                        # Item subfolder
    |   |-- prompt/                          # Prompt files subfolder
    |   |   |-- prompt_sdxl.md               # SDXL positive prompts
    |   |   |-- prompt_sdxl_negative.md      # SDXL negative prompts
    |   |   |-- prompt_sd15.md               # SD1.5 positive prompts
    |   |   |-- prompt_sd15_negative.md      # SD1.5 negative prompts
    |   |   |-- prompt_flux.md               # Additional notes/metadata
    |   |   |-- prompt_video.md              # Video prompts
    |   |   |-- prompt_video_wan22.md        # Video prompts for Wan2.2 model
    |   |   \-- prompt_florence.md           # Florence generated prompts

TypeB Project Structure psds/pngs are in subfolders:
    project_folder/
    |-- item_example/                        # Item subfolder
    |   |-- item_example.psd                 # Source PSD file (or .png)
    |   |-- prompt/                          # Prompt files subfolder
    Each subfolder is exactly ONE item named after the folder. Other PSD/PNG files
    in it (dated versions, alts, refs) and nested folders (backup, ref, gen) are
    not items. If no file matches the folder name exactly, the shortest-named
    variant starting with the folder name is used as source/preview.

TypeC Project Structure prompt-only (no PSD/PNG required):
    project_folder/
    |-- item_example/                        # Item subfolder (no PSD/PNG)
    |   |-- prompt/                          # Prompt files subfolder

TypeD Project Structure Upscale subfolder :
    project_folder/
    |-- item_example.psd                     # low res PSD file (or .png)
    |-- Upscale/                             # Upscale subfolder
    |   |-- item_example/                    # Item subfolder
    |   |   |-- prompt/                      # Prompt files subfolder

FEATURES TODO :
- [ ] use florence and other llms to add to and modify a prompt toward a style guide and examples per the modeltype
- [ ] separate the UI into its own class for modularity
- [ ] color code the video prompt entryas muted purple
- [ ] add a button to multiply the strength of anythig with strength over 1 , to reduce
- [ ] add more "Simplify" prompt buttons such as = ( remove loras ) , deduplicate ( comma delimeter based)

VERSION::20261219
STATUS::working
"""

import os
import re
import json
import shutil
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, filedialog

from PIL import Image, ImageTk

#region CONST
# Centralized prompt type configuration: prompt_type_key -> (filename, content_field, path_field)
PROMPT_TYPE_CONFIG = {
    "sdxl_pos":    ("prompt_sdxl.md",             "prompt_sdxl_content",         "prompt_sdxl_path"),
    "sdxl_neg":    ("prompt_sdxl_negative.md",    "prompt_sdxl_neg_content",     "prompt_sdxl_neg_path"),
    "sd15_pos":    ("prompt_sd15.md",             "prompt_sd15_content",         "prompt_sd15_path"),
    "sd15_neg":    ("prompt_sd15_negative.md",    "prompt_sd15_neg_content",     "prompt_sd15_neg_path"),
    "flux":        ("prompt_flux.md",             "prompt_flux_content",         "prompt_flux_path"),
    "krea2":       ("prompt_krea2.md",            "prompt_krea2_content",        "prompt_krea2_path"),
    "video":       ("prompt_video.md",            "prompt_video_content",        "prompt_video_path"),
    "video_wan22": ("prompt_video_wan22.md",      "prompt_video_wan22_content",  "prompt_video_wan22_path"),
    "florence":    ("prompt_florence.md",         "prompt_florence_content",     "prompt_florence_path"),
}

# UI widget config for each prompt type: (prompt_type_key, display_label, column_bg_color, short_label)
PROMPT_COLUMN_LAYOUT = [
    ("sdxl_pos",    "SDXL Positive",  "#2a332a", "SDXL+"),
    ("sdxl_neg",    "SDXL Negative",  "#332a2a", "SDXL-"),
    ("sd15_pos",    "SD15 Positive",  "#2a332a", "SD15+"),
    ("sd15_neg",    "SD15 Negative",  "#332a2a", "SD15-"),
    ("flux",        "Flux",           "#2d2d2d", "Flux"),
    ("krea2",       "Krea2",          "#2d2a33", "Krea2"),
    ("video",       "Video",          "#332d33", "Video"),
    ("video_wan22", "Video Wan22",    "#332d33", "Wan22"),
    ("florence",    "Florence",       "#2d2d2d", "Flor"),
]

PROMPT_MD_FILENAMES = [config_entry[0] for config_entry in PROMPT_TYPE_CONFIG.values()]

# Dark-theme widget colors shared with the other revised tools (see project AGENTS.md)
INPUT_FIELD_BG_COLOR = "#000000"
INPUT_FIELD_FG_COLOR = "#d3d3d3"
INPUT_SELECT_BG_COLOR = "#3a5070"
BUTTON_FG_COLOR = "#e8e8e8"
BUTTON_CATEGORY_COLORS = {
    "fileload": ("#3d5c42", "#4c7252", "#2e4732"),   # muted green: save/load/generate
    "process": ("#3a5070", "#486388", "#2c3e57"),    # muted blue: folder/batch processing
    "edit": ("#57446e", "#6a5484", "#42344f"),       # muted purple: prompt editing/creating
}
TOGGLE_TEXT_COLOR = "#7cc4ff"
TOGGLE_ON_BG_COLOR = "#2e7d42"
TOGGLE_OFF_BG_COLOR = "#7a3232"
STATIC_LABEL_FG_COLOR = "#b8b8b8"
SCROLLBAR_SLIDER_COLOR = "#1e90ff"
SCROLLBAR_SLIDER_ACTIVE_COLOR = "#4dabff"
SCROLLBAR_TROUGH_COLOR = "#161616"
SECTION_TITLE_FG_COLOR = "#1e90ff"
APP_BG_COLOR = "#121212"

ENTRY_NAME_VALID_PATTERN = re.compile(r'^[\w\- ]+$')
PARENT_FOLDER_NAVIGATION_ENTRY = ".."
#endregion

#region PROMPT
# Pure prompt-text transforms - no UI or file access, safe to unit test in isolation.

def cleanup_prompt_text(prompt_text: str) -> str:
    """Tidy commas/whitespace left behind after syntax removal.
    Per line: collapse duplicate commas (empty segments) into one while
    keeping the existing spacing around commas, so
    'a , <lora:x:1> , b' -> 'a , b'. Lines that had content but become
    empty are removed; originally blank lines are kept."""
    output_lines = []
    for prompt_line in prompt_text.split("\n"):
        was_blank = (prompt_line.strip() == "")
        cleaned_line = re.sub(r",(?:[ \t]*,)+", ",", prompt_line)
        cleaned_line = re.sub(r"[ \t]{2,}", " ", cleaned_line)
        cleaned_line = re.sub(r"^[ \t]*,[ \t]*", "", cleaned_line).rstrip()
        if cleaned_line.strip(", \t") == "":
            cleaned_line = ""
        if cleaned_line or was_blank:
            output_lines.append(cleaned_line)
    return "\n".join(output_lines).strip("\n")


def strip_prompt_weights(prompt_text: str) -> str:
    """Strip SD emphasis syntax while keeping the inner text:
    (word:1.3) -> word, (word:0.9) -> word, ((word)) -> word,
    (word) -> word, [word] -> word.
    Escaped \\( \\) \\[ \\] are left untouched."""
    inner_content_pattern = r"((?:[^()\\]|\\.)*?)"
    weighted_paren_pattern = re.compile(r"(?<!\\)\(" + inner_content_pattern + r"\s*:\s*[-+]?(?:\d+(?:\.\d*)?|\.\d+)\s*(?<!\\)\)")
    plain_paren_pattern = re.compile(r"(?<!\\)\(" + inner_content_pattern + r"(?<!\\)\)")
    bracket_pattern = re.compile(r"(?<!\\)\[((?:[^\[\]\\]|\\.)*?)(?<!\\)\]")
    # Unwrap innermost (content:weight) groups first, looping for nesting
    previous_text = None
    while previous_text != prompt_text:
        previous_text = prompt_text
        prompt_text = weighted_paren_pattern.sub(r"\1", prompt_text)
    # Then unwrap remaining plain parens/brackets, looping for nesting
    previous_text = None
    while previous_text != prompt_text:
        previous_text = prompt_text
        prompt_text = plain_paren_pattern.sub(r"\1", prompt_text)
        prompt_text = bracket_pattern.sub(r"\1", prompt_text)
    return prompt_text


def dedupe_prompt_segments(prompt_text: str) -> str:
    """Remove repeated comma-delimited segments (whole word clusters, not
    single words), keeping the first occurrence across the whole prompt.
    Comparison ignores case and extra whitespace:
    'realistic , realistic film , 4k , realistic , 4k' -> 'realistic , realistic film , 4k'
    while 'detailed textures , highly detailed' is left untouched."""
    seen_segment_keys = set()
    output_lines = []
    for prompt_line in prompt_text.split("\n"):
        line_segments = prompt_line.split(",")
        kept_segments = []
        for segment_index, segment_text in enumerate(line_segments):
            segment_key = " ".join(segment_text.lower().split())
            if segment_key and segment_key in seen_segment_keys:
                continue
            seen_segment_keys.add(segment_key)
            kept_segments.append((segment_index, segment_text))
        new_line = ",".join(segment_text for _, segment_text in kept_segments)
        if kept_segments and kept_segments[0][0] != 0:
            new_line = new_line.lstrip()
        if new_line.strip(", \t") or not prompt_line.strip():
            output_lines.append(new_line)
    return "\n".join(output_lines)


def remove_lora_tags(prompt_text: str) -> str:
    """Remove all <lora:name:weight> tags and tidy leftover commas.
    Lines containing only lora tags are dropped entirely."""
    without_lora_lines = re.sub(r"^(?:[ \t]*<lora:[^>]*>)+[ \t]*\n", "", prompt_text,
                                flags=re.IGNORECASE | re.MULTILINE)
    without_lora_lines = re.sub(r"<lora:[^>]*>", "", without_lora_lines, flags=re.IGNORECASE)
    return cleanup_prompt_text(without_lora_lines)


def parse_banned_clusters(banned_text: str) -> list:
    """Split a banned list into word clusters: one per line and/or comma separated."""
    clusters = []
    for cluster_part in re.split(r"[,\n]", banned_text):
        cluster_part = " ".join(cluster_part.split())
        if cluster_part and cluster_part.lower() not in (existing.lower() for existing in clusters):
            clusters.append(cluster_part)
    return clusters


def remove_banned_clusters(prompt_text: str, banned_clusters: list) -> str:
    """Remove each banned word cluster (case-insensitive, whole words only),
    wherever it appears, then tidy leftover commas."""
    for cluster in sorted(banned_clusters, key=len, reverse=True):
        cluster_words = [re.escape(word) for word in cluster.split()]
        if cluster_words:
            prompt_text = re.sub(r"(?<!\w)" + r"\s+".join(cluster_words) + r"(?!\w)", "", prompt_text, flags=re.IGNORECASE)
    return cleanup_prompt_text(prompt_text)
#endregion

#region SCAN
# Pure filesystem scanning logic - no UI. Returns plain data; the app renders it.

def validate_entry_name(entry_name: str) -> bool:
    """New item names may only contain word characters, dashes, underscores and spaces."""
    return bool(entry_name) and bool(ENTRY_NAME_VALID_PATTERN.match(entry_name))


def read_item_prompt_data(prompt_parent_folder: str) -> dict:
    """Read every known prompt .md under <prompt_parent_folder>/prompt (or fallback 'prompts').
    Returns {prompt_type_key: {"content": str, "path": str}} - missing files read as blank."""
    prompt_folder = os.path.join(prompt_parent_folder, "prompt")
    if not os.path.isdir(prompt_folder):
        fallback_prompt_folder = os.path.join(prompt_parent_folder, "prompts")
        if os.path.isdir(fallback_prompt_folder):
            prompt_folder = fallback_prompt_folder
    prompt_data = {}
    for prompt_type_key, (prompt_filename, _content_field, _path_field) in PROMPT_TYPE_CONFIG.items():
        prompt_file_path = os.path.join(prompt_folder, prompt_filename)
        prompt_content = ""
        if os.path.isfile(prompt_file_path):
            try:
                with open(prompt_file_path, "r", encoding="utf-8") as prompt_file_handle:
                    prompt_content = prompt_file_handle.read()
            except Exception as read_error:
                print(f"[SCAN] failed to read '{prompt_file_path}': {read_error}")
        prompt_data[prompt_type_key] = {"content": prompt_content, "path": prompt_file_path}
    return prompt_data


def pick_item_source_files(item_folder: str, item_base_name: str) -> tuple:
    """Pick the source (PSD/PSB/PNG) and preview PNG for a single-item folder.
    Prefers files named exactly after the folder, then the shortest-named
    variant starting with the folder name (e.g. '<name>_alt_01.psd').
    Returns (source_file_path, preview_png_path); either may be None."""
    lowercase_base = item_base_name.lower()
    psd_candidates = []
    png_candidates = []
    for folder_filename in os.listdir(item_folder):
        file_stem, file_ext = os.path.splitext(folder_filename)
        if file_ext.lower() in (".psd", ".psb", ".png") and file_stem.lower().startswith(lowercase_base) \
                and os.path.isfile(os.path.join(item_folder, folder_filename)):
            if file_ext.lower() == ".png":
                png_candidates.append((file_stem, folder_filename))
            else:
                psd_candidates.append((file_stem, folder_filename))

    def best_matching_file(candidates, preferred_stem=None):
        if not candidates:
            return None, None
        wanted_stem = (preferred_stem or item_base_name).lower()
        best_stem, best_filename = min(candidates, key=lambda c: (c[0].lower() != wanted_stem, len(c[0]), c[1].lower()))
        return best_stem, os.path.join(item_folder, best_filename)

    psd_stem, psd_path = best_matching_file(psd_candidates)
    png_stem, png_path = best_matching_file(png_candidates)
    if psd_stem and png_stem and png_stem.lower() != lowercase_base:
        _, png_path = best_matching_file(png_candidates, preferred_stem=psd_stem)
    return psd_path or png_path, png_path


def make_item_record(item_base_name: str, source_file_path, preview_png_path, prompt_parent_folder: str) -> dict:
    """Build one item record: identity + source/preview paths + per-prompt-type content/paths."""
    item_record = {
        "base_name": item_base_name,
        "psd_path": source_file_path,
        "png_path": preview_png_path,
        "subfolder_path": prompt_parent_folder,
    }
    prompt_data = read_item_prompt_data(prompt_parent_folder)
    for prompt_type_key, (_filename, content_field, path_field) in PROMPT_TYPE_CONFIG.items():
        item_record[content_field] = prompt_data[prompt_type_key]["content"]
        item_record[path_field] = prompt_data[prompt_type_key]["path"]
    return item_record


def scan_project_items(project_folder: str, psds_in_root: bool, secondary_folder_name: str = "",
                       folder_filter: str = None, scan_logger=print) -> list:
    """
    Scan a project folder and return item records (see make_item_record).
    TypeA (psds_in_root=True): items live directly in the root. TypeB: one item per
    category subfolder. secondary_folder_name (e.g. 'Upscale') redirects TypeA scanning
    into that subfolder, or TypeB scanning into <category>/<secondary>.
    scan_logger receives structural parse messages.
    """
    scanned_items = []

    def log(scan_message):
        if scan_logger:
            scan_logger(scan_message)

    scan_mode_name = "TypeA (PSDs in root)" if psds_in_root else "TypeB (PSDs in subfolders)"
    log("=" * 60)
    log(f"scan start | project='{project_folder}'")
    log(f"  mode={scan_mode_name} | secondary='{secondary_folder_name or '(none)'}' | folder_filter='{folder_filter or '(none)'}'")

    if not project_folder or not os.path.isdir(project_folder):
        log(f"  ABORT: project folder not found: '{project_folder}'")
        return scanned_items

    effective_scan_root = project_folder
    if psds_in_root and secondary_folder_name:
        secondary_candidate = os.path.join(project_folder, secondary_folder_name)
        if os.path.isdir(secondary_candidate):
            effective_scan_root = secondary_candidate
            log(f"  secondary applied -> scanning inside '{secondary_candidate}'")
        else:
            log(f"  WARNING: secondary '{secondary_folder_name}' set but folder does not exist: '{secondary_candidate}' (falling back to project root)")

    def add_item(item_base_name, source_file_path, preview_png_path, prompt_parent_folder):
        scanned_items.append(make_item_record(item_base_name, source_file_path, preview_png_path, prompt_parent_folder))

    if psds_in_root:  # TypeA: PSDs/PSBs/PNGs in root
        log(f"  TypeA: searching for items directly in '{effective_scan_root}'")
        root_item_files = [fname for fname in os.listdir(effective_scan_root) if fname.lower().endswith((".psd", ".psb"))]
        root_item_files.sort()
        processed_base_names = set()
        for item_filename in root_item_files:
            item_base_name = os.path.splitext(item_filename)[0]
            source_file_path = os.path.join(effective_scan_root, item_filename)
            preview_png_path = os.path.join(effective_scan_root, item_base_name + ".png")
            if not os.path.isfile(preview_png_path):
                preview_png_path = None
            item_subfolder = os.path.join(effective_scan_root, item_base_name)
            if not os.path.isdir(item_subfolder):
                log(f"  ADD '{item_base_name}': no item subfolder yet '{item_subfolder}' (prompt folder will be created on first save)")
            log(f"  ADD '{item_base_name}': item subfolder '{item_subfolder}', prompts at '{os.path.join(item_subfolder, 'prompt')}'")
            add_item(item_base_name, source_file_path, preview_png_path, item_subfolder)
            processed_base_names.add(item_base_name)

        # Standalone PNG files that don't have a PSD/PSB
        for folder_filename in os.listdir(effective_scan_root):
            if folder_filename.lower().endswith(".png"):
                item_base_name = os.path.splitext(folder_filename)[0]
                if item_base_name in processed_base_names:
                    continue
                preview_png_path = os.path.join(effective_scan_root, folder_filename)
                item_subfolder = os.path.join(effective_scan_root, item_base_name)
                add_item(item_base_name, preview_png_path, preview_png_path, item_subfolder)
                processed_base_names.add(item_base_name)

        # Folders with only a prompt subfolder (or nothing yet) are still potential items
        for folder_entry in os.listdir(effective_scan_root):
            entry_full_path = os.path.join(effective_scan_root, folder_entry)
            if not os.path.isdir(entry_full_path):
                continue
            if folder_entry in processed_base_names:
                continue
            add_item(folder_entry, None, None, entry_full_path)
            processed_base_names.add(folder_entry)

    else:  # TypeB: one item per category subfolder (optionally inside <category>/<secondary>)
        category_folder_names = [fname for fname in os.listdir(project_folder)
                                 if os.path.isdir(os.path.join(project_folder, fname))]
        category_folder_names.sort()
        log(f"  TypeB: {len(category_folder_names)} category folders under '{project_folder}' -> {category_folder_names}")

        for category_folder_name in category_folder_names:
            if folder_filter and category_folder_name != folder_filter:
                continue
            expected_item_base_name = category_folder_name
            if secondary_folder_name:
                target_item_folder = os.path.join(project_folder, category_folder_name, secondary_folder_name)
            else:
                target_item_folder = os.path.join(project_folder, category_folder_name)

            log(f"  category '{category_folder_name}': target='{target_item_folder}' | expected item base name='{expected_item_base_name}'")
            if not os.path.isdir(target_item_folder):
                log("    SKIP: target folder does not exist")
                continue

            if not secondary_folder_name:
                # Single-item folder: the item is named after the folder itself.
                source_file_path, preview_png_path = pick_item_source_files(target_item_folder, expected_item_base_name)
                log(f"    ADD '{expected_item_base_name}': source='{source_file_path}' preview='{preview_png_path}' | prompts expected at '{os.path.join(target_item_folder, 'prompt')}'")
                add_item(expected_item_base_name, source_file_path, preview_png_path, target_item_folder)
                continue

            # Upscale-style multi-item folder: every PSD/PSB is an item
            psd_item_files = [fname for fname in os.listdir(target_item_folder) if fname.lower().endswith((".psd", ".psb"))]
            log(f"    PSD/PSB found: {psd_item_files}")
            processed_base_names = set()

            for item_filename in sorted(psd_item_files):
                item_base_name = os.path.splitext(item_filename)[0]
                item_prompt_subfolder = os.path.join(target_item_folder, item_base_name)
                source_file_path = os.path.join(target_item_folder, item_filename)
                preview_png_path = os.path.join(target_item_folder, item_base_name + ".png")
                if not os.path.isfile(preview_png_path):
                    preview_png_path = None
                # If the base name matches the category folder, prompts go directly in
                # target_item_folder/prompt/; otherwise in the item's own subfolder.
                if item_base_name == expected_item_base_name:
                    prompt_parent_folder = target_item_folder
                else:
                    prompt_parent_folder = item_prompt_subfolder
                    if not os.path.isdir(item_prompt_subfolder):
                        log(f"    ADD PSD '{item_filename}': no item subfolder yet '{item_prompt_subfolder}' (will create on save)")
                log(f"    ADD '{item_base_name}': prompts expected at '{os.path.join(prompt_parent_folder, 'prompt')}'")
                add_item(item_base_name, source_file_path, preview_png_path, prompt_parent_folder)
                processed_base_names.add(item_base_name)

            # Standalone PNG files without a PSD/PSB
            for folder_filename in os.listdir(target_item_folder):
                if not folder_filename.lower().endswith(".png"):
                    continue
                item_base_name = os.path.splitext(folder_filename)[0]
                if item_base_name in processed_base_names:
                    continue
                item_prompt_subfolder = os.path.join(target_item_folder, item_base_name)
                preview_png_path = os.path.join(target_item_folder, folder_filename)
                if item_base_name == expected_item_base_name:
                    prompt_parent_folder = target_item_folder
                else:
                    prompt_parent_folder = item_prompt_subfolder
                    if not os.path.isdir(item_prompt_subfolder):
                        log(f"    ADD PNG '{folder_filename}': no item subfolder yet '{item_prompt_subfolder}' (will create on save)")
                log(f"    ADD '{item_base_name}' (PNG): prompts expected at '{os.path.join(prompt_parent_folder, 'prompt')}'")
                add_item(item_base_name, preview_png_path, preview_png_path, prompt_parent_folder)
                processed_base_names.add(item_base_name)

            # The category folder itself as a prompt-only/folder-only item
            if expected_item_base_name not in processed_base_names:
                add_item(expected_item_base_name, None, None, target_item_folder)
                prompt_subfolder_path = os.path.join(target_item_folder, "prompt")
                if os.path.isdir(prompt_subfolder_path):
                    log(f"    ADD '{expected_item_base_name}' (prompt-only): prompts at '{prompt_subfolder_path}'")
                else:
                    log(f"    ADD '{expected_item_base_name}' (folder-only): no prompt folder yet '{prompt_subfolder_path}' (will create on save)")

    log(f"scan done | {len(scanned_items)} item(s) parsed: {[item['base_name'] for item in scanned_items]}")
    log("=" * 60)
    return scanned_items


def create_prompt_md_files_for_item(prompt_parent_folder: str):
    """Create the prompt/ subfolder and any missing blank .md files for an item."""
    prompt_folder = os.path.join(prompt_parent_folder, "prompt")
    os.makedirs(prompt_folder, exist_ok=True)
    for prompt_filename in PROMPT_MD_FILENAMES:
        prompt_file_path = os.path.join(prompt_folder, prompt_filename)
        if not os.path.exists(prompt_file_path):
            open(prompt_file_path, 'w', encoding='utf-8').close()


def create_md_files_for_psd(psd_filename: str, containing_directory: str):
    """Given a PSD file name (e.g., 'item_example.psd'), create its subfolder and blank MD files."""
    item_base_name = os.path.splitext(psd_filename)[0]
    item_subfolder = os.path.join(containing_directory, item_base_name)
    os.makedirs(item_subfolder, exist_ok=True)
    create_prompt_md_files_for_item(item_subfolder)
#endregion

#region WIDGETS
# Shared dark-theme widget factories, same conventions as the other revised tools.

def create_state_toggle_widget(parent, label_text: str, bool_variable: tk.BooleanVar,
                               toggle_command=None) -> tk.Checkbutton:
    """
    A checkbutton drawn as a solid red/green toggle face (no small "x" indicator):
    green when the variable is True, red when False, light blue text.
    The face color is driven by a variable trace so it cannot desync.
    """
    toggle_widget = tk.Checkbutton(
        parent, text=label_text, variable=bool_variable, indicatoron=False,
        bg=TOGGLE_OFF_BG_COLOR, fg=TOGGLE_TEXT_COLOR,
        activebackground=TOGGLE_OFF_BG_COLOR, activeforeground=TOGGLE_TEXT_COLOR,
        selectcolor=TOGGLE_ON_BG_COLOR,
        font=("Segoe UI", 8, "bold"), padx=6, pady=1, bd=1, relief=tk.RAISED,
        cursor="hand2", command=toggle_command)

    def _refresh_toggle_face(*_args):
        toggle_is_on = bool(bool_variable.get())
        toggle_widget.configure(
            bg=TOGGLE_ON_BG_COLOR if toggle_is_on else TOGGLE_OFF_BG_COLOR,
            activebackground=TOGGLE_ON_BG_COLOR if toggle_is_on else TOGGLE_OFF_BG_COLOR)

    bool_variable.trace_add("write", _refresh_toggle_face)
    toggle_widget.after_idle(_refresh_toggle_face)
    return toggle_widget


def create_section_title_label(parent, title_text: str) -> tk.Label:
    """Large blue bold label marking the start of a UI sub-area."""
    return tk.Label(parent, text=title_text, fg=SECTION_TITLE_FG_COLOR, bg=APP_BG_COLOR,
                    font=("Segoe UI", 12, "bold"), anchor="w")


def style_input_listbox(listbox_widget: tk.Listbox):
    """Apply the pure-black input style to a plain tk Listbox."""
    listbox_widget.configure(bg=INPUT_FIELD_BG_COLOR, fg=INPUT_FIELD_FG_COLOR,
                             selectbackground=INPUT_SELECT_BG_COLOR, selectforeground="#ffffff",
                             highlightthickness=0, relief=tk.FLAT)


def configure_dark_theme_colors(ttk_style: ttk.Style):
    """Input fields pure black with light grey text; buttons muted colors by category;
    scrollbars dark with bright blue slider and arrows; static labels light grey."""
    ttk_style.configure("TEntry", fieldbackground=INPUT_FIELD_BG_COLOR, foreground=INPUT_FIELD_FG_COLOR,
                        insertcolor=INPUT_FIELD_FG_COLOR)
    ttk_style.map("TEntry", fieldbackground=[("disabled", "#222222")],
                  foreground=[("disabled", "#666666")])
    for category_name, (normal_color, active_color, pressed_color) in BUTTON_CATEGORY_COLORS.items():
        style_name = f"{category_name}.TButton"
        ttk_style.configure(style_name, background=normal_color, foreground=BUTTON_FG_COLOR,
                            bordercolor="#222222", focusthickness=0, padding=(8, 3))
        ttk_style.map(style_name,
                      background=[("pressed", pressed_color), ("active", active_color), ("disabled", "#333333")],
                      foreground=[("disabled", "#777777")])
    ttk_style.configure("TButton", padding=(8, 3))
    ttk_style.configure("TLabel", background=APP_BG_COLOR, foreground=STATIC_LABEL_FG_COLOR)
    ttk_style.configure("TFrame", background=APP_BG_COLOR)
    ttk_style.configure("TScrollbar", background=SCROLLBAR_SLIDER_COLOR, troughcolor=SCROLLBAR_TROUGH_COLOR,
                        arrowcolor=SCROLLBAR_SLIDER_COLOR, bordercolor=SCROLLBAR_TROUGH_COLOR,
                        darkcolor=SCROLLBAR_SLIDER_COLOR, lightcolor=SCROLLBAR_SLIDER_COLOR)
    ttk_style.map("TScrollbar",
                  background=[("pressed", "#0f6fe0"), ("active", SCROLLBAR_SLIDER_ACTIVE_COLOR),
                              ("disabled", "#444444")],
                  arrowcolor=[("disabled", "#444444")])
    ttk_style.configure("TMenubutton", background="#2d2d2d", foreground=INPUT_FIELD_FG_COLOR)
#endregion

#region APP
class ProjectPromptEntryApp(tk.Tk):
    """
    Tkinter app for editing per-item Stable Diffusion prompt .md files across a project.
    Left: folder navigation and TypeB subfolder filter panels. Center: scrollable item table
    with one row per item (thumbnail + one small editor per prompt type). Right: large editor panel
    for the focused field. All edits auto-save to the .md files (debounced).
    """

    #region INIT
    def __init__(self, default_folder=""):
        super().__init__()
        self.title("Item Data Entry")
        self.geometry("1600x800")
        self.configure(bg=APP_BG_COLOR)

        ttk_style = ttk.Style(self)
        try:
            ttk_style.theme_use("clam")
        except Exception:
            pass
        configure_dark_theme_colors(ttk_style)

        # Project folder state
        self.project_folder_var = tk.StringVar(value=default_folder)
        self.loaded_project_folder_path = default_folder
        self.secondary_folder_var = tk.StringVar(value="")
        self.selected_folder_filter = None  # active subfolder filter from the folders panel (TypeB only)
        self.item_search_filter_var = tk.StringVar(value="")
        self.new_entry_name_var = tk.StringVar()

        # Settings / filter state
        self.filter_blank_only_var = tk.BooleanVar(value=False)
        self.psds_in_root_var = tk.BooleanVar(value=True)
        self.debug_mode_var = tk.BooleanVar(value=False)
        self.show_subfolders_panel_var = tk.BooleanVar(value=False)
        self.prompt_column_visible_vars = {
            prompt_type_key: tk.BooleanVar(value=True) for prompt_type_key in PROMPT_TYPE_CONFIG
        }

        # Scanned item data + active editor state
        self.scanned_items_data = []
        self.active_table_text_widget = None
        self.active_item_data = None
        self.active_prompt_type_key = None

        # Performance helpers
        self.thumbnail_photo_cache = {}       # (path, mtime, max_size) -> PhotoImage
        self.pending_file_save_after_ids = {} # file_path -> after() id for debounced writes

        # Batch confirmation state (inline bar, no messageboxes per project rules)
        self.pending_batch_action = None
        self.batch_confirm_after_id = None

        self._build_ui_layout()
        self.refresh_folders_panel()
        self.refresh_folder_navigation_panel()

        self.bind_all("<MouseWheel>", self._on_mousewheel_scroll, add=True)   # Windows
        self.bind_all("<Button-4>", self._on_mousewheel_scroll, add=True)     # Linux
        self.bind_all("<Button-5>", self._on_mousewheel_scroll, add=True)     # Linux
        self.protocol("WM_DELETE_WINDOW", self._on_app_close)
    #endregion

    #region UI
    def _build_ui_layout(self):
        control_frame = ttk.Frame(self)
        control_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(8, 2))
        self.control_frame = control_frame

        # --- Row 1: project name, save, quick-load saved projects ---
        project_row = ttk.Frame(control_frame)
        project_row.pack(side=tk.TOP, fill=tk.X, pady=1)
        self.project_name_var = tk.StringVar()
        project_name_entry = ttk.Entry(project_row, textvariable=self.project_name_var, width=18)
        project_name_entry.pack(side=tk.LEFT, padx=(0, 3))
        project_name_entry.insert(0, "ProjectName")
        ttk.Button(project_row, text="Save Project", style="fileload.TButton",
                   command=self.save_current_project_settings).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Label(project_row, text="|", foreground="#666666").pack(side=tk.LEFT, padx=(0, 5))
        self.saved_projects_frame = ttk.Frame(project_row)
        self.saved_projects_frame.pack(side=tk.LEFT, padx=(0, 12))
        self.status_label = ttk.Label(project_row, text="", foreground="#80ff80")
        self.status_label.pack(side=tk.LEFT, padx=(0, 12))
        self.refresh_saved_project_buttons()

        # --- Row 2: folder input, load, generate, secondary, add entry ---
        folder_row = ttk.Frame(control_frame)
        folder_row.pack(side=tk.TOP, fill=tk.X, pady=1)
        ttk.Label(folder_row, text="Folder:").pack(side=tk.LEFT, padx=3)
        ttk.Entry(folder_row, textvariable=self.project_folder_var, width=50).pack(side=tk.LEFT, padx=3)
        ttk.Button(folder_row, text="Load", style="fileload.TButton",
                   command=self.on_load_folder_clicked).pack(side=tk.LEFT, padx=3)
        ttk.Button(folder_row, text="Generate MD Files", style="process.TButton",
                   command=self.on_generate_md_files_clicked).pack(side=tk.LEFT, padx=3)
        ttk.Label(folder_row, text="Secondary:").pack(side=tk.LEFT, padx=(10, 0))
        secondary_entry = ttk.Entry(folder_row, textvariable=self.secondary_folder_var, width=14)
        secondary_entry.pack(side=tk.LEFT, padx=3)
        secondary_entry.bind("<Return>", lambda event: self.on_secondary_folder_changed())
        secondary_entry.bind("<FocusOut>", lambda event: self.on_secondary_folder_changed())
        ttk.Button(folder_row, text="Upscale", style="process.TButton",
                   command=lambda: self._set_secondary_folder_and_refresh("Upscale")).pack(side=tk.LEFT, padx=3)
        new_entry_field = ttk.Entry(folder_row, textvariable=self.new_entry_name_var, width=16)
        new_entry_field.pack(side=tk.LEFT, padx=(10, 3))
        new_entry_field.insert(0, "NewEntryName")
        ttk.Button(folder_row, text="ADD entry", style="edit.TButton",
                   command=self.on_add_entry_clicked).pack(side=tk.LEFT, padx=3)

        # --- Row 3: search filter and toggles ---
        filter_row = ttk.Frame(control_frame)
        filter_row.pack(side=tk.TOP, fill=tk.X, pady=1)
        ttk.Label(filter_row, text="Search Filter:").pack(side=tk.LEFT, padx=3)
        search_entry = ttk.Entry(filter_row, textvariable=self.item_search_filter_var, width=14)
        search_entry.pack(side=tk.LEFT, padx=3)
        search_entry.bind("<KeyRelease>", lambda event: self._on_search_filter_changed())
        create_state_toggle_widget(filter_row, "Blank prompts only", self.filter_blank_only_var,
                                   toggle_command=self.refresh_items_display).pack(side=tk.LEFT, padx=(8, 4))
        create_state_toggle_widget(filter_row, "PSDs in root", self.psds_in_root_var,
                                   toggle_command=self.on_structure_toggle).pack(side=tk.LEFT, padx=4)
        create_state_toggle_widget(filter_row, "Subfolders", self.show_subfolders_panel_var,
                                   toggle_command=self.on_subfolders_panel_toggle).pack(side=tk.LEFT, padx=4)
        create_state_toggle_widget(filter_row, "Debug", self.debug_mode_var,
                                   toggle_command=lambda: self.debug_print("Debug mode toggled: " + str(self.debug_mode_var.get()))
                                   ).pack(side=tk.LEFT, padx=4)
        ttk.Label(filter_row, text="|  Visible:").pack(side=tk.LEFT, padx=(10, 4))
        for prompt_type_key, _display_label, _bg_color, short_label in PROMPT_COLUMN_LAYOUT:
            create_state_toggle_widget(filter_row, short_label, self.prompt_column_visible_vars[prompt_type_key],
                                       toggle_command=self.on_column_visibility_toggle).pack(side=tk.LEFT, padx=1)

        # --- Row 4: batch actions on one prompt type of all listed items ---
        batch_row = ttk.Frame(control_frame)
        batch_row.pack(side=tk.TOP, fill=tk.X, pady=1)
        self.batch_label_to_key = {display_label: prompt_type_key
                                   for prompt_type_key, display_label, _bg, _short in PROMPT_COLUMN_LAYOUT}
        batch_display_labels = list(self.batch_label_to_key.keys())
        ttk.Label(batch_row, text="Batch on:").pack(side=tk.LEFT, padx=3)
        self.batch_target_var = tk.StringVar()
        ttk.OptionMenu(batch_row, self.batch_target_var, "Krea2", *batch_display_labels).pack(side=tk.LEFT, padx=3)
        ttk.Label(batch_row, text="|", foreground="#666666").pack(side=tk.LEFT, padx=4)
        ttk.Button(batch_row, text="Copy if empty from:", style="edit.TButton",
                   command=self.batch_copy_if_empty).pack(side=tk.LEFT, padx=3)
        self.batch_source_var = tk.StringVar()
        ttk.OptionMenu(batch_row, self.batch_source_var, "SDXL Positive", *batch_display_labels).pack(side=tk.LEFT, padx=3)
        ttk.Label(batch_row, text="|", foreground="#666666").pack(side=tk.LEFT, padx=4)
        ttk.Button(batch_row, text="Remove LORA", style="edit.TButton",
                   command=self.batch_remove_lora).pack(side=tk.LEFT, padx=3)
        ttk.Button(batch_row, text="Simplify", style="edit.TButton",
                   command=self.batch_simplify).pack(side=tk.LEFT, padx=3)
        ttk.Button(batch_row, text="Deduplicate", style="edit.TButton",
                   command=self.batch_dedupe).pack(side=tk.LEFT, padx=3)
        ttk.Label(batch_row, text="|", foreground="#666666").pack(side=tk.LEFT, padx=4)
        ttk.Label(batch_row, text="Banned:").pack(side=tk.LEFT, padx=3)
        self.banned_clusters_var = tk.StringVar()
        ttk.Entry(batch_row, textvariable=self.banned_clusters_var, width=40).pack(side=tk.LEFT, padx=3)
        ttk.Button(batch_row, text="Import list...", style="fileload.TButton",
                   command=self.import_banned_list).pack(side=tk.LEFT, padx=3)
        ttk.Button(batch_row, text="Remove banned", style="edit.TButton",
                   command=self.batch_remove_banned).pack(side=tk.LEFT, padx=3)

        # --- Inline batch confirmation bar (hidden until a batch action is requested) ---
        self.batch_confirm_frame = tk.Frame(self, bg="#4a3a1a")
        self.batch_confirm_label = tk.Label(self.batch_confirm_frame, text="", fg="#ffd080", bg="#4a3a1a",
                                            font=("Segoe UI", 10, "bold"))
        self.batch_confirm_label.pack(side=tk.LEFT, padx=10, pady=4)
        ttk.Button(self.batch_confirm_frame, text="CONFIRM - overwrite files", style="edit.TButton",
                   command=self._confirm_pending_batch).pack(side=tk.LEFT, padx=8)
        ttk.Button(self.batch_confirm_frame, text="Cancel", style="process.TButton",
                   command=self._cancel_pending_batch).pack(side=tk.LEFT, padx=4)

        # --- Table geometry constants: fixed pixel column widths so the frozen header,
        # the item rows and every item's cells line up exactly ---
        self.table_preview_minsize_px = 150
        self.table_text_width_chars = 25
        self.table_text_font = tkfont.nametofont("TkDefaultFont")
        self.table_text_col_minsize_px = int(self.table_text_font.measure("0" * self.table_text_width_chars)) + 8

        # --- Main content: [Folders][Subfolders][items table][editor panel] ---
        main_content = ttk.Frame(self)
        main_content.pack(fill=tk.BOTH, expand=True)

        # Center: scrollable items table
        self.table_container_frame = ttk.Frame(main_content)

        # Frozen header row lives in its own thin canvas, horizontally synchronized
        # with the items canvas below (both scroll together through one scrollbar)
        self.header_canvas = tk.Canvas(self.table_container_frame, height=28, bg=APP_BG_COLOR, highlightthickness=0)
        self.header_canvas.pack(side=tk.TOP, fill=tk.X, padx=(5, 0), pady=(0, 2))
        self.table_header_frame = ttk.Frame(self.header_canvas)
        self.header_canvas.create_window((0, 0), window=self.table_header_frame, anchor="nw")
        self.table_header_frame.grid_columnconfigure(0, minsize=self.table_preview_minsize_px)
        for column_index in range(1, len(PROMPT_COLUMN_LAYOUT) + 1):
            self.table_header_frame.grid_columnconfigure(column_index, minsize=self.table_text_col_minsize_px)
        items_title_label = create_section_title_label(self.table_header_frame, "ITEMS")
        items_title_label.grid(row=0, column=0, padx=(5, 10), sticky="w")

        self.column_header_labels = []
        for column_index, (_key, display_label, _bg, _short) in enumerate(PROMPT_COLUMN_LAYOUT):
            column_header = ttk.Label(self.table_header_frame, text=display_label, anchor="center")
            column_header.grid(row=0, column=column_index + 1, padx=0, sticky="ew")
            self.column_header_labels.append(column_header)

        self.items_table_hscroll = ttk.Scrollbar(self.table_container_frame, orient="horizontal")
        self.items_table_hscroll.pack(side=tk.BOTTOM, fill=tk.X)
        self.items_table_canvas = tk.Canvas(self.table_container_frame, bg=APP_BG_COLOR, highlightthickness=0)
        self.items_table_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.items_table_vscroll = ttk.Scrollbar(self.table_container_frame, orient="vertical",
                                                 command=self.items_table_canvas.yview)
        self.items_table_vscroll.pack(side=tk.RIGHT, fill=tk.Y)

        def _xview_items_and_header(*xview_args):
            self.items_table_canvas.xview(*xview_args)
            self.header_canvas.xview(*xview_args)

        self.items_table_hscroll.configure(command=_xview_items_and_header)
        self.items_table_canvas.configure(yscrollcommand=self.items_table_vscroll.set,
                                          xscrollcommand=self.items_table_hscroll.set)
        self.header_canvas.configure(xscrollcommand=self.items_table_hscroll.set)

        # TypeB subfolders panel (hidden by default)
        self.folders_panel = ttk.Frame(main_content)
        subfolders_title = create_section_title_label(self.folders_panel, "SUBFOLDERS")
        subfolders_title.pack(side=tk.TOP, anchor="w")
        self.folders_listbox = tk.Listbox(self.folders_panel, height=20, width=22)
        style_input_listbox(self.folders_listbox)
        self.folders_listbox.pack(side=tk.LEFT, fill=tk.Y)
        folders_scroll = ttk.Scrollbar(self.folders_panel, orient="vertical", command=self.folders_listbox.yview)
        folders_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.folders_listbox.configure(yscrollcommand=folders_scroll.set)
        self.folders_listbox.bind("<<ListboxSelect>>", self.on_folder_selected)

        # Far-left folder navigation panel: direct child folders of the loaded project folder.
        # Single-click only selects; double-click loads the selected child/parent folder.
        self.folder_navigation_panel = ttk.Frame(main_content)
        self.folder_navigation_panel.pack(side=tk.LEFT, fill=tk.Y, padx=(6, 2), pady=5)
        folder_navigation_title = create_section_title_label(self.folder_navigation_panel, "FOLDERS")
        folder_navigation_title.pack(side=tk.TOP, anchor="w")
        self.folder_navigation_listbox = tk.Listbox(self.folder_navigation_panel, height=20, width=22, fg="#9fd0ff")
        style_input_listbox(self.folder_navigation_listbox)
        self.folder_navigation_listbox.configure(fg="#9fd0ff")
        self.folder_navigation_listbox.pack(side=tk.LEFT, fill=tk.Y)
        folder_navigation_scroll = ttk.Scrollbar(self.folder_navigation_panel, orient="vertical",
                                                 command=self.folder_navigation_listbox.yview)
        folder_navigation_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.folder_navigation_listbox.configure(yscrollcommand=folder_navigation_scroll.set)
        self.folder_navigation_listbox.bind("<Double-Button-1>", self.on_folder_navigation_double_clicked)

        # Subfolders panel hidden by default (toggle via 'Subfolders' toggle)
        if not self.show_subfolders_panel_var.get():
            self.folders_panel.pack_forget()
        else:
            self.folders_panel.pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=5, after=self.folder_navigation_panel)

        self.table_container_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # The scrollable frame inside the table canvas
        self.items_table_frame = ttk.Frame(self.items_table_canvas)
        self.items_table_canvas_window = self.items_table_canvas.create_window((0, 0), window=self.items_table_frame, anchor="nw")
        self.items_table_frame.bind("<Configure>", self.on_table_frame_configure)

        # Right side: editor panel for the focused prompt field
        self.editor_panel_width_px = 920
        self.editor_panel = ttk.Frame(main_content, width=self.editor_panel_width_px)
        self.editor_panel.pack_propagate(False)

        editor_panel_content = ttk.Frame(self.editor_panel)
        editor_panel_content.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.editor_title_label = create_section_title_label(editor_panel_content, "EDITOR")
        self.editor_title_label.pack(side=tk.TOP, anchor="w", padx=4)
        self.active_item_name_label = ttk.Label(editor_panel_content, text="",
                                                font=("TkDefaultFont", 14, "bold"), foreground="#c0e0ff")
        self.active_item_name_label.pack(side=tk.TOP, pady=(5, 0))
        self.active_preview_label = ttk.Label(editor_panel_content, text="")
        self.active_preview_label.pack(side=tk.TOP, pady=5)
        self.active_field_label = ttk.Label(editor_panel_content, text="No field selected",
                                            font=("TkDefaultFont", 12, "bold"))
        self.active_field_label.pack(side=tk.TOP, pady=5)

        editor_button_frame = ttk.Frame(editor_panel_content)
        editor_button_frame.pack(side=tk.TOP, fill=tk.X, pady=(0, 5))
        ttk.Button(editor_button_frame, text="Simplify", style="edit.TButton",
                   command=self.simplify_active_prompt).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(editor_button_frame, text="Remove LORA", style="edit.TButton",
                   command=self.remove_lora_active_prompt).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(editor_button_frame, text="Deduplicate", style="edit.TButton",
                   command=self.dedupe_active_prompt).pack(side=tk.LEFT, padx=(0, 6))

        copy_row_frame = ttk.Frame(editor_panel_content)
        copy_row_frame.pack(side=tk.TOP, fill=tk.X)
        self.copy_to_var = tk.StringVar()
        self.copy_to_options = [(display_label, prompt_type_key)
                                for prompt_type_key, display_label, _bg, _short in PROMPT_COLUMN_LAYOUT]
        self.copy_to_menu = ttk.OptionMenu(copy_row_frame, self.copy_to_var, None,
                                           *[label for label, _key in self.copy_to_options])
        self.copy_to_button = ttk.Button(copy_row_frame, text="Copy to selected field", style="edit.TButton",
                                         command=self.copy_active_text_to_field)
        self.copy_row_frame = copy_row_frame

        self.editor_panel_text_area = tk.Text(editor_panel_content, width=60, height=30,
                                              bg=INPUT_FIELD_BG_COLOR, fg=INPUT_FIELD_FG_COLOR,
                                              insertbackground=INPUT_FIELD_FG_COLOR,
                                              highlightthickness=0, relief=tk.FLAT)
        self.editor_panel_text_area.pack(side=tk.TOP, fill=tk.BOTH, expand=True, pady=5)
        self.editor_panel_text_area.bind("<KeyRelease>", self.on_editor_panel_text_edited)
        # Editor panel stays hidden until a table field is focused
    #endregion

    #region ENTRY
    def on_add_entry_clicked(self):
        """ADD entry button: create new item folder, stub .psd/.png files and blank .md files."""
        new_entry_name = self.new_entry_name_var.get().strip()
        if not new_entry_name:
            return
        if not validate_entry_name(new_entry_name):
            print("Invalid entry name.")
            self.show_status_message("Invalid entry name", error=True)
            return
        base_folder = self.project_folder_var.get().strip()
        if not base_folder or not os.path.isdir(base_folder):
            print("No valid project folder loaded.")
            self.show_status_message("No valid project folder loaded", error=True)
            return
        if self.psds_in_root_var.get():
            # TypeA: PSD and PNG in root, subfolder for prompts
            stub_psd_path = os.path.join(base_folder, f"{new_entry_name}.psd")
            stub_png_path = os.path.join(base_folder, f"{new_entry_name}.png")
            item_subfolder_path = os.path.join(base_folder, new_entry_name)
        else:
            # TypeB: subfolder with psd and png inside
            item_subfolder_path = os.path.join(base_folder, new_entry_name)
            stub_psd_path = os.path.join(item_subfolder_path, f"{new_entry_name}.psd")
            stub_png_path = os.path.join(item_subfolder_path, f"{new_entry_name}.png")
        os.makedirs(item_subfolder_path, exist_ok=True)
        if not os.path.exists(stub_png_path):
            stub_image = Image.new("RGB", (1024, 1024), color="black")
            stub_image.save(stub_png_path, format="PNG")
        # For the PSD stub, copy the PNG bytes (a PNG with .psd extension as a placeholder)
        if not os.path.exists(stub_psd_path):
            shutil.copyfile(stub_png_path, stub_psd_path)
        create_prompt_md_files_for_item(item_subfolder_path)
        self.scan_folder()
        self.new_entry_name_var.set("")
        self.show_status_message(f"Added entry '{new_entry_name}'", error=False)
    #endregion

    #region PROJECT
    @property
    def settings_file_path(self):
        return os.path.join(os.path.dirname(__file__), 'gen_project_prompt_settings.json')

    def save_current_project_settings(self):
        project_name = self.project_name_var.get().strip()
        if not project_name:
            self.show_status_message("Please enter a project name", error=True)
            return
        project_settings = {
            'folder': self.project_folder_var.get().strip(),
            'psds_in_root': self.psds_in_root_var.get(),
            'secondary_folder': self.secondary_folder_var.get().strip(),
        }
        all_saved_settings = {}
        if os.path.exists(self.settings_file_path):
            try:
                with open(self.settings_file_path, 'r', encoding='utf-8') as settings_file_handle:
                    all_saved_settings = json.load(settings_file_handle)
            except Exception:
                all_saved_settings = {}
        all_saved_settings[project_name] = project_settings
        try:
            with open(self.settings_file_path, 'w', encoding='utf-8') as settings_file_handle:
                json.dump(all_saved_settings, settings_file_handle, indent=2)
            self.show_status_message(f"Settings saved as '{project_name}'", error=False)
            self.refresh_saved_project_buttons()
        except Exception as save_error:
            self.show_status_message(f"Error saving settings: {str(save_error)}", error=True)

    def load_project_settings(self, project_name):
        if not os.path.exists(self.settings_file_path):
            self.show_status_message("No saved projects found.", error=True)
            return
        try:
            with open(self.settings_file_path, 'r', encoding='utf-8') as settings_file_handle:
                all_saved_settings = json.load(settings_file_handle)
            if project_name not in all_saved_settings:
                self.show_status_message(f"Project '{project_name}' not found.", error=True)
                return
            project_settings = all_saved_settings[project_name]
            self.project_folder_var.set(project_settings.get('folder', ''))
            self.psds_in_root_var.set(project_settings.get('psds_in_root', True))
            self.secondary_folder_var.set(project_settings.get('secondary_folder', ''))
            self.loaded_project_folder_path = project_settings.get('folder', '')
            self.selected_folder_filter = None
            self.refresh_folder_navigation_panel()
            self.refresh_folders_panel()
            self.scan_folder()
            self.show_status_message(f"Loaded settings from '{project_name}'", error=False)
        except Exception as load_error:
            self.show_status_message(f"Error loading settings: {str(load_error)}", error=True)

    def refresh_saved_project_buttons(self):
        for old_widget in self.saved_projects_frame.winfo_children():
            old_widget.destroy()
        if not os.path.exists(self.settings_file_path):
            return
        try:
            with open(self.settings_file_path, 'r', encoding='utf-8') as settings_file_handle:
                all_saved_settings = json.load(settings_file_handle)
            for saved_project_name in all_saved_settings.keys():
                project_button = ttk.Button(self.saved_projects_frame, text=saved_project_name, width=14,
                                            style="fileload.TButton",
                                            command=lambda name=saved_project_name: self.load_project_settings(name))
                project_button.pack(side=tk.LEFT, padx=2)
        except Exception:
            pass

    def show_status_message(self, status_message, error=False):
        self.status_label.config(text=status_message, foreground=("#ff8080" if error else "#80ff80"))
        self.status_label.after(3000, lambda: self.status_label.config(text=""))

    def debug_print(self, debug_message: str):
        try:
            if getattr(self, 'debug_mode_var', None) and self.debug_mode_var.get():
                print(f"[gen_project_prompt_entry] {debug_message}")
        except Exception:
            pass
    #endregion

    #region FOLDERS
    def on_load_folder_clicked(self):
        """Load button: scan the user-specified folder and refresh the display."""
        folder_path = self.project_folder_var.get().strip()
        self.debug_print(f"on_load_folder_clicked() called. folder='{folder_path}'")
        if not folder_path or not os.path.isdir(folder_path):
            self.debug_print(f"Folder does not exist: {folder_path}")
            self.show_status_message("Folder does not exist", error=True)
            return
        self.loaded_project_folder_path = folder_path
        self.selected_folder_filter = None
        self.refresh_folder_navigation_panel()
        self.refresh_folders_panel()
        self.scan_folder()

    def on_secondary_folder_changed(self):
        self.selected_folder_filter = None
        self.debug_print(f"on_secondary_folder_changed(): secondary='{self.secondary_folder_var.get().strip()}'")
        self.refresh_folders_panel()
        self.scan_folder()

    def _set_secondary_folder_and_refresh(self, secondary_folder_name: str):
        self.secondary_folder_var.set(secondary_folder_name)
        self.on_secondary_folder_changed()

    def _on_search_filter_changed(self):
        self.refresh_folder_navigation_panel()
        self.refresh_folders_panel()
        self.refresh_items_display()

    def on_structure_toggle(self):
        """Switching between TypeA (root) and TypeB (subfolders)."""
        self.selected_folder_filter = None
        self.debug_print(f"on_structure_toggle(): psds_in_root={self.psds_in_root_var.get()}")
        self.refresh_folders_panel()
        self.scan_folder()

    def _update_editor_panel_width(self):
        """Widen the editor panel when prompt columns are hidden, since the
        table no longer needs as much horizontal space."""
        hidden_column_count = sum(1 for visible_var in self.prompt_column_visible_vars.values() if not visible_var.get())
        new_panel_width = min(self.editor_panel_width_px + hidden_column_count * 80, 1400)
        self.editor_panel.configure(width=new_panel_width)

    def on_column_visibility_toggle(self):
        """Show/hide prompt-type columns: headers, grid minimum sizes and the item rows."""
        self._update_editor_panel_width()
        for column_index, (prompt_type_key, _label, _bg, _short) in enumerate(PROMPT_COLUMN_LAYOUT):
            column_visible = self.prompt_column_visible_vars[prompt_type_key].get()
            column_minsize = self.table_text_col_minsize_px if column_visible else 0
            column_header = self.column_header_labels[column_index] if column_index < len(self.column_header_labels) else None
            if column_header is not None:
                if column_visible:
                    column_header.grid()
                else:
                    column_header.grid_remove()
            self.table_header_frame.grid_columnconfigure(column_index + 1, minsize=column_minsize)
            self.items_table_frame.grid_columnconfigure(column_index + 1, minsize=column_minsize)
        self.refresh_items_display()

    def on_subfolders_panel_toggle(self):
        if self.show_subfolders_panel_var.get():
            self.folders_panel.pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=5, after=self.folder_navigation_panel)
        else:
            self.folders_panel.pack_forget()

    def refresh_folders_panel(self):
        """Populate the subfolders list (TypeB only; empty for TypeA)."""
        self.debug_print("refresh_folders_panel() start")
        if not hasattr(self, 'folders_listbox'):
            return
        self.folders_listbox.delete(0, tk.END)
        if not self.loaded_project_folder_path or not os.path.isdir(self.loaded_project_folder_path):
            return
        if self.psds_in_root_var.get():
            return
        parent_folder = self.loaded_project_folder_path
        try:
            folder_entries = os.listdir(parent_folder)
        except Exception as list_error:
            self.debug_print(f"refresh_folders_panel(): os.listdir error for '{parent_folder}': {list_error}")
            return
        subfolder_names = [entry_name for entry_name in folder_entries
                           if os.path.isdir(os.path.join(parent_folder, entry_name))]
        secondary_name = self.secondary_folder_var.get().strip()
        if secondary_name:
            subfolder_names = [entry_name for entry_name in subfolder_names
                               if os.path.isdir(os.path.join(parent_folder, entry_name, secondary_name))]
        search_text = self.item_search_filter_var.get().strip().lower()
        if search_text:
            subfolder_names = [entry_name for entry_name in subfolder_names if search_text in entry_name.lower()]
        subfolder_names.sort()
        for subfolder_name in subfolder_names:
            self.folders_listbox.insert(tk.END, subfolder_name)
        if self.folders_listbox.size() > 0:
            self.folders_listbox.selection_clear(0, tk.END)
            self.folders_listbox.selection_set(0)
            self.folders_listbox.activate(0)

    def on_folder_selected(self, _event):
        listbox_selection = self.folders_listbox.curselection()
        if not listbox_selection:
            return
        selected_folder_name = self.folders_listbox.get(listbox_selection[0])
        self.debug_print(f"on_folder_selected(): '{selected_folder_name}'")
        self.selected_folder_filter = selected_folder_name
        self.scan_folder()

    def refresh_folder_navigation_panel(self):
        """Populate the far-left 'Folders' list with direct child folders of the
        loaded project folder. A '..' entry at the top navigates back to the parent."""
        if not hasattr(self, 'folder_navigation_listbox'):
            return
        self.folder_navigation_listbox.delete(0, tk.END)
        base_folder = self.loaded_project_folder_path or self.project_folder_var.get().strip()
        if not base_folder or not os.path.isdir(base_folder):
            return

        normalized_base_folder = os.path.abspath(os.path.normpath(base_folder))
        parent_folder = os.path.dirname(normalized_base_folder)
        base_folder_is_root = os.path.normcase(parent_folder) == os.path.normcase(normalized_base_folder)
        if parent_folder and not base_folder_is_root and os.path.isdir(parent_folder):
            self.folder_navigation_listbox.insert(tk.END, PARENT_FOLDER_NAVIGATION_ENTRY)

        try:
            folder_entries = os.listdir(normalized_base_folder)
        except Exception as list_error:
            self.debug_print(f"refresh_folder_navigation_panel(): os.listdir error for '{normalized_base_folder}': {list_error}")
            return
        child_folder_names = [entry_name for entry_name in folder_entries
                              if os.path.isdir(os.path.join(normalized_base_folder, entry_name))
                              and not entry_name.startswith(".")]
        search_text = self.item_search_filter_var.get().strip().lower()
        if search_text:
            child_folder_names = [entry_name for entry_name in child_folder_names if search_text in entry_name.lower()]
        child_folder_names.sort(key=str.lower)
        for child_folder_name in child_folder_names:
            self.folder_navigation_listbox.insert(tk.END, child_folder_name)

    def _folder_navigation_index_for_event(self, event):
        """Return the listbox row under a mouse event, or None for empty space below the rows."""
        if event is None or self.folder_navigation_listbox.size() == 0:
            return None
        clicked_index = self.folder_navigation_listbox.nearest(event.y)
        clicked_row_bbox = self.folder_navigation_listbox.bbox(clicked_index)
        if clicked_row_bbox is None:
            return None
        _row_x, row_y, _row_width, row_height = clicked_row_bbox
        if event.y < row_y or event.y >= row_y + row_height:
            return None
        return clicked_index

    def on_folder_navigation_double_clicked(self, event):
        """Load the double-clicked child folder (or parent for '..') and rescan it."""
        clicked_index = self._folder_navigation_index_for_event(event)
        if clicked_index is None:
            return
        self.folder_navigation_listbox.selection_clear(0, tk.END)
        self.folder_navigation_listbox.selection_set(clicked_index)
        self.folder_navigation_listbox.activate(clicked_index)

        selected_entry_name = self.folder_navigation_listbox.get(clicked_index)
        base_folder = self.loaded_project_folder_path or self.project_folder_var.get().strip()
        if not base_folder:
            return
        normalized_base_folder = os.path.abspath(os.path.normpath(base_folder))
        if selected_entry_name == PARENT_FOLDER_NAVIGATION_ENTRY:
            new_folder_path = os.path.dirname(normalized_base_folder)
        else:
            new_folder_path = os.path.join(normalized_base_folder, selected_entry_name)
        new_folder_path = os.path.normpath(new_folder_path)

        if not os.path.isdir(new_folder_path):
            self.show_status_message("Folder does not exist", error=True)
            return
        if os.path.normcase(new_folder_path) == os.path.normcase(normalized_base_folder):
            return
        self.debug_print(f"on_folder_navigation_double_clicked(): loading '{new_folder_path}'")
        self.project_folder_var.set(new_folder_path)
        self.on_load_folder_clicked()

    def _on_mousewheel_scroll(self, event):
        """Scroll the items table unless the pointer is over a Text or Listbox widget
        (those scroll their own content)."""
        event_widget_class = event.widget.winfo_class()
        if event_widget_class in ('Text', 'Listbox'):
            return
        if event.num == 4:      # Linux scroll up
            self.items_table_canvas.yview_scroll(-1, "units")
        elif event.num == 5:    # Linux scroll down
            self.items_table_canvas.yview_scroll(1, "units")
        else:                   # Windows / Mac
            scroll_direction = -1 if event.delta > 0 else 1
            self.items_table_canvas.yview_scroll(scroll_direction, "units")

    def on_table_frame_configure(self, _event):
        self.items_table_canvas.config(scrollregion=self.items_table_canvas.bbox("all"))
    #endregion

    #region SCAN
    def scan_folder(self):
        """Flush pending edits, rescan the project folder and rebuild the items table."""
        self._flush_pending_file_saves()
        self.scanned_items_data = scan_project_items(
            self.loaded_project_folder_path,
            self.psds_in_root_var.get(),
            self.secondary_folder_var.get().strip(),
            self.selected_folder_filter,
            scan_logger=lambda message: print(f"[parse] {message}"))
        self.refresh_items_display()

    def on_generate_md_files_clicked(self):
        """Create blank .md files for each .psd in the loaded folder, if missing."""
        if not self.loaded_project_folder_path or not os.path.isdir(self.loaded_project_folder_path):
            print("No valid folder loaded. Cannot generate MD files.")
            self.show_status_message("No valid folder loaded", error=True)
            return
        effective_root = self.loaded_project_folder_path
        if self.psds_in_root_var.get():
            secondary_name = self.secondary_folder_var.get().strip()
            if secondary_name:
                secondary_candidate = os.path.join(self.loaded_project_folder_path, secondary_name)
                if os.path.isdir(secondary_candidate):
                    effective_root = secondary_candidate
        psd_filenames = [
            fname for fname in os.listdir(effective_root)
            if fname.lower().endswith('.psd') and os.path.isfile(os.path.join(effective_root, fname))
        ]
        for psd_filename in psd_filenames:
            create_md_files_for_psd(psd_filename, effective_root)
        self.scan_folder()
        self.show_status_message(f"Generated MD files for {len(psd_filenames)} PSD(s)", error=False)

    def _visible_items(self):
        """Items currently listed, after the search and blank-prompt filters."""
        blank_only = self.filter_blank_only_var.get()
        search_text = self.item_search_filter_var.get().strip().lower()
        visible_items = []
        for item_data in self.scanned_items_data:
            if search_text and search_text not in item_data["base_name"].lower():
                continue
            if blank_only:
                has_any_content = any(
                    item_data[content_field].strip()
                    for _key, (_fname, content_field, _path) in PROMPT_TYPE_CONFIG.items())
                if has_any_content:
                    continue
            visible_items.append(item_data)
        return visible_items
    #endregion

    #region TABLE
    def _load_thumbnail_photo(self, image_path: str, max_size_px: int):
        """Load a thumbnail PhotoImage with mtime-keyed caching so rebuilds stay cheap."""
        try:
            file_mtime = os.path.getmtime(image_path)
        except OSError:
            return None
        cache_key = (image_path, file_mtime, max_size_px)
        if cache_key in self.thumbnail_photo_cache:
            return self.thumbnail_photo_cache[cache_key]
        try:
            thumbnail_image = Image.open(image_path)
            thumbnail_image.thumbnail((max_size_px, max_size_px), Image.LANCZOS)
            thumbnail_photo = ImageTk.PhotoImage(thumbnail_image)
        except Exception as image_error:
            print(f"Error loading image {image_path}: {image_error}")
            return None
        if len(self.thumbnail_photo_cache) > 400:
            self.thumbnail_photo_cache.clear()  # simple bounded cache: drop all, refill on demand
        self.thumbnail_photo_cache[cache_key] = thumbnail_photo
        return thumbnail_photo

    def refresh_items_display(self):
        """Clear and rebuild the item rows, preserving the scroll position."""
        scroll_fraction = 0.0
        try:
            scroll_fraction = self.items_table_canvas.yview()[0]
        except Exception:
            pass
        for old_child in self.items_table_frame.winfo_children():
            old_child.destroy()

        # Flattened grid: every cell is a direct child of items_table_frame, so all
        # rows share one grid and columns line up exactly (with each other and the header).
        prompt_column_count = len(PROMPT_COLUMN_LAYOUT)
        self.items_table_frame.grid_columnconfigure(0, minsize=self.table_preview_minsize_px)
        for column_index in range(1, prompt_column_count + 1):
            prompt_type_key = PROMPT_COLUMN_LAYOUT[column_index - 1][0]
            column_minsize = self.table_text_col_minsize_px if self.prompt_column_visible_vars[prompt_type_key].get() else 0
            self.items_table_frame.grid_columnconfigure(column_index, minsize=column_minsize)

        grid_row_index = 0
        for item_data in self._visible_items():
            base_name_label = ttk.Label(self.items_table_frame, text=item_data["base_name"], anchor="w",
                                        font=("TkDefaultFont", 10, "bold"), foreground="#e8e8e8")
            base_name_label.grid(row=grid_row_index, column=0, columnspan=prompt_column_count + 1,
                                 sticky="w", padx=5, pady=(4, 0))

            content_grid_row = grid_row_index + 1
            thumbnail_container = ttk.Frame(self.items_table_frame)
            thumbnail_container.grid(row=content_grid_row, column=0, padx=(5, 5), pady=2, sticky="nw")
            if item_data["png_path"] and os.path.isfile(item_data["png_path"]):
                thumbnail_photo = self._load_thumbnail_photo(item_data["png_path"], 128)
                if thumbnail_photo is not None:
                    thumbnail_label = ttk.Label(thumbnail_container, image=thumbnail_photo)
                    thumbnail_label.image = thumbnail_photo  # keep reference
                    thumbnail_label.grid(row=0, column=0, sticky="nw")

            item_data["_table_text_widgets"] = {}
            for column_index, (prompt_type_key, display_label, column_bg_color, _short) in enumerate(PROMPT_COLUMN_LAYOUT):
                _filename, content_field, _path_field = PROMPT_TYPE_CONFIG[prompt_type_key]
                prompt_text_widget = tk.Text(self.items_table_frame, width=25, height=6, bd=0,
                                             bg=column_bg_color, fg=INPUT_FIELD_FG_COLOR,
                                             insertbackground=INPUT_FIELD_FG_COLOR,
                                             font=self.table_text_font, highlightthickness=0)
                prompt_text_widget.insert("1.0", item_data[content_field])
                if self.prompt_column_visible_vars[prompt_type_key].get():
                    prompt_text_widget.grid(row=content_grid_row, column=column_index + 1, sticky="nsew", padx=1, pady=1)
                prompt_text_widget.bind("<KeyRelease>",
                    lambda event, edited_item=item_data, widget=prompt_text_widget, key=prompt_type_key:
                        self.on_table_prompt_edited(edited_item, widget, key))
                prompt_text_widget.bind("<FocusIn>",
                    lambda event, widget=prompt_text_widget, label=display_label, focused_item=item_data, key=prompt_type_key:
                        self.on_table_field_focused(widget, label, focused_item, key))
                item_data["_table_text_widgets"][prompt_type_key] = prompt_text_widget

            grid_row_index += 2

        self.items_table_frame.update_idletasks()
        self.items_table_canvas.config(scrollregion=self.items_table_canvas.bbox("all"))
        try:
            self.items_table_canvas.yview_moveto(scroll_fraction)
        except Exception:
            pass
    #endregion

    #region SAVE
    def _write_prompt_file(self, prompt_file_path: str, prompt_content: str):
        directory = os.path.dirname(prompt_file_path)
        if not os.path.isdir(directory):
            os.makedirs(directory, exist_ok=True)
        with open(prompt_file_path, "w", encoding="utf-8") as prompt_file_handle:
            prompt_file_handle.write(prompt_content)

    def _schedule_prompt_file_save(self, prompt_file_path: str, prompt_content: str):
        """Debounce per-keystroke file writes: save 500 ms after the last edit.
        The pending content is stored alongside the timer id so a flush can write it."""
        pending_entry = self.pending_file_save_after_ids.get(prompt_file_path)
        if pending_entry is not None:
            try:
                self.after_cancel(pending_entry[0])
            except Exception:
                pass

        def _do_save():
            self.pending_file_save_after_ids.pop(prompt_file_path, None)
            try:
                self._write_prompt_file(prompt_file_path, prompt_content)
            except Exception as save_error:
                print(f"[SAVE] failed to write '{prompt_file_path}': {save_error}")

        save_after_id = self.after(500, _do_save)
        self.pending_file_save_after_ids[prompt_file_path] = (save_after_id, prompt_content)

    def _flush_pending_file_saves(self):
        """Write every debounced save immediately (before scans, batch ops and app close).
        Never drops content: pending entries are written, not just cancelled."""
        pending_entries = list(self.pending_file_save_after_ids.items())
        self.pending_file_save_after_ids.clear()
        for prompt_file_path, (after_id, pending_content) in pending_entries:
            try:
                self.after_cancel(after_id)
            except Exception:
                pass
            try:
                self._write_prompt_file(prompt_file_path, pending_content)
            except Exception as save_error:
                print(f"[SAVE] flush failed for '{prompt_file_path}': {save_error}")

    def save_item_prompt_content(self, item_data: dict, prompt_type_key: str, new_content: str):
        """Update in-memory content and schedule the debounced file write."""
        _filename, content_field, path_field = PROMPT_TYPE_CONFIG[prompt_type_key]
        item_data[content_field] = new_content
        self._schedule_prompt_file_save(item_data[path_field], new_content)

    def write_item_prompt_content_now(self, item_data: dict, prompt_type_key: str, new_content: str):
        """Update in-memory content and write the file immediately (batch operations)."""
        _filename, content_field, path_field = PROMPT_TYPE_CONFIG[prompt_type_key]
        item_data[content_field] = new_content
        self._write_prompt_file(item_data[path_field], new_content)
    #endregion

    #region EDITOR
    def on_table_prompt_edited(self, item_data, table_text_widget, prompt_type_key):
        """Keystroke in a table cell: save (debounced) and mirror into the editor panel."""
        new_content = table_text_widget.get("1.0", tk.END).rstrip("\n")
        self.save_item_prompt_content(item_data, prompt_type_key, new_content)
        # Mirror into the editor panel if it is showing this same field
        if (self.active_item_data is item_data and self.active_prompt_type_key == prompt_type_key
                and self.editor_panel_text_area.focus_get() != self.editor_panel_text_area):
            self.editor_panel_text_area.delete("1.0", tk.END)
            self.editor_panel_text_area.insert("1.0", new_content)

    def on_table_field_focused(self, table_text_widget, display_label, item_data, prompt_type_key):
        """A table cell gained focus: show the editor panel for it."""
        self.active_table_text_widget = table_text_widget
        self.active_item_data = item_data
        self.active_prompt_type_key = prompt_type_key

        if not self.editor_panel.winfo_ismapped():
            # pack before the expanding table container so the panel keeps its width
            self.editor_panel.pack(side=tk.RIGHT, fill=tk.BOTH, padx=10, pady=5,
                                   before=self.table_container_frame)
        self.active_item_name_label.config(text=item_data.get("base_name", ""))
        self.active_field_label.config(text=display_label)
        self.editor_panel_text_area.delete("1.0", tk.END)
        self.editor_panel_text_area.insert("1.0", table_text_widget.get("1.0", tk.END).rstrip("\n"))

        if item_data["png_path"] and os.path.isfile(item_data["png_path"]):
            preview_photo = self._load_thumbnail_photo(item_data["png_path"], 256)
            if preview_photo is not None:
                self.active_preview_label.config(image=preview_photo)
                self.active_preview_label.image = preview_photo
            else:
                self.active_preview_label.config(image="")
        else:
            self.active_preview_label.config(image="")

        # Rebuild the copy-to menu without the current field
        available_targets = [(label, key) for label, key in self.copy_to_options if key != prompt_type_key]
        copy_menu = self.copy_to_menu["menu"]
        copy_menu.delete(0, "end")
        for target_label, _target_key in available_targets:
            copy_menu.add_command(label=target_label, command=lambda lbl=target_label: self.copy_to_var.set(lbl))
        if available_targets:
            self.copy_to_var.set(available_targets[0][0])
            self.copy_to_menu.pack(side=tk.LEFT, padx=(0, 5))
            self.copy_to_button.pack(side=tk.LEFT, padx=(0, 10))
        else:
            self.copy_to_menu.pack_forget()
            self.copy_to_button.pack_forget()

    def on_editor_panel_text_edited(self, _event):
        """Keystroke in the big editor: propagate to the table cell and save."""
        if self.active_table_text_widget and self.active_item_data:
            new_content = self.editor_panel_text_area.get("1.0", tk.END).rstrip("\n")
            self.active_table_text_widget.delete("1.0", tk.END)
            self.active_table_text_widget.insert("1.0", new_content)
            self.save_item_prompt_content(self.active_item_data, self.active_prompt_type_key, new_content)

    def copy_active_text_to_field(self):
        """Copy the editor content into another prompt field of the same item.
        <lora:...> tags are stripped for cross-model compatibility."""
        if not self.active_item_data or not self.active_prompt_type_key:
            return
        selected_target_label = self.copy_to_var.get()
        label_to_key_map = {label: key for label, key in self.copy_to_options}
        target_prompt_type_key = label_to_key_map.get(selected_target_label)
        if not target_prompt_type_key or target_prompt_type_key == self.active_prompt_type_key:
            return
        copied_content = self.editor_panel_text_area.get("1.0", tk.END).rstrip("\n")
        copied_content = re.sub(r"<lora:[^>]+>", "", copied_content, flags=re.IGNORECASE)
        self.write_item_prompt_content_now(self.active_item_data, target_prompt_type_key, copied_content)

        # Update the target field's table cell directly via the widget registry
        target_table_widget = self.active_item_data.get("_table_text_widgets", {}).get(target_prompt_type_key)
        if target_table_widget is not None:
            target_table_widget.delete("1.0", tk.END)
            target_table_widget.insert("1.0", copied_content)
        self.show_status_message(f"Copied to {selected_target_label}", error=False)

    def _apply_editor_text_transform(self, transform_function):
        """Transform the editor text, propagate to the table cell and save."""
        if not self.editor_panel_text_area or not self.active_item_data or not self.active_prompt_type_key:
            return
        current_content = self.editor_panel_text_area.get("1.0", tk.END).rstrip("\n")
        transformed_content = transform_function(current_content)
        self.editor_panel_text_area.delete("1.0", tk.END)
        self.editor_panel_text_area.insert("1.0", transformed_content)
        self.on_editor_panel_text_edited(None)

    def simplify_active_prompt(self):
        self._apply_editor_text_transform(lambda content: cleanup_prompt_text(strip_prompt_weights(content)))

    def dedupe_active_prompt(self):
        self._apply_editor_text_transform(lambda content: cleanup_prompt_text(dedupe_prompt_segments(content)))

    def remove_lora_active_prompt(self):
        self._apply_editor_text_transform(remove_lora_tags)
    #endregion

    #region BATCH
    def import_banned_list(self):
        """Load banned word clusters from a text file into the Banned field."""
        import_path = filedialog.askopenfilename(
            title="Import banned word cluster list",
            filetypes=[("Text files", "*.txt *.md *.csv"), ("All files", "*.*")])
        if not import_path:
            return
        try:
            with open(import_path, "r", encoding="utf-8") as import_file_handle:
                imported_clusters = parse_banned_clusters(import_file_handle.read())
        except Exception as import_error:
            self.show_status_message(f"Error reading banned list: {import_error}", error=True)
            return
        self.banned_clusters_var.set(" , ".join(imported_clusters))
        self.show_status_message(f"Imported {len(imported_clusters)} banned cluster(s)", error=False)

    def _batch_apply_transform(self, action_name, transform_function, target_prompt_type_key=None):
        """Apply transform(item, text) -> text to the target prompt type of every
        listed item. Shows an inline confirmation bar first (no messageboxes)."""
        target_prompt_type_key = target_prompt_type_key or self.batch_label_to_key.get(self.batch_target_var.get())
        listed_items = self._visible_items()
        if not target_prompt_type_key or not listed_items:
            self.show_status_message("Batch: no items listed", error=True)
            return
        _filename, content_field, _path_field = PROMPT_TYPE_CONFIG[target_prompt_type_key]
        pending_changes = [(item_data, transform_function(item_data, item_data[content_field]))
                           for item_data in listed_items]
        pending_changes = [(item_data, new_text) for item_data, new_text in pending_changes
                           if new_text != item_data[content_field]]
        target_label = self.batch_target_var.get()
        if not pending_changes:
            self.show_status_message(f"Batch {action_name}: nothing to change in {target_label}", error=False)
            return
        confirm_message = (f"{action_name} on '{target_label}' of {len(pending_changes)} item(s) "
                           f"(of {len(listed_items)} listed) - overwrites prompt files")
        self._show_batch_confirm_bar(confirm_message,
                                     lambda: self._execute_batch_changes(action_name, target_prompt_type_key,
                                                                         pending_changes, len(listed_items)))

    def _show_batch_confirm_bar(self, confirm_message, on_confirm_callback):
        """Inline confirmation: the bar stays until Confirm/Cancel (auto-hides after 15 s)."""
        self._cancel_pending_batch()
        self.pending_batch_action = on_confirm_callback
        self.batch_confirm_label.config(text=confirm_message)
        self.batch_confirm_frame.pack(side=tk.TOP, fill=tk.X, after=self.control_frame)
        self.batch_confirm_after_id = self.after(15000, self._cancel_pending_batch)

    def _confirm_pending_batch(self):
        if self.pending_batch_action is not None:
            confirmed_action = self.pending_batch_action
            self._cancel_pending_batch()
            confirmed_action()

    def _cancel_pending_batch(self):
        self.pending_batch_action = None
        if self.batch_confirm_after_id is not None:
            try:
                self.after_cancel(self.batch_confirm_after_id)
            except Exception:
                pass
            self.batch_confirm_after_id = None
        if self.batch_confirm_frame.winfo_ismapped():
            self.batch_confirm_frame.pack_forget()

    def _execute_batch_changes(self, action_name, target_prompt_type_key, pending_changes, total_listed_count):
        _filename, content_field, _path_field = PROMPT_TYPE_CONFIG[target_prompt_type_key]
        self._flush_pending_file_saves()
        for item_data, new_text in pending_changes:
            self.write_item_prompt_content_now(item_data, target_prompt_type_key, new_text)
        print(f"[batch] '{action_name}' on '{target_prompt_type_key}': changed {len(pending_changes)} of {total_listed_count} item(s)")
        # Table widgets are rebuilt, so drop the stale editor-panel selection
        self.active_table_text_widget = None
        self.active_item_data = None
        self.active_prompt_type_key = None
        if self.editor_panel.winfo_ismapped():
            self.editor_panel.pack_forget()
        self.scan_folder()
        target_label = self.batch_target_var.get()
        self.show_status_message(f"Batch {action_name}: updated {len(pending_changes)} {target_label} prompt(s)", error=False)

    def batch_copy_if_empty(self):
        source_prompt_type_key = self.batch_label_to_key.get(self.batch_source_var.get())
        target_prompt_type_key = self.batch_label_to_key.get(self.batch_target_var.get())
        if not source_prompt_type_key or source_prompt_type_key == target_prompt_type_key:
            self.show_status_message("Batch copy: source and target must differ", error=True)
            return
        _sf, source_content_field, _sp = PROMPT_TYPE_CONFIG[source_prompt_type_key]
        self._batch_apply_transform(
            f"Copy from {self.batch_source_var.get()}",
            lambda item_data, text: text if text.strip() else item_data[source_content_field])

    def batch_remove_lora(self):
        self._batch_apply_transform("Remove LORA", lambda item_data, text: remove_lora_tags(text))

    def batch_simplify(self):
        self._batch_apply_transform("Simplify", lambda item_data, text: cleanup_prompt_text(strip_prompt_weights(text)))

    def batch_dedupe(self):
        self._batch_apply_transform("Deduplicate", lambda item_data, text: cleanup_prompt_text(dedupe_prompt_segments(text)))

    def batch_remove_banned(self):
        banned_clusters = parse_banned_clusters(self.banned_clusters_var.get())
        if not banned_clusters:
            self.show_status_message("Batch: no banned clusters entered", error=True)
            return
        self._batch_apply_transform("Remove banned", lambda item_data, text: remove_banned_clusters(text, banned_clusters))
    #endregion

    #region UTIL
    def _on_app_close(self):
        self._flush_pending_file_saves()
        self.destroy()
    #endregion
#endregion


# Backwards-compatible alias for older imports/tests
ItemDataEntryUI = ProjectPromptEntryApp


def main():
    app = ProjectPromptEntryApp("")
    app.mainloop()


if __name__ == "__main__":
    main()
