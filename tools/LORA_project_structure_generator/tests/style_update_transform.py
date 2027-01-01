"""
One-shot style transformation for lora_project_structure_generator.py (2027-01-01).

Kept as provenance: documents the exact identifier renames applied during the
code-style update, replaces the frontmatter, inserts dark-UI color constants,
and swaps the entire GUI tail (everything from the GUI APPLICATION divider to
EOF) for the rewritten thread-safe dark-UI implementation.

Not part of the test suite - run once manually, then verify with pytest and
tests/verify_lora_project_structure_generator.py.
"""

import re
from pathlib import Path


LORA_STRUCTURE_TOOL_DIRECTORY = Path(__file__).resolve().parents[1]
LORA_STRUCTURE_MODULE_PATH = LORA_STRUCTURE_TOOL_DIRECTORY / "lora_project_structure_generator.py"

CONTEXTUAL_IDENTIFIER_RENAMES = {
    # constants
    "LORA_EXTENSIONS": "LORA_PROJECT_STRUCTURE_MODEL_EXTENSIONS",
    "INFO_EXTENSION": "LORA_PROJECT_STRUCTURE_INFO_EXTENSION",
    "DOWNLOAD_DELAY": "LORA_PROJECT_STRUCTURE_DOWNLOAD_DELAY_SECONDS",
    "MAX_IMAGES_PER_LORA": "LORA_PROJECT_STRUCTURE_MAX_IMAGES_PER_LORA",
    "IMAGE_EXTENSIONS": "LORA_PROJECT_STRUCTURE_IMAGE_EXTENSIONS",
    "VIDEO_EXTENSIONS": "LORA_PROJECT_STRUCTURE_VIDEO_EXTENSIONS",
    "SETTINGS_FILE": "LORA_PROJECT_STRUCTURE_SETTINGS_FILE_PATH",
    "MAX_SAVED_OPERATIONS": "LORA_PROJECT_STRUCTURE_MAX_SAVED_OPERATIONS",
    "WAN22_DEFAULT_STRENGTH": "LORA_PROJECT_STRUCTURE_WAN22_DEFAULT_STRENGTH",
    "SD_PARSERS_AVAILABLE": "LORA_PROJECT_STRUCTURE_SD_PARSERS_AVAILABLE",
    # settings helpers
    "load_settings": "load_lora_structure_settings",
    "save_settings": "save_lora_structure_settings",
    "add_saved_operation": "add_lora_structure_saved_operation",
    # wan2.2 variant detection
    "is_high_variant": "is_lora_structure_high_variant",
    "is_low_variant": "is_lora_structure_low_variant",
    "normalize_separators": "normalize_lora_structure_separators",
    "remove_variant_keywords": "remove_lora_structure_variant_keywords",
    "sanitize_folder_name": "sanitize_lora_structure_folder_name",
    # cover + input media
    "create_cover_image": "create_lora_structure_cover_image",
    "extract_video_frame": "extract_lora_structure_video_frame",
    "find_preview_files": "find_lora_structure_preview_files",
    "extract_input_images": "extract_lora_structure_input_images",
    # download helpers
    "get_extension_from_url": "get_lora_structure_extension_from_url",
    "get_extension_from_content_type": "get_lora_structure_extension_from_content_type",
    "is_valid_media_header": "identify_lora_structure_media_extension",
    "download_media": "download_lora_structure_media",
    # prompt extraction
    "extract_embedded_prompt": "extract_lora_structure_embedded_prompt",
    "extract_prompt_from_media": "extract_lora_structure_prompt_from_media",
    "extract_prompt_from_image": "extract_lora_structure_prompt_from_image",
    "parse_parameters_string": "parse_lora_structure_parameters_string",
    # project generation
    "find_lora_files": "find_lora_structure_model_files",
    "extract_wan22_info": "extract_lora_structure_wan22_info",
    "find_wan22_lora_pairs": "find_lora_structure_wan22_pairs",
    "create_wan22_project_structure": "create_lora_structure_wan22_project",
    "process_wan22_lora_folder": "process_lora_structure_wan22_folder",
    "load_info_file": "load_lora_structure_info_file",
    "ensure_lora_tag_in_prompt": "ensure_lora_structure_tag_in_prompt",
    "create_project_structure": "create_lora_structure_project",
    "process_lora_folder": "process_lora_structure_folder",
}

TEST_FILE_RENAMES = {
    "ensure_lora_tag_in_prompt": "ensure_lora_structure_tag_in_prompt",
    "find_lora_files": "find_lora_structure_model_files",
    "load_info_file": "load_lora_structure_info_file",
    "extract_prompt_from_image": "extract_lora_structure_prompt_from_image",
    "parse_parameters_string": "parse_lora_structure_parameters_string",
}

NEW_FRONTMATTER = """STATUS:: working
VERSION:: 20270101
DESCRIPTIONSHORT:: Generate project folder structures from LoRA civitai info files with image download and prompt extraction.
DESCRIPTIONLONG:: Tkinter desktop utility that scans input folders for LoRA model files, detects Wan2.2 HIGH/LOW pairs, creates matching project folders, copies civitai info metadata, downloads example images with polite delays, extracts prompts from info metadata or embedded media metadata, injects LoRA tags, saves clean per-prompt markdown files, creates cover images, extracts I2V input frames, and remembers reusable operation settings.
NAMESHORT:: Structure Generator
NAMELONG:: LORA Project Structure Generator"""

DARK_UI_COLOR_CONSTANTS = '''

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
'''

NEW_GUI_TAIL = r'''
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
'''


def apply_identifier_renames(source_text, rename_mapping):
    renamed_source_text = source_text
    rename_counts = {}
    for old_identifier, new_identifier in rename_mapping.items():
        identifier_pattern = re.compile(r'\b' + re.escape(old_identifier) + r'\b')
        renamed_source_text, replacement_count = identifier_pattern.subn(new_identifier, renamed_source_text)
        rename_counts[old_identifier] = replacement_count
    return renamed_source_text, rename_counts


def main():
    original_source_text = LORA_STRUCTURE_MODULE_PATH.read_text(encoding='utf-8')

    # Truncate the GUI tail: everything from the GUI APPLICATION divider to EOF
    gui_divider_marker = "# GUI APPLICATION"
    gui_marker_index = original_source_text.index(gui_divider_marker)
    gui_section_start_index = original_source_text.rindex("#//", 0, gui_marker_index)
    backend_source_text = original_source_text[:gui_section_start_index]

    # Apply contextual renames to the backend portion
    backend_source_text, rename_counts = apply_identifier_renames(backend_source_text, CONTEXTUAL_IDENTIFIER_RENAMES)
    zero_count_renames = [old_name for old_name, count in rename_counts.items() if count == 0]
    if zero_count_renames:
        raise RuntimeError(f"renames matched nothing: {zero_count_renames}")

    # Replace the frontmatter version line
    if "VERSION: 20251007" not in backend_source_text:
        raise RuntimeError("frontmatter version anchor not found")
    backend_source_text = backend_source_text.replace("VERSION: 20251007", NEW_FRONTMATTER)

    # Add queue import for the thread-safe redirector
    if "import queue" not in backend_source_text:
        backend_source_text = backend_source_text.replace("import os\nimport sys", "import os\nimport queue\nimport sys")

    # Drop the now-unused scrolledtext import
    backend_source_text = backend_source_text.replace(
        "from tkinter import filedialog, ttk, scrolledtext",
        "from tkinter import filedialog, ttk",
    )

    # Insert the dark-UI color constants after the settings constants
    settings_constant_anchor = "LORA_PROJECT_STRUCTURE_MAX_SAVED_OPERATIONS = 8"
    if settings_constant_anchor not in backend_source_text:
        raise RuntimeError("settings constant anchor not found")
    backend_source_text = backend_source_text.replace(
        settings_constant_anchor,
        settings_constant_anchor + DARK_UI_COLOR_CONSTANTS.rstrip('\n'),
    )

    updated_source_text = backend_source_text + NEW_GUI_TAIL.lstrip('\n')
    LORA_STRUCTURE_MODULE_PATH.write_text(updated_source_text, encoding='utf-8', newline='\n')

    print("rename counts:")
    for old_identifier, replacement_count in sorted(rename_counts.items()):
        print(f"  {old_identifier}: {replacement_count}")
    print("tool file rewritten")

    # Apply renames to the test files that import module-level names
    for test_file_name in ("test_lora_generator.py", "test_lora_tag_injection.py"):
        test_file_path = LORA_STRUCTURE_TOOL_DIRECTORY / "tests" / test_file_name
        test_source_text = test_file_path.read_text(encoding='utf-8')
        renamed_test_source, test_rename_counts = apply_identifier_renames(test_source_text, TEST_FILE_RENAMES)
        test_file_path.write_text(renamed_test_source, encoding='utf-8', newline='\n')
        print(f"{test_file_name}: {test_rename_counts}")


if __name__ == "__main__":
    main()
