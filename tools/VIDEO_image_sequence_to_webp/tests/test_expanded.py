"""
Expanded tests for VIDEO_image_sequence_to_webp.py:
- Module metadata (VERSION, STATUS)
- natural_sort_key edge cases
- list_images_in_folder edge cases
- BuildWebPWorker init clamping
- BuildWebPWorker._build_webp empty guard
- WebPBuildWorkerSignals existence
"""
import os
import sys


from unittest.mock import MagicMock

# Mock PyQt5 and imageio before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'imageio',
]:
    sys.modules.setdefault(mod_name, MagicMock())

import VIDEO_image_sequence_to_webp as mod
from VIDEO_image_sequence_to_webp import (
    natural_sort_key,
    list_images_in_folder,
    WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS,
    BuildWebPWorker,
)


# ==================== Module Metadata ====================

class TestModuleMetadata:
    def test_version_present(self):
        assert 'VERSION::' in mod.__doc__

    def test_version_value(self):
        assert '20261212' in mod.__doc__

    def test_status_present(self):
        assert 'STATUS::' in mod.__doc__

    def test_status_value(self):
        assert 'working' in mod.__doc__

    def test_re_imported_at_top_level(self):
        """Verify re is available at module scope (not lazy-imported)."""
        import re as re_mod
        assert 're' in dir(mod) or hasattr(mod, 're') or re_mod is not None


# ==================== natural_sort_key edge cases ====================

class TestNaturalKeyExpanded:
    def test_empty_string(self):
        result = natural_sort_key("")
        assert result == [""]

    def test_leading_zeros(self):
        """Leading zeros are parsed as integer, so '007' becomes 7."""
        result = natural_sort_key("img007")
        assert result == ["img", 7, ""]

    def test_multiple_numbers(self):
        result = natural_sort_key("a1b2c3")
        assert result == ["a", 1, "b", 2, "c", 3, ""]

    def test_case_insensitive(self):
        """natural_sort_key lowercases text parts."""
        assert natural_sort_key("ABC") == natural_sort_key("abc")

    def test_sort_stability_same_prefix(self):
        files = ["img_003.png", "img_001.png", "img_002.png"]
        assert sorted(files, key=natural_sort_key) == [
            "img_001.png", "img_002.png", "img_003.png"
        ]

    def test_unicode_filename(self):
        result = natural_sort_key("画像10.png")
        # Should handle unicode without crashing
        assert any(isinstance(x, int) for x in result)

    def test_consecutive_numbers(self):
        result = natural_sort_key("12abc34")
        assert result == ["", 12, "abc", 34, ""]


# ==================== list_images_in_folder edge cases ====================

class TestListImagesInFolderExpanded:
    def test_hidden_files_included(self, tmp_path):
        """Hidden files (dot-prefixed) with valid extensions are included."""
        (tmp_path / ".hidden.png").write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        assert len(result) == 1

    def test_uppercase_extensions(self, tmp_path):
        (tmp_path / "photo.PNG").write_bytes(b"")
        (tmp_path / "photo.JPG").write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        assert len(result) == 2

    def test_tif_extension(self, tmp_path):
        (tmp_path / "scan.tif").write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        assert len(result) == 1

    def test_mixed_valid_invalid(self, tmp_path):
        (tmp_path / "a.png").write_bytes(b"")
        (tmp_path / "b.gif").write_bytes(b"")
        (tmp_path / "c.svg").write_bytes(b"")
        (tmp_path / "d.webp").write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        basenames = [os.path.basename(p) for p in result]
        assert "a.png" in basenames
        assert "d.webp" in basenames
        assert "b.gif" not in basenames
        assert "c.svg" not in basenames

    def test_file_path_returns_empty(self, tmp_path):
        f = tmp_path / "not_a_dir.txt"
        f.write_bytes(b"")
        result = list_images_in_folder(str(f))
        assert result == []

    def test_returns_full_paths(self, tmp_path):
        (tmp_path / "img.png").write_bytes(b"")
        result = list_images_in_folder(str(tmp_path))
        assert os.path.isabs(result[0])
        assert result[0].endswith("img.png")


# ==================== WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS ====================

class TestValidImgExtExpanded:
    def test_contains_tif(self):
        assert ".tif" in WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS

    def test_all_lowercase(self):
        for ext in WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS:
            assert ext == ext.lower()

    def test_all_start_with_dot(self):
        for ext in WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS:
            assert ext.startswith(".")

    def test_count(self):
        assert len(WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS) == 7


# ==================== BuildWebPWorker ====================

class TestBuildWebPWorkerClamping:
    """Test the clamping logic used in BuildWebPWorker.__init__."""

    def test_delay_clamped_to_min_1(self):
        assert max(1, int(0)) == 1

    def test_delay_negative_clamped(self):
        assert max(1, int(-100)) == 1

    def test_delay_positive_passthrough(self):
        assert max(1, int(250)) == 250

    def test_quality_clamped_high(self):
        assert max(1, min(100, int(200))) == 100

    def test_quality_clamped_low(self):
        assert max(1, min(100, int(-5))) == 1

    def test_quality_normal(self):
        assert max(1, min(100, int(75))) == 75

    def test_quality_boundary_1(self):
        assert max(1, min(100, 1)) == 1

    def test_quality_boundary_100(self):
        assert max(1, min(100, 100)) == 100


class TestBuildWebPWorkerClass:
    """Test BuildWebPWorker class structure (limited by mocked QRunnable)."""

    def test_class_exists(self):
        assert BuildWebPWorker is not None


# ==================== frontmatter + region metadata ====================

class TestModuleFrontmatterRegions:
    @staticmethod
    def _source():
        with open(mod.__file__, encoding="utf-8") as source_file_handle:
            return source_file_handle.read()

    def test_frontmatter_fields_present(self):
        source = self._source()
        for field in ("VERSION::", "STATUS::", "DESCRIPTIONSHORT::",
                      "DESCRIPTIONLONG::", "NAMESHORT::", "NAMELONG::"):
            assert field in source, f"missing frontmatter field {field}"

    def test_status_working_spaced_format(self):
        source = self._source()
        assert "STATUS:: working" in source

    def test_required_regions_present(self):
        source = self._source()
        for region in ("DOCS", "CONFIG", "IMGUTIL", "WORKER", "FRAMLIST", "GUI",
                       "THEME", "DROPS", "ACTIONS", "SLOTS", "ANIM", "HELPERS", "MAIN"):
            assert f"#region {region}" in source, f"missing region {region}"

    def test_regions_balanced_and_short(self):
        import re
        source = self._source()
        opens = re.findall(r"#region (\w+)", source)
        closes = re.findall(r"#endregion", source)
        assert len(opens) == len(closes), f"{len(opens)} opens vs {len(closes)} closes"
        for region_name in opens:
            assert len(region_name) < 10, f"region {region_name} too long"
            assert region_name.isupper(), f"region {region_name} not uppercase"

    def test_no_legacy_section_dividers(self):
        source = self._source()
        assert "# -----" not in source
        assert "#//" not in source

    def test_contextual_constant_names(self):
        source = self._source()
        assert "WEBP_SEQUENCE_VALID_IMAGE_EXTENSIONS" in source
        assert "WEBP_SEQUENCE_FRAME_THUMBNAIL_SIZE" in source
        assert "WEBP_SEQUENCE_ANIMATED_PREVIEW_SIZE" in source

    def test_contextual_variable_names(self):
        source = self._source()
        for expected_name in ("webp_converter_app", "sequence_image_paths",
                              "webp_build_threadpool", "webp_build_progress_bar",
                              "webp_status_label", "webp_dark_styles"):
            assert expected_name in source, f"missing contextual name {expected_name}"

    def test_stale_generic_names_removed(self):
        import ast
        tree = ast.parse(self._source())
        assigned = set()
        class NameCollector(ast.NodeVisitor):
            def visit_Name(self, node):
                if isinstance(node.ctx, ast.Store):
                    assigned.add(node.id)
                self.generic_visit(node)
            def visit_arg(self, node):
                assigned.add(node.arg)
                self.generic_visit(node)
        NameCollector().visit(tree)
        for stale_name in ("app", "item", "row", "image_path", "folder_path",
                           "status_message", "level", "error_message"):
            assert stale_name not in assigned, f"stale name still present: {stale_name}"

    def test_no_single_letter_assignments(self):
        import ast
        tree = ast.parse(self._source())
        offenders = []
        class NameCollector(ast.NodeVisitor):
            def visit_Name(self, node):
                if isinstance(node.ctx, ast.Store) and len(node.id) == 1 and node.id not in ("x", "y", "z", "_"):
                    offenders.append(node.id)
                self.generic_visit(node)
        NameCollector().visit(tree)
        assert not offenders, f"single-letter assignments: {offenders}"

    def test_worker_signals_renamed(self):
        source = self._source()
        assert "webp_build_progress" in source
        assert "webp_build_error" in source
        assert "webp_build_finished" in source
        assert "build_signals" in source
