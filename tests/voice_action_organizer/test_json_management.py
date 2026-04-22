"""
Tests for JSON management functions in voice_action_organizer.py:
- load_actions
- append_to_json
- Action normalization and defaults
"""
import os
import sys
import json
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock

# Mock all Windows/audio/speech dependencies
MOCK_MODULES = {
    'vosk': MagicMock(),
    'pyautogui': MagicMock(),
    'win32com': MagicMock(),
    'win32com.client': MagicMock(),
    'win32gui': MagicMock(),
    'sounddevice': MagicMock(),
    'pyttsx3': MagicMock(),
    'Levenshtein': MagicMock(),
}


@pytest.fixture(autouse=True)
def mock_third_party(monkeypatch):
    for mod_name, mock_obj in MOCK_MODULES.items():
        monkeypatch.setitem(sys.modules, mod_name, mock_obj)
    sys.modules['Levenshtein'].ratio = lambda a, b: 1.0 if a == b else 0.0
    yield


def _import_module():
    import importlib
    if 'tools.voice_action_organizer' in sys.modules:
        importlib.reload(sys.modules['tools.voice_action_organizer'])
    else:
        importlib.import_module('tools.voice_action_organizer')
    return sys.modules['tools.voice_action_organizer']


# ==================== load_actions ====================

class TestLoadActions:
    def test_load_valid_json(self, sample_json_file):
        mod = _import_module()
        result = mod.load_actions(sample_json_file)
        assert isinstance(result, list)
        assert len(result) == 4

    def test_load_returns_normalized_actions(self, sample_json_file):
        mod = _import_module()
        result = mod.load_actions(sample_json_file)
        required_keys = {'name', 'phonetic_words', 'enabled', 'hotkey',
                         'path_start', 'path_end', 'backup', 'press_hotkey',
                         'is_folder_command'}
        for action in result:
            assert required_keys.issubset(action.keys())

    def test_load_missing_file_returns_empty(self, tmp_path):
        mod = _import_module()
        result = mod.load_actions(str(tmp_path / "nonexistent.json"))
        assert result == []

    def test_load_empty_list_json(self, empty_json_file):
        mod = _import_module()
        result = mod.load_actions(empty_json_file)
        assert result == []

    def test_load_invalid_json_returns_empty(self, invalid_json_file):
        mod = _import_module()
        result = mod.load_actions(invalid_json_file)
        assert result == []

    def test_load_non_list_json_returns_empty(self, non_list_json_file):
        mod = _import_module()
        result = mod.load_actions(non_list_json_file)
        assert result == []

    def test_load_sets_global_actions(self, sample_json_file):
        mod = _import_module()
        mod.load_actions(sample_json_file)
        assert len(mod.actions) == 4

    def test_load_default_path_uses_JSON_DATA(self, tmp_path, sample_actions):
        mod = _import_module()
        # Write to default path
        json_path = str(tmp_path / "voice_action_organizer.json")
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(sample_actions, f)
        mod.JSON_DATA = json_path
        result = mod.load_actions()
        assert len(result) == 4

    def test_normalization_adds_missing_keys(self, tmp_path):
        """Actions with missing keys should get defaults filled in."""
        mod = _import_module()
        minimal = [{"name": "Minimal"}]
        path = str(tmp_path / "minimal.json")
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(minimal, f)

        result = mod.load_actions(path)
        assert len(result) == 1
        action = result[0]
        assert action['name'] == "Minimal"
        assert action['phonetic_words'] == []
        assert action['enabled'] is True
        assert action['hotkey'] == ''
        assert action['path_start'] == ''
        assert action['path_end'] == ''
        assert action['backup'] is False
        assert action['press_hotkey'] is False
        assert action['is_folder_command'] is False

    def test_normalization_preserves_explorer_folder(self, tmp_path):
        mod = _import_module()
        data = [{"name": "WithFolder", "explorer_folder": "C:\\my\\folder"}]
        path = str(tmp_path / "explorer.json")
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f)

        result = mod.load_actions(path)
        assert result[0].get('explorer_folder') == "C:\\my\\folder"

    def test_normalization_skips_non_dict_entries(self, tmp_path):
        mod = _import_module()
        data = [{"name": "Valid"}, "not_a_dict", 42, None]
        path = str(tmp_path / "mixed.json")
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f)

        result = mod.load_actions(path)
        assert len(result) == 1
        assert result[0]['name'] == "Valid"


# ==================== append_to_json ====================

class TestAppendToJson:
    def test_append_to_existing(self, sample_json_file):
        mod = _import_module()
        new_actions = [{"name": "Appended", "phonetic_words": ["append"],
                        "enabled": True, "hotkey": "", "path_start": "",
                        "path_end": "", "backup": False, "press_hotkey": False,
                        "is_folder_command": False}]
        mod.append_to_json(new_actions, sample_json_file)

        with open(sample_json_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        assert len(data) == 5  # 4 original + 1 appended
        assert data[-1]['name'] == "Appended"

    def test_append_to_empty(self, empty_json_file):
        mod = _import_module()
        new_actions = [{"name": "First"}]
        mod.append_to_json(new_actions, empty_json_file)

        with open(empty_json_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        assert len(data) == 1

    def test_append_preserves_existing(self, sample_json_file):
        mod = _import_module()
        # Read original names
        with open(sample_json_file, 'r', encoding='utf-8') as f:
            original = json.load(f)
        original_names = [a['name'] for a in original]

        mod.append_to_json([{"name": "New"}], sample_json_file)

        with open(sample_json_file, 'r', encoding='utf-8') as f:
            updated = json.load(f)
        updated_names = [a['name'] for a in updated]

        for name in original_names:
            assert name in updated_names


# ==================== Action Schema Validation ====================

class TestActionSchema:
    def test_action_enabled_defaults_to_true(self, tmp_path):
        mod = _import_module()
        data = [{"name": "NoEnabled"}]
        path = str(tmp_path / "schema.json")
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        result = mod.load_actions(path)
        assert result[0]['enabled'] is True

    def test_action_backup_defaults_to_false(self, tmp_path):
        mod = _import_module()
        data = [{"name": "NoBackup"}]
        path = str(tmp_path / "schema.json")
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        result = mod.load_actions(path)
        assert result[0]['backup'] is False

    def test_action_press_hotkey_defaults_to_false(self, tmp_path):
        mod = _import_module()
        data = [{"name": "NoHotkey"}]
        path = str(tmp_path / "schema.json")
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        result = mod.load_actions(path)
        assert result[0]['press_hotkey'] is False

    def test_action_is_folder_command_defaults_to_false(self, tmp_path):
        mod = _import_module()
        data = [{"name": "NoFolder"}]
        path = str(tmp_path / "schema.json")
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        result = mod.load_actions(path)
        assert result[0]['is_folder_command'] is False

    def test_phonetic_words_preserved(self, tmp_path):
        mod = _import_module()
        data = [{"name": "Words", "phonetic_words": ["alpha", "bravo", "charlie"]}]
        path = str(tmp_path / "schema.json")
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        result = mod.load_actions(path)
        assert result[0]['phonetic_words'] == ["alpha", "bravo", "charlie"]

    def test_boolean_fields_preserved(self, tmp_path):
        mod = _import_module()
        data = [{"name": "Bools", "enabled": False, "backup": True,
                 "press_hotkey": True, "is_folder_command": True}]
        path = str(tmp_path / "schema.json")
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        result = mod.load_actions(path)
        assert result[0]['enabled'] is False
        assert result[0]['backup'] is True
        assert result[0]['press_hotkey'] is True
        assert result[0]['is_folder_command'] is True
