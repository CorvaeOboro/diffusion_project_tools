"""
Workflow tests: sidecar JSON per image, rough-guide refinement, approval -> training dataset,
improvement carried into a later session, legacy migration, batch honoring sidecar guidance,
and the UI (hidden Tk window driven through its real event handlers). All screenshots are
generated inside each test (see conftest SYNTHSHOT / DARKSHOT).
"""
import json
import os
import tkinter as tk
from types import SimpleNamespace

import numpy as np
import pytest

import IMAGE_subject_cropper as subject_cropper
from IMAGE_subject_cropper import (
    ImageAnnotation, SubjectCropperApp, SubjectPredictor, TrainingStore, box_iou, image_content_hash, load_image_bgr,
    load_sidecar, process_image_batch, save_sidecar, sidecar_path_for,
)
from conftest import (
    BANNER_BOX, make_dark_ui_screenshot, make_synthetic_screenshot, write_dark_screenshot_folder, write_screenshot_folder,
)


def rough_guide_for(target_box, shift_x=8, shift_y=-6, shrink=14):
    """A sloppy user guide: offset and slightly cropped versus the true target."""
    return (target_box[0] + shift_x + shrink // 2, target_box[1] + shift_y + shrink // 2, target_box[2] - shrink, target_box[3] - shrink)


#region SIDECAR
class TestSidecarFiles:
    def test_round_trip_next_to_image(self, tmp_path):
        image_path = str(tmp_path / "shot_001.png")
        image_annotation = ImageAnnotation(image_file="shot_001.png", image_hash="abc", image_width=10, image_height=20,
                                           target_hint_box=(1, 2, 3, 4), ignore_boxes=[(5, 6, 7, 8), (0, 0, 2, 2)],
                                           rejected_boxes=[(9, 9, 1, 1)], result_box=(1, 1, 5, 5), result_score=0.7,
                                           result_source="guided")
        save_sidecar(image_path, image_annotation)
        assert sidecar_path_for(image_path) == str(tmp_path / "shot_001.subject_crop.json")
        with open(sidecar_path_for(image_path), encoding="utf-8") as sidecar_file:
            assert json.load(sidecar_file)["ignore_boxes"] == [[5, 6, 7, 8], [0, 0, 2, 2]]
        loaded_annotation = load_sidecar(image_path)
        assert loaded_annotation.target_hint_box == (1, 2, 3, 4) and loaded_annotation.ignore_boxes == [(5, 6, 7, 8), (0, 0, 2, 2)]
        assert loaded_annotation.result_box == (1, 1, 5, 5) and loaded_annotation.has_guidance

    def test_missing_or_corrupt_sidecar_is_none(self, tmp_path):
        assert load_sidecar(str(tmp_path / "none.png")) is None
        (tmp_path / "bad.subject_crop.json").write_text("{not json", encoding="utf-8")
        assert load_sidecar(str(tmp_path / "bad.png")) is None

#endregion


#region GUIDE
class TestGuideRefinement:
    @pytest.mark.parametrize("seed", range(4))
    def test_rough_guide_yields_exact_target_box(self, training_folder, seed):
        screenshot, target_box = make_dark_ui_screenshot(seed)
        guide_box = rough_guide_for(target_box)
        target_prediction = SubjectPredictor(TrainingStore(training_folder)).predict(screenshot, target_hint_box=guide_box)
        assert target_prediction.guided and target_prediction.target_box == target_box
        assert target_prediction.target_box != guide_box

    def test_guide_overrides_a_wrong_unguided_pick(self, training_folder):
        screenshot, target_box = make_synthetic_screenshot(7, include_banner=True)
        subject_predictor = SubjectPredictor(TrainingStore(training_folder))
        assert box_iou(subject_predictor.predict(screenshot).target_box, BANNER_BOX) > 0.9
        guided_box = subject_predictor.predict(screenshot, target_hint_box=rough_guide_for(target_box, 10, 10, 30)).target_box
        assert box_iou(guided_box, target_box) >= 0.97

    def test_guide_without_any_candidate_is_kept_as_snapped_guide(self, training_folder):
        blank_page = np.full((400, 600, 3), 240, np.uint8)
        target_prediction = SubjectPredictor(TrainingStore(training_folder)).predict(blank_page, target_hint_box=(100, 80, 200, 150))
        assert target_prediction.guided and target_prediction.target_box == (100, 80, 200, 150)

    def test_large_offset_guide_still_finds_picture(self, training_folder):
        screenshot, target_box = make_synthetic_screenshot(2, include_banner=True)
        sloppy_guide = (target_box[0] + 25, target_box[1] + 25, target_box[2] - 30, target_box[3] - 30)
        guided_box = SubjectPredictor(TrainingStore(training_folder)).predict(screenshot, target_hint_box=sloppy_guide).target_box
        assert guided_box == target_box

#endregion


#region LEARN
class TestDatasetAndSessions:
    def test_approved_example_is_written_with_image_copy(self, tmp_path, training_folder):
        screenshot_path, target_box = next(iter(write_dark_screenshot_folder(tmp_path / "shots", [2]).items()))
        training_store = TrainingStore(training_folder)
        subject_predictor = SubjectPredictor(training_store)
        image_hash = image_content_hash(screenshot_path)
        training_store.upsert_example(subject_predictor.build_example(load_image_bgr(screenshot_path), image_hash, screenshot_path,
                                                                      target_box, target_hint_box=rough_guide_for(target_box)),
                                      source_image_path=screenshot_path)
        training_store.save()
        example_json_path = os.path.join(training_folder, "dataset", f"{image_hash}.json")
        with open(example_json_path, encoding="utf-8") as example_file:
            example_data = json.load(example_file)
        assert example_data["target_box"] == list(target_box) and example_data["target_hint_box"] == list(rough_guide_for(target_box))
        copied_image_path = os.path.join(training_folder, "dataset", "images", example_data["image_copy_file"])
        assert image_content_hash(copied_image_path) == image_hash
        os.remove(screenshot_path)
        reloaded_store = TrainingStore(training_folder).load()
        assert reloaded_store.example_image_path(reloaded_store.get_example(image_hash)) == copied_image_path
        training_store.remove_example(image_hash)
        assert not os.path.exists(example_json_path) and not os.path.exists(copied_image_path)

    def test_learning_carries_into_a_new_session(self, tmp_path, training_folder):
        """Session 1 approves a few results; a later session predicts better on new screenshots."""
        held_out_seeds = range(300, 320)

        def held_out_hits(subject_predictor):
            hit_count = 0
            for seed in held_out_seeds:
                screenshot, target_box = make_synthetic_screenshot(seed, include_banner=True)
                predicted_box = subject_predictor.predict(screenshot).target_box
                hit_count += bool(predicted_box) and box_iou(predicted_box, target_box) >= 0.9
            return hit_count

        hits_before = held_out_hits(SubjectPredictor(TrainingStore(training_folder).load()))
        first_session_store = TrainingStore(training_folder).load()
        first_session_predictor = SubjectPredictor(first_session_store)
        for screenshot_path, target_box in write_screenshot_folder(tmp_path / "session1", range(3), include_banner=True).items():
            guided_box = first_session_predictor.predict(load_image_bgr(screenshot_path), target_hint_box=rough_guide_for(target_box)).target_box
            first_session_store.upsert_example(first_session_predictor.build_example(
                load_image_bgr(screenshot_path), image_content_hash(screenshot_path), screenshot_path, guided_box,
                target_hint_box=rough_guide_for(target_box)), source_image_path=screenshot_path)
        assert first_session_store.retrain()
        first_session_store.save()
        later_session_predictor = SubjectPredictor(TrainingStore(training_folder).load())
        assert later_session_predictor.training_store.scorer.is_trained
        hits_after = held_out_hits(later_session_predictor)
        assert hits_after >= hits_before and hits_after >= len(held_out_seeds) - 1

    def test_legacy_examples_migrate_and_refine_when_image_appears(self, tmp_path, training_folder):
        screenshot_path, target_box = next(iter(write_dark_screenshot_folder(tmp_path / "shots", [3]).items()))
        image_hash = image_content_hash(screenshot_path)
        legacy_rough_box = rough_guide_for(target_box)
        os.makedirs(training_folder)
        with open(os.path.join(training_folder, "subject_cropper_examples.json"), "w", encoding="utf-8") as legacy_file:
            json.dump({"feature_version": 1, "examples": {image_hash: {
                "image_hash": image_hash, "image_path": "C:/gone/elsewhere.png", "image_width": 1280, "image_height": 720,
                "target_box": list(legacy_rough_box), "ignore_boxes": [], "rejected_boxes": [],
                "positive_features": [[0.0] * 18], "negative_features": [], "feature_version": 1}}}, legacy_file)
        migrated_store = TrainingStore(training_folder).load()
        assert os.path.isfile(os.path.join(training_folder, "subject_cropper_examples.json.migrated"))
        assert len(migrated_store.stale_examples()) == 1
        subject_predictor = SubjectPredictor(migrated_store)
        assert subject_predictor.refresh_stale_examples() == 0
        assert migrated_store.adopt_image_for_example(image_hash, screenshot_path)
        assert subject_predictor.refresh_stale_examples() == 1
        refined_example = migrated_store.get_example(image_hash)
        assert refined_example.target_box == target_box and refined_example.target_hint_box == legacy_rough_box
        assert refined_example.target_source == "refined_legacy" and migrated_store.stale_examples() == []

#endregion


#region BATCH
class TestBatchWithSidecars:
    def test_batch_writes_sidecars_and_honors_guidance(self, tmp_path, training_folder):
        target_boxes_by_path = write_screenshot_folder(tmp_path / "shots", range(3), include_banner=True)
        guided_path = sorted(target_boxes_by_path)[0]
        save_sidecar(guided_path, ImageAnnotation(image_file=os.path.basename(guided_path), ignore_boxes=[BANNER_BOX],
                                                  target_hint_box=rough_guide_for(target_boxes_by_path[guided_path])))
        batch_results = process_image_batch(sorted(target_boxes_by_path), str(tmp_path / "out"), SubjectPredictor(TrainingStore(training_folder)))
        results_by_path = {batch_result.image_path: batch_result for batch_result in batch_results}
        assert box_iou(results_by_path[guided_path].target_box, target_boxes_by_path[guided_path]) >= 0.97
        for screenshot_path in target_boxes_by_path:
            screenshot_annotation = load_sidecar(screenshot_path)
            assert screenshot_annotation.result_box == results_by_path[screenshot_path].target_box
            assert screenshot_annotation.image_hash == image_content_hash(screenshot_path)
        assert load_sidecar(guided_path).ignore_boxes == [BANNER_BOX] and load_sidecar(guided_path).result_source == "guided"

    def test_approved_sidecar_box_is_reused(self, tmp_path, training_folder):
        screenshot_path, _ = next(iter(write_screenshot_folder(tmp_path / "shots", [4]).items()))
        save_sidecar(screenshot_path, ImageAnnotation(image_file="x", image_hash=image_content_hash(screenshot_path),
                                                      result_box=(5, 5, 50, 40), approved=True, result_source="approved"))
        batch_result = process_image_batch([screenshot_path], str(tmp_path / "out"), SubjectPredictor(TrainingStore(training_folder)))[0]
        assert batch_result.target_box == (5, 5, 50, 40) and batch_result.target_score == 1.0

    def test_sidecar_of_changed_image_loses_its_approval(self, tmp_path, training_folder):
        screenshot_path, target_box = next(iter(write_screenshot_folder(tmp_path / "shots", [5]).items()))
        save_sidecar(screenshot_path, ImageAnnotation(image_file="x", image_hash="different-content", result_box=(5, 5, 50, 40), approved=True))
        batch_result = process_image_batch([screenshot_path], str(tmp_path / "out"), SubjectPredictor(TrainingStore(training_folder)))[0]
        assert box_iou(batch_result.target_box, target_box) >= 0.9 and not load_sidecar(screenshot_path).approved

#endregion


#region UI
@pytest.fixture
def cropper_app(tmp_path, training_folder):
    tk_root = tk.Tk()
    tk_root.withdraw()
    app_instance = SubjectCropperApp(tk_root, training_folder)
    target_boxes_by_path = write_screenshot_folder(tmp_path / "shots", range(4), include_banner=True)
    app_instance.output_folder_var.set(str(tmp_path / "crops"))
    app_instance.load_image_paths(sorted(target_boxes_by_path))
    app_instance.test_target_boxes = [target_boxes_by_path[path] for path in sorted(target_boxes_by_path)]
    yield app_instance
    if app_instance._batch_thread is not None:
        app_instance._batch_cancel_event.set()
        app_instance._batch_thread.join(60)
    tk_root.destroy()


def canvas_event(cropper_app, image_x, image_y):
    offset_x, offset_y = cropper_app.display_offset
    return SimpleNamespace(x=offset_x + image_x * cropper_app.display_scale, y=offset_y + image_y * cropper_app.display_scale)


def drag_box_on_canvas(cropper_app, box):
    cropper_app._on_canvas_press(canvas_event(cropper_app, box[0], box[1]))
    cropper_app._on_canvas_drag(canvas_event(cropper_app, box[0] + box[2] / 2, box[1] + box[3] / 2))
    cropper_app._on_canvas_release(canvas_event(cropper_app, box[0] + box[2], box[1] + box[3]))


class TestCropperUi:
    def test_loading_shows_tool_box_without_writing_a_sidecar(self, cropper_app):
        assert cropper_app.current_image_index == 0 and cropper_app.current_annotation.result_box is not None
        assert cropper_app.image_listbox.size() == 4 and cropper_app.image_listbox.get(0).startswith("[ ] ")
        assert not os.path.exists(sidecar_path_for(cropper_app.current_image_path))
        assert "built-in rules only" in cropper_app.model_status_label.cget("text")

    def test_rough_guide_drag_is_saved_and_refined_separately(self, cropper_app):
        target_box = cropper_app.test_target_boxes[0]
        guide_box = rough_guide_for(target_box, 6, 5, 20)
        cropper_app.tool_mode_var.set("guide")
        drag_box_on_canvas(cropper_app, guide_box)
        image_annotation = cropper_app.current_annotation
        assert box_iou(image_annotation.target_hint_box, guide_box) >= 0.97
        assert box_iou(image_annotation.result_box, target_box) >= 0.97 and image_annotation.result_source == "guided"
        saved_annotation = load_sidecar(cropper_app.current_image_path)
        assert saved_annotation.target_hint_box == image_annotation.target_hint_box and saved_annotation.result_box == image_annotation.result_box
        assert cropper_app.image_listbox.get(0).startswith("[g] ")
        assert {"GUIDE", "TOOL"} <= {cropper_app.image_canvas.itemcget(item_id, "text")
                                     for item_id in cropper_app.image_canvas.find_withtag("overlay")
                                     if cropper_app.image_canvas.type(item_id) == "text"}

    def test_exact_guide_option_crops_the_guide(self, cropper_app):
        guide_box = rough_guide_for(cropper_app.test_target_boxes[0])
        cropper_app.use_guide_exactly_var.set(True)
        cropper_app.set_target_hint(guide_box)
        assert cropper_app.current_annotation.result_box == guide_box and cropper_app.current_annotation.result_source == "exact_guide"

    def test_multiple_ignore_regions_autosave_and_undo(self, cropper_app):
        cropper_app.tool_mode_var.set("ignore")
        drag_box_on_canvas(cropper_app, BANNER_BOX)
        drag_box_on_canvas(cropper_app, (20, 90, 150, 300))
        assert len(load_sidecar(cropper_app.current_image_path).ignore_boxes) == 2
        assert box_iou(cropper_app.current_annotation.result_box, BANNER_BOX) < 0.5
        cropper_app.undo_last_action()
        assert len(load_sidecar(cropper_app.current_image_path).ignore_boxes) == 1

    def test_approve_saves_crop_dataset_and_trains_for_later_sessions(self, cropper_app, training_folder):
        for image_index in range(2):
            cropper_app.set_target_hint(rough_guide_for(cropper_app.test_target_boxes[image_index]))
            final_box = cropper_app.current_annotation.result_box
            approved_path = cropper_app.current_image_path
            cropper_app.approve_and_next()
            crop_bgr = load_image_bgr(subject_cropper.crop_output_path(cropper_app.output_folder_var.get(), approved_path))
            assert (crop_bgr.shape[1], crop_bgr.shape[0]) == final_box[2:]
            approved_annotation = load_sidecar(approved_path)
            assert approved_annotation.approved and approved_annotation.result_box == final_box
        assert cropper_app.current_image_index == 2 and cropper_app.image_listbox.get(0).startswith("[x] ")
        assert cropper_app.training_store.scorer.is_trained and "trained on 2" in cropper_app.model_status_label.cget("text")
        assert len([name for name in os.listdir(os.path.join(training_folder, "dataset", "images"))]) == 2
        later_session_store = TrainingStore(training_folder).load()
        assert later_session_store.scorer.is_trained and len(later_session_store.examples_by_hash) == 2

    def test_reopening_restores_guidance_and_approval(self, cropper_app):
        cropper_app.add_ignore_box(BANNER_BOX)
        cropper_app.set_target_hint(rough_guide_for(cropper_app.test_target_boxes[0]))
        cropper_app.approve_current()
        approved_box = cropper_app.current_annotation.result_box
        cropper_app.step_image(1)
        cropper_app.step_image(-1)
        assert cropper_app.current_annotation.approved and cropper_app.current_annotation.result_box == approved_box
        assert cropper_app.current_annotation.ignore_boxes == [BANNER_BOX]
        cropper_app.forget_approval()
        assert cropper_app.training_store.get_example(cropper_app.current_image_hash) is None
        assert not load_sidecar(cropper_app.current_image_path).approved and load_sidecar(cropper_app.current_image_path).ignore_boxes == [BANNER_BOX]

    def test_guidance_change_after_approval_requires_reapproval(self, cropper_app):
        cropper_app.approve_current()
        cropper_app.add_ignore_box((20, 90, 150, 300))
        assert not cropper_app.current_annotation.approved and not load_sidecar(cropper_app.current_image_path).approved

    def test_right_click_rejects_tool_box_and_deletes_ignore(self, cropper_app):
        tool_box = cropper_app.current_annotation.result_box
        cropper_app._on_canvas_right_click(canvas_event(cropper_app, tool_box[0] + 5, tool_box[1] + 5))
        assert cropper_app.current_annotation.rejected_boxes == [tool_box]
        assert box_iou(cropper_app.current_annotation.result_box, tool_box) < subject_cropper.REJECTED_EXCLUSION_IOU
        cropper_app.add_ignore_box((900, 600, 60, 60))
        cropper_app._on_canvas_right_click(canvas_event(cropper_app, 910, 610))
        assert cropper_app.current_annotation.ignore_boxes == []
        assert load_sidecar(cropper_app.current_image_path).rejected_boxes == [tool_box]

    def test_pick_mode_sets_guide_from_candidate(self, cropper_app):
        cropper_app.tool_mode_var.set("pick")
        target_box = cropper_app.test_target_boxes[0]
        cropper_app._on_canvas_press(canvas_event(cropper_app, target_box[0] + target_box[2] // 2, target_box[1] + target_box[3] // 2))
        assert cropper_app.current_annotation.target_hint_box is not None
        assert box_iou(cropper_app.current_annotation.result_box, target_box) >= 0.8

    def test_clear_guidance_and_keyboard_shortcuts(self, cropper_app):
        cropper_app.set_target_hint(rough_guide_for(cropper_app.test_target_boxes[0]))
        cropper_app.clear_target_hint()
        assert cropper_app.current_annotation.target_hint_box is None
        cropper_app.add_ignore_box(BANNER_BOX)
        cropper_app.clear_guidance()
        assert not cropper_app.current_annotation.has_guidance
        cropper_app._keyboard_handler(lambda tk_event: cropper_app.tool_mode_var.set("ignore"))(SimpleNamespace(widget=cropper_app.image_canvas))
        assert cropper_app.tool_mode_var.get() == "ignore"
        typed_in_entry = cropper_app._keyboard_handler(lambda tk_event: pytest.fail("shortcut fired inside entry"))
        assert typed_in_entry(SimpleNamespace(widget=tk.Entry(cropper_app.root))) is None

    def test_batch_from_ui_marks_list_and_writes_sidecars(self, cropper_app):
        cropper_app.confidence_threshold_var.set(0.0)
        cropper_app.start_batch()
        cropper_app._batch_thread.join(120)
        cropper_app._pump_batch_messages()
        assert cropper_app._batch_thread is None and "Batch done" in cropper_app.status_text_var.get()
        assert all(load_sidecar(image_path) is not None for image_path in cropper_app.image_paths)
        assert cropper_app.batch_progress_bar.cget("value") == 1000

#endregion
