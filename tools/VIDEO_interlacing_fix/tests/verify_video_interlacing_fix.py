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
VIDEO_INTERLACING_FIX_TOOL_DIR = Path(__file__).resolve().parents[1]
VIDEO_INTERLACING_FIX_TEST_OUTPUT_DIR = VIDEO_INTERLACING_FIX_TOOL_DIR / "tests" / "ui_test_output" / "backend_verification"
VIDEO_INTERLACING_FIX_TEST_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(VIDEO_INTERLACING_FIX_TOOL_DIR))

if sys.platform == "win32":
    ctypes.windll.user32.SetProcessDPIAware()

import VIDEO_interlacing_fix as video_interlacing_fix_module
#endregion


#region VIDEO
def create_interlacing_verification_video(verification_video_path: Path) -> dict:
    verification_frame_width = 64
    verification_frame_height = 48
    verification_frame_count = 12
    verification_video_fps = 8.0
    random_number_generator = np.random.default_rng(24680)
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

    source_frames = []
    for source_frame_index in range(verification_frame_count + 1):
        translation_matrix = np.array([[1, 0, source_frame_index % 3], [0, 1, 0]], dtype=np.float32)
        shifted_source_frame = cv2.warpAffine(
            verification_base_frame,
            translation_matrix,
            (verification_frame_width, verification_frame_height),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        source_frames.append(shifted_source_frame)

    for verification_frame_index in range(verification_frame_count):
        verification_frame_array = source_frames[verification_frame_index].copy()
        # Simulate periodic rows borrowed from the next temporal frame.
        for band_start_row in range(verification_frame_index % 3, verification_frame_height, 10):
            band_end_row = min(band_start_row + 2, verification_frame_height)
            verification_frame_array[band_start_row:band_end_row, :, :] = source_frames[verification_frame_index + 1][band_start_row:band_end_row, :, :]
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
def iter_interlacing_widget_tree(root_widget):
    for child_widget in root_widget.winfo_children():
        yield child_widget
        yield from iter_interlacing_widget_tree(child_widget)


def find_interlacing_numeric_entry(root_widget, target_numeric_variable):
    target_numeric_variable_name = str(target_numeric_variable)
    for child_widget in iter_interlacing_widget_tree(root_widget):
        try:
            if child_widget.winfo_class() == "TEntry" and str(child_widget.cget("textvariable")) == target_numeric_variable_name:
                return child_widget
        except tk.TclError:
            continue
    return None


def find_interlacing_state_toggle(root_widget, toggle_text):
    for child_widget in iter_interlacing_widget_tree(root_widget):
        try:
            if child_widget.winfo_class() == "Checkbutton" and str(child_widget.cget("text")) == toggle_text:
                return child_widget
        except tk.TclError:
            continue
    return None


def compare_interlacing_analysis_dicts(first_analysis_cache, second_analysis_cache):
    first_analysis_dict = {
        int(frame_index): dict(frame_analysis.__dict__)
        for frame_index, frame_analysis in first_analysis_cache.items()
    }
    second_analysis_dict = {
        int(frame_index): dict(frame_analysis.__dict__)
        for frame_index, frame_analysis in second_analysis_cache.items()
    }
    return first_analysis_dict, second_analysis_dict, first_analysis_dict == second_analysis_dict
#endregion


#region VERIFY
def run_video_interlacing_fix_verification():
    verification_timestamp = time.strftime("%Y%m%d%H%M%S")
    verification_case_directory = VIDEO_INTERLACING_FIX_TEST_OUTPUT_DIR / f"interlacing_case_{verification_timestamp}"
    verification_case_directory.mkdir(parents=True, exist_ok=True)
    verification_video_path = verification_case_directory / "interlacing_verification_input.mp4"
    verification_export_path = verification_case_directory / "interlacing_verification_export.mp4"
    verification_report_path = verification_case_directory / "interlacing_verification_report.json"
    updated_output_directory = verification_case_directory / "updated_interlace_fix"
    legacy_output_directory = verification_case_directory / "legacy_interlace_fix"
    updated_output_directory.mkdir(parents=True, exist_ok=True)
    legacy_output_directory.mkdir(parents=True, exist_ok=True)
    verification_report = {
        "timestamp": verification_timestamp,
        "checks": {},
        "errors": [],
    }
    verification_root_window = None
    original_stdout_stream = sys.stdout
    video_readers_to_release = []
    try:
        verification_video_metadata = create_interlacing_verification_video(verification_video_path)
        verification_report["video"] = verification_video_metadata
        if verification_video_metadata["frame_count"] != 12:
            raise AssertionError(f"Unexpected verification frame count: {verification_video_metadata['frame_count']}")

        verification_root_window = tk.Tk()
        verification_root_window.withdraw()
        verification_root_window.geometry("1280x820")
        video_interlacing_fix_app = video_interlacing_fix_module.VideoInterlacingFixApp(verification_root_window)
        verification_root_window.update_idletasks()
        verification_report["checks"]["ui_instantiation"] = True
        verification_report["checks"]["stdout_multiplexing"] = isinstance(
            sys.stdout,
            video_interlacing_fix_module.VideoInterlacingOutputMultiplexer,
        )
        if not verification_report["checks"]["stdout_multiplexing"]:
            raise AssertionError("sys.stdout was not multiplexed into the visible processing log")

        verification_ttk_style = video_interlacing_fix_module.ttk.Style(verification_root_window)
        use_analysis_toggle_widget = find_interlacing_state_toggle(verification_root_window, "Use Analysis Params")
        show_overlay_toggle_widget = find_interlacing_state_toggle(verification_root_window, "Show Band Overlay")
        if use_analysis_toggle_widget is None or show_overlay_toggle_widget is None:
            raise AssertionError("Could not locate expected state toggle widgets")
        verification_report["checks"]["ui_style"] = {
            "log_background": video_interlacing_fix_app.processing_log_text.cget("bg"),
            "log_foreground": video_interlacing_fix_app.processing_log_text.cget("fg"),
            "entry_fieldbackground": verification_ttk_style.lookup("TEntry", "fieldbackground"),
            "static_label_foreground": verification_ttk_style.lookup("Dark.TLabel", "foreground"),
            "transport_button_background": verification_ttk_style.lookup("transport.TButton", "background"),
            "analysis_button_background": verification_ttk_style.lookup("analysis.TButton", "background"),
            "useredit_button_background": verification_ttk_style.lookup("useredit.TButton", "background"),
            "scrollbar_background": verification_ttk_style.lookup("TScrollbar", "background"),
            "scrollbar_trough": verification_ttk_style.lookup("TScrollbar", "troughcolor"),
            "analysis_toggle_initial_background": str(use_analysis_toggle_widget.cget("bg")),
            "analysis_toggle_initial_foreground": str(use_analysis_toggle_widget.cget("fg")),
            "overlay_toggle_initial_background": str(show_overlay_toggle_widget.cget("bg")),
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
            "analysis_toggle_initial_background": "#7a3232",
            "analysis_toggle_initial_foreground": "#7cc4ff",
            "overlay_toggle_initial_background": "#2e7d42",
        }
        for ui_style_key, expected_ui_style_value in expected_ui_style_values.items():
            actual_ui_style_value = verification_report["checks"]["ui_style"][ui_style_key]
            if str(actual_ui_style_value).lower() != expected_ui_style_value.lower():
                raise AssertionError(f"Unexpected {ui_style_key}: {actual_ui_style_value!r} != {expected_ui_style_value!r}")

        video_interlacing_fix_app.use_analysis_parameters_variable.set(True)
        verification_root_window.update_idletasks()
        analysis_toggle_enabled_background = str(use_analysis_toggle_widget.cget("bg"))
        video_interlacing_fix_app.use_analysis_parameters_variable.set(False)
        verification_root_window.update_idletasks()
        analysis_toggle_disabled_background = str(use_analysis_toggle_widget.cget("bg"))
        verification_report["checks"]["toggle_colors"] = {
            "disabled": analysis_toggle_disabled_background,
            "enabled": analysis_toggle_enabled_background,
        }
        if analysis_toggle_disabled_background.lower() != "#7a3232" or analysis_toggle_enabled_background.lower() != "#2e7d42":
            raise AssertionError(f"Unexpected toggle colors: {verification_report['checks']['toggle_colors']}")

        # Numeric input validation: clamp out-of-range values and revert invalid input.
        display_scale_entry = find_interlacing_numeric_entry(verification_root_window, video_interlacing_fix_app.display_scale_variable)
        temporal_offset_entry = find_interlacing_numeric_entry(verification_root_window, video_interlacing_fix_app.temporal_offset_setting_variable)
        period_setting_entry = find_interlacing_numeric_entry(verification_root_window, video_interlacing_fix_app.period_setting_variable)
        if display_scale_entry is None or temporal_offset_entry is None or period_setting_entry is None:
            raise AssertionError("Could not locate validated numeric entries")
        video_interlacing_fix_app.display_scale_variable.set(9.0)
        display_scale_entry.event_generate("<FocusOut>")
        verification_root_window.update_idletasks()
        display_scale_clamped_value = float(video_interlacing_fix_app.display_scale_variable.get())
        video_interlacing_fix_app.display_scale_variable.set("not-a-number")
        display_scale_entry.event_generate("<FocusOut>")
        verification_root_window.update_idletasks()
        display_scale_reverted_value = float(video_interlacing_fix_app.display_scale_variable.get())
        video_interlacing_fix_app.temporal_offset_setting_variable.set(-99)
        temporal_offset_entry.event_generate("<FocusOut>")
        verification_root_window.update_idletasks()
        temporal_offset_clamped_value = int(video_interlacing_fix_app.temporal_offset_setting_variable.get())
        video_interlacing_fix_app.period_setting_variable.set(0)
        period_setting_entry.event_generate("<FocusOut>")
        verification_root_window.update_idletasks()
        period_clamped_value = int(video_interlacing_fix_app.period_setting_variable.get())
        verification_report["checks"]["numeric_validation"] = {
            "display_scale_clamped": display_scale_clamped_value,
            "display_scale_reverted": display_scale_reverted_value,
            "temporal_offset_clamped": temporal_offset_clamped_value,
            "period_clamped": period_clamped_value,
        }
        if (
            display_scale_clamped_value != 2.0
            or display_scale_reverted_value != 2.0
            or temporal_offset_clamped_value != -4
            or period_clamped_value != 1
        ):
            raise AssertionError(f"Unexpected numeric validation result: {verification_report['checks']['numeric_validation']}")
        video_interlacing_fix_app.display_scale_variable.set(0.5)
        video_interlacing_fix_app.period_setting_variable.set(10)
        video_interlacing_fix_app.band_size_setting_variable.set(2)
        video_interlacing_fix_app.temporal_offset_setting_variable.set(1)
        video_interlacing_fix_app.band_phase_setting_variable.set(0)
        verification_root_window.update_idletasks()

        # Load the backup implementation for exact backend behavior comparisons.
        backup_interlacing_fix_path = VIDEO_INTERLACING_FIX_TOOL_DIR / "VIDEO_interlacing_fix.py.bak_style_update"
        if not backup_interlacing_fix_path.exists():
            raise AssertionError(f"Missing backup implementation: {backup_interlacing_fix_path}")
        backup_module_loader = importlib.machinery.SourceFileLoader("video_interlacing_fix_style_backup", str(backup_interlacing_fix_path))
        backup_module_spec = importlib.util.spec_from_loader(backup_module_loader.name, backup_module_loader)
        backup_interlacing_fix_module = importlib.util.module_from_spec(backup_module_spec)
        backup_module_loader.exec_module(backup_interlacing_fix_module)

        # Compare stateless analysis and repair helpers exactly.
        helper_random_generator = np.random.default_rng(13579)
        helper_previous_frame = helper_random_generator.integers(0, 256, (48, 64, 3), dtype=np.uint8)
        helper_current_frame = helper_random_generator.integers(0, 256, (48, 64, 3), dtype=np.uint8)
        helper_next_frame = helper_random_generator.integers(0, 256, (48, 64, 3), dtype=np.uint8)
        legacy_combing_score = backup_interlacing_fix_module.compute_combing_score(helper_current_frame)
        updated_combing_score = video_interlacing_fix_module.compute_interlacing_combing_score(helper_current_frame)
        legacy_vertical_edge_score = backup_interlacing_fix_module.compute_vertical_edge_score(helper_current_frame)
        updated_vertical_edge_score = video_interlacing_fix_module.compute_interlacing_vertical_edge_score(helper_current_frame)
        legacy_pattern_tuple = backup_interlacing_fix_module.detect_row_offset_pattern(helper_current_frame)
        updated_pattern_tuple = video_interlacing_fix_module.detect_interlacing_row_offset_pattern(helper_current_frame)
        legacy_bob_frame = backup_interlacing_fix_module.bob_deinterlace(helper_current_frame, mode="even")
        updated_bob_frame = video_interlacing_fix_module.apply_video_interlacing_bob_deinterlace(helper_current_frame, field_mode="even")
        helper_comparison_results = {
            "combing_equal": legacy_combing_score == updated_combing_score,
            "vertical_edge_equal": legacy_vertical_edge_score == updated_vertical_edge_score,
            "pattern_equal": legacy_pattern_tuple == updated_pattern_tuple,
            "pattern": list(updated_pattern_tuple),
            "bob_equal": bool(np.array_equal(legacy_bob_frame, updated_bob_frame)),
        }
        row_strategy_results = {}
        for row_correction_strategy in ("replace", "shift", "inpaint"):
            legacy_row_fixed_frame = backup_interlacing_fix_module.apply_row_offset_fix(
                helper_current_frame,
                helper_next_frame,
                10,
                2,
                1,
                3,
                strategy=row_correction_strategy,
            )
            updated_row_fixed_frame = video_interlacing_fix_module.apply_interlacing_row_offset_fix(
                helper_current_frame,
                helper_next_frame,
                10,
                2,
                1,
                3,
                correction_strategy=row_correction_strategy,
            )
            row_strategy_results[row_correction_strategy] = bool(np.array_equal(legacy_row_fixed_frame, updated_row_fixed_frame))
        helper_comparison_results["row_strategy_equal"] = row_strategy_results
        legacy_motion_compensated_frame = backup_interlacing_fix_module.motion_compensated_deinterlace(
            helper_previous_frame,
            helper_current_frame,
            helper_next_frame,
        )
        updated_motion_compensated_frame = video_interlacing_fix_module.apply_video_interlacing_motion_compensated_deinterlace(
            helper_previous_frame,
            helper_current_frame,
            helper_next_frame,
        )
        helper_comparison_results["motion_compensated_equal"] = bool(
            np.array_equal(legacy_motion_compensated_frame, updated_motion_compensated_frame)
        )
        verification_report["checks"]["helper_comparison"] = helper_comparison_results
        if not all((
            helper_comparison_results["combing_equal"],
            helper_comparison_results["vertical_edge_equal"],
            helper_comparison_results["pattern_equal"],
            helper_comparison_results["bob_equal"],
            helper_comparison_results["motion_compensated_equal"],
            all(row_strategy_results.values()),
        )):
            raise AssertionError("Helper behavior changed compared with backup")

        # Instantiate the backup UI without nesting its stdout multiplexer inside the updated app's multiplexer.
        backup_interlacing_fix_module.OutputMultiplexer = lambda *output_streams: sys.stdout
        legacy_interlacing_fix_app = backup_interlacing_fix_module.VideoInterlacingFixApp(verification_root_window)
        with patch.object(video_interlacing_fix_module.filedialog, "askopenfilename", return_value=str(verification_video_path)):
            video_interlacing_fix_app.open_video_file()
        with patch.object(backup_interlacing_fix_module.filedialog, "askopenfilename", return_value=str(verification_video_path)):
            legacy_interlacing_fix_app.open_video()
        video_interlacing_fix_app.output_directory_path = str(updated_output_directory)
        legacy_interlacing_fix_app.out_dir = str(legacy_output_directory)
        video_readers_to_release.extend([video_interlacing_fix_app.video_reader, legacy_interlacing_fix_app.reader])
        verification_root_window.update_idletasks()
        verification_report["checks"]["video_load"] = {
            "updated_frame_count": video_interlacing_fix_app.video_reader.frame_count,
            "legacy_frame_count": legacy_interlacing_fix_app.reader.frame_count,
            "updated_fps": video_interlacing_fix_app.video_reader.frames_per_second,
            "legacy_fps": legacy_interlacing_fix_app.reader.fps,
            "updated_width": video_interlacing_fix_app.video_reader.frame_width,
            "legacy_width": legacy_interlacing_fix_app.reader.w,
            "updated_height": video_interlacing_fix_app.video_reader.frame_height,
            "legacy_height": legacy_interlacing_fix_app.reader.h,
        }
        if video_interlacing_fix_app.video_reader.frame_count != 12 or legacy_interlacing_fix_app.reader.frame_count != 12:
            raise AssertionError(f"Unexpected video load result: {verification_report['checks']['video_load']}")

        # Move both implementations to the same frame and compare the decoded pixels.
        comparison_frame_index = 2
        video_interlacing_fix_app.current_frame_index = comparison_frame_index
        legacy_interlacing_fix_app.cur_frame_idx = comparison_frame_index
        video_interlacing_fix_app.read_current_frame_and_update_preview()
        legacy_interlacing_fix_app._read_and_show()
        verification_root_window.update_idletasks()
        decoded_frames_equal = bool(np.array_equal(video_interlacing_fix_app.current_frame_array, legacy_interlacing_fix_app.cur_frame))
        verification_report["checks"]["decoded_frame_comparison"] = {
            "frame_index": comparison_frame_index,
            "frames_equal": decoded_frames_equal,
        }
        if not decoded_frames_equal:
            raise AssertionError("Decoded current frames differed between implementations")

        # Compare band overlay mask behavior exactly.
        legacy_band_overlay_mask = legacy_interlacing_fix_app._compute_band_mask(48, 64, 10, 2)
        updated_band_overlay_mask = video_interlacing_fix_app.compute_band_overlay_mask(48, 64, 10, 2)
        band_overlay_masks_equal = bool(np.array_equal(legacy_band_overlay_mask, updated_band_overlay_mask))
        verification_report["checks"]["band_overlay_comparison"] = {
            "masks_equal": band_overlay_masks_equal,
            "covered_pixels": int(np.count_nonzero(updated_band_overlay_mask)),
        }
        if not band_overlay_masks_equal:
            raise AssertionError("Band overlay mask behavior changed compared with backup")

        # Compare single-frame analysis exactly, then exercise batch analysis in both implementations.
        video_interlacing_fix_app.analyze_current_frame()
        legacy_interlacing_fix_app.analyze_current_frame()
        legacy_current_analysis_dict = dict(legacy_interlacing_fix_app.analysis_cache[comparison_frame_index].__dict__)
        updated_current_analysis_dict = dict(video_interlacing_fix_app.interlacing_analysis_cache[comparison_frame_index].__dict__)
        current_analysis_equal = legacy_current_analysis_dict == updated_current_analysis_dict
        verification_report["checks"]["current_analysis_comparison"] = {
            "legacy": legacy_current_analysis_dict,
            "updated": updated_current_analysis_dict,
            "analysis_equal": current_analysis_equal,
        }
        if not current_analysis_equal:
            raise AssertionError("Current-frame analysis changed compared with backup")

        video_interlacing_fix_app.analyze_all_frames()
        legacy_interlacing_fix_app.analyze_all_frames()
        legacy_all_analysis_dict, updated_all_analysis_dict, all_analysis_equal = compare_interlacing_analysis_dicts(
            legacy_interlacing_fix_app.analysis_cache,
            video_interlacing_fix_app.interlacing_analysis_cache,
        )
        verification_report["checks"]["batch_analysis_comparison"] = {
            "legacy_count": len(legacy_all_analysis_dict),
            "updated_count": len(updated_all_analysis_dict),
            "analysis_equal": all_analysis_equal,
        }
        if len(updated_all_analysis_dict) != 12 or not all_analysis_equal:
            raise AssertionError("Batch analysis changed compared with backup")

        updated_analysis_jsonl_path = updated_output_directory / "analysis.jsonl"
        legacy_analysis_jsonl_path = legacy_output_directory / "analysis.jsonl"
        analysis_jsonl_equal = (
            updated_analysis_jsonl_path.exists()
            and legacy_analysis_jsonl_path.exists()
            and updated_analysis_jsonl_path.read_text(encoding="utf-8") == legacy_analysis_jsonl_path.read_text(encoding="utf-8")
        )
        verification_report["checks"]["analysis_cache_schema"] = {
            "updated_exists": updated_analysis_jsonl_path.exists(),
            "legacy_exists": legacy_analysis_jsonl_path.exists(),
            "jsonl_equal": analysis_jsonl_equal,
            "first_keys": sorted(json.loads(updated_analysis_jsonl_path.read_text(encoding="utf-8").splitlines()[0]).keys()),
        }
        if not analysis_jsonl_equal:
            raise AssertionError("Analysis JSONL schema or content changed")

        # Compare optical-flow visualization exactly and verify the saved visualization artifact.
        legacy_flow_visualization = legacy_interlacing_fix_app._visualize_flow_for_current(save=True)
        updated_flow_visualization = video_interlacing_fix_app.visualize_flow_for_current_frame(save_visualization=True)
        flow_visualizations_equal = bool(np.array_equal(legacy_flow_visualization, updated_flow_visualization))
        updated_flow_visualization_path = updated_output_directory / f"flow_vis_{comparison_frame_index:06d}.png"
        verification_report["checks"]["flow_visualization_comparison"] = {
            "visualizations_equal": flow_visualizations_equal,
            "saved_visualization_exists": updated_flow_visualization_path.exists(),
            "shape": list(updated_flow_visualization.shape),
        }
        if not flow_visualizations_equal or not updated_flow_visualization_path.exists():
            raise AssertionError("Optical-flow visualization changed or was not saved")

        # Compare fixed-frame previews across the user-visible strategies.
        fixed_preview_strategy_results = {}
        for fixed_preview_strategy in ("replace", "shift", "inpaint", "bob", "mci", "weave_even", "weave_odd", "yadif"):
            video_interlacing_fix_app.fix_strategy_variable.set(fixed_preview_strategy)
            legacy_interlacing_fix_app.strategy.set(fixed_preview_strategy)
            updated_fixed_preview = video_interlacing_fix_app.preview_fixed_current_frame()
            legacy_fixed_preview = legacy_interlacing_fix_app._preview_fixed_current()
            fixed_preview_strategy_results[fixed_preview_strategy] = bool(np.array_equal(updated_fixed_preview, legacy_fixed_preview))
        verification_report["checks"]["fixed_preview_comparison"] = fixed_preview_strategy_results
        if not all(fixed_preview_strategy_results.values()):
            raise AssertionError(f"Fixed preview behavior changed: {fixed_preview_strategy_results}")

        # Compare spatial/weave/yadif helper outputs exactly.
        legacy_spatial_row = legacy_interlacing_fix_app._spatial_interpolate_line(helper_current_frame, 7)
        updated_spatial_row = video_interlacing_fix_app.spatially_interpolate_interlacing_line(helper_current_frame, 7)
        spatial_rows_equal = bool(np.array_equal(legacy_spatial_row, updated_spatial_row))
        verification_report["checks"]["classic_helper_comparison"] = {
            "spatial_row_equal": spatial_rows_equal,
        }
        if not spatial_rows_equal:
            raise AssertionError("Spatial interpolation helper changed compared with backup")

        # Apply a single-frame replace fix in both implementations and compare saved PNG pixels.
        video_interlacing_fix_app.fix_strategy_variable.set("replace")
        legacy_interlacing_fix_app.strategy.set("replace")
        video_interlacing_fix_app.apply_fix_current_frame()
        legacy_interlacing_fix_app.apply_fix_current_frame()
        updated_fixed_frame_path = updated_output_directory / f"fixed_frame_{comparison_frame_index:06d}.png"
        legacy_fixed_frame_path = legacy_output_directory / f"fixed_frame_{comparison_frame_index:06d}.png"
        updated_fixed_frame_image = cv2.imread(str(updated_fixed_frame_path), cv2.IMREAD_COLOR) if updated_fixed_frame_path.exists() else None
        legacy_fixed_frame_image = cv2.imread(str(legacy_fixed_frame_path), cv2.IMREAD_COLOR) if legacy_fixed_frame_path.exists() else None
        single_fixed_frames_equal = (
            updated_fixed_frame_image is not None
            and legacy_fixed_frame_image is not None
            and bool(np.array_equal(updated_fixed_frame_image, legacy_fixed_frame_image))
        )
        verification_report["checks"]["single_frame_fix"] = {
            "updated_exists": updated_fixed_frame_path.exists(),
            "legacy_exists": legacy_fixed_frame_path.exists(),
            "frames_equal": single_fixed_frames_equal,
        }
        if not single_fixed_frames_equal:
            raise AssertionError("Single-frame fix output changed compared with backup")

        # Exercise frame extraction in the updated implementation.
        video_interlacing_fix_app.extract_video_frames()
        extracted_frame_paths = sorted((updated_output_directory / "frames").glob("frame_*.png"))
        verification_report["checks"]["frame_extraction"] = {
            "extracted_count": len(extracted_frame_paths),
        }
        if len(extracted_frame_paths) != 12:
            raise AssertionError("Frame extraction did not write one PNG per input frame")

        # Exercise full optical-flow computation in the updated implementation.
        video_interlacing_fix_app.compute_optical_flow_all()
        optical_flow_paths = sorted((updated_output_directory / "flow").glob("flow_*.npy"))
        optical_flow_shapes = [list(np.load(str(optical_flow_paths[0])).shape)] if optical_flow_paths else []
        verification_report["checks"]["optical_flow_batch"] = {
            "flow_file_count": len(optical_flow_paths),
            "first_shape": optical_flow_shapes[0] if optical_flow_shapes else None,
        }
        if len(optical_flow_paths) != 11 or optical_flow_shapes[0] != [48, 64, 2]:
            raise AssertionError(f"Unexpected optical-flow batch output: {verification_report['checks']['optical_flow_batch']}")

        # Batch-fix all frames using bob in both implementations and compare every PNG.
        video_interlacing_fix_app.fix_strategy_variable.set("bob")
        legacy_interlacing_fix_app.strategy.set("bob")
        video_interlacing_fix_app.apply_fix_all_frames()
        legacy_interlacing_fix_app.apply_fix_all()
        updated_batch_fixed_paths = sorted((updated_output_directory / "fixed").glob("frame_*.png"))
        legacy_batch_fixed_paths = sorted((legacy_output_directory / "fixed").glob("frame_*.png"))
        batch_fixed_frame_comparisons = []
        for updated_batch_fixed_path, legacy_batch_fixed_path in zip(updated_batch_fixed_paths, legacy_batch_fixed_paths):
            updated_batch_fixed_image = cv2.imread(str(updated_batch_fixed_path), cv2.IMREAD_COLOR)
            legacy_batch_fixed_image = cv2.imread(str(legacy_batch_fixed_path), cv2.IMREAD_COLOR)
            batch_fixed_frame_comparisons.append(bool(np.array_equal(updated_batch_fixed_image, legacy_batch_fixed_image)))
        verification_report["checks"]["batch_fix_comparison"] = {
            "updated_count": len(updated_batch_fixed_paths),
            "legacy_count": len(legacy_batch_fixed_paths),
            "all_frames_equal": len(batch_fixed_frame_comparisons) == 12 and all(batch_fixed_frame_comparisons),
        }
        if len(updated_batch_fixed_paths) != 12 or len(legacy_batch_fixed_paths) != 12 or not all(batch_fixed_frame_comparisons):
            raise AssertionError("Batch fix output changed compared with backup")

        # Exercise the three preview modes in the updated UI.
        video_interlacing_fix_app.set_interlacing_preview_mode("FLOW")
        verification_root_window.update_idletasks()
        flow_preview_mode = video_interlacing_fix_app.preview_mode_variable.get()
        video_interlacing_fix_app.set_interlacing_preview_mode("FIXED")
        verification_root_window.update_idletasks()
        fixed_preview_mode = video_interlacing_fix_app.preview_mode_variable.get()
        video_interlacing_fix_app.set_interlacing_preview_mode("SOURCE")
        verification_root_window.update_idletasks()
        source_preview_mode = video_interlacing_fix_app.preview_mode_variable.get()
        preview_photo_exists = hasattr(video_interlacing_fix_app.video_preview_label, "image") and video_interlacing_fix_app.video_preview_label.image is not None
        verification_report["checks"]["preview_modes"] = {
            "flow": flow_preview_mode,
            "fixed": fixed_preview_mode,
            "source": source_preview_mode,
            "photo_exists": bool(preview_photo_exists),
        }
        if (flow_preview_mode, fixed_preview_mode, source_preview_mode) != ("FLOW", "FIXED", "SOURCE") or not preview_photo_exists:
            raise AssertionError("Preview mode smoke check failed")

        # Export using a monkeypatched save dialog and validate the exported video container.
        with patch.object(video_interlacing_fix_module.filedialog, "asksaveasfilename", return_value=str(verification_export_path)):
            video_interlacing_fix_app.export_fixed_video()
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
        if not verification_export_path.exists() or exported_frame_count != 12 or (exported_frame_width, exported_frame_height) != (64, 48):
            raise AssertionError(f"Unexpected export result: {verification_report['checks']['export']}")

        processing_log_content = video_interlacing_fix_app.processing_log_text.get("1.0", tk.END)
        verification_report["checks"]["visible_log"] = {
            "contains_analyze": "[ANALYZE]" in processing_log_content,
            "contains_flow": "[FLOW]" in processing_log_content,
            "contains_fix": "[FIX]" in processing_log_content,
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
        sys.stdout = original_stdout_stream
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
    run_video_interlacing_fix_verification()
#endregion
