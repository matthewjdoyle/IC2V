"""Build IC2V example image collections and stitch demo videos/GIFs with IC2V.

Usage:
    python examples/build_examples.py
    python examples/build_examples.py --images-only
    python examples/build_examples.py --videos-only
    python examples/build_examples.py --scene 03_prague_night_traffic
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

EXAMPLES_DIR = Path(__file__).resolve().parent
REPO_ROOT = EXAMPLES_DIR.parent
IMAGES_ROOT = EXAMPLES_DIR / "images"
OUTPUTS_ROOT = EXAMPLES_DIR / "outputs"

if str(EXAMPLES_DIR) not in sys.path:
    sys.path.insert(0, str(EXAMPLES_DIR))

from scenes import ExampleScene, SCENES, SCENES_BY_SLUG  # noqa: E402


def resolve_ffmpeg(explicit: str | None) -> str | None:
    """Locate FFmpeg via explicit argument, PATH, or optional imageio-ffmpeg."""
    if explicit:
        return explicit
    on_path = shutil.which("ffmpeg")
    if on_path:
        return on_path
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def prepare_scene_images(scene: ExampleScene) -> Path:
    """Render procedural frames or verify a curated static photo collection."""
    target_dir = IMAGES_ROOT / scene.slug

    if scene.render_frame is None:
        if not target_dir.is_dir():
            raise FileNotFoundError(
                f"Curated photo collection not found: {target_dir}"
            )
        files = sorted(p for p in target_dir.iterdir() if p.is_file())
        total_bytes = sum(p.stat().st_size for p in files)
        print(
            f"  [images] {scene.slug}: using {len(files)} curated photos "
            f"({scene.size[0]}x{scene.size[1]}) -> {format_size(total_bytes)}"
        )
        return target_dir

    target_dir.mkdir(parents=True, exist_ok=True)
    for stale in target_dir.glob("*.png"):
        stale.unlink(missing_ok=True)

    digits = max(2, len(str(scene.frame_count)))
    t0 = time.perf_counter()
    total_bytes = 0

    for idx in range(scene.frame_count):
        img = scene.render_frame(idx, scene.frame_count)
        frame_path = target_dir / f"frame_{idx + 1:0{digits}d}.png"
        img.save(frame_path, format="PNG", optimize=True)
        total_bytes += frame_path.stat().st_size

    elapsed = time.perf_counter() - t0
    print(
        f"  [images] {scene.slug}: {scene.frame_count} frames "
        f"({scene.size[0]}x{scene.size[1]}) -> {format_size(total_bytes)} in {elapsed:.2f}s"
    )
    return target_dir


def stitch_scene_outputs(scene: ExampleScene, ffmpeg_path: str | None) -> list[Path]:
    """Invoke the IC2V CLI to build every configured video/GIF output for a scene."""
    source_dir = IMAGES_ROOT / scene.slug
    if not source_dir.is_dir():
        raise FileNotFoundError(
            f"Image directory not found: {source_dir}. Run without --videos-only first."
        )

    OUTPUTS_ROOT.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    src_dir = str(REPO_ROOT / "src")
    existing_pypath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_pypath}" if existing_pypath else src_dir

    created: list[Path] = []
    for fmt in scene.output_formats:
        output_path = OUTPUTS_ROOT / f"{scene.slug}.{fmt}"

        cmd = [
            sys.executable,
            "-m",
            "ic2v",
            "convert",
            str(source_dir),
            "--output",
            str(output_path),
            "--fps",
            scene.fps_label,
        ]
        if ffmpeg_path:
            cmd += ["--ffmpeg", ffmpeg_path]

        # Retry briefly if Windows antivirus/indexer transiently holds a newly staged file
        last_detail = ""
        elapsed = 0.0
        for attempt in range(1, 4):
            output_path.unlink(missing_ok=True)
            t0 = time.perf_counter()
            result = subprocess.run(cmd, env=env, capture_output=True, text=True)
            elapsed = time.perf_counter() - t0
            if result.returncode == 0:
                break
            last_detail = (result.stderr or result.stdout).strip()
            if "WinError 5" in last_detail and attempt < 3:
                time.sleep(0.5)
                continue
            raise RuntimeError(
                f"IC2V failed for {scene.slug}.{fmt} (exit {result.returncode}):\n{last_detail}"
            )

        size_str = format_size(output_path.stat().st_size)
        print(
            f"  [ic2v]   {output_path.name} ({scene.fps_label} fps, {scene.duration_seconds:.1f}s) "
            f"-> {size_str} in {elapsed:.2f}s"
        )
        created.append(output_path)

    return created


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build example image collections and IC2V demo videos/GIFs."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--images-only",
        action="store_true",
        help="Only render procedural image frames; skip IC2V encoding.",
    )
    mode.add_argument(
        "--videos-only",
        action="store_true",
        help="Only run IC2V on existing image frames; skip frame rendering.",
    )
    parser.add_argument(
        "--scene",
        action="append",
        choices=list(SCENES_BY_SLUG.keys()),
        help="Build only the specified scene slug (may be repeated).",
    )
    parser.add_argument(
        "--ffmpeg",
        default=None,
        help="Optional explicit FFmpeg executable path passed to IC2V.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    selected = tuple(SCENES_BY_SLUG[s] for s in args.scene) if args.scene else SCENES
    ffmpeg_path = None if args.images_only else resolve_ffmpeg(args.ffmpeg)

    print(f"Building {len(selected)} IC2V example set(s) in {EXAMPLES_DIR}")
    for scene in selected:
        print(f"\n== {scene.title} ({scene.slug}) — {scene.style} @ {scene.fps_label} fps ==")
        if not args.videos_only:
            prepare_scene_images(scene)
        if not args.images_only:
            stitch_scene_outputs(scene, ffmpeg_path)

    print("\nDone.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
