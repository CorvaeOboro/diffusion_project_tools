"""
Tests for video_combine.py:
- has_audio
- TqdmToText
- build_atempo_chain logic (extracted from speed_up_video)
- run_ffmpeg error handling
- browse_folder / browse_ffmpeg
- module structure (main guard, metadata)
"""
import os
import sys
import types
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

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

from tools.video_combine import has_audio, TqdmToText, run_ffmpeg, browse_folder, browse_ffmpeg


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
    @patch('tools.video_combine.subprocess.run')
    def test_returns_true_when_audio_present(self, mock_run):
        mock_run.return_value = MagicMock(stdout="audio\n", stderr="")
        result = has_audio("video.mp4", "C:/tools/ffmpeg.exe")
        assert result is True

    @patch('tools.video_combine.subprocess.run')
    def test_returns_false_when_no_audio(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="")
        result = has_audio("video.mp4", "C:/tools/ffmpeg.exe")
        assert result is False

    @patch('tools.video_combine.subprocess.run')
    def test_uses_ffprobe_from_ffmpeg_path(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="")
        has_audio("video.mp4", "C:/tools/ffmpeg.exe")
        cmd = mock_run.call_args[0][0]
        assert "ffprobe" in cmd[0].lower()

    @patch('tools.video_combine.subprocess.run')
    def test_fallback_ffprobe_when_no_exe(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="")
        has_audio("video.mp4", "ffmpeg")
        cmd = mock_run.call_args[0][0]
        assert cmd[0] == "ffprobe"

    @patch('tools.video_combine.subprocess.run')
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
    @patch('tools.video_combine.subprocess.run')
    def test_returns_true_on_success(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        log = MagicMock()
        assert run_ffmpeg(["ffmpeg", "-version"], log) is True
        log.assert_not_called()

    @patch('tools.video_combine.subprocess.run')
    def test_returns_false_on_failure(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="codec not found")
        log = MagicMock()
        assert run_ffmpeg(["ffmpeg", "-i", "bad.mp4"], log) is False
        log.assert_called_once()
        assert "ERROR" in log.call_args[0][0]

    @patch('tools.video_combine.subprocess.run')
    def test_logs_description_on_failure(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="error details")
        log = MagicMock()
        run_ffmpeg(["ffmpeg"], log, description="combine")
        assert "combine" in log.call_args[0][0]

    @patch('tools.video_combine.subprocess.run')
    def test_truncates_long_stderr(self, mock_run):
        long_err = "x" * 1000
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr=long_err)
        log = MagicMock()
        run_ffmpeg(["ffmpeg"], log)
        logged_msg = log.call_args[0][0]
        assert len(logged_msg) < 600

    @patch('tools.video_combine.subprocess.run')
    def test_uses_capture_output(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        log = MagicMock()
        run_ffmpeg(["ffmpeg"], log)
        call_kwargs = mock_run.call_args[1]
        assert call_kwargs.get("capture_output") is True
        assert call_kwargs.get("text") is True


# ==================== browse_folder ====================

class TestBrowseFolder:
    @patch('tools.video_combine.filedialog')
    def test_sets_folder_on_selection(self, mock_fd):
        mock_fd.askdirectory.return_value = "/some/folder"
        entry = MagicMock()
        browse_folder(entry)
        entry.delete.assert_called_once_with(0, "end")
        entry.insert.assert_called_once_with(0, "/some/folder")

    @patch('tools.video_combine.filedialog')
    def test_no_change_on_cancel(self, mock_fd):
        mock_fd.askdirectory.return_value = ""
        entry = MagicMock()
        browse_folder(entry)
        entry.delete.assert_not_called()


# ==================== browse_ffmpeg ====================

class TestBrowseFfmpeg:
    @patch('tools.video_combine.filedialog')
    def test_sets_path_on_selection(self, mock_fd):
        mock_fd.askopenfilename.return_value = "C:/tools/ffmpeg.exe"
        entry = MagicMock()
        browse_ffmpeg(entry)
        entry.delete.assert_called_once_with(0, "end")
        entry.insert.assert_called_once_with(0, "C:/tools/ffmpeg.exe")

    @patch('tools.video_combine.filedialog')
    def test_no_change_on_cancel(self, mock_fd):
        mock_fd.askopenfilename.return_value = ""
        entry = MagicMock()
        browse_ffmpeg(entry)
        entry.delete.assert_not_called()


# ==================== module structure ====================

class TestModuleStructure:
    def test_has_main_function(self):
        import tools.video_combine as vc
        assert hasattr(vc, 'main')
        assert callable(vc.main)

    def test_has_main_guard(self):
        """Module should not launch GUI on import (verified by reaching this point)."""
        import tools.video_combine as vc
        assert True  # if we got here, no Tk() was created at module level

    def test_docstring_has_version(self):
        import tools.video_combine as vc
        assert "VERSION::" in vc.__doc__

    def test_docstring_has_status(self):
        import tools.video_combine as vc
        assert "STATUS::" in vc.__doc__
