"""
Reusable backend/UI verification for tensor_namefix.py.

Compares the backup and updated implementations on tool-local synthetic
safetensors fixtures, exercises the full rename pipeline with the CivitAI
network query mocked out, and runs the Tkinter scan/fix workflows end-to-end.
All artifacts stay inside tools/TENSOR_namefix/tests/ui_test_output/.
"""

import contextlib
import ctypes
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path


TENSOR_NAMEFIX_TOOL_DIRECTORY = Path(__file__).resolve().parents[1]
TENSOR_NAMEFIX_MODULE_PATH = TENSOR_NAMEFIX_TOOL_DIRECTORY / "tensor_namefix.py"
TENSOR_NAMEFIX_BACKUP_PATH = TENSOR_NAMEFIX_TOOL_DIRECTORY / "tensor_namefix.py.bak_style_update"
TENSOR_NAMEFIX_TEST_OUTPUT_ROOT = TENSOR_NAMEFIX_TOOL_DIRECTORY / "tests" / "ui_test_output" / "backend_verification"
TENSOR_NAMEFIX_SYNTHETIC_CONTENT = b"tensor namefix synthetic safetensors payload\n" * 32
TENSOR_NAMEFIX_PREVIEW_CONTENT = b"\x89PNG\r\n\x1a\n" + b"tensor-namefix-preview" * 8


def load_python_module_from_path(module_import_name, python_file_path):
    module_loader = importlib.machinery.SourceFileLoader(module_import_name, str(python_file_path))
    module_specification = importlib.util.spec_from_loader(module_import_name, module_loader)
    loaded_module = importlib.util.module_from_spec(module_specification)
    module_loader.exec_module(loaded_module)
    return loaded_module


def create_tensor_namefix_fixture(fixture_root_path):
    fixture_root_path.mkdir(parents=True, exist_ok=True)
    bad_tensor_directory = fixture_root_path / "project_a" / "loras"
    bad_tensor_directory.mkdir(parents=True, exist_ok=True)
    bad_tensor_path = bad_tensor_directory / "V1.safetensors"
    bad_tensor_path.write_bytes(TENSOR_NAMEFIX_SYNTHETIC_CONTENT)
    (bad_tensor_directory / "V1.preview.png").write_bytes(TENSOR_NAMEFIX_PREVIEW_CONTENT)

    good_tensor_directory = fixture_root_path / "project_b"
    good_tensor_directory.mkdir(parents=True, exist_ok=True)
    (good_tensor_directory / "MyCoolPixelLora_v2.safetensors").write_bytes(b"good tensor a")
    (good_tensor_directory / "V1_23092359688433834.safetensors").write_bytes(b"good tensor b")
    return bad_tensor_path


def create_sample_civitai_model_info(tensor_sha256_hash):
    return {
        "id": 123456,
        "modelId": 7890,
        "name": "v2.0",
        "baseModel": "SDXL 1.0",
        "model": {"name": "Test Model Name", "type": "LORA", "nsfw": False, "poi": False},
        "files": [
            {
                "name": "Test_Model_v2.safetensors",
                "hashes": {"SHA256": tensor_sha256_hash, "CRC32": "00ff00ff"},
            }
        ],
        "images": [{"url": "https://example.com/preview.png", "nsfw": False, "width": 512}],
    }


def normalized_history_entries(history_file_path, fixture_root_path):
    with open(history_file_path, "r", encoding="utf-8") as history_input_file:
        history_entries = json.load(history_input_file)
    normalized_entries = []
    for history_entry in history_entries:
        normalized_entry = dict(history_entry)
        normalized_entry.pop("timestamp", None)
        for path_key in ("original_path", "new_path"):
            if normalized_entry.get(path_key):
                normalized_entry[path_key] = normalized_entry[path_key].replace(str(fixture_root_path), "<ROOT>")
        normalized_entries.append(normalized_entry)
    return normalized_entries


def normalized_pipeline_stdout(stdout_text, fixture_root_path):
    normalized_text = stdout_text.replace(str(fixture_root_path), "<ROOT>")
    normalized_text = re.sub(r"Time: \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", "Time: <TIME>", normalized_text)
    return normalized_text


def collect_fixture_file_tree(fixture_root_path):
    collected_tree = {}
    for artifact_path in sorted(fixture_root_path.rglob("*")):
        relative_artifact_path = artifact_path.relative_to(fixture_root_path).as_posix()
        if artifact_path.is_dir():
            collected_tree[relative_artifact_path] = {"type": "directory"}
        else:
            collected_tree[relative_artifact_path] = {
                "type": "file",
                "sha256": hashlib.sha256(artifact_path.read_bytes()).hexdigest(),
                "size": artifact_path.stat().st_size,
            }
    return collected_tree


def find_child_widgets_recursive(parent_widget):
    child_widgets = []
    for child_widget in parent_widget.winfo_children():
        child_widgets.append(child_widget)
        child_widgets.extend(find_child_widgets_recursive(child_widget))
    return child_widgets


def pump_gui_event_loop_until(root_window, condition_function, timeout_seconds=15.0):
    """Drive the real Tk mainloop until condition_function() is true or timeout.

    Worker threads in tensor_namefix marshal UI updates through root.after(),
    which only works while the main thread is inside mainloop() — manual
    update() pumping raises "main thread is not in main loop" in the worker.
    """
    pump_deadline_time = time.time() + timeout_seconds
    pump_state = {"condition_met": False}

    def poll_condition():
        if condition_function():
            pump_state["condition_met"] = True
            root_window.after(300, root_window.quit)
            return
        if time.time() >= pump_deadline_time:
            root_window.quit()
            return
        root_window.after(50, poll_condition)

    root_window.after(50, poll_condition)
    root_window.mainloop()
    return pump_state["condition_met"]


def run_tensor_namefix_pipeline_for_module(
    namefix_module,
    fixture_root_path,
    sample_model_info,
    transfer_delay_attribute_name,
    api_delay_attribute_name,
    query_function_attribute_name,
    process_function_name,
):
    original_transfer_delay = getattr(namefix_module, transfer_delay_attribute_name)
    original_api_delay = getattr(namefix_module, api_delay_attribute_name)
    original_query_function = getattr(namefix_module, query_function_attribute_name)
    setattr(namefix_module, transfer_delay_attribute_name, 0)
    setattr(namefix_module, api_delay_attribute_name, 0)
    setattr(namefix_module, query_function_attribute_name, lambda _tensor_hash: sample_model_info)
    pipeline_stdout_capture = io.StringIO()
    try:
        with contextlib.redirect_stdout(pipeline_stdout_capture):
            renamed_file_count = getattr(namefix_module, process_function_name)(
                str(fixture_root_path),
                require_hash_verify=True,
            )
    finally:
        setattr(namefix_module, transfer_delay_attribute_name, original_transfer_delay)
        setattr(namefix_module, api_delay_attribute_name, original_api_delay)
        setattr(namefix_module, query_function_attribute_name, original_query_function)
    return renamed_file_count, pipeline_stdout_capture.getvalue()


def main():
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

    verification_case_name = "tensor_namefix_case_" + datetime.now().strftime("%Y%m%d%H%M%S")
    verification_output_directory = TENSOR_NAMEFIX_TEST_OUTPUT_ROOT / verification_case_name
    verification_output_directory.mkdir(parents=True, exist_ok=True)
    verification_report_path = verification_output_directory / "tensor_namefix_verification_report.json"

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
            TENSOR_NAMEFIX_MODULE_PATH.is_file(),
            str(TENSOR_NAMEFIX_MODULE_PATH),
        )
        require_check(
            "backup module exists",
            TENSOR_NAMEFIX_BACKUP_PATH.is_file(),
            str(TENSOR_NAMEFIX_BACKUP_PATH),
        )

        updated_module = load_python_module_from_path("updated_tensor_namefix", TENSOR_NAMEFIX_MODULE_PATH)
        backup_module = load_python_module_from_path("backup_tensor_namefix", TENSOR_NAMEFIX_BACKUP_PATH)

        filename_test_cases = [
            "V1.safetensors",
            "v2.safetensors",
            "V3_1.safetensors",
            "V1 (3).safetensors",
            "V1 - Copy.safetensors",
            "model_copy2.safetensors",
            "trained_lora.safetensors",
            "Trained_LoRA_v1.safetensors",
            "lora-000006.TA_trained(5).safetensors",
            "traiend_lora.safetensors",
            "MyCoolPixelLora_v2.safetensors",
            "V1_23092359688433834.safetensors",
            "abcdef0123456789ab.safetensors",
            "some_model_NAMEFIX.safetensors",
            "33_v1.safetensors",
            "model.txt",
        ]
        backup_flag_results = [backup_module.flag_bad_name(test_filename) for test_filename in filename_test_cases]
        updated_flag_results = [updated_module.flag_tensor_namefix_bad_filename(test_filename) for test_filename in filename_test_cases]
        require_check(
            "bad-name flagging parity",
            backup_flag_results == updated_flag_results,
            f"cases={len(filename_test_cases)}, flagged={sum(1 for flagged, _reason in updated_flag_results if flagged)}",
        )

        copy_suffix_cases = ["V1 (3)", "model (2)", "V1 - Copy", "lora_copy", "name_copy2", "V1 (3) (2)"]
        require_check(
            "copy-suffix stripping parity",
            [backup_module.strip_copy_suffix(stem) for stem in copy_suffix_cases]
            == [updated_module.strip_tensor_namefix_copy_suffix(stem) for stem in copy_suffix_cases],
            f"cases={len(copy_suffix_cases)}",
        )
        require_check(
            "stem tokenization parity",
            [backup_module.tokenize_stem(stem) for stem in copy_suffix_cases]
            == [updated_module.tokenize_tensor_namefix_stem(stem) for stem in copy_suffix_cases],
            f"cases={len(copy_suffix_cases)}",
        )

        safe_name_cases = ["My Cool Model", "a__b___c", "  --name--  ", "///", "x" * 200]
        backup_safe_names = [backup_module.make_filename_safe(test_name, 50) for test_name in safe_name_cases]
        updated_safe_names = [updated_module.make_tensor_namefix_filename_safe(test_name, 50) for test_name in safe_name_cases]
        require_check(
            "filename-safe conversion parity",
            backup_safe_names == updated_safe_names,
            f"cases={len(safe_name_cases)}",
        )

        content_sha256_hash = hashlib.sha256(TENSOR_NAMEFIX_SYNTHETIC_CONTENT).hexdigest()
        sample_model_info = create_sample_civitai_model_info(content_sha256_hash)
        require_check(
            "basename building parity",
            backup_module.build_namefix_basename(sample_model_info)
            == updated_module.build_tensor_namefix_basename(sample_model_info)
            == "Test_Model_Name_v2.0_NAMEFIX",
            updated_module.build_tensor_namefix_basename(sample_model_info),
        )
        require_check(
            "hash verification parity",
            backup_module.verify_hash_in_model_info(sample_model_info, content_sha256_hash)
            == updated_module.verify_tensor_namefix_hash_in_model_info(sample_model_info, content_sha256_hash)
            is True,
            "matching SHA256 accepted",
        )

        hash_fixture_path = verification_output_directory / "hash_fixture.safetensors"
        hash_fixture_path.write_bytes(TENSOR_NAMEFIX_SYNTHETIC_CONTENT)
        backup_computed_hash = backup_module.compute_sha256_civitai(str(hash_fixture_path))
        updated_computed_hash = updated_module.compute_tensor_namefix_sha256(str(hash_fixture_path))
        require_check(
            "SHA256 computation parity",
            backup_computed_hash == updated_computed_hash == content_sha256_hash,
            content_sha256_hash[:16],
        )

        backup_scan_root = verification_output_directory / "backup_scan_fixture"
        updated_scan_root = verification_output_directory / "updated_scan_fixture"
        create_tensor_namefix_fixture(backup_scan_root)
        create_tensor_namefix_fixture(updated_scan_root)
        backup_scan_stdout = io.StringIO()
        updated_scan_stdout = io.StringIO()
        with contextlib.redirect_stdout(backup_scan_stdout):
            backup_scan_results = backup_module.scan_flagged_safetensors(str(backup_scan_root))
        with contextlib.redirect_stdout(updated_scan_stdout):
            updated_scan_results = updated_module.scan_tensor_namefix_flagged_safetensors(str(updated_scan_root))
        backup_scan_summary = [(os.path.basename(flagged_path), reason) for flagged_path, reason in backup_scan_results]
        updated_scan_summary = [(os.path.basename(flagged_path), reason) for flagged_path, reason in updated_scan_results]
        require_check(
            "scan result parity",
            backup_scan_summary == updated_scan_summary
            and len(updated_scan_summary) == 1
            and updated_scan_summary[0][0] == "V1.safetensors",
            str(updated_scan_summary),
        )
        require_check(
            "scan stdout parity",
            backup_scan_stdout.getvalue() == updated_scan_stdout.getvalue(),
            "relative scan log lines are identical",
        )

        sidecar_tensor_path = updated_scan_root / "project_a" / "loras" / "V1.safetensors"
        backup_sidecar_names = sorted(
            os.path.basename(sidecar_path)
            for sidecar_path in backup_module.find_sidecar_files(str(sidecar_tensor_path))
        )
        updated_sidecar_names = sorted(
            os.path.basename(sidecar_path)
            for sidecar_path in updated_module.find_tensor_namefix_sidecar_files(str(sidecar_tensor_path))
        )
        require_check(
            "sidecar discovery parity",
            backup_sidecar_names == updated_sidecar_names == ["V1.preview.png"],
            str(updated_sidecar_names),
        )
        require_check(
            "sidecar suffix parity",
            backup_module.sidecar_suffix("/x/V1.preview.png", "/x/V1.safetensors")
            == updated_module.get_tensor_namefix_sidecar_suffix("/x/V1.preview.png", "/x/V1.safetensors")
            == ".preview.png",
            ".preview.png",
        )

        backup_pipeline_root = verification_output_directory / "backup_pipeline_fixture"
        updated_pipeline_root = verification_output_directory / "updated_pipeline_fixture"
        create_tensor_namefix_fixture(backup_pipeline_root)
        create_tensor_namefix_fixture(updated_pipeline_root)
        backup_renamed_count, backup_pipeline_output = run_tensor_namefix_pipeline_for_module(
            backup_module,
            backup_pipeline_root,
            sample_model_info,
            "TRANSFER_DELAY",
            "API_RATE_LIMIT_DELAY",
            "get_model_info_by_hash",
            "namefix_process",
        )
        updated_renamed_count, updated_pipeline_output = run_tensor_namefix_pipeline_for_module(
            updated_module,
            updated_pipeline_root,
            sample_model_info,
            "TENSOR_NAMEFIX_TRANSFER_DELAY_SECONDS",
            "TENSOR_NAMEFIX_API_RATE_LIMIT_DELAY_SECONDS",
            "query_tensor_namefix_civitai_by_hash",
            "process_tensor_namefix_files",
        )
        require_check(
            "pipeline renamed count parity",
            backup_renamed_count == updated_renamed_count == 1,
            f"backup={backup_renamed_count}, updated={updated_renamed_count}",
        )
        require_check(
            "pipeline stdout parity",
            normalized_pipeline_stdout(backup_pipeline_output, backup_pipeline_root)
            == normalized_pipeline_stdout(updated_pipeline_output, updated_pipeline_root),
            "normalized pipeline logs are identical",
        )

        backup_file_tree = collect_fixture_file_tree(backup_pipeline_root)
        updated_file_tree = collect_fixture_file_tree(updated_pipeline_root)
        history_relative_name = updated_module.TENSOR_NAMEFIX_HISTORY_FILENAME
        backup_file_tree_without_history = {
            relative_path: artifact_info
            for relative_path, artifact_info in backup_file_tree.items()
            if relative_path != history_relative_name
        }
        updated_file_tree_without_history = {
            relative_path: artifact_info
            for relative_path, artifact_info in updated_file_tree.items()
            if relative_path != history_relative_name
        }
        require_check(
            "pipeline file tree parity",
            backup_file_tree_without_history == updated_file_tree_without_history,
            f"artifacts={len(updated_file_tree_without_history)}",
        )
        expected_renamed_tensor = updated_pipeline_root / "project_a" / "loras" / "Test_Model_Name_v2.0_NAMEFIX.safetensors"
        expected_renamed_preview = updated_pipeline_root / "project_a" / "loras" / "Test_Model_Name_v2.0_NAMEFIX.preview.png"
        expected_renamed_info = updated_pipeline_root / "project_a" / "loras" / "Test_Model_Name_v2.0_NAMEFIX.civitai.info"
        require_check(
            "pipeline rename outputs",
            expected_renamed_tensor.is_file()
            and expected_renamed_tensor.read_bytes() == TENSOR_NAMEFIX_SYNTHETIC_CONTENT
            and expected_renamed_preview.is_file()
            and expected_renamed_preview.read_bytes() == TENSOR_NAMEFIX_PREVIEW_CONTENT
            and expected_renamed_info.is_file(),
            "tensor, preview, and civitai info were renamed/written",
        )
        backup_history_entries = normalized_history_entries(backup_pipeline_root / history_relative_name, backup_pipeline_root)
        updated_history_entries = normalized_history_entries(updated_pipeline_root / history_relative_name, updated_pipeline_root)
        require_check(
            "pipeline history parity",
            backup_history_entries == updated_history_entries
            and len(updated_history_entries) == 1
            and updated_history_entries[0]["status"] == "renamed"
            and updated_history_entries[0]["hash_verified"] is True,
            f"entries={len(updated_history_entries)}",
        )

        tensor_namefix_gui = updated_module.TensorNamefixGUI()
        tensor_namefix_gui.tensor_namefix_root_window.withdraw()
        tensor_namefix_gui.tensor_namefix_root_window.update_idletasks()
        require_check(
            "GUI instantiation",
            tensor_namefix_gui.tensor_namefix_root_window.title()
            == "Tensor NameFix - Rename badly named safetensors via Civitai hash",
            "window and controls created",
        )

        tensor_ttk_style = updated_module.ttk.Style(tensor_namefix_gui.tensor_namefix_root_window)
        require_check(
            "dark input styling",
            tensor_ttk_style.lookup("TEntry", "fieldbackground") == updated_module.TENSOR_NAMEFIX_INPUT_FIELD_BG_COLOR
            and tensor_ttk_style.lookup("TEntry", "foreground") == updated_module.TENSOR_NAMEFIX_INPUT_FIELD_FG_COLOR
            and tensor_namefix_gui.tensor_namefix_log_text_widget.cget("bg") == updated_module.TENSOR_NAMEFIX_INPUT_FIELD_BG_COLOR,
            "entry and log use pure black inputs with light grey text",
        )
        require_check(
            "category button styling",
            tensor_ttk_style.lookup("analysis.TButton", "background") == "#3a5070"
            and tensor_ttk_style.lookup("useredit.TButton", "background") == "#57446e"
            and tensor_ttk_style.lookup("transport.TButton", "background") == "#3d5c42",
            "blue analysis, purple useredit, green transport styles",
        )
        require_check(
            "scrollbar styling",
            tensor_ttk_style.lookup("TScrollbar", "background") == updated_module.TENSOR_NAMEFIX_SCROLLBAR_SLIDER_COLOR
            and tensor_ttk_style.lookup("TScrollbar", "troughcolor") == updated_module.TENSOR_NAMEFIX_SCROLLBAR_TROUGH_COLOR,
            "blue slider on dark trough",
        )

        all_gui_widgets = find_child_widgets_recursive(tensor_namefix_gui.tensor_namefix_root_window)
        folder_path_labels = [
            child_widget
            for child_widget in all_gui_widgets
            if child_widget.winfo_class() == "Label" and child_widget.cget("text") == "Folder Path:"
        ]
        require_check(
            "static label styling",
            len(folder_path_labels) == 1
            and folder_path_labels[0].cget("fg") == updated_module.TENSOR_NAMEFIX_STATIC_LABEL_FG_COLOR,
            "static labels use project light grey",
        )

        tensor_namefix_gui.tensor_namefix_root_window.update()
        toggle_widgets = [child_widget for child_widget in all_gui_widgets if child_widget.winfo_class() == "Checkbutton"]
        require_check(
            "toggle face styling",
            len(toggle_widgets) == 1
            and toggle_widgets[0].cget("bg") == updated_module.TENSOR_NAMEFIX_TOGGLE_ON_BG_COLOR
            and toggle_widgets[0].cget("fg") == updated_module.TENSOR_NAMEFIX_TOGGLE_TEXT_COLOR,
            "initially enabled toggle is green with light-blue text",
        )
        tensor_namefix_gui.require_hash_verify_variable.set(False)
        tensor_namefix_gui.tensor_namefix_root_window.update()
        toggle_off_color = toggle_widgets[0].cget("bg")
        tensor_namefix_gui.require_hash_verify_variable.set(True)
        tensor_namefix_gui.tensor_namefix_root_window.update()
        toggle_on_color = toggle_widgets[0].cget("bg")
        require_check(
            "toggle trace synchronization",
            toggle_off_color == updated_module.TENSOR_NAMEFIX_TOGGLE_OFF_BG_COLOR
            and toggle_on_color == updated_module.TENSOR_NAMEFIX_TOGGLE_ON_BG_COLOR,
            f"off={toggle_off_color}, on={toggle_on_color}",
        )

        tensor_namefix_gui.tensor_folder_path_entry.delete(0, "end")
        tensor_namefix_gui.tensor_folder_path_entry.insert(0, str(verification_output_directory / "missing_folder"))
        tensor_namefix_gui.start_tensor_namefix_scan()
        invalid_folder_log_text = tensor_namefix_gui.tensor_namefix_log_text_widget.get("1.0", "end-1c")
        require_check(
            "invalid path feedback",
            "Error: Please enter a valid folder path." in invalid_folder_log_text,
            "visible log reports invalid input",
        )

        ui_scan_fixture_root = verification_output_directory / "ui_scan_fixture"
        create_tensor_namefix_fixture(ui_scan_fixture_root)
        tensor_namefix_gui.tensor_folder_path_entry.delete(0, "end")
        tensor_namefix_gui.tensor_folder_path_entry.insert(0, str(ui_scan_fixture_root))
        scan_console_capture = io.StringIO()
        with contextlib.redirect_stdout(scan_console_capture):
            tensor_namefix_gui.start_tensor_namefix_scan()
            scan_condition_met = pump_gui_event_loop_until(
                tensor_namefix_gui.tensor_namefix_root_window,
                lambda: "disabled" not in tensor_namefix_gui.scan_names_button.state()
                and tensor_namefix_gui.tensor_namefix_progress_label.cget("text") == "Done.",
            )
        scan_visible_log_text = tensor_namefix_gui.tensor_namefix_log_text_widget.get("1.0", "end-1c")
        scan_console_text = scan_console_capture.getvalue()
        require_check(
            "GUI scan worker completed",
            scan_condition_met
            and "disabled" not in tensor_namefix_gui.scan_names_button.state()
            and tensor_namefix_gui.tensor_namefix_progress_label.cget("text") == "Done.",
            "scan button re-enabled and progress marked done",
        )
        require_check(
            "GUI scan visible log",
            "Scan complete: 1 flagged" in scan_visible_log_text
            and "[Scan completed]" in scan_visible_log_text
            and "V1.safetensors" in scan_visible_log_text,
            "scan lifecycle and completion visible in log",
        )
        require_check(
            "GUI scan console multiplexing",
            "Found 3 safetensors file(s) to check" in scan_console_text
            and "[Scan completed]" in scan_console_text,
            "worker stdout reaches original console stream",
        )
        scan_report_paths = list(ui_scan_fixture_root.glob("00_namefix_scan_report_*.txt"))
        require_check(
            "GUI scan report written",
            len(scan_report_paths) == 1 and scan_report_paths[0].stat().st_size > 0,
            f"reports={len(scan_report_paths)}",
        )

        ui_process_fixture_root = verification_output_directory / "ui_process_fixture"
        create_tensor_namefix_fixture(ui_process_fixture_root)
        original_query_function = updated_module.query_tensor_namefix_civitai_by_hash
        original_transfer_delay = updated_module.TENSOR_NAMEFIX_TRANSFER_DELAY_SECONDS
        original_api_delay = updated_module.TENSOR_NAMEFIX_API_RATE_LIMIT_DELAY_SECONDS
        updated_module.query_tensor_namefix_civitai_by_hash = lambda _tensor_hash: sample_model_info
        updated_module.TENSOR_NAMEFIX_TRANSFER_DELAY_SECONDS = 0
        updated_module.TENSOR_NAMEFIX_API_RATE_LIMIT_DELAY_SECONDS = 0
        process_console_capture = io.StringIO()
        try:
            tensor_namefix_gui.tensor_folder_path_entry.delete(0, "end")
            tensor_namefix_gui.tensor_folder_path_entry.insert(0, str(ui_process_fixture_root))
            with contextlib.redirect_stdout(process_console_capture):
                tensor_namefix_gui.start_tensor_namefix_process()
                process_condition_met = pump_gui_event_loop_until(
                    tensor_namefix_gui.tensor_namefix_root_window,
                    lambda: "disabled" not in tensor_namefix_gui.fix_names_button.state()
                    and tensor_namefix_gui.tensor_namefix_progress_label.cget("text") == "Done.",
                )
        finally:
            updated_module.query_tensor_namefix_civitai_by_hash = original_query_function
            updated_module.TENSOR_NAMEFIX_TRANSFER_DELAY_SECONDS = original_transfer_delay
            updated_module.TENSOR_NAMEFIX_API_RATE_LIMIT_DELAY_SECONDS = original_api_delay

        ui_renamed_tensor_path = ui_process_fixture_root / "project_a" / "loras" / "Test_Model_Name_v2.0_NAMEFIX.safetensors"
        process_visible_log_text = tensor_namefix_gui.tensor_namefix_log_text_widget.get("1.0", "end-1c")
        process_console_text = process_console_capture.getvalue()
        require_check(
            "GUI fix worker completed",
            process_condition_met
            and "disabled" not in tensor_namefix_gui.fix_names_button.state()
            and tensor_namefix_gui.tensor_namefix_progress_label.cget("text") == "Done."
            and ui_renamed_tensor_path.is_file()
            and ui_renamed_tensor_path.read_bytes() == TENSOR_NAMEFIX_SYNTHETIC_CONTENT,
            "fix button re-enabled and tensor renamed",
        )
        require_check(
            "GUI fix visible log",
            "RENAMED: V1.safetensors" in process_visible_log_text
            and "[Namefix completed]" in process_visible_log_text,
            "rename lifecycle and completion visible in log",
        )
        require_check(
            "GUI fix console multiplexing",
            "RENAMED: V1.safetensors" in process_console_text
            and "[Namefix completed]" in process_console_text,
            "process stdout reaches original console stream",
        )
        process_report_paths = list(ui_process_fixture_root.glob("00_namefix_report_*.txt"))
        require_check(
            "GUI fix report written",
            len(process_report_paths) == 1 and process_report_paths[0].stat().st_size > 0,
            f"reports={len(process_report_paths)}",
        )

        tensor_namefix_gui.tensor_namefix_root_window.destroy()

    except Exception:
        verification_passed = False
        verification_error_text = traceback.format_exc()
        print(verification_error_text)
    else:
        verification_passed = all(check_info["passed"] for check_info in verification_checks)

    verification_report = {
        "verification_passed": verification_passed,
        "tool_module_path": str(TENSOR_NAMEFIX_MODULE_PATH),
        "backup_module_path": str(TENSOR_NAMEFIX_BACKUP_PATH),
        "checks": verification_checks,
        "error": verification_error_text,
    }
    with open(verification_report_path, "w", encoding="utf-8") as verification_report_file:
        json.dump(verification_report, verification_report_file, indent=2)
    print(f"verification_report={verification_report_path}")
    return 0 if verification_passed else 1


if __name__ == "__main__":
    sys.exit(main())
