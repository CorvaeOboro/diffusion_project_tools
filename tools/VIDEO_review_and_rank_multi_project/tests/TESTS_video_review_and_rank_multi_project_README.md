# Tests - video_review_and_rank_multi_project

## Overview
Unit tests for `tools/video_review_and_rank_multi_project.py`, covering the `resolve_ffmpeg_path` function logic including environment variable, project-local, and fallback resolution.

## Test Files
- `test_video_review_and_rank_multi_project.py` - 7 tests covering ffmpeg path resolution with mocked file system checks

## Running
```bash
python -m pytest tools/VIDEO_review_and_rank_multi_project/tests -v
```
