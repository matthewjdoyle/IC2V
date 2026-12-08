"""Build current HEIF decoding libraries without GPL image encoders.

Requires a C++20 compiler (Visual Studio 2022 C++ tools on Windows), CMake,
wheel, and the platform wheel-repair tool. Never uses an upstream binary wheel.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile, ZIP_DEFLATED

from heif_bundle import DECODER_VERSION, SOURCES


PACKAGING = Path(__file__).resolve().parent


def run(*args, cwd=None, env=None):
    subprocess.run([str(arg) for arg in args], cwd=cwd, env=env, check=True)


def download_sources(directory: Path) -> dict[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    result = {}
    for name, source in SOURCES.items():
        archive = directory / source["url"].rsplit("/", 1)[1]
        if not archive.exists():
            print(f"Downloading {archive.name}", flush=True)
            partial = archive.with_name(f".{archive.name}.part")
            try:
                with urlopen(source["url"], timeout=60) as response, partial.open("wb") as output:
                    shutil.copyfileobj(response, output)
                if hashlib.sha256(partial.read_bytes()).hexdigest() != source["sha256"]:
                    raise ValueError(f"SHA-256 mismatch for downloaded {archive.name}")
                partial.replace(archive)
            finally:
                partial.unlink(missing_ok=True)
        elif hashlib.sha256(archive.read_bytes()).hexdigest() != source["sha256"]:
            raise ValueError(f"SHA-256 mismatch for {archive}; remove it and retry")
        result[name] = archive
    return result


def cmake(source: Path, prefix: Path, options: list[str], env: dict):
    build = source.parent / f"{source.name}-build"
    configure = ["cmake", "-S", source, "-B", build,
                 f"-DCMAKE_INSTALL_PREFIX={prefix}", f"-DCMAKE_PREFIX_PATH={prefix}",
                 "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_INSTALL_LIBDIR=lib",
                 "-DBUILD_SHARED_LIBS=ON", "-DCMAKE_POLICY_VERSION_MINIMUM=3.5"]
    if sys.platform == "win32":
        configure += ["-G", "Visual Studio 17 2022", "-A", "x64",
                      "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded"]
    else:
        configure += ["-DCMAKE_INSTALL_RPATH=" + ("@loader_path" if sys.platform == "darwin" else "$ORIGIN")]
    run(*configure, *options, env=env)
    run("cmake", "--build", build, "--config", "Release", "--parallel", str(min(os.cpu_count() or 2, 8)), env=env)
    run("cmake", "--install", build, "--config", "Release", env=env)


def build(output: Path, source_dir: Path, install: bool):
    output.mkdir(parents=True, exist_ok=True)
    recipe_files = ("build-heif.py", "heif_bundle.py", "heif-sources.json",
                    "heif-constraints.txt", "HEIF-NOTICES.md")
    recipe = hashlib.sha256(b"".join((PACKAGING / name).read_bytes() for name in recipe_files)).hexdigest()
    record_path = output / f"build-{sys.implementation.cache_tag}-{sysconfig.get_platform()}.json"
    archive_path = output / "IC2V-heif-source.zip"
    if record_path.is_file() and archive_path.is_file():
        record = json.loads(record_path.read_text(encoding="utf-8"))
        wheel = output / record["wheel"]
        if (record["recipe"] == recipe and wheel.is_file()
                and hashlib.sha256(wheel.read_bytes()).hexdigest() == record["wheel_sha256"]
                and hashlib.sha256(archive_path.read_bytes()).hexdigest() == record["source_sha256"]):
            print(f"Using verified cached decoder: {wheel.name}", flush=True)
            if install:
                install_wheel(wheel)
            return archive_path
    archives = download_sources(source_dir)
    # Work outside the checkout path: MSVC and CMake-generated pkg-config files
    # have trouble with parentheses/spaces in some Windows checkout names.
    with tempfile.TemporaryDirectory(prefix="ic2v-heif-") as temporary:
        work = Path(temporary)
        roots = {}
        for name, archive in archives.items():
            extracted = work / name
            extracted.mkdir()
            with tarfile.open(archive) as source:
                source.extractall(extracted, filter="data")
            roots[name] = next(extracted.iterdir())
        prefix = work / "prefix"
        env = dict(os.environ)
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
        env["PKG_CONFIG_LIBDIR"] = str(prefix / "lib" / "pkgconfig")
        env.pop("PKG_CONFIG_PATH", None)
        cmake(roots["libde265"], prefix, ["-DENABLE_SDL=OFF", "-DENABLE_DECODER=OFF",
              "-DENABLE_ENCODER=OFF", "-DENABLE_SHERLOCK265=OFF", "-DBUILD_TESTING=OFF"], env)
        heif_options = ["-DENABLE_PLUGIN_LOADING=OFF", "-DWITH_LIBDE265=ON",
                        "-DWITH_LIBDE265_PLUGIN=OFF", "-DWITH_EXAMPLES=OFF",
                        "-DWITH_GDK_PIXBUF=OFF", "-DBUILD_TESTING=OFF",
                        "-DBUILD_DOCUMENTATION=OFF", "-DWITH_HEADER_COMPRESSION=OFF",
                        "-DWITH_LIBSHARPYUV=OFF", "-DWITH_UNCOMPRESSED_CODEC=OFF",
                        "-DCMAKE_DISABLE_FIND_PACKAGE_JPEG=ON", "-DCMAKE_DISABLE_FIND_PACKAGE_PNG=ON"]
        # Whitelist a single codec, including options introduced upstream later.
        configuration = (roots["libheif"] / "CMakeLists.txt").read_text(encoding="utf-8")
        codecs = re.findall(r"^plugin_option\((\w+)", configuration, re.MULTILINE)
        for codec in codecs:
            if codec != "LIBDE265":
                heif_options += [f"-DWITH_{codec}=OFF", f"-DWITH_{codec}_PLUGIN=OFF"]
        cmake(roots["libheif"], prefix, heif_options, env)
        wrapper = roots["pillow_heif"]
        (wrapper / "pillow_heif" / "_version.py").write_text(
            f'__version__ = "{DECODER_VERSION}"\n', encoding="utf-8")
        # The upstream Windows extension expects the MinGW import-library name.
        # Our MSVC build exports the same ABI through heif.lib instead.
        if sys.platform == "win32":
            shutil.copyfile(prefix / "lib" / "heif.lib", prefix / "lib" / "libheif.lib")
            env["MSYS2_PREFIX"] = str(prefix)
        env["LIBHEIF_ROOT"] = str(prefix)
        for name in ("libheif", "libde265"):
            shutil.copyfile(roots[name] / "COPYING", wrapper / f"LICENSE-{name}.txt")
        (wrapper / "LICENSES_bundled.txt").write_text(
            "IC2V decoder-only build: BSD-3-Clause Python wrapper; dynamically linked "
            "LGPL-3.0 libheif and libde265. No x265 or other GPL image encoder.\n" +
            json.dumps(SOURCES, indent=2) + "\n", encoding="utf-8")
        wheels = work / "wheels"
        run(sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation",
            "--wheel-dir", wheels, wrapper, env=env)
        wheel = next(wheels.glob("*.whl"))
        repaired = work / "repaired"
        repaired.mkdir()
        if sys.platform == "win32":
            run(sys.executable, "-m", "delvewheel", "repair", "--add-path", prefix / "bin",
                "-w", repaired, wheel, env=env)
        elif sys.platform == "darwin":
            env["DYLD_LIBRARY_PATH"] = str(prefix / "lib")
            run(sys.executable, "-m", "delocate.cmd.delocate_wheel", "-w", repaired, wheel, env=env)
        else:
            env["LD_LIBRARY_PATH"] = str(prefix / "lib")
            libc = platform.libc_ver()[1].replace(".", "_")
            run(sys.executable, "-m", "auditwheel", "repair", "--plat",
                f"manylinux_{libc}_{platform.machine()}", "-w", repaired, wheel, env=env)
        wheel = next(repaired.glob("*.whl"))
        destination = output / wheel.name
        shutil.copyfile(wheel, destination)
        wheel = destination
        # Preserve inputs plus the exact recipe and patches needed to reproduce it.
        archive_path = output / "IC2V-heif-source.zip"
        with ZipFile(archive_path, "w", compression=ZIP_DEFLATED) as archive:
            for path in archives.values():
                archive.write(path, "sources/" + path.name)
            for name in recipe_files:
                archive.write(PACKAGING / name, "packaging/" + name)
            archive.writestr("SHA256SUMS.txt", "".join(
                f"{SOURCES[name]['sha256']}  sources/{path.name}\n" for name, path in archives.items()))
            archive.writestr("BUILD_INFO.json", json.dumps({
                "python": sys.version, "platform": sys.platform, "version": DECODER_VERSION,
                "cmake_options": heif_options,
            }, indent=2) + "\n")
        record_path.write_text(json.dumps({
            "recipe": recipe, "wheel": wheel.name,
            "wheel_sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
            "source_sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
        }, indent=2) + "\n", encoding="utf-8")
        if install:
            install_wheel(wheel)
    return archive_path


def install_wheel(wheel: Path):
    run(sys.executable, "-m", "pip", "install", "--no-deps", "--force-reinstall",
        "--constraint", PACKAGING / "heif-constraints.txt", wheel)
    # Use a fresh process so an already loaded upstream DLL cannot pass.
    run(sys.executable, "-c", "from heif_bundle import validate_decoder; print(validate_decoder())",
        cwd=PACKAGING)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=PACKAGING.parent / "build" / "heif")
    parser.add_argument("--source-dir", type=Path, default=PACKAGING.parent / "build" / "heif" / "sources")
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()
    build(args.output.resolve(), args.source_dir.resolve(), args.install)
