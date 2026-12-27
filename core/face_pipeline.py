"""
NBA 2K14 Front + Side Photo -> Cyberface UV Texture, Normal Map & Body Matcher Pipeline.

Measured exact 512x512 UV landmarks from retail NBA 2K14 png0195.iff:
- Left Eye Center:  (204.5, 184.5)
- Right Eye Center: (306.5, 184.5)
- Nose Tip:         (255.0, 252.0)
- Mouth Center:     (255.0, 294.5)
- Left Ear:         ( 93.5, 218.0)
- Right Ear:        (416.0, 222.0)
"""
from __future__ import annotations

import math
from typing import Any
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageOps

UV_SIZE = 512
UV_LANDMARKS = {
    "left_eye": (204.5, 184.5),
    "right_eye": (306.5, 184.5),
    "nose": (255.0, 252.0),
    "mouth": (255.0, 294.5),
    "left_ear": (93.5, 218.0),
    "right_ear": (416.0, 222.0),
}

SCALP_HAIRSTYLES: list[dict[str, str]] = [
    {"id": "bald", "label": "Clean Bald / Shaved", "desc": "Smooth bald dome — removes all base hair & stubble"},
    {"id": "keep_base", "label": "Keep Base Player's 3D Hair", "desc": "Preserves the selected pngXXXX.iff's real 3D hair & scalp texture"},
    {"id": "buzz", "label": "Short Buzz Cut", "desc": "Even close-cropped buzz across crown, sides & back"},
    {"id": "low_fade", "label": "Low Taper Fade", "desc": "Full short top smoothly tapering into clean sides & temples"},
    {"id": "high_fade", "label": "High Fade / Crisp Lineup", "desc": "Sharp barbershop hairline on top with shaved sides & back"},
    {"id": "short_crop", "label": "Full Short Crew / Thick Cut", "desc": "Full thick hair wrapping crown, temples & nape (great for stocky bases)"},
    {"id": "side_part", "label": "Classic Side-Part", "desc": "Full dark short top with a clean natural side-part"},
    {"id": "receding", "label": "Veteran / Tito Hairline", "desc": "Higher temple recession with classic short hair on top & back"},
]

HAIR_COLOR_PRESETS: list[dict[str, str]] = [
    {"id": "jet_black", "label": "Jet Black", "hex": "#141313"},
    {"id": "natural_black", "label": "Natural Black", "hex": "#211d1b"},
    {"id": "dark_brown", "label": "Dark Brown", "hex": "#3a271a"},
    {"id": "chestnut", "label": "Chestnut Brown", "hex": "#5e3e26"},
    {"id": "light_brown", "label": "Light Brown", "hex": "#825b38"},
    {"id": "dirty_blonde", "label": "Dirty Blonde", "hex": "#ad8b52"},
    {"id": "salt_pepper", "label": "Salt & Pepper", "hex": "#5c5a58"},
    {"id": "silver_gray", "label": "Silver / Gray", "hex": "#9ea4ad"},
    {"id": "bleach_blonde", "label": "Bleach Blonde", "hex": "#dfc87e"},
    {"id": "ginger", "label": "Auburn / Red", "hex": "#8d3c23"},
]


def _transform_photo_onto_uv(
    photo: Image.Image,
    *,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    rotation_deg: float = 0.0,
    flip_h: bool = False,
    full_uv_fit: bool = False,
) -> Image.Image:
    """
    Place a user photo onto a 512x512 RGBA canvas with interactive scale/offset/rotation.
    When full_uv_fit=True, maps exact 1:1 to [0..512, 0..512] centered at (256, 256) so
    Blender-aligned cyberface UV textures preserve their exact UV coordinates.
    Otherwise fits the shorter side = 360 px centered at (256, 232) for portrait photos.
    """
    src = ImageOps.exif_transpose(photo).convert("RGBA")
    if flip_h:
        src = ImageOps.mirror(src)

    w, h = src.size
    if full_uv_fit:
        new_w = max(8, int(round(UV_SIZE * scale_x)))
        new_h = max(8, int(round(UV_SIZE * scale_y)))
        center_y = 256
    else:
        base_fit = 360.0 / max(1, min(w, h))
        new_w = max(8, int(round(w * base_fit * scale_x)))
        new_h = max(8, int(round(h * base_fit * scale_y)))
        center_y = 232
    resized = src.resize((new_w, new_h), Image.Resampling.LANCZOS)

    if abs(rotation_deg) > 0.05:
        resized = resized.rotate(-rotation_deg, resample=Image.Resampling.BICUBIC, expand=True)

    canvas = Image.new("RGBA", (UV_SIZE, UV_SIZE), (0, 0, 0, 0))
    cx = int(round(256 + offset_x - resized.width / 2))
    cy = int(round(center_y + offset_y - resized.height / 2))
    canvas.paste(resized, (cx, cy), resized)
    return canvas


def _sample_region_rgb(img: Image.Image, box: tuple[int, int, int, int]) -> tuple[float, float, float]:
    crop = img.crop(box).convert("RGBA")
    px = list(crop.getdata())
    valid = [(r, g, b) for r, g, b, a in px if a > 128]
    if not valid:
        return (165.0, 120.0, 92.0)
    # Use trimmed mean (drop darkest 15% and brightest 15% to ignore shadows/highlights/hair)
    valid.sort(key=lambda c: c[0] * 0.3 + c[1] * 0.59 + c[2] * 0.11)
    n = len(valid)
    lo, hi = int(n * 0.15), max(int(n * 0.85), int(n * 0.15) + 1)
    trimmed = valid[lo:hi]
    r = sum(c[0] for c in trimmed) / len(trimmed)
    g = sum(c[1] for c in trimmed) / len(trimmed)
    b = sum(c[2] for c in trimmed) / len(trimmed)
    return (r, g, b)


def _estimate_skin_rgb(front_uv: Image.Image) -> tuple[float, float, float]:
    """Sample forehead and both cheeks on the aligned front UV canvas for clean skin tone."""
    samples = [
        _sample_region_rgb(front_uv, (226, 128, 286, 160)),  # forehead
        _sample_region_rgb(front_uv, (176, 215, 224, 260)),  # left cheek
        _sample_region_rgb(front_uv, (288, 215, 336, 260)),  # right cheek
    ]
    r = sum(s[0] for s in samples) / len(samples)
    g = sum(s[1] for s in samples) / len(samples)
    b = sum(s[2] for s in samples) / len(samples)
    return (r, g, b)


def recommend_ros_skin_tone(skin_rgb: tuple[float, float, float]) -> int:
    """
    Recommend NBA 2K14 .ROS SkinTone ID (0..5) from RGB skin color.
    Verified from Roster1.ROS: 5=very light (Dirk/Nash/Lin), 4=tan/medium (Curry/Tony Parker), 2=dark (Kobe/LeBron).
    """
    lum = 0.299 * skin_rgb[0] + 0.587 * skin_rgb[1] + 0.114 * skin_rgb[2]
    if lum >= 188:
        return 5
    elif lum >= 152:
        return 4
    elif lum >= 122:
        return 3
    elif lum >= 92:
        return 2
    elif lum >= 68:
        return 1
    return 0


def _build_bald_head_base(
    skin_rgb: tuple[float, float, float],
    base_ao: Image.Image | None = None,
    warmth: float = 0.0,
    brightness: float = 1.0,
) -> Image.Image:
    """
    Create a clean, smoothly shaded bald scalp + head + neck UV canvas matching skin_rgb,
    preserving subtle 3D ambient shading from the base AO map with a uniform lower-neck tone
    so the neck-to-body seam stays completely invisible in-game.
    """
    r0 = max(18, min(245, skin_rgb[0] * brightness + warmth * 14))
    g0 = max(15, min(240, skin_rgb[1] * brightness + warmth * 4))
    b0 = max(12, min(235, skin_rgb[2] * brightness - warmth * 10))

    canvas = Image.new("RGB", (UV_SIZE, UV_SIZE), (int(r0), int(g0), int(b0)))

    # Gentle natural dome shading without darkening the lower neck seam (keeps y=400..511 matched to body_arms)
    shade = Image.new("L", (UV_SIZE, UV_SIZE), 240)
    spx = shade.load()
    for y in range(UV_SIZE):
        if y < 110:
            v = 236 + int(8 * (y / 110.0))
        elif y < 355:
            v = 244
        else:
            # Gentle transition to uniform neck tone (232) matching body_arms
            t = min(1.0, (y - 355) / 80.0)
            v = int(244 - 12 * t)
        for x in range(UV_SIZE):
            # Symmetric lateral shading (identical at x=0 and x=511 so back of head has zero seam!)
            dx = abs(x - 255.5) / 255.5
            # Keep neck band (y >= 410) laterally uniform so neck wraps cleanly onto torso
            lat_weight = 1.0 if y < 370 else max(0.0, 1.0 - (y - 370) / 55.0)
            val = max(195, min(255, v - int(10 * (dx * dx) * lat_weight)))
            # Tiny deterministic pore micro-grain (+/- 2) so bald scalp looks like real skin
            grain = (((x * 37 + y * 91) ^ (x * y)) & 3) - 1
            spx[x, y] = max(180, min(255, val + grain))

    if base_ao is not None:
        ao_l = base_ao.convert("L").resize((UV_SIZE, UV_SIZE), Image.Resampling.BILINEAR)
        # Apply gentle AO only on facial features & ears (fade AO out on lower neck/back seam)
        ao_mask = Image.new("L", (UV_SIZE, UV_SIZE), 0)
        ImageDraw.Draw(ao_mask).ellipse((70, 95, 442, 395), fill=255)
        ao_mask = ao_mask.filter(ImageFilter.GaussianBlur(radius=28))
        ao_neutral = Image.new("L", (UV_SIZE, UV_SIZE), 244)
        ao_blended = Image.composite(ao_l, ao_neutral, ao_mask)
        ao_soft = Image.blend(ao_neutral, ao_blended, 0.28)
        shade = ImageChops.multiply(shade, ao_soft)

    shade_rgb = Image.merge("RGB", (shade, shade, shade))
    shaded = ImageChops.multiply(canvas, shade_rgb)
    shaded = ImageEnhance.Brightness(shaded).enhance(1.05)
    return shaded.convert("RGBA")


def _cylindrical_stretch_front_uv(
    front_uv: Image.Image,
    skin_rgb: tuple[float, float, float],
    stretch_strength: float = 0.85,
) -> Image.Image:
    """
    Cylindrically unwrap & stretch a single front-facing portrait across the full 512x512 NBA 2K14 head UV!
    - Preserves the central face (x = 186..326: eyes, nose, mouth) 1:1 with zero landmark distortion.
    - Detects each row's real left/right cheek & jaw skin boundary, trims the 6px anti-aliased background
      fringe so bedroom walls/backgrounds never halo onto the temples, and smoothly stretches pure real
      cheek/jaw skin outward across the sides and temples (x = 48..186 and x = 326..464).
    """
    if stretch_strength <= 0.01:
        return front_uv

    src = front_uv.convert("RGBA")
    spx = src.load()
    sr, sg, sb = skin_rgb
    core_l = 186
    core_r = 326

    # 1. Detect per-row real skin boundary (scanning outward from center x=256)
    raw_left = [160.0] * UV_SIZE
    raw_right = [352.0] * UV_SIZE
    for y in range(UV_SIZE):
        # Protect eyes/brows/nose/mouth center band without protecting walls beside a slim jaw/neck
        if y < 260:
            inner_l, inner_r = 192, 320
        elif y < 312:
            # Smoothly taper from eye width down to mouth/chin width
            t = (y - 260) / 52.0
            inner_l = int(round(192 + 34 * t))
            inner_r = int(round(320 - 34 * t))
        else:
            inner_l, inner_r = 232, 280

        # Scan left from x=256
        bad = 0
        lx = inner_l
        for x in range(256, 70, -1):
            r, g, b, a = spx[x, y]
            if x >= inner_l and 140 <= y <= 308:
                lx = x
                bad = 0
                continue
            dist = math.sqrt((r - sr) ** 2 + (g - sg) ** 2 + (b - sb) ** 2)
            thresh = 92.0 if (260 <= y <= 345) else 76.0
            if a >= 128 and dist <= thresh:
                lx = x
                bad = 0
            else:
                bad += 1
                if bad >= 3:
                    break
        raw_left[y] = float(max(95, min(240, lx)))

        # Scan right from x=256
        bad = 0
        rx = inner_r
        for x in range(256, 442):
            r, g, b, a = spx[x, y]
            if x <= inner_r and 140 <= y <= 308:
                rx = x
                bad = 0
                continue
            dist = math.sqrt((r - sr) ** 2 + (g - sg) ** 2 + (b - sb) ** 2)
            thresh = 92.0 if (260 <= y <= 345) else 76.0
            if a >= 128 and dist <= thresh:
                rx = x
                bad = 0
            else:
                bad += 1
                if bad >= 3:
                    break
        raw_right[y] = float(max(272, min(417, rx)))

    # Anchor forehead rows cleanly to valid cheek widths, and lower neck rows to upper neck
    ref_l = sum(raw_left[175:255]) / 80.0
    ref_r = sum(raw_right[175:255]) / 80.0
    for y in range(0, 108):
        raw_left[y] = ref_l
        raw_right[y] = ref_r
    neck_ref_l = sum(raw_left[315:355]) / 40.0
    neck_ref_r = sum(raw_right[315:355]) / 40.0
    for y in range(365, UV_SIZE):
        raw_left[y] = neck_ref_l
        raw_right[y] = neck_ref_r

    # Smooth boundaries vertically and inset 6px to eliminate background anti-aliasing halos
    left_in = [0.0] * UV_SIZE
    right_in = [0.0] * UV_SIZE
    for y in range(UV_SIZE):
        y0 = max(0, y - 10)
        y1 = min(UV_SIZE - 1, y + 10)
        cnt = float(y1 - y0 + 1)
        sl = sum(raw_left[yy] for yy in range(y0, y1 + 1)) / cnt
        sr_edge = sum(raw_right[yy] for yy in range(y0, y1 + 1)) / cnt
        left_in[y] = min(242.0, sl + 7.0)
        right_in[y] = max(270.0, sr_edge - 7.0)

    # 2. Row-wise bilinear cylindrical stretch of pure face skin across full width
    out = Image.new("RGBA", (UV_SIZE, UV_SIZE), (0, 0, 0, 0))
    opx = out.load()
    outer_l = 44.0
    outer_r = float(UV_SIZE - 44)
    strength = min(1.0, max(0.0, stretch_strength))

    def sample_bilinear(fx: float, y: int) -> tuple[int, int, int, int]:
        x0 = max(0, min(UV_SIZE - 2, int(fx)))
        f = max(0.0, min(1.0, fx - x0))
        c0 = spx[x0, y]
        c1 = spx[x0 + 1, y]
        inv = 1.0 - f
        return (
            int(round(c0[0] * inv + c1[0] * f)),
            int(round(c0[1] * inv + c1[1] * f)),
            int(round(c0[2] * inv + c1[2] * f)),
            int(round(c0[3] * inv + c1[3] * f)),
        )

    for y in range(UV_SIZE):
        li = left_in[y]
        ri = right_in[y]
        # Keep eyes/nose/mouth core fixed, but taper inward on slim chin/neck so wall pixels never leak in
        row_core_l = max(float(core_l), li + 10.0)
        row_core_r = min(float(core_r), ri - 10.0)
        if row_core_l > 246.0:
            row_core_l = 246.0
        if row_core_r < 266.0:
            row_core_r = 266.0
        span_l = max(8.0, row_core_l - li)
        span_r = max(8.0, ri - row_core_r)
        edge_l = sample_bilinear(min(250.0, li + 4.0), y)
        edge_r = sample_bilinear(max(262.0, ri - 4.0), y)

        for x in range(UV_SIZE):
            if row_core_l <= x <= row_core_r:
                opx[x, y] = spx[x, y]
            elif x < row_core_l:
                if x >= outer_l:
                    t = (row_core_l - x) / max(1.0, row_core_l - outer_l)
                    s = 0.25 * t + 0.75 * math.sin(t * math.pi * 0.5)
                    sx = row_core_l - span_l * (s * strength + min(1.0, (row_core_l - x) / span_l) * (1.0 - strength))
                    sx = max(li, min(row_core_l, sx))
                    opx[x, y] = sample_bilinear(sx, y)
                else:
                    fade = x / outer_l
                    opx[x, y] = (edge_l[0], edge_l[1], edge_l[2], int(round(edge_l[3] * fade)))
            else:
                if x <= outer_r:
                    t = (x - row_core_r) / max(1.0, outer_r - row_core_r)
                    s = 0.25 * t + 0.75 * math.sin(t * math.pi * 0.5)
                    sx = row_core_r + span_r * (s * strength + min(1.0, (x - row_core_r) / span_r) * (1.0 - strength))
                    sx = min(ri, max(row_core_r, sx))
                    opx[x, y] = sample_bilinear(sx, y)
                else:
                    fade = (UV_SIZE - 1 - x) / (UV_SIZE - 1 - outer_r)
                    opx[x, y] = (edge_r[0], edge_r[1], edge_r[2], int(round(edge_r[3] * max(0.0, fade))))

    return out


def _heal_back_head_seam(img_rgb: Image.Image, blend_width: int = 58) -> Image.Image:
    """
    Eliminate the vertical back-of-head UV seam where x=0 meets x=511 on NBA 2K14's 3D head mesh.
    Smoothly blends the left (0..blend_width) and right (512-blend_width..512) edges toward their
    shared row-wise average so pixel(0, y) == pixel(511, y) with smooth horizontal gradients.
    """
    out = img_rgb.convert("RGB").copy()
    px = out.load()
    bw = max(12, min(110, int(blend_width)))

    # Compute smooth row-wise midpoint color across x=0 and x=511
    mid_rows: list[tuple[float, float, float]] = []
    for y in range(UV_SIZE):
        lr = lg = lb = rr = rg = rb = 0.0
        sample_w = 10
        for k in range(sample_w):
            c_l = px[k, y]
            c_r = px[UV_SIZE - 1 - k, y]
            lr += c_l[0]; lg += c_l[1]; lb += c_l[2]
            rr += c_r[0]; rg += c_r[1]; rb += c_r[2]
        mid_rows.append((
            0.5 * (lr + rr) / sample_w,
            0.5 * (lg + rg) / sample_w,
            0.5 * (lb + rb) / sample_w,
        ))

    # Gentle vertical smoothing of the seam target so no horizontal banding appears down the back
    smooth_mid: list[tuple[float, float, float]] = []
    for y in range(UV_SIZE):
        y0 = max(0, y - 4)
        y1 = min(UV_SIZE - 1, y + 4)
        cnt = y1 - y0 + 1
        sr = sum(mid_rows[yy][0] for yy in range(y0, y1 + 1)) / cnt
        sg = sum(mid_rows[yy][1] for yy in range(y0, y1 + 1)) / cnt
        sb = sum(mid_rows[yy][2] for yy in range(y0, y1 + 1)) / cnt
        smooth_mid.append((sr, sg, sb))

    # Apply cosine-eased blend on both edges toward smooth_mid[y] (preserving high-freq micro detail)
    for y in range(UV_SIZE):
        mr, mg, mb = smooth_mid[y]
        for k in range(bw):
            # w = 1.0 right at edge (k=0), smoothly easing to 0.0 at k=bw
            t = k / float(bw)
            w = 0.5 * (1.0 + math.cos(math.pi * t))
            # Left edge x = k
            r, g, b = px[k, y]
            px[k, y] = (
                max(0, min(255, int(round(r * (1.0 - w) + mr * w)))),
                max(0, min(255, int(round(g * (1.0 - w) + mg * w)))),
                max(0, min(255, int(round(b * (1.0 - w) + mb * w)))),
            )
            # Right edge x = 511 - k
            rx = UV_SIZE - 1 - k
            r2, g2, b2 = px[rx, y]
            px[rx, y] = (
                max(0, min(255, int(round(r2 * (1.0 - w) + mr * w)))),
                max(0, min(255, int(round(g2 * (1.0 - w) + mg * w)))),
                max(0, min(255, int(round(b2 * (1.0 - w) + mb * w)))),
            )
    return out


def _heal_neck_seam(
    img_rgb: Image.Image,
    skin_rgb: tuple[float, float, float],
    neck_start_y: int = 378,
) -> tuple[Image.Image, tuple[float, float, float]]:
    """
    Smoothly blend the lower neck band (y >= neck_start_y) into a clean, uniform skin tone
    free of shirt collars, shadows, or harsh edges, and return (healed_img, exact_neck_rgb)
    so body_arms can be color-matched to the EXACT bottom-neck RGB (zero neck-to-torso seam!).
    """
    # Natural NBA 2K14 neck tone is ~90% of cheek luminance (matching retail png0195.iff neck/torso ratio!)
    nr = max(18.0, min(240.0, skin_rgb[0] * 0.90))
    ng = max(15.0, min(235.0, skin_rgb[1] * 0.89))
    nb = max(12.0, min(230.0, skin_rgb[2] * 0.89))
    neck_rgb = (nr, ng, nb)

    out = img_rgb.convert("RGB").copy()
    px = out.load()
    y0 = max(345, min(420, int(neck_start_y)))
    full_y = min(456, y0 + 62)
    span = float(max(20, full_y - y0))

    for y in range(y0, UV_SIZE):
        # Smooth S-curve transition from real jaw/upper-neck into 100% uniform neck_rgb by y=full_y
        u = min(1.0, (y - y0) / span)
        w = 0.5 * (1.0 - math.cos(math.pi * u))
        for x in range(UV_SIZE):
            r, g, b = px[x, y]
            grain = ((((x * 29 + y * 67) ^ (x * y)) & 3) - 1) * 1.2
            tr = nr + grain
            tg = ng + grain
            tb = nb + grain
            px[x, y] = (
                max(0, min(255, int(round(r * (1.0 - w) + tr * w)))),
                max(0, min(255, int(round(g * (1.0 - w) + tg * w)))),
                max(0, min(255, int(round(b * (1.0 - w) + tb * w)))),
            )
    return out, neck_rgb


def _make_feathered_ellipse_mask(box: tuple[int, int, int, int], blur_radius: float, strength: float = 1.0) -> Image.Image:
    mask = Image.new("L", (UV_SIZE, UV_SIZE), 0)
    draw = ImageDraw.Draw(mask)
    fill = max(0, min(255, int(round(255 * strength))))
    draw.ellipse(box, fill=fill)
    if blur_radius > 0:
        mask = mask.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    return mask


def _color_match_layer(
    layer_rgba: Image.Image,
    src_box: tuple[int, int, int, int],
    target_rgb: tuple[float, float, float],
    strength: float = 0.75,
) -> Image.Image:
    """Shift layer RGB mean toward target_rgb so side-profile / front-photo tones blend invisibly."""
    src_rgb = _sample_region_rgb(layer_rgba, src_box)
    r, g, b, a = layer_rgba.split()
    out_ch = []
    for ch, s, t in ((r, src_rgb[0], target_rgb[0]), (g, src_rgb[1], target_rgb[1]), (b, src_rgb[2], target_rgb[2])):
        ratio = (t / max(10.0, s))
        ratio = max(0.6, min(1.55, 1.0 + (ratio - 1.0) * strength))
        lut = [max(0, min(255, int(round(i * ratio)))) for i in range(256)]
        out_ch.append(ch.point(lut))
    return Image.merge("RGBA", (*out_ch, a))


def _apply_tone_adjustments(img: Image.Image, warmth: float, brightness: float, contrast: float) -> Image.Image:
    rgb = img.convert("RGB")
    if abs(brightness - 1.0) > 0.01:
        rgb = ImageEnhance.Brightness(rgb).enhance(brightness)
    if abs(contrast - 1.0) > 0.01:
        rgb = ImageEnhance.Contrast(rgb).enhance(contrast)
    if abs(warmth) > 0.01:
        r, g, b = rgb.split()
        r_lut = [max(0, min(255, int(round(i + warmth * 14)))) for i in range(256)]
        g_lut = [max(0, min(255, int(round(i + warmth * 4)))) for i in range(256)]
        b_lut = [max(0, min(255, int(round(i - warmth * 10)))) for i in range(256)]
        rgb = Image.merge("RGB", (r.point(r_lut), g.point(g_lut), b.point(b_lut)))
    out = rgb.convert("RGBA")
    out.putalpha(img.split()[3])
    return out


def _build_clean_specular_alpha(base_diffuse: Image.Image | None, bald_mode: bool) -> Image.Image:
    """
    Build clean DXT5 specular/gloss alpha channel for NBA 2K14 face diffuse.
    Preserves eye/nostril/ear low-alpha cutouts from base_diffuse while removing base beard/hair patches.
    """
    clean_a = Image.new("L", (UV_SIZE, UV_SIZE), 245)
    if base_diffuse is not None:
        base_a = base_diffuse.convert("RGBA").resize((UV_SIZE, UV_SIZE), Image.Resampling.BILINEAR).split()[3]
        if not bald_mode:
            return base_a
        # Keep only eye sockets, nostrils, inner mouth, and inner ear cutouts from base alpha;
        # smooth out beard/hair matte patches so bald scalp & clean jawline shade evenly!
        cutout_mask = Image.new("L", (UV_SIZE, UV_SIZE), 0)
        d = ImageDraw.Draw(cutout_mask)
        d.ellipse((178, 166, 232, 204), fill=255)  # left eye
        d.ellipse((280, 166, 334, 204), fill=255)  # right eye
        d.ellipse((230, 240, 282, 262), fill=255)  # nostrils
        d.ellipse((220, 276, 292, 314), fill=220)  # mouth line
        d.ellipse((80, 196, 108, 244), fill=220)   # left ear
        d.ellipse((404, 198, 432, 246), fill=220)  # right ear
        cutout_mask = cutout_mask.filter(ImageFilter.GaussianBlur(radius=4))
        return Image.composite(base_a, clean_a, cutout_mask)
    return clean_a


def _generate_fresh_green_normal_map(
    new_diffuse_rgb: Image.Image,
    strength: float = 1.0,
) -> Image.Image:
    """
    Generate a clean, brand-new NBA 2K14 green normal map (DXT5nm swizzled:
    R=0, G=128-dh/dx [Nx], B=0, A=128+dh/dy [Ny]) directly from the custom face
    diffuse texture so base-player beard/wrinkle bumps vanish and normals stay
    100% aligned with Full UV textures & custom Blender UV edits.
    """
    src = new_diffuse_rgb.convert("RGB").resize((UV_SIZE, UV_SIZE), Image.Resampling.BILINEAR)
    gray = src.convert("L")
    # Gently lift jet-black hair shadows (<42) so hairlines don't create harsh specular cliffs
    lut = [int(round(34 + (i / 42.0) * 8)) if i < 42 else i for i in range(256)]
    h_soft = gray.point(lut)

    h_fine = h_soft.filter(ImageFilter.GaussianBlur(radius=0.9))
    h_med = h_soft.filter(ImageFilter.GaussianBlur(radius=2.8))

    s = max(0.15, min(2.0, float(strength)))
    scale_f = 5.2 / s
    scale_m = 2.8 / s

    kx_f = ImageFilter.Kernel((3, 3), (1, 0, -1, 2, 0, -2, 1, 0, -1), scale=scale_f, offset=128)
    ky_f = ImageFilter.Kernel((3, 3), (1, 2, 1, 0, 0, 0, -1, -2, -1), scale=scale_f, offset=128)
    kx_m = ImageFilter.Kernel((3, 3), (1, 0, -1, 2, 0, -2, 1, 0, -1), scale=scale_m, offset=128)
    ky_m = ImageFilter.Kernel((3, 3), (1, 2, 1, 0, 0, 0, -1, -2, -1), scale=scale_m, offset=128)

    g_ch = Image.blend(h_fine.filter(kx_f), h_med.filter(kx_m), 0.55)
    a_ch = Image.blend(h_fine.filter(ky_f), h_med.filter(ky_m), 0.55)

    # Neutral 3px outer border prevents wrap-seam artifacts at the back of the head
    for ch in (g_ch, a_ch):
        ImageDraw.Draw(ch).rectangle((0, 0, UV_SIZE - 1, UV_SIZE - 1), outline=128, width=3)

    zero_ch = Image.new("L", (UV_SIZE, UV_SIZE), 0)
    return Image.merge("RGBA", (zero_ch, g_ch, zero_ch, a_ch))


def _enhance_green_normal_map(
    base_normal: Image.Image | None,
    new_diffuse_rgb: Image.Image,
    bald_mode: bool = True,
    detail_strength: float = 0.35,
    fresh_normal: bool = True,
) -> Image.Image:
    """
    Build an NBA 2K14 green normal map (DXT5nm: R=0, G=Nx, B=0, A=Ny).
    When fresh_normal=True (default), synthesizes a brand-new normal map directly
    from new_diffuse_rgb so base beard/wrinkle bumps are removed and Blender UV
    alignments match 100%. Otherwise adapts base_normal cleanly.
    """
    if fresh_normal or base_normal is None:
        return _generate_fresh_green_normal_map(new_diffuse_rgb, strength=0.95)

    norm = base_normal.convert("RGBA").resize((UV_SIZE, UV_SIZE), Image.Resampling.BILINEAR)
    if bald_mode:
        # Smooth scalp & lower jaw/beard regions so base player's stubble/hairline bumps vanish
        smoothed = norm.filter(ImageFilter.GaussianBlur(radius=5))
        scalp_mask = Image.new("L", (UV_SIZE, UV_SIZE), 0)
        d = ImageDraw.Draw(scalp_mask)
        d.rectangle((0, 0, 512, 138), fill=230)      # scalp/hairline
        d.ellipse((150, 312, 362, 412), fill=160)    # beard/jaw smoothing
        scalp_mask = scalp_mask.filter(ImageFilter.GaussianBlur(radius=14))
        norm = Image.composite(smoothed, norm, scalp_mask)

    if detail_strength <= 0.01:
        return norm

    # Subtle micro-bump from luminance gradients (verified 2K14 sign: G=-dx, A=+dy)
    gray = new_diffuse_rgb.convert("L").filter(ImageFilter.GaussianBlur(radius=1.0))
    gpx = gray.load()
    r, g, b, a = norm.split()
    g_out = g.load()
    a_out = a.load()
    scale = detail_strength * 0.45
    for y in range(145, 345):
        for x in range(155, 357):
            dx = (gpx[x + 1, y] - gpx[x - 1, y]) * scale
            dy = (gpx[x, y + 1] - gpx[x, y - 1]) * scale
            rx = (x - 256.0) / 102.0
            ry = (y - 245.0) / 100.0
            w = max(0.0, 1.0 - (rx * rx + ry * ry))
            if w > 0.0:
                g_out[x, y] = max(0, min(255, int(round(g_out[x, y] - dx * w))))
                a_out[x, y] = max(0, min(255, int(round(a_out[x, y] + dy * w))))
    return Image.merge("RGBA", (r, g, b, a))


def _estimate_body_clean_skin(body_rgb: Image.Image) -> tuple[float, float, float]:
    """
    Estimate true bare-skin RGB on an NBA 2K14 body_arms texture even if BOTH arms have tattoos.
    Samples the upper body/arms (y=8%..64%), favors warm skin hues (R >= G >= B-4), and takes
    the 60th..86th luminance percentile so dark tattoo ink never drags clean_rgb down
    (which previously caused over-brightened bodies!).
    """
    w, h = body_rgb.size
    crop = body_rgb.crop((int(w * 0.06), int(h * 0.08), int(w * 0.94), int(h * 0.64)))
    # Downsample slightly for speed
    small = crop.resize((min(160, crop.width), min(110, crop.height)), Image.Resampling.BILINEAR)
    px = list(small.getdata())
    warm = [c for c in px if c[0] >= c[1] - 2 and c[1] >= c[2] - 6 and (c[0] + c[1] + c[2]) > 75]
    pool = warm if len(warm) >= 120 else px
    if not pool:
        return (140.0, 100.0, 74.0)
    pool.sort(key=lambda c: 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2])
    n = len(pool)
    lo, hi = int(n * 0.58), max(int(n * 0.86), int(n * 0.58) + 1)
    band = pool[lo:hi]
    return (
        sum(c[0] for c in band) / len(band),
        sum(c[1] for c in band) / len(band),
        sum(c[2] for c in band) / len(band),
    )


def _normalized_inpaint_tattoos(
    body_rgb: Image.Image,
    tattoo_mask: Image.Image,
    clean_rgb: tuple[float, float, float],
    blur_radius: float = 20.0,
) -> Image.Image:
    """
    Reconstruct tattoo-covered skin using normalized convolution:
      reconstructed = blur(body * keep_mask) / blur(keep_mask)
    Unlike naive blurring (which smears black ink into dark gray bruises), this averages ONLY
    clean bare-skin pixels around the tattoo, smoothly blending toward clean_rgb across wide sleeves.
    """
    w, h = body_rgb.size
    keep_mask = ImageOps.invert(tattoo_mask)  # 255 = clean skin, 0 = tattoo

    # Zero out tattoo pixels in a copy before blurring
    zero_img = Image.new("RGB", (w, h), (0, 0, 0))
    clean_only = Image.composite(body_rgb, zero_img, keep_mask)

    num_blur = clean_only.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    den_blur = keep_mask.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    # Secondary wider field for huge full-sleeve regions where den_blur approaches 0
    wide_r = blur_radius * 2.2
    num_wide = clean_only.filter(ImageFilter.GaussianBlur(radius=wide_r))
    den_wide = keep_mask.filter(ImageFilter.GaussianBlur(radius=wide_r))

    out = body_rgb.copy()
    opx = out.load()
    tpx = tattoo_mask.load()
    npx = num_blur.load()
    dpx = den_blur.load()
    nwpx = num_wide.load()
    dwpx = den_wide.load()
    cr, cg, cb = clean_rgb

    for y in range(h):
        for x in range(w):
            mv = tpx[x, y]
            if mv == 0:
                continue
            alpha = mv / 255.0
            d1 = dpx[x, y] / 255.0
            d2 = dwpx[x, y] / 255.0
            if d1 > 0.14:
                rr = npx[x, y][0] / d1
                rg = npx[x, y][1] / d1
                rb = npx[x, y][2] / d1
            elif d2 > 0.08:
                rr = nwpx[x, y][0] / d2
                rg = nwpx[x, y][1] / d2
                rb = nwpx[x, y][2] / d2
            else:
                rr, rg, rb = cr, cg, cb

            # Gently anchor very wide sleeves toward clean_rgb (keeps realistic skin tone, zero gray tint)
            if d1 < 0.25:
                anchor = min(0.55, (0.25 - d1) * 2.0)
                rr = rr * (1.0 - anchor) + cr * anchor
                rg = rg * (1.0 - anchor) + cg * anchor
                rb = rb * (1.0 - anchor) + cb * anchor

            # Subtle pore micro-grain so scrubbed arms look like natural skin, not plastic
            grain = ((((x * 41 + y * 83) ^ (x * y)) & 3) - 1) * 1.4
            rr = max(0.0, min(255.0, rr + grain))
            rg = max(0.0, min(255.0, rg + grain))
            rb = max(0.0, min(255.0, rb + grain))

            orig = opx[x, y]
            opx[x, y] = (
                int(round(orig[0] * (1.0 - alpha) + rr * alpha)),
                int(round(orig[1] * (1.0 - alpha) + rg * alpha)),
                int(round(orig[2] * (1.0 - alpha) + rb * alpha)),
            )
    return out


def extract_face_neck_rgb(face_diffuse: Image.Image) -> tuple[float, float, float]:
    """Sample lower-neck skin tone from an existing 512x512 face_diffuse for Body-Only patching."""
    rgb = face_diffuse.convert("RGBA").resize((UV_SIZE, UV_SIZE), Image.Resampling.BILINEAR)
    neck = _sample_region_rgb(rgb, (48, 435, 464, 502))
    # Fallback to 90% of cheek RGB if neck area is somehow black/invalid
    if sum(neck) < 45.0:
        cheek = _estimate_skin_rgb(rgb)
        return (cheek[0] * 0.90, cheek[1] * 0.89, cheek[2] * 0.89)
    return neck


def match_body_texture(
    base_body: Image.Image,
    target_skin_rgb: tuple[float, float, float],
    remove_tattoos: bool = True,
    tattoo_mode: str | None = None,
    body_brightness: float = 1.0,
    body_warmth: float = 0.0,
    body_contrast: float = 1.0,
    body_saturation: float = 1.0,
) -> Image.Image:
    """
    Color-match the NBA 2K14 body/arms/hands DXT1 texture to the user's face/neck skin tone,
    clean built-in tattoos (including dual-arm sleeves & chest ink), and apply optional manual
    body tone adjustments (brightness, warmth, contrast, saturation).
    """
    body = base_body.convert("RGB")
    w, h = body.size

    # Resolve tattoo cleanup mode ("off" | "auto" | "deep")
    mode = (tattoo_mode or ("auto" if remove_tattoos else "off")).strip().lower()
    if mode not in ("off", "auto", "deep"):
        mode = "auto" if remove_tattoos else "off"

    # Sample true bare skin using upper-quartile warm pixels (immune to dark tattoo skew!)
    clean_rgb = _estimate_body_clean_skin(body)
    clean_lum = 0.299 * clean_rgb[0] + 0.587 * clean_rgb[1] + 0.114 * clean_rgb[2]
    clean_rb = clean_rgb[0] - clean_rgb[2]
    clean_rg = clean_rgb[0] - clean_rgb[1]

    if mode in ("auto", "deep"):
        # Step 1: Mirror cleaner arm half onto tattoo-heavier arm half (fast & preserves real muscle shading
        # whenever at least one arm is clean, e.g., Kobe Bryant).
        def _ink_fraction(box: tuple[int, int, int, int]) -> float:
            crop = body.crop(box)
            px = list(crop.getdata())
            if not px:
                return 0.0
            ink = 0
            for r, g, b in px:
                lum = 0.299 * r + 0.587 * g + 0.114 * b
                if lum < clean_lum * 0.74 or (r - b) < clean_rb * 0.45:
                    ink += 1
            return ink / float(len(px))

        left_ink = _ink_fraction((int(w * 0.08), int(h * 0.12), int(w * 0.44), int(h * 0.66)))
        right_ink = _ink_fraction((int(w * 0.56), int(h * 0.12), int(w * 0.92), int(h * 0.66)))

        # Only mirror if one side is meaningfully cleaner than the other
        if abs(left_ink - right_ink) > 0.015:
            mirrored = ImageOps.mirror(body)
            arm_mask = Image.new("L", (w, h), 0)
            if left_ink <= right_ink:
                ImageDraw.Draw(arm_mask).rectangle((int(w * 0.55), int(h * 0.10), int(w * 0.96), int(h * 0.68)), fill=255)
            else:
                ImageDraw.Draw(arm_mask).rectangle((int(w * 0.04), int(h * 0.10), int(w * 0.45), int(h * 0.68)), fill=255)
            arm_mask = arm_mask.filter(ImageFilter.GaussianBlur(radius=10))
            body = Image.composite(mirrored, body, arm_mask)

        # Step 2: Normalized-convolution tattoo scrubber across torso, chest, shoulders & BOTH arms
        # (preserves hands, palms & fingers below y=68%!)
        deep = (mode == "deep")
        local_ref = body.filter(ImageFilter.GaussianBlur(radius=max(12, w // 22)))
        bpx = body.load()
        rpx = local_ref.load()
        tmask = Image.new("L", (w, h), 0)
        tpx = tmask.load()

        y_start = int(h * (0.02 if deep else 0.06))
        y_end = int(h * 0.68)
        lum_abs_thresh = clean_lum * (0.83 if deep else 0.72)
        lum_rel_drop = 9.0 if deep else 14.0
        rb_min = clean_rb * (0.58 if deep else 0.38)
        rg_dev_max = 12.0 if deep else 18.0

        for y in range(y_start, y_end):
            for x in range(w):
                r, g, b = bpx[x, y]
                rr, rg, rb = rpx[x, y]
                lum = 0.299 * r + 0.587 * g + 0.114 * b
                ref_lum = 0.299 * rr + 0.587 * rg + 0.114 * rb
                is_dark_ink = (lum < lum_abs_thresh) or (ref_lum - lum > lum_rel_drop and lum < clean_lum * 0.90)
                is_colored_ink = ((r - b) < rb_min and lum < clean_lum * 0.92) or (
                    abs((r - g) - clean_rg) > rg_dev_max and lum < clean_lum * 0.90
                )
                if is_dark_ink or is_colored_ink:
                    tpx[x, y] = 255

        # Dilate & feather tattoo mask so dark outlines and ink edges are 100% covered
        tmask = tmask.filter(ImageFilter.MaxFilter(size=7 if deep else 5))
        tmask = tmask.filter(ImageFilter.GaussianBlur(radius=4.5 if deep else 3.0))
        body = _normalized_inpaint_tattoos(
            body,
            tmask,
            clean_rgb=clean_rgb,
            blur_radius=max(16.0, w / 22.0) if deep else max(12.0, w / 30.0),
        )
        # Re-estimate bare skin after tattoo removal so color-match ratio is exact
        clean_rgb = _estimate_body_clean_skin(body)

    # Step 3: Shift overall RGB gain from base bare skin -> target_skin_rgb (wider clamp handles very pale/dark donors!)
    r, g, b = body.split()
    out_ch = []
    for ch, s, t in ((r, clean_rgb[0], target_skin_rgb[0]), (g, clean_rgb[1], target_skin_rgb[1]), (b, clean_rgb[2], target_skin_rgb[2])):
        ratio = max(0.35, min(2.20, t / max(15.0, s)))
        lut = [max(0, min(255, int(round(i * ratio)))) for i in range(256)]
        out_ch.append(ch.point(lut))
    matched = Image.merge("RGB", tuple(out_ch))

    # Step 4: Apply user's manual Body Texture fine-tuning (Brightness, Contrast, Saturation, Warmth)
    if abs(body_brightness - 1.0) > 0.005:
        matched = ImageEnhance.Brightness(matched).enhance(max(0.35, min(1.8, body_brightness)))
    if abs(body_contrast - 1.0) > 0.005:
        matched = ImageEnhance.Contrast(matched).enhance(max(0.5, min(1.6, body_contrast)))
    if abs(body_saturation - 1.0) > 0.005:
        matched = ImageEnhance.Color(matched).enhance(max(0.3, min(1.8, body_saturation)))
    if abs(body_warmth) > 0.01:
        mr, mg, mb = matched.split()
        r_lut = [max(0, min(255, int(round(i + body_warmth * 16)))) for i in range(256)]
        g_lut = [max(0, min(255, int(round(i + body_warmth * 5)))) for i in range(256)]
        b_lut = [max(0, min(255, int(round(i - body_warmth * 12)))) for i in range(256)]
        matched = Image.merge("RGB", (mr.point(r_lut), mg.point(g_lut), mb.point(b_lut)))

    return matched.convert("RGBA")


def _suppress_non_skin_border(
    layer_rgba: Image.Image,
    mask: Image.Image,
    skin_rgb: tuple[float, float, float],
    core_box: tuple[int, int, int, int],
) -> Image.Image:
    """
    Softly zero out mask pixels outside `core_box` whose color differs strongly from `skin_rgb`
    (prevents bedroom walls, dark backgrounds, or shirts from bleeding onto the neck/cheeks).
    """
    cx0, cy0, cx1, cy1 = core_box
    ecx = 0.5 * (cx0 + cx1)
    ecy = 0.5 * (cy0 + cy1)
    erx = max(1.0, 0.5 * (cx1 - cx0))
    ery = max(1.0, 0.5 * (cy1 - cy0))
    sr, sg, sb = skin_rgb
    out_mask = mask.copy()
    mpx = out_mask.load()
    lpx = layer_rgba.load()
    for y in range(UV_SIZE):
        dy = (y - ecy) / ery
        dy2 = dy * dy
        for x in range(UV_SIZE):
            mv = mpx[x, y]
            if mv == 0:
                continue
            # Always keep central facial features (eyes, eyebrows, nose, lips) untouched inside ellipse
            dx = (x - ecx) / erx
            if dx * dx + dy2 <= 1.0:
                continue
            r, g, b, a = lpx[x, y]
            if a < 64:
                mpx[x, y] = 0
                continue
            dist = math.sqrt((r - sr) ** 2 + (g - sg) ** 2 + (b - sb) ** 2)
            if dist > 78.0:
                fade = max(0.0, 1.0 - (dist - 78.0) / 48.0)
                mpx[x, y] = int(round(mv * fade))
    return out_mask.filter(ImageFilter.GaussianBlur(radius=5))


def _parse_hex_rgb(hex_str: str, default: tuple[int, int, int] = (28, 25, 23)) -> tuple[int, int, int]:
    s = (hex_str or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            pass
    return default


def _apply_scalp_hairstyle(
    preview_rgb: Image.Image,
    *,
    hair_style: str,
    hair_color: str = "#1f1c1a",
    hairline_offset: float = 0.0,
) -> tuple[Image.Image, Image.Image | None]:
    """
    Synthesize realistic, seamless scalp hair directly onto the 512x512 NBA 2K14 head UV
    (crown, forehead hairline, temples, above/behind ears, and back-of-head nape).

    Strictly left-right symmetric at the x=0 <-> x=511 wrap boundary so the back of the head
    never gets a vertical seam, and stops well above the neck seam (y >= 365).
    Returns (updated_rgb, hair_alpha_mask).
    """
    style = (hair_style or "bald").strip().lower()
    if style in ("bald", "keep_base", ""):
        return preview_rgb, None

    hr, hg, hb = _parse_hex_rgb(hair_color)
    salt_pepper = style == "receding" or (abs(hr - hg) < 8 and abs(hg - hb) < 8 and 65 <= hr <= 130)
    hl_shift = max(-26.0, min(26.0, float(hairline_offset)))

    mask = Image.new("L", (UV_SIZE, UV_SIZE), 0)
    mpx = mask.load()

    # For each UV pixel (x, y), compute symmetric horizontal distance `u` from center front (x=255.5):
    #   u = 0.0  -> center forehead / face midline
    #   u ~ 0.35 -> temples (x ~ 166 / 345)
    #   u ~ 0.63 -> ears (x ~ 94 / 416, y ~ 218)
    #   u = 1.0  -> back of head wrap seam (x=0 / 511)
    for y in range(UV_SIZE):
        if y > 355:
            continue
        for x in range(UV_SIZE):
            u = abs(x - 255.5) / 255.5  # 0 (front center) -> 1 (back center)

            # Determine lower hair boundary y_lim(u) and edge softness & density per hairstyle
            if style == "high_fade":
                # Sharp crisp lineup across forehead (u < 0.34), rises cleanly above temples/sides
                if u < 0.34:
                    y_lim = 114.0 + hl_shift + 4.0 * (u / 0.34) ** 2
                    feather = 7.0
                    density = 0.94
                elif u < 0.52:
                    t = (u - 0.34) / 0.18
                    y_lim = (118.0 + hl_shift) * (1.0 - t) + (108.0 + hl_shift * 0.6) * t
                    feather = 18.0
                    density = 0.94 - 0.40 * t
                else:
                    t = (u - 0.52) / 0.48
                    y_lim = 108.0 + hl_shift * 0.5 + 32.0 * t
                    feather = 28.0
                    density = 0.54 - 0.18 * t

            elif style == "low_fade":
                # Full top + temples, tapering smoothly down the sides & back
                if u < 0.38:
                    y_lim = 116.0 + hl_shift + 10.0 * (u / 0.38) ** 2
                    feather = 12.0
                    density = 0.92
                elif u < 0.58:
                    t = (u - 0.38) / 0.20
                    y_lim = 126.0 + hl_shift + 58.0 * t
                    feather = 22.0
                    density = 0.92 - 0.28 * t
                else:
                    t = (u - 0.58) / 0.42
                    y_lim = 184.0 + 78.0 * t
                    feather = 32.0
                    density = 0.68 - 0.16 * t

            elif style == "receding":
                # Classic veteran / Tito hairline: higher V-recession at temples (u ~ 0.32), fuller sides & back
                temple_dip = math.exp(-((u - 0.30) / 0.14) ** 2) * 26.0
                if u < 0.46:
                    y_lim = 106.0 + hl_shift - temple_dip + 14.0 * (u / 0.46) ** 2
                    feather = 15.0
                    density = 0.84
                elif u < 0.68:
                    t = (u - 0.46) / 0.22
                    y_lim = 120.0 + hl_shift * 0.6 + 98.0 * t
                    feather = 18.0
                    density = 0.86
                else:
                    t = (u - 0.68) / 0.32
                    y_lim = 218.0 + 82.0 * t
                    feather = 20.0
                    density = 0.88

            elif style == "buzz":
                # Even short buzz cut wrapping cleanly over forehead, temples, around ears & back nape
                if u < 0.36:
                    y_lim = 114.0 + hl_shift + 8.0 * (u / 0.36) ** 2
                    feather = 14.0
                    density = 0.72
                elif u < 0.56:
                    t = (u - 0.36) / 0.20
                    y_lim = 122.0 + hl_shift + 68.0 * t
                    feather = 16.0
                    density = 0.70
                else:
                    t = (u - 0.56) / 0.44
                    y_lim = 190.0 + 98.0 * t
                    feather = 20.0
                    density = 0.72

            else:
                # "short_crop" or "side_part": rich full short crew/classic cut covering crown, temples & nape
                if u < 0.38:
                    y_lim = 122.0 + hl_shift + 12.0 * (u / 0.38) ** 2
                    feather = 12.0
                    density = 0.95
                elif u < 0.58:
                    t = (u - 0.38) / 0.20
                    y_lim = 134.0 + hl_shift + 62.0 * t
                    feather = 14.0
                    density = 0.93
                else:
                    t = (u - 0.58) / 0.42
                    y_lim = 196.0 + 114.0 * t
                    feather = 18.0
                    density = 0.94

            # Carve clean notch around ear region so hair never paints over the ears (ears ~ x=94/416, y=218)
            ear_dx = (u - 0.635) / 0.085
            ear_dy = (y - 218.0) / 36.0
            ear_dist2 = ear_dx * ear_dx + ear_dy * ear_dy
            ear_cut = 1.0
            if ear_dist2 < 1.35:
                ear_cut = max(0.0, min(1.0, (ear_dist2 - 0.65) / 0.70))

            # Vertical fade near y_lim
            if y <= y_lim - feather:
                alpha = density
            elif y < y_lim + feather:
                t = (y - (y_lim - feather)) / max(1.0, 2.0 * feather)
                # Smoothstep falloff
                alpha = density * (1.0 - (3.0 * t * t - 2.0 * t * t * t))
            else:
                alpha = 0.0

            # Taper sides lightly toward the bottom edge for fades
            if style in ("low_fade", "high_fade") and y > 135 and u > 0.42:
                fade_t = min(1.0, (y - 135.0) / 140.0)
                alpha *= max(0.0, 1.0 - fade_t * (0.78 if style == "high_fade" else 0.55))

            alpha *= ear_cut
            if alpha > 0.005:
                mpx[x, y] = max(0, min(255, int(round(alpha * 255.0))))

    mask = mask.filter(ImageFilter.GaussianBlur(radius=2.2))
    mpx = mask.load()

    out = preview_rgb.copy()
    opx = out.load()

    for y in range(UV_SIZE):
        for x in range(UV_SIZE):
            mv = mpx[x, y]
            if mv == 0:
                continue
            alpha = mv / 255.0
            # Multi-frequency vertical/angled hair strand texture (strictly symmetric across x=0/511!)
            sx = min(x, UV_SIZE - 1 - x)
            strand1 = math.sin(sx * 1.45 + math.sin(y * 0.08) * 2.2)
            strand2 = math.sin(sx * 3.10 - y * 0.14)
            micro = ((((sx * 53 + y * 97) ^ (sx * (y + 11))) & 15) - 7.5) / 7.5
            # Natural crown highlight (slight sheen on top of head around y=35..95)
            crown_hi = max(0.0, 1.0 - abs(y - 62.0) / 55.0) * 14.0
            # Slight root shadow near hairline
            strand_delta = strand1 * 7.5 + strand2 * 4.5 + micro * 5.0 + crown_hi

            # Subtle classic side-part line around x=188 (left temple) for side_part style
            part_boost = 0.0
            if style == "side_part" and 28 <= y <= 118:
                part_x = 186.0 + (y - 28.0) * 0.12
                dp = abs(x - part_x)
                if dp < 3.5:
                    part_boost = (1.0 - dp / 3.5) * 0.55

            # Optional salt-and-pepper silver flecks
            fleck = 0.0
            if salt_pepper and (((sx * 31 + y * 71) ^ (sx * y)) & 15) == 0:
                fleck = 42.0

            tr = max(6.0, min(248.0, hr + strand_delta + fleck))
            tg = max(6.0, min(246.0, hg + strand_delta * 0.96 + fleck))
            tb = max(6.0, min(244.0, hb + strand_delta * 0.92 + fleck))

            orig = opx[x, y]
            eff_a = alpha * (1.0 - part_boost)
            opx[x, y] = (
                int(round(orig[0] * (1.0 - eff_a) + tr * eff_a)),
                int(round(orig[1] * (1.0 - eff_a) + tg * eff_a)),
                int(round(orig[2] * (1.0 - eff_a) + tb * eff_a)),
            )

    return out, mask


def generate_cyberface_textures(
    front_photo: Image.Image,
    side_photo: Image.Image | None,
    base_diffuse: Image.Image | None,
    base_normal: Image.Image | None,
    base_body: Image.Image | None,
    base_ao: Image.Image | None,
    params: dict[str, Any],
) -> dict[str, Any]:
    """
    Generate the complete set of NBA 2K14 cyberface textures from Front + optional Side photos:
      - face_diffuse (512x512 RGBA DXT5)
      - face_normal  (512x512 RGBA DXT5nm)
      - body_arms    (512x512 RGBA DXT1)
      - preview_rgb  (512x512 RGB without alpha transparency artifacts for UI display)
      - recommended_skin_tone (0..5)
      - skin_rgb
    """
    f_scale_x = float(params.get("front_scale_x", 1.0))
    f_scale_y = float(params.get("front_scale_y", 1.0))
    f_off_x = float(params.get("front_offset_x", 0.0))
    f_off_y = float(params.get("front_offset_y", 0.0))
    f_rot = float(params.get("front_rotation", 0.0))

    s_scale = float(params.get("side_scale", 1.0))
    s_off_x = float(params.get("side_offset_x", 0.0))
    s_off_y = float(params.get("side_offset_y", 0.0))
    s_rot = float(params.get("side_rotation", 0.0))
    s_blend = float(params.get("side_blend", 0.75))
    s_facing_right = bool(params.get("side_facing_right", True))

    hair_style = str(params.get("hair_style") or "").strip().lower()
    if not hair_style:
        hair_style = "bald" if bool(params.get("bald_mode", True)) else "keep_base"
    hair_color = str(params.get("hair_color") or "#1f1c1a")
    hairline_offset = float(params.get("hairline_offset", 0.0))
    # Build clean scalp base whenever bald OR painting a custom scalp hairstyle
    use_clean_scalp_base = (hair_style != "keep_base")
    bald_mode = (hair_style == "bald")

    full_uv_mode = bool(params.get("full_uv_mode", False))
    auto_stretch_uv = bool(params.get("auto_stretch_uv", True))
    seamless_fix = bool(params.get("seamless_fix", True))
    remove_tattoos = bool(params.get("remove_tattoos", True))
    tattoo_mode = str(params.get("tattoo_mode") or ("auto" if remove_tattoos else "off"))
    body_brightness = float(params.get("body_brightness", 1.0))
    body_warmth = float(params.get("body_warmth", 0.0))
    body_contrast = float(params.get("body_contrast", 1.0))
    body_saturation = float(params.get("body_saturation", 1.0))
    warmth = float(params.get("warmth", 0.0))
    brightness = float(params.get("brightness", 1.0))
    contrast = float(params.get("contrast", 1.02))
    normal_detail = float(params.get("normal_detail", 0.35))

    # 1. Place aligned front photo on 512x512 UV grid
    front_uv = _transform_photo_onto_uv(
        front_photo,
        scale_x=f_scale_x,
        scale_y=f_scale_y,
        offset_x=f_off_x,
        offset_y=f_off_y,
        rotation_deg=f_rot,
        full_uv_fit=full_uv_mode,
    )
    front_uv = _apply_tone_adjustments(front_uv, warmth=warmth, brightness=brightness, contrast=contrast)
    skin_rgb = _estimate_skin_rgb(front_uv)

    # 2. Build clean bald head + neck base (or skin-matched base with original 3D hair texture)
    if full_uv_mode or use_clean_scalp_base or base_diffuse is None:
        composed = _build_bald_head_base(skin_rgb, base_ao=base_ao, warmth=0.0, brightness=1.0)
    else:
        composed = _color_match_layer(
            base_diffuse.convert("RGBA").resize((UV_SIZE, UV_SIZE), Image.Resampling.LANCZOS),
            (180, 215, 330, 265),
            skin_rgb,
            strength=0.9,
        )

    if full_uv_mode:
        # Preserve 100% of the uploaded unwrapped UV texture (face, ears, hair, dome, jaw & neck),
        # filling only truly transparent pixels with skin-matched fallback.
        alpha_ch = front_uv.split()[3].copy()
        apx = alpha_ch.load()
        has_transparency = False
        for y in range(UV_SIZE):
            for x in range(UV_SIZE):
                if apx[x, y] < 16:
                    apx[x, y] = 0
                    has_transparency = True
        if has_transparency:
            full_mask = alpha_ch.filter(ImageFilter.GaussianBlur(radius=2.0))
            composed = Image.composite(front_uv, composed, full_mask)
        else:
            composed = front_uv.copy()
    else:
        # 3. Auto-Stretch Single Front Photo cylindrically across cheeks/temples/sides (if enabled)
        front_layer = _cylindrical_stretch_front_uv(front_uv, skin_rgb, stretch_strength=0.85) if auto_stretch_uv else front_uv

        # 4. Blend optional side profile photo onto BOTH side temples/cheeks/ears (mirrored cleanly!)
        if side_photo is not None and s_blend > 0.02:
            right_side_uv = _transform_photo_onto_uv(
                side_photo,
                scale_x=s_scale,
                scale_y=s_scale,
                offset_x=135 + s_off_x,
                offset_y=s_off_y,
                rotation_deg=s_rot,
                flip_h=s_facing_right,
            )
            right_side_uv = _apply_tone_adjustments(right_side_uv, warmth=warmth, brightness=brightness, contrast=contrast)
            right_side_uv = _color_match_layer(right_side_uv, (355, 195, 425, 275), skin_rgb, strength=0.82)
            left_side_uv = ImageOps.mirror(right_side_uv)

            r_mask = _make_feathered_ellipse_mask((328, 152, 452, 342), blur_radius=22, strength=s_blend)
            r_mask = _suppress_non_skin_border(right_side_uv, r_mask, skin_rgb, core_box=(396, 195, 434, 248))
            l_mask = ImageOps.mirror(r_mask)
            r_mask = ImageChops.multiply(r_mask, right_side_uv.split()[3])
            l_mask = ImageChops.multiply(l_mask, left_side_uv.split()[3])

            composed = Image.composite(right_side_uv, composed, r_mask)
            composed = Image.composite(left_side_uv, composed, l_mask)

        # 5. Blend front photo (standard or cylindrically stretched) onto head UV with background suppression
        if auto_stretch_uv:
            outer_face_mask = _make_feathered_ellipse_mask((44, 96, 468, 412), blur_radius=34, strength=0.98)
            inner_face_mask = _make_feathered_ellipse_mask((152, 122, 360, 342), blur_radius=18, strength=1.0)
        else:
            outer_face_mask = _make_feathered_ellipse_mask((142, 102, 370, 368), blur_radius=24, strength=0.95)
            inner_face_mask = _make_feathered_ellipse_mask((162, 126, 350, 338), blur_radius=14, strength=1.0)

        front_mask = ImageChops.lighter(outer_face_mask, inner_face_mask)
        if use_clean_scalp_base:
            top_fade = Image.new("L", (UV_SIZE, UV_SIZE), 255)
            tpx = top_fade.load()
            for y in range(0, 146):
                val = max(0, min(255, int(255 * ((y - 98) / 48.0)))) if y > 98 else 0
                for x in range(UV_SIZE):
                    tpx[x, y] = val
            front_mask = ImageChops.multiply(front_mask, top_fade)

        front_mask = _suppress_non_skin_border(front_layer, front_mask, skin_rgb, core_box=(178, 150, 334, 314))
        front_mask = ImageChops.multiply(front_mask, front_layer.split()[3])
        composed = Image.composite(front_layer, composed, front_mask)

    preview_rgb = composed.convert("RGB")

    # 5b. Apply procedural scalp hairstyle overlay if selected (buzz, fades, short crop, side-part, receding)
    hair_mask: Image.Image | None = None
    if not full_uv_mode and hair_style not in ("bald", "keep_base"):
        preview_rgb, hair_mask = _apply_scalp_hairstyle(
            preview_rgb,
            hair_style=hair_style,
            hair_color=hair_color,
            hairline_offset=hairline_offset,
        )

    # 6. Seamless Back-of-Head (x=0 <-> x=511) & Neck-to-Body Harmonization
    body_target_rgb = skin_rgb
    if seamless_fix:
        preview_rgb = _heal_back_head_seam(preview_rgb, blend_width=58)
        neck_y = 394 if full_uv_mode else 376
        preview_rgb, body_target_rgb = _heal_neck_seam(preview_rgb, skin_rgb, neck_start_y=neck_y)

    # 7. Attach NBA 2K14 DXT5 specular alpha channel (matte down hair pixels so hair doesn't look glossy)
    spec_alpha = _build_clean_specular_alpha(base_diffuse, bald_mode=use_clean_scalp_base)
    if hair_mask is not None:
        matte = Image.new("L", (UV_SIZE, UV_SIZE), 18)
        spec_alpha = Image.composite(matte, spec_alpha, hair_mask)
    face_diffuse = preview_rgb.convert("RGBA")
    face_diffuse.putalpha(spec_alpha)

    # 8. Build matched green normal map (fresh from custom face by default)
    fresh_normal = bool(params.get("fresh_normal_map", True))
    face_normal = _enhance_green_normal_map(
        base_normal,
        preview_rgb,
        bald_mode=bald_mode,
        detail_strength=normal_detail,
        fresh_normal=fresh_normal,
    )

    # 9. Color-match body/arms texture to the EXACT neck seam RGB, scrub tattoos & apply user body tone tuning
    body_arms = (
        match_body_texture(
            base_body,
            body_target_rgb,
            remove_tattoos=remove_tattoos,
            tattoo_mode=tattoo_mode,
            body_brightness=body_brightness,
            body_warmth=body_warmth,
            body_contrast=body_contrast,
            body_saturation=body_saturation,
        )
        if base_body is not None
        else None
    )

    return {
        "face_diffuse": face_diffuse,
        "face_normal": face_normal,
        "body_arms": body_arms,
        "preview_rgb": preview_rgb,
        "recommended_skin_tone": recommend_ros_skin_tone(skin_rgb),
        "skin_rgb": [round(c, 1) for c in skin_rgb],
    }


def _parse_hex_rgb(hex_str: str) -> tuple[int, int, int]:
    s = (hex_str or "#1c1816").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return (28, 24, 22)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (28, 24, 22)


def recolor_hair_texture(
    hair_img: Image.Image,
    target_hex: str = "#1a1715",
    *,
    brightness: float = 1.0,
) -> Image.Image:
    """
    Recolor an NBA 2K14 3D hair diffuse texture (DXT5 RGBA or DXT1) to any target color
    while preserving 100% of its original alpha-cutout transparency and individual hair
    strand light/shadow shading. Runs in ~5 ms using Pillow LUTs.
    """
    src = hair_img.convert("RGBA")
    orig_a = src.split()[3]
    gray = src.convert("L")

    # Estimate dynamic range of opaque hair pixels so both dark & blonde base hair recolor evenly
    g_bytes = gray.tobytes()
    a_bytes = orig_a.tobytes()
    opaque_vals = [g for g, a in zip(g_bytes[::4], a_bytes[::4]) if a > 32]
    if len(opaque_vals) >= 16:
        opaque_vals.sort()
        lo = float(opaque_vals[int(len(opaque_vals) * 0.08)])
        hi = float(opaque_vals[int(len(opaque_vals) * 0.92)])
    else:
        lo, hi = 25.0, 210.0
    span = max(24.0, hi - lo)

    tr, tg, tb = _parse_hex_rgb(target_hex)
    br = max(0.35, min(2.0, float(brightness)))
    # Keep subtle cool/warm sheen on top highlights even for very dark Jet Black hair
    peak_r = min(255.0, tr * 1.38 + 26.0)
    peak_g = min(255.0, tg * 1.38 + 24.0)
    peak_b = min(255.0, tb * 1.38 + 23.0)

    lut_r: list[int] = []
    lut_g: list[int] = []
    lut_b: list[int] = []
    for i in range(256):
        t = max(0.0, min(1.0, (i - lo) / span))
        # Rich strand curve: deep shadowed roots -> natural mid-tone -> crisp strand sheen
        shade = (0.36 + 0.92 * (t ** 0.92)) * br
        sheen = max(0.0, (t - 0.72) / 0.28) ** 1.6 * 0.28 * br
        rr = tr * shade * (1.0 - sheen) + peak_r * sheen
        gg = tg * shade * (1.0 - sheen) + peak_g * sheen
        bb = tb * shade * (1.0 - sheen) + peak_b * sheen
        lut_r.append(max(0, min(255, int(round(rr)))))
        lut_g.append(max(0, min(255, int(round(gg)))))
        lut_b.append(max(0, min(255, int(round(bb)))))

    out_r = gray.point(lut_r)
    out_g = gray.point(lut_g)
    out_b = gray.point(lut_b)
    return Image.merge("RGBA", (out_r, out_g, out_b, orig_a))
