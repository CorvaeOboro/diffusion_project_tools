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

fixture = os.path.join(TESTS_DIR, "fixtures", "RS7RA8WHAFF9CXYGJYNDW59WF0.jpg")
w.load_image_file(fixture)
app.processEvents()
print("after load:")
print("  prompt len:", len(w.prompt_edit_textbox.toPlainText()))
print("  negative len:", len(w.negative_edit_textbox.toPlainText()))

w.copy_extracted_into_work_area()
app.processEvents()
print("after copy-to-area:")
print("  prompt len:", len(w.prompt_edit_textbox.toPlainText()))
print("  negative len:", len(w.negative_edit_textbox.toPlainText()))
print("  negative repr:", repr(w.negative_edit_textbox.toPlainText()[:150]))

w.run_balance_operation()
app.processEvents()
print("after balance:")
print("  negative len:", len(w.negative_edit_textbox.toPlainText()))
print("  output len:", len(w.prompt_output_textbox.toPlainText()))
