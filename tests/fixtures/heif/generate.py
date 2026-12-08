"""Regenerate synthetic, MIT-licensed fixtures using upstream pillow-heif 1.9.0.

Only run in a separate environment with an HEVC encoder. Tests and IC2V's
desktop builds decode the committed files and never need an image encoder.
"""

from array import array
from pathlib import Path

from PIL import Image
import pillow_heif


def generate():
    root = Path(__file__).parent
    pillow_heif.register_heif_opener()
    Image.new("RGB", (32, 24), "red").save(root / "red.heic", quality=-1, chroma=444)
    image = Image.new("RGB", (32, 24), "blue")
    image.paste((255, 0, 0), (0, 0, 16, 12))
    image.paste((0, 255, 0), (16, 0, 32, 12))
    image.paste((255, 255, 0), (0, 12, 16, 24))
    for orientation, name in ((6, "portrait"), (2, "mirrored")):
        exif = Image.Exif()
        exif[0x0112] = orientation
        image.save(root / f"{name}.heic", exif=exif.tobytes(), quality=-1, chroma=444)
    Image.new("RGB", (128, 64), "blue").save(root / "tiled.heic", tile_size=64, quality=-1, chroma=444)
    first = Image.new("RGB", (32, 24), "red")
    first.save(root / "primary-second.heic", save_all=True,
               append_images=[Image.new("RGB", (32, 24), (0, 255, 0))],
               primary_index=1, quality=-1, chroma=444)
    # Little-endian 16-bit RGB input, explicitly encoded as a 10-bit HEVC image.
    data = array("H", [65535, 0, 0] * (32 * 24)).tobytes()
    hdr = pillow_heif.from_bytes("RGB;16", (32, 24), data)
    hdr.save(root / "ten-bit.heic", quality=-1, chroma=444)


if __name__ == "__main__":
    generate()
