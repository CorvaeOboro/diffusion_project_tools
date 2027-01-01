# Tests: VIDEO_clip_marker

## Overview
Test suite for `tools/VIDEO_clip_marker/VIDEO_clip_marker.py` - a Tkinter/OpenCV video review tool for setting timeline markers and exporting clips around those markers.

## Test Files

### `test_video_clip_marker.py` (55 tests)
- **Module metadata** - required dataview frontmatter fields, spaced `STATUS:: working`, required region markers, balanced short region names, removal of legacy section dividers
- **Contextual naming** - contextual constants and values, stale generic instance names removed
- **CLIP_MARKER_VIDEO_EXTENSIONS** - contains common formats, is a tuple
- **get_marker_json_path** - correct path generation, extension stripping, directory preservation
- **save_markers_to_json / load_markers_from_json** - creates JSON, reads+sorts markers, empty file handling, corrupt JSON, roundtrip, empty markers
- **get_update_delay_ms** - 30fps/60fps at various speeds, zero fps fallback, minimum 1ms
- **Navigation** - next/prev wrap-around, increment/decrement, empty file list safety
- **Toggle Play/Pause** - play->pause, pause->play
- **on_speed_change** - sets speed, clamps low/high, invalid input defaults
- **Scrub State** - scrub start pauses, scrub end restores/stays paused
- **Formatting and ruler** - timecode formatting, negative clamping, ruler labels, tick interval selection
- **Timeline mapping** - frame/x roundtrip and x clamping
- **Seek and markers** - seek clamping/render coalescing, marker jumping, nearest-marker deletion constraints
- **Preview proxy** - cache key sensitivity, downscaled proxy frame count/size, cancellation cleanup, bad-source errors

## Fixtures (`conftest.py`)
- `tmp_dir` - clean temp directory
- `marker_json_file` - sample marker JSON file
- `fake_video_path` - fake .mp4 file on disk

## Running
```bash
venv\Scripts\python.exe -m pytest tools/VIDEO_clip_marker/tests -q
```
