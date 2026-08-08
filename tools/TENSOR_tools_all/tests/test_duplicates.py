"""
Tests for duplicate file detection and removal in tensor_tools_all.py:
- group_files_by_size
- filter_potential_duplicates
- get_file_priority
- find_duplicate_files
- delete_duplicate_files
"""
import os
import sys
import time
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
    group_files_by_size,
    filter_potential_duplicates,
    get_file_priority,
    find_duplicate_files,
    delete_duplicate_files,
    FileStats,
)


# ==================== group_files_by_size ====================

class TestGroupFilesBySize:
    def test_groups_same_size_files(self, duplicate_files):
        result = group_files_by_size(duplicate_files)
        # file_a and file_a(1) have same content/size, file_b is different
        sizes_with_multiples = [s for s, files in result.items() if len(files) > 1]
        assert len(sizes_with_multiples) >= 1

    def test_empty_list(self):
        result = group_files_by_size([])
        assert result == {}

    def test_single_file(self, tmp_path):
        f = tmp_path / "solo.bin"
        f.write_bytes(b"solo content")
        result = group_files_by_size([str(f)])
        assert len(result) == 1

    def test_progress_callback(self, duplicate_files):
        cb = MagicMock()
        group_files_by_size(duplicate_files, progress_cb=cb)
        assert cb.call_count == len(duplicate_files)

    def test_handles_missing_file_gracefully(self, tmp_path):
        result = group_files_by_size([str(tmp_path / "nonexistent.bin")])
        # Should not crash; the missing file may be skipped
        assert isinstance(result, dict)


# ==================== filter_potential_duplicates ====================

class TestFilterPotentialDuplicates:
    def test_filters_unique_sizes(self):
        size_dict = {
            100: ["file1.bin"],
            200: ["file2.bin", "file3.bin"],
            300: ["file4.bin"],
        }
        dups, stats = filter_potential_duplicates(size_dict)
        assert 200 in dups
        assert 100 not in dups
        assert 300 not in dups

    def test_stats_total_files(self):
        size_dict = {
            100: ["f1"],
            200: ["f2", "f3"],
        }
        _, stats = filter_potential_duplicates(size_dict)
        assert stats.total_files == 3
        assert stats.unique_sizes == 2
        assert stats.potential_duplicates == 2

    def test_no_duplicates(self):
        size_dict = {100: ["f1"], 200: ["f2"], 300: ["f3"]}
        dups, stats = filter_potential_duplicates(size_dict)
        assert len(dups) == 0
        assert stats.potential_duplicates == 0

    def test_all_duplicates(self):
        size_dict = {100: ["f1", "f2", "f3"]}
        dups, stats = filter_potential_duplicates(size_dict)
        assert 100 in dups
        assert stats.potential_duplicates == 3

    def test_empty_dict(self):
        dups, stats = filter_potential_duplicates({})
        assert len(dups) == 0
        assert stats.total_files == 0


# ==================== get_file_priority ====================

class TestGetFilePriority:
    def test_returns_tuple(self, tmp_path):
        f = tmp_path / "normal.safetensors"
        f.write_bytes(b"content")
        result = get_file_priority(str(f))
        assert isinstance(result, tuple)
        assert len(result) == 3

    def test_no_suffix_preferred(self, tmp_path):
        # File without (1) suffix should have has_suffix=False
        f = tmp_path / "clean.safetensors"
        f.write_bytes(b"content")
        _, has_suffix, _ = get_file_priority(str(f))
        assert has_suffix is False

    def test_suffix_detected(self, tmp_path):
        f = tmp_path / "model(1).safetensors"
        f.write_bytes(b"content")
        _, has_suffix, _ = get_file_priority(str(f))
        assert has_suffix is True

    def test_various_suffixes_detected(self, tmp_path):
        for i in range(1, 5):
            f = tmp_path / f"model({i}).safetensors"
            f.write_bytes(b"content")
            _, has_suffix, _ = get_file_priority(str(f))
            assert has_suffix is True, f"Expected (${i}) suffix to be detected"

    def test_missing_file_returns_infinity(self, tmp_path):
        mtime, has_suffix, name_len = get_file_priority(str(tmp_path / "missing.bin"))
        assert mtime == float('inf')
        assert has_suffix is True

    def test_shorter_name_preferred(self, tmp_path):
        f_short = tmp_path / "a.bin"
        f_short.write_bytes(b"x")
        f_long = tmp_path / "a_very_long_name.bin"
        f_long.write_bytes(b"x")
        _, _, len_short = get_file_priority(str(f_short))
        _, _, len_long = get_file_priority(str(f_long))
        assert len_short < len_long


# ==================== find_duplicate_files ====================

class TestFindDuplicateFiles:
    def test_finds_duplicates(self, duplicate_files):
        # Group by size first
        size_dict = group_files_by_size(duplicate_files)
        # Filter to only potential duplicates
        dup_sizes = {s: files for s, files in size_dict.items() if len(files) > 1}
        folder_hashes = {}
        duplicates, stats = find_duplicate_files(dup_sizes, folder_hashes, store_hashes=False)
        # Should find at least one duplicate group
        total_dup_groups = sum(len(groups) for groups in duplicates.values())
        assert total_dup_groups >= 1

    def test_no_duplicates_when_all_unique(self, tmp_path):
        files = []
        for i in range(3):
            f = tmp_path / f"unique_{i}.bin"
            f.write_bytes(f"unique content {i}".encode())
            files.append(str(f))
        size_dict = group_files_by_size(files)
        dup_sizes = {s: fs for s, fs in size_dict.items() if len(fs) > 1}
        folder_hashes = {}
        duplicates, stats = find_duplicate_files(dup_sizes, folder_hashes, store_hashes=False)
        total_dup_groups = sum(len(groups) for groups in duplicates.values())
        assert total_dup_groups == 0

    def test_progress_callback(self, duplicate_files):
        size_dict = group_files_by_size(duplicate_files)
        dup_sizes = {s: files for s, files in size_dict.items() if len(files) > 1}
        folder_hashes = {}
        cb = MagicMock()
        find_duplicate_files(dup_sizes, folder_hashes, store_hashes=False, progress_cb=cb)
        if dup_sizes:
            assert cb.call_count > 0


# ==================== delete_duplicate_files ====================

class TestDeleteDuplicateFiles:
    def test_deletes_duplicates_keeps_one(self, tmp_path):
        content = b"duplicate content here"
        f1 = tmp_path / "original.safetensors"
        f1.write_bytes(content)
        # Ensure f2 has a later mtime
        time.sleep(0.05)
        f2 = tmp_path / "original(1).safetensors"
        f2.write_bytes(content)

        duplicates = {
            str(tmp_path): [[str(f1), str(f2)]]
        }
        folder_hashes = {}
        deleted = delete_duplicate_files(duplicates, folder_hashes, store_hashes=False)
        assert deleted == 1
        # One file should remain
        remaining = [f for f in [str(f1), str(f2)] if os.path.exists(f)]
        assert len(remaining) == 1

    def test_no_duplicates_no_deletions(self):
        folder_hashes = {}
        deleted = delete_duplicate_files({}, folder_hashes, store_hashes=False)
        assert deleted == 0

    def test_progress_callback(self, tmp_path):
        content = b"dup cb test"
        f1 = tmp_path / "a.bin"
        f1.write_bytes(content)
        time.sleep(0.05)
        f2 = tmp_path / "a(1).bin"
        f2.write_bytes(content)
        duplicates = {str(tmp_path): [[str(f1), str(f2)]]}
        folder_hashes = {}
        cb = MagicMock()
        delete_duplicate_files(duplicates, folder_hashes, store_hashes=False, progress_cb=cb)
        assert cb.call_count > 0
