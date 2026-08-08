"""
Expanded tests for VIDEO_music_sync.py:
- Module metadata (VERSION, STATUS)
- SyncResult field defaults and asdict
- onset_envelope normalization
- _get_local_temp_dir path logic
- load_audio_from_any routing
- _positive_float edge cases
- apply_offset dtype preservation and large offset
"""
import os
import sys
import argparse
import pytest
import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock, patch

# Mock heavy deps before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'librosa', 'librosa.onset', 'librosa.feature', 'librosa.beat',
    'soundfile', 'scipy', 'scipy.signal', 'scipy.signal.windows',
    'pygame', 'moviepy', 'moviepy.editor',
    'moviepy.video', 'moviepy.video.io', 'moviepy.video.io.VideoFileClip',
    'moviepy.audio', 'moviepy.audio.io', 'moviepy.audio.io.AudioFileClip',
]:
    sys.modules.setdefault(mod_name, MagicMock())

from tools.VIDEO_music_sync import (
    SyncPoint,
    SyncResult,
    apply_offset,
    trim_or_pad_to_duration,
    _positive_float,
    _get_local_temp_dir,
    onset_envelope,
    load_audio_from_any,
)

# Patch librosa.onset.onset_strength for onset_envelope tests
import tools.VIDEO_music_sync as _mod


# ==================== Module metadata ====================

class TestModuleMetadata:
    def test_version_present(self):
        src = open(os.path.join(PROJECT_ROOT, 'tools', 'VIDEO_music_sync.py'), encoding='utf-8').read()
        assert 'VERSION::' in src

    def test_status_present(self):
        src = open(os.path.join(PROJECT_ROOT, 'tools', 'VIDEO_music_sync.py'), encoding='utf-8').read()
        assert 'STATUS:: working' in src or 'STATUS::working' in src


# ==================== SyncResult extras ====================

class TestSyncResultExtras:
    def test_notes_default_empty(self):
        sr = SyncResult(
            video_path="v.mp4", audio_path="a.wav", output_path="o.mp4",
            video_duration_s=10.0, target_audio_duration_s=12.0,
            final_offset_s=0.5, sync_points=[], offset_method="median",
            sync_quality="ok"
        )
        assert sr.notes == ""

    def test_notes_custom(self):
        sr = SyncResult(
            video_path="v.mp4", audio_path="a.wav", output_path="o.mp4",
            video_duration_s=10.0, target_audio_duration_s=12.0,
            final_offset_s=0.5, sync_points=[], offset_method="median",
            sync_quality="ok", notes="test note"
        )
        assert sr.notes == "test note"

    def test_asdict_has_all_fields(self):
        from dataclasses import asdict
        sr = SyncResult(
            video_path="v.mp4", audio_path="a.wav", output_path="",
            video_duration_s=60.0, target_audio_duration_s=62.0,
            final_offset_s=1.0, sync_points=[{"offset_s": 1.0}],
            offset_method="chroma_priority", sync_quality="excellent"
        )
        d = asdict(sr)
        assert set(d.keys()) == {
            'video_path', 'audio_path', 'output_path',
            'video_duration_s', 'target_audio_duration_s',
            'final_offset_s', 'sync_points', 'offset_method',
            'sync_quality', 'notes'
        }

    def test_sync_points_accepts_dicts(self):
        sr = SyncResult(
            video_path="v.mp4", audio_path="a.wav", output_path="o.mp4",
            video_duration_s=10.0, target_audio_duration_s=12.0,
            final_offset_s=0.5,
            sync_points=[{"offset_s": 0.5, "combined_score": 0.8}],
            offset_method="combined", sync_quality="ok"
        )
        assert sr.sync_points[0]['combined_score'] == 0.8


# ==================== onset_envelope ====================

class TestOnsetEnvelope:
    def test_normalized_output(self):
        # Mock librosa.onset.onset_strength to return a known array
        fake_env = np.array([0.0, 2.0, 4.0, 6.0, 8.0], dtype=np.float32)
        with patch.object(_mod.librosa.onset, 'onset_strength', return_value=fake_env):
            result = onset_envelope(np.zeros(1000), 22050, 512)
        assert result.max() <= 1.0 + 1e-6
        assert result.dtype == np.float32

    def test_zero_envelope_no_crash(self):
        fake_env = np.zeros(10, dtype=np.float32)
        with patch.object(_mod.librosa.onset, 'onset_strength', return_value=fake_env):
            result = onset_envelope(np.zeros(1000), 22050, 512)
        assert np.all(result == 0.0)

    def test_length_preserved(self):
        fake_env = np.ones(50, dtype=np.float32)
        with patch.object(_mod.librosa.onset, 'onset_strength', return_value=fake_env):
            result = onset_envelope(np.zeros(1000), 22050, 512)
        assert len(result) == 50


# ==================== _get_local_temp_dir ====================

class TestGetLocalTempDir:
    def test_creates_dir(self, tmp_path):
        ref_file = str(tmp_path / "video.mp4")
        # Create the reference file so dirname resolves
        open(ref_file, 'w').close()
        result = _get_local_temp_dir(ref_file)
        assert os.path.isdir(result)
        assert '.temp_video_sync' in result

    def test_returns_path_next_to_reference(self, tmp_path):
        ref_file = str(tmp_path / "subdir" / "video.mp4")
        os.makedirs(os.path.dirname(ref_file), exist_ok=True)
        open(ref_file, 'w').close()
        result = _get_local_temp_dir(ref_file)
        assert os.path.dirname(result) == str(tmp_path / "subdir")

    def test_idempotent(self, tmp_path):
        ref_file = str(tmp_path / "video.mp4")
        open(ref_file, 'w').close()
        r1 = _get_local_temp_dir(ref_file)
        r2 = _get_local_temp_dir(ref_file)
        assert r1 == r2


# ==================== apply_offset extras ====================

class TestApplyOffsetExtras:
    def test_preserves_float64_dtype(self):
        y = np.array([1.0, 2.0, 3.0], dtype=np.float64)
        result = apply_offset(y, 100, 1.0)
        assert result.dtype == np.float64

    def test_negative_offset_larger_than_array(self):
        y = np.array([1.0, 2.0], dtype=np.float32)
        result = apply_offset(y, 1, -10.0)
        assert len(result) == 0

    def test_large_positive_offset(self):
        y = np.array([1.0], dtype=np.float32)
        result = apply_offset(y, 1, 5.0)
        assert len(result) == 6
        assert result[-1] == 1.0
        assert np.all(result[:5] == 0.0)


# ==================== trim_or_pad_to_duration extras ====================

class TestTrimOrPadExtras:
    def test_zero_duration(self):
        y = np.ones(100, dtype=np.float32)
        result = trim_or_pad_to_duration(y, 100, 0.0)
        assert len(result) == 0

    def test_float64_preserved(self):
        y = np.ones(10, dtype=np.float64)
        result = trim_or_pad_to_duration(y, 10, 2.0)
        assert result.dtype == np.float64


# ==================== _positive_float extras ====================

class TestPositiveFloatExtras:
    def test_very_small_positive(self):
        assert _positive_float("0.001") == pytest.approx(0.001)

    def test_non_numeric_raises(self):
        with pytest.raises(ValueError):
            _positive_float("abc")

    def test_integer_string(self):
        assert _positive_float("5") == 5.0


# ==================== load_audio_from_any routing ====================

class TestLoadAudioFromAnyRouting:
    def test_video_extension_routes_to_video(self):
        with patch.object(_mod, 'load_audio_from_video', return_value=(np.zeros(10), 22050, 1.0)) as mock_v:
            with patch.object(_mod, 'load_audio_file') as mock_a:
                load_audio_from_any("test.mp4", 22050)
                mock_v.assert_called_once()
                mock_a.assert_not_called()

    def test_audio_extension_routes_to_audio(self):
        with patch.object(_mod, 'load_audio_from_video') as mock_v:
            with patch.object(_mod, 'load_audio_file', return_value=(np.zeros(10), 22050, 1.0)) as mock_a:
                load_audio_from_any("test.wav", 22050)
                mock_a.assert_called_once()
                mock_v.assert_not_called()

    def test_mkv_routes_to_video(self):
        with patch.object(_mod, 'load_audio_from_video', return_value=(np.zeros(10), 22050, 1.0)) as mock_v:
            load_audio_from_any("test.mkv", 22050)
            mock_v.assert_called_once()

    def test_flac_routes_to_audio(self):
        with patch.object(_mod, 'load_audio_file', return_value=(np.zeros(10), 22050, 1.0)) as mock_a:
            load_audio_from_any("test.flac", 22050)
            mock_a.assert_called_once()
