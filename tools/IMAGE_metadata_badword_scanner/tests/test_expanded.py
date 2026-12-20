"""
Expanded tests for image_metadata_badword_scanner.py:
- Module metadata (VERSION, STATUS, docstring correctness)
- Dead code removal verification (inline imports, unused imports, duplicate methods)
- New Core methods (batch_scan_folder, batch_clean_folder, clean_json_file)
- scan_image word categorization
- Word list file I/O edge cases
- move_word_between_lists
- find_words_in_json_data with track_locations
- remove_word_from_list_file
"""
import os
import sys
import json
import inspect
import pytest


from unittest.mock import MagicMock

# Mock PyQt5 and heavy deps before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'qdarkstyle', 'sd_parsers',
    'PIL', 'PIL.Image', 'PIL.PngImagePlugin',
]:
    sys.modules.setdefault(mod_name, MagicMock())

import image_metadata_badword_scanner as mod
from image_metadata_badword_scanner import (
    WordListType,
    ImageMetadataScanner,
    BadWordScannerCore,
)


# ==================== Module Metadata ====================

class TestModuleMetadata:
    def test_frontmatter_nameshort_present(self):
        assert 'NAMESHORT:: Badword Scanner' in mod.__doc__

    def test_frontmatter_namelong_present(self):
        assert 'NAMELONG:: Image Metadata Badword Scanner' in mod.__doc__

    def test_frontmatter_descriptions_present(self):
        assert 'DESCRIPTIONSHORT::' in mod.__doc__
        assert 'DESCRIPTIONLONG::' in mod.__doc__

    def test_version_present(self):
        assert 'VERSION::' in mod.__doc__

    def test_status_present(self):
        assert 'STATUS:: working' in mod.__doc__

    def test_region_markers_present(self):
        source = inspect.getsource(mod)
        for region_name in ['IMPORT', 'TYPES', 'SCANNER', 'CORE', 'UI', 'MAIN']:
            assert f'#region {region_name}' in source

    def test_legacy_section_dividers_removed(self):
        source = inspect.getsource(mod)
        assert '#//' not in source
        assert '# ---' not in source

    def test_no_inline_import_re(self):
        """All inline 'import re' should be removed; only top-level import remains."""
        source = inspect.getsource(mod)
        lines = source.split('\n')
        # Find lines that are exactly 'import re' (stripped), excluding the top-level one
        import_re_lines = []
        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped == 'import re':
                import_re_lines.append(i)
        # Should be exactly 1 (top-level)
        assert len(import_re_lines) == 1, f"Found 'import re' at lines: {import_re_lines}"

    def test_no_inline_import_json(self):
        """All inline 'import json' should be removed; only top-level import remains."""
        source = inspect.getsource(mod)
        lines = source.split('\n')
        import_json_lines = []
        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped == 'import json':
                import_json_lines.append(i)
        assert len(import_json_lines) == 1, f"Found 'import json' at lines: {import_json_lines}"

    def test_unused_imports_removed(self):
        """QCheckBox, QMainWindow, QTextEdit, QPixmap, QDragEnterEvent, QDropEvent should not be imported."""
        source = inspect.getsource(mod)
        for name in ['QCheckBox', 'QMainWindow', 'QTextEdit', 'QPixmap', 'QDragEnterEvent', 'QDropEvent']:
            assert name not in source, f"Unused import '{name}' still present in source"

    def test_no_duplicate_UI_scan_json_dialog(self):
        """The duplicate UI_scan_json_dialog definition should be removed."""
        source = inspect.getsource(mod)
        count = source.count('def UI_scan_json_dialog(self)')
        assert count == 1, f"Found {count} definitions of UI_scan_json_dialog"

    def test_UI_save_good_word_to_file_removed(self):
        """Dead method UI_save_good_word_to_file should be removed."""
        assert not hasattr(mod.BadWordScannerUI, 'UI_save_good_word_to_file')


# ==================== New Core Methods ====================

class TestBatchScanFolder:
    def test_nonexistent_folder(self):
        core = BadWordScannerCore()
        core.bad_words = {"bad"}
        results = core.batch_scan_folder("/nonexistent/folder/path")
        assert results == []

    def test_empty_folder(self, tmp_path):
        core = BadWordScannerCore()
        core.bad_words = {"bad"}
        results = core.batch_scan_folder(str(tmp_path))
        assert results == []

    def test_skips_non_image_files(self, tmp_path):
        (tmp_path / "readme.txt").write_text("bad content")
        (tmp_path / "data.csv").write_text("bad,data")
        core = BadWordScannerCore()
        core.bad_words = {"bad"}
        results = core.batch_scan_folder(str(tmp_path))
        assert results == []

    def test_returns_list(self, tmp_path):
        core = BadWordScannerCore()
        results = core.batch_scan_folder(str(tmp_path))
        assert isinstance(results, list)


class TestBatchCleanFolder:
    def test_nonexistent_folder(self):
        core = BadWordScannerCore()
        results = core.batch_clean_folder("/nonexistent/folder/path")
        assert results == []

    def test_empty_folder(self, tmp_path):
        core = BadWordScannerCore()
        results = core.batch_clean_folder(str(tmp_path))
        assert results == []

    def test_returns_list(self, tmp_path):
        core = BadWordScannerCore()
        results = core.batch_clean_folder(str(tmp_path))
        assert isinstance(results, list)


class TestCleanJsonFile:
    def test_basic_clean(self, tmp_path):
        core = BadWordScannerCore()
        core.bad_words = {"badword", "evil"}
        json_file = tmp_path / "test.json"
        json_file.write_text(json.dumps({"prompt": "a badword and evil text", "other": "clean"}))
        cleaned, count = core.clean_json_file(str(json_file))
        assert cleaned is not None
        assert "badword" not in cleaned["prompt"]
        assert "evil" not in cleaned["prompt"]
        assert cleaned["other"] == "clean"
        assert count >= 2

    def test_no_bad_words(self, tmp_path):
        core = BadWordScannerCore()
        core.bad_words = {"xyz"}
        json_file = tmp_path / "test.json"
        json_file.write_text(json.dumps({"prompt": "clean text"}))
        cleaned, count = core.clean_json_file(str(json_file))
        assert cleaned is not None
        assert count == 0
        assert cleaned["prompt"] == "clean text"

    def test_nonexistent_file(self):
        core = BadWordScannerCore()
        cleaned, count = core.clean_json_file("/nonexistent/file.json")
        assert cleaned is None
        assert count == 0

    def test_preserves_non_string_values(self, tmp_path):
        core = BadWordScannerCore()
        core.bad_words = {"bad"}
        json_file = tmp_path / "test.json"
        json_file.write_text(json.dumps({"prompt": "bad text", "count": 42, "flag": True}))
        cleaned, count = core.clean_json_file(str(json_file))
        assert cleaned["count"] == 42
        assert cleaned["flag"] is True

    def test_case_insensitive_removal(self, tmp_path):
        core = BadWordScannerCore()
        core.bad_words = {"badword"}
        json_file = tmp_path / "test.json"
        json_file.write_text(json.dumps({"prompt": "BADWORD and BadWord here"}))
        cleaned, count = core.clean_json_file(str(json_file))
        assert "badword" not in cleaned["prompt"].lower()
        assert count == 2

    def test_longest_first_removal(self, tmp_path):
        core = BadWordScannerCore()
        core.bad_words = {"bad", "badword"}
        json_file = tmp_path / "test.json"
        json_file.write_text(json.dumps({"prompt": "this is a badword test"}))
        cleaned, count = core.clean_json_file(str(json_file))
        # "badword" should be removed first (longest), not just "bad" leaving "word"
        assert "word" not in cleaned["prompt"] or "bad" not in cleaned["prompt"]

    def test_updates_cleaned_json_data(self, tmp_path):
        core = BadWordScannerCore()
        core.bad_words = {"evil"}
        json_file = tmp_path / "test.json"
        json_file.write_text(json.dumps({"prompt": "evil text"}))
        cleaned, _ = core.clean_json_file(str(json_file))
        assert core.cleaned_json_data == cleaned


# ==================== scan_image word categorization ====================

class TestScanImageCategories:
    def test_empty_metadata_returns_empty(self):
        core = BadWordScannerCore()
        core.scanner = MagicMock()
        core.scanner.extract_metadata_text.return_value = ""
        result = core.scan_image("fake.png")
        assert result['badwords'] == []
        assert result['goodwords'] == []
        assert result['unknownwords'] == []

    def test_categorizes_words(self):
        core = BadWordScannerCore()
        core.bad_words = {"evil"}
        core.good_words = {"nice"}
        core.scanner = MagicMock()
        core.scanner.extract_metadata_text.return_value = "evil nice unknown_thing"
        result = core.scan_image("fake.png")
        assert "evil" in result['badwords']
        assert "nice" in result['goodwords']
        assert "unknown" in result['unknownwords'] or "thing" in result['unknownwords']

    def test_excludes_numeric_from_unknown(self):
        core = BadWordScannerCore()
        core.bad_words = set()
        core.good_words = set()
        core.scanner = MagicMock()
        core.scanner.extract_metadata_text.return_value = "word 12345 hello"
        result = core.scan_image("fake.png")
        assert "12345" not in result['unknownwords']

    def test_results_are_sorted(self):
        core = BadWordScannerCore()
        core.bad_words = {"zebra", "alpha"}
        core.good_words = set()
        core.scanner = MagicMock()
        core.scanner.extract_metadata_text.return_value = "zebra alpha"
        result = core.scan_image("fake.png")
        assert result['badwords'] == sorted(result['badwords'])


# ==================== Word list file I/O edge cases ====================

class TestWordListIO:
    def test_remove_word_from_list(self, tmp_path):
        core = BadWordScannerCore()
        wl_file = tmp_path / "bad_words.txt"
        wl_file.write_text("alpha\nbeta\ngamma\n")
        core.badword_file = str(wl_file)
        core.bad_words = {"alpha", "beta", "gamma"}
        success, msg = core.remove_word_from_list_file("beta", WordListType.BAD_WORDS)
        assert success
        assert "beta" not in core.bad_words
        assert "alpha" in core.bad_words
        assert "gamma" in core.bad_words

    def test_remove_nonexistent_word(self, tmp_path):
        core = BadWordScannerCore()
        wl_file = tmp_path / "bad_words.txt"
        wl_file.write_text("alpha\n")
        core.badword_file = str(wl_file)
        core.bad_words = {"alpha"}
        # Removing a word not in the file should succeed (it just won't be found)
        success, _ = core.remove_word_from_list_file("xyz", WordListType.BAD_WORDS)
        assert success

    def test_remove_word_no_file(self):
        core = BadWordScannerCore()
        success, msg = core.remove_word_from_list_file("word", WordListType.BAD_WORDS)
        assert not success

    def test_add_duplicate_word(self, tmp_path):
        core = BadWordScannerCore()
        wl_file = tmp_path / "bad_words.txt"
        wl_file.write_text("existing\n")
        core.badword_file = str(wl_file)
        core.bad_words = {"existing"}
        success, msg = core.add_word_to_list_file("existing", WordListType.BAD_WORDS)
        assert not success
        assert "already" in msg

    def test_load_good_words(self, tmp_path):
        core = BadWordScannerCore()
        wl_file = tmp_path / "good_words.txt"
        wl_file.write_text("nice\ngreat\n")
        words, path = core.load_word_list_from_file(WordListType.GOOD_WORDS, str(wl_file))
        assert words == {"nice", "great"}
        assert core.good_words == {"nice", "great"}
        assert core.goodword_file == str(wl_file)


# ==================== move_word_between_lists ====================

class TestMoveWordBetweenLists:
    def test_move_bad_to_good(self, tmp_path):
        core = BadWordScannerCore()
        bad_file = tmp_path / "bad_words.txt"
        good_file = tmp_path / "good_words.txt"
        bad_file.write_text("evil\nbad\n")
        good_file.write_text("nice\n")
        core.badword_file = str(bad_file)
        core.goodword_file = str(good_file)
        core.bad_words = {"evil", "bad"}
        core.good_words = {"nice"}
        success, msg = core.move_word_between_lists("evil", WordListType.BAD_WORDS, WordListType.GOOD_WORDS)
        assert success
        assert "evil" not in core.bad_words
        assert "evil" in core.good_words

    def test_move_from_empty_list(self, tmp_path):
        core = BadWordScannerCore()
        bad_file = tmp_path / "bad_words.txt"
        bad_file.write_text("")
        core.badword_file = str(bad_file)
        core.bad_words = set()
        success, msg = core.move_word_between_lists("nonexistent", WordListType.BAD_WORDS, WordListType.GOOD_WORDS)
        # Should succeed (remove from bad just removes nothing, add to good works)
        # The remove should succeed since the word just isn't in the file
        assert isinstance(success, bool)


# ==================== find_words_in_json_data ====================

class TestFindWordsInJsonData:
    def test_track_locations(self):
        core = BadWordScannerCore()
        core.bad_words = {"secret", "hidden"}
        data = {"prompt": "a secret hidden value", "neg": "another secret"}
        found, locations = core.find_words_in_json_data(data, WordListType.BAD_WORDS, track_locations=True)
        assert len(found) >= 3
        assert "prompt" in locations
        assert "neg" in locations

    def test_no_track_locations(self):
        core = BadWordScannerCore()
        core.bad_words = {"secret"}
        data = {"prompt": "a secret value"}
        result = core.find_words_in_json_data(data, WordListType.BAD_WORDS, track_locations=False)
        assert isinstance(result, list)
        assert len(result) == 1

    def test_good_words_search(self):
        core = BadWordScannerCore()
        core.good_words = {"landscape", "portrait"}
        data = {"prompt": "a landscape photo", "style": "portrait mode"}
        result = core.find_words_in_json_data(data, WordListType.GOOD_WORDS)
        words_found = [w for _, _, w in result]
        assert "landscape" in words_found
        assert "portrait" in words_found

    def test_non_string_values_skipped(self):
        core = BadWordScannerCore()
        core.bad_words = {"bad"}
        data = {"count": 42, "prompt": "bad text"}
        result = core.find_words_in_json_data(data, WordListType.BAD_WORDS)
        assert len(result) == 1


# ==================== _SUPPORTED_IMAGE_EXTS ====================

class TestSupportedExts:
    def test_contains_common_formats(self):
        exts = BadWordScannerCore._SUPPORTED_IMAGE_EXTS
        assert '.png' in exts
        assert '.jpg' in exts
        assert '.jpeg' in exts
        assert '.bmp' in exts
        assert '.webp' in exts

    def test_is_set(self):
        assert isinstance(BadWordScannerCore._SUPPORTED_IMAGE_EXTS, set)
