#!/usr/bin/env bash
# Build the Windows x64 FFmpeg executable and its corresponding source archive.
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
output="${1:?Usage: bash build-ffmpeg-windows.sh OUTPUT_DIR [SOURCE_ARCHIVE_DIR]}"
cache="${2:-$script_dir/sources}"
mkdir -p -- "$output"
output="$(cd -- "$output" && pwd)"
work="$(mktemp -d /tmp/ic2v-ffmpeg.XXXXXXXX)"
trap 'if [[ $? -ne 0 ]]; then printf "FFmpeg build files retained at %s\n" "$work" >&2; fi' EXIT

source_dir="$work/source"
prefix="$work/prefix"
target=x86_64-w64-mingw32
jobs="${IC2V_BUILD_JOBS:-$(nproc)}"
mkdir -p "$source_dir/sources"

get_source() {
    local name="$1" url="$2" sha256="$3"
    local archive="$source_dir/sources/$name"
    if [[ -f "$cache/$name" ]]; then
        cp -- "$cache/$name" "$archive"
    else
        curl --fail --location --silent --show-error --retry 3 --output "$archive" "$url"
    fi
    printf '%s  %s\n' "$sha256" "$name" >> "$source_dir/SHA256SUMS.txt"
}

ffmpeg=ffmpeg-7.1.6.tar.xz
x264=x264-31e19f92f00c7003fa115047ce50978bc98c3a0d.tar.gz
vpx=libvpx-1.16.0.tar.gz
zlib=zlib-1.3.2.tar.gz
mingw=mingw-w64-12.0.0.tar.gz
get_source "$ffmpeg" "https://ffmpeg.org/releases/$ffmpeg" \
    d1406dea139dba8b99409d78222272fe25fe30cc5dad7e11c70874f45e4ed17f
get_source "$x264" "https://codeload.github.com/mirror/x264/tar.gz/31e19f92f00c7003fa115047ce50978bc98c3a0d" \
    d053c9d86988d6bc78237ca5205865c5ddf99c98ef4cd9927eec8f6d388f6dd9
get_source "$vpx" "https://codeload.github.com/webmproject/libvpx/tar.gz/refs/tags/v1.16.0" \
    7a479a3c66b9f5d5542a4c6a1b7d3768a983b1e5c14c60a9396edc9b649e015c
get_source "$zlib" "https://zlib.net/fossils/$zlib" \
    bb329a0a2cd0274d05519d61c667c062e06990d72e125ee2dfa8de64f0119d16
get_source "$mingw" "https://codeload.github.com/mingw-w64/mingw-w64/tar.gz/refs/tags/v12.0.0" \
    fa41d462041ed72e29a5101049e5991d4aea5c552fd75f7ac0074989fc54ceb7
(cd "$source_dir/sources" && sha256sum --check ../SHA256SUMS.txt)

unpack() {
    mkdir "$work/$2"
    tar -xf "$source_dir/sources/$1" -C "$work/$2" --strip-components=1
}

unpack "$ffmpeg" ffmpeg
unpack "$x264" x264
unpack "$vpx" libvpx
unpack "$zlib" zlib
unpack "$mingw" mingw-w64

winpthreads="$work/mingw-w64/mingw-w64-libraries/winpthreads"

# Restrict pkg-config to the libraries built below, even if the host has FFmpeg libraries.
export PKG_CONFIG_LIBDIR="$prefix/lib/pkgconfig"
unset PKG_CONFIG_PATH
(
    cd "$winpthreads"
    ./configure --prefix="$prefix" --host="$target" --enable-static --disable-shared
    make -j"$jobs"
    make install
)
(
    cd "$work/zlib"
    make -j"$jobs" -f win32/Makefile.gcc PREFIX="$target-" libz.a
    install -Dm644 libz.a "$prefix/lib/libz.a"
    install -Dm644 -t "$prefix/include" zlib.h zconf.h
)
(
    cd "$work/x264"
    ./configure --prefix="$prefix" --host="$target" --cross-prefix="$target-" \
        --enable-static --disable-cli --disable-opencl \
        --extra-cflags="-I$prefix/include" --extra-ldflags="-L$prefix/lib"
    make -j"$jobs"
    make install-lib-static
)
(
    cd "$work/libvpx"
    CROSS="$target-" CFLAGS="-I$prefix/include" LDFLAGS="-L$prefix/lib" \
        ./configure --prefix="$prefix" --target=x86_64-win64-gcc \
        --disable-examples --disable-tools --disable-docs --disable-unit-tests
    make -j"$jobs"
    make install
)
(
    cd "$work/ffmpeg"
    ./configure --arch=x86_64 --target-os=mingw32 --cross-prefix="$target-" \
        --disable-autodetect --disable-doc --disable-debug --disable-ffplay --disable-ffprobe \
        --enable-gpl --enable-libx264 --enable-libvpx --enable-zlib \
        --pkg-config=pkg-config --pkg-config-flags=--static --extra-cflags="-I$prefix/include" \
        --extra-ldflags="-L$prefix/lib -static"
    make -j"$jobs" ffmpeg.exe
)

licenses="$output/licenses"
mkdir -p "$licenses"
install -m644 "$work/ffmpeg/COPYING.GPLv2" "$licenses/FFmpeg-GPL.txt"
install -m644 "$work/ffmpeg/LICENSE.md" "$licenses/FFmpeg-LICENSE.md"
install -m644 "$work/x264/COPYING" "$licenses/x264-COPYING.txt"
install -m644 "$work/libvpx/LICENSE" "$licenses/libvpx-LICENSE.txt"
install -m644 "$work/libvpx/PATENTS" "$licenses/libvpx-PATENTS.txt"
install -m644 "$work/zlib/LICENSE" "$licenses/zlib-LICENSE.txt"
install -m644 "$winpthreads/COPYING" "$licenses/Winpthreads-COPYING.txt"
install -m755 "$work/ffmpeg/ffmpeg.exe" "$output/ffmpeg.exe"
(cd "$output" && sha256sum ffmpeg.exe > ffmpeg.exe.sha256)
cp -- "$output/ffmpeg.exe.sha256" "${BASH_SOURCE[0]}" "$source_dir/"
{
    "$target-gcc" --version
    nasm -v
} > "$source_dir/BUILD_INFO.txt"
tar -czf "$output/IC2V-ffmpeg-source.tar.gz" -C "$source_dir" .

[[ "$work" == /tmp/ic2v-ffmpeg.* ]] && rm -rf -- "$work"
