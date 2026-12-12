"""
Tests for the desktop playback preview.

Author: M J Doyle
"""

import os
import random

import pytest


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PIL import Image, ImageOps

from ic2v.desktop.preview import (
    MAX_SAMPLES, PreviewPlayer, RenderSettings, fitted_rect, sample_indices, video_canvas,
)
from ic2v.desktop.workers import largest_frame_size, load_preview_frame
from ic2v.gui import MainWindow


def test_short_collections_preview_every_frame():
    assert sample_indices(5) == [0, 1, 2, 3, 4]
    assert sample_indices(0) == []


def test_long_collections_sample_evenly_from_first_to_last():
    samples = sample_indices(10_000)
    assert len(samples) == MAX_SAMPLES
    assert samples[0] == 0 and samples[-1] == 9_999
    gaps = {b - a for a, b in zip(samples, samples[1:])}
    assert max(gaps) - min(gaps) <= 1


def test_contain_matches_the_encoder_exactly():
    rng = random.Random(7)
    for _ in range(300):
        canvas = (rng.randint(2, 4000), rng.randint(2, 4000))
        original = (rng.randint(1, 5000), rng.randint(1, 5000))
        x, y, width, height = fitted_rect(canvas, original, "contain")
        expected = ImageOps.contain(Image.new("1", original), canvas).size
        assert (width, height) == expected, (canvas, original)
        assert (x, y) == ((canvas[0] - width) // 2, (canvas[1] - height) // 2)


@pytest.mark.parametrize("fit, original, expected", [
    ("shrink", (100, 50), (50, 75, 100, 50)),         # Small frames keep their size.
    ("shrink", (400, 100), (0, 75, 200, 50)),         # Large frames shrink to fit.
    ("preserve", (400, 100), (-100, 50, 400, 100)),   # Large frames are cropped.
    ("contain", (100, 50), (0, 50, 200, 100)),        # Small frames grow to fit.
])
def test_fit_modes(fit, original, expected):
    assert fitted_rect((200, 200), original, fit) == expected


def test_video_canvas_rounds_up_to_even_sizes_like_the_encoder():
    assert video_canvas((101, 57), True) == (102, 58)
    assert video_canvas((101, 57), False) == (101, 57)


def test_preview_frames_keep_full_size_and_skip_exif_rotation(tmp_path):
    path = tmp_path / "rotated.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # Rotate 90° on display; the encoder ignores this.
    Image.new("RGB", (1200, 400), "red").save(path, exif=exif)
    image, original = load_preview_frame(path)
    assert original == (1200, 400)
    assert image.width() > image.height()
    assert max(image.width(), image.height()) <= 384

    Image.new("RGB", (300, 900)).save(tmp_path / "tall.png")
    assert largest_frame_size((path, tmp_path / "tall.png")) == (1200, 900)


def wait_for_frames(qtbot, player, count):
    qtbot.waitUntil(lambda: len(player._frames) == count, timeout=5000)


def test_player_loops_at_the_frame_rate(qtbot, images):
    player = PreviewPlayer()
    qtbot.addWidget(player)
    player.show()
    paths = tuple(sorted(images.iterdir()))
    player.set_fps(20)
    player.set_collection("frames", paths)
    wait_for_frames(qtbot, player, 3)
    assert player.playing
    assert player.view.canvas == (32, 24)
    seen = set()
    qtbot.waitUntil(lambda: seen.add(player._shown) or seen == {0, 1, 2}, timeout=3000)

    player.toggle_paused()
    assert not player.playing
    assert "paused" in player.caption.text()
    player.toggle_paused()
    player.set_fps(None)
    assert not player.playing
    assert "needs a valid frame rate" in player.caption.text()


def test_player_keeps_frames_for_the_same_collection(qtbot, images):
    player = PreviewPlayer()
    qtbot.addWidget(player)
    paths = tuple(sorted(images.iterdir()))
    player.set_collection("frames", paths)
    wait_for_frames(qtbot, player, 3)
    frames = player._frames
    player.set_collection("renamed", paths)
    assert player._frames is frames

    player.set_collection("", ())
    assert player.view.frame is None
    assert player.view.message == "Add a folder to preview it."


def test_fixed_canvas_and_background_come_from_the_settings(qtbot, images):
    player = PreviewPlayer()
    qtbot.addWidget(player)
    player.set_render(RenderSettings(size=(101, 101), background=(1, 2, 3), video=True))
    player.set_collection("frames", tuple(sorted(images.iterdir())))
    assert player.view.canvas == (102, 102)
    player.set_render(RenderSettings(size=None, video=False))
    wait_for_frames(qtbot, player, 3)
    qtbot.waitUntil(lambda: player.view.canvas == (32, 24), timeout=5000)


def test_window_previews_the_selected_folder_and_pauses_while_converting(
        qtbot, images, tmp_path):
    other = tmp_path / "other frames"
    other.mkdir()
    for index in range(4):
        Image.new("RGB", (40, 40), "white").save(other / f"{index}.png")
    window = MainWindow([str(images), str(other)])
    qtbot.addWidget(window)
    qtbot.waitUntil(lambda: not window.scanning, timeout=5000)
    window.show()

    # Nothing selected: the first folder plays.
    assert window.preview.paths == window.jobs[0].paths
    window.queue.setCurrentRow(1)
    assert window.preview.paths == window.jobs[1].paths

    window.fps.setCurrentText("8")
    assert window.preview._fps == 8
    window.background.setText("#102030")
    window.image_fit.setCurrentIndex(window.image_fit.findData("preserve"))
    window.format.setCurrentText("gif")
    settings = window.preview.view.settings
    assert (settings.background, settings.image_fit, settings.video) == (
        (16, 32, 48), "preserve", False)

    class FakeWorker:
        def deleteLater(self):
            pass

    window.worker = FakeWorker()
    window._set_running(True)
    assert not window.preview.playing
    window._job_started(0)  # Selecting the encoding row must not reload the preview.
    assert window.preview.paths == window.jobs[1].paths
    window._job_finished(0, _cancelled())
    window._queue_finished()
    assert window.preview.playing


def _cancelled():
    from ic2v.desktop.workers import JobOutcome, JobState
    return JobOutcome(JobState.CANCELLED, "Conversion cancelled")


def test_preview_stops_while_the_window_is_hidden(qtbot, images):
    window = MainWindow([str(images)])
    qtbot.addWidget(window)
    qtbot.waitUntil(lambda: not window.scanning, timeout=5000)
    window.show()
    assert window.preview.playing
    window.hide()  # e.g. closed to the tray
    assert not window.preview.playing
    window.show()
    assert window.preview.playing
