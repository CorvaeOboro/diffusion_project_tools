"""
Tests for video_place_in_image_composite.py:
- VideoCompositor initialization and callbacks
- auto_crop_frame logic
- export_animation precondition checks
"""
import sys
import types
import pytest
import numpy as np


from unittest.mock import MagicMock

# Mock tkinter before import
_mock_tk = types.ModuleType('tkinter')
_mock_tk.Tk = MagicMock(return_value=MagicMock())
_mock_tk.Label = MagicMock(return_value=MagicMock())
_mock_tk.Entry = MagicMock(return_value=MagicMock())
_mock_tk.Button = MagicMock(return_value=MagicMock())
_mock_tk.Canvas = MagicMock(return_value=MagicMock())
_mock_tk.Text = MagicMock(return_value=MagicMock())
_mock_tk.Checkbutton = MagicMock(return_value=MagicMock())
_mock_tk.StringVar = MagicMock(return_value=MagicMock())
_mock_tk.BooleanVar = MagicMock(return_value=MagicMock())
_mock_tk.DoubleVar = MagicMock(return_value=MagicMock())
_mock_tk.END = "end"
_mock_tk.CENTER = "center"
_mock_tk.NORMAL = "normal"
_mock_tk.DISABLED = "disabled"
_mock_tk.__all__ = list(vars(_mock_tk).keys())
sys.modules['tkinter'] = _mock_tk
sys.modules['tkinter.filedialog'] = MagicMock()
sys.modules['tkinter.ttk'] = MagicMock()

# Mock PIL.ImageTk (needs display)
sys.modules.setdefault('PIL.ImageTk', MagicMock())

from VIDEO_place_in_image_composite import VideoCompositor


# ==================== VideoCompositor init ====================

class TestVideoCompositorInit:
    def test_initial_state(self):
        vc = VideoCompositor()
        assert vc.compositor_image_cv is None
        assert vc.compositor_image_pil is None
        assert vc.compositor_first_frame_cv is None
        assert vc.compositor_bounding_box is None
        assert vc.compositor_homography is None
        assert vc.compositor_video_crop_box is None

    def test_set_callbacks(self):
        vc = VideoCompositor()
        cb1 = MagicMock()
        cb2 = MagicMock()
        vc.set_callbacks(compositor_progress_callback=cb1, compositor_refinement_complete_callback=cb2)
        assert vc.compositor_progress_callback is cb1
        assert vc.compositor_refinement_complete_callback is cb2

    def test_set_callbacks_none(self):
        vc = VideoCompositor()
        vc.set_callbacks()
        assert vc.compositor_progress_callback is None
        assert vc.compositor_refinement_complete_callback is None


# ==================== auto_crop_frame ====================

class TestAutoCropFrame:
    def test_all_black_returns_full(self):
        vc = VideoCompositor()
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        cropped, box = vc.auto_crop_frame(frame)
        # All black -> findNonZero returns None -> returns full frame
        assert cropped.shape == frame.shape
        assert box == (0, 0, 200, 100)

    def test_content_region(self):
        vc = VideoCompositor()
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        # Place white block at (50,20) size 30x40
        frame[20:60, 50:80] = 255
        cropped, box = vc.auto_crop_frame(frame)
        x, y, w, h = box
        assert x == 50
        assert y == 20
        assert w == 30
        assert h == 40
        assert cropped.shape == (40, 30, 3)

    def test_full_white_returns_full(self):
        vc = VideoCompositor()
        frame = np.ones((50, 80, 3), dtype=np.uint8) * 255
        cropped, box = vc.auto_crop_frame(frame)
        assert box == (0, 0, 80, 50)


# ==================== load_image ====================

class TestLoadImage:
    def test_invalid_path_raises(self):
        vc = VideoCompositor()
        with pytest.raises(ValueError, match="Invalid image path"):
            vc.load_image("/nonexistent/path.png")

    def test_load_resets_state(self, tmp_path):
        vc = VideoCompositor()
        # Create a minimal valid image file
        import cv2
        img = np.zeros((10, 10, 3), dtype=np.uint8)
        img_path = str(tmp_path / "test.png")
        cv2.imwrite(img_path, img)
        pil_img, shape = vc.load_image(img_path)
        assert vc.compositor_bounding_box is None
        assert vc.compositor_homography is None
        assert vc.compositor_image_cv is not None
        assert shape == (10, 10)


# ==================== export_animation preconditions ====================

class TestExportAnimationPreconditions:
    def test_no_homography_raises(self):
        vc = VideoCompositor()
        vc.compositor_image_cv = np.zeros((10, 10, 3), dtype=np.uint8)
        with pytest.raises(ValueError, match="No homography"):
            vc.export_animation("video.mp4", "out.webp")

    def test_no_image_raises(self):
        vc = VideoCompositor()
        vc.compositor_homography = np.eye(3, dtype=np.float32)
        with pytest.raises(ValueError, match="load an image"):
            vc.export_animation("video.mp4", "out.webp")


# ==================== find_match preconditions ====================

class TestFindMatchPreconditions:
    def test_no_image_raises(self):
        vc = VideoCompositor()
        with pytest.raises(ValueError, match="load an image"):
            vc.find_match("video.mp4")


# ==================== frontmatter + region metadata ====================

class TestModuleMetadata:
    @staticmethod
    def _source():
        import VIDEO_place_in_image_composite as compositor_module
        with open(compositor_module.__file__, encoding="utf-8") as source_file_handle:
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
        for region in ("DOCS", "IMPORT", "ENGINE", "MATCH", "EXPORT", "UI", "MAIN"):
            assert f"# region {region}" in source, f"missing region {region}"

    def test_regions_balanced_and_short(self):
        import re
        source = self._source()
        opens = re.findall(r"# region (\w+)", source)
        closes = re.findall(r"# endregion", source)
        assert len(opens) == len(closes), f"{len(opens)} opens vs {len(closes)} closes"
        for region_name in opens:
            assert len(region_name) < 10, f"region {region_name} too long"
            assert region_name.isupper(), f"region {region_name} not uppercase"

    def test_no_legacy_section_dividers(self):
        source = self._source()
        assert "# -----" not in source
        assert "#//" not in source

    def test_contextual_attribute_names(self):
        source = self._source()
        for expected_name in ("compositor_image_cv", "compositor_image_pil",
                              "compositor_homography", "compositor_bounding_box",
                              "compositor_progress_callback", "compositor_video_capture",
                              "compositor_theme_colors", "compositor_preview_canvas",
                              "compositor_log_widget", "compositor_gui_root"):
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
        for stale_name in ("frame", "gray", "thresh", "coords", "cap", "ret",
                           "scale", "result", "progress", "path", "row", "master",
                           "theme", "value", "message", "e", "s", "H"):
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

    def test_stale_attribute_names_removed(self):
        import re
        source = self._source()
        for stale_attr in ("master", "theme", "compositor", "image_path", "video_path",
                           "log_text", "progress_bar", "preview_canvas", "output_scale",
                           "pingpong", "autocrop", "canvas_image_id", "progress_var"):
            pattern = r"self\." + stale_attr + r"(?!\w)"
            assert not re.search(pattern, source), f"stale attribute still present: self.{stale_attr}"

    def test_error_messages_preserved(self):
        source = self._source()
        for message in ("Invalid image path", "Could not load image with OpenCV",
                        "Please load an image first", "No homography found",
                        "Could not open video file", "No frames were processed"):
            assert message in source, f"missing error message: {message}"
