# Tests - video_review_and_rank_multi_project

## Overview
Unit tests for `tools/video_review_and_rank_multi_project.py`, covering the `resolve_ffmpeg_path` function logic including environment variable, project-local, and fallback resolution, plus module metadata, region structure, and naming-convention coverage.

## Test Files
- `test_video_review_and_rank_multi_project.py` - 16 tests covering ffmpeg path resolution with mocked file system checks, plus dataview frontmatter fields, balanced uppercase region structure, contextual constant/instance naming, removal of legacy section dividers, and settings key conventions

## Running
```bash
python -m pytest tools/VIDEO_review_and_rank_multi_project/tests -v
```
