# Third-party notices

**HEIF photo decoding** uses a decoder-only build of pillow-heif with shared
libheif and libde265 libraries. See `HEIF-NOTICES.md`, `licenses/HEIF`, and
`sources/IC2V-heif-source.zip` for licenses, matching sources, and replacement
instructions. The same source ZIP is available alongside release installers.

**FFmpeg** runs as a separate executable. The Windows release build uses
FFmpeg and x264 under GPL version 2 or later, libvpx under its BSD license
and patent grant, zlib under the zlib license, and MinGW-w64's Winpthreads
under its own license. The `licenses` directory contains their license texts.
The `IC2V-ffmpeg-source.tar.gz` archive includes the upstream sources used for
the build, the build script, and the SHA-256 of the bundled FFmpeg executable.

**Qt and Qt for Python (PySide6 and Shiboken)** are used under LGPL version 3.
They are distributed as shared libraries. You may replace those libraries
and reverse engineer IC2V to debug your modifications to them. The `licenses`
directory contains copies of the LGPL and GPL. The `IC2V-qt-source.zip`
archive contains matching Qt module sources and the PySide6 and Shiboken
sources, including their upstream license and attribution files.

**Python, Pillow, platformdirs, and PyInstaller** are distributed under
their respective licenses in the `licenses` directory. See `BUILD_INFO.txt`
for the Python and package versions used to build IC2V.

## Get the matching sources

Download the source archives from the same release or Actions artifact as
your installer. Use the accompanying `SHA256SUMS.txt` to verify the downloads.
The Qt archive also records the upstream download URLs and checksums for its
contents.

## Replace the Qt libraries on Windows

1. Exit IC2V, including any running tray instance. Open the installation
   directory and back up `_internal\PySide6` and `_internal\shiboken6`. The
   default installation directory is `%LOCALAPPDATA%\Programs\IC2V`.
2. Build your modified libraries for Windows x64 with an MSVC-compatible
   toolchain. Use the Qt and PySide6 versions listed in this file and the
   Python version in `BUILD_INFO.txt` to match the installed ABI. The source
   archive includes links to the Qt and PySide6 build instructions.
3. Replace the modified Qt DLLs in `_internal\PySide6` and any corresponding
   plugins in its `plugins` subdirectories. For changes to the Python
   bindings, replace the matching files in `_internal\PySide6` and
   `_internal\shiboken6`, preserving their names and relative paths.
4. Launch `IC2V.exe` from the installation directory. To restore the original
   files, exit IC2V and copy back the saved directories.
