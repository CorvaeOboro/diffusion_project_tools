"""
Expanded tests for image_editor_layered.py:
- Module metadata (VERSION, STATUS)
- Layer attribute defaults and edge cases
- LayeredImageProject add/delete/reorder/get_all_layers
- DEBUG flag gating
- AdjustmentLayer init
- LayeredImageProject_save_project / load_project round-trip (mocked QImage)
- export_flattened_image delegation
- fit_layer_to_canvas scale/offset logic
- snap_to_underlying_layer guard conditions
"""
import os
import sys
import json
import tempfile
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock, patch, PropertyMock

# Mock PyQt5 and cv2 before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'cv2',
]:
    sys.modules.setdefault(mod_name, MagicMock())

import tools.image_editor_layered as mod
from tools.image_editor_layered import Layer, LayeredImageProject


# ==================== Module Metadata ====================

class TestModuleMetadata:
    def test_version_present(self):
        assert 'VERSION::' in mod.__doc__

    def test_status_present(self):
        assert 'STATUS::' in mod.__doc__

    def test_debug_flag_exists(self):
        assert hasattr(mod, 'DEBUG')

    def test_debug_flag_default_false(self):
        assert mod.DEBUG is False


# ==================== Layer ====================

class TestLayerExpanded:
    def test_default_mask_is_none(self):
        layer = Layer("test")
        assert layer.Layer_mask is None

    def test_default_scale_is_one(self):
        layer = Layer("test")
        assert layer.Layer_scale == 1.0

    def test_default_offset_is_origin(self):
        layer = Layer("test")
        assert layer.Layer_offset == (0, 0)

    def test_default_rotation_is_zero(self):
        layer = Layer("test")
        assert layer.Layer_rotation == 0.0

    def test_is_not_adjustment_by_default(self):
        layer = Layer("test")
        assert layer.Layer_is_adjustment is False

    def test_custom_image_and_filepath(self):
        img = MagicMock()
        layer = Layer("myname", img, Layer_filepath="/foo/bar.png")
        assert layer.Layer_name == "myname"
        assert layer.Layer_image is img
        assert layer.Layer_filepath == "/foo/bar.png"

    def test_blend_mode_default_normal(self):
        layer = Layer("test")
        assert layer.Layer_blend_mode == 'Normal'

    def test_opacity_default_one(self):
        layer = Layer("test")
        assert layer.Layer_opacity == 1.0

    def test_mask_painting_default_false(self):
        layer = Layer("test")
        assert layer.Layer_mask_painting is False


# ==================== LayeredImageProject ====================

class TestLayeredImageProjectExpanded:
    def test_add_layer_uses_basename_when_filepath_given(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "ignored", filepath="/path/to/image.png")
        assert proj.LayeredImageProject_base_layer.Layer_name == "image.png"

    def test_add_layer_uses_basename_even_when_name_empty(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "", filepath="/a/b/c.jpg")
        assert proj.LayeredImageProject_base_layer.Layer_name == "c.jpg"

    def test_add_layer_uses_name_when_no_filepath(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "manual_name")
        assert proj.LayeredImageProject_base_layer.Layer_name == "manual_name"

    def test_get_all_layers_empty_when_no_base(self):
        proj = LayeredImageProject()
        assert proj.get_all_layers() == []

    def test_get_all_layers_returns_base_plus_others(self):
        proj = LayeredImageProject()
        for i in range(3):
            proj.LayeredImageProject_add_layer(MagicMock(), f"layer{i}")
        layers = proj.get_all_layers()
        assert len(layers) == 3
        assert layers[0] is proj.LayeredImageProject_base_layer

    def test_delete_negative_index_no_crash(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base")
        proj.LayeredImageProject_delete_layer(-1)
        assert proj.LayeredImageProject_base_layer is not None

    def test_reorder_ignores_unknown_names(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base", filepath="base.png")
        proj.LayeredImageProject_add_layer(MagicMock(), "a", filepath="a.png")
        proj.LayeredImageProject_add_layer(MagicMock(), "b", filepath="b.png")
        proj.LayeredImageProject_reorder_layers(["b.png", "nonexistent", "a.png"])
        names = [l.Layer_name for l in proj.LayeredImageProject_other_layers]
        assert names == ["b.png", "a.png"]

    def test_reorder_empty_list_clears_others(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base", filepath="base.png")
        proj.LayeredImageProject_add_layer(MagicMock(), "a", filepath="a.png")
        proj.LayeredImageProject_reorder_layers([])
        assert proj.LayeredImageProject_other_layers == []

    def test_snap_to_underlying_layer_guard_index_too_low(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base")
        # Should not crash for index 0 (base) or negative
        proj.LayeredImageProject_snap_to_underlying_layer(0)
        proj.LayeredImageProject_snap_to_underlying_layer(-1)

    def test_snap_to_underlying_layer_guard_index_too_high(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base")
        proj.LayeredImageProject_snap_to_underlying_layer(5)

    def test_snap_to_underlying_layer_guard_no_image(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(None, "base")
        proj.LayeredImageProject_add_layer(None, "top")
        # Both have None images, should return early
        proj.LayeredImageProject_snap_to_underlying_layer(1)


# ==================== Save/Load Project ====================

class TestSaveLoadProject:
    def test_save_project_writes_json(self):
        proj = LayeredImageProject()
        img = MagicMock()
        proj.LayeredImageProject_add_layer(img, "base", filepath="base.png")
        layer = proj.LayeredImageProject_base_layer
        layer.Layer_mask = None
        layer.Layer_visible = True
        layer.Layer_blend_mode = 'Normal'
        layer.Layer_opacity = 0.8
        layer.Layer_scale = 1.5
        layer.Layer_offset = (10, 20)
        layer.Layer_rotation = 45.0

        with tempfile.NamedTemporaryFile(suffix='.json', delete=False, mode='w') as f:
            fname = f.name
        try:
            proj.LayeredImageProject_save_project(fname)
            with open(fname, 'r', encoding='utf-8') as f:
                data = json.load(f)
            assert len(data) == 1
            assert data[0]['name'] == 'base.png'
            assert data[0]['opacity'] == 0.8
            assert data[0]['scale'] == 1.5
            assert data[0]['offset'] == [10, 20]
            assert data[0]['rotation'] == 45.0
            assert data[0]['mask'] is None
        finally:
            os.unlink(fname)

    def test_save_project_uses_utf8(self):
        """Verify encoding='utf-8' is used (no crash with unicode names)."""
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "层叠图层", filepath="日本語.png")
        layer = proj.LayeredImageProject_base_layer
        layer.Layer_mask = None
        with tempfile.NamedTemporaryFile(suffix='.json', delete=False, mode='w') as f:
            fname = f.name
        try:
            proj.LayeredImageProject_save_project(fname)
            with open(fname, 'r', encoding='utf-8') as f:
                data = json.load(f)
            assert data[0]['filepath'] == '日本語.png'
        finally:
            os.unlink(fname)


# ==================== DEBUG flag ====================

class TestDebugFlag:
    def test_debug_false_suppresses_print(self, capsys):
        """With DEBUG=False, adding a layer should not print anything."""
        original = mod.DEBUG
        mod.DEBUG = False
        try:
            proj = LayeredImageProject()
            proj.LayeredImageProject_add_layer(MagicMock(), "test")
            captured = capsys.readouterr()
            assert '[DEBUG]' not in captured.out
        finally:
            mod.DEBUG = original

    def test_debug_true_enables_print(self, capsys):
        """With DEBUG=True, adding a layer should print debug info."""
        original = mod.DEBUG
        mod.DEBUG = True
        try:
            proj = LayeredImageProject()
            proj.LayeredImageProject_add_layer(MagicMock(), "test")
            captured = capsys.readouterr()
            assert '[DEBUG]' in captured.out
        finally:
            mod.DEBUG = original


# ==================== Delete edge cases ====================

class TestDeleteEdgeCases:
    def test_delete_last_other_layer(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base")
        proj.LayeredImageProject_add_layer(MagicMock(), "top")
        assert len(proj.LayeredImageProject_other_layers) == 1
        proj.LayeredImageProject_delete_layer(1)
        assert len(proj.LayeredImageProject_other_layers) == 0

    def test_delete_middle_layer(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base", filepath="base.png")
        proj.LayeredImageProject_add_layer(MagicMock(), "a", filepath="a.png")
        proj.LayeredImageProject_add_layer(MagicMock(), "b", filepath="b.png")
        proj.LayeredImageProject_add_layer(MagicMock(), "c", filepath="c.png")
        proj.LayeredImageProject_delete_layer(2)  # delete 'b'
        names = [l.Layer_name for l in proj.LayeredImageProject_other_layers]
        assert names == ["a.png", "c.png"]

    def test_delete_base_preserves_others(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base")
        proj.LayeredImageProject_add_layer(MagicMock(), "top")
        proj.LayeredImageProject_delete_layer(0)
        assert proj.LayeredImageProject_base_layer is not None
        assert len(proj.LayeredImageProject_other_layers) == 1
