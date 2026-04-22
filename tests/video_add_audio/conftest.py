"""
Shared pytest fixtures for video_add_audio tests.
"""
import os
import sys
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


@pytest.fixture
def tmp_dir(tmp_path):
    """Provides a clean temporary directory that is auto-cleaned by pytest."""
    return tmp_path


@pytest.fixture
def fake_video_file(tmp_path):
    """Creates a fake video file and returns its path."""
    path = tmp_path / "input.mp4"
    path.write_bytes(b"fake video content")
    return str(path)


@pytest.fixture
def fake_audio_file(tmp_path):
    """Creates a fake audio file and returns its path."""
    path = tmp_path / "audio.wav"
    path.write_bytes(b"fake audio content")
    return str(path)


@pytest.fixture
def fake_ffmpeg_dir(tmp_path):
    """Creates fake ffmpeg.exe and ffprobe.exe files, returns ffmpeg path."""
    ffmpeg = tmp_path / "ffmpeg.exe"
    ffprobe = tmp_path / "ffprobe.exe"
    ffmpeg.write_bytes(b"fake")
    ffprobe.write_bytes(b"fake")
    return str(ffmpeg)
