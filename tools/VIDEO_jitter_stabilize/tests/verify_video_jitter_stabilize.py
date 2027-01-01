#region IMPORT
import ctypes
import importlib.machinery
import importlib.util
import json
import sys
import time
import traceback
from pathlib import Path
import tkinter as tk
from unittest.mock import patch

import cv2
import numpy as np
#endregion


#region SETUP
VIDEO_JITTER_STABILIZE_TOOL_DIR = Path(__file__).resolve().parents[1]
VIDEO_JITTER_STABILIZE_TEST_OUTPUT_DIR = VIDEO_JITTER_STABILIZE_TOOL_DIR / "tests" / "ui_test_output" / "backend_verification"
VIDEO_JITTER_STABILIZE_TEST_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(VIDEO_JITTER_STABILIZE_TOOL_DIR))

if sys.platform == "win32":
    ctypes.windll.user32.SetProcessDPIAware()

import VIDEO_jitter_stabilize as video_jitter_stabilize_module
#endregion


#region VIDEO
def create_video_jitter_verification_video(verification_video_path: Path) -> dict:
    verification_frame_width = 128
    verification_frame_height = 96
    verification_frame_count = 48
    verification_video_fps = 12.0
    random_number_generator = np.random.default_rng(12345)
    verification_base_frame = random_number_generator.integers(
        0,
        256,
        (verification_frame_height, verification_frame_width, 3),
        dtype=np.uint8,
    )

    video_writer_fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    verification_video_writer = cv2.VideoWriter(
        str(verification_video_path),
        video_writer_fourcc,
        verification_video_fps,
        (verification_frame_width, verification_frame_height),
    )
    if not verification_video_writer.isOpened():
        raise RuntimeError(f"Could not create verification video: {verification_video_path}")

    for verification_frame_index in range(verification_frame_count):
        verification_shift_x = 0.0
        verification_shift_y = 0.0
        if verification_frame_index == 15:
            verification_shift_x = 5.0
            verification_shift_y = -2.0
        elif verification_frame_index == 16:
            verification_shift_x = -5.0
            verification_shift_y = 2.0
        translation_matrix = np.array([[1, 0, verification_shift_x], [0, 1, verification_shift_y]], dtype=np.float32)
        verification_frame_array = cv2.warpAffine(
            verification_base_frame,
            translation_matrix,
            (verification_frame_width, verification_frame_height),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        verification_video_writer.write(verification_frame_array)
    verification_video_writer.release()

    verification_video_capture = cv2.VideoCapture(str(verification_video_path))
    if not verification_video_capture.isOpened():
        raise RuntimeError(f"Could not reopen verification video: {verification_video_path}")
    verification_video_metadata = {
        "path": str(verification_video_path),
        "frame_count": int(verification_video_capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0),
        "fps": float(verification_video_capture.get(cv2.CAP_PROP_FPS) or 0.0),
        "width": int(verification_video_capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
        "height": int(verification_video_capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0),
    }
    verification_video_capture.release()
    return verification_video_metadata
#endregion


#region UIUTIL
def iter_video_jitter_widget_tree(root_widget):
    for child_widget in root_widget.winfo_children():
        yield child_widget
        yield from iter_video_jitter_widget_tree(child_widget)


def find_video_jitter_numeric_entry(root_widget, target_numeric_variable):
    target_numeric_variable_name = str(target_numeric_variable)
    for child_widget in iter_video_jitter_widget_tree(root_widget):
        try:
            if child_widget.winfo_class() == "TEntry" and str(child_widget.cget("textvariable")) == target_numeric_variable_name:
                return child_widget
        except tk.TclError:
            continue
    return None


def find_video_jitter_sign_flip_toggle(root_widget):
    for child_widget in iter_video_jitter_widget_tree(root_widget):
        try:
            if child_widget.winfo_class() == "Checkbutton" and str(child_widget.cget("text")) == "Sign Flip Check":
                return child_widget
        except tk.TclError:
            continue
    return None


def canonical_motion_profile_signature(frame_motion_profiles: dict) -> dict:
    return {
        int(frame_index): (
            round(float(frame_motion_profile.get("dx", 0.0)), 10),
            round(float(frame_motion_profile.get("dy", 0.0)), 10),
            round(float(frame_motion_profile.get("mag", 0.0)), 10),
            round(float(frame_motion_profile.get("resp", 0.0)), 10),
        )
        for frame_index, frame_motion_profile in frame_motion_profiles.items()
    }
#endregion


#region VERIFY
def run_video_jitter_stabilize_verification():
    verification_timestamp = time.strftime("%Y%m%d%H%M%S")
    verification_case_directory = VIDEO_JITTER_STABILIZE_TEST_OUTPUT_DIR / f"jitter_case_{verification_timestamp}"
    verification_case_directory.mkdir(parents=True, exist_ok=True)
    verification_video_path = verification_case_directory / "jitter_verification_input.mp4"
    verification_export_path = verification_case_directory / "jitter_verification_export.mp4"
    verification_report_path = verification_case_directory / "jitter_verification_report.json"
    verification_report = {
        "timestamp": verification_timestamp,
        "checks": {},
        "errors": [],
    }
    verification_root_window = None
    video_readers_to_release = []
    try:
        verification_video_metadata = create_video_jitter_verification_video(verification_video_path)
        verification_report["video"] = verification_video_metadata
        if verification_video_metadata["frame_count"] != 48:
            raise AssertionError(f"Unexpected verification frame count: {verification_video_metadata['frame_count']}")

        verification_root_window = tk.Tk()
        verification_root_window.withdraw()
        verification_root_window.geometry("1280x800")
        video_jitter_stabilize_app = video_jitter_stabilize_module.VideoJitterStabilizeApp(verification_root_window)
        verification_root_window.update_idletasks()
        verification_report["checks"]["ui_instantiation"] = True

        verification_ttk_style = video_jitter_stabilize_module.ttk.Style(verification_root_window)
        sign_flip_toggle_widget = find_video_jitter_sign_flip_toggle(verification_root_window)
        if sign_flip_toggle_widget is None:
            raise AssertionError("Could not locate Sign Flip Check toggle")
        verification_report["checks"]["ui_style"] = {
            "log_background": video_jitter_stabilize_app.processing_log_text.cget("bg"),
            "log_foreground": video_jitter_stabilize_app.processing_log_text.cget("fg"),
            "entry_fieldbackground": verification_ttk_style.lookup("TEntry", "fieldbackground"),
            "static_label_foreground": verification_ttk_style.lookup("Dark.TLabel", "foreground"),
            "transport_button_background": verification_ttk_style.lookup("transport.TButton", "background"),
            "analysis_button_background": verification_ttk_style.lookup("analysis.TButton", "background"),
            "useredit_button_background": verification_ttk_style.lookup("useredit.TButton", "background"),
            "scrollbar_background": verification_ttk_style.lookup("TScrollbar", "background"),
            "scrollbar_trough": verification_ttk_style.lookup("TScrollbar", "troughcolor"),
            "toggle_initial_background": str(sign_flip_toggle_widget.cget("bg")),
            "toggle_initial_foreground": str(sign_flip_toggle_widget.cget("fg")),
        }
        expected_ui_style_values = {
            "log_background": "#000000",
            "log_foreground": "#d3d3d3",
            "entry_fieldbackground": "#000000",
            "static_label_foreground": "#b8b8b8",
            "transport_button_background": "#3d5c42",
            "analysis_button_background": "#3a5070",
            "useredit_button_background": "#57446e",
            "scrollbar_background": "#1e90ff",
            "scrollbar_trough": "#161616",
            "toggle_initial_background": "#2e7d42",
            "toggle_initial_foreground": "#7cc4ff",
        }
        for ui_style_key, expected_ui_style_value in expected_ui_style_values.items():
            actual_ui_style_value = verification_report["checks"]["ui_style"][ui_style_key]
            if str(actual_ui_style_value).lower() != expected_ui_style_value.lower():
                raise AssertionError(f"Unexpected {ui_style_key}: {actual_ui_style_value!r} != {expected_ui_style_value!r}")

        video_jitter_stabilize_app.sign_flip_check_variable.set(False)
        verification_root_window.update_idletasks()
        toggle_disabled_background = str(sign_flip_toggle_widget.cget("bg"))
        video_jitter_stabilize_app.sign_flip_check_variable.set(True)
        verification_root_window.update_idletasks()
        toggle_enabled_background = str(sign_flip_toggle_widget.cget("bg"))
        verification_report["checks"]["toggle_colors"] = {
            "disabled": toggle_disabled_background,
            "enabled": toggle_enabled_background,
        }
        if toggle_disabled_background.lower() != "#7a3232" or toggle_enabled_background.lower() != "#2e7d42":
            raise AssertionError(f"Unexpected toggle colors: {verification_report['checks']['toggle_colors']}")

        # Numeric input validation: clamp out-of-range values and revert invalid input.
        display_scale_entry = find_video_jitter_numeric_entry(verification_root_window, video_jitter_stabilize_app.display_scale_variable)
        motion_window_entry = find_video_jitter_numeric_entry(verification_root_window, video_jitter_stabilize_app.motion_window_variable)
        if display_scale_entry is None or motion_window_entry is None:
            raise AssertionError("Could not locate validated numeric entries")
        video_jitter_stabilize_app.display_scale_variable.set(9.0)
        display_scale_entry.event_generate("<FocusOut>")
        verification_root_window.update_idletasks()
        display_scale_clamped_value = float(video_jitter_stabilize_app.display_scale_variable.get())
        video_jitter_stabilize_app.display_scale_variable.set("not-a-number")
        display_scale_entry.event_generate("<FocusOut>")
        verification_root_window.update_idletasks()
        display_scale_reverted_value = float(video_jitter_stabilize_app.display_scale_variable.get())
        video_jitter_stabilize_app.motion_window_variable.set(1)
        motion_window_entry.event_generate("<FocusOut>")
        verification_root_window.update_idletasks()
        motion_window_clamped_value = int(video_jitter_stabilize_app.motion_window_variable.get())
        verification_report["checks"]["numeric_validation"] = {
            "display_scale_clamped": display_scale_clamped_value,
            "display_scale_reverted": display_scale_reverted_value,
            "motion_window_clamped": motion_window_clamped_value,
        }
        if display_scale_clamped_value != 2.0 or display_scale_reverted_value != 2.0 or motion_window_clamped_value != 3:
            raise AssertionError(f"Unexpected numeric validation result: {verification_report['checks']['numeric_validation']}")
        video_jitter_stabilize_app.display_scale_variable.set(0.75)
        video_jitter_stabilize_app.motion_window_variable.set(9)
        verification_root_window.update_idletasks()

        # Load the backup implementation for exact backend behavior comparisons.
        backup_video_jitter_path = VIDEO_JITTER_STABILIZE_TOOL_DIR / "VIDEO_jitter_stabilize.py.bak_style_update"
        if not backup_video_jitter_path.exists():
            raise AssertionError(f"Missing backup implementation: {backup_video_jitter_path}")
        backup_module_loader = importlib.machinery.SourceFileLoader("video_jitter_stabilize_style_backup", str(backup_video_jitter_path))
        backup_module_spec = importlib.util.spec_from_loader(backup_module_loader.name, backup_module_loader)
        backup_video_jitter_module = importlib.util.module_from_spec(backup_module_spec)
        backup_module_loader.exec_module(backup_video_jitter_module)

        # Compare stateless math helpers exactly.
        helper_random_generator = np.random.default_rng(9876)
        helper_base_frame = helper_random_generator.integers(0, 256, (96, 128, 3), dtype=np.uint8)
        helper_shifted_frame = backup_video_jitter_module.warp_translate(helper_base_frame, 2.5, -1.25)
        helper_base_gray = cv2.cvtColor(helper_base_frame, cv2.COLOR_BGR2GRAY)
        helper_shifted_gray = cv2.cvtColor(helper_shifted_frame, cv2.COLOR_BGR2GRAY)
        legacy_hann_window = backup_video_jitter_module.hann2d((48, 64))
        updated_hann_window = video_jitter_stabilize_module.create_video_jitter_hann_window((48, 64))
        legacy_translation = backup_video_jitter_module.estimate_translation_phasecorr(helper_base_gray, helper_shifted_gray)
        updated_translation = video_jitter_stabilize_module.estimate_video_jitter_translation(helper_base_gray, helper_shifted_gray)
        legacy_warped_frame = backup_video_jitter_module.warp_translate(helper_base_frame, 3.25, -2.5)
        updated_warped_frame = video_jitter_stabilize_module.warp_video_jitter_frame_by_translation(helper_base_frame, 3.25, -2.5)
        verification_report["checks"]["helper_comparison"] = {
            "hann_equal": bool(np.array_equal(legacy_hann_window, updated_hann_window)),
            "legacy_translation": [float(v) for v in legacy_translation],
            "updated_translation": [float(v) for v in updated_translation],
            "translation_close": bool(np.allclose(legacy_translation, updated_translation, rtol=0.0, atol=1e-9)),
            "warp_equal": bool(np.array_equal(legacy_warped_frame, updated_warped_frame)),
        }
        if not all((
            verification_report["checks"]["helper_comparison"]["hann_equal"],
            verification_report["checks"]["helper_comparison"]["translation_close"],
            verification_report["checks"]["helper_comparison"]["warp_equal"],
        )):
            raise AssertionError("Helper behavior changed compared with backup")

        # Open the same generated video in both implementations.
        legacy_video_jitter_app = backup_video_jitter_module.VideoJitterStabilizeApp(verification_root_window)
        with patch.object(video_jitter_stabilize_module.filedialog, "askopenfilename", return_value=str(verification_video_path)):
            video_jitter_stabilize_app.open_video_file()
        with patch.object(backup_video_jitter_module.filedialog, "askopenfilename", return_value=str(verification_video_path)):
            legacy_video_jitter_app.open_video()
        video_readers_to_release.extend([video_jitter_stabilize_app.video_reader, legacy_video_jitter_app.reader])
        verification_root_window.update_idletasks()
        verification_report["checks"]["video_load"] = {
            "updated_frame_count": video_jitter_stabilize_app.video_reader.frame_count,
            "legacy_frame_count": legacy_video_jitter_app.reader.frame_count,
            "updated_fps": video_jitter_stabilize_app.video_reader.frames_per_second,
            "legacy_fps": legacy_video_jitter_app.reader.fps,
        }
        if video_jitter_stabilize_app.video_reader.frame_count != 48 or legacy_video_jitter_app.reader.frame_count != 48:
            raise AssertionError(f"Unexpected video load result: {verification_report['checks']['video_load']}")

        # Compute and compare motion profiles.
        legacy_video_jitter_app.compute_motion_profile()
        video_jitter_stabilize_app.compute_motion_profile()
        verification_root_window.update_idletasks()
        legacy_motion_signature = canonical_motion_profile_signature(legacy_video_jitter_app.motion)
        updated_motion_signature = canonical_motion_profile_signature(video_jitter_stabilize_app.frame_motion_profiles)
        verification_report["checks"]["motion_comparison"] = {
            "legacy_count": len(legacy_motion_signature),
            "updated_count": len(updated_motion_signature),
            "profiles_equal": legacy_motion_signature == updated_motion_signature,
        }
        if len(updated_motion_signature) != 48 or legacy_motion_signature != updated_motion_signature:
            raise AssertionError("Motion profile changed compared with backup")

        # Detect and compare bad-frame sets.
        legacy_video_jitter_app.detect_jitter_events()
        legacy_bad_frame_indices = set(legacy_video_jitter_app.bad_frames)
        video_jitter_stabilize_app.detect_jitter_events()
        updated_bad_frame_indices = set(video_jitter_stabilize_app.bad_frame_indices)
        verification_root_window.update_idletasks()
        verification_report["checks"]["detection_comparison"] = {
            "legacy_bad_frames": sorted(legacy_bad_frame_indices),
            "updated_bad_frames": sorted(updated_bad_frame_indices),
            "bad_frames_equal": legacy_bad_frame_indices == updated_bad_frame_indices,
        }
        if not updated_bad_frame_indices:
            raise AssertionError("Detection produced no bad frames for the synthetic jitter video")
        if legacy_bad_frame_indices != updated_bad_frame_indices:
            raise AssertionError("Bad-frame detection changed compared with backup")

        # Compare stabilized frame output for the first bad frame.
        stabilization_comparison_frame_index = sorted(updated_bad_frame_indices)[0]
        stabilization_source_frame = video_jitter_stabilize_app.video_reader.read_frame(stabilization_comparison_frame_index)
        legacy_stabilized_frame = legacy_video_jitter_app._stabilize_frame_compute(stabilization_comparison_frame_index, stabilization_source_frame.copy())
        updated_stabilized_frame = video_jitter_stabilize_app.compute_stabilized_frame(stabilization_comparison_frame_index, stabilization_source_frame.copy())
        stabilization_frames_equal = bool(np.array_equal(legacy_stabilized_frame, updated_stabilized_frame))
        verification_report["checks"]["stabilization_comparison"] = {
            "frame_index": stabilization_comparison_frame_index,
            "frames_equal": stabilization_frames_equal,
        }
        if not stabilization_frames_equal:
            raise AssertionError("Stabilized frame output changed compared with backup")

        # Exercise manual good-frame overrides and cache persistence.
        original_bad_frame_indices = set(updated_bad_frame_indices)
        manual_override_frame_index = sorted(original_bad_frame_indices)[0]
        video_jitter_stabilize_app.current_frame_index = manual_override_frame_index
        video_jitter_stabilize_app.mark_current_frame_good()
        good_frames_after_mark = sorted(video_jitter_stabilize_app.good_frame_indices)
        bad_frames_after_mark = sorted(video_jitter_stabilize_app.bad_frame_indices)
        video_jitter_stabilize_app.unmark_current_frame_good()
        video_jitter_stabilize_app.detect_jitter_events()
        bad_frames_after_redetection = set(video_jitter_stabilize_app.bad_frame_indices)
        verification_report["checks"]["manual_override"] = {
            "override_frame": manual_override_frame_index,
            "good_frames_after_mark": good_frames_after_mark,
            "bad_frames_after_mark": bad_frames_after_mark,
            "bad_frames_restored_after_redetection": bad_frames_after_redetection == original_bad_frame_indices,
        }
        if manual_override_frame_index not in good_frames_after_mark or manual_override_frame_index in bad_frames_after_mark:
            raise AssertionError("Manual good override did not update frame sets correctly")
        if bad_frames_after_redetection != original_bad_frame_indices:
            raise AssertionError("Redetection did not restore the original bad-frame set")

        # Validate cache schemas.
        jitter_output_directory = verification_case_directory / "jitter"
        motion_cache_path = jitter_output_directory / "motion.json"
        bad_frames_cache_path = jitter_output_directory / "bad_frames.json"
        good_frames_cache_path = jitter_output_directory / "good_frames.json"
        with open(motion_cache_path, "r", encoding="utf-8") as motion_cache_file:
            saved_motion_cache = json.load(motion_cache_file)
        with open(bad_frames_cache_path, "r", encoding="utf-8") as bad_frames_cache_file:
            saved_bad_frame_indices = json.load(bad_frames_cache_file)
        with open(good_frames_cache_path, "r", encoding="utf-8") as good_frames_cache_file:
            saved_good_frame_indices = json.load(good_frames_cache_file)
        first_motion_entry = next(iter(saved_motion_cache.values()))
        verification_report["checks"]["cache_schema"] = {
            "motion_entry_keys": sorted(first_motion_entry.keys()),
            "motion_frame_count": len(saved_motion_cache),
            "bad_frames": saved_bad_frame_indices,
            "good_frames": saved_good_frame_indices,
        }
        if sorted(first_motion_entry.keys()) != ["dx", "dy", "mag", "resp"]:
            raise AssertionError("Motion cache schema changed")
        if saved_bad_frame_indices != sorted(original_bad_frame_indices):
            raise AssertionError("Bad-frame cache schema or content mismatch")

        # Batch-stabilize all uncached bad frames and validate cached PNG output.
        video_jitter_stabilize_app.batch_stabilize_uncached_bad_frames()
        verification_root_window.update_idletasks()
        stabilized_frames_directory = jitter_output_directory / "stabilized"
        stabilized_frame_paths = sorted(stabilized_frames_directory.glob("*.png"))
        stabilized_frame_shapes = []
        for stabilized_frame_path in stabilized_frame_paths[:3]:
            stabilized_frame_image = cv2.imread(str(stabilized_frame_path), cv2.IMREAD_COLOR)
            stabilized_frame_shapes.append(list(stabilized_frame_image.shape) if stabilized_frame_image is not None else None)
        verification_report["checks"]["batch_stabilization"] = {
            "expected_count": len(original_bad_frame_indices),
            "actual_count": len(stabilized_frame_paths),
            "sample_shapes": stabilized_frame_shapes,
        }
        if len(stabilized_frame_paths) != len(original_bad_frame_indices):
            raise AssertionError("Batch stabilization did not write one PNG per bad frame")
        if any(stabilized_frame_shape[:2] != [96, 128] for stabilized_frame_shape in stabilized_frame_shapes if stabilized_frame_shape):
            raise AssertionError("A stabilized PNG had an unexpected shape")

        # Exercise stabilized preview mode and timeline drawing.
        video_jitter_stabilize_app.set_jitter_preview_mode("MOTION")
        video_jitter_stabilize_app.set_jitter_preview_mode("STABILIZED")
        verification_root_window.update_idletasks()
        timeline_canvas_item_count = len(video_jitter_stabilize_app.jitter_timeline_canvas.find_all())
        verification_report["checks"]["preview_and_timeline"] = {
            "preview_mode": video_jitter_stabilize_app.preview_mode_variable.get(),
            "timeline_canvas_item_count": timeline_canvas_item_count,
        }
        if video_jitter_stabilize_app.preview_mode_variable.get() != "STABILIZED" or timeline_canvas_item_count == 0:
            raise AssertionError("Preview or timeline smoke check failed")

        # Export using a monkeypatched save dialog and validate the exported video container.
        with patch.object(video_jitter_stabilize_module.filedialog, "asksaveasfilename", return_value=str(verification_export_path)):
            video_jitter_stabilize_app.export_stabilized_video()
        export_video_capture = cv2.VideoCapture(str(verification_export_path))
        exported_frame_count = int(export_video_capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0) if export_video_capture.isOpened() else 0
        exported_frame_width = int(export_video_capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0) if export_video_capture.isOpened() else 0
        exported_frame_height = int(export_video_capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0) if export_video_capture.isOpened() else 0
        export_video_capture.release()
        verification_report["checks"]["export"] = {
            "path": str(verification_export_path),
            "exists": verification_export_path.exists(),
            "frame_count": exported_frame_count,
            "width": exported_frame_width,
            "height": exported_frame_height,
        }
        if not verification_export_path.exists() or exported_frame_count != 48 or (exported_frame_width, exported_frame_height) != (128, 96):
            raise AssertionError(f"Unexpected export result: {verification_report['checks']['export']}")

        processing_log_content = video_jitter_stabilize_app.processing_log_text.get("1.0", tk.END)
        verification_report["checks"]["visible_log"] = {
            "contains_detect": "[DETECT]" in processing_log_content,
            "contains_stab": "[STAB]" in processing_log_content,
            "contains_export": "[EXPORT]" in processing_log_content,
        }
        if not all(verification_report["checks"]["visible_log"].values()):
            raise AssertionError("Visible processing log did not contain expected feedback")

        verification_report["status"] = "pass"
    except Exception as verification_error:
        verification_report["status"] = "fail"
        verification_report["errors"].append(f"{type(verification_error).__name__}: {verification_error}")
        verification_report["traceback"] = traceback.format_exc()
    finally:
        for video_reader_to_release in video_readers_to_release:
            try:
                if video_reader_to_release is not None:
                    video_reader_to_release.release()
            except Exception:
                pass
        if verification_root_window is not None:
            try:
                verification_root_window.destroy()
            except tk.TclError:
                pass
        with open(verification_report_path, "w", encoding="utf-8") as verification_report_file:
            json.dump(verification_report, verification_report_file, indent=2)

    print(json.dumps({"status": verification_report["status"], "report": str(verification_report_path)}, indent=2))
    if verification_report["status"] != "pass":
        raise SystemExit(1)
#endregion


#region ENTRY
if __name__ == "__main__":
    run_video_jitter_stabilize_verification()
#endregion
