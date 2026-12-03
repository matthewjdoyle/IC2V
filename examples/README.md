# IC2V Showcase Examples

A self-contained demonstration using IC2V across three distinct visual styles, image formats (PNG and JPEG), and framerates (6, 12, and 2.5 fps).

The first two collections are generated purely in Python with Pillow (`PIL`). The third collection uses real long-exposure night photographs of Prague downsized for compact demo playback on github.

## Showcase Overview

| Collection                                                       | Visual Style                      |  Target FPS | Frames & Format | Resolution | IC2V Outputs                                                                                                                           |
| ---------------------------------------------------------------- | --------------------------------- | ----------: | --------------- | ---------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| [`01_pixel_campfire_6fps`](images/01_pixel_campfire_6fps/)       | 16-bit Pixel Art Diorama          |   **6 fps** | 18 PNGs (3.0s)  | 640×400    | [GIF](outputs/01_pixel_campfire_6fps.gif) · [MP4](outputs/01_pixel_campfire_6fps.mp4)                                                  |
| [`02_paper_lighthouse_12fps`](images/02_paper_lighthouse_12fps/) | Mid-Century Paper-Cut / Risograph |  **12 fps** | 36 PNGs (3.0s)  | 720×480    | [GIF](outputs/02_paper_lighthouse_12fps.gif) · [MP4](outputs/02_paper_lighthouse_12fps.mp4)                                            |
| [`03_prague_night_traffic`](images/03_prague_night_traffic/)     | Long-Exposure Night Photography   | **2.5 fps** | 7 JPEGs (2.8s)  | 780×520    | [GIF](outputs/03_prague_night_traffic.gif) · [MP4](outputs/03_prague_night_traffic.mp4) · [WebM](outputs/03_prague_night_traffic.webm) |

---

### 1. Midnight Pixel Campfire — `6 fps`

![Midnight Pixel Campfire (6 fps)](outputs/01_pixel_campfire_6fps.gif)

Rendered natively on a `160×100` pixel grid with 4×4 Bayer ordered dithering and upscaled 4× with nearest-neighbor sampling (`640×400`). Features twinkling stars, a moonlit alpine ridgeline, a glowing canvas tent, crackling multi-tier flames with rising embers and smoke wisps, and a blinking fireside cat. Scene produced by Gemini Neon.

---

### 2. Paper-Cut Coastal Lighthouse — `12 fps`

![Paper-Cut Coastal Lighthouse (12 fps)](outputs/02_paper_lighthouse_12fps.gif)

Supersampled 2× (`1440×960` → `720×480`) layered paper-cut shadowbox with soft offset drop shadows and subtle warm paper grain. Scene produced by Gemini Neon.

---

### 3. Prague Night Traffic — `2.5 fps`

![Prague Night Traffic (2.5 fps)](outputs/03_prague_night_traffic.gif)

Seven locked-frame long-exposure night photographs of cars streaking past Prague's National Theatre over wet cobblestones as the traffic light turns from red to green. Downsized cleanly from 3:2 DSLR originals to `780×520` progressive JPEGs and encoded at a custom decimal framerate of **2.5 fps** (`0.40s` per photo — exact 40cs GIF timing and a crisp 2.8s timelapse) across GIF, MP4, and WebM.

---

## Regenerating Frames and Outputs

Run the example build script from the repository root (requires Python 3.11+, Pillow, IC2V, and FFmpeg):

```sh
# Regenerate procedural frames and re-encode all IC2V outputs
python examples/build_examples.py

# Render only the procedural static image sets
python examples/build_examples.py --images-only

# Re-stitch only the IC2V videos/GIFs from existing example image folders
python examples/build_examples.py --videos-only

# Rebuild a single collection
python examples/build_examples.py --scene 03_prague_night_traffic
```

You can also drag any folder inside `examples/images/` directly onto `ic2v-gui` to try the desktop app interactively.
