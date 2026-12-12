"""
PySide6 desktop window and path-based OS integration entry point.

Author: M J Doyle
"""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import os
import sys

from PySide6.QtCore import QSize, QThread, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QFileDialog,
    QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QSplitter, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from . import encoding, preferences
from .collection import ConversionError, parse_background, parse_size
from .desktop.instance import SingleInstance
from .desktop.preview import PreviewPlayer, RenderSettings
from .desktop.style import STYLESHEET
from .desktop.system import (
    app_icon, apply_dark_title_bar, reveal_in_file_manager, set_app_user_model_id,
)
from .desktop.widgets import DROP_HINT, DropList, JobRow, local_directory_paths
from .desktop.workers import (
    BackgroundRunner, ConversionWorker, JobOutcome, JobState, load_thumbnail_image,
)
from .service import (
    ConversionRequest, NestedMode, PlannedCollection, ProgressEvent,
    convert_request, desktop_ffmpeg, plan_collections, predict_outputs,
)


MAX_PREVIEWS = 10
THUMBNAIL_CACHE_LIMIT = 1000
STATUS_LABELS = {
    JobState.COMPLETE: "Complete", JobState.FAILED: "Failed", JobState.CANCELLED: "Cancelled",
}
MODE_NOTES = {
    NestedMode.DIRECT: "Use images directly inside each selected folder.",
    NestedMode.FLATTEN: "Combine images from all nested folders into one video.",
    NestedMode.SEPARATE: "Create one video for every folder that contains images.",
}


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _duration_text(frames: int, fps: float) -> str:
    """Playing time of a clip, e.g. "0.5 s", "12 s", "2:05" or "1:02:05"."""
    seconds = frames / fps
    if seconds < 10:
        return f"{seconds:.2f}".rstrip("0").rstrip(".") + " s"
    if seconds < 60:
        return f"{seconds:.1f}".rstrip("0").rstrip(".") + " s"
    whole = round(seconds)
    hours, remainder = divmod(whole, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


class MainWindow(QMainWindow):
    def __init__(self, initial_paths: list[str] | None = None) -> None:
        super().__init__()
        self.worker: ConversionWorker | None = None
        self.tray_icon: QSystemTrayIcon | None = None
        self.sources: list[Path] = []
        self.jobs: list[PlannedCollection] = []
        # Per-row results of the latest run, keyed by job index.
        self.outputs: dict[int, Path] = {}
        self._statuses: dict[int, str] = {}
        self._warnings: dict[int, tuple[str, ...]] = {}
        self._messages: dict[int, str] = {}
        # Per-row (predicted output, rename note), refreshed while idle.
        self._output_plan: list[tuple[Path, str]] = []
        self._scanning = False
        self._plan_generation = 0
        self._thumbnail_generation = 0
        self._pending_thumbnails: dict[tuple, list[QLabel]] = {}
        self._thumbnail_cache: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._planner = BackgroundRunner(max_threads=1)
        self._thumbnailer = BackgroundRunner(
            max_threads=min(4, max(1, QThread.idealThreadCount() - 1)))
        self._last_valid_size: str = "1920x1080"
        self._last_saved_prefs: preferences.DesktopPreferences | None = None
        self._last_error: str = ""
        self._close_when_done = False
        self._quit_when_done = False
        self._tray_notified = False
        # Folders forwarded by another launch while a queue was running.
        self._deferred_paths: list[str] = []
        self.setWindowTitle("IC2V")
        self.resize(1120, 880)
        self.setMinimumSize(900, 700)
        self.setAcceptDrops(True)
        self._build_ui()
        pref_errors: list[str] = []
        self._load_preferences(pref_errors.append)
        self._connect_signals()
        self._set_running(False)
        self._refresh_preview_settings()
        self.add_directories(initial_paths or [])
        if pref_errors:
            QTimer.singleShot(0, lambda: QMessageBox.warning(
                self, "Could not load saved settings", "\n".join(pref_errors)))
        self._setup_tray()
        apply_dark_title_bar(self)

    @property
    def scanning(self) -> bool:
        """True while the selected folders are being scanned in the background."""
        return self._scanning

    def dragEnterEvent(self, event) -> None:
        if self.worker is None and local_directory_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if self.worker is None and local_directory_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        if self.worker is not None:
            event.ignore()
            return
        paths = local_directory_paths(event.mimeData())
        if paths:
            self.add_directories(paths)
            event.acceptProposedAction()
        else:
            event.ignore()

    # ----- System tray -------------------------------------------------------

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray_icon = QSystemTrayIcon(self)
        icon = app_icon()
        if not icon.isNull():
            self.tray_icon.setIcon(icon)

        QApplication.instance().setQuitOnLastWindowClosed(False)

        self.tray_menu = QMenu()
        show_action = QAction("Show IC2V", self)
        show_action.triggered.connect(self._show_from_tray)
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self._quit_app)

        self.tray_menu.addAction(show_action)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction(quit_action)

        self.tray_icon.setContextMenu(self.tray_menu)
        self.tray_icon.activated.connect(self._tray_activated)
        self.tray_icon.messageClicked.connect(self._show_from_tray)
        self.tray_icon.show()

    def _show_from_tray(self) -> None:
        # Restore from minimised without un-maximising a maximised window.
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def _tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._show_from_tray()

    def _hide_tray_icon(self) -> None:
        if self.tray_icon is not None:
            self.tray_icon.hide()

    def _quit_app(self) -> None:
        if self.worker and self.worker.isRunning():
            answer = QMessageBox.question(
                self, "Cancel conversions?", "Quitting IC2V will cancel the current queue.",
                QMessageBox.StandardButton.Close | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Close:
                self._quit_when_done = True
                self.status.setText("Cancelling the queue before quitting…")
                self.worker.cancel_all()
        else:
            self._hide_tray_icon()
            QApplication.instance().quit()

    # ----- Layout ------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("appRoot")
        outer = QVBoxLayout(root)
        outer.setContentsMargins(30, 22, 30, 24)
        outer.setSpacing(14)

        splitter = QSplitter()
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._build_source_panel())
        splitter.addWidget(self._build_settings_panel())
        splitter.setSizes([610, 450])
        outer.addWidget(splitter, 1)
        outer.addWidget(self._build_footer())

        self.setCentralWidget(root)
        self.setStyleSheet(STYLESHEET)

    def _build_source_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("sourcePanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        heading = QHBoxLayout()
        title = QLabel("Frame folders")
        title.setObjectName("sourceTitle")
        self.job_summary = QLabel("Σ  0 outputs")
        self.job_summary.setObjectName("jobSummary")
        heading.addWidget(title)
        heading.addStretch()
        heading.addWidget(self.job_summary)
        layout.addLayout(heading)
        self.queue = DropList()
        self.queue.setObjectName("queue")
        self.queue.setToolTip("Drop folders here or add them with the button below.")
        layout.addWidget(self.queue, 1)
        buttons = QHBoxLayout()
        self.add_button = QPushButton("＋  Add folder")
        self.add_button.setObjectName("sourceButton")
        self.remove_button = QPushButton("Remove source")
        self.remove_button.setObjectName("sourceButton")
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.remove_button)
        buttons.addStretch()
        layout.addLayout(buttons)
        return panel

    def _build_settings_panel(self) -> QScrollArea:
        panel = QFrame()
        panel.setObjectName("settingsPanel")
        panel.setMinimumWidth(430)
        panel.setMinimumHeight(450)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        title = QLabel("Nested folders")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        self.nested_mode = QComboBox()
        self.nested_mode.setAccessibleName("Nested folder handling")
        self.nested_mode.addItem("First level only", NestedMode.DIRECT.value)
        self.nested_mode.addItem("Combine all nested folders", NestedMode.FLATTEN.value)
        self.nested_mode.addItem("One video per folder", NestedMode.SEPARATE.value)
        layout.addWidget(self.nested_mode)
        self.mode_note = QLabel()
        self.mode_note.setObjectName("modeNote")
        self.mode_note.setWordWrap(True)
        layout.addWidget(self.mode_note)
        output_title = QLabel("Video settings")
        output_title.setObjectName("sectionTitle")
        layout.addWidget(output_title)
        layout.addLayout(self._build_settings_form())
        self.destination_hint = QLabel()
        self.destination_hint.setWordWrap(True)
        self.destination_hint.setObjectName("destinationHint")
        layout.addWidget(self.destination_hint)
        layout.addSpacing(4)
        self.preview = PreviewPlayer()
        layout.addWidget(self.preview, 1)
        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setMinimumWidth(430)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(panel)
        return scroll

    def _build_settings_form(self) -> QFormLayout:
        form = QFormLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(6)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.format = QComboBox()
        self.format.addItems(["mp4", "mov", "webm", "gif"])
        form.addRow("Format", self.format)
        self.fps = QComboBox()
        self.fps.setEditable(True)
        self.fps.addItems(["6", "12", "24", "30"])
        form.addRow("Frame rate (fps)", self.fps)
        self.auto_size = QCheckBox("Fit the largest frame")
        form.addRow("Canvas", self.auto_size)
        self.size_input = QLineEdit("1920x1080")
        self.size_input.setPlaceholderText("WIDTHxHEIGHT")
        form.addRow("Raster size", self.size_input)
        self.image_fit = QComboBox()
        self.image_fit.addItem("Expand/shrink to fit canvas", "contain")
        self.image_fit.addItem("Shrink to fit canvas", "shrink")
        self.image_fit.addItem("Preserve image size", "preserve")
        form.addRow("Image scaling", self.image_fit)
        color_row = QHBoxLayout()
        color_row.setSpacing(8)
        self.color_swatch = QLabel()
        self.color_swatch.setObjectName("colorSwatch")
        self.background = QLineEdit("black")
        self.background.setPlaceholderText("black or #ffffff")
        self.color_button = QPushButton("Choose")
        color_row.addWidget(self.color_swatch)
        color_row.addWidget(self.background, 1)
        color_row.addWidget(self.color_button)
        form.addRow("Background", color_row)
        output_row = QHBoxLayout()
        output_row.setSpacing(8)
        self.output_dir = QLineEdit()
        self.output_dir.setPlaceholderText("Beside each source folder")
        self.output_button = QPushButton("Browse")
        output_row.addWidget(self.output_dir, 1)
        output_row.addWidget(self.output_button)
        form.addRow("Save to", output_row)
        return form

    def _build_footer(self) -> QFrame:
        footer = QFrame()
        footer.setObjectName("footer")
        layout = QVBoxLayout(footer)
        layout.setContentsMargins(16, 11, 16, 11)
        layout.setSpacing(7)
        row = QHBoxLayout()
        copy = QVBoxLayout()
        copy.setSpacing(1)
        self.status = QLabel("Add a folder containing image files.")
        self.status.setObjectName("status")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status_detail = QLabel("")
        self.status_detail.setObjectName("statusDetail")
        self.status_detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        copy.addWidget(self.status)
        copy.addWidget(self.status_detail)
        self.reveal_button = QPushButton("Open output")
        self.reveal_button.setToolTip("Open the selected output file with the default application.")
        self.reveal_button.setEnabled(False)
        self.reveal_folder_button = QPushButton("Show in folder")
        self.reveal_folder_button.setToolTip("Reveal the selected output file in the file manager.")
        self.reveal_folder_button.setEnabled(False)
        row.addLayout(copy, 1)
        row.addWidget(self.reveal_button)
        row.addWidget(self.reveal_folder_button)
        layout.addLayout(row)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        layout.addWidget(self.progress_bar)
        actions = QHBoxLayout()
        self.cancel_current_button = QPushButton("Cancel current")
        self.cancel_all_button = QPushButton("Abort queue")
        self.convert_button = QPushButton("Convert")
        self.convert_button.setObjectName("primary")
        actions.addWidget(self.cancel_current_button)
        actions.addWidget(self.cancel_all_button)
        actions.addStretch()
        actions.addWidget(self.convert_button)
        layout.addLayout(actions)
        return footer

    def _connect_signals(self) -> None:
        """Wire signals once every widget exists, so no slot runs against a half-built window."""
        self.queue.directories_dropped.connect(self.add_directories)
        self.queue.remove_requested.connect(self._remove_selected)
        self.queue.currentRowChanged.connect(self._update_selection_buttons)
        self.queue.itemSelectionChanged.connect(self._item_selection_changed)
        self.add_button.clicked.connect(self._choose_folders)
        self.remove_button.clicked.connect(self._remove_selected)
        self.nested_mode.currentIndexChanged.connect(self._mode_changed)
        self.format.currentTextChanged.connect(self._output_settings_changed)
        self.output_dir.textChanged.connect(self._output_settings_changed)
        self.fps.currentTextChanged.connect(self._fps_changed)
        self.auto_size.toggled.connect(
            lambda checked: self.size_input.setEnabled(not checked))
        self.background.textChanged.connect(self._update_swatch)
        self.color_button.clicked.connect(self._choose_color)
        self.output_button.clicked.connect(self._choose_output)
        self.reveal_button.clicked.connect(self._reveal_output)
        self.reveal_folder_button.clicked.connect(self._reveal_folder)
        self.cancel_current_button.clicked.connect(self._cancel_current)
        self.cancel_all_button.clicked.connect(self._cancel_all)
        self.convert_button.clicked.connect(self._start)
        for signal in (
            self.format.currentTextChanged, self.fps.currentTextChanged,
            self.auto_size.toggled, self.size_input.textChanged,
            self.background.textChanged, self.image_fit.currentIndexChanged,
        ):
            signal.connect(self._refresh_preview_settings)
        self._planner.finished.connect(self._plan_ready)
        self._thumbnailer.finished.connect(self._thumbnail_ready)
        for signal in (
            self.format.currentTextChanged, self.fps.currentTextChanged,
            self.auto_size.toggled, self.size_input.textChanged,
            self.background.textChanged, self.nested_mode.currentIndexChanged,
            self.image_fit.currentIndexChanged,
        ):
            signal.connect(self._save_preferences)

    def _set_status_detail(self, text: str) -> None:
        single_line = " ".join(text.splitlines()).strip()
        self.status_detail.setText(single_line)
        self.status_detail.setToolTip(text if text else "")

    # ----- Preferences -------------------------------------------------------

    def _load_preferences(self, report) -> None:
        saved = preferences.read_desktop(report)
        self._last_valid_size = saved.size
        self._last_saved_prefs = saved
        self.format.setCurrentText(saved.format)
        self.fps.setCurrentText(f"{saved.fps:g}")
        self.auto_size.setChecked(saved.automatic_size)
        self.size_input.setText(saved.size)
        self.size_input.setEnabled(not saved.automatic_size)
        self.background.setText(saved.background)
        mode_index = self.nested_mode.findData(saved.nested_mode)
        self.nested_mode.setCurrentIndex(max(mode_index, 0))
        fit_index = self.image_fit.findData(saved.image_fit)
        self.image_fit.setCurrentIndex(max(fit_index, 0))
        self._update_mode_note()
        self._update_swatch(saved.background)

    def _build_valid_preferences(self) -> preferences.DesktopPreferences | None:
        try:
            fps = preferences.validate_fps(self.fps.currentText().strip())
        except ValueError:
            return None

        size_text = self.size_input.text().strip()
        try:
            parse_size(size_text)
            self._last_valid_size = size_text
        except ValueError:
            if self.auto_size.isChecked():
                size_text = self._last_valid_size
            else:
                return None

        bg_text = self.background.text().strip()
        try:
            parse_background(bg_text)
        except ValueError:
            return None

        return preferences.DesktopPreferences(
            format=self.format.currentText(),
            fps=fps,
            automatic_size=self.auto_size.isChecked(),
            size=size_text,
            background=bg_text,
            nested_mode=self._current_mode().value,
            image_fit=self.image_fit.currentData(),
        )

    def _save_preferences(self, *args) -> None:
        saved = self._build_valid_preferences()
        if saved is None or saved == self._last_saved_prefs:
            return
        warnings: list[str] = []
        preferences.save_desktop(saved, warnings.append)
        if not warnings:
            self._last_saved_prefs = saved

    def _current_fps(self) -> float | None:
        try:
            return preferences.validate_fps(self.fps.currentText().strip())
        except ValueError:
            return None

    def _fps_changed(self, _text: str) -> None:
        """Refresh each row's playing time; finished results stay as they are."""
        for index, _item, _row in self._rows():
            self._update_row(index)

    def _current_mode(self) -> NestedMode:
        value = self.nested_mode.currentData()
        return NestedMode(value) if value is not None else NestedMode.DIRECT

    # ----- Sources and planning ----------------------------------------------

    def add_directories(self, paths: list[str]) -> None:
        if self.worker is not None:
            return
        errors: list[str] = []
        existing = {os.path.normcase(str(path)) for path in self.sources}
        for raw in paths:
            path = Path(raw).resolve()
            key = os.path.normcase(str(path))
            if not path.is_dir():
                errors.append(f"Not a folder: {path}")
            elif key not in existing:
                self.sources.append(path)
                existing.add(key)
        self._rebuild_jobs()
        if errors:
            QTimer.singleShot(0, lambda: QMessageBox.warning(
                self, "Some folders were not added", "\n".join(errors)))

    def _choose_folders(self) -> None:
        if self.worker is not None:
            return
        dialog = QFileDialog(self, "Add frame folders")
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setOption(QFileDialog.Option.ShowDirsOnly, True)
        if dialog.exec():
            self.add_directories(dialog.selectedFiles())

    def _remove_selected(self) -> None:
        if self.worker is not None:
            return
        selected_roots = {
            self.jobs[self.queue.row(item)].source_root for item in self.queue.selectedItems()
        }
        if not selected_roots:
            return
        self.sources = [source for source in self.sources if source not in selected_roots]
        self._rebuild_jobs()

    def _mode_changed(self, _index: int) -> None:
        self._update_mode_note()
        if self.worker is None:
            self._rebuild_jobs()

    def _apply_suggested_mode(self, value: str) -> None:
        if self.worker is None:
            self.nested_mode.setCurrentIndex(self.nested_mode.findData(value))

    def _update_mode_note(self) -> None:
        self.mode_note.setText(MODE_NOTES[self._current_mode()])

    def _output_settings_changed(self, _value: str) -> None:
        if self.worker is None:
            self._refresh_job_labels()

    def _clear_results(self) -> None:
        self.outputs.clear()
        self._statuses.clear()
        self._warnings.clear()
        self._messages.clear()
        self._last_error = ""

    def _rebuild_jobs(self) -> None:
        """Re-plan the queue from the selected folders, scanning them off the GUI thread."""
        self._plan_generation += 1
        self._clear_results()
        if not self.sources:
            self._scanning = False
            self.jobs = []
            self._render_jobs()
            return
        self._scanning = True
        self.queue.set_placeholder("Scanning folders…")
        self.job_summary.setText("Σ  …")
        self._update_ready_state()
        self._planner.submit(self._plan_generation, plan_collections,
                             list(self.sources), self._current_mode())

    def _plan_ready(self, generation: int, jobs, error) -> None:
        if generation != self._plan_generation:
            return  # Superseded by a newer scan.
        self._scanning = False
        self.queue.set_placeholder(DROP_HINT)
        if error is not None:
            QMessageBox.warning(self, "Could not inspect folders", str(error))
            jobs = []
        self.jobs = list(jobs)
        self._render_jobs()

    def _valid_count(self) -> int:
        return sum(1 for job in self.jobs if job.frame_count)

    # ----- Output names ------------------------------------------------------

    def _output_root(self) -> Path | None:
        text = self.output_dir.text().strip()
        return Path(text).resolve() if text else None

    def _job_output(self, job: PlannedCollection, fmt: str,
                    output_root: Path | None) -> Path:
        if output_root is not None:
            return output_root / f"{job.output_stem}.{fmt}"
        return job.input_dir.parent / f"{job.input_dir.name}.{fmt}"

    def _refresh_output_plan(self) -> None:
        """Predict each output's final name, including numbered names that avoid clashes."""
        fmt = self.format.currentText()
        root = self._output_root()
        requested = [self._job_output(job, fmt, root) for job in self.jobs]
        valid = [path for path, job in zip(requested, self.jobs) if job.frame_count]
        predicted = iter(predict_outputs(valid))
        plan: list[tuple[Path, str]] = []
        for path, job in zip(requested, self.jobs):
            if not job.frame_count:
                plan.append((path, ""))
                continue
            final = next(predicted)
            if final == path:
                plan.append((final, ""))
            elif path.exists():
                plan.append((final, f"{path.name} exists"))
            else:
                plan.append((final, f"{path.name} is used by another output"))
        self._output_plan = plan

    # ----- Queue rows --------------------------------------------------------

    def _rows(self):
        for index in range(min(self.queue.count(), len(self.jobs))):
            item = self.queue.item(index)
            row = self.queue.itemWidget(item)
            # Rows have no widget while the list is being cleared or rebuilt.
            if row is not None:
                yield index, item, row

    def _row_text(self, index: int) -> tuple[str, str]:
        """Return the row's text and its style state ("normal", "empty", or "warning")."""
        job = self.jobs[index]
        planned, note = self._output_plan[index]
        output = self.outputs.get(index)
        warnings = self._warnings.get(index, ())
        status = self._statuses.get(index)
        state = "normal"
        if job.frame_count:
            count_text = _plural(job.frame_count, "image frame")
            fps = self._current_fps()
            if fps is not None:
                count_text += f" · {_duration_text(job.frame_count, fps)}"
            detail = f"{status}    {count_text}" if status else count_text
        else:
            detail = "No image frames found"
            state = "empty"
        line = f"{detail}    →  {(output or planned).name}"
        if output is None and note:
            line += f"  ({note})"
            state = "warning"
        if warnings:
            line += f"    ⚠ {_plural(len(warnings), 'warning')}"
            state = "warning"
        return f"{index + 1:02d}   {job.label}\n{line}", state

    def _row_tooltip(self, index: int) -> str:
        lines = [str(self.jobs[index].input_dir)]
        planned, note = self._output_plan[index]
        if index in self.outputs:
            lines.append(f"Saved: {self.outputs[index]}")
        elif note:
            lines.append(f"Will be saved as {planned.name} because {note}.")
        lines += [f"Warning: {warning}" for warning in self._warnings.get(index, ())]
        if index in self._messages:
            lines.append(self._messages[index])
        return "\n".join(lines)

    def _update_row(self, index: int) -> None:
        item = self.queue.item(index)
        row = self.queue.itemWidget(item) if item is not None else None
        if row is None:
            return
        text, state = self._row_text(index)
        row.set_text(text, state)
        item.setToolTip(self._row_tooltip(index))

    def _refresh_job_labels(self) -> None:
        """Update queue output names in-place without reloading thumbnails."""
        self._clear_results()
        self._refresh_output_plan()
        for index, _item, _row in self._rows():
            self._update_row(index)
        self._refresh_destinations()
        self._update_ready_state()
        self._update_selection_buttons()

    def _render_jobs(self) -> None:
        self.queue.clear()
        self._thumbnail_generation += 1
        self._thumbnailer.clear()
        self._pending_thumbnails = {}
        self._refresh_output_plan()
        for index, job in enumerate(self.jobs):
            item = QListWidgetItem()
            row = JobRow(job, MAX_PREVIEWS)
            row.mode_suggested.connect(self._apply_suggested_mode)
            for label, path in zip(row.thumbnails, job.paths):
                self._request_thumbnail(label, path)
            self.queue.addItem(item)
            self.queue.setItemWidget(item, row)
            self._update_row(index)  # Fill in the text first so the height accounts for it.
            row_height = max(row.sizeHint().height() + 14, 118 if job.frame_count else 56)
            item.setSizeHint(QSize(0, row_height))
        self.job_summary.setText(f"Σ  {_plural(self._valid_count(), 'output')}")
        self._refresh_destinations()
        self._update_ready_state()
        self._update_selection_buttons()
        self._update_selected_rows()
        self._refresh_preview_job()

    # ----- Thumbnails --------------------------------------------------------

    def _request_thumbnail(self, label: QLabel, path: Path) -> None:
        try:
            stat = path.stat()
        except OSError:
            label.hide()
            return
        key = (path, stat.st_mtime_ns, stat.st_size)
        cached = self._thumbnail_cache.get(key)
        if cached is not None:
            self._thumbnail_cache.move_to_end(key)
            JobRow.show_thumbnail(label, cached)
            return
        waiting = self._pending_thumbnails.setdefault(key, [])
        waiting.append(label)
        if len(waiting) == 1:
            self._thumbnailer.submit((self._thumbnail_generation, key),
                                     load_thumbnail_image, path)

    def _thumbnail_ready(self, tag, image: QImage | None, error) -> None:
        generation, key = tag
        if error is None and image is not None and not image.isNull():
            pixmap = QPixmap.fromImage(image)
        else:
            pixmap = QPixmap()
        self._thumbnail_cache[key] = pixmap
        self._thumbnail_cache.move_to_end(key)
        while len(self._thumbnail_cache) > THUMBNAIL_CACHE_LIMIT:
            self._thumbnail_cache.popitem(last=False)
        if generation != self._thumbnail_generation:
            return  # The rows that asked for it have been rebuilt.
        for label in self._pending_thumbnails.pop(key, []):
            JobRow.show_thumbnail(label, pixmap)

    # ----- Settings ----------------------------------------------------------

    def _choose_color(self) -> None:
        initial = QColor(self.background.text())
        color = QColorDialog.getColor(initial if initial.isValid() else QColor("black"), self)
        if color.isValid():
            self.background.setText(color.name())

    def _update_swatch(self, value: str) -> None:
        try:
            r, g, b = parse_background(value.strip())
            shown = f"#{r:02x}{g:02x}{b:02x}"
            self.color_swatch.setStyleSheet(
                f"background: {shown}; border: 1px solid #f5f7fa; border-radius: 0;"
            )
            self.color_swatch.setToolTip(f"Background color: {shown}")
        except ValueError:
            self.color_swatch.setStyleSheet(
                "background: #080A0D; border: 1px dashed #d8a65b; border-radius: 0;"
            )
            self.color_swatch.setToolTip("Invalid background color (use a color name or #rrggbb).")

    def _choose_output(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "Choose output folder")
        if selected:
            self.output_dir.setText(selected)

    def _settings(self) -> tuple[float, tuple[int, int] | None, tuple[int, int, int], str]:
        fps = preferences.validate_fps(self.fps.currentText())
        size = None if self.auto_size.isChecked() else parse_size(self.size_input.text().strip())
        background = parse_background(self.background.text().strip())
        image_fit = self.image_fit.currentData()
        return fps, size, background, image_fit

    def _requests(self) -> list[ConversionRequest]:
        fps, size, background, image_fit = self._settings()
        output_root = self._output_root()
        if output_root is not None and not output_root.is_dir():
            raise ValueError("The selected output folder does not exist.")
        fmt = self.format.currentText()
        return [
            ConversionRequest(
                job.input_dir, self._job_output(job, fmt, output_root), fmt, fps,
                size, background, image_fit, paths=job.paths,
            )
            for job in self.jobs if job.frame_count
        ]

    # ----- Conversion --------------------------------------------------------

    def _start(self) -> None:
        if self.worker is not None or self._scanning:
            return
        try:
            requests = self._requests()
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Check video settings", str(exc))
            return
        if not requests:
            return
        warnings: list[str] = []
        saved = self._build_valid_preferences()
        if saved is not None:
            preferences.save_desktop(saved, warnings.append)
            if not warnings:
                self._last_saved_prefs = saved
        self._clear_results()
        # Files may have appeared since the plan was shown; name outputs from the disk as it is now.
        self._refresh_output_plan()
        job_indices = [index for index, job in enumerate(self.jobs) if job.frame_count]
        for index in job_indices:
            self._statuses[index] = "Queued"
        for index, _item, _row in self._rows():
            self._update_row(index)
        self._update_reveal_buttons()
        self.worker = ConversionWorker(requests, job_indices)
        self.worker.job_started.connect(self._job_started)
        self.worker.progress.connect(self._job_progress)
        self.worker.job_finished.connect(self._job_finished)
        self.worker.finished.connect(self._queue_finished)
        self._set_running(True)
        self.status.setText("Starting conversion…")
        self._set_status_detail(warnings[-1] if warnings else "")
        self.worker.start()

    def _job_started(self, index: int) -> None:
        self.queue.setCurrentRow(index)
        self._statuses[index] = "Encoding"
        self._update_row(index)
        self.status.setText(f"Creating {self._output_plan[index][0].name}")
        self._set_status_detail("")
        self.progress_bar.setRange(0, 0)

    def _job_progress(self, index: int, event: ProgressEvent) -> None:
        self._set_status_detail(event.message)
        if event.total:
            self.progress_bar.setRange(0, event.total)
            self.progress_bar.setValue(event.completed or 0)
        else:
            self.progress_bar.setRange(0, 0)

    def _job_finished(self, index: int, outcome: JobOutcome) -> None:
        self._statuses[index] = STATUS_LABELS[outcome.state]
        if outcome.state is JobState.COMPLETE:
            self.outputs[index] = outcome.output
            self._warnings[index] = outcome.warnings
            detail = f"Saved {outcome.output.name}"
            if outcome.warnings:
                detail += f" with {_plural(len(outcome.warnings), 'warning')}: " + " ".join(
                    outcome.warnings)
            self._set_status_detail(detail)
        else:
            self._messages[index] = outcome.message
            if outcome.state is JobState.FAILED:
                self._last_error = outcome.message
                self.status.setText("One output could not be created")
                self._set_status_detail(outcome.message)
        self._update_row(index)
        self._update_reveal_buttons()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100 if outcome.state is JobState.COMPLETE else 0)

    def _queue_finished(self) -> None:
        worker, self.worker = self.worker, None
        if worker is not None:
            worker.deleteLater()
        self._set_running(False, update_status=False)
        complete = len(self.outputs)
        requested = self._valid_count()
        self.status.setText(f"Created {complete} of {_plural(requested, 'output')}.")
        if complete > 0:
            notes = []
            if self._last_error:
                notes.append(f"Some outputs failed ({self._last_error}).")
            warned = sum(1 for index in self.outputs if self._warnings.get(index))
            if warned:
                notes.append(f"{_plural(warned, 'output')} finished with warnings; "
                             "hover a row to read them.")
            notes.append("Select a completed item to open it or show its folder.")
            self._set_status_detail(" ".join(notes))
        elif self._last_error:
            self._set_status_detail(self._last_error)
        else:
            self._set_status_detail("Conversion cancelled.")
        self._update_selection_buttons()
        if self._quit_when_done:
            self._hide_tray_icon()
            QTimer.singleShot(0, QApplication.instance().quit)
            return
        if self._close_when_done:
            QTimer.singleShot(0, self.close)
            return
        self._notify_queue_finished(complete, requested)
        if self._deferred_paths:
            paths, self._deferred_paths = self._deferred_paths, []
            self.add_directories(paths)

    def _notify_queue_finished(self, complete: int, requested: int) -> None:
        """Tell the user a queue finished when the window is out of sight."""
        if self.tray_icon is None or not self.tray_icon.isVisible():
            return
        if self.isVisible() and not self.isMinimized():
            return
        if complete == requested:
            title = "Conversion complete"
            icon = QSystemTrayIcon.MessageIcon.Information
            if complete == 1:
                message = f"Created {next(iter(self.outputs.values())).name}."
            else:
                message = f"Created {_plural(complete, 'output')}."
        elif complete:
            title = "Conversion finished with errors"
            icon = QSystemTrayIcon.MessageIcon.Warning
            message = f"Created {complete} of {_plural(requested, 'output')}."
        elif self._last_error:
            title = "Conversion failed"
            icon = QSystemTrayIcon.MessageIcon.Critical
            message = self._last_error
        else:
            title, icon, message = (
                "Conversion cancelled", QSystemTrayIcon.MessageIcon.Information,
                "No outputs were created.")
        self.tray_icon.showMessage(title, message, icon, 5000)

    def _set_running(self, running: bool, *, update_status: bool = True) -> None:
        for widget in (
            self.add_button, self.remove_button, self.format, self.fps, self.auto_size,
            self.size_input, self.background, self.color_button, self.image_fit,
            self.output_dir, self.output_button, self.nested_mode, self.convert_button,
        ):
            widget.setEnabled(not running)
        if not running:
            self.size_input.setEnabled(not self.auto_size.isChecked())
        for _index, _item, row in self._rows():
            row.set_actions_enabled(not running)
        self.queue.setAcceptDrops(not running)
        self.preview.set_suspended(running)
        if not running:
            self._refresh_preview_job()
        self.cancel_current_button.setVisible(running)
        self.cancel_all_button.setVisible(running)
        self._update_ready_state(update_status=update_status)
        self._update_selection_buttons()

    def _update_ready_state(self, *, update_status: bool = True) -> None:
        if self.worker is not None:
            return
        valid = self._valid_count()
        self.convert_button.setEnabled(valid > 0 and not self._scanning)
        noun = "GIF" if self.format.currentText() == "gif" else "video"
        self.convert_button.setText(
            f"Create {noun}" if valid == 1 else f"Create {valid} {noun}s"
        )
        if not update_status:
            return
        detail = ""
        if self._scanning:
            status = "Scanning folders…"
        elif valid:
            status = f"{_plural(valid, 'output')} ready to create."
        elif any(job.nested_collections for job in self.jobs):
            status = "No images directly inside the selected folders."
            detail = "Their subfolders contain images: choose how to use them in the queue."
        elif self.sources:
            status = "No image files found with this nested-folder setting."
        else:
            status = "Add a folder containing image files."
        self.status.setText(status)
        self._set_status_detail(detail)

    # ----- Selection and reveal ----------------------------------------------

    def _selected_output(self) -> Path | None:
        selected = self.queue.selectedItems()
        if not selected:
            return None
        current = self.queue.currentItem()
        if current is not None and current in selected:
            output = self.outputs.get(self.queue.row(current))
            if output is not None:
                return output
        for item in selected:
            output = self.outputs.get(self.queue.row(item))
            if output is not None:
                return output
        return None

    def _update_reveal_buttons(self) -> None:
        has_output = self._selected_output() is not None
        self.reveal_button.setEnabled(has_output)
        self.reveal_folder_button.setEnabled(has_output)

    def _update_selection_buttons(self, *_args) -> None:
        self.remove_button.setEnabled(self.worker is None and bool(self.queue.selectedItems()))
        self._update_reveal_buttons()

    def _item_selection_changed(self) -> None:
        self._update_selection_buttons()
        self._update_selected_rows()
        self._refresh_preview_job()

    # ----- Preview -----------------------------------------------------------

    def _refresh_preview_job(self) -> None:
        """Preview the current row, or the first row with frames when none is selected."""
        if self.worker is not None:
            return  # Rows are selected as they encode; keep the preview still meanwhile.
        current = self.queue.currentItem()
        index = self.queue.row(current) if current is not None and current.isSelected() else -1
        if not 0 <= index < len(self.jobs):
            index = next((i for i, job in enumerate(self.jobs) if job.frame_count), -1)
        if index < 0:
            self.preview.set_collection("", ())
        else:
            job = self.jobs[index]
            self.preview.set_collection(job.label, job.paths)

    def _refresh_preview_settings(self, *_args) -> None:
        self.preview.set_fps(self._current_fps())
        size = None
        if not self.auto_size.isChecked():
            for text in (self.size_input.text().strip(), self._last_valid_size):
                try:
                    size = parse_size(text)
                    break
                except ValueError:
                    continue
        try:
            background = parse_background(self.background.text().strip())
        except ValueError:
            background = self.preview.view.settings.background
        self.preview.set_render(RenderSettings(
            size=size, background=background, image_fit=self.image_fit.currentData(),
            video=self.format.currentText() != "gif",
        ))

    def _update_selected_rows(self) -> None:
        for _index, item, row in self._rows():
            row.set_selected(item.isSelected())

    def _refresh_destinations(self) -> None:
        valid = self._valid_count()
        if self.output_dir.text().strip():
            if valid > 1:
                text = f"All {valid} outputs will be saved in the selected folder."
            elif valid == 1:
                text = "The output will be saved in the selected folder."
            else:
                text = "Outputs will be saved in the selected folder."
        elif self._current_mode() == NestedMode.SEPARATE:
            text = "Each output will be saved beside the folder that contains its image frames."
        else:
            text = "Each output will be saved beside its selected source folder."
        renamed = sum(1 for _path, note in self._output_plan if note)
        if renamed:
            text += (f"\n{_plural(renamed, 'output')} will get a numbered name "
                     "to avoid replacing another file.")
        self.destination_hint.setText(text)

    def _reveal_output(self) -> None:
        output = self._selected_output()
        if output is None:
            return
        if not output.exists():
            QMessageBox.warning(
                self, "Output not found", f"The output file no longer exists:\n{output}"
            )
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(output))):
            QMessageBox.warning(
                self, "Could not open output",
                f"No default application could open:\n{output}",
            )

    def _reveal_folder(self) -> None:
        output = self._selected_output()
        if output is None:
            return
        if not output.exists():
            QMessageBox.warning(
                self, "Output not found", f"The output file no longer exists:\n{output}"
            )
            return
        try:
            if not reveal_in_file_manager(output):
                QMessageBox.warning(
                    self, "Could not show folder",
                    f"Could not open the folder for:\n{output}",
                )
        except OSError as exc:
            QMessageBox.warning(self, "Could not show folder", str(exc))

    def shutdown_background_work(self) -> None:
        """Finish folder scans, thumbnails, and preview decoding before the app quits."""
        self.preview.shutdown()
        self._planner.shutdown()
        self._thumbnailer.shutdown()

    # ----- Launches forwarded from another process ---------------------------

    def receive_launch(self, paths: list[str], show: bool = True) -> None:
        """Handle folders from a later launch (Send to, Start menu) of IC2V."""
        if show:
            self._show_from_tray()
        if not paths:
            return
        if self.worker is not None:
            self._deferred_paths.extend(paths)
            self._set_status_detail(
                f"{_plural(len(self._deferred_paths), 'folder')} will be added when "
                "the current queue finishes.")
            return
        self.add_directories(paths)

    def _cancel_current(self) -> None:
        if self.worker:
            self.worker.cancel_current()
            self.status.setText("Cancelling current output…")

    def _cancel_all(self) -> None:
        if self.worker:
            self.worker.cancel_all()
            self.status.setText("Cancelling the queue…")

    def closeEvent(self, event) -> None:
        if self._quit_when_done:
            event.accept()
            return

        if self.tray_icon is not None and self.tray_icon.isVisible():
            self.hide()
            if not self._tray_notified:
                self._tray_notified = True
                self.tray_icon.showMessage(
                    "IC2V",
                    "IC2V is still running in the system tray. Right-click the tray icon to quit.",
                    QSystemTrayIcon.MessageIcon.Information,
                    3000,
                )
            event.ignore()
            return

        if self.worker and self.worker.isRunning():
            answer = QMessageBox.question(
                self, "Cancel conversions?", "Closing IC2V will cancel the current queue.",
                QMessageBox.StandardButton.Close | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Close:
                self._close_when_done = True
                self.worker.cancel_all()
            event.ignore()
            return
        event.accept()


def main(paths: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if paths is None else paths)
    if arguments and arguments[0] == "--smoke-test":
        try:
            executable = desktop_ffmpeg()
            for fmt in encoding.ENCODERS:
                encoding.check_encoder(executable, fmt)
            if len(arguments) == 3:
                source, output = Path(arguments[1]), Path(arguments[2])
                convert_request(ConversionRequest(
                    source, output, output.suffix.lower().lstrip("."), 12,
                    ffmpeg=executable,
                ), verify_encoder=False)
            elif len(arguments) != 1:
                raise ValueError("Smoke test expects either no paths or INPUT OUTPUT.")
            return 0
        except (ConversionError, ValueError, OSError) as exc:
            print(f"IC2V smoke test failed: {exc}", file=sys.stderr)
            return 1
    app = QApplication([sys.argv[0], *arguments])
    app.setApplicationName("IC2V")
    app.setOrganizationName("IC2V")

    tray_mode = "--tray" in arguments
    arguments = [arg for arg in arguments if arg != "--tray"]

    # A later launch (Send to, Start menu) hands its folders to the running window.
    instance = SingleInstance()
    if instance.send_to_running(arguments, show=not tray_mode):
        return 0

    set_app_user_model_id()
    icon = app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    window = MainWindow(arguments)
    instance.paths_received.connect(window.receive_launch)
    app.aboutToQuit.connect(window.shutdown_background_work)
    instance.listen()
    has_tray = window.tray_icon is not None and window.tray_icon.isVisible()
    if not tray_mode or not has_tray:
        window.show()
    try:
        return app.exec()
    finally:
        instance.close()


if __name__ == "__main__":
    raise SystemExit(main())
