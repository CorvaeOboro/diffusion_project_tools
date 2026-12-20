import os, sys
# NOTE: real windows platform, but window never appears on screen
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton, QWidget, QVBoxLayout
from PyQt5.QtCore import Qt

app = QApplication(sys.argv)
w = QWidget()
w.setAttribute(Qt.WA_DontShowOnScreen)
lay = QVBoxLayout(w)
lab = QLabel("TEST LABEL TEXT")
lab.setStyleSheet("color: #4a9eff; font-size: 13px; font-weight: bold;")
btn = QPushButton("TEST BUTTON")
btn.setStyleSheet("background-color: #2e5c2e; color: #d3d3d3;")
lay.addWidget(lab)
lay.addWidget(btn)
w.resize(300, 120)
w.show()
app.processEvents()
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui_test_output", "_fontprobe3.png")
w.grab().save(out, "PNG")
print("saved, visible:", w.isVisible())
