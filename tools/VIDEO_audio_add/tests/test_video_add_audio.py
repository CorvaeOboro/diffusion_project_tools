"""
Tests for video_add_audio.py:
- run_ffmpeg
- get_ffprobe_path
- get_video_duration_ffprobe
- get_video_codec_ffprobe
- add_audio_to_video
"""
import os
import sys
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock, patch, call

# Mock PyQt5 before importing the module
sys.modules.setdefault('PyQt5', MagicMock())
sys.modules.setdefault('PyQt5.QtWidgets', MagicMock())
sys.modules.setdefault('PyQt5.QtCore', MagicMock())
sys.modules.setdefault('PyQt5.QtGui', MagicMock())

from tools.video_add_audio import (
    run_ffmpeg,
    get_ffprobe_path,
    get_video_duration_ffprobe,
    get_video_codec_ffprobe,
    add_audio_to_video,
)


# ==================== run_ffmpeg ====================

class TestRunFfmpeg:
    @patch('tools.video_add_audio.subprocess.Popen')
    def test_returns_returncode_stdout_stderr(self, mock_popen):
        mock_proc = MagicMock()
        mock_proc.communicate.return_value = ("output", "error")
        mock_proc.returncode = 0
        mock_popen.return_value = mock_proc

        code, stdout, stderr = run_ffmpeg(["ffmpeg", "-version"])
        assert code == 0
        assert stdout == "output"
        assert stderr == "error"

    @patch('tools.video_add_audio.subprocess.Popen')
    def test_calls_log_func(self, mock_popen):
        mock_proc = MagicMock()
        mock_proc.communicate.return_value = ("out", "err")
        mock_proc.returncode = 0
        mock_popen.return_value = mock_proc
        log = MagicMock()

        run_ffmpeg(["ffmpeg", "-version"], log_func=log)
        assert log.call_count >= 1

    @patch('tools.video_add_audio.subprocess.Popen')
    def test_no_log_func(self, mock_popen):
        mock_proc = MagicMock()
        mock_proc.communicate.return_value = ("", "")
        mock_proc.returncode = 0
        mock_popen.return_value = mock_proc
        # Should not raise when log_func is None
        code, _, _ = run_ffmpeg(["ffmpeg"], log_func=None)
        assert code == 0

    @patch('tools.video_add_audio.subprocess.Popen')
    def test_nonzero_returncode(self, mock_popen):
        mock_proc = MagicMock()
        mock_proc.communicate.return_value = ("", "some error")
        mock_proc.returncode = 1
        mock_popen.return_value = mock_proc

        code, _, stderr = run_ffmpeg(["ffmpeg", "-bad"])
        assert code == 1
        assert stderr == "some error"


# ==================== get_ffprobe_path ====================

class TestGetFfprobePath:
    def test_derives_ffprobe_from_ffmpeg(self, fake_ffmpeg_dir):
        result = get_ffprobe_path(fake_ffmpeg_dir)
        assert result.endswith("ffprobe.exe")
        assert os.path.isfile(result)

    def test_returns_default_when_ffprobe_missing(self, tmp_path):
        ffmpeg = tmp_path / "ffmpeg.exe"
        ffmpeg.write_bytes(b"fake")
        # No ffprobe.exe created
        result = get_ffprobe_path(str(ffmpeg))
        # Should fallback to default FFMPEG_PATH
        from tools.video_add_audio import FFMPEG_PATH
        assert result == FFMPEG_PATH

    def test_returns_default_when_not_ffmpeg_exe(self):
        result = get_ffprobe_path("/some/other/tool")
        from tools.video_add_audio import FFMPEG_PATH
        assert result == FFMPEG_PATH

    def test_returns_default_when_none(self):
        result = get_ffprobe_path(None)
        from tools.video_add_audio import FFMPEG_PATH
        assert result == FFMPEG_PATH

    def test_returns_default_when_empty(self):
        result = get_ffprobe_path("")
        from tools.video_add_audio import FFMPEG_PATH
        assert result == FFMPEG_PATH


# ==================== get_video_duration_ffprobe ====================

class TestGetVideoDurationFfprobe:
    @patch('tools.video_add_audio.subprocess.check_output')
    def test_returns_duration_float(self, mock_check):
        mock_check.return_value = "12.345\n"
        result = get_video_duration_ffprobe("video.mp4", "ffprobe")
        assert result == pytest.approx(12.345)

    @patch('tools.video_add_audio.subprocess.check_output')
    def test_returns_none_on_error(self, mock_check):
        mock_check.side_effect = Exception("ffprobe failed")
        result = get_video_duration_ffprobe("video.mp4", "ffprobe")
        assert result is None

    @patch('tools.video_add_audio.subprocess.check_output')
    def test_logs_duration(self, mock_check):
        mock_check.return_value = "5.0"
        log = MagicMock()
        get_video_duration_ffprobe("video.mp4", "ffprobe", log_func=log)
        assert log.call_count >= 1

    @patch('tools.video_add_audio.subprocess.check_output')
    def test_logs_error(self, mock_check):
        mock_check.side_effect = Exception("fail")
        log = MagicMock()
        get_video_duration_ffprobe("video.mp4", "ffprobe", log_func=log)
        # Should log the failure
        log_messages = [str(c) for c in log.call_args_list]
        assert any("Failed" in m or "fail" in m for m in log_messages)


# ==================== get_video_codec_ffprobe ====================

class TestGetVideoCodecFfprobe:
    @patch('tools.video_add_audio.subprocess.check_output')
    def test_returns_codec_lowercase(self, mock_check):
        mock_check.return_value = "H264\n"
        result = get_video_codec_ffprobe("video.mp4", "ffprobe")
        assert result == "h264"

    @patch('tools.video_add_audio.subprocess.check_output')
    def test_returns_none_on_error(self, mock_check):
        mock_check.side_effect = Exception("ffprobe failed")
        result = get_video_codec_ffprobe("video.mp4", "ffprobe")
        assert result is None

    @patch('tools.video_add_audio.subprocess.check_output')
    def test_handles_hevc(self, mock_check):
        mock_check.return_value = "hevc\n"
        result = get_video_codec_ffprobe("video.mp4", "ffprobe")
        assert result == "hevc"


# ==================== add_audio_to_video ====================

class TestAddAudioToVideo:
    def test_returns_false_missing_video(self, fake_audio_file):
        log = MagicMock()
        with patch('tools.video_add_audio.subprocess.check_output'):
            result = add_audio_to_video(
                "", fake_audio_file, "out.mp4",
                ffmpeg_path="ffmpeg", ffprobe_path="ffprobe", log_func=log
            )
        assert result is False

    def test_returns_false_missing_audio(self, fake_video_file):
        log = MagicMock()
        with patch('tools.video_add_audio.subprocess.check_output'):
            result = add_audio_to_video(
                fake_video_file, "", "out.mp4",
                ffmpeg_path="ffmpeg", ffprobe_path="ffprobe", log_func=log
            )
        assert result is False

    def test_returns_false_when_ffmpeg_missing(self, fake_video_file, fake_audio_file):
        log = MagicMock()
        with patch('tools.video_add_audio.subprocess.check_output', side_effect=Exception("not found")):
            result = add_audio_to_video(
                fake_video_file, fake_audio_file, "out.mp4",
                ffmpeg_path="nonexistent", ffprobe_path="nonexistent", log_func=log
            )
        assert result is False

    @patch('tools.video_add_audio.run_ffmpeg')
    @patch('tools.video_add_audio.get_video_codec_ffprobe')
    @patch('tools.video_add_audio.get_video_duration_ffprobe')
    @patch('tools.video_add_audio.subprocess.check_output')
    def test_success_path(self, mock_check, mock_dur, mock_codec, mock_run, fake_video_file, fake_audio_file, tmp_path):
        mock_check.return_value = b"ffmpeg version"
        mock_dur.return_value = 10.0
        mock_codec.return_value = "h264"
        mock_run.return_value = (0, "", "")
        log = MagicMock()
        output = str(tmp_path / "output.mp4")

        result = add_audio_to_video(
            fake_video_file, fake_audio_file, output,
            ffmpeg_path="ffmpeg", ffprobe_path="ffprobe", log_func=log
        )
        assert result is True
        mock_run.assert_called_once()

    @patch('tools.video_add_audio.run_ffmpeg')
    @patch('tools.video_add_audio.get_video_codec_ffprobe')
    @patch('tools.video_add_audio.get_video_duration_ffprobe')
    @patch('tools.video_add_audio.subprocess.check_output')
    def test_returns_false_on_ffmpeg_error(self, mock_check, mock_dur, mock_codec, mock_run, fake_video_file, fake_audio_file, tmp_path):
        mock_check.return_value = b"ok"
        mock_dur.return_value = 10.0
        mock_codec.return_value = "h264"
        mock_run.return_value = (1, "", "encode error")
        log = MagicMock()
        output = str(tmp_path / "output.mp4")

        result = add_audio_to_video(
            fake_video_file, fake_audio_file, output,
            ffmpeg_path="ffmpeg", ffprobe_path="ffprobe", log_func=log
        )
        assert result is False

    @patch('tools.video_add_audio.run_ffmpeg')
    @patch('tools.video_add_audio.get_video_codec_ffprobe')
    @patch('tools.video_add_audio.get_video_duration_ffprobe')
    @patch('tools.video_add_audio.subprocess.check_output')
    def test_returns_false_when_duration_fails(self, mock_check, mock_dur, mock_codec, mock_run, fake_video_file, fake_audio_file):
        mock_check.return_value = b"ok"
        mock_dur.return_value = None  # duration failed
        log = MagicMock()

        result = add_audio_to_video(
            fake_video_file, fake_audio_file, "out.mp4",
            ffmpeg_path="ffmpeg", ffprobe_path="ffprobe", log_func=log
        )
        assert result is False
        mock_run.assert_not_called()

    @patch('tools.video_add_audio.run_ffmpeg')
    @patch('tools.video_add_audio.get_video_codec_ffprobe')
    @patch('tools.video_add_audio.get_video_duration_ffprobe')
    @patch('tools.video_add_audio.subprocess.check_output')
    def test_auto_generates_output_name(self, mock_check, mock_dur, mock_codec, mock_run, fake_video_file, fake_audio_file):
        mock_check.return_value = b"ok"
        mock_dur.return_value = 5.0
        mock_codec.return_value = "h264"
        mock_run.return_value = (0, "", "")
        log = MagicMock()

        result = add_audio_to_video(
            fake_video_file, fake_audio_file, None,
            ffmpeg_path="ffmpeg", ffprobe_path="ffprobe", log_func=log
        )
        assert result is True
        # Check that auto-generated output path was used
        cmd_args = mock_run.call_args[0][0]
        output_path = cmd_args[-1]
        assert "_with_audio" in output_path

    @patch('tools.video_add_audio.run_ffmpeg')
    @patch('tools.video_add_audio.get_video_codec_ffprobe')
    @patch('tools.video_add_audio.get_video_duration_ffprobe')
    @patch('tools.video_add_audio.subprocess.check_output')
    def test_unknown_codec_defaults_to_libx264(self, mock_check, mock_dur, mock_codec, mock_run, fake_video_file, fake_audio_file, tmp_path):
        mock_check.return_value = b"ok"
        mock_dur.return_value = 5.0
        mock_codec.return_value = "unknowncodec"
        mock_run.return_value = (0, "", "")
        log = MagicMock()
        output = str(tmp_path / "output.mp4")

        add_audio_to_video(
            fake_video_file, fake_audio_file, output,
            ffmpeg_path="ffmpeg", ffprobe_path="ffprobe", log_func=log
        )
        cmd_args = mock_run.call_args[0][0]
        assert "libx264" in cmd_args
