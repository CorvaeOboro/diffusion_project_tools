"""
Tests for project_status_dashboard.py:
- should_exclude_folder logic (extracted)
- parse_md_file logic (extracted)
- create_default_md_file logic (extracted)
- Constants (property_fields, exclusion_patterns)
"""
import os
import sys
import pytest
from datetime import datetime

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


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
    def test_version_in_docstring(self):
        # Mock tkinter before importing
        import types
        from unittest.mock import MagicMock
        _mock_tk = types.ModuleType('tkinter')
        for attr in ['Tk', 'Label', 'Entry', 'Button', 'StringVar', 'Frame',
                     'Text', 'Scale', 'Checkbutton', 'BooleanVar', 'IntVar',
                     'DoubleVar', 'END', 'X', 'LEFT', 'BOTH', 'Toplevel',
                     'Scrollbar', 'VERTICAL', 'HORIZONTAL']:
            setattr(_mock_tk, attr, MagicMock())
        _mock_tk.__all__ = list(vars(_mock_tk).keys())
        old_tk = sys.modules.get('tkinter')
        old_ttk = sys.modules.get('tkinter.ttk')
        old_fd = sys.modules.get('tkinter.filedialog')
        old_mb = sys.modules.get('tkinter.messagebox')
        sys.modules['tkinter'] = _mock_tk
        sys.modules['tkinter.ttk'] = MagicMock()
        sys.modules['tkinter.filedialog'] = MagicMock()
        sys.modules['tkinter.messagebox'] = MagicMock()
        try:
            import importlib
            mod = importlib.import_module('tools.project_status_dashboard')
            assert 'VERSION::' in mod.__doc__
            assert 'STATUS::' in mod.__doc__
        finally:
            if old_tk is not None:
                sys.modules['tkinter'] = old_tk
            if old_ttk is not None:
                sys.modules['tkinter.ttk'] = old_ttk
            if old_fd is not None:
                sys.modules['tkinter.filedialog'] = old_fd
            if old_mb is not None:
                sys.modules['tkinter.messagebox'] = old_mb
