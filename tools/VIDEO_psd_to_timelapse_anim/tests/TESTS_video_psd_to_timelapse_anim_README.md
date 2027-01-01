# Tests: video_psd_to_timelapse_anim

## Overview
Test suite for `tools/video_psd_to_timelapse_anim.py` - a tool for creating timelapse videos from PSD layers using Photoshop COM automation.

## Test Files

### `test_video_psd_to_timelapse_anim.py`
- **resolve_delete_frames_behavior** - yes/no/auto modes, webp/gif/webm, None defaults
- **compute_frame_difference_score** - identical, completely different, None frames, different shapes, partial
- **apply_similarity_interpolation** - disabled, None/single frame, identical no interp, different adds interp, zero max extra
- **TkinterConsole** - write calls callback, empty ignored, flush no error
- **Constants** - TIMELAPSE_FIRST_FRAME_HOLD_TIME, TIMELAPSE_LAST_FRAME_HOLD_TIME, TIMELAPSE_GIF_SPEED, TIMELAPSE_WEBM_FRAME_RATE, TIMELAPSE_PHOTOSHOP_EXPORT_JSX
- **Module metadata** - dataview frontmatter fields, balanced uppercase region structure, contextual constant/variable naming, removal of legacy section dividers, and unchanged CLI argument names

## Running
```bash
pytest tools/VIDEO_psd_to_timelapse_anim/tests/ -v
```
