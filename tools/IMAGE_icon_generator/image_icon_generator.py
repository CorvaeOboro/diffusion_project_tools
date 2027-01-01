"""
IMAGE ICON GENERATOR
Emoji-based icon composer for project tools. Composes 1-3 emoji layers
onto a transparent canvas using a "golden trio" layout, with optional
per-tool overrides and randomization. 

VERSION:: 20261219
STATUS:: working
DESCRIPTIONSHORT:: Emoji-based icon composer for project tools.
DESCRIPTIONLONG:: Composes 1-3 emoji layers onto a transparent canvas using a golden trio layout, with optional per-tool composition overrides and randomization. Includes a Tkinter preview UI for comparing, randomizing, and saving generated tool icons.
NAMESHORT:: Icon Generator
NAMELONG:: Image Icon Generator
"""

#region IMPORT
import os
import random
from pathlib import Path
from typing import Dict, List, Optional
import tkinter as tk
from PIL import Image, ImageDraw, ImageFont, ImageTk
#endregion

#region CONFIG
ICON_GENERATOR_SHOW_TOOL_EMOJIS = True  # Set to False to hide emojis on tool buttons
ICON_GENERATOR_DEBUG_MODE = False
#endregion

#region EMOJIS
ICON_GENERATOR_TOOL_EMOJIS = {
    # Image Review
    'image_review_and_rank_multi_project.py': '🖼️🔍📊',
    'image_review_and_rank.py': '🖼️🔍⭐',
    'image_review_and_rank_multi.py': '🖼️🔍📁',
    # Prompt
    'gen_project_prompt_entry.py': '📝✨📂',
    'image_text_prompt_tools.py': '📝🖼️🔤',
    # Image Tools
    'image_editor_layered.py': '🖌️🖼️🎨',
    'image_icon_generator.py': '🖼️⚙️🧩',
    'image_inspect_bmp.py': '🖼️🔎🧩',
    'image_metadata_badword_scanner.py': '🖼️🚫🔤',
    'image_psd_reconstruct.py': '🖼️🧩🔁',
    'comfyui_workflow_color_edit.py': '🎛️🎨🖼️',
    # Model Info and Sort
    'tensor_tools_all.py': '🧠ℹ️🗂️',
    'tensor_info_civitai_get.py': '🧠🔗ℹ️',
    'tensor_sort_civitai_files.py': '🧠🗂️📦',
    'tensor_sort_civitai_by_category.py': '🧠🏷️📂',
    'tensor_remove_duplicate.py': '🧹🧠❌',
    'tensor_lora_check_compatible_checkpoint.py': '🧬✅🧠',
    'lora_previews_to_list.py': '🧬🖼️📜',
    # Video
    'video_combine.py': '🎬➕🎬',
    'video_clip_marker.py': '✂️🎬',
    'video_place_in_image_composite.py': '🖼️🎬',
    'video_webp_pingpong.py': '↔️🎬🖼️',
    'video_review_and_rank_multi_project.py': '🎬🔍📊',
    'video_psd_to_timelapse_anim.py': '🖼️⏳🎬',
    'video_add_audio.py': '🎵➕🎬',
    'video_editor_word_rating.py': '✍️🎬⭐',
    'VIDEO_cursor_removal.py': '🖱️❌🎬',
    'VIDEO_image_sequence_to_webp.py': '🖼️➡️🕸️',
    'video_audio_batch_processor.py': '🎵📦🎬',
    'video_interlacing_fix.py': '📶🛠️🎬',
    'video_to_gif_cropper.py': '🖼️➡️🎞️',
    'audio_timing_beat.py': '🎵⏱️🔢',
    # Voice
    'voice_action_organizer.py': '🎤🗂️🧭',
    # SD webui Project
    'sd_batch_image_gen_auto1111_webui.py': '🤖🖼️🔁',
    'projects_from_civitai_info.py': '🧠📄📂',
    'projects_from_images.py': '🖼️📁📂',
    'lora_variants.py': '🧬🔀📦',
    'gen_batch_prompts_in_projects.py': '📝📦🔁',
    'gen_image_variant_grid_explore.py': '🖼️🗺️🔍',
    'project_status_dashboard.py': '📊📁🖼️',
    # Dev Tools
    'dev_python_imports_to_top.py': '🐍⬆️📦',
    'dev_python_requirements_env.py': '🐍📄⚙️',
    'test_safetensors.py': '🧪🔒🧠',
}
#endregion

#region PATHS
# Paths & defaults
ICON_GENERATOR_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_GENERATOR_PROJECT_ROOT = os.path.dirname(os.path.dirname(ICON_GENERATOR_SCRIPT_DIR))
ICON_GENERATOR_OUTPUT_DIR = os.path.join(ICON_GENERATOR_PROJECT_ROOT, 'icons')
ICON_GENERATOR_EMOJI_ASSET_DIR = os.path.join(ICON_GENERATOR_PROJECT_ROOT, 'icons', 'ref', 'emoji')
ICON_GENERATOR_TEMP_EMOJI_DIR = os.path.join(ICON_GENERATOR_PROJECT_ROOT, 'icons', '_tmp_emoji')
ICON_GENERATOR_DEFAULT_SIZE_PX = 128
#endregion

#region RENDER
def emoji_codepoints(icon_emoji_text: str) -> str:
    return '-'.join(f'{ord(emoji_character):x}' for emoji_character in icon_emoji_text)

def render_emoji_fallback(icon_emoji_text: str, emoji_render_size_px: int) -> Image.Image:
    emoji_font_paths = [
        'seguiemj.ttf', 'Segoe UI Emoji.ttf',
        '/System/Library/Fonts/Apple Color Emoji.ttc',
        '/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf',
    ]
    emoji_font = None
    for emoji_font_path in emoji_font_paths:
        try:
            emoji_font = ImageFont.truetype(emoji_font_path, emoji_render_size_px)
            break
        except Exception:
            continue
    if emoji_font is None:
        emoji_font = ImageFont.load_default()
    emoji_image = Image.new('RGBA', (emoji_render_size_px, emoji_render_size_px), (255, 255, 255, 0))
    emoji_draw_context = ImageDraw.Draw(emoji_image)
    try:
        emoji_text_bbox = emoji_draw_context.textbbox((0, 0), icon_emoji_text, font=emoji_font, embedded_color=True)
    except TypeError:
        emoji_text_bbox = emoji_draw_context.textbbox((0, 0), icon_emoji_text, font=emoji_font)
    emoji_text_width = emoji_text_bbox[2] - emoji_text_bbox[0]
    emoji_text_height = emoji_text_bbox[3] - emoji_text_bbox[1]
    x = (emoji_render_size_px - emoji_text_width) // 2 - emoji_text_bbox[0]
    y = (emoji_render_size_px - emoji_text_height) // 2 - emoji_text_bbox[1]
    try:
        emoji_draw_context.text((x, y), icon_emoji_text, font=emoji_font, embedded_color=True)
    except TypeError:
        emoji_draw_context.text((x, y), icon_emoji_text, font=emoji_font)
    return emoji_image

def load_emoji_image(icon_emoji_text: str, emoji_target_width_px: int) -> Image.Image:
    """Load emoji image strictly via temporary renders, not prebuilt assets.
    Always ensure a temp image at a reasonably large base size, then resize.
    """
    # Render at max(emoji_target_width_px, 128) into temp cache, then load and scale.
    emoji_base_render_size_px = max(emoji_target_width_px, 128)
    emoji_temp_image_path = ensure_temp_emoji_image(icon_emoji_text, emoji_base_render_size_px)
    try:
        emoji_image = Image.open(emoji_temp_image_path).convert('RGBA')
    except Exception:
        emoji_image = render_emoji_fallback(icon_emoji_text, emoji_base_render_size_px)
    if emoji_image.width != emoji_target_width_px:
        emoji_resize_scale = emoji_target_width_px / float(emoji_image.width)
        emoji_target_height_px = max(1, int(round(emoji_image.height * emoji_resize_scale)))
        emoji_image = emoji_image.resize((emoji_target_width_px, emoji_target_height_px), Image.LANCZOS)
    return emoji_image
#endregion

#region COMPOSE
def golden_trio_default(icon_emoji_text_sequence: List[str]) -> List[Dict]:
    golden_trio_layers: List[Dict] = []
    if not icon_emoji_text_sequence:
        return golden_trio_layers
    golden_trio_layers.append({'emoji': icon_emoji_text_sequence[0], 'rel_w': 0.66, 'cx': 0.33, 'cy': 0.50, 'anchor': 'center', 'z': 0})
    if len(icon_emoji_text_sequence) >= 2:
        golden_trio_layers.append({'emoji': icon_emoji_text_sequence[1], 'rel_w': 0.33, 'cx': 0.80, 'cy': 0.32, 'anchor': 'center', 'z': 1})
    if len(icon_emoji_text_sequence) >= 3:
        golden_trio_layers.append({'emoji': icon_emoji_text_sequence[2], 'rel_w': 0.22, 'cx': 0.78, 'cy': 0.78, 'anchor': 'center', 'z': 2})
    return golden_trio_layers

ICON_GENERATOR_COMPOSITION_OVERRIDES: Dict[str, List[Dict]] = {
    'voice_action_organizer.py': [
        {'emoji': '🎤', 'rel_w': 0.66, 'cx': 0.33, 'cy': 0.50, 'anchor': 'center', 'z': 0},
        {'emoji': '📂', 'rel_w': 0.33, 'cx': 0.80, 'cy': 0.32, 'anchor': 'center', 'z': 1},
        {'emoji': '⏳', 'rel_w': 0.22, 'cx': 0.78, 'cy': 0.78, 'anchor': 'center', 'z': 2},
    ],
    'gen_project_prompt_entry.py': [
        {'emoji': '📝', 'rel_w': 0.76, 'cx': 0.50, 'cy': 0.52, 'anchor': 'center', 'z': 0},
        {'emoji': '✨', 'rel_w': 0.36, 'cx': 0.78, 'cy': 0.28, 'anchor': 'center', 'z': 1},
        {'emoji': '📂', 'rel_w': 0.26, 'cx': 0.80, 'cy': 0.80, 'anchor': 'center', 'z': 2},
    ],
}

def place_layer(base_icon_image: Image.Image, icon_layer: Dict):
    icon_canvas_width, icon_canvas_height = base_icon_image.size
    icon_layer_relative_width = float(icon_layer.get('rel_w', 0.5))
    emoji_target_width_px = max(1, int(round(icon_canvas_width * icon_layer_relative_width)))
    emoji_sprite_image = load_emoji_image(str(icon_layer['emoji']), emoji_target_width_px)
    emoji_sprite_width_px, emoji_sprite_height_px = emoji_sprite_image.size
    layer_center_x = float(icon_layer.get('cx', 0.5)) * icon_canvas_width
    layer_center_y = float(icon_layer.get('cy', 0.5)) * icon_canvas_height
    icon_layer_anchor = str(icon_layer.get('anchor', 'center')).lower()
    if icon_layer_anchor == 'center':
        x0 = int(round(layer_center_x - emoji_sprite_width_px / 2))
        y0 = int(round(layer_center_y - emoji_sprite_height_px / 2))
    elif icon_layer_anchor == 'tl':
        x0 = int(round(layer_center_x))
        y0 = int(round(layer_center_y))
    elif icon_layer_anchor == 'tr':
        x0 = int(round(layer_center_x - emoji_sprite_width_px))
        y0 = int(round(layer_center_y))
    elif icon_layer_anchor == 'bl':
        x0 = int(round(layer_center_x))
        y0 = int(round(layer_center_y - emoji_sprite_height_px))
    elif icon_layer_anchor == 'br':
        x0 = int(round(layer_center_x - emoji_sprite_width_px))
        y0 = int(round(layer_center_y - emoji_sprite_height_px))
    else:
        x0 = int(round(layer_center_x - emoji_sprite_width_px / 2))
        y0 = int(round(layer_center_y - emoji_sprite_height_px / 2))
    base_icon_image.alpha_composite(emoji_sprite_image, (x0, y0))

def compose_icon_for_tool(icon_tool_file_name: str, icon_size_px: int, icon_layers_override: Optional[List[Dict]] = None) -> Image.Image:
    icon_canvas_image = Image.new('RGBA', (icon_size_px, icon_size_px), (255, 255, 255, 0))
    if icon_layers_override is not None:
        icon_layers = icon_layers_override
    elif icon_tool_file_name in ICON_GENERATOR_COMPOSITION_OVERRIDES:
        icon_layers = ICON_GENERATOR_COMPOSITION_OVERRIDES[icon_tool_file_name]
    else:
        icon_tool_emoji_sequence = ICON_GENERATOR_TOOL_EMOJIS.get(icon_tool_file_name, '')
        icon_tool_emoji_characters = [emoji_character for emoji_character in icon_tool_emoji_sequence if emoji_character.strip()]
        icon_layers = golden_trio_default(icon_tool_emoji_characters[:3])
    for icon_layer in sorted(icon_layers, key=lambda sortable_icon_layer: int(sortable_icon_layer.get('z', 0))):
        place_layer(icon_canvas_image, icon_layer)
    return icon_canvas_image

def save_icon(
    icon_tool_file_name: str,
    icon_output_directory: str,
    icon_size_px: int,
    overwrite_existing_icon: bool = False,
    icon_layers_override: Optional[List[Dict]] = None,
) -> Path:
    icon_image = compose_icon_for_tool(icon_tool_file_name, icon_size_px, icon_layers_override=icon_layers_override)
    os.makedirs(icon_output_directory, exist_ok=True)
    icon_output_path = Path(icon_output_directory) / f"{Path(icon_tool_file_name).stem}.png"
    if icon_output_path.exists() and not overwrite_existing_icon:
        print(f"[skip] {icon_output_path} exists (use --overwrite)")
        return icon_output_path
    icon_image.save(icon_output_path)
    print(f"[icon] Wrote {icon_output_path}")
    return icon_output_path

def infer_all_tools() -> List[str]:
    return sorted(list(ICON_GENERATOR_TOOL_EMOJIS.keys()))

def composition_from_tool(icon_tool_file_name: str) -> List[Dict]:
    if icon_tool_file_name in ICON_GENERATOR_COMPOSITION_OVERRIDES:
        return ICON_GENERATOR_COMPOSITION_OVERRIDES[icon_tool_file_name]
    icon_tool_emoji_sequence = ICON_GENERATOR_TOOL_EMOJIS.get(icon_tool_file_name, '')
    icon_tool_emoji_characters = [emoji_character for emoji_character in icon_tool_emoji_sequence if emoji_character.strip()]
    return golden_trio_default(icon_tool_emoji_characters[:3])

def randomize_composition(icon_emoji_text_sequence: List[str]) -> List[Dict]:
    """Create a randomized but controlled composition from the given emojis.
    - Random order
    - Rel_w sampled around golden trio sizes with small jitter
    - Positions jittered around default anchors
    - Z order equal to list order (later is on top)
    """
    if not icon_emoji_text_sequence:
        return []
    randomized_emoji_text_sequence = icon_emoji_text_sequence[:3]
    random.shuffle(randomized_emoji_text_sequence)
    golden_trio_base_sizes = [0.66, 0.33, 0.22]
    # jitter within +/- 15%
    randomized_layer_sizes = [
        max(0.12, golden_trio_base_size * random.uniform(0.85, 1.15))
        for golden_trio_base_size in golden_trio_base_sizes[:len(randomized_emoji_text_sequence)]
    ]
    # default centers similar to golden trio
    golden_trio_centers = [(0.33, 0.50), (0.80, 0.32), (0.78, 0.78)]
    randomized_icon_layers = []
    for emoji_layer_index, emoji_character in enumerate(randomized_emoji_text_sequence):
        default_center_x, default_center_y = golden_trio_centers[emoji_layer_index]
        # jitter centers within +/- 7%
        randomized_center_x = min(0.95, max(0.05, default_center_x + random.uniform(-0.07, 0.07)))
        randomized_center_y = min(0.95, max(0.05, default_center_y + random.uniform(-0.07, 0.07)))
        randomized_icon_layers.append({
            'emoji': emoji_character,
            'rel_w': randomized_layer_sizes[emoji_layer_index],
            'cx': randomized_center_x,
            'cy': randomized_center_y,
            'anchor': 'center',
            'z': emoji_layer_index,
        })
    return randomized_icon_layers
#endregion

#region CACHE
def ensure_icon_temp_dir():
    os.makedirs(ICON_GENERATOR_TEMP_EMOJI_DIR, exist_ok=True)

def ensure_temp_emoji_image(icon_emoji_text: str, emoji_render_size_px: int) -> Path:
    """Render the emoji into the temp folder as a PNG and return its path.
    We always (re)create to keep the flow simple and deterministic for this session.
    """
    ensure_icon_temp_dir()
    emoji_codepoint_suffix = emoji_codepoints(icon_emoji_text)
    emoji_temp_output_path = Path(ICON_GENERATOR_TEMP_EMOJI_DIR) / f"emoji_{emoji_codepoint_suffix}_{emoji_render_size_px}.png"
    emoji_image = render_emoji_fallback(icon_emoji_text, emoji_render_size_px)
    emoji_image.save(emoji_temp_output_path)
    return emoji_temp_output_path
#endregion

#region UI
class IconComposerUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Icon Composer - Emoji Placeholder Generator')
        self.geometry('900x480')
        self.configure(bg='#20232a')
        self.icon_preview_size_px = ICON_GENERATOR_DEFAULT_SIZE_PX
        self.current_icon_tool_file_name: Optional[str] = None
        self.current_icon_layers: List[Dict] = []
        self._generated_preview_photo_image = None
        self._existing_icon_photo_image = None
        self._build_ui()
        self._populate_tools()

    def _build_ui(self):
        # Left: tools list
        tool_list_frame = tk.Frame(self, bg='#20232a')
        tool_list_frame.pack(side='left', fill='y', padx=8, pady=8)

        tk.Label(tool_list_frame, text='Tools', fg='#e6edf3', bg='#20232a', font=('Segoe UI', 10, 'bold')).pack(anchor='w')
        self.tool_files_listbox = tk.Listbox(tool_list_frame, height=20, width=36, bg='#0d1117', fg='#e6edf3', selectbackground='#30363d', activestyle='none')
        self.tool_files_listbox.pack(fill='y', expand=False)
        self.tool_files_listbox.bind('<<ListboxSelect>>', self._on_select_tool)

        # Right: previews (generated vs existing) + controls
        preview_controls_frame = tk.Frame(self, bg='#20232a')
        preview_controls_frame.pack(side='left', fill='both', expand=True, padx=8, pady=8)

        preview_columns_frame = tk.Frame(preview_controls_frame, bg='#20232a')
        preview_columns_frame.pack(fill='both', expand=False)

        # Generated preview column
        generated_preview_column_frame = tk.Frame(preview_columns_frame, bg='#20232a')
        generated_preview_column_frame.pack(side='left', padx=8)
        tk.Label(generated_preview_column_frame, text='Generated Preview', fg='#e6edf3', bg='#20232a', font=('Segoe UI', 9, 'bold')).pack()
        self.generated_preview_label = tk.Label(generated_preview_column_frame, bg='#0d1117')
        self.generated_preview_label.pack(pady=(4, 8))

        # Existing icon column
        existing_icon_column_frame = tk.Frame(preview_columns_frame, bg='#20232a')
        existing_icon_column_frame.pack(side='left', padx=8)
        tk.Label(existing_icon_column_frame, text='Existing Icon (icons/)', fg='#e6edf3', bg='#20232a', font=('Segoe UI', 9, 'bold')).pack()
        self.existing_icon_label = tk.Label(existing_icon_column_frame, bg='#0d1117')
        self.existing_icon_label.pack(pady=(4, 8))

        action_button_frame = tk.Frame(preview_controls_frame, bg='#20232a')
        action_button_frame.pack()
        tk.Button(action_button_frame, text='Regenerate', command=self.regenerate, width=14).pack(side='left', padx=4)
        tk.Button(action_button_frame, text='Randomize', command=self.randomize, width=14).pack(side='left', padx=4)
        tk.Button(action_button_frame, text='Save to icons/', command=self.save_to_icons, width=16).pack(side='left', padx=4)
        tk.Button(action_button_frame, text='Next Missing Icon', command=self.goto_next_missing_icon, width=18).pack(side='left', padx=4)

        self.icon_generator_status_label = tk.Label(preview_controls_frame, text='', fg='#e6edf3', bg='#20232a', anchor='w')
        self.icon_generator_status_label.pack(fill='x', pady=(8, 0))

    def _populate_tools(self):
        icon_tool_file_names = infer_all_tools()
        for icon_tool_file_name in icon_tool_file_names:
            self.tool_files_listbox.insert('end', icon_tool_file_name)
        if icon_tool_file_names:
            self.tool_files_listbox.selection_set(0)
            self._select_tool(icon_tool_file_names[0])

    def _on_select_tool(self, tool_selection_event=None):
        selected_listbox_indices = self.tool_files_listbox.curselection()
        if not selected_listbox_indices:
            return
        selected_icon_tool_file_name = self.tool_files_listbox.get(selected_listbox_indices[0])
        self._select_tool(selected_icon_tool_file_name)

    def _select_tool(self, icon_tool_file_name: str):
        self.current_icon_tool_file_name = icon_tool_file_name
        self.current_icon_layers = composition_from_tool(icon_tool_file_name)
        self._update_preview()
        print(f"[ui] Selected {icon_tool_file_name}")

    def _update_preview(self):
        if not self.current_icon_tool_file_name:
            return
        # Compose using current layers (which may be override randomized)
        preview_unique_icon_emoji_texts = {icon_layer['emoji'] for icon_layer in self.current_icon_layers}
        for preview_icon_emoji_text in preview_unique_icon_emoji_texts:
            ensure_temp_emoji_image(preview_icon_emoji_text, 128)
        generated_icon_image = compose_icon_for_tool(
            self.current_icon_tool_file_name,
            self.icon_preview_size_px,
            icon_layers_override=self.current_icon_layers,
        )
        # show
        generated_icon_photo_image = ImageTk.PhotoImage(generated_icon_image)
        self._generated_preview_photo_image = generated_icon_photo_image
        self.generated_preview_label.configure(image=generated_icon_photo_image)
        # Also update the existing icon preview from icons/
        self._update_existing_icon_preview()
        self.icon_generator_status_label.configure(
            text=f"Preview: {self.current_icon_tool_file_name} ({self.icon_preview_size_px}x{self.icon_preview_size_px})"
        )

    def _update_existing_icon_preview(self):
        """Load existing icon from icons/<tool_stem>.png if it exists, else clear."""
        try:
            if not self.current_icon_tool_file_name:
                return
            current_icon_tool_file_stem = Path(self.current_icon_tool_file_name).stem
            existing_icon_path = Path(ICON_GENERATOR_OUTPUT_DIR) / f"{current_icon_tool_file_stem}.png"
            existing_icon_preview_max_side_px = max(1, self.icon_preview_size_px)
            existing_icon_canvas = Image.new('RGBA', (existing_icon_preview_max_side_px, existing_icon_preview_max_side_px), (0, 0, 0, 0))
            if existing_icon_path.exists():
                existing_icon_image = Image.open(existing_icon_path).convert('RGBA')
                existing_icon_image.thumbnail((existing_icon_preview_max_side_px, existing_icon_preview_max_side_px), Image.LANCZOS)
                x = (existing_icon_preview_max_side_px - existing_icon_image.width) // 2
                y = (existing_icon_preview_max_side_px - existing_icon_image.height) // 2
                existing_icon_canvas.alpha_composite(existing_icon_image, (x, y))
            # else: keep transparent placeholder canvas
            existing_icon_photo_image = ImageTk.PhotoImage(existing_icon_canvas)
            self._existing_icon_photo_image = existing_icon_photo_image
            self.existing_icon_label.configure(image=existing_icon_photo_image)
        except Exception as icon_preview_error:
            print(f"[warn] Failed to load existing icon: {icon_preview_error}")
            # Show a fixed-size red-tinted placeholder on error
            error_icon_preview_max_side_px = max(1, self.icon_preview_size_px)
            error_icon_canvas = Image.new('RGBA', (error_icon_preview_max_side_px, error_icon_preview_max_side_px), (96, 32, 32, 255))
            error_icon_photo_image = ImageTk.PhotoImage(error_icon_canvas)
            self._existing_icon_photo_image = error_icon_photo_image
            self.existing_icon_label.configure(image=error_icon_photo_image)

    def regenerate(self):
        # Recompose using the same layers (can add slight noise if desired)
        if not self.current_icon_tool_file_name:
            return
        print(f"[ui] Regenerate {self.current_icon_tool_file_name}")
        self._update_preview()

    def randomize(self):
        if not self.current_icon_tool_file_name:
            return
        icon_tool_emoji_sequence = ICON_GENERATOR_TOOL_EMOJIS.get(self.current_icon_tool_file_name, '')
        icon_tool_emoji_characters = [emoji_character for emoji_character in icon_tool_emoji_sequence if emoji_character.strip()]
        self.current_icon_layers = randomize_composition(icon_tool_emoji_characters)
        print(f"[ui] Randomized composition for {self.current_icon_tool_file_name}")
        self._update_preview()

    def save_to_icons(self):
        if not self.current_icon_tool_file_name:
            return
        print(f"[ui] Saving icon for {self.current_icon_tool_file_name} to icons/")
        save_icon(
            self.current_icon_tool_file_name,
            ICON_GENERATOR_OUTPUT_DIR,
            self.icon_preview_size_px,
            overwrite_existing_icon=True,
            icon_layers_override=self.current_icon_layers,
        )

    #region ACTIONS
    def _has_existing_icon(self, icon_tool_file_name: str) -> bool:
        try:
            icon_tool_file_stem = Path(icon_tool_file_name).stem
            existing_icon_path = Path(ICON_GENERATOR_OUTPUT_DIR) / f"{icon_tool_file_stem}.png"
            return existing_icon_path.exists()
        except Exception:
            return False

    def _all_tools(self) -> List[str]:
        icon_tool_file_names = []
        try:
            icon_tool_file_count = self.tool_files_listbox.size()
            for icon_tool_list_index in range(icon_tool_file_count):
                icon_tool_file_names.append(self.tool_files_listbox.get(icon_tool_list_index))
        except Exception:
            pass
        return icon_tool_file_names

    def goto_next_missing_icon(self):
        icon_tool_file_names = self._all_tools()
        if not icon_tool_file_names:
            print('[ui] No tools in list')
            return
        # Determine starting index (after current selection)
        selected_listbox_indices = self.tool_files_listbox.curselection()
        missing_icon_search_start_index = (selected_listbox_indices[0] + 1) if selected_listbox_indices else 0
        icon_tool_file_count = len(icon_tool_file_names)
        missing_icon_index = None
        for icon_tool_search_offset in range(icon_tool_file_count):
            candidate_icon_tool_index = (missing_icon_search_start_index + icon_tool_search_offset) % icon_tool_file_count
            candidate_icon_tool_file_name = icon_tool_file_names[candidate_icon_tool_index]
            if not self._has_existing_icon(candidate_icon_tool_file_name):
                missing_icon_index = candidate_icon_tool_index
                break
        if missing_icon_index is None:
            print('[ui] All tools have icons already. Great!')
            self.icon_generator_status_label.configure(text='All tools have icons already.')
            return
        # Select and focus the found item
        self.tool_files_listbox.selection_clear(0, 'end')
        self.tool_files_listbox.selection_set(missing_icon_index)
        self.tool_files_listbox.activate(missing_icon_index)
        self.tool_files_listbox.see(missing_icon_index)
        missing_icon_tool_file_name = icon_tool_file_names[missing_icon_index]
        print(f"[ui] Next missing icon: {missing_icon_tool_file_name}")
        self._select_tool(missing_icon_tool_file_name)
    #endregion
#endregion

#region MAIN
if __name__ == '__main__':
    # No CLI. Launch UI directly.
    icon_generator_app = IconComposerUI()
    icon_generator_app.mainloop()
#endregion
