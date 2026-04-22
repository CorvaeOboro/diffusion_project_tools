"""
Tests for utility functions in voice_action_organizer.py:
- str_to_bool
- create_example_json
- StdoutRedirector
- get_vosk_model (lazy loading)
"""
import os
import sys
import json
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# We need to mock the heavy third-party imports before importing the module
from unittest.mock import MagicMock, patch

# Mock all Windows/audio/speech dependencies so the module can import on any platform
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
    """Mock all third-party modules so tests can run without them installed."""
    for mod_name, mock_obj in MOCK_MODULES.items():
        monkeypatch.setitem(sys.modules, mod_name, mock_obj)
    # Ensure Levenshtein.ratio returns a float for matching tests
    sys.modules['Levenshtein'].ratio = lambda a, b: 1.0 if a == b else 0.0
    yield


def _import_module():
    """Import voice_action_organizer after mocks are in place."""
    import importlib
    if 'tools.voice_action_organizer' in sys.modules:
        importlib.reload(sys.modules['tools.voice_action_organizer'])
    else:
        importlib.import_module('tools.voice_action_organizer')
    return sys.modules['tools.voice_action_organizer']


# ==================== str_to_bool ====================

class TestStrToBool:
    def test_true_values(self):
        mod = _import_module()
        for val in ['true', 'True', 'TRUE', 'yes', 'Yes', '1', 'on', 'ON', 'enabled', 'ENABLED']:
            assert mod.str_to_bool(val) is True, f"Expected True for '{val}'"

    def test_false_values(self):
        mod = _import_module()
        for val in ['false', 'False', '0', 'off', 'no', 'disabled', '', 'random']:
            assert mod.str_to_bool(val) is False, f"Expected False for '{val}'"

    def test_non_string_input(self):
        mod = _import_module()
        assert mod.str_to_bool(True) is True
        assert mod.str_to_bool(1) is True
        assert mod.str_to_bool(0) is False
        assert mod.str_to_bool(None) is False


# ==================== create_example_json ====================

class TestCreateExampleJson:
    def test_creates_valid_json_file(self, tmp_path):
        mod = _import_module()
        out_path = str(tmp_path / "example.json")
        mod.create_example_json(out_path)

        assert os.path.exists(out_path)
        with open(out_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        assert isinstance(data, list)
        assert len(data) == 2

    def test_example_json_has_required_keys(self, tmp_path):
        mod = _import_module()
        out_path = str(tmp_path / "example.json")
        mod.create_example_json(out_path)

        with open(out_path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        required_keys = {'name', 'phonetic_words', 'enabled', 'hotkey',
                         'path_start', 'path_end', 'backup', 'press_hotkey',
                         'is_folder_command'}
        for action in data:
            assert required_keys.issubset(action.keys()), f"Missing keys in {action}"

    def test_example_json_move_action(self, tmp_path):
        mod = _import_module()
        out_path = str(tmp_path / "example.json")
        mod.create_example_json(out_path)

        with open(out_path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        move_action = data[0]
        assert move_action['name'] == "Move_Example"
        assert move_action['press_hotkey'] is False
        assert move_action['backup'] is True

    def test_example_json_hotkey_action(self, tmp_path):
        mod = _import_module()
        out_path = str(tmp_path / "example.json")
        mod.create_example_json(out_path)

        with open(out_path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        hotkey_action = data[1]
        assert hotkey_action['name'] == "Hotkey_Example"
        assert hotkey_action['press_hotkey'] is True
        assert hotkey_action['hotkey'] == "ctrl+N"


# ==================== get_vosk_model ====================

class TestGetVoskModel:
    def test_returns_none_when_path_missing(self, tmp_path):
        mod = _import_module()
        # Reset cached model
        mod._vosk_model = None
        result = mod.get_vosk_model(model_path=str(tmp_path / "nonexistent_model"))
        assert result is None

    def test_caches_model_on_success(self, tmp_path):
        mod = _import_module()
        mod._vosk_model = None
        # Create fake model directory
        model_dir = tmp_path / "fake_model"
        model_dir.mkdir()

        # Patch Model on the already-imported module (name was bound at import)
        fake_model = MagicMock()
        mock_model_cls = MagicMock(return_value=fake_model)
        with patch.object(mod, 'Model', mock_model_cls):
            result = mod.get_vosk_model(model_path=str(model_dir))
            assert result is fake_model
            # Second call should return cached value
            result2 = mod.get_vosk_model()
            assert result2 is fake_model
            # Model constructor should only be called once
            mock_model_cls.assert_called_once()

        # Cleanup
        mod._vosk_model = None


# ==================== StdoutRedirector ====================

class TestStdoutRedirector:
    def test_write_inserts_text(self):
        mod = _import_module()
        mock_widget = MagicMock()
        redirector = mod.StdoutRedirector(mock_widget)

        redirector.write("hello world")
        mock_widget.insert.assert_called_once()
        mock_widget.see.assert_called_once()

    def test_flush_does_not_raise(self):
        mod = _import_module()
        mock_widget = MagicMock()
        redirector = mod.StdoutRedirector(mock_widget)
        # flush should be a no-op
        redirector.flush()
