# Tests: tensor_tools_all

## Overview
Test suite for `tools/tensor_tools_all.py` - a multi-tool for interacting with tensor diffusion models (CivitAI info retrieval, file sorting by type/category, and duplicate removal).

## Test Files

### `test_utilities.py`
- **FileStats** - dataclass defaults, custom values, mutability
- **get_extension_from_url** - PNG/JPG/WebP/MP4 URLs, query params, missing extension
- **get_extension_from_content_type** - MIME type mapping, charset suffix, unknown types
- **get_full_size_image_url** - width param replacement, preservation of URL structure
- **is_valid_image_header** - PNG/JPG/GIF magic byte detection, unknown headers, missing files
- **TextRedirector** - write/insert/see calls, flush no-op
- **OutputMultiplexer** - multi-stream write, flush, validation errors, partial failure resilience, non-string conversion

### `test_hashing.py`
- **compute_sha256_civitai** - correct hash, progress callback, empty file, determinism
- **get_file_hash_category** - correct hash, missing file raises
- **load_folder_hashes / save_folder_hashes** - load existing, missing file, corrupt JSON, save/create, empty dict skip, roundtrip
- **get_file_hash_with_storage** - compute + cache, cache hit on unchanged file, recompute on size change, no-cache mode, missing file

### `test_duplicates.py`
- **group_files_by_size** - grouping, empty list, single file, progress callback, missing file
- **filter_potential_duplicates** - filtering unique sizes, stats accuracy, no duplicates, all duplicates, empty dict
- **get_file_priority** - tuple return, suffix detection `(1)`-`(4)`, missing file fallback, name length comparison
- **find_duplicate_files** - finds real duplicates, no false positives on unique files, progress callback
- **delete_duplicate_files** - deletes duplicates keeping one, empty input, progress callback

### `test_sorting.py`
- **find_all_preview_files** - finds PNG/JPG/MP4/WebM previews, empty when none, ignores non-preview files
- **find_associated_file_category** - finds info file, returns None when missing, list of suffixes, first match priority, string suffix
- **load_json_safely_category** - valid JSON, empty file raises, invalid JSON raises, missing file raises, nested structure
- **sort_files_by_category** - NSFW -> subfolder, POI -> subfolder, clean model skipped, empty/missing dir, missing info file, progress callback

### `test_civitai.py`
- **get_model_info_by_hash** - 200 response, 404/500 returns None, request exception, correct URL, User-Agent header
- **get_preview_image** - downloads first image, skips NSFW, no images key, empty list, stops after success, retries on failure
- **scan_civitai_models** - empty dir, skips VAE files, processes new models, uses existing info, progress callback

## Fixtures (`conftest.py`)
- `tmp_dir` - clean temp directory
- `sample_safetensors_file` - fake .safetensors file
- `sample_civitai_info` - sample .civitai.info JSON
- `duplicate_files` - two identical + one different file
- `hash_storage_file` - sample 00_hashes.json
- `sample_image_files` - PNG/JPG/GIF/unknown header files

## Running
```bash
pytest tools/TENSOR_tools_all/tests/ -v
```
