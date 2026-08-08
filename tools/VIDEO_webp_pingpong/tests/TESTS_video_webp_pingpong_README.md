# Tests - video_webp_pingpong

## Overview
Unit tests for `tools/video_webp_pingpong.py`, covering extracted pure logic for pingpong frame/duration sequencing, output path computation, and duration unification.

## Test Files
- `test_video_webp_pingpong.py` - 14 tests covering frame mirroring, duration mirroring, output path logic (same dir and subfolder), and duration unification from fps/overall duration

## Running
```bash
python -m pytest tools/VIDEO_webp_pingpong/tests -v
```
