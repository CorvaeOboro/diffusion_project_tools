"""
Tests for speech matching and action execution logic in voice_action_organizer.py:
- process_recognized_speech
- execute_action
"""
import os
import sys
import json
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock, patch, call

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
    yield


def _import_module():
    import importlib
    if 'tools.voice_action_organizer' in sys.modules:
        importlib.reload(sys.modules['tools.voice_action_organizer'])
    else:
        importlib.import_module('tools.voice_action_organizer')
    return sys.modules['tools.voice_action_organizer']


# ==================== process_recognized_speech ====================

class TestProcessRecognizedSpeech:
    def test_exact_match_triggers_action(self):
        mod = _import_module()
        # Set up Levenshtein to return 1.0 for exact match
        sys.modules['Levenshtein'].ratio = lambda a, b: 1.0 if a == b else 0.0

        mod.actions = [
            {'name': 'Test_Action', 'phonetic_words': ['hello'],
             'enabled': True, 'press_hotkey': False, 'hotkey': '',
             'is_folder_command': False, 'path_start': '', 'path_end': '',
             'backup': False}
        ]

        with patch.object(mod, 'execute_action') as mock_exec:
            mod.process_recognized_speech("hello")
            mock_exec.assert_called_once()
            assert mock_exec.call_args[0][0]['name'] == 'Test_Action'

    def test_no_match_does_not_trigger(self):
        mod = _import_module()
        sys.modules['Levenshtein'].ratio = lambda a, b: 0.0

        mod.actions = [
            {'name': 'Test_Action', 'phonetic_words': ['hello'],
             'enabled': True, 'press_hotkey': False, 'hotkey': '',
             'is_folder_command': False, 'path_start': '', 'path_end': '',
             'backup': False}
        ]

        with patch.object(mod, 'execute_action') as mock_exec:
            mod.process_recognized_speech("xyz")
            mock_exec.assert_not_called()

    def test_disabled_action_not_triggered(self):
        mod = _import_module()
        sys.modules['Levenshtein'].ratio = lambda a, b: 1.0 if a == b else 0.0

        mod.actions = [
            {'name': 'Disabled', 'phonetic_words': ['hello'],
             'enabled': False, 'press_hotkey': False, 'hotkey': '',
             'is_folder_command': False, 'path_start': '', 'path_end': '',
             'backup': False}
        ]

        with patch.object(mod, 'execute_action') as mock_exec:
            mod.process_recognized_speech("hello")
            mock_exec.assert_not_called()

    def test_below_threshold_not_triggered(self):
        mod = _import_module()
        # Similarity just below threshold
        sys.modules['Levenshtein'].ratio = lambda a, b: 0.5
        mod.MATCH_THRESHOLD = 0.7

        mod.actions = [
            {'name': 'Low_Match', 'phonetic_words': ['hello'],
             'enabled': True, 'press_hotkey': False, 'hotkey': '',
             'is_folder_command': False, 'path_start': '', 'path_end': '',
             'backup': False}
        ]

        with patch.object(mod, 'execute_action') as mock_exec:
            mod.process_recognized_speech("halo")
            mock_exec.assert_not_called()

    def test_above_threshold_triggers(self):
        mod = _import_module()
        sys.modules['Levenshtein'].ratio = lambda a, b: 0.85
        mod.MATCH_THRESHOLD = 0.7

        mod.actions = [
            {'name': 'Close_Match', 'phonetic_words': ['hello'],
             'enabled': True, 'press_hotkey': False, 'hotkey': '',
             'is_folder_command': False, 'path_start': '', 'path_end': '',
             'backup': False}
        ]

        with patch.object(mod, 'execute_action') as mock_exec:
            mod.process_recognized_speech("helo")
            mock_exec.assert_called_once()

    def test_first_matching_action_wins(self):
        mod = _import_module()
        sys.modules['Levenshtein'].ratio = lambda a, b: 1.0 if a == b else 0.0

        mod.actions = [
            {'name': 'First', 'phonetic_words': ['test'],
             'enabled': True, 'press_hotkey': False, 'hotkey': '',
             'is_folder_command': False, 'path_start': '', 'path_end': '',
             'backup': False},
            {'name': 'Second', 'phonetic_words': ['test'],
             'enabled': True, 'press_hotkey': False, 'hotkey': '',
             'is_folder_command': False, 'path_start': '', 'path_end': '',
             'backup': False}
        ]

        with patch.object(mod, 'execute_action') as mock_exec:
            mod.process_recognized_speech("test")
            mock_exec.assert_called_once()
            assert mock_exec.call_args[0][0]['name'] == 'First'

    def test_multiple_phonetic_words(self):
        mod = _import_module()
        sys.modules['Levenshtein'].ratio = lambda a, b: 1.0 if a == b else 0.0

        mod.actions = [
            {'name': 'Multi', 'phonetic_words': ['alpha', 'bravo', 'charlie'],
             'enabled': True, 'press_hotkey': False, 'hotkey': '',
             'is_folder_command': False, 'path_start': '', 'path_end': '',
             'backup': False}
        ]

        with patch.object(mod, 'execute_action') as mock_exec:
            mod.process_recognized_speech("bravo")
            mock_exec.assert_called_once()

    def test_empty_actions_list(self):
        mod = _import_module()
        mod.actions = []
        with patch.object(mod, 'execute_action') as mock_exec:
            mod.process_recognized_speech("hello")
            mock_exec.assert_not_called()


# ==================== execute_action ====================

class TestExecuteAction:
    def test_hotkey_action(self):
        mod = _import_module()
        action = {
            'name': 'HotkeyTest', 'press_hotkey': True, 'hotkey': 'ctrl+S',
            'is_folder_command': False, 'path_start': '', 'path_end': '',
            'backup': False
        }
        with patch.object(mod, 'organize_file_into_folder') as mock_org, \
             patch.object(mod, 'move_file') as mock_move:
            mod.execute_action(action)
            sys.modules['pyautogui'].hotkey.assert_called_with('ctrl', 'S')
            mock_org.assert_not_called()

    def test_folder_command_action(self):
        mod = _import_module()
        action = {
            'name': 'FolderTest', 'press_hotkey': False, 'hotkey': '',
            'is_folder_command': True, 'path_start': '', 'path_end': '',
            'backup': False
        }
        with patch.object(mod, 'organize_file_into_folder') as mock_org, \
             patch.object(mod, 'move_file') as mock_move:
            mod.execute_action(action)
            mock_org.assert_called_once()
            mock_move.assert_not_called()

    def test_archive_action(self):
        mod = _import_module()
        action = {
            'name': 'archive', 'press_hotkey': False, 'hotkey': '',
            'is_folder_command': False, 'path_start': '', 'path_end': '',
            'backup': False
        }
        with patch.object(mod, 'archive_selected_files_to_local_backup') as mock_arch, \
             patch.object(mod, 'move_file') as mock_move:
            mod.execute_action(action)
            mock_arch.assert_called_once()
            mock_move.assert_not_called()

    def test_move_action(self):
        mod = _import_module()
        action = {
            'name': 'MoveTest', 'press_hotkey': False, 'hotkey': '',
            'is_folder_command': False, 'path_start': 'C:\\start',
            'path_end': 'end', 'backup': True
        }
        with patch.object(mod, 'move_file') as mock_move:
            mod.execute_action(action)
            mock_move.assert_called_once_with(
                'C:\\start', 'end', True,
                action_name='MoveTest', action_obj=action
            )

    def test_empty_hotkey_string_not_pressed(self):
        mod = _import_module()
        action = {
            'name': 'EmptyHotkey', 'press_hotkey': True, 'hotkey': '',
            'is_folder_command': False, 'path_start': '', 'path_end': '',
            'backup': False
        }
        sys.modules['pyautogui'].hotkey.reset_mock()
        with patch.object(mod, 'move_file'):
            mod.execute_action(action)
            sys.modules['pyautogui'].hotkey.assert_not_called()

    def test_folder_name_triggers_folder_command(self):
        mod = _import_module()
        action = {
            'name': 'folder', 'press_hotkey': False, 'hotkey': '',
            'is_folder_command': False, 'path_start': '', 'path_end': '',
            'backup': False
        }
        with patch.object(mod, 'organize_file_into_folder') as mock_org:
            mod.execute_action(action)
            mock_org.assert_called_once()
