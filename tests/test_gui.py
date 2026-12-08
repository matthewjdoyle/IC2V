"""
Headless smoke tests for the optional PySide6 interface.

Author: M J Doyle
"""

import os
from pathlib import Path
import shutil

import pytest


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QSize, QUrl
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QScrollArea

from ic2v import preferences
from ic2v.gui import ConversionWorker, MainWindow, _local_directory_paths
from ic2v.service import ConversionRequest, ConversionResult, NestedMode


def queue_row_text(window, index):
    row = window.queue.itemWidget(window.queue.item(index))
    return "\n".join(label.text() for label in row.findChildren(QLabel))


def test_empty_window_paints_without_type_errors(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    window.queue.viewport().repaint()
    QApplication.processEvents()


def test_initial_paths_populate_independent_jobs(qtbot, images):
    window = MainWindow([str(images)])
    qtbot.addWidget(window)
    assert window.queue.count() == 1
    assert "3 image frames" in queue_row_text(window, 0)
    assert window.convert_button.isEnabled()


def test_iphone_photos_populate_the_desktop_queue(qtbot, tmp_path):
    fixtures = Path(__file__).parent / "fixtures/heif"
    shutil.copyfile(fixtures / "red.heic", tmp_path / "photo1.HEIC")
    shutil.copyfile(fixtures / "portrait.heic", tmp_path / "photo2.heif")
    window = MainWindow([str(tmp_path)])
    qtbot.addWidget(window)
    assert "2 image frames" in queue_row_text(window, 0)
    assert window.convert_button.isEnabled()
    row = window.queue.itemWidget(window.queue.item(0))
    thumbs = [lbl for lbl in row.findChildren(QLabel) if not lbl.pixmap().isNull()]
    assert len(thumbs) == 2


def test_nested_folder_modes_rebuild_the_output_plan(qtbot, images):
    nested = images / "scene2"
    nested.mkdir()
    (nested / "frame1.png").touch()
    (nested / "frame2.png").touch()
    window = MainWindow([str(images)])
    qtbot.addWidget(window)
    assert window.nested_mode.currentData() == NestedMode.DIRECT.value
    assert window.queue.count() == 1
    assert "3 image frames" in queue_row_text(window, 0)
    window.nested_mode.setCurrentIndex(
        window.nested_mode.findData(NestedMode.FLATTEN.value)
    )
    assert window.queue.count() == 1
    assert "5 image frames" in queue_row_text(window, 0)
    window.nested_mode.setCurrentIndex(
        window.nested_mode.findData(NestedMode.SEPARATE.value)
    )
    assert window.queue.count() == 2
    assert "images / scene2" in queue_row_text(window, 1)
    assert "→  scene2.mp4" in queue_row_text(window, 1)


def test_saved_nested_mode_selects_dropdown(qtbot):
    warnings = []
    preferences.save_desktop(
        preferences.DesktopPreferences(nested_mode=NestedMode.SEPARATE.value),
        warnings.append,
    )
    window = MainWindow()
    qtbot.addWidget(window)
    assert not warnings
    assert window.nested_mode.currentData() == NestedMode.SEPARATE.value
    assert "every folder" in window.mode_note.text()


def test_nested_mode_picker_is_locked_during_conversion(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window._set_running(True)
    assert not window.nested_mode.isEnabled()
    assert not window.color_button.isEnabled()
    assert not window.output_button.isEnabled()
    assert not window.queue.acceptDrops()
    window._set_running(False)
    assert window.nested_mode.isEnabled()
    assert window.color_button.isEnabled()
    assert window.output_button.isEnabled()
    assert window.queue.acceptDrops()


def test_empty_sources_do_not_shift_worker_job_indices(qtbot, images, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    window = MainWindow([str(empty), str(images)])
    qtbot.addWidget(window)
    assert window.queue.count() == 2
    assert "No image frames found" in queue_row_text(window, 0)
    requests = window._requests()
    assert len(requests) == 1
    assert requests[0].input_dir == images


def test_invalid_initial_path_is_rejected(qtbot, tmp_path, monkeypatch):
    warnings = []
    monkeypatch.setattr("ic2v.gui.QMessageBox.warning", lambda *args: warnings.append(args[-1]))
    window = MainWindow([str(tmp_path / "missing")])
    qtbot.addWidget(window)
    qtbot.wait(1)
    assert window.queue.count() == 0
    assert warnings and "Not a folder" in warnings[0]


def test_worker_runs_multiple_collections_sequentially(qtbot, images, tmp_path, monkeypatch):
    second = tmp_path / "second"
    second.mkdir()
    requests = [
        ConversionRequest(images, tmp_path / "first.mp4", ffmpeg="ffmpeg"),
        ConversionRequest(second, tmp_path / "second.mp4", ffmpeg="ffmpeg"),
    ]
    calls = []
    monkeypatch.setattr("ic2v.gui.encoding.check_encoder", lambda *_: None)

    def convert(request, *_args, **_kwargs):
        calls.append(request.input_dir)
        return ConversionResult(request.input_dir, request.output)

    monkeypatch.setattr("ic2v.gui.convert_request", convert)
    worker = ConversionWorker(requests)
    results = []
    worker.job_finished.connect(lambda *result: results.append(result))
    with qtbot.waitSignal(worker.finished, timeout=2000):
        worker.start()
    assert calls == [images, second]
    assert [result[1] for result in results] == ["complete", "complete"]


def test_reveal_buttons_sync_with_selection_rerun_and_setting_changes(
    qtbot, images, tmp_path, monkeypatch
):
    second = tmp_path / "second"
    second.mkdir()
    shutil.copyfile(next(images.iterdir()), second / "frame1.png")
    out0 = tmp_path / "out0.mp4"
    out0.write_bytes(b"video")

    window = MainWindow([str(images), str(second)])
    qtbot.addWidget(window)
    window.show()
    QApplication.processEvents()

    # Selecting row 1 while job 0 finishes must NOT enable reveal buttons.
    window.queue.setCurrentRow(1)
    window._job_finished(0, "complete", str(out0))
    assert not window.reveal_button.isEnabled()
    assert not window.reveal_folder_button.isEnabled()

    # Selecting completed row 0 enables both reveal buttons.
    window.queue.setCurrentRow(0)
    assert window.reveal_button.isEnabled()
    assert window.reveal_folder_button.isEnabled()

    # Clearing selection (while currentRow stays 0) disables reveal & remove buttons.
    window.queue.clearSelection()
    QApplication.processEvents()
    assert window.queue.currentRow() == 0
    assert not window.reveal_button.isEnabled()
    assert not window.reveal_folder_button.isEnabled()
    assert not window.remove_button.isEnabled()

    # Re-selecting row 0, then starting a new conversion disables reveal buttons immediately.
    window.queue.setCurrentRow(0)
    assert window.reveal_button.isEnabled()

    class DummyWorker:
        def __init__(self, *_args):
            self.job_started = _DummySignal()
            self.progress = _DummySignal()
            self.job_finished = _DummySignal()
            self.finished = _DummySignal()

        def start(self):
            pass

        def deleteLater(self):
            pass

    class _DummySignal:
        def connect(self, _slot):
            pass

    monkeypatch.setattr("ic2v.gui.ConversionWorker", DummyWorker)
    window._start()
    assert not window.reveal_button.isEnabled()
    assert not window.reveal_folder_button.isEnabled()
    window._queue_finished()

    # Completing row 0 then changing format or output folder invalidates stale outputs.
    window.queue.setCurrentRow(0)
    window._job_finished(0, "complete", str(out0))
    assert window.reveal_button.isEnabled()
    window.format.setCurrentText("gif")
    assert not window.outputs
    assert not window.reveal_button.isEnabled()
    assert not window.reveal_folder_button.isEnabled()


def test_reveal_actions_handle_missing_files_and_failures(qtbot, images, tmp_path, monkeypatch):
    window = MainWindow([str(images)])
    qtbot.addWidget(window)
    window.queue.setCurrentRow(0)
    missing = tmp_path / "deleted.mp4"
    window._job_finished(0, "complete", str(missing))

    warnings = []
    opened = []
    revealed = []
    monkeypatch.setattr("ic2v.gui.QMessageBox.warning", lambda *args: warnings.append((args[1], args[2])))
    monkeypatch.setattr("ic2v.gui.QDesktopServices.openUrl", lambda url: opened.append(url) or False)
    monkeypatch.setattr("ic2v.gui._reveal_in_file_manager", lambda path: revealed.append(path) or False)

    window._reveal_output()
    window._reveal_folder()
    assert not opened
    assert not revealed
    assert len(warnings) == 2
    assert all("no longer exists" in msg for _, msg in warnings)

    # When the file exists but opening/revealing fails, show a warning.
    warnings.clear()
    missing.write_bytes(b"mp4")
    window._reveal_output()
    window._reveal_folder()
    assert len(opened) == 1
    assert len(revealed) == 1
    assert len(warnings) == 2


def test_queue_finished_preserves_summary_and_errors_across_selection(qtbot, images, tmp_path):
    second = tmp_path / "second"
    second.mkdir()
    shutil.copyfile(next(images.iterdir()), second / "frame1.png")

    window = MainWindow([str(images), str(second)])
    qtbot.addWidget(window)

    class FakeWorker:
        def deleteLater(self):
            pass

    window.worker = FakeWorker()
    window._set_running(True)
    window._job_started(0)
    window._job_finished(0, "complete", str(tmp_path / "first.mp4"))
    window._job_started(1)
    window._job_finished(1, "failed", "FFmpeg failed: boom")
    window.queue.clearSelection()
    window._queue_finished()

    assert not window.remove_button.isEnabled()
    assert window.status.text() == "Created 1 of 2 outputs."
    assert "boom" in window.status_detail.text()

    # Selecting a completed row afterwards must NOT erase the summary.
    window.queue.setCurrentRow(0)
    QApplication.processEvents()
    assert window.status.text() == "Created 1 of 2 outputs."
    assert window.reveal_button.isEnabled()

    # All-failed run preserves error detail rather than showing completed-item hint.
    window.outputs.clear()
    window.worker = FakeWorker()
    window._set_running(True)
    window._job_finished(0, "failed", "Codec error")
    window._queue_finished()
    assert window.status.text() == "Created 0 of 2 outputs."
    assert window.status_detail.text() == "Codec error"


def test_tray_quit_waits_for_running_worker(qtbot, monkeypatch):
    window = MainWindow()
    qtbot.addWidget(window)

    class RunningWorker:
        cancelled = False

        def isRunning(self):
            return True

        def cancel_all(self):
            self.cancelled = True

        def deleteLater(self):
            pass

    quit_calls = []
    monkeypatch.setattr(
        "ic2v.gui.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Close,
    )
    monkeypatch.setattr(QApplication.instance(), "quit", lambda: quit_calls.append(True))

    worker = RunningWorker()
    window.worker = worker
    window._quit_app()
    assert worker.cancelled
    assert window._quit_when_done
    assert not quit_calls

    window._queue_finished()
    qtbot.wait(20)
    assert quit_calls == [True]


def test_non_local_urls_are_rejected_on_drop(tmp_path):
    file_path = tmp_path / "image.png"
    file_path.write_bytes(b"x")

    web_mime = QMimeData()
    web_mime.setUrls([QUrl("https://example.com")])
    assert _local_directory_paths(web_mime) == []

    file_mime = QMimeData()
    file_mime.setUrls([QUrl.fromLocalFile(str(file_path))])
    assert _local_directory_paths(file_mime) == []

    dir_mime = QMimeData()
    dir_mime.setUrls([QUrl.fromLocalFile(str(tmp_path))])
    assert [Path(p) for p in _local_directory_paths(dir_mime)] == [tmp_path]


def test_thumbnail_layout_and_in_place_label_refresh(qtbot, images, tmp_path, monkeypatch):
    window = MainWindow([str(images)])
    qtbot.addWidget(window)
    window.show()
    QApplication.processEvents()

    row = window.queue.itemWidget(window.queue.item(0))
    scroll = row.findChild(QScrollArea)
    assert scroll is not None
    assert not scroll.viewport().autoFillBackground()
    assert scroll.geometry().bottom() <= row.height()
    assert scroll.width() >= 200

    # Changing format or typing output_dir must update labels in-place without reloading images.
    loads = []
    monkeypatch.setattr("ic2v.gui._load_thumbnail_pixmap", lambda *a, **kw: loads.append(a))
    window.format.setCurrentText("webm")
    window.output_dir.setText(str(tmp_path))
    assert not loads
    assert f"→  {images.name}.webm" in queue_row_text(window, 0)
    assert window.queue.itemWidget(window.queue.item(0)) is row


def test_long_status_detail_does_not_expand_window_minimum_width(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    QApplication.processEvents()

    long_error = "FFmpeg failed:\n" + "x" * 500
    window._set_status_detail(long_error)
    QApplication.processEvents()
    assert window.minimumSizeHint().width() < 1100
    assert window.status_detail.toolTip() == long_error


def test_preferences_ignore_invalid_edits_and_use_distinct_error_title(
    qtbot, isolated_preferences, monkeypatch
):
    window = MainWindow()
    qtbot.addWidget(window)
    window.auto_size.setChecked(False)
    window.size_input.setText("1280x720")
    window.size_input.setText("1280x")  # invalid mid-edit
    window.background.setText("#12")    # invalid mid-edit

    warnings = []
    loaded = preferences.read_desktop(warnings.append)
    assert not warnings
    assert loaded.size == "1280x720"
    assert loaded.background == "black"

    # Corrupt preferences on startup report under their own dialog title.
    isolated_preferences.write_text("{corrupt")
    popups = []
    monkeypatch.setattr("ic2v.gui.QMessageBox.warning", lambda *args: popups.append((args[1], args[2])))
    window2 = MainWindow()
    qtbot.addWidget(window2)
    qtbot.wait(10)
    assert popups and popups[0][0] == "Could not load saved settings"


def test_output_names_match_separate_mode_and_collision_renames(qtbot, images, tmp_path):
    nested = images / "scene2"
    nested.mkdir()
    shutil.copyfile(next(images.iterdir()), nested / "frame1.png")

    window = MainWindow([str(images)])
    qtbot.addWidget(window)
    window.nested_mode.setCurrentIndex(window.nested_mode.findData(NestedMode.SEPARATE.value))

    window._job_started(1)
    assert window.status.text() == "Creating scene2.mp4"

    renamed = nested.parent / "scene2-2.mp4"
    window._job_finished(1, "complete", str(renamed))
    assert "→  scene2-2.mp4" in queue_row_text(window, 1)


def test_window_size_not_shadowed_and_swatch_validates_background(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    assert isinstance(window.size(), QSize)

    window.background.setText("not-a-color")
    assert "dashed" in window.color_swatch.styleSheet()
    window.background.setText("#112233")
    assert "#112233" in window.color_swatch.styleSheet()
