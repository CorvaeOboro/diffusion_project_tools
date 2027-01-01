# Tests: video_editor_word_rating

## Overview
Test suite for `tools/video_editor_word_rating.py` - a PyQt5 video editor with timeline painting, word-level transcription, and filler-word flagging.

## Test Files

### `test_video_editor_word_rating.py` (35 tests)
- **_merge_regions** - merges adjacent same-type, keeps different types, overlapping, empty, single, non-adjacent, sorts by type
- **get_good_regions / get_bad_regions** - filters by type, scales by duration, empty cases
- **_export_filename** - contains date, preserves extension/directory/base name
- **SRT timestamp parsing** - simple, zero, hours, invalid, milliseconds
- **YouTube timestamp parsing** - simple, zero, large minutes, invalid
- **module metadata** - dataview frontmatter fields present, spaced `STATUS:: working` format,
  required regions present and balanced (all caps, under ten characters), no legacy section
  dividers, contextual variable names (`painted_regions`, `editor_media_player`, ...),
  stale generic names removed (`app`, `win`, `file`, `data`, `event`, ...), no single-letter
  assignments, attribute string references consistent (`getattr`/`hasattr` names match renamed
  attributes), word/transcript dict keys preserved

## Running
```bash
pytest tools/VIDEO_editor_word_rating/tests/ -v
```
