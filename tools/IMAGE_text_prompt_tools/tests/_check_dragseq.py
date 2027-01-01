"""Manual diagnostic: dragging a second image must refresh the work areas.
Uses the synthetic civitai fixtures (made-up content, locally generated)."""
import os, sys
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))
sys.path.insert(0, TESTS_DIR)
from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt
import image_text_prompt_tools as m
import civitai_fixture_builder as fixture_builder

newer_fixture, older_fixture = fixture_builder.ensure_synthetic_fixtures(
    os.path.join(TESTS_DIR, "fixtures"))

app = QApplication([])
w = m.MainWindow()
w.setAttribute(Qt.WA_DontShowOnScreen)
w.show()
app.processEvents()

print("drag 1: older fixture")
w.load_image_file(older_fixture)
app.processEvents()
print("  prompt field starts:", repr(w.prompt_edit_textbox.toPlainText()[:60]))

print("drag 2: newer fixture (user expects fields to refresh)")
w.load_image_file(newer_fixture)
app.processEvents()
content = w.prompt_edit_textbox.toPlainText()
print("  prompt field starts:", repr(content[:60]))
stale_marker = fixture_builder.DEMO_OLDER_SPACED_TITLE
print("  => FIELD STILL SHOWS OLDER!" if content.startswith(stale_marker) else "  => refreshed correctly")

# and the positive-extraction correctness for the FIRST drag:
print()
print("positive extraction equality check (first drag, fresh window):")
w2 = m.MainWindow()
w2.setAttribute(Qt.WA_DontShowOnScreen)
w2.show()
app.processEvents()
w2.load_image_file(newer_fixture)
app.processEvents()
field_text = w2.prompt_edit_textbox.toPlainText()
pure = m.extract_image_generation_data(newer_fixture)["prompt"]
print("  field == pure extraction:", field_text == pure)
print("  field len:", len(field_text), "pure len:", len(pure))
