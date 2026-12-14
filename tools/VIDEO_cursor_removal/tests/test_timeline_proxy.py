"""
Tests for timeline helpers, preview proxy builder and sequential VideoReader reads.
"""
import os
import cv2
import numpy as np
from VIDEO_cursor_removal import (
    VideoReader,
    PreviewProxyBuilder,
    format_timecode,
    format_ruler_label,
    choose_tick_interval,
    frames_to_pixel_runs,
    get_preview_proxy_path,
)


def _write_video(path, frames=24, size=(320, 240), fps=24):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'MJPG'), fps, size)
    for i in range(frames):
        writer.write(np.full((size[1], size[0], 3), i * 10 % 255, dtype=np.uint8))
    writer.release()


class TestFormatting:
    def test_format_timecode(self):
        assert format_timecode(0) == "00:00:00.000"
        assert format_timecode(83.456) == "00:01:23.456"
        assert format_timecode(-1) == "00:00:00.000"

    def test_ruler_label(self):
        assert format_ruler_label(75, 5) == "1:15"
        assert format_ruler_label(1.9999, 0.1) == "0:02.0"

    def test_choose_tick_interval(self):
        assert choose_tick_interval(10, 1000) == 1
        assert choose_tick_interval(0, 1000) is None


class TestFramesToPixelRuns:
    def test_empty(self):
        assert frames_to_pixel_runs(set(), 100, 50) == []

    def test_merges_consecutive_frames(self):
        assert frames_to_pixel_runs({10, 11, 12, 13}, 100, 100) == [(10, 14)]

    def test_more_frames_than_pixels(self):
        # 1000 frames over 10 px: frame 5 falls in column 0, frames 500-599 cover column 5
        runs = frames_to_pixel_runs({5} | set(range(500, 600)), 1000, 10)
        assert runs == [(0, 1), (5, 6)]

    def test_fewer_frames_than_pixels(self):
        # 10 frames over 100 px: each frame spans 10 columns
        assert frames_to_pixel_runs({0, 9}, 10, 100) == [(0, 10), (90, 100)]

    def test_ignores_out_of_range(self):
        assert frames_to_pixel_runs({-1, 200}, 100, 100) == []


class TestVideoReaderSequential:
    def test_sequential_and_random_reads_match(self, tmp_path):
        src = tmp_path / "v.avi"
        _write_video(src, frames=20)
        seq = VideoReader(str(src))
        seq_vals = [int(seq.read_frame(i)[0, 0, 0]) for i in range(20)]
        rnd = VideoReader(str(src))
        for i in (15, 3, 4, 9, 0, 19, 12):  # backward, forward gap, sequential
            assert int(rnd.read_frame(i)[0, 0, 0]) == seq_vals[i]
        seq.release(); rnd.release()


class TestPreviewProxy:
    def test_proxy_path_changes_with_settings(self, tmp_path):
        src = tmp_path / "clip.avi"
        src.write_bytes(b"x")
        p1 = get_preview_proxy_path(str(src), 360, cache_dir=str(tmp_path))
        assert p1 != get_preview_proxy_path(str(src), 480, cache_dir=str(tmp_path))
        os.utime(src, ns=(1, 1))
        assert p1 != get_preview_proxy_path(str(src), 360, cache_dir=str(tmp_path))

    def test_builder_creates_downscaled_proxy(self, tmp_path):
        src = tmp_path / "src.avi"
        _write_video(src, frames=24)
        proxy = str(tmp_path / "cache" / "proxy.avi")
        b = PreviewProxyBuilder(str(src), proxy, proxy_max_height=120)
        b.run()
        assert b.build_error is None and b.build_done and b.build_progress == 1.0
        rd = VideoReader(proxy)
        assert (rd.frame_count, rd.frame_width, rd.frame_height) == (24, 160, 120)
        rd.release()
        assert [f for f in os.listdir(tmp_path / "cache") if ".part" in f] == []

    def test_builder_cancelled_leaves_no_file(self, tmp_path):
        src = tmp_path / "src.avi"
        _write_video(src, frames=10)
        proxy = str(tmp_path / "proxy.avi")
        b = PreviewProxyBuilder(str(src), proxy, proxy_max_height=120)
        b.cancel()
        b.run()
        assert b.build_done and not os.path.exists(proxy)

    def test_builder_bad_source(self, tmp_path):
        b = PreviewProxyBuilder(str(tmp_path / "missing.mp4"), str(tmp_path / "p.avi"), 120)
        b.run()
        assert b.build_done and b.build_error


from VIDEO_cursor_removal import workflow_state, MIN_SAMPLE_COUNT


class TestWorkflowState:
    def _state(self, **kw):
        args = dict(has_video_loaded=True, sample_count=5, total_frame_count=10, detected_frames=set(), no_detection_frames=set(), good_frames=set(), masked_frames=set(), inpainted_frames=set())
        args.update(kw)
        return workflow_state(**args)

    def test_no_video(self):
        assert self._state(has_video_loaded=False)[0] == 0

    def test_no_samples_says_click_cursor(self):
        step, hint = self._state(sample_count=0)
        assert step == 1 and "LEFT-CLICK" in hint

    def test_few_samples_before_detection(self):
        assert self._state(sample_count=MIN_SAMPLE_COUNT - 1)[0] == 1

    def test_unscanned_frames_means_detect(self):
        step, hint = self._state(detected_frames={0, 1}, no_detection_frames={2})
        assert step == 2 and "7 frame(s)" in hint

    def test_review_no_cursor_frames(self):
        step, hint = self._state(detected_frames=set(range(8)), no_detection_frames={8, 9})
        assert step == 3 and "2 frame(s)" in hint

    def test_good_frames_resolve_review(self):
        assert self._state(detected_frames=set(range(8)), no_detection_frames={8, 9}, good_frames={8, 9})[0] == 4

    def test_masks_then_inpaint_then_export(self):
        base = dict(detected_frames=set(range(8)), good_frames={8, 9})
        assert self._state(**base, masked_frames=set(range(8)))[0] == 5
        assert self._state(**base, masked_frames=set(range(8)), inpainted_frames=set(range(8)))[0] == 6
