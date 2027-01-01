"""
Interactive UI smoke test for IMAGE_civitai_prompt.

Run directly (NOT via pytest - it opens the real Tk window and needs a desktop):

    venv\\Scripts\\python.exe tools\\IMAGE_civitai_prompt\\tests\\ui_smoke_check.py

Builds two synthetic civitai-style jpg fixtures (fully made-up content), drives
the app through scan / select / inspect / export, and saves screenshots plus the
export output into tests\\ui_test_output\\ (tool-local - never the user AppData temp).
"""
import os
import sys
import time

# DPI awareness must be set before the Tk window exists, or the screenshot is cropped/scaled
try:
    import ctypes
    ctypes.windll.user32.SetProcessDPIAware()
except Exception:
    pass

TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for importable_dir in (TOOL_DIR, os.path.dirname(os.path.abspath(__file__))):
    if importable_dir not in sys.path:
        sys.path.insert(0, importable_dir)

import IMAGE_civitai_prompt as civitai_module  # noqa: E402
import civitai_fixture_builder as fixture_builder  # noqa: E402

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
UI_TEST_OUTPUT_DIR = os.path.join(TESTS_DIR, "ui_test_output")
os.makedirs(UI_TEST_OUTPUT_DIR, exist_ok=True)


def capture_window_screenshot(app, screenshot_name):
    from PIL import ImageGrab
    # full update() (not just update_idletasks) so repaint events flush - otherwise
    # the screenshot catches stale pixels from before the last layout change
    app.update()
    time.sleep(0.25)
    app.update()
    window_x = app.winfo_rootx()
    window_y = app.winfo_rooty()
    window_width = app.winfo_width()
    window_height = app.winfo_height()
    screenshot_image = ImageGrab.grab(bbox=(window_x, window_y, window_x + window_width, window_y + window_height))
    screenshot_path = os.path.join(UI_TEST_OUTPUT_DIR, screenshot_name)
    screenshot_image.save(screenshot_path)
    return screenshot_path


def prepare_fixture_copy():
    """Build the synthetic fixtures into a scan folder inside ui_test_output so
    scan/export artifacts stay tool-local. Reuses the shared fixture builder."""
    fixture_dir = os.path.join(UI_TEST_OUTPUT_DIR, "fixture_scan")
    fixture_builder.ensure_synthetic_fixtures(fixture_dir)
    return fixture_dir


def main():
    fixture_scan_dir = prepare_fixture_copy()
    app = civitai_module.CivitaiPromptExplorerApp(fixture_scan_dir)
    app.geometry("1700x900+30+30")
    app.update()
    # force the window to the front so screenshots capture the app, not whatever is behind it
    app.attributes("-topmost", True)
    app.lift()
    app.focus_force()
    app.update()
    test_start_time = time.time()

    def smoke_log(message):
        print(f"[SMOKE {time.time() - test_start_time:5.1f}] {message}")

    def phase_scan():
        app.scan_folder_for_images()
        app.update_idletasks()
        report_count = len(app.scanned_image_reports)
        with_prompt_count = sum(1 for r in app.scanned_image_reports if r["parsed"]["prompt_text"].strip())
        smoke_log(f"scan: {report_count} images, {with_prompt_count} with embedded prompt")
        assert report_count >= 2, "expected both ref images"
        assert with_prompt_count >= 2, "both ref images have embedded prompts"
        app.after(200, phase_first_image)

    def phase_first_image():
        # selection of index 0 already happened in scan; capture the newer-c2pa file explicitly
        newer_index = next(i for i, r in enumerate(app.scanned_image_reports)
                           if r["file_stem"].startswith("synthetic_newer"))
        app.files_listbox.selection_clear(0, "end")
        app.files_listbox.selection_set(newer_index)
        app.on_file_selected(None)
        app.update_idletasks()
        prompt_content = app.prompt_text_area.get("1.0", "end")
        assert fixture_builder.DEMO_NEWER_FRAGMENTS[0] in prompt_content
        capture_window_screenshot(app, "ui_smoke_1_c2pa_image.png")
        smoke_log("screenshot 1: newer image with c2pa, prompt visible")
        app.after(200, phase_older_image)

    def phase_older_image():
        older_index = next(i for i, r in enumerate(app.scanned_image_reports)
                           if r["file_stem"].startswith("synthetic_older"))
        app.files_listbox.selection_clear(0, "end")
        app.files_listbox.selection_set(older_index)
        app.on_file_selected(None)
        app.update_idletasks()
        prompt_content = app.prompt_text_area.get("1.0", "end")
        assert fixture_builder.DEMO_OLDER_FRAGMENT in prompt_content
        capture_window_screenshot(app, "ui_smoke_2_older_image.png")
        smoke_log("screenshot 2: older image without c2pa")
        app.after(200, phase_export)

    def phase_export():
        # redirect export into ui_test_output by exporting the selected image:
        # the export folder is created next to the source - for the smoke run we
        # verify the logic on a copy-free path then check the files exist
        app.export_selected_metadata()
        report = app.scanned_image_reports[app.selected_report_index]
        export_folder = os.path.join(os.path.dirname(report["file_path"]), "_civitai_export")
        prompt_export = os.path.join(export_folder, report["file_stem"] + "_prompt.md")
        meta_export = os.path.join(export_folder, report["file_stem"] + "_meta.json")
        assert os.path.isfile(prompt_export), "prompt export missing"
        assert os.path.isfile(meta_export), "meta export missing"
        with open(prompt_export, encoding="utf-8") as prompt_file:
            exported_prompt = prompt_file.read()
        assert fixture_builder.DEMO_OLDER_FRAGMENT in exported_prompt
        smoke_log(f"export verified: {export_folder}")
        capture_window_screenshot(app, "ui_smoke_3_exported.png")
        smoke_log("screenshot 3: after export")
        app.after(200, phase_finish)

    def phase_finish():
        app.attributes("-topmost", False)
        smoke_log("all smoke phases passed")
        app.destroy()
        print("UI SMOKE CHECK PASSED")

    app.after(300, phase_scan)
    app.mainloop()


if __name__ == "__main__":
    main()
