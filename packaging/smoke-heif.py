"""Convert real HEIF photos with a frozen app and no development tools on PATH."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import imageio_ffmpeg


def smoke(executable: Path, output: Path):
    if output.exists():
        raise FileExistsError(f"Smoke test output already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    fixtures = Path(__file__).resolve().parent.parent / "tests/fixtures/heif"
    env = dict(os.environ)
    if sys.platform == "win32":
        system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        env["PATH"] = os.pathsep.join([str(system_root / "System32"), str(system_root)])
    else:
        env["PATH"] = "/usr/bin:/bin"
    env["QT_QPA_PLATFORM"] = "offscreen"
    for variable in ("PYTHONPATH", "PYTHONHOME", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "LIBHEIF_PLUGIN_PATH", "IMAGEIO_FFMPEG_EXE"):
        env.pop(variable, None)
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    with TemporaryDirectory(prefix="ic2v-heif-smoke-") as temporary:
        source = Path(temporary)
        for fixture, name in (("red.heic", "photo1.HEIC"), ("portrait.heic", "photo2.heif"),
                              ("primary-second.heic", "photo10.heic")):
            shutil.copyfile(fixtures / fixture, source / name)
        subprocess.run([str(executable.resolve()), "--smoke-test", str(source), str(output.resolve())],
                       env=env, check=True, timeout=120, **flags)
    decoded = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", str(output),
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "-fps_mode", "passthrough", "-"],
                             check=True, capture_output=True, timeout=30, **flags).stdout
    frame_bytes = 32 * 32 * 3
    if len(decoded) != frame_bytes * 3:
        raise ValueError(f"Expected three 32x32 HEIF frames, received {len(decoded)} decoded bytes")
    center = (16 * 32 + 16) * 3
    red = decoded[center:center + 3]
    green = decoded[2 * frame_bytes + center:2 * frame_bytes + center + 3]
    if red[0] < 220 or red[1] > 20 or green[1] < 220 or green[0] > 20:
        raise ValueError("Packaged HEIF conversion changed primary image selection or frame order")
    print(f"Packaged HEIF smoke test passed: {output}")


if __name__ == "__main__":
    smoke(Path(sys.argv[1]), Path(sys.argv[2]))
