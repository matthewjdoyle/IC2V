"""
PySide6 desktop interface and path-based OS integration entry point.

Author: M J Doyle
"""

from __future__ import annotations

from pathlib import Path
import os
import platform
import subprocess
import sys
import threading

from PIL import Image, ImageOps
from PySide6.QtCore import QSize, QThread, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction, QColor, QDesktopServices, QFont, QIcon, QImage, QPainter, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QFileDialog,
    QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QSplitter, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from . import encoding, preferences
from .collection import (
    ConversionCancelled, ConversionError,
    parse_background, parse_size,
)
from .service import (
    CancellationToken, ConversionRequest, NestedMode, PlannedCollection,
    ProgressEvent, convert_request, desktop_ffmpeg, plan_collections,
)


def _local_directory_paths(mime_data) -> list[str]:
    """Extract local directory paths from drag/drop MIME data, or [] if invalid."""
    if mime_data is None or not mime_data.hasUrls():
        return []
    paths: list[str] = []
    for url in mime_data.urls():
        if not url.isLocalFile():
            return []
        local = url.toLocalFile()
        if not local or not Path(local).is_dir():
            return []
        paths.append(local)
    return paths


def _app_icon() -> QIcon:
    """Load the best available application icon for the current platform."""
    assets = Path(__file__).with_name("assets")
    if platform.system() == "Darwin":
        candidates = ("ic2v.icns", "ic2v.svg", "ic2v.ico")
    elif platform.system() == "Windows":
        candidates = ("ic2v.ico", "ic2v.svg", "ic2v.icns")
    else:
        candidates = ("ic2v.svg", "ic2v.ico", "ic2v.icns")
    for name in candidates:
        path = assets / name
        if path.is_file():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QIcon()


def _load_thumbnail_pixmap(path: Path, max_size: tuple[int, int] = (50, 50)) -> QPixmap:
    """Decode and scale an image thumbnail via Pillow (including HEIC/HEIF)."""
    try:
        with Image.open(path) as source:
            transposed = ImageOps.exif_transpose(source)
            transposed.thumbnail(max_size, Image.Resampling.LANCZOS)
            rgba = transposed.convert("RGBA")
            data = rgba.tobytes("raw", "RGBA")
            qimage = QImage(
                data, rgba.width, rgba.height, rgba.width * 4,
                QImage.Format.Format_RGBA8888,
            )
            return QPixmap.fromImage(qimage.copy())
    except Exception:
        return QPixmap()


def _reveal_windows(path: Path) -> bool:
    """Reveal and select a file in Windows Explorer via the Shell API."""
    import ctypes

    ole32 = ctypes.windll.ole32
    shell32 = ctypes.windll.shell32

    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = []
    ole32.CoUninitialize.restype = None

    shell32.ILCreateFromPathW.argtypes = [ctypes.c_wchar_p]
    shell32.ILCreateFromPathW.restype = ctypes.c_void_p
    shell32.SHOpenFolderAndSelectItems.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32,
    ]
    shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long
    shell32.ILFree.argtypes = [ctypes.c_void_p]
    shell32.ILFree.restype = None

    COINIT_APARTMENTTHREADED = 0x2
    hr_init = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
    initialized = hr_init in (0, 1)
    try:
        pidl = shell32.ILCreateFromPathW(os.path.normpath(str(path)))
        if not pidl:
            return False
        try:
            hr = shell32.SHOpenFolderAndSelectItems(pidl, 0, None, 0)
            return hr == 0
        finally:
            shell32.ILFree(pidl)
    finally:
        if initialized:
            ole32.CoUninitialize()


def _reveal_in_file_manager(output: Path) -> bool:
    """Reveal output in the OS file manager without blocking the GUI thread."""
    system = platform.system()
    if system == "Windows":
        try:
            if _reveal_windows(output):
                return True
        except Exception:
            pass
        normalized = os.path.normpath(str(output))
        subprocess.Popen(f'explorer /select,"{normalized}"')
        return True
    if system == "Darwin":
        subprocess.Popen(["open", "-R", str(output)])
        return True
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(output.parent)))


class ConversionWorker(QThread):
    job_started = Signal(int)
    progress = Signal(int, object)
    job_finished = Signal(int, str, str)

    def __init__(self, requests: list[ConversionRequest],
                 job_indices: list[int] | None = None) -> None:
        super().__init__()
        self.requests = requests
        self.job_indices = job_indices or list(range(len(requests)))
        self._lock = threading.Lock()
        self._token: CancellationToken | None = None
        self._stop_all = False

    def cancel_current(self) -> None:
        with self._lock:
            if self._token is not None:
                self._token.cancel()

    def cancel_all(self) -> None:
        with self._lock:
            self._stop_all = True
            if self._token is not None:
                self._token.cancel()

    def run(self) -> None:
        checked: set[tuple[str, str]] = set()
        for request_index, request in enumerate(self.requests):
            index = self.job_indices[request_index]
            with self._lock:
                if self._stop_all:
                    for pending in self.job_indices[request_index:]:
                        self.job_finished.emit(pending, "cancelled", "Not started")
                    break
                token = CancellationToken()
                self._token = token
            self.job_started.emit(index)
            try:
                executable = request.ffmpeg or desktop_ffmpeg()
                encoder_key = (executable, request.format)
                if encoder_key not in checked:
                    encoding.check_encoder(executable, request.format)
                    checked.add(encoder_key)
                effective = ConversionRequest(
                    input_dir=request.input_dir,
                    output=request.output,
                    format=request.format,
                    fps=request.fps,
                    size=request.size,
                    background=request.background,
                    image_fit=request.image_fit,
                    ffmpeg=executable,
                    paths=request.paths,
                )
                result = convert_request(
                    effective,
                    lambda event, job=index: self.progress.emit(job, event),
                    token,
                    verify_encoder=False,
                )
                details = "\n".join((*result.warnings, str(result.output)))
                self.job_finished.emit(index, "complete", details)
            except ConversionCancelled:
                self.job_finished.emit(index, "cancelled", "Conversion cancelled")
            except Exception as exc:
                self.job_finished.emit(index, "failed", str(exc))
            finally:
                with self._lock:
                    self._token = None


class DropList(QListWidget):
    directories_dropped = Signal(list)
    remove_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.setAccessibleName("Planned video jobs")

    def dragEnterEvent(self, event) -> None:
        if _local_directory_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if _local_directory_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        paths = _local_directory_paths(event.mimeData())
        if paths:
            self.directories_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            event.ignore()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.selectedItems():
            self.remove_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.count():
            return
        painter = QPainter(self.viewport())
        frame = self.viewport().rect().adjusted(56, 54, -56, -88)
        frame.setHeight(min(frame.height(), 116))
        frame.moveCenter(self.viewport().rect().center())
        painter.setPen(QPen(QColor("#77818c"), 1, Qt.PenStyle.DashLine))
        painter.drawRect(frame)
        painter.setPen(QColor("#f5f7fa"))
        font = painter.font()
        font.setPointSize(12)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.drawText(frame.adjusted(16, 12, -16, -12), Qt.AlignmentFlag.AlignCenter,
                         "Drop folders here")


class MainWindow(QMainWindow):
    def __init__(self, initial_paths: list[str] | None = None) -> None:
        super().__init__()
        self.worker: ConversionWorker | None = None
        self.sources: list[Path] = []
        self.jobs: list[PlannedCollection] = []
        self.outputs: dict[int, Path] = {}
        self._thumbnail_cache: dict[tuple[Path, int, int], QPixmap] = {}
        self._last_valid_size: str = "1920x1080"
        self._last_saved_prefs: preferences.DesktopPreferences | None = None
        self._last_error: str = ""
        self._close_when_done = False
        self._quit_when_done = False
        self._tray_notified = False
        self._pref_errors: list[str] = []
        self._startup_errors: list[str] = []
        self.setWindowTitle("IC2V")
        self.resize(1120, 800)
        self.setMinimumSize(900, 700)
        self.setAcceptDrops(True)
        self._build_ui()
        self._load_preferences()
        self._connect_preferences_signals()
        self.add_directories(initial_paths or [])
        if self._pref_errors:
            pref_errors, self._pref_errors = self._pref_errors, []
            QTimer.singleShot(0, lambda: QMessageBox.warning(
                self, "Could not load saved settings", "\n".join(pref_errors)))
        self._setup_tray()
        self._setup_title_bar()

    def dragEnterEvent(self, event) -> None:
        if self.worker is None and _local_directory_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if self.worker is None and _local_directory_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        if self.worker is not None:
            event.ignore()
            return
        paths = _local_directory_paths(event.mimeData())
        if paths:
            self.add_directories(paths)
            event.acceptProposedAction()
        else:
            event.ignore()

    def _setup_title_bar(self) -> None:
        if platform.system() == "Windows":
            try:
                import ctypes
                DWMWA_USE_IMMERSIVE_DARK_MODE = 20
                DWMWA_CAPTION_COLOR = 35

                set_window_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
                set_window_attribute.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
                set_window_attribute.restype = ctypes.c_int32

                hwnd = int(self.winId())

                dark_mode = ctypes.c_int(1)
                set_window_attribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode))

                # ABGR color: #090B0E -> R:09, G:0B, B:0E -> 0x000E0B09
                caption_color = ctypes.c_int(0x000E0B09)
                set_window_attribute(hwnd, DWMWA_CAPTION_COLOR, ctypes.byref(caption_color), ctypes.sizeof(caption_color))
            except Exception:
                pass

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray_icon = QSystemTrayIcon(self)
        icon = _app_icon()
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
        self.tray_icon.show()

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._show_from_tray()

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
            if hasattr(self, "tray_icon"):
                self.tray_icon.hide()
            QApplication.instance().quit()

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
        self._set_running(False)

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
        self.queue.directories_dropped.connect(self.add_directories)
        self.queue.remove_requested.connect(self._remove_selected)
        self.queue.currentRowChanged.connect(self._selection_changed)
        self.queue.itemSelectionChanged.connect(self._item_selection_changed)
        layout.addWidget(self.queue, 1)
        buttons = QHBoxLayout()
        self.add_button = QPushButton("＋  Add folder")
        self.add_button.setObjectName("sourceButton")
        self.add_button.clicked.connect(self._choose_folders)
        self.remove_button = QPushButton("Remove source")
        self.remove_button.setObjectName("sourceButton")
        self.remove_button.clicked.connect(self._remove_selected)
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
        self.nested_mode.currentIndexChanged.connect(self._mode_changed)
        layout.addWidget(self.nested_mode)
        self.mode_note = QLabel()
        self.mode_note.setObjectName("modeNote")
        self.mode_note.setWordWrap(True)
        layout.addWidget(self.mode_note)
        self._update_mode_note()
        output_title = QLabel("Video settings")
        output_title.setObjectName("sectionTitle")
        layout.addWidget(output_title)
        layout.addLayout(self._build_settings_form())
        self.destination_hint = QLabel("Outputs are saved beside their source folders.")
        self.destination_hint.setWordWrap(True)
        self.destination_hint.setObjectName("destinationHint")
        layout.addWidget(self.destination_hint)
        layout.addStretch()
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
        self.format.currentTextChanged.connect(self._format_changed)
        form.addRow("Format", self.format)
        self.fps = QComboBox()
        self.fps.setEditable(True)
        self.fps.addItems(["6", "12", "24", "30"])
        form.addRow("Frame rate (fps)", self.fps)
        self.auto_size = QCheckBox("Fit the largest frame")
        self.auto_size.toggled.connect(lambda checked: self.size_input.setEnabled(not checked))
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
        self.background.textChanged.connect(self._update_swatch)
        self.color_button = QPushButton("Choose")
        self.color_button.clicked.connect(self._choose_color)
        color_row.addWidget(self.color_swatch)
        color_row.addWidget(self.background, 1)
        color_row.addWidget(self.color_button)
        form.addRow("Background", color_row)
        output_row = QHBoxLayout()
        output_row.setSpacing(8)
        self.output_dir = QLineEdit()
        self.output_dir.setPlaceholderText("Beside each source folder")
        self.output_dir.textChanged.connect(self._output_changed)
        self.output_button = QPushButton("Browse")
        self.output_button.clicked.connect(self._choose_output)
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
        self.reveal_button.clicked.connect(self._reveal_output)
        self.reveal_button.setEnabled(False)
        self.reveal_folder_button = QPushButton("Show in folder")
        self.reveal_folder_button.setToolTip("Reveal the selected output file in the file manager.")
        self.reveal_folder_button.clicked.connect(self._reveal_folder)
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
        self.cancel_current_button.clicked.connect(self._cancel_current)
        self.cancel_all_button = QPushButton("Abort queue")
        self.cancel_all_button.clicked.connect(self._cancel_all)
        self.convert_button = QPushButton("Convert")
        self.convert_button.setObjectName("primary")
        self.convert_button.clicked.connect(self._start)
        actions.addWidget(self.cancel_current_button)
        actions.addWidget(self.cancel_all_button)
        actions.addStretch()
        actions.addWidget(self.convert_button)
        layout.addLayout(actions)
        return footer

    def _set_status_detail(self, text: str) -> None:
        single_line = " ".join(text.splitlines()).strip()
        self.status_detail.setText(single_line)
        self.status_detail.setToolTip(text if text else "")

    def _load_preferences(self) -> None:
        saved = preferences.read_desktop(self._pref_errors.append)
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

    def _connect_preferences_signals(self) -> None:
        self.format.currentTextChanged.connect(self._save_preferences)
        self.fps.currentTextChanged.connect(self._save_preferences)
        self.auto_size.toggled.connect(self._save_preferences)
        self.size_input.textChanged.connect(self._save_preferences)
        self.background.textChanged.connect(self._save_preferences)
        self.nested_mode.currentIndexChanged.connect(self._save_preferences)
        self.image_fit.currentIndexChanged.connect(self._save_preferences)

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

    def _current_mode(self) -> NestedMode:
        value = self.nested_mode.currentData()
        return NestedMode(value) if value is not None else NestedMode.DIRECT

    def add_directories(self, paths: list[str]) -> None:
        if self.worker is not None:
            return
        existing = {os.path.normcase(str(path)) for path in self.sources}
        for raw in paths:
            path = Path(raw).resolve()
            key = os.path.normcase(str(path))
            if not path.is_dir():
                self._startup_errors.append(f"Not a folder: {path}")
            elif key not in existing:
                self.sources.append(path)
                existing.add(key)
        self._rebuild_jobs()
        if self._startup_errors:
            errors, self._startup_errors = self._startup_errors, []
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
        if hasattr(self, "queue") and self.worker is None:
            self._rebuild_jobs()

    def _update_mode_note(self) -> None:
        notes = {
            NestedMode.DIRECT: "Use images directly inside each selected folder.",
            NestedMode.FLATTEN: "Combine images from all nested folders into one video.",
            NestedMode.SEPARATE: "Create one video for every folder that contains images.",
        }
        if hasattr(self, "mode_note"):
            self.mode_note.setText(notes[self._current_mode()])

    def _format_changed(self, _format: str) -> None:
        if hasattr(self, "queue") and self.worker is None:
            self._refresh_job_labels()

    def _output_changed(self, _value: str) -> None:
        if hasattr(self, "queue") and self.worker is None:
            self._refresh_job_labels()

    def _rebuild_jobs(self) -> None:
        try:
            self.jobs = plan_collections(self.sources, self._current_mode())
        except (ConversionError, OSError) as exc:
            QMessageBox.warning(self, "Could not inspect folders", str(exc))
            self.jobs = []
        self.outputs.clear()
        self._last_error = ""
        self._render_jobs()

    def _cached_thumbnail(self, path: Path) -> QPixmap:
        try:
            stat = path.stat()
            key = (path, stat.st_mtime_ns, stat.st_size)
        except OSError:
            return QPixmap()
        cached = self._thumbnail_cache.get(key)
        if cached is not None:
            return cached
        pixmap = _load_thumbnail_pixmap(path)
        self._thumbnail_cache[key] = pixmap
        return pixmap

    def _job_row_text(self, index: int, job: PlannedCollection, fmt: str,
                      status: str | None = None, output_name: str | None = None) -> str:
        if job.frame_count:
            count_text = f"{job.frame_count} image frame{'s' if job.frame_count != 1 else ''}"
            detail = f"{status}    {count_text}" if status else count_text
        else:
            detail = "No image frames found"
        target = output_name or self._preview_output_name(job, fmt)
        return f"{index + 1:02d}   {job.label}\n{detail}    →  {target}"

    def _refresh_job_labels(self) -> None:
        """Update queue output names in-place without reloading thumbnails."""
        self.outputs.clear()
        self._last_error = ""
        fmt = self.format.currentText() if hasattr(self, "format") else "mp4"
        for index, job in enumerate(self.jobs):
            item = self.queue.item(index)
            if item is None:
                continue
            item.setToolTip(str(job.input_dir))
            new_text = self._job_row_text(index, job, fmt)
            widget = self.queue.itemWidget(item)
            label = widget.findChild(QLabel, "jobLabel") if widget is not None else None
            if label is not None:
                label.setText(new_text)
            else:
                item.setText(new_text)
        self._refresh_destinations()
        self._update_ready_state()
        self._update_selection_buttons()

    def _render_jobs(self) -> None:
        self.queue.clear()
        fmt = self.format.currentText() if hasattr(self, "format") else "mp4"
        valid = 0
        for index, job in enumerate(self.jobs):
            if job.frame_count:
                valid += 1
            item = QListWidgetItem()
            item.setToolTip(str(job.input_dir))

            widget = QWidget()
            widget.setAutoFillBackground(False)
            layout = QVBoxLayout(widget)
            layout.setContentsMargins(6, 4, 6, 4)
            layout.setSpacing(6)

            text_label = QLabel(self._job_row_text(index, job, fmt))
            text_label.setObjectName("jobLabel")
            if not job.frame_count:
                text_label.setStyleSheet("color: #d8a65b;")
            layout.addWidget(text_label)

            if job.frame_count > 0:
                scroll_area = QScrollArea()
                scroll_area.setObjectName("previewScroll")
                scroll_area.setWidgetResizable(True)
                scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                scroll_area.setFrameShape(QFrame.Shape.NoFrame)
                scroll_area.setFixedHeight(64)
                scroll_area.viewport().setAutoFillBackground(False)

                scroll_widget = QWidget()
                scroll_widget.setObjectName("previewStrip")
                scroll_widget.setAutoFillBackground(False)
                scroll_layout = QHBoxLayout(scroll_widget)
                scroll_layout.setContentsMargins(0, 0, 0, 0)
                scroll_layout.setSpacing(5)

                for p in job.paths[:10]:
                    pixmap = self._cached_thumbnail(p)
                    if not pixmap.isNull():
                        img_label = QLabel()
                        img_label.setPixmap(pixmap)
                        scroll_layout.addWidget(img_label)

                if job.frame_count > 10:
                    limit_label = QLabel(f"... and {job.frame_count - 10} more (max 10 previews)")
                    limit_label.setObjectName("limitLabel")
                    limit_label.setStyleSheet("color: gray; font-size: 11px;")
                    scroll_layout.addWidget(limit_label)

                scroll_layout.addStretch()
                scroll_area.setWidget(scroll_widget)
                layout.addWidget(scroll_area)

            row_height = max(widget.sizeHint().height() + 14, 118 if job.frame_count > 0 else 56)
            item.setSizeHint(QSize(0, row_height))
            self.queue.addItem(item)
            self.queue.setItemWidget(item, widget)
        self.job_summary.setText(f"Σ  {valid} output{'s' if valid != 1 else ''}")
        self._refresh_destinations()
        self._update_ready_state()
        self._update_selection_buttons()
        self._update_queue_selection_colors()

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

    def _job_output(self, job: PlannedCollection, fmt: str,
                    output_root: Path | None) -> Path:
        if output_root is not None:
            return output_root / f"{job.output_stem}.{fmt}"
        return job.input_dir.parent / f"{job.input_dir.name}.{fmt}"

    def _preview_output_name(self, job: PlannedCollection, fmt: str) -> str:
        stem = job.output_stem if self.output_dir.text().strip() else job.input_dir.name
        return f"{stem}.{fmt}"

    def _requests(self) -> list[ConversionRequest]:
        fps, size, background, image_fit = self._settings()
        output_root = Path(self.output_dir.text()).resolve() if self.output_dir.text().strip() else None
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

    def _start(self) -> None:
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
        self.outputs.clear()
        self._last_error = ""
        self._update_reveal_buttons()
        for index, job in enumerate(self.jobs):
            if job.frame_count:
                self._set_item_status(index, "Queued")
        job_indices = [index for index, job in enumerate(self.jobs) if job.frame_count]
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
        self._set_item_status(index, "Encoding")
        output_name = self._preview_output_name(self.jobs[index], self.format.currentText())
        self.status.setText(f"Creating {output_name}")
        self._set_status_detail("")
        self.progress_bar.setRange(0, 0)

    def _job_progress(self, index: int, event: ProgressEvent) -> None:
        self._set_status_detail(event.message)
        if event.total:
            self.progress_bar.setRange(0, event.total)
            self.progress_bar.setValue(event.completed or 0)
        else:
            self.progress_bar.setRange(0, 0)

    def _job_finished(self, index: int, state: str, details: str) -> None:
        labels = {"complete": "Complete", "failed": "Failed", "cancelled": "Cancelled"}
        item = self.queue.item(index)
        if item is not None:
            item.setToolTip(details)
        if state == "complete":
            output = Path(details.splitlines()[-1])
            self.outputs[index] = output
            self._set_item_status(index, labels[state], output.name)
            self._set_status_detail(f"Saved {output.name}")
        elif state == "failed":
            self._set_item_status(index, labels[state])
            self._last_error = details
            self.status.setText("One output could not be created")
            self._set_status_detail(details)
        else:
            self._set_item_status(index, labels[state])
        self._update_reveal_buttons()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100 if state == "complete" else 0)

    def _queue_finished(self) -> None:
        worker, self.worker = self.worker, None
        if worker is not None:
            worker.deleteLater()
        self._set_running(False, update_status=False)
        complete = len(self.outputs)
        requested = len([job for job in self.jobs if job.frame_count])
        self.status.setText(
            f"Created {complete} of {requested} output{'s' if requested != 1 else ''}."
        )
        if complete > 0:
            if self._last_error:
                self._set_status_detail(
                    f"Some outputs failed ({self._last_error}). "
                    "Select a completed item to open it or show its folder."
                )
            else:
                self._set_status_detail("Select a completed item to open it or show its folder.")
        elif self._last_error:
            self._set_status_detail(self._last_error)
        else:
            self._set_status_detail("Conversion cancelled.")
        self._update_selection_buttons()
        if self._quit_when_done:
            if hasattr(self, "tray_icon"):
                self.tray_icon.hide()
            QTimer.singleShot(0, QApplication.instance().quit)
        elif self._close_when_done:
            QTimer.singleShot(0, self.close)

    def _set_item_status(self, index: int, status: str,
                         output_name: str | None = None) -> None:
        job = self.jobs[index]
        fmt = self.format.currentText()
        new_text = self._job_row_text(index, job, fmt, status=status, output_name=output_name)
        item = self.queue.item(index)
        if item is None:
            return
        widget = self.queue.itemWidget(item)
        label = widget.findChild(QLabel, "jobLabel") if widget is not None else None
        if label is not None:
            label.setText(new_text)
            return
        item.setText(new_text)

    def _set_running(self, running: bool, *, update_status: bool = True) -> None:
        for widget in (
            self.add_button, self.remove_button, self.format, self.fps, self.auto_size,
            self.size_input, self.background, self.color_button, self.image_fit,
            self.output_dir, self.output_button, self.nested_mode, self.convert_button,
        ):
            widget.setEnabled(not running)
        if not running:
            self.size_input.setEnabled(not self.auto_size.isChecked())
        self.queue.setAcceptDrops(not running)
        self.cancel_current_button.setVisible(running)
        self.cancel_all_button.setVisible(running)
        self._update_ready_state(update_status=update_status)
        self._update_selection_buttons()

    def _update_ready_state(self, *, update_status: bool = True) -> None:
        if self.worker is not None:
            return
        valid = len([job for job in self.jobs if job.frame_count])
        self.convert_button.setEnabled(valid > 0)
        self.remove_button.setEnabled(bool(self.queue.selectedItems()))
        fmt = self.format.currentText() if hasattr(self, "format") else "mp4"
        noun = "GIF" if fmt == "gif" else "video"
        self.convert_button.setText(
            f"Create {noun}" if valid == 1 else f"Create {valid} {noun}s"
        )
        if not update_status:
            return
        if valid:
            self.status.setText(f"{valid} output{'s' if valid != 1 else ''} ready to create.")
            self._set_status_detail("")
        elif self.sources:
            self.status.setText("No image files found with this nested-folder setting.")
            self._set_status_detail("")
        else:
            self.status.setText("Add a folder containing image files.")
            self._set_status_detail("")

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

    def _update_selection_buttons(self) -> None:
        self.remove_button.setEnabled(self.worker is None and bool(self.queue.selectedItems()))
        self._update_reveal_buttons()

    def _selection_changed(self, _row: int) -> None:
        self._update_selection_buttons()

    def _item_selection_changed(self) -> None:
        self._update_selection_buttons()
        self._update_queue_selection_colors()

    def _update_queue_selection_colors(self) -> None:
        for i in range(self.queue.count()):
            item = self.queue.item(i)
            widget = self.queue.itemWidget(item)
            if widget is not None and i < len(self.jobs):
                job = self.jobs[i]
                is_sel = item.isSelected()

                text_label = widget.findChild(QLabel, "jobLabel")
                if text_label is not None:
                    if is_sel:
                        text_label.setStyleSheet("color: #090B0E;")
                    else:
                        text_label.setStyleSheet("color: #d8a65b;" if not job.frame_count else "")

                limit_label = widget.findChild(QLabel, "limitLabel")
                if limit_label is not None:
                    if is_sel:
                        limit_label.setStyleSheet("color: #4A535D; font-size: 11px;")
                    else:
                        limit_label.setStyleSheet("color: gray; font-size: 11px;")

    def _refresh_destinations(self, _value: str | None = None) -> None:
        if not hasattr(self, "destination_hint"):
            return
        valid = len([job for job in self.jobs if job.frame_count])
        if self.output_dir.text().strip():
            text = f"All {valid or ''} outputs will be saved in the selected folder."
        elif self._current_mode() == NestedMode.SEPARATE:
            text = "Each output will be saved beside the folder that contains its image frames."
        else:
            text = "Each output will be saved beside its selected source folder."
        self.destination_hint.setText(text.replace("All  outputs", "Outputs"))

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
            if not _reveal_in_file_manager(output):
                QMessageBox.warning(
                    self, "Could not show folder",
                    f"Could not open the folder for:\n{output}",
                )
        except OSError as exc:
            QMessageBox.warning(self, "Could not show folder", str(exc))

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

        if hasattr(self, "tray_icon") and self.tray_icon.isVisible():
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


STYLESHEET = """
QWidget#appRoot { background: #090B0E; color: #F5F7FA; font-family: "Segoe UI Variable", "Segoe UI"; font-size: 10pt; }
QLabel, QCheckBox { background: transparent; }
QLabel#modeNote { color: #AEB7C2; font-size: 8.5pt; padding-bottom: 4px; }
QLabel#sectionTitle { color: #FFFFFF; font-size: 12pt; font-weight: 650; margin-top: 2px; }
QFrame#sourcePanel { background: #0E1115; border: 1px solid #65717D; border-radius: 0; }
QFrame#sourcePanel QLabel#sourceTitle { color: #FFFFFF; font-size: 13pt; font-weight: 650; }
QLabel#jobSummary { background: #080A0D; color: #FFFFFF; border: 1px solid #65717D; border-radius: 0; padding: 4px 8px; font-family: "Cascadia Mono", "Consolas"; font-size: 8.5pt; }
QFrame#settingsPanel { background: #15191E; color: #F5F7FA; border: 1px solid #65717D; border-radius: 0; }
QScrollArea#settingsScroll { background: transparent; border: 0; }
QScrollArea#settingsScroll > QWidget > QWidget { background: transparent; }
QScrollArea#previewScroll, QScrollArea#previewScroll > QWidget, QWidget#previewStrip { background: transparent; border: 0; }
QListWidget#queue { background: #080A0D; color: #F5F7FA; border: 1px solid #65717D; border-radius: 0; outline: none; padding: 4px; font-family: "Cascadia Mono", "Consolas"; font-size: 9pt; }
QListWidget#queue::item { border-bottom: 1px solid #363D45; padding: 6px 8px; }
QListWidget#queue::item:selected { background: #F5F7FA; color: #090B0E; }
QLineEdit, QComboBox { background: #080A0D; color: #F5F7FA; border: 1px solid #919CA8; border-radius: 0; padding: 6px 8px; min-height: 18px; selection-background-color: #F5F7FA; selection-color: #090B0E; font-family: "Cascadia Mono", "Consolas"; }
QLineEdit:focus, QComboBox:focus { border: 2px solid #FFFFFF; padding: 5px 7px; }
QLineEdit:disabled, QComboBox:disabled { background: #22282F; color: #7F8994; border-color: #4A535D; }
QComboBox::drop-down { background: #15191E; border: 0; border-left: 1px solid #65717D; border-radius: 0; width: 28px; }
QComboBox QAbstractItemView { background: #080A0D; color: #F5F7FA; border: 1px solid #F5F7FA; border-radius: 0; outline: 0; selection-background-color: #F5F7FA; selection-color: #090B0E; }
QComboBox QAbstractItemView::item { color: #F5F7FA; background: #080A0D; min-height: 28px; padding: 3px 8px; }
QComboBox QAbstractItemView::item:selected { color: #090B0E; background: #F5F7FA; }
QCheckBox { color: #F5F7FA; spacing: 8px; }
QCheckBox::indicator { width: 14px; height: 14px; background: #080A0D; border: 1px solid #919CA8; border-radius: 0; }
QCheckBox::indicator:checked { background: #F5F7FA; border-color: #FFFFFF; }
QCheckBox::indicator:disabled { background: #22282F; border-color: #4A535D; }
QLabel#colorSwatch { min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px; }
QLabel#destinationHint { background: #0E1115; color: #C8CFD7; border: 1px solid #4A535D; border-radius: 0; padding: 8px 10px; font-family: "Cascadia Mono", "Consolas"; font-size: 8.5pt; }
QPushButton { background: #15191E; color: #F5F7FA; border: 1px solid #919CA8; border-radius: 0; padding: 7px 13px; }
QPushButton:hover { background: #2A3139; border-color: #FFFFFF; }
QPushButton:focus { border: 2px solid #FFFFFF; padding: 6px 12px; }
QPushButton:disabled { background: #22282F; color: #7F8994; border-color: #4A535D; }
QPushButton#sourceButton { background: #15191E; color: #F5F7FA; border-color: #65717D; font-family: "Cascadia Mono", "Consolas"; font-size: 8.5pt; }
QPushButton#sourceButton:hover { background: #2A3139; border-color: #FFFFFF; }
QPushButton#primary { background: #F5F7FA; color: #090B0E; border-color: #FFFFFF; border-radius: 0; font-weight: 650; padding: 10px 20px; min-width: 142px; }
QPushButton#primary:hover { background: #DDE3E9; }
QPushButton#primary:disabled { background: #343B43; color: #7F8994; border-color: #4A535D; }
QFrame#footer { background: #15191E; border: 1px solid #65717D; border-radius: 0; }
QLabel#status { color: #FFFFFF; font-weight: 650; }
QLabel#statusDetail { color: #AEB7C2; font-family: "Cascadia Mono", "Consolas"; font-size: 8.5pt; }
QProgressBar { background: #343B43; border: 0; border-radius: 0; min-height: 5px; max-height: 5px; }
QProgressBar::chunk { background: #F5F7FA; border-radius: 0; }
QSplitter::handle { width: 12px; background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 4px 0; }
QScrollBar::handle:vertical { background: #65717D; border-radius: 0; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: #919CA8; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 0 4px; }
QScrollBar::handle:horizontal { background: #65717D; border-radius: 0; min-width: 28px; }
QScrollBar::handle:horizontal:hover { background: #919CA8; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QToolTip { background: #080A0D; color: #F5F7FA; border: 1px solid #F5F7FA; border-radius: 0; padding: 5px; font-family: "Cascadia Mono", "Consolas"; }
"""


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

    if platform.system() == "Windows":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ic2v.desktop.app.1")
        except Exception:
            pass

    icon = _app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    window = MainWindow(arguments)
    has_tray = hasattr(window, "tray_icon") and window.tray_icon.isVisible()
    if not tray_mode or not has_tray:
        window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
