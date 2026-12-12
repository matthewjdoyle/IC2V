"""
Background work for the desktop app: the conversion queue, folder scans, and thumbnails.

Author: M J Doyle
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
import threading

from PIL import Image, ImageOps
from PySide6.QtCore import QObject, QRunnable, QThread, QThreadPool, Signal
from PySide6.QtGui import QImage

from .. import encoding
from ..collection import ConversionCancelled
from ..service import CancellationToken, ConversionRequest, convert_request, desktop_ffmpeg


THUMBNAIL_SIZE = (50, 50)


class JobState(str, Enum):
    COMPLETE = "complete"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class JobOutcome:
    """How one queued output ended, delivered to the window as structured data."""
    state: JobState
    message: str = ""
    output: Path | None = None
    warnings: tuple[str, ...] = ()


class ConversionWorker(QThread):
    job_started = Signal(int)
    progress = Signal(int, object)
    job_finished = Signal(int, object)  # job index, JobOutcome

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
                        self.job_finished.emit(
                            pending, JobOutcome(JobState.CANCELLED, "Not started"))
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
                result = convert_request(
                    replace(request, ffmpeg=executable),
                    lambda event, job=index: self.progress.emit(job, event),
                    token,
                    verify_encoder=False,
                )
                self.job_finished.emit(index, JobOutcome(
                    JobState.COMPLETE, output=result.output, warnings=result.warnings))
            except ConversionCancelled:
                self.job_finished.emit(
                    index, JobOutcome(JobState.CANCELLED, "Conversion cancelled"))
            except Exception as exc:
                self.job_finished.emit(index, JobOutcome(JobState.FAILED, str(exc)))
            finally:
                with self._lock:
                    self._token = None


class _Task(QRunnable):
    def __init__(self, runner: BackgroundRunner, tag, fn: Callable, args: tuple) -> None:
        super().__init__()
        self._runner = runner
        self._tag = tag
        self._fn = fn
        self._args = args

    def run(self) -> None:
        try:
            result, error = self._fn(*self._args), None
        except Exception as exc:
            result, error = None, exc
        try:
            self._runner.finished.emit(self._tag, result, error)
        except RuntimeError:
            pass  # The window that asked for this closed while it ran; nobody needs it.


class BackgroundRunner(QObject):
    """Run callables on a private thread pool and report back on the GUI thread.

    ``finished`` carries the caller's tag, so callers can drop results from work
    they have since superseded.
    """

    finished = Signal(object, object, object)  # tag, result, exception or None

    def __init__(self, max_threads: int = 1) -> None:
        super().__init__()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(1, max_threads))

    def submit(self, tag, fn: Callable, *args) -> None:
        self._pool.start(_Task(self, tag, fn, args))

    def clear(self) -> None:
        """Drop queued work that has not started yet."""
        self._pool.clear()

    def wait(self, msecs: int = -1) -> bool:
        return self._pool.waitForDone(msecs)

    def shutdown(self, msecs: int = 2000) -> bool:
        """Drop queued work and give running tasks a moment to finish, e.g. on quit."""
        self._pool.clear()
        return self._pool.waitForDone(msecs)


PREVIEW_SIZE = (384, 384)


def load_preview_frame(path: Path, max_size: tuple[int, int] = PREVIEW_SIZE,
                       ) -> tuple[QImage, tuple[int, int]]:
    """Decode a reduced copy of a frame for the playback preview, with its full size.

    Like the encoder (collection.prepare), this does not apply EXIF rotation, so the
    preview shows the frames as they will appear in the output.
    """
    with Image.open(path) as source:
        original = source.size
        source.draft(None, max_size)
        rgba = source.convert("RGBA")
        rgba.thumbnail(max_size, Image.Resampling.BILINEAR)
        data = rgba.tobytes("raw", "RGBA")
        image = QImage(data, rgba.width, rgba.height, rgba.width * 4,
                       QImage.Format.Format_RGBA8888)
        return image.copy(), original


def largest_frame_size(paths: tuple[Path, ...]) -> tuple[int, int]:
    """The automatic canvas: the widest and tallest frame, read from headers only."""
    width = height = 0
    for path in paths:
        try:
            with Image.open(path) as frame:
                width, height = max(width, frame.width), max(height, frame.height)
        except Exception:
            continue
    return width, height


def load_thumbnail_image(path: Path, max_size: tuple[int, int] = THUMBNAIL_SIZE) -> QImage:
    """Decode and scale an image thumbnail via Pillow (including HEIC/HEIF).

    Safe to call off the GUI thread: it returns a QImage, not a QPixmap.
    """
    with Image.open(path) as source:
        # JPEG can decode straight to a reduced scale, avoiding a full-size decode.
        source.draft(None, max_size)
        transposed = ImageOps.exif_transpose(source)
        transposed.thumbnail(max_size, Image.Resampling.LANCZOS)
        rgba = transposed.convert("RGBA")
        data = rgba.tobytes("raw", "RGBA")
        image = QImage(data, rgba.width, rgba.height, rgba.width * 4,
                       QImage.Format.Format_RGBA8888)
        return image.copy()
