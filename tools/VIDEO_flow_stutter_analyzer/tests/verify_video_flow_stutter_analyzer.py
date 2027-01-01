"""
Reusable backend/UI verification for VIDEO_flow_stutter_analyzer.py.

Generates a small deterministic synthetic video with a duplicate frame and a
frame-order discontinuity, compares the backup and updated implementations,
then exercises the CLI report path and PyQt GUI workflow. All artifacts are
kept inside tools/VIDEO_flow_stutter_analyzer/tests/ui_test_output/.
"""

import contextlib
import ctypes
import importlib.machinery
import importlib.util
import io
import json
import sys
import time
import traceback
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PyQt5 import QtCore, QtWidgets


VIDEO_FLOW_STUTTER_TOOL_DIRECTORY = Path(__file__).resolve().parents[1]
VIDEO_FLOW_STUTTER_PROJECT_ROOT = VIDEO_FLOW_STUTTER_TOOL_DIRECTORY.parents[1]
VIDEO_FLOW_STUTTER_MODULE_PATH = VIDEO_FLOW_STUTTER_TOOL_DIRECTORY / "VIDEO_flow_stutter_analyzer.py"
VIDEO_FLOW_STUTTER_BACKUP_PATH = VIDEO_FLOW_STUTTER_TOOL_DIRECTORY / "VIDEO_flow_stutter_analyzer.py.bak_style_update"
VIDEO_FLOW_STUTTER_TEST_OUTPUT_ROOT = VIDEO_FLOW_STUTTER_TOOL_DIRECTORY / "tests" / "ui_test_output" / "backend_verification"


def load_python_module_from_path(module_import_name, python_file_path):
    module_loader = importlib.machinery.SourceFileLoader(module_import_name, str(python_file_path))
    module_specification = importlib.util.spec_from_loader(module_import_name, module_loader)
    loaded_module = importlib.util.module_from_spec(module_specification)
    module_loader.exec_module(loaded_module)
    return loaded_module


def create_synthetic_flow_stutter_video(output_video_path, frame_count=36, frame_width=96, frame_height=64, frames_per_second=12.0):
    random_number_generator = np.random.RandomState(20270101)
    base_noise_image = random_number_generator.randint(0, 256, (frame_height, frame_width), dtype=np.uint8)
    base_noise_image = cv2.GaussianBlur(base_noise_image, (3, 3), 0)
    output_video_path.parent.mkdir(parents=True, exist_ok=True)
    video_writer = cv2.VideoWriter(
        str(output_video_path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        frames_per_second,
        (frame_width, frame_height),
    )
    if not video_writer.isOpened():
        raise RuntimeError(f"Could not open synthetic video writer: {output_video_path}")

    for output_frame_index in range(frame_count):
        underlying_source_index = output_frame_index
        if output_frame_index == 12:
            underlying_source_index = 11
        elif output_frame_index == 20:
            underlying_source_index = 21
        elif output_frame_index == 21:
            underlying_source_index = 20

        horizontal_shift_pixels = underlying_source_index
        vertical_shift_pixels = int(round(2.0 * np.sin(underlying_source_index / 7.0)))
        shifted_gray_frame = np.roll(
            base_noise_image,
            shift=(vertical_shift_pixels, horizontal_shift_pixels),
            axis=(0, 1),
        )
        shifted_color_frame = cv2.cvtColor(shifted_gray_frame, cv2.COLOR_GRAY2BGR)
        marker_x_position = 4 + (underlying_source_index % 20)
        cv2.rectangle(
            shifted_color_frame,
            (marker_x_position, 8),
            (marker_x_position + 12, 24),
            (30, 220, 80),
            -1,
        )
        cv2.putText(
            shifted_color_frame,
            str(output_frame_index % 10),
            (6, frame_height - 8),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
        video_writer.write(shifted_color_frame)
    video_writer.release()

    verification_capture = cv2.VideoCapture(str(output_video_path))
    written_video_frame_count = 0
    while True:
        video_frame_read_success, _video_frame = verification_capture.read()
        if not video_frame_read_success:
            break
        written_video_frame_count += 1
    verification_capture.release()
    return written_video_frame_count


def compare_numpy_array_list(first_array_list, second_array_list):
    if len(first_array_list) != len(second_array_list):
        return False
    return all(np.array_equal(first_array, second_array) for first_array, second_array in zip(first_array_list, second_array_list))


def normalize_analysis_result_dict(analysis_result_dict):
    normalized_result_dict = dict(analysis_result_dict)
    normalized_result_dict["resolution"] = list(normalized_result_dict["resolution"])
    return normalized_result_dict


def main():
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

    verification_case_name = "flow_stutter_case_" + datetime.now().strftime("%Y%m%d%H%M%S")
    verification_output_directory = VIDEO_FLOW_STUTTER_TEST_OUTPUT_ROOT / verification_case_name
    verification_output_directory.mkdir(parents=True, exist_ok=True)
    synthetic_video_path = verification_output_directory / "synthetic_flow_stutter.mp4"
    cli_report_path = verification_output_directory / "cli_flow_stutter_report.json"
    gui_export_report_path = verification_output_directory / "gui_flow_stutter_report.json"
    gui_screenshot_path = verification_output_directory / "flow_stutter_gui_screenshot.png"
    verification_report_path = verification_output_directory / "flow_stutter_verification_report.json"

    verification_checks = []
    verification_passed = True
    verification_error_text = ""

    def require_check(check_name, check_condition, check_details):
        check_passed = bool(check_condition)
        verification_checks.append({
            "name": check_name,
            "passed": check_passed,
            "details": check_details,
        })
        print(("PASS" if check_passed else "FAIL") + f" - {check_name}: {check_details}")
        if not check_passed:
            raise AssertionError(f"{check_name}: {check_details}")

    try:
        require_check(
            "tool module exists",
            VIDEO_FLOW_STUTTER_MODULE_PATH.is_file(),
            str(VIDEO_FLOW_STUTTER_MODULE_PATH),
        )
        require_check(
            "backup module exists",
            VIDEO_FLOW_STUTTER_BACKUP_PATH.is_file(),
            str(VIDEO_FLOW_STUTTER_BACKUP_PATH),
        )

        updated_module = load_python_module_from_path("updated_video_flow_stutter_analyzer", VIDEO_FLOW_STUTTER_MODULE_PATH)
        backup_module = load_python_module_from_path("backup_video_flow_stutter_analyzer", VIDEO_FLOW_STUTTER_BACKUP_PATH)

        written_frame_count = create_synthetic_flow_stutter_video(synthetic_video_path)
        require_check(
            "synthetic video written",
            written_frame_count == 36 and synthetic_video_path.stat().st_size > 0,
            f"frames={written_frame_count}, bytes={synthetic_video_path.stat().st_size}",
        )

        backup_analyzer = backup_module.FlowAnalyzer(resize_factor=0.5)
        updated_analyzer = updated_module.VideoFlowStutterAnalyzer(analysis_resize_factor=0.5)

        backup_frames_gray, backup_timestamps, backup_fps, backup_resolution = backup_analyzer.extract_frames(str(synthetic_video_path))
        updated_frames_gray, updated_timestamps, updated_fps, updated_resolution = updated_analyzer.extract_analysis_frames(str(synthetic_video_path))
        require_check(
            "frame extraction parity",
            len(backup_frames_gray) == len(updated_frames_gray) == 36
            and compare_numpy_array_list(backup_frames_gray, updated_frames_gray)
            and backup_timestamps == updated_timestamps
            and backup_fps == updated_fps
            and backup_resolution == updated_resolution,
            f"frames={len(updated_frames_gray)}, fps={updated_fps}, resolution={updated_resolution}",
        )

        backup_flow_fields = backup_analyzer.compute_optical_flow(backup_frames_gray)
        updated_flow_fields = updated_analyzer.compute_optical_flow_fields(updated_frames_gray)
        require_check(
            "optical flow parity",
            len(backup_flow_fields) == len(updated_flow_fields) == 35
            and compare_numpy_array_list(backup_flow_fields, updated_flow_fields),
            f"flow_fields={len(updated_flow_fields)}",
        )

        backup_frame_metrics = backup_analyzer.analyze_motion(backup_flow_fields, backup_frames_gray, backup_timestamps)
        updated_frame_metrics = updated_analyzer.analyze_frame_motion(updated_flow_fields, updated_frames_gray, updated_timestamps)
        backup_metric_dicts = [asdict(frame_metric) for frame_metric in backup_frame_metrics]
        updated_metric_dicts = [asdict(frame_metric) for frame_metric in updated_frame_metrics]
        require_check(
            "motion metrics parity",
            backup_metric_dicts == updated_metric_dicts,
            f"metrics={len(updated_metric_dicts)}",
        )

        backup_detected_anomalies = backup_analyzer.detect_anomalies(backup_frame_metrics, backup_fps)
        updated_detected_anomalies = updated_analyzer.detect_motion_anomalies(updated_frame_metrics, updated_fps)
        backup_anomaly_dicts = [asdict(motion_anomaly) for motion_anomaly in backup_detected_anomalies]
        updated_anomaly_dicts = [asdict(motion_anomaly) for motion_anomaly in updated_detected_anomalies]
        require_check(
            "anomaly detection parity",
            backup_anomaly_dicts == updated_anomaly_dicts,
            f"anomalies={len(updated_anomaly_dicts)}, types={sorted(set(a['anomaly_type'] for a in updated_anomaly_dicts))}",
        )
        require_check(
            "synthetic anomalies detected",
            len(updated_anomaly_dicts) > 0,
            f"anomalies={len(updated_anomaly_dicts)}",
        )

        backup_full_result = backup_analyzer.analyze_video(str(synthetic_video_path))
        updated_full_result = updated_analyzer.analyze_video_file(str(synthetic_video_path))
        updated_result_dict = asdict(updated_full_result)
        require_check(
            "full analysis parity",
            asdict(backup_full_result) == updated_result_dict,
            f"frames={updated_full_result.frame_count}, anomalies={len(updated_full_result.anomalies)}, "
            f"duplicates={updated_full_result.duplicate_frame_count}",
        )

        cli_stdout_buffer = io.StringIO()
        cli_exit_code = None
        with contextlib.redirect_stdout(cli_stdout_buffer):
            try:
                updated_module.run_video_flow_stutter_cli([
                    "--video", str(synthetic_video_path),
                    "--report", str(cli_report_path),
                    "--resize", "0.5",
                    "--max-frames", "0",
                ])
                cli_exit_code = 0
            except SystemExit as cli_system_exit:
                cli_exit_code = cli_system_exit.code
        cli_stdout_text = cli_stdout_buffer.getvalue()
        require_check(
            "CLI exit behavior",
            cli_exit_code in (0, 1),
            f"exit={cli_exit_code}",
        )
        require_check(
            "CLI report written",
            cli_report_path.is_file() and cli_report_path.stat().st_size > 0 and "[RESULT]" in cli_stdout_text,
            f"report_bytes={cli_report_path.stat().st_size if cli_report_path.exists() else 0}",
        )
        with open(cli_report_path, "r", encoding="utf-8") as cli_report_file:
            cli_report_data = json.load(cli_report_file)
        require_check(
            "CLI report schema parity",
            normalize_analysis_result_dict(cli_report_data) == normalize_analysis_result_dict(updated_result_dict),
            f"keys={sorted(cli_report_data.keys())}",
        )

        qt_application = QtWidgets.QApplication.instance()
        if qt_application is None:
            qt_application = QtWidgets.QApplication([])

        flow_stutter_gui = updated_module.VideoFlowStutterAnalyzerGUI()
        flow_stutter_gui.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
        flow_stutter_gui.resize(1400, 950)
        require_check(
            "GUI instantiation",
            flow_stutter_gui.windowTitle() == "VIDEO Flow Stutter Analyzer"
            and flow_stutter_gui.run_analysis_button.isEnabled()
            and not flow_stutter_gui.export_report_button.isEnabled(),
            "window, controls, and initial button states created",
        )

        base_stylesheet_text = flow_stutter_gui.styleSheet()
        require_check(
            "dark input styling",
            "background-color: #000000" in base_stylesheet_text
            and "color: #d3d3d3" in base_stylesheet_text,
            "QLineEdit/QSpinBox/QDoubleSpinBox/QTextEdit use black backgrounds and light grey text",
        )
        require_check(
            "static label styling",
            "QLabel" in base_stylesheet_text and "color: #b8b8b8" in base_stylesheet_text,
            "static labels use project light grey",
        )
        require_check(
            "blue scrollbar styling",
            "QScrollBar::handle:vertical" in base_stylesheet_text
            and "background-color: #1e90ff" in base_stylesheet_text
            and "background-color: #161616" in base_stylesheet_text,
            "blue sliders on dark troughs",
        )
        require_check(
            "category button styling",
            "#3d5c42" in flow_stutter_gui.browse_video_button.styleSheet()
            and "#3a5070" in flow_stutter_gui.run_analysis_button.styleSheet()
            and "#3d5c42" in flow_stutter_gui.export_report_button.styleSheet(),
            "green transport/file and blue processing styles applied",
        )

        flow_stutter_gui.resize_factor_spinbox.setValue(9.0)
        resize_high_clamp = flow_stutter_gui.resize_factor_spinbox.value()
        flow_stutter_gui.resize_factor_spinbox.setValue(0.01)
        resize_low_clamp = flow_stutter_gui.resize_factor_spinbox.value()
        flow_stutter_gui.maximum_frames_spinbox.setValue(-10)
        max_frames_low_clamp = flow_stutter_gui.maximum_frames_spinbox.value()
        flow_stutter_gui.maximum_frames_spinbox.setValue(200000)
        max_frames_high_clamp = flow_stutter_gui.maximum_frames_spinbox.value()
        flow_stutter_gui.resize_factor_spinbox.setValue(0.5)
        flow_stutter_gui.maximum_frames_spinbox.setValue(0)
        require_check(
            "numeric validation clamps",
            resize_high_clamp == 1.0
            and resize_low_clamp == 0.1
            and max_frames_low_clamp == 0
            and max_frames_high_clamp == 100000,
            f"resize=({resize_low_clamp},{resize_high_clamp}), max_frames=({max_frames_low_clamp},{max_frames_high_clamp})",
        )

        flow_stutter_gui.video_file_path_edit.setText(str(verification_output_directory / "missing_video.mp4"))
        flow_stutter_gui.start_flow_stutter_analysis()
        invalid_path_log_text = flow_stutter_gui.processing_log_textedit.toPlainText()
        require_check(
            "invalid path feedback",
            "[ERROR] Invalid video file" in invalid_path_log_text
            and flow_stutter_gui.analysis_status_label.text() == "Invalid video",
            "visible log and status both report invalid input",
        )

        flow_stutter_gui.video_file_path_edit.setText(str(synthetic_video_path))
        worker_console_capture = io.StringIO()
        worker_failure_messages = []
        worker_thread_state = {"finished": False}
        with contextlib.redirect_stdout(worker_console_capture):
            flow_stutter_gui.start_flow_stutter_analysis()
            analysis_worker = flow_stutter_gui.analysis_worker
            analysis_worker.analysis_failed.connect(worker_failure_messages.append)
            analysis_worker.finished.connect(lambda: worker_thread_state.__setitem__("finished", True))
            worker_wait_deadline = time.time() + 45.0
            while time.time() < worker_wait_deadline:
                qt_application.processEvents()
                if worker_thread_state["finished"]:
                    qt_application.processEvents()
                    break
                time.sleep(0.01)
            settling_deadline = time.time() + 2.0
            while time.time() < settling_deadline:
                qt_application.processEvents()
                if flow_stutter_gui.analysis_result is not None or worker_failure_messages:
                    break
                time.sleep(0.01)
        worker_console_text = worker_console_capture.getvalue()
        require_check(
            "GUI worker completed",
            worker_thread_state["finished"] and not worker_failure_messages and flow_stutter_gui.analysis_result is not None,
            f"finished={worker_thread_state['finished']}, failures={worker_failure_messages}",
        )
        require_check(
            "GUI result parity",
            asdict(flow_stutter_gui.analysis_result) == updated_result_dict,
            "worker result exactly matches direct updated analysis result",
        )
        require_check(
            "visible processing log",
            all(log_token in flow_stutter_gui.processing_log_textedit.toPlainText() for log_token in [
                "[EXTRACT]", "[FLOW]", "[ANOMALIES]", "[PRELOAD]", "[GUI] Analysis complete.",
            ]),
            "analysis lifecycle messages are visible in GUI log",
        )
        require_check(
            "console output multiplexing",
            "[EXTRACT]" in worker_console_text and "[FLOW]" in worker_console_text and "[PRELOAD]" in worker_console_text,
            "worker stdout is mirrored to both GUI and original console stream",
        )
        require_check(
            "analysis UI state updated",
            flow_stutter_gui.analysis_progress_bar.value() == 100
            and flow_stutter_gui.export_report_button.isEnabled()
            and flow_stutter_gui.goto_frame_spinbox.maximum() == updated_full_result.frame_count - 1
            and len(flow_stutter_gui.flow_stutter_timeline_widget.frame_metric_dicts) == updated_full_result.frame_count
            and len(flow_stutter_gui.preview_frames_color) == updated_full_result.frame_count
            and len(flow_stutter_gui.preview_flow_fields) == updated_full_result.frame_count - 1,
            f"progress={flow_stutter_gui.analysis_progress_bar.value()}, "
            f"preview_frames={len(flow_stutter_gui.preview_frames_color)}, "
            f"preview_flows={len(flow_stutter_gui.preview_flow_fields)}",
        )

        legacy_preview_widget = backup_module.FlowPreviewWidget()
        backup_flow_visualization = legacy_preview_widget._flow_to_color(backup_flow_fields[0])
        updated_flow_visualization = flow_stutter_gui.flow_stutter_preview_widget.convert_flow_field_to_color_image(updated_flow_fields[0])
        require_check(
            "flow visualization parity",
            np.array_equal(backup_flow_visualization, updated_flow_visualization),
            f"shape={updated_flow_visualization.shape}",
        )

        legacy_timeline_widget = backup_module.TimelineWidget()
        legacy_timeline_widget.set_data(backup_metric_dicts, backup_anomaly_dicts)
        legacy_timeline_widget.set_zoom(0.1, 0.5)
        flow_stutter_gui.flow_stutter_timeline_widget.set_timeline_zoom_range(0.1, 0.5)
        require_check(
            "timeline state parity",
            len(legacy_timeline_widget.metrics) == len(flow_stutter_gui.flow_stutter_timeline_widget.frame_metric_dicts)
            and len(legacy_timeline_widget.anomalies) == len(flow_stutter_gui.flow_stutter_timeline_widget.motion_anomaly_dicts)
            and legacy_timeline_widget.zoom_start == flow_stutter_gui.flow_stutter_timeline_widget.timeline_zoom_start_fraction
            and legacy_timeline_widget.zoom_end == flow_stutter_gui.flow_stutter_timeline_widget.timeline_zoom_end_fraction,
            f"zoom=({flow_stutter_gui.flow_stutter_timeline_widget.timeline_zoom_start_fraction},"
            f"{flow_stutter_gui.flow_stutter_timeline_widget.timeline_zoom_end_fraction})",
        )

        flow_stutter_gui.handle_timeline_frame_selected(5)
        require_check(
            "frame selection preview",
            flow_stutter_gui.goto_frame_spinbox.value() == 5
            and flow_stutter_gui.flow_stutter_preview_widget.preview_frame_image is not None
            and flow_stutter_gui.flow_stutter_preview_widget.optical_flow_field is not None,
            "frame 5 spinbox, frame image, and flow preview updated",
        )

        flow_stutter_gui.zoom_start_slider.setValue(100)
        flow_stutter_gui.zoom_end_slider.setValue(500)
        qt_application.processEvents()
        require_check(
            "zoom slider behavior",
            abs(flow_stutter_gui.flow_stutter_timeline_widget.timeline_zoom_start_fraction - 0.1) < 1e-9
            and abs(flow_stutter_gui.flow_stutter_timeline_widget.timeline_zoom_end_fraction - 0.5) < 1e-9,
            f"zoom=({flow_stutter_gui.flow_stutter_timeline_widget.timeline_zoom_start_fraction},"
            f"{flow_stutter_gui.flow_stutter_timeline_widget.timeline_zoom_end_fraction})",
        )

        flow_stutter_gui.show()
        flow_stutter_gui.flow_stutter_timeline_widget.repaint()
        flow_stutter_gui.flow_stutter_preview_widget.repaint()
        qt_application.processEvents()
        gui_screenshot_pixmap = flow_stutter_gui.grab()
        screenshot_saved = gui_screenshot_pixmap.save(str(gui_screenshot_path))
        require_check(
            "PyQt paint and screenshot",
            screenshot_saved and gui_screenshot_path.is_file() and gui_screenshot_path.stat().st_size > 0,
            f"screenshot_bytes={gui_screenshot_path.stat().st_size if gui_screenshot_path.exists() else 0}",
        )

        original_get_save_file_name = QtWidgets.QFileDialog.getSaveFileName
        QtWidgets.QFileDialog.getSaveFileName = staticmethod(lambda *args, **kwargs: (str(gui_export_report_path), "JSON (*.json)"))
        try:
            flow_stutter_gui.export_analysis_report()
        finally:
            QtWidgets.QFileDialog.getSaveFileName = original_get_save_file_name
        qt_application.processEvents()
        require_check(
            "GUI export written",
            gui_export_report_path.is_file() and gui_export_report_path.stat().st_size > 0
            and "[EXPORT] Report saved" in flow_stutter_gui.processing_log_textedit.toPlainText(),
            f"report_bytes={gui_export_report_path.stat().st_size if gui_export_report_path.exists() else 0}",
        )
        with open(gui_export_report_path, "r", encoding="utf-8") as gui_export_report_file:
            gui_export_report_data = json.load(gui_export_report_file)
        require_check(
            "GUI export schema parity",
            normalize_analysis_result_dict(gui_export_report_data) == normalize_analysis_result_dict(updated_result_dict),
            f"keys={sorted(gui_export_report_data.keys())}",
        )

        flow_stutter_gui.close()
        flow_stutter_gui.deleteLater()
        legacy_preview_widget.deleteLater()
        legacy_timeline_widget.deleteLater()
        qt_application.processEvents()

    except Exception:
        verification_passed = False
        verification_error_text = traceback.format_exc()
        print(verification_error_text)
    else:
        verification_passed = all(check_info["passed"] for check_info in verification_checks)

    verification_report = {
        "verification_passed": verification_passed,
        "tool_module_path": str(VIDEO_FLOW_STUTTER_MODULE_PATH),
        "backup_module_path": str(VIDEO_FLOW_STUTTER_BACKUP_PATH),
        "synthetic_video_path": str(synthetic_video_path),
        "cli_report_path": str(cli_report_path),
        "gui_export_report_path": str(gui_export_report_path),
        "gui_screenshot_path": str(gui_screenshot_path),
        "checks": verification_checks,
        "error": verification_error_text,
    }
    with open(verification_report_path, "w", encoding="utf-8") as verification_report_file:
        json.dump(verification_report, verification_report_file, indent=2)
    print(f"verification_report={verification_report_path}")
    return 0 if verification_passed else 1


if __name__ == "__main__":
    sys.exit(main())
