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


def _transform_photo_onto_uv(
    photo: Image.Image,
    *,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    rotation_deg: float = 0.0,
    flip_h: bool = False,
) -> Image.Image:
    """
    Place a user photo onto a 512x512 RGBA canvas with interactive scale/offset/rotation.
    At scale=1.0, offset=(0,0), the photo is fit so its shorter side = 360 px centered at (256, 232).
    """
    src = ImageOps.exif_transpose(photo).convert("RGBA")
    if flip_h:
        src = ImageOps.mirror(src)

    w, h = src.size
    base_fit = 360.0 / max(1, min(w, h))
    new_w = max(8, int(round(w * base_fit * scale_x)))
    new_h = max(8, int(round(h * base_fit * scale_y)))
    resized = src.resize((new_w, new_h), Image.Resampling.LANCZOS)

    if abs(rotation_deg) > 0.05:
        resized = resized.rotate(-rotation_deg, resample=Image.Resampling.BICUBIC, expand=True)

    canvas = Image.new("RGBA", (UV_SIZE, UV_SIZE), (0, 0, 0, 0))
    cx = int(round(256 + offset_x - resized.width / 2))
    cy = int(round(232 + offset_y - resized.height / 2))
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
    preserving subtle 3D ambient shading from the base AO map so the head never looks flat.
    """
    r0 = max(18, min(245, skin_rgb[0] * brightness + warmth * 14))
    g0 = max(15, min(240, skin_rgb[1] * brightness + warmth * 4))
    b0 = max(12, min(235, skin_rgb[2] * brightness - warmth * 10))

    canvas = Image.new("RGB", (UV_SIZE, UV_SIZE), (int(r0), int(g0), int(b0)))

    # Add subtle natural vertical & crown shading (slightly warmer/brighter crown, softer shadow under chin/neck)
    shade = Image.new("L", (UV_SIZE, UV_SIZE), 235)
    spx = shade.load()
    for y in range(UV_SIZE):
        # Slightly brighter on forehead/scalp dome, darker at very bottom neck seam
        if y < 120:
            v = 232 + int(10 * (y / 120.0))
        elif y < 340:
            v = 242
        else:
            t = (y - 340) / 172.0
            v = int(242 - 36 * t)
        for x in range(UV_SIZE):
            # Subtle lateral wrap shading toward back of skull (x near 0 or 512)
            dx = abs(x - 256) / 256.0
            val = max(160, min(255, v - int(18 * (dx * dx))))
            spx[x, y] = val

    if base_ao is not None:
        ao_l = base_ao.convert("L").resize((UV_SIZE, UV_SIZE), Image.Resampling.BILINEAR)
        # Gentle 32% AO influence so nose/ear/chin crevices have realistic depth without base-player artifacts
        ao_soft = Image.blend(Image.new("L", (UV_SIZE, UV_SIZE), 245), ao_l, 0.32)
        shade = ImageChops.multiply(shade, ao_soft)

    shade_rgb = Image.merge("RGB", (shade, shade, shade))
    shaded = ImageChops.multiply(canvas, shade_rgb)
    # Normalize slight darkening from multiply(242/255)
    shaded = ImageEnhance.Brightness(shaded).enhance(1.07)
    return shaded.convert("RGBA")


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


def _enhance_green_normal_map(
    base_normal: Image.Image | None,
    new_diffuse_rgb: Image.Image,
    bald_mode: bool = True,
    detail_strength: float = 0.35,
) -> Image.Image:
    """
    Adapt the base NBA 2K14 green normal map (DXT5nm: G=Y, A=X) by:
    1) Smoothing out base hair/beard bump noise when bald_mode is enabled.
    2) Subtly injecting facial micro-detail (brows, nose, lips) from the new diffuse luminance.
    """
    if base_normal is None:
        return Image.new("RGBA", (UV_SIZE, UV_SIZE), (128, 128, 128, 128))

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

    # Subtle micro-bump from luminance gradients inside the inner face region
    gray = new_diffuse_rgb.convert("L").filter(ImageFilter.GaussianBlur(radius=1.0))
    # Horizontal (dx -> Alpha) and Vertical (dy -> Green) finite differences
    gpx = gray.load()
    r, g, b, a = norm.split()
    g_out = g.load()
    a_out = a.load()
    scale = detail_strength * 0.45
    for y in range(145, 345):
        for x in range(155, 357):
            dx = (gpx[x + 1, y] - gpx[x - 1, y]) * scale
            dy = (gpx[x, y + 1] - gpx[x, y - 1]) * scale
            # Soft radial weight inside central face
            rx = (x - 256.0) / 102.0
            ry = (y - 245.0) / 100.0
            w = max(0.0, 1.0 - (rx * rx + ry * ry))
            if w > 0.0:
                a_out[x, y] = max(0, min(255, int(round(a_out[x, y] + dx * w))))
                g_out[x, y] = max(0, min(255, int(round(g_out[x, y] + dy * w))))
    return Image.merge("RGBA", (r, g, b, a))


def match_body_texture(
    base_body: Image.Image,
    target_skin_rgb: tuple[float, float, float],
    remove_tattoos: bool = True,
) -> Image.Image:
    """
    Color-match the NBA 2K14 body/arms/hands DXT1 texture to the user's face skin tone,
    and optionally remove existing arm tattoos (such as Kobe's right-arm tattoos).
    """
    body = base_body.convert("RGB")
    w, h = body.size

    # Sample clean skin from left arm / torso region (x=10..42% of width, y=18..62% of height)
    clean_box = (int(w * 0.12), int(h * 0.22), int(w * 0.40), int(h * 0.56))
    clean_rgb = _sample_region_rgb(body.convert("RGBA"), clean_box)

    if remove_tattoos:
        # NBA 2K14 body UV is horizontally symmetric across the torso/arms:
        # Mirror clean left-side arm region over the tattooed right-arm area (x=55%..95%, y=12%..67%)
        # and also suppress any dark ink marks on either arm.
        mirrored = ImageOps.mirror(body)
        right_arm_mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(right_arm_mask).rectangle((int(w * 0.56), int(h * 0.14), int(w * 0.94), int(h * 0.67)), fill=255)
        right_arm_mask = right_arm_mask.filter(ImageFilter.GaussianBlur(radius=10))
        # Choose whichever half has cleaner (higher average luminance / less dark ink) skin
        left_lum = sum(_sample_region_rgb(body.convert("RGBA"), (int(w * 0.10), int(h * 0.18), int(w * 0.42), int(h * 0.62)))) / 3.0
        right_lum = sum(_sample_region_rgb(body.convert("RGBA"), (int(w * 0.58), int(h * 0.18), int(w * 0.90), int(h * 0.62)))) / 3.0
        if left_lum >= right_lum:
            body = Image.composite(mirrored, body, right_arm_mask)
        else:
            left_arm_mask = ImageOps.mirror(right_arm_mask)
            body = Image.composite(mirrored, body, left_arm_mask)

        # Gentle residual dark-ink cleanup on upper/mid arms (preserving hands/fingers below 68%)
        blur_ref = body.filter(ImageFilter.GaussianBlur(radius=max(8, w // 32)))
        bpx = body.load()
        rpx = blur_ref.load()
        clean_lum = 0.299 * clean_rgb[0] + 0.587 * clean_rgb[1] + 0.114 * clean_rgb[2]
        for y in range(int(h * 0.14), int(h * 0.67)):
            for x in range(w):
                cr, cg, cb = bpx[x, y]
                rr, rg, rb = rpx[x, y]
                lum_c = 0.299 * cr + 0.587 * cg + 0.114 * cb
                lum_r = 0.299 * rr + 0.587 * rg + 0.114 * rb
                if lum_r - lum_c > 16.0 and lum_c < clean_lum * 0.72:
                    bpx[x, y] = (
                        int(round(rr * 0.7 + clean_rgb[0] * 0.3)),
                        int(round(rg * 0.7 + clean_rgb[1] * 0.3)),
                        int(round(rb * 0.7 + clean_rgb[2] * 0.3)),
                    )

    # Shift overall RGB gain from base clean_rgb -> target_skin_rgb
    r, g, b = body.split()
    out_ch = []
    for ch, s, t in ((r, clean_rgb[0], target_skin_rgb[0]), (g, clean_rgb[1], target_skin_rgb[1]), (b, clean_rgb[2], target_skin_rgb[2])):
        ratio = max(0.55, min(1.85, t / max(15.0, s)))
        lut = [max(0, min(255, int(round(i * ratio)))) for i in range(256)]
        out_ch.append(ch.point(lut))
    matched = Image.merge("RGB", tuple(out_ch))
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
    sr, sg, sb = skin_rgb
    out_mask = mask.copy()
    mpx = out_mask.load()
    lpx = layer_rgba.load()
    for y in range(UV_SIZE):
        for x in range(UV_SIZE):
            mv = mpx[x, y]
            if mv == 0:
                continue
            # Always keep central facial features (eyes, eyebrows, nose, lips) untouched
            if cx0 <= x <= cx1 and cy0 <= y <= cy1:
                continue
            r, g, b, a = lpx[x, y]
            if a < 64:
                mpx[x, y] = 0
                continue
            dist = math.sqrt((r - sr) ** 2 + (g - sg) ** 2 + (b - sb) ** 2)
            if dist > 88.0:
                fade = max(0.0, 1.0 - (dist - 88.0) / 55.0)
                mpx[x, y] = int(round(mv * fade))
    return out_mask.filter(ImageFilter.GaussianBlur(radius=3))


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

    bald_mode = bool(params.get("bald_mode", True))
    full_uv_mode = bool(params.get("full_uv_mode", False))
    remove_tattoos = bool(params.get("remove_tattoos", True))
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
    )
    front_uv = _apply_tone_adjustments(front_uv, warmth=warmth, brightness=brightness, contrast=contrast)
    skin_rgb = _estimate_skin_rgb(front_uv)

    # 2. Build clean bald head + neck base matching user's real skin tone
    if full_uv_mode or bald_mode or base_diffuse is None:
        composed = _build_bald_head_base(skin_rgb, base_ao=base_ao, warmth=0.0, brightness=1.0)
    else:
        composed = _color_match_layer(
            base_diffuse.convert("RGBA").resize((UV_SIZE, UV_SIZE), Image.Resampling.LANCZOS),
            (180, 215, 330, 265),
            skin_rgb,
            strength=0.9,
        )

    if full_uv_mode:
        # Preserve 100% of the uploaded unwrapped UV texture (face, ears, dome, jaw & neck),
        # while smoothly replacing only transparent or solid white/black outer cutout corners with matched skin.
        alpha_ch = front_uv.split()[3].copy()
        fpx = front_uv.load()
        apx = alpha_ch.load()
        for y in range(UV_SIZE):
            for x in range(UV_SIZE):
                if apx[x, y] < 16:
                    apx[x, y] = 0
                    continue
                # Never touch inner face (eyes, brows, nostrils, mouth)
                if 135 <= x <= 377 and 105 <= y <= 355:
                    continue
                r, g, b, _ = fpx[x, y]
                if (r > 240 and g > 240 and b > 240) or (r < 18 and g < 18 and b < 18):
                    apx[x, y] = 0
        # Soft feather only where alpha transitions from cutout to skin
        full_mask = alpha_ch.filter(ImageFilter.GaussianBlur(radius=2.5))
        composed = Image.composite(front_uv, composed, full_mask)
    else:
        # 3. Blend optional side profile photo onto BOTH side temples/cheeks/ears (mirrored cleanly!)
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

        # 4. Blend front photo onto central face with background suppression around jaw/cheeks
        outer_face_mask = _make_feathered_ellipse_mask((142, 102, 370, 368), blur_radius=24, strength=0.95)
        inner_face_mask = _make_feathered_ellipse_mask((162, 126, 350, 338), blur_radius=14, strength=1.0)
        front_mask = ImageChops.lighter(outer_face_mask, inner_face_mask)
        if bald_mode:
            top_fade = Image.new("L", (UV_SIZE, UV_SIZE), 255)
            tpx = top_fade.load()
            for y in range(0, 142):
                val = max(0, min(255, int(255 * ((y - 94) / 48.0)))) if y > 94 else 0
                for x in range(UV_SIZE):
                    tpx[x, y] = val
            front_mask = ImageChops.multiply(front_mask, top_fade)

        front_mask = _suppress_non_skin_border(front_uv, front_mask, skin_rgb, core_box=(172, 155, 340, 326))
        front_mask = ImageChops.multiply(front_mask, front_uv.split()[3])
        composed = Image.composite(front_uv, composed, front_mask)

    preview_rgb = composed.convert("RGB")

    # 5. Attach NBA 2K14 DXT5 specular alpha channel
    spec_alpha = _build_clean_specular_alpha(base_diffuse, bald_mode=bald_mode)
    face_diffuse = preview_rgb.convert("RGBA")
    face_diffuse.putalpha(spec_alpha)

    # 6. Build matched green normal map
    face_normal = _enhance_green_normal_map(
        base_normal,
        preview_rgb,
        bald_mode=bald_mode,
        detail_strength=normal_detail,
    )

    # 7. Color-match body/arms texture and optionally remove base player's tattoos
    body_arms = (
        match_body_texture(base_body, skin_rgb, remove_tattoos=remove_tattoos)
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
