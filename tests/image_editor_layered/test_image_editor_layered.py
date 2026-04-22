"""
Tests for image_editor_layered.py:
- Layer class attributes
- LayeredImageProject add/delete/reorder logic
"""
import os
import sys
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock

# Mock PyQt5 and cv2 before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'cv2',
]:
    sys.modules.setdefault(mod_name, MagicMock())

from tools.image_editor_layered import Layer, LayeredImageProject


# ==================== Layer ====================

class TestLayer:
    def test_default_attributes(self):
        layer = Layer("test_layer")
        assert layer.Layer_name == "test_layer"
        assert layer.Layer_image is None
        assert layer.Layer_filepath is None
        assert layer.Layer_visible is True
        assert layer.Layer_blend_mode == 'Normal'
        assert layer.Layer_opacity == 1.0
        assert layer.Layer_mask is None
        assert layer.Layer_mask_painting is False
        assert layer.Layer_scale == 1.0
        assert layer.Layer_offset == (0, 0)
        assert layer.Layer_rotation == 0.0
        assert layer.Layer_is_adjustment is False

    def test_with_image_and_filepath(self):
        img = MagicMock()
        layer = Layer("layer1", img, Layer_filepath="/path/to/img.png")
        assert layer.Layer_image is img
        assert layer.Layer_filepath == "/path/to/img.png"


# ==================== LayeredImageProject ====================

class TestLayeredImageProject:
    def test_initial_state(self):
        proj = LayeredImageProject()
        assert proj.LayeredImageProject_base_layer is None
        assert proj.LayeredImageProject_other_layers == []

    def test_add_first_layer_becomes_base(self):
        proj = LayeredImageProject()
        img = MagicMock()
        proj.LayeredImageProject_add_layer(img, "base", filepath="/base.png")
        assert proj.LayeredImageProject_base_layer is not None
        assert proj.LayeredImageProject_base_layer.Layer_name == "base.png"
        assert len(proj.LayeredImageProject_other_layers) == 0

    def test_add_second_layer_becomes_other(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base")
        proj.LayeredImageProject_add_layer(MagicMock(), "layer1")
        assert len(proj.LayeredImageProject_other_layers) == 1

    def test_add_multiple_layers(self):
        proj = LayeredImageProject()
        for i in range(5):
            proj.LayeredImageProject_add_layer(MagicMock(), f"layer{i}")
        assert proj.LayeredImageProject_base_layer is not None
        assert len(proj.LayeredImageProject_other_layers) == 4

    def test_delete_base_layer_prevented(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base")
        proj.LayeredImageProject_delete_layer(0)
        # Base layer should still exist
        assert proj.LayeredImageProject_base_layer is not None

    def test_delete_other_layer(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base")
        proj.LayeredImageProject_add_layer(MagicMock(), "layer1")
        proj.LayeredImageProject_add_layer(MagicMock(), "layer2")
        assert len(proj.LayeredImageProject_other_layers) == 2
        proj.LayeredImageProject_delete_layer(1)
        assert len(proj.LayeredImageProject_other_layers) == 1

    def test_delete_out_of_range(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base")
        # Should not crash
        proj.LayeredImageProject_delete_layer(10)

    def test_reorder_layers(self):
        proj = LayeredImageProject()
        proj.LayeredImageProject_add_layer(MagicMock(), "base", filepath="base.png")
        proj.LayeredImageProject_add_layer(MagicMock(), "a", filepath="a.png")
        proj.LayeredImageProject_add_layer(MagicMock(), "b", filepath="b.png")
        # Reorder non-base layers
        proj.LayeredImageProject_reorder_layers(["b.png", "a.png"])
        names = [l.Layer_name for l in proj.LayeredImageProject_other_layers]
        assert names == ["b.png", "a.png"]
