"""
IMAGE TEXT PROMPT TOOLS
Image metadata parser with tools to analyze, combine, balance, and simplify prompts.
Drag an image into the working area, use "copy to work area" button to copy prompt,
drag in another image and repeat.

Metadata extraction is fully self-contained and offline - no web access:
  PNG  : reads the A1111 'parameters' tEXt chunk.
  JPG  : decodes the EXIF UserComment. civitai jpgs store the complete generation
         data there as UTF-16 BIG-ENDIAN text (invisible to standard tools) -
         prompt, negative prompt, A1111-style params and the authoritative
         'Civitai metadata' JSON. Plain A1111 usercomment text is also handled.
BALANCE : merges the working area text, duplicate segments removed, emphasis
          weights clamped to a sane maximum, duplicate LORAs removed.
SIMPLIFY: removes all strength modifiers on prompt groups, removes group parentheses.
CONVERT : re-saves a loaded jpg as a png with the extracted metadata written into
          the standard 'parameters' chunk, so the data survives in portable form.
SAVE METADATA: writes the edited fields back into a copy of the loaded png.

VERSION::20261217
STATUS::wip
"""

# UI Libraries
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QLabel, QTextEdit, QAction, QFileDialog,
    QPushButton, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFrame,
)
from PyQt5.QtGui import QPixmap, QDragEnterEvent, QDropEvent
from PyQt5.QtCore import Qt

# Image Libraries
from PIL import Image
from PIL.PngImagePlugin import PngInfo

# Utilities
import sys
import os
import re
import json
import pyperclip

import qdarkstyle

# =======================================================================================
#region CONST
# =======================================================================================

ERROR_LOG_FILE = "image_text_prompt_tools_error_log.txt"

# balance operation: emphasis weights above this are clamped down to it.
# stable diffusion attention saturates well before ~1.5, so stronger weights
# are noise in practice.
BALANCE_MAX_EMPHASIS_WEIGHT = 1.5

# EXIF tag ids (no external exif dependency needed)
EXIF_IFD_POINTER_TAG = 0x8769
EXIF_USERCOMMENT_TAG = 0x9286

# muted button colors by category (project UI conventions)
BUTTON_STYLE_FILEOPS = (
    "QPushButton { background-color: #2e5c2e; color: #d3d3d3; font-weight: bold; "
    "border: 1px solid #1e3d1e; border-radius: 3px; padding: 4px; }"
    "QPushButton:hover { background-color: #3a723a; }"
    "QPushButton:pressed { background-color: #244924; }"
)
BUTTON_STYLE_PROCESSING = (
    "QPushButton { background-color: #2e4a6b; color: #d3d3d3; font-weight: bold; "
    "border: 1px solid #1e3247; border-radius: 3px; padding: 4px; }"
    "QPushButton:hover { background-color: #3a5c85; }"
    "QPushButton:pressed { background-color: #243b56; }"
)
BUTTON_STYLE_EDITING = (
    "QPushButton { background-color: #5c3a6e; color: #d3d3d3; font-weight: bold; "
    "border: 1px solid #3d2649; border-radius: 3px; padding: 4px; }"
    "QPushButton:hover { background-color: #714887; }"
    "QPushButton:pressed { background-color: #4a2e58; }"
)
# pure black input fields with light grey text (project UI conventions)
TEXTEDIT_DARK_STYLE = (
    "QTextEdit { background-color: #000000; color: #d3d3d3; "
    "selection-background-color: #2e4a6b; }"
)
SECTION_TITLE_STYLE = "color: #4a9eff; font-size: 13px; font-weight: bold;"
STATIC_LABEL_STYLE = "color: #b8b8b8;"

SUPPORTED_IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".bmp", ".png")

#endregion CONST


# =======================================================================================
#region EXIF
# =======================================================================================
# self-contained jpeg exif usercomment decoding (offline, no web access).
# civitai writes the full generation metadata into the EXIF UserComment as
# utf-16 BIG-ENDIAN text behind the 8-byte charset prefix 'UNICODE\x00'.

def decode_exif_usercomment_bytes(raw_usercomment_bytes):
    """Decode EXIF UserComment bytes to text.

    Handles the standard 8-byte charset prefixes (UNICODE/ASCII/JIS) and tries
    utf-16 big-endian first (civitai), then little-endian, then plain ascii.
    Returns '' when there is nothing decodable.
    """
    if not raw_usercomment_bytes:
        return ""
    comment_body = bytes(raw_usercomment_bytes)
    if comment_body[:8].startswith((b"UNICODE", b"ASCII", b"JIS")):
        comment_body = comment_body[8:]
    if not comment_body:
        return ""
    # heuristic: utf-16be stores ascii-range characters as 0x00 0xXX, so the zero
    # bytes sit at EVEN indices of the payload; utf-16le has them at odd indices.
    sample = comment_body[:200]
    even_zero_count = sum(1 for index in range(0, len(sample), 2) if sample[index] == 0)
    odd_zero_count = sum(1 for index in range(1, len(sample), 2) if sample[index] == 0)
    if even_zero_count >= odd_zero_count and even_zero_count > len(sample) // 4:
        return comment_body.decode("utf-16-be", errors="replace").rstrip("\x00").strip()
    if odd_zero_count > len(sample) // 4:
        return comment_body.decode("utf-16-le", errors="replace").rstrip("\x00").strip()
    return comment_body.decode("ascii", errors="replace").rstrip("\x00").strip()


def read_jpg_exif_usercomment_text(image_file_path):
    """Read and decode the EXIF UserComment of a jpeg file. '' when absent."""
    try:
        with Image.open(image_file_path) as image_handle:
            exif_ifd = image_handle.getexif().get_ifd(EXIF_IFD_POINTER_TAG)
            raw_usercomment = exif_ifd.get(EXIF_USERCOMMENT_TAG)
    except Exception:
        return ""
    if not raw_usercomment:
        return ""
    return decode_exif_usercomment_bytes(raw_usercomment)


#endregion EXIF


# =======================================================================================
#region A1111
# =======================================================================================
# parsing and reconstruction of the standard automatic1111 'parameters' text:
#   <prompt lines>
#   Negative prompt: <negative lines>
#   Steps: 20, Sampler: ..., Lora hashes: ..., TI hashes: ...

_METADATA_FIELD_LINE_REGEX = re.compile(r"\n[A-Za-z][A-Za-z0-9 ]*:")


def parse_a1111_parameters_text(parameters_text):
    """Split A1111 parameters text into its parts.

    Positional splitting (the approach proven in IMAGE_civitai_prompt):
      positive prompt = everything BEFORE the 'Negative prompt:' marker
      negative prompt = between the marker and the 'Steps:' params line
      no marker       -> positive is everything before the 'Steps:' line
    This survives multi-line negatives containing capitalized 'Label:' lines and
    negative markers that are not newline-aligned - the old lookahead regexes
    truncated or mis-split both cases.

    Returns dict with keys: prompt, negative_prompt, lora_hashes, ti_hashes,
    params_tail (the Steps:/settings portion, unparsed).
    """
    parameters_text = (parameters_text or "").replace("\x00", "")

    steps_line_match = re.search(r"\nSteps:", parameters_text)
    negative_marker_match = re.search(r"\n?Negative prompt:[ \t]*", parameters_text)

    if negative_marker_match:
        prompt_text = parameters_text[:negative_marker_match.start()].strip("\n").strip()
        negative_content_start = negative_marker_match.end()
        if steps_line_match and steps_line_match.start() >= negative_content_start:
            negative_content_end = steps_line_match.start()
        elif steps_line_match:
            # the '\s*' after the marker ate the newline before 'Steps:' - the
            # negative is empty by construction
            negative_content_end = negative_content_start
        else:
            negative_content_end = len(parameters_text)
        negative_prompt_text = parameters_text[negative_content_start:negative_content_end].strip()
    else:
        negative_prompt_text = ""
        if steps_line_match:
            prompt_text = parameters_text[:steps_line_match.start()].strip()
        else:
            prompt_text = parameters_text.strip()

    # lora/ti hashes live INLINE in the comma-separated params line, so their
    # values end at the next capitalized 'Key:' after a comma (or newline/end)
    inline_field_end_lookahead = r"(?=, [A-Z][A-Za-z ]*:|\n|$)"
    lora_match = re.search(
        r"Lora hashes:\s*(.*?)" + inline_field_end_lookahead, parameters_text, re.DOTALL
    )
    lora_hashes_text = lora_match.group(1).strip().strip('"') if lora_match else ""

    ti_match = re.search(
        r"TI hashes:\s*(.*?)" + inline_field_end_lookahead, parameters_text, re.DOTALL
    )
    ti_hashes_text = ti_match.group(1).strip().strip('"') if ti_match else ""

    params_tail = ""
    steps_match = re.search(r"\n(Steps:.*)$", parameters_text, re.DOTALL)
    if steps_match:
        params_tail = steps_match.group(1).strip()

    return {
        "prompt": prompt_text,
        "negative_prompt": negative_prompt_text,
        "lora_hashes": lora_hashes_text,
        "ti_hashes": ti_hashes_text,
        "params_tail": params_tail,
    }


def _replace_metadata_field(parameters_text, field_label, new_field_value, inline_field):
    """Replace one 'Label: value' metadata field, or append it when absent.

    inline_field=True is for fields living in the comma-separated params line
    (Lora hashes / TI hashes): their value ends at the next capitalized 'Key:'
    after a comma. inline_field=False (Negative prompt) is line-oriented.
    Uses function replacements so regex backreferences can never corrupt values
    containing backslashes or leading digits (the original string-interpolated
    '\\1' substitution silently ate characters).
    """
    if inline_field:
        end_lookahead = r"(?=, [A-Z][A-Za-z ]*:|\n|$)"
        # comma-containing values in the params line must stay quoted, otherwise
        # the commas would look like field separators when re-parsed
        if "," in new_field_value and not new_field_value.startswith('"'):
            new_field_value = f'"{new_field_value}"'
    else:
        end_lookahead = r"(?=\n[A-Za-z][A-Za-z0-9 ]*:|$)"
    field_regex = re.compile(
        r"(" + re.escape(field_label) + r"\s*)(\"?)(.*?)(\"?)" + end_lookahead, re.DOTALL
    )
    if field_label in parameters_text:
        return field_regex.sub(
            lambda match: match.group(1) + new_field_value, parameters_text, count=1
        )
    return parameters_text + f"\n{field_label} {new_field_value}"


def reconstruct_a1111_parameters_text(
    parameters_text, new_prompt, new_negative_prompt, new_lora_hashes, new_ti_hashes
):
    """Write edited fields back into an existing A1111 parameters text,
    preserving every other metadata field untouched.

    Positive/negative replacement is positional (same splitting logic as the
    parser) - regex-only replacement used to corrupt or duplicate multi-line
    negatives containing capitalized 'Label:' lines."""
    parameters_text = (parameters_text or "").replace("\x00", "")

    steps_line_match = re.search(r"\nSteps:", parameters_text)
    negative_marker_match = re.search(r"\n?Negative prompt:[ \t]*", parameters_text)

    # --- positive prompt: everything before the negative marker / steps line / end
    if negative_marker_match:
        positive_region_end = negative_marker_match.start()
    elif steps_line_match:
        positive_region_end = steps_line_match.start()
    else:
        positive_region_end = len(parameters_text)
    parameters_text = new_prompt + parameters_text[positive_region_end:]

    # --- negative prompt: the region between marker end and the steps line
    negative_marker_match = re.search(r"\n?Negative prompt:[ \t]*", parameters_text)
    steps_line_match = re.search(r"\nSteps:", parameters_text)
    if negative_marker_match:
        negative_region_start = negative_marker_match.end()
        if steps_line_match and steps_line_match.start() >= negative_region_start:
            negative_region_end = steps_line_match.start()
        elif steps_line_match:
            negative_region_end = negative_region_start
        else:
            negative_region_end = len(parameters_text)
        # the prefix slice already retains everything up to the negative content
        # (including the space after the colon), and the tail slice begins with
        # the newline before 'Steps:' - so the replacement is the raw value
        parameters_text = (
            parameters_text[:negative_region_start]
            + new_negative_prompt
            + parameters_text[negative_region_end:]
        )
    elif new_negative_prompt.strip():
        # no negative marker yet - insert one just before the steps line (or at end)
        insertion_text = f"\nNegative prompt: {new_negative_prompt}"
        if steps_line_match:
            parameters_text = (
                parameters_text[:steps_line_match.start()]
                + insertion_text
                + parameters_text[steps_line_match.start():]
            )
        else:
            parameters_text = parameters_text + insertion_text

    parameters_text = _replace_metadata_field(
        parameters_text, "Lora hashes:", new_lora_hashes, inline_field=True
    )
    parameters_text = _replace_metadata_field(
        parameters_text, "TI hashes:", new_ti_hashes, inline_field=True
    )
    return parameters_text


#endregion A1111


# =======================================================================================
#region PROMPT
# =======================================================================================
# pure prompt text transforms (no UI).

def simplify_prompt_text(input_prompt_text):
    """Remove emphasis weights and group parentheses, clean up separators.

    '(cat:1.3), (dog), [bird]' -> 'cat, dog, bird'
    """
    simplified_text = input_prompt_text
    # stabilize by alternating two innermost-first phases: weighted groups
    # (x:weight) -> x, then plain (x) / [x] -> x. plain-paren stripping can
    # expose NEW weight syntax (mixed nesting '((cat):1.2)'), so the phases
    # repeat together until nothing changes.
    for _outer_pass in range(20):
        text_before_outer_pass = simplified_text
        for _weight_pass in range(20):
            collapsed_text = re.sub(
                r"\(([^()]*?):\s*\d+(?:\.\d+)?\s*\)", r"\1", simplified_text
            )
            if collapsed_text == simplified_text:
                break
            simplified_text = collapsed_text
        for _plain_pass in range(20):
            before_plain_pass = simplified_text
            simplified_text = re.sub(r"\(([^()]*)\)", r"\1", simplified_text)
            simplified_text = re.sub(r"\[([^\[\]]*)\]", r"\1", simplified_text)
            if simplified_text == before_plain_pass:
                break
        if simplified_text == text_before_outer_pass:
            break
    # tidy separators: collapse ' ,' runs, empty segments, stray whitespace
    simplified_text = re.sub(r"\s+", " ", simplified_text)
    simplified_text = re.sub(r"\s*,\s*", ", ", simplified_text)
    simplified_text = re.sub(r"(,\s*){2,}", ", ", simplified_text)
    return simplified_text.strip().strip(",").strip()


def _split_prompt_segments(prompt_text):
    """Split on commas not inside <> angle brackets (lora tags etc)."""
    segments = []
    current_segment_chars = []
    angle_depth = 0
    for character in prompt_text:
        if character == "<":
            angle_depth += 1
        elif character == ">" and angle_depth > 0:
            angle_depth -= 1
        if character == "," and angle_depth == 0:
            segments.append("".join(current_segment_chars))
            current_segment_chars = []
        else:
            current_segment_chars.append(character)
    segments.append("".join(current_segment_chars))
    return segments


def _normalized_segment_key(segment_text):
    """Comparison key for dedupe: lowercase, emphasis stripped, whitespace collapsed."""
    key_text = simplify_prompt_text(segment_text)
    return re.sub(r"\s+", " ", key_text).strip().lower()


def _clamp_emphasis_weights(prompt_text, maximum_weight):
    """Clamp every (x:weight) emphasis weight to at most maximum_weight."""

    def clamp_match(weight_match):
        inner_text = weight_match.group(1)
        weight_value = float(weight_match.group(2))
        if weight_value > maximum_weight:
            clamped_string = f"{maximum_weight:g}"
            return f"({inner_text}:{clamped_string})"
        return weight_match.group(0)

    return re.sub(r"\(([^()]*?):\s*(\d+(?:\.\d+)?)\s*\)", clamp_match, prompt_text)


def balance_prompt_text(input_prompt_text, maximum_weight=BALANCE_MAX_EMPHASIS_WEIGHT):
    """Merge/balance the working-area prompt:
    - duplicate segments removed (first occurrence kept, emphasis-insensitive)
    - duplicate <lora:...> tags removed (first occurrence kept)
    - emphasis weights clamped to maximum_weight
    """
    seen_segment_keys = set()
    seen_lora_keys = set()
    kept_segments = []
    for raw_segment in _split_prompt_segments(input_prompt_text):
        stripped_segment = raw_segment.strip()
        if not stripped_segment:
            continue
        if stripped_segment.startswith("<") and stripped_segment.endswith(">"):
            lora_key = stripped_segment.lower()
            if lora_key in seen_lora_keys:
                continue
            seen_lora_keys.add(lora_key)
            kept_segments.append(stripped_segment)
            continue
        segment_key = _normalized_segment_key(stripped_segment)
        if not segment_key or segment_key in seen_segment_keys:
            continue
        seen_segment_keys.add(segment_key)
        kept_segments.append(stripped_segment)
    balanced_text = ", ".join(kept_segments)
    return _clamp_emphasis_weights(balanced_text, maximum_weight)


#endregion PROMPT


# =======================================================================================
#region META
# =======================================================================================
# unified offline extraction entry point: png parameters chunk and jpeg exif
# usercomment (civitai utf-16be and plain a1111 forms).

def _parse_civitai_usercomment_text(decoded_usercomment_text):
    """Parse civitai-structured usercomment text.

    Layout: <prompt lines> / Negative prompt: <neg> / params line containing
    'Civitai resources: [json]' and ending in 'Civitai metadata: {json}'.
    The trailing json object is authoritative for prompt/negativePrompt.
    Returns None when no civitai metadata json is present.
    """
    metadata_marker = "Civitai metadata: "
    metadata_position = decoded_usercomment_text.find(metadata_marker)
    if metadata_position < 0:
        return None
    metadata_json_text = decoded_usercomment_text[metadata_position + len(metadata_marker):].strip()
    civitai_metadata_json = None
    try:
        civitai_metadata_json = json.loads(metadata_json_text)
    except (json.JSONDecodeError, ValueError):
        civitai_metadata_json = None

    # the 'Civitai resources: [json]' array sits between the params line and the
    # metadata object - unlike the metadata json's own resources (which only carry
    # modelVersionId), THIS array has the real model names, versions and weights
    resources_marker = "Civitai resources: "
    resources_position = decoded_usercomment_text.find(resources_marker)
    civitai_resources_list = []
    if 0 <= resources_position < metadata_position:
        resources_json_text = decoded_usercomment_text[
            resources_position + len(resources_marker):metadata_position
        ].strip()
        # strip the trailing comma that separates the two civitai sections
        if resources_json_text.endswith(","):
            resources_json_text = resources_json_text[:-1]
        try:
            parsed_resources = json.loads(resources_json_text)
            if isinstance(parsed_resources, list):
                civitai_resources_list = parsed_resources
        except (json.JSONDecodeError, ValueError):
            pass

    # a1111-style parse of everything BEFORE the civitai json sections gives
    # prompt/negative even if the json is corrupt
    a1111_portion = decoded_usercomment_text[:metadata_position]
    if resources_position >= 0:
        a1111_portion = a1111_portion[:resources_position]
    parsed_a1111_parts = parse_a1111_parameters_text(a1111_portion)

    prompt_text = parsed_a1111_parts["prompt"]
    negative_prompt_text = parsed_a1111_parts["negative_prompt"]
    if isinstance(civitai_metadata_json, dict):
        if civitai_metadata_json.get("prompt"):
            prompt_text = civitai_metadata_json["prompt"]
        # the json key is 'negativePrompt'; empty string means no negative
        if "negativePrompt" in civitai_metadata_json:
            negative_prompt_text = civitai_metadata_json.get("negativePrompt") or ""

    return {
        "prompt": prompt_text,
        "negative_prompt": negative_prompt_text,
        "params_tail": parsed_a1111_parts["params_tail"],
        "civitai_metadata_json": civitai_metadata_json,
        "civitai_resources": civitai_resources_list,
    }


def extract_image_generation_data(image_file_path):
    """Extract generation metadata from an image file, fully offline.

    Returns dict with keys:
      source          : 'png-parameters' | 'jpeg-exif-civitai' | 'jpeg-exif-a1111' | 'none'
      raw_text        : the raw decoded metadata text (for display)
      prompt          : positive prompt text ('' when absent)
      negative_prompt : negative prompt text
      lora_hashes     : a1111 lora hashes field ('' for civitai - resources json instead)
      ti_hashes       : a1111 ti hashes field
      params_tail     : unparsed Steps:/settings portion
      civitai_metadata: civitai metadata json dict or None
      civitai_resources: the 'Civitai resources' array with model names/weights
    """
    empty_result = {
        "source": "none",
        "raw_text": "",
        "prompt": "",
        "negative_prompt": "",
        "lora_hashes": "",
        "ti_hashes": "",
        "params_tail": "",
        "civitai_metadata": None,
        "civitai_resources": [],
    }
    extension = os.path.splitext(image_file_path)[1].lower()

    if extension == ".png":
        try:
            with Image.open(image_file_path) as image_handle:
                png_parameters_text = image_handle.text.get("parameters", "")
        except Exception:
            return empty_result
        if not png_parameters_text:
            return empty_result
        parsed_parts = parse_a1111_parameters_text(png_parameters_text)
        result = dict(empty_result)
        result.update(
            source="png-parameters",
            raw_text=png_parameters_text,
            prompt=parsed_parts["prompt"],
            negative_prompt=parsed_parts["negative_prompt"],
            lora_hashes=parsed_parts["lora_hashes"],
            ti_hashes=parsed_parts["ti_hashes"],
            params_tail=parsed_parts["params_tail"],
        )
        return result

    if extension in (".jpg", ".jpeg"):
        decoded_usercomment = read_jpg_exif_usercomment_text(image_file_path)
        if not decoded_usercomment:
            return empty_result
        result = dict(empty_result)
        result["raw_text"] = decoded_usercomment
        civitai_parts = _parse_civitai_usercomment_text(decoded_usercomment)
        if civitai_parts is not None:
            result.update(
                source="jpeg-exif-civitai",
                prompt=civitai_parts["prompt"],
                negative_prompt=civitai_parts["negative_prompt"],
                params_tail=civitai_parts["params_tail"],
                civitai_metadata=civitai_parts["civitai_metadata_json"],
                civitai_resources=civitai_parts["civitai_resources"],
            )
            return result
        # plain a1111 usercomment (many UIs write the params text into jpeg exif)
        if "Negative prompt:" in decoded_usercomment or re.search(
            r"\nSteps:", decoded_usercomment
        ):
            parsed_parts = parse_a1111_parameters_text(decoded_usercomment)
            result.update(
                source="jpeg-exif-a1111",
                prompt=parsed_parts["prompt"],
                negative_prompt=parsed_parts["negative_prompt"],
                lora_hashes=parsed_parts["lora_hashes"],
                ti_hashes=parsed_parts["ti_hashes"],
                params_tail=parsed_parts["params_tail"],
            )
            return result
        # unrecognized but present usercomment - show raw, nothing parsed
        result["source"] = "jpeg-exif-raw"
        return result

    return empty_result


def build_a1111_parameters_text(prompt_text, negative_prompt_text, params_tail=""):
    """Compose a standard a1111 parameters text from parts (used by CONVERT)."""
    composed_lines = [prompt_text.strip()]
    if negative_prompt_text.strip():
        composed_lines.append(f"Negative prompt: {negative_prompt_text.strip()}")
    if params_tail.strip():
        composed_lines.append(params_tail.strip())
    return "\n".join(line for line in composed_lines if line)


#endregion META


# =======================================================================================
#region APP
# =======================================================================================

class MainWindow(QMainWindow):

    # ===================================================================================
    #region INIT
    # ===================================================================================
    def __init__(self):
        super().__init__()
        self.setWindowTitle("IMAGE PROMPT UTILITIES")
        self.resize(1150, 1250)
        self.loaded_image_file_path = ""
        self.extracted_generation_data = None
        self._build_window_layout()
        self._build_application_menu()

    #endregion INIT

    # ===================================================================================
    #region UI
    # ===================================================================================
    def _build_window_layout(self):
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)
        root_vertical_layout = QVBoxLayout(central_widget)

        # ---- top row: image preview (left) + raw metadata display (right)
        top_horizontal_layout = QHBoxLayout()

        preview_column_layout = QVBoxLayout()
        preview_title_label = QLabel("IMAGE")
        preview_title_label.setStyleSheet(SECTION_TITLE_STYLE)
        preview_column_layout.addWidget(preview_title_label)
        self.image_preview_label = QLabel("DRAG DROP IMAGE")
        self.image_preview_label.setFixedSize(490, 490)
        self.image_preview_label.setAlignment(Qt.AlignCenter)
        self.image_preview_label.setStyleSheet(
            "background-color: #000000; color: #b8b8b8; border: 1px solid #333333;"
        )
        self.image_preview_label.setScaledContents(False)
        preview_column_layout.addWidget(self.image_preview_label)
        self.loaded_filepath_display = QTextEdit()
        self.loaded_filepath_display.setReadOnly(True)
        self.loaded_filepath_display.setFixedHeight(60)
        self.loaded_filepath_display.setStyleSheet(TEXTEDIT_DARK_STYLE)
        self.loaded_filepath_display.setPlaceholderText("no image loaded")
        preview_column_layout.addWidget(self.loaded_filepath_display)
        top_horizontal_layout.addLayout(preview_column_layout)

        metadata_column_layout = QVBoxLayout()
        metadata_title_label = QLabel("METADATA")
        metadata_title_label.setStyleSheet(SECTION_TITLE_STYLE)
        metadata_column_layout.addWidget(metadata_title_label)
        self.metadata_source_label = QLabel("source: none")
        self.metadata_source_label.setStyleSheet(STATIC_LABEL_STYLE)
        metadata_column_layout.addWidget(self.metadata_source_label)
        self.metadata_raw_textbox = QTextEdit()
        self.metadata_raw_textbox.setReadOnly(True)
        self.metadata_raw_textbox.setStyleSheet(TEXTEDIT_DARK_STYLE)
        self.metadata_raw_textbox.setPlaceholderText("raw extracted metadata")
        metadata_column_layout.addWidget(self.metadata_raw_textbox)
        top_horizontal_layout.addLayout(metadata_column_layout)

        root_vertical_layout.addLayout(top_horizontal_layout)

        # ---- action buttons row
        buttons_horizontal_layout = QHBoxLayout()
        self.convert_button = self._make_button(
            "CONVERT", BUTTON_STYLE_FILEOPS, self.convert_jpg_to_png_with_metadata
        )
        self.convert_button.setToolTip(
            "re-save loaded jpg as png with extracted metadata in the parameters chunk"
        )
        self.simplify_button = self._make_button(
            "SIMPLIFY", BUTTON_STYLE_PROCESSING, self.run_simplify_operation
        )
        self.simplify_button.setToolTip("strip emphasis weights and group parentheses")
        self.balance_button = self._make_button(
            "BALANCE", BUTTON_STYLE_PROCESSING, self.run_balance_operation
        )
        self.balance_button.setToolTip("dedupe segments and loras, clamp emphasis weights")
        self.copy_to_area_button = self._make_button(
            "COPY TO AREA", BUTTON_STYLE_EDITING, self.copy_extracted_into_work_area
        )
        self.copy_to_area_button.setToolTip("append extracted prompt/negative into the edit areas")
        self.save_metadata_button = self._make_button(
            "SAVE METADATA", BUTTON_STYLE_FILEOPS, self.save_edited_metadata_to_png_copy
        )
        self.save_metadata_button.setToolTip("write edited fields into an '_edited' png copy")
        for action_button in (
            self.convert_button,
            self.simplify_button,
            self.balance_button,
            self.copy_to_area_button,
            self.save_metadata_button,
        ):
            buttons_horizontal_layout.addWidget(action_button)
        root_vertical_layout.addLayout(buttons_horizontal_layout)

        separator_line = QFrame()
        separator_line.setFrameShape(QFrame.HLine)
        separator_line.setStyleSheet("color: #333333;")
        root_vertical_layout.addWidget(separator_line)

        # ---- work areas grid: edit/output pairs + hash fields
        workarea_grid_layout = QGridLayout()

        prompt_edit_title = QLabel("PROMPT EDIT")
        prompt_edit_title.setStyleSheet(SECTION_TITLE_STYLE)
        workarea_grid_layout.addWidget(prompt_edit_title, 0, 0)
        lora_hashes_title = QLabel("LORA HASHES EDIT")
        lora_hashes_title.setStyleSheet(SECTION_TITLE_STYLE)
        workarea_grid_layout.addWidget(lora_hashes_title, 0, 1)

        self.prompt_edit_textbox = self._make_workarea_textbox("positive prompt working area")
        workarea_grid_layout.addWidget(self.prompt_edit_textbox, 1, 0)
        self.lora_hashes_textbox = self._make_workarea_textbox("lora hashes")
        workarea_grid_layout.addWidget(self.lora_hashes_textbox, 1, 1)

        prompt_output_title = QLabel("PROMPT OUTPUT")
        prompt_output_title.setStyleSheet(SECTION_TITLE_STYLE)
        workarea_grid_layout.addWidget(prompt_output_title, 2, 0)
        ti_hashes_title = QLabel("TI HASHES EDIT")
        ti_hashes_title.setStyleSheet(SECTION_TITLE_STYLE)
        workarea_grid_layout.addWidget(ti_hashes_title, 2, 1)

        self.prompt_output_textbox = self._make_workarea_textbox("simplify/balance result")
        workarea_grid_layout.addWidget(self.prompt_output_textbox, 3, 0)
        self.ti_hashes_textbox = self._make_workarea_textbox("ti hashes")
        workarea_grid_layout.addWidget(self.ti_hashes_textbox, 3, 1)

        output_buttons_layout = QHBoxLayout()
        self.copy_output_button = self._make_button(
            "COPY", BUTTON_STYLE_EDITING, self.copy_prompt_output_to_clipboard
        )
        self.clear_output_button = self._make_button(
            "CLEAR", BUTTON_STYLE_EDITING, self.clear_prompt_output
        )
        output_buttons_layout.addWidget(self.copy_output_button)
        output_buttons_layout.addWidget(self.clear_output_button)
        output_buttons_layout.addStretch(1)
        workarea_grid_layout.addLayout(output_buttons_layout, 4, 0)

        negative_edit_title = QLabel("NEGATIVE EDIT")
        negative_edit_title.setStyleSheet(SECTION_TITLE_STYLE)
        workarea_grid_layout.addWidget(negative_edit_title, 5, 0)

        self.negative_edit_textbox = self._make_workarea_textbox("negative prompt working area")
        workarea_grid_layout.addWidget(self.negative_edit_textbox, 6, 0)

        negative_output_title = QLabel("NEGATIVE OUTPUT")
        negative_output_title.setStyleSheet(SECTION_TITLE_STYLE)
        workarea_grid_layout.addWidget(negative_output_title, 7, 0)

        self.negative_output_textbox = self._make_workarea_textbox("negative result")
        workarea_grid_layout.addWidget(self.negative_output_textbox, 8, 0)

        negative_buttons_layout = QHBoxLayout()
        self.copy_negative_button = self._make_button(
            "COPY", BUTTON_STYLE_EDITING, self.copy_negative_output_to_clipboard
        )
        self.clear_negative_button = self._make_button(
            "CLEAR", BUTTON_STYLE_EDITING, self.clear_negative_output
        )
        negative_buttons_layout.addWidget(self.copy_negative_button)
        negative_buttons_layout.addWidget(self.clear_negative_button)
        negative_buttons_layout.addStretch(1)
        workarea_grid_layout.addLayout(negative_buttons_layout, 9, 0)

        root_vertical_layout.addLayout(workarea_grid_layout)
        self.statusBar().showMessage("ready")

    def _make_button(self, button_label, style_sheet, click_handler):
        action_button = QPushButton(button_label, self)
        action_button.setStyleSheet(style_sheet)
        action_button.setFixedHeight(28)
        action_button.clicked.connect(click_handler)
        return action_button

    def _make_workarea_textbox(self, placeholder_text):
        workarea_textbox = QTextEdit()
        workarea_textbox.setStyleSheet(TEXTEDIT_DARK_STYLE)
        workarea_textbox.setPlaceholderText(placeholder_text)
        workarea_textbox.setFixedHeight(90)
        return workarea_textbox

    def _build_application_menu(self):
        open_file_action = QAction("Open", self)
        open_file_action.setShortcut("Ctrl+O")
        open_file_action.triggered.connect(self.open_image_file_dialog)
        file_menu = self.menuBar().addMenu("File")
        file_menu.addAction(open_file_action)

    #endregion UI

    # ===================================================================================
    #region EVENTS
    # ===================================================================================
    def dragEnterEvent(self, drag_event: QDragEnterEvent):
        if drag_event.mimeData().hasUrls():
            drag_event.accept()
        else:
            drag_event.ignore()

    def dropEvent(self, drop_event: QDropEvent):
        dropped_file_path = drop_event.mimeData().urls()[0].toLocalFile()
        if dropped_file_path.lower().endswith(SUPPORTED_IMAGE_EXTENSIONS):
            self.load_image_file(dropped_file_path)

    def open_image_file_dialog(self):
        chosen_file_path, _unused_filter = QFileDialog.getOpenFileName(
            self, "Open Image", "", "Image Files (*.jpg *.png *.jpeg *.bmp)"
        )
        if chosen_file_path:
            self.load_image_file(chosen_file_path)

    #endregion EVENTS

    # ===================================================================================
    #region LOAD
    # ===================================================================================
    def load_image_file(self, image_file_path):
        self.loaded_image_file_path = image_file_path
        loaded_pixmap = QPixmap(image_file_path)
        if not loaded_pixmap.isNull():
            scaled_pixmap = loaded_pixmap.scaled(
                self.image_preview_label.size(),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
            self.image_preview_label.setPixmap(scaled_pixmap)
        self.loaded_filepath_display.setPlainText(image_file_path)
        self._extract_and_display_metadata(image_file_path)

    def _extract_and_display_metadata(self, image_file_path):
        self.extracted_generation_data = extract_image_generation_data(image_file_path)
        extraction_source = self.extracted_generation_data["source"]
        self.metadata_source_label.setText(f"source: {extraction_source}")

        if extraction_source == "none":
            self.metadata_raw_textbox.setPlainText("no generation metadata found")
            # clear the work areas too - otherwise the previous image's prompts
            # linger and look like they belong to this image
            self.prompt_edit_textbox.setPlainText("")
            self.negative_edit_textbox.setPlainText("")
            self.lora_hashes_textbox.setPlainText("")
            self.ti_hashes_textbox.setPlainText("")
            self.statusBar().showMessage("no generation metadata found in this image")
            return

        raw_display_text = self.extracted_generation_data["raw_text"]
        civitai_metadata = self.extracted_generation_data.get("civitai_metadata")
        if civitai_metadata:
            summary_lines = [
                "--- civitai metadata json (embedded in EXIF UserComment, utf-16be) ---",
                f"seed: {civitai_metadata.get('seed')}  "
                f"steps: {civitai_metadata.get('steps')}  "
                f"cfgScale: {civitai_metadata.get('cfgScale')}  "
                f"workflow: {civitai_metadata.get('workflow')}",
            ]
            for resource_entry in self.extracted_generation_data.get("civitai_resources", []):
                resource_weight = resource_entry.get("weight", resource_entry.get("strength"))
                weight_display = f" (weight {resource_weight})" if resource_weight is not None else ""
                summary_lines.append(
                    f"resource: {resource_entry.get('type')}: "
                    f"{resource_entry.get('modelName')} "
                    f"{resource_entry.get('modelVersionName') or ''}"
                    f"{weight_display}"
                )
            summary_lines.append("")
            summary_lines.append("--- raw decoded usercomment ---")
            raw_display_text = "\n".join(summary_lines) + "\n" + raw_display_text
        self.metadata_raw_textbox.setPlainText(raw_display_text)

        # a freshly loaded image ALWAYS replaces the work areas - that is what
        # users expect from drag-drop. COPY TO AREA is the explicit way to
        # combine prompts across multiple images.
        self.prompt_edit_textbox.setPlainText(self.extracted_generation_data["prompt"])
        self.negative_edit_textbox.setPlainText(self.extracted_generation_data["negative_prompt"])
        self.lora_hashes_textbox.setPlainText(self.extracted_generation_data["lora_hashes"])
        self.ti_hashes_textbox.setPlainText(self.extracted_generation_data["ti_hashes"])
        self.statusBar().showMessage(f"metadata extracted ({extraction_source})")

    #endregion LOAD

    # ===================================================================================
    #region OPS
    # ===================================================================================
    def copy_extracted_into_work_area(self):
        """Append the extracted prompt/negative onto the work areas without
        producing leading commas when an area is empty (original bug)."""
        if not self.extracted_generation_data:
            self.statusBar().showMessage("nothing extracted - load an image first")
            return

        def append_segments(existing_text, appended_text):
            existing_text = existing_text.strip()
            appended_text = (appended_text or "").strip()
            if not existing_text:
                return appended_text
            if not appended_text:
                return existing_text
            return f"{existing_text} , {appended_text}"

        self.prompt_edit_textbox.setPlainText(
            append_segments(
                self.prompt_edit_textbox.toPlainText(), self.extracted_generation_data["prompt"]
            )
        )
        self.negative_edit_textbox.setPlainText(
            append_segments(
                self.negative_edit_textbox.toPlainText(),
                self.extracted_generation_data["negative_prompt"],
            )
        )
        self.statusBar().showMessage("extracted prompt appended to work area")

    def run_simplify_operation(self):
        simplified_result = simplify_prompt_text(self.prompt_edit_textbox.toPlainText())
        self.prompt_output_textbox.setPlainText(simplified_result)
        self.statusBar().showMessage("simplified: emphasis weights and parentheses removed")

    def run_balance_operation(self):
        balanced_result = balance_prompt_text(self.prompt_edit_textbox.toPlainText())
        self.prompt_output_textbox.setPlainText(balanced_result)
        self.statusBar().showMessage(
            f"balanced: duplicates removed, weights clamped to {BALANCE_MAX_EMPHASIS_WEIGHT:g}"
        )

    def clear_prompt_output(self):
        self.prompt_output_textbox.clear()

    def clear_negative_output(self):
        self.negative_output_textbox.clear()

    def copy_prompt_output_to_clipboard(self):
        output_text = self.prompt_output_textbox.toPlainText()
        if output_text:
            pyperclip.copy(output_text)
            self.statusBar().showMessage("prompt output copied to clipboard")

    def copy_negative_output_to_clipboard(self):
        output_text = self.negative_output_textbox.toPlainText()
        if output_text:
            pyperclip.copy(output_text)
            self.statusBar().showMessage("negative output copied to clipboard")

    def convert_jpg_to_png_with_metadata(self):
        """Re-save the loaded jpg as a png carrying the extracted metadata in the
        standard 'parameters' chunk - the portable bridge for civitai jpgs."""
        if not self.loaded_image_file_path or not os.path.isfile(self.loaded_image_file_path):
            self.statusBar().showMessage("no image loaded")
            return
        extension = os.path.splitext(self.loaded_image_file_path)[1].lower()
        if extension not in (".jpg", ".jpeg", ".bmp"):
            self.statusBar().showMessage("CONVERT is for jpg/bmp sources (png already portable)")
            return
        if not self.extracted_generation_data or self.extracted_generation_data["source"] in (
            "none",
            "jpeg-exif-raw",
        ):
            self.statusBar().showMessage("no decodable generation metadata to embed")
            return
        try:
            composed_parameters_text = build_a1111_parameters_text(
                self.extracted_generation_data["prompt"],
                self.extracted_generation_data["negative_prompt"],
                self.extracted_generation_data["params_tail"],
            )
            with Image.open(self.loaded_image_file_path) as source_image:
                rgb_converted_image = source_image.convert("RGB")
                png_metadata = PngInfo()
                png_metadata.add_text("parameters", composed_parameters_text)
                output_file_path = (
                    os.path.splitext(self.loaded_image_file_path)[0] + "_converted.png"
                )
                rgb_converted_image.save(output_file_path, "PNG", pnginfo=png_metadata)
            self.statusBar().showMessage(f"converted png written: {output_file_path}")
            self._write_error_log_entry(f"converted {self.loaded_image_file_path} -> {output_file_path}")
        except Exception as convert_error:
            self.statusBar().showMessage(f"convert failed: {convert_error}")
            self._write_error_log_entry(f"convert failed for {self.loaded_image_file_path}: {convert_error}")

    #endregion OPS

    # ===================================================================================
    #region SAVE
    # ===================================================================================
    def save_edited_metadata_to_png_copy(self):
        """Write the edited fields back into an '<name>_edited.png' copy of the
        loaded png. Never overwrites the original file."""
        current_image_path = self.loaded_image_file_path
        if not (os.path.isfile(current_image_path) and current_image_path.lower().endswith(".png")):
            self.statusBar().showMessage("SAVE METADATA needs a loaded png image")
            return
        try:
            with Image.open(current_image_path) as png_image_handle:
                existing_info_dict = dict(png_image_handle.info)
                existing_parameters_text = existing_info_dict.get("parameters", "")

                if existing_parameters_text:
                    new_parameters_text = reconstruct_a1111_parameters_text(
                        existing_parameters_text,
                        self.prompt_edit_textbox.toPlainText(),
                        self.negative_edit_textbox.toPlainText(),
                        self.lora_hashes_textbox.toPlainText(),
                        self.ti_hashes_textbox.toPlainText(),
                    )
                else:
                    new_parameters_text = (
                        f"{self.prompt_edit_textbox.toPlainText()}\n"
                        f"Negative prompt: {self.negative_edit_textbox.toPlainText()}\n"
                        f"Lora hashes: {self.lora_hashes_textbox.toPlainText()}\n"
                        f"TI hashes: {self.ti_hashes_textbox.toPlainText()}"
                    )

                png_metadata = PngInfo()
                for info_key, info_value in existing_info_dict.items():
                    if info_key != "parameters" and isinstance(info_value, str):
                        png_metadata.add_text(info_key, info_value)
                png_metadata.add_text("parameters", new_parameters_text)

                output_file_path = os.path.splitext(current_image_path)[0] + "_edited.png"
                png_image_handle.save(output_file_path, "PNG", pnginfo=png_metadata)
            self.statusBar().showMessage(f"edited png written: {output_file_path}")
        except Exception as save_error:
            self.statusBar().showMessage(f"save failed: {save_error}")
            self._write_error_log_entry(f"save failed for {current_image_path}: {save_error}")

    #endregion SAVE

    # ===================================================================================
    #region UTIL
    # ===================================================================================
    def _write_error_log_entry(self, log_message):
        try:
            with open(ERROR_LOG_FILE, "a", encoding="utf-8") as log_file_handle:
                log_file_handle.write(log_message + "\n")
        except OSError:
            pass

    #endregion UTIL

#endregion APP


# =======================================================================================
# Main Execution
if __name__ == "__main__":
    application = QApplication(sys.argv)
    application.setStyleSheet(qdarkstyle.load_stylesheet_pyqt5())
    main_window = MainWindow()
    main_window.setAcceptDrops(True)
    main_window.show()
    sys.exit(application.exec_())
