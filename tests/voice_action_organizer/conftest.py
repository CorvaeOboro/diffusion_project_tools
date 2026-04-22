"""
Shared pytest fixtures for voice_action_organizer tests.
"""
import os
import sys
import json
import pytest
import tempfile
import shutil

# Ensure the project root is on sys.path so `from tools.X import Y` works
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


@pytest.fixture
def tmp_dir(tmp_path):
    """Provides a clean temporary directory that is auto-cleaned by pytest."""
    return tmp_path


@pytest.fixture
def sample_actions():
    """A list of sample action dicts matching the voice_action_organizer schema."""
    return [
        {
            "name": "Move_Test",
            "phonetic_words": ["move", "test"],
            "enabled": True,
            "hotkey": "",
            "path_start": "C:\\projects\\test\\",
            "path_end": "output",
            "backup": True,
            "press_hotkey": False,
            "is_folder_command": False
        },
        {
            "name": "Hotkey_Test",
            "phonetic_words": ["notepad", "open"],
            "enabled": True,
            "hotkey": "ctrl+N",
            "path_start": "",
            "path_end": "",
            "backup": False,
            "press_hotkey": True,
            "is_folder_command": False
        },
        {
            "name": "Disabled_Test",
            "phonetic_words": ["disabled"],
            "enabled": False,
            "hotkey": "",
            "path_start": "",
            "path_end": "",
            "backup": False,
            "press_hotkey": False,
            "is_folder_command": False
        },
        {
            "name": "Folder_Test",
            "phonetic_words": ["folder", "organize"],
            "enabled": True,
            "hotkey": "",
            "path_start": "",
            "path_end": "",
            "backup": False,
            "press_hotkey": False,
            "is_folder_command": True
        }
    ]


@pytest.fixture
def sample_json_file(tmp_path, sample_actions):
    """Creates a sample JSON actions file on disk and returns its path."""
    path = os.path.join(str(tmp_path), "test_actions.json")
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(sample_actions, f, indent=4)
    return path


@pytest.fixture
def empty_json_file(tmp_path):
    """Creates an empty JSON list file and returns its path."""
    path = os.path.join(str(tmp_path), "empty_actions.json")
    with open(path, 'w', encoding='utf-8') as f:
        json.dump([], f)
    return path


@pytest.fixture
def invalid_json_file(tmp_path):
    """Creates a file with invalid JSON content and returns its path."""
    path = os.path.join(str(tmp_path), "invalid.json")
    with open(path, 'w', encoding='utf-8') as f:
        f.write("{not valid json!!!")
    return path


@pytest.fixture
def non_list_json_file(tmp_path):
    """Creates a JSON file containing a dict instead of a list."""
    path = os.path.join(str(tmp_path), "non_list.json")
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({"key": "value"}, f)
    return path


@pytest.fixture
def sample_csv_file(tmp_path):
    """Creates a sample CSV file for csv_to_json conversion testing."""
    path = os.path.join(str(tmp_path), "test_actions.csv")
    with open(path, 'w', encoding='utf-8') as f:
        f.write("name,phonetic,enabled,hotkey,path_start,path_end,backup,press_hotkey,is_folder_command\n")
        f.write("CSV_Move,csv move,true,,C:\\csv\\path,csv_output,true,false,false\n")
        f.write("CSV_Hotkey,csv hotkey,true,ctrl+S,,,false,true,false\n")
    return path


@pytest.fixture
def sample_files_in_dir(tmp_path):
    """Creates a few sample files in a temp directory for move/archive testing."""
    files = []
    for name in ["file_a.txt", "file_b.png", "file_c.doc"]:
        path = tmp_path / name
        path.write_text(f"content of {name}", encoding='utf-8')
        files.append(str(path))
    return files
