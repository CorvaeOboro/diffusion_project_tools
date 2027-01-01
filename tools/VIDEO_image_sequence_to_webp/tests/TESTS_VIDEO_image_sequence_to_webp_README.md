# Tests - VIDEO_image_sequence_to_webp

## Overview
Unit tests for `tools/VIDEO_image_sequence_to_webp.py`, covering `natural_sort_key` sorting, `list_images_in_folder` file discovery, `WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS` constants, worker clamping logic, and module frontmatter/region metadata.

## Test Files
- `test_VIDEO_image_sequence_to_webp.py` - 18 tests covering natural sort key generation, folder scanning with extension filtering, and image extension constant validation
- `test_expanded.py` - 41 tests covering module metadata, natural_sort_key edge cases (unicode, leading zeros, consecutive numbers), list_images_in_folder edge cases (hidden files, uppercase extensions, mixed valid/invalid), extension constant properties, BuildWebPWorker clamping logic, and frontmatter/region metadata (dataview fields, spaced `STATUS:: working` format, balanced uppercase regions under ten characters, no legacy dividers, contextual constant/variable names, stale generic name removal, no single-letter assignments, renamed worker signals)

## Running
```bash
python -m pytest tools/VIDEO_image_sequence_to_webp/tests -v
```
