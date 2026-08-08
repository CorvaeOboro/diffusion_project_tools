"""
Tests for video_audio_batch_processor.py:
- apply_fade_to_chunks
- match_target_amplitude
- normalize_chunks
- concatenate_chunks
- extract_audio_to_wav
"""
import os
import sys
import subprocess
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from unittest.mock import MagicMock, patch, PropertyMock
import importlib

# ---- Mock pydub and soundfile before importing the module ----
mock_audio_segment = MagicMock()
mock_silence = MagicMock()
mock_effects = MagicMock()
mock_pydub = MagicMock()
mock_pydub.AudioSegment = mock_audio_segment
mock_pydub.silence = mock_silence
mock_pydub.effects = mock_effects

sys.modules.setdefault('pydub', mock_pydub)
sys.modules.setdefault('pydub.silence', mock_silence)
sys.modules.setdefault('pydub.effects', mock_effects)
sys.modules.setdefault('soundfile', MagicMock())
sys.modules.setdefault('tqdm', MagicMock())

# Patch tqdm to be a passthrough so iteration works
import tqdm as _tqdm_mod
_tqdm_mod.tqdm = lambda x, **kw: x

# Now import the module
from tools.video_audio_batch_processor import (
    apply_fade_to_chunks,
    match_target_amplitude,
    normalize_chunks,
    concatenate_chunks,
    DEFAULT_SILENCE_THRESH,
)


# ---- Helper: create mock AudioSegment-like objects ----

class FakeChunk:
    """Lightweight mock that mimics AudioSegment for fade/amplitude testing."""
    def __init__(self, duration_ms=500, dBFS=-20.0):
        self._duration_ms = duration_ms
        self._dBFS = dBFS

    def __len__(self):
        return self._duration_ms

    @property
    def dBFS(self):
        return self._dBFS

    def fade_in(self, ms):
        return FakeChunk(self._duration_ms, self._dBFS)

    def fade_out(self, ms):
        return FakeChunk(self._duration_ms, self._dBFS)

    def apply_gain(self, gain_db):
        return FakeChunk(self._duration_ms, self._dBFS + gain_db)

    def __add__(self, other):
        if isinstance(other, FakeChunk):
            return FakeChunk(self._duration_ms + other._duration_ms, self._dBFS)
        return self

    def __iadd__(self, other):
        return self.__add__(other)


# ==================== apply_fade_to_chunks ====================

class TestApplyFadeToChunks:
    def test_returns_same_count(self):
        chunks = [FakeChunk(500), FakeChunk(500)]
        result = apply_fade_to_chunks(chunks, 10)
        assert len(result) == 2

    def test_zero_fade_returns_original(self):
        chunks = [FakeChunk(500)]
        result = apply_fade_to_chunks(chunks, 0)
        assert len(result) == 1

    def test_negative_fade_returns_original(self):
        chunks = [FakeChunk(500)]
        result = apply_fade_to_chunks(chunks, -10)
        assert len(result) == 1

    def test_empty_chunks(self):
        result = apply_fade_to_chunks([], 10)
        assert result == []

    def test_fade_larger_than_half_duration(self):
        chunk = FakeChunk(100)
        result = apply_fade_to_chunks([chunk], 200)
        assert len(result) == 1


# ==================== match_target_amplitude ====================

class TestMatchTargetAmplitude:
    def test_normalizes_to_target(self):
        chunk = FakeChunk(500, dBFS=-30.0)
        target = -20.0
        result = match_target_amplitude(chunk, target)
        assert abs(result.dBFS - target) < 0.01

    def test_quiet_chunk_boosted(self):
        chunk = FakeChunk(500, dBFS=-40.0)
        result = match_target_amplitude(chunk, -20.0)
        assert result.dBFS > chunk.dBFS

    def test_loud_chunk_reduced(self):
        chunk = FakeChunk(500, dBFS=-10.0)
        result = match_target_amplitude(chunk, -20.0)
        assert result.dBFS < chunk.dBFS

    def test_already_at_target(self):
        chunk = FakeChunk(500, dBFS=-20.0)
        result = match_target_amplitude(chunk, -20.0)
        assert abs(result.dBFS - (-20.0)) < 0.01


# ==================== normalize_chunks ====================

class TestNormalizeChunks:
    def test_all_chunks_similar_loudness(self):
        chunks = [FakeChunk(500, dBFS=-30.0), FakeChunk(500, dBFS=-10.0)]
        result = normalize_chunks(chunks)
        dBFS_vals = [c.dBFS for c in result]
        spread = max(dBFS_vals) - min(dBFS_vals)
        assert spread < 1.0

    def test_single_chunk(self):
        chunks = [FakeChunk(500, dBFS=-25.0)]
        result = normalize_chunks(chunks)
        assert len(result) == 1

    def test_empty_chunks(self):
        result = normalize_chunks([])
        assert result == []


# ==================== concatenate_chunks ====================

class TestConcatenateChunks:
    def test_single_chunk_no_trailing_gap(self):
        # Mock AudioSegment.silent and AudioSegment.empty
        from tools import video_audio_batch_processor as mod
        mock_gap = FakeChunk(100)
        mock_empty = FakeChunk(0)
        with patch.object(mod, 'AudioSegment') as mock_as:
            mock_as.silent.return_value = mock_gap
            mock_as.empty.return_value = mock_empty
            c1 = FakeChunk(500)
            result = concatenate_chunks([c1], 100)
            # Should have called AudioSegment.silent and AudioSegment.empty
            mock_as.silent.assert_called_once_with(duration=100)
            mock_as.empty.assert_called_once()

    def test_empty_chunks(self):
        from tools import video_audio_batch_processor as mod
        mock_empty = FakeChunk(0)
        with patch.object(mod, 'AudioSegment') as mock_as:
            mock_as.empty.return_value = mock_empty
            mock_as.silent.return_value = FakeChunk(100)
            result = concatenate_chunks([], 100)
            assert len(result) == 0


# ==================== extract_audio_to_wav ====================

class TestExtractAudioToWav:
    @patch('tools.video_audio_batch_processor.subprocess.run')
    def test_calls_ffmpeg_with_correct_args(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        from tools.video_audio_batch_processor import extract_audio_to_wav
        extract_audio_to_wav("input.mp4", "output.wav")
        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        assert "input.mp4" in cmd
        assert "output.wav" in cmd
        assert "-vn" in cmd

    @patch('tools.video_audio_batch_processor.subprocess.run')
    def test_raises_on_ffmpeg_failure(self, mock_run):
        mock_run.side_effect = subprocess.CalledProcessError(1, "ffmpeg")
        from tools.video_audio_batch_processor import extract_audio_to_wav
        with pytest.raises(subprocess.CalledProcessError):
            extract_audio_to_wav("bad.mp4", "out.wav")
