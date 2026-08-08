# Tests: video_combine

## Overview
Test suite for `tools/video_combine.py` - a Tkinter tool for combining videos using ffmpeg with speed adjustment and first-frame clipping.

## Test Files

### `test_video_combine.py`
- **has_audio** - returns true/false based on ffprobe output, uses ffprobe from ffmpeg path, fallback ffprobe, whitespace-only stdout
- **TqdmToText** - write non-empty, write empty ignored, flush does nothing
- **build_atempo_chain** - normal speed, 2x, over 2x chains, 8x, half speed, quarter speed chains

## Running
```bash
pytest tools/VIDEO_combine/tests/ -v
```
