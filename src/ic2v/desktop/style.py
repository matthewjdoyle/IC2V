"""
Colours, the application stylesheet, and helpers for property-driven styling.

Author: M J Doyle
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QWidget


ASSETS = Path(__file__).resolve().parent.parent / "assets"
TEXT = "#F5F7FA"
DROP_OUTLINE = "#77818C"


def set_style_property(widget: QWidget, name: str, value) -> None:
    """Set a property used by stylesheet selectors and restyle the widget and its children."""
    if widget.property(name) == value:
        return
    widget.setProperty(name, value)
    for target in (widget, *widget.findChildren(QWidget)):
        style = target.style()
        style.unpolish(target)
        style.polish(target)


STYLESHEET = """
QWidget#appRoot { background: #090B0E; color: #F5F7FA; font-family: "Segoe UI Variable", "Segoe UI"; font-size: 10pt; }
QLabel, QCheckBox { background: transparent; }
QLabel#modeNote { color: #AEB7C2; font-size: 8.5pt; padding-bottom: 4px; }
QLabel#previewCaption { color: #AEB7C2; font-size: 8.5pt; padding-top: 3px; }
QLabel#sectionTitle { color: #FFFFFF; font-size: 12pt; font-weight: 650; margin-top: 2px; }
QFrame#sourcePanel { background: #0E1115; border: 1px solid #65717D; border-radius: 0; }
QFrame#sourcePanel QLabel#sourceTitle { color: #FFFFFF; font-size: 13pt; font-weight: 650; }
QLabel#jobSummary { background: #080A0D; color: #FFFFFF; border: 1px solid #65717D; border-radius: 0; padding: 4px 8px; font-family: "Cascadia Mono", "Consolas"; font-size: 8.5pt; }
QFrame#settingsPanel { background: #15191E; color: #F5F7FA; border: 1px solid #65717D; border-radius: 0; }
QScrollArea#settingsScroll { background: transparent; border: 0; }
QScrollArea#settingsScroll > QWidget > QWidget { background: transparent; }
QWidget#previewStrip, QWidget#jobRow { background: transparent; border: 0; }
QListWidget#queue { background: #080A0D; color: #F5F7FA; border: 1px solid #65717D; border-radius: 0; outline: none; padding: 4px; font-family: "Cascadia Mono", "Consolas"; font-size: 9pt; }
QListWidget#queue::item { border-bottom: 1px solid #363D45; padding: 6px 8px; }
QListWidget#queue::item:selected { background: #F5F7FA; color: #090B0E; }
QLabel#jobLabel[state="empty"], QLabel#jobLabel[state="warning"] { color: #D8A65B; }
QWidget#jobRow[selected="true"] QLabel#jobLabel { color: #090B0E; }
QLabel#limitLabel { color: #8A939D; font-size: 8.5pt; }
QWidget#jobRow[selected="true"] QLabel#limitLabel { color: #4A535D; }
QLabel#thumbnail { background: #15191E; }
QLabel#thumbnail[loaded="true"] { background: transparent; }
QLabel#nestedHint { color: #C8CFD7; }
QWidget#jobRow[selected="true"] QLabel#nestedHint { color: #090B0E; }
QPushButton#hintButton { padding: 4px 10px; font-size: 8.5pt; }
QLineEdit, QComboBox { background: #080A0D; color: #F5F7FA; border: 1px solid #919CA8; border-radius: 0; padding: 6px 8px; min-height: 18px; selection-background-color: #F5F7FA; selection-color: #090B0E; font-family: "Cascadia Mono", "Consolas"; }
QLineEdit:focus, QComboBox:focus { border: 2px solid #FFFFFF; padding: 5px 7px; }
QLineEdit:disabled, QComboBox:disabled { background: #22282F; color: #7F8994; border-color: #4A535D; }
QComboBox::drop-down { background: #15191E; border: 0; border-left: 1px solid #65717D; border-radius: 0; width: 28px; }
QComboBox::down-arrow { image: url("{ASSETS}/chevron-down.svg"); width: 10px; height: 6px; }
QComboBox::down-arrow:disabled { image: url("{ASSETS}/chevron-down-disabled.svg"); }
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
QPushButton#sourceButton:disabled, QPushButton#hintButton:disabled { background: #22282F; color: #7F8994; border-color: #4A535D; }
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
""".replace("{ASSETS}", ASSETS.as_posix())
