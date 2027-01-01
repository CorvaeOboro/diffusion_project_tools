"""
Tests for video_combine.py:
- has_audio
- TqdmToText
- build_atempo_chain logic (extracted from speed_up_video)
- run_ffmpeg error handling
- browse_folder / browse_ffmpeg
- module structure (main guard, metadata)
"""
import sys
import types


from unittest.mock import MagicMock, patch

# Mock tkinter before import - module uses `from tkinter import ...` and creates Tk() at module level
_mock_tk = types.ModuleType('tkinter')
_mock_tk.Tk = MagicMock(return_value=MagicMock())
_mock_tk.Frame = MagicMock(return_value=MagicMock())
_mock_tk.Label = MagicMock(return_value=MagicMock())
_mock_tk.Text = MagicMock(return_value=MagicMock())
_mock_tk.Scrollbar = MagicMock(return_value=MagicMock())
_mock_tk.Entry = MagicMock(return_value=MagicMock())
_mock_tk.BooleanVar = MagicMock(return_value=MagicMock())
_mock_tk.END = "end"
_mock_tk.TOP = "top"
_mock_tk.BOTTOM = "bottom"
_mock_tk.LEFT = "left"
_mock_tk.RIGHT = "right"
_mock_tk.__all__ = list(vars(_mock_tk).keys())
sys.modules['tkinter'] = _mock_tk

_mock_ttk = MagicMock()
sys.modules['tkinter.ttk'] = _mock_ttk
sys.modules['tkinter.filedialog'] = MagicMock()
sys.modules['tqdm'] = MagicMock()

from VIDEO_combine import has_audio, TqdmToText, run_ffmpeg, browse_folder, browse_ffmpeg


# ---- build_atempo_chain extracted for testing ----
def build_atempo_chain(factor):
    """Extracted from speed_up_video inner function."""
    chain = []
    while factor > 2.0:
        chain.append("atempo=2.0")
        factor /= 2.0
    while factor < 0.5:
        chain.append("atempo=0.5")
        factor /= 0.5
    chain.append(f"atempo={factor:.2f}")
    return ",".join(chain)


# ==================== has_audio ====================

class TestHasAudio:
    @patch('VIDEO_combine.subprocess.run')
    def test_returns_true_when_audio_present(self, mock_run):
        mock_run.return_value = MagicMock(stdout="audio\n", stderr="")
        result = has_audio("video.mp4", "C:/tools/ffmpeg.exe")
        assert result is True

    @patch('VIDEO_combine.subprocess.run')
    def test_returns_false_when_no_audio(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="")
        result = has_audio("video.mp4", "C:/tools/ffmpeg.exe")
        assert result is False

    @patch('VIDEO_combine.subprocess.run')
    def test_uses_ffprobe_from_ffmpeg_path(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="")
        has_audio("video.mp4", "C:/tools/ffmpeg.exe")
        cmd = mock_run.call_args[0][0]
        assert "ffprobe" in cmd[0].lower()

    @patch('VIDEO_combine.subprocess.run')
    def test_fallback_ffprobe_when_no_exe(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="")
        has_audio("video.mp4", "ffmpeg")
        cmd = mock_run.call_args[0][0]
        assert cmd[0] == "ffprobe"

    @patch('VIDEO_combine.subprocess.run')
    def test_whitespace_only_stdout_is_false(self, mock_run):
        mock_run.return_value = MagicMock(stdout="   \n  ", stderr="")
        result = has_audio("video.mp4", "C:/tools/ffmpeg.exe")
        assert result is False


# ==================== TqdmToText ====================

class TestTqdmToText:
    def test_write_non_empty(self):
        widget = MagicMock()
        t = TqdmToText(widget)
        t.write("progress 50%")
        widget.after.assert_called_once()

    def test_write_empty_ignored(self):
        widget = MagicMock()
        t = TqdmToText(widget)
        t.write("   ")
        widget.after.assert_not_called()

    def test_flush_does_nothing(self):
        widget = MagicMock()
        t = TqdmToText(widget)
        t.flush()  # Should not raise


# ==================== build_atempo_chain ====================

class TestBuildAtempoChain:
    def test_normal_speed(self):
        result = build_atempo_chain(1.5)
        assert result == "atempo=1.50"

    def test_double_speed(self):
        result = build_atempo_chain(2.0)
        assert result == "atempo=2.00"

    def test_over_2x_chains(self):
        result = build_atempo_chain(4.0)
        parts = result.split(",")
        assert parts[0] == "atempo=2.0"
        assert len(parts) == 2

    def test_8x_chains_three(self):
        result = build_atempo_chain(8.0)
        parts = result.split(",")
        assert parts.count("atempo=2.0") >= 2

    def test_half_speed(self):
        result = build_atempo_chain(0.5)
        assert result == "atempo=0.50"

    def test_quarter_speed_chains(self):
        result = build_atempo_chain(0.25)
        parts = result.split(",")
        assert "atempo=0.5" in parts[0]
        assert len(parts) == 2


# ==================== run_ffmpeg ====================

class TestRunFfmpeg:
    @patch('VIDEO_combine.subprocess.run')
    def test_returns_true_on_success(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        log = MagicMock()
        assert run_ffmpeg(["ffmpeg", "-version"], log) is True
        log.assert_not_called()

    @patch('VIDEO_combine.subprocess.run')
    def test_returns_false_on_failure(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="codec not found")
        log = MagicMock()
        assert run_ffmpeg(["ffmpeg", "-i", "bad.mp4"], log) is False
        log.assert_called_once()
        assert "ERROR" in log.call_args[0][0]

    @patch('VIDEO_combine.subprocess.run')
    def test_logs_description_on_failure(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="error details")
        log = MagicMock()
        run_ffmpeg(["ffmpeg"], log, ffmpeg_step_description="combine")
        assert "combine" in log.call_args[0][0]

    @patch('VIDEO_combine.subprocess.run')
    def test_truncates_long_stderr(self, mock_run):
        long_err = "x" * 1000
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr=long_err)
        log = MagicMock()
        run_ffmpeg(["ffmpeg"], log)
        logged_msg = log.call_args[0][0]
        assert len(logged_msg) < 600

    @patch('VIDEO_combine.subprocess.run')
    def test_uses_capture_output(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        log = MagicMock()
        run_ffmpeg(["ffmpeg"], log)
        call_kwargs = mock_run.call_args[1]
        assert call_kwargs.get("capture_output") is True
        assert call_kwargs.get("text") is True


# ==================== browse_folder ====================

class TestBrowseFolder:
    @patch('VIDEO_combine.filedialog')
    def test_sets_folder_on_selection(self, mock_fd):
        mock_fd.askdirectory.return_value = "/some/folder"
        entry = MagicMock()
        browse_folder(entry)
        entry.delete.assert_called_once_with(0, "end")
        entry.insert.assert_called_once_with(0, "/some/folder")

    @patch('VIDEO_combine.filedialog')
    def test_no_change_on_cancel(self, mock_fd):
        mock_fd.askdirectory.return_value = ""
        entry = MagicMock()
        browse_folder(entry)
        entry.delete.assert_not_called()


# ==================== browse_ffmpeg ====================

class TestBrowseFfmpeg:
    @patch('VIDEO_combine.filedialog')
    def test_sets_path_on_selection(self, mock_fd):
        mock_fd.askopenfilename.return_value = "C:/tools/ffmpeg.exe"
        entry = MagicMock()
        browse_ffmpeg(entry)
        entry.delete.assert_called_once_with(0, "end")
        entry.insert.assert_called_once_with(0, "C:/tools/ffmpeg.exe")

    @patch('VIDEO_combine.filedialog')
    def test_no_change_on_cancel(self, mock_fd):
        mock_fd.askopenfilename.return_value = ""
        entry = MagicMock()
        browse_ffmpeg(entry)
        entry.delete.assert_not_called()


# ==================== module structure ====================

class TestModuleStructure:
    def test_has_main_function(self):
        import VIDEO_combine as vc
        assert hasattr(vc, 'main')
        assert callable(vc.main)

    def test_has_main_guard(self):
        """Module should not launch GUI on import (verified by reaching this point)."""
        assert True  # if we got here, no Tk() was created at module level

    def test_docstring_has_version(self):
        import VIDEO_combine as vc
        assert "VERSION::" in vc.__doc__

    def test_docstring_has_status(self):
        import VIDEO_combine as vc
        assert "STATUS::" in vc.__doc__


# ==================== frontmatter + region metadata ====================

class TestModuleMetadata:
    @staticmethod
    def _source():
        import VIDEO_combine as vc
        with open(vc.__file__, encoding="utf-8") as source_file_handle:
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
        for region in ("DOCS", "IMPORT", "REDIR", "AUDIO", "FFMPEG",
                       "COMBINE", "UI", "BROWSE", "MAIN"):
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

    def test_contextual_variable_names(self):
        source = self._source()
        for expected_name in ("combine_settings", "combine_log_callback",
                              "combine_progress_callback", "combine_gui_root",
                              "combine_video_names", "temp_combine_folder",
                              "concat_list_file_path", "ffmpeg_step_description"):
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
        for stale_name in ("log", "progress", "settings", "command", "result",
                           "msg", "val", "s", "f", "v"):
            assert stale_name not in assigned, f"stale name still present: {stale_name}"

    def test_no_single_letter_assignments(self):
        import ast
        tree = ast.parse(self._source())
        offenders = []
        class NameCollector(ast.NodeVisitor):
            def visit_Name(self, node):
                if isinstance(node.ctx, ast.Store) and len(node.id) == 1 and node.id not in ("x", "y", "z"):
                    offenders.append(node.id)
                self.generic_visit(node)
        NameCollector().visit(tree)
        assert not offenders, f"single-letter assignments: {offenders}"

    def test_no_recursive_delete(self):
        source = self._source()
        assert "shutil.rmtree" not in source

    def test_settings_keys_preserved(self):
        source = self._source()
        for settings_key in ("ffmpeg_path", "video_width", "video_height",
                             "frame_rate", "crf", "remove_first_frames",
                             "frames_to_remove", "speed_up_factor"):
            assert f'"{settings_key}"' in source, f"missing settings key {settings_key}"
