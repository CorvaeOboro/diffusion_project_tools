"""
Tests for lora_variants.py:
- extract_loras
- generate_strength_combinations
- replace_lora_strength
- create_permutations
- lora_variants (integration)
"""
import os
import sys
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock, patch

# Mock tkinter before import - the module uses `from tkinter import *`
# so all names must be accessible as module-level attributes
import types
_mock_tk = types.ModuleType('tkinter')
_mock_tk.Tk = MagicMock(return_value=MagicMock())
_mock_tk.Label = MagicMock(return_value=MagicMock())
_mock_tk.Text = MagicMock(return_value=MagicMock())
_mock_tk.Entry = MagicMock(return_value=MagicMock())
_mock_tk.Button = MagicMock(return_value=MagicMock())
_mock_tk.END = "end"
_mock_tk.__all__ = ['Tk', 'Label', 'Text', 'Entry', 'Button', 'END']
sys.modules['tkinter'] = _mock_tk

from tools.lora_variants import (
    extract_loras,
    generate_strength_combinations,
    replace_lora_strength,
    create_permutations,
    lora_variants,
    STRENGTH_TOTAL,
    STRENGTH_MAX_INDIVIDUAL,
)


# ==================== extract_loras ====================

class TestExtractLoras:
    def test_single_lora(self):
        text = "a prompt <lora:mymodel:0.8> more text"
        result = extract_loras(text)
        assert len(result) == 1
        assert result[0] == ("mymodel", "0.8")

    def test_multiple_loras(self):
        text = "<lora:modelA:0.5> some text <lora:modelB:0.3>"
        result = extract_loras(text)
        assert len(result) == 2
        assert result[0][0] == "modelA"
        assert result[1][0] == "modelB"

    def test_no_loras(self):
        text = "just a normal prompt without any lora tags"
        result = extract_loras(text)
        assert result == []

    def test_empty_string(self):
        result = extract_loras("")
        assert result == []

    def test_lora_with_integer_strength(self):
        text = "<lora:test:1>"
        result = extract_loras(text)
        assert len(result) == 1
        assert result[0] == ("test", "1")

    def test_lora_with_decimal_strength(self):
        text = "<lora:test:0.75>"
        result = extract_loras(text)
        assert result[0][1] == "0.75"

    def test_lora_name_with_underscores(self):
        text = "<lora:my_model_v2:0.6>"
        result = extract_loras(text)
        assert result[0][0] == "my_model_v2"

    def test_lora_name_with_hyphens(self):
        text = "<lora:my-model-v2:0.6>"
        result = extract_loras(text)
        assert result[0][0] == "my-model-v2"


# ==================== generate_strength_combinations ====================

class TestGenerateStrengthCombinations:
    def test_single_lora(self):
        combos = generate_strength_combinations(1, 1.0, 0.7)
        # Steps: 0.0, 0.1, ..., 0.7 = 8 values, all < 1.0
        assert len(combos) == 8
        for c in combos:
            assert c[0] < 1.0

    def test_two_loras(self):
        combos = generate_strength_combinations(2, 1.0, 0.5)
        # Each lora: 0.0, 0.1, ..., 0.5 = 6 values
        # Valid: sum < 1.0
        for c in combos:
            assert sum(c) < 1.0
            assert all(v <= 0.5 for v in c)

    def test_zero_loras(self):
        combos = generate_strength_combinations(0, 1.0, 0.7)
        # product with repeat=0 gives one empty tuple
        assert len(combos) == 1
        assert combos[0] == ()

    def test_low_max_reduces_combos(self):
        combos_high = generate_strength_combinations(1, 2.0, 0.7)
        combos_low = generate_strength_combinations(1, 0.5, 0.7)
        assert len(combos_low) <= len(combos_high)

    def test_all_combos_under_max(self):
        combos = generate_strength_combinations(3, 1.5, 0.5)
        for c in combos:
            assert sum(c) < 1.5


# ==================== replace_lora_strength ====================

class TestReplaceLoraStrength:
    def test_replaces_strength(self):
        text = "prompt <lora:mymodel:0.8> end"
        result = replace_lora_strength(text, "mymodel", 0.5)
        assert "<lora:mymodel:0.5>" in result
        assert "<lora:mymodel:0.8>" not in result

    def test_preserves_other_text(self):
        text = "before <lora:test:0.3> after"
        result = replace_lora_strength(text, "test", 0.7)
        assert result.startswith("before ")
        assert result.endswith(" after")

    def test_replaces_only_first_occurrence(self):
        text = "<lora:dup:0.5> middle <lora:dup:0.5>"
        result = replace_lora_strength(text, "dup", 0.9)
        assert result.count("<lora:dup:0.9>") == 1
        assert result.count("<lora:dup:0.5>") == 1

    def test_formats_to_one_decimal(self):
        text = "<lora:model:0.5>"
        result = replace_lora_strength(text, "model", 0.333)
        assert "<lora:model:0.3>" in result

    def test_no_match_unchanged(self):
        text = "no loras here"
        result = replace_lora_strength(text, "missing", 0.5)
        assert result == text


# ==================== create_permutations ====================

class TestCreatePermutations:
    def test_generates_correct_count(self):
        text = "<lora:a:0.5> <lora:b:0.5>"
        loras = [("a", "0.5"), ("b", "0.5")]
        combos = [(0.1, 0.2), (0.3, 0.4)]
        result = create_permutations(text, loras, combos)
        assert len(result) == 2

    def test_applies_correct_strengths(self):
        text = "<lora:a:0.5>"
        loras = [("a", "0.5")]
        combos = [(0.7,)]
        result = create_permutations(text, loras, combos)
        assert "<lora:a:0.7>" in result[0]

    def test_empty_combinations(self):
        text = "<lora:a:0.5>"
        loras = [("a", "0.5")]
        result = create_permutations(text, loras, [])
        assert result == []

    def test_preserves_non_lora_text(self):
        text = "masterpiece, <lora:style:0.5>, best quality"
        loras = [("style", "0.5")]
        combos = [(0.3,)]
        result = create_permutations(text, loras, combos)
        assert "masterpiece," in result[0]
        assert "best quality" in result[0]


# ==================== lora_variants (integration) ====================

class TestLoraVariantsIntegration:
    def test_produces_permutations(self):
        text = "<lora:model:0.5>"
        result = lora_variants(text, 1.0, 0.7)
        assert len(result) > 0
        for perm in result:
            assert "<lora:model:" in perm

    def test_respects_strength_max(self):
        text = "<lora:a:0.5> <lora:b:0.5>"
        result = lora_variants(text, 0.5, 0.3)
        for perm in result:
            loras = extract_loras(perm)
            total = sum(float(s) for _, s in loras)
            assert total < 0.5 + 0.01  # small tolerance for float

    def test_no_loras_returns_original(self):
        text = "a prompt with no loras"
        result = lora_variants(text, 1.0, 0.7)
        # With 0 loras, product gives [()], so 1 permutation = original text
        assert len(result) == 1
        assert result[0] == text


# ==================== Constants ====================

class TestConstants:
    def test_strength_total_default(self):
        assert STRENGTH_TOTAL == 1.0

    def test_strength_max_individual_default(self):
        assert STRENGTH_MAX_INDIVIDUAL == 0.7
