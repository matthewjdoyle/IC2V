"""Set 2 (12 fps): Mid-century paper-cut / risograph coastal lighthouse shadowbox.

Rendered at 2x supersampling (1440x960) and downsampled with Lanczos filtering
to 720x480. Each depth plane casts a soft offset paper shadow onto the layers
behind it, unified with a subtle warm paper-grain overlay.
"""

from __future__ import annotations

import math
import random
from PIL import Image, ImageChops, ImageDraw, ImageFilter

OUT_W = 720
OUT_H = 480
SS = 2
W = OUT_W * SS
H = OUT_H * SS

# Mid-century risograph coastal palette
SKY_TOP = (247, 232, 206)
SKY_MID = (244, 198, 158)
SKY_LOW = (232, 146, 118)

SUN_CORE = (255, 248, 224)
SUN_HALO = (252, 224, 178)

CLOUD_MAIN = (253, 245, 230)
CLOUD_SHADE = (238, 194, 166)

FAR_HILL = (196, 108, 96)
FAR_HILL_RIM = (218, 134, 118)

CLIFF_MAIN = (46, 76, 86)
CLIFF_LIGHT = (68, 104, 112)
CLIFF_DARK = (30, 52, 62)

TOWER_CREAM = (249, 241, 225)
TOWER_CREAM_SHADE = (224, 212, 192)
TOWER_RED = (214, 70, 56)
TOWER_RED_SHADE = (176, 48, 40)
IRON_DARK = (28, 42, 54)
LANTERN_GLOW = (255, 232, 146)
LANTERN_HOT = (255, 250, 222)
BEAM_GOLD = (255, 248, 212)

WAVE_BACK = (66, 128, 134)
WAVE_BACK_FOAM = (132, 182, 180)
WAVE_MID = (38, 92, 110)
WAVE_MID_FOAM = (118, 172, 182)
WAVE_FRONT = (22, 54, 70)
WAVE_FRONT_FOAM = (88, 142, 156)

BOAT_HULL = (188, 66, 52)
BOAT_HULL_DARK = (146, 44, 38)
BOAT_STRIPE = (248, 238, 218)
SAIL_MAIN = (252, 246, 232)
SAIL_JIB = (242, 216, 168)
MAST_WOOD = (72, 46, 38)
BIRD_INK = (44, 56, 68)
FRAME_MAT = (246, 238, 222)

_CACHED_SKY: Image.Image | None = None
_CACHED_GRAIN: Image.Image | None = None
_CACHED_FRAME_OVERLAY: Image.Image | None = None


def _lerp_color(
    c0: tuple[int, int, int], c1: tuple[int, int, int], f: float
) -> tuple[int, int, int]:
    return (
        int(c0[0] + (c1[0] - c0[0]) * f),
        int(c0[1] + (c1[1] - c0[1]) * f),
        int(c0[2] + (c1[2] - c0[2]) * f),
    )


def _get_sky_backdrop() -> Image.Image:
    global _CACHED_SKY
    if _CACHED_SKY is not None:
        return _CACHED_SKY.copy()

    img = Image.new("RGBA", (W, H), (*SKY_TOP, 255))
    draw = ImageDraw.Draw(img)
    for y in range(H):
        fy = y / (H - 1)
        if fy < 0.45:
            col = _lerp_color(SKY_TOP, SKY_MID, fy / 0.45)
        else:
            col = _lerp_color(SKY_MID, SKY_LOW, min(1.0, (fy - 0.45) / 0.40))
        draw.line([(0, y), (W, y)], fill=(*col, 255))

    # Concentric paper sun halos + crisp sun disc
    sun_x, sun_y = int(W * 0.29), int(H * 0.34)
    halo = Image.new("RGBA", (W, H), (*SUN_HALO, 0))
    hdraw = ImageDraw.Draw(halo)
    for r, alpha in ((230, 34), (175, 52), (128, 76)):
        hdraw.ellipse(
            [sun_x - r, sun_y - r, sun_x + r, sun_y + r],
            fill=(*SUN_HALO, alpha),
        )
    sun_r = 92
    hdraw.ellipse(
        [sun_x - sun_r, sun_y - sun_r, sun_x + sun_r, sun_y + sun_r],
        fill=(*SUN_CORE, 255),
    )
    img.alpha_composite(halo)
    _CACHED_SKY = img
    return img.copy()


def _get_paper_grain() -> Image.Image:
    """Create a subtle, tiled warm paper fiber grain at output resolution."""
    global _CACHED_GRAIN
    if _CACHED_GRAIN is not None:
        return _CACHED_GRAIN

    # Tile a 120x120 deterministic grain patch so PNGs compress cleanly while keeping tactile charm
    tw, th = 120, 120
    rng = random.Random(202602)
    raw = bytearray(tw * th * 3)
    for i in range(0, len(raw), 3):
        v = 128 + rng.randint(-7, 7)
        raw[i] = v
        raw[i + 1] = max(0, min(255, v - 1))
        raw[i + 2] = max(0, min(255, v - 2))
    tile = Image.frombytes("RGB", (tw, th), bytes(raw)).filter(ImageFilter.GaussianBlur(radius=0.5))

    grain = Image.new("RGB", (OUT_W, OUT_H))
    for y in range(0, OUT_H, th):
        for x in range(0, OUT_W, tw):
            grain.paste(tile, (x, y))
    _CACHED_GRAIN = grain
    return grain


def _get_mat_frame() -> Image.Image:
    """Create a museum shadowbox cut-paper border with a soft inner cast shadow."""
    global _CACHED_FRAME_OVERLAY
    if _CACHED_FRAME_OVERLAY is not None:
        return _CACHED_FRAME_OVERLAY

    border = 24  # 12px at final 720x480
    mask = Image.new("L", (W, H), 255)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle(
        [border, border, W - border, H - border],
        radius=16,
        fill=0,
    )

    shadow_alpha = mask.filter(ImageFilter.GaussianBlur(radius=10))
    shadow = Image.new("RGBA", (W, H), (22, 32, 44, 0))
    shadow.putalpha(shadow_alpha.point(lambda a: int(a * 0.34)))

    mat = Image.new("RGBA", (W, H), (*FRAME_MAT, 255))
    mat.putalpha(mask)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    overlay.alpha_composite(shadow, dest=(4, 6))
    overlay.alpha_composite(mat)
    _CACHED_FRAME_OVERLAY = overlay
    return overlay


def _paste_paper_layer(
    canvas: Image.Image,
    layer: Image.Image,
    offset: tuple[int, int] = (0, 10),
    blur: float = 10.0,
    shadow_alpha: float = 0.28,
    shadow_rgb: tuple[int, int, int] = (24, 34, 46),
) -> None:
    """Composite a paper-cut layer with a realistic soft drop shadow."""
    alpha = layer.getchannel("A")
    blurred = alpha.filter(ImageFilter.GaussianBlur(radius=blur))
    scaled = blurred.point(lambda a: int(a * shadow_alpha))
    shadow = Image.new("RGBA", (W, H), (*shadow_rgb, 0))
    shadow.putalpha(scaled)
    canvas.alpha_composite(shadow, dest=offset)
    canvas.alpha_composite(layer)


def _composite_blurred_light(
    canvas: Image.Image, alpha_mask: Image.Image, rgb: tuple[int, int, int], blur_radius: float
) -> None:
    """Blur an alpha-only mask onto a pure RGB light sheet to avoid dark premultiply fringes."""
    blurred = alpha_mask.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    light_layer = Image.new("RGBA", (W, H), (*rgb, 0))
    light_layer.putalpha(blurred)
    canvas.alpha_composite(light_layer)


def _draw_cloud_shape(
    draw: ImageDraw.ImageDraw, cx: float, cy: float, scale: float
) -> None:
    puffs = (
        (-54, 6, 30),
        (-22, -10, 38),
        (16, -6, 34),
        (48, 8, 26),
    )
    base_y = cy + 28 * scale
    draw.rounded_rectangle(
        [cx - 82 * scale, cy + 4 * scale, cx + 76 * scale, base_y + 4 * scale],
        radius=int(16 * scale),
        fill=(*CLOUD_SHADE, 255),
    )
    for px, py, pr in puffs:
        r = pr * scale
        draw.ellipse(
            [cx + px * scale - r, cy + py * scale - r, cx + px * scale + r, cy + py * scale + r],
            fill=(*CLOUD_MAIN, 255),
        )
    draw.rounded_rectangle(
        [cx - 82 * scale, cy + 2 * scale, cx + 76 * scale, base_y - 2 * scale],
        radius=int(14 * scale),
        fill=(*CLOUD_MAIN, 255),
    )


def _draw_clouds(canvas: Image.Image, t: float) -> None:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    clouds = (
        (0.14, 0.19, 1.05, 1),
        (0.56, 0.15, 0.85, 1),
        (0.84, 0.27, 0.72, 1),
    )
    for x_frac, y_frac, sc, speed in clouds:
        x_base = ((x_frac + t * speed) % 1.0) * W
        cy = y_frac * H
        for shift in (-W, 0, W):
            cx = x_base + shift
            if -220 < cx < W + 220:
                _draw_cloud_shape(draw, cx, cy, sc)
    _paste_paper_layer(
        canvas, layer, offset=(0, 8), blur=8.0, shadow_alpha=0.14, shadow_rgb=(176, 112, 92)
    )


def _draw_far_headland(canvas: Image.Image) -> None:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    pts: list[tuple[float, float]] = [(0, H)]
    for x in range(0, W + 16, 16):
        xf = x / W
        ridge = (
            H * 0.61
            - 118 * math.exp(-((xf - 0.14) / 0.24) ** 2)
            - 78 * math.exp(-((xf - 0.44) / 0.20) ** 2)
            - 54 * math.exp(-((xf - 0.82) / 0.22) ** 2)
        )
        pts.append((x, ridge))
    pts.append((W, H))
    draw.polygon(pts, fill=(*FAR_HILL, 255))
    draw.line(pts[1:-1], fill=(*FAR_HILL_RIM, 255), width=6)
    _paste_paper_layer(
        canvas, layer, offset=(0, 10), blur=10.0, shadow_alpha=0.22, shadow_rgb=(120, 62, 62)
    )


def _draw_lighthouse_and_cliff(canvas: Image.Image, t: float) -> None:
    tau = 2.0 * math.pi
    beam_angle = tau * t

    lx = int(W * 0.745)
    ly = int(H * 0.285)

    # --- 1. Sweeping Volumetric Lighthouse Beam (clean pure-gold alpha mask, zero dark fringe!) ---
    beam_mask = Image.new("L", (W, H), 0)
    bdraw = ImageDraw.Draw(beam_mask)

    for offset_rad in (0.0, math.pi):
        ang = beam_angle + offset_rad
        side = math.cos(ang)
        depth = math.sin(ang)
        reach = 1150 * abs(side) + 90
        direction = 1.0 if side >= 0 else -1.0
        tilt_y = 65 + 48 * depth
        spread = 148 + 50 * max(0.0, depth)

        strength = 0.28 + 0.20 * (1.0 - abs(depth)) + 0.12 * max(0.0, depth)
        end_x = lx + direction * reach
        end_y = ly + tilt_y

        for frac, alpha_mul in ((1.0, 0.32), (0.66, 0.56), (0.36, 0.80)):
            poly = [
                (lx, ly - 10),
                (end_x, end_y - spread * frac),
                (end_x, end_y + spread * frac),
                (lx, ly + 10),
            ]
            # Draw maximum brightness for overlapping cones
            cone = Image.new("L", (W, H), 0)
            ImageDraw.Draw(cone).polygon(poly, fill=int(255 * strength * alpha_mul))
            beam_mask = ImageChops.lighter(beam_mask, cone)

    _composite_blurred_light(canvas, beam_mask, BEAM_GOLD, blur_radius=16.0)

    # --- 2. Cliff & Striped Lighthouse Tower ---
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    cliff_pts = [
        (int(W * 0.50), H),
        (int(W * 0.56), int(H * 0.67)),
        (int(W * 0.63), int(H * 0.58)),
        (int(W * 0.70), int(H * 0.545)),
        (int(W * 0.80), int(H * 0.55)),
        (int(W * 0.89), int(H * 0.585)),
        (W, int(H * 0.56)),
        (W, H),
    ]
    draw.polygon(cliff_pts, fill=(*CLIFF_MAIN, 255))
    facet_left = [
        (int(W * 0.56), int(H * 0.67)),
        (int(W * 0.63), int(H * 0.58)),
        (int(W * 0.70), int(H * 0.545)),
        (int(W * 0.74), int(H * 0.62)),
        (int(W * 0.65), int(H * 0.72)),
    ]
    draw.polygon(facet_left, fill=(*CLIFF_LIGHT, 255))
    facet_right = [
        (int(W * 0.78), int(H * 0.55)),
        (int(W * 0.89), int(H * 0.585)),
        (W, int(H * 0.56)),
        (W, int(H * 0.75)),
        (int(W * 0.82), int(H * 0.72)),
    ]
    draw.polygon(facet_right, fill=(*CLIFF_DARK, 255))

    # Keeper's coastal cottage
    cx0, cy0 = lx + 52, int(H * 0.50)
    draw.rectangle([cx0, cy0, cx0 + 96, cy0 + 66], fill=(*TOWER_CREAM, 255))
    draw.rectangle([cx0 + 62, cy0, cx0 + 96, cy0 + 66], fill=(*TOWER_CREAM_SHADE, 255))
    draw.polygon(
        [(cx0 - 12, cy0 + 4), (cx0 + 48, cy0 - 34), (cx0 + 108, cy0 + 4)],
        fill=(*TOWER_RED, 255),
    )
    draw.rounded_rectangle(
        [cx0 + 20, cy0 + 18, cx0 + 44, cy0 + 44], radius=4, fill=(*LANTERN_GLOW, 255)
    )
    draw.rectangle([cx0 + 20, cy0 + 18, cx0 + 44, cy0 + 44], outline=(*IRON_DARK, 255), width=3)

    # Tapered striped lighthouse tower
    top_y = ly + 36
    bot_y = int(H * 0.565)
    top_hw = 30.0
    bot_hw = 54.0
    bands = 5
    for b in range(bands):
        f0 = b / bands
        f1 = (b + 1) / bands
        y0 = top_y + (bot_y - top_y) * f0
        y1 = top_y + (bot_y - top_y) * f1
        hw0 = top_hw + (bot_hw - top_hw) * f0
        hw1 = top_hw + (bot_hw - top_hw) * f1
        is_red = b % 2 == 0
        c_lit = TOWER_RED if is_red else TOWER_CREAM
        c_shd = TOWER_RED_SHADE if is_red else TOWER_CREAM_SHADE

        draw.polygon(
            [(lx - hw0, y0), (lx + hw0, y0), (lx + hw1, y1), (lx - hw1, y1)],
            fill=(*c_lit, 255),
        )
        draw.polygon(
            [(lx + hw0 * 0.22, y0), (lx + hw0, y0), (lx + hw1, y1), (lx + hw1 * 0.22, y1)],
            fill=(*c_shd, 255),
        )

    for wy_frac in (0.28, 0.56, 0.80):
        wy = top_y + (bot_y - top_y) * wy_frac
        draw.rounded_rectangle(
            [lx - 7, wy - 10, lx + 7, wy + 12], radius=4, fill=(*IRON_DARK, 255)
        )

    draw.rounded_rectangle(
        [lx - 44, top_y - 12, lx + 44, top_y + 4], radius=5, fill=(*IRON_DARK, 255)
    )
    draw.line([(lx - 42, top_y - 24), (lx + 42, top_y - 24)], fill=(*IRON_DARK, 255), width=4)
    for rx in range(-40, 41, 16):
        draw.line([(lx + rx, top_y - 24), (lx + rx, top_y - 10)], fill=(*IRON_DARK, 255), width=3)

    draw.rectangle([lx - 24, ly - 16, lx + 24, top_y - 12], fill=(*LANTERN_GLOW, 255))
    draw.ellipse([lx - 15, ly - 12, lx + 15, ly + 18], fill=(*LANTERN_HOT, 255))
    for mx in (-24, -8, 8, 24):
        draw.line([(lx + mx, ly - 16), (lx + mx, top_y - 12)], fill=(*IRON_DARK, 255), width=4)

    draw.pieslice([lx - 32, ly - 44, lx + 32, ly + 12], start=180, end=360, fill=(*TOWER_RED, 255))
    draw.rectangle([lx - 34, ly - 20, lx + 34, ly - 13], fill=(*IRON_DARK, 255))
    draw.line([(lx, ly - 64), (lx, ly - 42)], fill=(*IRON_DARK, 255), width=5)
    draw.ellipse([lx - 6, ly - 52, lx + 6, ly - 40], fill=(*IRON_DARK, 255))

    _paste_paper_layer(canvas, layer, offset=(4, 12), blur=12.0, shadow_alpha=0.28)

    # --- 3. Clean Radiant Front Lens Flare when beam faces camera ---
    face_on = abs(math.sin(beam_angle)) ** 6
    if face_on > 0.06:
        flare_mask = Image.new("L", (W, H), 0)
        fdraw = ImageDraw.Draw(flare_mask)
        fr = int(32 + 56 * face_on)
        fdraw.ellipse([lx - fr, ly - fr, lx + fr, ly + fr], fill=int(215 * face_on))
        hw = int(85 + 140 * face_on)
        fdraw.ellipse([lx - hw, ly - 11, lx + hw, ly + 11], fill=int(160 * face_on))
        _composite_blurred_light(canvas, flare_mask, LANTERN_HOT, blur_radius=14.0)


def _wave_y(
    x: float,
    base_y: float,
    amp1: float,
    wavelength1: float,
    phase1: float,
    amp2: float,
    wavelength2: float,
    phase2: float,
) -> float:
    tau = 2.0 * math.pi
    return (
        base_y
        + amp1 * math.sin(tau * (x / wavelength1) + phase1)
        + amp2 * math.sin(tau * (x / wavelength2) + phase2)
    )


def _wave_slope(
    x: float,
    amp1: float,
    wavelength1: float,
    phase1: float,
    amp2: float,
    wavelength2: float,
    phase2: float,
) -> float:
    tau = 2.0 * math.pi
    return (
        amp1 * (tau / wavelength1) * math.cos(tau * (x / wavelength1) + phase1)
        + amp2 * (tau / wavelength2) * math.cos(tau * (x / wavelength2) + phase2)
    )


def _draw_wave_band(
    canvas: Image.Image,
    base_y: float,
    amp1: float,
    wl1: float,
    phase1: float,
    amp2: float,
    wl2: float,
    phase2: float,
    body_color: tuple[int, int, int],
    foam_color: tuple[int, int, int],
    shadow_alpha: float,
) -> None:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    crest: list[tuple[float, float]] = []
    for x in range(-16, W + 24, 12):
        y = _wave_y(x, base_y, amp1, wl1, phase1, amp2, wl2, phase2)
        crest.append((x, y))

    poly = [(-16, H), *crest, (W + 24, H)]
    draw.polygon(poly, fill=(*body_color, 255))
    foam_poly = [*crest, *((x, y + 10) for x, y in reversed(crest))]
    draw.polygon(foam_poly, fill=(*foam_color, 255))
    _paste_paper_layer(canvas, layer, offset=(0, -6), blur=11.0, shadow_alpha=shadow_alpha)


def _draw_sailboat(canvas: Image.Image, t: float, mid_wave_params: tuple) -> None:
    """Draw a paper-cut sailboat pitching and bobbing naturally on the middle swell."""
    tau = 2.0 * math.pi
    base_y, amp1, wl1, phase1, amp2, wl2, phase2 = mid_wave_params

    bx = W * 0.30 + 18.0 * math.sin(tau * t)
    by = _wave_y(bx, base_y, amp1, wl1, phase1, amp2, wl2, phase2) - 10.0
    slope = _wave_slope(bx, amp1, wl1, phase1, amp2, wl2, phase2)
    pitch = math.atan(slope) * 0.78

    sw, sh = 420, 420
    px, py = sw // 2, int(sh * 0.72)
    boat = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(boat)

    draw.rectangle([px - 5, py - 210, px + 5, py + 4], fill=(*MAST_WOOD, 255))

    flutter = 9.0 * math.sin(tau * 2 * t)
    draw.polygon(
        [(px + 4, py - 210), (px + 52, py - 198 + flutter), (px + 4, py - 186)],
        fill=(*BOAT_HULL, 255),
    )

    billow = 8.0 * math.sin(tau * t + 0.6)
    main_sail = [
        (px + 8, py - 196),
        (px + 72 + billow, py - 102),
        (px + 108, py - 26),
        (px + 8, py - 22),
    ]
    draw.polygon(main_sail, fill=(*SAIL_MAIN, 255))

    jib_sail = [
        (px - 8, py - 178),
        (px - 62 - billow * 0.6, py - 94),
        (px - 88, py - 28),
        (px - 8, py - 26),
    ]
    draw.polygon(jib_sail, fill=(*SAIL_JIB, 255))

    hull = [
        (px - 104, py - 18),
        (px + 108, py - 18),
        (px + 82, py + 34),
        (px - 76, py + 34),
    ]
    draw.polygon(hull, fill=(*BOAT_HULL, 255))
    draw.polygon(
        [(px - 90, py + 6), (px + 94, py + 6), (px + 82, py + 34), (px - 76, py + 34)],
        fill=(*BOAT_HULL_DARK, 255),
    )
    draw.line([(px - 98, py - 6), (px + 102, py - 6)], fill=(*BOAT_STRIPE, 255), width=7)

    deg = -math.degrees(pitch)
    rotated = boat.rotate(deg, resample=Image.Resampling.BICUBIC, center=(px, py))

    full_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dest_x = int(round(bx - px))
    dest_y = int(round(by - py))
    full_layer.alpha_composite(rotated, dest=(dest_x, dest_y))
    _paste_paper_layer(canvas, full_layer, offset=(6, 10), blur=9.0, shadow_alpha=0.25)


def _draw_seabirds(canvas: Image.Image, t: float) -> None:
    tau = 2.0 * math.pi
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    birds = (
        (W * 0.44, H * 0.20, 48, 12, 1.00, 3, 0.00),
        (W * 0.52, H * 0.25, 36, 9, 0.78, 3, 0.35),
        (W * 0.36, H * 0.28, 32, 8, 0.68, 4, 0.68),
    )
    for cx, cy, rx, ry, sc, flaps, ph in birds:
        bx = cx + rx * math.cos(tau * (t + ph))
        by = cy + ry * math.sin(tau * (t + ph))
        wing = math.sin(tau * (flaps * t + ph * 2.0))
        span = 26 * sc
        lift = 14 * sc * wing
        mid_lift = 7 * sc * wing + 5 * sc
        pts = [
            (bx - span, by - lift),
            (bx - span * 0.45, by - mid_lift),
            (bx, by + 3 * sc),
            (bx + span * 0.45, by - mid_lift),
            (bx + span, by - lift),
        ]
        draw.line(pts, fill=(*BIRD_INK, 255), width=max(3, int(5 * sc)), joint="curve")

    canvas.alpha_composite(layer)


def render_frame(frame_idx: int, total_frames: int) -> Image.Image:
    """Render one 720x480 paper-cut coastal lighthouse frame."""
    t = frame_idx / total_frames
    tau = 2.0 * math.pi

    canvas = _get_sky_backdrop()
    _draw_clouds(canvas, t)
    _draw_far_headland(canvas)
    _draw_lighthouse_and_cliff(canvas, t)
    _draw_seabirds(canvas, t)

    _draw_wave_band(
        canvas,
        base_y=H * 0.665,
        amp1=14.0,
        wl1=W * 0.5,
        phase1=-tau * t,
        amp2=6.0,
        wl2=W * 0.25,
        phase2=-tau * 2 * t + 0.8,
        body_color=WAVE_BACK,
        foam_color=WAVE_BACK_FOAM,
        shadow_alpha=0.22,
    )

    mid_params = (H * 0.745, 19.0, W * 0.5, -tau * t + 1.4, 7.5, W * 0.25, -tau * 2 * t)
    _draw_sailboat(canvas, t, mid_params)
    _draw_wave_band(
        canvas,
        base_y=mid_params[0],
        amp1=mid_params[1],
        wl1=mid_params[2],
        phase1=mid_params[3],
        amp2=mid_params[4],
        wl2=mid_params[5],
        phase2=mid_params[6],
        body_color=WAVE_MID,
        foam_color=WAVE_MID_FOAM,
        shadow_alpha=0.28,
    )

    _draw_wave_band(
        canvas,
        base_y=H * 0.855,
        amp1=22.0,
        wl1=W * 0.5,
        phase1=-tau * 2 * t + 2.6,
        amp2=8.0,
        wl2=W * 0.25,
        phase2=-tau * 2 * t + 0.4,
        body_color=WAVE_FRONT,
        foam_color=WAVE_FRONT_FOAM,
        shadow_alpha=0.34,
    )

    canvas.alpha_composite(_get_mat_frame())

    out = canvas.convert("RGB").resize((OUT_W, OUT_H), Image.Resampling.LANCZOS)
    grain = _get_paper_grain()
    out = ImageChops.blend(out, ImageChops.overlay(out, grain), 0.14)
    return out
