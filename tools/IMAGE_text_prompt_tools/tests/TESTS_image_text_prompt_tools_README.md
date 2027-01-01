# Tests: image_text_prompt_tools

## Overview
Test suite for `tools/IMAGE_text_prompt_tools/image_text_prompt_tools.py` — a PyQt5 tool
for parsing, combining, balancing, and simplifying Stable Diffusion image metadata prompts,
with self-contained offline extraction of civitai jpeg metadata (utf-16be EXIF UserComment).

All tests run against the REAL module functions — no logic copies, no PyQt mocks.

## Test Files

### `test_image_text_prompt_tools.py` — pure logic
- **decode_exif_usercomment_bytes** — utf-16be/utf-16le/ascii detection, charset prefixes, null padding
- **parse_a1111_parameters_text** — full parameters, prompt only, null chars, multiline, empty
- **reconstruct_a1111_parameters_text** — field replacement, missing-field append, params-tail
  preservation, regression tests for the original backreference corruption bug
  (values with backslashes or leading digits)
- **simplify_prompt_text** — weight syntax, plain parens, square brackets, nested groups,
  empty segment cleanup, lora tags preserved
- **balance_prompt_text** — duplicate removal, emphasis-insensitive dedupe, lora dedupe,
  weight clamping, first-occurrence ordering
- **extract_image_generation_data** — synthetic pngs with/without parameters, plain jpgs,
  missing files

### `test_expanded.py` — real fixtures + window logic
- extraction from the two real civitai jpg fixtures (`fixtures/`, copies of the reference
  downloads): full-length prompts, webpage-fragment verification, civitai metadata json,
  named resources array (model names/versions/weights), params tail
- convert round-trip: civitai jpg data bridged into a png parameters chunk survives re-extraction
- MainWindow behavior on a real offscreen QApplication: field filling, copy-to-area leading
  comma regression, non-clobbering second loads, simplify/balance button flows,
  save-metadata writes an `_edited` copy and never touches the original

### `ui_smoke_check.py` — interactive smoke check (not pytest-collected)
Run manually: `venv\Scripts\python.exe tools\IMAGE_text_prompt_tools\tests\ui_smoke_check.py`

Drives the real window through load → extract → copy-to-area → balance → simplify →
convert → clipboard, capturing screenshots into `ui_test_output/`.
Uses `Qt.WA_DontShowOnScreen` with the real windows platform — NOT the `offscreen`
platform, which cannot rasterize fonts on Windows (see `_check_fonts.py`).

### `_check_*.py` — debug/provenance scripts
Small investigation scripts kept for provenance (font rendering discovery, extraction
checks). Not part of the test run.

## Running
```bash
venv\Scripts\python.exe -m pytest tools/IMAGE_text_prompt_tools/tests -q
```
(note: pytest also collects `test_expanded.py`; the `ui_smoke_check.py` is manual-only)
