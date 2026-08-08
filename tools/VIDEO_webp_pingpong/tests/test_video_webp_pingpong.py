"""
Tests for video_webp_pingpong.py:
- PingPong frame logic (extracted)
- Output path logic (extracted)
"""
import os
import sys
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


# ---- Extracted pure logic for testing ----

def build_pingpong_frames(frames):
    """Extracted from PingPongWorker.convert_to_pingpong - frame sequencing."""
    if len(frames) < 2:
        return frames
    return frames + frames[-2::-1]


def build_pingpong_durations(durations):
    """Extracted from PingPongWorker.convert_to_pingpong - duration sequencing."""
    if len(durations) < 2:
        return durations
    return durations + durations[-2::-1]


def compute_output_path(file_path, save_to_subfolder=False):
    """Extracted from PingPongWorker.convert_to_pingpong - output path logic."""
    base, ext = os.path.splitext(file_path)
    base_name = os.path.basename(base)
    directory = os.path.dirname(file_path)
    if save_to_subfolder:
        out_dir = os.path.join(directory, "pingpong")
        return os.path.join(out_dir, base_name + "_pingpong" + ext)
    else:
        return base + "_pingpong" + ext


def unify_durations(durations, overall_fps=None, overall_duration=None):
    """Extracted from PingPongWorker.convert_to_pingpong - duration unification."""
    if all(abs(d - durations[0]) < 1e-9 for d in durations):
        if overall_fps:
            return [1.0 / overall_fps] * len(durations)
        elif overall_duration and isinstance(overall_duration, (int, float)):
            return [overall_duration] * len(durations)
    return durations


# ==================== build_pingpong_frames ====================

class TestBuildPingpongFrames:
    def test_single_frame(self):
        assert build_pingpong_frames([1]) == [1]

    def test_two_frames(self):
        result = build_pingpong_frames([1, 2])
        assert result == [1, 2, 1]

    def test_three_frames(self):
        result = build_pingpong_frames([1, 2, 3])
        assert result == [1, 2, 3, 2, 1]

    def test_four_frames(self):
        result = build_pingpong_frames([1, 2, 3, 4])
        assert result == [1, 2, 3, 4, 3, 2, 1]

    def test_preserves_order(self):
        result = build_pingpong_frames(['a', 'b', 'c', 'd'])
        assert result == ['a', 'b', 'c', 'd', 'c', 'b', 'a']


# ==================== build_pingpong_durations ====================

class TestBuildPingpongDurations:
    def test_two_durations(self):
        result = build_pingpong_durations([0.1, 0.2])
        assert result == [0.1, 0.2, 0.1]

    def test_three_durations(self):
        result = build_pingpong_durations([0.1, 0.2, 0.3])
        assert result == [0.1, 0.2, 0.3, 0.2, 0.1]


# ==================== compute_output_path ====================

class TestComputeOutputPath:
    def test_same_directory(self):
        result = compute_output_path("/videos/clip.webp")
        assert result == "/videos/clip_pingpong.webp"

    def test_subfolder(self):
        result = compute_output_path("/videos/clip.webp", save_to_subfolder=True)
        expected = os.path.join("/videos", "pingpong", "clip_pingpong.webp")
        assert result == expected

    def test_preserves_extension(self):
        result = compute_output_path("/foo/bar.webp")
        assert result.endswith(".webp")


# ==================== unify_durations ====================

class TestUnifyDurations:
    def test_uniform_with_fps(self):
        result = unify_durations([0.1, 0.1, 0.1], overall_fps=10)
        assert all(abs(d - 0.1) < 1e-9 for d in result)

    def test_uniform_with_overall_duration(self):
        result = unify_durations([0.1, 0.1], overall_duration=0.05)
        assert all(d == 0.05 for d in result)

    def test_non_uniform_unchanged(self):
        durations = [0.1, 0.2, 0.3]
        result = unify_durations(durations, overall_fps=10)
        assert result == [0.1, 0.2, 0.3]

    def test_no_fps_no_duration_unchanged(self):
        durations = [0.1, 0.1, 0.1]
        result = unify_durations(durations)
        assert result == [0.1, 0.1, 0.1]
