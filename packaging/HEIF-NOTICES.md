# HEIF photo decoder

IC2V desktop packages use pillow-heif 1.9.0+ic2v.1 (BSD-3-Clause) with
libheif 1.23.7 and libde265 1.1.3 (LGPL-3.0). These native libraries are
dynamically linked and replaceable. No x265 or other GPL image encoder is
included in this decoder build. FFmpeg is a separate executable with its own
notices. IC2V's own source remains licensed under MIT.

The `licenses/HEIF` directory contains the wrapper and native license texts.
`HEIF_BUILD_INFO.json` records the loaded library versions. The matching
`sources/IC2V-heif-source.zip` contains checksum-pinned upstream sources and
the complete build recipe, including the local version and import-library
adjustments. It is also provided as a release artifact.

To rebuild, extract that archive, install Python 3.11 or later, setuptools,
wheel, CMake, and a C++20 compiler. On Windows use Visual Studio 2022 C++
build tools and delvewheel; on macOS use Xcode command-line tools and delocate;
on Linux use GCC or Clang, auditwheel, and patchelf. Run:

```sh
python packaging/build-heif.py --source-dir sources --install
```

You may modify and replace the LGPL libraries and reverse engineer IC2V to
debug those modifications. Exit IC2V and back up its decoder extension and
shared libraries before replacing them. Windows/Linux store these under
`_internal`; macOS stores them under `IC2V.app/Contents/Frameworks`. Preserve
the filenames and relative paths, including the wheel repair tool's library
directory. Build replacements with compatible Python and native ABIs. Restore
the backups to undo a replacement.
