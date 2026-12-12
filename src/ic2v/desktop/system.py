"""
Operating-system integration: icons, file-manager reveal, and Windows window chrome.

Author: M J Doyle
"""

from __future__ import annotations

from pathlib import Path
import os
import platform
import subprocess

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import QWidget


ASSETS = Path(__file__).resolve().parent.parent / "assets"
APP_USER_MODEL_ID = "ic2v.desktop.app.1"


def app_icon() -> QIcon:
    """Load the best available application icon for the current platform."""
    if platform.system() == "Darwin":
        candidates = ("ic2v.icns", "ic2v.svg", "ic2v.ico")
    elif platform.system() == "Windows":
        candidates = ("ic2v.ico", "ic2v.svg", "ic2v.icns")
    else:
        candidates = ("ic2v.svg", "ic2v.ico", "ic2v.icns")
    for name in candidates:
        path = ASSETS / name
        if path.is_file():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QIcon()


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


def reveal_in_file_manager(output: Path) -> bool:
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


def apply_dark_title_bar(window: QWidget) -> None:
    """Match the Windows title bar to the dark theme; a no-op elsewhere."""
    if platform.system() != "Windows":
        return
    try:
        import ctypes
        DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        DWMWA_CAPTION_COLOR = 35

        set_window_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        set_window_attribute.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
        set_window_attribute.restype = ctypes.c_int32

        hwnd = int(window.winId())

        dark_mode = ctypes.c_int(1)
        set_window_attribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode))

        # ABGR color: #090B0E -> R:09, G:0B, B:0E -> 0x000E0B09
        caption_color = ctypes.c_int(0x000E0B09)
        set_window_attribute(hwnd, DWMWA_CAPTION_COLOR, ctypes.byref(caption_color), ctypes.sizeof(caption_color))
    except Exception:
        pass


def allow_foreground_handoff() -> None:
    """Let another process (the running IC2V window) take focus; a no-op off Windows.

    Windows only lets the process the user just started bring a window forward, so
    a forwarding launch passes that right on before it exits.
    """
    if platform.system() != "Windows":
        return
    try:
        import ctypes
        ASFW_ANY = -1
        ctypes.windll.user32.AllowSetForegroundWindow(ASFW_ANY)
    except Exception:
        pass


def set_app_user_model_id() -> None:
    """Group taskbar entries under IC2V's own identity on Windows; a no-op elsewhere."""
    if platform.system() != "Windows":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass
