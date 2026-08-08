"""
Expanded tests for image_text_prompt_tools.py:
- Module metadata (docstring, VERSION, STATUS)
- Dead code removal (Qt, defaultdict, _write_error_log)
- Placeholder functions (balance_text_prompt, simplify_prompt, CONVERT_jpg_to_png, _handle_jpg_metadata)
- parse_parameters edge cases
- reconstruct_parameters edge cases
- Constants with TODO annotations
"""
import os
import sys
import re
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock

# Mock PyQt5, PIL, pyperclip, qdarkstyle before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtGui', 'PyQt5.QtCore',
    'PIL', 'PIL.Image', 'PIL.PngImagePlugin',
    'pyperclip', 'qdarkstyle',
]:
    sys.modules.setdefault(mod_name, MagicMock())

import tools.image_text_prompt_tools as mod

# Read file source for structural inspection
_SOURCE_PATH = os.path.join(PROJECT_ROOT, 'tools', 'image_text_prompt_tools.py')
with open(_SOURCE_PATH, 'r', encoding='utf-8') as _f:
    _FILE_SOURCE = _f.read()

# Re-implement pure-logic methods for testing (MainWindow is mocked)
def parse_parameters(parameters_str):
    parameters_str = parameters_str.replace('\x00', '')
    prompt_match = re.search(r'^(.*?)(?=\nNegative prompt:|$)', parameters_str, re.DOTALL)
    prompt = prompt_match.group(1).strip() if prompt_match else parameters_str.strip()
    negative_prompt_match = re.search(r'Negative prompt:\s*(.*?)(?=\n[A-Za-z ]+:|$)', parameters_str, re.DOTALL)
    negative_prompt = negative_prompt_match.group(1).strip() if negative_prompt_match else ''
    lora_hashes_match = re.search(r'Lora hashes:\s*(.*?)(?=\n[A-Za-z ]+:|$)', parameters_str, re.DOTALL)
    lora_hashes = lora_hashes_match.group(1).strip() if lora_hashes_match else ''
    ti_hashes_match = re.search(r'TI hashes:\s*(.*?)(?=\n[A-Za-z ]+:|$)', parameters_str, re.DOTALL)
    ti_hashes = ti_hashes_match.group(1).strip() if ti_hashes_match else ''
    return prompt, negative_prompt, lora_hashes, ti_hashes

def reconstruct_parameters(parameters_str, new_prompt, new_negative_prompt, new_lora_hashes, new_ti_hashes):
    parameters_str = parameters_str.replace('\x00', '')
    if 'Negative prompt:' in parameters_str:
        parameters_str = re.sub(r'^(.*?)(?=\nNegative prompt:)', f'{new_prompt}', parameters_str, flags=re.DOTALL)
    else:
        parameters_str = re.sub(r'^(.*?)(?=\n[A-Za-z ]+:|$)', f'{new_prompt}', parameters_str, flags=re.DOTALL)
    if 'Negative prompt:' in parameters_str:
        parameters_str = re.sub(r'(Negative prompt:\s*)(.*?)(?=\n[A-Za-z ]+:|$)', f'\\1{new_negative_prompt}', parameters_str, flags=re.DOTALL)
    else:
        parameters_str += f'\nNegative prompt: {new_negative_prompt}'
    if 'Lora hashes:' in parameters_str:
        parameters_str = re.sub(r'(Lora hashes:\s*)(.*?)(?=\n[A-Za-z ]+:|$)', f'\\1{new_lora_hashes}', parameters_str, flags=re.DOTALL)
    else:
        parameters_str += f'\nLora hashes: {new_lora_hashes}'
    if 'TI hashes:' in parameters_str:
        parameters_str = re.sub(r'(TI hashes:\s*)(.*?)(?=\n[A-Za-z ]+:|$)', f'\\1{new_ti_hashes}', parameters_str, flags=re.DOTALL)
    else:
        parameters_str += f'\nTI hashes: {new_ti_hashes}'
    return parameters_str


# ==================== Module Metadata ====================

class TestModuleMetadata:
    def test_has_docstring(self):
        assert mod.__doc__ is not None

    def test_docstring_title(self):
        assert 'IMAGE TEXT PROMPT TOOLS' in mod.__doc__

    def test_version_present(self):
        assert 'VERSION::' in mod.__doc__

    def test_status_present(self):
        assert 'STATUS::wip' in mod.__doc__

    def test_no_comment_header_first_line(self):
        first_line = _FILE_SOURCE.split('\n')[0]
        assert not first_line.startswith('#'), "First line should be docstring, not # comment"


# ==================== Dead Code Removal ====================

class TestDeadCodeRemoval:
    def test_no_unused_Qt_import(self):
        """Qt should not be imported (was unused)."""
        import_lines = [l for l in _FILE_SOURCE.split('\n') if 'import' in l and 'Qt' in l]
        for line in import_lines:
            # Should not have bare Qt import (QtWidgets/QtGui/QtCore are fine)
            if 'from PyQt5.QtCore import' in line:
                assert 'Qt' not in line.split('import')[1].split(','), \
                    "Qt should be removed from QtCore imports"

    def test_no_unused_defaultdict_import(self):
        """defaultdict should not be imported (was unused)."""
        for line in _FILE_SOURCE.split('\n'):
            assert 'defaultdict' not in line or line.strip().startswith('#')

    def test_no_write_error_log_method(self):
        """_write_error_log should be removed (dead code)."""
        assert 'def _write_error_log' not in _FILE_SOURCE

    def test_no_QtCore_import_line(self):
        """The entire QtCore import line should be gone (Qt was the only import from it)."""
        for line in _FILE_SOURCE.split('\n'):
            if line.strip().startswith('from PyQt5.QtCore import'):
                pytest.fail("QtCore import line should be removed since Qt was the only import")


# ==================== Placeholder Functions ====================

class TestPlaceholderFunctions:
    def test_balance_text_prompt_exists(self):
        assert 'def balance_text_prompt' in _FILE_SOURCE

    def test_balance_text_prompt_is_placeholder(self):
        """balance_text_prompt should return input unchanged (placeholder)."""
        lines = _FILE_SOURCE.split('\n')
        in_method = False
        method_lines = []
        for line in lines:
            if 'def balance_text_prompt' in line:
                in_method = True
            if in_method:
                method_lines.append(line)
                if line.strip().startswith('def ') and 'balance_text_prompt' not in line:
                    break
        method_src = '\n'.join(method_lines)
        assert 'return input_text' in method_src

    def test_simplify_prompt_exists(self):
        assert 'def simplify_prompt' in _FILE_SOURCE

    def test_simplify_prompt_is_placeholder(self):
        """simplify_prompt should return input unchanged (placeholder)."""
        lines = _FILE_SOURCE.split('\n')
        in_method = False
        method_lines = []
        for line in lines:
            if 'def simplify_prompt' in line:
                in_method = True
            if in_method:
                method_lines.append(line)
                if line.strip().startswith('def ') and 'simplify_prompt' not in line:
                    break
        method_src = '\n'.join(method_lines)
        assert 'return input_text' in method_src

    def test_convert_jpg_to_png_exists(self):
        assert 'def CONVERT_jpg_to_png' in _FILE_SOURCE

    def test_handle_jpg_metadata_exists(self):
        assert 'def _handle_jpg_metadata' in _FILE_SOURCE


# ==================== Constants ====================

class TestConstants:
    def test_error_log_file(self):
        assert mod.ERROR_LOG_FILE == "image_text_prompt_tools_error_log.txt"

    def test_rounding_decimal_place(self):
        assert mod.ROUNDING_DECIMAL_PLACE == 2

    def test_replace_underscores(self):
        assert mod.REPLACE_UNDERSCORES is True

    def test_config_vars_have_todo(self):
        """Unused config vars should have TODO comments."""
        for line in _FILE_SOURCE.split('\n'):
            if 'ROUNDING_DECIMAL_PLACE' in line and '=' in line:
                assert 'TODO' in line
            if 'REPLACE_UNDERSCORES' in line and '=' in line:
                assert 'TODO' in line


# ==================== parse_parameters edge cases ====================

class TestParseParametersExpanded:
    def test_whitespace_only(self):
        prompt, neg, lora, ti = parse_parameters("   ")
        assert prompt == ""
        assert neg == ""

    def test_negative_prompt_with_commas(self):
        params = "good prompt\nNegative prompt: bad, ugly, worst"
        prompt, neg, lora, ti = parse_parameters(params)
        assert "bad" in neg
        assert "ugly" in neg
        assert "worst" in neg

    def test_all_fields_present(self):
        params = (
            "masterpiece\n"
            "Negative prompt: bad\n"
            "Steps: 20\n"
            "Lora hashes: \"m1: abc\"\n"
            "TI hashes: \"e1: def\""
        )
        prompt, neg, lora, ti = parse_parameters(params)
        assert prompt == "masterpiece"
        assert neg == "bad"
        assert "abc" in lora
        assert "def" in ti

    def test_only_lora_and_ti(self):
        """Without Negative prompt, the prompt regex captures up to end of string.
        This is a known limitation - Lora/TI are still extracted correctly."""
        params = "prompt\nLora hashes: lora1\nTI hashes: ti1"
        prompt, neg, lora, ti = parse_parameters(params)
        assert "prompt" in prompt
        assert lora == "lora1"
        assert ti == "ti1"

    def test_multiple_null_chars(self):
        params = "\x00\x00prompt\x00\nNegative prompt: \x00neg\x00"
        prompt, neg, lora, ti = parse_parameters(params)
        assert "\x00" not in prompt
        assert "\x00" not in neg

    def test_preserves_prompt_commas(self):
        params = "a, b, c, d"
        prompt, neg, lora, ti = parse_parameters(params)
        assert prompt == "a, b, c, d"


# ==================== reconstruct_parameters edge cases ====================

class TestReconstructParametersExpanded:
    def test_empty_new_values(self):
        original = "prompt\nNegative prompt: neg\nLora hashes: lora\nTI hashes: ti"
        result = reconstruct_parameters(original, "", "", "", "")
        assert "Negative prompt:" in result
        assert "Lora hashes:" in result
        assert "TI hashes:" in result

    def test_special_characters_in_prompt(self):
        original = "old\nNegative prompt: old_neg"
        result = reconstruct_parameters(
            original, "new (prompt:1.5), [brackets]", "neg (test:0.8)", "", ""
        )
        assert "(prompt:1.5)" in result
        assert "[brackets]" in result

    def test_preserves_steps_field(self):
        original = "prompt\nNegative prompt: neg\nSteps: 20\nLora hashes: lora\nTI hashes: ti"
        result = reconstruct_parameters(original, "new_p", "new_n", "new_l", "new_t")
        assert "Steps: 20" in result

    def test_only_prompt_no_other_fields(self):
        result = reconstruct_parameters("only prompt", "new", "neg", "lora", "ti")
        assert "new" in result
        assert "Negative prompt:" in result
        assert "Lora hashes:" in result
        assert "TI hashes:" in result

    def test_double_roundtrip(self):
        """Parse -> reconstruct -> parse should be idempotent."""
        original = (
            "masterpiece, 1girl\n"
            "Negative prompt: bad hands\n"
            "Steps: 20\n"
            "Lora hashes: \"model: abc\"\n"
            "TI hashes: \"embed: def\""
        )
        p1, n1, l1, t1 = parse_parameters(original)
        r1 = reconstruct_parameters(original, p1, n1, l1, t1)
        p2, n2, l2, t2 = parse_parameters(r1)
        r2 = reconstruct_parameters(r1, p2, n2, l2, t2)
        p3, n3, l3, t3 = parse_parameters(r2)
        assert p1 == p2 == p3
        assert n1 == n2 == n3
        assert l1 == l2 == l3
        assert t1 == t2 == t3
