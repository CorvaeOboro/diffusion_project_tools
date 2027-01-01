"""
Batch + CLI + UI tests. Screenshot folders are generated per test; the UI runs in a hidden
Tk window and is driven through its real event handlers (canvas press/drag/release etc.).
"""
import csv
import os
import threading

import numpy as np

import IMAGE_subject_cropper as subject_cropper
from IMAGE_subject_cropper import (
    BATCH_REPORT_FILENAME, LOW_CONFIDENCE_SUBFOLDER, SubjectPredictor, TrainingStore, box_iou,
    crop_output_path, image_content_hash, load_image_bgr, process_image_batch,
)
from conftest import write_screenshot_folder


def read_report_rows(output_folder):
    with open(os.path.join(output_folder, BATCH_REPORT_FILENAME), newline="", encoding="utf-8") as report_file:
        return list(csv.DictReader(report_file))


def assert_crop_matches_box(crop_path, screenshot_path, expected_box, minimum_iou=0.9):
    crop_bgr = load_image_bgr(crop_path)
    assert crop_bgr is not None, crop_path
    expected_left, expected_top, expected_width, expected_height = expected_box
    overlap_box = (0, 0, crop_bgr.shape[1], crop_bgr.shape[0])
    assert box_iou(overlap_box, (0, 0, expected_width, expected_height)) >= minimum_iou


#region BATCH
class TestBatchProcessing:
    def test_batch_writes_exact_crops_and_report(self, tmp_path, training_folder):
        target_boxes_by_path = write_screenshot_folder(tmp_path / "shots", range(5))
        (tmp_path / "shots" / "broken.png").write_bytes(b"nope")
        image_paths = sorted(target_boxes_by_path) + [str(tmp_path / "shots" / "broken.png")]
        progress_updates = []
        batch_results = process_image_batch(image_paths, str(tmp_path / "out"), SubjectPredictor(TrainingStore(training_folder)),
                                            confidence_threshold=0.5, progress_callback=lambda *update: progress_updates.append(update[:2]))
        assert progress_updates[-1] == (6, 6)
        results_by_path = {batch_result.image_path: batch_result for batch_result in batch_results}
        assert results_by_path[str(tmp_path / "shots" / "broken.png")].status == "unreadable"
        for screenshot_path, target_box in target_boxes_by_path.items():
            batch_result = results_by_path[screenshot_path]
            assert batch_result.status == "saved" and box_iou(batch_result.target_box, target_box) >= 0.9
            screenshot = load_image_bgr(screenshot_path)
            np.testing.assert_array_equal(load_image_bgr(batch_result.crop_path), subject_cropper.crop_image(screenshot, batch_result.target_box))
        report_rows = read_report_rows(str(tmp_path / "out"))
        assert len(report_rows) == 6 and {row["status"] for row in report_rows} == {"saved", "unreadable"}

    def test_low_confidence_crops_go_to_review_folder(self, tmp_path, training_folder):
        target_boxes_by_path = write_screenshot_folder(tmp_path / "shots", range(2))
        batch_results = process_image_batch(sorted(target_boxes_by_path), str(tmp_path / "out"),
                                            SubjectPredictor(TrainingStore(training_folder)), confidence_threshold=1.01)
        assert {batch_result.status for batch_result in batch_results} == {"low_confidence"}
        assert all(os.path.dirname(batch_result.crop_path).endswith(LOW_CONFIDENCE_SUBFOLDER) for batch_result in batch_results)

    def test_taught_screenshot_uses_its_saved_box(self, tmp_path, training_folder):
        screenshot_path, _ = next(iter(write_screenshot_folder(tmp_path / "shots", [3]).items()))
        training_store = TrainingStore(training_folder)
        taught_box = (10, 10, 100, 60)
        training_store.upsert_example(SubjectPredictor(training_store).build_example(
            load_image_bgr(screenshot_path), image_content_hash(screenshot_path), screenshot_path, target_box=taught_box))
        batch_result = process_image_batch([screenshot_path], str(tmp_path / "out"), SubjectPredictor(training_store))[0]
        assert batch_result.target_box == taught_box and batch_result.target_score == 1.0

    def test_cancel_stops_batch(self, tmp_path, training_folder):
        target_boxes_by_path = write_screenshot_folder(tmp_path / "shots", range(3))
        cancel_event = threading.Event()
        cancel_event.set()
        assert process_image_batch(sorted(target_boxes_by_path), str(tmp_path / "out"), SubjectPredictor(TrainingStore(training_folder)),
                                   cancel_event=cancel_event) == []

    def test_command_line_batch(self, tmp_path, training_folder, capsys):
        target_boxes_by_path = write_screenshot_folder(tmp_path / "shots", range(3))
        assert subject_cropper.main(["--batch", str(tmp_path / "shots"), "--output", str(tmp_path / "out"),
                                     "--training-folder", training_folder]) == 0
        for screenshot_path, target_box in target_boxes_by_path.items():
            assert_crop_matches_box(crop_output_path(str(tmp_path / "out"), screenshot_path), screenshot_path, target_box)
        assert "3 confident" in capsys.readouterr().out

#endregion
