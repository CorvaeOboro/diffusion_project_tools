"""
Tests for hashing and hash storage functions in tensor_tools_all.py:
- compute_sha256_civitai
- get_file_hash_category
- get_file_hash_sorting (chunked reads)
- load_folder_hashes / save_folder_hashes
- get_file_hash_with_storage
"""
import os
import sys
import json
import hashlib
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock
sys.modules.setdefault('tkinter', MagicMock())
sys.modules.setdefault('tkinter.filedialog', MagicMock())
sys.modules.setdefault('tkinter.ttk', MagicMock())
sys.modules.setdefault('tkinter.scrolledtext', MagicMock())

from tools.tensor_tools_all import (
    compute_sha256_civitai,
    get_file_hash_category,
    get_file_hash_sorting,
    load_folder_hashes,
    save_folder_hashes,
    get_file_hash_with_storage,
    HASH_STORAGE_FILENAME,
)


# ==================== compute_sha256_civitai ====================

class TestComputeSha256Civitai:
    def test_returns_correct_hash(self, tmp_path):
        content = b"test file content for hashing"
        f = tmp_path / "test.safetensors"
        f.write_bytes(content)
        expected = hashlib.sha256(content).hexdigest()
        assert compute_sha256_civitai(str(f)) == expected

    def test_progress_callback_called(self, tmp_path):
        content = b"x" * 200000
        f = tmp_path / "big.safetensors"
        f.write_bytes(content)
        cb = MagicMock()
        compute_sha256_civitai(str(f), progress_cb=cb)
        assert cb.call_count > 0

    def test_empty_file(self, tmp_path):
        f = tmp_path / "empty.safetensors"
        f.write_bytes(b"")
        expected = hashlib.sha256(b"").hexdigest()
        assert compute_sha256_civitai(str(f)) == expected

    def test_deterministic(self, tmp_path):
        content = b"consistent content"
        f = tmp_path / "det.safetensors"
        f.write_bytes(content)
        h1 = compute_sha256_civitai(str(f))
        h2 = compute_sha256_civitai(str(f))
        assert h1 == h2


# ==================== get_file_hash_category ====================

class TestGetFileHashCategory:
    def test_returns_correct_hash(self, tmp_path):
        content = b"category hash test"
        f = tmp_path / "cat.safetensors"
        f.write_bytes(content)
        expected = hashlib.sha256(content).hexdigest()
        assert get_file_hash_category(str(f)) == expected

    def test_raises_on_missing_file(self, tmp_path):
        with pytest.raises(Exception):
            get_file_hash_category(str(tmp_path / "nonexistent.bin"))


# ==================== load_folder_hashes / save_folder_hashes ====================

class TestFolderHashStorage:
    def test_load_existing_hashes(self, hash_storage_file):
        folder_path, expected_data = hash_storage_file
        loaded = load_folder_hashes(folder_path)
        assert loaded == expected_data

    def test_load_missing_file_returns_empty(self, tmp_path):
        loaded = load_folder_hashes(str(tmp_path / "nonexistent_folder"))
        assert loaded == {}

    def test_load_corrupt_json_returns_empty(self, tmp_path):
        hash_file = tmp_path / HASH_STORAGE_FILENAME
        hash_file.write_text("{invalid json!!!", encoding='utf-8')
        loaded = load_folder_hashes(str(tmp_path))
        assert loaded == {}

    def test_save_creates_file(self, tmp_path):
        hashes = {"file.safetensors": {"hash": "abc", "size": 100, "modified": 1.0}}
        save_folder_hashes(str(tmp_path), hashes)
        hash_file = tmp_path / HASH_STORAGE_FILENAME
        assert hash_file.exists()
        with open(str(hash_file), 'r', encoding='utf-8') as f:
            loaded = json.load(f)
        assert loaded == hashes

    def test_save_empty_dict_does_nothing(self, tmp_path):
        save_folder_hashes(str(tmp_path), {})
        hash_file = tmp_path / HASH_STORAGE_FILENAME
        assert not hash_file.exists()

    def test_roundtrip(self, tmp_path):
        hashes = {
            "a.safetensors": {"hash": "aaa", "size": 10, "modified": 100.0},
            "b.safetensors": {"hash": "bbb", "size": 20, "modified": 200.0},
        }
        save_folder_hashes(str(tmp_path), hashes)
        loaded = load_folder_hashes(str(tmp_path))
        assert loaded == hashes


# ==================== get_file_hash_with_storage ====================

class TestGetFileHashWithStorage:
    def test_computes_and_caches_hash(self, tmp_path):
        content = b"cacheable content"
        f = tmp_path / "cached.safetensors"
        f.write_bytes(content)
        folder_hashes = {}
        result = get_file_hash_with_storage(str(f), folder_hashes, store_hashes=True)
        expected = hashlib.sha256(content).hexdigest()
        assert result == expected
        # Verify it was stored in the cache
        assert str(tmp_path) in folder_hashes
        assert "cached.safetensors" in folder_hashes[str(tmp_path)]
        cached = folder_hashes[str(tmp_path)]["cached.safetensors"]
        assert cached["hash"] == expected
        assert cached["size"] == len(content)

    def test_returns_cached_hash_when_file_unchanged(self, tmp_path):
        content = b"unchanged content"
        f = tmp_path / "unchanged.safetensors"
        f.write_bytes(content)
        stat = os.stat(str(f))
        folder_hashes = {
            str(tmp_path): {
                "unchanged.safetensors": {
                    "hash": "cached_hash_value",
                    "size": stat.st_size,
                    "modified": stat.st_mtime,
                }
            }
        }
        result = get_file_hash_with_storage(str(f), folder_hashes, store_hashes=True)
        assert result == "cached_hash_value"

    def test_recomputes_when_size_changed(self, tmp_path):
        content = b"original content"
        f = tmp_path / "changed.safetensors"
        f.write_bytes(content)
        folder_hashes = {
            str(tmp_path): {
                "changed.safetensors": {
                    "hash": "stale_hash",
                    "size": 1,  # wrong size
                    "modified": os.stat(str(f)).st_mtime,
                }
            }
        }
        result = get_file_hash_with_storage(str(f), folder_hashes, store_hashes=True)
        expected = hashlib.sha256(content).hexdigest()
        assert result == expected

    def test_no_caching_when_store_false(self, tmp_path):
        content = b"no cache content"
        f = tmp_path / "nocache.safetensors"
        f.write_bytes(content)
        folder_hashes = {}
        result = get_file_hash_with_storage(str(f), folder_hashes, store_hashes=False)
        expected = hashlib.sha256(content).hexdigest()
        assert result == expected
        assert str(tmp_path) not in folder_hashes

    def test_returns_empty_string_on_missing_file(self, tmp_path):
        folder_hashes = {}
        result = get_file_hash_with_storage(
            str(tmp_path / "missing.safetensors"), folder_hashes, store_hashes=True
        )
        assert result == ""


# ==================== get_file_hash_sorting (chunked) ====================

class TestGetFileHashSorting:
    def test_returns_correct_hash(self, tmp_path):
        content = b"sorting hash test content"
        f = tmp_path / "sort.safetensors"
        f.write_bytes(content)
        expected = hashlib.sha256(content).hexdigest()
        assert get_file_hash_sorting(str(f)) == expected

    def test_matches_category_hash(self, tmp_path):
        """get_file_hash_sorting and get_file_hash_category should produce identical results."""
        content = b"cross-function consistency check"
        f = tmp_path / "cross.safetensors"
        f.write_bytes(content)
        assert get_file_hash_sorting(str(f)) == get_file_hash_category(str(f))

    def test_handles_large_file(self, tmp_path):
        """Verify chunked reading works for files larger than one chunk (65536 bytes)."""
        content = b"x" * 200000
        f = tmp_path / "large.safetensors"
        f.write_bytes(content)
        expected = hashlib.sha256(content).hexdigest()
        assert get_file_hash_sorting(str(f)) == expected

    def test_empty_file(self, tmp_path):
        f = tmp_path / "empty.safetensors"
        f.write_bytes(b"")
        expected = hashlib.sha256(b"").hexdigest()
        assert get_file_hash_sorting(str(f)) == expected
