"""
Shared pytest fixtures for SD_PROJECT_TOOLS tests.
"""
import os
import sys
import pytest
import numpy as np
import cv2
import tempfile
import shutil

# Ensure the project root is on sys.path so `from tools.X import Y` works
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


@pytest.fixture
def tmp_dir(tmp_path):
    """Provides a clean temporary directory that is auto-cleaned by pytest."""
    return tmp_path


@pytest.fixture
def sample_bgr_frame():
    """A small 100x200 BGR frame with a known pattern."""
    frame = np.zeros((100, 200, 3), dtype=np.uint8)
    # White rectangle at (50,25)-(100,75) for detection testing
    frame[25:75, 50:100] = (255, 255, 255)
    return frame


@pytest.fixture
def sample_gray_frame(sample_bgr_frame):
    """Grayscale version of sample_bgr_frame."""
    return cv2.cvtColor(sample_bgr_frame, cv2.COLOR_BGR2GRAY)


@pytest.fixture
def sample_template():
    """A small 50x50 white grayscale template that matches the rectangle in sample_bgr_frame."""
    return np.full((50, 50), 255, dtype=np.uint8)


@pytest.fixture
def sample_png(tmp_path):
    """Creates a tiny 10x10 PNG file on disk and returns its path."""
    path = os.path.join(str(tmp_path), "sample.png")
    img = np.zeros((10, 10, 3), dtype=np.uint8)
    img[3:7, 3:7] = (128, 128, 128)
    cv2.imwrite(path, img)
    return path


@pytest.fixture
def sample_video(tmp_path):
    """Creates a tiny 5-frame 32x32 video file on disk and returns its path."""
    path = os.path.join(str(tmp_path), "sample.mp4")
    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    writer = cv2.VideoWriter(path, fourcc, 10.0, (32, 32))
    for i in range(5):
        frame = np.full((32, 32, 3), i * 50, dtype=np.uint8)
        writer.write(frame)
    writer.release()
    return path
