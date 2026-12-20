"""
Expanded tests for image_review_and_rank_multi_project.py:
- Module metadata (docstring, VERSION, STATUS)
- Refactoring verification (helpers exist, temp dir uses system temp, debounce, shutil.move)
- IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS constant
- Settings JSON round-trip edge cases
- _resolve_item_path logic (extracted)
- _show_status existence
- closeEvent existence
- get_multiplier logic (extracted)
- set_item_button_style color thresholds (extracted)
"""
import os
import sys
import json
import tempfile
import inspect
import pytest


from unittest.mock import MagicMock

# Mock PyQt5 and heavy deps before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'PyQt5.QtMultimedia', 'PyQt5.QtMultimediaWidgets',
    'qdarkstyle', 'cv2', 'PIL', 'PIL.Image',
]:
    sys.modules.setdefault(mod_name, MagicMock())

import image_review_and_rank_multi_project as mod
from image_review_and_rank_multi_project import IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS

# Read file source for structural inspection (class methods are mocked)
_SOURCE_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'image_review_and_rank_multi_project.py')
with open(_SOURCE_PATH, 'r', encoding='utf-8') as _f:
    _FILE_SOURCE = _f.read()


# ==================== Module Metadata ====================

class TestModuleMetadata:
    def test_has_docstring(self):
        assert mod.__doc__ is not None

    def test_frontmatter_nameshort_present(self):
        assert 'NAMESHORT:: Review Rank' in mod.__doc__

    def test_frontmatter_namelong_present(self):
        assert 'NAMELONG:: Image Review and Rank Multi Project' in mod.__doc__

    def test_frontmatter_descriptions_present(self):
        assert 'DESCRIPTIONSHORT::' in mod.__doc__
        assert 'DESCRIPTIONLONG::' in mod.__doc__

    def test_version_present(self):
        assert 'VERSION::' in mod.__doc__

    def test_status_present(self):
        assert 'STATUS:: working' in mod.__doc__

    def test_region_markers_present(self):
        for region_name in [
            'IMPORT', 'CONST', 'WORKER', 'UI', 'FOLDER', 'LISTS', 'DISPLAY',
            'WEBP', 'EVENTS', 'COLORS', 'SIZING', 'SETTINGS', 'MAIN'
        ]:
            assert f'#region {region_name}' in _FILE_SOURCE

    def test_legacy_section_dividers_removed(self):
        assert '# ===' not in _FILE_SOURCE
        assert '# ---' not in _FILE_SOURCE


# ==================== Refactoring Verification ====================

class TestRefactoringVerification:
    def test_resolve_item_path_exists(self):
        """_resolve_item_path helper should exist in source."""
        assert 'def _resolve_item_path' in _FILE_SOURCE

    def test_show_status_exists(self):
        """_show_status helper should exist in source."""
        assert 'def _show_status' in _FILE_SOURCE

    def test_temp_dir_uses_system_temp(self):
        """Temp dir should use tempfile.gettempdir(), not project folder."""
        # Find the display_images_async method
        lines = _FILE_SOURCE.split('\n')
        in_method = False
        method_lines = []
        for line in lines:
            if 'def display_images_async' in line:
                in_method = True
            if in_method:
                method_lines.append(line)
                if line.strip().startswith('def ') and 'display_images_async' not in line:
                    break
        method_src = '\n'.join(method_lines)
        # Should NOT have the current image folder in temp dir creation
        assert "os.path.join(self.current_image_folder_path, 'temp_anim')" not in method_src
        # Should use tempfile.gettempdir()
        assert 'tempfile.gettempdir()' in method_src

    def test_resize_debounce_exists(self):
        """resizeEvent should use a debounce timer, not call adjust_sizes directly."""
        lines = _FILE_SOURCE.split('\n')
        in_resize = False
        resize_lines = []
        for line in lines:
            if 'def resizeEvent' in line:
                in_resize = True
            if in_resize:
                resize_lines.append(line)
                if line.strip().startswith('def ') and 'resizeEvent' not in line:
                    break
        resize_src = '\n'.join(resize_lines)
        assert '_resize_timer' in resize_src
        assert 'self.adjust_sizes()' not in resize_src

    def test_do_resize_exists(self):
        """_do_resize method should exist for debounced resize."""
        assert 'def _do_resize' in _FILE_SOURCE

    def test_shutil_move_used(self):
        """shutil.move should be used instead of os.rename for cross-drive support."""
        # Find move_image_to_subfolder
        lines = _FILE_SOURCE.split('\n')
        in_method = False
        method_lines = []
        for line in lines:
            if 'def move_image_to_subfolder' in line:
                in_method = True
            if in_method:
                method_lines.append(line)
                if line.strip().startswith('def ') and 'move_image_to_subfolder' not in line:
                    break
        method_src = '\n'.join(method_lines)
        assert 'shutil.move' in method_src
        assert 'os.rename' not in method_src

    def test_no_recursive_temp_cleanup(self):
        """Temporary previews are retained rather than recursively deleted."""
        assert 'shutil.rmtree' not in _FILE_SOURCE

    def test_qdarkstyle_before_show(self):
        """qdarkstyle should be applied before window.show()."""
        lines = _FILE_SOURCE.split('\n')
        style_line = None
        show_line = None
        for i, line in enumerate(lines):
            if 'setStyleSheet(qdarkstyle' in line:
                style_line = i
            if 'image_review_window.show()' in line:
                show_line = i
        assert style_line is not None and show_line is not None
        assert style_line < show_line, "qdarkstyle should be applied before image_review_window.show()"

    def test_no_unused_QScrollBar(self):
        """QScrollBar should not be imported."""
        import_lines = [l for l in _FILE_SOURCE.split('\n') if 'import' in l]
        for line in import_lines:
            assert 'QScrollBar' not in line

    def test_no_unused_QMouseEvent(self):
        """QMouseEvent should not be imported."""
        import_lines = [l for l in _FILE_SOURCE.split('\n') if 'import' in l]
        for line in import_lines:
            assert 'QMouseEvent' not in line


# ==================== IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS ====================

class TestValidImageExts:
    def test_contains_all_formats(self):
        for ext in ['.jpg', '.jpeg', '.png', '.webp']:
            assert ext in IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS

    def test_is_tuple(self):
        assert isinstance(IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS, tuple)

    def test_all_lowercase(self):
        for ext in IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS:
            assert ext == ext.lower()

    def test_all_start_with_dot(self):
        for ext in IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS:
            assert ext.startswith('.')

    def test_used_in_source(self):
        """IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS should be used (not inline tuples)."""
        # Count usages of the constant vs inline ext tuples
        uses = _FILE_SOURCE.count('IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS')
        assert uses >= 3, f"IMAGE_REVIEW_VALID_IMAGE_EXTENSIONS used {uses} times (expected >= 3)"


# ==================== Settings JSON ====================

class TestSettingsJSON:
    def test_save_load_round_trip(self, tmp_path):
        settings_file = tmp_path / "settings.json"
        settings = {
            "test_project": {
                "project_folder": "/some/path",
                "middle_folder": "gen",
                "image_width": 200,
                "image_height": 200,
                "category_multiplier": "1.0",
                "item_multiplier": "1.0",
                "image_multiplier": "1.5",
                "use_gen_folder": True,
            }
        }
        with open(settings_file, 'w', encoding='utf-8') as f:
            json.dump(settings, f, indent=4)
        with open(settings_file, 'r', encoding='utf-8') as f:
            loaded = json.load(f)
        assert loaded["test_project"]["project_folder"] == "/some/path"
        assert loaded["test_project"]["use_gen_folder"] is True
        assert loaded["test_project"]["image_multiplier"] == "1.5"

    def test_multiple_projects(self, tmp_path):
        settings_file = tmp_path / "settings.json"
        settings = {
            "project_a": {"project_folder": "/a"},
            "project_b": {"project_folder": "/b"},
        }
        with open(settings_file, 'w', encoding='utf-8') as f:
            json.dump(settings, f)
        with open(settings_file, 'r', encoding='utf-8') as f:
            loaded = json.load(f)
        assert len(loaded) == 2
        assert "project_a" in loaded
        assert "project_b" in loaded

    def test_overwrite_existing(self, tmp_path):
        settings_file = tmp_path / "settings.json"
        # First save
        with open(settings_file, 'w', encoding='utf-8') as f:
            json.dump({"proj": {"val": 1}}, f)
        # Overwrite
        with open(settings_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        data["proj"]["val"] = 2
        with open(settings_file, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        with open(settings_file, 'r', encoding='utf-8') as f:
            final = json.load(f)
        assert final["proj"]["val"] == 2


# ==================== get_multiplier logic (extracted) ====================

def get_multiplier_value(text):
    """Extracted from MainWindow.get_multiplier."""
    try:
        return float(text)
    except ValueError:
        return 1.0

class TestGetMultiplier:
    def test_default(self):
        assert get_multiplier_value("1.0") == 1.0

    def test_custom(self):
        assert get_multiplier_value("2.5") == 2.5

    def test_invalid(self):
        assert get_multiplier_value("abc") == 1.0

    def test_empty(self):
        assert get_multiplier_value("") == 1.0

    def test_negative(self):
        assert get_multiplier_value("-1.0") == -1.0

    def test_zero(self):
        assert get_multiplier_value("0") == 0.0


# ==================== set_item_button_style color thresholds (extracted) ====================

def get_item_color(num_images):
    """Extracted color logic from MainWindow.set_item_button_style."""
    if num_images == 0:
        return '#404040'  # dark grey
    elif num_images == 1:
        return '#4287f5'  # blue
    elif num_images <= 5:
        return 'orange'
    else:
        return 'green'

class TestItemButtonColor:
    def test_zero_images(self):
        assert get_item_color(0) == '#404040'

    def test_one_image(self):
        assert get_item_color(1) == '#4287f5'

    def test_two_images(self):
        assert get_item_color(2) == 'orange'

    def test_five_images(self):
        assert get_item_color(5) == 'orange'

    def test_six_images(self):
        assert get_item_color(6) == 'green'

    def test_many_images(self):
        assert get_item_color(100) == 'green'


# ==================== _resolve_item_path logic (extracted) ====================

def resolve_item_path(project_folder, current_category, middle_folder, item_name=None, with_gen=False):
    """Extracted from MainWindow._resolve_item_path."""
    path = os.path.join(project_folder, current_category)
    if middle_folder:
        path = os.path.join(path, middle_folder)
    if item_name:
        path = os.path.join(path, item_name)
    if with_gen:
        path = os.path.join(path, 'gen')
    return path

class TestResolveItemPath:
    def test_basic(self):
        result = resolve_item_path("/project", "cat1", "")
        assert result == os.path.join("/project", "cat1")

    def test_with_middle(self):
        result = resolve_item_path("/project", "cat1", "mid")
        assert result == os.path.join("/project", "cat1", "mid")

    def test_with_item(self):
        result = resolve_item_path("/project", "cat1", "", item_name="item1")
        assert result == os.path.join("/project", "cat1", "item1")

    def test_with_gen(self):
        result = resolve_item_path("/project", "cat1", "", with_gen=True)
        assert result == os.path.join("/project", "cat1", "gen")

    def test_full_path(self):
        result = resolve_item_path("/project", "cat1", "mid", item_name="item1", with_gen=True)
        assert result == os.path.join("/project", "cat1", "mid", "item1", "gen")

    def test_no_middle_no_item(self):
        result = resolve_item_path("/project", "cat1", "")
        assert "cat1" in result
        assert result.count(os.sep) >= 1
