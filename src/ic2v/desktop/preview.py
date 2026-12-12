"""
Playback preview: plays a queued collection at the chosen frame rate, laid out on
the output canvas the way the encoder will lay it out.

Author: M J Doyle
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .workers import BackgroundRunner, largest_frame_size, load_preview_frame


MAX_SAMPLES = 96
MAX_TICK_RATE = 60.0
PANEL = "#080A0D"
CANVAS_EDGE = "#363D45"
MUTED = "#8A939D"


def sample_indices(frame_count: int, limit: int = MAX_SAMPLES) -> list[int]:
    """Frame indices to decode: every frame, or `limit` spread evenly from first to last."""
    if frame_count <= limit:
        return list(range(frame_count))
    if limit == 1:
        return [0]
    step = (frame_count - 1) / (limit - 1)
    return sorted({round(position * step) for position in range(limit)})


def fitted_rect(canvas: tuple[int, int], original: tuple[int, int], image_fit: str,
                ) -> tuple[int, int, int, int]:
    """Where the encoder places a frame on the canvas, as (x, y, width, height).

    Mirrors collection.prepare: "contain" scales to fit (up or down), "shrink" only
    scales frames larger than the canvas, and "preserve" keeps the original size.
    Frames are centred, and anything outside the canvas is cropped.
    """
    canvas_w, canvas_h = canvas
    width, height = original
    fits = width <= canvas_w and height <= canvas_h
    if image_fit == "preserve" or (image_fit == "shrink" and fits):
        fitted = (width, height)
    else:
        # Same arithmetic as PIL.ImageOps.contain, so sizes round identically.
        image_ratio, canvas_ratio = width / height, canvas_w / canvas_h
        if image_ratio > canvas_ratio:
            fitted = (canvas_w, round(height / width * canvas_w))
        elif image_ratio < canvas_ratio:
            fitted = (round(width / height * canvas_h), canvas_h)
        else:
            fitted = (canvas_w, canvas_h)
    return ((canvas_w - fitted[0]) // 2, (canvas_h - fitted[1]) // 2, *fitted)


def video_canvas(size: tuple[int, int], video: bool) -> tuple[int, int]:
    """Video encoders need even dimensions; the encoder rounds the canvas up."""
    return (size[0] + size[0] % 2, size[1] + size[1] % 2) if video else size


@dataclass(frozen=True)
class RenderSettings:
    """Output settings that change how a frame looks on the canvas."""
    size: tuple[int, int] | None = None  # None: fit the largest frame
    background: tuple[int, int, int] = (0, 0, 0)
    image_fit: str = "contain"
    video: bool = True


class PreviewCanvas(QWidget):
    """Draws the output canvas, scaled to the widget, with the current frame on it."""

    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("previewCanvas")
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.canvas: tuple[int, int] | None = None
        self.frame: tuple[QImage, tuple[int, int]] | None = None
        self.settings = RenderSettings()
        self.message = ""

    def sizeHint(self) -> QSize:
        # Small on purpose: the canvas expands into whatever height the panel has left.
        return QSize(320, 120)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def canvas_rect(self) -> QRectF | None:
        """The canvas, scaled to fit inside the widget and centred."""
        if self.canvas is None or not all(self.canvas):
            return None
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        scale = min(area.width() / self.canvas[0], area.height() / self.canvas[1])
        width, height = self.canvas[0] * scale, self.canvas[1] * scale
        return QRectF(area.center().x() - width / 2, area.center().y() - height / 2,
                      width, height)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(PANEL))
        target = self.canvas_rect()
        if target is None or self.frame is None:
            painter.setPen(QColor(MUTED))
            font = painter.font()
            font.setPointSizeF(9)
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.message)
            return
        painter.fillRect(target, QColor(*self.settings.background))
        image, original = self.frame
        x, y, width, height = fitted_rect(self.canvas, original, self.settings.image_fit)
        scale = target.width() / self.canvas[0]
        painter.save()
        painter.setClipRect(target)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(QRectF(target.x() + x * scale, target.y() + y * scale,
                                 width * scale, height * scale), image)
        painter.restore()
        painter.setPen(QPen(QColor(CANVAS_EDGE), 1))
        painter.drawRect(target.adjusted(-0.5, -0.5, 0.5, 0.5))


class PreviewPlayer(QWidget):
    """Loads a sample of a collection's frames and loops them at the chosen frame rate.

    Long collections are previewed from up to MAX_SAMPLES evenly spaced frames, but
    the timing is that of the full sequence, so the loop lasts as long as the output.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("previewPlayer")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        heading = QHBoxLayout()
        heading.setSpacing(10)
        title = QLabel("Preview")
        title.setObjectName("sectionTitle")
        self.caption = QLabel()
        self.caption.setObjectName("previewCaption")
        self.caption.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.play_button = QPushButton("Pause")
        self.play_button.setObjectName("hintButton")
        self.play_button.setToolTip("Pause or play the preview (or click the picture).")
        heading.addWidget(title)
        heading.addWidget(self.caption, 1)
        heading.addWidget(self.play_button)
        layout.addLayout(heading)
        self.view = PreviewCanvas()
        self.view.setAccessibleName("Output preview")
        layout.addWidget(self.view, 1)

        self._loader = BackgroundRunner(max_threads=2)
        self._loader.finished.connect(self._loaded)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._clock = QElapsedTimer()
        self._generation = 0
        self._label = ""
        self._paths: tuple[Path, ...] = ()
        self._samples: list[int] = []
        self._frames: dict[int, tuple[QImage, tuple[int, int]]] = {}
        self._loaded_order: list[int] = []  # Sorted sample indices that have decoded.
        self._largest: tuple[int, int] | None = None
        self._fps: float | None = None
        self._position = 0.0
        self._shown: int | None = None
        self._paused = False
        self._suspended = False
        self.play_button.clicked.connect(self.toggle_paused)
        self.view.clicked.connect(self.toggle_paused)
        self._show_message("Add a folder to preview it.")

    # ----- State from the window ------------------------------------------

    @property
    def paths(self) -> tuple[Path, ...]:
        return self._paths

    @property
    def playing(self) -> bool:
        return self._timer.isActive()

    def set_collection(self, label: str, paths: tuple[Path, ...]) -> None:
        """Preview these frames; unchanged paths keep the frames already decoded."""
        self._label = label
        if paths == self._paths:
            self._update_caption()
            return
        self._generation += 1
        self._loader.clear()
        self._paths = paths
        self._samples = sample_indices(len(paths))
        self._frames = {}
        self._loaded_order = []
        self._largest = None
        self._position = 0.0
        self._shown = None
        self.view.frame = None
        if not paths:
            self._show_message("Add a folder to preview it." if not label
                               else "No image frames to preview.")
            self._sync_timer()
            return
        self._show_message("Loading preview…")
        self._loader.submit((self._generation, "canvas"), largest_frame_size, paths)
        for index in self._samples:
            self._loader.submit((self._generation, index), load_preview_frame, paths[index])
        self._sync_timer()

    def set_fps(self, fps: float | None) -> None:
        self._fps = fps
        self._sync_timer()
        self._update_caption()

    def set_render(self, settings: RenderSettings) -> None:
        self.view.settings = settings
        self._update_canvas()
        self.view.update()

    def set_suspended(self, suspended: bool) -> None:
        """Stop playing (without changing the user's play/pause choice), e.g. while encoding."""
        self._suspended = suspended
        self._sync_timer()
        self._update_caption()

    def toggle_paused(self) -> None:
        self._paused = not self._paused
        self.play_button.setText("Play" if self._paused else "Pause")
        self._sync_timer()
        self._update_caption()

    # ----- Loading -----------------------------------------------------------

    def _loaded(self, tag, result, error) -> None:
        generation, key = tag
        if generation != self._generation:
            return
        if key == "canvas":
            if error is None and result and all(result):
                self._largest = tuple(result)
                self._update_canvas()
            return
        if error is not None or result is None or result[0].isNull():
            return
        self._frames[key] = result
        position = bisect_right(self._loaded_order, key)
        self._loaded_order.insert(position, key)
        if self._largest is None:
            self._update_canvas()
        self._show_frame(self._frame_index(), force=self._shown is None)

    # ----- Playback ----------------------------------------------------------

    def _sync_timer(self) -> None:
        should_play = (bool(self._paths) and self._fps is not None and not self._paused
                       and not self._suspended and self.isVisible())
        if should_play:
            self._timer.setInterval(max(1, round(1000 / min(self._fps, MAX_TICK_RATE))))
            if not self._timer.isActive():
                self._clock.start()
                self._timer.start()
        else:
            self._timer.stop()

    def _tick(self) -> None:
        elapsed = self._clock.restart() / 1000
        if self._fps and self._paths:
            self._position = (self._position + elapsed * self._fps) % len(self._paths)
        self._show_frame(self._frame_index())

    def _frame_index(self) -> int:
        return int(self._position) if self._paths else 0

    def _show_frame(self, frame: int, force: bool = False) -> None:
        """Show the decoded sample at or just before this frame of the full sequence."""
        if not self._loaded_order:
            return
        position = bisect_right(self._loaded_order, frame) - 1
        sample = self._loaded_order[position] if position >= 0 else self._loaded_order[0]
        if sample != self._shown or force:
            self._shown = sample
            self.view.frame = self._frames[sample]
            self.view.message = ""
            self.view.update()
        self._update_caption()

    def _update_canvas(self) -> None:
        settings = self.view.settings
        size = settings.size
        if size is None:
            size = self._largest
            if size is None and self._frames:
                size = (max(original[0] for _image, original in self._frames.values()),
                        max(original[1] for _image, original in self._frames.values()))
        self.view.canvas = video_canvas(size, settings.video) if size else None

    def _show_message(self, message: str) -> None:
        self.view.message = message
        self.view.update()
        self._update_caption()

    def _update_caption(self) -> None:
        if not self._paths:
            self.caption.setText("")
            return
        parts = [self._label, f"{self._frame_index() + 1}/{len(self._paths)}"]
        if self._fps is None:
            parts.append("needs a valid frame rate")
        elif self._suspended:
            parts.append("paused while converting")
        elif self._paused:
            parts.append("paused")
        if len(self._samples) < len(self._paths):
            parts.append(f"{len(self._samples)} sampled frames")
        self.caption.setText(" · ".join(parts))

    def shutdown(self) -> None:
        """Stop playing and finish background decoding, before the app quits."""
        self._timer.stop()
        self._loader.shutdown()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._sync_timer()
