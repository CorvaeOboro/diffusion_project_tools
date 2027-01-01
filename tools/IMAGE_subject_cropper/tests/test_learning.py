"""
Learning tests: scorer fitting/serialization, example building, the training store (JSON
round trip, same-size ignore templates, layout prior) and the effect of teaching on held-out
synthetic screenshots that contain a photo-like decoy banner.
"""
import json

import numpy as np
import pytest

from IMAGE_subject_cropper import (
    FEATURE_NAMES, MIN_TARGET_IMAGES_TO_TRAIN, SubjectPredictor, TargetScorer, TrainingStore, box_iou,
)
from conftest import BANNER_BOX, make_synthetic_screenshot

HELD_OUT_SEEDS = range(200, 230)


def count_exact_hits(subject_predictor, seeds, include_banner=True):
    hit_count = 0
    for seed in seeds:
        screenshot, target_box = make_synthetic_screenshot(seed, include_banner=include_banner)
        predicted_box = subject_predictor.predict(screenshot).target_box
        hit_count += bool(predicted_box) and box_iou(predicted_box, target_box) >= 0.9
    return hit_count


def teach_targets(training_store, seeds, include_banner=True):
    subject_predictor = SubjectPredictor(training_store)
    for seed in seeds:
        screenshot, target_box = make_synthetic_screenshot(seed, include_banner=include_banner)
        training_store.upsert_example(subject_predictor.build_example(screenshot, f"hash{seed}", f"shot_{seed}.png", target_box=target_box))
    return subject_predictor


#region SCORER
class TestTargetScorer:
    def test_untrained_scorer_uses_heuristic_only(self):
        target_scorer = TargetScorer()
        feature_matrix = np.random.default_rng(0).random((5, len(FEATURE_NAMES)))
        assert not target_scorer.is_trained and target_scorer.learned_blend_weight == 0.0
        np.testing.assert_allclose(target_scorer.score(feature_matrix), target_scorer.heuristic_probabilities(feature_matrix))

    def test_fit_separates_classes_and_blend_grows_with_examples(self):
        random_generator = np.random.default_rng(1)
        negative_rows = random_generator.normal(0, 1, (60, len(FEATURE_NAMES)))
        positive_rows = random_generator.normal(0, 1, (10, len(FEATURE_NAMES)))
        positive_rows[:, 0] += 4.0
        target_scorer = TargetScorer()
        assert target_scorer.fit(np.vstack([positive_rows, negative_rows]), np.r_[np.ones(10), np.zeros(60)], trained_image_count=3)
        learned_scores = target_scorer.learned_probabilities(np.vstack([positive_rows, negative_rows]))
        assert learned_scores[:10].min() > learned_scores[10:].max()
        first_blend = target_scorer.learned_blend_weight
        target_scorer.trained_image_count = 30
        assert target_scorer.learned_blend_weight > first_blend

    def test_fit_needs_both_classes(self):
        assert not TargetScorer().fit(np.ones((4, len(FEATURE_NAMES))), np.ones(4), 1)

    def test_serialization_round_trip(self):
        target_scorer = TargetScorer()
        target_scorer.fit(np.random.default_rng(2).random((20, len(FEATURE_NAMES))), np.r_[np.ones(5), np.zeros(15)], 4)
        restored_scorer = TargetScorer.from_dict(json.loads(json.dumps(target_scorer.to_dict())))
        probe_rows = np.random.default_rng(3).random((6, len(FEATURE_NAMES)))
        np.testing.assert_allclose(restored_scorer.score(probe_rows), target_scorer.score(probe_rows))

    def test_model_with_other_feature_version_is_ignored(self):
        target_scorer = TargetScorer()
        target_scorer.fit(np.random.default_rng(4).random((20, len(FEATURE_NAMES))), np.r_[np.ones(5), np.zeros(15)], 4)
        stale_model = target_scorer.to_dict()
        stale_model["feature_version"] = -1
        assert not TargetScorer.from_dict(stale_model).is_trained

#endregion


#region EXAMPLES
class TestBuildExample:
    def test_target_example_has_positive_and_negative_rows(self, training_folder):
        screenshot, target_box = make_synthetic_screenshot(7, include_banner=True)
        image_example = SubjectPredictor(TrainingStore(training_folder)).build_example(screenshot, "hash", "shot.png", target_box=target_box)
        assert image_example.target_box == target_box
        assert len(image_example.positive_features) >= 1 and len(image_example.negative_features) >= 3
        assert all(len(feature_row) == len(FEATURE_NAMES) for feature_row in image_example.positive_features + image_example.negative_features)

    def test_ignore_only_example_labels_only_ignored_candidates_negative(self, training_folder):
        screenshot, _ = make_synthetic_screenshot(8, include_banner=True)
        image_example = SubjectPredictor(TrainingStore(training_folder)).build_example(screenshot, "hash", "shot.png", ignore_boxes=[BANNER_BOX])
        ignore_column = FEATURE_NAMES.index("ignore_overlap")
        assert image_example.positive_features == [] and image_example.negative_features
        assert all(feature_row[ignore_column] >= 0.5 for feature_row in image_example.negative_features)

    def test_rejected_boxes_become_negatives(self, training_folder):
        screenshot, target_box = make_synthetic_screenshot(9)
        image_example = SubjectPredictor(TrainingStore(training_folder)).build_example(screenshot, "hash", "shot.png", rejected_boxes=[target_box])
        assert len(image_example.negative_features) >= 1
        assert image_example.negative_features[0][FEATURE_NAMES.index("rejected_overlap")] == pytest.approx(1.0)

#endregion


#region STORE
class TestTrainingStore:
    def test_save_and_load_round_trip(self, training_folder):
        training_store = TrainingStore(training_folder)
        teach_targets(training_store, range(3))
        assert training_store.retrain()
        training_store.save()
        reloaded_store = TrainingStore(training_folder).load()
        assert set(reloaded_store.examples_by_hash) == {"hash0", "hash1", "hash2"}
        assert reloaded_store.get_example("hash1").target_box == training_store.get_example("hash1").target_box
        assert reloaded_store.scorer.is_trained and reloaded_store.scorer.trained_image_count == 3
        probe_rows = np.random.default_rng(5).random((4, len(FEATURE_NAMES)))
        np.testing.assert_allclose(reloaded_store.scorer.score(probe_rows), training_store.scorer.score(probe_rows))

    def test_load_missing_folder_is_empty(self, training_folder):
        empty_store = TrainingStore(training_folder).load()
        assert empty_store.examples_by_hash == {} and not empty_store.scorer.is_trained

    def test_retrain_needs_minimum_target_images(self, training_folder):
        training_store = TrainingStore(training_folder)
        teach_targets(training_store, range(MIN_TARGET_IMAGES_TO_TRAIN - 1))
        assert not training_store.retrain() and not training_store.scorer.is_trained
        teach_targets(training_store, [50])
        assert training_store.retrain()

    def test_ignore_templates_only_for_same_pixel_size(self, training_folder):
        training_store = TrainingStore(training_folder)
        screenshot, _ = make_synthetic_screenshot(10, include_banner=True)
        training_store.upsert_example(SubjectPredictor(training_store).build_example(screenshot, "hashA", "a.png", ignore_boxes=[BANNER_BOX]))
        assert training_store.ignore_boxes_for_size(1000, 720) == [BANNER_BOX]
        assert training_store.ignore_boxes_for_size(1000, 720, exclude_hash="hashA") == []
        assert training_store.ignore_boxes_for_size(1280, 720) == []

    def test_layout_prior_uses_matching_aspect_ratio(self, training_folder):
        training_store = TrainingStore(training_folder)
        teach_targets(training_store, [11])
        assert len(training_store.layout_targets_normalized(2000, 1440)) == 1
        assert training_store.layout_targets_normalized(1000, 1000) == []

    def test_remove_example(self, training_folder):
        training_store = TrainingStore(training_folder)
        teach_targets(training_store, [12])
        training_store.remove_example("hash12")
        assert training_store.get_example("hash12") is None and training_store.target_image_count == 0

#endregion


#region TEACHING
class TestTeachingImprovesPredictions:
    def test_taught_targets_beat_decoy_banner(self, training_folder):
        heuristic_hits = count_exact_hits(SubjectPredictor(TrainingStore(training_folder)), HELD_OUT_SEEDS)
        training_store = TrainingStore(training_folder)
        subject_predictor = teach_targets(training_store, range(4))
        assert training_store.retrain()
        taught_hits = count_exact_hits(subject_predictor, HELD_OUT_SEEDS)
        assert taught_hits >= heuristic_hits and taught_hits >= len(HELD_OUT_SEEDS) - 1

    def test_one_ignore_region_transfers_to_same_size_screenshots(self, training_folder):
        training_store = TrainingStore(training_folder)
        subject_predictor = SubjectPredictor(training_store)
        screenshot, _ = make_synthetic_screenshot(0, include_banner=True)
        training_store.upsert_example(subject_predictor.build_example(screenshot, "hash0", "shot_0.png", ignore_boxes=[BANNER_BOX]))
        for seed in HELD_OUT_SEEDS:
            predicted_box = subject_predictor.predict(make_synthetic_screenshot(seed, include_banner=True)[0]).target_box
            assert box_iou(predicted_box, BANNER_BOX) < 0.5, seed

#endregion
