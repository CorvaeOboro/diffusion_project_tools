# Tests - VIDEO_music_sync

## Overview
Unit tests for `tools/VIDEO_music_sync.py`, covering `SyncPoint` and `SyncResult` dataclasses, `apply_offset` audio manipulation, `trim_or_pad_to_duration` length adjustment, and `_positive_float` argument validation.

## Test Files
- `test_VIDEO_music_sync.py` - 15 tests covering dataclass creation/serialization, audio offset padding/trimming with numpy arrays, and CLI argument type validation

## Running
```bash
python -m pytest tools/VIDEO_music_sync/tests -v
```
