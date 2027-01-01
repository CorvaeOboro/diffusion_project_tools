"""
IMAGE Civitai Prompt Explorer

A GUI tool for exploring and recovering diffusion generation metadata from .jpg images . 
for example downloaded form civitai generated .jpg images .
 Unlike diffusion .png files (which carry generation data in their text chunks)
  some .jpg data is in = 

    1. EXIF UserComment - UTF-16BE encoded text containing:
       - the full prompt text  
       - an A1111-style summary line (Negative prompt / Steps / Sampler / CFG / Seed / Size)
       - "Civitai resources": JSON array of checkpoint + loras with names and weights
       - "Civitai metadata": a complete JSON object with prompt, negativePrompt,
         seed, steps, cfgScale, workflow, ecosystem, resources and more
    2. EXIF Software tag - the generation job UUID  
    3. EXIF Artist tag - usually 'ai'
    4. C2PA manifest (newer files) - a signed provenance manifest whose
       com.civitai.info assertion carries the engine ('civitai/comfyImageGen')
       and the generation jobId
    5. The filename itself (e.g. 'EXAMPLE1BLOB2KEY3FILENAME4ABCD.jpg') is the
       generation job's result blob key

VERSION::20261217
STATUS::wip 
"""

import os
import re
import json
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

#region CONST
# Dark-theme widget colors shared with the other revised tools 
INPUT_FIELD_BG_COLOR = "#000000"
INPUT_FIELD_FG_COLOR = "#d3d3d3"
INPUT_SELECT_BG_COLOR = "#3a5070"
BUTTON_FG_COLOR = "#e8e8e8"
BUTTON_CATEGORY_COLORS = {
    "fileload": ("#3d5c42", "#4c7252", "#2e4732"),   # muted green: load/save/export
    "edit": ("#57446e", "#6a5484", "#42344f"),       # muted purple: copy/editing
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

EXIF_TAG_USERCOMMENT = 0x9286
EXIF_TAG_SOFTWARE = 0x0131
EXIF_TAG_ARTIST = 0x013B
EXIF_IFD_EXIF = 0x8769

UUID_PATTERN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
#endregion

#region EXTRACT
# Pure extraction logic - filesystem/image parsing only, no UI, no network.

def decode_exif_usercomment(raw_comment_bytes) -> str:
    """Decode an EXIF UserComment value. Per spec the first 8 bytes are a character
    code prefix ('UNICODE', 'ASCII', 'JIS' or undefined). Civitai writes 'UNICODE'
    followed by big-endian UTF-16 text, so utf-16-be is tried first."""
    if not raw_comment_bytes:
        return ""
    if isinstance(raw_comment_bytes, str):
        return raw_comment_bytes
    body = bytes(raw_comment_bytes)
    # the 8-byte prefix is 'UNICODE\x00' / 'ASCII\x00\x00\x00' etc - detect by startswith
    payload = body[8:] if body[:8].startswith((b"UNICODE", b"ASCII", b"JIS")) else body
    for encoding in ("utf-16-be", "utf-16-le", "utf-8", "latin-1"):
        try:
            decoded_text = payload.decode(encoding, errors="strict").rstrip("\x00")
        except (UnicodeDecodeError, ValueError):
            continue
        # sanity check: a plausible decode is mostly printable characters
        sample = decoded_text[:200]
        if sample and sum(1 for char in sample if char.isprintable() or char in "\n\t") / len(sample) > 0.9:
            return decoded_text
    return payload.decode("latin-1", errors="replace").rstrip("\x00")


def extract_exif_data(image_path: str) -> dict:
    """Pull the civitai-relevant EXIF fields out of a jpg: decoded UserComment text,
    Software tag (generation job uuid), Artist tag, plus a list of all tag names present."""
    exif_report = {
        "usercomment_text": "",
        "software_tag": "",
        "artist_tag": "",
        "exif_tag_names": [],
    }
    try:
        with Image.open(image_path) as image_handle:
            exif_data = image_handle.getexif()
            software_value = exif_data.get(EXIF_TAG_SOFTWARE)
            if software_value:
                exif_report["software_tag"] = str(software_value)
            artist_value = exif_data.get(EXIF_TAG_ARTIST)
            if artist_value:
                exif_report["artist_tag"] = str(artist_value)
            try:
                exif_ifd = exif_data.get_ifd(EXIF_IFD_EXIF)
                exif_report["exif_tag_names"] = sorted(str(tag) for tag in exif_ifd.keys())
                raw_comment = exif_ifd.get(EXIF_TAG_USERCOMMENT)
                if raw_comment:
                    exif_report["usercomment_text"] = decode_exif_usercomment(raw_comment)
            except Exception:
                pass
    except Exception as open_error:
        print(f"[EXTRACT] failed to read exif from '{image_path}': {open_error}")
    return exif_report


def parse_cbor_value(cbor_bytes: bytes, parse_pos: int = 0):
    """Minimal CBOR decoder - enough for C2PA assertion content (maps, arrays,
    text strings, byte strings, unsigned/negative ints, simple values).
    Returns (decoded_value, next_pos)."""
    if parse_pos >= len(cbor_bytes):
        raise ValueError("cbor: unexpected end of data")
    initial_byte = cbor_bytes[parse_pos]
    major_type = initial_byte >> 5
    additional_info = initial_byte & 0x1F
    cursor = parse_pos + 1

    if additional_info < 24:
        argument = additional_info
    elif additional_info == 24:
        argument = cbor_bytes[cursor]; cursor += 1
    elif additional_info == 25:
        argument = int.from_bytes(cbor_bytes[cursor:cursor + 2], "big"); cursor += 2
    elif additional_info == 26:
        argument = int.from_bytes(cbor_bytes[cursor:cursor + 4], "big"); cursor += 4
    elif additional_info == 27:
        argument = int.from_bytes(cbor_bytes[cursor:cursor + 8], "big"); cursor += 8
    else:
        raise ValueError(f"cbor: unsupported additional info {additional_info}")

    if major_type == 0:    # unsigned int
        return argument, cursor
    if major_type == 1:    # negative int
        return -1 - argument, cursor
    if major_type == 2:    # byte string
        return cbor_bytes[cursor:cursor + argument], cursor + argument
    if major_type == 3:    # text string
        return cbor_bytes[cursor:cursor + argument].decode("utf-8", errors="replace"), cursor + argument
    if major_type == 4:    # array
        items = []
        for _ in range(argument):
            item_value, cursor = parse_cbor_value(cbor_bytes, cursor)
            items.append(item_value)
        return items, cursor
    if major_type == 5:    # map
        map_result = {}
        for _ in range(argument):
            key_value, cursor = parse_cbor_value(cbor_bytes, cursor)
            item_value, cursor = parse_cbor_value(cbor_bytes, cursor)
            map_result[key_value] = item_value
        return map_result, cursor
    if major_type == 6:    # tag - skip the tag number, return the tagged value
        tagged_value, cursor = parse_cbor_value(cbor_bytes, cursor)
        return tagged_value, cursor
    # major type 7: simple/float - handle the common ones
    if additional_info == 20:
        return False, cursor
    if additional_info == 21:
        return True, cursor
    if additional_info in (22, 23):
        return None, cursor
    raise ValueError(f"cbor: unsupported simple/float value {additional_info}")


def extract_c2pa_civitai_info(image_path: str) -> dict:
    """Scan the file's C2PA manifest for the com.civitai.info assertion and parse its
    CBOR content ({engine, jobId, ...}). Returns empty strings when absent."""
    c2pa_report = {"c2pa_present": False, "engine": "", "job_id": "", "assertion_data": {}}
    try:
        with open(image_path, "rb") as image_file_handle:
            raw_bytes = image_file_handle.read(262144)  # c2pa manifests live in the jpeg header segments
    except OSError:
        return c2pa_report
    assertion_pos = raw_bytes.find(b"com.civitai.info")
    if assertion_pos < 0:
        return c2pa_report
    c2pa_report["c2pa_present"] = True
    # the assertion CBOR map starts just before the 'engine' text key; the byte before
    # the text(6) header of 'engine' is the cbor map header byte itself
    engine_key_pos = raw_bytes.find(b"engine", assertion_pos, assertion_pos + 2000)
    if engine_key_pos < 0:
        return c2pa_report
    cbor_start = engine_key_pos - 2
    try:
        assertion_data, _end = parse_cbor_value(raw_bytes[cbor_start:cbor_start + 2000])
        if isinstance(assertion_data, dict):
            c2pa_report["assertion_data"] = assertion_data
            c2pa_report["engine"] = str(assertion_data.get("engine", ""))
            c2pa_report["job_id"] = str(assertion_data.get("jobId", ""))
    except (ValueError, IndexError) as cbor_error:
        print(f"[C2PA] cbor parse failed for '{image_path}': {cbor_error}")
    return c2pa_report
#endregion

#region PARSE
# Parsing of the decoded UserComment text into structured generation data.

def parse_params_summary_line(summary_line: str) -> dict:
    """Parse the A1111-style tail line:
    'Steps: 15, Sampler: euler, CFG scale: 2, Seed: 1234567890, Size: 1152x2048, ...'"""
    parsed_params = {}
    # the line may continue into 'Civitai resources:...' - cut structured tails off first
    plain_part = re.split(r",?\s*Civitai (?:resources|metadata):", summary_line)[0]
    for pair_match in re.finditer(r"([A-Za-z][A-Za-z ]*?):\s*([^,]+?)(?:,|$)", plain_part):
        key_name = pair_match.group(1).strip()
        value_text = pair_match.group(2).strip()
        parsed_params[key_name] = value_text
    return parsed_params


def parse_civitai_usercomment(usercomment_text: str) -> dict:
    """
    Split a civitai UserComment into structured generation data:
      prompt text / negative prompt / params / plain resources / authoritative
      'Civitai metadata' JSON object (which itself contains prompt, negativePrompt,
      seed, steps, cfgScale, workflow, ecosystem, resources ...).
    Everything degrades gracefully - missing pieces come back empty.
    """
    parsed = {
        "raw_text": usercomment_text,
        "prompt_text": "",
        "negative_prompt": "",
        "params": {},
        "resources": [],
        "metadata_json": {},
        "title_line": "",
    }
    if not usercomment_text.strip():
        return parsed

    remainder = usercomment_text

    # 1. authoritative JSON blob: 'Civitai metadata: {...}' extends to end of text
    metadata_marker = "Civitai metadata:"
    metadata_pos = remainder.find(metadata_marker)
    if metadata_pos >= 0:
        json_candidate = remainder[metadata_pos + len(metadata_marker):].strip()
        try:
            parsed["metadata_json"] = json.loads(json_candidate)
        except json.JSONDecodeError as json_error:
            print(f"[PARSE] civitai metadata json failed: {json_error}")
        remainder = remainder[:metadata_pos]

    # 2. plain resources array: 'Civitai resources: [...]'
    resources_marker = "Civitai resources:"
    resources_pos = remainder.find(resources_marker)
    if resources_pos >= 0:
        resources_text = remainder[resources_pos + len(resources_marker):].strip()
        # the array may be followed by ', Civitai metadata' - already cut off above
        bracket_end = resources_text.rfind("]")
        if bracket_end >= 0:
            try:
                parsed["resources"] = json.loads(resources_text[:bracket_end + 1])
            except json.JSONDecodeError as json_error:
                print(f"[PARSE] civitai resources json failed: {json_error}")
        remainder = remainder[:resources_pos]

    # 3. prompt/negative split on the A1111-style lines
    negative_match = re.search(r"\n?Negative prompt:\s*(.*?)\n(Steps:|$)", remainder, re.DOTALL)
    if negative_match:
        parsed["negative_prompt"] = negative_match.group(1).strip()
        prompt_part = remainder[:negative_match.start()]
    else:
        steps_match = re.search(r"\n(Steps:)", remainder)
        prompt_part = remainder[:steps_match.start()] if steps_match else remainder

    # 4. the params summary line(s)
    steps_pos = remainder.find("Steps:")
    if steps_pos >= 0:
        parsed["params"] = parse_params_summary_line(remainder[steps_pos:])

    parsed["prompt_text"] = prompt_part.strip("\n").strip()
    first_line_end = parsed["prompt_text"].find("\n")
    parsed["title_line"] = parsed["prompt_text"][:first_line_end].strip() if first_line_end > 0 else ""

    # 5. prefer the authoritative JSON values where present
    metadata = parsed["metadata_json"]
    if metadata:
        if metadata.get("prompt"):
            parsed["prompt_text"] = metadata["prompt"]
        if "negativePrompt" in metadata:
            parsed["negative_prompt"] = metadata.get("negativePrompt") or ""
        for json_key, param_key in (("steps", "Steps"), ("cfgScale", "CFG scale"), ("seed", "Seed")):
            if json_key in metadata and param_key not in parsed["params"]:
                parsed["params"][param_key] = str(metadata[json_key])
        if metadata.get("resources") and not parsed["resources"]:
            parsed["resources"] = metadata["resources"]
    return parsed


def analyze_civitai_image(image_path: str) -> dict:
    """Full extraction report for one image file: identifiers, exif, c2pa and the
    parsed generation data. Pure - no network, no UI."""
    file_stem = os.path.splitext(os.path.basename(image_path))[0]
    report = {
        "file_path": image_path,
        "file_stem": file_stem,
        "blob_key_filename": file_stem,   # civitai job result blob key, when unrenamed
        "exif": extract_exif_data(image_path),
        "c2pa": extract_c2pa_civitai_info(image_path),
        "parsed": {},
        "job_uuid": "",
        "image_width": 0,
        "image_height": 0,
    }
    try:
        with Image.open(image_path) as image_handle:
            report["image_width"], report["image_height"] = image_handle.size
    except Exception:
        pass
    report["parsed"] = parse_civitai_usercomment(report["exif"]["usercomment_text"])
    # the generation job uuid: prefer the C2PA jobId, fall back to the Software tag
    if report["c2pa"]["job_id"]:
        report["job_uuid"] = report["c2pa"]["job_id"]
    elif UUID_PATTERN.fullmatch(report["exif"]["software_tag"]):
        report["job_uuid"] = report["exif"]["software_tag"]
    return report
#endregion

#region WIDGETS
# Shared dark-theme widget factories, same conventions as the other revised tools.

def create_state_toggle_widget(parent, label_text: str, bool_variable: tk.BooleanVar,
                               toggle_command=None) -> tk.Checkbutton:
    """A checkbutton drawn as a solid red/green toggle face: green when True, red when
    False, light blue text. Face color driven by a variable trace so it cannot desync."""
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


def style_input_text(text_widget: tk.Text):
    """Apply the pure-black input style to a plain tk Text."""
    text_widget.configure(bg=INPUT_FIELD_BG_COLOR, fg=INPUT_FIELD_FG_COLOR,
                          insertbackground=INPUT_FIELD_FG_COLOR,
                          highlightthickness=0, relief=tk.FLAT, wrap=tk.WORD)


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
#endregion

#region APP
class CivitaiPromptExplorerApp(tk.Tk):
    """
    Tkinter explorer for civitai jpg metadata. Left: file list of scanned jpgs with
    extraction status. Center: preview + generation parameters + resources. Right:
    prompt/negative text with copy/export actions and a DATA log showing local
    identifiers, EXIF tags and C2PA details.
    """

    #region INIT
    def __init__(self, default_folder=""):
        super().__init__()
        self.title("Civitai Prompt Explorer")
        self.geometry("1700x900")
        self.configure(bg=APP_BG_COLOR)

        ttk_style = ttk.Style(self)
        try:
            ttk_style.theme_use("clam")
        except Exception:
            pass
        configure_dark_theme_colors(ttk_style)

        # scan state
        self.scan_folder_var = tk.StringVar(value=default_folder)
        self.scan_recursive_var = tk.BooleanVar(value=False)
        self.scanned_image_reports = []       # list of analyze_civitai_image() reports
        self.selected_report_index = None

        # preview photo references must be kept or they are garbage collected
        self.preview_photo_image = None
        self.thumbnail_photo_cache = {}

        self._build_ui_layout()
        if default_folder and os.path.isdir(default_folder):
            self.scan_folder_for_images()
    #endregion

    #region UI
    def _build_ui_layout(self):
        control_frame = ttk.Frame(self)
        control_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(8, 2))

        # --- Row 1: folder scan controls ---
        folder_row = ttk.Frame(control_frame)
        folder_row.pack(side=tk.TOP, fill=tk.X, pady=1)
        ttk.Label(folder_row, text="Folder:").pack(side=tk.LEFT, padx=3)
        ttk.Entry(folder_row, textvariable=self.scan_folder_var, width=60).pack(side=tk.LEFT, padx=3)
        ttk.Button(folder_row, text="Scan", style="fileload.TButton",
                   command=self.scan_folder_for_images).pack(side=tk.LEFT, padx=3)
        create_state_toggle_widget(folder_row, "Subfolders", self.scan_recursive_var).pack(side=tk.LEFT, padx=6)
        self.scan_status_label = ttk.Label(folder_row, text="")
        self.scan_status_label.pack(side=tk.LEFT, padx=12)

        self.action_status_label = ttk.Label(folder_row, text="")
        self.action_status_label.pack(side=tk.LEFT, padx=12)

        # --- Main content: [FILES][PREVIEW+PARAMS][PROMPT][DATA] ---
        main_content = ttk.Frame(self)
        main_content.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        # files column
        files_column = ttk.Frame(main_content)
        files_column.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 6))
        create_section_title_label(files_column, "FILES").pack(anchor="w")
        files_list_frame = ttk.Frame(files_column)
        files_list_frame.pack(fill=tk.BOTH, expand=True)
        self.files_listbox = tk.Listbox(files_list_frame, width=34)
        style_input_listbox(self.files_listbox)
        self.files_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        files_scroll = ttk.Scrollbar(files_list_frame, orient="vertical", command=self.files_listbox.yview)
        files_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.files_listbox.configure(yscrollcommand=files_scroll.set)
        self.files_listbox.bind("<<ListboxSelect>>", self.on_file_selected)
        ttk.Label(files_column, text="[*] = embedded prompt found", font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 0))

        # preview + params column
        preview_column = ttk.Frame(main_content, width=430)
        preview_column.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 6))
        preview_column.pack_propagate(False)
        create_section_title_label(preview_column, "IMAGE").pack(anchor="w")
        self.preview_image_label = tk.Label(preview_column, bg="#000000")
        self.preview_image_label.pack(pady=4)
        self.image_info_label = ttk.Label(preview_column, text="", font=("Consolas", 9), justify=tk.LEFT)
        self.image_info_label.pack(anchor="w", padx=4)
        create_section_title_label(preview_column, "PARAMS").pack(anchor="w", pady=(10, 0))
        self.params_text_area = tk.Text(preview_column, width=48, height=9, font=("Consolas", 9))
        style_input_text(self.params_text_area)
        self.params_text_area.pack(fill=tk.X, padx=2, pady=2)
        create_section_title_label(preview_column, "RESOURCES").pack(anchor="w", pady=(10, 0))
        self.resources_text_area = tk.Text(preview_column, width=48, height=9, font=("Consolas", 9))
        style_input_text(self.resources_text_area)
        self.resources_text_area.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        # prompt column
        prompt_column = ttk.Frame(main_content, width=520)
        prompt_column.pack(side=tk.LEFT, fill=tk.BOTH, padx=(0, 6))
        prompt_column.pack_propagate(False)
        create_section_title_label(prompt_column, "PROMPT").pack(anchor="w")
        prompt_buttons_row = ttk.Frame(prompt_column)
        prompt_buttons_row.pack(fill=tk.X, pady=2)
        ttk.Button(prompt_buttons_row, text="Copy prompt", style="edit.TButton",
                   command=lambda: self.copy_text_to_clipboard(self.prompt_text_area)).pack(side=tk.LEFT, padx=2)
        ttk.Button(prompt_buttons_row, text="Copy negative", style="edit.TButton",
                   command=lambda: self.copy_text_to_clipboard(self.negative_text_area)).pack(side=tk.LEFT, padx=2)
        ttk.Button(prompt_buttons_row, text="Export .md + .json", style="fileload.TButton",
                   command=self.export_selected_metadata).pack(side=tk.LEFT, padx=2)
        self.prompt_text_area = tk.Text(prompt_column, width=62, height=18, font=("Consolas", 9))
        style_input_text(self.prompt_text_area)
        self.prompt_text_area.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)
        ttk.Label(prompt_column, text="Negative prompt:").pack(anchor="w", padx=2)
        self.negative_text_area = tk.Text(prompt_column, width=62, height=5, font=("Consolas", 9))
        style_input_text(self.negative_text_area)
        self.negative_text_area.pack(fill=tk.X, padx=2, pady=2)

        # data explorer column
        data_column = ttk.Frame(main_content)
        data_column.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        create_section_title_label(data_column, "DATA").pack(anchor="w")
        self.data_log_text_area = tk.Text(data_column, width=52, font=("Consolas", 8))
        style_input_text(self.data_log_text_area)
        self.data_log_text_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=2, pady=2)
        data_scroll = ttk.Scrollbar(data_column, orient="vertical", command=self.data_log_text_area.yview)
        data_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.data_log_text_area.configure(yscrollcommand=data_scroll.set)
        self.log_data("civitai prompt explorer ready - scan a folder of civitai .jpg files")
        self.log_data("the DATA panel shows identifiers, EXIF and C2PA details from local files")
    #endregion

    #region SCAN
    def scan_folder_for_images(self):
        scan_root = self.scan_folder_var.get().strip()
        if not scan_root or not os.path.isdir(scan_root):
            self.scan_status_label.config(text="folder does not exist", foreground="#ff8080")
            return
        jpg_file_paths = []
        if self.scan_recursive_var.get():
            for dir_root, _subdirs, dir_files in os.walk(scan_root):
                for dir_filename in sorted(dir_files):
                    if dir_filename.lower().endswith((".jpg", ".jpeg")):
                        jpg_file_paths.append(os.path.join(dir_root, dir_filename))
        else:
            for dir_filename in sorted(os.listdir(scan_root)):
                if dir_filename.lower().endswith((".jpg", ".jpeg")):
                    jpg_file_paths.append(os.path.join(scan_root, dir_filename))

        self.scanned_image_reports = []
        self.files_listbox.delete(0, tk.END)
        self.thumbnail_photo_cache.clear()
        for jpg_path in jpg_file_paths:
            image_report = analyze_civitai_image(jpg_path)
            self.scanned_image_reports.append(image_report)
            prompt_found = bool(image_report["parsed"]["prompt_text"].strip())
            display_name = os.path.basename(jpg_path)
            self.files_listbox.insert(tk.END, f"[*] {display_name}" if prompt_found else f"    {display_name}")

        self.scan_status_label.config(
            text=f"{len(jpg_file_paths)} jpg(s), "
                 f"{sum(1 for r in self.scanned_image_reports if r['parsed']['prompt_text'].strip())} with embedded prompt",
            foreground="#80ff80")
        if self.scanned_image_reports:
            self.files_listbox.selection_set(0)
            self.on_file_selected(None)
    #endregion

    #region SELECT
    def on_file_selected(self, _event):
        listbox_selection = self.files_listbox.curselection()
        if not listbox_selection:
            return
        self.selected_report_index = listbox_selection[0]
        self.display_image_report(self.scanned_image_reports[self.selected_report_index])

    def display_image_report(self, image_report: dict):
        """Render one extraction report into the preview, params, resources, prompt and data panels."""
        parsed = image_report["parsed"]
        exif_info = image_report["exif"]
        c2pa_info = image_report["c2pa"]

        # preview
        try:
            preview_image = Image.open(image_report["file_path"])
            preview_image.thumbnail((400, 400), Image.LANCZOS)
            self.preview_photo_image = ImageTk.PhotoImage(preview_image)
            self.preview_image_label.config(image=self.preview_photo_image)
        except Exception as preview_error:
            self.preview_image_label.config(image="")
            print(f"[UI] preview failed: {preview_error}")

        # image info block
        info_lines = [
            f"file: {os.path.basename(image_report['file_path'])}",
            f"size: {image_report['image_width']}x{image_report['image_height']}",
        ]
        self.image_info_label.config(text="\n".join(info_lines))

        # params block
        self.params_text_area.delete("1.0", tk.END)
        params_lines = []
        for param_key, param_value in parsed["params"].items():
            params_lines.append(f"{param_key}: {param_value}")
        metadata_json = parsed["metadata_json"]
        for extra_key in ("workflow", "ecosystem", "resolution", "outputFormat", "quantity"):
            if extra_key in metadata_json:
                params_lines.append(f"{extra_key}: {metadata_json[extra_key]}")
        self.params_text_area.insert("1.0", "\n".join(params_lines) or "(no parameters found)")

        # resources block
        self.resources_text_area.delete("1.0", tk.END)
        resource_lines = []
        for resource_entry in parsed["resources"]:
            resource_type = resource_entry.get("type", "?")
            resource_name = resource_entry.get("modelName", f"modelVersionId {resource_entry.get('modelVersionId', '?')}")
            resource_weight = resource_entry.get("weight", resource_entry.get("strength", ""))
            version_name = resource_entry.get("modelVersionName", "")
            weight_suffix = f"  @ {resource_weight}" if resource_weight != "" else ""
            resource_lines.append(f"[{resource_type}] {resource_name}\n    {version_name}{weight_suffix}")
        self.resources_text_area.insert("1.0", "\n".join(resource_lines) or "(no resources found)")

        # prompt / negative
        self.prompt_text_area.delete("1.0", tk.END)
        self.prompt_text_area.insert("1.0", parsed["prompt_text"] or "(no embedded prompt found)")
        self.negative_text_area.delete("1.0", tk.END)
        self.negative_text_area.insert("1.0", parsed["negative_prompt"])

        # data explorer log
        self.log_data("=" * 60)
        self.log_data(f"FILE {os.path.basename(image_report['file_path'])}")
        self.log_data(f"  filename blob key : {image_report['blob_key_filename']}")
        self.log_data(f"  job uuid          : {image_report['job_uuid'] or '(none found)'}")
        self.log_data(f"  exif software tag : {exif_info['software_tag'] or '(none)'}")
        self.log_data(f"  exif artist tag   : {exif_info['artist_tag'] or '(none)'}")
        self.log_data(f"  usercomment       : {len(exif_info['usercomment_text'])} chars")
        self.log_data(f"  c2pa manifest     : {'yes' if c2pa_info['c2pa_present'] else 'no'}")
        if c2pa_info["c2pa_present"]:
            self.log_data(f"    engine          : {c2pa_info['engine'] or '(unparsed)'}")
            self.log_data(f"    jobId           : {c2pa_info['job_id'] or '(unparsed)'}")
            for assertion_key, assertion_value in c2pa_info.get("assertion_data", {}).items():
                if assertion_key not in ("engine", "jobId"):
                    self.log_data(f"    {assertion_key}: {str(assertion_value)[:80]}")
        self.log_data(f"  prompt extracted  : {len(parsed['prompt_text'])} chars")
    #endregion

    #region EXPORT
    def copy_text_to_clipboard(self, source_text_widget):
        widget_content = source_text_widget.get("1.0", tk.END).rstrip("\n")
        if widget_content and not widget_content.startswith("(no "):
            self.clipboard_clear()
            self.clipboard_append(widget_content)
            self.action_status_label.config(text="copied to clipboard", foreground="#80ff80")

    def export_selected_metadata(self):
        """Write the selected image's prompt/negative/metadata into a '_civitai_export'
        subfolder next to the scanned images: <stem>_prompt.md, <stem>_negative.md,
        <stem>_meta.json."""
        if self.selected_report_index is None:
            return
        image_report = self.scanned_image_reports[self.selected_report_index]
        parsed = image_report["parsed"]
        if not parsed["prompt_text"].strip():
            self.action_status_label.config(text="nothing to export - no embedded data", foreground="#ff8080")
            return
        export_folder = os.path.join(os.path.dirname(image_report["file_path"]), "_civitai_export")
        os.makedirs(export_folder, exist_ok=True)
        file_stem = image_report["file_stem"]
        with open(os.path.join(export_folder, f"{file_stem}_prompt.md"), "w", encoding="utf-8") as prompt_file:
            prompt_file.write(parsed["prompt_text"])
        with open(os.path.join(export_folder, f"{file_stem}_negative.md"), "w", encoding="utf-8") as negative_file:
            negative_file.write(parsed["negative_prompt"])
        export_metadata = {
            "source_file": image_report["file_path"],
            "job_uuid": image_report["job_uuid"],
            "params": parsed["params"],
            "resources": parsed["resources"],
            "civitai_metadata": parsed["metadata_json"],
            "c2pa": {key: value for key, value in image_report["c2pa"].items() if key != "assertion_data"},
        }
        with open(os.path.join(export_folder, f"{file_stem}_meta.json"), "w", encoding="utf-8") as meta_file:
            json.dump(export_metadata, meta_file, indent=2)
        self.action_status_label.config(text=f"exported -> {export_folder}", foreground="#80ff80")
        self.log_data(f"exported 3 files -> {export_folder}")
    #endregion

    #region LOG
    def log_data(self, log_line: str):
        self.data_log_text_area.insert(tk.END, str(log_line) + "\n")
        self.data_log_text_area.see(tk.END)
    #endregion
#endregion


def main():
    import sys
    default_scan_folder = sys.argv[1] if len(sys.argv) > 1 else ""
    app = CivitaiPromptExplorerApp(default_scan_folder)
    app.mainloop()


if __name__ == "__main__":
    main()
