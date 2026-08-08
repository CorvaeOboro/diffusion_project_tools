# Tests: image_text_prompt_tools

## Overview
Test suite for `tools/image_text_prompt_tools.py` - a PyQt5 tool for parsing, combining, balancing, and simplifying Stable Diffusion image metadata prompts.

## Test Files

### `test_image_text_prompt_tools.py`
- **parse_parameters** - full parameters, prompt only, prompt+negative, null chars removed, empty string, multiline prompt, lora without negative
- **reconstruct_parameters** - replaces all fields, appends missing negative/lora/TI hashes, null chars removed, roundtrip parse+reconstruct
- **Constants** - ERROR_LOG_FILE, ROUNDING_DECIMAL_PLACE, REPLACE_UNDERSCORES
- **_write_error_log** - writes to file, appends multiple entries

## Running
```bash
pytest tools/IMAGE_text_prompt_tools/tests/ -v
```
