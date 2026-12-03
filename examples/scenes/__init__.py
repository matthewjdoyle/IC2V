"""Example collection registry and procedural scene generators for IC2V demos."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from PIL import Image

from . import paper_lighthouse, pixel_campfire


@dataclass(frozen=True)
class ExampleScene:
    """Metadata and optional procedural renderer for one IC2V example collection."""

    slug: str
    title: str
    style: str
    fps: float
    frame_count: int
    size: tuple[int, int]
    output_formats: tuple[str, ...]
    summary: str
    render_frame: Callable[[int, int], Image.Image] | None = None

    @property
    def duration_seconds(self) -> float:
        return self.frame_count / self.fps

    @property
    def fps_label(self) -> str:
        return f"{self.fps:g}"


SCENES: tuple[ExampleScene, ...] = (
    ExampleScene(
        slug="01_pixel_campfire_6fps",
        title="Midnight Pixel Campfire",
        style="16-bit Pixel Art Diorama",
        fps=6,
        frame_count=18,
        size=(640, 400),
        output_formats=("gif", "mp4"),
        summary=(
            "Crisp 160x100 pixel-art twilight scene upscaled 4x with Bayer-dithered sky bands, "
            "a flickering stone-ringed campfire, rising embers, a glowing canvas tent, and a "
            "blinking fireside cat. Crafted for classic 6 fps sprite cadence."
        ),
        render_frame=pixel_campfire.render_frame,
    ),
    ExampleScene(
        slug="02_paper_lighthouse_12fps",
        title="Paper-Cut Coastal Lighthouse",
        style="Mid-Century Paper-Cut / Risograph",
        fps=12,
        frame_count=36,
        size=(720, 480),
        output_formats=("gif", "mp4"),
        summary=(
            "Supersampled layered paper-cut shadowbox with soft drop shadows and fibrous grain: "
            "a rotating volumetric lighthouse beam, parallax ocean swells, a wave-riding sailboat, "
            "drifting clouds, and gliding seabirds at classic 12 fps animation timing."
        ),
        render_frame=paper_lighthouse.render_frame,
    ),
    ExampleScene(
        slug="03_prague_night_traffic",
        title="Prague Night Traffic",
        style="Long-Exposure Night Photography",
        fps=2.5,
        frame_count=7,
        size=(780, 520),
        output_formats=("gif", "mp4", "webm"),
        summary=(
            "Real long-exposure night photographs of traffic passing Prague's National Theatre "
            "over wet cobblestones as the signal turns from red to green. Downsized to 780x520 "
            "JPEGs and stitched at a custom 2.5 fps timelapse cadence (0.40s per frame)."
        ),
        render_frame=None,
    ),
)

SCENES_BY_SLUG: dict[str, ExampleScene] = {scene.slug: scene for scene in SCENES}
