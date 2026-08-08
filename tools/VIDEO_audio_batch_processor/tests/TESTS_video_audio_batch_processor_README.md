# Tests: video_audio_batch_processor

## Overview
Test suite for `tools/video_audio_batch_processor.py` - extracts audio from multimedia files, removes silence, normalizes loudness, and concatenates with gaps.

## Test Files

### `test_video_audio_batch_processor.py`
- **apply_fade_to_chunks** - same count returned, zero/negative fade passthrough, duration preserved, fade clamped to half duration, empty list
- **match_target_amplitude** - normalizes to target dBFS, boosts quiet, reduces loud
- **normalize_chunks** - all chunks similar loudness, single chunk, empty list
- **concatenate_chunks** - gap insertion, single chunk no gap, zero gap, three chunks, empty list
- **split_and_remove_silence** - splits on silence, no silence returns single chunk, all silence returns empty
- **extract_audio_to_wav** - correct ffmpeg args, raises on failure

## Fixtures (`conftest.py`)
- `tmp_dir` - clean temp directory

## Running
```bash
pytest tools/VIDEO_audio_batch_processor/tests/ -v
```
