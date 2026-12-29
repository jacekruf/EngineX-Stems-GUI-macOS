#!/usr/bin/env python3
"""Native Qt GUI for EngineX Stems on Apple Silicon macOS."""
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import json
import os
import platform
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import Qt, QProcess, QProcessEnvironment, QTimer
from PySide6.QtGui import QIcon, QFontDatabase
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QDialog, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QGroupBox, QLabel, QComboBox, QLineEdit, QPushButton, QCheckBox,
    QProgressBar, QPlainTextEdit, QFileDialog, QMessageBox, QSplitter,
)

IS_MACOS = sys.platform == "darwin"
IS_APPLE_SILICON = sys.platform == "darwin" and platform.machine().lower() in ("arm64", "aarch64")

# PyInstaller places --add-data resources inside the .app bundle. Its exact
# resource root differs between bootloader layouts, so look in the common
# Frameworks and Resources locations before falling back to _MEIPASS.
def resource_root() -> Path:
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent
    candidates = [Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))]
    if sys.platform == "darwin":
        contents = Path(sys.executable).resolve().parent.parent
        candidates.extend((contents / "Resources", contents / "Frameworks", contents))
    for candidate in candidates:
        if (candidate / "worker").is_dir():
            return candidate
    return candidates[0]


RESOURCE_ROOT = resource_root()
APP_DIR = RESOURCE_ROOT / "worker"
WORKER = APP_DIR / "run-home-worker-gui.sh"
PROGRESS_WORKER = APP_DIR / "enginex_stems_progress_worker.py"
DRIVE_SCRIPT = APP_DIR / "drive_stems.py"

if IS_MACOS:
    # Finder launches do not necessarily inherit a shell's Homebrew PATH.
    mac_paths = ["/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin"]
    current_path = os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    os.environ["PATH"] = os.pathsep.join(
        [item for item in mac_paths if item not in current_path.split(os.pathsep)]
        + [current_path]
    )


def terminate_macos_process_tree(root_pid: int, force: bool) -> None:
    """Stop the macOS bash worker and all of its descendants."""
    if root_pid <= 0:
        return
    try:
        result = subprocess.run(
            ["/bin/ps", "-axo", "pid=,ppid="],
            capture_output=True, text=True, check=False,
        )
        children: dict[int, list[int]] = {}
        for line in result.stdout.splitlines():
            fields = line.split()
            if len(fields) != 2:
                continue
            try:
                pid, ppid = int(fields[0]), int(fields[1])
            except ValueError:
                continue
            children.setdefault(ppid, []).append(pid)
        ordered: list[int] = []
        pending = [root_pid]
        seen = {root_pid}
        while pending:
            parent = pending.pop(0)
            for child in children.get(parent, []):
                if child not in seen:
                    seen.add(child)
                    ordered.append(child)
                    pending.append(child)
        sig = signal.SIGKILL if force else signal.SIGTERM
        for pid in reversed(ordered):
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
            except PermissionError:
                pass
        try:
            os.kill(root_pid, sig)
        except ProcessLookupError:
            pass
        except PermissionError:
            pass
    except OSError:
        # Last-resort fallback: at least stop the process QProcess owns.
        try:
            os.kill(root_pid, signal.SIGKILL if force else signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass


class ProgressDialog(QDialog):
    """Non-modal detailed activity window; it stays updated while hidden."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("EngineX Stems — Live progress")
        self.setMinimumSize(660, 470)
        self.resize(760, 590)
        self.started_at = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(9)

        title = QLabel("Current operation")
        font = title.font()
        font.setPointSize(font.pointSize() + 3)
        font.setBold(True)
        title.setFont(font)
        root.addWidget(title)

        self.stage_label = QLabel("Waiting for a job…")
        stage_font = self.stage_label.font()
        stage_font.setBold(True)
        self.stage_label.setFont(stage_font)
        self.stage_label.setWordWrap(True)
        root.addWidget(self.stage_label)

        self.detail_label = QLabel("Detailed worker activity will appear here.")
        self.detail_label.setWordWrap(True)
        root.addWidget(self.detail_label)

        self.track_label = QLabel("Current track: —")
        self.track_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.track_label.setWordWrap(True)
        root.addWidget(self.track_label)

        row = QHBoxLayout()
        self.track_progress = QProgressBar()
        self.track_progress.setRange(0, 100)
        self.track_progress.setValue(0)
        self.track_progress.setFormat("Current track: %p%")
        self.elapsed_label = QLabel("Elapsed: 00:00:00")
        self.elapsed_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.track_progress, 1)
        row.addWidget(self.elapsed_label)
        root.addLayout(row)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.log.setPlaceholderText(
            "Worker startup, model loading, decoding, separation, encoding and file-writing events appear here."
        )
        root.addWidget(self.log, 1)

        footer = QHBoxLayout()
        self.note_label = QLabel("The window can stay open while the job runs.")
        self.note_label.setWordWrap(True)
        self.hide_button = QPushButton("Hide window")
        self.hide_button.clicked.connect(self.hide)
        footer.addWidget(self.note_label, 1)
        footer.addWidget(self.hide_button)
        root.addLayout(footer)

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.update_elapsed)

    def begin(self, message: str):
        self.started_at = time.monotonic()
        self.log.clear()
        self.stage_label.setText(message)
        self.detail_label.setText("Starting the EngineX worker and checking its processing environment.")
        self.track_label.setText("Current track: waiting for track selection…")
        self.track_progress.setRange(0, 0)
        self.elapsed_label.setText("Elapsed: 00:00:00")
        self.note_label.setText(
            "HTDemucs may use substantial CPU while processing audio. MLX and Metal activity is reported when selected."
        )
        self.timer.start()

    def set_activity(self, stage: str, detail: str):
        if stage:
            self.stage_label.setText(stage)
        if detail:
            self.detail_label.setText(detail)

    def set_track(self, title: str, percent=None):
        self.track_label.setText("Current track: " + (title or "—"))
        if percent is None:
            self.track_progress.setRange(0, 0)
        else:
            self.track_progress.setRange(0, 100)
            self.track_progress.setValue(max(0, min(100, int(percent))))

    def add_log(self, line: str):
        self.log.appendPlainText(str(line))
        self.log.ensureCursorVisible()

    def update_elapsed(self):
        if self.started_at is None:
            return
        seconds = max(0, int(time.monotonic() - self.started_at))
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        self.elapsed_label.setText(f"Elapsed: {hours:02d}:{minutes:02d}:{seconds:02d}")

    def finish(self, success: bool, message: str):
        self.timer.stop()
        self.track_progress.setRange(0, 100)
        if success:
            self.track_progress.setValue(100)
            self.set_activity("Operation completed", message)
        else:
            self.set_activity("Operation stopped", message)
        self.note_label.setText(
            "The detailed log is retained here until the next job starts. Hide or close this window at any time."
        )


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("EngineX Stems")
        self.setMinimumSize(780, 720)
        self.resize(940, 850)
        self.setWindowIcon(QIcon(str(APP_DIR / "icons" / "enginex-stems.svg")))

        self.progress_dialog = ProgressDialog(self)
        self.progress_dialog.hide()
        self.current_activity_stage = "Ready"
        self.last_worker_output_at = time.monotonic()
        self.last_device_description = ""
        self.cpu_inference = False
        self.last_idle_notice_at = 0.0
        self.activity_timer = QTimer(self)
        self.activity_timer.setInterval(1000)
        self.activity_timer.timeout.connect(self.update_idle_activity)
        self.activity_timer.start()

        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(APP_DIR))
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.finished.connect(self.process_finished)
        self.process.errorOccurred.connect(self.process_error)

        self.total_files = 0
        self.current_index = 0
        self.current_track_active = False
        self.cancel_requested = False
        self.refresh_target_after_cancel = ""
        self.is_playlist_refresh = False
        self.is_playlist_listing = False

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        header = QLabel("EngineX Stems")
        header_font = header.font()
        header_font.setPointSize(header_font.pointSize() + 7)
        header_font.setBold(True)
        header.setFont(header_font)
        root.addWidget(header)

        settings = QGroupBox("Job settings")
        grid = QGridLayout(settings)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1, 1)
        root.addWidget(settings)

        self.action = QComboBox()
        self.action.addItems(["Generate Stems", "List / analyze only", "Copy Stems from another drive"])
        self.action.currentIndexChanged.connect(self.update_mode)
        self.target = QLineEdit()
        self.target.setPlaceholderText("Select the folder containing your Engine DJ library")
        self.source = QLineEdit()
        self.source.setPlaceholderText("Select source drive for copying Stems")
        self.engine = QComboBox()
        self.engine.addItems(["Auto", "PyTorch"])
        if IS_APPLE_SILICON:
            self.engine.addItem("MLX (Apple Silicon)")
        self.quality = QComboBox()
        self.quality.addItems(["Standard", "High"])
        self.quality.currentIndexChanged.connect(self.update_mode)
        self.playlists = QLineEdit()
        self.playlists.setPlaceholderText("Blank = all playlists; e.g. 12,15")
        self.part = QComboBox()
        self.part.addItems([
            "Entire library (1/1)", "First half (1/2)", "First third (1/3)",
            "Second half (2/2)", "Second third (2/3)", "Final third (3/3)"
        ])
        self.better = QCheckBox("Also create High Stems for tracks that already have Stems")

        self.add_row(grid, 0, "Action", self.action)
        self.add_row(grid, 1, "Target Engine Library", self.path_widget(self.target, "Select target Engine Library"))
        self.add_row(grid, 2, "Source drive (Copy only)", self.path_widget(self.source, "Select source drive"))
        self.add_row(grid, 3, "Processing engine", self.engine)
        self.add_row(grid, 4, "Stems quality", self.quality)
        self.add_row(grid, 5, "Playlist IDs", self.playlists)
        self.add_row(grid, 6, "Processing part", self.part)
        grid.addWidget(self.better, 7, 1)
        root.addWidget(settings)

        action_row = QHBoxLayout()
        self.start_button = QPushButton("Generate Stems")
        self.start_button.clicked.connect(self.start_selected)
        self.list_button = QPushButton("List playlists")
        self.list_button.clicked.connect(self.list_playlists)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_worker)
        self.details_button = QPushButton("Show detailed progress")
        self.details_button.setEnabled(False)
        self.details_button.clicked.connect(self.show_progress_dialog)
        self.status = QLabel("Ready")
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        action_row.addWidget(self.start_button)
        action_row.addWidget(self.list_button)
        action_row.addWidget(self.cancel_button)
        action_row.addWidget(self.details_button)
        action_row.addStretch(1)
        action_row.addWidget(self.status)
        root.addLayout(action_row)

        log_group = QGroupBox("Progress and messages")
        log_layout = QVBoxLayout(log_group)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log.setMinimumHeight(220)
        log_layout.addWidget(self.log)
        root.addWidget(log_group, 1)

        progress_group = QGroupBox("Rendering progress")
        progress_layout = QVBoxLayout(progress_group)
        self.file_label = QLabel("Waiting for track…")
        self.file_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.file_label.setWordWrap(True)
        self.overall_label = QLabel("Overall: waiting for track count…")
        self.overall_bar = QProgressBar()
        self.overall_bar.setRange(0, 100)
        self.overall_bar.setValue(0)
        progress_layout.addWidget(self.file_label)
        progress_layout.addSpacing(3)
        progress_layout.addWidget(self.overall_label)
        progress_layout.addWidget(self.overall_bar)
        root.addWidget(progress_group)

        self.update_mode()
        self.append_log("Choose an action and select the drive containing your Engine DJ library.")

    @staticmethod
    def add_row(grid, row, label, widget):
        grid.addWidget(QLabel(label), row, 0)
        grid.addWidget(widget, row, 1)

    def path_widget(self, edit, title):
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(edit, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(lambda: self.browse(edit, title))
        row.addWidget(browse)
        return holder

    def browse(self, edit, title):
        folder = QFileDialog.getExistingDirectory(self, title, edit.text() or str(Path.home()))
        if folder:
            edit.setText(folder)

    def update_mode(self):
        action = self.action.currentIndex()
        generating = action == 0
        joining = action == 2
        for widget in (self.engine, self.quality, self.playlists, self.part):
            widget.setEnabled(generating)
        self.better.setEnabled(generating and self.quality.currentIndex() == 1)
        self.source.setEnabled(joining)
        self.start_button.setText("Copy Stems" if joining else "Analyze" if action == 1 else "Generate Stems")
        self.list_button.setEnabled(not joining)

    def validate_paths(self, kind):
        if not WORKER.is_file():
            QMessageBox.critical(
                self, "Missing worker",
                f"Could not find the macOS EngineX worker launcher: {WORKER}\n\n"
                "The application package may be incomplete."
            )
            return False
        if IS_MACOS:
            python3 = shutil.which("python3")
            python_ok = False
            if python3:
                try:
                    check = subprocess.run(
                        [python3, "-c", "import sys; raise SystemExit(sys.version_info < (3, 11))"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8, check=False,
                    )
                    python_ok = check.returncode == 0
                except (OSError, subprocess.SubprocessError):
                    python_ok = False
            if not python_ok:
                QMessageBox.critical(
                    self, "Python 3.11 or newer is required",
                    "The EngineX Stems worker needs Python 3.11 or newer to prepare its processing environment.\n\n"
                    "Install a current Python 3 from https://www.python.org/downloads/macos/ "
                    "or install it with Homebrew (brew install python@3.13), then reopen EngineX Stems."
                )
                return False
        if not DRIVE_SCRIPT.is_file():
            QMessageBox.critical(self, "Missing file", f"Could not find:\n{DRIVE_SCRIPT}")
            return False
        target = Path(self.target.text().strip()).expanduser()
        if not self.target.text().strip() or not target.is_dir():
            QMessageBox.warning(self, "Target required", "Choose an existing target folder containing the Engine DJ library.")
            return False
        if kind == "join":
            source = Path(self.source.text().strip()).expanduser()
            if not self.source.text().strip() or not source.is_dir():
                QMessageBox.warning(self, "Source required", "Choose an existing source drive folder.")
                return False
            if target.resolve() == source.resolve():
                QMessageBox.warning(self, "Invalid drives", "Source and target folders must be different.")
                return False
        return True

    def list_playlists(self):
        if self.validate_paths("list"):
            self.run_worker(["--drive", str(Path(self.target.text()).expanduser()), "--list"], "Reading playlists…")

    def start_selected(self):
        action = self.action.currentIndex()
        kind = ("generate", "list", "join")[action]
        if not self.validate_paths(kind):
            return
        target = str(Path(self.target.text()).expanduser())

        if kind == "list":
            args = ["--drive", target, "--list"]
            message = "Analyzing library…"
        elif kind == "join":
            source = str(Path(self.source.text()).expanduser())
            answer = QMessageBox.question(
                self, "Confirm Stems copy",
                f"Target:\n{target}\n\nSource:\n{source}\n\nCopy missing Stems to the target?"
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            args = ["--drive", target, "--join", source]
            message = "Copying Stems…"
        else:
            engine = {"Auto": "auto", "PyTorch": "torch", "MLX (Apple Silicon)": "mlx"}[self.engine.currentText()]
            quality = self.quality.currentText().lower()
            parts = ["1/1", "1/2", "1/3", "2/2", "2/3", "3/3"]
            args = ["--drive", target, "--engine", engine, "--quality", quality,
                    "--part", parts[self.part.currentIndex()]]
            if quality == "high":
                args.append("--high-quality")
                if self.better.isChecked():
                    args.append("--better")
            ids = self.playlists.text().strip()
            if ids:
                if not re.fullmatch(r"\d+(?:[,;\s]+\d+)*", ids):
                    QMessageBox.warning(self, "Invalid playlist IDs", "Use numeric IDs separated by commas, semicolons or spaces.")
                    return
                args += ["--playlists", ",".join(re.split(r"[,;\s]+", ids))]
            summary = (
                f"Target: {target}\nEngine: {engine}\nQuality: {quality}\n"
                f"Better existing Stems: {self.better.isChecked() if quality == 'high' else False}\n"
                f"Playlists: {ids or 'ALL'}\nPart: {parts[self.part.currentIndex()]}"
            )
            if QMessageBox.question(self, "Confirm Stems job", summary + "\n\nStart processing?") != QMessageBox.StandardButton.Yes:
                return
            message = "Starting Stems generation…"
        self.run_worker(args, message)

    def reset_progress(self):
        self.total_files = 0
        self.current_index = 0
        self.current_track_active = False
        self.file_label.setText("Waiting for track…")
        self.overall_label.setText("Overall: waiting for track count…")
        self.overall_bar.setRange(0, 100)
        self.overall_bar.setValue(0)

    def run_worker(self, args, message):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.information(self, "Busy", "A job is already running.")
            return
        self.reset_progress()
        self.progress_dialog.begin(message)
        # The detailed window remains hidden until requested; events still update it.
        self.details_button.setEnabled(True)
        self.last_worker_output_at = time.monotonic()
        self.last_idle_notice_at = 0.0
        self.current_activity_stage = "startup"
        self.cpu_inference = False
        self.last_device_description = ""
        self.append_log("")
        self.append_log("=" * 64)
        self.append_log(message)
        self.cancel_requested = False
        self.is_playlist_listing = "--list" in args
        self.set_busy(True, message)
        self.append_log("Command: bash run-home-worker-gui.sh " + " ".join(shlex.quote(arg) for arg in args))
        worker_environment = QProcessEnvironment.systemEnvironment()
        worker_environment.insert("PATH", os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin"))
        worker_environment.insert("ENGINEX_GUI_DRIVE_SCRIPT_NAME", PROGRESS_WORKER.name)
        self.process.setProcessEnvironment(worker_environment)
        self.process.start("/bin/bash", [str(WORKER), *args])

    def cancel_worker(self):
        if self.process.state() == QProcess.ProcessState.NotRunning:
            return
        answer = QMessageBox.question(
            self,
            "Cancel Stems operation",
            "Stop the current operation now? The track currently being rendered may need to be started again.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self.cancel_requested = True
        self.refresh_target_after_cancel = str(Path(self.target.text()).expanduser())
        self.cancel_button.setEnabled(False)
        self.status.setText("Cancelling…")
        self.append_log("\\nCancel requested. Stopping the worker and its child processes…")
        self.stop_worker_tree(force=False)
        # If a child ignores the first stop request, force-stop the full tree.
        QTimer.singleShot(4000, self.force_stop_worker)

    def force_stop_worker(self):
        if not self.cancel_requested or self.process.state() == QProcess.ProcessState.NotRunning:
            return
        self.stop_worker_tree(force=True)

    def stop_worker_tree(self, force: bool):
        if self.process.state() == QProcess.ProcessState.NotRunning:
            return
        terminate_macos_process_tree(int(self.process.processId()), force)

    def read_output(self):
        data = bytes(self.process.readAllStandardOutput()).decode("utf-8", errors="replace")
        for line in data.splitlines():
            self.handle_worker_line(line)

    def show_progress_dialog(self):
        self.progress_dialog.show()
        self.progress_dialog.raise_()
        self.progress_dialog.activateWindow()

    def update_idle_activity(self):
        if self.process.state() == QProcess.ProcessState.NotRunning:
            return
        now = time.monotonic()
        idle = now - self.last_worker_output_at
        if idle < 8 or now - self.last_idle_notice_at < 12:
            return
        if self.current_activity_stage in ("decode", "separation", "model"):
            if self.cpu_inference:
                note = (
                    "No new audio chunk has completed yet. HTDemucs is running inference on the CPU; "
                    "high CPU use is expected. The next detailed update appears when another audio window finishes."
                )
            else:
                note = (
                    "No new worker message has arrived yet. Audio decoding, model loading or neural inference "
                    "can take time on large tracks. The worker remains active while this stage runs."
                )
            self.progress_dialog.set_activity(self.progress_dialog.stage_label.text(), note)
            self.last_idle_notice_at = now

    def update_activity_event(self, event):
        name = event.get("event", "stage")
        stage = event.get("stage", "working")
        message = event.get("message", "EngineX worker is running.")
        self.current_activity_stage = stage
        self.last_worker_output_at = time.monotonic()
        self.last_idle_notice_at = 0.0

        stage_names = {
            "startup": "Starting EngineX worker",
            "library": "Scanning Engine DJ library",
            "planning": "Checking existing Stems and preparing track list",
            "model": "Preparing HTDemucs AI model",
            "decode": "Reading and decoding current audio track",
            "separation": "Separating audio with HTDemucs",
            "finalising": "Finalising separated audio",
            "saving": "Saving Stems to the library",
            "complete": "Track saved successfully",
            "error": "Processing error",
        }
        self.progress_dialog.set_activity(
            stage_names.get(stage, stage.replace("_", " ").capitalize()), message
        )

        device = str(event.get("device", ""))
        if name == "model_ready" and device:
            self.last_device_description = device
            self.cpu_inference = device.lower().startswith("cpu")

        if name == "track_start":
            index = int(event.get("index") or 0)
            total = int(event.get("total") or self.total_files or 0)
            title = str(event.get("title") or "Unknown track")
            if total:
                self.total_files = max(self.total_files, total)
                self.current_index = index
                self.overall_bar.setRange(0, self.total_files)
                self.overall_bar.setValue(max(0, index - 1))
                done = max(0, index - 1)
                percent = int(done * 100 / self.total_files)
                self.overall_label.setText(
                    f"Overall: {done}/{self.total_files} files completed ({percent}%)"
                )
            self.current_track_active = True
            self.file_label.setText(title)
            self.progress_dialog.set_track(title, 0)
        elif name == "track_progress":
            title = str(event.get("title") or self.file_label.text())
            self.file_label.setText(title)
            self.progress_dialog.set_track(title, event.get("percent"))
        elif name in ("track_rendered", "saving"):
            title = str(event.get("title") or self.file_label.text())
            self.file_label.setText(title)
            if name == "track_rendered":
                self.progress_dialog.set_track(title, 100)
        elif name == "track_finished":
            index = int(event.get("index") or self.current_index)
            total = int(event.get("total") or self.total_files)
            if total:
                self.total_files = max(self.total_files, total)
                done = min(index, self.total_files)
                self.overall_bar.setRange(0, self.total_files)
                self.overall_bar.setValue(done)
                percent = int(done * 100 / self.total_files)
                self.overall_label.setText(
                    f"Overall: {done}/{self.total_files} files completed ({percent}%)"
                )
            title = str(event.get("title") or "track")
            self.current_track_active = False
            self.file_label.setText("Saved: " + title)
            self.progress_dialog.set_track(title, 100)

        timestamp = event.get("time") or time.strftime("%H:%M:%S")
        self.append_log(f"[{timestamp}] [{stage.upper()}] {message}")

    def handle_worker_line(self, line):
        line = re.sub(r"\s+\(-HighQuality on [^)]+\)", "", line)
        self.last_worker_output_at = time.monotonic()
        if line.startswith("ENGINEX_GUI_ACTIVITY "):
            try:
                event = json.loads(line[len("ENGINEX_GUI_ACTIVITY "):])
                self.update_activity_event(event)
            except (ValueError, TypeError, AttributeError) as exc:
                self.append_log("[Activity message could not be parsed] " + str(exc))
                self.append_log(line)
            return

        lower = line.lower()
        if "this is the first start: the stems model" in lower:
            self.current_activity_stage = "model"
            self.progress_dialog.set_activity("Preparing AI dependencies", line)
        elif "htdemucs engine:" in lower:
            self.current_activity_stage = "model"
            self.progress_dialog.set_activity("HTDemucs backend prepared", line)
        elif line.startswith("Quality:"):
            self.current_activity_stage = "model"
            self.progress_dialog.set_activity(
                "Preparing HTDemucs model",
                "The drive worker is loading the selected model before processing the first track.",
            )
        elif "without stems" in lower and "quality:" not in lower:
            self.current_activity_stage = "planning"
            self.progress_dialog.set_activity("Preparing track list", line)

        match = re.search(r"\[(\d+)\s+of\s+(\d+)\]\s*(.*)", line)
        if match:
            index, total = int(match.group(1)), int(match.group(2))
            description = match.group(3).strip()
            self.total_files = max(self.total_files, total)
            self.current_index = index
            done = max(0, min(index, self.total_files))
            self.file_label.setText("Last completed: " + (description or "track"))
            self.overall_bar.setRange(0, self.total_files)
            self.overall_bar.setValue(done)
            percent = int(done * 100 / self.total_files) if self.total_files else 0
            self.overall_label.setText(
                f"Overall: {done}/{self.total_files} files completed ({percent}%)"
            )
        elif line.startswith("Ready:"):
            ready = re.search(r"Ready:\s*(\d+)\s+songs", line, re.IGNORECASE)
            if ready:
                self.total_files = max(self.total_files, int(ready.group(1)))
                self.overall_bar.setRange(0, max(1, self.total_files))
                self.overall_bar.setValue(self.total_files)
                self.overall_label.setText(
                    f"Overall: {self.total_files}/{self.total_files} files completed (100%)"
                )
            self.file_label.setText("All tracks rendered")
        self.append_log(line)


    def process_finished(self, exit_code, _exit_status):
        self.read_output()
        was_cancelled = self.cancel_requested
        was_playlist_refresh = self.is_playlist_refresh
        self.cancel_requested = False
        self.is_playlist_refresh = False

        if was_cancelled:
            # Clear partial render output and reset both progress bars.
            # Then refresh the playlist listing from the same target library.
            self.log.clear()
            self.reset_progress()
            self.append_log("Stems operation cancelled.")
            self.append_log("Refreshing playlists from the target drive …")
            self.set_busy(True, "Reloading playlists…")
            QTimer.singleShot(300, self.reload_playlists_after_cancel)
            return

        if was_playlist_refresh:
            if exit_code == 0:
                self.set_busy(False, "Playlists refreshed")
                self.append_log("Playlists refreshed successfully.")
            else:
                self.set_busy(False, "Playlist refresh failed")
                self.append_log(f"Playlist refresh failed (exit code {exit_code}).")
                QMessageBox.warning(
                    self, "Playlist refresh failed",
                    f"Could not refresh playlists (exit code {exit_code}). Check the log for details."
                )
            return

        if self.is_playlist_listing:
            self.is_playlist_listing = False
            if exit_code == 0:
                self.set_busy(False, "Playlists listed")
                self.append_log("Playlists listed successfully.")
            else:
                self.set_busy(False, "Playlist listing failed")
                self.append_log(f"Playlist listing failed (exit code {exit_code}).")
                QMessageBox.warning(
                    self, "Playlist listing failed",
                    f"Could not list playlists (exit code {exit_code}). Check the log for details."
                )
            return

        if exit_code == 0 and self.total_files:
            self.overall_bar.setRange(0, self.total_files)
            self.overall_bar.setValue(self.total_files)
            self.overall_label.setText(f"Overall: {self.total_files}/{self.total_files} files completed (100%)")
            self.file_label.setText("Finished")
        else:
            self.file_label.setText("Stopped")
        self.set_busy(False, "Completed" if exit_code == 0 else f"Finished with errors (exit code {exit_code})")
        self.append_log("\nFinished")
        if exit_code != 0:
            QMessageBox.warning(self, "Worker finished", f"The task returned exit code {exit_code}. Check the log for details.")

    def reload_playlists_after_cancel(self):
        target_text = self.refresh_target_after_cancel
        self.refresh_target_after_cancel = ""
        target = Path(target_text).expanduser() if target_text else None
        if target is None or not target.is_dir():
            self.set_busy(False, "Cancelled")
            self.append_log("Could not refresh playlists: the target library folder is unavailable.")
            return
        self.is_playlist_refresh = True
        self.run_worker(
            ["--drive", str(target), "--list"],
            "Reloading playlists…"
        )

    def process_error(self, _error):
        if self.process.state() == QProcess.ProcessState.NotRunning:
            self.set_busy(False, "Error")
            self.append_log("Could not start the worker process.")

    def set_busy(self, busy, text):
        self.start_button.setEnabled(not busy)
        self.list_button.setEnabled(not busy and self.action.currentIndex() != 2)
        self.cancel_button.setEnabled(busy)
        self.details_button.setEnabled(busy or self.progress_dialog.started_at is not None)
        self.status.setText(text)
        if not busy and self.progress_dialog.started_at is not None:
            success = text in ("Completed", "Playlists listed", "Playlists refreshed")
            self.progress_dialog.finish(success, text)

    def append_log(self, text):
        self.log.appendPlainText(text)
        cursor = self.log.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.log.setTextCursor(cursor)
        self.progress_dialog.add_log(text)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("EngineX Stems")
    app.setOrganizationName("EngineX")
    icon_file = APP_DIR / "icons" / "enginex-stems.svg"
    app.setWindowIcon(QIcon(str(icon_file)))

    if "--self-test" in sys.argv:
        required = ("drive_stems.py", "worker.py", "run-home-worker.sh", "run-home-worker-gui.sh", "enginex_stems_progress_worker.py", "engine_aac.py", "official.py")
        missing = [name for name in required if not (APP_DIR / name).is_file()]
        if not (APP_DIR / "icons" / "enginex-stems.svg").is_file():
            missing.append("icons/enginex-stems.svg")
        if not IS_APPLE_SILICON:
            print("SELF_TEST_FAILED: this build must run as native Apple Silicon arm64.", file=sys.stderr)
            return 1
        if missing:
            print("SELF_TEST_FAILED: missing worker resources: " + ", ".join(missing), file=sys.stderr)
            return 1
        window = MainWindow()
        window.close()
        print("SELF_TEST_OK: PySide6 window constructed and all worker resources found.")
        return 0

    # Let macOS supply the native window decorations and follow its system appearance.
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
