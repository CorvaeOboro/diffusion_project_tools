"""
Tests for video_psd_to_timelapse_anim.py:
- resolve_delete_frames_behavior
- compute_frame_difference_score
- apply_similarity_interpolation
- TkinterConsole
- should_process_psd_file logic (extracted)
- Constants
"""
import sys
import types
import numpy as np


from unittest.mock import MagicMock

# Mock heavy dependencies before import
_mock_tk = types.ModuleType('tkinter')
_mock_tk.Tk = MagicMock(return_value=MagicMock())
_mock_tk.Label = MagicMock(return_value=MagicMock())
_mock_tk.Entry = MagicMock(return_value=MagicMock())
_mock_tk.Button = MagicMock(return_value=MagicMock())
_mock_tk.StringVar = MagicMock(return_value=MagicMock())
_mock_tk.END = "end"
_mock_tk.__all__ = list(vars(_mock_tk).keys())
sys.modules['tkinter'] = _mock_tk
sys.modules['tkinter.filedialog'] = MagicMock()
sys.modules['tkinter.ttk'] = MagicMock()
sys.modules.setdefault('psd_tools', MagicMock())
sys.modules.setdefault('moviepy', MagicMock())
sys.modules.setdefault('moviepy.video', MagicMock())
sys.modules.setdefault('moviepy.video.io', MagicMock())
sys.modules.setdefault('moviepy.video.io.ImageSequenceClip', MagicMock())
sys.modules.setdefault('win32com', MagicMock())
sys.modules.setdefault('win32com.client', MagicMock())
sys.modules.setdefault('psutil', MagicMock())
sys.modules.setdefault('pythoncom', MagicMock())
sys.modules.setdefault('photoshop', MagicMock())
sys.modules.setdefault('photoshop.api', MagicMock())
sys.modules.setdefault('photoshop.api.constants', MagicMock())
sys.modules.setdefault('photoshop.api.enumerations', MagicMock())

from VIDEO_psd_to_timelapse_anim import (
    resolve_delete_frames_behavior,
    compute_frame_difference_score,
    apply_similarity_interpolation,
    images_are_similar,
    TkinterConsole,
    TIMELAPSE_FIRST_FRAME_HOLD_TIME,
    TIMELAPSE_LAST_FRAME_HOLD_TIME,
    TIMELAPSE_GIF_SPEED,
    TIMELAPSE_WEBM_FRAME_RATE,
    TIMELAPSE_PHOTOSHOP_EXPORT_JSX,
)
from PIL import Image


# ==================== resolve_delete_frames_behavior ====================

class TestResolveDeleteFramesBehavior:
    def test_yes_always_true(self):
        assert resolve_delete_frames_behavior("webp", "yes") is True
        assert resolve_delete_frames_behavior("gif", "yes") is True
        assert resolve_delete_frames_behavior("webm", "yes") is True

    def test_no_always_false(self):
        assert resolve_delete_frames_behavior("webp", "no") is False
        assert resolve_delete_frames_behavior("gif", "no") is False

    def test_auto_webp_true(self):
        assert resolve_delete_frames_behavior("webp", "auto") is True

    def test_auto_gif_false(self):
        assert resolve_delete_frames_behavior("gif", "auto") is False

    def test_auto_webm_false(self):
        assert resolve_delete_frames_behavior("webm", "auto") is False

    def test_auto_default(self):
        assert resolve_delete_frames_behavior("webp") is True

    def test_none_mode_defaults_auto(self):
        assert resolve_delete_frames_behavior("webp", None) is True
        assert resolve_delete_frames_behavior("gif", None) is False


# ==================== compute_frame_difference_score ====================

class TestComputeFrameDifferenceScore:
    def test_identical_frames(self):
        a = np.ones((10, 10, 3), dtype=np.uint8) * 128
        score = compute_frame_difference_score(a, a.copy())
        assert score == 0.0

    def test_completely_different(self):
        a = np.zeros((10, 10, 3), dtype=np.uint8)
        b = np.ones((10, 10, 3), dtype=np.uint8) * 255
        score = compute_frame_difference_score(a, b)
        assert abs(score - 1.0) < 0.01

    def test_none_frame_returns_1(self):
        a = np.zeros((10, 10, 3), dtype=np.uint8)
        assert compute_frame_difference_score(None, a) == 1.0
        assert compute_frame_difference_score(a, None) == 1.0
        assert compute_frame_difference_score(None, None) == 1.0

    def test_different_shapes_returns_1(self):
        a = np.zeros((10, 10, 3), dtype=np.uint8)
        b = np.zeros((20, 20, 3), dtype=np.uint8)
        assert compute_frame_difference_score(a, b) == 1.0

    def test_partial_difference(self):
        a = np.zeros((10, 10, 3), dtype=np.uint8)
        b = np.zeros((10, 10, 3), dtype=np.uint8)
        b[0:5, :, :] = 255
        score = compute_frame_difference_score(a, b)
        assert 0.0 < score < 1.0


# ==================== apply_similarity_interpolation ====================

class TestApplySimilarityInterpolation:
    def test_disabled_returns_input(self):
        frames = [np.zeros((5, 5, 3), dtype=np.uint8)]
        result = apply_similarity_interpolation(frames, enabled=False)
        assert result is frames

    def test_none_returns_none(self):
        result = apply_similarity_interpolation(None)
        assert result is None

    def test_single_frame_returns_same(self):
        frames = [np.zeros((5, 5, 3), dtype=np.uint8)]
        result = apply_similarity_interpolation(frames)
        assert result is frames

    def test_identical_frames_no_interpolation(self):
        f = np.ones((5, 5, 3), dtype=np.uint8) * 128
        frames = [f.copy(), f.copy()]
        result = apply_similarity_interpolation(frames, max_extra_frames=5, min_diff=0.01, max_diff=0.08)
        # Identical -> diff=0 -> no extra frames, just original 2
        assert len(result) == 2

    def test_different_frames_adds_interpolation(self):
        a = np.zeros((5, 5, 3), dtype=np.uint8)
        b = np.ones((5, 5, 3), dtype=np.uint8) * 255
        frames = [a, b]
        result = apply_similarity_interpolation(frames, max_extra_frames=3, min_diff=0.0, max_diff=0.5)
        # Should have more than 2 frames due to interpolation
        assert len(result) > 2

    def test_zero_max_extra_returns_same(self):
        a = np.zeros((5, 5, 3), dtype=np.uint8)
        b = np.ones((5, 5, 3), dtype=np.uint8) * 255
        frames = [a, b]
        result = apply_similarity_interpolation(frames, max_extra_frames=0)
        assert result is frames


# ==================== TkinterConsole ====================

class TestTkinterConsole:
    def test_write_calls_callback(self):
        cb = MagicMock()
        console = TkinterConsole(cb)
        console.write("hello")
        cb.assert_called_once_with("hello")

    def test_write_empty_ignored(self):
        cb = MagicMock()
        console = TkinterConsole(cb)
        console.write("   ")
        cb.assert_not_called()

    def test_flush_no_error(self):
        cb = MagicMock()
        console = TkinterConsole(cb)
        console.flush()  # Should not raise


# ==================== Constants ====================

class TestConstants:
    def test_timelapse_first_frame_hold_time(self):
        assert TIMELAPSE_FIRST_FRAME_HOLD_TIME == 9

    def test_timelapse_last_frame_hold_time(self):
        assert TIMELAPSE_LAST_FRAME_HOLD_TIME == 35

    def test_timelapse_gif_speed(self):
        assert TIMELAPSE_GIF_SPEED == 130

    def test_timelapse_webm_frame_rate(self):
        assert TIMELAPSE_WEBM_FRAME_RATE == 5

    def test_jsx_filename(self):
        assert TIMELAPSE_PHOTOSHOP_EXPORT_JSX == "video_psd_to_timelapse_export.jsx"


# ==================== images_are_similar (numpy MSE) ====================

class TestImagesAreSimilar:
    def test_identical_images_similar(self):
        img = Image.new("RGB", (10, 10), (128, 128, 128))
        assert images_are_similar(img, img.copy()) is True

    def test_completely_different_not_similar(self):
        img1 = Image.new("RGB", (10, 10), (0, 0, 0))
        img2 = Image.new("RGB", (10, 10), (255, 255, 255))
        assert images_are_similar(img1, img2) is False

    def test_different_sizes_not_similar(self):
        img1 = Image.new("RGB", (10, 10), (0, 0, 0))
        img2 = Image.new("RGB", (20, 20), (0, 0, 0))
        assert images_are_similar(img1, img2) is False

    def test_threshold_controls_sensitivity(self):
        img1 = Image.new("RGB", (10, 10), (100, 100, 100))
        img2 = Image.new("RGB", (10, 10), (101, 101, 101))
        # MSE = 1, so threshold=2 -> similar, threshold=0.5 -> not similar
        assert images_are_similar(img1, img2, similarity_threshold=2) is True
        assert images_are_similar(img1, img2, similarity_threshold=0.5) is False

    def test_rgba_input_handled(self):
        img1 = Image.new("RGBA", (10, 10), (128, 128, 128, 255))
        img2 = Image.new("RGBA", (10, 10), (128, 128, 128, 0))
        # Both convert to RGB first, so alpha difference is ignored
        assert images_are_similar(img1, img2) is True


# ==================== Module Metadata ====================

import re
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "VIDEO_psd_to_timelapse_anim.py"
MODULE_SOURCE = MODULE_PATH.read_text(encoding="utf-8")


class TestModuleMetadata:
    def test_version_in_docstring(self):
        import VIDEO_psd_to_timelapse_anim as mod
        assert "VERSION::" in mod.__doc__

    def test_status_in_docstring(self):
        import VIDEO_psd_to_timelapse_anim as mod
        assert "STATUS::" in mod.__doc__

    def test_required_frontmatter_fields_present(self):
        for metadata_field in (
            "VERSION", "STATUS", "DESCRIPTIONSHORT", "DESCRIPTIONLONG", "NAMESHORT", "NAMELONG"
        ):
            assert re.search(rf"^{metadata_field}:: .+$", MODULE_SOURCE, re.MULTILINE)

    def test_status_is_spaced_dataview_format(self):
        assert "STATUS:: working" in MODULE_SOURCE
        assert "STATUS: working" not in MODULE_SOURCE

    def test_required_regions_present(self):
        required_regions = {
            "DOCS", "IMPORT", "CONST", "CONSOLE", "ARGS", "FRAMES", "ANIM", "PSD",
            "PSPROC", "RESIZE", "JSX", "BATCH", "CONV", "LAYERS", "GUI", "MAIN"
        }
        region_names = set(re.findall(r"^\s*#region\s+([A-Z]+)\s*$", MODULE_SOURCE, re.MULTILINE))
        assert required_regions <= region_names

    def test_regions_are_balanced_and_short(self):
        region_names = re.findall(r"^\s*#region\s+([A-Z]+)\s*$", MODULE_SOURCE, re.MULTILINE)
        end_count = len(re.findall(r"^\s*#endregion\s*$", MODULE_SOURCE, re.MULTILINE))
        assert len(region_names) == end_count
        assert all(len(region_name) < 10 for region_name in region_names)

    def test_no_legacy_section_dividers(self):
        assert "# ----------" not in MODULE_SOURCE
        assert "# ==========" not in MODULE_SOURCE
        assert "#//====" not in MODULE_SOURCE

    def test_contextual_names_present(self):
        for contextual_name in (
            "timelapse_log_callback",
            "timelapse_progress_callback",
            "animation_frame_arrays",
            "photoshop_app",
            "photoshop_document",
            "frames_input_folder",
            "frames_output_dir",
            "timelapse_frame_image_paths",
            "psd_source_file_path",
            "animation_file_type",
            "parsed_cli_args",
        ):
            assert contextual_name in MODULE_SOURCE

    def test_stale_generic_names_removed(self):
        assert "self.log_callback" not in MODULE_SOURCE
        for stale_name in (
            "FIRST_FRAME_HOLD_TIME", "LAST_FRAME_HOLD_TIME", "GIF_SPEED", "WEBM_FRAME_RATE",
        ):
            assert not re.search(rf"(?<!TIMELAPSE_){stale_name}", MODULE_SOURCE)

    def test_no_short_variable_names(self):
        short_assignments = re.findall(r"^\s+([a-z])\s*=[^=]", MODULE_SOURCE, re.MULTILINE)
        assert short_assignments == []

    def test_cli_argument_names_unchanged(self):
        for cli_argument in (
            "'--input'", "'--max_size'", "'--file_type'", "'--output_name'",
            "'--jsx_path'", "'--delete_frames_mode'", "'--keep_temp_psd'",
        ):
            assert cli_argument in MODULE_SOURCE
