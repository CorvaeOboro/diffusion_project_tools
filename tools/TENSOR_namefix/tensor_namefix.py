"""
TENSOR NAMEFIX
fix badly named safetensors files by renaming them to their civitai model name

Problem:
- trainer / publisher fallback names like "V1" , "V1 (3)" , "trained_lora" , "V3_1" , "lora"
- these generic names collide across a multifolder project and hide what the model actually is

Features:

SCAN NAMES ( PREVIEW )
- recursively finds .safetensors files and flags generic / default names
- multiple rules : version-only names , generic trainer tokens , copy suffixes , fuzzy matching
- skips names that are long enough / unique like "V1_23092359688433834"
- preview mode only lists what would be renamed and why , no changes made

FIX BAD NAMES
- isolates each flagged safetensor into a temp staging folder first ( "_NAMEFIX_staging" )
- computes SHA256 hash then queries CivitAI API by-hash for the model page info
- verifies the match by checking the hash inside the returned file list
- builds a filename safe name from model name + version name
- appends suffix "_NAMEFIX" so customized names are separated from future fixed releases
- renames sidecar files too ( .civitai.info , .preview.* ) and writes a fresh .civitai.info
- moves the renamed file back to its original folder

HISTORY
- writes 00_namefix_history.json in the scanned root folder
- notes original name , new name , hash , civitai ids , and when it was changed

STATUS:: working
VERSION:: 20270101
DESCRIPTIONSHORT:: Scan and rename generically named safetensors files using verified CivitAI hash metadata.
DESCRIPTIONLONG:: Tkinter desktop utility that recursively scans safetensors filenames for trainer defaults, version-only names, copy suffixes, and fuzzy generic names; previews flagged files without changes; stages flagged tensors and sidecars; computes SHA256 hashes; queries CivitAI by-hash endpoints; verifies returned file hashes; renames tensors and sidecars to model/version NAMEFIX filenames; writes civitai info sidecars, operation reports, and persistent rename history.
NAMESHORT:: Namefix
NAMELONG:: TENSOR Namefix
"""

#region IMPORT
import difflib
import hashlib
import io
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, ttk

import requests
#endregion


#region CONST
TENSOR_NAMEFIX_MODEL_EXTENSIONS = ['.safetensors']
TENSOR_NAMEFIX_SUFFIX = '_NAMEFIX'
TENSOR_NAMEFIX_STAGING_DIR_NAME = '_NAMEFIX_staging'
TENSOR_NAMEFIX_HISTORY_FILENAME = '00_namefix_history.json'
TENSOR_NAMEFIX_INFO_EXTENSION = '.civitai.info'
TENSOR_NAMEFIX_TRANSFER_DELAY_SECONDS = 1

TENSOR_NAMEFIX_CIVITAI_API_URLS = [
    'https://civitai.com/api/v1/model-versions/by-hash/',
    'https://civitai.red/api/v1/model-versions/by-hash/',
]

TENSOR_NAMEFIX_PREVIEW_EXTENSIONS = [
    '.preview.png',
    '.preview.jpg',
    '.preview.jpeg',
    '.preview.webp',
    '.preview.gif',
    '.preview.webm',
    '.preview.mp4'
]

# Rate limit delay between API calls
TENSOR_NAMEFIX_API_RATE_LIMIT_DELAY_SECONDS = 0.5

# Dark-theme widget colors: inputs are pure black with light grey text;
# buttons use muted colors grouped by category.
TENSOR_NAMEFIX_WINDOW_BG_COLOR = '#121212'
TENSOR_NAMEFIX_PANEL_BG_COLOR = '#1e1e1e'
TENSOR_NAMEFIX_INPUT_FIELD_BG_COLOR = '#000000'
TENSOR_NAMEFIX_INPUT_FIELD_FG_COLOR = '#d3d3d3'
TENSOR_NAMEFIX_INPUT_SELECT_BG_COLOR = '#3a5070'
TENSOR_NAMEFIX_BUTTON_FG_COLOR = '#e8e8e8'
TENSOR_NAMEFIX_BUTTON_CATEGORY_COLORS = {
    'transport': ('#3d5c42', '#4c7252', '#2e4732'),
    'analysis': ('#3a5070', '#486388', '#2c3e57'),
    'useredit': ('#57446e', '#6a5484', '#42344f'),
}
TENSOR_NAMEFIX_TOGGLE_TEXT_COLOR = '#7cc4ff'
TENSOR_NAMEFIX_TOGGLE_ON_BG_COLOR = '#2e7d42'
TENSOR_NAMEFIX_TOGGLE_OFF_BG_COLOR = '#7a3232'
TENSOR_NAMEFIX_STATIC_LABEL_FG_COLOR = '#b8b8b8'
TENSOR_NAMEFIX_MUTED_LABEL_FG_COLOR = '#8f8f8f'
TENSOR_NAMEFIX_SCROLLBAR_SLIDER_COLOR = '#1e90ff'
TENSOR_NAMEFIX_SCROLLBAR_SLIDER_ACTIVE_COLOR = '#4dabff'
TENSOR_NAMEFIX_SCROLLBAR_TROUGH_COLOR = '#161616'
TENSOR_NAMEFIX_SECTION_TITLE_FG_COLOR = '#1e90ff'
#endregion


#region RULES
# A stem is flagged only when it is short AND generic. Anything long enough or
# containing a unique identifier (long digit run, hex run) is left alone.

TENSOR_NAMEFIX_MAX_SUSPECT_STEM_LENGTH = 24      # stems longer than this are assumed descriptive
TENSOR_NAMEFIX_MIN_UNIQUE_DIGIT_RUN = 8          # 8+ digit run = unique id like "V1_23092359688433834"
TENSOR_NAMEFIX_MIN_HEX_RUN = 12                  # 12+ hex chars = hash-like id
TENSOR_NAMEFIX_FUZZY_MATCH_THRESHOLD = 0.86      # difflib ratio vs known bad names
TENSOR_NAMEFIX_FUZZY_MAX_SQUASHED_LEN = 14       # only fuzzy-match short names
TENSOR_NAMEFIX_MIN_STEM_LENGTH = 2               # stems <= this are always flagged

# windows copy suffixes stripped before checking : "V1 (3)" -> "V1"
TENSOR_NAMEFIX_COPY_SUFFIX_PATTERNS = [
    re.compile(r'\s*\(\d+\)\s*$'),                    # "name (3)"
    re.compile(r'\s*-\s*copy(\s*\(\d+\))?\s*$', re.IGNORECASE),  # "name - Copy"
    re.compile(r'_copy(\d*)$', re.IGNORECASE),        # "name_copy2"
]

# single tokens that are generic on their own ( trainer / downloader defaults )
TENSOR_NAMEFIX_GENERIC_TOKENS = {
    'lora', 'lycoris', 'locon', 'lokr', 'dora',
    'model', 'ckpt', 'checkpoint', 'safetensors', 'safetensor',
    'trained', 'trainedlora', 'download', 'downloads',
    'untitled', 'final', 'last', 'latest', 'output', 'out',
    'test', 'new', 'my', 'ep', 'epoch', 'temp', 'tmp',
    'version', 'v', 'draft', 'release', 'ta',
}

# squashed ( separators removed ) names that are known generic defaults
TENSOR_NAMEFIX_KNOWN_BAD_SQUASHED = {
    'v1', 'v2', 'v3', 'v4', 'v5', 'v10',
    'lora', 'mylora', 'newlora', 'trainedlora', 'trained_lora',
    'model', 'checkpoint', 'ckpt', 'safetensors', 'untitled',
    'final', 'last', 'output', 'test', 'download', 'epoch',
}

# token that is only a version marker like "v1" , "v2.0" , "1" , "03"
TENSOR_NAMEFIX_VERSION_TOKEN_RE = re.compile(r'^v?\d+(?:\.\d+)*$')

# whole-stem regex rules checked after normalization
# note : version chains must START with a literal 'v' so that acceptable names
# like "33_v1" ( pure number + version ) are not treated as version-only .
TENSOR_NAMEFIX_BAD_NAME_REGEXES = [
    (re.compile(r'^v\d+([._\-\s]+v?\d+)*$', re.IGNORECASE), 'version-only name'),
    (re.compile(r'^\d+([._\-]\d+)+$'), 'numeric-only name'),
    (re.compile(r'^\d+$'), 'numeric-only name'),
    (re.compile(r'^ep(och)?[_\-]?\d+$', re.IGNORECASE), 'epoch-only name'),
    (re.compile(r'^version[_\-]?\d+$', re.IGNORECASE), 'version-only name'),
]

# unique-identifier guards , a hit means the name is fine
TENSOR_NAMEFIX_UNIQUE_DIGIT_RUN_RE = re.compile(r'\d{' + str(TENSOR_NAMEFIX_MIN_UNIQUE_DIGIT_RUN) + r',}')
TENSOR_NAMEFIX_HEX_RUN_RE = re.compile(r'[0-9a-f]{' + str(TENSOR_NAMEFIX_MIN_HEX_RUN) + r',}', re.IGNORECASE)
#endregion


#region NAMECHK
def strip_tensor_namefix_copy_suffix(tensor_filename_stem):
    """Remove windows copy suffixes like ' (3)' , ' - Copy' , '_copy2' from a stem.
    '(N)' groups are removed anywhere in the stem ( not only at the end ) so that
    names like "V1 (6)_1" normalize to "V1 _1" before checking ."""
    # remove "(N)" groups anywhere ( mid-stem copy suffixes )
    normalized_stem_text = re.sub(r'\(\s*\d+\s*\)', ' ', tensor_filename_stem)
    previous_normalized_stem_text = None
    while previous_normalized_stem_text != normalized_stem_text:
        previous_normalized_stem_text = normalized_stem_text
        for copy_suffix_pattern in TENSOR_NAMEFIX_COPY_SUFFIX_PATTERNS:
            normalized_stem_text = copy_suffix_pattern.sub('', normalized_stem_text)
    return normalized_stem_text.strip()


def tokenize_tensor_namefix_stem(tensor_filename_stem):
    """Split a stem into lowercase alphanumeric tokens."""
    return [
        filename_stem_token
        for filename_stem_token in re.split(r'[^a-zA-Z0-9]+', tensor_filename_stem.lower())
        if filename_stem_token
    ]


def flag_tensor_namefix_bad_filename(tensor_filename):
    """Decide if a safetensors filename is a generic / badly named file.

    Returns ( flagged : bool , reason : str ) . Only short generic names are
    flagged ; names with unique identifiers or descriptive words are skipped .
    """
    tensor_filename_stem, tensor_file_extension = os.path.splitext(tensor_filename)
    if tensor_file_extension.lower() not in TENSOR_NAMEFIX_MODEL_EXTENSIONS:
        return False, 'not a safetensors file'

    if tensor_filename_stem.upper().endswith(TENSOR_NAMEFIX_SUFFIX):
        return False, 'already has NAMEFIX suffix'

    normalized_filename_stem = strip_tensor_namefix_copy_suffix(tensor_filename_stem)

    # extremely short names are always suspect
    if len(normalized_filename_stem) <= TENSOR_NAMEFIX_MIN_STEM_LENGTH:
        return True, f'extremely short name "{normalized_filename_stem}"'

    # uniqueness guards - long digit runs and hex runs mean a unique id
    if TENSOR_NAMEFIX_UNIQUE_DIGIT_RUN_RE.search(normalized_filename_stem):
        return False, 'contains unique digit run'
    if TENSOR_NAMEFIX_HEX_RUN_RE.search(normalized_filename_stem):
        return False, 'contains hash-like hex run'

    # whole-stem regex rules ( version-only , epoch-only , numeric-only )
    for bad_name_regex, bad_name_reason_label in TENSOR_NAMEFIX_BAD_NAME_REGEXES:
        if bad_name_regex.match(normalized_filename_stem):
            return True, bad_name_reason_label

    # token check - flag when every token is generic or a version marker AND at
    # least one token is a real generic word . this lets acceptable names like
    # "33_v1" ( number + version ) or "11xx_v2_epoch13" pass through .
    filename_stem_tokens = tokenize_tensor_namefix_stem(normalized_filename_stem)
    if (filename_stem_tokens
            and all(
                filename_stem_token in TENSOR_NAMEFIX_GENERIC_TOKENS or TENSOR_NAMEFIX_VERSION_TOKEN_RE.match(filename_stem_token)
                for filename_stem_token in filename_stem_tokens
            )
            and any(filename_stem_token in TENSOR_NAMEFIX_GENERIC_TOKENS for filename_stem_token in filename_stem_tokens)):
        return True, f'all tokens generic: {filename_stem_tokens}'

    # long descriptive stems are fine even if they contain a version token
    if len(normalized_filename_stem) > TENSOR_NAMEFIX_MAX_SUSPECT_STEM_LENGTH:
        return False, 'long descriptive name'

    # fuzzy match against known generic defaults ( catches "traiend_lora" etc )
    squashed_filename_stem = ''.join(filename_stem_tokens)
    if squashed_filename_stem in TENSOR_NAMEFIX_KNOWN_BAD_SQUASHED:
        return True, f'exact match to generic name "{squashed_filename_stem}"'
    if 3 <= len(squashed_filename_stem) <= TENSOR_NAMEFIX_FUZZY_MAX_SQUASHED_LEN:
        for known_bad_squashed_name in TENSOR_NAMEFIX_KNOWN_BAD_SQUASHED:
            fuzzy_match_ratio = difflib.SequenceMatcher(None, squashed_filename_stem, known_bad_squashed_name).ratio()
            if fuzzy_match_ratio >= TENSOR_NAMEFIX_FUZZY_MATCH_THRESHOLD:
                return True, f'fuzzy match to "{known_bad_squashed_name}" ({fuzzy_match_ratio:.2f})'

    return False, 'name looks unique / descriptive'
#endregion


#region HASH
def compute_tensor_namefix_sha256(tensor_file_path, hash_progress_callback=None):
    """Compute the SHA256 hash of a file for Civitai lookup."""
    tensor_sha256_hasher = hashlib.sha256()
    tensor_file_total_size = os.path.getsize(tensor_file_path)

    with open(tensor_file_path, "rb") as tensor_hash_input_file:
        hashed_byte_count = 0
        for file_byte_block in iter(lambda: tensor_hash_input_file.read(65536), b""):
            tensor_sha256_hasher.update(file_byte_block)
            hashed_byte_count += len(file_byte_block)
            if hash_progress_callback:
                hash_progress_callback('Hashing file', hashed_byte_count, tensor_file_total_size)
    return tensor_sha256_hasher.hexdigest()


def query_tensor_namefix_civitai_by_hash(tensor_sha256_hash):
    """Query the Civitai API using the hash to get model information."""
    civitai_request_headers = {'User-Agent': 'Mozilla/5.0'}
    civitai_request_timeout_seconds = 15

    received_not_found_response = False
    last_civitai_query_error = None

    for civitai_api_base_url in TENSOR_NAMEFIX_CIVITAI_API_URLS:
        civitai_query_url = civitai_api_base_url + tensor_sha256_hash
        try:
            civitai_response = requests.get(
                civitai_query_url,
                headers=civitai_request_headers,
                timeout=civitai_request_timeout_seconds,
                allow_redirects=True,
            )
            if civitai_response.status_code == 200:
                try:
                    return civitai_response.json()
                except ValueError as json_parse_error:
                    last_civitai_query_error = json_parse_error
                    print(f"Error parsing JSON from {civitai_api_base_url} for hash {tensor_sha256_hash}: {json_parse_error}")
                    continue
            if civitai_response.status_code == 404:
                received_not_found_response = True
                continue

            last_civitai_query_error = RuntimeError(f"HTTP {civitai_response.status_code}")
            print(f"Error {civitai_response.status_code} while querying {civitai_api_base_url} for hash {tensor_sha256_hash}")
            continue
        except requests.RequestException as civitai_request_error:
            last_civitai_query_error = civitai_request_error
            print(f"Request error while querying {civitai_api_base_url} for hash {tensor_sha256_hash}: {civitai_request_error}")
            continue

    if received_not_found_response:
        print(f"Model not found on Civitai for hash: {tensor_sha256_hash}")
    elif last_civitai_query_error is not None:
        print(f"Failed to query Civitai endpoints for hash {tensor_sha256_hash}: {last_civitai_query_error}")
    else:
        print(f"Failed to query Civitai endpoints for hash {tensor_sha256_hash}")

    return None


def verify_tensor_namefix_hash_in_model_info(civitai_model_info, tensor_sha256_hash):
    """Verify our hash appears in the returned model version file list."""
    if not civitai_model_info:
        return False
    target_sha256_hash = tensor_sha256_hash.lower()
    for model_file_entry in civitai_model_info.get('files', []) or []:
        model_file_hashes = model_file_entry.get('hashes', {}) or {}
        for hash_algorithm_name, hash_value in model_file_hashes.items():
            if hash_algorithm_name.lower() == 'sha256' and str(hash_value).lower() == target_sha256_hash:
                return True
    return False
#endregion


#region FNAME

TENSOR_NAMEFIX_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
TENSOR_NAMEFIX_MAX_NEW_BASENAME_LEN = 120


def make_tensor_namefix_filename_safe(raw_name_text, maximum_filename_length=TENSOR_NAMEFIX_MAX_NEW_BASENAME_LEN):
    """Convert an arbitrary string into a filename-safe token using underscores."""
    filename_safe_text = TENSOR_NAMEFIX_INVALID_FILENAME_CHARS.sub('', raw_name_text)
    filename_safe_text = re.sub(r'\s+', '_', filename_safe_text.strip())
    filename_safe_text = re.sub(r'_+', '_', filename_safe_text)
    filename_safe_text = filename_safe_text.strip('._- ')
    if len(filename_safe_text) > maximum_filename_length:
        filename_safe_text = filename_safe_text[:maximum_filename_length].rstrip('._- ')
    return filename_safe_text


def build_tensor_namefix_basename(civitai_model_info):
    """Build 'Model_Name_version_NAMEFIX' from the civitai model version info."""
    civitai_model_name = (civitai_model_info.get('model', {}) or {}).get('name', '') or 'UnknownModel'
    civitai_version_name = civitai_model_info.get('name', '') or ''

    namefix_filename_parts = [make_tensor_namefix_filename_safe(civitai_model_name)]
    filename_safe_version_name = make_tensor_namefix_filename_safe(civitai_version_name)
    if filename_safe_version_name and filename_safe_version_name.lower() not in namefix_filename_parts[0].lower():
        namefix_filename_parts.append(filename_safe_version_name)

    namefix_basename = '_'.join(filename_part for filename_part in namefix_filename_parts if filename_part)
    if len(namefix_basename) > TENSOR_NAMEFIX_MAX_NEW_BASENAME_LEN:
        namefix_basename = namefix_basename[:TENSOR_NAMEFIX_MAX_NEW_BASENAME_LEN].rstrip('._- ')
    return namefix_basename + TENSOR_NAMEFIX_SUFFIX
#endregion


#region FILEIO

def compute_tensor_namefix_file_hash_quick(tensor_file_path):
    """Compute SHA256 hash of a file for copy verification."""
    with open(tensor_file_path, 'rb') as tensor_hash_input_file:
        return hashlib.sha256(tensor_hash_input_file.read()).hexdigest()


def build_tensor_namefix_unique_destination_path(destination_directory_path, destination_filename):
    """Return a non-colliding destination path , appending _2 _3 ... if needed."""
    destination_file_path = os.path.join(destination_directory_path, destination_filename)
    if not os.path.exists(destination_file_path):
        return destination_file_path
    destination_base_name, destination_file_extension = os.path.splitext(destination_filename)
    destination_collision_counter = 2
    while os.path.exists(os.path.join(destination_directory_path, f"{destination_base_name}_{destination_collision_counter}{destination_file_extension}")):
        destination_collision_counter += 1
    return os.path.join(destination_directory_path, f"{destination_base_name}_{destination_collision_counter}{destination_file_extension}")


def move_tensor_namefix_file_verified(source_file_path, destination_directory_path, new_filename=None):
    """Move a file into destination_directory_path ( optionally renamed ) verifying with hash+size."""
    destination_filename = new_filename or os.path.basename(source_file_path)
    destination_file_path = build_tensor_namefix_unique_destination_path(destination_directory_path, destination_filename)

    print(f"Moving {os.path.basename(source_file_path)} to {destination_file_path}")
    shutil.copy2(source_file_path, destination_file_path)
    time.sleep(TENSOR_NAMEFIX_TRANSFER_DELAY_SECONDS)

    source_file_hash = compute_tensor_namefix_file_hash_quick(source_file_path)
    destination_file_hash = compute_tensor_namefix_file_hash_quick(destination_file_path)
    if source_file_hash == destination_file_hash and os.path.getsize(source_file_path) == os.path.getsize(destination_file_path):
        os.remove(source_file_path)
        print(f"Successfully moved: {os.path.basename(source_file_path)} -> {os.path.basename(destination_file_path)}")
        return destination_file_path

    print(f"Failed to verify the copy of {source_file_path}. Original remains in place.")
    os.remove(destination_file_path)
    return None


def find_tensor_namefix_sidecar_files(tensor_file_path):
    """Find sidecar files belonging to a safetensor ( .civitai.info , .preview.* )."""
    tensor_file_base_path = os.path.splitext(tensor_file_path)[0]
    sidecar_file_paths = []
    civitai_info_file_path = tensor_file_base_path + TENSOR_NAMEFIX_INFO_EXTENSION
    if os.path.exists(civitai_info_file_path):
        sidecar_file_paths.append(civitai_info_file_path)
    for preview_file_extension in TENSOR_NAMEFIX_PREVIEW_EXTENSIONS:
        preview_file_path = tensor_file_base_path + preview_file_extension
        if os.path.exists(preview_file_path):
            sidecar_file_paths.append(preview_file_path)
    return sidecar_file_paths


def load_tensor_namefix_history(scanned_root_directory):
    """Load the namefix history list from 00_namefix_history.json."""
    namefix_history_file_path = os.path.join(scanned_root_directory, TENSOR_NAMEFIX_HISTORY_FILENAME)
    if os.path.exists(namefix_history_file_path):
        try:
            with open(namefix_history_file_path, 'r', encoding='utf-8') as namefix_history_input_file:
                namefix_history_data = json.load(namefix_history_input_file)
            if isinstance(namefix_history_data, list):
                return namefix_history_data
        except Exception as history_load_error:
            print(f"Warning: Failed to load history file {namefix_history_file_path}: {history_load_error}")
    return []


def append_tensor_namefix_history(scanned_root_directory, namefix_history_entry):
    """Append a record to the namefix history file in the scanned root."""
    namefix_history_entries = load_tensor_namefix_history(scanned_root_directory)
    namefix_history_entry['timestamp'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    namefix_history_entries.append(namefix_history_entry)
    namefix_history_file_path = os.path.join(scanned_root_directory, TENSOR_NAMEFIX_HISTORY_FILENAME)
    try:
        with open(namefix_history_file_path, 'w', encoding='utf-8') as namefix_history_output_file:
            json.dump(namefix_history_entries, namefix_history_output_file, indent=2)
    except Exception as history_save_error:
        print(f"Warning: Failed to save history file {namefix_history_file_path}: {history_save_error}")
#endregion


#region SCANFIX
def scan_tensor_namefix_flagged_safetensors(scanned_root_directory, scan_progress_callback=None, scan_detail_callback=None):
    """Walk the tree and return flagged safetensors as ( filepath , reason ) pairs."""
    flagged_safetensor_results = []
    discovered_safetensor_paths = []

    for current_directory_path, child_directory_names, current_filenames in os.walk(scanned_root_directory):
        # do not descend into our own staging folders
        child_directory_names[:] = [
            child_directory_name
            for child_directory_name in child_directory_names
            if child_directory_name != TENSOR_NAMEFIX_STAGING_DIR_NAME
        ]
        for current_filename in current_filenames:
            if os.path.splitext(current_filename)[1].lower() in TENSOR_NAMEFIX_MODEL_EXTENSIONS:
                discovered_safetensor_paths.append(os.path.join(current_directory_path, current_filename))

    discovered_safetensor_count = len(discovered_safetensor_paths)
    print(f"Found {discovered_safetensor_count} safetensors file(s) to check")
    if scan_progress_callback:
        scan_progress_callback('Scanning filenames', 0, discovered_safetensor_count)

    for safetensor_index, safetensor_file_path in enumerate(discovered_safetensor_paths):
        safetensor_filename = os.path.basename(safetensor_file_path)
        filename_is_flagged, filename_flag_reason = flag_tensor_namefix_bad_filename(safetensor_filename)
        relative_safetensor_path = os.path.relpath(safetensor_file_path, scanned_root_directory)
        if filename_is_flagged:
            print(f"  FLAGGED: {relative_safetensor_path}  ({filename_flag_reason})")
            flagged_safetensor_results.append((safetensor_file_path, filename_flag_reason))
        else:
            print(f"  ok: {relative_safetensor_path}  ({filename_flag_reason})")
        if scan_detail_callback:
            scan_detail_callback(
                f"[{safetensor_index + 1}/{discovered_safetensor_count}] {safetensor_filename}: "
                f"{'FLAGGED' if filename_is_flagged else 'ok'}"
            )
        if scan_progress_callback:
            scan_progress_callback('Scanning filenames', safetensor_index + 1, discovered_safetensor_count)

    print(f"\nScan complete: {len(flagged_safetensor_results)} flagged out of {discovered_safetensor_count} safetensors")
    return flagged_safetensor_results


def get_tensor_namefix_sidecar_suffix(sidecar_file_path, tensor_file_path):
    """Return the suffix a sidecar adds to its tensor's stem ( '.civitai.info' , '.preview.png' )."""
    sidecar_filename = os.path.basename(sidecar_file_path)
    tensor_filename_stem = os.path.splitext(os.path.basename(tensor_file_path))[0]
    if sidecar_filename.startswith(tensor_filename_stem):
        return sidecar_filename[len(tensor_filename_stem):]
    return os.path.splitext(sidecar_filename)[1]


def stage_tensor_namefix_file_and_sidecars(tensor_file_path, staging_directory_path):
    """Move a flagged safetensor and its sidecars into the staging folder.

    Returns ( staged_path , [ ( original_sidecar_path , staged_sidecar_path ) ] ) .
    """
    os.makedirs(staging_directory_path, exist_ok=True)
    staged_tensor_path = move_tensor_namefix_file_verified(tensor_file_path, staging_directory_path)
    if not staged_tensor_path:
        return None, []

    staged_sidecar_pairs = []
    for original_sidecar_path in find_tensor_namefix_sidecar_files(tensor_file_path):
        staged_sidecar_path = move_tensor_namefix_file_verified(original_sidecar_path, staging_directory_path)
        if staged_sidecar_path:
            staged_sidecar_pairs.append((original_sidecar_path, staged_sidecar_path))
    return staged_tensor_path, staged_sidecar_pairs


def restore_tensor_namefix_from_staging(staged_tensor_path, original_directory_path, staged_sidecar_pairs, original_filename=None):
    """Move a staged file and its sidecars back unchanged to the original folder."""
    restored_tensor_path = move_tensor_namefix_file_verified(
        staged_tensor_path,
        original_directory_path,
        new_filename=original_filename,
    )
    for original_sidecar_path, staged_sidecar_path in staged_sidecar_pairs:
        move_tensor_namefix_file_verified(
            staged_sidecar_path,
            original_directory_path,
            new_filename=os.path.basename(original_sidecar_path),
        )
    return restored_tensor_path


def commit_tensor_namefix_rename(
    staged_tensor_path,
    original_directory_path,
    new_namefix_basename,
    staged_sidecar_pairs,
    civitai_model_info,
    original_tensor_file_path,
):
    """Move the staged file back to its original folder under the new name.

    Renames sidecars to match the new base , and writes a fresh .civitai.info
    if the file did not already have one .
    Returns the final new path or None on failure .
    """
    new_tensor_filename = new_namefix_basename + '.safetensors'
    renamed_tensor_path = move_tensor_namefix_file_verified(
        staged_tensor_path,
        original_directory_path,
        new_filename=new_tensor_filename,
    )
    if not renamed_tensor_path:
        return None

    renamed_tensor_base_name = os.path.splitext(os.path.basename(renamed_tensor_path))[0]
    renamed_tensor_base_path = os.path.join(original_directory_path, renamed_tensor_base_name)
    civitai_info_sidecar_moved = False
    for original_sidecar_path, staged_sidecar_path in staged_sidecar_pairs:
        sidecar_file_suffix = get_tensor_namefix_sidecar_suffix(original_sidecar_path, original_tensor_file_path)
        if sidecar_file_suffix == TENSOR_NAMEFIX_INFO_EXTENSION:
            civitai_info_sidecar_moved = True
        move_tensor_namefix_file_verified(
            staged_sidecar_path,
            original_directory_path,
            new_filename=renamed_tensor_base_name + sidecar_file_suffix,
        )

    if not civitai_info_sidecar_moved and civitai_model_info:
        civitai_info_output_path = renamed_tensor_base_path + TENSOR_NAMEFIX_INFO_EXTENSION
        try:
            with open(civitai_info_output_path, 'w', encoding='utf-8') as civitai_info_output_file:
                json.dump(civitai_model_info, civitai_info_output_file, indent=4)
            print(f"  Saved civitai info to {os.path.basename(civitai_info_output_path)}")
        except Exception as civitai_info_save_error:
            print(f"  Error saving info file: {civitai_info_save_error}")

    return renamed_tensor_path


def process_tensor_namefix_files(scanned_root_directory, require_hash_verify=True, progress_callback=None, detail_callback=None):
    """Full pipeline: flag badly named safetensors and rename them via Civitai.

    Each flagged file is moved into a staging folder , hashed , looked up on
    Civitai , then moved back to its original folder with a
    "Model_version_NAMEFIX" filename . A history entry is written for every
    processed file .
    """
    print(f"\n[Starting namefix in: {scanned_root_directory}]")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    flagged_safetensor_results = scan_tensor_namefix_flagged_safetensors(
        scanned_root_directory,
        scan_detail_callback=detail_callback,
    )
    flagged_safetensor_count = len(flagged_safetensor_results)
    if flagged_safetensor_count == 0:
        print("No badly named safetensors found.")
        return 0

    staging_directory_path = os.path.join(scanned_root_directory, TENSOR_NAMEFIX_STAGING_DIR_NAME)
    renamed_file_count = 0
    no_match_file_count = 0
    failed_file_count = 0

    for flagged_file_index, (tensor_file_path, filename_flag_reason) in enumerate(flagged_safetensor_results):
        tensor_filename = os.path.basename(tensor_file_path)
        original_directory_path = os.path.dirname(tensor_file_path)
        print(f"\n--- [{flagged_file_index + 1}/{flagged_safetensor_count}] {tensor_filename} ({filename_flag_reason}) ---")
        if detail_callback:
            detail_callback(f"[{flagged_file_index + 1}/{flagged_safetensor_count}] {tensor_filename}: staging...")

        namefix_history_entry = {
            'original_name': tensor_filename,
            'original_path': tensor_file_path,
            'reason': filename_flag_reason,
            'sha256': None,
            'new_name': None,
            'new_path': None,
            'hash_verified': False,
            'status': 'failed',
        }

        # Step 1: isolate the safetensor ( and sidecars ) in the staging folder
        staged_tensor_path, staged_sidecar_pairs = stage_tensor_namefix_file_and_sidecars(
            tensor_file_path,
            staging_directory_path,
        )
        if not staged_tensor_path:
            print(f"  Failed to stage {tensor_filename}, skipping")
            namefix_history_entry['status'] = 'stage_failed'
            append_tensor_namefix_history(scanned_root_directory, namefix_history_entry)
            failed_file_count += 1
            continue

        # Step 2: hash the staged file
        if detail_callback:
            detail_callback(f"[{flagged_file_index + 1}/{flagged_safetensor_count}] {tensor_filename}: hashing...")
        try:
            tensor_sha256_hash = compute_tensor_namefix_sha256(staged_tensor_path, progress_callback)
        except Exception as tensor_hash_error:
            print(f"  Error hashing staged file: {tensor_hash_error}")
            restore_tensor_namefix_from_staging(
                staged_tensor_path,
                original_directory_path,
                staged_sidecar_pairs,
                original_filename=tensor_filename,
            )
            namefix_history_entry['status'] = 'hash_failed'
            append_tensor_namefix_history(scanned_root_directory, namefix_history_entry)
            failed_file_count += 1
            continue
        namefix_history_entry['sha256'] = tensor_sha256_hash
        print(f"  SHA256: {tensor_sha256_hash[:16]}...")

        # Step 3: query Civitai by hash
        if detail_callback:
            detail_callback(f"[{flagged_file_index + 1}/{flagged_safetensor_count}] {tensor_filename}: querying Civitai...")
        civitai_model_info = query_tensor_namefix_civitai_by_hash(tensor_sha256_hash)
        time.sleep(TENSOR_NAMEFIX_API_RATE_LIMIT_DELAY_SECONDS)

        if not civitai_model_info:
            print(f"  No Civitai match for {tensor_filename}, restoring")
            restore_tensor_namefix_from_staging(
                staged_tensor_path,
                original_directory_path,
                staged_sidecar_pairs,
                original_filename=tensor_filename,
            )
            namefix_history_entry['status'] = 'no_match'
            append_tensor_namefix_history(scanned_root_directory, namefix_history_entry)
            no_match_file_count += 1
            continue

        # Step 4: verify the hash inside the returned file list
        civitai_hash_verified = verify_tensor_namefix_hash_in_model_info(civitai_model_info, tensor_sha256_hash)
        namefix_history_entry['hash_verified'] = civitai_hash_verified
        if require_hash_verify and not civitai_hash_verified:
            print(f"  Hash not found in Civitai file list for {tensor_filename}, not renaming")
            restore_tensor_namefix_from_staging(
                staged_tensor_path,
                original_directory_path,
                staged_sidecar_pairs,
                original_filename=tensor_filename,
            )
            namefix_history_entry['status'] = 'unverified'
            append_tensor_namefix_history(scanned_root_directory, namefix_history_entry)
            no_match_file_count += 1
            continue

        civitai_model_name = (civitai_model_info.get('model', {}) or {}).get('name', '')
        civitai_version_name = civitai_model_info.get('name', '')
        print(f"  Matched: {civitai_model_name} / {civitai_version_name} (hash_verified={civitai_hash_verified})")

        namefix_history_entry['model_id'] = civitai_model_info.get('modelId')
        namefix_history_entry['model_name'] = civitai_model_name
        namefix_history_entry['version_id'] = civitai_model_info.get('id')
        namefix_history_entry['version_name'] = civitai_version_name
        namefix_history_entry['base_model'] = civitai_model_info.get('baseModel')
        namefix_history_entry['model_type'] = (civitai_model_info.get('model', {}) or {}).get('type')

        # Step 5: build the filename safe name + _NAMEFIX and move back renamed
        new_namefix_basename = build_tensor_namefix_basename(civitai_model_info)
        if detail_callback:
            detail_callback(
                f"[{flagged_file_index + 1}/{flagged_safetensor_count}] {tensor_filename}: "
                f"renaming to {new_namefix_basename}..."
            )
        renamed_tensor_path = commit_tensor_namefix_rename(
            staged_tensor_path,
            original_directory_path,
            new_namefix_basename,
            staged_sidecar_pairs,
            civitai_model_info,
            tensor_file_path,
        )

        if not renamed_tensor_path:
            print(f"  Rename failed for {tensor_filename}, restoring")
            restore_tensor_namefix_from_staging(
                staged_tensor_path,
                original_directory_path,
                staged_sidecar_pairs,
                original_filename=tensor_filename,
            )
            namefix_history_entry['status'] = 'rename_failed'
            append_tensor_namefix_history(scanned_root_directory, namefix_history_entry)
            failed_file_count += 1
            continue

        namefix_history_entry['new_name'] = os.path.basename(renamed_tensor_path)
        namefix_history_entry['new_path'] = renamed_tensor_path
        namefix_history_entry['status'] = 'renamed'
        append_tensor_namefix_history(scanned_root_directory, namefix_history_entry)
        renamed_file_count += 1
        print(f"  RENAMED: {tensor_filename} -> {os.path.basename(renamed_tensor_path)}")

    # clean up the staging folder if nothing is left inside
    try:
        if os.path.isdir(staging_directory_path) and not os.listdir(staging_directory_path):
            os.rmdir(staging_directory_path)
            print(f"\nRemoved empty staging folder: {staging_directory_path}")
    except Exception as staging_cleanup_error:
        print(f"Warning: could not remove staging folder: {staging_cleanup_error}")

    print(f"\n{'=' * 60}")
    print("Namefix complete.")
    print(f"  Flagged:   {flagged_safetensor_count}")
    print(f"  Renamed:   {renamed_file_count}")
    print(f"  No match:  {no_match_file_count}")
    print(f"  Failed:    {failed_file_count}")
    print(f"  History:   {os.path.join(scanned_root_directory, TENSOR_NAMEFIX_HISTORY_FILENAME)}")

    if detail_callback:
        detail_callback(
            f"Complete: {renamed_file_count}/{flagged_safetensor_count} renamed | "
            f"{no_match_file_count} no match | {failed_file_count} failed"
        )
    return renamed_file_count
#endregion


#region LOG
class TensorNamefixTextRedirector:
    """Thread-safe stdout sink that queues text for the Tk main thread."""

    def __init__(self, log_text_widget):
        self.log_text_widget = log_text_widget
        self.pending_log_text_queue = queue.Queue()

    def write(self, output_text):
        self.pending_log_text_queue.put(str(output_text))

    def flush(self):
        pass

    def flush_pending_output(self):
        """Write queued text to the log widget. Must run in the Tk main thread."""
        pending_output_parts = []
        while True:
            try:
                pending_output_parts.append(self.pending_log_text_queue.get_nowait())
            except queue.Empty:
                break
        if not pending_output_parts:
            return
        self.log_text_widget.configure(state='normal')
        self.log_text_widget.insert(tk.END, ''.join(pending_output_parts))
        self.log_text_widget.see(tk.END)
        self.log_text_widget.configure(state='disabled')


class TensorNamefixOutputMultiplexer:
    """Stream multiplexer that redirects output to multiple destinations."""
    def __init__(self, *output_streams):
        if not output_streams:
            raise ValueError("At least one output stream must be provided")
        self.output_streams = output_streams

    def write(self, output_text):
        if not isinstance(output_text, str):
            output_text = str(output_text)
        for output_stream in self.output_streams:
            try:
                output_stream.write(output_text)
            except Exception as stream_write_error:
                print(
                    f"Warning: Failed to write to stream {output_stream}: {stream_write_error}",
                    file=sys.__stderr__,
                )

    def flush(self):
        for output_stream in self.output_streams:
            try:
                output_stream.flush()
            except Exception as stream_flush_error:
                print(
                    f"Warning: Failed to flush stream {output_stream}: {stream_flush_error}",
                    file=sys.__stderr__,
                )
#endregion


#region UI
class TensorNamefixGUI:
    #region INIT
    def __init__(self):
        self.tensor_namefix_root_window = None
        self.tensor_folder_path_entry = None
        self.tensor_namefix_progressbar = None
        self.tensor_namefix_progress_label = None
        self.tensor_namefix_detail_label = None
        self.tensor_namefix_log_text_widget = None
        self.scan_names_button = None
        self.fix_names_button = None
        self.require_hash_verify_variable = None
        self.tensor_namefix_text_redirector = None
        self.build_tensor_namefix_ui()
    #endregion

    #region STYLE
    def configure_tensor_namefix_ui_styles(self):
        """Configure the clam ttk theme and project dark widget colors."""
        tensor_namefix_ttk_style = ttk.Style(self.tensor_namefix_root_window)
        tensor_namefix_ttk_style.theme_use('clam')
        tensor_namefix_ttk_style.configure('TFrame', background=TENSOR_NAMEFIX_WINDOW_BG_COLOR)
        tensor_namefix_ttk_style.configure(
            'TLabel',
            background=TENSOR_NAMEFIX_WINDOW_BG_COLOR,
            foreground=TENSOR_NAMEFIX_STATIC_LABEL_FG_COLOR,
        )
        tensor_namefix_ttk_style.configure(
            'TEntry',
            fieldbackground=TENSOR_NAMEFIX_INPUT_FIELD_BG_COLOR,
            foreground=TENSOR_NAMEFIX_INPUT_FIELD_FG_COLOR,
            insertcolor=TENSOR_NAMEFIX_INPUT_FIELD_FG_COLOR,
        )
        tensor_namefix_ttk_style.map(
            'TEntry',
            fieldbackground=[('disabled', '#222222')],
            foreground=[('disabled', '#666666')],
        )

        for button_category_name, button_category_colors in TENSOR_NAMEFIX_BUTTON_CATEGORY_COLORS.items():
            normal_color, active_color, pressed_color = button_category_colors
            button_style_name = f'{button_category_name}.TButton'
            tensor_namefix_ttk_style.configure(
                button_style_name,
                background=normal_color,
                foreground=TENSOR_NAMEFIX_BUTTON_FG_COLOR,
                bordercolor='#222222',
                focusthickness=0,
                padding=(8, 3),
            )
            tensor_namefix_ttk_style.map(
                button_style_name,
                background=[('pressed', pressed_color), ('active', active_color), ('disabled', '#333333')],
                foreground=[('disabled', '#777777')],
            )
        tensor_namefix_ttk_style.configure('TButton', padding=(8, 3))

        tensor_namefix_ttk_style.configure(
            'TProgressbar',
            troughcolor=TENSOR_NAMEFIX_INPUT_FIELD_BG_COLOR,
            background=TENSOR_NAMEFIX_SCROLLBAR_SLIDER_COLOR,
            bordercolor='#222222',
            lightcolor=TENSOR_NAMEFIX_SCROLLBAR_SLIDER_COLOR,
            darkcolor=TENSOR_NAMEFIX_SCROLLBAR_SLIDER_COLOR,
        )
        tensor_namefix_ttk_style.configure(
            'TScrollbar',
            background=TENSOR_NAMEFIX_SCROLLBAR_SLIDER_COLOR,
            troughcolor=TENSOR_NAMEFIX_SCROLLBAR_TROUGH_COLOR,
            arrowcolor=TENSOR_NAMEFIX_SCROLLBAR_SLIDER_COLOR,
            bordercolor=TENSOR_NAMEFIX_SCROLLBAR_TROUGH_COLOR,
            darkcolor=TENSOR_NAMEFIX_SCROLLBAR_SLIDER_COLOR,
            lightcolor=TENSOR_NAMEFIX_SCROLLBAR_SLIDER_COLOR,
        )
        tensor_namefix_ttk_style.map(
            'TScrollbar',
            background=[
                ('pressed', '#0f6fe0'),
                ('active', TENSOR_NAMEFIX_SCROLLBAR_SLIDER_ACTIVE_COLOR),
                ('disabled', '#444444'),
            ],
            arrowcolor=[('disabled', '#444444')],
        )

    @staticmethod
    def create_tensor_namefix_state_toggle(parent_widget, toggle_text, toggle_bool_variable):
        """Create a solid red/green toggle face driven by the variable trace."""
        tensor_namefix_toggle_widget = tk.Checkbutton(
            parent_widget,
            text=toggle_text,
            variable=toggle_bool_variable,
            indicatoron=False,
            bg=TENSOR_NAMEFIX_TOGGLE_OFF_BG_COLOR,
            fg=TENSOR_NAMEFIX_TOGGLE_TEXT_COLOR,
            activebackground=TENSOR_NAMEFIX_TOGGLE_OFF_BG_COLOR,
            activeforeground=TENSOR_NAMEFIX_TOGGLE_TEXT_COLOR,
            selectcolor=TENSOR_NAMEFIX_TOGGLE_ON_BG_COLOR,
            font=('Segoe UI', 9, 'bold'),
            padx=10,
            pady=3,
            bd=1,
            relief=tk.RAISED,
            cursor='hand2',
        )

        def refresh_tensor_namefix_toggle_face(*_trace_args):
            tensor_namefix_toggle_is_on = bool(toggle_bool_variable.get())
            tensor_namefix_toggle_widget.configure(
                bg=TENSOR_NAMEFIX_TOGGLE_ON_BG_COLOR if tensor_namefix_toggle_is_on else TENSOR_NAMEFIX_TOGGLE_OFF_BG_COLOR,
                activebackground=TENSOR_NAMEFIX_TOGGLE_ON_BG_COLOR if tensor_namefix_toggle_is_on else TENSOR_NAMEFIX_TOGGLE_OFF_BG_COLOR,
            )

        toggle_bool_variable.trace_add('write', refresh_tensor_namefix_toggle_face)
        tensor_namefix_toggle_widget.after_idle(refresh_tensor_namefix_toggle_face)
        return tensor_namefix_toggle_widget
    #endregion

    #region BUILD
    def build_tensor_namefix_ui(self):
        """Initialize the main UI components."""
        self.tensor_namefix_root_window = tk.Tk()
        self.tensor_namefix_root_window.title('Tensor NameFix - Rename badly named safetensors via Civitai hash')
        self.tensor_namefix_root_window.geometry('700x600')
        self.tensor_namefix_root_window.configure(bg=TENSOR_NAMEFIX_WINDOW_BG_COLOR)
        self.configure_tensor_namefix_ui_styles()

        folder_selection_frame = tk.Frame(
            self.tensor_namefix_root_window,
            bg=TENSOR_NAMEFIX_WINDOW_BG_COLOR,
            padx=10,
            pady=10,
        )
        folder_selection_frame.pack(expand=False, fill='x')
        folder_selection_frame.columnconfigure(0, weight=0)
        folder_selection_frame.columnconfigure(1, weight=1)
        folder_selection_frame.columnconfigure(2, weight=0)

        folder_path_label = tk.Label(
            folder_selection_frame,
            text='Folder Path:',
            bg=TENSOR_NAMEFIX_WINDOW_BG_COLOR,
            fg=TENSOR_NAMEFIX_STATIC_LABEL_FG_COLOR,
        )
        folder_path_label.grid(row=0, column=0, sticky='w', padx=(0, 5))

        self.tensor_folder_path_entry = ttk.Entry(folder_selection_frame)
        self.tensor_folder_path_entry.grid(row=0, column=1, sticky='ew', padx=(0, 5))

        browse_folder_button = ttk.Button(
            folder_selection_frame,
            text='Browse',
            command=self.browse_tensor_folder,
            style='transport.TButton',
        )
        browse_folder_button.grid(row=0, column=2, sticky='w')

        tool_selection_frame = tk.Frame(
            self.tensor_namefix_root_window,
            bg=TENSOR_NAMEFIX_WINDOW_BG_COLOR,
            padx=10,
            pady=5,
        )
        tool_selection_frame.pack(expand=False, fill='x')

        tool_selection_label = tk.Label(
            tool_selection_frame,
            text='Select Tool:',
            bg=TENSOR_NAMEFIX_WINDOW_BG_COLOR,
            fg=TENSOR_NAMEFIX_SECTION_TITLE_FG_COLOR,
            font=('Segoe UI', 10, 'bold'),
        )
        tool_selection_label.pack(anchor='w')

        tool_buttons_frame = tk.Frame(tool_selection_frame, bg=TENSOR_NAMEFIX_WINDOW_BG_COLOR)
        tool_buttons_frame.pack(fill='x', pady=(5, 0))
        for tool_button_column_index in range(2):
            tool_buttons_frame.columnconfigure(tool_button_column_index, weight=1, uniform='tensor_namefix_button')

        self.scan_names_button = ttk.Button(
            tool_buttons_frame,
            text='Scan Names (Preview)',
            command=self.start_tensor_namefix_scan,
            style='analysis.TButton',
        )
        self.scan_names_button.grid(row=0, column=0, sticky='ew', padx=(0, 3))

        self.fix_names_button = ttk.Button(
            tool_buttons_frame,
            text='Fix Bad Names',
            command=self.start_tensor_namefix_process,
            style='useredit.TButton',
        )
        self.fix_names_button.grid(row=0, column=1, sticky='ew', padx=(3, 0))

        options_frame = tk.Frame(
            self.tensor_namefix_root_window,
            bg=TENSOR_NAMEFIX_WINDOW_BG_COLOR,
            padx=10,
            pady=5,
        )
        options_frame.pack(expand=False, fill='x')

        self.require_hash_verify_variable = tk.BooleanVar(value=True)
        hash_verify_toggle_widget = self.create_tensor_namefix_state_toggle(
            options_frame,
            'Require hash match in Civitai file list (recommended)',
            self.require_hash_verify_variable,
        )
        hash_verify_toggle_widget.pack(anchor='w')

        self.tensor_namefix_progressbar = ttk.Progressbar(
            self.tensor_namefix_root_window,
            orient='horizontal',
            length=500,
            mode='determinate',
        )
        self.tensor_namefix_progressbar.pack(pady=(10, 0))
        self.tensor_namefix_progress_label = tk.Label(
            self.tensor_namefix_root_window,
            text='',
            bg=TENSOR_NAMEFIX_WINDOW_BG_COLOR,
            fg=TENSOR_NAMEFIX_STATIC_LABEL_FG_COLOR,
        )
        self.tensor_namefix_progress_label.pack()

        self.tensor_namefix_detail_label = tk.Label(
            self.tensor_namefix_root_window,
            text='',
            bg=TENSOR_NAMEFIX_WINDOW_BG_COLOR,
            fg=TENSOR_NAMEFIX_MUTED_LABEL_FG_COLOR,
            font=('Consolas', 9),
            anchor='w',
            wraplength=660,
        )
        self.tensor_namefix_detail_label.pack(fill='x', padx=22)

        log_label = tk.Label(
            self.tensor_namefix_root_window,
            text='Log:',
            bg=TENSOR_NAMEFIX_WINDOW_BG_COLOR,
            fg=TENSOR_NAMEFIX_STATIC_LABEL_FG_COLOR,
        )
        log_label.pack(anchor='w', padx=22)

        log_text_frame = tk.Frame(self.tensor_namefix_root_window, bg=TENSOR_NAMEFIX_WINDOW_BG_COLOR)
        log_text_frame.pack(expand=True, fill='both', padx=20, pady=(0, 20))
        self.tensor_namefix_log_text_widget = tk.Text(
            log_text_frame,
            wrap=tk.WORD,
            height=20,
            width=70,
            font=('Consolas', 10),
            bg=TENSOR_NAMEFIX_INPUT_FIELD_BG_COLOR,
            fg=TENSOR_NAMEFIX_INPUT_FIELD_FG_COLOR,
            insertbackground=TENSOR_NAMEFIX_INPUT_FIELD_FG_COLOR,
            selectbackground=TENSOR_NAMEFIX_INPUT_SELECT_BG_COLOR,
            selectforeground='#ffffff',
            highlightthickness=0,
            relief=tk.FLAT,
        )
        log_text_scrollbar = ttk.Scrollbar(
            log_text_frame,
            orient=tk.VERTICAL,
            command=self.tensor_namefix_log_text_widget.yview,
        )
        self.tensor_namefix_log_text_widget.configure(yscrollcommand=log_text_scrollbar.set)
        log_text_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.tensor_namefix_log_text_widget.pack(side=tk.LEFT, expand=True, fill='both')
        self.tensor_namefix_log_text_widget.configure(state='disabled')
        self.tensor_namefix_text_redirector = TensorNamefixTextRedirector(self.tensor_namefix_log_text_widget)
        self.poll_tensor_namefix_log_queue()
    #endregion

    #region LOG
    def poll_tensor_namefix_log_queue(self):
        """Drain queued worker-thread log text on the Tk main thread."""
        if self.tensor_namefix_text_redirector is not None:
            self.tensor_namefix_text_redirector.flush_pending_output()
        self.tensor_namefix_root_window.after(50, self.poll_tensor_namefix_log_queue)

    def append_tensor_namefix_log_message(self, output_text, mirror_to_console=False):
        """Append text to the visible log and optionally mirror it to the real console."""
        if self.tensor_namefix_text_redirector is not None:
            self.tensor_namefix_text_redirector.flush_pending_output()
        self.tensor_namefix_log_text_widget.configure(state='normal')
        self.tensor_namefix_log_text_widget.insert(tk.END, output_text)
        self.tensor_namefix_log_text_widget.see(tk.END)
        self.tensor_namefix_log_text_widget.configure(state='disabled')
        if mirror_to_console:
            print(output_text, end='')

    def setup_tensor_namefix_logging(self):
        """Setup logging redirection for operations while preserving console output."""
        original_stdout_stream = sys.stdout
        operation_log_capture = io.StringIO()
        sys.stdout = TensorNamefixOutputMultiplexer(
            self.tensor_namefix_text_redirector,
            operation_log_capture,
            original_stdout_stream,
        )
        return original_stdout_stream, operation_log_capture
    #endregion

    #region OPS
    def browse_tensor_folder(self):
        """Browse and select a folder."""
        selected_folder_path = filedialog.askdirectory()
        if selected_folder_path:
            self.tensor_folder_path_entry.delete(0, tk.END)
            self.tensor_folder_path_entry.insert(0, selected_folder_path)
            print(f"Selected folder: {selected_folder_path}")
        else:
            print('No folder selected.')

    def update_tensor_namefix_progress_ui(self, progress_stage_text, current_progress_count, total_progress_count):
        """Update progress bar and label."""
        def apply_progress_update():
            progress_percentage = (current_progress_count / total_progress_count) * 100 if total_progress_count > 0 else 0
            self.tensor_namefix_progressbar['value'] = progress_percentage
            self.tensor_namefix_progress_label.config(
                text=f'{progress_stage_text}: {current_progress_count}/{total_progress_count} ({progress_percentage:.1f}%)'
            )
        self.tensor_namefix_root_window.after(0, apply_progress_update)

    def update_tensor_namefix_detail_ui(self, detail_status_text):
        """Update the subtask detail status label."""
        def apply_detail_update():
            self.tensor_namefix_detail_label.config(text=detail_status_text)
        self.tensor_namefix_root_window.after(0, apply_detail_update)

    def prepare_tensor_namefix_ui_for_operation(self):
        """Prepare UI for starting an operation."""
        self.tensor_namefix_log_text_widget.configure(state='normal')
        self.tensor_namefix_log_text_widget.delete(1.0, tk.END)
        self.tensor_namefix_log_text_widget.configure(state='disabled')
        self.tensor_namefix_progressbar['value'] = 0
        self.tensor_namefix_progress_label.config(text='')
        self.tensor_namefix_detail_label.config(text='')

    def save_tensor_namefix_report(self, scanned_folder_path, operation_log_content, report_filename_prefix):
        """Save operation report to file."""
        report_timestamp = time.strftime('%Y-%m-%d_%H-%M-%S')
        operation_report_path = os.path.join(scanned_folder_path, f'{report_filename_prefix}_{report_timestamp}.txt')
        with open(operation_report_path, 'w', encoding='utf-8') as operation_report_file:
            operation_report_file.write(operation_log_content)
        return operation_report_path

    def get_valid_tensor_folder_path(self):
        """Return the folder path if valid, else None."""
        selected_folder_path = self.tensor_folder_path_entry.get()
        if not selected_folder_path or not os.path.isdir(selected_folder_path):
            self.append_tensor_namefix_log_message(
                'Error: Please enter a valid folder path.\n',
                mirror_to_console=True,
            )
            return None
        return selected_folder_path

    @staticmethod
    def set_tensor_namefix_button_enabled(tensor_namefix_button, button_should_be_enabled):
        """Enable or disable a ttk button using its state flags."""
        if button_should_be_enabled:
            tensor_namefix_button.state(['!disabled'])
        else:
            tensor_namefix_button.state(['disabled'])

    def start_tensor_namefix_scan(self):
        """Start the filename scan preview ( no changes made )."""
        scanned_folder_path = self.get_valid_tensor_folder_path()
        if not scanned_folder_path:
            return

        self.prepare_tensor_namefix_ui_for_operation()
        self.set_tensor_namefix_button_enabled(self.scan_names_button, False)
        threading.Thread(
            target=self.run_tensor_namefix_scan_worker,
            args=(scanned_folder_path,),
            daemon=True,
        ).start()

    def run_tensor_namefix_scan_worker(self, scanned_folder_path):
        """Execute the scan preview operation."""
        original_stdout_stream, operation_log_capture = self.setup_tensor_namefix_logging()
        try:
            flagged_safetensor_results = scan_tensor_namefix_flagged_safetensors(
                scanned_folder_path,
                scan_progress_callback=self.update_tensor_namefix_progress_ui,
                scan_detail_callback=self.update_tensor_namefix_detail_ui,
            )
            self.save_tensor_namefix_report(
                scanned_folder_path,
                operation_log_capture.getvalue(),
                '00_namefix_scan_report',
            )
            self.show_tensor_namefix_scan_completion(flagged_safetensor_results)
        finally:
            sys.stdout = original_stdout_stream

    def show_tensor_namefix_scan_completion(self, flagged_safetensor_results):
        """Show completion message for the scan preview."""
        def apply_scan_completion():
            scan_completion_lines = [
                '\n[Scan completed]',
                f'Flagged files: {len(flagged_safetensor_results)}',
            ]
            scan_completion_lines.extend(
                f'  - {flagged_file_path} ({filename_flag_reason})'
                for flagged_file_path, filename_flag_reason in flagged_safetensor_results
            )
            self.append_tensor_namefix_log_message(
                '\n'.join(scan_completion_lines) + '\n',
                mirror_to_console=True,
            )
            self.set_tensor_namefix_button_enabled(self.scan_names_button, True)
            self.tensor_namefix_progress_label.config(text='Done.')
        self.tensor_namefix_root_window.after(0, apply_scan_completion)

    def start_tensor_namefix_process(self):
        """Start the fix bad names process."""
        scanned_folder_path = self.get_valid_tensor_folder_path()
        if not scanned_folder_path:
            return

        self.prepare_tensor_namefix_ui_for_operation()
        self.set_tensor_namefix_button_enabled(self.fix_names_button, False)
        require_hash_verify = self.require_hash_verify_variable.get()
        threading.Thread(
            target=self.run_tensor_namefix_process_worker,
            args=(scanned_folder_path, require_hash_verify),
            daemon=True,
        ).start()

    def run_tensor_namefix_process_worker(self, scanned_folder_path, require_hash_verify):
        """Execute the namefix operation."""
        original_stdout_stream, operation_log_capture = self.setup_tensor_namefix_logging()
        try:
            renamed_file_count = process_tensor_namefix_files(
                scanned_folder_path,
                require_hash_verify=require_hash_verify,
                progress_callback=self.update_tensor_namefix_progress_ui,
                detail_callback=self.update_tensor_namefix_detail_ui,
            )
            self.save_tensor_namefix_report(
                scanned_folder_path,
                operation_log_capture.getvalue(),
                '00_namefix_report',
            )
            self.show_tensor_namefix_process_completion(renamed_file_count, scanned_folder_path)
        finally:
            sys.stdout = original_stdout_stream

    def show_tensor_namefix_process_completion(self, renamed_file_count, scanned_folder_path):
        """Show completion message for the namefix operation."""
        def apply_namefix_completion():
            self.append_tensor_namefix_log_message(
                '\n[Namefix completed]\n'
                f'Files renamed: {renamed_file_count}\n'
                f'History file: {os.path.join(scanned_folder_path, TENSOR_NAMEFIX_HISTORY_FILENAME)}\n',
                mirror_to_console=True,
            )
            self.set_tensor_namefix_button_enabled(self.fix_names_button, True)
            self.tensor_namefix_progress_label.config(text='Done.')
        self.tensor_namefix_root_window.after(0, apply_namefix_completion)
    #endregion

    def run(self):
        """Start the main UI loop."""
        self.tensor_namefix_root_window.mainloop()
#endregion


#region ENTRY
def run_tensor_namefix_gui():
    tensor_namefix_application = TensorNamefixGUI()
    tensor_namefix_application.run()


if __name__ == '__main__':
    run_tensor_namefix_gui()
#endregion
