"""
Shared pytest fixtures for video_clip_marker tests.
"""
import os
import sys
import json
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


@pytest.fixture
def tmp_dir(tmp_path):
    """Provides a clean temporary directory that is auto-cleaned by pytest."""
    return tmp_path


@pytest.fixture
def marker_json_file(tmp_path):
    """Creates a sample marker JSON file and returns (json_path, marker_data)."""
    data = {"markers": [10, 50, 120]}
    json_path = tmp_path / "testvideo_marker.json"
    with open(str(json_path), 'w') as f:
        json.dump(data, f)
    return str(json_path), data


@pytest.fixture
def fake_video_path(tmp_path):
    """Returns a path to a fake video file (no actual video content)."""
    path = tmp_path / "testvideo.mp4"
    path.write_bytes(b"fake video")
    return str(path)
