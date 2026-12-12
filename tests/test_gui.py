"""
Headless smoke tests for the optional PySide6 interface.

Author: M J Doyle
"""

import os
from pathlib import Path
import shutil
import threading

import pytest


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QSize, QUrl
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QScrollArea

from ic2v import preferences
from ic2v.desktop.style import ASSETS, STYLESHEET
from ic2v.desktop.widgets import JobRow, ThumbnailStrip, local_directory_paths
from ic2v.desktop.workers import ConversionWorker, JobOutcome, JobState
from ic2v.gui import MainWindow, _duration_text
from ic2v.service import ConversionRequest, ConversionResult, NestedMode, plan_collections


def queue_row_text(window, index):
    row = window.queue.itemWidget(window.queue.item(index))
    return "\n".join(label.text() for label in row.findChildren(QLabel))


def wait_for_scan(qtbot, window):
    qtbot.waitUntil(lambda: not window.scanning, timeout=5000)


def open_window(qtbot, paths=None):
    window = MainWindow(paths)
    qtbot.addWidget(window)
    wait_for_scan(qtbot, window)
    return window


def set_mode(qtbot, window, mode):
    window.nested_mode.setCurrentIndex(window.nested_mode.findData(mode.value))
    wait_for_scan(qtbot, window)


def complete(path, warnings=()):
    return JobOutcome(JobState.COMPLETE, output=Path(path), warnings=tuple(warnings))


def failed(message):
    return JobOutcome(JobState.FAILED, message)


def test_empty_window_paints_without_type_errors(qtbot):
    window = open_window(qtbot)
    window.show()
    window.queue.viewport().repaint()
    QApplication.processEvents()


def test_initial_paths_populate_independent_jobs(qtbot, images):
    window = open_window(qtbot, [str(images)])
    assert window.queue.count() == 1
    assert "3 image frames" in queue_row_text(window, 0)
    assert window.convert_button.isEnabled()


def test_iphone_photos_populate_the_desktop_queue(qtbot, tmp_path):
    fixtures = Path(__file__).parent / "fixtures/heif"
    shutil.copyfile(fixtures / "red.heic", tmp_path / "photo1.HEIC")
    shutil.copyfile(fixtures / "portrait.heic", tmp_path / "photo2.heif")
    window = open_window(qtbot, [str(tmp_path)])
    assert "2 image frames" in queue_row_text(window, 0)
    assert window.convert_button.isEnabled()
    row = window.queue.itemWidget(window.queue.item(0))

    def loaded_thumbnails():
        return [lbl for lbl in row.findChildren(QLabel) if not lbl.pixmap().isNull()]

    qtbot.waitUntil(lambda: len(loaded_thumbnails()) == 2, timeout=5000)


def test_nested_folder_modes_rebuild_the_output_plan(qtbot, images):
    nested = images / "scene2"
    nested.mkdir()
    (nested / "frame1.png").touch()
    (nested / "frame2.png").touch()
    window = open_window(qtbot, [str(images)])
    assert window.nested_mode.currentData() == NestedMode.DIRECT.value
    assert window.queue.count() == 1
    assert "3 image frames" in queue_row_text(window, 0)
    set_mode(qtbot, window, NestedMode.FLATTEN)
    assert window.queue.count() == 1
    assert "5 image frames" in queue_row_text(window, 0)
    set_mode(qtbot, window, NestedMode.SEPARATE)
    assert window.queue.count() == 2
    assert "images / scene2" in queue_row_text(window, 1)
    assert "→  scene2.mp4" in queue_row_text(window, 1)


def test_saved_nested_mode_selects_dropdown(qtbot):
    warnings = []
    preferences.save_desktop(
        preferences.DesktopPreferences(nested_mode=NestedMode.SEPARATE.value),
        warnings.append,
    )
    window = open_window(qtbot)
    assert not warnings
    assert window.nested_mode.currentData() == NestedMode.SEPARATE.value
    assert "every folder" in window.mode_note.text()


def test_nested_mode_picker_is_locked_during_conversion(qtbot):
    window = open_window(qtbot)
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
    window = open_window(qtbot, [str(empty), str(images)])
    assert window.queue.count() == 2
    assert "No image frames found" in queue_row_text(window, 0)
    requests = window._requests()
    assert len(requests) == 1
    assert requests[0].input_dir == images


def test_invalid_initial_path_is_rejected(qtbot, tmp_path, monkeypatch):
    warnings = []
    monkeypatch.setattr("ic2v.gui.QMessageBox.warning", lambda *args: warnings.append(args[-1]))
    window = open_window(qtbot, [str(tmp_path / "missing")])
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

    monkeypatch.setattr("ic2v.desktop.workers.convert_request", convert)
    worker = ConversionWorker(requests)
    results = []
    worker.job_finished.connect(lambda *result: results.append(result))
    with qtbot.waitSignal(worker.finished, timeout=2000):
        worker.start()
    assert calls == [images, second]
    assert [result[1].state for result in results] == [JobState.COMPLETE, JobState.COMPLETE]


def test_reveal_buttons_sync_with_selection_rerun_and_setting_changes(
    qtbot, images, tmp_path, monkeypatch
):
    second = tmp_path / "second"
    second.mkdir()
    shutil.copyfile(next(images.iterdir()), second / "frame1.png")
    out0 = tmp_path / "out0.mp4"
    out0.write_bytes(b"video")

    window = open_window(qtbot, [str(images), str(second)])
    window.show()
    QApplication.processEvents()

    # Selecting row 1 while job 0 finishes must NOT enable reveal buttons.
    window.queue.setCurrentRow(1)
    window._job_finished(0, complete(out0))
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
    window._job_finished(0, complete(out0))
    assert window.reveal_button.isEnabled()
    window.format.setCurrentText("gif")
    assert not window.outputs
    assert not window.reveal_button.isEnabled()
    assert not window.reveal_folder_button.isEnabled()


def test_reveal_actions_handle_missing_files_and_failures(qtbot, images, tmp_path, monkeypatch):
    window = open_window(qtbot, [str(images)])
    window.queue.setCurrentRow(0)
    missing = tmp_path / "deleted.mp4"
    window._job_finished(0, complete(missing))

    warnings = []
    opened = []
    revealed = []
    monkeypatch.setattr("ic2v.gui.QMessageBox.warning", lambda *args: warnings.append((args[1], args[2])))
    monkeypatch.setattr("ic2v.gui.QDesktopServices.openUrl", lambda url: opened.append(url) or False)
    monkeypatch.setattr("ic2v.gui.reveal_in_file_manager", lambda path: revealed.append(path) or False)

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

    window = open_window(qtbot, [str(images), str(second)])

    class FakeWorker:
        def deleteLater(self):
            pass

    window.worker = FakeWorker()
    window._set_running(True)
    window._job_started(0)
    window._job_finished(0, complete(tmp_path / "first.mp4"))
    window._job_started(1)
    window._job_finished(1, failed("FFmpeg failed: boom"))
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
    window._job_finished(0, failed("Codec error"))
    window._queue_finished()
    assert window.status.text() == "Created 0 of 2 outputs."
    assert window.status_detail.text() == "Codec error"


def test_tray_quit_waits_for_running_worker(qtbot, monkeypatch):
    window = open_window(qtbot)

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
    assert local_directory_paths(web_mime) == []

    file_mime = QMimeData()
    file_mime.setUrls([QUrl.fromLocalFile(str(file_path))])
    assert local_directory_paths(file_mime) == []

    dir_mime = QMimeData()
    dir_mime.setUrls([QUrl.fromLocalFile(str(tmp_path))])
    assert [Path(p) for p in local_directory_paths(dir_mime)] == [tmp_path]


def test_thumbnail_layout_and_in_place_label_refresh(qtbot, images, tmp_path, monkeypatch):
    window = open_window(qtbot, [str(images)])
    window.show()
    QApplication.processEvents()

    row = window.queue.itemWidget(window.queue.item(0))
    assert row.findChild(QScrollArea) is None
    strip = row.findChild(ThumbnailStrip)
    assert strip is not None
    assert not strip.autoFillBackground()
    assert strip.geometry().bottom() <= row.height()
    assert strip.width() >= 200

    # Changing format or typing output_dir must update labels in-place without reloading images.
    loads = []
    monkeypatch.setattr("ic2v.gui.load_thumbnail_image", lambda *a, **kw: loads.append(a))
    window.format.setCurrentText("webm")
    window.output_dir.setText(str(tmp_path))
    assert not loads
    assert f"→  {images.name}.webm" in queue_row_text(window, 0)
    assert window.queue.itemWidget(window.queue.item(0)) is row


def test_thumbnail_strip_shows_whole_thumbnails_and_counts_the_rest(qtbot):
    strip = ThumbnailStrip(frame_count=20, max_previews=10)
    strip.show()
    qtbot.addWidget(strip)
    assert strip.minimumSizeHint().width() == 0

    strip.resize(1000, strip.height())
    assert strip.visible_count() == 10
    assert strip.more.text() == "+10"

    # Too narrow for every thumbnail: show only the whole ones that fit beside the count.
    strip.resize(200, strip.height())
    shown = strip.visible_count()
    assert 0 < shown < 10
    assert strip.more.text() == f"+{20 - shown}"
    assert strip._needed_width(shown) <= 200

    # A thumbnail that fails to decode leaves no gap and is counted as not previewed.
    strip.resize(1000, strip.height())
    JobRow.show_thumbnail(strip.thumbnails[0], QPixmap())
    assert strip.thumbnails[0].isHidden()
    assert strip.visible_count() == 9
    assert strip.more.text() == "+11"


def test_every_frame_fits_without_a_count(qtbot):
    strip = ThumbnailStrip(frame_count=3, max_previews=10)
    strip.show()
    qtbot.addWidget(strip)
    strip.resize(400, strip.height())
    assert strip.visible_count() == 3
    assert strip.more.isHidden()


def test_disabled_source_buttons_and_combo_arrows_are_styled():
    assert "QPushButton#sourceButton:disabled" in STYLESHEET
    for name in ("chevron-down.svg", "chevron-down-disabled.svg"):
        assert name in STYLESHEET
        assert (ASSETS / name).is_file()
    assert "{ASSETS}" not in STYLESHEET


def test_long_status_detail_does_not_expand_window_minimum_width(qtbot):
    window = open_window(qtbot)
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
    window = open_window(qtbot)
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
    window2 = open_window(qtbot)
    qtbot.wait(10)
    assert popups and popups[0][0] == "Could not load saved settings"


def test_output_names_match_separate_mode_and_collision_renames(qtbot, images, tmp_path):
    nested = images / "scene2"
    nested.mkdir()
    shutil.copyfile(next(images.iterdir()), nested / "frame1.png")

    window = open_window(qtbot, [str(images)])
    set_mode(qtbot, window, NestedMode.SEPARATE)

    window._job_started(1)
    assert window.status.text() == "Creating scene2.mp4"

    renamed = nested.parent / "scene2-2.mp4"
    window._job_finished(1, complete(renamed))
    assert "→  scene2-2.mp4" in queue_row_text(window, 1)


def test_window_size_not_shadowed_and_swatch_validates_background(qtbot):
    window = open_window(qtbot)
    assert isinstance(window.size(), QSize)

    window.background.setText("not-a-color")
    assert "dashed" in window.color_swatch.styleSheet()
    window.background.setText("#112233")
    assert "#112233" in window.color_swatch.styleSheet()


def test_folder_scans_run_in_the_background_and_stale_results_are_dropped(
    qtbot, images, monkeypatch
):
    nested = images / "scene2"
    nested.mkdir()
    shutil.copyfile(next(images.glob("*.png")), nested / "frame1.png")
    gate = threading.Event()
    scan_threads = []

    def gated_plan(roots, mode):
        scan_threads.append(threading.current_thread())
        gate.wait(5)
        return plan_collections(roots, mode)

    monkeypatch.setattr("ic2v.gui.plan_collections", gated_plan)
    window = MainWindow([str(images)])
    qtbot.addWidget(window)
    assert window.scanning
    assert not window.convert_button.isEnabled()
    assert window.status.text() == "Scanning folders…"

    # Switching mode mid-scan must win over the scan already in flight.
    window.nested_mode.setCurrentIndex(window.nested_mode.findData(NestedMode.SEPARATE.value))
    gate.set()
    wait_for_scan(qtbot, window)
    assert all(thread is not threading.main_thread() for thread in scan_threads)
    assert window.queue.count() == 2
    assert window.convert_button.isEnabled()


def test_thumbnails_decode_off_the_gui_thread(qtbot, images, monkeypatch):
    from ic2v.desktop import workers

    decode_threads = []
    real_loader = workers.load_thumbnail_image

    def recording_loader(path, *args):
        decode_threads.append(threading.current_thread())
        return real_loader(path, *args)

    monkeypatch.setattr("ic2v.gui.load_thumbnail_image", recording_loader)
    window = open_window(qtbot, [str(images)])
    row = window.queue.itemWidget(window.queue.item(0))
    qtbot.waitUntil(lambda: all(not t.pixmap().isNull() for t in row.thumbnails), timeout=5000)
    assert len(decode_threads) == 3
    assert all(thread is not threading.main_thread() for thread in decode_threads)

    # Re-rendering the same folders is served from the cache.
    decode_threads.clear()
    window._render_jobs()
    row = window.queue.itemWidget(window.queue.item(0))
    assert all(not t.pixmap().isNull() for t in row.thumbnails)
    assert not decode_threads


def test_empty_folder_with_image_subfolders_offers_nested_modes(qtbot, tmp_path):
    root = tmp_path / "trip"
    for name in ("day1", "day2"):
        (root / name).mkdir(parents=True)
        (root / name / "a.png").touch()
    window = open_window(qtbot, [str(root)])
    text = queue_row_text(window, 0)
    assert "No image frames found" in text
    assert "2 subfolders contain images." in text
    assert "subfolders contain images" in window.status_detail.text()
    assert not window.convert_button.isEnabled()

    row = window.queue.itemWidget(window.queue.item(0))
    buttons = {button.text(): button for button in row.findChildren(QPushButton)}
    window._set_running(True)
    assert not buttons["One video per subfolder"].isEnabled()
    window._set_running(False)
    buttons["One video per subfolder"].click()
    wait_for_scan(qtbot, window)
    assert window.nested_mode.currentData() == NestedMode.SEPARATE.value
    assert window.queue.count() == 2
    assert window.convert_button.isEnabled()


def test_output_preview_shows_numbered_names_for_clashes(qtbot, tmp_path):
    first, second = tmp_path / "a" / "frames", tmp_path / "b" / "frames"
    for folder in (first, second):
        folder.mkdir(parents=True)
        (folder / "1.png").touch()
    (tmp_path / "a" / "frames.mp4").touch()

    window = open_window(qtbot, [str(first), str(second)])
    assert "→  frames-2.mp4  (frames.mp4 exists)" in queue_row_text(window, 0)
    assert "→  frames.mp4" in queue_row_text(window, 1)
    assert window.jobs and "1 output will get a numbered name" in window.destination_hint.text()
    row = window.queue.itemWidget(window.queue.item(0))
    assert row.label.property("state") == "warning"

    out = tmp_path / "out"
    out.mkdir()
    window.output_dir.setText(str(out))
    assert "→  frames.mp4" in queue_row_text(window, 0)
    assert "→  frames-2.mp4  (frames.mp4 is used by another output)" in queue_row_text(window, 1)
    assert "All 2 outputs will be saved in the selected folder." in window.destination_hint.text()


def test_conversion_warnings_are_visible_on_the_row_and_in_the_summary(qtbot, images, tmp_path):
    window = open_window(qtbot, [str(images)])

    class FakeWorker:
        def deleteLater(self):
            pass

    window.worker = FakeWorker()
    window._set_running(True)
    warning = "Source images have different dimensions; padding may appear."
    window._job_finished(0, complete(tmp_path / "out.mp4", [warning]))
    assert "⚠ 1 warning" in queue_row_text(window, 0)
    assert warning in window.queue.item(0).toolTip()
    assert warning in window.status_detail.text()
    window._queue_finished()
    assert "1 output finished with warnings" in window.status_detail.text()


def test_row_colours_come_from_style_properties(qtbot, images, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    window = open_window(qtbot, [str(empty), str(images)])
    rows = [window.queue.itemWidget(window.queue.item(i)) for i in range(2)]
    assert rows[0].label.property("state") == "empty"
    assert rows[1].label.property("state") == "normal"
    window.queue.setCurrentRow(1)
    assert rows[1].property("selected") is True
    assert rows[0].property("selected") is False
    assert all(not label.styleSheet() for row in rows for label in row.findChildren(QLabel))


class FakeWorker:
    def isRunning(self):
        return True

    def deleteLater(self):
        pass


class FakeTray:
    def __init__(self):
        self.messages = []

    def isVisible(self):
        return True

    def hide(self):
        pass

    def showMessage(self, title, message, icon, msecs):
        self.messages.append((title, message, icon))


def test_forwarded_launch_adds_folders_and_shows_the_window(qtbot, images):
    window = open_window(qtbot)
    assert not window.isVisible()
    window.receive_launch([str(images)], show=True)
    wait_for_scan(qtbot, window)
    assert window.isVisible()
    assert window.sources == [images.resolve()]

    # A launch from the login item (--tray) must not pop the window up.
    window.hide()
    window.receive_launch([], show=False)
    assert not window.isVisible()


def test_forwarded_launch_during_a_run_is_added_when_the_queue_finishes(
        qtbot, images, tmp_path):
    other = tmp_path / "more frames"
    shutil.copytree(images, other)
    window = open_window(qtbot, [str(images)])
    window.worker = FakeWorker()
    window._set_running(True)

    window.receive_launch([str(other)], show=False)
    assert window.sources == [images.resolve()]
    assert "1 folder will be added" in window.status_detail.text()

    window._job_started(0)
    window._job_finished(0, complete(tmp_path / "out.mp4"))
    window._queue_finished()
    wait_for_scan(qtbot, window)
    assert window.sources == [images.resolve(), other.resolve()]
    assert window._deferred_paths == []


@pytest.mark.parametrize("outcomes, title, message", [
    ([complete("C:/out/first.mp4")], "Conversion complete", "Created first.mp4."),
    ([complete("C:/out/a.mp4"), failed("FFmpeg failed: boom")],
     "Conversion finished with errors", "Created 1 of 2 outputs."),
    ([failed("FFmpeg failed: boom")], "Conversion failed", "FFmpeg failed: boom"),
])
def test_tray_reports_a_finished_queue_while_the_window_is_hidden(
        qtbot, images, tmp_path, outcomes, title, message):
    folders = []
    for index in range(len(outcomes)):
        folder = tmp_path / f"frames{index}"
        shutil.copytree(images, folder)
        folders.append(str(folder))
    window = open_window(qtbot, folders)
    tray = FakeTray()
    window.tray_icon = tray
    window.worker = FakeWorker()
    window._set_running(True)
    for index, outcome in enumerate(outcomes):
        window._job_started(index)
        window._job_finished(index, outcome)
    window._queue_finished()
    assert [(t, m) for t, m, _icon in tray.messages] == [(title, message)]


def test_tray_stays_quiet_when_the_window_is_on_screen(qtbot, images, tmp_path):
    window = open_window(qtbot, [str(images)])
    window.show()
    tray = FakeTray()
    window.tray_icon = tray
    window.worker = FakeWorker()
    window._set_running(True)
    window._job_started(0)
    window._job_finished(0, complete(tmp_path / "out.mp4"))
    window._queue_finished()
    assert tray.messages == []


@pytest.mark.parametrize("frames, fps, expected", [
    (1, 24, "0.04 s"), (6, 12, "0.5 s"), (10, 2, "5 s"), (125, 10, "12.5 s"),
    (3000, 24, "2:05"), (90000, 24, "1:02:30"),
])
def test_duration_text(frames, fps, expected):
    assert _duration_text(frames, fps) == expected


def test_rows_show_playing_time_and_follow_the_frame_rate(qtbot, images, tmp_path):
    window = open_window(qtbot, [str(images)])
    window.fps.setCurrentText("12")
    assert "3 image frames · 0.25 s" in queue_row_text(window, 0)
    window.fps.setCurrentText("2")
    assert "3 image frames · 1.5 s" in queue_row_text(window, 0)

    # A half-typed frame rate drops the time rather than showing a wrong one.
    window.fps.setCurrentText("")
    assert "3 image frames    →" in queue_row_text(window, 0)

    # Changing the frame rate after a run keeps the finished results.
    window.fps.setCurrentText("6")
    window.worker = FakeWorker()
    window._set_running(True)
    window._job_started(0)
    window._job_finished(0, complete(tmp_path / "out.mp4"))
    window._queue_finished()
    window.fps.setCurrentText("12")
    assert window.outputs == {0: tmp_path / "out.mp4"}
    assert "Complete    3 image frames · 0.25 s    →  out.mp4" in queue_row_text(window, 0)
