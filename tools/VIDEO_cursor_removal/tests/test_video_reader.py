"""
Tests for VideoReader class.
"""
import pytest
import numpy as np
from VIDEO_cursor_removal import VideoReader


class TestVideoReader:
    def test_open_valid_video(self, sample_video):
        reader = VideoReader(sample_video)
        assert reader.frame_count == 5
        assert reader.frame_width == 32
        assert reader.frame_height == 32
        assert reader.frames_per_second > 0
        reader.release()

    def test_read_frame_zero(self, sample_video):
        reader = VideoReader(sample_video)
        frame = reader.read_frame(0)
        assert frame is not None
        assert frame.shape == (32, 32, 3)
        reader.release()

    def test_read_frame_last(self, sample_video):
        reader = VideoReader(sample_video)
        frame = reader.read_frame(reader.frame_count - 1)
        assert frame is not None
        assert frame.shape == (32, 32, 3)
        reader.release()

    def test_read_frame_out_of_bounds_negative(self, sample_video):
        reader = VideoReader(sample_video)
        frame = reader.read_frame(-1)
        assert frame is None
        reader.release()

    def test_read_frame_out_of_bounds_high(self, sample_video):
        reader = VideoReader(sample_video)
        frame = reader.read_frame(999)
        assert frame is None
        reader.release()

    def test_open_nonexistent_video(self):
        reader = VideoReader("/nonexistent/video.mp4")
        assert reader.frame_count == 0

    def test_release_twice_no_crash(self, sample_video):
        reader = VideoReader(sample_video)
        reader.release()
        reader.release()  # should not raise
