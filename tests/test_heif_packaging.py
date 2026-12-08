"""Protect the decoder-only desktop dependency boundary."""

import importlib.util
import io
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest


packaging_dir = Path(__file__).resolve().parent.parent / "packaging"
spec = importlib.util.spec_from_file_location("ic2v_heif_bundle", packaging_dir / "heif_bundle.py")
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)


def _load_build_heif():
    sys.path.insert(0, str(packaging_dir))
    try:
        build_spec = importlib.util.spec_from_file_location("ic2v_build_heif", packaging_dir / "build-heif.py")
        module = importlib.util.module_from_spec(build_spec)
        build_spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(packaging_dir))


def inventory(**updates):
    return {"libheif": "1.23.7", "encoders": {"mask": "mask"},
            "decoders": {"libde265": "libde265 HEVC decoder, version 1.1.3"}, **updates}


def test_desktop_accepts_current_decoder_only_inventory():
    bundle.validate_inventory(inventory(), "1.9.0+ic2v.1")


@pytest.mark.parametrize("info,version", [
    (inventory(), "1.9.0"),
    (inventory(libheif="1.23.4"), "1.9.0+ic2v.1"),
    (inventory(decoders={}), "1.9.0+ic2v.1"),
    (inventory(encoders={"x265": "x265"}), "1.9.0+ic2v.1"),
])
def test_desktop_rejects_upstream_wheels_old_libraries_and_encoders(info, version):
    with pytest.raises(ValueError):
        bundle.validate_inventory(info, version)


def test_desktop_requires_both_shared_libraries_and_rejects_image_encoder():
    bundle.validate_binaries(["heif-123.dll", "libde265-456.dll", "ffmpeg.exe"])
    with pytest.raises(ValueError, match="missing"):
        bundle.validate_binaries(["heif-123.dll"])
    with pytest.raises(ValueError, match="missing"):
        bundle.validate_binaries(["_pillow_heif.cpython-313.so", "libde265.so.0"])
    with pytest.raises(ValueError, match="encoder"):
        bundle.validate_binaries(["heif-123.dll", "libde265-456.dll", "libx265.dll"])


@pytest.mark.parametrize("prefix", ["pillow_heif.dist-info/licenses", "pillow_heif.dist-info"])
def test_stage_heif_notices_supports_both_dist_info_license_layouts(tmp_path, monkeypatch, prefix):
    site = tmp_path / "site"
    rel_files = [Path(prefix) / name for name in ("LICENSE-libheif.txt", "LICENSE-libde265.txt")]
    for rel in rel_files:
        target = site / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rel.name, encoding="utf-8")

    fake_dist = SimpleNamespace(files=rel_files, locate_file=lambda rel: site / rel)
    monkeypatch.setattr(bundle, "validate_decoder", lambda: inventory())
    monkeypatch.setattr(bundle, "distribution", lambda _name: fake_dist)

    source_zip = tmp_path / "IC2V-heif-source.zip"
    source_zip.write_bytes(b"zip-bytes")
    app_dir = tmp_path / "app"
    bundle.stage_heif_notices(app_dir, source_zip)

    assert (app_dir / "licenses/HEIF/LICENSE-libheif.txt").read_text(encoding="utf-8") == "LICENSE-libheif.txt"
    assert (app_dir / "licenses/HEIF/LICENSE-libde265.txt").read_text(encoding="utf-8") == "LICENSE-libde265.txt"
    assert (app_dir / "sources/IC2V-heif-source.zip").is_file()


def test_download_sources_removes_partial_file_on_checksum_mismatch(tmp_path, monkeypatch):
    build_heif = _load_build_heif()
    monkeypatch.setattr(
        build_heif,
        "SOURCES",
        {"sample": {"url": "https://example.invalid/sample.tar.gz", "sha256": "0" * 64}},
    )
    monkeypatch.setattr(build_heif, "urlopen", lambda _url, timeout=60: io.BytesIO(b"corrupt"))

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        build_heif.download_sources(tmp_path)

    assert list(tmp_path.iterdir()) == []
