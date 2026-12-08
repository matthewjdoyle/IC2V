"""Exercise real HEIF bytes without requiring an HEVC encoder in the runtime."""

from pathlib import Path
import shutil

from PIL import Image
import pytest
from typer.testing import CliRunner

from ic2v.cli import app
from ic2v.collection import ConversionError, discover, inspect, prepare
from ic2v.service import NestedMode, plan_collections


FIXTURES = Path(__file__).parent / "fixtures" / "heif"


@pytest.mark.parametrize("extension", [".heic", ".HEIC", ".heif", ".HEIF"])
def test_heif_extensions_and_mixed_natural_order(tmp_path, extension):
    shutil.copyfile(FIXTURES / "red.heic", tmp_path / f"frame2{extension}")
    Image.new("RGB", (32, 24)).save(tmp_path / "frame10.jpg")
    Image.new("RGB", (32, 24)).save(tmp_path / "frame1.png")
    (tmp_path / "ignored.dng").touch()
    assert [path.name for path in discover(tmp_path)] == ["frame1.png", f"frame2{extension}", "frame10.jpg"]
    assert len(inspect(discover(tmp_path), None, True, lambda _: None).paths) == 3


@pytest.mark.parametrize("name,size,pixel", [
    ("red", (32, 24), (255, 0, 0)),
    ("portrait", (24, 32), (255, 255, 0)),
    ("mirrored", (32, 24), (0, 255, 0)),
    ("tiled", (128, 64), (0, 0, 255)),
    ("ten-bit", (32, 24), (255, 0, 0)),
    ("primary-second", (32, 24), (0, 255, 0)),
])
def test_heif_normalization_uses_displayed_primary_image(tmp_path, name, size, pixel):
    collection = inspect([FIXTURES / f"{name}.heic"], None, True, lambda _: None)
    assert collection.dimensions == [size]
    assert collection.canvas == size
    prepare(collection, tmp_path, (0, 0, 0), "contain")
    outputs = list(tmp_path.glob("*.png"))
    assert len(outputs) == 1
    with Image.open(outputs[0]) as frame:
        assert frame.mode == "RGB"
        assert frame.size == size
        assert all(abs(actual - expected) <= 3 for actual, expected in zip(frame.getpixel((2, 2)), pixel))


@pytest.mark.parametrize("truncated", [False, True])
def test_unreadable_heif_names_file_during_inspection_and_preparation(tmp_path, truncated):
    source = tmp_path / "broken.heic"
    shutil.copyfile(FIXTURES / "red.heic", source)
    collection = inspect([source], None, True, lambda _: None)
    source.write_bytes(source.read_bytes()[:-25] if truncated else b"not HEIF")
    with pytest.raises(ConversionError, match="broken.heic"):
        inspect([source], None, True, lambda _: None)
    with pytest.raises(ConversionError, match="broken.heic"):
        prepare(collection, tmp_path, (0, 0, 0), "contain")


def test_heif_in_all_folder_modes(tmp_path):
    nested = tmp_path / "scene2"
    nested.mkdir()
    shutil.copyfile(FIXTURES / "red.heic", tmp_path / "frame1.HEIC")
    shutil.copyfile(FIXTURES / "portrait.heic", nested / "frame2.heif")
    assert [job.frame_count for job in plan_collections([tmp_path], NestedMode.DIRECT)] == [1]
    flattened = plan_collections([tmp_path], NestedMode.FLATTEN)
    assert [path.name for path in flattened[0].paths] == ["frame1.HEIC", "frame2.heif"]
    assert [job.frame_count for job in plan_collections([tmp_path], NestedMode.SEPARATE)] == [1, 1]


@pytest.mark.integration
@pytest.mark.parametrize("mixed", [False, True])
def test_real_heif_cli_conversion(tmp_path, ffmpeg, mixed):
    frames = tmp_path / "photos"
    frames.mkdir()
    shutil.copyfile(FIXTURES / "red.heic", frames / "frame1.HEIC")
    shutil.copyfile(FIXTURES / "primary-second.heic", frames / "frame2.heif")
    if mixed:
        Image.new("RGB", (32, 24), "blue").save(frames / "frame10.png")
    output = tmp_path / "movie.mp4"
    result = CliRunner().invoke(app, ["convert", str(frames), "-o", str(output),
                                     "--fps", "6", "--ffmpeg", ffmpeg])
    assert result.exit_code == 0, result.output
    from test_integration import decode_rgb_frames
    decoded = decode_rgb_frames(ffmpeg, output)
    frame_bytes = 32 * 24 * 3
    assert len(decoded) == frame_bytes * (3 if mixed else 2)
    pixels = [decoded[index * frame_bytes:index * frame_bytes + 3] for index in range(3 if mixed else 2)]
    assert pixels[0][0] > 220 and pixels[0][1] < 20
    assert pixels[1][1] > 220 and pixels[1][0] < 20
    if mixed:
        assert pixels[2][2] > 220 and pixels[2][0] < 20


@pytest.mark.integration
def test_real_heif_batch(tmp_path, ffmpeg):
    photos = tmp_path / "collections" / "iphone"
    photos.mkdir(parents=True)
    shutil.copyfile(FIXTURES / "portrait.heic", photos / "frame1.heic")
    output = tmp_path / "videos"
    result = CliRunner().invoke(app, ["batch", str(photos.parent), "--output-dir", str(output),
                                     "--fps", "6", "--ffmpeg", ffmpeg])
    assert result.exit_code == 0, result.output
    from test_integration import decode_rgb_frames
    assert len(decode_rgb_frames(ffmpeg, output / "iphone.mp4")) == 24 * 32 * 3
