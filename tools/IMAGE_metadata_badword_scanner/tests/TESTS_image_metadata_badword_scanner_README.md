# Tests - image_metadata_badword_scanner

## Overview
Unit tests for `tools/image_metadata_badword_scanner.py`, covering `WordListType` enum, `ImageMetadataScanner` bad word matching, and `BadWordScannerCore` word list management and JSON cleaning.

## Test Files
- `test_image_metadata_badword_scanner.py` - 22 tests covering enum values, scanner initialization, bad word matching (case-insensitive, multiple positions), word list file I/O, and JSON cleaning

## Running
```bash
python -m pytest tools/IMAGE_metadata_badword_scanner/tests -v
```
