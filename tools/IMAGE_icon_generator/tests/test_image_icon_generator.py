"""
Tests for image_icon_generator.py:
- emoji_codepoints
- golden_trio_default
- ICON_GENERATOR_TOOL_EMOJIS constant
- Constants (ICON_GENERATOR_OUTPUT_DIR, ICON_GENERATOR_DEFAULT_SIZE_PX, etc.)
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

from image_icon_generator import (
    emoji_codepoints,
    golden_trio_default,
    ICON_GENERATOR_TOOL_EMOJIS,
    ICON_GENERATOR_OUTPUT_DIR,
    ICON_GENERATOR_DEFAULT_SIZE_PX,
    ICON_GENERATOR_SHOW_TOOL_EMOJIS,
    ICON_GENERATOR_DEBUG_MODE,
)


# ==================== emoji_codepoints ====================

class TestEmojiCodepoints:
    def test_single_char(self):
        result = emoji_codepoints('A')
        assert result == '41'

    def test_emoji(self):
        result = emoji_codepoints('🎬')
        # U+1F3AC
        assert result == '1f3ac'

    def test_multi_char(self):
        result = emoji_codepoints('AB')
        assert result == '41-42'

    def test_empty_string(self):
        result = emoji_codepoints('')
        assert result == ''


# ==================== golden_trio_default ====================

class TestGoldenTrioDefault:
    def test_empty_list(self):
        result = golden_trio_default([])
        assert result == []

    def test_one_emoji(self):
        result = golden_trio_default(['🎬'])
        assert len(result) == 1
        assert result[0]['emoji'] == '🎬'
        assert result[0]['z'] == 0

    def test_two_emojis(self):
        result = golden_trio_default(['🎬', '🖼️'])
        assert len(result) == 2

    def test_three_emojis(self):
        result = golden_trio_default(['🎬', '🖼️', '⭐'])
        assert len(result) == 3
        assert result[2]['z'] == 2

    def test_layer_positions(self):
        result = golden_trio_default(['A', 'B', 'C'])
        assert result[0]['rel_w'] == 0.66
        assert result[1]['rel_w'] == 0.33
        assert result[2]['rel_w'] == 0.22


# ==================== Constants ====================

class TestConstants:
    def test_icon_output_dir(self):
        assert os.path.isabs(ICON_GENERATOR_OUTPUT_DIR)
        assert ICON_GENERATOR_OUTPUT_DIR.endswith('icons')

    def test_default_size(self):
        assert ICON_GENERATOR_DEFAULT_SIZE_PX == 128

    def test_show_tool_emojis(self):
        assert ICON_GENERATOR_SHOW_TOOL_EMOJIS is True

    def test_debug_mode(self):
        assert ICON_GENERATOR_DEBUG_MODE is False

    def test_tool_emojis_has_entries(self):
        assert len(ICON_GENERATOR_TOOL_EMOJIS) > 0

    def test_tool_emojis_contains_known_tools(self):
        assert 'video_combine.py' in ICON_GENERATOR_TOOL_EMOJIS
        assert 'tensor_tools_all.py' in ICON_GENERATOR_TOOL_EMOJIS
        assert 'image_editor_layered.py' in ICON_GENERATOR_TOOL_EMOJIS
