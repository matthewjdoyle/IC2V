# IC2V

Image Collection 2 Video converts folders of images into MP4, WebM, MOV, or
animated GIF files using FFmpeg. Process one collection or a batch on Windows,
macOS, and Linux.

## Installation

### Windows x64 installer

Download `IC2V-windows-x64-setup.exe` under **Assets** on
[GitHub Releases](https://github.com/matthewjdoyle/IC2V/releases).

The installer includes Python, FFmpeg, and the desktop app. It installs for the
current user and runs offline once downloaded. The release includes matching
FFmpeg and Qt source archives and SHA-256 checksums. Unsigned previews are
labelled as prereleases. Windows may show a publisher or SmartScreen warning
when opening a preview.

### Run from source

From a checkout of this repository, install the command-line tools with
Python 3.11 or later.

```sh
pip install .
ic2v --help
```

Install FFmpeg separately and make sure `ffmpeg -version` works:

- Windows: install an FFmpeg build and add its `bin` directory to your user PATH.
- macOS: if you use Homebrew, run `brew install ffmpeg`.
- Linux: install your distribution's `ffmpeg` package, for example `sudo apt install ffmpeg` on Debian/Ubuntu.

You can also supply `--ffmpeg "path/to/ffmpeg"` to either command. The build
must include `libx264` for MP4/MOV, `libvpx-vp9` for WebM, or `gif` for GIF.
IC2V checks the selected encoder before processing. It does not download FFmpeg.

## Desktop application and Windows integration

Install the optional desktop dependencies to run the graphical application
from a development checkout:

```sh
python -m pip install -e ".[desktop]"
ic2v-gui
```

Drop one or more image folders onto the window, or pass folders to
`ic2v-gui` as arguments. Each folder is queued as a separate collection. The
default output is saved beside its source folder as `<folder-name>.mp4`.
Settings, progress, warnings, cancellation, and collision-safe output naming
are available without a terminal. Each row shows its playing time at the chosen
frame rate, and the **Preview** pane plays the selected folder on the output
canvas, with the chosen size, background, and image scaling. Long folders are
previewed from evenly spaced sample frames but keep their real timing.

Only one IC2V window runs at a time. Opening IC2V again, or sending folders to
it, adds them to the open window, including when it is hidden in the system
tray. Folders sent during a conversion are added when the queue finishes. When
the window is hidden, a notification reports the result.

The **Folder contents** setting controls nested folders:

- **This folder only** (default) uses supported images directly inside the
  selected folder.
- **Combine all subfolders** recursively combines supported images into one
  output, ordered naturally by relative folder path and filename.
- **Separate video per folder** recursively creates one output for every folder
  that directly contains supported images. Each output is saved beside its
  frame folder unless you select a common output directory.

The Windows installer creates Start menu and **Send to → IC2V** shortcuts.
Use the Send to shortcut in Explorer to queue one or more folders together.
To build a test installer locally, install Inno Setup 6 and run these commands.

```powershell
python -m pip install -e ".[desktop,build]"
.\packaging\build-windows.ps1
```

The local installer is written to `dist/windows-local/IC2V-windows-x64-setup.exe`.

## Convert a collection

IC2V reads PNG, JPEG, WebP, GIF, BMP, TIFF, and iPhone HEIC/HEIF images. Extensions are
case-insensitive, and a folder can contain a mix of these formats.

HEIC and HEIF photos work in both the command-line and desktop applications,
including batch conversion and nested folders. The desktop app includes its
decoder and needs no additional Windows image extensions or internet access.
Each HEIF file contributes its primary photo as one frame, with rotation and
mirroring applied. Higher bit depths are converted to the existing 8-bit image
pipeline; HDR output, ProRAW/DNG, and Live Photo motion are not included.

```sh
ic2v convert "path/to/images" --output "movie.mp4"
ic2v convert "path/to/images" --output "movie.webm" --fps 12
ic2v convert "path/to/images" --output "movie.mov" --fps 24 --size 1920x1080
ic2v convert "path/to/images" --output "movie.gif" --fps 6 --background white
```

The output extension selects the video or animation format. The command reads
supported images directly inside the input directory. Filenames sort naturally,
so `frame2.jpg` comes before `frame10.png`. The original filename breaks ties.
Each input file contributes one frame.

Without `--fps`, the CLI asks you to choose 6, 12, 24, 30, or a custom positive
decimal FPS. The previous selection is the default, but you must confirm it
each run. A previous custom value is prefilled after selecting Custom. On
first use, 12 is highlighted. An explicit `--fps` skips the prompt and saves
that rate too. Scripts and other noninteractive runs must supply `--fps`.

Preferences are stored per user in `ic2v/preferences.json` under the platform's
configuration directory (typically `%LOCALAPPDATA%` on Windows,
`~/Library/Application Support` on macOS, and `~/.config` on Linux). Missing
preferences use the initial default; damaged preferences cause a warning.
Saving preferences is best effort and never prevents conversion.

## Batch conversion

```sh
ic2v batch "path/to/collections" --output-dir "videos" --format mp4
ic2v batch "path/to/collections" --output-dir "gifs" --format gif --fps 12
```

Each immediate child folder becomes one output named after that folder. For
example, the images in `collections/scene1` produce `videos/scene1.mp4`.
Batch conversion reads images directly inside each child folder. The default
format is MP4. FPS is selected once for the whole batch, and the default
canvas is calculated separately for each collection.

IC2V skips folders without supported images. If a collection fails, IC2V
reports the error and continues with the remaining folders. The final summary
counts successes, skips, and failures. Any failed collection, or no eligible
collections, yields a nonzero exit code. Successful batches return zero.

## Dimensions, formats, and existing files

By default, the canvas uses the maximum image width and maximum image height
in the collection. `--size WIDTHxHEIGHT` sets it explicitly. Images scale to
fit while preserving aspect ratio, and are centered with padding. Mixed source
dimensions produce a warning that padding may appear. An aspect-ratio mismatch
with an explicit canvas also produces a warning.

Padding defaults to black. Use `--background white` or a quoted hex color such
as `--background "#e0e0e0"` to change it. Transparent pixels are composited
onto the same opaque background. Video dimensions are rounded up to even
numbers when necessary; the actual canvas is reported.

| Extension | Encoding preset |
| --- | --- |
| `.mp4` | H.264, CRF 18, medium preset, YUV 4:2:0, fast start |
| `.mov` | H.264, CRF 18, medium preset, YUV 4:2:0, fast start |
| `.webm` | VP9, CRF 30, unconstrained bitrate, YUV 4:2:0 |
| `.gif` | Generated palette, dithering, infinite loop |

GIF delays have centisecond precision, and viewers may impose a minimum delay,
so playback timing can differ from the requested FPS. No audio, transitions,
per-image hold times, or arbitrary FFmpeg arguments are included.

Existing files are preserved. A requested `movie.mp4` becomes `movie-2.mp4`,
then `movie-3.mp4`, using the first available suffix. This also applies to
batch outputs. IC2V validates images, prepares temporary normalized PNGs,
encodes to a temporary file, then publishes to an available name. Failures and
normal cancellation clean up temporary files. The encoded file is staged directly
in the output directory so published videos inherit its access permissions,
including on Windows. A forced process kill or power loss can leave `.ic2v-*`
temporary files or directories behind.

Temporary frames live beside the output and require disk space proportional
to the normalized collection. Image processing holds one frame at a time;
FFmpeg's own memory use depends on the encoder and GIF palette processing.
Errors include the affected image path or FFmpeg's diagnostic output.

## Development

```sh
python -m venv .venv
# Activate .venv using your shell's activation command.
python -m pip install -e ".[test]"
python -m pytest -q
```

Integration tests require FFmpeg on PATH or an `IC2V_TEST_FFMPEG` environment
variable pointing to the executable. They are skipped if neither is present.
CI runs unit and real encoding tests on Windows, macOS, and Linux with Python
3.11 and the latest stable Python. The cross-platform test workflow uses
`imageio-ffmpeg` to provision FFmpeg. The Windows desktop workflow tests the
FFmpeg executable it bundles in the installer.

### Desktop decoder builds

Desktop packaging builds a decoder-only `pillow-heif 1.9.0+ic2v.1` wheel from
checksum-pinned sources, using shared `libheif 1.23.7` and `libde265 1.1.3`
libraries. The build extra supplies CMake and wheel repair tools. Native builds
also require Visual Studio 2022 C++ tools on Windows, Xcode command-line tools
on macOS, or a C++20 compiler on Linux. All desktop build scripts build and
install this wheel before freezing the app; packaging rejects upstream wheels
and unexpected encoders. Source installations use the upstream `pillow-heif`
package and its bundled component licenses.

The decoder's matching sources, recipe, checksums, licenses, and library
replacement instructions are included with each desktop app and release.
See [HEIF decoder notices](packaging/HEIF-NOTICES.md). Tests use committed
synthetic HEIC fixtures and need no HEIC encoder or network access.

## License

IC2V’s code is licensed under the MIT License. Bundled components have their
own licenses. [MIT License](LICENSE) · [Third-party notices](packaging/THIRD_PARTY_NOTICES.md)
