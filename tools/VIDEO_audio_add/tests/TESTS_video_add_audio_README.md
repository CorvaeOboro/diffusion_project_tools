# Tests: video_add_audio

## Overview
Test suite for `tools/video_add_audio.py` - a tool to add audio to video files using ffmpeg/ffprobe, with both CLI and PyQt5 GUI modes.

## Test Files

### `test_video_add_audio.py`
- **run_ffmpeg** - returncode/stdout/stderr, log function calls, no log func, nonzero returncode
- **get_ffprobe_path** - derives ffprobe from ffmpeg path, fallback when ffprobe missing, non-ffmpeg path, None/empty input
- **get_video_duration_ffprobe** - parses duration float, returns None on error, logs duration and errors
- **get_video_codec_ffprobe** - returns lowercase codec, returns None on error, handles hevc
- **add_audio_to_video** - missing video/audio returns False, missing ffmpeg returns False, success path, ffmpeg error, duration failure, auto-generated output name, unknown codec defaults to libx264

## Fixtures (`conftest.py`)
- `tmp_dir` - clean temp directory
- `fake_video_file` - fake .mp4 file on disk
- `fake_audio_file` - fake .wav file on disk
- `fake_ffmpeg_dir` - fake ffmpeg.exe + ffprobe.exe pair

## Running
```bash
pytest tests/video_add_audio/ -v
```
