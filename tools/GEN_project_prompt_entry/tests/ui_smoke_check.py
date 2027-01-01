"""
Interactive UI smoke test for GEN_project_prompt_entry.

Run directly (NOT via pytest — it opens the real Tk window and needs a desktop):

    venv\\Scripts\\python.exe tools\\GEN_project_prompt_entry\\tests\\ui_smoke_check.py

Builds a small fixture project inside tests\\ui_test_output\\, drives the real
application through scan / focus / editing / batch-confirm, and saves screenshots
plus all artifacts into that folder (tool-local — never the user AppData temp).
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
if TOOL_DIR not in sys.path:
    sys.path.insert(0, TOOL_DIR)

import gen_project_prompt_entry as gppe  # noqa: E402

UI_TEST_OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui_test_output")
os.makedirs(UI_TEST_OUTPUT_DIR, exist_ok=True)
FIXTURE_PROJECT_DIR = os.path.join(UI_TEST_OUTPUT_DIR, "ui_smoke_fixture_project")


def build_fixture_project():
    """Deterministic TypeA project: two items with real PNG previews and prompt content."""
    from PIL import Image
    os.makedirs(FIXTURE_PROJECT_DIR, exist_ok=True)

    def write_item(item_name, rgb_color, prompt_contents):
        item_subfolder = os.path.join(FIXTURE_PROJECT_DIR, item_name)
        prompt_folder = os.path.join(item_subfolder, "prompt")
        os.makedirs(prompt_folder, exist_ok=True)
        open(os.path.join(FIXTURE_PROJECT_DIR, item_name + ".psd"), "w").write("stub")
        Image.new("RGB", (96, 96), rgb_color).save(os.path.join(FIXTURE_PROJECT_DIR, item_name + ".png"))
        for md_filename in gppe.PROMPT_MD_FILENAMES:
            md_path = os.path.join(prompt_folder, md_filename)
            content = prompt_contents.get(md_filename, "")
            with open(md_path, "w", encoding="utf-8") as md_handle:
                md_handle.write(content)

    write_item("smoke_alpha", (200, 100, 50), {
        "prompt_sdxl.md": "masterpiece , (detailed landscape:1.2) , <lora:style:0.8> , realistic , realistic",
        "prompt_sdxl_negative.md": "blurry , watermark , blurry",
        "prompt_video.md": "slow pan across the valley",
    })
    write_item("smoke_beta", (50, 100, 200), {
        "prompt_sd15.md": "portrait , sharp focus",
    })


def capture_window_screenshot(app, screenshot_name):
    from PIL import ImageGrab
    app.update_idletasks()
    window_x = app.winfo_rootx()
    window_y = app.winfo_rooty()
    window_width = app.winfo_width()
    window_height = app.winfo_height()
    screenshot_image = ImageGrab.grab(bbox=(window_x, window_y, window_x + window_width, window_y + window_height))
    screenshot_path = os.path.join(UI_TEST_OUTPUT_DIR, screenshot_name)
    screenshot_image.save(screenshot_path)
    return screenshot_path


def main():
    build_fixture_project()

    app = gppe.ProjectPromptEntryApp(FIXTURE_PROJECT_DIR)
    app.geometry("1600x800+40+40")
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
        app.scan_folder()
        app.update_idletasks()
        names = [item["base_name"] for item in app.scanned_items_data]
        smoke_log(f"scan: {len(names)} items {names}")
        assert "smoke_alpha" in names and "smoke_beta" in names
        capture_window_screenshot(app, "ui_smoke_1_items_table.png")
        smoke_log("screenshot 1: items table")
        app.after(200, phase_focus_editor)

    def phase_focus_editor():
        alpha = next(i for i in app.scanned_items_data if i["base_name"] == "smoke_alpha")
        sdxl_table_widget = alpha["_table_text_widgets"]["sdxl_pos"]
        sdxl_table_widget.focus_set()
        app.on_table_field_focused(sdxl_table_widget, "SDXL Positive", alpha, "sdxl_pos")
        app.update_idletasks()
        assert app.editor_panel.winfo_manager() == "pack", "editor panel should be visible"
        editor_content = app.editor_panel_text_area.get("1.0", "end").strip()
        assert "detailed landscape" in editor_content
        capture_window_screenshot(app, "ui_smoke_2_editor_panel.png")
        smoke_log("screenshot 2: editor panel with focused SDXL Positive")
        app.after(200, phase_editor_transform)

    def phase_editor_transform():
        # Simplify should strip the weight syntax but keep the text
        app.simplify_active_prompt()
        app._flush_pending_file_saves()
        content = app.editor_panel_text_area.get("1.0", "end").strip()
        smoke_log(f"after simplify: {content[:70]!r}")
        assert "(detailed landscape:1.2)" not in content
        assert "detailed landscape" in content
        assert "<lora" in content  # simplify does not remove loras
        app.after(200, phase_batch_confirm)

    def phase_batch_confirm():
        app.batch_target_var.set("SDXL Positive")
        app.batch_remove_lora()
        app.update_idletasks()
        assert app.pending_batch_action is not None, "batch should be waiting for inline confirmation"
        assert app.batch_confirm_frame.winfo_manager() == "pack", "confirm bar should be visible"
        capture_window_screenshot(app, "ui_smoke_3_batch_confirm.png")
        smoke_log("screenshot 3: inline batch confirmation bar")
        app.after(300, phase_batch_execute)

    def phase_batch_execute():
        app._confirm_pending_batch()
        app.update_idletasks()
        sdxl_md_path = os.path.join(FIXTURE_PROJECT_DIR, "smoke_alpha", "prompt", "prompt_sdxl.md")
        with open(sdxl_md_path, encoding="utf-8") as md_handle:
            written_content = md_handle.read()
        smoke_log(f"batch result on disk: {written_content[:70]!r}")
        assert "<lora" not in written_content, "batch remove-lora should have rewritten the file"
        assert "realistic" in written_content
        assert app.batch_confirm_frame.winfo_manager() == "", "confirm bar should hide after confirm"
        app.after(200, phase_finish)

    def phase_finish():
        app.attributes("-topmost", False)
        smoke_log("all smoke phases passed")
        app._on_app_close()
        print("UI SMOKE CHECK PASSED")

    app.after(300, phase_scan)
    app.mainloop()


if __name__ == "__main__":
    main()
