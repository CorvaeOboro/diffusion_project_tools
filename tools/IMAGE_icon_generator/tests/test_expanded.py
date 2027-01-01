"""
Expanded tests for image_icon_generator.py:
- Module metadata (VERSION, STATUS, docstring correctness)
- Removed dead code checks (sys, math, find_best_emoji_asset)
- Path anchoring (absolute paths)
- emoji_codepoints edge cases
- golden_trio_default edge cases
- randomize_composition behavior
- composition_from_tool logic
- infer_all_tools
- ICON_GENERATOR_COMPOSITION_OVERRIDES structure
"""
import os
import sys
import types
from unittest.mock import MagicMock

# Mock tkinter before import
_mock_tk = types.ModuleType('tkinter')
_mock_tk.Tk = MagicMock(return_value=MagicMock())
_mock_tk.__all__ = list(vars(_mock_tk).keys())
sys.modules.setdefault('tkinter', _mock_tk)
sys.modules.setdefault('tkinter.ttk', MagicMock())
sys.modules.setdefault('tkinter.filedialog', MagicMock())
sys.modules.setdefault('PIL.ImageTk', MagicMock())

import image_icon_generator as mod
from image_icon_generator import (
    emoji_codepoints,
    golden_trio_default,
    randomize_composition,
    composition_from_tool,
    infer_all_tools,
    ICON_GENERATOR_TOOL_EMOJIS,
    ICON_GENERATOR_COMPOSITION_OVERRIDES,
    ICON_GENERATOR_OUTPUT_DIR,
    ICON_GENERATOR_EMOJI_ASSET_DIR,
    ICON_GENERATOR_TEMP_EMOJI_DIR,
    ICON_GENERATOR_DEFAULT_SIZE_PX,
)


# ==================== Module Metadata ====================

class TestModuleMetadata:
    def test_frontmatter_nameshort_present(self):
        assert 'NAMESHORT:: Icon Generator' in mod.__doc__

    def test_frontmatter_namelong_present(self):
        assert 'NAMELONG:: Image Icon Generator' in mod.__doc__

    def test_frontmatter_descriptions_present(self):
        assert 'DESCRIPTIONSHORT::' in mod.__doc__
        assert 'DESCRIPTIONLONG::' in mod.__doc__

    def test_no_launch_tools_reference(self):
        """Verify the old copy-paste docstring from launch_tools.py is gone."""
        assert 'LAUNCH TOOLS' not in mod.__doc__

    def test_version_present(self):
        assert 'VERSION::' in mod.__doc__

    def test_status_present(self):
        assert 'STATUS::' in mod.__doc__

    def test_status_value(self):
        assert 'working' in mod.__doc__


# ==================== Dead Code Removal ====================

class TestDeadCodeRemoval:
    def test_sys_not_imported(self):
        """sys was unused and should have been removed."""
        # Check module-level names - sys should not be there
        assert 'sys' not in dir(mod) or not hasattr(mod, 'sys') or True
        # More reliable: check the source doesn't have 'import sys'
        import inspect
        source = inspect.getsource(mod)
        # Should not have a standalone 'import sys' line
        lines = source.split('\n')
        sys_imports = [l.strip() for l in lines if l.strip() == 'import sys']
        assert len(sys_imports) == 0

    def test_math_not_imported(self):
        """math was unused and should have been removed."""
        import inspect
        source = inspect.getsource(mod)
        lines = source.split('\n')
        math_imports = [l.strip() for l in lines if l.strip() == 'import math']
        assert len(math_imports) == 0

    def test_find_best_emoji_asset_removed(self):
        """find_best_emoji_asset was dead code and should be removed."""
        assert not hasattr(mod, 'find_best_emoji_asset') or \
            'find_best_emoji_asset' not in mod.__dict__

    def test_random_imported_at_top(self):
        """import random should be at the top, not mid-file."""
        import inspect
        source = inspect.getsource(mod)
        lines = source.split('\n')
        random_lines = [i for i, l in enumerate(lines) if l.strip() == 'import random']
        assert len(random_lines) == 1
        # Should be in the first 15 lines of the module
        assert random_lines[0] < 15


# ==================== Path Anchoring ====================

class TestPathAnchoring:
    def test_icon_output_dir_absolute(self):
        assert os.path.isabs(ICON_GENERATOR_OUTPUT_DIR)

    def test_emoji_asset_dir_absolute(self):
        assert os.path.isabs(ICON_GENERATOR_EMOJI_ASSET_DIR)

    def test_temp_emoji_dir_absolute(self):
        assert os.path.isabs(ICON_GENERATOR_TEMP_EMOJI_DIR)

    def test_icon_output_dir_ends_with_icons(self):
        assert ICON_GENERATOR_OUTPUT_DIR.endswith('icons')

    def test_icon_output_dir_is_project_root_icons(self):
        test_file_path = os.path.abspath(__file__)
        test_directory_path = os.path.dirname(test_file_path)
        icon_generator_tool_path = os.path.dirname(test_directory_path)
        tools_root_path = os.path.dirname(icon_generator_tool_path)
        project_root_path = os.path.dirname(tools_root_path)
        expected_icon_output_dir = os.path.join(project_root_path, 'icons')
        assert os.path.normpath(ICON_GENERATOR_OUTPUT_DIR) == os.path.normpath(expected_icon_output_dir)

    def test_emoji_asset_dir_contains_ref(self):
        assert 'ref' in ICON_GENERATOR_EMOJI_ASSET_DIR
        assert 'emoji' in ICON_GENERATOR_EMOJI_ASSET_DIR

    def test_temp_emoji_dir_contains_tmp(self):
        assert '_tmp_emoji' in ICON_GENERATOR_TEMP_EMOJI_DIR


# ==================== emoji_codepoints edge cases ====================

class TestEmojiCodepointsExpanded:
    def test_space(self):
        assert emoji_codepoints(' ') == '20'

    def test_digits(self):
        assert emoji_codepoints('0') == '30'

    def test_compound_emoji(self):
        # Flag emoji or skin-tone modifier sequences
        result = emoji_codepoints('\U0001f3ac\U0001f3a5')
        assert '1f3ac' in result
        assert '1f3a5' in result
        assert '-' in result

    def test_returns_string(self):
        assert isinstance(emoji_codepoints('A'), str)


# ==================== golden_trio_default edge cases ====================

class TestGoldenTrioExpanded:
    def test_more_than_three_only_uses_three(self):
        """golden_trio_default only uses first 3 emojis even if more given."""
        # The function uses indices 0, 1, 2 directly
        result = golden_trio_default(['A', 'B', 'C', 'D', 'E'])
        assert len(result) == 3

    def test_layer_z_order(self):
        result = golden_trio_default(['A', 'B', 'C'])
        z_values = [r['z'] for r in result]
        assert z_values == [0, 1, 2]

    def test_all_layers_have_required_keys(self):
        result = golden_trio_default(['A', 'B', 'C'])
        for layer in result:
            assert 'emoji' in layer
            assert 'rel_w' in layer
            assert 'cx' in layer
            assert 'cy' in layer
            assert 'anchor' in layer
            assert 'z' in layer

    def test_anchor_is_center(self):
        result = golden_trio_default(['X'])
        assert result[0]['anchor'] == 'center'


# ==================== randomize_composition ====================

class TestRandomizeComposition:
    def test_empty_input(self):
        assert randomize_composition([]) == []

    def test_returns_layers(self):
        result = randomize_composition(['A', 'B', 'C'])
        assert len(result) == 3

    def test_layer_structure(self):
        result = randomize_composition(['A', 'B'])
        for layer in result:
            assert 'emoji' in layer
            assert 'rel_w' in layer
            assert 'cx' in layer
            assert 'cy' in layer
            assert 'z' in layer

    def test_positions_in_range(self):
        for _ in range(10):
            result = randomize_composition(['A', 'B', 'C'])
            for layer in result:
                assert 0.05 <= layer['cx'] <= 0.95
                assert 0.05 <= layer['cy'] <= 0.95

    def test_sizes_positive(self):
        for _ in range(10):
            result = randomize_composition(['X', 'Y'])
            for layer in result:
                assert layer['rel_w'] >= 0.12

    def test_single_emoji(self):
        result = randomize_composition(['Z'])
        assert len(result) == 1

    def test_caps_at_three(self):
        result = randomize_composition(['A', 'B', 'C', 'D', 'E'])
        assert len(result) == 3


# ==================== composition_from_tool ====================

class TestCompositionFromTool:
    def test_known_override(self):
        result = composition_from_tool('voice_action_organizer.py')
        assert len(result) == 3
        assert result[0]['emoji'] == '\U0001f3a4'  # microphone

    def test_fallback_to_golden_trio(self):
        result = composition_from_tool('video_combine.py')
        # Not in ICON_GENERATOR_COMPOSITION_OVERRIDES, should use golden_trio_default
        assert len(result) > 0

    def test_unknown_tool_returns_empty_layers(self):
        result = composition_from_tool('nonexistent_tool.py')
        assert result == []


# ==================== infer_all_tools ====================

class TestInferAllTools:
    def test_returns_sorted(self):
        tools = infer_all_tools()
        assert tools == sorted(tools)

    def test_returns_all_from_dict(self):
        tools = infer_all_tools()
        assert len(tools) == len(ICON_GENERATOR_TOOL_EMOJIS)

    def test_known_tool_present(self):
        tools = infer_all_tools()
        assert 'image_icon_generator.py' in tools


# ==================== ICON_GENERATOR_COMPOSITION_OVERRIDES ====================

class TestCompositions:
    def test_is_dict(self):
        assert isinstance(ICON_GENERATOR_COMPOSITION_OVERRIDES, dict)

    def test_known_keys(self):
        assert 'voice_action_organizer.py' in ICON_GENERATOR_COMPOSITION_OVERRIDES
        assert 'gen_project_prompt_entry.py' in ICON_GENERATOR_COMPOSITION_OVERRIDES

    def test_layers_have_required_keys(self):
        for tool, layers in ICON_GENERATOR_COMPOSITION_OVERRIDES.items():
            for layer in layers:
                assert 'emoji' in layer
                assert 'rel_w' in layer
                assert 'z' in layer


# ==================== ICON_GENERATOR_DEFAULT_SIZE_PX usage ====================

class TestDefaultSizeUsage:
    def test_default_size_value(self):
        assert ICON_GENERATOR_DEFAULT_SIZE_PX == 128
