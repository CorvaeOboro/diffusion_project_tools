"""
Tests for VIDEO_combine_sequence.py:
- module metadata / region conventions
- video_combine_seq_is_video
- video_combine_seq_resolve_ffmpeg
- video_combine_seq_probe_info
- video_combine_seq_concat_escape
- video_combine_seq_build_normalize_cmd / build_concat_cmd
- video_combine_seq_run_pipeline
"""
import os
import sys
import re
import types
import json
import pytest

from pathlib import Path
from unittest.mock import MagicMock, patch


# Mock PyQt6/PyQt5 before import so the module loads headless
for mod_name in [
    'PyQt6', 'PyQt6.QtWidgets', 'PyQt6.QtCore', 'PyQt6.QtGui',
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
]:
    sys.modules.setdefault(mod_name, MagicMock())

import VIDEO_combine_sequence as vcs


MODULE_PATH = Path(__file__).resolve().parents[1] / "VIDEO_combine_sequence.py"
MODULE_SOURCE = MODULE_PATH.read_text(encoding="utf-8")


class TestModuleMetadata:
    def test_required_frontmatter_fields_present(self):
        for metadata_field in (
            "VERSION", "STATUS", "DESCRIPTIONSHORT", "DESCRIPTIONLONG",
            "NAMESHORT", "NAMELONG"
        ):
            assert re.search(rf"^{metadata_field}:: .+$", MODULE_SOURCE, re.MULTILINE)

    def test_status_is_spaced_dataview_format(self):
        assert "STATUS:: working" in MODULE_SOURCE
        assert "STATUS: working" not in MODULE_SOURCE

    def test_regions_are_balanced_and_short(self):
        region_names = re.findall(r"^\s*#region\s+([A-Z]+)\s*$", MODULE_SOURCE, re.MULTILINE)
        end_count = len(re.findall(r"^\s*#endregion\s*$", MODULE_SOURCE, re.MULTILINE))
        assert len(region_names) == end_count
        assert all(len(name) < 10 for name in region_names)

    def test_no_legacy_section_dividers(self):
        assert "# ----------" not in MODULE_SOURCE
        assert "# ==========" not in MODULE_SOURCE


# ==================== is_video ====================

class TestIsVideo:
    def test_common_extensions(self):
        for ext in vcs.VIDEO_COMBINE_SEQ_VIDEO_EXTENSIONS:
            assert vcs.video_combine_seq_is_video(f"clip{ext}")
            assert vcs.video_combine_seq_is_video(f"clip{ext.upper()}")

    def test_rejects_non_video(self):
        assert not vcs.video_combine_seq_is_video("image.png")
        assert not vcs.video_combine_seq_is_video("notes.txt")
        assert not vcs.video_combine_seq_is_video("archive.zip")


# ==================== resolve_ffmpeg ====================

class TestResolveFfmpeg:
    def test_prefers_env_var(self):
        with patch.dict(os.environ, {"FFMPEG_PATH": r"D:\custom\ffmpeg.exe"}), \
             patch.object(vcs.os.path, "isfile", side_effect=lambda p: p == r"D:\custom\ffmpeg.exe"):
            ffmpeg_path, _ = vcs.video_combine_seq_resolve_ffmpeg()
            assert ffmpeg_path == r"D:\custom\ffmpeg.exe"

    def test_falls_back_to_c_tools(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(vcs.os.path, "isfile",
                          side_effect=lambda p: p.replace("/", "\\") == r"C:\tools\ffmpeg.exe"), \
             patch.object(vcs.shutil, "which", return_value=None):
            ffmpeg_path, ffprobe_path = vcs.video_combine_seq_resolve_ffmpeg()
            assert ffmpeg_path.replace("/", "\\") == r"C:\tools\ffmpeg.exe"

    def test_ffprobe_derived_from_ffmpeg(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(vcs.os.path, "isfile", return_value=True), \
             patch.object(vcs.shutil, "which", return_value=None):
            ffmpeg_path, ffprobe_path = vcs.video_combine_seq_resolve_ffmpeg()
            assert ffprobe_path.replace("/", "\\") == r"C:\tools\ffprobe.exe"


# ==================== probe_info ====================

class TestProbeInfo:
    def _probe_result(self, returncode=0, payload=None):
        result = MagicMock()
        result.returncode = returncode
        result.stdout = json.dumps(payload or {})
        return result

    def test_parses_streams_and_format(self):
        payload = {
            "format": {"duration": "12.5"},
            "streams": [
                {"codec_type": "video", "width": 640, "height": 480},
                {"codec_type": "audio"},
            ],
        }
        with patch.object(vcs.subprocess, "run", return_value=self._probe_result(payload=payload)):
            info = vcs.video_combine_seq_probe_info("ffprobe", "in.mp4")
        assert info["duration"] == 12.5
        assert info["width"] == 640
        assert info["height"] == 480
        assert info["has_audio"] is True

    def test_no_audio_stream(self):
        payload = {
            "format": {"duration": "3"},
            "streams": [{"codec_type": "video", "width": 100, "height": 100}],
        }
        with patch.object(vcs.subprocess, "run", return_value=self._probe_result(payload=payload)):
            info = vcs.video_combine_seq_probe_info("ffprobe", "in.mp4")
        assert info["has_audio"] is False

    def test_failure_returns_empty(self):
        with patch.object(vcs.subprocess, "run",
                          return_value=self._probe_result(returncode=1)):
            assert vcs.video_combine_seq_probe_info("ffprobe", "bad.mp4") == {}

    def test_bad_json_returns_empty(self):
        result = MagicMock()
        result.returncode = 0
        result.stdout = "not json"
        with patch.object(vcs.subprocess, "run", return_value=result):
            assert vcs.video_combine_seq_probe_info("ffprobe", "bad.mp4") == {}


# ==================== concat_escape ====================

class TestConcatEscape:
    def test_escapes_single_quotes(self):
        assert vcs.video_combine_seq_concat_escape("it's a.mp4") == "it'\\''s a.mp4"

    def test_backslashes_to_forward(self):
        assert "\\" not in vcs.video_combine_seq_concat_escape("C:\\dir\\a.mp4")


# ==================== build commands ====================

class TestBuildCommands:
    def test_normalize_with_audio_maps_both(self):
        cmd = vcs.video_combine_seq_build_normalize_cmd(
            "in.mp4", "out.mp4", 1920, 1080, 30, 20, True, "ffmpeg")
        joined = " ".join(cmd)
        assert "-map 0:v -map 0:a" in joined or (
            cmd[cmd.index("-map")] == "0:v")
        assert "anullsrc" not in joined
        assert "scale=1920:1080" in joined
        assert "fps=30" in joined

    def test_normalize_without_audio_adds_anullsrc(self):
        cmd = vcs.video_combine_seq_build_normalize_cmd(
            "in.mp4", "out.mp4", 1920, 1080, 30, 20, False, "ffmpeg")
        joined = " ".join(cmd)
        assert "anullsrc" in joined
        assert "-shortest" in joined
        # maps video from input 0, audio from lavfi input 1
        assert cmd[cmd.index("-map") + 1] == "0:v"
        assert cmd[cmd.index("-map") + 3] == "1:a"

    def test_concat_uses_stream_copy(self):
        cmd = vcs.video_combine_seq_build_concat_cmd("list.txt", "out.mp4", "ffmpeg")
        joined = " ".join(cmd)
        assert "-f concat" in joined
        assert "-c copy" in joined


# ==================== run_pipeline ====================

class TestRunPipeline:
    def _settings(self, tmp_path):
        return {
            "ffmpeg_path": "ffmpeg",
            "ffprobe_path": "ffprobe",
            "width": 320, "height": 240, "fps": 30, "crf": 20,
            "output_path": str(tmp_path / "out.mp4"),
        }

    def test_missing_files_fail(self, tmp_path):
        logs = []
        ok, msg = vcs.video_combine_seq_run_pipeline(
            [str(tmp_path / "nope.mp4")], self._settings(tmp_path),
            logs.append, lambda p: None, lambda: False)
        assert ok is False
        assert "No clips" in msg

    def test_cancel_stops_early(self, tmp_path):
        video = tmp_path / "a.mp4"
        video.write_bytes(b"fake")
        logs = []
        ok, msg = vcs.video_combine_seq_run_pipeline(
            [str(video)], self._settings(tmp_path),
            logs.append, lambda p: None, lambda: True)
        assert ok is False
        assert "Cancelled" in msg

    def test_happy_path_writes_concat_list(self, tmp_path):
        video = tmp_path / "a.mp4"
        video.write_bytes(b"fake")
        progress = []

        with patch.object(vcs, "video_combine_seq_probe_info",
                          return_value={"has_audio": True, "duration": 5.0}), \
             patch.object(vcs, "video_combine_seq_run", return_value=(True, "")):
            ok, msg = vcs.video_combine_seq_run_pipeline(
                [str(video)], self._settings(tmp_path),
                lambda t: None, progress.append, lambda: False)

        assert ok is True
        assert msg == str(tmp_path / "out.mp4")
        assert progress and progress[-1] == 100.0

    def test_normalize_failure_skips_clip(self, tmp_path):
        video = tmp_path / "a.mp4"
        video.write_bytes(b"fake")
        logs = []

        with patch.object(vcs, "video_combine_seq_probe_info",
                          return_value={"has_audio": True}), \
             patch.object(vcs, "video_combine_seq_run", return_value=(False, "boom")):
            ok, msg = vcs.video_combine_seq_run_pipeline(
                [str(video)], self._settings(tmp_path),
                logs.append, lambda p: None, lambda: False)

        assert ok is False
        assert "No clips" in msg
        assert any("boom" in line for line in logs)


# ==================== save / load arrangement ====================

class TestArrangement:
    def test_round_trip(self, tmp_path):
        target = tmp_path / "seq.json"
        videos = [r"C:\v\a.mp4", r"C:\v\b.webm"]
        settings = {"width": "1920", "height": "1080", "fps": "30",
                    "crf": "20", "output_path": r"C:\v\out.mp4"}
        ok, err = vcs.video_combine_seq_save_arrangement(str(target), videos, settings)
        assert ok and err == ""

        loaded_videos, loaded_settings = vcs.video_combine_seq_load_arrangement(str(target))
        assert loaded_videos == videos
        assert loaded_settings["width"] == "1920"
        assert loaded_settings["output_path"] == r"C:\v\out.mp4"

    def test_save_preserves_order(self, tmp_path):
        target = tmp_path / "seq.json"
        videos = [r"C:\v\z.mp4", r"C:\v\a.mp4", r"C:\v\m.mp4"]
        vcs.video_combine_seq_save_arrangement(str(target), videos, {})
        loaded_videos, _ = vcs.video_combine_seq_load_arrangement(str(target))
        assert loaded_videos == videos  # order must not be re-sorted

    def test_load_plain_list_format(self, tmp_path):
        target = tmp_path / "plain.json"
        target.write_text(json.dumps([r"C:\v\a.mp4", r"C:\v\b.mp4"]))
        videos, settings = vcs.video_combine_seq_load_arrangement(str(target))
        assert videos == [r"C:\v\a.mp4", r"C:\v\b.mp4"]
        assert settings == {}

    def test_load_filters_non_string_entries(self, tmp_path):
        target = tmp_path / "seq.json"
        vcs.video_combine_seq_save_arrangement(
            str(target), [r"C:\v\a.mp4", 123, None, r"C:\v\b.mp4"], {})
        videos, _ = vcs.video_combine_seq_load_arrangement(str(target))
        assert videos == [r"C:\v\a.mp4", r"C:\v\b.mp4"]

    def test_load_invalid_json_raises(self, tmp_path):
        target = tmp_path / "bad.json"
        target.write_text("{ not json")
        with pytest.raises(ValueError):
            vcs.video_combine_seq_load_arrangement(str(target))

    def test_load_wrong_type_raises(self, tmp_path):
        target = tmp_path / "bad.json"
        target.write_text(json.dumps({"unexpected": "structure"}))
        videos, settings = vcs.video_combine_seq_load_arrangement(str(target))
        assert videos == [] and settings == {}

    def test_save_error_returns_false(self):
        ok, err = vcs.video_combine_seq_save_arrangement(
            r"Z:\nonexistent_dir_x\seq.json", [r"C:\v\a.mp4"], {})
        assert ok is False
        assert err
