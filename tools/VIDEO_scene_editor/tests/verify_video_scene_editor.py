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

import cv2
import numpy as np
#endregion


#region SETUP
VIDEO_SCENE_EDITOR_TOOL_DIR = Path(__file__).resolve().parents[1]
VIDEO_SCENE_EDITOR_TEST_OUTPUT_DIR = VIDEO_SCENE_EDITOR_TOOL_DIR / "tests" / "ui_test_output" / "backend_verification"
VIDEO_SCENE_EDITOR_TEST_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(VIDEO_SCENE_EDITOR_TOOL_DIR))

if sys.platform == "win32":
    ctypes.windll.user32.SetProcessDPIAware()

import VIDEO_scene_editor as video_scene_editor_module
#endregion


#region VIDEO
def create_scene_editor_verification_video(verification_video_path: Path) -> dict:
    verification_frame_width = 160
    verification_frame_height = 90
    verification_frame_count = 90
    verification_video_fps = 12.0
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
        if verification_frame_index < 30:
            verification_frame_color = (0, 0, 0)
        elif verification_frame_index < 60:
            verification_frame_color = (0, 0, 255)
        else:
            verification_frame_color = (255, 0, 0)
        verification_frame_array = np.full(
            (verification_frame_height, verification_frame_width, 3),
            verification_frame_color,
            dtype=np.uint8,
        )
        moving_marker_left_x = (verification_frame_index * 3) % 120
        verification_frame_array[12:24, moving_marker_left_x:moving_marker_left_x + 12] = (128, 128, 128)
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
def iter_video_scene_editor_widget_tree(root_widget):
    for child_widget in root_widget.winfo_children():
        yield child_widget
        yield from iter_video_scene_editor_widget_tree(child_widget)


def find_video_scene_editor_numeric_entry(root_widget, target_text_variable):
    target_text_variable_name = str(target_text_variable)
    for child_widget in iter_video_scene_editor_widget_tree(root_widget):
        try:
            if child_widget.winfo_class() == "TEntry" and str(child_widget.cget("textvariable")) == target_text_variable_name:
                return child_widget
        except tk.TclError:
            continue
    return None
#endregion


#region VERIFY
def run_video_scene_editor_verification():
    verification_timestamp = time.strftime("%Y%m%d%H%M%S")
    verification_video_path = VIDEO_SCENE_EDITOR_TEST_OUTPUT_DIR / f"scene_editor_verification_{verification_timestamp}.mp4"
    verification_report_path = VIDEO_SCENE_EDITOR_TEST_OUTPUT_DIR / f"scene_editor_verification_{verification_timestamp}.json"
    verification_report = {
        "timestamp": verification_timestamp,
        "checks": {},
        "errors": [],
    }
    verification_root_window = None
    try:
        verification_video_metadata = create_scene_editor_verification_video(verification_video_path)
        verification_report["video"] = verification_video_metadata
        if verification_video_metadata["frame_count"] != 90:
            raise AssertionError(f"Unexpected verification frame count: {verification_video_metadata['frame_count']}")

        verification_root_window = tk.Tk()
        verification_root_window.withdraw()
        verification_root_window.geometry("1100x760")
        video_scene_editor_app = video_scene_editor_module.VideoSceneEditorApp(verification_root_window)
        video_scene_editor_app.video_scene_timeline_canvas.configure(width=980)
        verification_root_window.update_idletasks()
        verification_report["checks"]["ui_instantiation"] = True

        verification_ttk_style = video_scene_editor_module.ttk.Style(verification_root_window)
        verification_report["checks"]["ui_style"] = {
            "notes_background": video_scene_editor_app.scene_notes_text.cget("bg"),
            "notes_foreground": video_scene_editor_app.scene_notes_text.cget("fg"),
            "entry_fieldbackground": verification_ttk_style.lookup("TEntry", "fieldbackground"),
            "static_label_foreground": verification_ttk_style.lookup("TLabel", "foreground"),
            "transport_button_background": verification_ttk_style.lookup("transport.TButton", "background"),
            "analysis_button_background": verification_ttk_style.lookup("analysis.TButton", "background"),
            "useredit_button_background": verification_ttk_style.lookup("useredit.TButton", "background"),
            "scrollbar_background": verification_ttk_style.lookup("TScrollbar", "background"),
            "scrollbar_trough": verification_ttk_style.lookup("TScrollbar", "troughcolor"),
            "radio_foreground": verification_ttk_style.lookup("TRadiobutton", "foreground"),
        }
        expected_ui_style_values = {
            "notes_background": "#000000",
            "notes_foreground": "#d3d3d3",
            "entry_fieldbackground": "#000000",
            "static_label_foreground": "#b8b8b8",
            "transport_button_background": "#3d5c42",
            "analysis_button_background": "#3a5070",
            "useredit_button_background": "#57446e",
            "scrollbar_background": "#1e90ff",
            "scrollbar_trough": "#161616",
            "radio_foreground": "#7cc4ff",
        }
        for ui_style_key, expected_ui_style_value in expected_ui_style_values.items():
            actual_ui_style_value = verification_report["checks"]["ui_style"][ui_style_key]
            if str(actual_ui_style_value).lower() != expected_ui_style_value.lower():
                raise AssertionError(
                    f"Unexpected {ui_style_key}: {actual_ui_style_value!r} != {expected_ui_style_value!r}"
                )

        # Numeric input validation: clamp out-of-range values and revert invalid input.
        scene_detection_threshold_entry = find_video_scene_editor_numeric_entry(
            verification_root_window,
            video_scene_editor_app.scene_detection_threshold_variable,
        )
        scene_detection_downscale_entry = find_video_scene_editor_numeric_entry(
            verification_root_window,
            video_scene_editor_app.scene_detection_downscale_variable,
        )
        if scene_detection_threshold_entry is None or scene_detection_downscale_entry is None:
            raise AssertionError("Could not locate validated numeric entries")

        video_scene_editor_app.scene_detection_threshold_variable.set("150")
        scene_detection_threshold_entry.event_generate("<FocusOut>")
        verification_root_window.update_idletasks()
        threshold_clamped_value = video_scene_editor_app.scene_detection_threshold_variable.get()
        video_scene_editor_app.scene_detection_threshold_variable.set("not-a-number")
        scene_detection_threshold_entry.event_generate("<FocusOut>")
        verification_root_window.update_idletasks()
        threshold_reverted_value = video_scene_editor_app.scene_detection_threshold_variable.get()
        video_scene_editor_app.scene_detection_downscale_variable.set("0")
        scene_detection_downscale_entry.event_generate("<FocusOut>")
        verification_root_window.update_idletasks()
        downscale_clamped_value = video_scene_editor_app.scene_detection_downscale_variable.get()
        verification_report["checks"]["numeric_validation"] = {
            "threshold_clamped": threshold_clamped_value,
            "threshold_reverted": threshold_reverted_value,
            "downscale_clamped": downscale_clamped_value,
        }
        if threshold_clamped_value != "100" or threshold_reverted_value != "100" or downscale_clamped_value != "1":
            raise AssertionError(f"Unexpected numeric validation result: {verification_report['checks']['numeric_validation']}")

        # Restore detection defaults before behavioral comparison.
        video_scene_editor_app.apply_default_detection_preset()
        verification_root_window.update_idletasks()

        # Load generated video and check playback metadata.
        video_scene_editor_app.load_video_file(str(verification_video_path))
        verification_root_window.update_idletasks()
        verification_report["checks"]["video_load"] = {
            "frame_count": video_scene_editor_app.video_state.frame_count,
            "fps": video_scene_editor_app.video_state.fps,
            "width": video_scene_editor_app.video_state.width,
            "height": video_scene_editor_app.video_state.height,
        }
        if video_scene_editor_app.video_state.frame_count != 90:
            raise AssertionError(f"Unexpected loaded frame count: {video_scene_editor_app.video_state.frame_count}")

        # Compare fallback scene detection against the pre-style-update backup.
        backup_scene_editor_path = VIDEO_SCENE_EDITOR_TOOL_DIR / "VIDEO_scene_editor.py.bak_style_update"
        legacy_scene_signatures = []
        if backup_scene_editor_path.exists():
            backup_module_loader = importlib.machinery.SourceFileLoader(
                "video_scene_editor_style_backup",
                str(backup_scene_editor_path),
            )
            backup_module_spec = importlib.util.spec_from_loader(backup_module_loader.name, backup_module_loader)
            backup_scene_editor_module = importlib.util.module_from_spec(backup_module_spec)
            backup_module_loader.exec_module(backup_scene_editor_module)
            legacy_video_scene_editor_app = backup_scene_editor_module.VideoSceneEditorApp(verification_root_window)
            legacy_video_scene_editor_app._load_video(str(verification_video_path))
            legacy_video_scene_editor_app._detect_scenes_fallback()
            legacy_scene_signatures = [
                (
                    legacy_scene_item.start_frame,
                    legacy_scene_item.end_frame,
                    round(legacy_scene_item.start_time, 6),
                    round(legacy_scene_item.end_time, 6),
                )
                for legacy_scene_item in legacy_video_scene_editor_app.scenes
            ]

        video_scene_editor_app.detect_scenes_with_histogram_fallback()
        updated_scene_signatures = [
            (
                video_editor_scene.start_frame,
                video_editor_scene.end_frame,
                round(video_editor_scene.start_time, 6),
                round(video_editor_scene.end_time, 6),
            )
            for video_editor_scene in video_scene_editor_app.video_editor_scenes
        ]
        verification_report["checks"]["fallback_detection"] = {
            "updated_scene_signatures": updated_scene_signatures,
            "legacy_scene_signatures": legacy_scene_signatures,
            "legacy_comparison_available": bool(legacy_scene_signatures),
        }
        if len(updated_scene_signatures) < 2:
            raise AssertionError(f"Fallback detection produced too few scenes: {updated_scene_signatures}")
        if legacy_scene_signatures and legacy_scene_signatures != updated_scene_signatures:
            raise AssertionError("Fallback detection changed compared with backup")

        # Run the public detection path, which also persists the project sidecar.
        video_scene_editor_app.detect_video_scenes()
        verification_root_window.update_idletasks()
        verification_report["checks"]["public_detection_scene_count"] = len(video_scene_editor_app.video_editor_scenes)
        if len(video_scene_editor_app.video_editor_scenes) < 2:
            raise AssertionError("Public detection path produced too few scenes")

        # Exercise scene status and notes editing, then save/load the project JSON.
        video_scene_editor_app.selected_scene_index = 0
        video_scene_editor_app.load_selected_scene_into_ui()
        video_scene_editor_app.scene_notes_text.delete("1.0", tk.END)
        video_scene_editor_app.scene_notes_text.insert("1.0", "verification notes")
        video_scene_editor_app.save_selected_scene_notes()
        video_scene_editor_app.selected_scene_status_variable.set("REPLACE")
        video_scene_editor_app.on_selected_scene_status_changed()
        verification_root_window.update_idletasks()

        scene_project_file_path = Path(video_scene_editor_app.get_scene_project_file_path())
        if not scene_project_file_path.exists():
            raise AssertionError(f"Project sidecar was not created: {scene_project_file_path}")
        with open(scene_project_file_path, "r", encoding="utf-8") as scene_project_file:
            saved_scene_project_data = json.load(scene_project_file)
        verification_report["checks"]["project_schema_keys"] = sorted(saved_scene_project_data.keys())
        verification_report["checks"]["project_scene_keys"] = sorted(saved_scene_project_data["scenes"][0].keys())
        if saved_scene_project_data["scenes"][0]["notes"] != "verification notes":
            raise AssertionError("Saved project did not preserve scene notes")
        if saved_scene_project_data["scenes"][0]["status"] != "REPLACE":
            raise AssertionError("Saved project did not preserve scene status")

        video_scene_editor_app.video_editor_scenes = []
        video_scene_editor_app.load_scene_project()
        verification_root_window.update_idletasks()
        verification_report["checks"]["project_reload"] = {
            "scene_count": len(video_scene_editor_app.video_editor_scenes),
            "first_notes": video_scene_editor_app.video_editor_scenes[0].notes if video_scene_editor_app.video_editor_scenes else "",
            "first_status": video_scene_editor_app.video_editor_scenes[0].status if video_scene_editor_app.video_editor_scenes else "",
        }
        if not video_scene_editor_app.video_editor_scenes:
            raise AssertionError("Project reload produced no scenes")
        if video_scene_editor_app.video_editor_scenes[0].notes != "verification notes":
            raise AssertionError("Project reload did not restore notes")

        # Generate and validate animated WebP previews.
        video_scene_editor_app.generate_scene_previews()
        verification_root_window.update_idletasks()
        generated_preview_paths = [
            video_editor_scene.preview_path
            for video_editor_scene in video_scene_editor_app.video_editor_scenes
            if video_editor_scene.preview_path and Path(video_editor_scene.preview_path).exists()
        ]
        verification_report["checks"]["preview_generation"] = {
            "preview_count": len(generated_preview_paths),
            "preview_paths": generated_preview_paths,
            "animated_cache_count": len(video_scene_editor_app.scene_animated_preview_cache),
        }
        if len(generated_preview_paths) != len(video_scene_editor_app.video_editor_scenes):
            raise AssertionError("Not all scene previews were generated")
        if len(video_scene_editor_app.scene_animated_preview_cache) == 0:
            raise AssertionError("Animated preview cache was not populated")

        video_scene_editor_app.draw_scene_timeline()
        verification_root_window.update_idletasks()
        timeline_canvas_item_count = len(video_scene_editor_app.video_scene_timeline_canvas.find_all())
        verification_report["checks"]["timeline_canvas_item_count"] = timeline_canvas_item_count
        if timeline_canvas_item_count == 0:
            raise AssertionError("Timeline canvas did not draw any items")

        verification_report["checks"]["scenedetect_available"] = video_scene_editor_module.VIDEO_SCENE_EDITOR_HAS_SCENEDETECT
        verification_report["status"] = "pass"
    except Exception as verification_error:
        verification_report["status"] = "fail"
        verification_report["errors"].append(f"{type(verification_error).__name__}: {verification_error}")
        verification_report["traceback"] = traceback.format_exc()
    finally:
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
    run_video_scene_editor_verification()
#endregion
