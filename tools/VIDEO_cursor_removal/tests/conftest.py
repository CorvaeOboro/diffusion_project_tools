"""
Shared pytest fixtures for VIDEO_cursor_removal tests.
"""
import os
import sys
from types import SimpleNamespace
import pytest

# Add the tool directory to sys.path so direct imports work
TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if TOOL_DIR not in sys.path:
    sys.path.insert(0, TOOL_DIR)

@pytest.fixture
def tmp_dir(tmp_path):
    """Provides a clean temporary directory that is auto-cleaned by pytest."""
    return tmp_path

import numpy as np
import cv2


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


#region SYNTHMEDIA
# Synthetic "screen recording": a static textured background with a cursor sprite that
# moves along a known path, plus a run of frames where the cursor is hidden. Written
# losslessly (FFV1) so every test can assert exact pixel positions and colors.
SYNTHETIC_FRAME_WIDTH = 160
SYNTHETIC_FRAME_HEIGHT = 120
SYNTHETIC_FRAME_COUNT = 24
SYNTHETIC_FPS = 12.0
SYNTHETIC_CURSOR_SIZE = 20
SYNTHETIC_HIDDEN_CURSOR_FRAMES = frozenset(range(8, 12))


def make_synthetic_background(seed: int = 7) -> np.ndarray:
    """Smooth gradient plus blurred noise, so inpainting has real texture to reconstruct."""
    random_generator = np.random.default_rng(seed)
    gradient_x = np.linspace(70, 170, SYNTHETIC_FRAME_WIDTH, dtype=np.float32)[None, :, None]
    gradient_y = np.linspace(-20, 20, SYNTHETIC_FRAME_HEIGHT, dtype=np.float32)[:, None, None]
    noise_layer = random_generator.normal(0, 25, (SYNTHETIC_FRAME_HEIGHT, SYNTHETIC_FRAME_WIDTH, 3)).astype(np.float32)
    noise_layer = cv2.GaussianBlur(noise_layer, (5, 5), 0)
    background_image = gradient_x + gradient_y + noise_layer + np.array([0, 10, -10], dtype=np.float32)
    return np.clip(background_image, 0, 255).astype(np.uint8)


def make_cursor_sprite() -> np.ndarray:
    """A white arrow with a black outline on a solid dark backdrop (the 'cursor box')."""
    cursor_sprite = np.full((SYNTHETIC_CURSOR_SIZE, SYNTHETIC_CURSOR_SIZE, 3), 25, dtype=np.uint8)
    arrow_points = np.array([(2, 2), (2, 17), (6, 13), (9, 18), (12, 17), (9, 12), (15, 12)], dtype=np.int32)
    cv2.fillPoly(cursor_sprite, [arrow_points], (255, 255, 255))
    cv2.polylines(cursor_sprite, [arrow_points], True, (0, 0, 0), 1)
    return cursor_sprite


def synthetic_cursor_position(frame_index: int):
    """Top-left (x, y) of the cursor on a frame, or None while the cursor is hidden."""
    if frame_index in SYNTHETIC_HIDDEN_CURSOR_FRAMES:
        return None
    return 10 + 5 * frame_index, 30 + 2 * frame_index


def paste_cursor(frame_bgr: np.ndarray, cursor_sprite: np.ndarray, cursor_x: int, cursor_y: int) -> np.ndarray:
    composed_frame = frame_bgr.copy()
    composed_frame[cursor_y:cursor_y + cursor_sprite.shape[0], cursor_x:cursor_x + cursor_sprite.shape[1]] = cursor_sprite
    return composed_frame


def write_lossless_video(video_path: str, frames, fps: float = SYNTHETIC_FPS):
    frame_height, frame_width = frames[0].shape[:2]
    is_color = frames[0].ndim == 3
    video_writer = cv2.VideoWriter(video_path, cv2.VideoWriter_fourcc(*"FFV1"), fps, (frame_width, frame_height), isColor=is_color)
    assert video_writer.isOpened(), "FFV1 writer unavailable"
    for frame in frames:
        video_writer.write(frame)
    video_writer.release()


@pytest.fixture
def synthetic_project(tmp_path):
    """
    A fresh project folder per test: <tmp>/screen.avi plus <tmp>/cursor/ holding three
    cursor samples, which is the layout open_video() auto-loads as the dataset.
    """
    background_image = make_synthetic_background()
    cursor_sprite = make_cursor_sprite()
    cursor_positions = {frame_index: synthetic_cursor_position(frame_index) for frame_index in range(SYNTHETIC_FRAME_COUNT)}
    video_frames = [background_image if position is None else paste_cursor(background_image, cursor_sprite, *position)
                    for position in cursor_positions.values()]
    video_path = tmp_path / "screen.avi"
    write_lossless_video(str(video_path), video_frames)
    samples_folder = tmp_path / "cursor"
    samples_folder.mkdir()
    for sample_number, sample_frame_index in enumerate((0, 5, 20)):
        sample_x, sample_y = cursor_positions[sample_frame_index]
        sample_crop = video_frames[sample_frame_index][sample_y:sample_y + SYNTHETIC_CURSOR_SIZE, sample_x:sample_x + SYNTHETIC_CURSOR_SIZE]
        cv2.imwrite(str(samples_folder / f"sample_{sample_number}.png"), sample_crop)
    return SimpleNamespace(
        root_folder=tmp_path,
        video_path=str(video_path),
        samples_folder=str(samples_folder),
        cache_folder=tmp_path / "cursor_cache" / "screen",
        background_image=background_image,
        cursor_sprite=cursor_sprite,
        cursor_positions=cursor_positions,
        video_frames=video_frames,
        cursor_frame_indices={index for index, position in cursor_positions.items() if position is not None},
    )

#endregion

