import os, sys
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))
from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt
import image_text_prompt_tools as m

app = QApplication([])
w = m.MainWindow()
w.setAttribute(Qt.WA_DontShowOnScreen)
w.show()
app.processEvents()

REF = r"D:\CODE\SD_PROJECT_TOOLS\tools\IMAGE_civitai_prompt\ref"
flesk = os.path.join(REF, "54HG1PNXZNBEM5XYMAKHKDVMB0 (1).jpg")
doom = os.path.join(REF, "RS7RA8WHAFF9CXYGJYNDW59WF0.jpg")

print("drag 1: FLESK")
w.load_image_file(flesk)
app.processEvents()
print("  prompt field starts:", repr(w.prompt_edit_textbox.toPlainText()[:60]))

print("drag 2: DOOM (user expects fields to refresh to DOOM)")
w.load_image_file(doom)
app.processEvents()
content = w.prompt_edit_textbox.toPlainText()
print("  prompt field starts:", repr(content[:60]))
print("  => FIELD STILL SHOWS FLESK!" if content.startswith("F L E S K") else "  => refreshed correctly")

# and the positive-extraction correctness for the FIRST drag:
print()
print("positive extraction equality check (first drag, fresh window):")
w2 = m.MainWindow()
w2.setAttribute(Qt.WA_DontShowOnScreen)
w2.show()
app.processEvents()
w2.load_image_file(doom)
app.processEvents()
field_text = w2.prompt_edit_textbox.toPlainText()
pure = m.extract_image_generation_data(doom)["prompt"]
print("  field == pure extraction:", field_text == pure)
print("  field len:", len(field_text), "pure len:", len(pure))
