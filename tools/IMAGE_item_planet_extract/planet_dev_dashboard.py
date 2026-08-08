"""
PLANET DEV DASHBOARD - Unified launcher for the image_ITEM_planet_extract
development tools.

Purpose:
  One window to drive the full dev pipeline  :
    - Generate 2D planets
    - (optional) Orchestrate Blender renders (dry-run supported)
    - Composite synthetic scenes
    - Build benchmark dataset from real approved images
    - Run detection benchmark
    - Run hyperparameter sweep
    - Smoke Test: tiny end-to-end run to confirm everything works

Each section has:
  - Parameter form
  - "Run" button that spawns the script via QProcess
  - Live streaming stdout/stderr
  - Metrics panel (loads the most recent JSON result, shows best scores)

Run history is persisted to ./.planet_dev_dashboard_state.json alongside
this script so totals, bests, and UI paths survive across sessions.

VERSION::20260808
"""

#region IMPORTS
# JSON, OS, sys, time, dataclasses, typing, Qt widgets, qdarkstyle optional
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QPushButton, QLabel, QLineEdit, QSpinBox, QDoubleSpinBox, QCheckBox,
    QPlainTextEdit, QFileDialog, QTabWidget, QGroupBox, QMessageBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QSplitter, QComboBox,
)
from PyQt5.QtCore import QProcess, Qt, QTimer
from PyQt5.QtGui import QFont, QColor

try:
    import qdarkstyle
    DARKSTYLE_AVAILABLE = True
except ImportError:
    DARKSTYLE_AVAILABLE = False


TOOL_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(TOOL_DIR, ".planet_dev_dashboard_state.json")
#endregion


#region STATE
# State persistence: RunRecord and DashboardState dataclasses
@dataclass
class RunRecord:
    script: str
    args: List[str]
    started: float
    finished: Optional[float] = None
    exit_code: Optional[int] = None
    summary: Dict[str, Any] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        if self.finished is None:
            return 0.0
        return self.finished - self.started


@dataclass
class DashboardState:
    paths: Dict[str, str] = field(default_factory=dict)
    history: List[Dict[str, Any]] = field(default_factory=list)
    bests: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def load(cls) -> "DashboardState":
        if not os.path.exists(STATE_PATH):
            return cls()
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            return cls(
                paths=data.get("paths", {}),
                history=data.get("history", []),
                bests=data.get("bests", {}),
            )
        except Exception:
            return cls()

    def save(self) -> None:
        try:
            with open(STATE_PATH, "w", encoding="utf-8") as f:
                json.dump(asdict(self), f, indent=2)
        except Exception as e:
            print(f"[dashboard] could not save state: {e}")


#endregion


#region SECTION_BASE
# Reusable section widget with QProcess runner
class SectionRunner(QWidget):
    """A self-contained section with a param form, Run button, and live log.
    
    Subclasses implement `build_form(form_layout)` and `build_command()`.
    """
    
    def __init__(self, title: str, script: str, state: DashboardState,
                 on_finished_hook=None, parent=None):
        super().__init__(parent)
        self.title = title
        self.script = script
        self.state = state
        self.on_finished_hook = on_finished_hook  # callable(section, record)
        self._proc: Optional[QProcess] = None
        self._current_record: Optional[RunRecord] = None
        self._pending_queue: List[List[str]] = []
        
        self._build_ui()
    
    # ------------------- UI -------------------
    
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        
        hdr = QLabel(f"<b>{self.title}</b>  -  <code>{os.path.basename(self.script)}</code>")
        hdr.setTextFormat(Qt.RichText)
        layout.addWidget(hdr)
        
        # Create metrics panel FIRST (empty) so subclass build_form() can
        # append extra widgets into self.metrics_layout if it wants to.
        self.metrics_box = QGroupBox("Results")
        self.metrics_layout = QVBoxLayout(self.metrics_box)
        self.metrics_label = QLabel("no runs yet")
        self.metrics_label.setWordWrap(True)
        self.metrics_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.metrics_layout.addWidget(self.metrics_label)
        
        # Parameter form
        self.form = QFormLayout()
        self.form.setLabelAlignment(Qt.AlignRight)
        form_box = QGroupBox("Parameters")
        form_box.setLayout(self.form)
        layout.addWidget(form_box)
        self.build_form(self.form)
        
        # Action row
        row = QHBoxLayout()
        self.run_btn = QPushButton("RUN")
        self.run_btn.setMinimumHeight(32)
        # wrap to swallow the bool `checked` arg emitted by clicked signal
        self.run_btn.clicked.connect(lambda _=False: self.start_run())
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_run)
        self.cmd_preview = QLineEdit()
        self.cmd_preview.setReadOnly(True)
        self.cmd_preview.setPlaceholderText("command preview will appear here on run")
        row.addWidget(self.run_btn)
        row.addWidget(self.stop_btn)
        row.addWidget(self.cmd_preview, 1)
        layout.addLayout(row)
        
        # Status
        self.status_label = QLabel("idle")
        self.status_label.setStyleSheet("color: #888;")
        layout.addWidget(self.status_label)
        
        # Add metrics panel to main layout (after form + status, before log)
        layout.addWidget(self.metrics_box)
        
        # Live log
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        f = QFont("Consolas" if os.name == "nt" else "Monospace")
        f.setPointSize(9)
        self.log.setFont(f)
        layout.addWidget(self.log, 1)
    
    # ------------------- subclass hooks -------------------
    
    def build_form(self, form_layout: QFormLayout) -> None:
        """Subclasses add param widgets here."""
    
    def build_command(self) -> Optional[List[str]]:
        """Return list of CLI args (without python/script). Return None to abort."""
        return []
    
    def refresh_metrics(self) -> None:
        """Subclasses may override to load latest result files and update metrics."""
    
    # ------------------- run lifecycle -------------------
    
    def _pick_folder(self, line_edit: QLineEdit, title: str = "Select folder") -> None:
        start = line_edit.text() or os.path.expanduser("~")
        folder = QFileDialog.getExistingDirectory(self, title, start)
        if folder:
            line_edit.setText(folder)
    
    def start_run(self, args: Optional[List[str]] = None) -> None:
        if self._proc is not None:
            QMessageBox.warning(self, "Busy", "A run is already in progress.")
            return
        
        if args is None:
            args = self.build_command()
            if args is None:
                return  # aborted by build_command
        
        cmd = [sys.executable, self.script] + list(args)
        self.cmd_preview.setText(" ".join(_shell_quote(c) for c in cmd))
        self.log.clear()
        self.log.appendPlainText(f"> {' '.join(cmd)}\n")
        self.status_label.setText("running...")
        self.status_label.setStyleSheet("color: #e8c040;")
        self.run_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        
        rec = RunRecord(
            script=os.path.basename(self.script),
            args=list(args),
            started=time.time(),
        )
        self._current_record = rec
        
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.MergedChannels)
        proc.readyReadStandardOutput.connect(self._on_stdout)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)
        # Ensure unbuffered python output so the log streams live
        from PyQt5.QtCore import QProcessEnvironment
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUNBUFFERED", "1")
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(TOOL_DIR)
        proc.start(cmd[0], cmd[1:])
        self._proc = proc
    
    def stop_run(self) -> None:
        if self._proc is not None:
            self._proc.kill()
    
    def _on_stdout(self) -> None:
        if self._proc is None:
            return
        data = bytes(self._proc.readAllStandardOutput()).decode("utf-8", errors="replace")
        if data:
            # append without adding an extra newline
            cursor = self.log.textCursor()
            cursor.movePosition(cursor.End)
            cursor.insertText(data)
            self.log.setTextCursor(cursor)
    
    def _on_error(self, err) -> None:
        self.log.appendPlainText(f"\n[process error] {err}\n")
    
    def _on_finished(self, exit_code: int, exit_status) -> None:
        rec = self._current_record
        if rec is not None:
            rec.finished = time.time()
            rec.exit_code = int(exit_code)
        self._proc = None
        self.run_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        
        color = "#5fbf5f" if exit_code == 0 else "#d75f5f"
        self.status_label.setText(f"finished exit={exit_code} in {rec.duration:.1f}s" if rec else "finished")
        self.status_label.setStyleSheet(f"color: {color};")
        self.log.appendPlainText(f"\n[exit {exit_code}]\n")
        
        # Refresh metrics (subclasses override) and persist history
        try:
            self.refresh_metrics()
        except Exception as e:
            self.log.appendPlainText(f"[metrics refresh error] {e}\n")
        
        if rec is not None:
            self.state.history.append(asdict(rec))
            # Keep only last 50
            self.state.history = self.state.history[-50:]
            self.state.save()
            if self.on_finished_hook:
                try:
                    self.on_finished_hook(self, rec)
                except Exception as e:
                    self.log.appendPlainText(f"[post-run hook error] {e}\n")
        self._current_record = None
        
        # Chain next queued run if any
        if self._pending_queue:
            next_args = self._pending_queue.pop(0)
            QTimer.singleShot(250, lambda: self.start_run(next_args))
    
    def queue_run(self, args: List[str]) -> None:
        """Queue a run; if nothing is running, start immediately."""
        if self._proc is None and self._current_record is None:
            self.start_run(args)
        else:
            self._pending_queue.append(args)


def _shell_quote(s: str) -> str:
    if " " in s or "\t" in s or '"' in s:
        return '"' + s.replace('"', '\\"') + '"'
    return s


#endregion


#region SECTIONS
# Section implementations: 2D, Blender, Compositor, Export, Benchmark, Comparison, Hypersweep
class Planet2DSection(SectionRunner):
    SCRIPT = os.path.join(TOOL_DIR, "synthetic", "planet_2d_generator.py")
    KEY = "planets_2d_folder"
    
    def __init__(self, state, **kw):
        super().__init__("Generate 2D Planets", self.SCRIPT, state, **kw)
    
    def build_form(self, form):
        self.out_edit = QLineEdit(self.state.paths.get(self.KEY, os.path.join(TOOL_DIR, "out", "planets_2d")))
        browse = QPushButton("...")
        browse.setFixedWidth(32)
        browse.clicked.connect(lambda: self._pick_folder(self.out_edit, "Output folder"))
        row = QHBoxLayout()
        row.addWidget(self.out_edit, 1)
        row.addWidget(browse)
        wrap = QWidget(); wrap.setLayout(row)
        form.addRow("Output folder:", wrap)
        
        self.count_spin = QSpinBox(); self.count_spin.setRange(1, 10000); self.count_spin.setValue(50)
        form.addRow("Count:", self.count_spin)
        self.size_spin = QSpinBox(); self.size_spin.setRange(64, 4096); self.size_spin.setValue(512)
        form.addRow("Size (px):", self.size_spin)
        self.method_combo = QComboBox(); self.method_combo.addItems(["gradient", "bands", "rocky"])
        form.addRow("Method:", self.method_combo)
        self.rings_spin = QDoubleSpinBox(); self.rings_spin.setRange(0.0, 1.0); self.rings_spin.setSingleStep(0.05); self.rings_spin.setValue(0.15)
        form.addRow("Rings prob:", self.rings_spin)
        self.seed_edit = QLineEdit(""); self.seed_edit.setPlaceholderText("optional int")
        form.addRow("Seed:", self.seed_edit)
    
    def build_command(self):
        out = self.out_edit.text().strip()
        if not out:
            QMessageBox.warning(self, "Missing", "Output folder required")
            return None
        os.makedirs(out, exist_ok=True)
        self.state.paths[self.KEY] = out
        self.state.save()
        args = [
            out,
            "--count", str(self.count_spin.value()),
            "--size", str(self.size_spin.value()),
            "--method", self.method_combo.currentText(),
            "--rings-prob", f"{self.rings_spin.value():.3f}",
        ]
        if self.seed_edit.text().strip():
            args += ["--seed", self.seed_edit.text().strip()]
        return args
    
    def refresh_metrics(self):
        folder = self.out_edit.text().strip()
        manifest = os.path.join(folder, "manifest.json")
        if os.path.exists(manifest):
            try:
                with open(manifest, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.metrics_label.setText(
                    f"<b>{data.get('count', 0)}</b> planets . size={data.get('size')}"
                    f" . method={data.get('method')}<br>folder: <code>{folder}</code>"
                )
                return
            except Exception:
                pass
        self.metrics_label.setText(f"no manifest.json in {folder}")


class PlanetBlenderSection(SectionRunner):
    SCRIPT = os.path.join(TOOL_DIR, "synthetic", "planet_blender_orchestrator.py")
    KEY = "planets_blender_folder"
    
    def __init__(self, state, **kw):
        super().__init__("Blender Render Orchestrator (dry-run supported)", self.SCRIPT, state, **kw)
    
    def build_form(self, form):
        self.out_edit = QLineEdit(self.state.paths.get(self.KEY, os.path.join(TOOL_DIR, "out", "planets_3d")))
        browse = QPushButton("..."); browse.setFixedWidth(32)
        browse.clicked.connect(lambda: self._pick_folder(self.out_edit, "Output folder"))
        row = QHBoxLayout(); row.addWidget(self.out_edit, 1); row.addWidget(browse)
        wrap = QWidget(); wrap.setLayout(row)
        form.addRow("Output folder:", wrap)
        
        self.wedge_edit = QLineEdit('{"items": [{"surface_material": "rocky"}, {"surface_material": "gas_giant"}]}')
        form.addRow("Wedge JSON:", self.wedge_edit)
        
        self.blender_edit = QLineEdit(os.environ.get("BLENDER_EXE", ""))
        self.blender_edit.setPlaceholderText("path to blender.exe (empty -> dry-run)")
        form.addRow("Blender exe:", self.blender_edit)
        
        self.addon_edit = QLineEdit("planet_gen")
        form.addRow("Addon module:", self.addon_edit)
        
        self.res_spin = QSpinBox(); self.res_spin.setRange(64, 4096); self.res_spin.setValue(512)
        form.addRow("Resolution:", self.res_spin)
        
        self.dry_run_check = QCheckBox("dry-run (skip Blender, just write manifest)")
        self.dry_run_check.setChecked(True)
        form.addRow("", self.dry_run_check)
    
    def build_command(self):
        out = self.out_edit.text().strip()
        if not out:
            QMessageBox.warning(self, "Missing", "Output folder required")
            return None
        os.makedirs(out, exist_ok=True)
        self.state.paths[self.KEY] = out
        self.state.save()
        args = [
            out,
            "--wedge", self.wedge_edit.text(),
            "--addon", self.addon_edit.text(),
            "--resolution", str(self.res_spin.value()),
        ]
        if self.blender_edit.text().strip():
            args += ["--blender", self.blender_edit.text().strip()]
        if self.dry_run_check.isChecked():
            args += ["--dry-run"]
        return args
    
    def refresh_metrics(self):
        folder = self.out_edit.text().strip()
        manifest = os.path.join(folder, "manifest.json")
        if os.path.exists(manifest):
            try:
                with open(manifest, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.metrics_label.setText(
                    f"<b>{data.get('count', 0)}</b> jobs . dry_run={data.get('dry_run')}"
                    f" . addon={data.get('addon')}<br>folder: <code>{folder}</code>"
                )
                return
            except Exception:
                pass
        self.metrics_label.setText(f"no manifest.json in {folder}")


class CompositorSection(SectionRunner):
    SCRIPT = os.path.join(TOOL_DIR, "synthetic", "planet_compositor.py")
    KEY_IN = "compositor_planets_in"
    KEY_OUT = "compositor_out"
    
    def __init__(self, state, **kw):
        super().__init__("Composite Synthetic Scenes", self.SCRIPT, state, **kw)
    
    def build_form(self, form):
        self.in_edit = QLineEdit(self.state.paths.get(self.KEY_IN, os.path.join(TOOL_DIR, "out", "planets_2d")))
        b1 = QPushButton("..."); b1.setFixedWidth(32)
        b1.clicked.connect(lambda: self._pick_folder(self.in_edit, "Planet PNG folder"))
        r1 = QHBoxLayout(); r1.addWidget(self.in_edit, 1); r1.addWidget(b1)
        w1 = QWidget(); w1.setLayout(r1)
        form.addRow("Planets folder:", w1)
        
        self.out_edit = QLineEdit(self.state.paths.get(self.KEY_OUT, os.path.join(TOOL_DIR, "out", "synthetic_dataset")))
        b2 = QPushButton("..."); b2.setFixedWidth(32)
        b2.clicked.connect(lambda: self._pick_folder(self.out_edit, "Output dataset folder"))
        r2 = QHBoxLayout(); r2.addWidget(self.out_edit, 1); r2.addWidget(b2)
        w2 = QWidget(); w2.setLayout(r2)
        form.addRow("Output:", w2)
        
        self.scenes_spin = QSpinBox(); self.scenes_spin.setRange(1, 100000); self.scenes_spin.setValue(100)
        form.addRow("Scenes:", self.scenes_spin)
        self.w_spin = QSpinBox(); self.w_spin.setRange(64, 8192); self.w_spin.setValue(1024)
        self.h_spin = QSpinBox(); self.h_spin.setRange(64, 8192); self.h_spin.setValue(1024)
        sz = QHBoxLayout(); sz.addWidget(self.w_spin); sz.addWidget(QLabel("x")); sz.addWidget(self.h_spin); sz.addStretch(1)
        szw = QWidget(); szw.setLayout(sz)
        form.addRow("Canvas size:", szw)
        
        self.pmin = QSpinBox(); self.pmin.setRange(1, 50); self.pmin.setValue(1)
        self.pmax = QSpinBox(); self.pmax.setRange(1, 50); self.pmax.setValue(5)
        pp = QHBoxLayout(); pp.addWidget(self.pmin); pp.addWidget(QLabel("..")); pp.addWidget(self.pmax); pp.addStretch(1)
        ppw = QWidget(); ppw.setLayout(pp)
        form.addRow("Planets/scene:", ppw)
        
        self.glow_spin = QDoubleSpinBox(); self.glow_spin.setRange(0.0, 1.0); self.glow_spin.setSingleStep(0.05); self.glow_spin.setValue(0.6)
        form.addRow("Glow prob:", self.glow_spin)
        self.nebula_spin = QDoubleSpinBox(); self.nebula_spin.setRange(0.0, 1.0); self.nebula_spin.setSingleStep(0.05); self.nebula_spin.setValue(0.4)
        form.addRow("Nebula prob:", self.nebula_spin)
        
        self.viz_check = QCheckBox("write circles/ viz overlays")
        self.viz_check.setChecked(True)
        form.addRow("", self.viz_check)
        
        self.seed_edit = QLineEdit(""); self.seed_edit.setPlaceholderText("optional int")
        form.addRow("Seed:", self.seed_edit)
    
    def build_command(self):
        in_p = self.in_edit.text().strip()
        out_p = self.out_edit.text().strip()
        if not in_p or not os.path.isdir(in_p):
            QMessageBox.warning(self, "Missing", "Planets folder must exist")
            return None
        if not out_p:
            QMessageBox.warning(self, "Missing", "Output folder required")
            return None
        os.makedirs(out_p, exist_ok=True)
        self.state.paths[self.KEY_IN] = in_p
        self.state.paths[self.KEY_OUT] = out_p
        self.state.save()
        args = [
            in_p, out_p,
            "--scenes", str(self.scenes_spin.value()),
            "--size", str(self.w_spin.value()), str(self.h_spin.value()),
            "--planets-per-scene", str(self.pmin.value()), str(self.pmax.value()),
            "--glow-prob", f"{self.glow_spin.value():.3f}",
            "--nebula-prob", f"{self.nebula_spin.value():.3f}",
        ]
        if self.viz_check.isChecked():
            args += ["--viz"]
        if self.seed_edit.text().strip():
            args += ["--seed", self.seed_edit.text().strip()]
        return args
    
    def refresh_metrics(self):
        folder = self.out_edit.text().strip()
        ann = os.path.join(folder, "annotations.json")
        if not os.path.exists(ann):
            self.metrics_label.setText(f"no annotations.json in {folder}")
            return
        try:
            with open(ann, "r", encoding="utf-8") as f:
                data = json.load(f)
            n_imgs = len(data)
            n_planets = sum(len(r.get("planets", [])) for r in data)
            avg = (n_planets / n_imgs) if n_imgs else 0
            self.metrics_label.setText(
                f"<b>{n_imgs}</b> scenes . <b>{n_planets}</b> planets total . "
                f"avg {avg:.2f}/scene<br>folder: <code>{folder}</code>"
            )
        except Exception as e:
            self.metrics_label.setText(f"error reading annotations: {e}")


class ExportPairsSection(SectionRunner):
    SCRIPT = os.path.join(TOOL_DIR, "export_dataset_pairs.py")
    KEY_IN = "export_in"
    KEY_OUT = "export_out"
    
    def __init__(self, state, **kw):
        super().__init__("Export Dataset From Approved Images", self.SCRIPT, state, **kw)
    
    def build_form(self, form):
        self.in_edit = QLineEdit(self.state.paths.get(self.KEY_IN, ""))
        self.in_edit.setPlaceholderText("folder with images + <image>_detection_db.json")
        b1 = QPushButton("..."); b1.setFixedWidth(32)
        b1.clicked.connect(lambda: self._pick_folder(self.in_edit, "Input folder"))
        r1 = QHBoxLayout(); r1.addWidget(self.in_edit, 1); r1.addWidget(b1)
        w1 = QWidget(); w1.setLayout(r1); form.addRow("Input folder:", w1)
        
        self.out_edit = QLineEdit(self.state.paths.get(self.KEY_OUT, os.path.join(TOOL_DIR, "out", "real_dataset")))
        b2 = QPushButton("..."); b2.setFixedWidth(32)
        b2.clicked.connect(lambda: self._pick_folder(self.out_edit, "Output folder"))
        r2 = QHBoxLayout(); r2.addWidget(self.out_edit, 1); r2.addWidget(b2)
        w2 = QWidget(); w2.setLayout(r2); form.addRow("Output:", w2)
        
        self.viz_check = QCheckBox("write circles/ viz overlays")
        self.viz_check.setChecked(True)
        form.addRow("", self.viz_check)
    
    def build_command(self):
        in_p = self.in_edit.text().strip()
        out_p = self.out_edit.text().strip()
        if not in_p or not os.path.isdir(in_p):
            QMessageBox.warning(self, "Missing", "Input folder must exist")
            return None
        if not out_p:
            QMessageBox.warning(self, "Missing", "Output folder required")
            return None
        os.makedirs(out_p, exist_ok=True)
        self.state.paths[self.KEY_IN] = in_p
        self.state.paths[self.KEY_OUT] = out_p
        self.state.save()
        args = [in_p, out_p]
        if self.viz_check.isChecked():
            args += ["--viz"]
        return args
    
    def refresh_metrics(self):
        folder = self.out_edit.text().strip()
        ann = os.path.join(folder, "annotations.json")
        if not os.path.exists(ann):
            self.metrics_label.setText(f"no annotations.json in {folder}")
            return
        try:
            with open(ann, "r", encoding="utf-8") as f:
                data = json.load(f)
            n_imgs = len(data)
            n_planets = sum(len(r.get("planets", [])) for r in data)
            avg = (n_planets / n_imgs) if n_imgs else 0
            self.metrics_label.setText(
                f"<b>{n_imgs}</b> images . <b>{n_planets}</b> planets . "
                f"avg {avg:.2f}/image<br>folder: <code>{folder}</code>"
            )
        except Exception as e:
            self.metrics_label.setText(f"error: {e}")


class BenchmarkSection(SectionRunner):
    SCRIPT = os.path.join(TOOL_DIR, "detection_benchmark.py")
    KEY_DS = "benchmark_dataset"
    KEY_OUT = "benchmark_out"
    
    def __init__(self, state, **kw):
        super().__init__("Detection Benchmark", self.SCRIPT, state, **kw)
    
    def build_form(self, form):
        self.ds_edit = QLineEdit(self.state.paths.get(self.KEY_DS, os.path.join(TOOL_DIR, "out", "synthetic_dataset")))
        b1 = QPushButton("..."); b1.setFixedWidth(32)
        b1.clicked.connect(lambda: self._pick_folder(self.ds_edit, "Dataset folder"))
        r1 = QHBoxLayout(); r1.addWidget(self.ds_edit, 1); r1.addWidget(b1)
        w1 = QWidget(); w1.setLayout(r1); form.addRow("Dataset:", w1)
        
        self.out_edit = QLineEdit(self.state.paths.get(self.KEY_OUT, os.path.join(TOOL_DIR, "out", "benchmark_results")))
        b2 = QPushButton("..."); b2.setFixedWidth(32)
        b2.clicked.connect(lambda: self._pick_folder(self.out_edit, "Output folder"))
        r2 = QHBoxLayout(); r2.addWidget(self.out_edit, 1); r2.addWidget(b2)
        w2 = QWidget(); w2.setLayout(r2); form.addRow("Results out:", w2)
        
        self.method_combo = QComboBox()
        self.method_combo.addItems(["hough_sweep", "hough_simple", "contour_multi"])
        form.addRow("Method:", self.method_combo)
        
        self.iou_spin = QDoubleSpinBox(); self.iou_spin.setRange(0.1, 0.95); self.iou_spin.setSingleStep(0.05); self.iou_spin.setValue(0.5)
        form.addRow("IoU threshold:", self.iou_spin)
        
        self.params_edit = QLineEdit("{}")
        self.params_edit.setPlaceholderText("optional JSON of detector params")
        form.addRow("Params JSON:", self.params_edit)
        
        self.csv_check = QCheckBox("write per-planet CSV")
        self.csv_check.setChecked(True)
        form.addRow("", self.csv_check)
    
    def build_command(self):
        ds = self.ds_edit.text().strip()
        out = self.out_edit.text().strip()
        if not ds or not os.path.isdir(ds):
            QMessageBox.warning(self, "Missing", "Dataset folder must exist")
            return None
        if not out:
            QMessageBox.warning(self, "Missing", "Output folder required")
            return None
        os.makedirs(out, exist_ok=True)
        self.state.paths[self.KEY_DS] = ds
        self.state.paths[self.KEY_OUT] = out
        self.state.save()
        args = [
            ds, out,
            "--method", self.method_combo.currentText(),
            "--iou", f"{self.iou_spin.value():.3f}",
        ]
        if self.params_edit.text().strip() and self.params_edit.text().strip() != "{}":
            args += ["--params", self.params_edit.text().strip()]
        if self.csv_check.isChecked():
            args += ["--csv"]
        return args
    
    def refresh_metrics(self):
        out = self.out_edit.text().strip()
        method = self.method_combo.currentText()
        path = os.path.join(out, f"benchmark_{method}.json")
        if not os.path.exists(path):
            self.metrics_label.setText(f"no benchmark_{method}.json in {out}")
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                r = json.load(f)
            # Track best per method
            best = self.state.bests.get(f"benchmark_{method}", {})
            f1 = r.get("f1", 0.0)
            if f1 > best.get("f1", -1):
                best = {"f1": f1, "mean_iou": r.get("mean_matched_iou", 0),
                        "precision": r.get("precision", 0), "recall": r.get("recall", 0),
                        "when": time.time()}
                self.state.bests[f"benchmark_{method}"] = best
                self.state.save()
            self.metrics_label.setText(
                f"<b>method:</b> {r['method']} . images: {r.get('num_images', 0)}<br>"
                f"<b>TP/FP/FN:</b> {r.get('tp',0)}/{r.get('fp',0)}/{r.get('fn',0)}<br>"
                f"<b>P:</b> {r.get('precision',0):.3f} . <b>R:</b> {r.get('recall',0):.3f} . "
                f"<b>F1:</b> {r.get('f1',0):.3f} . <b>meanIoU:</b> {r.get('mean_matched_iou',0):.3f}<br>"
                f"<b>best F1 on this method:</b> {best.get('f1', 0):.3f}"
            )
        except Exception as e:
            self.metrics_label.setText(f"error: {e}")


class ComparisonSection(SectionRunner):
    SCRIPT = os.path.join(TOOL_DIR, "detection_method_comparison.py")
    KEY_DS = "comparison_dataset"
    KEY_OUT = "comparison_out"
    
    def __init__(self, state, **kw):
        super().__init__("Cross-Method Comparison", self.SCRIPT, state, **kw)
    
    def build_form(self, form):
        self.ds_edit = QLineEdit(self.state.paths.get(self.KEY_DS, os.path.join(TOOL_DIR, "out", "synthetic_dataset")))
        b1 = QPushButton("..."); b1.setFixedWidth(32)
        b1.clicked.connect(lambda: self._pick_folder(self.ds_edit, "Dataset folder"))
        r1 = QHBoxLayout(); r1.addWidget(self.ds_edit, 1); r1.addWidget(b1)
        w1 = QWidget(); w1.setLayout(r1); form.addRow("Dataset:", w1)
        
        self.out_edit = QLineEdit(self.state.paths.get(self.KEY_OUT, os.path.join(TOOL_DIR, "out", "comparison_results")))
        b2 = QPushButton("..."); b2.setFixedWidth(32)
        b2.clicked.connect(lambda: self._pick_folder(self.out_edit, "Output folder"))
        r2 = QHBoxLayout(); r2.addWidget(self.out_edit, 1); r2.addWidget(b2)
        w2 = QWidget(); w2.setLayout(r2); form.addRow("Results out:", w2)
        
        self.methods_edit = QLineEdit("hough_sweep hough_simple contour_multi")
        self.methods_edit.setPlaceholderText("space-separated method names, or empty for all")
        form.addRow("Methods:", self.methods_edit)
        
        self.iou_spin = QDoubleSpinBox(); self.iou_spin.setRange(0.1, 0.95); self.iou_spin.setSingleStep(0.05); self.iou_spin.setValue(0.5)
        form.addRow("IoU threshold:", self.iou_spin)
        
        self.method_params_edit = QLineEdit("")
        self.method_params_edit.setPlaceholderText('optional {"method": {params}} JSON')
        form.addRow("Per-method params:", self.method_params_edit)
        
        # Ranking table appended to metrics panel
        self.ranking_table = QTableWidget(0, 6)
        self.ranking_table.setHorizontalHeaderLabels(["rank", "method", "F1", "P", "R", "meanIoU"])
        self.ranking_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.ranking_table.setMaximumHeight(180)
        self.metrics_layout.addWidget(QLabel("<b>Method ranking:</b>"))
        self.metrics_layout.addWidget(self.ranking_table)
    
    def build_command(self):
        ds = self.ds_edit.text().strip()
        out = self.out_edit.text().strip()
        if not ds or not os.path.isdir(ds):
            QMessageBox.warning(self, "Missing", "Dataset folder must exist")
            return None
        if not out:
            QMessageBox.warning(self, "Missing", "Output folder required")
            return None
        os.makedirs(out, exist_ok=True)
        self.state.paths[self.KEY_DS] = ds
        self.state.paths[self.KEY_OUT] = out
        self.state.save()
        args = [ds, out, "--iou", f"{self.iou_spin.value():.3f}"]
        methods_raw = self.methods_edit.text().strip().split()
        if methods_raw:
            args += ["--methods"] + methods_raw
        mp = self.method_params_edit.text().strip()
        if mp:
            try:
                json.loads(mp)
            except Exception as e:
                QMessageBox.warning(self, "Invalid JSON", f"method params JSON: {e}")
                return None
            args += ["--method-params", mp]
        return args
    
    def refresh_metrics(self):
        out = self.out_edit.text().strip()
        path = os.path.join(out, "comparison.json")
        self.ranking_table.setRowCount(0)
        if not os.path.exists(path):
            self.metrics_label.setText(f"no comparison.json in {out}")
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            agg = data.get("aggregate", {})
            methods = list(agg.keys())
            methods.sort(key=lambda m: (agg[m].get("f1", 0), agg[m].get("mean_matched_iou", 0)), reverse=True)
            if not methods:
                self.metrics_label.setText("comparison.json has no aggregate entries")
                return
            winner = methods[0]
            unique = data.get("unique_catches", {})
            none_count = len(unique.get("none", []))
            all_count = len(unique.get("all", []))
            self.metrics_label.setText(
                f"<b>winner:</b> <code>{winner}</code> "
                f"F1=<b>{agg[winner].get('f1',0):.3f}</b>"
                f"  .  <b>caught by all:</b> {all_count}"
                f"  .  <b>caught by none:</b> {none_count}"
            )
            self.ranking_table.setRowCount(len(methods))
            for i, m in enumerate(methods):
                r = agg[m]
                self.ranking_table.setItem(i, 0, QTableWidgetItem(str(i + 1)))
                self.ranking_table.setItem(i, 1, QTableWidgetItem(m))
                self.ranking_table.setItem(i, 2, QTableWidgetItem(f"{r.get('f1', 0):.3f}"))
                self.ranking_table.setItem(i, 3, QTableWidgetItem(f"{r.get('precision', 0):.3f}"))
                self.ranking_table.setItem(i, 4, QTableWidgetItem(f"{r.get('recall', 0):.3f}"))
                self.ranking_table.setItem(i, 5, QTableWidgetItem(f"{r.get('mean_matched_iou', 0):.3f}"))
        except Exception as e:
            self.metrics_label.setText(f"error: {e}")


class HypersweepSection(SectionRunner):
    SCRIPT = os.path.join(TOOL_DIR, "hypersweep_detection.py")
    KEY_DS = "hypersweep_dataset"
    KEY_OUT = "hypersweep_out"
    DEFAULT_SWEEP = json.dumps({
        "min_radius": [30, 50, 80],
        "threshold": [40, 60, 90],
    })
    
    def __init__(self, state, **kw):
        super().__init__("Hyperparameter Sweep", self.SCRIPT, state, **kw)
    
    def build_form(self, form):
        self.ds_edit = QLineEdit(self.state.paths.get(self.KEY_DS, os.path.join(TOOL_DIR, "out", "synthetic_dataset")))
        b1 = QPushButton("..."); b1.setFixedWidth(32)
        b1.clicked.connect(lambda: self._pick_folder(self.ds_edit, "Dataset folder"))
        r1 = QHBoxLayout(); r1.addWidget(self.ds_edit, 1); r1.addWidget(b1)
        w1 = QWidget(); w1.setLayout(r1); form.addRow("Dataset:", w1)
        
        self.out_edit = QLineEdit(self.state.paths.get(self.KEY_OUT, os.path.join(TOOL_DIR, "out", "hypersweep_results")))
        b2 = QPushButton("..."); b2.setFixedWidth(32)
        b2.clicked.connect(lambda: self._pick_folder(self.out_edit, "Output folder"))
        r2 = QHBoxLayout(); r2.addWidget(self.out_edit, 1); r2.addWidget(b2)
        w2 = QWidget(); w2.setLayout(r2); form.addRow("Results out:", w2)
        
        self.method_combo = QComboBox()
        self.method_combo.addItems(["hough_sweep", "hough_simple", "contour_multi"])
        form.addRow("Method:", self.method_combo)
        
        self.sweep_edit = QPlainTextEdit(self.DEFAULT_SWEEP)
        self.sweep_edit.setFixedHeight(80)
        form.addRow("Sweep JSON:", self.sweep_edit)
        
        self.iou_spin = QDoubleSpinBox(); self.iou_spin.setRange(0.1, 0.95); self.iou_spin.setSingleStep(0.05); self.iou_spin.setValue(0.5)
        form.addRow("IoU threshold:", self.iou_spin)
        
        self.top_spin = QSpinBox(); self.top_spin.setRange(1, 500); self.top_spin.setValue(20)
        form.addRow("Top N print:", self.top_spin)
        
        # Results table
        self.results_table = QTableWidget(0, 5)
        self.results_table.setHorizontalHeaderLabels(["F1", "meanIoU", "TP/FP/FN", "combo", "seconds"])
        self.results_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.results_table.setMaximumHeight(180)
        self.metrics_layout.addWidget(QLabel("<b>Top configurations:</b>"))
        self.metrics_layout.addWidget(self.results_table)
    
    def build_command(self):
        ds = self.ds_edit.text().strip()
        out = self.out_edit.text().strip()
        if not ds or not os.path.isdir(ds):
            QMessageBox.warning(self, "Missing", "Dataset folder must exist")
            return None
        if not out:
            QMessageBox.warning(self, "Missing", "Output folder required")
            return None
        sweep_raw = self.sweep_edit.toPlainText().strip()
        try:
            json.loads(sweep_raw)
        except Exception as e:
            QMessageBox.warning(self, "Invalid sweep JSON", str(e))
            return None
        os.makedirs(out, exist_ok=True)
        self.state.paths[self.KEY_DS] = ds
        self.state.paths[self.KEY_OUT] = out
        self.state.save()
        return [
            ds, out,
            "--method", self.method_combo.currentText(),
            "--sweep", sweep_raw,
            "--iou", f"{self.iou_spin.value():.3f}",
            "--top", str(self.top_spin.value()),
        ]
    
    def refresh_metrics(self):
        out = self.out_edit.text().strip()
        method = self.method_combo.currentText()
        path = os.path.join(out, f"hypersweep_{method}.json")
        self.results_table.setRowCount(0)
        if not os.path.exists(path):
            self.metrics_label.setText(f"no hypersweep_{method}.json in {out}")
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            results = data.get("results", [])
            total = len(results)
            best_f1 = results[0]["f1"] if results else 0
            best_iou = results[0]["mean_matched_iou"] if results else 0
            
            prev_best = self.state.bests.get(f"hypersweep_{method}", {}).get("f1", -1)
            if best_f1 > prev_best:
                self.state.bests[f"hypersweep_{method}"] = {
                    "f1": best_f1, "mean_iou": best_iou,
                    "combo": results[0].get("combo", {}), "when": time.time(),
                }
                self.state.save()
            
            self.metrics_label.setText(
                f"<b>{total}</b> configurations . method={method}<br>"
                f"top F1={best_f1:.3f}  meanIoU={best_iou:.3f}<br>"
                f"historical best F1 (this method): {self.state.bests.get(f'hypersweep_{method}', {}).get('f1', 0):.3f}"
            )
            top = min(self.top_spin.value(), total)
            self.results_table.setRowCount(top)
            for i, r in enumerate(results[:top]):
                self.results_table.setItem(i, 0, QTableWidgetItem(f"{r['f1']:.3f}"))
                self.results_table.setItem(i, 1, QTableWidgetItem(f"{r['mean_matched_iou']:.3f}"))
                self.results_table.setItem(i, 2, QTableWidgetItem(f"{r['tp']}/{r['fp']}/{r['fn']}"))
                self.results_table.setItem(i, 3, QTableWidgetItem(json.dumps(r['combo'])))
                self.results_table.setItem(i, 4, QTableWidgetItem(f"{r.get('seconds', 0):.1f}"))
        except Exception as e:
            self.metrics_label.setText(f"error: {e}")


#endregion


#region DASHBOARD
# Dashboard main window: tabs, history, bests, smoke test
class PlanetDevDashboard(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PLANET DEV DASHBOARD")
        self.resize(1400, 900)
        self.state = DashboardState.load()
        
        self._build_ui()
        # Populate initial metrics and history
        QTimer.singleShot(50, self._refresh_all_metrics)
    
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        
        # Top banner: smoke test + quick overview
        banner = QHBoxLayout()
        self.smoke_btn = QPushButton("SMOKE TEST  (small synthetic + benchmark)")
        self.smoke_btn.setMinimumHeight(36)
        self.smoke_btn.setStyleSheet("QPushButton { background-color: #3a5a3a; font-weight: bold; }")
        self.smoke_btn.clicked.connect(lambda _=False: self.run_smoke_test())
        banner.addWidget(self.smoke_btn)
        
        self.stop_smoke_btn = QPushButton("Stop Smoke Test")
        self.stop_smoke_btn.setEnabled(False)
        self.stop_smoke_btn.clicked.connect(self.stop_smoke_test)
        banner.addWidget(self.stop_smoke_btn)
        
        banner.addStretch(1)
        self.overview_label = QLabel("")
        self.overview_label.setTextFormat(Qt.RichText)
        banner.addWidget(self.overview_label)
        outer.addLayout(banner)
        
        # Splitter: left = tabs of sections, right = history + bests
        split = QSplitter(Qt.Horizontal)
        outer.addWidget(split, 1)
        
        self.tabs = QTabWidget()
        self.sections: Dict[str, SectionRunner] = {}
        
        self.planets_2d = Planet2DSection(self.state, on_finished_hook=self._on_section_finished)
        self.planets_3d = PlanetBlenderSection(self.state, on_finished_hook=self._on_section_finished)
        self.compositor = CompositorSection(self.state, on_finished_hook=self._on_section_finished)
        self.export_pairs = ExportPairsSection(self.state, on_finished_hook=self._on_section_finished)
        self.benchmark = BenchmarkSection(self.state, on_finished_hook=self._on_section_finished)
        self.comparison = ComparisonSection(self.state, on_finished_hook=self._on_section_finished)
        self.hypersweep = HypersweepSection(self.state, on_finished_hook=self._on_section_finished)
        
        for name, section in [
            ("2D Planets", self.planets_2d),
            ("3D / Blender", self.planets_3d),
            ("Compositor", self.compositor),
            ("Export Pairs", self.export_pairs),
            ("Benchmark", self.benchmark),
            ("Comparison", self.comparison),
            ("Hypersweep", self.hypersweep),
        ]:
            self.tabs.addTab(section, name)
            self.sections[name] = section
        
        split.addWidget(self.tabs)
        
        # Right side: history + bests
        right = QWidget()
        right_layout = QVBoxLayout(right)
        
        right_layout.addWidget(QLabel("<b>Best Scores</b>"))
        self.bests_label = QLabel("")
        self.bests_label.setWordWrap(True)
        self.bests_label.setTextFormat(Qt.RichText)
        self.bests_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        right_layout.addWidget(self.bests_label)
        
        right_layout.addWidget(QLabel("<b>Run History</b>"))
        self.history_table = QTableWidget(0, 5)
        self.history_table.setHorizontalHeaderLabels(["when", "script", "exit", "dur(s)", "args"])
        self.history_table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.history_table.horizontalHeader().setStretchLastSection(True)
        right_layout.addWidget(self.history_table, 1)
        
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        
        self.statusBar().showMessage("ready")
    
    # ------------------- smoke test -------------------
    
    def run_smoke_test(self):
        """Chain a small representative pipeline to verify everything works.
        
        1. 2D: 50 planets, size 256 (fast)
        2. Blender: dry-run (wedge of 4)
        3. Compositor: 100 scenes at 768x768
        4. Benchmark: hough_sweep on the synthetic dataset
        """
        base_out = os.path.join(TOOL_DIR, "out", "smoke")
        p2d = os.path.join(base_out, "planets_2d")
        p3d = os.path.join(base_out, "planets_3d")
        ds = os.path.join(base_out, "dataset")
        bench = os.path.join(base_out, "benchmark")
        os.makedirs(base_out, exist_ok=True)
        
        # Pre-configure section fields so user can see what will happen
        self.planets_2d.out_edit.setText(p2d)
        self.planets_2d.count_spin.setValue(50)
        self.planets_2d.size_spin.setValue(256)
        
        self.planets_3d.out_edit.setText(p3d)
        self.planets_3d.wedge_edit.setText(json.dumps({
            "items": [
                {"surface_material": "rocky", "atmosphere_thickness": 0.0},
                {"surface_material": "rocky", "atmosphere_thickness": 0.3},
                {"surface_material": "gas_giant", "atmosphere_thickness": 0.2},
                {"surface_material": "ice", "atmosphere_thickness": 0.1},
            ]
        }))
        self.planets_3d.dry_run_check.setChecked(True)
        
        self.compositor.in_edit.setText(p2d)
        self.compositor.out_edit.setText(ds)
        self.compositor.scenes_spin.setValue(100)
        self.compositor.w_spin.setValue(768)
        self.compositor.h_spin.setValue(768)
        self.compositor.viz_check.setChecked(True)
        
        self.benchmark.ds_edit.setText(ds)
        self.benchmark.out_edit.setText(bench)
        self.benchmark.method_combo.setCurrentText("hough_sweep")
        
        self._smoke_steps = [
            ("2D Planets", self.planets_2d),
            ("3D / Blender", self.planets_3d),
            ("Compositor", self.compositor),
            ("Benchmark", self.benchmark),
        ]
        self._smoke_active = True
        self.smoke_btn.setEnabled(False)
        self.stop_smoke_btn.setEnabled(True)
        self.statusBar().showMessage("smoke test: starting 2D generation")
        self.tabs.setCurrentWidget(self.planets_2d)
        self.planets_2d.start_run()
    
    def stop_smoke_test(self):
        self._smoke_steps = []
        self._smoke_active = False
        self.smoke_btn.setEnabled(True)
        self.stop_smoke_btn.setEnabled(False)
        # Stop any running section
        for s in self.sections.values():
            if s._proc is not None:
                s.stop_run()
        self.statusBar().showMessage("smoke test: stopped")
    
    # ------------------- hooks -------------------
    
    def _on_section_finished(self, section: SectionRunner, rec: RunRecord):
        self._refresh_history()
        self._refresh_bests()
        
        # Advance smoke test
        if getattr(self, "_smoke_active", False) and self._smoke_steps:
            # Remove finished step
            done_name, done_section = self._smoke_steps[0]
            if done_section is section:
                self._smoke_steps.pop(0)
                if rec.exit_code != 0:
                    self.statusBar().showMessage(f"smoke test: '{done_name}' FAILED exit={rec.exit_code}")
                    self._smoke_active = False
                    self.smoke_btn.setEnabled(True)
                    self.stop_smoke_btn.setEnabled(False)
                    return
                if not self._smoke_steps:
                    self.statusBar().showMessage("smoke test: COMPLETE")
                    self._smoke_active = False
                    self.smoke_btn.setEnabled(True)
                    self.stop_smoke_btn.setEnabled(False)
                    return
                next_name, next_section = self._smoke_steps[0]
                self.statusBar().showMessage(f"smoke test: starting '{next_name}'")
                self.tabs.setCurrentWidget(next_section)
                QTimer.singleShot(300, next_section.start_run)
    
    # ------------------- right panel refresh -------------------
    
    def _refresh_all_metrics(self):
        for s in self.sections.values():
            try:
                s.refresh_metrics()
            except Exception:
                pass
        self._refresh_history()
        self._refresh_bests()
    
    def _refresh_history(self):
        history = list(reversed(self.state.history[-25:]))
        self.history_table.setRowCount(len(history))
        for i, h in enumerate(history):
            started = h.get("started", 0)
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(started)) if started else ""
            dur = (h.get("finished") or started) - started if started else 0
            exit_code = h.get("exit_code")
            args = " ".join(h.get("args", []))
            self.history_table.setItem(i, 0, QTableWidgetItem(when))
            self.history_table.setItem(i, 1, QTableWidgetItem(h.get("script", "")))
            ec_item = QTableWidgetItem(str(exit_code) if exit_code is not None else "?")
            if exit_code == 0:
                ec_item.setForeground(QColor("#5fbf5f"))
            elif exit_code is not None:
                ec_item.setForeground(QColor("#d75f5f"))
            self.history_table.setItem(i, 2, ec_item)
            self.history_table.setItem(i, 3, QTableWidgetItem(f"{dur:.1f}"))
            self.history_table.setItem(i, 4, QTableWidgetItem(args))
        self.history_table.resizeColumnsToContents()
        self.history_table.horizontalHeader().setStretchLastSection(True)
    
    def _refresh_bests(self):
        if not self.state.bests:
            self.bests_label.setText("<i>no bests recorded yet</i>")
            return
        parts = []
        for key, val in sorted(self.state.bests.items()):
            when = val.get("when", 0)
            when_s = time.strftime("%Y-%m-%d", time.localtime(when)) if when else ""
            if "f1" in val:
                parts.append(
                    f"<b>{key}</b>: F1={val.get('f1', 0):.3f} "
                    f"meanIoU={val.get('mean_iou', 0):.3f} ({when_s})"
                )
                combo = val.get("combo")
                if combo:
                    parts.append(f"&nbsp;&nbsp;&nbsp;combo: <code>{json.dumps(combo)}</code>")
        self.bests_label.setText("<br>".join(parts) or "<i>no bests</i>")


#endregion


#region ENTRY
# CLI entry point
def main():
    app = QApplication(sys.argv)
    if DARKSTYLE_AVAILABLE:
        app.setStyleSheet(qdarkstyle.load_stylesheet_pyqt5())
    win = PlanetDevDashboard()
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
#endregion
