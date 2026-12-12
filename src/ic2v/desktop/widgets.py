"""
Custom widgets for the desktop queue: the folder drop list and one row per planned output.

Author: M J Doyle
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLayout, QListWidget, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from ..service import NestedMode, PlannedCollection
from .style import DROP_OUTLINE, TEXT, set_style_property
from .workers import THUMBNAIL_SIZE


DROP_HINT = "Drop folders here"


def local_directory_paths(mime_data) -> list[str]:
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


class DropList(QListWidget):
    directories_dropped = Signal(list)
    remove_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._placeholder = DROP_HINT
        self.setAcceptDrops(True)
        self.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.setAccessibleName("Planned video jobs")

    def set_placeholder(self, text: str) -> None:
        """Set the text drawn when the list is empty."""
        if text != self._placeholder:
            self._placeholder = text
            self.viewport().update()

    def dragEnterEvent(self, event) -> None:
        if local_directory_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if local_directory_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        paths = local_directory_paths(event.mimeData())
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
        painter.setPen(QPen(QColor(DROP_OUTLINE), 1, Qt.PenStyle.DashLine))
        painter.drawRect(frame)
        painter.setPen(QColor(TEXT))
        font = painter.font()
        font.setPointSize(12)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.drawText(frame.adjusted(16, 12, -16, -12), Qt.AlignmentFlag.AlignCenter,
                         self._placeholder)


class JobRow(QWidget):
    """One planned output in the queue: summary text, thumbnails, and mode suggestions."""

    mode_suggested = Signal(str)  # NestedMode value

    def __init__(self, job: PlannedCollection, max_previews: int) -> None:
        super().__init__()
        self.setObjectName("jobRow")
        self.setAutoFillBackground(False)
        self.thumbnails: list[QLabel] = []
        self._actions: list[QPushButton] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(6)
        self.label = QLabel()
        self.label.setObjectName("jobLabel")
        layout.addWidget(self.label)

        self.strip: ThumbnailStrip | None = None
        if job.frame_count:
            self.strip = ThumbnailStrip(job.frame_count, max_previews)
            self.thumbnails = self.strip.thumbnails
            layout.addWidget(self.strip)
        if job.nested_collections:
            layout.addLayout(self._build_nested_hint(job.nested_collections))

    def _build_nested_hint(self, count: int) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        folders = "1 subfolder contains" if count == 1 else f"{count} subfolders contain"
        hint = QLabel(f"{folders} images.")
        hint.setObjectName("nestedHint")
        row.addWidget(hint)
        tooltip = "Changes the Nested folders setting for every folder in the queue."
        for text, mode in (("Combine into one video", NestedMode.FLATTEN),
                           ("One video per subfolder", NestedMode.SEPARATE)):
            button = QPushButton(text)
            button.setObjectName("hintButton")
            button.setToolTip(tooltip)
            button.clicked.connect(lambda _checked=False, value=mode.value:
                                   self.mode_suggested.emit(value))
            row.addWidget(button)
            self._actions.append(button)
        row.addStretch()
        return row

    def set_text(self, text: str, state: str) -> None:
        """Show the row summary; state is "normal", "empty", or "warning"."""
        self.label.setText(text)
        set_style_property(self.label, "state", state)

    def set_selected(self, selected: bool) -> None:
        set_style_property(self, "selected", selected)

    def set_actions_enabled(self, enabled: bool) -> None:
        for button in self._actions:
            button.setEnabled(enabled)

    @staticmethod
    def show_thumbnail(label: QLabel, pixmap: QPixmap) -> None:
        """Fill a thumbnail slot, or drop it from the strip when the image could not be decoded."""
        if pixmap.isNull():
            label.setProperty("failed", True)
            strip = label.parentWidget()
            if isinstance(strip, ThumbnailStrip):
                strip.refit()
            else:
                label.hide()
            return
        label.setPixmap(pixmap)
        set_style_property(label, "loaded", True)


class ThumbnailStrip(QWidget):
    """A row of preview thumbnails that never scrolls.

    Only whole thumbnails that fit the current width are shown; the frames left
    over are summarised by a "+N" count at the end of the row.
    """

    SPACING = 5

    def __init__(self, frame_count: int, max_previews: int) -> None:
        super().__init__()
        self.setObjectName("previewStrip")
        self.setAutoFillBackground(False)
        self.frame_count = frame_count
        self.thumbnails: list[QLabel] = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(self.SPACING)
        # Let the row shrink below the width of every thumbnail; refit() hides the overflow.
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        for _ in range(min(frame_count, max_previews)):
            thumbnail = QLabel()
            thumbnail.setObjectName("thumbnail")
            thumbnail.setFixedSize(*THUMBNAIL_SIZE)
            thumbnail.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(thumbnail)
            self.thumbnails.append(thumbnail)
        self.more = QLabel()
        self.more.setObjectName("limitLabel")
        layout.addWidget(self.more)
        layout.addStretch()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(THUMBNAIL_SIZE[1])
        self.refit()

    def minimumSizeHint(self) -> QSize:
        return QSize(0, THUMBNAIL_SIZE[1])

    def sizeHint(self) -> QSize:
        count = len(self.thumbnails)
        width = count * THUMBNAIL_SIZE[0] + max(count - 1, 0) * self.SPACING
        return QSize(width, THUMBNAIL_SIZE[1])

    def visible_count(self) -> int:
        return sum(1 for label in self.thumbnails if not label.isHidden())

    def _needed_width(self, shown: int) -> int:
        width = shown * THUMBNAIL_SIZE[0] + max(shown - 1, 0) * self.SPACING
        hidden = self.frame_count - shown
        if hidden:
            width += self.more.fontMetrics().horizontalAdvance(f"+{hidden}") + self.SPACING + 4
        return width

    def refit(self) -> None:
        """Show as many decodable thumbnails as fit, and count the rest."""
        usable = [label for label in self.thumbnails if not label.property("failed")]
        available = self.width()
        shown = len(usable)
        while shown and self._needed_width(shown) > available:
            shown -= 1
        for position, label in enumerate(usable):
            label.setHidden(position >= shown)
        for label in self.thumbnails:
            if label.property("failed"):
                label.hide()
        hidden = self.frame_count - shown
        self.more.setText(f"+{hidden}" if hidden else "")
        self.more.setToolTip(
            f"{hidden} more frame{'' if hidden == 1 else 's'} not previewed" if hidden else "")
        self.more.setVisible(bool(hidden))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.refit()
