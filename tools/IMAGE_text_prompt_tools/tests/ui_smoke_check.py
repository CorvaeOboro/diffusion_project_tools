"""
UI smoke check for image_text_prompt_tools - drives the real window through
load/extract/simplify/balance/copy-to-area/convert and captures screenshots.

Named ui_smoke_check.py (not *_test.py) so pytest never collects it.
Screenshots and artifacts go to tests/ui_test_output/ - never user AppData temp.

Run: venv\\Scripts\\python.exe tools\\IMAGE_text_prompt_tools\\tests\\ui_smoke_check.py
"""
import os
import shutil
import sys

# NOTE: the 'offscreen' Qt platform cannot rasterize fonts on Windows (every
# label renders blank), so this runs on the real windows platform with
# WA_DontShowOnScreen instead - real rendering, but nothing pops up on screen.

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOL_DIR = os.path.dirname(TESTS_DIR)
sys.path.insert(0, TOOL_DIR)

from PyQt5.QtWidgets import QApplication  # noqa: E402
from PyQt5.QtCore import Qt  # noqa: E402

import image_text_prompt_tools as prompt_tools_module  # noqa: E402
import civitai_fixture_builder as fixture_builder  # noqa: E402

FIXTURES_DIR = os.path.join(TESTS_DIR, "fixtures")
NEWER_FIXTURE_PATH, _OLDER_FIXTURE_PATH = fixture_builder.ensure_synthetic_fixtures(FIXTURES_DIR)
OUTPUT_DIR = os.path.join(TESTS_DIR, "ui_test_output")
os.makedirs(OUTPUT_DIR, exist_ok=True)

# distinctive made-up fragment embedded in the synthetic fixture prompt
SYNTHETIC_FRAGMENT = fixture_builder.DEMO_NEWER_FRAGMENTS[0]


def capture_window_screenshot(main_window, screenshot_name):
    screenshot_path = os.path.join(OUTPUT_DIR, screenshot_name)
    window_pixmap = main_window.grab()
    window_pixmap.save(screenshot_path, "PNG")
    print(f"  screenshot: {screenshot_path} ({window_pixmap.width()}x{window_pixmap.height()})")


def main():
    failures = []

    def check(condition, check_label):
        status = "PASS" if condition else "FAIL"
        print(f"  [{status}] {check_label}")
        if not condition:
            failures.append(check_label)

    application = QApplication.instance() or QApplication([])
    import qdarkstyle
    application.setStyleSheet(qdarkstyle.load_stylesheet_pyqt5())

    main_window = prompt_tools_module.MainWindow()
    main_window.setAttribute(Qt.WA_DontShowOnScreen)
    main_window.setAcceptDrops(True)
    main_window.show()
    application.processEvents()

    print("phase 1: initial empty window")
    capture_window_screenshot(main_window, "ui_01_initial.png")

    print("phase 2: load civitai jpg fixture")
    main_window.load_image_file(NEWER_FIXTURE_PATH)
    application.processEvents()
    check(
        main_window.extracted_generation_data["source"] == "jpeg-exif-civitai",
        "fixture extraction source is jpeg-exif-civitai",
    )
    check(
        SYNTHETIC_FRAGMENT in main_window.prompt_edit_textbox.toPlainText(),
        "prompt edit area filled from extraction",
    )
    check(
        "civitai" in main_window.metadata_source_label.text(),
        "metadata source label mentions civitai",
    )
    check(
        "civitai metadata json" in main_window.metadata_raw_textbox.toPlainText(),
        "raw metadata display shows civitai summary",
    )
    capture_window_screenshot(main_window, "ui_02_civitai_loaded.png")

    print("phase 3: combine a second prompt then balance")
    fragment_count_before_copy = main_window.prompt_edit_textbox.toPlainText().count(SYNTHETIC_FRAGMENT)
    main_window.copy_extracted_into_work_area()
    application.processEvents()
    combined_text = main_window.prompt_edit_textbox.toPlainText()
    check(
        combined_text.count(SYNTHETIC_FRAGMENT) == fragment_count_before_copy * 2,
        "copy-to-area appended a second copy of the prompt",
    )
    main_window.run_balance_operation()
    application.processEvents()
    balanced_output = main_window.prompt_output_textbox.toPlainText()
    check(
        balanced_output.count(SYNTHETIC_FRAGMENT) == 1,
        "balance removed the duplicate prompt segments",
    )
    capture_window_screenshot(main_window, "ui_03_balanced.png")

    print("phase 4: simplify weighted prompt")
    main_window.prompt_edit_textbox.setPlainText(
        "(masterpiece:1.2), (a cat sitting on a mat:1.35), [blurry background]"
    )
    main_window.run_simplify_operation()
    application.processEvents()
    simplified_output = main_window.prompt_output_textbox.toPlainText()
    check(
        simplified_output == "masterpiece, a cat sitting on a mat, blurry background",
        f"simplify strips weights/parens/brackets (got {simplified_output!r})",
    )

    print("phase 5: convert jpg -> png bridge (on a copy in the output folder)")
    # the convert writes <stem>_converted.png next to the source - work on a copy
    # in ui_test_output so the fixtures stay pristine
    working_jpg_copy = os.path.join(OUTPUT_DIR, "convert_working_copy.jpg")
    shutil.copy2(NEWER_FIXTURE_PATH, working_jpg_copy)
    main_window.load_image_file(working_jpg_copy)
    application.processEvents()
    main_window.convert_jpg_to_png_with_metadata()
    application.processEvents()
    converted_png_path = os.path.splitext(working_jpg_copy)[0] + "_converted.png"
    check(os.path.isfile(converted_png_path), "convert wrote the _converted.png file")
    if os.path.isfile(converted_png_path):
        reextracted = prompt_tools_module.extract_image_generation_data(converted_png_path)
        check(
            reextracted["source"] == "png-parameters"
            and SYNTHETIC_FRAGMENT in reextracted["prompt"],
            "converted png carries the full prompt in standard form",
        )
    capture_window_screenshot(main_window, "ui_04_converted.png")

    print("phase 6: clipboard copy does not error")
    main_window.copy_prompt_output_to_clipboard()
    application.processEvents()
    check(True, "copy to clipboard ran without exception")

    main_window.close()

    print()
    if failures:
        print(f"SMOKE CHECK FAILED: {len(failures)} failure(s): {failures}")
        sys.exit(1)
    print("SMOKE CHECK PASSED - all phases green, screenshots in", OUTPUT_DIR)


if __name__ == "__main__":
    main()
