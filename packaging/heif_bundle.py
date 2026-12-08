"""Validate and stage the decoder-only HEIF dependency used by desktop builds."""

import hashlib
import json
import shutil
from importlib.metadata import distribution, version
from pathlib import Path


DECODER_VERSION = "1.9.0+ic2v.1"
SOURCES = json.loads(Path(__file__).with_name("heif-sources.json").read_text(encoding="utf-8"))


def validate_inventory(info: dict, package_version: str) -> None:
    if package_version != DECODER_VERSION:
        raise ValueError(f"Desktop builds require decoder-only pillow-heif {DECODER_VERSION}; "
                         "run packaging/build-heif.py --install first.")
    if info.get("libheif") != SOURCES["libheif"]["version"]:
        raise ValueError(f"Unexpected HEIF decoder library: {info}")
    decoders = info.get("decoders", {})
    if set(decoders) != {"libde265"} or SOURCES["libde265"]["version"] not in decoders["libde265"].split():
        raise ValueError(f"Unexpected HEVC decoder: {decoders}")
    if set(info.get("encoders", {})) - {"mask"}:
        raise ValueError(f"Image encoders must not be bundled: {info['encoders']}")


def validate_decoder() -> dict:
    import pillow_heif

    info = pillow_heif.libheif_info()
    validate_inventory(info, version("pillow-heif"))
    return info


def validate_binaries(paths) -> None:
    names = [Path(path).name.lower() for path in paths]
    if any(any(codec in name for codec in ("x265", "x264", "kvazaar", "rav1e", "svtav1")) for name in names):
        raise ValueError("An unexpected image encoder library was collected in the desktop app")
    for library in ("heif", "de265"):
        if not any(name.startswith((library, "lib" + library))
                   and (name.endswith((".dll", ".dylib")) or ".so" in name)
                   for name in names):
            raise ValueError(f"The packaged application is missing the shared {library} library")


def stage_heif_notices(app: Path, source_archive: Path) -> None:
    """Preserve the wheel's native license files and archive its exact sources."""
    info = validate_decoder()
    if not source_archive.is_file():
        raise FileNotFoundError(f"Missing HEIF corresponding sources: {source_archive}")
    licenses = app / "licenses" / "HEIF"
    licenses.mkdir(parents=True, exist_ok=True)
    package = distribution("pillow-heif")
    copied = []
    for file in package.files or ():
        if not file.parts or not file.parts[0].endswith(".dist-info"):
            continue
        if len(file.parts) >= 3 and file.parts[1] == "licenses":
            relative = Path(*file.parts[2:])
        elif len(file.parts) == 2 and file.parts[1].startswith("LICENSE"):
            relative = Path(file.parts[1])
        else:
            continue
        destination = licenses / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(package.locate_file(file), destination)
        copied.append(destination.name)
    if not {"LICENSE-libheif.txt", "LICENSE-libde265.txt"}.issubset(copied):
        raise ValueError("HEIF native library licenses are missing from the decoder wheel")
    shutil.copyfile(Path(__file__).with_name("HEIF-NOTICES.md"), app / "HEIF-NOTICES.md")
    (app / "HEIF_BUILD_INFO.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    # Also carry the sources inside each app so local installers and DMGs are complete.
    destination = app / "sources" / source_archive.name
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source_archive, destination)
    checksum = hashlib.sha256(destination.read_bytes()).hexdigest()
    destination.with_suffix(".zip.sha256").write_text(
        f"{checksum}  {destination.name}\n", encoding="utf-8")
