"""Set 1 (6 fps): 16-bit retro pixel-art nocturnal campfire diorama.

Rendered natively on a 160x100 pixel grid with a curated cozy palette and
Bayer 4x4 ordered dithering, then upscaled 4x with nearest-neighbor sampling
to 640x400 so every pixel remains razor-sharp.
"""

from __future__ import annotations

import math
from PIL import Image

NATIVE_W = 160
NATIVE_H = 100
SCALE = 4

# 4x4 Bayer threshold matrix normalized to 0..15
BAYER_4X4 = (
    (0, 8, 2, 10),
    (12, 4, 14, 6),
    (3, 11, 1, 9),
    (15, 7, 13, 5),
)

# Curated nocturnal campfire palette
SKY_BANDS = (
    (10, 12, 28),   # zenith midnight
    (16, 21, 46),   # deep indigo
    (24, 33, 68),   # twilight cobalt
    (35, 48, 89),   # slate dusk
    (49, 64, 106),  # horizon steel blue
    (66, 76, 112),  # low twilight haze
)

MOON_CORE = (250, 240, 198)
MOON_EDGE = (232, 214, 158)
MOON_HALO = (52, 68, 112)

MTN_DARK = (18, 24, 50)
MTN_MID = (28, 38, 72)
MTN_RIM = (52, 68, 108)

RIDGE_DARK = (14, 23, 38)
PINE_DARK = (13, 27, 34)
PINE_MID = (20, 42, 44)
PINE_LIT = (42, 64, 52)
PINE_WARM = (74, 62, 48)
TRUNK_DARK = (32, 22, 24)
TRUNK_LIT = (78, 48, 34)

GRASS_DEEP = (18, 36, 34)
GRASS_MID = (27, 52, 42)
GRASS_LIGHT = (40, 70, 50)
GRASS_WARM = (78, 76, 48)
GRASS_BRIGHT = (118, 92, 52)

DIRT_DARK = (46, 32, 28)
DIRT_MID = (72, 48, 38)
DIRT_WARM = (112, 72, 48)

STONE_DARK = (54, 58, 74)
STONE_MID = (82, 87, 106)
STONE_WARM = (148, 112, 88)

TENT_ROOF_DARK = (128, 52, 40)
TENT_ROOF_MID = (168, 72, 48)
TENT_ROOF_LIT = (212, 108, 62)
TENT_TRIM = (92, 38, 34)
TENT_INNER_DARK = (176, 98, 42)
TENT_INNER_MID = (232, 158, 66)
TENT_INNER_BRIGHT = (252, 214, 112)
ROPE_COLOR = (136, 118, 98)

LOG_DARK = (54, 34, 24)
LOG_MID = (84, 52, 34)
LOG_LIT = (134, 84, 48)
LOG_END = (164, 118, 76)

MUG_BODY = (196, 62, 52)
MUG_RIM = (238, 232, 214)

CAT_DARK = (24, 22, 32)
CAT_RIM = (88, 62, 52)
CAT_EYE = (248, 212, 92)
CAT_NOSE = (216, 126, 122)

FLAME_RED = (204, 52, 34)
FLAME_ORANGE = (244, 116, 34)
FLAME_GOLD = (254, 194, 56)
FLAME_WHITE = (255, 246, 206)

EMBER_BRIGHT = (255, 226, 110)
EMBER_MID = (248, 132, 44)
EMBER_DIM = (182, 54, 36)

SMOKE_LIGHT = (86, 98, 132)
SMOKE_DARK = (58, 68, 100)

# Deterministic star field: (x, y, phase_offset, harmonic, is_major)
STARS = (
    (12, 10, 0.00, 1, True),
    (24, 22, 0.18, 2, False),
    (36, 8, 0.42, 1, False),
    (48, 17, 0.65, 2, True),
    (61, 11, 0.12, 1, False),
    (73, 24, 0.78, 1, False),
    (85, 9, 0.33, 2, True),
    (96, 19, 0.55, 1, False),
    (106, 12, 0.88, 2, False),
    (114, 27, 0.25, 1, False),
    (143, 13, 0.48, 2, True),
    (151, 24, 0.71, 1, False),
    (18, 30, 0.09, 1, False),
    (42, 29, 0.50, 2, False),
    (67, 34, 0.82, 1, False),
    (91, 31, 0.15, 2, False),
    (109, 36, 0.62, 1, False),
    (148, 32, 0.37, 2, False),
    (7, 24, 0.90, 1, False),
    (54, 6, 0.28, 1, False),
    (120, 7, 0.74, 2, False),
    (138, 31, 0.05, 1, False),
)

# Deterministic rising embers: (seed_phase, x_offset, drift_amp, drift_freq, max_rise, speed_mult)
EMBERS = (
    (0.00, -4, 3.5, 1, 34, 1),
    (0.11, 2, 4.0, 2, 42, 1),
    (0.23, -1, 2.5, 1, 28, 2),
    (0.35, 5, 3.0, 1, 38, 1),
    (0.47, -6, 4.5, 2, 46, 1),
    (0.58, 0, 3.0, 1, 32, 2),
    (0.69, 4, 2.5, 2, 36, 1),
    (0.79, -3, 3.5, 1, 44, 1),
    (0.88, 1, 2.0, 1, 26, 2),
    (0.95, 6, 3.0, 2, 40, 1),
)

# Deterministic background smoke puffs
SMOKES = (
    (0.00, -2, 3.5, 38),
    (0.20, 1, 4.0, 44),
    (0.40, -1, 3.0, 40),
    (0.60, 2, 4.5, 46),
    (0.80, 0, 3.5, 42),
)


class PixelCanvas:
    """Tiny fast RGB pixel buffer for crisp procedural pixel art."""

    def __init__(self, width: int, height: int) -> None:
        self.w = width
        self.h = height
        self.buf = bytearray(width * height * 3)

    def put(self, x: int, y: int, color: tuple[int, int, int]) -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            idx = (y * self.w + x) * 3
            self.buf[idx] = color[0]
            self.buf[idx + 1] = color[1]
            self.buf[idx + 2] = color[2]

    def get(self, x: int, y: int) -> tuple[int, int, int]:
        idx = (y * self.w + x) * 3
        return self.buf[idx], self.buf[idx + 1], self.buf[idx + 2]

    def hline(self, x0: int, x1: int, y: int, color: tuple[int, int, int]) -> None:
        if y < 0 or y >= self.h:
            return
        start = max(0, min(x0, x1))
        end = min(self.w - 1, max(x0, x1))
        for x in range(start, end + 1):
            self.put(x, y, color)

    def rect(self, x: int, y: int, w: int, h: int, color: tuple[int, int, int]) -> None:
        for yy in range(y, y + h):
            self.hline(x, x + w - 1, yy, color)

    def line(self, x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int]) -> None:
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            self.put(x0, y0, color)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def to_image(self) -> Image.Image:
        return Image.frombytes("RGB", (self.w, self.h), bytes(self.buf))


def _bayer(x: int, y: int) -> float:
    return (BAYER_4X4[y & 3][x & 3] + 0.5) / 16.0


def _draw_sky_and_moon(canvas: PixelCanvas, t: float) -> None:
    horizon_y = 68
    num_bands = len(SKY_BANDS) - 1
    for y in range(horizon_y):
        pos = (y / horizon_y) * num_bands
        band = min(num_bands - 1, int(pos))
        frac = pos - band
        c0 = SKY_BANDS[band]
        c1 = SKY_BANDS[band + 1]
        for x in range(canvas.w):
            col = c1 if frac > _bayer(x, y) else c0
            canvas.put(x, y, col)

    # Crescent moon with subtle dithered atmospheric halo
    mx, my = 128, 19
    for y in range(my - 14, my + 15):
        for x in range(mx - 14, mx + 15):
            d = math.hypot(x - mx, y - my)
            if 7.5 < d <= 13.5:
                strength = max(0.0, (13.5 - d) / 6.0) * 0.55
                if strength > _bayer(x, y):
                    canvas.put(x, y, MOON_HALO)
            if d <= 7.2:
                cut_d = math.hypot(x - (mx - 3.3), y - (my - 1.4))
                if cut_d > 5.8:
                    canvas.put(x, y, MOON_CORE if d <= 6.2 else MOON_EDGE)

    # Twinkling pixel stars
    tau = 2.0 * math.pi
    for sx, sy, phase, harm, is_major in STARS:
        val = 0.5 + 0.5 * math.sin(tau * (harm * t + phase))
        if val > 0.78 and is_major:
            canvas.put(sx, sy, (255, 252, 232))
            for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                canvas.put(sx + ox, sy + oy, (176, 194, 232))
        elif val > 0.45:
            canvas.put(sx, sy, (238, 238, 224))
        else:
            canvas.put(sx, sy, (118, 134, 178))


def _mountain_profile() -> list[tuple[int, bool]]:
    """Return (top_y, is_moonlit_right_slope) for each x column across alpine peaks."""
    # Piecewise linear alpine ridgeline with crisp peaks framing the central valley
    control_pts = (
        (0, 44),
        (16, 34),
        (30, 43),
        (42, 37),
        (68, 56),
        (94, 57),
        (114, 46),
        (134, 49),
        (152, 34),
        (160, 39),
    )
    profile: list[tuple[int, bool]] = []
    seg_idx = 0
    for x in range(NATIVE_W):
        while seg_idx + 1 < len(control_pts) - 1 and x >= control_pts[seg_idx + 1][0]:
            seg_idx += 1
        x0, y0 = control_pts[seg_idx]
        x1, y1 = control_pts[seg_idx + 1]
        frac = (x - x0) / max(1, x1 - x0)
        y = int(round(y0 + (y1 - y0) * frac))
        # Right-facing descending slopes catch moonlight from upper-right moon
        is_lit = y1 > y0
        profile.append((y, is_lit))
    return profile


def _draw_mountains_and_forest(canvas: PixelCanvas, fire_pulse: float) -> None:
    profile = _mountain_profile()
    for x, (top, is_lit) in enumerate(profile):
        for y in range(top, 70):
            if is_lit and y == top:
                canvas.put(x, y, MTN_RIM)
            elif is_lit and y <= top + 3:
                canvas.put(x, y, MTN_MID)
            else:
                canvas.put(x, y, MTN_DARK)

    # Mid-ground dark rolling hill behind the clearing
    for x in range(canvas.w):
        ridge_y = int(60 + 3.5 * math.sin(x * 0.04 + 1.2) + 2.5 * math.cos(x * 0.09))
        for y in range(ridge_y, 74):
            canvas.put(x, y, RIDGE_DARK)

    # Layered pixel pine trees framing left and right of the clearing
    pines = (
        (6, 70, 26, 8, 1),
        (16, 68, 22, 7, 1),
        (28, 66, 19, 6, 1),
        (41, 66, 16, 5, 1),
        (56, 66, 15, 5, 1),
        (103, 66, 16, 5, -1),
        (117, 67, 20, 6, -1),
        (132, 68, 25, 8, -1),
        (146, 70, 28, 9, -1),
        (156, 71, 24, 8, -1),
    )
    for cx, base_y, h, hw, side in pines:
        trunk_top = base_y - 4
        for y in range(trunk_top, base_y + 2):
            canvas.put(cx, y, TRUNK_DARK)
            if abs(cx - 80) < 48:
                canvas.put(cx + side, y, TRUNK_LIT if fire_pulse > 0.35 else TRUNK_DARK)

        tiers = 4
        foliage_h = h - 3
        for dy in range(foliage_h):
            y = (base_y - h) + dy
            progress = dy / max(1, foliage_h - 1)
            tier_mod = ((dy * tiers) % max(1, foliage_h)) / max(1, foliage_h)
            span = int(round((progress * 0.78 + tier_mod * 0.38) * hw))
            for dx in range(-span, span + 1):
                px = cx + dx
                near_fire = abs(cx - 80) < 52
                facing = (dx * side) > 0 and abs(dx) >= max(1, span - 1)
                if near_fire and facing and dy > foliage_h * 0.35:
                    col = PINE_WARM if (fire_pulse > 0.45 and abs(dx) == span) else PINE_LIT
                elif dx * side > 0:
                    col = PINE_MID
                else:
                    col = PINE_DARK
                canvas.put(px, y, col)


def _draw_ground(canvas: PixelCanvas, fire_pulse: float) -> None:
    fx, fy = 80, 77
    glow_r = 39.0 + 4.5 * fire_pulse

    for y in range(67, canvas.h):
        for x in range(canvas.w):
            edge = 68 + int(1.6 * math.sin(x * 0.08) + 0.8 * math.cos(x * 0.21))
            if y < edge:
                continue

            dx_dirt = (x - fx) / 26.0
            dy_dirt = (y - (fy + 2)) / 10.5
            in_dirt = (dx_dirt * dx_dirt + dy_dirt * dy_dirt) < 1.0

            dist = math.hypot((x - fx) * 0.82, (y - fy) * 1.65)
            light = max(0.0, 1.0 - dist / glow_r)
            dith = _bayer(x, y)

            if in_dirt:
                if light > 0.52 + (dith - 0.5) * 0.28:
                    col = DIRT_WARM
                elif light > 0.26 + (dith - 0.5) * 0.25:
                    col = DIRT_MID
                else:
                    col = DIRT_DARK
            else:
                if light > 0.56 + (dith - 0.5) * 0.28:
                    col = GRASS_BRIGHT
                elif light > 0.36 + (dith - 0.5) * 0.28:
                    col = GRASS_WARM
                elif light > 0.16 + (dith - 0.5) * 0.25:
                    col = GRASS_LIGHT
                elif (y > 84 and (x * 7 + y * 13) % 11 == 0) or (y < 76 and dith < 0.3):
                    col = GRASS_MID
                else:
                    col = GRASS_DEEP
            canvas.put(x, y, col)

    tufts = (
        (11, 86), (22, 91), (35, 88), (47, 94), (62, 92),
        (96, 93), (112, 90), (129, 94), (144, 87), (152, 93),
        (15, 76), (138, 78), (149, 81),
    )
    for tx, ty in tufts:
        dist = math.hypot((tx - fx) * 0.82, (ty - fy) * 1.65)
        col = GRASS_WARM if dist < 34 else GRASS_LIGHT
        canvas.put(tx, ty, col)
        canvas.put(tx - 1, ty - 1, col)
        canvas.put(tx + 1, ty - 1, col)


def _draw_tent(canvas: PixelCanvas, fire_pulse: float) -> None:
    canvas.line(14, 75, 8, 78, ROPE_COLOR)
    canvas.line(56, 77, 62, 79, ROPE_COLOR)
    canvas.put(8, 78, LOG_DARK)
    canvas.put(62, 79, LOG_DARK)

    for i in range(25):
        frac = i / 24.0
        y_top = 55 - 2 * frac
        x_top = 22 + 22 * frac
        y_bot = 75 + 2 * frac
        x_bot = 14 + 18 * frac
        steps = 24
        for s in range(steps + 1):
            sf = s / steps
            px = int(round(x_top + (x_bot - x_top) * sf))
            py = int(round(y_top + (y_bot - y_top) * sf))
            if i in (0, 24) or s == 0:
                col = TENT_TRIM
            elif sf < 0.28:
                col = TENT_ROOF_MID
            elif i > 17 and fire_pulse > 0.35:
                col = TENT_ROOF_LIT
            elif i > 14:
                col = TENT_ROOF_MID
            else:
                col = TENT_ROOF_DARK
            canvas.put(px, py, col)

    apex_x, apex_y = 44, 53
    base_y = 77
    for y in range(apex_y, base_y + 1):
        frac = (y - apex_y) / max(1, base_y - apex_y)
        left_x = int(round(apex_x - 12 * frac))
        right_x = int(round(apex_x + 12 * frac))
        for x in range(left_x, right_x + 1):
            if x == left_x or x == right_x:
                canvas.put(x, y, TENT_TRIM)
            else:
                inner_half = int(round(7.5 * frac))
                if y >= apex_y + 5 and abs(x - apex_x) <= inner_half:
                    glow_d = abs(x - apex_x) / max(1, inner_half)
                    if y > base_y - 9 and glow_d < 0.45:
                        col = TENT_INNER_BRIGHT if fire_pulse > 0.25 else TENT_INNER_MID
                    elif glow_d < 0.72:
                        col = TENT_INNER_MID
                    else:
                        col = TENT_INNER_DARK
                    canvas.put(x, y, col)
                else:
                    col = TENT_ROOF_LIT if (x > apex_x and fire_pulse > 0.3) else TENT_ROOF_MID
                    canvas.put(x, y, col)

    canvas.put(44, 52, LOG_LIT)
    canvas.put(22, 54, LOG_DARK)


def _draw_log_mug_and_cat(
    canvas: PixelCanvas, frame_idx: int, total_frames: int, fire_pulse: float
) -> None:
    t = frame_idx / total_frames

    for y in range(73, 80):
        for x in range(109, 136):
            if y == 73:
                col = LOG_LIT if (x < 126 or fire_pulse > 0.4) else LOG_MID
            elif y <= 75:
                col = LOG_MID if (x + y) % 5 != 0 else LOG_DARK
            elif y <= 77:
                col = LOG_DARK if (x * 3 + y) % 4 != 0 else LOG_MID
            else:
                col = (34, 22, 18)
            canvas.put(x, y, col)

    for y in range(73, 80):
        for x in range(106, 110):
            if (x - 108) ** 2 + (y - 76) ** 2 <= 9:
                canvas.put(x, y, LOG_END if y <= 76 else LOG_LIT)
    canvas.put(108, 76, LOG_MID)

    # Side stump + enamel mug + rising steam
    canvas.rect(138, 76, 8, 5, LOG_DARK)
    canvas.hline(138, 145, 76, LOG_END)
    canvas.hline(138, 140, 77, LOG_MID)
    canvas.rect(140, 72, 4, 4, MUG_BODY)
    canvas.hline(140, 143, 72, MUG_RIM)
    canvas.put(144, 73, MUG_RIM)
    canvas.put(144, 74, MUG_RIM)
    steam_step = frame_idx % 6
    steam_x = 141 + (1 if steam_step in (1, 2, 5) else 0)
    canvas.put(steam_x, 70 - (steam_step % 2), SMOKE_LIGHT)
    if steam_step in (0, 2, 4):
        canvas.put(steam_x + 1, 68, SMOKE_DARK)

    # Cozy pixel cat perched on the log facing the fire
    cx, cy = 117, 72
    body_pixels = (
        (0, -1), (1, -1), (2, -1), (3, -1), (4, -1),
        (0, -2), (1, -2), (2, -2), (3, -2), (4, -2), (5, -2),
        (1, -3), (2, -3), (3, -3), (4, -3), (5, -3),
        (1, -4), (2, -4), (3, -4), (4, -4),
        (1, -5), (2, -5), (3, -5),
        (0, -6), (1, -6), (2, -6), (3, -6),
        (0, -7), (1, -7), (2, -7), (3, -7),
        (0, -8), (1, -8), (2, -8), (3, -8),
        (0, -9), (3, -9),
    )
    for dx, dy in body_pixels:
        col = CAT_RIM if (dx == 0 and fire_pulse > 0.3) else CAT_DARK
        canvas.put(cx + dx, cy + dy, col)
    canvas.put(cx, cy, CAT_RIM)
    canvas.put(cx + 1, cy, CAT_DARK)

    blinking = frame_idx in (7, 15)
    if not blinking:
        canvas.put(cx, cy - 7, CAT_EYE)
        canvas.put(cx + 2, cy - 7, CAT_EYE)
    canvas.put(cx + 1, cy - 6, CAT_NOSE)

    tail_wave = math.sin(2.0 * math.pi * t)
    tail_lift = int(round(tail_wave * 1.6))
    tail_pts = (
        (cx + 5, cy - 1),
        (cx + 6, cy - 1),
        (cx + 7, cy - 2),
        (cx + 8, cy - 3 - max(0, tail_lift)),
        (cx + 8 + (1 if tail_lift < 0 else 0), cy - 4 - tail_lift),
    )
    for tx, ty in tail_pts:
        canvas.put(tx, ty, CAT_DARK)


def _draw_campfire_and_particles(
    canvas: PixelCanvas, frame_idx: int, total_frames: int, fire_pulse: float
) -> None:
    t = frame_idx / total_frames
    tau = 2.0 * math.pi
    fx, fy = 80, 77

    # 1. Subtle smoke wisps curling into the night sky
    for seed, x_off, sway_amp, max_rise in SMOKES:
        life = (t + seed) % 1.0
        sy = int(round(fy - 16 - life * max_rise))
        sx = int(round(fx + x_off + sway_amp * math.sin(tau * (life + seed)) + life * 4.0))
        col = SMOKE_LIGHT if life < 0.45 else SMOKE_DARK
        radius = 2 if 0.15 < life < 0.7 else 1
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                if abs(dx) + abs(dy) <= radius + 1 and _bayer(sx + dx, sy + dy) > life * 0.85:
                    canvas.put(sx + dx, sy + dy, col)

    # 2. Back half of stone firepit ring
    back_stones = ((-9, -2), (-6, -3), (-2, -3), (2, -3), (6, -3), (9, -2))
    for sx, sy in back_stones:
        canvas.rect(fx + sx - 1, fy + sy - 1, 3, 2, STONE_DARK)
        canvas.put(fx + sx, fy + sy - 1, STONE_MID)

    # 3. Crossed firewood logs & glowing ember bed
    canvas.line(fx - 7, fy + 1, fx + 6, fy - 2, LOG_DARK)
    canvas.line(fx - 7, fy, fx + 6, fy - 3, LOG_MID)
    canvas.line(fx - 6, fy - 2, fx + 7, fy + 1, LOG_DARK)
    canvas.line(fx - 6, fy - 3, fx + 7, fy, LOG_MID)
    for dx in range(-5, 6):
        canvas.put(fx + dx, fy, FLAME_RED if (dx + frame_idx) % 2 == 0 else FLAME_ORANGE)
        if abs(dx) <= 3:
            canvas.put(fx + dx, fy - 1, FLAME_ORANGE if (dx + frame_idx) % 3 else FLAME_GOLD)

    # 4. Multi-layered dancing pixel flames (seamless periodic harmonics)
    flame_h = 15 + int(round(2.4 * math.sin(tau * 2 * t) + 1.2 * math.cos(tau * 3 * t)))
    for dy in range(flame_h):
        y = fy - 1 - dy
        prog = dy / max(1, flame_h - 1)
        sway = (
            1.9 * prog * math.sin(tau * 2 * t - prog * 3.8)
            + 1.0 * prog * math.cos(tau * 3 * t + prog * 2.5)
        )
        base_half_w = 6.2 * (1.0 - prog) ** 0.72
        for dx in range(-8, 9):
            dist_center = abs(dx - sway)
            lick = 0.0
            if 0.25 < prog < 0.72:
                lick = 1.6 * max(
                    0.0, math.sin(tau * 2 * t + (1.4 if dx > 0 else -1.4)) * (1.0 - prog)
                )
            limit = base_half_w + lick
            if dist_center <= limit:
                norm = dist_center / max(0.5, limit)
                heat = (1.0 - prog * 0.85) * (1.0 - norm * 0.65) + 0.08 * fire_pulse
                if heat > 0.76:
                    col = FLAME_WHITE
                elif heat > 0.56:
                    col = FLAME_GOLD
                elif heat > 0.34:
                    col = FLAME_ORANGE
                else:
                    col = FLAME_RED
                canvas.put(fx + dx, y, col)

    tip_x = int(round(fx + 2.2 * math.sin(tau * 2 * t - 3.2)))
    tip_y = fy - 2 - flame_h - (frame_idx % 2)
    canvas.put(tip_x, tip_y, FLAME_GOLD if frame_idx % 2 == 0 else FLAME_ORANGE)

    # 5. Front half of stone ring
    front_stones = ((-9, 0), (-6, 2), (-2, 3), (2, 3), (6, 2), (9, 0))
    for sx, sy in front_stones:
        canvas.rect(fx + sx - 1, fy + sy - 1, 3, 2, STONE_DARK)
        canvas.put(fx + sx, fy + sy - 1, STONE_WARM if abs(sx) <= 6 else STONE_MID)
        if abs(sx) <= 2:
            canvas.put(fx + sx - 1, fy + sy - 1, STONE_WARM)

    # 6. Rising glowing ember sparks (seamless wrapped lifecycles)
    for seed, x_off, amp, freq, max_rise, speed in EMBERS:
        life = (t * speed + seed) % 1.0
        ey = int(round(fy - 7 - life * max_rise))
        ex = int(round(fx + x_off + amp * math.sin(tau * (freq * life + seed * 3.0)) + life * 2.5))
        if life < 0.35:
            col = EMBER_BRIGHT
        elif life < 0.72:
            col = EMBER_MID
        else:
            col = EMBER_DIM
        canvas.put(ex, ey, col)


def render_frame(frame_idx: int, total_frames: int) -> Image.Image:
    """Render one crisp 640x400 frame of the pixel-art campfire loop."""
    t = frame_idx / total_frames
    tau = 2.0 * math.pi
    fire_pulse = 0.5 + 0.35 * math.sin(tau * 2 * t) + 0.15 * math.cos(tau * 3 * t)

    canvas = PixelCanvas(NATIVE_W, NATIVE_H)
    _draw_sky_and_moon(canvas, t)
    _draw_mountains_and_forest(canvas, fire_pulse)
    _draw_ground(canvas, fire_pulse)
    _draw_tent(canvas, fire_pulse)
    _draw_log_mug_and_cat(canvas, frame_idx, total_frames, fire_pulse)
    _draw_campfire_and_particles(canvas, frame_idx, total_frames, fire_pulse)

    native = canvas.to_image()
    return native.resize((NATIVE_W * SCALE, NATIVE_H * SCALE), Image.Resampling.NEAREST)
