"""Stage Windows release notices and the corresponding Qt source archive."""

import hashlib
import re
import shutil
import sys
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import urlopen
from xml.etree import ElementTree
from zipfile import ZipFile

QT_DOWNLOADS = "https://download.qt.io"
QT_SOURCE_MODULES = ("qtbase", "qtimageformats", "qtsvg", "qttranslations")
QT_LIBRARIES = {
    # qtbase
    "concurrent", "core", "dbus", "gui", "network", "opengl", "openglwidgets",
    "printsupport", "sql", "test", "widgets", "xml",
    # qtsvg. qtimageformats provides plugins and qttranslations provides .qm files.
    "svg", "svgwidgets",
}


def download_qt_source(archive: Path, directories: tuple[str, ...]) -> tuple[str, str]:
    for directory in directories:
        url = f"{directory}/{archive.name}"
        try:
            with urlopen(f"{url}.meta4", timeout=60) as response:
                metadata = ElementTree.parse(response)
            expected = metadata.findtext(
                f"./{{*}}file[@name='{archive.name}']/{{*}}hash[@type='sha-256']", ""
            ).strip().lower()
            if not re.fullmatch(r"[0-9a-f]{64}", expected):
                raise ValueError(f"Missing upstream SHA-256 checksum for {url}")

            print(f"Downloading {archive.name}", flush=True)
            with urlopen(url, timeout=60) as response, archive.open("wb") as output:
                shutil.copyfileobj(response, output)
        except HTTPError as error:
            if error.code not in (404, 410):
                raise
            continue

        with archive.open("rb") as source:
            actual = hashlib.file_digest(source, "sha256").hexdigest()
        if actual != expected:
            raise ValueError(f"SHA-256 checksum mismatch for {url}")
        return url, expected

    raise FileNotFoundError(f"Qt does not publish {archive.name} at the expected source URLs")


def stage_qt_sources(app: Path, qt: str, pyside: str, output: Path) -> None:
    libraries = {
        path.stem[3:].lower() for path in (app / "_internal").rglob("Qt6*.dll")
    }
    if "core" not in libraries:
        raise ValueError("Qt6Core.dll is missing from the packaged application")
    if unsupported := libraries - QT_LIBRARIES:
        names = ", ".join(sorted(unsupported))
        raise ValueError(f"Add corresponding Qt source for these bundled libraries: {names}")

    qt_series = ".".join(qt.split(".")[:2])
    qt_directories = tuple(
        f"{QT_DOWNLOADS}/{channel}/qt/{qt_series}/{qt}/submodules"
        for channel in ("official_releases", "archive")
    )
    sources = {
        f"{module}-everywhere-src-{qt}.tar.xz": qt_directories for module in QT_SOURCE_MODULES
    }
    sources[f"pyside-setup-everywhere-src-{pyside}.tar.xz"] = (
        f"{QT_DOWNLOADS}/official_releases/QtForPython/pyside6/PySide6-{pyside}-src",
    )

    with TemporaryDirectory(dir=output.parent) as directory:
        workspace = Path(directory)
        checksums = []
        urls = []
        for name, directories in sources.items():
            url, checksum = download_qt_source(workspace / name, directories)
            checksums.append(f"{checksum}  {name}")
            urls.append(url)

        # Create the staging ZIP outside the private download directory so it
        # inherits the build output directory's Windows permissions.
        with ZipFile(output, "w") as archive:
            for name in sources:
                archive.write(workspace / name, name)
            archive.writestr("SHA256SUMS.txt", "\n".join(checksums) + "\n")
            archive.writestr(
                "SOURCES.txt",
                f"Qt {qt} ({', '.join(QT_SOURCE_MODULES)})\n"
                f"PySide6 and Shiboken {pyside}\n\n"
                "Upstream source archives\n" + "\n".join(urls) + "\n\n"
                "Qt build instructions: https://doc.qt.io/qt-6/windows-building.html\n"
                "PySide6 build instructions: https://doc.qt.io/qtforpython-6/building_from_source/index.html\n",
            )


def stage_notices(app: Path, version: str, ffmpeg_bundle: Path, qt_source: Path) -> None:
    from PySide6.QtCore import qVersion

    qt = qVersion()
    pyside = distribution("PySide6").version
    shiboken = distribution("shiboken6").version
    if shiboken != pyside:
        raise ValueError(f"PySide6 {pyside} and Shiboken {shiboken} must match")
    stage_qt_sources(app, qt, pyside, qt_source)

    packaging_dir = Path(__file__).parent
    licenses = app / "licenses"
    shutil.copytree(ffmpeg_bundle / "licenses", licenses, dirs_exist_ok=True)
    shutil.copytree(packaging_dir / "licenses", licenses, dirs_exist_ok=True)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", licenses / "Python-LICENSE.txt")

    for name in ("Pillow", "platformdirs", "PyInstaller"):
        package = distribution(name)
        for file in package.files or ():
            if "licenses" in file.parts and file.parts[0].endswith(".dist-info"):
                destination = licenses / name / file.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(package.locate_file(file), destination)

    notices = (packaging_dir / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    (app / "THIRD_PARTY_NOTICES.md").write_text(
        f"{notices}\n## Bundled versions\n\n"
        f"- IC2V {version}\n- Qt {qt}\n- PySide6 and Shiboken {pyside}\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    stage_notices(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]))
