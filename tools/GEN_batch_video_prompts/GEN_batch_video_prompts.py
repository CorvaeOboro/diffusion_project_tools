"""
GEN Batch Video Prompts - Mass batch input of video prompts with LLM title generation

A GUI tool for mass-creating video ITEM project folders from a large block of prompts.
Input is a large text with prompts separated by blank new lines.
For each prompt section, the tool asks the LLM for a descriptive title for the video scene,
converts it to a filename-safe format, and creates the project folder structure.

Output structure per prompt (TypeC - prompt only):
    project_folder/
    +-- Generated_Title_Name/
    |   +-- prompt/
    |   |   +-- prompt_video_wan22.md    # Contains the full prompt text

Uses Oobabooga text-generation-webui OpenAI-compatible API at http://127.0.0.1:5000

VERSION:: 20261230
STATUS:: working
DESCRIPTIONSHORT:: Batch video prompt folder generator with LLM scene titling, deduplication, and project structure creation.
DESCRIPTIONLONG:: Dark-mode Tkinter utility for parsing large blank-line-separated video prompt blocks, previewing and removing near-duplicates against existing project prompts, querying a local Oobabooga OpenAI-compatible API for descriptive scene titles, resolving folder-name collisions, and creating prompt-only video ITEM project folders with progress, cancellation, logging, and configurable numbering, prefix, retry, and similarity settings.
NAMESHORT:: Batch Video Prompts
NAMELONG:: GEN Batch Video Prompts
"""

#region IMPORT
import os
import re
import threading
import tkinter as tk
from tkinter import filedialog, ttk
#endregion


#region CONST
BATCH_VIDEO_WINDOW_BG_COLOR = "#121212"
BATCH_VIDEO_INPUT_FIELD_BG_COLOR = "#000000"
BATCH_VIDEO_INPUT_FIELD_FG_COLOR = "#d3d3d3"
BATCH_VIDEO_INPUT_SELECT_BG_COLOR = "#3a5070"
BATCH_VIDEO_BUTTON_FG_COLOR = "#e8e8e8"
BATCH_VIDEO_BUTTON_CATEGORY_COLORS = {
    "transport": ("#3d5c42", "#4c7252", "#2e4732"),
    "analysis": ("#3a5070", "#486388", "#2c3e57"),
    "useredit": ("#57446e", "#6a5484", "#42344f"),
    "danger": ("#7a3232", "#8f4343", "#5f2626"),
}
BATCH_VIDEO_TOGGLE_TEXT_COLOR = "#7cc4ff"
BATCH_VIDEO_TOGGLE_ON_BG_COLOR = "#2e7d42"
BATCH_VIDEO_TOGGLE_OFF_BG_COLOR = "#7a3232"
BATCH_VIDEO_STATIC_LABEL_FG_COLOR = "#b8b8b8"
BATCH_VIDEO_SCROLLBAR_SLIDER_COLOR = "#1e90ff"
BATCH_VIDEO_SCROLLBAR_SLIDER_ACTIVE_COLOR = "#4dabff"
BATCH_VIDEO_SCROLLBAR_TROUGH_COLOR = "#161616"
BATCH_VIDEO_SECTION_TITLE_FG_COLOR = "#1e90ff"
BATCH_VIDEO_STATUS_FG_COLOR = "#b8b8b8"

BATCH_VIDEO_OOBABOOGA_API_URL = "http://127.0.0.1:5000/v1/chat/completions"
BATCH_VIDEO_HTTP_HEADERS = {"Content-Type": "application/json"}
BATCH_VIDEO_DEFAULT_SIMILARITY_THRESHOLD = 0.75

BATCH_VIDEO_LLM_TITLE_PROMPT = """You are a file naming assistant. Given a video scene description prompt, generate a short but descriptive title (3 to 8 words) that clearly describes the scene content. The title should be specific and verbose enough to distinguish this scene from others.

Rules:
- Use only plain English words
- No punctuation, no special characters
- 3 to 8 words maximum
- Be descriptive and specific about the scene content
- Do not include generic words like "video" or "scene" or "prompt"
- Reply with ONLY the title, nothing else

Video scene prompt:
"{prompt_text}"

Title:"""

BATCH_VIDEO_LLM_RENAME_PROMPT = """You are a file naming assistant. You previously generated the title "{previous_title}" for a video scene, but a folder with that name already exists in the project.

The existing folder(s) that conflict: {conflicting_names}

You must generate a DIFFERENT title that clearly differentiates this scene from the existing one(s). The title must still accurately describe the scene content.

Rules:
- Use only plain English words
- No punctuation, no special characters
- 3 to 8 words maximum
- Be descriptive and specific about the scene content
- The new title MUST be clearly different from: {conflicting_names}
- Reply with ONLY the new title, nothing else

Video scene prompt:
"{prompt_text}"

New differentiated title:"""
#endregion


#region DEDUP
def normalize_batch_video_prompt_text(prompt_text):
    """Normalize prompt text for comparison: lowercase, collapse whitespace, strip punctuation."""
    normalized_prompt_text = prompt_text.lower().strip()
    # Remove common punctuation that doesn't affect meaning
    normalized_prompt_text = re.sub(r"[^a-z0-9\s]", " ", normalized_prompt_text)
    # Collapse whitespace
    normalized_prompt_text = re.sub(r"\s+", " ", normalized_prompt_text).strip()
    return normalized_prompt_text


def compute_batch_video_prompt_similarity(first_prompt_text, second_prompt_text):
    """Compute word-level Jaccard similarity between two prompt texts. Returns 0.0 to 1.0."""
    normalized_first_prompt = normalize_batch_video_prompt_text(first_prompt_text)
    normalized_second_prompt = normalize_batch_video_prompt_text(second_prompt_text)
    # Exact match after normalization
    if normalized_first_prompt == normalized_second_prompt:
        return 1.0
    first_prompt_words = set(normalized_first_prompt.split())
    second_prompt_words = set(normalized_second_prompt.split())
    if not first_prompt_words and not second_prompt_words:
        return 1.0
    if not first_prompt_words or not second_prompt_words:
        return 0.0
    shared_prompt_words = first_prompt_words & second_prompt_words
    combined_prompt_words = first_prompt_words | second_prompt_words
    return len(shared_prompt_words) / len(combined_prompt_words)


def scan_existing_batch_video_prompts(project_folder_path):
    """Scan the project folder for existing prompt_video_wan22.md files.
    Returns a list of (folder_name, prompt_text) tuples."""
    existing_prompt_entries = []
    if not os.path.isdir(project_folder_path):
        return existing_prompt_entries
    for project_entry_name in os.listdir(project_folder_path):
        project_entry_path = os.path.join(project_folder_path, project_entry_name)
        if not os.path.isdir(project_entry_path):
            continue
        existing_prompt_file_path = os.path.join(project_entry_path, "prompt", "prompt_video_wan22.md")
        if os.path.isfile(existing_prompt_file_path):
            try:
                with open(existing_prompt_file_path, "r", encoding="utf-8") as existing_prompt_file:
                    existing_prompt_text = existing_prompt_file.read().strip()
                if existing_prompt_text:
                    existing_prompt_entries.append((project_entry_name, existing_prompt_text))
            except Exception:
                pass
    return existing_prompt_entries


def deduplicate_batch_video_input_prompts(prompt_text_list, similarity_threshold=BATCH_VIDEO_DEFAULT_SIMILARITY_THRESHOLD):
    """Remove near-duplicate prompts from the input list.
    Returns (unique_prompts, removed_indices_with_reasons)."""
    if len(prompt_text_list) <= 1:
        return prompt_text_list, []
    unique_prompt_texts = [prompt_text_list[0]]
    unique_prompt_indices = [0]
    removed_duplicate_entries = []
    for input_prompt_index, input_prompt_text in enumerate(prompt_text_list[1:], 1):
        input_prompt_is_duplicate = False
        for kept_prompt_index, kept_prompt_text in zip(unique_prompt_indices, unique_prompt_texts):
            prompt_similarity = compute_batch_video_prompt_similarity(input_prompt_text, kept_prompt_text)
            if prompt_similarity >= similarity_threshold:
                removed_duplicate_entries.append((input_prompt_index, kept_prompt_index, prompt_similarity))
                input_prompt_is_duplicate = True
                break
        if not input_prompt_is_duplicate:
            unique_prompt_texts.append(input_prompt_text)
            unique_prompt_indices.append(input_prompt_index)
    return unique_prompt_texts, removed_duplicate_entries


def find_existing_batch_video_duplicate(prompt_text, existing_prompt_entries, similarity_threshold=BATCH_VIDEO_DEFAULT_SIMILARITY_THRESHOLD):
    """Check if a prompt is a near-duplicate of any existing project prompt.
    Returns (folder_name, similarity) if duplicate found, else None."""
    for existing_folder_name, existing_prompt_text in existing_prompt_entries:
        prompt_similarity = compute_batch_video_prompt_similarity(prompt_text, existing_prompt_text)
        if prompt_similarity >= similarity_threshold:
            return (existing_folder_name, prompt_similarity)
    return None
#endregion


#region UTIL
def sanitize_batch_video_folder_name(folder_title_text):
    """Convert a title string to a filename-safe format: a-z A-Z 0-9 with underscores."""
    # Replace spaces and hyphens with underscores
    filename_safe_title = folder_title_text.strip()
    filename_safe_title = re.sub(r"[\s\-]+", "_", filename_safe_title)
    # Remove anything that is not alphanumeric or underscore
    filename_safe_title = re.sub(r"[^a-zA-Z0-9_]", "", filename_safe_title)
    # Collapse multiple underscores
    filename_safe_title = re.sub(r"_+", "_", filename_safe_title)
    # Strip leading/trailing underscores
    filename_safe_title = filename_safe_title.strip("_")
    return filename_safe_title


def parse_batch_video_prompt_blocks(input_text, strip_backticks=False):
    """Parse input text into separate prompts split by blank lines."""
    parsed_input_text = input_text
    if strip_backticks:
        parsed_input_text = re.sub(r"```[^\n]*", "", parsed_input_text)
    # Split by one or more blank lines
    input_text_blocks = re.split(r"\n\s*\n", parsed_input_text)
    parsed_prompt_texts = [input_text_block.strip() for input_text_block in input_text_blocks if input_text_block.strip()]
    return parsed_prompt_texts


def query_batch_video_llm_title(prompt_text, max_tries=3):
    """Ask the LLM for a descriptive title for the given video prompt."""
    import requests

    llm_chat_messages = []
    llm_user_message = BATCH_VIDEO_LLM_TITLE_PROMPT.replace("{prompt_text}", prompt_text[:2000])
    llm_chat_messages.append({"role": "user", "content": llm_user_message})

    llm_request_payload = {
        "mode": "chat",
        "character": "Assistant",
        "messages": llm_chat_messages,
    }

    try:
        for _title_retry_index in range(max_tries):
            llm_response = requests.post(
                BATCH_VIDEO_OOBABOOGA_API_URL,
                headers=BATCH_VIDEO_HTTP_HEADERS,
                json=llm_request_payload,
                verify=False,
                timeout=30,
            )
            llm_response_data = llm_response.json()
            llm_assistant_message = llm_response_data["choices"][0]["message"]["content"].strip()

            # Clean up: remove quotes, trailing periods, extra whitespace
            generated_title_text = llm_assistant_message.strip().strip('"').strip("'").strip('.').strip()
            # Take only the first line if multiple lines returned
            generated_title_text = generated_title_text.split("\n")[0].strip()

            # Validate: should be a few words, no weird characters
            generated_title_word_count = len(generated_title_text.split())
            if 1 <= generated_title_word_count <= 12 and len(generated_title_text) < 120:
                return generated_title_text

            # Retry with guidance
            llm_chat_messages.append({"role": "assistant", "content": llm_assistant_message})
            llm_chat_messages.append({"role": "user", "content": "Please reply with only a short title of 3-8 words, nothing else."})
            llm_request_payload["messages"] = llm_chat_messages

        # Fallback: use first few words of the prompt itself
        fallback_title_text = " ".join(prompt_text.split()[:6])
        return fallback_title_text

    except Exception as llm_title_error:
        print(f"LLM Error: {llm_title_error}")
        # Fallback: use first few words of the prompt
        fallback_title_text = " ".join(prompt_text.split()[:6])
        return fallback_title_text


def query_batch_video_llm_rename(prompt_text, previous_title, conflicting_names, max_tries=3):
    """Re-ask the LLM for a different title when the previous one collides with existing folders."""
    import requests

    conflicting_names_text = ", ".join(conflicting_names)
    llm_user_message = BATCH_VIDEO_LLM_RENAME_PROMPT.replace("{prompt_text}", prompt_text[:2000])
    llm_user_message = llm_user_message.replace("{previous_title}", previous_title)
    llm_user_message = llm_user_message.replace("{conflicting_names}", conflicting_names_text)

    llm_chat_messages = [{"role": "user", "content": llm_user_message}]
    llm_request_payload = {
        "mode": "chat",
        "character": "Assistant",
        "messages": llm_chat_messages,
    }

    try:
        for _rename_retry_index in range(max_tries):
            llm_response = requests.post(
                BATCH_VIDEO_OOBABOOGA_API_URL,
                headers=BATCH_VIDEO_HTTP_HEADERS,
                json=llm_request_payload,
                verify=False,
                timeout=30,
            )
            llm_response_data = llm_response.json()
            llm_assistant_message = llm_response_data["choices"][0]["message"]["content"].strip()

            generated_title_text = llm_assistant_message.strip().strip('"').strip("'").strip('.').strip()
            generated_title_text = generated_title_text.split("\n")[0].strip()

            generated_title_word_count = len(generated_title_text.split())
            if 1 <= generated_title_word_count <= 12 and len(generated_title_text) < 120:
                return generated_title_text

            llm_chat_messages.append({"role": "assistant", "content": llm_assistant_message})
            llm_chat_messages.append({
                "role": "user",
                "content": "Please reply with only a short title of 3-8 words that is different from the existing names. Nothing else.",
            })
            llm_request_payload["messages"] = llm_chat_messages

        return None

    except Exception as llm_rename_error:
        print(f"LLM Rename Error: {llm_rename_error}")
        return None


def create_batch_video_item(project_folder_path, item_folder_name, prompt_text):
    """Create the video ITEM folder structure with the prompt file."""
    video_item_folder_path = os.path.join(project_folder_path, item_folder_name)
    video_item_prompt_folder_path = os.path.join(video_item_folder_path, "prompt")

    os.makedirs(video_item_prompt_folder_path, exist_ok=True)

    video_item_prompt_file_path = os.path.join(video_item_prompt_folder_path, "prompt_video_wan22.md")
    with open(video_item_prompt_file_path, "w", encoding="utf-8") as video_item_prompt_file:
        video_item_prompt_file.write(prompt_text)

    return video_item_folder_path
#endregion


#region UI
class BatchVideoPromptApp:
    #region INIT
    def __init__(self, batch_video_root_window):
        self.batch_video_root_window = batch_video_root_window
        self.batch_video_processing_active = False
        self.batch_video_stop_requested = False
        self.batch_video_processing_thread = None

        self.configure_batch_video_window()
        self.configure_batch_video_ui_styles()
        self.build_batch_video_widgets()
        self.configure_batch_video_grid_weights()

    def configure_batch_video_window(self):
        self.batch_video_root_window.title("Batch Video Prompt - LLM Title Generator")
        self.batch_video_root_window.configure(bg=BATCH_VIDEO_WINDOW_BG_COLOR)
        self.batch_video_root_window.geometry("1300x850")

    def configure_batch_video_ui_styles(self):
        """Configure ttk styles for the dark theme."""
        batch_video_ttk_style = ttk.Style(self.batch_video_root_window)
        batch_video_ttk_style.theme_use("clam")

        batch_video_ttk_style.configure("TFrame", background=BATCH_VIDEO_WINDOW_BG_COLOR)
        batch_video_ttk_style.configure(
            "TLabel",
            background=BATCH_VIDEO_WINDOW_BG_COLOR,
            foreground=BATCH_VIDEO_STATIC_LABEL_FG_COLOR,
        )
        batch_video_ttk_style.configure(
            "TLabelframe",
            background=BATCH_VIDEO_WINDOW_BG_COLOR,
            foreground=BATCH_VIDEO_STATIC_LABEL_FG_COLOR,
        )
        batch_video_ttk_style.configure(
            "TLabelframe.Label",
            background=BATCH_VIDEO_WINDOW_BG_COLOR,
            foreground=BATCH_VIDEO_STATIC_LABEL_FG_COLOR,
        )
        batch_video_ttk_style.configure(
            "TEntry",
            fieldbackground=BATCH_VIDEO_INPUT_FIELD_BG_COLOR,
            foreground=BATCH_VIDEO_INPUT_FIELD_FG_COLOR,
            insertcolor=BATCH_VIDEO_INPUT_FIELD_FG_COLOR,
        )
        batch_video_ttk_style.map(
            "TEntry",
            fieldbackground=[("disabled", "#222222")],
            foreground=[("disabled", "#666666")],
        )

        for button_category_name, button_category_colors in BATCH_VIDEO_BUTTON_CATEGORY_COLORS.items():
            normal_color, active_color, pressed_color = button_category_colors
            button_style_name = f"{button_category_name}.TButton"
            batch_video_ttk_style.configure(
                button_style_name,
                background=normal_color,
                foreground=BATCH_VIDEO_BUTTON_FG_COLOR,
                bordercolor="#222222",
                focusthickness=0,
                padding=(8, 3),
            )
            batch_video_ttk_style.map(
                button_style_name,
                background=[("pressed", pressed_color), ("active", active_color), ("disabled", "#333333")],
                foreground=[("disabled", "#777777")],
            )
        batch_video_ttk_style.configure("TButton", padding=(8, 3))

        # Scrollbars: dark trough, bright blue slider and arrows
        batch_video_ttk_style.configure(
            "TScrollbar",
            background=BATCH_VIDEO_SCROLLBAR_SLIDER_COLOR,
            troughcolor=BATCH_VIDEO_SCROLLBAR_TROUGH_COLOR,
            arrowcolor=BATCH_VIDEO_SCROLLBAR_SLIDER_COLOR,
            bordercolor=BATCH_VIDEO_SCROLLBAR_TROUGH_COLOR,
            darkcolor=BATCH_VIDEO_SCROLLBAR_SLIDER_COLOR,
            lightcolor=BATCH_VIDEO_SCROLLBAR_SLIDER_COLOR,
        )
        batch_video_ttk_style.map(
            "TScrollbar",
            background=[
                ("pressed", "#0f6fe0"),
                ("active", BATCH_VIDEO_SCROLLBAR_SLIDER_ACTIVE_COLOR),
                ("disabled", "#444444"),
            ],
            arrowcolor=[("disabled", "#444444")],
        )
    #endregion

    #region BUILD
    def build_batch_video_widgets(self):
        # Main container
        batch_video_main_frame = ttk.Frame(self.batch_video_root_window)
        batch_video_main_frame.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)

        batch_video_main_frame.grid_columnconfigure(0, weight=1)
        batch_video_main_frame.grid_columnconfigure(1, weight=1)
        batch_video_main_frame.grid_rowconfigure(2, weight=1)

        # Row 0: Project folder
        project_folder_frame = ttk.Frame(batch_video_main_frame)
        project_folder_frame.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        project_folder_frame.grid_columnconfigure(1, weight=1)

        project_folder_label = ttk.Label(project_folder_frame, text="Project Folder:", font=("Arial", 10, "bold"))
        project_folder_label.grid(row=0, column=0, padx=(0, 8), sticky="w")

        self.project_folder_variable = tk.StringVar(value="")
        self.project_folder_entry = ttk.Entry(project_folder_frame, textvariable=self.project_folder_variable, font=("Arial", 10))
        self.project_folder_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))

        self.project_folder_browse_button = ttk.Button(
            project_folder_frame,
            text="Browse",
            style="transport.TButton",
            command=self.browse_project_folder,
        )
        self.project_folder_browse_button.grid(row=0, column=2, padx=(0, 0))

        # Row 1: Labels
        input_prompts_label = ttk.Label(
            batch_video_main_frame,
            text="Input Prompts (separated by blank lines)",
            foreground=BATCH_VIDEO_SECTION_TITLE_FG_COLOR,
            font=("Arial", 10, "bold"),
        )
        input_prompts_label.grid(row=1, column=0, sticky="w", pady=(0, 4))

        processing_log_label = ttk.Label(
            batch_video_main_frame,
            text="Processing Log",
            foreground=BATCH_VIDEO_SECTION_TITLE_FG_COLOR,
            font=("Arial", 10, "bold"),
        )
        processing_log_label.grid(row=1, column=1, sticky="w", pady=(0, 4))

        # Row 2: Text areas
        batch_input_text_frame, self.batch_prompt_input_text = self.create_batch_video_text_panel(batch_video_main_frame)
        batch_input_text_frame.grid(row=2, column=0, padx=(0, 8), sticky="nsew")

        batch_output_text_frame, self.batch_processing_log_text = self.create_batch_video_text_panel(batch_video_main_frame)
        batch_output_text_frame.grid(row=2, column=1, padx=(8, 0), sticky="nsew")
        self.batch_processing_log_text.config(state=tk.DISABLED)

        # Row 3: Controls
        batch_control_frame = ttk.Frame(batch_video_main_frame)
        batch_control_frame.grid(row=3, column=0, columnspan=2, pady=(8, 0), sticky="ew")
        for control_column_index in range(4):
            batch_control_frame.grid_columnconfigure(control_column_index, weight=1)

        self.process_prompts_button = ttk.Button(
            batch_control_frame,
            text="Process All Prompts",
            style="analysis.TButton",
            command=self.start_batch_prompt_processing,
        )
        self.process_prompts_button.grid(row=0, column=0, padx=5, pady=5, sticky="ew")

        self.preview_parse_button = ttk.Button(
            batch_control_frame,
            text="Preview Parse (No LLM)",
            style="analysis.TButton",
            command=self.preview_batch_prompt_parse,
        )
        self.preview_parse_button.grid(row=0, column=1, padx=5, pady=5, sticky="ew")

        self.stop_processing_button = ttk.Button(
            batch_control_frame,
            text="Stop",
            style="danger.TButton",
            command=self.request_batch_processing_stop,
            state=tk.DISABLED,
        )
        self.stop_processing_button.grid(row=0, column=2, padx=5, pady=5, sticky="ew")

        self.clear_log_button = ttk.Button(
            batch_control_frame,
            text="Clear Log",
            style="useredit.TButton",
            command=self.clear_batch_video_log,
        )
        self.clear_log_button.grid(row=0, column=3, padx=5, pady=5, sticky="ew")

        # Row 4: Settings
        batch_settings_frame = ttk.LabelFrame(batch_video_main_frame, text="Settings")
        batch_settings_frame.grid(row=4, column=0, columnspan=2, pady=(8, 0), sticky="ew", padx=5)

        ttk.Label(batch_settings_frame, text="LLM Max Retries:").grid(row=0, column=0, padx=5, pady=5, sticky="w")
        self.llm_max_retries_variable = tk.StringVar(value="3")
        llm_max_retries_entry = self.create_batch_video_validated_number_entry(
            batch_settings_frame,
            self.llm_max_retries_variable,
            minimum_numeric_value=1,
            maximum_numeric_value=10,
            numeric_value_type=int,
            entry_width=5,
        )
        llm_max_retries_entry.grid(row=0, column=1, padx=5, pady=5, sticky="w")

        ttk.Label(batch_settings_frame, text="Prefix (optional):").grid(row=0, column=2, padx=5, pady=5, sticky="w")
        self.folder_prefix_variable = tk.StringVar(value="")
        folder_prefix_entry = ttk.Entry(batch_settings_frame, textvariable=self.folder_prefix_variable, width=20)
        folder_prefix_entry.grid(row=0, column=3, padx=5, pady=5, sticky="w")

        ttk.Label(batch_settings_frame, text="Numbering Start:").grid(row=0, column=4, padx=5, pady=5, sticky="w")
        self.folder_numbering_start_variable = tk.StringVar(value="1")
        folder_numbering_start_entry = self.create_batch_video_validated_number_entry(
            batch_settings_frame,
            self.folder_numbering_start_variable,
            minimum_numeric_value=0,
            maximum_numeric_value=9999,
            numeric_value_type=int,
            entry_width=6,
        )
        folder_numbering_start_entry.grid(row=0, column=5, padx=5, pady=5, sticky="w")

        ttk.Label(batch_settings_frame, text="Dedup Threshold (0.0-1.0):").grid(row=0, column=6, padx=5, pady=5, sticky="w")
        self.dedup_similarity_threshold_variable = tk.StringVar(value="0.75")
        dedup_similarity_threshold_entry = self.create_batch_video_validated_number_entry(
            batch_settings_frame,
            self.dedup_similarity_threshold_variable,
            minimum_numeric_value=0.0,
            maximum_numeric_value=1.0,
            numeric_value_type=float,
            entry_width=5,
        )
        dedup_similarity_threshold_entry.grid(row=0, column=7, padx=5, pady=5, sticky="w")

        self.strip_backticks_enabled_variable = tk.BooleanVar(value=True)
        strip_backticks_toggle = self.create_batch_video_state_toggle(
            batch_settings_frame,
            "Strip ``` from input",
            self.strip_backticks_enabled_variable,
        )
        strip_backticks_toggle.grid(row=0, column=8, padx=10, pady=5, sticky="w")

        # Row 5: Progress
        batch_progress_frame = ttk.Frame(batch_video_main_frame)
        batch_progress_frame.grid(row=5, column=0, columnspan=2, pady=(5, 0), sticky="ew")
        batch_progress_frame.grid_columnconfigure(0, weight=1)

        self.batch_progress_variable = tk.DoubleVar()
        self.batch_progress_bar = ttk.Progressbar(batch_progress_frame, variable=self.batch_progress_variable, maximum=100)
        self.batch_progress_bar.grid(row=0, column=0, sticky="ew", padx=5)

        self.batch_status_label = ttk.Label(batch_progress_frame, text="Ready", foreground=BATCH_VIDEO_STATUS_FG_COLOR)
        self.batch_status_label.grid(row=1, column=0, sticky="w", padx=5)

    def configure_batch_video_grid_weights(self):
        self.batch_video_root_window.grid_columnconfigure(0, weight=1)
        self.batch_video_root_window.grid_rowconfigure(0, weight=1)
    #endregion

    #region LOG
    def log_batch_video_message(self, log_message):
        """Append a message to the log output and mirror it to stdout."""
        self.batch_processing_log_text.config(state=tk.NORMAL)
        self.batch_processing_log_text.insert(tk.END, log_message + "\n")
        self.batch_processing_log_text.see(tk.END)
        self.batch_processing_log_text.config(state=tk.DISABLED)
        print(log_message)

    def clear_batch_video_log(self):
        self.batch_processing_log_text.config(state=tk.NORMAL)
        self.batch_processing_log_text.delete("1.0", tk.END)
        self.batch_processing_log_text.config(state=tk.DISABLED)
    #endregion

    #region BROWSE
    def browse_project_folder(self):
        selected_project_folder = filedialog.askdirectory()
        if selected_project_folder:
            self.project_folder_variable.set(selected_project_folder)
    #endregion

    #region PREVIEW
    def preview_batch_prompt_parse(self):
        """Preview how the input text will be split into prompts, without calling the LLM."""
        batch_input_text = self.batch_prompt_input_text.get("1.0", tk.END).strip()
        if not batch_input_text:
            self.log_batch_video_message("No input text to parse.")
            return

        backticks_are_stripped = self.strip_backticks_enabled_variable.get()
        parsed_prompt_texts = parse_batch_video_prompt_blocks(batch_input_text, strip_backticks=backticks_are_stripped)
        dedup_similarity_threshold = self._read_float_input_value(
            self.dedup_similarity_threshold_variable,
            default_numeric_value=BATCH_VIDEO_DEFAULT_SIMILARITY_THRESHOLD,
            minimum_numeric_value=0.0,
            maximum_numeric_value=1.0,
        )
        self.clear_batch_video_log()
        if backticks_are_stripped:
            self.log_batch_video_message("Stripped ``` from input.")
        self.log_batch_video_message(f"Found {len(parsed_prompt_texts)} prompt(s) (dedup threshold: {dedup_similarity_threshold:.2f}):")
        self.log_batch_video_message("-" * 60)

        for prompt_preview_index, prompt_text in enumerate(parsed_prompt_texts, 1):
            prompt_preview_text = prompt_text[:150].replace("\n", " ")
            if len(prompt_text) > 150:
                prompt_preview_text += "..."
            self.log_batch_video_message(f"\n[{prompt_preview_index}] ({len(prompt_text)} chars)")
            self.log_batch_video_message(f"    {prompt_preview_text}")

        # Input self-deduplication preview
        unique_prompt_texts, removed_duplicate_entries = deduplicate_batch_video_input_prompts(
            parsed_prompt_texts,
            dedup_similarity_threshold,
        )
        if removed_duplicate_entries:
            self.log_batch_video_message("\n" + "-" * 60)
            self.log_batch_video_message(f"INPUT DEDUP: {len(removed_duplicate_entries)} duplicate(s) detected in input:")
            for duplicate_prompt_index, kept_prompt_index, prompt_similarity in removed_duplicate_entries:
                duplicate_preview_text = parsed_prompt_texts[duplicate_prompt_index][:80].replace("\n", " ")
                self.log_batch_video_message(
                    f"    Prompt #{duplicate_prompt_index + 1} is {prompt_similarity:.0%} similar to "
                    f"#{kept_prompt_index + 1}: {duplicate_preview_text}..."
                )

        # Project-wide deduplication preview
        project_folder_path = self.project_folder_variable.get().strip()
        existing_prompt_entries = []
        project_duplicate_entries = []
        if project_folder_path and os.path.isdir(project_folder_path):
            existing_prompt_entries = scan_existing_batch_video_prompts(project_folder_path)
            if existing_prompt_entries:
                self.log_batch_video_message(f"\nScanned {len(existing_prompt_entries)} existing prompt(s) in project folder.")
                for unique_prompt_index, unique_prompt_text in enumerate(unique_prompt_texts):
                    existing_duplicate_match = find_existing_batch_video_duplicate(
                        unique_prompt_text,
                        existing_prompt_entries,
                        dedup_similarity_threshold,
                    )
                    if existing_duplicate_match:
                        existing_folder_name, prompt_similarity = existing_duplicate_match
                        project_duplicate_entries.append((unique_prompt_index, existing_folder_name, prompt_similarity))
                        duplicate_preview_text = unique_prompt_text[:80].replace("\n", " ")
                        self.log_batch_video_message(
                            f"    Prompt \"{duplicate_preview_text}...\" is {prompt_similarity:.0%} similar to existing: {existing_folder_name}"
                        )

        self.log_batch_video_message("\n" + "-" * 60)
        final_new_prompt_count = len(unique_prompt_texts) - len(project_duplicate_entries)
        self.log_batch_video_message(
            f"Total: {len(parsed_prompt_texts)} input -> {len(unique_prompt_texts)} after input dedup -> "
            f"{final_new_prompt_count} new after project dedup."
        )
    #endregion

    #region PROCESS
    def start_batch_prompt_processing(self):
        if self.batch_video_processing_active:
            return

        project_folder_path = self.project_folder_variable.get().strip()
        if not project_folder_path:
            self.log_batch_video_message("ERROR: Please set a project folder first.")
            return
        if not os.path.isdir(project_folder_path):
            try:
                os.makedirs(project_folder_path, exist_ok=True)
                self.log_batch_video_message(f"Created project folder: {project_folder_path}")
            except Exception as project_folder_error:
                self.log_batch_video_message(f"ERROR: Cannot create project folder: {project_folder_error}")
                return

        batch_input_text = self.batch_prompt_input_text.get("1.0", tk.END).strip()
        if not batch_input_text:
            self.log_batch_video_message("ERROR: No input text to process.")
            return

        backticks_are_stripped = self.strip_backticks_enabled_variable.get()
        parsed_prompt_texts = parse_batch_video_prompt_blocks(batch_input_text, strip_backticks=backticks_are_stripped)
        if not parsed_prompt_texts:
            self.log_batch_video_message("ERROR: No prompts found in input text.")
            return

        llm_max_retries = self._read_integer_input_value(
            self.llm_max_retries_variable,
            default_numeric_value=3,
            minimum_numeric_value=1,
            maximum_numeric_value=10,
        )
        folder_prefix_text = self.folder_prefix_variable.get().strip()
        folder_numbering_start = self._read_integer_input_value(
            self.folder_numbering_start_variable,
            default_numeric_value=1,
            minimum_numeric_value=0,
            maximum_numeric_value=9999,
        )
        dedup_similarity_threshold = self._read_float_input_value(
            self.dedup_similarity_threshold_variable,
            default_numeric_value=BATCH_VIDEO_DEFAULT_SIMILARITY_THRESHOLD,
            minimum_numeric_value=0.0,
            maximum_numeric_value=1.0,
        )

        self.batch_video_processing_active = True
        self.batch_video_stop_requested = False
        self.stop_processing_button.config(state=tk.NORMAL)
        self.process_prompts_button.config(state=tk.DISABLED)
        self.batch_progress_variable.set(0)

        self.clear_batch_video_log()
        self.log_batch_video_message(f"Processing {len(parsed_prompt_texts)} prompt(s) into: {project_folder_path}")
        self.log_batch_video_message(f"Dedup similarity threshold: {dedup_similarity_threshold:.2f}")
        self.log_batch_video_message("=" * 60)

        # Input self-deduplication
        unique_prompt_texts, removed_duplicate_entries = deduplicate_batch_video_input_prompts(
            parsed_prompt_texts,
            dedup_similarity_threshold,
        )
        if removed_duplicate_entries:
            self.log_batch_video_message(f"\nINPUT DEDUP: Removed {len(removed_duplicate_entries)} duplicate(s) from input:")
            for duplicate_prompt_index, kept_prompt_index, prompt_similarity in removed_duplicate_entries:
                duplicate_preview_text = parsed_prompt_texts[duplicate_prompt_index][:80].replace("\n", " ")
                self.log_batch_video_message(
                    f"    #{duplicate_prompt_index + 1} is {prompt_similarity:.0%} similar to "
                    f"#{kept_prompt_index + 1}: {duplicate_preview_text}..."
                )
            self.log_batch_video_message(f"Continuing with {len(unique_prompt_texts)} unique prompt(s).")
        self.log_batch_video_message("=" * 60)

        self.batch_video_processing_thread = threading.Thread(
            target=self._run_batch_prompt_processing_thread,
            args=(
                unique_prompt_texts,
                project_folder_path,
                dedup_similarity_threshold,
                llm_max_retries,
                folder_prefix_text,
                folder_numbering_start,
            ),
            daemon=True,
        )
        self.batch_video_processing_thread.start()

    def _run_batch_prompt_processing_thread(
        self,
        prompt_text_list,
        project_folder_path,
        dedup_similarity_threshold,
        llm_max_retries,
        folder_prefix_text,
        folder_numbering_start,
    ):
        total_prompt_count = len(prompt_text_list)
        created_prompt_count = 0
        skipped_prompt_count = 0
        error_prompt_count = 0
        used_folder_names = set()

        # Scan existing project prompts for deduplication
        existing_prompt_entries = scan_existing_batch_video_prompts(project_folder_path)
        if existing_prompt_entries:
            self.batch_video_root_window.after(
                0,
                lambda existing_prompt_count=len(existing_prompt_entries): self.log_batch_video_message(
                    f"Loaded {existing_prompt_count} existing prompt(s) from project for dedup comparison."
                ),
            )

        # Collect existing folder names to avoid collisions
        if os.path.isdir(project_folder_path):
            for project_entry_name in os.listdir(project_folder_path):
                if os.path.isdir(os.path.join(project_folder_path, project_entry_name)):
                    used_folder_names.add(project_entry_name.lower())

        for prompt_list_index, prompt_text in enumerate(prompt_text_list):
            if self.batch_video_stop_requested:
                self.batch_video_root_window.after(0, lambda: self.log_batch_video_message("\n-- Processing stopped by user --"))
                break

            batch_prompt_number = folder_numbering_start + prompt_list_index
            prompt_preview_text = prompt_text[:100].replace("\n", " ")
            if len(prompt_text) > 100:
                prompt_preview_text += "..."

            self.batch_video_root_window.after(
                0,
                lambda prompt_number=batch_prompt_number, preview_text=prompt_preview_text:
                    self.log_batch_video_message(f"\n[{prompt_number}] Processing: {preview_text}"),
            )
            self.batch_video_root_window.after(
                0,
                lambda current_index=prompt_list_index, total_count=total_prompt_count:
                    self.batch_status_label.config(text=f"Processing {current_index + 1}/{total_count}..."),
            )

            # Check against existing project prompts
            existing_duplicate_match = find_existing_batch_video_duplicate(
                prompt_text,
                existing_prompt_entries,
                dedup_similarity_threshold,
            )
            if existing_duplicate_match:
                existing_folder_name, prompt_similarity = existing_duplicate_match
                self.batch_video_root_window.after(
                    0,
                    lambda folder_name=existing_folder_name, similarity_value=prompt_similarity:
                        self.log_batch_video_message(f"    SKIPPED (duplicate): {similarity_value:.0%} similar to existing: {folder_name}"),
                )
                skipped_prompt_count += 1
                batch_progress_percent = ((prompt_list_index + 1) / total_prompt_count) * 100
                self.batch_video_root_window.after(
                    0,
                    lambda progress_value=batch_progress_percent: self.batch_progress_variable.set(progress_value),
                )
                continue

            # Query LLM for title
            try:
                generated_title_text = query_batch_video_llm_title(prompt_text, max_tries=llm_max_retries)
                self.batch_video_root_window.after(
                    0,
                    lambda title_text=generated_title_text: self.log_batch_video_message(f"    LLM Title: \"{title_text}\""),
                )
            except Exception as llm_title_error:
                self.batch_video_root_window.after(
                    0,
                    lambda error_text=llm_title_error: self.log_batch_video_message(f"    LLM Error: {error_text}"),
                )
                # Fallback title from first words
                generated_title_text = " ".join(prompt_text.split()[:6])
                self.batch_video_root_window.after(
                    0,
                    lambda title_text=generated_title_text: self.log_batch_video_message(f"    Fallback Title: \"{title_text}\""),
                )

            # Build folder name
            filename_safe_title = sanitize_batch_video_folder_name(generated_title_text)
            if not filename_safe_title:
                filename_safe_title = f"untitled_{batch_prompt_number}"

            # Add numbering prefix
            folder_number_text = str(batch_prompt_number).zfill(3)
            filename_safe_prefix = sanitize_batch_video_folder_name(folder_prefix_text) if folder_prefix_text else ""
            if filename_safe_prefix:
                item_folder_name = f"{folder_number_text}_{filename_safe_prefix}_{filename_safe_title}"
            else:
                item_folder_name = f"{folder_number_text}_{filename_safe_title}"

            # Retry Naming: if folder name collides, re-ask LLM for a different name
            rename_attempt_count = 0
            while item_folder_name.lower() in used_folder_names and rename_attempt_count < llm_max_retries:
                rename_attempt_count += 1
                filename_safe_current_title = sanitize_batch_video_folder_name(generated_title_text).lower()
                conflicting_folder_names = [
                    used_folder_name
                    for used_folder_name in used_folder_names
                    if filename_safe_current_title in used_folder_name
                ]
                if not conflicting_folder_names:
                    conflicting_folder_names = [item_folder_name]
                self.batch_video_root_window.after(
                    0,
                    lambda title_text=generated_title_text, folder_name=item_folder_name, rename_index=rename_attempt_count:
                        self.log_batch_video_message(
                            f"    RENAME {rename_index}: \"{title_text}\" collides with existing \"{folder_name}\", re-asking LLM..."
                        ),
                )

                renamed_title_text = query_batch_video_llm_rename(
                    prompt_text,
                    generated_title_text,
                    conflicting_folder_names,
                    max_tries=2,
                )
                if renamed_title_text:
                    generated_title_text = renamed_title_text
                    filename_safe_title = sanitize_batch_video_folder_name(generated_title_text)
                    if not filename_safe_title:
                        filename_safe_title = f"untitled_{batch_prompt_number}"
                    if filename_safe_prefix:
                        item_folder_name = f"{folder_number_text}_{filename_safe_prefix}_{filename_safe_title}"
                    else:
                        item_folder_name = f"{folder_number_text}_{filename_safe_title}"
                    self.batch_video_root_window.after(
                        0,
                        lambda title_text=generated_title_text:
                            self.log_batch_video_message(f"    RENAME LLM suggested: \"{title_text}\""),
                    )
                else:
                    break

            # Final fallback: append counter suffix if LLM retries exhausted
            if item_folder_name.lower() in used_folder_names:
                base_item_folder_name = item_folder_name
                folder_suffix_counter = 2
                while item_folder_name.lower() in used_folder_names:
                    item_folder_name = f"{base_item_folder_name}_{folder_suffix_counter}"
                    folder_suffix_counter += 1
                self.batch_video_root_window.after(
                    0,
                    lambda folder_name=item_folder_name:
                        self.log_batch_video_message(f"    RENAME fallback (counter): {folder_name}"),
                )

            used_folder_names.add(item_folder_name.lower())

            self.batch_video_root_window.after(
                0,
                lambda folder_name=item_folder_name: self.log_batch_video_message(f"    Folder: {folder_name}"),
            )

            # Create the project structure
            try:
                created_item_path = create_batch_video_item(project_folder_path, item_folder_name, prompt_text)
                self.batch_video_root_window.after(
                    0,
                    lambda item_path=created_item_path: self.log_batch_video_message(f"    Created: {item_path}"),
                )
                created_prompt_count += 1
                # Add to existing prompts so subsequent prompts in this batch are checked
                existing_prompt_entries.append((item_folder_name, prompt_text))
            except Exception as create_item_error:
                self.batch_video_root_window.after(
                    0,
                    lambda error_text=create_item_error: self.log_batch_video_message(f"    ERROR creating folder: {error_text}"),
                )
                error_prompt_count += 1

            # Update progress
            batch_progress_percent = ((prompt_list_index + 1) / total_prompt_count) * 100
            self.batch_video_root_window.after(
                0,
                lambda progress_value=batch_progress_percent: self.batch_progress_variable.set(progress_value),
            )

        # Done
        self.batch_video_root_window.after(
            0,
            lambda: self._finish_batch_prompt_processing(
                created_prompt_count,
                skipped_prompt_count,
                error_prompt_count,
                total_prompt_count,
            ),
        )

    def _finish_batch_prompt_processing(self, created_prompt_count, skipped_prompt_count, error_prompt_count, total_prompt_count):
        self.batch_video_processing_active = False
        self.stop_processing_button.config(state=tk.DISABLED)
        self.process_prompts_button.config(state=tk.NORMAL)
        self.batch_progress_variable.set(100)

        self.log_batch_video_message("\n" + "=" * 60)
        self.log_batch_video_message(
            f"DONE - {created_prompt_count} created, {skipped_prompt_count} skipped (duplicates), "
            f"{error_prompt_count} errors out of {total_prompt_count} prompts."
        )

        if self.batch_video_stop_requested:
            self.batch_status_label.config(text="Stopped")
        else:
            self.batch_status_label.config(
                text=f"Done: {created_prompt_count} created, {skipped_prompt_count} skipped, {error_prompt_count} errors"
            )

    def request_batch_processing_stop(self):
        self.batch_video_stop_requested = True
        self.batch_status_label.config(text="Stopping...")
    #endregion

    #region HELPERS
    @staticmethod
    def create_batch_video_text_panel(parent_widget):
        """Create a dark input-style text widget with a project-styled vertical scrollbar."""
        batch_text_panel_frame = ttk.Frame(parent_widget)
        batch_text_panel_frame.grid_columnconfigure(0, weight=1)
        batch_text_panel_frame.grid_rowconfigure(0, weight=1)

        batch_text_widget = tk.Text(
            batch_text_panel_frame,
            wrap=tk.WORD,
            width=60,
            height=30,
            fg=BATCH_VIDEO_INPUT_FIELD_FG_COLOR,
            bg=BATCH_VIDEO_INPUT_FIELD_BG_COLOR,
            insertbackground=BATCH_VIDEO_INPUT_FIELD_FG_COLOR,
            selectbackground=BATCH_VIDEO_INPUT_SELECT_BG_COLOR,
            selectforeground=BATCH_VIDEO_INPUT_FIELD_FG_COLOR,
            font=("Consolas", 10),
        )
        batch_text_scrollbar = ttk.Scrollbar(
            batch_text_panel_frame,
            orient=tk.VERTICAL,
            command=batch_text_widget.yview,
        )
        batch_text_widget.configure(yscrollcommand=batch_text_scrollbar.set)
        batch_text_widget.grid(row=0, column=0, sticky="nsew")
        batch_text_scrollbar.grid(row=0, column=1, sticky="ns")
        return batch_text_panel_frame, batch_text_widget

    @staticmethod
    def create_batch_video_validated_number_entry(
        parent_widget,
        numeric_text_variable,
        minimum_numeric_value,
        maximum_numeric_value,
        numeric_value_type,
        entry_width=7,
    ):
        """Create a validated numeric input that commits on Return/focus-out and clamps out-of-range values."""
        def clamp_numeric_value(numeric_value):
            return min(max(numeric_value, minimum_numeric_value), maximum_numeric_value)

        try:
            initial_numeric_value = clamp_numeric_value(numeric_value_type(numeric_text_variable.get()))
        except (TypeError, ValueError, tk.TclError):
            initial_numeric_value = minimum_numeric_value

        last_valid_numeric_value = [initial_numeric_value]
        numeric_text_variable.set(f"{initial_numeric_value:g}")
        numeric_input_entry = ttk.Entry(parent_widget, textvariable=numeric_text_variable, width=entry_width)

        def sync_last_valid_numeric_value(*_trace_args):
            try:
                traced_numeric_value = numeric_value_type(str(numeric_text_variable.get()).strip())
            except (TypeError, ValueError, tk.TclError):
                return
            if minimum_numeric_value <= traced_numeric_value <= maximum_numeric_value:
                last_valid_numeric_value[0] = traced_numeric_value

        def commit_numeric_input(*_event_args):
            try:
                committed_numeric_value = numeric_value_type(str(numeric_text_variable.get()).strip())
            except (TypeError, ValueError, tk.TclError):
                numeric_text_variable.set(f"{last_valid_numeric_value[0]:g}")
                return
            committed_numeric_value = clamp_numeric_value(committed_numeric_value)
            last_valid_numeric_value[0] = committed_numeric_value
            numeric_text_variable.set(f"{committed_numeric_value:g}")

        numeric_text_variable.trace_add("write", sync_last_valid_numeric_value)
        numeric_input_entry.bind("<Return>", commit_numeric_input)
        numeric_input_entry.bind("<FocusOut>", commit_numeric_input)
        return numeric_input_entry

    @staticmethod
    def create_batch_video_state_toggle(parent_widget, toggle_label_text, toggle_boolean_variable):
        """Create a solid red/green toggle face whose color is trace-synchronized."""
        batch_video_toggle_widget = tk.Checkbutton(
            parent_widget,
            text=toggle_label_text,
            variable=toggle_boolean_variable,
            indicatoron=False,
            bg=BATCH_VIDEO_TOGGLE_OFF_BG_COLOR,
            fg=BATCH_VIDEO_TOGGLE_TEXT_COLOR,
            activebackground=BATCH_VIDEO_TOGGLE_OFF_BG_COLOR,
            activeforeground=BATCH_VIDEO_TOGGLE_TEXT_COLOR,
            selectcolor=BATCH_VIDEO_TOGGLE_ON_BG_COLOR,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=3,
            bd=1,
            relief=tk.RAISED,
            cursor="hand2",
        )

        def refresh_batch_video_toggle_face(*_trace_args):
            batch_video_toggle_is_on = bool(toggle_boolean_variable.get())
            batch_video_toggle_face_color = (
                BATCH_VIDEO_TOGGLE_ON_BG_COLOR if batch_video_toggle_is_on else BATCH_VIDEO_TOGGLE_OFF_BG_COLOR
            )
            batch_video_toggle_widget.configure(
                bg=batch_video_toggle_face_color,
                activebackground=batch_video_toggle_face_color,
            )

        toggle_boolean_variable.trace_add("write", refresh_batch_video_toggle_face)
        batch_video_toggle_widget.after_idle(refresh_batch_video_toggle_face)
        return batch_video_toggle_widget

    @staticmethod
    def _read_integer_input_value(integer_text_variable, default_numeric_value, minimum_numeric_value, maximum_numeric_value):
        try:
            integer_input_value = int(integer_text_variable.get())
        except (TypeError, ValueError, tk.TclError):
            return default_numeric_value
        return max(minimum_numeric_value, min(maximum_numeric_value, integer_input_value))

    @staticmethod
    def _read_float_input_value(float_text_variable, default_numeric_value, minimum_numeric_value, maximum_numeric_value):
        try:
            float_input_value = float(float_text_variable.get())
        except (TypeError, ValueError, tk.TclError):
            return default_numeric_value
        return max(minimum_numeric_value, min(maximum_numeric_value, float_input_value))
    #endregion
#endregion


#region ENTRY
def run_batch_video_prompts_app():
    batch_video_root_window = tk.Tk()
    BatchVideoPromptApp(batch_video_root_window)
    batch_video_root_window.mainloop()


if __name__ == "__main__":
    run_batch_video_prompts_app()
#endregion
