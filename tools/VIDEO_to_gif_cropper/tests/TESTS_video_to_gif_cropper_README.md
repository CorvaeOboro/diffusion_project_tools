# Tests: video_to_gif_cropper

## Overview
Test suite for `tools/video_to_gif_cropper.py` - a Tkinter tool for cropping video regions and exporting as GIF or WebP animations.

## Test Files

### `test_video_to_gif_cropper.py`
- **Constants** - VIDEO_EXTENSIONS, DEFAULT_THRESHOLD, DEFAULT_DELAY_MS, DEFAULT_FIRST/LAST_DELAY_MS, DEFAULT_GIF_COLORS/OPTIMIZE/DITHER, DEFAULT_WEBP_QUALITY/LOSSLESS
- **compute_diff** - identical, completely different, None returns 1, partial difference
- **apply_crop** - no crop returns full, valid crop, clamps to frame, tiny crop returns full

## Running
```bash
pytest tools/VIDEO_to_gif_cropper/tests/ -v
```
