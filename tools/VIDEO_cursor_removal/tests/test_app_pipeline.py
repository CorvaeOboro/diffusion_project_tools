"""
End-to-end tests for VideoCursorRemovalApp on synthetic footage (see conftest SYNTHMEDIA).

Each test gets a fresh hidden Tk app with a freshly generated video and sample folder,
then drives the real methods (open, detect, review, masks, inpaint, export, preview,
proxy, trueform). Background tasks run on their worker thread and are joined, and the
in-app log is checked for swallowed tracebacks, since the app catches worker errors.
"""
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

import VIDEO_cursor_removal as cursor_removal_module
from VIDEO_cursor_removal import VideoCursorRemovalApp, VideoReader, DetectionResult, TIMELINE_LANES, build_tracker
from conftest import (
    SYNTHETIC_CURSOR_SIZE, SYNTHETIC_FRAME_COUNT, SYNTHETIC_FRAME_HEIGHT, SYNTHETIC_FRAME_WIDTH,
    SYNTHETIC_HIDDEN_CURSOR_FRAMES, make_synthetic_background, write_lossless_video,
)

TASK_TIMEOUT_SECONDS = 120
# Tk variables garbage-collected on worker threads warn on __del__; harmless in tests
pytestmark = pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")


#region HELPERS
def drain_app_log(cursor_app) -> str:
    """Everything printed since the last drain (pytest swaps stdout per phase, so read capsys too)."""
    log_chunks = []
    try:
        while True:
            log_chunks.append(cursor_app._ui_log_queue.get_nowait())
    except queue.Empty:
        pass
    captured_output = cursor_app.test_capsys.readouterr()
    return "".join(log_chunks) + captured_output.out + captured_output.err


def run_mainloop_until(cursor_app, stop_condition, timeout_seconds=TASK_TIMEOUT_SECONDS):
    """
    Run the real Tk mainloop until stop_condition() is true. Worker threads read Tk
    variables, which tkinter only allows while the main thread is inside mainloop().
    """
    deadline = time.monotonic() + timeout_seconds

    def check_stop_condition():
        if stop_condition() or time.monotonic() > deadline:
            cursor_app.root.quit()
        else:
            cursor_app.root.after(10, check_stop_condition)
    cursor_app.root.after(10, check_stop_condition)
    cursor_app.root.mainloop()
    assert stop_condition(), "timed out waiting in mainloop"


def run_background_task(cursor_app, start_task_callable):
    """Start a task and run the UI until the app's own pump has finished it."""
    start_task_callable()
    worker_thread = cursor_app._active_task_thread
    assert worker_thread is not None, "task did not start:\n" + drain_app_log(cursor_app)
    run_mainloop_until(cursor_app, lambda: not worker_thread.is_alive())
    if cursor_app.active_task is not None:
        cursor_app._last_progress_refresh = 0.0
        cursor_app._poll_task()
    assert cursor_app.active_task is None
    task_log_text = drain_app_log(cursor_app)
    assert "Traceback" not in task_log_text and "failed" not in task_log_text, task_log_text
    return task_log_text


def read_jsonl_records(jsonl_path):
    if not os.path.isfile(jsonl_path):
        return []
    with open(jsonl_path, encoding="utf-8") as jsonl_file:
        return [json.loads(jsonl_line) for jsonl_line in jsonl_file if jsonl_line.strip()]


def assert_bbox_near(actual_bbox, expected_x, expected_y, tolerance_px=2):
    actual_x, actual_y, actual_width, actual_height = actual_bbox
    assert abs(actual_x - expected_x) <= tolerance_px and abs(actual_y - expected_y) <= tolerance_px, actual_bbox
    assert abs(actual_width - SYNTHETIC_CURSOR_SIZE) <= tolerance_px and abs(actual_height - SYNTHETIC_CURSOR_SIZE) <= tolerance_px, actual_bbox


def canvas_event_for_frame_point(cursor_app, frame_x, frame_y):
    offset_x, offset_y = cursor_app.display_offset
    return SimpleNamespace(x=int(offset_x + frame_x * cursor_app.display_scale_factor),
                           y=int(offset_y + frame_y * cursor_app.display_scale_factor), delta=0)


def cursor_region(frame_bgr, cursor_x, cursor_y):
    return frame_bgr[cursor_y:cursor_y + SYNTHETIC_CURSOR_SIZE, cursor_x:cursor_x + SYNTHETIC_CURSOR_SIZE].astype(np.int16)


def mean_abs_difference(first_region, second_region) -> float:
    return float(np.mean(np.abs(first_region.astype(np.int16) - second_region.astype(np.int16))))

#endregion


#region FIXTURES
@pytest.fixture
def cursor_app(synthetic_project, monkeypatch, capsys):
    """App with the synthetic video opened through the real open_video() path (dialog patched)."""
    monkeypatch.setattr(cursor_removal_module.filedialog, "askopenfilename", lambda **_: synthetic_project.video_path)
    monkeypatch.setattr(cursor_removal_module.messagebox, "askyesno", lambda *_, **__: True)
    monkeypatch.setattr(cursor_removal_module.messagebox, "showinfo", lambda *_, **__: None)
    original_stdout, original_stderr = sys.stdout, sys.stderr
    tk_root = tk.Tk()
    tk_root.withdraw()
    app_instance = VideoCursorRemovalApp(tk_root)
    app_instance.test_capsys = capsys
    app_instance.proxy_size_var.set("Off")
    app_instance.use_gpu_var.set(False)
    app_instance.gpu_template_matcher = None
    app_instance.match_threshold_var.set(0.8)
    # Rendering outside mainloop must not spawn the live-detection thread (it reads Tk variables);
    # test_live_detection_runs_async_and_rerenders restores the real method
    app_instance._live_detection = lambda *_: None
    app_instance.open_video()
    drain_app_log(app_instance)
    yield app_instance
    if app_instance.active_task is not None:
        app_instance.active_task["cancel"].set()
        app_instance._active_task_thread.join(TASK_TIMEOUT_SECONDS)
    app_instance._stop_proxy_builder()
    app_instance._close_preview_reader()
    if app_instance.source_video_reader:
        app_instance.source_video_reader.release()
    sys.stdout, sys.stderr = original_stdout, original_stderr
    tk_root.destroy()


@pytest.fixture
def detected_app(cursor_app):
    run_background_task(cursor_app, lambda: cursor_app.compute_and_save_detections(retry_none=False))
    return cursor_app


@pytest.fixture
def masked_app(detected_app):
    run_background_task(detected_app, detected_app.compute_and_save_masks_from_detections)
    return detected_app

#endregion


#region OPEN
class TestOpenVideo:
    def test_open_video_reads_metadata_and_autoloads_samples(self, cursor_app, synthetic_project):
        source_reader = cursor_app.source_video_reader
        assert (source_reader.frame_count, source_reader.frame_width, source_reader.frame_height) == \
               (SYNTHETIC_FRAME_COUNT, SYNTHETIC_FRAME_WIDTH, SYNTHETIC_FRAME_HEIGHT)
        assert cursor_app.dataset_folder == synthetic_project.samples_folder
        assert sorted(cursor_app.cursor_template_images) == ["sample_0.png", "sample_1.png", "sample_2.png"]
        assert len(cursor_app.template_matcher._scaled_template_cache) == 3 * len(cursor_app.template_match_scales)

    def test_first_frame_is_rendered_and_workflow_points_to_detection(self, cursor_app, synthetic_project):
        np.testing.assert_array_equal(cursor_app.current_frame_bgr, synthetic_project.video_frames[0])
        assert cursor_app._last_presented_frame is not None
        assert "Step 2" in cursor_app.workflow_hint_label.cget("text")

    def test_open_without_samples_folder_starts_empty(self, cursor_app, synthetic_project, tmp_path, monkeypatch):
        lonely_folder = tmp_path / "lonely"
        lonely_folder.mkdir()
        lonely_video = lonely_folder / "clip.avi"
        write_lossless_video(str(lonely_video), synthetic_project.video_frames[:4])
        monkeypatch.setattr(cursor_removal_module.filedialog, "askopenfilename", lambda **_: str(lonely_video))
        cursor_app.open_video()
        assert cursor_app.cursor_template_images == {}
        assert cursor_app.dataset_folder == str(lonely_folder / "cursor")
        assert cursor_app.source_video_reader.frame_count == 4

#endregion


#region DETECT
class TestDetection:
    def test_detects_cursor_on_every_visible_frame(self, cursor_app, synthetic_project):
        for frame_index in sorted(synthetic_project.cursor_frame_indices):
            detection_result = cursor_app._detect_bbox(synthetic_project.video_frames[frame_index], requested_frame_index=frame_index)
            assert detection_result is not None, frame_index
            assert detection_result.frame_index == frame_index
            assert_bbox_near(detection_result.bbox, *synthetic_project.cursor_positions[frame_index])

    def test_no_detection_when_cursor_hidden(self, cursor_app, synthetic_project):
        for frame_index in SYNTHETIC_HIDDEN_CURSOR_FRAMES:
            assert cursor_app._detect_bbox(synthetic_project.video_frames[frame_index], requested_frame_index=frame_index) is None

    def test_downscaled_detection_maps_back_to_source_pixels(self, cursor_app, synthetic_project):
        cursor_app.detect_downscale_var.set(0.5)
        detection_result = cursor_app._detect_bbox(synthetic_project.video_frames[4], requested_frame_index=4)
        assert detection_result is not None
        assert_bbox_near(detection_result.bbox, *synthetic_project.cursor_positions[4], tolerance_px=4)

    def _record_search_shapes(self, cursor_app, monkeypatch):
        searched_shapes = []
        original_detect = cursor_app.template_matcher.detect

        def recording_detect(search_image, **detect_kwargs):
            searched_shapes.append(search_image.shape)
            return original_detect(search_image, **detect_kwargs)
        monkeypatch.setattr(cursor_app.template_matcher, "detect", recording_detect)
        return searched_shapes

    def test_prev_bbox_searches_small_roi_first(self, cursor_app, synthetic_project, monkeypatch):
        searched_shapes = self._record_search_shapes(cursor_app, monkeypatch)
        previous_x, previous_y = synthetic_project.cursor_positions[3]
        detection_result = cursor_app._detect_bbox(synthetic_project.video_frames[4], requested_frame_index=4,
                                                   prev_bbox=(previous_x, previous_y, SYNTHETIC_CURSOR_SIZE, SYNTHETIC_CURSOR_SIZE))
        assert searched_shapes[0][0] < SYNTHETIC_FRAME_HEIGHT and searched_shapes[0][1] < SYNTHETIC_FRAME_WIDTH
        assert_bbox_near(detection_result.bbox, *synthetic_project.cursor_positions[4])

    def test_ui_detection_reuses_last_detection_as_roi(self, cursor_app, synthetic_project, monkeypatch):
        """Without an explicit frame index (UI call), the last detection seeds the ROI search."""
        previous_x, previous_y = synthetic_project.cursor_positions[5]
        cursor_app.last_detection = DetectionResult(5, (previous_x, previous_y, SYNTHETIC_CURSOR_SIZE, SYNTHETIC_CURSOR_SIZE), 1.0, "t")
        cursor_app.current_frame_index = 6
        searched_shapes = self._record_search_shapes(cursor_app, monkeypatch)
        detection_result = cursor_app._detect_bbox(synthetic_project.video_frames[6])
        assert searched_shapes[0][:2] != (SYNTHETIC_FRAME_HEIGHT, SYNTHETIC_FRAME_WIDTH)
        assert detection_result.frame_index == 6
        assert_bbox_near(detection_result.bbox, *synthetic_project.cursor_positions[6])

    def test_batch_detection_with_index_ignores_last_detection(self, cursor_app, synthetic_project, monkeypatch):
        cursor_app.last_detection = DetectionResult(5, (0, 0, SYNTHETIC_CURSOR_SIZE, SYNTHETIC_CURSOR_SIZE), 1.0, "t")
        searched_shapes = self._record_search_shapes(cursor_app, monkeypatch)
        cursor_app._detect_bbox(synthetic_project.video_frames[6], requested_frame_index=6)
        assert searched_shapes[0][:2] == (SYNTHETIC_FRAME_HEIGHT, SYNTHETIC_FRAME_WIDTH)

    def test_detect_current_frame_sets_last_detection(self, cursor_app, synthetic_project):
        cursor_app.seek(2)
        cursor_app._read_and_show()
        cursor_app.detect_current_frame()
        assert cursor_app.last_detection.frame_index == 2
        assert_bbox_near(cursor_app.last_detection.bbox, *synthetic_project.cursor_positions[2])

#endregion


#region TASKS
class TestBackgroundTasks:
    def test_progress_reported_by_worker_reaches_the_ui(self, cursor_app):
        worker_may_finish = threading.Event()

        def reporting_worker():
            cursor_app._task_tick(5, 10, "halfway there")
            worker_may_finish.wait(10)

        assert cursor_app._start_task("Synthetic task", reporting_worker)
        assert "Synthetic task" in cursor_app.workflow_hint_label.cget("text")
        for _ in range(200):
            if cursor_app.active_task.get("done") == 5:
                break
            cursor_app._active_task_thread.join(0.01)
        cursor_app._poll_task()
        progress_text = cursor_app.task_progress_label.cget("text")
        assert "Synthetic task: 5/10 (50%)" in progress_text and "halfway there" in progress_text
        assert cursor_app._start_task("Second task", reporting_worker) is False
        cursor_app._cancel_task()
        assert "Cancelling Synthetic task" in cursor_app.task_progress_label.cget("text")
        worker_may_finish.set()
        cursor_app._active_task_thread.join(10)
        cursor_app._poll_task()
        assert cursor_app.active_task is None
        assert "Cancelled: Synthetic task" in drain_app_log(cursor_app)

    def test_worker_exception_is_reported_not_raised(self, cursor_app):
        def failing_worker():
            raise ValueError("synthetic failure")
        cursor_app._start_task("Failing task", failing_worker)
        cursor_app._active_task_thread.join(10)
        cursor_app._poll_task()
        failure_log = drain_app_log(cursor_app)
        assert "'Failing task' failed" in failure_log and "synthetic failure" in failure_log

    def test_detection_pass_writes_detections_and_misses(self, detected_app, synthetic_project):
        detection_records = read_jsonl_records(synthetic_project.cache_folder / "detections" / "detections.jsonl")
        records_by_frame = {record["frame"]: record for record in detection_records}
        assert set(records_by_frame) == synthetic_project.cursor_frame_indices
        for frame_index, record in records_by_frame.items():
            assert record["source"] == "auto" and record["score"] >= 0.8
            assert_bbox_near(record["bbox"], *synthetic_project.cursor_positions[frame_index])
        with open(synthetic_project.cache_folder / "detections" / "no_detection_frames.json", encoding="utf-8") as json_file:
            assert set(json.load(json_file)) == set(SYNTHETIC_HIDDEN_CURSOR_FRAMES)
        assert detected_app._timeline_status_sets[0] == synthetic_project.cursor_frame_indices
        assert "Step 3" in detected_app.workflow_hint_label.cget("text")

    def test_in_memory_cache_entries_mirror_jsonl_records(self, cursor_app, synthetic_project):
        """Run the worker body on the main thread so the cache isn't cleared by the task finish."""
        cursor_app.active_task = {"title": "inline", "cancel": threading.Event(), "done": 0, "total": 0, "text": ""}
        cursor_app._run_detections([0, 1, 9])
        cursor_app.active_task = None
        jsonl_records = {record["frame"]: record for record in
                         read_jsonl_records(synthetic_project.cache_folder / "detections" / "detections.jsonl")}
        assert set(cursor_app.frame_detections_cache) == set(jsonl_records) == {0, 1}
        for frame_index, cache_entry in cursor_app.frame_detections_cache.items():
            assert cache_entry["frame"] == frame_index
            assert cache_entry["bbox"] == jsonl_records[frame_index]["bbox"]
        assert cursor_app.no_detection_frame_indices == {9}

    def test_detection_skips_already_scanned_and_retries_misses(self, detected_app):
        detected_app.compute_and_save_detections(retry_none=False)
        assert detected_app.active_task is None
        assert "Nothing to scan" in drain_app_log(detected_app)
        retry_log = run_background_task(detected_app, lambda: detected_app.compute_and_save_detections(retry_none=True))
        assert f"Scanning {len(SYNTHETIC_HIDDEN_CURSOR_FRAMES)} frame(s)" in retry_log

    def test_masks_cover_each_detected_cursor(self, masked_app, synthetic_project):
        masks_folder = synthetic_project.cache_folder / "masks"
        saved_mask_frames = {int(mask_name[:6]) for mask_name in os.listdir(masks_folder)}
        assert saved_mask_frames == synthetic_project.cursor_frame_indices
        for frame_index in synthetic_project.cursor_frame_indices:
            saved_mask = cv2.imread(str(masks_folder / f"{frame_index:06d}.png"), cv2.IMREAD_GRAYSCALE)
            cursor_x, cursor_y = synthetic_project.cursor_positions[frame_index]
            assert np.all(saved_mask[cursor_y:cursor_y + SYNTHETIC_CURSOR_SIZE, cursor_x:cursor_x + SYNTHETIC_CURSOR_SIZE] == 255)
            assert np.count_nonzero(saved_mask) < 3 * SYNTHETIC_CURSOR_SIZE ** 2

    def test_telea_inpaint_removes_cursor(self, masked_app, synthetic_project):
        run_background_task(masked_app, masked_app.compute_all_uncached_inpaint)
        inpainted_folder = synthetic_project.cache_folder / "inpainted"
        assert len(os.listdir(inpainted_folder)) == SYNTHETIC_FRAME_COUNT
        for frame_index in range(SYNTHETIC_FRAME_COUNT):
            inpainted_frame = cv2.imread(str(inpainted_folder / f"{frame_index:06d}.png"))
            cursor_position = synthetic_project.cursor_positions[frame_index]
            if cursor_position is None:
                np.testing.assert_array_equal(inpainted_frame, synthetic_project.video_frames[frame_index])
                continue
            background_patch = cursor_region(synthetic_project.background_image, *cursor_position)
            error_before = mean_abs_difference(cursor_region(synthetic_project.video_frames[frame_index], *cursor_position), background_patch)
            error_after = mean_abs_difference(cursor_region(inpainted_frame, *cursor_position), background_patch)
            assert error_after < error_before / 3, (frame_index, error_before, error_after)
        assert "Step 3" in masked_app.workflow_hint_label.cget("text")
        masked_app.mark_all_review_good()
        assert "Step 6" in masked_app.workflow_hint_label.cget("text")

    def test_temporal_inpaint_restores_static_background(self, masked_app, synthetic_project):
        masked_app.inpaint_method_var.set("temporal")
        run_background_task(masked_app, masked_app.compute_all_uncached_inpaint)
        for frame_index in (0, 7, 15, 23):
            inpainted_frame = cv2.imread(str(synthetic_project.cache_folder / "inpainted" / f"{frame_index:06d}.png"))
            cursor_position = synthetic_project.cursor_positions[frame_index]
            assert mean_abs_difference(cursor_region(inpainted_frame, *cursor_position),
                                       cursor_region(synthetic_project.background_image, *cursor_position)) < 1.0

    def test_temporal_fill_patches_holes_no_neighbor_can_fill(self, masked_app, synthetic_project):
        """Pixels masked in every candidate frame are finished with a Telea pass."""
        blocked_square = (slice(90, 104), slice(20, 34))
        for frame_index in range(SYNTHETIC_FRAME_COUNT):
            mask_path = masked_app._mask_path_for_frame(frame_index)
            blocking_mask = cv2.imread(mask_path, cv2.IMREAD_GRAYSCALE) if os.path.isfile(mask_path) else \
                np.zeros((SYNTHETIC_FRAME_HEIGHT, SYNTHETIC_FRAME_WIDTH), np.uint8)
            blocking_mask[blocked_square] = 255
            cv2.imwrite(mask_path, blocking_mask)
        target_frame = synthetic_project.video_frames[2].copy()
        target_frame[blocked_square] = (255, 0, 255)
        fill_mask = masked_app._load_saved_mask_for_frame(2)
        filled_frame = masked_app._compute_temporal_fill(2, target_frame, fill_mask, max_search=30, scene_thresh=0.5)
        assert filled_frame is not None
        assert not np.any(np.all(filled_frame[blocked_square] == (255, 0, 255), axis=-1))
        cursor_x, cursor_y = synthetic_project.cursor_positions[2]
        assert mean_abs_difference(cursor_region(filled_frame, cursor_x, cursor_y),
                                   cursor_region(synthetic_project.background_image, cursor_x, cursor_y)) < 1.0

    def test_inpaint_current_frame_writes_png(self, masked_app, synthetic_project):
        masked_app.seek(3)
        masked_app._read_and_show()
        masked_app.inpaint_current_frame()
        assert os.path.isfile(synthetic_project.cache_folder / "inpainted" / "000003.png")

    def test_export_videos_round_trip(self, masked_app, synthetic_project, tmp_path, monkeypatch):
        run_background_task(masked_app, masked_app.compute_all_uncached_inpaint)
        for export_name, export_method in (("inpainted.mp4", masked_app.export_inpaint_video),
                                           ("mask.mp4", masked_app.export_mask_video)):
            export_path = str(tmp_path / export_name)
            monkeypatch.setattr(cursor_removal_module.filedialog, "asksaveasfilename", lambda chosen_path=export_path, **_: chosen_path)
            run_background_task(masked_app, export_method)
            exported_reader = VideoReader(export_path)
            assert (exported_reader.frame_count, exported_reader.frame_width, exported_reader.frame_height) == \
                   (SYNTHETIC_FRAME_COUNT, SYNTHETIC_FRAME_WIDTH, SYNTHETIC_FRAME_HEIGHT)
            if export_name == "mask.mp4":
                for frame_index in (2, 9):
                    exported_mask_frame = exported_reader.read_frame(frame_index)
                    has_cursor_mask = float(exported_mask_frame.mean()) > 5
                    assert has_cursor_mask == (frame_index in synthetic_project.cursor_frame_indices)
            exported_reader.release()

    @pytest.mark.skipif(build_tracker() is None, reason="no OpenCV tracker available")
    def test_tracking_follows_cursor(self, cursor_app, synthetic_project):
        start_x, start_y = synthetic_project.cursor_positions[0]
        cursor_app._read_and_show()
        cursor_app.last_detection = DetectionResult(0, (start_x, start_y, SYNTHETIC_CURSOR_SIZE, SYNTHETIC_CURSOR_SIZE), 1.0, "t")
        run_background_task(cursor_app, cursor_app.start_tracking_from_here)
        for frame_index in range(1, 6):
            tracked_x, tracked_y, _, _ = cursor_app.track_points[frame_index].bbox
            expected_x, expected_y = synthetic_project.cursor_positions[frame_index]
            assert abs(tracked_x - expected_x) <= 4 and abs(tracked_y - expected_y) <= 4, frame_index

    def test_harvest_saves_detected_crops(self, cursor_app, synthetic_project):
        run_background_task(cursor_app, cursor_app.harvest_samples_from_video)
        harvested_files = [name for name in os.listdir(synthetic_project.samples_folder) if name.startswith("cursor_f")]
        expected_harvest_count = len([index for index in range(0, SYNTHETIC_FRAME_COUNT, 3) if index in synthetic_project.cursor_frame_indices])
        assert len(harvested_files) == expected_harvest_count

#endregion


#region REVIEW
class TestReviewActions:
    def test_mark_good_removes_detection_mask_and_records_bad(self, masked_app, synthetic_project):
        masked_app.seek(4)
        masked_app.mark_current_frame_good()
        assert 4 not in {record["frame"] for record in read_jsonl_records(synthetic_project.cache_folder / "detections" / "detections.jsonl")}
        bad_records = read_jsonl_records(synthetic_project.cache_folder / "detections" / "bad_detections.jsonl")
        assert [(record["frame"], record["source"]) for record in bad_records] == [(4, "auto_good")]
        assert not os.path.exists(synthetic_project.cache_folder / "masks" / "000004.png")
        with open(synthetic_project.cache_folder / "good_frames.json", encoding="utf-8") as json_file:
            assert json.load(json_file) == [4]

    def test_toggle_good_marks_then_unmarks(self, detected_app):
        detected_app.seek(9)
        detected_app.toggle_current_frame_good()
        assert 9 in detected_app.good_frame_indices
        detected_app.toggle_current_frame_good()
        assert 9 not in detected_app.good_frame_indices

    def test_good_frames_persist_across_reopen(self, detected_app):
        detected_app.seek(10)
        detected_app.toggle_current_frame_good()
        detected_app.open_video()
        assert detected_app.good_frame_indices == {10}

    def test_mark_good_run_covers_hidden_stretch(self, detected_app):
        detected_app.seek(8)
        detected_app.mark_good_run()
        assert detected_app.good_frame_indices == set(SYNTHETIC_HIDDEN_CURSOR_FRAMES)
        assert detected_app.current_frame_index == max(SYNTHETIC_HIDDEN_CURSOR_FRAMES) + 1

    def test_mark_all_review_good(self, detected_app):
        detected_app.mark_all_review_good()
        assert detected_app.good_frame_indices == set(SYNTHETIC_HIDDEN_CURSOR_FRAMES)

    def test_next_missing_detection_jumps_to_review_frame(self, detected_app):
        detected_app.seek(0)
        detected_app.next_missing_detection()
        assert detected_app.current_frame_index == min(SYNTHETIC_HIDDEN_CURSOR_FRAMES)

    @pytest.mark.parametrize("use_hotkey", [False, True])
    def test_wrong_box_is_removed_and_queued_for_review(self, masked_app, synthetic_project, use_hotkey):
        masked_app.seek(3)
        masked_app.set_preview_mode("DETECTION")
        preview_bbox = masked_app.last_preview_bbox
        assert_bbox_near(preview_bbox, *synthetic_project.cursor_positions[3])
        if use_hotkey:
            masked_app.mark_current_detection_bad()
        else:
            masked_app.on_right_click(canvas_event_for_frame_point(masked_app, preview_bbox[0] + 10, preview_bbox[1] + 10))
        assert 3 not in {record["frame"] for record in read_jsonl_records(synthetic_project.cache_folder / "detections" / "detections.jsonl")}
        assert [record["frame"] for record in read_jsonl_records(synthetic_project.cache_folder / "detections" / "bad_detections.jsonl")] == [3]
        assert not os.path.exists(synthetic_project.cache_folder / "masks" / "000003.png")
        assert 3 in masked_app.no_detection_frame_indices
        assert masked_app._is_bad_candidate(3, tuple(preview_bbox))
        assert masked_app._detect_bbox(synthetic_project.video_frames[3], requested_frame_index=3) is not None
        assert masked_app._make_mask_for_frame(synthetic_project.video_frames[3], 3) is None

    def test_right_click_outside_box_changes_nothing(self, detected_app, synthetic_project):
        detected_app.seek(3)
        detected_app.set_preview_mode("DETECTION")
        detected_app.on_right_click(canvas_event_for_frame_point(detected_app, 150, 110))
        assert not os.path.exists(synthetic_project.cache_folder / "detections" / "bad_detections.jsonl")

    def test_left_click_adds_sample_detection_and_mask(self, detected_app, synthetic_project):
        detected_app.crop_width_var.set(SYNTHETIC_CURSOR_SIZE)
        detected_app.crop_height_var.set(SYNTHETIC_CURSOR_SIZE)
        detected_app.seek(9)
        detected_app._read_and_show()
        sample_count_before = len(detected_app.cursor_template_images)
        detected_app.on_canvas_click(canvas_event_for_frame_point(detected_app, 60, 50))
        assert len(detected_app.cursor_template_images) == sample_count_before + 1
        guided_records = [record for record in read_jsonl_records(synthetic_project.cache_folder / "detections" / "detections.jsonl")
                          if record["source"] == "guided"]
        assert [record["frame"] for record in guided_records] == [9]
        guided_x, guided_y, guided_width, guided_height = guided_records[0]["bbox"]
        assert (guided_width, guided_height) == (SYNTHETIC_CURSOR_SIZE, SYNTHETIC_CURSOR_SIZE)
        assert abs(guided_x + guided_width / 2 - 60) <= 2 and abs(guided_y + guided_height / 2 - 50) <= 2
        assert os.path.isfile(synthetic_project.cache_folder / "masks" / "000009.png")
        assert 9 not in detected_app.no_detection_frame_indices

    def test_thumbnail_right_click_deletes_sample(self, cursor_app, synthetic_project):
        cursor_app._draw_thumbnails()
        thumb_x0, thumb_x1, template_name = cursor_app._thumbnail_canvas_items[0]
        cursor_app._on_thumb_right_click(SimpleNamespace(x=(thumb_x0 + thumb_x1) // 2, y=10))
        assert template_name not in cursor_app.cursor_template_images
        assert not os.path.exists(os.path.join(synthetic_project.samples_folder, template_name))

#endregion


#region PREVIEW
class TestPreviewAndTimeline:
    def test_each_preview_mode_shows_its_cached_artifact(self, masked_app, synthetic_project):
        run_background_task(masked_app, masked_app.compute_all_uncached_inpaint)
        masked_app.seek(5)
        masked_app.set_preview_mode("MASK")
        saved_mask = cv2.imread(str(synthetic_project.cache_folder / "masks" / "000005.png"), cv2.IMREAD_GRAYSCALE)
        np.testing.assert_array_equal(masked_app._last_presented_frame, cv2.cvtColor(saved_mask, cv2.COLOR_GRAY2BGR))
        masked_app.set_preview_mode("INPAINT")
        np.testing.assert_array_equal(masked_app._last_presented_frame,
                                      cv2.imread(str(synthetic_project.cache_folder / "inpainted" / "000005.png")))
        masked_app.set_preview_mode("DETECTION")
        assert_bbox_near(masked_app.last_preview_bbox, *synthetic_project.cursor_positions[5])
        masked_app.set_preview_mode("SOURCE")
        cursor_x, cursor_y = synthetic_project.cursor_positions[5]
        tinted_region = masked_app._last_presented_frame[cursor_y + 2:cursor_y + 4, cursor_x + 15:cursor_x + 18]
        assert np.all(tinted_region[..., 2] > tinted_region[..., 0])
        assert masked_app.view_cached_mask_var.get() is False and masked_app.view_cached_inpaint_var.get() is False

    def test_live_detection_runs_async_and_rerenders(self, cursor_app, synthetic_project):
        del cursor_app._live_detection
        cursor_app.use_saved_data_var.set(False)
        cursor_app.current_frame_index = 6
        cursor_app._read_and_show()
        assert cursor_app._live_status_text == "detecting..." and cursor_app.last_preview_bbox is None
        run_mainloop_until(cursor_app, lambda: 6 in cursor_app._live_detection_cache)
        cursor_app._read_and_show()
        assert_bbox_near(cursor_app.last_preview_bbox, *synthetic_project.cursor_positions[6])
        assert "failed" not in drain_app_log(cursor_app)

    def test_fast_render_uses_cached_detection_and_clears_full_frame(self, detected_app):
        detected_app.seek(7, full_quality_render=False)
        detected_app._show_fast()
        assert detected_app.current_frame_bgr is None and detected_app.last_preview_bbox is None
        assert detected_app._ensure_full_frame()
        assert detected_app.current_frame_bgr is not None

    def test_timeline_draws_every_lane(self, masked_app, monkeypatch):
        masked_app.good_frame_indices.update({9, 10})
        masked_app._timeline_status_sets = (set(range(0, 8)), set(range(0, 8)), set(range(0, 8)))
        monkeypatch.setattr(masked_app.timeline_ruler_canvas, "winfo_width", lambda: 600)
        monkeypatch.setattr(masked_app.timeline_ruler_canvas, "winfo_height", lambda: 80)
        masked_app._draw_timeline()
        ruler_canvas = masked_app.timeline_ruler_canvas
        drawn_fill_colors = {ruler_canvas.itemcget(item_id, "fill") for item_id in ruler_canvas.find_all()}
        for _, _, lane_color in TIMELINE_LANES:
            assert lane_color in drawn_fill_colors, lane_color
        assert cursor_removal_module.REVIEW_FRAME_COLOR in drawn_fill_colors
        assert ruler_canvas.find_withtag("playhead")

    def test_timeline_scrub_maps_x_to_frame(self, cursor_app, monkeypatch):
        monkeypatch.setattr(cursor_app.timeline_ruler_canvas, "winfo_width", lambda: 600)
        monkeypatch.setattr(cursor_app.timeline_ruler_canvas, "winfo_height", lambda: 80)
        usable_width = 600 - cursor_removal_module.TIMELINE_LEFT_GUTTER - cursor_removal_module.TIMELINE_RIGHT_GUTTER
        middle_x = cursor_removal_module.TIMELINE_LEFT_GUTTER + usable_width / 2 + 1
        cursor_app._on_timeline_press(SimpleNamespace(x=middle_x, y=5))
        assert cursor_app.current_frame_index == SYNTHETIC_FRAME_COUNT // 2
        cursor_app._on_timeline_drag(SimpleNamespace(x=10_000, y=5))
        assert cursor_app.current_frame_index == SYNTHETIC_FRAME_COUNT - 1
        cursor_app._on_timeline_release(SimpleNamespace(x=10_000, y=5))
        assert cursor_app._is_scrubbing is False
        assert cursor_app.timeline_ruler_canvas.find_withtag("hover")

    def test_time_display_flags_review_frames(self, detected_app):
        detected_app.seek(9)
        position_text = detected_app.frame_position_label.cget("text")
        assert "Frame 10 / 24" in position_text and "NO CURSOR FOUND" in position_text and " fps " in position_text
        detected_app.seek(2)
        assert "[DET]" in detected_app.frame_position_label.cget("text")

    def test_frame_entry_jump_and_step_keys(self, cursor_app):
        cursor_app.frame_entry_var.set("12")
        cursor_app._jump_to_frame_from_entry()
        assert cursor_app.current_frame_index == 11
        cursor_app.step_frames(5)
        assert cursor_app.current_frame_index == 16
        cursor_app.frame_entry_var.set("not a number")
        cursor_app._jump_to_frame_from_entry()
        assert cursor_app.frame_entry_var.get() == "17"

    def test_progress_summary_counts(self, masked_app):
        masked_app._update_progress_labels()
        summary_text = masked_app.progress_summary_label.cget("text")
        visible_count = SYNTHETIC_FRAME_COUNT - len(SYNTHETIC_HIDDEN_CURSOR_FRAMES)
        assert f"Detections: {visible_count}/24" in summary_text and f"Masks: {visible_count}/24" in summary_text

    def test_mask_overlay_video_tints_preview(self, cursor_app, synthetic_project, tmp_path, monkeypatch):
        overlay_masks = [np.zeros((SYNTHETIC_FRAME_HEIGHT, SYNTHETIC_FRAME_WIDTH, 3), np.uint8) for _ in range(SYNTHETIC_FRAME_COUNT)]
        overlay_masks[1][100:110, 100:110] = 255
        overlay_path = str(tmp_path / "overlay.avi")
        write_lossless_video(overlay_path, overlay_masks)
        monkeypatch.setattr(cursor_removal_module.filedialog, "askopenfilename", lambda **_: overlay_path)
        cursor_app.load_mask_overlay_video()
        cursor_app.overlay_mask_enabled_var.set(True)
        cursor_app.show_mask_var.set(False)
        cursor_app.seek(1)
        cursor_app._read_and_show()
        tinted_pixel = cursor_app._last_presented_frame[105, 105].astype(int)
        original_pixel = synthetic_project.video_frames[1][105, 105].astype(int)
        assert tinted_pixel[2] > original_pixel[2] and tinted_pixel[0] < original_pixel[0]

#endregion


#region SETTINGS
class TestProxyAndSettings:
    def test_preview_proxy_builds_and_serves_fast_frames(self, cursor_app, tmp_path, monkeypatch):
        original_proxy_path = cursor_removal_module.get_preview_proxy_path
        monkeypatch.setattr(cursor_removal_module, "get_preview_proxy_path",
                            lambda video_path, proxy_max_height: original_proxy_path(video_path, proxy_max_height, cache_dir=str(tmp_path / "proxy")))
        cursor_app.proxy_size_var.set("240p")
        cursor_app._on_proxy_size_change()
        proxy_builder = cursor_app.preview_proxy_builder
        assert "building proxy" in cursor_app.preview_status_label.cget("text")
        proxy_builder.join(TASK_TIMEOUT_SECONDS)
        cursor_app._poll_proxy_builder(proxy_builder)
        assert cursor_app.proxy_video_reader is not None
        assert cursor_app.proxy_video_reader.frame_count == SYNTHETIC_FRAME_COUNT
        assert "proxy (fast scrub)" in cursor_app.preview_status_label.cget("text")
        cursor_app._show_fast()
        assert cursor_app._last_presented_frame.shape[:2] == (SYNTHETIC_FRAME_HEIGHT, SYNTHETIC_FRAME_WIDTH)

    def test_proxy_off_reports_source_preview(self, cursor_app):
        cursor_app.proxy_size_var.set("Off")
        cursor_app._on_proxy_size_change()
        assert cursor_app.preview_status_label.cget("text") == "Preview: source (proxy off)"

    @pytest.mark.skipif(hasattr(cv2, "cuda") and cv2.cuda.getCudaEnabledDeviceCount() > 0, reason="CUDA present")
    def test_gpu_toggle_falls_back_to_cpu_without_cuda(self, cursor_app):
        cursor_app.use_gpu_var.set(True)
        cursor_app._toggle_gpu()
        assert cursor_app.use_gpu_var.get() is False and cursor_app.gpu_template_matcher is None
        assert "falling back to CPU" in drain_app_log(cursor_app)

    def test_advanced_panel_toggles(self, cursor_app, monkeypatch):
        cursor_app._toggle_advanced()
        assert "Hide" in cursor_app.advanced_toggle_button.cget("text")
        assert cursor_app.advanced_controls_frame.winfo_manager() == "pack"
        # The test window is withdrawn, so nothing is ever "mapped"; emulate the visible state
        monkeypatch.setattr(cursor_app.advanced_controls_frame, "winfo_ismapped", lambda: True)
        cursor_app._toggle_advanced()
        assert cursor_app.advanced_controls_frame.winfo_manager() == ""
        assert "Show" in cursor_app.advanced_toggle_button.cget("text")

    def test_canvas_wheel_resizes_sample_box(self, cursor_app):
        cursor_app._read_and_show()
        cursor_app._on_canvas_wheel(SimpleNamespace(x=5, y=5, delta=120))
        assert cursor_app.crop_width_var.get() == 89 and cursor_app.crop_height_var.get() == 89

#endregion


#region TRUEFORM
class TestTrueform:
    @staticmethod
    def write_varied_cursor_crops(target_folder, crop_count=6):
        """Filled, outlined arrow drawn over different backgrounds with small offsets (like real samples)."""
        arrow_points = (np.array([(2, 2), (2, 17), (6, 13), (9, 18), (12, 17), (9, 12), (15, 12)]) * 1.8 + 3).astype(np.int32)
        for crop_number in range(crop_count):
            crop_image = make_synthetic_background(seed=100 + crop_number)[:40, :40].copy()
            shifted_points = arrow_points + crop_number % 3
            cv2.fillPoly(crop_image, [shifted_points], (255, 255, 255))
            cv2.polylines(crop_image, [shifted_points], True, (0, 0, 0), 3)
            cv2.polylines(crop_image, [shifted_points], True, (255, 255, 255), 1)
            cv2.imwrite(os.path.join(target_folder, f"crop_{crop_number}.png"), crop_image)

    def test_build_trueform_and_use_it_for_masks(self, cursor_app, synthetic_project, tmp_path):
        trueform_folder = tmp_path / "trueform_dataset"
        trueform_folder.mkdir()
        self.write_varied_cursor_crops(str(trueform_folder))
        cursor_app.dataset_folder = str(trueform_folder)
        cursor_app.active_preset_var.set("arrow")
        cursor_app.build_trueform_for_active()
        assert "Traceback" not in drain_app_log(cursor_app)
        built_keys = [key for key in cursor_app.trueform_templates if key.startswith("arrow_")]
        assert built_keys
        assert os.path.isfile(trueform_folder / "trueforms" / f"{built_keys[0]}_trueform.png")
        cursor_x, cursor_y = synthetic_project.cursor_positions[4]
        cursor_bbox = (cursor_x, cursor_y, SYNTHETIC_CURSOR_SIZE, SYNTHETIC_CURSOR_SIZE)
        trueform_frame_mask = cursor_app._build_mask_from_bbox(cursor_bbox, synthetic_project.video_frames[4])
        outside_bbox_mask = trueform_frame_mask.copy()
        outside_bbox_mask[cursor_y:cursor_y + SYNTHETIC_CURSOR_SIZE, cursor_x:cursor_x + SYNTHETIC_CURSOR_SIZE] = 0
        assert np.count_nonzero(trueform_frame_mask) > 0 and np.count_nonzero(outside_bbox_mask) == 0
        cursor_app.use_trueform_mask_var.set(False)
        dilated_box_mask = cursor_app._build_mask_from_bbox(cursor_bbox, synthetic_project.video_frames[4])
        assert np.count_nonzero(dilated_box_mask) > SYNTHETIC_CURSOR_SIZE ** 2

    def test_build_trueform_needs_two_images(self, cursor_app, tmp_path):
        cursor_app.dataset_folder = str(tmp_path)
        cursor_app.build_trueform_for_active()
        assert "Need at least 2 images" in drain_app_log(cursor_app)

    def test_add_guided_crop_to_preset(self, cursor_app):
        cursor_app._read_and_show()
        cursor_app.last_guided_bbox = (10, 30, SYNTHETIC_CURSOR_SIZE, SYNTHETIC_CURSOR_SIZE)
        cursor_app.add_guided_crop_to_preset()
        preset_crops = cursor_app.template_presets["default_gauntlet"]
        assert len(preset_crops) == 1 and preset_crops[0].shape == (SYNTHETIC_CURSOR_SIZE, SYNTHETIC_CURSOR_SIZE, 3)

#endregion
