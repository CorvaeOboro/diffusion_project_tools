"""
IMAGE METADATA BAD WORD SCANNER
review image frontmatter data and workflows for badwords 
Batch and single-image tool for scanning Stable Diffusion image metadata for bad word list matches
using local bad_words.txt by default , set and edit your own good and bad words 

Workflow Overview:
1. **Load Bad/Good Word Lists:**
   - On startup, the tool loads `bad_words.txt` (and optionally `good_words.txt`) from the script directory or user-specified locations.
   - The user can load or update these lists at any time via the UI buttons "Load Bad Words List" or "Load Good Words List".

Add Words Manually: = Users may manually add new bad or good words using the input fields and "Add Bad Word"/"Add Good Word" buttons. These are immediately saved to the appropriate file and update the in-memory lists.

3. **Load and Scan Files:**
   - Users load an image or JSON file using "Load File (Image/JSON)". The tool extracts metadata and scans for matches against the loaded bad/good word lists.
   - Scan results are displayed in three columns: Bad Words Found, Good Words Found, Unknown Words Found.

4. **Interact with Results:**
   - Users can double-click bad/unknown words in the lists to move them between categories, updating the relevant word list files and triggering a re-scan.
   - double clicking Unknown words added to Bad words list
   - Right-clicking Unknown words allows adding them to the good words list.

Batch Operations: =  The tool supports batch scanning and cleaning of folders, using the current word lists for all operations.
Saving and Cleaning: = Cleaned JSON or images can be saved, with the option to overwrite or add a suffix, using the current state of the word lists.
All word list management  while the UI provides an interactive and immediate way to manage and update these lists and review scan results.

VERSION:: 20261219
STATUS:: working
DESCRIPTIONSHORT:: Stable Diffusion metadata bad-word scanner and cleaner.
DESCRIPTIONLONG:: Scans image metadata and JSON files for configurable bad, good, and unknown words. Provides interactive word-list management, single-file review, drag-and-drop scanning, batch scanning, metadata cleaning, backup creation, and cleaned JSON export through a PyQt UI.
NAMESHORT:: Badword Scanner
NAMELONG:: Image Metadata Badword Scanner
"""

#region DOCS
# Workflow: bad_words.txt and good_words.txt load on startup from the tool directory,
# current working directory, or a user-selected file. Words added in the UI are saved
# immediately and the active scan is refreshed.
# Image and JSON scan results are grouped into bad, good, and unknown word columns.
# Double-clicking unknown words moves them to the bad-word list; right-clicking unknown
# words adds them to the good-word list. Double-clicking bad words moves them to good.
# Batch scan reports files containing bad words. Batch clean creates image backups and
# removes configured bad words from PNG text metadata or JSON string values.
# TODO: long good words should protect against small bad word removal.
#endregion

#region IMPORT
import sys
import os
import re
from enum import Enum
from typing import Set, Tuple, Optional

from PyQt5.QtWidgets import (
    QApplication, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel, QListWidget,
    QFileDialog, QWidget, QSizePolicy
)
from PyQt5.QtCore import Qt

import qdarkstyle
import json
from PIL import Image
from PIL.PngImagePlugin import PngInfo

try:
    from sd_parsers import parse_image
except ImportError:
    parse_image = None
#endregion

#region TYPES
class WordListType(Enum):
    """Enumeration for different types of word lists."""
    BAD_WORDS = "bad"
    GOOD_WORDS = "good"
#endregion

#region SCANNER
def debug_print(badword_scan_debug_message): #33
    print(f"[ImageMetadataScanner] {badword_scan_debug_message}")

class ImageMetadataScanner:
    """
    Core logic for extracting and parsing Stable Diffusion metadata from images, supporting
    Automatic1111, ComfyUI, and generic PNG/JPG workflows. Includes debug output.
    """
    def __init__(self, bad_words=None): #41
        self.bad_words = set(bad_words) if bad_words else set()

    def set_bad_words(self, bad_words): #44
        self.bad_words = set(bad_words)

    def extract_metadata_text(self, image_file_path): #47
        debug_print(f"Opening file: {image_file_path}")
        image_file_extension = os.path.splitext(image_file_path)[1].lower()
        metadata_text_parts = []
        try:
            if parse_image:
                debug_print("Trying sd-parsers parse_image...")
                parsed_metadata_result = parse_image(image_file_path)
                if parsed_metadata_result:
                    for metadata_key, metadata_value in parsed_metadata_result.items():
                        debug_print(f"sd-parsers: {metadata_key} -> {str(metadata_value)[:60]}...")
                        metadata_text_parts.append(f"[sd-parsers:{metadata_key}]: {metadata_value}")
        except Exception as metadata_read_error:
            debug_print(f"sd-parsers failed: {metadata_read_error}")
        # Fallback: Pillow direct read
        try:
            metadata_image = Image.open(image_file_path)
            if image_file_extension == '.png':
                debug_print("Trying PNG text chunks...")
                png_text_chunks = getattr(metadata_image, 'text', {})
                for metadata_key, metadata_value in png_text_chunks.items():
                    debug_print(f"PNG text chunk: {metadata_key} -> {metadata_value[:60]}...")
                    metadata_text_parts.append(f"[{metadata_key}]: {metadata_value}")
                for metadata_key, metadata_value in metadata_image.info.items():
                    if metadata_key not in png_text_chunks:
                        debug_print(f"PNG info field: {metadata_key} -> {str(metadata_value)[:60]}...")
                        metadata_text_parts.append(f"[info:{metadata_key}]: {metadata_value}")
                image_exif_data = metadata_image.info.get('exif')
                if image_exif_data:
                    debug_print("EXIF data found in PNG.")
                    metadata_text_parts.append(f"[EXIF]: {image_exif_data}")
            elif image_file_extension in ['.jpg', '.jpeg', '.bmp']:
                debug_print("Trying JPEG/BMP info...")
                for metadata_key, metadata_value in metadata_image.info.items():
                    debug_print(f"JPEG/BMP info field: {metadata_key} -> {str(metadata_value)[:60]}...")
                    if isinstance(metadata_value, bytes):
                        try:
                            metadata_value = metadata_value.decode('utf-8', errors='ignore')
                        except Exception:
                            pass
                    metadata_text_parts.append(f"[info:{metadata_key}]: {metadata_value}")
                image_exif_data = metadata_image.info.get('exif')
                if image_exif_data:
                    debug_print("EXIF data found in JPEG/BMP.")
                    metadata_text_parts.append(f"[EXIF]: {image_exif_data}")
            elif image_file_extension == '.webp':
                debug_print("Trying WEBP info...")
                for metadata_key, metadata_value in metadata_image.info.items():
                    debug_print(f"WEBP info field: {metadata_key} -> {str(metadata_value)[:60]}...")
                    if isinstance(metadata_value, bytes):
                        try:
                            metadata_value = metadata_value.decode('utf-8', errors='ignore')
                        except Exception:
                            pass
                    metadata_text_parts.append(f"[info:{metadata_key}]: {metadata_value}")
                webp_xmp_data = metadata_image.info.get('xmp')
                if webp_xmp_data:
                    debug_print("XMP data found in WEBP.")
                    if isinstance(webp_xmp_data, bytes):
                        try:
                            webp_xmp_data = webp_xmp_data.decode('utf-8', errors='ignore')
                        except Exception:
                            pass
                    metadata_text_parts.append(f"[XMP]: {webp_xmp_data}")
        except Exception as metadata_read_error:
            debug_print(f"Pillow fallback failed: {metadata_read_error}")
        if not metadata_text_parts:
            debug_print("No metadata found.")
            return ''
        return '\n'.join(metadata_text_parts)

    def find_badword_matches(self, metadata_text): #118
        if not self.bad_words or not metadata_text:
            return []
        metadata_text_lowercase = metadata_text.lower()
        badword_match_entries = []
        for bad_word_entry in self.bad_words:
            if bad_word_entry in metadata_text_lowercase:
                # Find all occurrences and their positions
                badword_match_positions = []
                badword_search_start_index = 0
                while True:
                    badword_match_index = metadata_text_lowercase.find(bad_word_entry, badword_search_start_index)
                    if badword_match_index == -1:
                        break
                    badword_match_positions.append(badword_match_index)
                    badword_search_start_index = badword_match_index + 1
                debug_print(f"Bad word '{bad_word_entry}' found {len(badword_match_positions)} times at positions: {badword_match_positions}")
                badword_match_entries.append((bad_word_entry, badword_match_positions))
        debug_print(f"Bad word matches: {[matched_bad_word for matched_bad_word, _ in badword_match_entries]}")
        return badword_match_entries
#endregion

#region CORE
class BadWordScannerCore:
    """
    High-level core logic for scanning and cleaning images and JSON files for bad/good/unknown words.
    Handles word list management, batch processing, and delegates low-level metadata extraction to ImageMetadataScanner.
    """
    def __init__(self):
        self.scanner = ImageMetadataScanner()
        self.good_words = set()
        self.bad_words = set()
        self.last_scanned_file = None
        self.last_metadata = None
        self.last_badwords = None
        self.last_json_file = None
        self.last_json_data = None
        self.last_json_badwords = None
        self.last_json_badword_locations = None
        self.cleaned_json_data = None
        # File paths for word lists
        self.badword_file = None
        self.goodword_file = None
    
    def _get_word_list_properties(self, word_list_type: WordListType) -> Tuple[Set[str], str, str]:
        """
        Get the appropriate word set, file path attribute, and default filename for a word list type.
        Returns: (word_set, file_path_attr_name, default_filename)
        """
        if word_list_type == WordListType.BAD_WORDS:
            return self.bad_words, 'badword_file', 'bad_words.txt'
        elif word_list_type == WordListType.GOOD_WORDS:
            return self.good_words, 'goodword_file', 'good_words.txt'
        else:
            raise ValueError(f"Unknown word list type: {word_list_type}")
    
    def load_word_list_from_file(self, word_list_type: WordListType, word_list_file_path: Optional[str] = None) -> Tuple[Set[str], Optional[str]]:
        """
        Load words from a file for the specified word list type.
        Returns: (set of words, actual file path used)
        """
        configured_word_set, word_list_file_attribute_name, default_word_list_filename = self._get_word_list_properties(word_list_type)
        
        # Determine search paths
        candidate_word_list_paths = []
        if word_list_file_path:
            candidate_word_list_paths.append(word_list_file_path)
        else:
            badword_scanner_script_dir = os.path.dirname(os.path.abspath(__file__))
            candidate_word_list_paths.append(os.path.join(badword_scanner_script_dir, default_word_list_filename))
            candidate_word_list_paths.append(os.path.join(os.getcwd(), default_word_list_filename))
        
        # Try to load from each path
        for candidate_word_list_path in candidate_word_list_paths:
            if os.path.isfile(candidate_word_list_path):
                try:
                    with open(candidate_word_list_path, "r", encoding="utf-8") as word_list_file_handle:
                        loaded_word_list_entries = set(word_list_line.strip().lower() for word_list_line in word_list_file_handle if word_list_line.strip())
                    
                    # Update the appropriate instance variables
                    if word_list_type == WordListType.BAD_WORDS:
                        self.bad_words = loaded_word_list_entries
                        self.badword_file = candidate_word_list_path
                    else:
                        self.good_words = loaded_word_list_entries
                        self.goodword_file = candidate_word_list_path
                    
                    return loaded_word_list_entries, candidate_word_list_path
                except Exception as word_list_load_error:
                    print(f"[Core] Error loading {word_list_type.value} words from {candidate_word_list_path}: {word_list_load_error}")
                    continue
        
        # No file found, reset to empty
        if word_list_type == WordListType.BAD_WORDS:
            self.bad_words = set()
            self.badword_file = None
        else:
            self.good_words = set()
            self.goodword_file = None
        
        return set(), None
    
    def add_word_to_list_file(self, word_list_entry: str, word_list_type: WordListType) -> Tuple[bool, str]:
        """
        Add a word to the specified word list file and update the in-memory set.
        Returns: (success, message)
        """
        word_list_entry = word_list_entry.strip().lower()
        if not word_list_entry:
            return False, "No word provided."
        
        configured_word_set, word_list_file_attribute_name, default_word_list_filename = self._get_word_list_properties(word_list_type)
        word_list_file_path = getattr(self, word_list_file_attribute_name)
        
        # Check if word already exists
        if word_list_entry in configured_word_set:
            return False, f"'{word_list_entry}' is already in {word_list_type.value} word list."
        
        # Ensure file path exists
        if not word_list_file_path:
            badword_scanner_script_dir = os.path.dirname(os.path.abspath(__file__))
            word_list_file_path = os.path.join(badword_scanner_script_dir, default_word_list_filename)
            setattr(self, word_list_file_attribute_name, word_list_file_path)
            
            # Create the file if it doesn't exist
            if not os.path.isfile(word_list_file_path):
                try:
                    with open(word_list_file_path, "w", encoding="utf-8") as word_list_file_handle:
                        pass
                except Exception as word_list_write_error:
                    return False, f"Failed to create {word_list_type.value} words file: {word_list_write_error}"
        
        # Add word to file
        try:
            with open(word_list_file_path, "a", encoding="utf-8") as word_list_file_handle:
                word_list_file_handle.write(word_list_entry + "\n")
            
            # Reload the word list to update in-memory set
            self.load_word_list_from_file(word_list_type, word_list_file_path)
            return True, f"Added '{word_list_entry}' to {word_list_type.value} word list."
            
        except Exception as word_list_write_error:
            return False, f"Failed to add '{word_list_entry}' to {word_list_type.value} words: {word_list_write_error}"
    
    def remove_word_from_list_file(self, word_list_entry: str, word_list_type: WordListType) -> Tuple[bool, str]:
        """
        Remove a word from the specified word list file and update the in-memory set.
        Returns: (success, message)
        """
        word_list_entry = word_list_entry.strip().lower()
        if not word_list_entry:
            return False, "No word provided."
        
        configured_word_set, word_list_file_attribute_name, default_word_list_filename = self._get_word_list_properties(word_list_type)
        word_list_file_path = getattr(self, word_list_file_attribute_name)
        
        if not word_list_file_path or not os.path.isfile(word_list_file_path):
            return False, f"No {word_list_type.value} word list file loaded."
        
        try:
            # Read all lines except the word to remove
            with open(word_list_file_path, "r", encoding="utf-8") as word_list_file_handle:
                remaining_word_list_lines = [word_list_line.rstrip() for word_list_line in word_list_file_handle if word_list_line.strip().lower() != word_list_entry]
            
            # Write back the filtered lines
            with open(word_list_file_path, "w", encoding="utf-8") as word_list_file_handle:
                for word_list_line in remaining_word_list_lines:
                    word_list_file_handle.write(word_list_line + "\n")
            
            # Reload the word list to update in-memory set
            self.load_word_list_from_file(word_list_type, word_list_file_path)
            return True, f"Removed '{word_list_entry}' from {word_list_type.value} word list."
            
        except Exception as word_list_write_error:
            return False, f"Failed to remove '{word_list_entry}' from {word_list_type.value} words: {word_list_write_error}"
    
    def move_word_between_lists(self, word_list_entry: str, source_word_list_type: WordListType, destination_word_list_type: WordListType) -> Tuple[bool, str]:
        """
        Move a word from one word list to another, updating both files.
        Returns: (success, message)
        """
        # Remove from source list
        remove_operation_succeeded, remove_operation_status_message = self.remove_word_from_list_file(word_list_entry, source_word_list_type)
        if not remove_operation_succeeded:
            return False, remove_operation_status_message
        
        # Add to destination list
        add_operation_succeeded, add_operation_status_message = self.add_word_to_list_file(word_list_entry, destination_word_list_type)
        if add_operation_succeeded:
            return True, f"Moved '{word_list_entry}' from {source_word_list_type.value} to {destination_word_list_type.value} word list."
        else:
            # Try to restore to original list if adding failed
            self.add_word_to_list_file(word_list_entry, source_word_list_type)
            return False, f"Failed to move '{word_list_entry}': {add_operation_status_message}"
    
    def scan_image(self, image_file_path):
        """
        Scan an image file for metadata and find bad, good, and unknown words.
        Returns a dict with keys: metadata_text, badwords, goodwords, unknownwords.
        """
        extracted_metadata_text = self.scanner.extract_metadata_text(image_file_path)
        if not extracted_metadata_text:
            return {'metadata_text': None, 'badwords': [], 'goodwords': [], 'unknownwords': []}
        # For unknown word calculation, replace newlines with spaces and underscores with spaces
        tokenized_metadata_text = extracted_metadata_text.replace('\n', ' ').replace('_', ' ')
        metadata_word_entries = set(re.findall(r'\b\w+\b', tokenized_metadata_text.lower()))
        found_bad_word_entries = set()
        found_good_word_entries = set()
        for word_list_entry in self.bad_words:
            if word_list_entry in metadata_word_entries:
                found_bad_word_entries.add(word_list_entry)
        for word_list_entry in self.good_words:
            if word_list_entry in metadata_word_entries:
                found_good_word_entries.add(word_list_entry)
        # Unknown words: exclude any that are purely numeric
        found_unknown_word_entries = set(metadata_word for metadata_word in (metadata_word_entries - self.bad_words - self.good_words) if not metadata_word.isnumeric())
        return {
            'metadata_text': extracted_metadata_text,
            'badwords': sorted(found_bad_word_entries),
            'goodwords': sorted(found_good_word_entries),
            'unknownwords': sorted(found_unknown_word_entries),
        }

    def remove_bad_words_from_file(self, scan_target_file_path):
        """
        Remove bad words from a file (image or JSON). Returns (removed_count, message).
        """
        scan_target_file_extension = os.path.splitext(scan_target_file_path)[1].lower()
        if scan_target_file_extension == '.json':
            cleaned_json_mapping, removed_badword_count = self.clean_json_file(scan_target_file_path)
            clean_operation_status_message = f"[Core] Cleaned JSON: {scan_target_file_path}, removed {removed_badword_count} bad words."
            return removed_badword_count, clean_operation_status_message
        else:
            image_cleaning_succeeded, removed_badword_count = self.remove_bad_words_from_image(scan_target_file_path)
            clean_operation_status_message = f"[Core] Cleaned image: {scan_target_file_path}, removed {removed_badword_count} bad words."
            return removed_badword_count, clean_operation_status_message

    def scan_json(self, json_file_path):
        """
        Scan a JSON file for bad words. Returns (badwords, badword_locations).
        """
        with open(json_file_path, "r", encoding="utf-8") as json_file_handle:
            scanned_json_mapping = json.load(json_file_handle)
        self.last_json_file = json_file_path
        self.last_json_data = scanned_json_mapping
        json_badword_match_entries, json_badword_locations = self.find_words_in_json_data(scanned_json_mapping, WordListType.BAD_WORDS, track_locations=True)
        self.last_json_badwords = json_badword_match_entries
        self.last_json_badword_locations = json_badword_locations
        return json_badword_match_entries, json_badword_locations

    def find_words_in_json_data(self, json_metadata_mapping, word_list_type: WordListType, track_locations: bool = False):
        """
        Find words of the specified type in JSON data.
        
        Args:
            json_metadata_mapping: The JSON data to search through
            word_list_type: Type of words to search for (good or bad)
            track_locations: Whether to track word locations by key
            
        Returns:
            If track_locations=False: List of (key, value, word) tuples
            If track_locations=True: Tuple of (word_list, locations_dict)
        """
        configured_word_set, _, _ = self._get_word_list_properties(word_list_type)
        
        matching_word_entries = []
        json_word_locations = {} if track_locations else None
        
        for json_key, json_value in json_metadata_mapping.items():
            if isinstance(json_value, str):
                for word_list_entry in configured_word_set:
                    if word_list_entry in json_value.lower():
                        matching_word_entries.append((json_key, json_value, word_list_entry))
                        
                        # Track locations if requested
                        if track_locations:
                            if json_key not in json_word_locations:
                                json_word_locations[json_key] = []
                            json_word_locations[json_key].append(word_list_entry)
        
        if track_locations:
            return matching_word_entries, json_word_locations
        else:
            return matching_word_entries
    
    def save_cleaned_json(self, json_output_file_path):
        """
        Save the cleaned JSON data to a file. Returns True if successful, False otherwise.
        """
        if self.cleaned_json_data:
            with open(json_output_file_path, "w", encoding="utf-8") as json_output_file_handle:
                json.dump(self.cleaned_json_data, json_output_file_handle, indent=4)
            return True
        return False

    def clean_json(self, json_metadata_mapping):
        """
        Remove all bad words from JSON data. Returns the cleaned data.
        """
        cleaned_json_mapping = json_metadata_mapping.copy()
        for json_key, json_value in json_metadata_mapping.items():
            if isinstance(json_value, str):
                for bad_word_entry in self.bad_words:
                    json_value = json_value.replace(bad_word_entry, "")
                cleaned_json_mapping[json_key] = json_value
        self.cleaned_json_data = cleaned_json_mapping
        return cleaned_json_mapping

    def remove_bad_words_from_image(self, image_file_path):
        """
        Remove bad words from image metadata and save the cleaned image.
        Returns (success: bool, removed_count: int).
        """
        try:
            # Extract original metadata
            original_metadata_text = self.scanner.extract_metadata_text(image_file_path)
            if not original_metadata_text:
                return True, 0  # No metadata to clean
            
            # Count and remove bad words from metadata
            cleaned_metadata_text = original_metadata_text
            removed_badword_count = 0
            # Sort bad words by length (longest first) to avoid partial matches interfering with longer words
            sorted_bad_word_entries = sorted(self.bad_words, key=len, reverse=True)
            for bad_word_entry in sorted_bad_word_entries:
                if bad_word_entry in cleaned_metadata_text.lower():
                    # Count occurrences (case-insensitive)
                    badword_regex_matches = re.findall(re.escape(bad_word_entry), cleaned_metadata_text, re.IGNORECASE)
                    removed_badword_count += len(badword_regex_matches)
                    # Remove all occurrences (case-insensitive)
                    cleaned_metadata_text = re.sub(re.escape(bad_word_entry), "", cleaned_metadata_text, flags=re.IGNORECASE)
            
            if removed_badword_count == 0:
                return True, 0  # No bad words found
            
            # Clean up extra whitespace
            cleaned_metadata_text = re.sub(r'\s+', ' ', cleaned_metadata_text).strip()
            
            # Save the cleaned image with new metadata
            source_image = Image.open(image_file_path)
            
            # Create backup filename
            image_base_path_without_extension, image_file_extension = os.path.splitext(image_file_path)
            backup_image_path = f"{image_base_path_without_extension}_backup{image_file_extension}"
            
            # Save backup of original
            source_image.save(backup_image_path)
            print(f"[Core] Created backup: {backup_image_path}")
            
            # For PNG files, update the metadata
            if image_file_extension.lower() == '.png':
                # Create new PngInfo with cleaned metadata
                cleaned_png_metadata = PngInfo()
                
                # Process ALL text metadata fields, not just specific keys
                # This ensures we clean bad words from any text field while preserving image data
                try:
                    original_png_text_metadata = source_image.text or {}
                    total_metadata_field_removals = 0
                    
                    for png_metadata_key, png_metadata_value in original_png_text_metadata.items():
                        # Only process string values (text metadata)
                        if isinstance(png_metadata_value, str):
                            cleaned_png_metadata_value = png_metadata_value
                            png_field_badword_removals = 0
                            
                            # Remove bad words from this field
                            # Sort bad words by length (longest first) to avoid partial matches interfering with longer words
                            sorted_bad_word_entries = sorted(self.bad_words, key=len, reverse=True)
                            for bad_word_entry in sorted_bad_word_entries:
                                if bad_word_entry in cleaned_png_metadata_value.lower():
                                    # Create a word boundary pattern that includes underscores and other separators
                                    # This pattern matches the bad word when it's:
                                    # - At the start/end of string
                                    # - Surrounded by spaces, underscores, hyphens, or other non-alphanumeric chars
                                    badword_word_boundary_pattern = r'(?<![a-zA-Z0-9])' + re.escape(bad_word_entry) + r'(?![a-zA-Z0-9])'
                                    
                                    # Count occurrences in this field
                                    badword_regex_matches = re.findall(badword_word_boundary_pattern, cleaned_png_metadata_value, re.IGNORECASE)
                                    png_field_badword_removals += len(badword_regex_matches)
                                    # Remove all occurrences (case-insensitive)
                                    cleaned_png_metadata_value = re.sub(badword_word_boundary_pattern, "", cleaned_png_metadata_value, flags=re.IGNORECASE)
                            
                            # Clean up extra whitespace in this field
                            cleaned_png_metadata_value = re.sub(r'\s+', ' ', cleaned_png_metadata_value).strip()
                            
                            # Add the cleaned field to the new metadata
                            cleaned_png_metadata.add_text(png_metadata_key, cleaned_png_metadata_value)
                            
                            if png_field_badword_removals > 0:
                                total_metadata_field_removals += png_field_badword_removals
                                print(f"[Core] Cleaned {png_field_badword_removals} bad word(s) from metadata field '{png_metadata_key}'")
                        else:
                            # Preserve non-string metadata as-is (shouldn't contain bad words anyway)
                            cleaned_png_metadata.add_text(png_metadata_key, str(png_metadata_value))
                    
                    print(f"[Core] Total bad words removed from all metadata fields: {total_metadata_field_removals}")
                    
                except Exception as image_cleaning_error:
                    print(f"[Core] Warning: Could not process all metadata fields: {image_cleaning_error}")
                    # Fallback: just add cleaned parameters if available
                    if 'parameters' in (source_image.text or {}):
                        cleaned_png_metadata.add_text("parameters", cleaned_metadata_text)
                    else:
                        print("[Core] No fallback metadata to preserve")
                
                # Save the cleaned image
                source_image.save(image_file_path, pnginfo=cleaned_png_metadata)
                print("[Core] Saved cleaned image with updated metadata")
            else:
                # For non-PNG files, we can't easily modify metadata, so just report what would be removed
                print(f"[Core] Warning: Cannot modify metadata for {image_file_extension} files. Backup created but original unchanged.")
            
            return True, removed_badword_count
            
        except Exception as image_cleaning_error:
            print(f"[Core] Error cleaning image {image_file_path}: {image_cleaning_error}")
            return False, 0

    _SUPPORTED_IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.bmp', '.webp'}

    def batch_scan_folder(self, image_folder_path):
        """
        Scan all supported images in a folder for bad words.
        Returns a list of (file_path, scan_result) for files that contain bad words.
        """
        badword_scan_results = []
        if not os.path.isdir(image_folder_path):
            print(f"[Core] Folder not found: {image_folder_path}")
            return badword_scan_results
        for image_file_name in sorted(os.listdir(image_folder_path)):
            image_file_extension = os.path.splitext(image_file_name)[1].lower()
            if image_file_extension not in self._SUPPORTED_IMAGE_EXTS:
                continue
            image_file_path = os.path.join(image_folder_path, image_file_name)
            try:
                image_scan_result = self.scan_image(image_file_path)
                if image_scan_result.get('badwords'):
                    badword_scan_results.append((image_file_path, image_scan_result))
                    print(f"[Core] Bad words in: {image_file_name}")
            except Exception as image_scan_error:
                print(f"[Core] Error scanning {image_file_name}: {image_scan_error}")
        print(f"[Core] Batch scan complete: {len(badword_scan_results)} files with bad words out of folder {image_folder_path}")
        return badword_scan_results

    def batch_clean_folder(self, image_folder_path):
        """
        Remove bad words from all supported images in a folder.
        Returns a list of (file_path, removed_count) for files that were cleaned.
        """
        badword_clean_results = []
        if not os.path.isdir(image_folder_path):
            print(f"[Core] Folder not found: {image_folder_path}")
            return badword_clean_results
        for image_file_name in sorted(os.listdir(image_folder_path)):
            image_file_extension = os.path.splitext(image_file_name)[1].lower()
            if image_file_extension not in self._SUPPORTED_IMAGE_EXTS:
                continue
            image_file_path = os.path.join(image_folder_path, image_file_name)
            try:
                removed_badword_count, clean_operation_status_message = self.remove_bad_words_from_file(image_file_path)
                if removed_badword_count > 0:
                    badword_clean_results.append((image_file_path, removed_badword_count))
                print(clean_operation_status_message)
            except Exception as image_cleaning_error:
                print(f"[Core] Error cleaning {image_file_name}: {image_cleaning_error}")
        print(f"[Core] Batch clean complete: {len(badword_clean_results)} files cleaned in folder {image_folder_path}")
        return badword_clean_results

    def clean_json_file(self, json_file_path):
        """
        Load a JSON file, remove bad words from all string values, return (cleaned_data, removed_count).
        Returns (None, 0) on failure.
        """
        try:
            with open(json_file_path, "r", encoding="utf-8") as json_file_handle:
                source_json_mapping = json.load(json_file_handle)
            removed_badword_count = 0
            cleaned_json_mapping = {}
            sorted_bad_word_entries = sorted(self.bad_words, key=len, reverse=True)
            for json_key, json_value in source_json_mapping.items():
                if isinstance(json_value, str):
                    cleaned_json_value = json_value
                    for bad_word_entry in sorted_bad_word_entries:
                        if bad_word_entry in cleaned_json_value.lower():
                            badword_regex_pattern = re.escape(bad_word_entry)
                            badword_regex_matches = re.findall(badword_regex_pattern, cleaned_json_value, re.IGNORECASE)
                            removed_badword_count += len(badword_regex_matches)
                            cleaned_json_value = re.sub(badword_regex_pattern, "", cleaned_json_value, flags=re.IGNORECASE)
                    cleaned_json_value = re.sub(r'\s+', ' ', cleaned_json_value).strip()
                    cleaned_json_mapping[json_key] = cleaned_json_value
                else:
                    cleaned_json_mapping[json_key] = json_value
            self.cleaned_json_data = cleaned_json_mapping
            return cleaned_json_mapping, removed_badword_count
        except Exception as json_cleaning_error:
            print(f"[Core] Error cleaning JSON file {json_file_path}: {json_cleaning_error}")
            return None, 0
#endregion

#region UI
class BadWordScannerUI(QWidget):
    """
    BadWordScannerUI handles the UI for the BadWordScannerCore.
    """
    def __init__(self):
        super().__init__()
        print("[DEBUG] BadWordScannerUI __init__ starting...")
        self.setWindowTitle("Stable Diffusion Metadata Bad Word Scanner")
        self.setAcceptDrops(True)
        self.core = BadWordScannerCore()
        print("[DEBUG] BadWordScannerCore instantiated.")
        self.badword_label = QLabel("No bad word list loaded")
        self.badword_label.setStyleSheet("color: #ccc;")
        self.goodword_label = QLabel("No good word list loaded")
        self.goodword_label.setStyleSheet("color: #ccc;")

        # UI Elements
        self.UI_init_ui()
        print("[DEBUG] UI_init_ui() called.")

        # Always load bad words from default locations on startup
        startup_bad_word_entries, startup_badword_list_path = self.core.load_word_list_from_file(WordListType.BAD_WORDS)
        #print(f"[DEBUG] UI __init__: startup_bad_word_entries={startup_bad_word_entries}, startup_badword_list_path={startup_badword_list_path}")
        if startup_bad_word_entries:
            #print(f"[UI] Loaded {len(startup_bad_word_entries)} bad words from: {startup_badword_list_path}")
            print(f"[UI] Loaded {len(startup_bad_word_entries)} bad words ")
        else:
            print("[UI] No bad_words.txt found in script or working directory!")

        # Always load good words from default locations on startup
        startup_good_word_entries, startup_goodword_list_path = self.core.load_word_list_from_file(WordListType.GOOD_WORDS)
        self.goodword_file = startup_goodword_list_path
        if self.core.good_words:
            print(f"[UI] Loaded {len(self.core.good_words)} good words from: {startup_goodword_list_path}")
        else:
            print("[UI] No good_words.txt found in script or working directory!")
        self.goodword_label.setText(
            f"Loaded: {len(self.core.good_words)} good words from {os.path.basename(startup_goodword_list_path) if startup_goodword_list_path else 'N/A'}"
        )
        # Now that widgets exist, update UI lists/labels
        self.UI_update_word_lists()
        print("[DEBUG] UI_update_word_lists() called.")
        self.UI_update_badword_label()
        print("[DEBUG] UI_update_badword_label() called.")
        print("[DEBUG] UI __init__ complete, window should be visible.")

    def UI_init_ui(self): #
        print("[DEBUG] UI_init_ui() starting...")
        scanner_main_layout = QVBoxLayout()

        #region DRAG
        scanner_drag_label = QLabel("Drag and drop an image file anywhere in this window to scan its metadata.")
        scanner_drag_label.setStyleSheet("color: #9cf; font-size: 12pt; font-weight: bold; padding: 8px;")
        scanner_main_layout.addWidget(scanner_drag_label)
        print("[DEBUG] Drag-and-drop instructions added.")
        #endregion

        #region ACTIONS
        scanner_file_actions_layout = QHBoxLayout()
        self.load_file_button = QPushButton("Load File (Image/JSON)")
        self.load_file_button.clicked.connect(self.UI_load_file_dialog)
        scanner_file_actions_layout.addWidget(self.load_file_button)
        self.json_scan_button = QPushButton("Scan JSON File")
        self.json_scan_button.clicked.connect(self.UI_scan_json_dialog)
        scanner_file_actions_layout.addWidget(self.json_scan_button)
        self.batch_scan_button = QPushButton("Batch Scan Folder")
        self.batch_scan_button.clicked.connect(self.UI_batch_scan_folder_dialog)
        self.batch_scan_button.setStyleSheet("background-color: #624e6e; color: #fff; border-radius: 6px; padding: 6px; font-weight: bold;")
        scanner_file_actions_layout.addWidget(self.batch_scan_button)
        self.batch_clean_button = QPushButton("Batch Clean Folder")
        self.batch_clean_button.clicked.connect(self.UI_batch_clean_folder_dialog)
        self.batch_clean_button.setStyleSheet("background-color: #624e6e; color: #fff; border-radius: 6px; padding: 6px; font-weight: bold;")
        scanner_file_actions_layout.addWidget(self.batch_clean_button)
        scanner_main_layout.addLayout(scanner_file_actions_layout)
        #endregion

        #region WORDS
        badword_goodword_columns_layout = QHBoxLayout()

        # Bad word controls (left)
        badword_controls_layout = QVBoxLayout()
        self.load_badwords_button = QPushButton("Load Bad Words List")
        self.load_badwords_button.clicked.connect(self.UI_load_badword_list_dialog)
        badword_controls_layout.addWidget(self.load_badwords_button)
        badword_controls_layout.addWidget(self.badword_label)
        self.add_word_input = QLineEdit()
        self.add_word_input.setPlaceholderText("Add new bad word...")
        badword_controls_layout.addWidget(self.add_word_input)
        add_badword_button = QPushButton("Add Bad Word")
        add_badword_button.clicked.connect(self.on_click_add_bad_word)
        badword_controls_layout.addWidget(add_badword_button)
        self.remove_button = QPushButton("Remove Bad Words from Last Image")
        self.remove_button.clicked.connect(self.on_click_remove_bad_words_from_last_image)
        self.remove_button.setStyleSheet("background-color: #4e6e4e; color: #fff; border-radius: 6px; padding: 6px; font-weight: bold;")
        badword_controls_layout.addWidget(self.remove_button)
        badword_goodword_columns_layout.addLayout(badword_controls_layout)

        # Good word controls (right)
        goodword_controls_layout = QVBoxLayout()
        self.load_goodwords_button = QPushButton("Load Good Words List")
        self.load_goodwords_button.clicked.connect(self.UI_load_goodword_list_dialog)
        goodword_controls_layout.addWidget(self.load_goodwords_button)
        goodword_controls_layout.addWidget(self.goodword_label)
        self.add_goodword_input = QLineEdit()
        self.add_goodword_input.setPlaceholderText("Add new good word...")
        goodword_controls_layout.addWidget(self.add_goodword_input)
        add_goodword_button = QPushButton("Add Good Word")
        add_goodword_button.clicked.connect(self.on_click_add_good_word)
        goodword_controls_layout.addWidget(add_goodword_button)
        self.json_clean_button = QPushButton("Save Cleaned JSON")
        self.json_clean_button.clicked.connect(self.UI_save_cleaned_json)
        self.json_clean_button.setEnabled(False)
        self.json_clean_button.setStyleSheet("background-color: #3b5876; color: #fff; border-radius: 6px; padding: 6px; font-weight: bold;")
        goodword_controls_layout.addWidget(self.json_clean_button)
        badword_goodword_columns_layout.addLayout(goodword_controls_layout)

        scanner_main_layout.addLayout(badword_goodword_columns_layout)
        #endregion

        #region LISTS
        scanner_word_lists_layout = QHBoxLayout()
        # Bad words
        badword_results_layout = QVBoxLayout()
        badword_results_label = QLabel("Bad Words Found")
        badword_results_label.setStyleSheet("color: #c33; font-weight: bold;")
        badword_results_layout.addWidget(badword_results_label)
        self.badwords_list = QListWidget()
        self.badwords_list.setStyleSheet("color: #c33; background-color: #222;")
        self.badwords_list.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.badwords_list.itemDoubleClicked.connect(self.UI_on_bad_word_double_clicked)
        badword_results_layout.addWidget(self.badwords_list)
        scanner_word_lists_layout.addLayout(badword_results_layout, 1)
        # Good words
        goodword_results_layout = QVBoxLayout()
        goodword_results_label = QLabel("Good Words Found")
        goodword_results_label.setStyleSheet("color: #3c3; font-weight: bold;")
        goodword_results_layout.addWidget(goodword_results_label)
        self.goodword_count_label = QLabel()
        self.goodword_count_label.setStyleSheet("color: #9f6; font-size: 10pt;")
        goodword_results_layout.addWidget(self.goodword_count_label)
        self.goodwords_list = QListWidget()
        self.goodwords_list.setStyleSheet("color: #3c3; background-color: #222;")
        self.goodwords_list.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        goodword_results_layout.addWidget(self.goodwords_list)
        scanner_word_lists_layout.addLayout(goodword_results_layout, 1)
        # Unknown words
        unknownword_results_layout = QVBoxLayout()
        unknownword_results_label = QLabel("Unknown Words Found")
        unknownword_results_label.setStyleSheet("color: #cc3; font-weight: bold;")
        unknownword_results_layout.addWidget(unknownword_results_label)
        self.unknownwords_list = QListWidget()
        self.unknownwords_list.setStyleSheet("color: #cc3; background-color: #222;")
        self.unknownwords_list.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.unknownwords_list.itemDoubleClicked.connect(self.UI_on_unknown_word_double_clicked)
        self.unknownwords_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.unknownwords_list.customContextMenuRequested.connect(self.UI_on_unknown_word_right_click)
        unknownword_results_layout.addWidget(self.unknownwords_list)
        scanner_word_lists_layout.addLayout(unknownword_results_layout, 1)
        scanner_main_layout.addLayout(scanner_word_lists_layout, 1)
        #endregion

        #region STATUS
        # Bad/good word status
        # Add current file label for scan status
        self.current_file_label = QLabel("No file scanned yet")
        self.current_file_label.setStyleSheet("color: #ccc;")
        scanner_main_layout.addWidget(self.current_file_label)
        # Ensure widgets/layouts are visible
        self.setLayout(scanner_main_layout)
        #endregion

    def dragEnterEvent(self, drag_enter_event):
        if drag_enter_event.mimeData().hasUrls():
            for dropped_file_url in drag_enter_event.mimeData().urls():
                if dropped_file_url.isLocalFile() and dropped_file_url.toLocalFile().lower().endswith((".jpg", ".jpeg", ".png", ".bmp", ".webp")):
                    drag_enter_event.acceptProposedAction()
                    return
        drag_enter_event.ignore()

    def dropEvent(self, drop_event):
        if drop_event.mimeData().hasUrls():
            for dropped_file_url in drop_event.mimeData().urls():
                if dropped_file_url.isLocalFile() and dropped_file_url.toLocalFile().lower().endswith((".jpg", ".jpeg", ".png", ".bmp", ".webp")):
                    dropped_image_file_path = dropped_file_url.toLocalFile()
                    print(f"[UI] Dropped image file: {dropped_image_file_path}")
                    self.UI_scan_image(dropped_image_file_path)
                    return
        drop_event.ignore()

    def UI_scan_image(self, image_file_path):
        print(f"[UI] Scanning image: {image_file_path}")
        self.core.last_scanned_file = image_file_path
        image_scan_result = self.core.scan_image(image_file_path)
        self.last_metadata = image_scan_result['metadata_text']
        found_badword_entries = image_scan_result['badwords']
        found_goodword_entries = image_scan_result['goodwords']
        found_unknownword_entries = image_scan_result['unknownwords']
        if not image_scan_result['metadata_text']:
            self.current_file_label.setText(f"Scanned: {os.path.basename(image_file_path)} (no metadata found)")
            print(f"[UI] No metadata found in image: {image_file_path}")
            self.UI_update_word_lists([], [], [])
            return
        self.current_file_label.setText(f"Scanned: {os.path.basename(image_file_path)} (found {len(found_badword_entries)} bad, {len(found_goodword_entries)} good, {len(found_unknownword_entries)} unknown)")
        print(f"[UI] Scanned image: {image_file_path}, found {len(found_badword_entries)} bad, {len(found_goodword_entries)} good, {len(found_unknownword_entries)} unknown words.")
        self.UI_update_word_lists(found_badword_entries, found_goodword_entries, found_unknownword_entries)

    def UI_scan_json(self, json_file_path):
        """UI method to scan a JSON file and update the interface with results."""
        print(f"[UI] Scanning JSON file: {json_file_path}")
        self.core.last_scanned_file = json_file_path
        try:
            # Load and analyze the JSON file
            with open(json_file_path, "r", encoding="utf-8") as json_file_handle:
                json_metadata_mapping = json.load(json_file_handle)
            
            # Extract all text from JSON for word analysis
            json_text_parts = []
            total_json_word_count = 0
            
            def extract_text_from_json(json_node_value, json_node_path=""):
                nonlocal total_json_word_count
                if isinstance(json_node_value, dict):
                    for json_node_key, json_child_value in json_node_value.items():
                        extract_text_from_json(json_child_value, f"{json_node_path}.{json_node_key}" if json_node_path else json_node_key)
                elif isinstance(json_node_value, list):
                    for json_list_item_index, json_list_item_value in enumerate(json_node_value):
                        extract_text_from_json(json_list_item_value, f"{json_node_path}[{json_list_item_index}]")
                elif isinstance(json_node_value, str):
                    json_text_parts.append(json_node_value)
                    # Count words in this text
                    extracted_json_words = re.findall(r'\b\w+\b', json_node_value.lower())
                    total_json_word_count += len(extracted_json_words)
            
            extract_text_from_json(json_metadata_mapping)
            
            # Combine all text for analysis
            combined_json_text = ' '.join(json_text_parts)
            tokenized_json_text = combined_json_text.replace('\n', ' ').replace('_', ' ')
            
            # Find all unique words in the JSON
            unique_json_words = set(re.findall(r'\b\w+\b', tokenized_json_text.lower()))
            
            # Find bad words
            found_badword_entries = set()
            for word_list_entry in self.core.bad_words:
                if word_list_entry in unique_json_words:
                    found_badword_entries.add(word_list_entry)
            
            # Find good words
            found_goodword_entries = set()
            for word_list_entry in self.core.good_words:
                if word_list_entry in unique_json_words:
                    found_goodword_entries.add(word_list_entry)
            
            # Find unknown words (exclude numeric words)
            found_unknownword_entries = set(unknown_json_word for unknown_json_word in (unique_json_words - self.core.bad_words - self.core.good_words) if not unknown_json_word.isnumeric())
            
            # Update UI with comprehensive results
            unique_json_word_count = len(unique_json_words)
            self.current_file_label.setText(
                f"Scanned: {os.path.basename(json_file_path)} "
                f"(Total: {total_json_word_count} words, {unique_json_word_count} unique | "
                f"Bad: {len(found_badword_entries)}, Good: {len(found_goodword_entries)}, Unknown: {len(found_unknownword_entries)})"
            )
            
            print(f"[UI] JSON scan complete: {json_file_path}")
            print(f"[UI] Total words in JSON: {total_json_word_count}, Unique words: {unique_json_word_count}")
            print(f"[UI] Found - Bad: {len(found_badword_entries)}, Good: {len(found_goodword_entries)}, Unknown: {len(found_unknownword_entries)}")
            
            self.UI_update_word_lists(sorted(found_badword_entries), sorted(found_goodword_entries), sorted(found_unknownword_entries))
            
        except Exception as json_scan_error:
            print(f"[UI] Error scanning JSON file {json_file_path}: {json_scan_error}")
            self.current_file_label.setText(f"Error scanning: {os.path.basename(json_file_path)}")
            self.UI_update_word_lists(set(), set(), set())

    def UI_scan_json_dialog(self):
        """Open file dialog to select and scan a JSON file."""
        json_file_name, _ = QFileDialog.getOpenFileName(self, "Open JSON File", "", "JSON Files (*.json)")
        if json_file_name:
            self.UI_scan_json(json_file_name)

    def UI_batch_clean_folder_dialog(self):
        batch_clean_folder_path = QFileDialog.getExistingDirectory(self, "Select Folder to Batch Clean")
        if batch_clean_folder_path:
            batch_clean_results = self.core.batch_clean_folder(batch_clean_folder_path)
            print(f"[UI] Batch cleaned folder: {batch_clean_folder_path}. Cleaned {len(batch_clean_results)} files.")
        else:
            print("[UI] No folder selected for batch clean.")

    def UI_batch_scan_folder_dialog(self):
        batch_scan_folder_path = QFileDialog.getExistingDirectory(self, "Select Folder to Batch Scan")
        if batch_scan_folder_path:
            batch_scan_results = self.core.batch_scan_folder(batch_scan_folder_path)
            print(f"[UI] Batch scanned folder: {batch_scan_folder_path}. Found bad words in {len(batch_scan_results)} files.")
        else:
            print("[UI] No folder selected for batch scan.")

    def UI_save_cleaned_json(self):
        if not hasattr(self, 'last_scanned_file') or not self.last_scanned_file:
            print("[UI] No file has been scanned yet.")
            return
        scanned_json_file_path = self.last_scanned_file
        scanned_file_extension = os.path.splitext(scanned_json_file_path)[1].lower()
        if scanned_file_extension != '.json':
            print(f"[UI] Last scanned file is not a JSON: {scanned_json_file_path}")
            return
        cleaned_json_mapping, removed_badword_count = self.core.clean_json_file(scanned_json_file_path)
        if cleaned_json_mapping is not None:
            cleaned_json_save_path, _ = QFileDialog.getSaveFileName(self, "Save Cleaned JSON", scanned_json_file_path, "JSON Files (*.json)")
            if cleaned_json_save_path:
                with open(cleaned_json_save_path, 'w', encoding='utf-8') as cleaned_json_file_handle:
                    json.dump(cleaned_json_mapping, cleaned_json_file_handle, indent=2, ensure_ascii=False)
                print(f"[UI] Saved cleaned JSON to: {cleaned_json_save_path} (removed {removed_badword_count} bad words)")
        else:
            print(f"[UI] Cleaning failed for: {scanned_json_file_path}")

    def on_click_remove_bad_words_from_last_image(self):
        if not hasattr(self.core, 'last_scanned_file') or not self.core.last_scanned_file:
            print("[UI] No file has been scanned yet.")
            return
        last_scanned_file_path = self.core.last_scanned_file
        removed_badword_count, clean_operation_status_message = self.core.remove_bad_words_from_file(last_scanned_file_path)
        print(clean_operation_status_message)
        # Re-scan the file to update the UI with the cleaned results
        self.UI_scan_image(last_scanned_file_path)

    def on_click_add_good_word(self):
        new_good_word_entry = self.add_goodword_input.text().strip().lower()
        if new_good_word_entry:
            add_word_succeeded, add_word_status_message = self.core.add_word_to_list_file(new_good_word_entry, WordListType.GOOD_WORDS)
            if add_word_succeeded:
                self.add_goodword_input.clear()
                self.UI_update_word_lists()
                print(f"[UI] {add_word_status_message}")
            else:
                print(f"[UI] {add_word_status_message}")
        else:
            print("[UI] No word entered to add to good word list.")

    def on_click_add_bad_word(self):
        new_bad_word_entry = self.add_word_input.text().strip().lower()
        if new_bad_word_entry:
            add_word_succeeded, add_word_status_message = self.core.add_word_to_list_file(new_bad_word_entry, WordListType.BAD_WORDS)
            if add_word_succeeded:
                self.add_word_input.clear()
                self.UI_update_word_lists()
                self.UI_update_badword_label()
                print(f"[UI] {add_word_status_message}")
            else:
                print(f"[UI] {add_word_status_message}")
        else:
            print("[UI] No word entered to add to bad word list.")

    def UI_update_badword_label(self):
        badword_list_file_path = getattr(self.core, 'badword_file', None)
        badword_entry_count = len(self.core.bad_words) if hasattr(self.core, 'bad_words') else 0
        if badword_list_file_path:
            self.badword_label.setText(f"Loaded: {badword_entry_count} bad words from {os.path.basename(badword_list_file_path)}")
        else:
            self.badword_label.setText("No bad word list loaded")
        print(f"[UI] Bad words file label updated: {badword_list_file_path} ({badword_entry_count} words)")

    def UI_rescan_last_file(self):
        """Helper method to rescan the last scanned file with the appropriate method based on file type."""
        if not self.core.last_scanned_file:
            return
        
        last_scanned_file_path = self.core.last_scanned_file
        if last_scanned_file_path.lower().endswith('.json'):
            self.UI_scan_json(last_scanned_file_path)
        else:
            self.UI_scan_image(last_scanned_file_path)

    def UI_on_unknown_word_double_clicked(self, unknown_word_list_item):
        unknown_word_entry = unknown_word_list_item.text().strip().lower()
        add_word_succeeded, add_word_status_message = self.core.add_word_to_list_file(unknown_word_entry, WordListType.BAD_WORDS)
        print(f"[UI] {add_word_status_message}")
        # Rescan last file for immediate feedback
        self.UI_rescan_last_file()

    def UI_on_bad_word_double_clicked(self, bad_word_list_item):
        # Move word from bad to good, update files, and re-scan current file
        bad_word_entry = bad_word_list_item.text().split(' (count:')[0].strip().lower()  # Remove count if present
        move_word_succeeded, move_word_status_message = self.core.move_word_between_lists(bad_word_entry, WordListType.BAD_WORDS, WordListType.GOOD_WORDS)
        print(f"[UI] {move_word_status_message}")
        # Rescan last file for immediate feedback
        self.UI_rescan_last_file()

    def UI_on_unknown_word_right_click(self, right_click_position):
        unknown_word_list_item = self.unknownwords_list.itemAt(right_click_position)
        if unknown_word_list_item:
            unknown_word_entry = unknown_word_list_item.text().strip().lower()
            add_word_succeeded, add_word_status_message = self.core.add_word_to_list_file(unknown_word_entry, WordListType.GOOD_WORDS)
            print(f"[UI] {add_word_status_message}")
            # Rescan last file for immediate feedback
            self.UI_rescan_last_file()

    def UI_update_word_lists(self, found_badword_entries=None, found_goodword_entries=None, found_unknownword_entries=None):
        # Repopulate only the UI lists, not the underlying sets
        self.badwords_list.clear()
        self.goodwords_list.clear()
        self.unknownwords_list.clear()
        if found_badword_entries:
            for displayed_word_entry in sorted(found_badword_entries):
                self.badwords_list.addItem(displayed_word_entry)
        if found_goodword_entries:
            for displayed_word_entry in sorted(found_goodword_entries):
                self.goodwords_list.addItem(displayed_word_entry)
        if found_unknownword_entries:
            for displayed_word_entry in sorted(found_unknownword_entries):
                self.unknownwords_list.addItem(displayed_word_entry)
        self.UI_update_goodword_count_label()

    def UI_update_goodword_count_label(self): #
        goodword_entry_count = len(self.core.good_words) if hasattr(self.core, 'good_words') else 0
        goodword_list_file_path = getattr(self, 'goodword_file', None)
        if not goodword_list_file_path:
            goodword_list_file_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "good_words.txt")
        self.goodword_label.setText(f"Loaded: {goodword_entry_count} good words from {os.path.basename(goodword_list_file_path)}")
        print(f"[UI] Good words file label updated: {goodword_list_file_path} ({goodword_entry_count} words)")

    def UI_reload_good_words_from_file(self):
        loaded_good_word_entries, goodword_list_file_path = self.core.load_word_list_from_file(WordListType.GOOD_WORDS)
        self.goodword_file = goodword_list_file_path
        if goodword_list_file_path:
            self.goodword_label.setText(f"Loaded: {len(self.core.good_words)} good words from {os.path.basename(goodword_list_file_path)}")
        else:
            self.goodword_label.setText("No good word list loaded")
        print(f"[UI] Good words reloaded: {goodword_list_file_path} ({len(self.core.good_words)} words)")
        self.UI_update_word_lists()

    def UI_load_file_dialog(self): #
        selected_scan_file_name, _ = QFileDialog.getOpenFileName(self, "Open File", "", "Images/JSON (*.jpg *.jpeg *.bmp *.png *.webp *.json)")
        if selected_scan_file_name:
            if selected_scan_file_name.lower().endswith((".jpg", ".jpeg", ".bmp", ".png", ".webp")):
                self.UI_scan_image(selected_scan_file_name)
            elif selected_scan_file_name.lower().endswith(".json"):
                self.UI_scan_json(selected_scan_file_name)

    def UI_load_badword_list_dialog(self):
        selected_badword_list_file_name, _ = QFileDialog.getOpenFileName(self, "Open Bad Word List", "", "Text Files (*.txt)")
        if selected_badword_list_file_name:
            loaded_bad_word_entries, badword_list_file_path = self.core.load_word_list_from_file(WordListType.BAD_WORDS, selected_badword_list_file_name)
            self.badword_file = badword_list_file_path
            self.UI_update_word_lists()
            self.UI_update_badword_label()
            print(f"[UI] Loaded bad words from: {badword_list_file_path} ({len(self.core.bad_words)} words)")

    def UI_load_goodword_list_dialog(self):
        selected_goodword_list_file_name, _ = QFileDialog.getOpenFileName(self, "Open Good Word List", "", "Text Files (*.txt)")
        if selected_goodword_list_file_name:
            loaded_good_word_entries, goodword_list_file_path = self.core.load_word_list_from_file(WordListType.GOOD_WORDS, selected_goodword_list_file_name)
            self.good_words = loaded_good_word_entries
            self.goodword_file = goodword_list_file_path
            self.goodword_label.setText(f"Loaded: {os.path.basename(goodword_list_file_path)} ({len(loaded_good_word_entries)} good words)")
            self.UI_update_word_lists()
            print(f"[UI] Loaded good words from: {goodword_list_file_path} ({len(loaded_good_word_entries)} words)")
#endregion

#region MAIN
if __name__ == "__main__":
    badword_scanner_app = QApplication(sys.argv)
    badword_scanner_app.setStyleSheet(qdarkstyle.load_stylesheet_pyqt5())
    badword_scanner_window = BadWordScannerUI()
    badword_scanner_window.show()
    sys.exit(badword_scanner_app.exec_())
#endregion
