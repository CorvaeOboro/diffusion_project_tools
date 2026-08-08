# Tests: video_place_in_image_composite

## Overview
Test suite for `tools/video_place_in_image_composite.py` - a Tkinter tool for compositing video onto image regions using template matching.

## Test Files

### `test_video_place_in_image_composite.py`
- **VideoCompositor init** - initial state, set_callbacks, set_callbacks none
- **auto_crop_frame** - all black returns full, content region crops correctly, full white returns full
- **load_image** - invalid path raises, load resets state
- **export_animation preconditions** - no homography raises, no image raises
- **find_match preconditions** - no image raises

## Running
```bash
pytest tools/VIDEO_place_in_image_composite/tests/ -v
```
