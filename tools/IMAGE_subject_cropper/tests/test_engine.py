"""
Engine tests: box helpers, image I/O, candidate proposals, margin trimming, edge snapping and
untrained prediction accuracy on synthetic screenshots generated inside each test.
"""
import os

import cv2
import numpy as np
import pytest

import IMAGE_subject_cropper as subject_cropper
from IMAGE_subject_cropper import (
    SubjectPredictor, TrainingStore, box_iou, clamp_box, compute_analysis_maps, crop_image, image_content_hash,
    load_image_bgr, propose_candidate_boxes, save_png_image, scale_box, snap_box_to_edges, trim_background_margins,
)
from conftest import make_synthetic_screenshot


#region BOXES
class TestBoxHelpers:
    def test_iou_identical_disjoint_and_partial(self):
        assert box_iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
        assert box_iou((0, 0, 10, 10), (20, 20, 5, 5)) == 0.0
        assert box_iou((0, 0, 10, 10), (5, 5, 10, 10)) == pytest.approx(25 / 175)

    def test_clamp_keeps_box_inside_image(self):
        assert clamp_box((-5, -5, 20, 20), 10, 10) == (0, 0, 10, 10)
        assert clamp_box((50, 50, 10, 10), 40, 30)[2:] == (1, 1)

    def test_scale_round_trip(self):
        assert scale_box(scale_box((100, 40, 200, 80), 0.5), 2.0) == (100, 40, 200, 80)

    def test_normalize_denormalize_round_trip(self):
        normalized = subject_cropper.normalize_box((100, 50, 200, 100), 1000, 500)
        assert subject_cropper.denormalize_box(normalized, 1000, 500) == (100, 50, 200, 100)

    def test_box_from_corners_any_drag_direction(self):
        assert subject_cropper.box_from_corners(50, 60, 10, 20) == (10, 20, 40, 40)

    def test_longest_true_run(self):
        assert subject_cropper.longest_true_run(np.array([1, 1, 0, 1, 1, 1, 0], bool)) == (3, 6)
        assert subject_cropper.longest_true_run(np.zeros(4, bool)) is None

#endregion


#region IMAGEIO
class TestImageIo:
    def test_png_round_trip_with_unicode_path(self, tmp_path):
        image_bgr = np.random.default_rng(1).integers(0, 256, (20, 30, 3), dtype=np.uint8)
        output_path = str(tmp_path / "\u00fcnic\u00f8de" / "crop.png")
        assert save_png_image(output_path, image_bgr)
        np.testing.assert_array_equal(load_image_bgr(output_path), image_bgr)

    def test_transparent_pixels_become_white(self, tmp_path):
        rgba_image = np.zeros((4, 4, 4), np.uint8)
        rgba_image[:2, :, :3] = (0, 0, 255)
        rgba_image[:2, :, 3] = 255
        cv2.imwrite(str(tmp_path / "alpha.png"), rgba_image)
        loaded_image = load_image_bgr(str(tmp_path / "alpha.png"))
        assert tuple(loaded_image[0, 0]) == (0, 0, 255) and tuple(loaded_image[3, 3]) == (255, 255, 255)

    def test_grayscale_and_unreadable_files(self, tmp_path):
        cv2.imwrite(str(tmp_path / "gray.png"), np.full((5, 5), 77, np.uint8))
        assert load_image_bgr(str(tmp_path / "gray.png")).shape == (5, 5, 3)
        (tmp_path / "broken.png").write_bytes(b"not an image")
        assert load_image_bgr(str(tmp_path / "broken.png")) is None
        assert load_image_bgr(str(tmp_path / "missing.png")) is None

    def test_content_hash_follows_content_not_name(self, tmp_path):
        (tmp_path / "a.png").write_bytes(b"same bytes")
        (tmp_path / "b.png").write_bytes(b"same bytes")
        (tmp_path / "c.png").write_bytes(b"other bytes")
        assert image_content_hash(str(tmp_path / "a.png")) == image_content_hash(str(tmp_path / "b.png"))
        assert image_content_hash(str(tmp_path / "a.png")) != image_content_hash(str(tmp_path / "c.png"))

    def test_crop_is_exact_pixels(self):
        screenshot, target_box = make_synthetic_screenshot(3)
        target_left, target_top, target_width, target_height = target_box
        np.testing.assert_array_equal(crop_image(screenshot, target_box),
                                      screenshot[target_top:target_top + target_height, target_left:target_left + target_width])

    def test_list_images_filters_extensions(self, tmp_path):
        for file_name in ("b.PNG", "a.jpg", "notes.txt", "c.webp"):
            (tmp_path / file_name).write_bytes(b"x")
        assert [os.path.basename(path) for path in subject_cropper.list_images_in_folder(str(tmp_path))] == ["a.jpg", "b.PNG", "c.webp"]

#endregion


#region PROPOSE
class TestProposals:
    @pytest.mark.parametrize("seed", range(6))
    def test_target_is_among_candidates(self, seed):
        screenshot, target_box = make_synthetic_screenshot(seed)
        analysis_maps = compute_analysis_maps(screenshot)
        analysis_target = scale_box(target_box, analysis_maps.analysis_scale)
        assert max(box_iou(candidate_box, analysis_target) for candidate_box in propose_candidate_boxes(analysis_maps)) >= 0.95

    def test_blank_page_has_no_candidates(self):
        assert propose_candidate_boxes(compute_analysis_maps(np.full((400, 600, 3), 250, np.uint8))) == []

    def test_large_screenshots_are_analyzed_downscaled(self):
        analysis_maps = compute_analysis_maps(np.zeros((2000, 3000, 3), np.uint8))
        assert max(analysis_maps.analysis_width, analysis_maps.analysis_height) == subject_cropper.ANALYSIS_MAX_SIDE_PX

    def test_trim_removes_caption_merged_onto_picture(self):
        screenshot, target_box = make_synthetic_screenshot(5)
        target_left, target_top, target_width, target_height = target_box
        caption_screenshot = screenshot.copy()
        cv2.rectangle(caption_screenshot, (target_left - 2, target_top - 40), (target_left + target_width + 2, target_top - 1), (250, 250, 250), -1)
        cv2.putText(caption_screenshot, "caption text over the picture", (target_left, target_top - 20),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (40, 40, 40), 1, cv2.LINE_AA)
        analysis_maps = compute_analysis_maps(caption_screenshot)
        merged_box = (target_left, target_top - 30, target_width, target_height + 30)
        assert box_iou(trim_background_margins(analysis_maps, merged_box), target_box) >= 0.97

#endregion


#region SNAP
class TestEdgeSnapping:
    def test_snaps_offset_box_onto_picture_edges(self):
        screenshot, target_box = make_synthetic_screenshot(2)
        target_left, target_top, target_width, target_height = target_box
        offset_box = (target_left + 3, target_top - 2, target_width - 5, target_height + 3)
        gray_screenshot = cv2.cvtColor(screenshot, cv2.COLOR_BGR2GRAY)
        assert snap_box_to_edges(gray_screenshot, offset_box) == target_box

    def test_no_clear_edge_leaves_box_unchanged(self):
        assert snap_box_to_edges(np.full((100, 100), 128, np.uint8), (20, 20, 40, 40)) == (20, 20, 40, 40)

#endregion


#region PREDICT
class TestUntrainedPrediction:
    def test_exact_crop_on_plain_screenshots(self, training_folder):
        subject_predictor = SubjectPredictor(TrainingStore(training_folder))
        exact_count = 0
        for seed in range(12):
            screenshot, target_box = make_synthetic_screenshot(seed)
            target_prediction = subject_predictor.predict(screenshot)
            exact_count += target_prediction.target_box == target_box
            assert box_iou(target_prediction.target_box, target_box) >= 0.9, seed
        assert exact_count >= 10

    def test_large_jpeg_screenshot_is_pixel_accurate(self, training_folder):
        screenshot, target_box = make_synthetic_screenshot(17)
        upscale_factor = 2.56
        large_screenshot = cv2.resize(screenshot, None, fx=upscale_factor, fy=upscale_factor, interpolation=cv2.INTER_NEAREST)
        large_screenshot = cv2.imdecode(cv2.imencode(".jpg", large_screenshot, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], cv2.IMREAD_COLOR)
        expected_box = tuple(int(round(value * upscale_factor)) for value in target_box)
        predicted_box = SubjectPredictor(TrainingStore(training_folder)).predict(large_screenshot).target_box
        assert max(abs(predicted - expected) for predicted, expected in zip(predicted_box, expected_box)) <= 2

    def test_candidates_are_ranked_best_first(self, training_folder):
        target_prediction = SubjectPredictor(TrainingStore(training_folder)).predict(make_synthetic_screenshot(4)[0])
        assert target_prediction.candidate_scores == sorted(target_prediction.candidate_scores, reverse=True)
        assert 0.0 <= target_prediction.target_score <= 1.0

    def test_blank_image_predicts_nothing(self, training_folder):
        target_prediction = SubjectPredictor(TrainingStore(training_folder)).predict(np.full((300, 400, 3), 255, np.uint8))
        assert target_prediction.target_box is None and target_prediction.target_score == 0.0

    def test_ignore_and_rejected_regions_are_never_picked(self, training_folder):
        screenshot, target_box = make_synthetic_screenshot(1)
        subject_predictor = SubjectPredictor(TrainingStore(training_folder))
        ignored_prediction = subject_predictor.predict(screenshot, extra_ignore_boxes=[target_box])
        assert all(box_iou(candidate_box, target_box) < 0.5 for candidate_box in ignored_prediction.candidate_boxes)
        rejected_prediction = subject_predictor.predict(screenshot, rejected_boxes=[target_box])
        assert box_iou(rejected_prediction.target_box, target_box) < subject_cropper.REJECTED_EXCLUSION_IOU

#endregion
