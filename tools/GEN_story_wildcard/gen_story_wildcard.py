"""
GEN Story Wildcard Generator

A GUI tool for generating randomized stories from wildcard sections organized in linear narrative order.
Each section contains a pool of wildcards that can be randomly selected to compose a complete story.

STORY STRUCTURE:
    Section 1: SYSTEM - System-level prompts/instructions for the LLM
    Section 2: SETTING - Story setting and world establishment
    Section 3: CHARACTERS - Character introductions and descriptions
    Section 4: INCITING INCIDENT - The event that starts the story
    Section 5: RISING ACTION - Building tension and complications
    Section 6: MIDPOINT - Major turning point or revelation
    Section 7: ESCALATION - Stakes increase, conflicts intensify
    Section 8: CLIMAX - The peak of the story, main confrontation
    Section 9: RESOLUTION - How the conflict is resolved
    Section 10: ENDING - Final outcome and conclusion
    Section 11: FINAL NOTES - Post-story instructions for the LLM

QUOTES: Separate wildcard pool for quotes/dialogue that can be interjected between story sections

FEATURES:
    - Easy paste-and-add interface for quick wildcard entry
    - Auto-deduplication within each section
    - Per-section settings: sample count (1-3) and skip chance (0-100%)
    - Quotes wildcards that can be interjected between story sections
    - Target word count with iterative generation
    - Random selection from each section to compose stories
    - JSON storage for persistence
    - Generate button to test complete story composition
    - Copy to clipboard functionality

VERSION:: 20261230
STATUS:: working
DESCRIPTIONSHORT:: Randomized story generator that composes narrative wildcard sections and interjected quote pools.
DESCRIPTIONLONG:: Dark-mode Tkinter wildcard editor for maintaining ordered story sections and quote pools, sampling configurable numbers of wildcards with per-section skip chances, iteratively generating stories toward a target word count, persisting data in JSON sidecar files, and copying generated stories to the clipboard.
NAMESHORT:: Story Wildcards
NAMELONG:: GEN Story Wildcard Generator
"""

#region IMPORT
import json
import os
import random
import tkinter as tk
from tkinter import ttk
#endregion


#region CONST
# Story sections in narrative order
STORY_WILDCARD_NARRATIVE_SECTIONS = [
    ("system", "SYSTEM", "System-level prompts and instructions for the LLM"),
    ("setting", "SETTING", "Story setting, world, time period, atmosphere"),
    ("characters", "CHARACTERS", "Character introductions and descriptions"),
    ("inciting_incident", "INCITING INCIDENT", "The event that starts the story"),
    ("rising_action", "RISING ACTION", "Building tension, complications, obstacles"),
    ("midpoint", "MIDPOINT", "Major turning point or revelation"),
    ("escalation", "ESCALATION", "Stakes increase, conflicts intensify"),
    ("climax", "CLIMAX", "Peak of the story, main confrontation"),
    ("resolution", "RESOLUTION", "How the conflict is resolved"),
    ("ending", "ENDING", "Final outcome and conclusion"),
    ("final_notes", "FINAL NOTES", "Post-story instructions and reminders for the LLM"),
]

# Quote sections - interjected between story sections
STORY_WILDCARD_QUOTE_SECTIONS = [
    ("quote_opening", "OPENING QUOTE", "Quote before the story begins"),
    ("quote_early", "EARLY QUOTE", "Quote after setting/characters"),
    ("quote_middle", "MIDDLE QUOTE", "Quote around midpoint"),
    ("quote_tension", "TENSION QUOTE", "Quote during escalation"),
    ("quote_climax", "CLIMAX QUOTE", "Quote during/after climax"),
    ("quote_closing", "CLOSING QUOTE", "Quote at the end"),
]

# Quote insertion points: after which story section index each quote may be inserted
STORY_WILDCARD_QUOTE_INSERT_AFTER_SECTION_INDEX = {
    "quote_opening": 0,
    "quote_early": 2,
    "quote_middle": 5,
    "quote_tension": 6,
    "quote_climax": 7,
    "quote_closing": 9,
}

# Default section settings
STORY_WILDCARD_DEFAULT_SECTION_SETTINGS = {
    "sample_count": 1,
    "skip_chance": 0,
}

# Dark-theme widget colors: inputs are pure black with light grey text;
# buttons use muted colors grouped by category.
STORY_WILDCARD_WINDOW_BG_COLOR = "#121212"
STORY_WILDCARD_INPUT_FIELD_BG_COLOR = "#000000"
STORY_WILDCARD_INPUT_FIELD_FG_COLOR = "#d3d3d3"
STORY_WILDCARD_INPUT_SELECT_BG_COLOR = "#3a5070"
STORY_WILDCARD_BUTTON_FG_COLOR = "#e8e8e8"
STORY_WILDCARD_BUTTON_CATEGORY_COLORS = {
    "transport": ("#3d5c42", "#4c7252", "#2e4732"),
    "analysis": ("#3a5070", "#486388", "#2c3e57"),
    "useredit": ("#57446e", "#6a5484", "#42344f"),
}
STORY_WILDCARD_TOGGLE_TEXT_COLOR = "#7cc4ff"
STORY_WILDCARD_TOGGLE_ON_BG_COLOR = "#2e7d42"
STORY_WILDCARD_TOGGLE_OFF_BG_COLOR = "#7a3232"
STORY_WILDCARD_STATIC_LABEL_FG_COLOR = "#b8b8b8"
STORY_WILDCARD_SCROLLBAR_SLIDER_COLOR = "#1e90ff"
STORY_WILDCARD_SCROLLBAR_SLIDER_ACTIVE_COLOR = "#4dabff"
STORY_WILDCARD_SCROLLBAR_TROUGH_COLOR = "#161616"
STORY_WILDCARD_SECTION_TITLE_FG_COLOR = "#1e90ff"
STORY_WILDCARD_QUOTE_TITLE_FG_COLOR = "#7cc4ff"
STORY_WILDCARD_SECTION_COUNT_FG_COLOR = "#b8b8b8"
STORY_WILDCARD_SECTION_DESCRIPTION_FG_COLOR = "#b8b8b8"
STORY_WILDCARD_STATUS_OK_FG_COLOR = "#80ff80"
STORY_WILDCARD_STATUS_ERROR_FG_COLOR = "#ff8080"
#endregion


#region UI
class StoryWildcardGenerator(tk.Tk):
    #region INIT
    def __init__(self):
        super().__init__()
        self.title("Story Wildcard Generator")
        self.geometry("1700x950")
        self.configure(bg=STORY_WILDCARD_WINDOW_BG_COLOR)

        # Data storage - story wildcards
        self.story_wildcards_data = {
            wildcard_section_key: []
            for wildcard_section_key, _wildcard_section_name, _wildcard_section_description in STORY_WILDCARD_NARRATIVE_SECTIONS
        }
        # Data storage - quote wildcards
        self.quote_wildcards_data = {
            wildcard_section_key: []
            for wildcard_section_key, _wildcard_section_name, _wildcard_section_description in STORY_WILDCARD_QUOTE_SECTIONS
        }
        # Section settings (sample_count, skip_chance)
        self.wildcard_section_settings = {}
        for wildcard_section_key, _wildcard_section_name, _wildcard_section_description in (
            STORY_WILDCARD_NARRATIVE_SECTIONS + STORY_WILDCARD_QUOTE_SECTIONS
        ):
            self.wildcard_section_settings[wildcard_section_key] = dict(STORY_WILDCARD_DEFAULT_SECTION_SETTINGS)

        story_wildcard_tool_directory = os.path.dirname(__file__)
        self.story_wildcards_data_file_path = os.path.join(story_wildcard_tool_directory, "gen_story_wildcard_data.json")
        self.quote_wildcards_data_file_path = os.path.join(story_wildcard_tool_directory, "gen_story_wildcard_quotes.json")
        self.wildcard_section_settings_file_path = os.path.join(story_wildcard_tool_directory, "gen_story_wildcard_settings.json")

        # UI references for each section
        self.wildcard_section_entry_widgets = {}
        self.wildcard_section_listbox_widgets = {}
        self.wildcard_section_count_label_widgets = {}
        self.wildcard_section_sample_count_variables = {}
        self.wildcard_section_skip_chance_variables = {}
        self.wildcard_status_clear_after_id = None

        # Load existing data
        self.load_wildcard_data()

        # Setup styles
        self.configure_wildcard_ui_styles()

        # Build UI
        self.build_wildcard_ui()

        # Apply loaded settings to numeric inputs
        self.apply_loaded_wildcard_settings()

        # Refresh all sections
        self.refresh_all_wildcard_sections()

    def configure_wildcard_ui_styles(self):
        """Configure ttk styles for the dark theme."""
        wildcard_ttk_style = ttk.Style(self)
        wildcard_ttk_style.theme_use("clam")

        wildcard_ttk_style.configure("TFrame", background=STORY_WILDCARD_WINDOW_BG_COLOR)
        wildcard_ttk_style.configure(
            "TLabel",
            background=STORY_WILDCARD_WINDOW_BG_COLOR,
            foreground=STORY_WILDCARD_STATIC_LABEL_FG_COLOR,
        )
        wildcard_ttk_style.configure(
            "TEntry",
            fieldbackground=STORY_WILDCARD_INPUT_FIELD_BG_COLOR,
            foreground=STORY_WILDCARD_INPUT_FIELD_FG_COLOR,
            insertcolor=STORY_WILDCARD_INPUT_FIELD_FG_COLOR,
        )
        wildcard_ttk_style.map(
            "TEntry",
            fieldbackground=[("disabled", "#222222")],
            foreground=[("disabled", "#666666")],
        )

        for button_category_name, button_category_colors in STORY_WILDCARD_BUTTON_CATEGORY_COLORS.items():
            normal_color, active_color, pressed_color = button_category_colors
            button_style_name = f"{button_category_name}.TButton"
            wildcard_ttk_style.configure(
                button_style_name,
                background=normal_color,
                foreground=STORY_WILDCARD_BUTTON_FG_COLOR,
                bordercolor="#222222",
                focusthickness=0,
                padding=(8, 3),
            )
            wildcard_ttk_style.map(
                button_style_name,
                background=[("pressed", pressed_color), ("active", active_color), ("disabled", "#333333")],
                foreground=[("disabled", "#777777")],
            )
        wildcard_ttk_style.configure("TButton", padding=(8, 3))

        # Scrollbars: dark trough, bright blue slider and arrows
        wildcard_ttk_style.configure(
            "TScrollbar",
            background=STORY_WILDCARD_SCROLLBAR_SLIDER_COLOR,
            troughcolor=STORY_WILDCARD_SCROLLBAR_TROUGH_COLOR,
            arrowcolor=STORY_WILDCARD_SCROLLBAR_SLIDER_COLOR,
            bordercolor=STORY_WILDCARD_SCROLLBAR_TROUGH_COLOR,
            darkcolor=STORY_WILDCARD_SCROLLBAR_SLIDER_COLOR,
            lightcolor=STORY_WILDCARD_SCROLLBAR_SLIDER_COLOR,
        )
        wildcard_ttk_style.map(
            "TScrollbar",
            background=[
                ("pressed", "#0f6fe0"),
                ("active", STORY_WILDCARD_SCROLLBAR_SLIDER_ACTIVE_COLOR),
                ("disabled", "#444444"),
            ],
            arrowcolor=[("disabled", "#444444")],
        )
    #endregion

    #region BUILD
    def build_wildcard_ui(self):
        """Build the main UI layout with all sections stacked vertically."""
        # Top control frame
        wildcard_control_frame = ttk.Frame(self)
        wildcard_control_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=10)

        # Title
        wildcard_title_label = ttk.Label(
            wildcard_control_frame,
            text="Story Wildcard Generator",
            font=("TkDefaultFont", 16, "bold"),
            foreground=STORY_WILDCARD_SECTION_TITLE_FG_COLOR,
        )
        wildcard_title_label.pack(side=tk.LEFT, padx=10)

        # Save/Load buttons
        save_wildcards_button = ttk.Button(
            wildcard_control_frame,
            text="Save All",
            style="transport.TButton",
            command=self.save_wildcard_data,
        )
        save_wildcards_button.pack(side=tk.RIGHT, padx=5)

        reload_wildcards_button = ttk.Button(
            wildcard_control_frame,
            text="Reload",
            style="transport.TButton",
            command=self.reload_wildcard_data,
        )
        reload_wildcards_button.pack(side=tk.RIGHT, padx=5)

        # Main content area - horizontal split
        wildcard_main_frame = ttk.Frame(self)
        wildcard_main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        # Left panel - All sections stacked vertically (scrollable)
        wildcard_sections_container = ttk.Frame(wildcard_main_frame)
        wildcard_sections_container.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 10))

        # Canvas for scrolling
        self.wildcard_sections_canvas = tk.Canvas(
            wildcard_sections_container,
            bg=STORY_WILDCARD_WINDOW_BG_COLOR,
            highlightthickness=0,
        )
        self.wildcard_sections_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        wildcard_sections_scrollbar = ttk.Scrollbar(
            wildcard_sections_container,
            orient=tk.VERTICAL,
            command=self.wildcard_sections_canvas.yview,
        )
        wildcard_sections_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.wildcard_sections_canvas.configure(yscrollcommand=wildcard_sections_scrollbar.set)

        # Frame inside canvas for sections
        self.wildcard_sections_frame = ttk.Frame(self.wildcard_sections_canvas)
        self.wildcard_sections_canvas_window = self.wildcard_sections_canvas.create_window(
            (0, 0),
            window=self.wildcard_sections_frame,
            anchor="nw",
        )

        # Story sections header
        story_sections_header_label = ttk.Label(
            self.wildcard_sections_frame,
            text="STORY SECTIONS",
            font=("TkDefaultFont", 12, "bold"),
            foreground=STORY_WILDCARD_SECTION_TITLE_FG_COLOR,
        )
        story_sections_header_label.pack(pady=(5, 10), anchor="w", padx=5)

        # Build each story section
        for narrative_section_index, narrative_section_definition in enumerate(STORY_WILDCARD_NARRATIVE_SECTIONS):
            wildcard_section_key, wildcard_section_name, wildcard_section_description = narrative_section_definition
            self.build_wildcard_section_row(
                wildcard_section_key,
                wildcard_section_name,
                wildcard_section_description,
                narrative_section_index,
                section_is_quote=False,
            )

        # Quotes sections header
        ttk.Separator(self.wildcard_sections_frame, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=15, padx=5)
        quote_sections_header_label = ttk.Label(
            self.wildcard_sections_frame,
            text="QUOTE SECTIONS (interjected between story)",
            font=("TkDefaultFont", 12, "bold"),
            foreground=STORY_WILDCARD_QUOTE_TITLE_FG_COLOR,
        )
        quote_sections_header_label.pack(pady=(5, 10), anchor="w", padx=5)

        # Build each quote section
        for quote_section_index, quote_section_definition in enumerate(STORY_WILDCARD_QUOTE_SECTIONS):
            wildcard_section_key, wildcard_section_name, wildcard_section_description = quote_section_definition
            self.build_wildcard_section_row(
                wildcard_section_key,
                wildcard_section_name,
                wildcard_section_description,
                quote_section_index,
                section_is_quote=True,
            )

        # Configure canvas scrolling
        self.wildcard_sections_frame.bind("<Configure>", self._on_wildcard_sections_frame_configure)
        self.wildcard_sections_canvas.bind("<Configure>", self._on_wildcard_sections_canvas_configure)

        # Bind mousewheel
        self.bind_all("<MouseWheel>", self._on_wildcard_sections_mousewheel)

        # Right panel - Generate area
        generation_right_panel = ttk.Frame(wildcard_main_frame, width=480)
        generation_right_panel.pack(side=tk.RIGHT, fill=tk.BOTH, padx=(10, 0))
        generation_right_panel.pack_propagate(False)

        generated_story_label = ttk.Label(
            generation_right_panel,
            text="Generated Story",
            font=("TkDefaultFont", 14, "bold"),
            foreground=STORY_WILDCARD_SECTION_TITLE_FG_COLOR,
        )
        generated_story_label.pack(pady=(0, 5))

        # Target word count frame
        generation_wordcount_frame = ttk.Frame(generation_right_panel)
        generation_wordcount_frame.pack(fill=tk.X, pady=5)

        ttk.Label(generation_wordcount_frame, text="Target Words:").pack(side=tk.LEFT, padx=5)
        self.target_word_count_variable = tk.StringVar(value="500")
        target_word_count_entry = self.create_wildcard_integer_entry(
            generation_wordcount_frame,
            self.target_word_count_variable,
            minimum_integer_value=1,
            maximum_integer_value=100000,
            entry_width=8,
        )
        target_word_count_entry.pack(side=tk.LEFT, padx=5)

        ttk.Label(generation_wordcount_frame, text="Tolerance +/-:").pack(side=tk.LEFT, padx=5)
        self.word_count_tolerance_variable = tk.StringVar(value="100")
        word_count_tolerance_entry = self.create_wildcard_integer_entry(
            generation_wordcount_frame,
            self.word_count_tolerance_variable,
            minimum_integer_value=0,
            maximum_integer_value=100000,
            entry_width=6,
        )
        word_count_tolerance_entry.pack(side=tk.LEFT, padx=5)

        ttk.Label(generation_wordcount_frame, text="Max Attempts:").pack(side=tk.LEFT, padx=5)
        self.maximum_generation_attempts_variable = tk.StringVar(value="50")
        maximum_generation_attempts_entry = self.create_wildcard_integer_entry(
            generation_wordcount_frame,
            self.maximum_generation_attempts_variable,
            minimum_integer_value=1,
            maximum_integer_value=1000,
            entry_width=5,
        )
        maximum_generation_attempts_entry.pack(side=tk.LEFT, padx=5)

        # Generate button
        generate_story_button = ttk.Button(
            generation_right_panel,
            text="GENERATE STORY",
            style="analysis.TButton",
            command=self.generate_story,
        )
        generate_story_button.pack(pady=10, fill=tk.X)

        # Options frame
        generation_options_frame = ttk.Frame(generation_right_panel)
        generation_options_frame.pack(fill=tk.X, pady=5)

        # Skip empty sections checkbox
        self.skip_empty_sections_variable = tk.BooleanVar(value=True)
        skip_empty_sections_toggle = self.create_wildcard_state_toggle(
            generation_options_frame,
            "Skip empty",
            self.skip_empty_sections_variable,
        )
        skip_empty_sections_toggle.pack(side=tk.LEFT, padx=5)

        # Include section labels checkbox
        self.include_section_labels_variable = tk.BooleanVar(value=False)
        include_section_labels_toggle = self.create_wildcard_state_toggle(
            generation_options_frame,
            "Include labels",
            self.include_section_labels_variable,
        )
        include_section_labels_toggle.pack(side=tk.LEFT, padx=5)

        # Include quotes checkbox
        self.include_quote_sections_variable = tk.BooleanVar(value=True)
        include_quote_sections_toggle = self.create_wildcard_state_toggle(
            generation_options_frame,
            "Include quotes",
            self.include_quote_sections_variable,
        )
        include_quote_sections_toggle.pack(side=tk.LEFT, padx=5)

        # Word count display
        self.generation_wordcount_label = ttk.Label(generation_right_panel, text="Words: 0 | Attempts: 0")
        self.generation_wordcount_label.pack(pady=5)

        # Generated output area
        generated_output_frame = ttk.Frame(generation_right_panel)
        generated_output_frame.pack(fill=tk.BOTH, expand=True, pady=5)
        self.generated_story_output_text = tk.Text(
            generated_output_frame,
            width=50,
            height=25,
            bg=STORY_WILDCARD_INPUT_FIELD_BG_COLOR,
            fg=STORY_WILDCARD_INPUT_FIELD_FG_COLOR,
            insertbackground=STORY_WILDCARD_INPUT_FIELD_FG_COLOR,
            selectbackground=STORY_WILDCARD_INPUT_SELECT_BG_COLOR,
            selectforeground=STORY_WILDCARD_INPUT_FIELD_FG_COLOR,
            wrap=tk.WORD,
        )
        generated_output_scrollbar = ttk.Scrollbar(
            generated_output_frame,
            orient=tk.VERTICAL,
            command=self.generated_story_output_text.yview,
        )
        self.generated_story_output_text.configure(yscrollcommand=generated_output_scrollbar.set)
        self.generated_story_output_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        generated_output_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # Copy button
        copy_generated_story_button = ttk.Button(
            generation_right_panel,
            text="Copy to Clipboard",
            style="transport.TButton",
            command=self.copy_generated_story_to_clipboard,
        )
        copy_generated_story_button.pack(pady=5)

        # Status bar
        self.wildcard_status_label = ttk.Label(self, text="", foreground=STORY_WILDCARD_STATUS_OK_FG_COLOR)
        self.wildcard_status_label.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=5)

    def build_wildcard_section_row(
        self,
        wildcard_section_key,
        wildcard_section_name,
        wildcard_section_description,
        wildcard_section_index,
        section_is_quote=False,
    ):
        """Build a single section row with entry, add button, wildcards list, and settings."""
        # Section container
        wildcard_section_frame = ttk.Frame(self.wildcard_sections_frame)
        wildcard_section_frame.pack(fill=tk.X, pady=3, padx=5)

        # Header row with section number and name
        wildcard_section_header_frame = ttk.Frame(wildcard_section_frame)
        wildcard_section_header_frame.pack(fill=tk.X)

        # Section number and name - different colors for story vs quote
        wildcard_section_title_color = (
            STORY_WILDCARD_QUOTE_TITLE_FG_COLOR if section_is_quote else STORY_WILDCARD_SECTION_TITLE_FG_COLOR
        )
        wildcard_section_prefix = "Q" if section_is_quote else ""
        wildcard_section_header_label = ttk.Label(
            wildcard_section_header_frame,
            text=f"{wildcard_section_prefix}{wildcard_section_index + 1}. {wildcard_section_name}",
            font=("TkDefaultFont", 10, "bold"),
            foreground=wildcard_section_title_color,
        )
        wildcard_section_header_label.pack(side=tk.LEFT)

        # Count label
        wildcard_section_count_label = ttk.Label(
            wildcard_section_header_frame,
            text="(0)",
            foreground=STORY_WILDCARD_SECTION_COUNT_FG_COLOR,
        )
        wildcard_section_count_label.pack(side=tk.LEFT, padx=5)
        self.wildcard_section_count_label_widgets[wildcard_section_key] = wildcard_section_count_label

        # Settings: Sample count and Skip chance
        wildcard_section_settings_frame = ttk.Frame(wildcard_section_header_frame)
        wildcard_section_settings_frame.pack(side=tk.RIGHT, padx=5)

        # Sample count input
        ttk.Label(wildcard_section_settings_frame, text="Sample:").pack(side=tk.LEFT)
        wildcard_sample_count_variable = tk.StringVar(value="1")
        wildcard_sample_count_entry = self.create_wildcard_integer_entry(
            wildcard_section_settings_frame,
            wildcard_sample_count_variable,
            minimum_integer_value=1,
            maximum_integer_value=5,
            entry_width=3,
        )
        wildcard_sample_count_entry.pack(side=tk.LEFT, padx=2)
        self.wildcard_section_sample_count_variables[wildcard_section_key] = wildcard_sample_count_variable

        # Skip chance input
        ttk.Label(wildcard_section_settings_frame, text="Skip%:").pack(side=tk.LEFT, padx=(10, 0))
        wildcard_skip_chance_variable = tk.StringVar(value="0")
        wildcard_skip_chance_entry = self.create_wildcard_integer_entry(
            wildcard_section_settings_frame,
            wildcard_skip_chance_variable,
            minimum_integer_value=0,
            maximum_integer_value=100,
            entry_width=4,
        )
        wildcard_skip_chance_entry.pack(side=tk.LEFT, padx=2)
        self.wildcard_section_skip_chance_variables[wildcard_section_key] = wildcard_skip_chance_variable

        # Description (shorter)
        wildcard_section_description_label = ttk.Label(
            wildcard_section_header_frame,
            text=wildcard_section_description,
            foreground=STORY_WILDCARD_SECTION_DESCRIPTION_FG_COLOR,
        )
        wildcard_section_description_label.pack(side=tk.LEFT, padx=10)

        # Content row - entry + add button + wildcards list
        wildcard_section_content_frame = ttk.Frame(wildcard_section_frame)
        wildcard_section_content_frame.pack(fill=tk.X, pady=2)

        # Entry text (multi-line for quick paste)
        wildcard_entry_frame = ttk.Frame(wildcard_section_content_frame)
        wildcard_entry_frame.pack(side=tk.LEFT, padx=(0, 5))
        wildcard_entry_widget = tk.Text(
            wildcard_entry_frame,
            width=35,
            height=2,
            bg=STORY_WILDCARD_INPUT_FIELD_BG_COLOR,
            fg=STORY_WILDCARD_INPUT_FIELD_FG_COLOR,
            insertbackground=STORY_WILDCARD_INPUT_FIELD_FG_COLOR,
            selectbackground=STORY_WILDCARD_INPUT_SELECT_BG_COLOR,
            selectforeground=STORY_WILDCARD_INPUT_FIELD_FG_COLOR,
            wrap=tk.WORD,
        )
        wildcard_entry_scrollbar = ttk.Scrollbar(
            wildcard_entry_frame,
            orient=tk.VERTICAL,
            command=wildcard_entry_widget.yview,
        )
        wildcard_entry_widget.configure(yscrollcommand=wildcard_entry_scrollbar.set)
        wildcard_entry_widget.pack(side=tk.LEFT, fill=tk.BOTH)
        wildcard_entry_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.wildcard_section_entry_widgets[wildcard_section_key] = wildcard_entry_widget

        # Bind Ctrl+Enter to add
        wildcard_entry_widget.bind(
            "<Control-Return>",
            lambda _event, bound_section_key=wildcard_section_key, bound_is_quote=section_is_quote:
                self.add_wildcard_to_section(bound_section_key, bound_is_quote),
        )

        # Add button
        add_wildcard_button = ttk.Button(
            wildcard_section_content_frame,
            text="ADD",
            style="useredit.TButton",
            width=5,
            command=lambda bound_section_key=wildcard_section_key, bound_is_quote=section_is_quote:
                self.add_wildcard_to_section(bound_section_key, bound_is_quote),
        )
        add_wildcard_button.pack(side=tk.LEFT, padx=3)

        # Wildcards listbox (compact)
        wildcard_list_frame = ttk.Frame(wildcard_section_content_frame)
        wildcard_list_frame.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=3)

        wildcard_listbox_widget = tk.Listbox(
            wildcard_list_frame,
            bg=STORY_WILDCARD_INPUT_FIELD_BG_COLOR,
            fg=STORY_WILDCARD_INPUT_FIELD_FG_COLOR,
            height=2,
            selectbackground=STORY_WILDCARD_INPUT_SELECT_BG_COLOR,
            selectforeground=STORY_WILDCARD_INPUT_FIELD_FG_COLOR,
            highlightthickness=0,
            relief=tk.FLAT,
            font=("TkDefaultFont", 9),
        )
        wildcard_list_scrollbar = ttk.Scrollbar(
            wildcard_list_frame,
            orient=tk.VERTICAL,
            command=wildcard_listbox_widget.yview,
        )
        wildcard_listbox_widget.configure(yscrollcommand=wildcard_list_scrollbar.set)
        wildcard_listbox_widget.pack(side=tk.LEFT, fill=tk.X, expand=True)
        wildcard_list_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.wildcard_section_listbox_widgets[wildcard_section_key] = wildcard_listbox_widget

        # Delete button
        delete_wildcard_button = ttk.Button(
            wildcard_section_content_frame,
            text="DEL",
            style="useredit.TButton",
            width=4,
            command=lambda bound_section_key=wildcard_section_key, bound_is_quote=section_is_quote:
                self.delete_wildcard_from_section(bound_section_key, bound_is_quote),
        )
        delete_wildcard_button.pack(side=tk.LEFT, padx=3)

        # Separator
        ttk.Separator(wildcard_section_frame, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=3)
    #endregion

    #region SCROLL
    def _on_wildcard_sections_frame_configure(self, _configure_event):
        """Update scroll region when sections frame changes."""
        self.wildcard_sections_canvas.configure(scrollregion=self.wildcard_sections_canvas.bbox("all"))

    def _on_wildcard_sections_canvas_configure(self, canvas_configure_event):
        """Update canvas window width when canvas is resized."""
        self.wildcard_sections_canvas.itemconfig(self.wildcard_sections_canvas_window, width=canvas_configure_event.width)

    def _on_wildcard_sections_mousewheel(self, mousewheel_event):
        """Handle mousewheel scrolling."""
        # Don't scroll if focus is in a text widget
        if mousewheel_event.widget.winfo_class() == "Text":
            return
        self.wildcard_sections_canvas.yview_scroll(int(-1 * (mousewheel_event.delta / 120)), "units")
    #endregion

    #region DATA
    def refresh_all_wildcard_sections(self):
        """Refresh all section displays."""
        for wildcard_section_key, _wildcard_section_name, _wildcard_section_description in STORY_WILDCARD_NARRATIVE_SECTIONS:
            self.refresh_wildcard_section(wildcard_section_key, section_is_quote=False)
        for wildcard_section_key, _wildcard_section_name, _wildcard_section_description in STORY_WILDCARD_QUOTE_SECTIONS:
            self.refresh_wildcard_section(wildcard_section_key, section_is_quote=True)

    def refresh_wildcard_section(self, wildcard_section_key, section_is_quote=False):
        """Refresh a single section's listbox and count."""
        wildcard_listbox_widget = self.wildcard_section_listbox_widgets.get(wildcard_section_key)
        wildcard_section_count_label = self.wildcard_section_count_label_widgets.get(wildcard_section_key)

        if not wildcard_listbox_widget:
            return

        # Clear and repopulate listbox
        wildcard_listbox_widget.delete(0, tk.END)
        wildcard_data_source = self.quote_wildcards_data if section_is_quote else self.story_wildcards_data
        wildcard_text_items = wildcard_data_source.get(wildcard_section_key, [])

        for wildcard_text_item in wildcard_text_items:
            # Truncate for display
            wildcard_display_text = wildcard_text_item[:60] + "..." if len(wildcard_text_item) > 60 else wildcard_text_item
            wildcard_display_text = wildcard_display_text.replace("\n", " ")
            wildcard_listbox_widget.insert(tk.END, wildcard_display_text)

        # Update count
        if wildcard_section_count_label:
            wildcard_section_count_label.config(text=f"({len(wildcard_text_items)})")

    def add_wildcard_to_section(self, wildcard_section_key, section_is_quote=False):
        """Add a wildcard to a specific section."""
        wildcard_entry_widget = self.wildcard_section_entry_widgets.get(wildcard_section_key)
        if not wildcard_entry_widget:
            return

        wildcard_text_value = wildcard_entry_widget.get("1.0", tk.END).strip()
        if not wildcard_text_value:
            self.show_wildcard_status("No text to add", status_is_error=True)
            return

        # Get correct data source
        wildcard_data_source = self.quote_wildcards_data if section_is_quote else self.story_wildcards_data

        # Check for duplicates
        current_wildcard_text_items = wildcard_data_source.get(wildcard_section_key, [])
        if wildcard_text_value in current_wildcard_text_items:
            self.show_wildcard_status(f"Duplicate in {wildcard_section_key.upper()}", status_is_error=True)
            return

        # Add to data
        current_wildcard_text_items.append(wildcard_text_value)
        wildcard_data_source[wildcard_section_key] = current_wildcard_text_items

        # Clear entry
        wildcard_entry_widget.delete("1.0", tk.END)

        # Save and refresh
        self.save_wildcard_data()
        self.refresh_wildcard_section(wildcard_section_key, section_is_quote)
        self.show_wildcard_status(f"Added to {wildcard_section_key.upper()}")

    def delete_wildcard_from_section(self, wildcard_section_key, section_is_quote=False):
        """Delete selected wildcard from a section."""
        wildcard_listbox_widget = self.wildcard_section_listbox_widgets.get(wildcard_section_key)
        if not wildcard_listbox_widget:
            return

        selected_wildcard_indices = wildcard_listbox_widget.curselection()
        if not selected_wildcard_indices:
            self.show_wildcard_status("No item selected", status_is_error=True)
            return

        selected_wildcard_index = selected_wildcard_indices[0]
        wildcard_data_source = self.quote_wildcards_data if section_is_quote else self.story_wildcards_data
        wildcard_text_items = wildcard_data_source.get(wildcard_section_key, [])

        if 0 <= selected_wildcard_index < len(wildcard_text_items):
            wildcard_text_items.pop(selected_wildcard_index)
            wildcard_data_source[wildcard_section_key] = wildcard_text_items
            self.save_wildcard_data()
            self.refresh_wildcard_section(wildcard_section_key, section_is_quote)
            self.show_wildcard_status(f"Deleted from {wildcard_section_key.upper()}")

    def count_generated_story_words(self, generated_story_text):
        """Count words in generated story text."""
        return len(generated_story_text.split())

    def get_wildcard_section_setting(self, wildcard_section_key, wildcard_setting_name):
        """Get a section setting value from its validated numeric input variable."""
        if wildcard_setting_name == "sample_count":
            wildcard_setting_variable = self.wildcard_section_sample_count_variables.get(wildcard_section_key)
            try:
                return max(1, min(5, int(wildcard_setting_variable.get()))) if wildcard_setting_variable else 1
            except (TypeError, ValueError, tk.TclError):
                return 1
        if wildcard_setting_name == "skip_chance":
            wildcard_setting_variable = self.wildcard_section_skip_chance_variables.get(wildcard_section_key)
            try:
                return max(0, min(100, int(wildcard_setting_variable.get()))) if wildcard_setting_variable else 0
            except (TypeError, ValueError, tk.TclError):
                return 0
        return 0

    def sample_wildcards_from_section(self, wildcard_section_key, section_is_quote=False):
        """Sample wildcards from a section based on settings."""
        wildcard_data_source = self.quote_wildcards_data if section_is_quote else self.story_wildcards_data
        wildcard_text_items = wildcard_data_source.get(wildcard_section_key, [])

        if not wildcard_text_items:
            return []

        # Check skip chance
        wildcard_skip_chance = self.get_wildcard_section_setting(wildcard_section_key, "skip_chance")
        if random.randint(1, 100) <= wildcard_skip_chance:
            return []

        # Get sample count
        wildcard_sample_count = self.get_wildcard_section_setting(wildcard_section_key, "sample_count")
        wildcard_sample_count = min(wildcard_sample_count, len(wildcard_text_items))

        # Sample without replacement
        return random.sample(wildcard_text_items, wildcard_sample_count)
    #endregion

    #region GENERATE
    def generate_single_story_attempt(self):
        """Generate a single story attempt, returns (text, word_count)."""
        generated_story_parts = []
        quotes_are_included = self.include_quote_sections_variable.get()

        for narrative_section_index, narrative_section_definition in enumerate(STORY_WILDCARD_NARRATIVE_SECTIONS):
            wildcard_section_key, wildcard_section_name, _wildcard_section_description = narrative_section_definition

            # Sample from story section
            sampled_wildcard_texts = self.sample_wildcards_from_section(wildcard_section_key, section_is_quote=False)

            if not sampled_wildcard_texts:
                if not self.skip_empty_sections_variable.get() and self.include_section_labels_variable.get():
                    generated_story_parts.append(f"[{wildcard_section_name}]\n(empty)")
                # Still check for quote insertion even if story section is empty/skipped
            else:
                for sampled_wildcard_text in sampled_wildcard_texts:
                    if self.include_section_labels_variable.get():
                        generated_story_parts.append(f"[{wildcard_section_name}]\n{sampled_wildcard_text}")
                    else:
                        generated_story_parts.append(sampled_wildcard_text)

            # Check if we should insert a quote after this section
            if quotes_are_included:
                for quote_section_key, quote_insert_after_index in STORY_WILDCARD_QUOTE_INSERT_AFTER_SECTION_INDEX.items():
                    if quote_insert_after_index == narrative_section_index:
                        sampled_quote_texts = self.sample_wildcards_from_section(quote_section_key, section_is_quote=True)
                        for sampled_quote_text in sampled_quote_texts:
                            if self.include_section_labels_variable.get():
                                quote_section_display_name = quote_section_key.upper().replace("_", " ")
                                generated_story_parts.append(f"[{quote_section_display_name}]\n{sampled_quote_text}")
                            else:
                                generated_story_parts.append(sampled_quote_text)

        # Join with double newlines
        generated_story_text = "\n\n".join(generated_story_parts)
        generated_story_word_count = self.count_generated_story_words(generated_story_text)

        return generated_story_text, generated_story_word_count

    def generate_story(self):
        """Generate a random story with iterative word count targeting."""
        self.generated_story_output_text.delete("1.0", tk.END)

        # Get target settings
        try:
            target_word_count = max(1, min(100000, int(self.target_word_count_variable.get())))
        except (TypeError, ValueError, tk.TclError):
            target_word_count = 500

        try:
            word_count_tolerance = max(0, min(100000, int(self.word_count_tolerance_variable.get())))
        except (TypeError, ValueError, tk.TclError):
            word_count_tolerance = 100

        try:
            maximum_generation_attempts = max(1, min(1000, int(self.maximum_generation_attempts_variable.get())))
        except (TypeError, ValueError, tk.TclError):
            maximum_generation_attempts = 50

        minimum_target_word_count = max(0, target_word_count - word_count_tolerance)
        maximum_target_word_count = target_word_count + word_count_tolerance

        best_generated_story_text = ""
        best_generated_story_word_count = 0
        best_story_target_difference = float("inf")

        for generation_attempt_index in range(1, maximum_generation_attempts + 1):
            generated_story_text, generated_story_word_count = self.generate_single_story_attempt()

            # Check if within target range
            if minimum_target_word_count <= generated_story_word_count <= maximum_target_word_count:
                self.generated_story_output_text.insert("1.0", generated_story_text)
                self.generation_wordcount_label.config(
                    text=f"Words: {generated_story_word_count} | Attempts: {generation_attempt_index}"
                )
                self.show_wildcard_status(f"Generated story: {generated_story_word_count} words (target: {target_word_count})")
                return

            # Track best attempt
            generation_target_difference = abs(generated_story_word_count - target_word_count)
            if generation_target_difference < best_story_target_difference:
                best_story_target_difference = generation_target_difference
                best_generated_story_text = generated_story_text
                best_generated_story_word_count = generated_story_word_count

        # Use best attempt if no perfect match found
        self.generated_story_output_text.insert("1.0", best_generated_story_text)
        self.generation_wordcount_label.config(
            text=f"Words: {best_generated_story_word_count} | Attempts: {maximum_generation_attempts} (best)"
        )
        self.show_wildcard_status(
            f"Best match: {best_generated_story_word_count} words (target: {target_word_count})",
            status_is_error=True,
        )

    def copy_generated_story_to_clipboard(self):
        """Copy the generated story to clipboard."""
        generated_story_text = self.generated_story_output_text.get("1.0", tk.END).strip()
        if not generated_story_text:
            self.show_wildcard_status("Nothing to copy", status_is_error=True)
            return

        self.clipboard_clear()
        self.clipboard_append(generated_story_text)
        self.show_wildcard_status("Copied to clipboard")
    #endregion

    #region FILEIO
    def save_wildcard_data(self):
        """Save all data to JSON files."""
        try:
            # Save story wildcards
            with open(self.story_wildcards_data_file_path, "w", encoding="utf-8") as story_wildcards_file:
                json.dump(self.story_wildcards_data, story_wildcards_file, indent=2, ensure_ascii=False)

            # Save quote wildcards
            with open(self.quote_wildcards_data_file_path, "w", encoding="utf-8") as quote_wildcards_file:
                json.dump(self.quote_wildcards_data, quote_wildcards_file, indent=2, ensure_ascii=False)

            # Save section settings from numeric input variables
            wildcard_settings_to_save = {}
            for wildcard_section_key in list(self.wildcard_section_sample_count_variables.keys()):
                wildcard_settings_to_save[wildcard_section_key] = {
                    "sample_count": self.get_wildcard_section_setting(wildcard_section_key, "sample_count"),
                    "skip_chance": self.get_wildcard_section_setting(wildcard_section_key, "skip_chance"),
                }
            with open(self.wildcard_section_settings_file_path, "w", encoding="utf-8") as wildcard_settings_file:
                json.dump(wildcard_settings_to_save, wildcard_settings_file, indent=2, ensure_ascii=False)

            self.show_wildcard_status("All data saved")
        except Exception as save_error:
            self.show_wildcard_status(f"Error saving: {str(save_error)}", status_is_error=True)

    def load_wildcard_data(self):
        """Load all data from JSON files."""
        # Load story wildcards
        if os.path.exists(self.story_wildcards_data_file_path):
            try:
                with open(self.story_wildcards_data_file_path, "r", encoding="utf-8") as story_wildcards_file:
                    loaded_story_wildcards = json.load(story_wildcards_file)
                    for wildcard_section_key in self.story_wildcards_data:
                        if wildcard_section_key in loaded_story_wildcards:
                            self.story_wildcards_data[wildcard_section_key] = loaded_story_wildcards[wildcard_section_key]
            except Exception as load_error:
                print(f"Error loading story data: {load_error}")

        # Load quote wildcards
        if os.path.exists(self.quote_wildcards_data_file_path):
            try:
                with open(self.quote_wildcards_data_file_path, "r", encoding="utf-8") as quote_wildcards_file:
                    loaded_quote_wildcards = json.load(quote_wildcards_file)
                    for wildcard_section_key in self.quote_wildcards_data:
                        if wildcard_section_key in loaded_quote_wildcards:
                            self.quote_wildcards_data[wildcard_section_key] = loaded_quote_wildcards[wildcard_section_key]
            except Exception as load_error:
                print(f"Error loading quotes data: {load_error}")

        # Load section settings
        if os.path.exists(self.wildcard_section_settings_file_path):
            try:
                with open(self.wildcard_section_settings_file_path, "r", encoding="utf-8") as wildcard_settings_file:
                    loaded_wildcard_settings = json.load(wildcard_settings_file)
                    for wildcard_section_key, wildcard_section_setting_values in loaded_wildcard_settings.items():
                        self.wildcard_section_settings[wildcard_section_key] = wildcard_section_setting_values
            except Exception as load_error:
                print(f"Error loading settings: {load_error}")

    def apply_loaded_wildcard_settings(self):
        """Apply loaded settings to numeric inputs after UI is built."""
        for wildcard_section_key, wildcard_section_setting_values in self.wildcard_section_settings.items():
            if wildcard_section_key in self.wildcard_section_sample_count_variables:
                self.wildcard_section_sample_count_variables[wildcard_section_key].set(
                    str(wildcard_section_setting_values.get("sample_count", 1))
                )
            if wildcard_section_key in self.wildcard_section_skip_chance_variables:
                self.wildcard_section_skip_chance_variables[wildcard_section_key].set(
                    str(wildcard_section_setting_values.get("skip_chance", 0))
                )

    def reload_wildcard_data(self):
        """Reload data from files and refresh display."""
        self.load_wildcard_data()
        self.apply_loaded_wildcard_settings()
        self.refresh_all_wildcard_sections()
        self.show_wildcard_status("Data reloaded")
    #endregion

    #region HELPERS
    @staticmethod
    def create_wildcard_integer_entry(
        parent_widget,
        integer_text_variable,
        minimum_integer_value,
        maximum_integer_value,
        entry_width=7,
    ):
        """Create a validated integer input that commits on Return/focus-out and clamps out-of-range values."""
        def clamp_integer_value(integer_value):
            return min(max(integer_value, minimum_integer_value), maximum_integer_value)

        try:
            initial_integer_value = clamp_integer_value(int(integer_text_variable.get()))
        except (TypeError, ValueError, tk.TclError):
            initial_integer_value = minimum_integer_value

        last_valid_integer_value = [initial_integer_value]
        integer_text_variable.set(str(initial_integer_value))
        integer_input_entry = ttk.Entry(parent_widget, textvariable=integer_text_variable, width=entry_width)

        def sync_last_valid_integer_value(*_trace_args):
            try:
                traced_integer_value = int(str(integer_text_variable.get()).strip())
            except (TypeError, ValueError, tk.TclError):
                return
            if minimum_integer_value <= traced_integer_value <= maximum_integer_value:
                last_valid_integer_value[0] = traced_integer_value

        def commit_integer_input(*_event_args):
            try:
                committed_integer_value = int(str(integer_text_variable.get()).strip())
            except (TypeError, ValueError, tk.TclError):
                integer_text_variable.set(str(last_valid_integer_value[0]))
                return
            committed_integer_value = clamp_integer_value(committed_integer_value)
            last_valid_integer_value[0] = committed_integer_value
            integer_text_variable.set(str(committed_integer_value))

        integer_text_variable.trace_add("write", sync_last_valid_integer_value)
        integer_input_entry.bind("<Return>", commit_integer_input)
        integer_input_entry.bind("<FocusOut>", commit_integer_input)
        return integer_input_entry

    @staticmethod
    def create_wildcard_state_toggle(parent_widget, toggle_label_text, toggle_boolean_variable):
        """Create a solid red/green toggle face whose color is trace-synchronized."""
        wildcard_toggle_widget = tk.Checkbutton(
            parent_widget,
            text=toggle_label_text,
            variable=toggle_boolean_variable,
            indicatoron=False,
            bg=STORY_WILDCARD_TOGGLE_OFF_BG_COLOR,
            fg=STORY_WILDCARD_TOGGLE_TEXT_COLOR,
            activebackground=STORY_WILDCARD_TOGGLE_OFF_BG_COLOR,
            activeforeground=STORY_WILDCARD_TOGGLE_TEXT_COLOR,
            selectcolor=STORY_WILDCARD_TOGGLE_ON_BG_COLOR,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=3,
            bd=1,
            relief=tk.RAISED,
            cursor="hand2",
        )

        def refresh_wildcard_toggle_face(*_trace_args):
            wildcard_toggle_is_on = bool(toggle_boolean_variable.get())
            wildcard_toggle_face_color = (
                STORY_WILDCARD_TOGGLE_ON_BG_COLOR if wildcard_toggle_is_on else STORY_WILDCARD_TOGGLE_OFF_BG_COLOR
            )
            wildcard_toggle_widget.configure(
                bg=wildcard_toggle_face_color,
                activebackground=wildcard_toggle_face_color,
            )

        toggle_boolean_variable.trace_add("write", refresh_wildcard_toggle_face)
        wildcard_toggle_widget.after_idle(refresh_wildcard_toggle_face)
        return wildcard_toggle_widget

    def show_wildcard_status(self, wildcard_status_message, status_is_error=False):
        """Show a status message on-screen and mirror it to stdout."""
        print(wildcard_status_message)
        wildcard_status_color = (
            STORY_WILDCARD_STATUS_ERROR_FG_COLOR if status_is_error else STORY_WILDCARD_STATUS_OK_FG_COLOR
        )
        self.wildcard_status_label.config(text=wildcard_status_message, foreground=wildcard_status_color)
        if self.wildcard_status_clear_after_id is not None:
            self.after_cancel(self.wildcard_status_clear_after_id)
        self.wildcard_status_clear_after_id = self.after(
            3000,
            lambda: self.wildcard_status_label.config(text=""),
        )
    #endregion
#endregion


#region ENTRY
def run_story_wildcard_generator():
    story_wildcard_application = StoryWildcardGenerator()
    story_wildcard_application.mainloop()


if __name__ == "__main__":
    run_story_wildcard_generator()
#endregion
