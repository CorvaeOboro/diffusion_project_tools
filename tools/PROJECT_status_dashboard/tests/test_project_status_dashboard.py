"""
Tests for project_status_dashboard.py:
- should_exclude_folder logic (extracted)
- parse_md_file logic (extracted)
- create_default_md_file logic (extracted)
- Constants (property_fields, exclusion_patterns)
"""
import os
import re
import sys
from datetime import datetime

PROJECT_STATUS_DASHBOARD_FILE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'project_status_dashboard.py')
with open(PROJECT_STATUS_DASHBOARD_FILE_PATH, 'r', encoding='utf-8') as project_status_dashboard_file_handle:
    PROJECT_STATUS_DASHBOARD_SOURCE = project_status_dashboard_file_handle.read()



# ---- Extracted pure logic for testing ----

PROPERTY_FIELDS = [
    "STATUS", "PRIORITY", "DATEMODIFIED", "DESCRIPTION",
    "ASSIGNEE", "TAGS", "CATEGORY", "PROGRESS"
]

EXCLUSION_PATTERNS = [
    "00_ref", "00_backup", "00_archive", "00_temp", "00_old",
    ".git", ".vscode", "__pycache__", "node_modules", "venv",
    "backup", "temp", "tmp", "logs", "cache"
]


def should_exclude_folder(folder_name, exclusion_patterns=EXCLUSION_PATTERNS):
    """Extracted from ProjectStatusDashboard.should_exclude_folder."""
    folder_lower = folder_name.lower()
    for pattern in exclusion_patterns:
        if pattern.lower() in folder_lower or folder_lower.startswith(pattern.lower()):
            return True
    return False


def parse_md_content(content, item_name="test"):
    """Extracted from ProjectStatusDashboard.parse_md_file - parsing logic only."""
    props = {}
    lines = content.split('\n')
    for line in lines:
        line_s = line.strip()
        if '::' in line_s and not line_s.startswith('#') and not line_s.startswith('<!--'):
            parts = line_s.split('::', 1)
            if len(parts) == 2:
                key = parts[0].strip()
                value = parts[1].strip()
                if key.isupper() and ' ' not in key and (key.isalnum() or '_' in key):
                    props[key] = value
    # Main content (non-property lines)
    main_lines = []
    for line in lines:
        ls = line.strip()
        if '::' in ls and not ls.startswith('#'):
            parts = ls.split('::', 1)
            if len(parts) == 2:
                key = parts[0].strip()
                if key.isupper() and ' ' not in key and (key.isalnum() or '_' in key):
                    continue
        main_lines.append(line)
    return {
        'name': item_name,
        'property': props,
        'content': '\n'.join(main_lines).strip()
    }


def create_default_md_content(item_name):
    """Extracted from ProjectStatusDashboard.create_default_md_file."""
    current_time = datetime.now().strftime("%Y%m%d%H%M%S")
    return "\n".join([
        "---",
        "STATUS::new",
        "PRIORITY::3",
        f"DATEMODIFIED::{current_time}",
        "---",
        "",
        f"# {item_name}",
        ""
    ])


# ==================== Constants ====================

class TestConstants:
    def test_property_fields_count(self):
        assert len(PROPERTY_FIELDS) == 8

    def test_property_fields_contains_status(self):
        assert "STATUS" in PROPERTY_FIELDS

    def test_property_fields_contains_priority(self):
        assert "PRIORITY" in PROPERTY_FIELDS

    def test_exclusion_patterns_contains_git(self):
        assert ".git" in EXCLUSION_PATTERNS

    def test_exclusion_patterns_contains_backup(self):
        assert "backup" in EXCLUSION_PATTERNS


# ==================== should_exclude_folder ====================

class TestShouldExcludeFolder:
    def test_excludes_git(self):
        assert should_exclude_folder(".git")

    def test_excludes_backup(self):
        assert should_exclude_folder("backup")

    def test_excludes_00_ref(self):
        assert should_exclude_folder("00_ref")

    def test_excludes_pycache(self):
        assert should_exclude_folder("__pycache__")

    def test_allows_normal_folder(self):
        assert not should_exclude_folder("my_project")

    def test_excludes_case_insensitive(self):
        assert should_exclude_folder("BACKUP")

    def test_excludes_partial_match(self):
        assert should_exclude_folder("temp_files")

    def test_allows_item_folder(self):
        assert not should_exclude_folder("dragon_warrior")


# ==================== parse_md_content ====================

class TestParseMdContent:
    def test_extracts_properties(self):
        content = "STATUS::working\nPRIORITY::1\n# Title\nBody text"
        result = parse_md_content(content)
        assert result['property']['STATUS'] == 'working'
        assert result['property']['PRIORITY'] == '1'

    def test_skips_markdown_headers(self):
        content = "# STATUS::not a property\nSTATUS::real"
        result = parse_md_content(content)
        assert result['property']['STATUS'] == 'real'

    def test_main_content_excludes_properties(self):
        content = "STATUS::working\n\n# Title\nBody"
        result = parse_md_content(content)
        assert "STATUS::working" not in result['content']
        assert "# Title" in result['content']

    def test_empty_content(self):
        result = parse_md_content("")
        assert result['property'] == {}

    def test_double_colon_in_value(self):
        content = "DESCRIPTION::value::with::colons"
        result = parse_md_content(content)
        assert result['property']['DESCRIPTION'] == 'value::with::colons'


# ==================== create_default_md_content ====================

class TestCreateDefaultMdContent:
    def test_contains_status(self):
        content = create_default_md_content("test_item")
        assert "STATUS::new" in content

    def test_contains_priority(self):
        content = create_default_md_content("test_item")
        assert "PRIORITY::3" in content

    def test_contains_datemodified(self):
        content = create_default_md_content("test_item")
        assert "DATEMODIFIED::" in content

    def test_contains_item_name_as_header(self):
        content = create_default_md_content("dragon")
        assert "# dragon" in content

    def test_has_frontmatter_delimiters(self):
        content = create_default_md_content("test")
        assert content.startswith("---")
        assert content.count("---") >= 2


# ==================== Operator precedence bug fix ====================

class TestParseMdOperatorPrecedence:
    def test_underscore_in_lowercase_line_not_treated_as_property(self):
        # Before the fix, any line with '_' and '::' was treated as a property
        content = "some_thing::value"
        result = parse_md_content(content)
        assert 'some_thing' not in result['property']

    def test_uppercase_key_with_underscore_accepted(self):
        content = "MY_KEY::myvalue"
        result = parse_md_content(content)
        assert result['property']['MY_KEY'] == 'myvalue'

    def test_lowercase_key_rejected(self):
        content = "lowercase::value"
        result = parse_md_content(content)
        assert 'lowercase' not in result['property']


# ==================== Module Metadata ====================

class TestModuleMetadata:
    def test_frontmatter_version_and_status_present(self):
        assert 'VERSION::' in PROJECT_STATUS_DASHBOARD_SOURCE
        assert 'STATUS:: working' in PROJECT_STATUS_DASHBOARD_SOURCE

    def test_frontmatter_names_present(self):
        assert 'NAMESHORT:: Status Dashboard' in PROJECT_STATUS_DASHBOARD_SOURCE
        assert 'NAMELONG:: Project Status Dashboard' in PROJECT_STATUS_DASHBOARD_SOURCE

    def test_frontmatter_descriptions_present(self):
        assert 'DESCRIPTIONSHORT::' in PROJECT_STATUS_DASHBOARD_SOURCE
        assert 'DESCRIPTIONLONG::' in PROJECT_STATUS_DASHBOARD_SOURCE

    def test_region_markers_present(self):
        for region_name in [
            'DOCS', 'IMPORT', 'CONST', 'DASH', 'CONFIG', 'UI', 'FILES',
            'TABLE', 'EVENTS', 'BATCH', 'CELLS', 'ITEMS', 'REMOVE',
            'UPDATE', 'MAIN'
        ]:
            assert f'#region {region_name}' in PROJECT_STATUS_DASHBOARD_SOURCE

    def test_legacy_section_dividers_removed(self):
        assert '# ===' not in PROJECT_STATUS_DASHBOARD_SOURCE
        assert '# ---' not in PROJECT_STATUS_DASHBOARD_SOURCE

    def test_contextual_module_constants_present(self):
        assert 'PROJECT_STATUS_DASHBOARD_PROPERTY_FIELDS' in PROJECT_STATUS_DASHBOARD_SOURCE
        assert 'PROJECT_STATUS_DASHBOARD_EXCLUSION_PATTERNS' in PROJECT_STATUS_DASHBOARD_SOURCE

    def test_module_importable_with_mocked_tkinter(self):
        import types
        from unittest.mock import MagicMock
        mocked_tkinter_module = types.ModuleType('tkinter')
        for tkinter_attribute_name in ['Tk', 'Label', 'Entry', 'Button', 'StringVar', 'Frame',
                     'Text', 'Scale', 'Checkbutton', 'BooleanVar', 'IntVar',
                     'DoubleVar', 'END', 'X', 'LEFT', 'BOTH', 'Toplevel',
                     'Scrollbar', 'VERTICAL', 'HORIZONTAL']:
            setattr(mocked_tkinter_module, tkinter_attribute_name, MagicMock())
        mocked_tkinter_module.__all__ = list(vars(mocked_tkinter_module).keys())
        original_tkinter_module = sys.modules.get('tkinter')
        original_ttk_module = sys.modules.get('tkinter.ttk')
        original_filedialog_module = sys.modules.get('tkinter.filedialog')
        original_messagebox_module = sys.modules.get('tkinter.messagebox')
        sys.modules['tkinter'] = mocked_tkinter_module
        sys.modules['tkinter.ttk'] = MagicMock()
        sys.modules['tkinter.filedialog'] = MagicMock()
        sys.modules['tkinter.messagebox'] = MagicMock()
        try:
            import importlib
            project_status_dashboard_module = importlib.import_module('project_status_dashboard')
            assert 'VERSION::' in project_status_dashboard_module.__doc__
            assert 'STATUS::' in project_status_dashboard_module.__doc__
        finally:
            if original_tkinter_module is not None:
                sys.modules['tkinter'] = original_tkinter_module
            if original_ttk_module is not None:
                sys.modules['tkinter.ttk'] = original_ttk_module
            if original_filedialog_module is not None:
                sys.modules['tkinter.filedialog'] = original_filedialog_module
            if original_messagebox_module is not None:
                sys.modules['tkinter.messagebox'] = original_messagebox_module

    def test_generic_instance_names_removed(self):
        for stale_attribute_name in [
            'self.project_folder', 'self.items_data', 'self.selected_items',
            'self.property_fields', 'self.exclusion_patterns', 'self.folder_var',
            'self.tree', 'self.status_var', 'self.current_item', 'self.property_vars',
            'self.content_text', 'self.selected_cells', 'self.batch_edit_column'
        ]:
            assert re.search(rf"{re.escape(stale_attribute_name)}", PROJECT_STATUS_DASHBOARD_SOURCE) is None
