# Tests: lora_variants

## Overview
Test suite for `tools/lora_variants.py` - generates all LORA strength permutations for Stable Diffusion prompts, keeping total strength under a configurable maximum.

## Test Files

### `test_lora_variants.py`
- **extract_loras** - single/multiple/no LORAs, empty string, integer/decimal strengths, names with underscores/hyphens
- **generate_strength_combinations** - single/two/zero LORAs, low max reduces combos, all combos under max
- **replace_lora_strength** - replaces strength, preserves text, first occurrence only, one decimal format, no match unchanged
- **create_permutations** - correct count, correct strengths, empty combos, preserves non-LORA text
- **lora_variants (integration)** - produces permutations, respects strength max, no LORAs returns original
- **Constants** - STRENGTH_TOTAL, STRENGTH_MAX_INDIVIDUAL defaults

## Running
```bash
pytest tools/LORA_variants/tests/ -v
```
