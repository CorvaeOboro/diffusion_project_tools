# Tests - image_review_and_rank

## Overview
Unit tests for `tools/image_review_and_rank.py`, covering extracted pure logic for image cycling, subfolder path generation, image file filtering, frontmatter metadata, region structure, and the contextual image-extension constant.

## Test Files
- `test_image_review_and_rank.py` - 13 tests covering cycle_image_index wrapping, subfolder path construction, and image extension filtering
- `test_expanded.py` - 39 tests covering module metadata, region structure, dead-code regressions, initialization, rendering deduplication, extension constants, cycling edge cases, and filtering behavior

## Running
```bash
python -m pytest tools/IMAGE_review_and_rank/tests -v
```
