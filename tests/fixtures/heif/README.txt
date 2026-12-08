These small HEVC/HEIF files contain synthetic solid colors and color quadrants
created for IC2V. They contain no camera photos or personal metadata and are
covered by the repository's MIT license. generate.py records their provenance
and can regenerate them with the upstream pillow-heif 1.9.0 encoder.

red.heic: 32x24 red, 8 bit.
portrait.heic: stored 32x24 quadrants, orientation 6; displayed 24x32.
mirrored.heic: stored 32x24 quadrants, orientation 2; displayed 32x24.
tiled.heic: 128x64 blue, two 64x64 tiles.
primary-second.heic: two 32x24 images; the second (green) image is primary.
ten-bit.heic: 32x24 red, 10-bit HEVC.

Tests use these existing bytes and do not encode HEIF or download fixtures.
