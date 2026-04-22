"""
Tests for image_metadata_badword_scanner.py:
- WordListType enum
- ImageMetadataScanner.find_badword_matches
- BadWordScannerCore.clean_json
- BadWordScannerCore word list management
"""
import os
import sys
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock

# Mock PyQt5 and heavy deps before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'qdarkstyle', 'sd_parsers',
    'PIL', 'PIL.Image', 'PIL.PngImagePlugin',
]:
    sys.modules.setdefault(mod_name, MagicMock())

from tools.image_metadata_badword_scanner import (
    WordListType,
    ImageMetadataScanner,
    BadWordScannerCore,
)


# ==================== WordListType ====================

class TestWordListType:
    def test_bad_words_value(self):
        assert WordListType.BAD_WORDS.value == "bad"

    def test_good_words_value(self):
        assert WordListType.GOOD_WORDS.value == "good"


# ==================== ImageMetadataScanner ====================

class TestImageMetadataScanner:
    def test_init_empty(self):
        scanner = ImageMetadataScanner()
        assert scanner.bad_words == set()

    def test_init_with_words(self):
        scanner = ImageMetadataScanner(bad_words=["foo", "bar"])
        assert scanner.bad_words == {"foo", "bar"}

    def test_set_bad_words(self):
        scanner = ImageMetadataScanner()
        scanner.set_bad_words(["hello", "world"])
        assert scanner.bad_words == {"hello", "world"}

    def test_find_badword_matches_empty_text(self):
        scanner = ImageMetadataScanner(bad_words=["bad"])
        assert scanner.find_badword_matches("") == []

    def test_find_badword_matches_no_bad_words(self):
        scanner = ImageMetadataScanner()
        assert scanner.find_badword_matches("some text") == []

    def test_find_badword_matches_found(self):
        scanner = ImageMetadataScanner(bad_words=["bad", "evil"])
        matches = scanner.find_badword_matches("this is a bad and evil text")
        words = [w for w, _ in matches]
        assert "bad" in words
        assert "evil" in words

    def test_find_badword_matches_case_insensitive(self):
        scanner = ImageMetadataScanner(bad_words=["bad"])
        matches = scanner.find_badword_matches("This is BAD text")
        assert len(matches) == 1

    def test_find_badword_matches_multiple_positions(self):
        scanner = ImageMetadataScanner(bad_words=["bad"])
        matches = scanner.find_badword_matches("bad text with bad words")
        assert len(matches) == 1  # One word entry
        positions = matches[0][1]
        assert len(positions) == 2  # Found at 2 positions

    def test_find_badword_no_match(self):
        scanner = ImageMetadataScanner(bad_words=["xyz"])
        assert scanner.find_badword_matches("clean text here") == []


# ==================== BadWordScannerCore ====================

class TestBadWordScannerCore:
    def test_init(self):
        core = BadWordScannerCore()
        assert core.bad_words == set()
        assert core.good_words == set()

    def test_get_word_list_properties_bad(self):
        core = BadWordScannerCore()
        word_set, attr, filename = core._get_word_list_properties(WordListType.BAD_WORDS)
        assert attr == 'badword_file'
        assert filename == 'bad_words.txt'

    def test_get_word_list_properties_good(self):
        core = BadWordScannerCore()
        word_set, attr, filename = core._get_word_list_properties(WordListType.GOOD_WORDS)
        assert attr == 'goodword_file'
        assert filename == 'good_words.txt'

    def test_clean_json_removes_bad_words(self):
        core = BadWordScannerCore()
        core.bad_words = {"badword", "evil"}
        data = {"prompt": "a badword and evil text", "other": "clean"}
        cleaned = core.clean_json(data)
        assert "badword" not in cleaned["prompt"]
        assert "evil" not in cleaned["prompt"]
        assert cleaned["other"] == "clean"

    def test_clean_json_preserves_non_string(self):
        core = BadWordScannerCore()
        core.bad_words = {"bad"}
        data = {"prompt": "bad text", "count": "5"}
        cleaned = core.clean_json(data)
        assert cleaned["count"] == "5"

    def test_load_word_list_from_file(self, tmp_path):
        core = BadWordScannerCore()
        wl_file = tmp_path / "bad_words.txt"
        wl_file.write_text("alpha\nbeta\ngamma\n")
        words, path = core.load_word_list_from_file(WordListType.BAD_WORDS, str(wl_file))
        assert words == {"alpha", "beta", "gamma"}
        assert core.bad_words == {"alpha", "beta", "gamma"}

    def test_load_word_list_nonexistent(self):
        core = BadWordScannerCore()
        words, path = core.load_word_list_from_file(WordListType.BAD_WORDS, "/nonexistent/path.txt")
        assert words == set()
        assert path is None

    def test_add_word_to_list_file(self, tmp_path):
        core = BadWordScannerCore()
        wl_file = tmp_path / "bad_words.txt"
        wl_file.write_text("")
        core.badword_file = str(wl_file)
        success, msg = core.add_word_to_list_file("newword", WordListType.BAD_WORDS)
        assert success
        assert "newword" in wl_file.read_text()

    def test_add_empty_word_fails(self):
        core = BadWordScannerCore()
        success, msg = core.add_word_to_list_file("", WordListType.BAD_WORDS)
        assert not success

    def test_find_words_in_json_data(self):
        core = BadWordScannerCore()
        core.bad_words = {"secret"}
        data = {"prompt": "a secret value", "clean_key": "nothing"}
        found = core.find_words_in_json_data(data, WordListType.BAD_WORDS)
        assert len(found) == 1
        assert found[0][2] == "secret"
