"""
Reusable backend/UI verification for lora_project_structure_generator.py.

Compares the backup and updated implementations on tool-local synthetic LoRA
fixtures: pure-function parity for naming/pairing/parsing helpers, settings
round-trips with redirected settings paths, and full standard+wan22 pipeline
runs with downloads mocked out. Runs the Tkinter GUI end-to-end in a real
mainloop with a mocked downloader. All artifacts stay inside
tools/LORA_project_structure_generator/tests/ui_test_output/.
"""

import contextlib
import ctypes
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path


LORA_STRUCTURE_TOOL_DIRECTORY = Path(__file__).resolve().parents[1]
LORA_STRUCTURE_MODULE_PATH = LORA_STRUCTURE_TOOL_DIRECTORY / "lora_project_structure_generator.py"
LORA_STRUCTURE_BACKUP_PATH = LORA_STRUCTURE_TOOL_DIRECTORY / "lora_project_structure_generator.py.bak_style_update"
LORA_STRUCTURE_TEST_OUTPUT_ROOT = LORA_STRUCTURE_TOOL_DIRECTORY / "tests" / "ui_test_output" / "backend_verification"


def load_python_module_from_path(module_import_name, python_file_path):
    module_loader = importlib.machinery.SourceFileLoader(module_import_name, str(python_file_path))
    module_specification = importlib.util.spec_from_loader(module_import_name, module_loader)
    loaded_module = importlib.util.module_from_spec(module_specification)
    module_loader.exec_module(loaded_module)
    return loaded_module


def create_tiny_png_bytes():
    """Create valid PNG bytes without requiring PIL in the verifier itself."""
    import zlib
    import struct

    def png_chunk(chunk_type_bytes, chunk_data_bytes):
        png_chunk_data = chunk_type_bytes + chunk_data_bytes
        return struct.pack(">I", len(chunk_data_bytes)) + png_chunk_data + struct.pack(">I", zlib.crc32(png_chunk_data))

    png_signature = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)
    raw_scanline_data = b""
    for _pixel_row in range(4):
        raw_scanline_data += b"\x00" + b"\x40\x80\xc0" * 4
    idat_data = zlib.compress(raw_scanline_data)
    return (
        png_signature
        + png_chunk(b"IHDR", ihdr_data)
        + png_chunk(b"IDAT", idat_data)
        + png_chunk(b"IEND", b"")
    )


TINY_PNG_BYTES = create_tiny_png_bytes()


def make_mock_download_function():
    """Build a download_media replacement that writes a valid tiny PNG offline."""
    def mock_download_media(_media_url, save_path, progress_callback=None):
        final_media_path = os.path.splitext(save_path)[0] + ".png"
        with open(final_media_path, "wb") as media_output_file:
            media_output_file.write(TINY_PNG_BYTES)
        print(f"  Saved media: {os.path.basename(final_media_path)}")
        return final_media_path
    return mock_download_media


def create_sample_info_data(lora_display_name):
    return {
        "id": 728297,
        "name": lora_display_name,
        "images": [
            {
                "url": "https://example.invalid/image1.png",
                "nsfwLevel": 1,
                "meta": {
                    "prompt": "pixel art style, fantasy character, detailed armor",
                    "negativePrompt": "blurry, low quality",
                },
            },
            {
                "url": "https://example.invalid/image2.png",
                "nsfwLevel": 1,
                "meta": {
                    "prompt": "retro game art, 8bit warrior <lora:coolmodel_v1_HIGH:0.7>",
                    "negativePrompt": "blurry",
                },
            },
        ],
    }


def create_lora_input_fixture(input_root_path):
    """Create a synthetic LoRA input tree: a wan22 pair plus a singleton."""
    input_root_path.mkdir(parents=True, exist_ok=True)
    lora_file_specs = [
        ("coolmodel_v1_HIGH.safetensors", "coolmodel_v1_HIGH"),
        ("coolmodel_v1_LOW.safetensors", "coolmodel_v1_LOW"),
        ("simplelora.safetensors", "simplelora"),
    ]
    for lora_filename, lora_display_name in lora_file_specs:
        lora_file_path = input_root_path / lora_filename
        lora_file_path.write_bytes(b"fake lora weights " + lora_filename.encode("utf-8"))
        info_file_path = input_root_path / (lora_file_path.stem + ".civitai.info")
        with open(info_file_path, "w", encoding="utf-8") as info_output_file:
            json.dump(create_sample_info_data(lora_display_name), info_output_file, indent=2)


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


def normalized_pipeline_output(stdout_text, *root_paths):
    normalized_text = stdout_text
    for root_path in root_paths:
        normalized_text = normalized_text.replace(str(root_path), "<ROOT>")
    return normalized_text


def pump_gui_event_loop_until(root_window, condition_function, timeout_seconds=20.0):
    """Drive the real Tk mainloop until condition_function() is true or timeout."""
    pump_deadline_time = time.time() + timeout_seconds
    pump_state = {"condition_met": False}

    def poll_condition():
        if condition_function():
            pump_state["condition_met"] = True
            root_window.after(400, root_window.quit)
            return
        if time.time() >= pump_deadline_time:
            root_window.quit()
            return
        root_window.after(50, poll_condition)

    root_window.after(50, poll_condition)
    root_window.mainloop()
    return pump_state["condition_met"]


def run_pipeline_for_module(
    structure_module,
    input_folder_path,
    output_folder_path,
    download_attribute_name,
    delay_attribute_name,
    process_function_name,
):
    original_download_function = getattr(structure_module, download_attribute_name)
    original_download_delay = getattr(structure_module, delay_attribute_name)
    setattr(structure_module, download_attribute_name, make_mock_download_function())
    setattr(structure_module, delay_attribute_name, 0)
    pipeline_stdout_capture = io.StringIO()
    try:
        with contextlib.redirect_stdout(pipeline_stdout_capture):
            getattr(structure_module, process_function_name)(str(input_folder_path), str(output_folder_path))
    finally:
        setattr(structure_module, download_attribute_name, original_download_function)
        setattr(structure_module, delay_attribute_name, original_download_delay)
    return pipeline_stdout_capture.getvalue()


def main():
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

    verification_case_name = "lora_structure_case_" + datetime.now().strftime("%Y%m%d%H%M%S")
    verification_output_directory = LORA_STRUCTURE_TEST_OUTPUT_ROOT / verification_case_name
    verification_output_directory.mkdir(parents=True, exist_ok=True)
    verification_report_path = verification_output_directory / "lora_structure_verification_report.json"

    verification_checks = []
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

    lora_structure_gui = None
    original_stdout_stream = sys.stdout
    try:
        require_check(
            "tool module exists",
            LORA_STRUCTURE_MODULE_PATH.is_file(),
            str(LORA_STRUCTURE_MODULE_PATH),
        )
        require_check(
            "backup module exists",
            LORA_STRUCTURE_BACKUP_PATH.is_file(),
            str(LORA_STRUCTURE_BACKUP_PATH),
        )

        updated_module = load_python_module_from_path("updated_lora_structure", LORA_STRUCTURE_MODULE_PATH)
        backup_module = load_python_module_from_path("backup_lora_structure", LORA_STRUCTURE_BACKUP_PATH)

        # --- pure function parity ---
        folder_name_cases = [
            "My Cool Model v1.0", "some-lora_name", "weird!!name##here",
            "___leading", "trailing___", "a.b.c.d", "spaces   many",
        ]
        require_check(
            "folder-name sanitize parity",
            [backup_module.sanitize_folder_name(case) for case in folder_name_cases]
            == [updated_module.sanitize_lora_structure_folder_name(case) for case in folder_name_cases],
            f"cases={len(folder_name_cases)}",
        )

        variant_name_cases = [
            "coolmodel_v1_HIGH", "coolmodel_v1_LOW", "model_highnoise_v2", "model_lownoise",
            "some-lora-h", "some-lora-l", "plainlora", "highlander", "lowlight",
            "My HIGH noise model", "a_b_L_1", "xyzh", "model_H", "model_l",
        ]
        require_check(
            "high/low variant detection parity",
            [(backup_module.is_high_variant(case), backup_module.is_low_variant(case)) for case in variant_name_cases]
            == [(updated_module.is_lora_structure_high_variant(case), updated_module.is_lora_structure_low_variant(case)) for case in variant_name_cases],
            f"cases={len(variant_name_cases)}",
        )
        require_check(
            "variant keyword removal parity",
            [backup_module.remove_variant_keywords(case) for case in variant_name_cases]
            == [updated_module.remove_lora_structure_variant_keywords(case) for case in variant_name_cases],
            f"cases={len(variant_name_cases)}",
        )
        require_check(
            "separator normalization parity",
            [backup_module.normalize_separators(case) for case in variant_name_cases]
            == [updated_module.normalize_lora_structure_separators(case) for case in variant_name_cases],
            f"cases={len(variant_name_cases)}",
        )
        require_check(
            "wan22 info extraction parity",
            [backup_module.extract_wan22_info(case) for case in variant_name_cases]
            == [updated_module.extract_lora_structure_wan22_info(case) for case in variant_name_cases],
            f"cases={len(variant_name_cases)}",
        )

        fake_lora_name_pool = [
            "coolmodel_v1_HIGH.safetensors", "coolmodel_v1_LOW.safetensors",
            "another_HIGH_noise.safetensors", "simplelora.safetensors",
            "pairless_LOW.safetensors", "mymodel-h.safetensors", "mymodel-l.safetensors",
        ]
        fake_lora_paths = [Path("/fake") / fake_name for fake_name in fake_lora_name_pool]
        backup_pair_results = backup_module.find_wan22_lora_pairs(fake_lora_paths, include_singletons=True)
        updated_pair_results = updated_module.find_lora_structure_wan22_pairs(fake_lora_paths, include_singletons=True)

        def normalized_pair_results(pair_results):
            normalized_results = []
            for pair_entry in pair_results:
                normalized_entry = {}
                for entry_key, entry_value in sorted(pair_entry.items()):
                    normalized_entry[entry_key] = entry_value.name if isinstance(entry_value, Path) else entry_value
                normalized_results.append(normalized_entry)
            return normalized_results

        require_check(
            "wan22 pair detection parity",
            normalized_pair_results(backup_pair_results) == normalized_pair_results(updated_pair_results),
            f"entries={len(updated_pair_results)}, pairs={sum(1 for e in updated_pair_results if e.get('is_pair'))}",
        )

        parameters_string_cases = [
            "a beautiful prompt\nNegative prompt: ugly, bad\nSteps: 20, Sampler: Euler",
            "simple prompt only",
            "prompt text\nNegative prompt: negative stuff",
            "",
            "multi\nline\nprompt\nNegative prompt: multi\nline negative\nSteps: 30",
        ]
        require_check(
            "parameters string parsing parity",
            [backup_module.parse_parameters_string(case) for case in parameters_string_cases]
            == [updated_module.parse_lora_structure_parameters_string(case) for case in parameters_string_cases],
            f"cases={len(parameters_string_cases)}",
        )

        lora_tag_cases = [
            ("plain prompt text", "mylora", 0.8),
            ("already has <lora:mylora:0.5> tag", "mylora", 0.8),
            ("", "mylora", 0.8),
            ("  spaced prompt  ", "other_lora", 0.9),
            ("case test <LORA:MYLORA:1.0>", "mylora", 0.8),
        ]
        require_check(
            "lora tag injection parity",
            [backup_module.ensure_lora_tag_in_prompt(*case) for case in lora_tag_cases]
            == [updated_module.ensure_lora_structure_tag_in_prompt(*case) for case in lora_tag_cases],
            f"cases={len(lora_tag_cases)}",
        )

        url_extension_cases = [
            "https://x.com/a.png", "https://x.com/a.jpg?size=1", "https://x.com/v.mp4",
            "https://x.com/v.webm", "https://x.com/noext", "https://x.com/a.JPEG",
        ]
        content_type_cases = [
            "image/png", "image/jpeg", "image/webp", "video/mp4", "video/webm",
            "video/quicktime", "video/x-msvideo", "video/x-matroska", "text/html",
        ]
        require_check(
            "url extension detection parity",
            [backup_module.get_extension_from_url(case) for case in url_extension_cases]
            == [updated_module.get_lora_structure_extension_from_url(case) for case in url_extension_cases],
            f"cases={len(url_extension_cases)}",
        )
        require_check(
            "content-type extension parity",
            [backup_module.get_extension_from_content_type(case) for case in content_type_cases]
            == [updated_module.get_lora_structure_extension_from_content_type(case) for case in content_type_cases],
            f"cases={len(content_type_cases)}",
        )

        # media header identification parity on synthetic binary fixtures
        media_header_fixtures = {
            "png": b"\x89PNG\r\n\x1a\n" + b"\x00" * 24,
            "jpeg": b"\xff\xd8\xff\xe0" + b"\x00" * 28,
            "gif": b"GIF89a" + b"\x00" * 26,
            "webp": b"RIFF" + b"\x00" * 4 + b"WEBP" + b"\x00" * 20,
            "mp4": b"\x00\x00\x00\x18ftypisom" + b"\x00" * 16,
            "avi": b"RIFF" + b"\x00" * 4 + b"AVI " + b"\x00" * 20,
        }
        media_header_results_parity = True
        for fixture_extension_name, fixture_bytes in media_header_fixtures.items():
            backup_fixture_path = verification_output_directory / f"backup_header_test.{fixture_extension_name}.bin"
            backup_fixture_path.write_bytes(fixture_bytes)
            backup_header_result = backup_module.is_valid_media_header(str(backup_fixture_path))
            updated_header_result = updated_module.identify_lora_structure_media_extension(str(backup_fixture_path))
            if backup_header_result != updated_header_result:
                media_header_results_parity = False
        require_check(
            "media header identification parity",
            media_header_results_parity,
            f"fixtures={len(media_header_fixtures)}",
        )

        embedded_prompt_fixture = verification_output_directory / "embedded_prompt_fixture.bin"
        embedded_prompt_payload = (
            b"\x00" * 1024
            + b'{"positive_prompt": "a positive test prompt", "negative_prompt": "a negative test prompt"}'
        )
        embedded_prompt_fixture.write_bytes(embedded_prompt_payload)
        require_check(
            "embedded prompt extraction parity",
            backup_module.extract_embedded_prompt(str(embedded_prompt_fixture))
            == updated_module.extract_lora_structure_embedded_prompt(str(embedded_prompt_fixture)),
            "positive/negative prompt dict identical",
        )

        # settings round-trip parity with redirected settings paths
        backup_settings_path = verification_output_directory / "backup_settings.json"
        updated_settings_path = verification_output_directory / "updated_settings.json"
        backup_module.SETTINGS_FILE = str(backup_settings_path)
        updated_module.LORA_PROJECT_STRUCTURE_SETTINGS_FILE_PATH = str(updated_settings_path)
        for operation_index in range(10):
            operation_args = (
                f"/input_{operation_index % 4}",
                f"/output_{operation_index % 4}",
                operation_index % 2 == 0,
                operation_index % 3 == 0,
            )
            backup_module.add_saved_operation(*operation_args, model_affix="flux")
            updated_module.add_lora_structure_saved_operation(*operation_args, model_affix="flux")
        backup_settings_entries = backup_module.load_settings()
        updated_settings_entries = updated_module.load_lora_structure_settings()
        require_check(
            "settings save/load parity",
            backup_settings_entries == updated_settings_entries
            and len(updated_settings_entries) == 8,
            f"entries={len(updated_settings_entries)}, dedupe+limit behavior identical",
        )

        # model file discovery parity
        discovery_input_root = verification_output_directory / "discovery_input"
        create_lora_input_fixture(discovery_input_root / "sub")
        (discovery_input_root / "not_a_lora.txt").write_text("ignore me")
        backup_discovered = sorted(
            os.path.relpath(str(found_path), str(discovery_input_root))
            for found_path in backup_module.find_lora_files(str(discovery_input_root))
        )
        updated_discovered = sorted(
            os.path.relpath(str(found_path), str(discovery_input_root))
            for found_path in updated_module.find_lora_structure_model_files(str(discovery_input_root))
        )
        require_check(
            "lora file discovery parity",
            backup_discovered == updated_discovered and len(updated_discovered) == 3,
            f"found={len(updated_discovered)}",
        )

        # info file loading parity (both naming conventions)
        backup_loaded_info = backup_module.load_info_file(discovery_input_root / "sub" / "simplelora.safetensors")
        updated_loaded_info = updated_module.load_lora_structure_info_file(discovery_input_root / "sub" / "simplelora.safetensors")
        require_check(
            "info file loading parity",
            backup_loaded_info == updated_loaded_info and updated_loaded_info["name"] == "simplelora",
            "base-name .civitai.info convention",
        )

        # --- full pipeline parity, standard mode ---
        backup_standard_input = verification_output_directory / "backup_standard_input"
        backup_standard_output = verification_output_directory / "backup_standard_output"
        updated_standard_input = verification_output_directory / "updated_standard_input"
        updated_standard_output = verification_output_directory / "updated_standard_output"
        create_lora_input_fixture(backup_standard_input)
        create_lora_input_fixture(updated_standard_input)

        backup_standard_stdout = run_pipeline_for_module(
            backup_module,
            backup_standard_input,
            backup_standard_output,
            "download_media",
            "DOWNLOAD_DELAY",
            "process_lora_folder",
        )
        updated_standard_stdout = run_pipeline_for_module(
            updated_module,
            updated_standard_input,
            updated_standard_output,
            "download_lora_structure_media",
            "LORA_PROJECT_STRUCTURE_DOWNLOAD_DELAY_SECONDS",
            "process_lora_structure_folder",
        )
        require_check(
            "standard pipeline stdout parity",
            normalized_pipeline_output(backup_standard_stdout, backup_standard_input, backup_standard_output)
            == normalized_pipeline_output(updated_standard_stdout, updated_standard_input, updated_standard_output),
            "normalized standard-mode logs identical",
        )
        require_check(
            "standard pipeline file tree parity",
            collect_fixture_file_tree(backup_standard_output) == collect_fixture_file_tree(updated_standard_output),
            f"artifacts={len(collect_fixture_file_tree(updated_standard_output))}",
        )
        standard_prompt_file = updated_standard_output / "simplelora" / "prompt" / "prompt_flux.md"
        require_check(
            "standard pipeline prompt content",
            standard_prompt_file.is_file()
            and "<lora:simplelora:0.8>" in standard_prompt_file.read_text(encoding="utf-8"),
            "lora tag injected into saved prompt",
        )
        existing_tag_prompt_file = updated_standard_output / "simplelora" / "prompt" / "prompt_flux_02.md"
        require_check(
            "existing lora tag preserved",
            existing_tag_prompt_file.is_file()
            and "<lora:coolmodel_v1_HIGH:0.7>" in existing_tag_prompt_file.read_text(encoding="utf-8"),
            "pre-existing tag not duplicated",
        )

        # skip-existing behavior: second run should skip everything
        backup_second_run_stdout = run_pipeline_for_module(
            backup_module,
            backup_standard_input,
            backup_standard_output,
            "download_media",
            "DOWNLOAD_DELAY",
            "process_lora_folder",
        )
        updated_second_run_stdout = run_pipeline_for_module(
            updated_module,
            updated_standard_input,
            updated_standard_output,
            "download_lora_structure_media",
            "LORA_PROJECT_STRUCTURE_DOWNLOAD_DELAY_SECONDS",
            "process_lora_structure_folder",
        )
        require_check(
            "skip-existing stdout parity",
            normalized_pipeline_output(backup_second_run_stdout, backup_standard_input, backup_standard_output)
            == normalized_pipeline_output(updated_second_run_stdout, updated_standard_input, updated_standard_output)
            and "SKIPPED" in updated_second_run_stdout,
            "second run skips existing projects identically",
        )

        # --- full pipeline parity, wan22 mode ---
        backup_wan22_input = verification_output_directory / "backup_wan22_input"
        backup_wan22_output = verification_output_directory / "backup_wan22_output"
        updated_wan22_input = verification_output_directory / "updated_wan22_input"
        updated_wan22_output = verification_output_directory / "updated_wan22_output"
        create_lora_input_fixture(backup_wan22_input)
        create_lora_input_fixture(updated_wan22_input)

        backup_wan22_stdout = run_pipeline_for_module(
            backup_module,
            backup_wan22_input,
            backup_wan22_output,
            "download_media",
            "DOWNLOAD_DELAY",
            "process_wan22_lora_folder",
        )
        updated_wan22_stdout = run_pipeline_for_module(
            updated_module,
            updated_wan22_input,
            updated_wan22_output,
            "download_lora_structure_media",
            "LORA_PROJECT_STRUCTURE_DOWNLOAD_DELAY_SECONDS",
            "process_lora_structure_wan22_folder",
        )
        require_check(
            "wan22 pipeline stdout parity",
            normalized_pipeline_output(backup_wan22_stdout, backup_wan22_input, backup_wan22_output)
            == normalized_pipeline_output(updated_wan22_stdout, updated_wan22_input, updated_wan22_output),
            "normalized wan22-mode logs identical",
        )
        backup_wan22_tree = collect_fixture_file_tree(backup_wan22_output)
        updated_wan22_tree = collect_fixture_file_tree(updated_wan22_output)
        require_check(
            "wan22 pipeline file tree parity",
            backup_wan22_tree == updated_wan22_tree,
            f"artifacts={len(updated_wan22_tree)}",
        )
        wan22_pair_prompt = updated_wan22_output / "coolmodel_v1" / "prompt" / "prompt_video_wan22.md"
        require_check(
            "wan22 pair project created",
            wan22_pair_prompt.is_file()
            and "<lora:coolmodel_v1_HIGH:0.9>" in wan22_pair_prompt.read_text(encoding="utf-8"),
            "single merged project with HIGH-variant tag at 0.9 strength",
        )

        # --- GUI verification ---
        gui_fixture_input = verification_output_directory / "gui_input"
        gui_fixture_output = verification_output_directory / "gui_output"
        gui_settings_path = verification_output_directory / "gui_settings.json"
        create_lora_input_fixture(gui_fixture_input)
        gui_fixture_output.mkdir(parents=True, exist_ok=True)

        original_settings_file_path = updated_module.LORA_PROJECT_STRUCTURE_SETTINGS_FILE_PATH
        updated_module.LORA_PROJECT_STRUCTURE_SETTINGS_FILE_PATH = str(gui_settings_path)
        original_gui_download = updated_module.download_lora_structure_media
        original_gui_delay = updated_module.LORA_PROJECT_STRUCTURE_DOWNLOAD_DELAY_SECONDS
        updated_module.download_lora_structure_media = make_mock_download_function()
        updated_module.LORA_PROJECT_STRUCTURE_DOWNLOAD_DELAY_SECONDS = 0
        try:
            lora_structure_gui = updated_module.LoraProjectStructureGeneratorGUI()
            lora_structure_gui.lora_structure_root_window.withdraw()
            lora_structure_gui.lora_structure_root_window.update_idletasks()
            require_check(
                "GUI instantiation",
                lora_structure_gui.lora_structure_root_window.title() == "LoRA Project Structure Generator",
                "window and controls created",
            )

            lora_structure_ttk_style = updated_module.ttk.Style(lora_structure_gui.lora_structure_root_window)
            require_check(
                "dark input styling",
                lora_structure_ttk_style.lookup("TEntry", "fieldbackground") == updated_module.LORA_PROJECT_STRUCTURE_INPUT_FIELD_BG_COLOR
                and lora_structure_ttk_style.lookup("TEntry", "foreground") == updated_module.LORA_PROJECT_STRUCTURE_INPUT_FIELD_FG_COLOR
                and lora_structure_gui.lora_structure_log_text_widget.cget("bg") == updated_module.LORA_PROJECT_STRUCTURE_INPUT_FIELD_BG_COLOR,
                "entries and log use pure black with light grey text",
            )
            require_check(
                "category button styling",
                lora_structure_ttk_style.lookup("analysis.TButton", "background") == "#3a5070"
                and lora_structure_ttk_style.lookup("transport.TButton", "background") == "#3d5c42"
                and lora_structure_ttk_style.lookup("useredit.TButton", "background") == "#57446e",
                "blue analysis, green transport, purple useredit styles",
            )
            require_check(
                "scrollbar styling",
                lora_structure_ttk_style.lookup("TScrollbar", "background") == updated_module.LORA_PROJECT_STRUCTURE_SCROLLBAR_SLIDER_COLOR
                and lora_structure_ttk_style.lookup("TScrollbar", "troughcolor") == updated_module.LORA_PROJECT_STRUCTURE_SCROLLBAR_TROUGH_COLOR,
                "blue slider and arrows on dark trough",
            )

            lora_structure_gui.lora_structure_root_window.update()
            require_check(
                "toggle face styling",
                lora_structure_gui.wan22_mode_toggle_widget.cget("bg") == updated_module.LORA_PROJECT_STRUCTURE_TOGGLE_OFF_BG_COLOR
                and lora_structure_gui.wan22_mode_toggle_widget.cget("fg") == updated_module.LORA_PROJECT_STRUCTURE_TOGGLE_TEXT_COLOR,
                "initially disabled toggles are red with light-blue text",
            )
            lora_structure_gui.wan22_mode_variable.set(True)
            lora_structure_gui.lora_structure_root_window.update()
            toggle_on_color = lora_structure_gui.wan22_mode_toggle_widget.cget("bg")
            lora_structure_gui.wan22_mode_variable.set(False)
            lora_structure_gui.lora_structure_root_window.update()
            toggle_off_color = lora_structure_gui.wan22_mode_toggle_widget.cget("bg")
            require_check(
                "toggle trace synchronization",
                toggle_on_color == updated_module.LORA_PROJECT_STRUCTURE_TOGGLE_ON_BG_COLOR
                and toggle_off_color == updated_module.LORA_PROJECT_STRUCTURE_TOGGLE_OFF_BG_COLOR,
                f"on={toggle_on_color}, off={toggle_off_color}",
            )

            # invalid-input feedback: no folders selected
            lora_structure_gui.start_lora_structure_generation()
            pump_gui_event_loop_until(
                lora_structure_gui.lora_structure_root_window,
                lambda: "ERROR: Please select both input and output folders!"
                in lora_structure_gui.lora_structure_log_text_widget.get("1.0", "end-1c"),
                timeout_seconds=5.0,
            )
            require_check(
                "invalid input feedback",
                "ERROR: Please select both input and output folders!"
                in lora_structure_gui.lora_structure_log_text_widget.get("1.0", "end-1c"),
                "visible log reports missing folders",
            )

            # full GUI generation run in standard mode
            lora_structure_gui.input_folder_path_variable.set(str(gui_fixture_input))
            lora_structure_gui.output_folder_path_variable.set(str(gui_fixture_output))
            lora_structure_gui.start_lora_structure_generation()
            generation_completed = pump_gui_event_loop_until(
                lora_structure_gui.lora_structure_root_window,
                lambda: lora_structure_gui.lora_structure_progress_label.cget("text") == "Complete!"
                and "disabled" not in lora_structure_gui.generate_projects_button.state(),
            )
            gui_prompt_file = gui_fixture_output / "simplelora" / "prompt" / "prompt_flux.md"
            gui_visible_log_text = lora_structure_gui.lora_structure_log_text_widget.get("1.0", "end-1c")
            require_check(
                "GUI generation completed",
                generation_completed
                and gui_prompt_file.is_file()
                and "<lora:simplelora:0.8>" in gui_prompt_file.read_text(encoding="utf-8"),
                "worker finished, button re-enabled, prompt file written",
            )
            require_check(
                "GUI generation visible log",
                "LORA PROJECT STRUCTURE GENERATOR" in gui_visible_log_text
                and "PROCESSING COMPLETE" in gui_visible_log_text,
                "pipeline output visible in on-screen log",
            )
            require_check(
                "GUI settings round-trip",
                gui_settings_path.is_file()
                and len(json.loads(gui_settings_path.read_text(encoding="utf-8"))) == 1
                and json.loads(gui_settings_path.read_text(encoding="utf-8"))[0]["input_folder"] == str(gui_fixture_input),
                "operation saved to redirected settings file, real user settings untouched",
            )
            relaunch_button_found = False
            for saved_ops_row_widget in lora_structure_gui.saved_operations_frame.winfo_children():
                for row_child_widget in saved_ops_row_widget.winfo_children():
                    if row_child_widget.winfo_class() == "TButton" and str(row_child_widget.cget("text")) == "Relaunch":
                        relaunch_button_found = True
            require_check(
                "saved operation relaunch row",
                relaunch_button_found,
                "relaunch button present in saved operations list",
            )
        finally:
            updated_module.download_lora_structure_media = original_gui_download
            updated_module.LORA_PROJECT_STRUCTURE_DOWNLOAD_DELAY_SECONDS = original_gui_delay
            updated_module.LORA_PROJECT_STRUCTURE_SETTINGS_FILE_PATH = original_settings_file_path

    except Exception:
        verification_error_text = traceback.format_exc()
        print(verification_error_text)
    finally:
        if lora_structure_gui is not None:
            try:
                lora_structure_gui.lora_structure_root_window.destroy()
            except Exception:
                pass
        sys.stdout = original_stdout_stream

    verification_passed = bool(verification_checks) and all(check_info["passed"] for check_info in verification_checks) and not verification_error_text
    verification_report = {
        "verification_passed": verification_passed,
        "tool_module_path": str(LORA_STRUCTURE_MODULE_PATH),
        "backup_module_path": str(LORA_STRUCTURE_BACKUP_PATH),
        "checks": verification_checks,
        "error": verification_error_text,
    }
    with open(verification_report_path, "w", encoding="utf-8") as verification_report_file:
        json.dump(verification_report, verification_report_file, indent=2)
    print(f"verification_report={verification_report_path}")
    return 0 if verification_passed else 1


if __name__ == "__main__":
    sys.exit(main())
