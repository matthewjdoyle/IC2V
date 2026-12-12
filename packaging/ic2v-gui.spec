# Build with: pyinstaller --noconfirm packaging/ic2v-gui.spec
import sys
from pathlib import Path

import imageio_ffmpeg
from PyInstaller.utils.hooks import collect_all

project = Path(SPECPATH).parent
sys.path.insert(0, str(project / "packaging"))
from heif_bundle import validate_binaries, validate_decoder

validate_decoder()
heif_datas, heif_binaries, heif_imports = collect_all("pillow_heif")
ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
icon_ext = "icns" if sys.platform == "darwin" else "ico"
icon = project / "src" / "ic2v" / "assets" / f"ic2v.{icon_ext}"

a = Analysis(
    [str(project / "packaging" / "ic2v_gui.py")],
    pathex=[str(project / "src")],
    binaries=[(ffmpeg, "."), *heif_binaries],
    datas=[
        (str(project / "LICENSE"), "."),
        (str(project / "src" / "ic2v" / "assets" / "ic2v.svg"), "ic2v/assets"),
        (str(project / "src" / "ic2v" / "assets" / "chevron-down.svg"), "ic2v/assets"),
        (str(project / "src" / "ic2v" / "assets" / "chevron-down-disabled.svg"), "ic2v/assets"),
        (str(icon), "ic2v/assets"),
    ] + heif_datas,
    hiddenimports=["_pillow_heif", *heif_imports],
    excludes=["imageio_ffmpeg"],
    # Keep the Windows Qt bindings' Python files alongside their replaceable DLLs.
    module_collection_mode={"PySide6": "py", "shiboken6": "py"} if sys.platform == "win32" else None,
)

validate_binaries(entry[0] for entry in a.binaries)

if sys.platform == "win32":
    # The GUI uses QtCore, QtGui and QtWidgets. Omit the optional PDF and
    # virtual keyboard plugins and the Qt modules pulled in by those plugins.
    unused_qt = {
        "qpdf.dll", "qtvirtualkeyboardplugin.dll", "Qt6Pdf.dll",
        "Qt6Qml.dll", "Qt6QmlMeta.dll", "Qt6QmlModels.dll",
        "Qt6QmlWorkerScript.dll", "Qt6Quick.dll", "Qt6VirtualKeyboard.dll",
    }
    a.binaries = [entry for entry in a.binaries if Path(entry[0]).name not in unused_qt]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="IC2V",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=str(icon),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=["ffmpeg.exe"],
    name="IC2V",
)

if sys.platform == 'darwin':
    app = BUNDLE(
        coll,
        name='IC2V.app',
        icon=str(icon),
        bundle_identifier=None,
    )

