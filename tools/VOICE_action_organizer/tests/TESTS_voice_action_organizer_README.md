# Tests - voice_action_organizer

## Overview
Unit tests for `tools/voice_action_organizer.py`, covering JSON action management, speech recognition matching, and utility functions.

## Test Files
- `test_json_management.py` - 19 tests covering action loading/normalization, JSON append, and action schema defaults
- `test_speech_matching.py` - 14 tests covering phonetic word matching, threshold filtering, and action execution (hotkey, folder, archive, move)
- `test_utilities.py` - 12 tests covering str_to_bool conversion, example JSON creation, Vosk model caching, and stdout redirector
- `test_metadata.py` - 10 tests covering dataview frontmatter fields, balanced uppercase region structure, contextual constant/instance naming, and removal of legacy section dividers

## Fixtures
- `conftest.py` - shared fixtures for sample actions, temp directories, and mock dependencies

## Running
```bash
python -m pytest tools/VOICE_action_organizer/tests -v
```
