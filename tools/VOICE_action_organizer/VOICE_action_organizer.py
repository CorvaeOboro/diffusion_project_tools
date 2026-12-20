"""
VOICE ACTION ORGANIZER - AUDIO HOTKEY
speech recognized by phonetic closeness to trigger "actions" windows operations for file organization
actions : organize > moving selected files in explorer to a targeted folder by voice action name
actions : archive > copy selected files to a "backup" folder in the same directory 
actions : 01 or 02 > move selected files to a folder named 01 or 02 in the same directory used for rating
actions : hotkey > trigger a hotkey 
JSON stores the different actions and their parameters 'voice_action_organizer.json'
by default all actioned files are stored to BACKUP folder 

this uses a local offline vosk model for speech recognition 
https://alphacephei.com/vosk/models  vosk-model-en-us-0.42-gigaspeech

VERSION:: 20260322
STATUS:: working
DESCRIPTIONSHORT:: Voice-recognized hotkey and file organization action trigger.
DESCRIPTIONLONG:: Offline Vosk speech recognition triggers configured actions by phonetic closeness: moving selected Explorer files to target folders, archiving copies to local backup folders, grouping files into same-named folders, and pressing configured hotkeys. Actions and parameters are stored in voice_action_organizer.json and edited through a dark Tkinter UI.
NAMESHORT:: Voice Organizer
NAMELONG:: Voice Action Organizer
"""

#region DOCS
# Actions: organize moves selected Explorer files to a targeted folder by voice
# action name; archive copies selected files to a "backup" folder in the same
# directory; 01/02 moves files to same-named rating folders; hotkey presses a
# configured hotkey. JSON stores the different actions and their parameters in
# 'voice_action_organizer.json'. By default actioned files are backed up to the
# BACKUP folder. Uses a local offline Vosk model for speech recognition:
# https://alphacephei.com/vosk/models  vosk-model-en-us-0.42-gigaspeech
#endregion

#region IMPORT
from vosk import Model, KaldiRecognizer # speech recognition works offline 
# keep this as a note for other libraries tried in the past
# import speech_recognition as sr  # removed , no longer using , doesnt work offline

import pyautogui
from threading import Thread, Lock
from datetime import datetime
from collections import defaultdict
import sys
import os
import shutil
from pathlib import Path
from typing import Optional, List, Dict, Any

import win32com.client # GET SELECTED FILES FROM WINDOWS EXPLORER 
import win32gui

import tkinter as tk # ui
from tkinter import ttk, scrolledtext, filedialog, Listbox
import csv # csv to json
import json # json stores the actions data
import Levenshtein  # For calculating string similarity
import queue  # For audio level monitoring
import sounddevice as sd  # For capturing audio
import numpy as np  # For audio processing
import pyttsx3  # For computer-generated voice feedback
import webbrowser  # For opening URLs

#endregion

#region CONST
# Ensure JSON is stored alongside this script, not relative to current working directory
VOICE_ORGANIZER_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
VOICE_ORGANIZER_JSON_DATA_PATH = os.path.join(VOICE_ORGANIZER_SCRIPT_DIR, 'voice_action_organizer.json')
VOICE_ORGANIZER_RECOGNITION_TIMEOUT_SECONDS = 3  # Default timeout in seconds
VOICE_ORGANIZER_MATCH_THRESHOLD = 0.7  # Minimum similarity score to consider a match
VOICE_ORGANIZER_AUDIO_LEVELS: queue.Queue = queue.Queue(maxsize=10)  # Queue to hold recent audio levels
VOICE_ORGANIZER_BACKUP_FOLDER_PATH = "C:/BACKUP/"
voice_organizer_actions: List[Dict[str, Any]] = []  # Initialize actions as a global variable
VOICE_ORGANIZER_FONT_NAME = "Arial"

#endregion

#region MODEL
# Vosk model lazy loading - deferred to first use to allow importing without model present
VOICE_ORGANIZER_DEFAULT_MODEL_PATH = "./vosk-model-en-us-0.42-gigaspeech"
_voice_organizer_vosk_model = None

def get_vosk_model(voice_organizer_model_path: Optional[str] = None):
    global _voice_organizer_vosk_model
    if _voice_organizer_vosk_model is None:
        resolved_vosk_model_path = voice_organizer_model_path or VOICE_ORGANIZER_DEFAULT_MODEL_PATH
        if not os.path.exists(resolved_vosk_model_path):
            print("Please download the model from https://alphacephei.com/vosk/models  vosk-model-en-us-0.42-gigaspeech into local folder with same name. more information on their github https://github.com/alphacep/vosk-api")
            return None
        _voice_organizer_vosk_model = Model(resolved_vosk_model_path)
    return _voice_organizer_vosk_model

#endregion

#region CSV
def create_example_json(example_json_file_path):
    example_voice_actions = [
        {
            "name": "Move_Example",
            "phonetic_words": ["move", "test"],
            "enabled": True,
            "hotkey": "",
            "path_start": "C:\\path\\to\\project\\",
            "path_end": "example",
            "backup": True,
            "press_hotkey": False,
            "is_folder_command": False
        },
        {
            "name": "Hotkey_Example",
            "phonetic_words": ["notepad", "open"],
            "enabled": True,
            "hotkey": "ctrl+N",
            "path_start": "",
            "path_end": "",
            "backup": False,
            "press_hotkey": True,
            "is_folder_command": False
        }
    ]

    with open(example_json_file_path, 'w', encoding='utf-8') as example_json_file_handle:
        json.dump(example_voice_actions, example_json_file_handle, indent=4)

def str_to_bool(raw_bool_value):
    recognized_true_values = ['true', 'yes', '1', 'on', 'enabled']
    return str(raw_bool_value).lower() in recognized_true_values

# CSV to JSON conversion with UI integration
def csv_to_json_ui():
    selected_csv_file_path = filedialog.askopenfilename(title="Select CSV File", filetypes=[("CSV files", "*.csv")])
    if not selected_csv_file_path:
        return  # User canceled the file selection

    converted_csv_actions = []
    with open(selected_csv_file_path, mode='r', encoding='utf-8') as csv_file_handle:
        csv_action_reader = csv.DictReader(csv_file_handle)
        for csv_action_row in csv_action_reader:
            converted_json_action = {
                "name": csv_action_row["name"],
                "phonetic_words": csv_action_row["phonetic"].split(","),
                "enabled": str_to_bool(csv_action_row.get("enabled", True)),
                "hotkey": csv_action_row["hotkey"],
                "path_start": csv_action_row.get("path_start", ""),
                "path_end": csv_action_row.get("path_end", ""),
                "backup": str_to_bool(csv_action_row.get("backup", True)),
                "press_hotkey": str_to_bool(csv_action_row.get("press_hotkey", True)),
                "is_folder_command": str_to_bool(csv_action_row.get("is_folder_command", False))
            }
            converted_csv_actions.append(converted_json_action)
            log_csv_to_json_conversion(csv_action_row, converted_json_action)

    # Prefer safe behavior without messagebox: append if file exists, else create new
    try:
        if os.path.exists(VOICE_ORGANIZER_JSON_DATA_PATH):
            append_to_json(converted_csv_actions, VOICE_ORGANIZER_JSON_DATA_PATH)
            print(f"Appended {len(converted_csv_actions)} actions to existing JSON: {VOICE_ORGANIZER_JSON_DATA_PATH}")
        else:
            with open(VOICE_ORGANIZER_JSON_DATA_PATH, 'w', encoding='utf-8') as csv_file_handle:
                json.dump(converted_csv_actions, csv_file_handle, indent=4)
            print(f"Created new JSON with {len(converted_csv_actions)} actions: {VOICE_ORGANIZER_JSON_DATA_PATH}")
    except Exception as csv_json_write_exception:
        print(f"Error writing JSON: {csv_json_write_exception}")

# Function to log CSV to JSON conversion
def log_csv_to_json_conversion(source_csv_row, converted_json_action):
    conversion_log_timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    conversion_log_message = f"{conversion_log_timestamp} - CSV Row: {source_csv_row} converted to JSON action: {converted_json_action}\n"
    with open("conversion_log.txt", "a", encoding='utf-8') as conversion_log_file_handle:
        conversion_log_file_handle.write(conversion_log_message)

def append_to_json(actions_to_append, target_json_file_path):
    existing_json_actions = load_actions(target_json_file_path)
    updated_json_actions = existing_json_actions + actions_to_append
    with open(target_json_file_path, 'w', encoding='utf-8') as target_json_file_handle:
        json.dump(updated_json_actions, target_json_file_handle, indent=4)

#endregion

#region EXPLORER
def get_foreground_explorer_path():
    # get the full path of the foreground Explorer window
    windows_shell_application = win32com.client.Dispatch("Shell.Application")
    shell_application_windows = windows_shell_application.Windows()

    foreground_window_handle = win32gui.GetForegroundWindow()
    
    for explorer_window in shell_application_windows:
        # Only consider Explorer windows
        if explorer_window.Name == "File Explorer":
            # Compare HWND values to find the foreground Explorer window
            if int(explorer_window.HWND) == foreground_window_handle:
                # Extract the full folder path
                foreground_explorer_full_path = explorer_window.LocationURL.replace('file:///', '').replace('/', '\\')
                return foreground_explorer_full_path
    return None

def get_selected_files():
    windows_shell_application = win32com.client.Dispatch("Shell.Application")
    explorer_windows = windows_shell_application.Windows()
    foreground_explorer_path = get_foreground_explorer_path()

    selected_explorer_file_paths = []
    if foreground_explorer_path:
        for explorer_window in explorer_windows:
            try:
                if explorer_window.LocationURL.startswith("file:"):
                    explorer_window_path = Path(explorer_window.LocationURL[8:].replace('/', '\\'))
                    if explorer_window_path == Path(foreground_explorer_path):
                        explorer_selected_items = explorer_window.Document.SelectedItems()
                        selected_explorer_file_paths.extend(explorer_selected_item.Path for explorer_selected_item in explorer_selected_items)
            except Exception as explorer_access_exception:
                print("Error accessing Explorer window:", explorer_access_exception)
    return selected_explorer_file_paths

#endregion

#region MOVE
# move files based on action parameters
def move_file(target_root_path, target_subfolder_path, backup_enabled, triggered_action_name=None, voice_action_data=None):
    selected_explorer_file_paths = get_selected_files()
    moved_file_paths = []
    # Determine folder to open if no files are selected
    fallback_explorer_folder_path = None
    if voice_action_data and isinstance(voice_action_data, dict):
        fallback_explorer_folder_path = voice_action_data.get('explorer_folder')
    if not fallback_explorer_folder_path:
        fallback_explorer_folder_path = target_root_path
    if not selected_explorer_file_paths:
        try:
            os.startfile(fallback_explorer_folder_path)
            if 'voice_organizer_app' in globals():
                voice_organizer_app.log_both(f"Opened folder: {fallback_explorer_folder_path}", f"No files selected. Opened: {fallback_explorer_folder_path}")
        except Exception as folder_open_exception:
            if 'voice_organizer_app' in globals():
                voice_organizer_app.log_both("Could not open folder.", f"Error opening {fallback_explorer_folder_path}: {folder_open_exception}")
        return
    for current_selected_filepath in selected_explorer_file_paths:
        current_selected_filepath = Path(current_selected_filepath)
        if not current_selected_filepath.is_file():
            continue
        # Create target path
        target_file_path = Path(target_root_path) / target_subfolder_path / current_selected_filepath.name
        os.makedirs(target_file_path.parent, exist_ok=True)
        # Create unique target path
        unique_target_counter = 1
        while target_file_path.exists():
            target_file_path = target_file_path.parent / f"{target_file_path.stem}_{unique_target_counter}{target_file_path.suffix}"
            unique_target_counter += 1
        # Move file
        shutil.move(str(current_selected_filepath), str(target_file_path))
        moved_file_paths.append(target_file_path)
        # Backup if enabled
        if backup_enabled:
            backup_root_folder_path = Path(VOICE_ORGANIZER_BACKUP_FOLDER_PATH)
            os.makedirs(backup_root_folder_path, exist_ok=True)
            backup_file_path = backup_root_folder_path / current_selected_filepath.name
            unique_backup_counter = 1
            while backup_file_path.exists():
                backup_file_path = backup_root_folder_path / f"{current_selected_filepath.stem}_{unique_backup_counter}{current_selected_filepath.suffix}"
                unique_backup_counter += 1
            shutil.copy2(str(target_file_path), str(backup_file_path))
    # Concise logging for UI
    if 'voice_organizer_app' in globals():
        concise_move_log_message = f"{len(moved_file_paths)} file{'s' if len(moved_file_paths)!=1 else ''} moved to {target_subfolder_path}" if moved_file_paths else "No files moved."
        full_move_log_message = f"Moved files: {[str(moved_file_path) for moved_file_path in moved_file_paths]}"
        voice_organizer_app.log_both(concise_move_log_message, full_move_log_message)

def organize_file_into_folder():
    selected_explorer_file_paths = get_selected_files()
    for selected_file_path in selected_explorer_file_paths:
        selected_file_path = Path(selected_file_path)
        if not selected_file_path.is_file():
            continue

        # Create a new folder in the same directory with the same name as the file
        created_folder_path = selected_file_path.with_suffix('')
        os.makedirs(created_folder_path, exist_ok=True)

        # Generate a unique file name if needed
        organized_file_path = created_folder_path / selected_file_path.name
        unique_organized_file_counter = 1
        while organized_file_path.exists():
            organized_file_path = created_folder_path / f"{selected_file_path.stem}_{unique_organized_file_counter}{selected_file_path.suffix}"
            unique_organized_file_counter += 1

        # Move the file into the newly created folder
        shutil.move(str(selected_file_path), str(organized_file_path))
        print(f"Moved {selected_file_path} to {organized_file_path}")

def archive_selected_files_to_local_backup():
    selected_explorer_file_paths = get_selected_files()
    if not selected_explorer_file_paths:
        if 'voice_organizer_app' in globals():
            voice_organizer_app.log_both("No files selected for backup.")
        return
    # Get the folder of the first selected file
    first_selected_file_folder_path = str(Path(selected_explorer_file_paths[0]).parent)
    archive_date_stamp = datetime.now().strftime("%Y%m%d")
    archive_folder_path = os.path.join(first_selected_file_folder_path, "backup", archive_date_stamp)
    os.makedirs(archive_folder_path, exist_ok=True)
    copied_archive_file_paths = []
    for selected_file_path in selected_explorer_file_paths:
        archive_source_file_path = Path(selected_file_path)
        if archive_source_file_path.is_file():
            destination_archive_file_path = os.path.join(archive_folder_path, archive_source_file_path.name)
            shutil.copy2(str(archive_source_file_path), destination_archive_file_path)
            copied_archive_file_paths.append(destination_archive_file_path)
    if 'voice_organizer_app' in globals():
        concise_archive_log_message = f"Archived {len(copied_archive_file_paths)} file{'s' if len(copied_archive_file_paths)!=1 else ''} to {archive_folder_path}" if copied_archive_file_paths else "No files archived."
        full_archive_log_message = f"Archived files: {[str(copied_archive_file_path) for copied_archive_file_path in copied_archive_file_paths]}"
        voice_organizer_app.log_both(concise_archive_log_message, full_archive_log_message)

#endregion

#region LISTEN
def listen_and_recognize():
    loaded_vosk_model = get_vosk_model()
    if loaded_vosk_model is None:
        print("Vosk model not available. Speech recognition disabled.")
        return
    vosk_speech_recognizer = KaldiRecognizer(loaded_vosk_model, 16000)
    speech_recognition_lock = Lock()

    def audio_callback(captured_audio_buffer, unused_audio_frame_count, unused_audio_time_info, audio_stream_status):
        if audio_stream_status:
            print(audio_stream_status, file=sys.stderr)
        captured_audio_samples = np.frombuffer(captured_audio_buffer, dtype=np.int16)
        if speech_recognition_lock.acquire(blocking=False):  # Try to acquire the lock
            try:
                if vosk_speech_recognizer.AcceptWaveform(captured_audio_samples.tobytes()):
                    recognition_result_data = json.loads(vosk_speech_recognizer.Result())
                    recognized_speech_text = recognition_result_data.get("text", "")
                    if recognized_speech_text:
                        print("Recognized:", recognized_speech_text)
                        process_recognized_speech(recognized_speech_text)
            finally:
                speech_recognition_lock.release()  # Release the lock

    with sd.InputStream(callback=audio_callback, dtype='int16', channels=1, samplerate=16000):
        print("Say something!")
        while True:
            sd.sleep(1000)

def process_recognized_speech(recognized_speech_text):
    # process recognized speech and trigger actions
    voice_action_triggered = False
    for voice_action_data in voice_organizer_actions:
        for phonetic_trigger_word in voice_action_data['phonetic_words']:
            phonetic_similarity_ratio = Levenshtein.ratio(recognized_speech_text, phonetic_trigger_word)
            if phonetic_similarity_ratio >= VOICE_ORGANIZER_MATCH_THRESHOLD and voice_action_data['enabled']:
                print(f"Action triggered: {voice_action_data['name']}")
                execute_action(voice_action_data)
                voice_action_triggered = True
                break
        if voice_action_triggered:
            break

#endregion

#region ACTIONS
# actions are hotkeys or move_files
def execute_action(voice_action_data):
    triggered_action_name = (voice_action_data.get('name') or '').strip()
    if voice_action_data.get('press_hotkey'):
        configured_hotkey_text = (voice_action_data.get('hotkey') or '').strip()
        if configured_hotkey_text:
            pyautogui.hotkey(*configured_hotkey_text.split('+'))
            if 'voice_organizer_app' in globals():
                voice_organizer_app.log_both(f"Hotkey '{configured_hotkey_text}' triggered.")
    if voice_action_data.get('is_folder_command') or triggered_action_name.lower() == "folder":
        organize_file_into_folder()
    elif triggered_action_name.lower() == "archive":
        archive_selected_files_to_local_backup()
    else:
        move_file(
            voice_action_data.get('path_start', ''),
            voice_action_data.get('path_end', ''),
            voice_action_data.get('backup', False),
            triggered_action_name=triggered_action_name,
            voice_action_data=voice_action_data
        )
    # TTS: Say back the action name if enabled
    try:
        if 'voice_organizer_app' in globals():
            voice_organizer_app.on_action_triggered(triggered_action_name)
    except Exception as tts_feedback_exception:
        print(f"TTS error: {tts_feedback_exception}")

def load_actions(actions_json_path: Optional[str] = None):
    # load actions from JSON file; if missing or invalid, return empty list and do not block UI
    global voice_organizer_actions
    resolved_actions_json_path = actions_json_path if actions_json_path is not None else VOICE_ORGANIZER_JSON_DATA_PATH
    try:
        if not os.path.exists(resolved_actions_json_path):
            voice_organizer_actions = []
            return voice_organizer_actions
        with open(resolved_actions_json_path, 'r', encoding='utf-8') as actions_json_file_handle:
            voice_organizer_actions = json.load(actions_json_file_handle)
            # Ensure it's a list
            if not isinstance(voice_organizer_actions, list):
                print(f"Invalid JSON structure in {resolved_actions_json_path}. Expected a list; got {type(voice_organizer_actions).__name__}. Starting with empty actions.")
                voice_organizer_actions = []
            else:
                normalized_voice_actions = []
                for raw_action_data in voice_organizer_actions:
                    if not isinstance(raw_action_data, dict):
                        continue
                    normalized_voice_action = {
                        'name': raw_action_data.get('name', ''),
                        'phonetic_words': raw_action_data.get('phonetic_words', []),
                        'enabled': raw_action_data.get('enabled', True),
                        'hotkey': raw_action_data.get('hotkey', ''),
                        'path_start': raw_action_data.get('path_start', ''),
                        'path_end': raw_action_data.get('path_end', ''),
                        'backup': raw_action_data.get('backup', False),
                        'press_hotkey': raw_action_data.get('press_hotkey', False),
                        'is_folder_command': raw_action_data.get('is_folder_command', False),
                    }
                    if raw_action_data.get('explorer_folder'):
                        normalized_voice_action['explorer_folder'] = raw_action_data.get('explorer_folder')
                    normalized_voice_actions.append(normalized_voice_action)
                voice_organizer_actions = normalized_voice_actions
    except json.JSONDecodeError as actions_load_exception:
        print(f"Error decoding JSON {resolved_actions_json_path}: {actions_load_exception}. Starting with empty actions.")
        voice_organizer_actions = []
    except Exception as actions_load_exception:
        print(f"Error loading actions from {resolved_actions_json_path}: {actions_load_exception}. Starting with empty actions.")
        voice_organizer_actions = []
    return voice_organizer_actions

#endregion

#region REDIR
class StdoutRedirector(object):
    def __init__(self, voice_organizer_output_text_widget):
        self.voice_organizer_output_text_widget = voice_organizer_output_text_widget

    def write(self, voice_organizer_output_text):
        self.voice_organizer_output_text_widget.insert(tk.END, voice_organizer_output_text)
        self.voice_organizer_output_text_widget.see(tk.END)  # Auto-scroll to the end

    def flush(self):
        pass  # No flushing needed

#endregion

#region UI
class AudioHotkeyOrganizerUI:
    def __init__(self, voice_organizer_master_window, voice_organizer_actions, voice_organizer_load_actions_func, voice_organizer_listen_and_recognize_func, voice_organizer_process_recognized_speech_func):
        self.voice_organizer_master_window = voice_organizer_master_window
        self.voice_organizer_actions = voice_organizer_actions
        self.voice_organizer_load_actions_func = voice_organizer_load_actions_func
        self.voice_organizer_listen_and_recognize_func = voice_organizer_listen_and_recognize_func
        self.voice_organizer_process_recognized_speech_func = voice_organizer_process_recognized_speech_func

        # TTS engine
        self.voice_organizer_tts_engine = pyttsx3.init()
        self.voice_organizer_say_action_enabled_var = tk.BooleanVar(value=False)

        # Dark mode colors
        self.voice_organizer_dark_bg = "#23272e"
        self.voice_organizer_dark_fg = "#e0e0e0"
        self.voice_organizer_dark_entry_bg = "#1a1d22"
        self.voice_organizer_dark_entry_fg = "#e0e0e0"
        self.voice_organizer_dark_button_bg = "#353b45"
        self.voice_organizer_dark_button_fg = "#e0e0e0"
        self.voice_organizer_dark_highlight = "#3a3f4b"
        self.voice_organizer_dark_select_bg = "#444a58"
        self.voice_organizer_dark_select_fg = "#ffffff"

        voice_organizer_master_window.title("Voice Actions")
        voice_organizer_master_window.configure(bg=self.voice_organizer_dark_bg)

        # Main vertical layout: top (content), bottom (log)
        self.voice_organizer_top_frame = tk.Frame(voice_organizer_master_window, bg=self.voice_organizer_dark_bg)
        self.voice_organizer_bottom_frame = tk.Frame(voice_organizer_master_window, bg=self.voice_organizer_dark_bg)
        self.voice_organizer_top_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.voice_organizer_bottom_frame.pack(side=tk.BOTTOM, fill=tk.X)

        # Top horizontal layout: left, center, right
        self.voice_organizer_left_frame = tk.Frame(self.voice_organizer_top_frame, bg=self.voice_organizer_dark_bg)
        self.voice_organizer_center_frame = tk.Frame(self.voice_organizer_top_frame, bg=self.voice_organizer_dark_bg)
        self.voice_organizer_right_frame = tk.Frame(self.voice_organizer_top_frame, bg=self.voice_organizer_dark_bg)
        self.voice_organizer_left_frame.pack(side=tk.LEFT, fill=tk.Y, padx=8, pady=8)
        self.voice_organizer_center_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=8, pady=8)
        self.voice_organizer_right_frame.pack(side=tk.LEFT, fill=tk.Y, padx=8, pady=8)

        # LEFT COLUMN: Group by folder checkbox
        self.voice_organizer_group_by_folder_var = tk.BooleanVar(value=False)
        self.voice_organizer_group_by_folder_checkbox = tk.Checkbutton(
            self.voice_organizer_left_frame, text="Group by Base Folder", variable=self.voice_organizer_group_by_folder_var,
            command=self.display_actions_ui, bg=self.voice_organizer_dark_bg, fg=self.voice_organizer_dark_fg, selectcolor=self.voice_organizer_dark_entry_bg, activebackground=self.voice_organizer_dark_bg, activeforeground=self.voice_organizer_dark_fg
        )
        self.voice_organizer_group_by_folder_checkbox.pack(anchor="w", pady=(0,2))

        # LEFT COLUMN: Actions list
        self.voice_organizer_actions_listbox = Listbox(self.voice_organizer_left_frame, height=25, width=30, bg=self.voice_organizer_dark_entry_bg, fg=self.voice_organizer_dark_entry_fg, selectbackground=self.voice_organizer_dark_select_bg, selectforeground=self.voice_organizer_dark_select_fg, highlightbackground=self.voice_organizer_dark_highlight)
        self.voice_organizer_actions_listbox.pack(fill=tk.BOTH, expand=True)
        self.voice_organizer_add_action_button = tk.Button(self.voice_organizer_left_frame, text="Add Action", command=self.open_add_action_window, bg=self.voice_organizer_dark_button_bg, fg=self.voice_organizer_dark_button_fg)
        self.voice_organizer_add_action_button.pack(pady=5)
        self.voice_organizer_actions_listbox.bind("<<ListboxSelect>>", self.on_action_select)
        # Only allow selection changes from explicit listbox clicks, not from editor focus
        self.voice_organizer_actions_listbox.bind('<Button-1>', self._on_listbox_click)

        # CENTER COLUMN: Action Editor (for editing selected action)
        self.voice_organizer_action_editor_frame = tk.LabelFrame(self.voice_organizer_center_frame, text="Action Editor", bg=self.voice_organizer_dark_bg, fg=self.voice_organizer_dark_fg)
        self.voice_organizer_action_editor_frame.pack(fill=tk.BOTH, expand=True)
        self.voice_organizer_action_editor_widgets = {}
        self.populate_action_editor(None)  # Initially empty

        # RIGHT COLUMN: Settings
        # JSON file row
        json_settings_row = tk.Frame(self.voice_organizer_right_frame, bg=self.voice_organizer_dark_bg)
        tk.Label(json_settings_row, text="Settings:", bg=self.voice_organizer_dark_bg, fg=self.voice_organizer_dark_fg).pack(side=tk.LEFT, padx=(0,4))
        self.voice_organizer_json_path_var = tk.StringVar(value=VOICE_ORGANIZER_JSON_DATA_PATH)
        self.voice_organizer_json_path_entry = tk.Entry(json_settings_row, textvariable=self.voice_organizer_json_path_var, bg=self.voice_organizer_dark_entry_bg, fg=self.voice_organizer_dark_entry_fg, insertbackground=self.voice_organizer_dark_fg, width=28, highlightbackground=self.voice_organizer_dark_highlight)
        self.voice_organizer_json_path_entry.pack(side=tk.LEFT, padx=(0,4))
        self.voice_organizer_load_json_button = tk.Button(json_settings_row, text="Load", command=self.load_json_file, bg=self.voice_organizer_dark_button_bg, fg=self.voice_organizer_dark_button_fg)
        self.voice_organizer_load_json_button.pack(side=tk.LEFT, padx=(0,4))
        self.voice_organizer_browse_json_button = tk.Button(json_settings_row, text="Browse", command=self.browse_json_file, bg=self.voice_organizer_dark_button_bg, fg=self.voice_organizer_dark_button_fg)
        self.voice_organizer_browse_json_button.pack(side=tk.LEFT)
        json_settings_row.pack(fill=tk.X, pady=2)

        # Backup folder row
        backup_settings_row = tk.Frame(self.voice_organizer_right_frame, bg=self.voice_organizer_dark_bg)
        tk.Label(backup_settings_row, text="Backup Folder:", bg=self.voice_organizer_dark_bg, fg=self.voice_organizer_dark_fg).pack(side=tk.LEFT, padx=(0,4))
        self.voice_organizer_backup_folder_var = tk.StringVar(value=VOICE_ORGANIZER_BACKUP_FOLDER_PATH)
        self.voice_organizer_backup_folder_entry = tk.Entry(backup_settings_row, textvariable=self.voice_organizer_backup_folder_var, bg=self.voice_organizer_dark_entry_bg, fg=self.voice_organizer_dark_entry_fg, insertbackground=self.voice_organizer_dark_fg, width=28, highlightbackground=self.voice_organizer_dark_highlight)
        self.voice_organizer_backup_folder_entry.pack(side=tk.LEFT)
        backup_settings_row.pack(fill=tk.X, pady=2)

        # Vosk model row
        vosk_settings_row = tk.Frame(self.voice_organizer_right_frame, bg=self.voice_organizer_dark_bg)
        tk.Label(vosk_settings_row, text="Vosk Model:", bg=self.voice_organizer_dark_bg, fg=self.voice_organizer_dark_fg).pack(side=tk.LEFT, padx=(0,4))
        self.voice_organizer_vosk_model_var = tk.StringVar(value="./vosk-model-en-us-0.42-gigaspeech")
        self.voice_organizer_vosk_model_entry = tk.Entry(vosk_settings_row, textvariable=self.voice_organizer_vosk_model_var, bg=self.voice_organizer_dark_entry_bg, fg=self.voice_organizer_dark_entry_fg, insertbackground=self.voice_organizer_dark_fg, width=28, highlightbackground=self.voice_organizer_dark_highlight)
        self.voice_organizer_vosk_model_entry.pack(side=tk.LEFT, padx=(0,4))
        self.voice_organizer_vosk_download_button = tk.Button(vosk_settings_row, text="Download", command=self.open_vosk_download, bg=self.voice_organizer_dark_button_bg, fg=self.voice_organizer_dark_button_fg)
        self.voice_organizer_vosk_download_button.pack(side=tk.LEFT)
        vosk_settings_row.pack(fill=tk.X, pady=2)

        # Match threshold row
        threshold_settings_row = tk.Frame(self.voice_organizer_right_frame, bg=self.voice_organizer_dark_bg)
        tk.Label(threshold_settings_row, text="Match Threshold:", bg=self.voice_organizer_dark_bg, fg=self.voice_organizer_dark_fg).pack(side=tk.LEFT, padx=(0,4))
        self.voice_organizer_match_threshold_entry = tk.Entry(threshold_settings_row, bg=self.voice_organizer_dark_entry_bg, fg=self.voice_organizer_dark_entry_fg, insertbackground=self.voice_organizer_dark_fg, width=8, highlightbackground=self.voice_organizer_dark_highlight)
        self.voice_organizer_match_threshold_entry.insert(0, str(VOICE_ORGANIZER_MATCH_THRESHOLD))
        self.voice_organizer_match_threshold_entry.pack(side=tk.LEFT, padx=(0,4))
        self.voice_organizer_update_threshold_button = tk.Button(threshold_settings_row, text="Update", bg=self.voice_organizer_dark_button_bg, fg=self.voice_organizer_dark_button_fg, command=self.update_match_threshold)
        self.voice_organizer_update_threshold_button.pack(side=tk.LEFT)
        threshold_settings_row.pack(fill=tk.X, pady=2)

        # Checkbox for TTS feedback
        tts_settings_row = tk.Frame(self.voice_organizer_right_frame, bg=self.voice_organizer_dark_bg)
        self.voice_organizer_say_action_checkbox = tk.Checkbutton(
            tts_settings_row, text="Say back action name", variable=self.voice_organizer_say_action_enabled_var,
            bg=self.voice_organizer_dark_bg, fg=self.voice_organizer_dark_fg, selectcolor=self.voice_organizer_dark_entry_bg, activebackground=self.voice_organizer_dark_bg, activeforeground=self.voice_organizer_dark_fg
        )
        self.voice_organizer_say_action_checkbox.pack(side=tk.LEFT)
        tts_settings_row.pack(fill=tk.X, pady=2)

        # Label for recognized text
        self.voice_organizer_listening_label = tk.Label(self.voice_organizer_right_frame, text="Listening...", font=(VOICE_ORGANIZER_FONT_NAME, 12), height=2, width=32, bg=self.voice_organizer_dark_bg, fg=self.voice_organizer_dark_fg)
        self.voice_organizer_listening_label.pack(pady=8)

        # Status label
        self.voice_organizer_status_label = tk.Label(self.voice_organizer_right_frame, text="", bg=self.voice_organizer_dark_bg, fg=self.voice_organizer_dark_fg)
        self.voice_organizer_status_label.pack(pady=2)

        # Progress bar for audio level
        self.voice_organizer_audio_level_progress = ttk.Progressbar(self.voice_organizer_right_frame, orient="horizontal", length=200, mode="determinate")
        self.voice_organizer_audio_level_progress.pack(pady=5)
        self._style_dark_progressbar()

        # BOTTOM: Log widgets (full width)
        self.voice_organizer_concise_log_var = tk.StringVar(value="Ready.")
        self.voice_organizer_concise_log_label = tk.Label(self.voice_organizer_bottom_frame, textvariable=self.voice_organizer_concise_log_var, bg=self.voice_organizer_dark_bg, fg="#a8ff60", font=(VOICE_ORGANIZER_FONT_NAME, 11, "bold"))
        self.voice_organizer_concise_log_label.pack(side=tk.TOP, anchor="w", fill=tk.X)
        self.voice_organizer_history_text = scrolledtext.ScrolledText(self.voice_organizer_bottom_frame, height=8, bg=self.voice_organizer_dark_entry_bg, fg=self.voice_organizer_dark_entry_fg, insertbackground=self.voice_organizer_dark_fg)
        self.voice_organizer_history_text.pack(side=tk.TOP, fill=tk.X, expand=False)

        # Redirect stdout to history widget
        sys.stdout = StdoutRedirector(self.voice_organizer_history_text)

        # Initial population of actions
        self.display_actions_ui()

        # Start periodic UI updates
        self.voice_organizer_master_window.after(1000, self.mainloop_update)

    def load_json_file(self):
        global VOICE_ORGANIZER_JSON_DATA_PATH
        VOICE_ORGANIZER_JSON_DATA_PATH = self.voice_organizer_json_path_var.get()
        try:
            self.voice_organizer_actions = load_actions()
            self.display_actions_ui()
            self.voice_organizer_status_label.config(text=f"Loaded actions from {VOICE_ORGANIZER_JSON_DATA_PATH}")
        except Exception as json_file_load_exception:
            self.voice_organizer_status_label.config(text=f"Error loading JSON: {json_file_load_exception}")

    def browse_json_file(self):
        selected_json_file_path = filedialog.askopenfilename(title="Select JSON File", filetypes=[("JSON files", "*.json")])
        if selected_json_file_path:
            self.voice_organizer_json_path_var.set(selected_json_file_path)
            self.load_json_file()

    def open_vosk_download(self):
        webbrowser.open_new_tab("https://alphacephei.com/vosk/models")

    def get_backup_folder(self):
        return self.voice_organizer_backup_folder_var.get()

    def get_vosk_model_path(self):
        return self.voice_organizer_vosk_model_var.get()

    def speak_action_name(self, triggered_action_name):
        self.voice_organizer_tts_engine.say(triggered_action_name)
        self.voice_organizer_tts_engine.runAndWait()

    def on_action_triggered(self, triggered_action_name):
        if self.voice_organizer_say_action_enabled_var.get():
            self.speak_action_name(triggered_action_name)

    def _style_dark_progressbar(self):
        progressbar_ttk_style = ttk.Style()
        progressbar_ttk_style.theme_use('clam')
        progressbar_ttk_style.configure("TProgressbar", troughcolor=self.voice_organizer_dark_entry_bg, background="#3a7afe", bordercolor=self.voice_organizer_dark_highlight, lightcolor=self.voice_organizer_dark_highlight, darkcolor=self.voice_organizer_dark_highlight)

    def display_actions_ui(self):
        self.voice_organizer_actions_listbox.delete(0, tk.END)
        self._voice_organizer_sorted_actions = []
        group_by_folder_enabled = self.voice_organizer_group_by_folder_var.get()
        if not group_by_folder_enabled:
            # Simple alpha sort
            sorted_voice_actions = sorted(self.voice_organizer_actions, key=lambda voice_action_data: voice_action_data.get('name', '').lower())
            self._voice_organizer_sorted_actions = sorted_voice_actions
            for voice_action_data in sorted_voice_actions:
                self.voice_organizer_actions_listbox.insert(tk.END, voice_action_data['name'])
        else:
            # Group by base folder (path_start)
            folder_action_group_map = defaultdict(list)
            for voice_action_data in self.voice_organizer_actions:
                action_base_folder = voice_action_data.get('path_start', '').strip()
                folder_action_group_map[action_base_folder].append(voice_action_data)
            # Sort groups and actions
            sorted_folder_groups = sorted(folder_action_group_map.items(), key=lambda folder_group_entry: (folder_group_entry[0] or '').lower())
            # Muted color palette for group headers (expanded)
            folder_group_colors = [
                '#44505a',  # muted blue/gray
                '#3b4a4d',  # muted teal/gray
                '#4a4640',  # muted olive
                '#4d3b47',  # muted purple/brown
                '#404a4d',  # muted slate
                '#43494d',  # muted charcoal
                '#4a5a44',  # muted green
                '#44525a',  # muted blue
                '#5a445a',  # muted purple
                '#4a5a55',  # muted teal
                '#595a44',  # muted yellow/green
                '#4a495a',  # muted indigo
            ]
            folder_group_color_index = 0
            self._voice_organizer_action_listbox_map = []  # Maps visible action row to dict: {'type': 'header'|'action'|'spacer', 'id': unique_id, 'group_color': color}
            self._voice_organizer_action_id_map = {}  # Maps unique_id -> action object
            for action_base_folder, folder_group_actions in sorted_folder_groups:
                # Insert group header
                folder_group_label = action_base_folder if action_base_folder else '(No Path)'
                folder_group_color = folder_group_colors[folder_group_color_index % len(folder_group_colors)]
                self.voice_organizer_actions_listbox.insert(tk.END, f'[{folder_group_label}]')
                self.voice_organizer_actions_listbox.itemconfig(tk.END, {'bg': folder_group_color, 'fg': '#e0e0e0'})
                self._voice_organizer_action_listbox_map.append({'type': 'header', 'group_color': folder_group_color, 'id': None})
                folder_group_color_index += 1
                # Insert actions in this group
                sorted_voice_actions = sorted(folder_group_actions, key=lambda voice_action_data: voice_action_data.get('name', '').lower())
                for voice_action_data in sorted_voice_actions:
                    self.voice_organizer_actions_listbox.insert(tk.END, f'  {voice_action_data["name"]}')
                    # Color the font to match group
                    self.voice_organizer_actions_listbox.itemconfig(tk.END, {'fg': folder_group_color, 'bg': self.voice_organizer_dark_entry_bg})
                    # Use a unique id for each action (hash of name+hotkey+path_start+path_end)
                    voice_action_unique_id = hash((
                        voice_action_data.get('name',''),
                        voice_action_data.get('hotkey',''),
                        voice_action_data.get('path_start',''),
                        voice_action_data.get('path_end',''),
                        voice_action_data.get('press_hotkey', False),
                        voice_action_data.get('backup', False),
                        voice_action_data.get('is_folder_command', False),
                        voice_action_data.get('explorer_folder', '')
                    ))
                    self._voice_organizer_action_listbox_map.append({'type': 'action', 'id': voice_action_unique_id, 'group_color': folder_group_color})
                    self._voice_organizer_action_id_map[voice_action_unique_id] = voice_action_data
                # Add a blank line for spacing
                self.voice_organizer_actions_listbox.insert(tk.END, '')
                self.voice_organizer_actions_listbox.itemconfig(tk.END, {'bg': self.voice_organizer_dark_bg})
                self._voice_organizer_action_listbox_map.append({'type': 'spacer', 'id': None, 'group_color': None})
        # Clear the action editor
        self.populate_action_editor(None)

    def on_action_select(self, action_selection_event=None):
        # Only update the editor if the selection actually changes
        listbox_selection_indices = self.voice_organizer_actions_listbox.curselection()
        if not hasattr(self, '_voice_organizer_last_selected_action_index'):
            self._voice_organizer_last_selected_action_index = None
        if not listbox_selection_indices:
            # If selection is cleared (e.g., by Entry focus), restore last selection and do NOT clear editor
            if self._voice_organizer_last_selected_action_index is not None:
                self.voice_organizer_actions_listbox.selection_set(self._voice_organizer_last_selected_action_index)
                return
            else:
                self.populate_action_editor(None)
                return
        selected_action_index = listbox_selection_indices[0]
        # Only update if the selection changed
        if self._voice_organizer_last_selected_action_index == selected_action_index:
            return
        group_by_folder_enabled = self.voice_organizer_group_by_folder_var.get()
        if group_by_folder_enabled:
            # Use robust mapping via unique id
            if not hasattr(self, '_voice_organizer_action_listbox_map') or selected_action_index >= len(self._voice_organizer_action_listbox_map):
                return
            action_listbox_map_entry = self._voice_organizer_action_listbox_map[selected_action_index]
            if action_listbox_map_entry['type'] == 'action' and action_listbox_map_entry['id'] in self._voice_organizer_action_id_map:
                selected_voice_action = self._voice_organizer_action_id_map[action_listbox_map_entry['id']]
                self._voice_organizer_last_selected_action_index = selected_action_index
                self.populate_action_editor(selected_voice_action)
        else:
            selected_voice_action = self._voice_organizer_sorted_actions[selected_action_index]
            self._voice_organizer_last_selected_action_index = selected_action_index
            self.populate_action_editor(selected_voice_action)

    def _on_listbox_click(self, listbox_click_event):
        # This is called only for true mouse clicks in the listbox
        pass

    def update_match_threshold(self):
        global VOICE_ORGANIZER_MATCH_THRESHOLD
        try:
            updated_match_threshold = float(self.voice_organizer_match_threshold_entry.get())
            VOICE_ORGANIZER_MATCH_THRESHOLD = updated_match_threshold
            self.voice_organizer_status_label.config(text=f"Threshold updated to {VOICE_ORGANIZER_MATCH_THRESHOLD}")
        except ValueError:
            self.voice_organizer_status_label.config(text="Invalid input for threshold")

    def update_audio_level(self):
        if not VOICE_ORGANIZER_AUDIO_LEVELS.empty():
            current_audio_level = VOICE_ORGANIZER_AUDIO_LEVELS.get()
            self.voice_organizer_audio_level_progress['value'] = current_audio_level
            self.voice_organizer_master_window.update_idletasks()

    def mainloop_update(self):
        self.update_audio_level()
        self.voice_organizer_master_window.after(1000, self.mainloop_update)

    def log_concise(self, voice_organizer_log_message):
        self.voice_organizer_concise_log_var.set(voice_organizer_log_message)

    def log_full(self, voice_organizer_log_message):
        self.voice_organizer_history_text.insert(tk.END, voice_organizer_log_message + "\n")
        self.voice_organizer_history_text.see(tk.END)

    def log_both(self, concise_log_message, full_log_message=None):
        self.log_concise(concise_log_message)
        if full_log_message is not None:
            self.log_full(full_log_message)
        else:
            self.log_full(concise_log_message)

    def open_add_action_window(self):
        add_action_window = tk.Toplevel(self.voice_organizer_master_window)
        add_action_window.title("Add New Action")
        add_action_window.configure(bg=self.voice_organizer_dark_bg)

        # Field labels and entries
        action_field_definitions = [
            ("Name", "name"),
            ("Phonetic Words (comma-separated)", "phonetic_words"),
            ("Enabled (true/false)", "enabled"),
            ("Hotkey (e.g. ctrl+N)", "hotkey"),
            ("Path Start", "path_start"),
            ("Path End", "path_end"),
            ("Backup (true/false)", "backup"),
            ("Press Hotkey (true/false)", "press_hotkey"),
            ("Folder Command (true/false)", "is_folder_command"),
            ("Explorer Folder (optional)", "explorer_folder")
        ]
        action_entry_widgets = {}
        for action_field_index, (action_field_label, action_field_key) in enumerate(action_field_definitions):
            tk.Label(add_action_window, text=action_field_label, bg=self.voice_organizer_dark_bg, fg=self.voice_organizer_dark_fg).grid(row=action_field_index, column=0, sticky='e', padx=4, pady=2)
            action_field_entry = tk.Entry(add_action_window, bg=self.voice_organizer_dark_entry_bg, fg=self.voice_organizer_dark_entry_fg, insertbackground=self.voice_organizer_dark_fg, width=30, highlightbackground=self.voice_organizer_dark_highlight)
            action_field_entry.grid(row=action_field_index, column=1, padx=4, pady=2)
            action_entry_widgets[action_field_key] = action_field_entry
        # Set some defaults
        action_entry_widgets['enabled'].insert(0, 'true')
        action_entry_widgets['backup'].insert(0, 'true')
        action_entry_widgets['press_hotkey'].insert(0, 'false')
        action_entry_widgets['is_folder_command'].insert(0, 'false')

        def submit():
            try:
                new_voice_action = {
                    "name": action_entry_widgets['name'].get().strip(),
                    "phonetic_words": [phonetic_word.strip() for phonetic_word in action_entry_widgets['phonetic_words'].get().split(',') if phonetic_word.strip()],
                    "enabled": action_entry_widgets['enabled'].get().strip().lower() in ['true', '1', 'yes', 'on', 'enabled'],
                    "hotkey": action_entry_widgets['hotkey'].get().strip(),
                    "path_start": action_entry_widgets['path_start'].get().strip(),
                    "path_end": action_entry_widgets['path_end'].get().strip(),
                    "backup": action_entry_widgets['backup'].get().strip().lower() in ['true', '1', 'yes', 'on', 'enabled'],
                    "press_hotkey": action_entry_widgets['press_hotkey'].get().strip().lower() in ['true', '1', 'yes', 'on', 'enabled'],
                    "is_folder_command": action_entry_widgets['is_folder_command'].get().strip().lower() in ['true', '1', 'yes', 'on', 'enabled']
                }
                explorer_folder_value = action_entry_widgets['explorer_folder'].get().strip()
                if explorer_folder_value:
                    new_voice_action['explorer_folder'] = explorer_folder_value
                # Append to JSON file (create new file if it does not exist)
                existing_actions_data = []
                if os.path.exists(VOICE_ORGANIZER_JSON_DATA_PATH):
                    try:
                        with open(VOICE_ORGANIZER_JSON_DATA_PATH, 'r', encoding='utf-8') as actions_json_file_handle:
                            existing_actions_data = json.load(actions_json_file_handle)
                        if not isinstance(existing_actions_data, list):
                            print(f"Invalid JSON structure in {VOICE_ORGANIZER_JSON_DATA_PATH}. Overwriting with a new list.")
                            existing_actions_data = []
                    except Exception as add_action_exception:
                        print(f"Error reading existing JSON {VOICE_ORGANIZER_JSON_DATA_PATH}: {add_action_exception}. Overwriting with a new list.")
                existing_actions_data.append(new_voice_action)
                with open(VOICE_ORGANIZER_JSON_DATA_PATH, 'w', encoding='utf-8') as actions_json_file_handle:
                    json.dump(existing_actions_data, actions_json_file_handle, indent=4)
                self.voice_organizer_actions = existing_actions_data
                self.display_actions_ui()
                self.log_both(f"Added action '{new_voice_action['name']}'", f"Added: {new_voice_action}")
                add_action_window.destroy()
            except Exception as add_action_exception:
                # Avoid blocking dialogs; log to UI
                if hasattr(self, 'log_both'):
                    self.log_both("Failed to add action.", f"Error: {add_action_exception}")
                else:
                    print(f"Failed to add action: {add_action_exception}")

        submit_action_button = tk.Button(add_action_window, text="Add", command=submit, bg=self.voice_organizer_dark_button_bg, fg=self.voice_organizer_dark_button_fg)
        submit_action_button.grid(row=len(action_field_definitions), column=0, columnspan=2, pady=8)

    def populate_action_editor(self, voice_action_data):
        # Clear previous widgets
        for editor_child_widget in self.voice_organizer_action_editor_frame.winfo_children():
            editor_child_widget.destroy()
        self.voice_organizer_action_editor_widgets = {}
        if not voice_action_data:
            tk.Label(self.voice_organizer_action_editor_frame, text="Select an action to edit", bg=self.voice_organizer_dark_bg, fg=self.voice_organizer_dark_fg).pack()
            return
        # Field labels and entries (same as add, but prefilled)
        action_field_definitions = [
            ("Name", "name"),
            ("Phonetic Words (comma-separated)", "phonetic_words"),
            ("Enabled (true/false)", "enabled"),
            ("Hotkey (e.g. ctrl+N)", "hotkey"),
            ("Path Start", "path_start"),
            ("Path End", "path_end"),
            ("Backup (true/false)", "backup"),
            ("Press Hotkey (true/false)", "press_hotkey"),
            ("Folder Command (true/false)", "is_folder_command"),
            ("Explorer Folder (optional)", "explorer_folder")
        ]
        action_editor_entry_widgets = {}
        for action_field_index, (action_field_label, action_field_key) in enumerate(action_field_definitions):
            tk.Label(self.voice_organizer_action_editor_frame, text=action_field_label, bg=self.voice_organizer_dark_bg, fg=self.voice_organizer_dark_fg, anchor='w', justify='left').grid(row=action_field_index, column=0, sticky='w', padx=(8,2), pady=2)
            # Reduce width for all fields for compactness, keep name slightly larger
            if action_field_key == 'name':
                action_field_entry = tk.Entry(self.voice_organizer_action_editor_frame, bg=self.voice_organizer_dark_entry_bg, fg=self.voice_organizer_dark_entry_fg, insertbackground=self.voice_organizer_dark_fg, width=28, font=(VOICE_ORGANIZER_FONT_NAME, 13, 'bold'), highlightbackground=self.voice_organizer_dark_highlight, justify='left')
            elif action_field_key == 'path_end':
                action_field_entry = tk.Entry(self.voice_organizer_action_editor_frame, bg=self.voice_organizer_dark_entry_bg, fg=self.voice_organizer_dark_entry_fg, insertbackground=self.voice_organizer_dark_fg, width=18, font=(VOICE_ORGANIZER_FONT_NAME, 11), highlightbackground=self.voice_organizer_dark_highlight, justify='left')
            else:
                action_field_entry = tk.Entry(self.voice_organizer_action_editor_frame, bg=self.voice_organizer_dark_entry_bg, fg=self.voice_organizer_dark_entry_fg, insertbackground=self.voice_organizer_dark_fg, width=16, highlightbackground=self.voice_organizer_dark_highlight, justify='left')
            action_field_entry.grid(row=action_field_index, column=1, padx=(2,8), pady=2, sticky='w')
            # Prefill
            action_field_value = voice_action_data.get(action_field_key, "")
            if action_field_key == "phonetic_words":
                action_field_value = ", ".join(voice_action_data.get("phonetic_words", []))
            elif isinstance(action_field_value, bool):
                action_field_value = "true" if action_field_value else "false"
            action_field_entry.insert(0, action_field_value)
            action_editor_entry_widgets[action_field_key] = action_field_entry
            # Bind focus-in to keep selection
        self.voice_organizer_action_editor_widgets = action_editor_entry_widgets
        # Save button
        save_action_button = tk.Button(self.voice_organizer_action_editor_frame, text="Save", command=self.save_edited_action, bg=self.voice_organizer_dark_button_bg, fg=self.voice_organizer_dark_button_fg)
        save_action_button.grid(row=len(action_field_definitions), column=0, columnspan=2, pady=8)

    def save_edited_action(self):
        try:
            # Use the last selected index, not the current selection (which may be empty)
            selected_action_index = getattr(self, '_voice_organizer_last_selected_action_index', None)
            if selected_action_index is None:
                raise Exception("No action is currently selected for saving.")
            group_by_folder_enabled = self.voice_organizer_group_by_folder_var.get()
            if group_by_folder_enabled:
                # Use robust mapping via unique id
                if not hasattr(self, '_voice_organizer_action_listbox_map') or selected_action_index >= len(self._voice_organizer_action_listbox_map):
                    raise Exception("Action mapping error: index out of range.")
                action_listbox_map_entry = self._voice_organizer_action_listbox_map[selected_action_index]
                if action_listbox_map_entry['type'] != 'action' or action_listbox_map_entry['id'] not in self._voice_organizer_action_id_map:
                    raise Exception("Action mapping error: not a valid action row.")
                selected_sorted_action = self._voice_organizer_action_id_map[action_listbox_map_entry['id']]
            else:
                if selected_action_index >= len(self._voice_organizer_sorted_actions):
                    raise Exception("Action mapping error: index out of range.")
                selected_sorted_action = self._voice_organizer_sorted_actions[selected_action_index]
            # Find the matching action in the unsorted list
            original_action_index = None
            for action_index, candidate_action_data in enumerate(self.voice_organizer_actions):
                if (
                    candidate_action_data.get('name', '') == selected_sorted_action.get('name', '') and
                    candidate_action_data.get('hotkey', '') == selected_sorted_action.get('hotkey', '') and
                    candidate_action_data.get('path_start', '') == selected_sorted_action.get('path_start', '') and
                    candidate_action_data.get('path_end', '') == selected_sorted_action.get('path_end', '')
                ):
                    original_action_index = action_index
                    break
            if original_action_index is None:
                raise Exception("Could not map selected action to original action list.")
            # Build new action dict
            updated_voice_action = {
                "name": self.voice_organizer_action_editor_widgets['name'].get().strip(),
                "phonetic_words": [phonetic_word.strip() for phonetic_word in self.voice_organizer_action_editor_widgets['phonetic_words'].get().split(',') if phonetic_word.strip()],
                "enabled": self.voice_organizer_action_editor_widgets['enabled'].get().strip().lower() in ['true', '1', 'yes', 'on', 'enabled'],
                "hotkey": self.voice_organizer_action_editor_widgets['hotkey'].get().strip(),
                "path_start": self.voice_organizer_action_editor_widgets['path_start'].get().strip(),
                "path_end": self.voice_organizer_action_editor_widgets['path_end'].get().strip(),
                "backup": self.voice_organizer_action_editor_widgets['backup'].get().strip().lower() in ['true', '1', 'yes', 'on', 'enabled'],
                "press_hotkey": self.voice_organizer_action_editor_widgets['press_hotkey'].get().strip().lower() in ['true', '1', 'yes', 'on', 'enabled'],
                "is_folder_command": self.voice_organizer_action_editor_widgets['is_folder_command'].get().strip().lower() in ['true', '1', 'yes', 'on', 'enabled']
            }
            explorer_folder_value = self.voice_organizer_action_editor_widgets['explorer_folder'].get().strip()
            if explorer_folder_value:
                updated_voice_action['explorer_folder'] = explorer_folder_value
            # Load, update, and save JSON (handle missing/non-list gracefully)
            if os.path.exists(VOICE_ORGANIZER_JSON_DATA_PATH):
                try:
                    with open(VOICE_ORGANIZER_JSON_DATA_PATH, 'r', encoding='utf-8') as actions_json_file_handle:
                        stored_actions_data = json.load(actions_json_file_handle)
                    if not isinstance(stored_actions_data, list):
                        print(f"Invalid JSON structure in {VOICE_ORGANIZER_JSON_DATA_PATH}. Using current in-memory actions list.")
                        stored_actions_data = list(self.voice_organizer_actions)
                except Exception as save_action_exception:
                    print(f"Error reading JSON {VOICE_ORGANIZER_JSON_DATA_PATH}: {save_action_exception}. Using current in-memory actions list.")
                    stored_actions_data = list(self.voice_organizer_actions)
            else:
                # File doesn't exist yet; create it from current actions
                stored_actions_data = list(self.voice_organizer_actions)
            stored_actions_data[original_action_index] = updated_voice_action
            with open(VOICE_ORGANIZER_JSON_DATA_PATH, 'w', encoding='utf-8') as actions_json_file_handle:
                json.dump(stored_actions_data, actions_json_file_handle, indent=4)
            # Reload actions
            self.voice_organizer_actions = load_actions()
            self.display_actions_ui()
            # Reselect the edited action in the sorted list
            self.voice_organizer_actions_listbox.selection_set(selected_action_index)
            self.log_both(f"Updated action '{updated_voice_action['name']}'", f"Updated: {updated_voice_action}")
        except Exception as save_action_exception:
            # Avoid blocking dialogs; log to UI
            if hasattr(self, 'log_both'):
                self.log_both("Failed to save action.", f"Error: {save_action_exception}")
            else:
                print(f"Failed to save action: {save_action_exception}")

#endregion

#region MAIN
if __name__ == "__main__":
    load_actions()
    # Start the speech recognition thread
    speech_recognition_thread = Thread(target=listen_and_recognize)
    speech_recognition_thread.daemon = True
    speech_recognition_thread.start()

    # UI 
    voice_organizer_root_window = tk.Tk()
    global voice_organizer_app
    voice_organizer_app = AudioHotkeyOrganizerUI(
        voice_organizer_root_window,
        voice_organizer_actions,
        voice_organizer_load_actions_func=load_actions,
        voice_organizer_listen_and_recognize_func=listen_and_recognize,
        voice_organizer_process_recognized_speech_func=process_recognized_speech
    )
    voice_organizer_root_window.mainloop()
#endregion
