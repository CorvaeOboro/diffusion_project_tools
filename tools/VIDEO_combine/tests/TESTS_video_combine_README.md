# Tests: video_combine

## Overview
Test suite for `tools/video_combine.py` - a Tkinter tool for combining videos using ffmpeg with speed adjustment and first-frame clipping.

## Test Files

### `test_video_combine.py` (37 tests)
- **has_audio** - returns true/false based on ffprobe output, uses ffprobe from ffmpeg path, fallback ffprobe, whitespace-only stdout
- **TqdmToText** - write non-empty, write empty ignored, flush does nothing
- **build_atempo_chain** - normal speed, 2x, over 2x chains, 8x, half speed, quarter speed chains
- **run_ffmpeg** - success/failure return, error logging with `ffmpeg_step_description`, stderr truncation, capture_output usage
- **browse_folder / browse_ffmpeg** - entry updated on selection, unchanged on cancel
- **module structure** - main function exists, no GUI at import, frontmatter VERSION/STATUS
- **module metadata** - dataview frontmatter fields present, spaced `STATUS:: working` format,
  required regions present and balanced (all caps, under ten characters), no legacy section
  dividers, contextual variable names (`combine_settings`, `combine_log_callback`, ...),
  stale generic names removed (`log`, `settings`, `command`, `msg`, ...), no single-letter
  assignments, no `shutil.rmtree` recursive delete, settings dict keys preserved

## Running
```bash
pytest tools/VIDEO_combine/tests/ -v
```
