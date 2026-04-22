"""
Tests for VIDEO_music_sync.py:
- SyncPoint and SyncResult dataclasses
- apply_offset logic
- trim_or_pad_to_duration logic
- _positive_float argument parser helper
"""
import os
import sys
import argparse
import pytest
import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock

# Mock heavy deps before import
for mod_name in [
    'PyQt5', 'PyQt5.QtWidgets', 'PyQt5.QtCore', 'PyQt5.QtGui',
    'librosa', 'librosa.onset', 'librosa.feature',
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
)


# ==================== SyncPoint dataclass ====================

class TestSyncPoint:
    def test_creation(self):
        sp = SyncPoint(segment_start_s=0.0, offset_s=1.5, correlation=0.95, confidence='high')
        assert sp.segment_start_s == 0.0
        assert sp.offset_s == 1.5
        assert sp.correlation == 0.95
        assert sp.confidence == 'high'

    def test_asdict(self):
        from dataclasses import asdict
        sp = SyncPoint(segment_start_s=0.0, offset_s=1.0, correlation=0.8, confidence='medium')
        d = asdict(sp)
        assert d['offset_s'] == 1.0
        assert d['confidence'] == 'medium'


# ==================== SyncResult dataclass ====================

class TestSyncResult:
    def test_creation(self):
        sr = SyncResult(
            video_path="v.mp4",
            audio_path="a.wav",
            output_path="o.mp4",
            video_duration_s=60.0,
            target_audio_duration_s=62.0,
            final_offset_s=0.5,
            sync_points=[],
            offset_method="median",
            sync_quality="excellent"
        )
        assert sr.final_offset_s == 0.5
        assert sr.sync_quality == "excellent"
        assert sr.notes == ""  # default
        assert sr.video_duration_s == 60.0
        assert sr.offset_method == "median"


# ==================== apply_offset ====================

class TestApplyOffset:
    def test_zero_offset(self):
        y = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        result = apply_offset(y, 100, 0.0)
        np.testing.assert_array_equal(result, y)

    def test_positive_offset_pads(self):
        y = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        sr = 1  # 1 sample per second
        result = apply_offset(y, sr, 2.0)
        # Should prepend 2 zeros
        assert len(result) == 5
        assert result[0] == 0.0
        assert result[1] == 0.0
        assert result[2] == 1.0

    def test_negative_offset_trims(self):
        y = np.array([1.0, 2.0, 3.0, 4.0, 5.0], dtype=np.float32)
        sr = 1
        result = apply_offset(y, sr, -2.0)
        assert len(result) == 3
        assert result[0] == 3.0

    def test_tiny_offset_no_change(self):
        y = np.array([1.0, 2.0], dtype=np.float32)
        result = apply_offset(y, 44100, 1e-8)
        np.testing.assert_array_equal(result, y)


# ==================== trim_or_pad_to_duration ====================

class TestTrimOrPadToDuration:
    def test_exact_length(self):
        y = np.ones(100, dtype=np.float32)
        result = trim_or_pad_to_duration(y, 100, 1.0)
        assert len(result) == 100

    def test_trim_longer(self):
        y = np.ones(200, dtype=np.float32)
        result = trim_or_pad_to_duration(y, 100, 1.0)
        assert len(result) == 100

    def test_pad_shorter(self):
        y = np.ones(50, dtype=np.float32)
        result = trim_or_pad_to_duration(y, 100, 1.0)
        assert len(result) == 100
        assert result[49] == 1.0
        assert result[50] == 0.0  # padded

    def test_preserves_dtype(self):
        y = np.ones(10, dtype=np.float32)
        result = trim_or_pad_to_duration(y, 100, 1.0)
        assert result.dtype == np.float32


# ==================== _positive_float ====================

class TestPositiveFloat:
    def test_valid_positive(self):
        assert _positive_float("3.5") == 3.5

    def test_zero_raises(self):
        with pytest.raises(argparse.ArgumentTypeError):
            _positive_float("0")

    def test_negative_raises(self):
        with pytest.raises(argparse.ArgumentTypeError):
            _positive_float("-1.5")

    def test_large_value(self):
        assert _positive_float("100.0") == 100.0
