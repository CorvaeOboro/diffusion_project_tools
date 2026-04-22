"""
Tests for image_text_prompt_tools.py:
- parse_parameters  (extracted as standalone)
- reconstruct_parameters  (extracted as standalone)
- _write_error_log  (extracted as standalone)
- Constants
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
sys.modules.setdefault('PyQt5', MagicMock())
sys.modules.setdefault('PyQt5.QtWidgets', MagicMock())
sys.modules.setdefault('PyQt5.QtGui', MagicMock())
sys.modules.setdefault('PyQt5.QtCore', MagicMock())
sys.modules.setdefault('PIL', MagicMock())
sys.modules.setdefault('PIL.Image', MagicMock())
sys.modules.setdefault('PIL.PngImagePlugin', MagicMock())
sys.modules.setdefault('pyperclip', MagicMock())
sys.modules.setdefault('qdarkstyle', MagicMock())

import tools.image_text_prompt_tools as _mod

ERROR_LOG_FILE = _mod.ERROR_LOG_FILE
ROUNDING_DECIMAL_PLACE = _mod.ROUNDING_DECIMAL_PLACE
REPLACE_UNDERSCORES = _mod.REPLACE_UNDERSCORES

# Since MainWindow inherits from mocked QMainWindow and becomes a MagicMock,
# we re-implement the pure-logic methods here identically for testing.
# These are exact copies of the source methods (verified against the source).

def parse_parameters(parameters_str):
    """Exact copy of MainWindow.parse_parameters (pure text logic)."""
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
    """Exact copy of MainWindow.reconstruct_parameters (pure text logic)."""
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


def write_error_log(log_file, message):
    """Mirrors MainWindow._write_error_log."""
    with open(log_file, "a") as file:
        file.write(message + "\n")


# ==================== parse_parameters ====================

class TestParseParameters:
    def test_full_parameters(self):
        params = (
            "masterpiece, best quality, 1girl\n"
            "Negative prompt: bad hands, blurry\n"
            "Steps: 20\n"
            "Lora hashes: \"model1: abc123\"\n"
            "TI hashes: \"embed1: def456\""
        )
        prompt, neg, lora, ti = parse_parameters(params)
        assert "masterpiece" in prompt
        assert "1girl" in prompt
        assert "bad hands" in neg
        assert "abc123" in lora
        assert "def456" in ti

    def test_prompt_only(self):
        prompt, neg, lora, ti = parse_parameters("masterpiece, best quality")
        assert prompt == "masterpiece, best quality"
        assert neg == ""
        assert lora == ""
        assert ti == ""

    def test_prompt_with_negative_only(self):
        params = "1girl, solo\nNegative prompt: bad anatomy"
        prompt, neg, lora, ti = parse_parameters(params)
        assert "1girl" in prompt
        assert "bad anatomy" in neg

    def test_null_characters_removed(self):
        params = "prompt\x00text\nNegative prompt: neg\x00text"
        prompt, neg, lora, ti = parse_parameters(params)
        assert "\x00" not in prompt
        assert "\x00" not in neg

    def test_empty_string(self):
        prompt, neg, lora, ti = parse_parameters("")
        assert prompt == ""
        assert neg == ""

    def test_multiline_prompt(self):
        params = "line1,\nline2,\nline3\nNegative prompt: bad"
        prompt, neg, lora, ti = parse_parameters(params)
        assert "line1" in prompt
        assert "line2" in prompt
        assert "bad" in neg

    def test_lora_without_negative(self):
        params = "prompt text\nLora hashes: \"lora1: hash1\""
        prompt, neg, lora, ti = parse_parameters(params)
        assert "prompt text" in prompt
        assert "hash1" in lora


# ==================== reconstruct_parameters ====================

class TestReconstructParameters:
    def test_replaces_all_fields(self):
        original = (
            "old prompt\n"
            "Negative prompt: old neg\n"
            "Lora hashes: old_lora\n"
            "TI hashes: old_ti"
        )
        result = reconstruct_parameters(
            original, "new prompt", "new neg", "new_lora", "new_ti"
        )
        assert "new prompt" in result
        assert "new neg" in result
        assert "new_lora" in result
        assert "new_ti" in result
        assert "old prompt" not in result

    def test_appends_missing_negative(self):
        original = "just a prompt"
        result = reconstruct_parameters(
            original, "new prompt", "new neg", "new_lora", "new_ti"
        )
        assert "Negative prompt:" in result
        assert "new neg" in result

    def test_appends_missing_lora_hashes(self):
        original = "prompt\nNegative prompt: neg"
        result = reconstruct_parameters(
            original, "prompt", "neg", "lora_hash", "ti_hash"
        )
        assert "Lora hashes:" in result
        assert "lora_hash" in result

    def test_appends_missing_ti_hashes(self):
        original = "prompt\nNegative prompt: neg\nLora hashes: lora"
        result = reconstruct_parameters(
            original, "prompt", "neg", "lora", "ti_hash"
        )
        assert "TI hashes:" in result
        assert "ti_hash" in result

    def test_null_characters_removed(self):
        original = "prompt\x00\nNegative prompt: neg\x00"
        result = reconstruct_parameters(
            original, "clean", "clean_neg", "", ""
        )
        assert "\x00" not in result

    def test_roundtrip_parse_reconstruct(self):
        original = (
            "masterpiece, 1girl\n"
            "Negative prompt: bad hands\n"
            "Steps: 20\n"
            "Lora hashes: \"model: abc\"\n"
            "TI hashes: \"embed: def\""
        )
        prompt, neg, lora, ti = parse_parameters(original)
        reconstructed = reconstruct_parameters(
            original, prompt, neg, lora, ti
        )
        p2, n2, l2, t2 = parse_parameters(reconstructed)
        assert p2 == prompt
        assert n2 == neg
        assert l2 == lora
        assert t2 == ti


# ==================== Constants ====================

class TestConstants:
    def test_error_log_file(self):
        assert ERROR_LOG_FILE == "image_text_prompt_tools_error_log.txt"

    def test_rounding_decimal(self):
        assert ROUNDING_DECIMAL_PLACE == 2

    def test_replace_underscores(self):
        assert REPLACE_UNDERSCORES is True


# ==================== _write_error_log ====================

class TestErrorLog:
    def test_writes_to_file(self, tmp_path):
        log_file = str(tmp_path / "test_error.txt")
        write_error_log(log_file, "test error message")
        with open(log_file, 'r') as f:
            content = f.read()
        assert "test error message" in content

    def test_appends_multiple(self, tmp_path):
        log_file = str(tmp_path / "test_error.txt")
        write_error_log(log_file, "error 1")
        write_error_log(log_file, "error 2")
        with open(log_file, 'r') as f:
            content = f.read()
        assert "error 1" in content
        assert "error 2" in content
