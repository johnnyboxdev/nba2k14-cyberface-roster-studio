"""
NBA 2K14 Body Creator Engine:
1. Per-Player Body Albedo & Tattoo Studio (pngXXXX.iff `body_arms` + optional `face_diffuse` neck)
2. Shared 3D Player Body Sculpting & Blender .OBJ Export/Import (`global.iff` 4 body-type slots)
3. 1-Click `global.iff` Body Profile Swapper with permanent Vanilla backup protection

Pure Python stdlib + Pillow (zero NumPy/SciPy dependency).
"""
from __future__ import annotations

import base64
import io
import json
import math
import re
import shutil
import struct
import zipfile
import zlib
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from .face_pipeline import (
    _estimate_body_clean_skin,
    extract_face_neck_rgb,
    match_body_texture,
)
from .iff_engine import CyberfaceIff, IFF_MAGIC

TYPE_MODL = 0xE26C9B5D
ATTR_HASH_POS = 0x46E6CB71
ATTR_HASH_NORM = 0x57B6A2FA
ATTR_HASH_UV0 = 0xF51CD0CF

# Verified retail NBA 2K14 PC global.iff 23,556-vertex high-res player body models (stride=8)
KNOWN_GLOBAL_BODY_HASHES = (0x4A610FDA, 0x537BA67B, 0x7DA47411, 0xE9B23D51)

BODY_UV_SIZE = 512

# Anatomy guide zones on NBA 2K14 512x512 body_arms (0x1121a627)
BODY_UV_ZONES: list[dict[str, Any]] = [
    {"id": "l_shoulder", "label": "Left Shoulder / Delt", "box": [32, 42, 152, 158], "color": "#38bdf8"},
    {"id": "l_bicep", "label": "Left Upper Arm / Bicep", "box": [36, 158, 152, 268], "color": "#22d3ee"},
    {"id": "l_forearm", "label": "Left Forearm / Wrist", "box": [40, 268, 152, 366], "color": "#818cf8"},
    {"id": "chest", "label": "Upper Chest / Collarbone", "box": [160, 18, 352, 134], "color": "#f472b6"},
    {"id": "upper_back", "label": "Upper Back / Traps", "box": [160, 136, 352, 246], "color": "#fb923c"},
    {"id": "r_shoulder", "label": "Right Shoulder / Delt", "box": [360, 42, 480, 158], "color": "#38bdf8"},
    {"id": "r_bicep", "label": "Right Upper Arm / Bicep", "box": [360, 158, 476, 268], "color": "#22d3ee"},
    {"id": "r_forearm", "label": "Right Forearm / Wrist", "box": [360, 268, 472, 366], "color": "#818cf8"},
    {"id": "hands", "label": "Hands & Fingers", "box": [38, 372, 474, 498], "color": "#94a3b8"},
]

NECK_UV_ZONES: list[dict[str, Any]] = [
    {"id": "neck_front", "label": "Front Neck / Throat", "box": [182, 396, 330, 488], "color": "#f472b6"},
    {"id": "neck_left", "label": "Left Side of Neck", "box": [108, 392, 182, 484], "color": "#38bdf8"},
    {"id": "neck_right", "label": "Right Side of Neck", "box": [330, 392, 404, 484], "color": "#38bdf8"},
    {"id": "neck_back_l", "label": "Back Neck (L)", "box": [28, 396, 108, 480], "color": "#fb923c"},
    {"id": "neck_back_r", "label": "Back Neck (R)", "box": [404, 396, 484, 480], "color": "#fb923c"},
]

TATTOO_FLASH_PRESETS: list[dict[str, str]] = [
    {"id": "ph_sun", "name": "PH 8-Ray Sun & 3 Stars", "category": "Filipino", "note": "Iconic Gilas / Pinoy hoopers chest or shoulder ink"},
    {"id": "tribal_band", "name": "Tribal Armband", "category": "Sleeve", "note": "Sharp geometric wrap-around bicep band"},
    {"id": "polynesian_band", "name": "Polynesian Pattern Band", "category": "Sleeve", "note": "Bold Pacific/tribal warrior triangles & spears"},
    {"id": "angel_wings", "name": "Angel Wings", "category": "Back / Chest", "note": "Symmetrical feathered wings"},
    {"id": "royal_crown", "name": "Royal Crown", "category": "Chest / Neck", "note": "King / Queen crest crown"},
    {"id": "gothic_cross", "name": "Gothic Cross", "category": "Arm / Back", "note": "Classic flared hoopers cross"},
    {"id": "star_cluster", "name": "Star Trio", "category": "Neck / Arm", "note": "Clean 3-star constellation accent"},
    {"id": "rose_thorn", "name": "Minimalist Rose", "category": "Arm / Chest", "note": "Stylized blooming rose & stem"},
    {"id": "lightning_bolts", "name": "Twin Bolts", "category": "Forearm / Neck", "note": "High-energy sharp lightning flash"},
    {"id": "barbed_band", "name": "Barbed Wire Band", "category": "Sleeve", "note": "Classic 90s/2000s NBA bicep wire wrap"},
]

BODY_SCULPT_PRESETS: dict[str, dict[str, Any]] = {
    "neutral": {
        "name": "Reset (Zero Sculpt)",
        "note": "Returns all sliders to 0 (no deformation).",
        "sliders": {
            "bust_size": 0.0,
            "bust_lift": 0.0,
            "bust_spacing": 0.0,
            "waist_slim": 0.0,
            "shoulder_width": 0.0,
            "hip_curve": 0.0,
            "glute_curve": 0.0,
            "arm_thickness": 0.0,
            "leg_thickness": 0.0,
        },
    },
    "female_athletic": {
        "name": "Female — Athletic (WNBA / Gilas Women)",
        "note": "Balanced athletic bust, tapered waist, slimmer shoulders & toned arms.",
        "sliders": {
            "bust_size": 0.52,
            "bust_lift": 0.15,
            "bust_spacing": 0.0,
            "waist_slim": 0.48,
            "shoulder_width": -0.42,
            "hip_curve": 0.34,
            "glute_curve": 0.28,
            "arm_thickness": -0.35,
            "leg_thickness": -0.15,
        },
    },
    "female_curvy": {
        "name": "Female — Full / Curvy",
        "note": "Fuller bust, defined hourglass waist, wider hips & fuller glute curve.",
        "sliders": {
            "bust_size": 0.82,
            "bust_lift": 0.10,
            "bust_spacing": 0.08,
            "waist_slim": 0.65,
            "shoulder_width": -0.45,
            "hip_curve": 0.58,
            "glute_curve": 0.52,
            "arm_thickness": -0.28,
            "leg_thickness": 0.12,
        },
    },
    "female_petite": {
        "name": "Female — Slim / Guard",
        "note": "Subtle bust, very narrow shoulders, slim arms & agile guard frame.",
        "sliders": {
            "bust_size": 0.36,
            "bust_lift": 0.20,
            "bust_spacing": -0.05,
            "waist_slim": 0.55,
            "shoulder_width": -0.58,
            "hip_curve": 0.22,
            "glute_curve": 0.18,
            "arm_thickness": -0.48,
            "leg_thickness": -0.28,
        },
    },
    "male_broad": {
        "name": "Male — Broad Power Build",
        "note": "Broader shoulders, fuller arms & stronger lower body.",
        "sliders": {
            "bust_size": 0.0,
            "bust_lift": 0.0,
            "bust_spacing": 0.0,
            "waist_slim": -0.15,
            "shoulder_width": 0.40,
            "hip_curve": 0.0,
            "glute_curve": 0.10,
            "arm_thickness": 0.38,
            "leg_thickness": 0.25,
        },
    },
}


def _img_to_b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.convert("RGBA").save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _b64_to_img(data_url: str) -> Image.Image:
    s = (data_url or "").strip()
    if "," in s:
        s = s.split(",", 1)[1]
    raw = base64.b64decode(s)
    return Image.open(io.BytesIO(raw)).convert("RGBA")


def _parse_hex_rgb(hex_str: str, default: tuple[int, int, int] = (18, 24, 32)) -> tuple[int, int, int]:
    s = (hex_str or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            pass
    return default


def _load_font(style: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates_map = {
        "gothic": [
            r"C:\Windows\Fonts\OLDENGL.TTF",
            r"C:\Windows\Fonts\blackadder.ttf",
            r"C:\Windows\Fonts\georgiab.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        ],
        "script": [
            r"C:\Windows\Fonts\BRUSHSCI.TTF",
            r"C:\Windows\Fonts\FREESCPT.TTF",
            r"C:\Windows\Fonts\segoesc.ttf",
            r"C:\Windows\Fonts\georgiai.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-BoldItalic.ttf",
        ],
        "serif": [
            r"C:\Windows\Fonts\timesbd.ttf",
            r"C:\Windows\Fonts\georgiab.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        ],
        "bold": [
            r"C:\Windows\Fonts\impact.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ],
    }
    for path in candidates_map.get(style, candidates_map["bold"]):
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=max(10, int(size)))
            except Exception:
                continue
    for fallback in (
        r"C:\Windows\Fonts\arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(fallback).is_file():
            try:
                return ImageFont.truetype(fallback, size=max(10, int(size)))
            except Exception:
                continue
    return ImageFont.load_default()


# ---------------------------------------------------------------------------
# PART 1: TATTOO FLASH RENDERER & SUB-DERMAL INK COMPOSITOR
# ---------------------------------------------------------------------------
def _draw_star(draw: ImageDraw.ImageDraw, cx: float, cy: float, r_outer: float, r_inner: float, fill: tuple[int, int, int, int]) -> None:
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        r = r_outer if i % 2 == 0 else r_inner
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    draw.polygon(pts, fill=fill)


def render_flash_artwork(flash_id: str, size: int = 256, ink_rgb: tuple[int, int, int] = (16, 22, 30)) -> Image.Image:
    """Generate crisp transparent RGBA tattoo flash artwork on the fly."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    col = (*ink_rgb, 255)
    cx = cy = size / 2.0
    s = size / 256.0

    if flash_id == "ph_sun":
        # Classic Philippine 8-ray sun + 3 corner stars
        draw.ellipse((cx - 34 * s, cy - 34 * s, cx + 34 * s, cy + 34 * s), fill=col)
        draw.ellipse((cx - 21 * s, cy - 21 * s, cx + 21 * s, cy + 21 * s), fill=(0, 0, 0, 0))
        draw.ellipse((cx - 12 * s, cy - 12 * s, cx + 12 * s, cy + 12 * s), fill=col)
        for k in range(8):
            ang = k * math.pi / 4.0
            for d_ang, r_tip, w_base in ((0.0, 96 * s, 9 * s), (-0.17, 74 * s, 4.5 * s), (0.17, 74 * s, 4.5 * s)):
                a = ang + d_ang
                nx, ny = -math.sin(a), math.cos(a)
                r0 = 38 * s
                p0 = (cx + math.cos(a) * r0 + nx * w_base, cy + math.sin(a) * r0 + ny * w_base)
                p1 = (cx + math.cos(a) * r0 - nx * w_base, cy + math.sin(a) * r0 - ny * w_base)
                p2 = (cx + math.cos(a) * r_tip, cy + math.sin(a) * r_tip)
                draw.polygon([p0, p1, p2], fill=col)
        for sx, sy in ((cx, 22 * s), (36 * s, 218 * s), (220 * s, 218 * s)):
            _draw_star(draw, sx, sy, 16 * s, 6.5 * s, col)

    elif flash_id == "tribal_band":
        # Bold wrap-around horizontal tribal band
        y0, y1 = 96 * s, 160 * s
        draw.rectangle((6 * s, y0 + 18 * s, 250 * s, y1 - 18 * s), fill=col)
        for i in range(6):
            bx = (12 + i * 40) * s
            draw.polygon([(bx, y0 + 18 * s), (bx + 20 * s, y0 - 16 * s), (bx + 36 * s, y0 + 18 * s)], fill=col)
            draw.polygon([(bx + 4 * s, y1 - 18 * s), (bx + 20 * s, y1 + 16 * s), (bx + 40 * s, y1 - 18 * s)], fill=col)
            draw.polygon([(bx + 12 * s, cy), (bx + 20 * s, cy - 8 * s), (bx + 28 * s, cy), (bx + 20 * s, cy + 8 * s)], fill=(0, 0, 0, 0))

    elif flash_id == "polynesian_band":
        # Layered Polynesian spearhead & shark-teeth band
        draw.rectangle((6 * s, 82 * s, 250 * s, 90 * s), fill=col)
        draw.rectangle((6 * s, 166 * s, 250 * s, 174 * s), fill=col)
        draw.rectangle((6 * s, 122 * s, 250 * s, 134 * s), fill=col)
        for i in range(8):
            bx = (8 + i * 30) * s
            draw.polygon([(bx, 118 * s), (bx + 15 * s, 93 * s), (bx + 30 * s, 118 * s)], fill=col)
            draw.polygon([(bx, 138 * s), (bx + 15 * s, 163 * s), (bx + 30 * s, 138 * s)], fill=col)
            draw.ellipse((bx + 11 * s, 124 * s, bx + 19 * s, 132 * s), fill=(0, 0, 0, 0))

    elif flash_id == "angel_wings":
        # Symmetrical layered angel wings
        for side in (-1, 1):
            for layer in range(5):
                y_top = (54 + layer * 24) * s
                reach = (114 - layer * 14) * s
                drop = (32 + layer * 16) * s
                pts = [
                    (cx + side * 12 * s, y_top + 14 * s),
                    (cx + side * (reach * 0.55), y_top - 10 * s),
                    (cx + side * reach, y_top + drop * 0.35),
                    (cx + side * (reach * 0.72), y_top + drop),
                    (cx + side * 18 * s, y_top + 32 * s),
                ]
                draw.polygon(pts, fill=col)

    elif flash_id == "royal_crown":
        base_pts = [
            (46 * s, 188 * s),
            (32 * s, 86 * s),
            (84 * s, 132 * s),
            (128 * s, 64 * s),
            (172 * s, 132 * s),
            (224 * s, 86 * s),
            (210 * s, 188 * s),
        ]
        draw.polygon(base_pts, fill=col)
        draw.rectangle((46 * s, 194 * s, 210 * s, 210 * s), fill=col)
        for jx, jy in ((32 * s, 74 * s), (128 * s, 50 * s), (224 * s, 74 * s)):
            draw.ellipse((jx - 10 * s, jy - 10 * s, jx + 10 * s, jy + 10 * s), fill=col)
        for dx in (86 * s, 128 * s, 170 * s):
            draw.polygon([(dx, 152 * s), (dx + 10 * s, 166 * s), (dx, 180 * s), (dx - 10 * s, 166 * s)], fill=(0, 0, 0, 0))

    elif flash_id == "gothic_cross":
        draw.polygon([(112 * s, 22 * s), (144 * s, 22 * s), (138 * s, 234 * s), (118 * s, 234 * s)], fill=col)
        draw.polygon([(46 * s, 82 * s), (210 * s, 82 * s), (196 * s, 114 * s), (60 * s, 114 * s)], fill=col)
        # Flared tips
        draw.polygon([(102 * s, 16 * s), (154 * s, 16 * s), (128 * s, 46 * s)], fill=col)
        draw.polygon([(102 * s, 240 * s), (154 * s, 240 * s), (128 * s, 210 * s)], fill=col)
        draw.polygon([(38 * s, 72 * s), (38 * s, 124 * s), (68 * s, 98 * s)], fill=col)
        draw.polygon([(218 * s, 72 * s), (218 * s, 124 * s), (188 * s, 98 * s)], fill=col)
        draw.polygon([(128 * s, 80 * s), (144 * s, 98 * s), (128 * s, 116 * s), (112 * s, 98 * s)], fill=(0, 0, 0, 0))

    elif flash_id == "star_cluster":
        _draw_star(draw, 128 * s, 108 * s, 54 * s, 22 * s, col)
        _draw_star(draw, 64 * s, 164 * s, 30 * s, 12 * s, col)
        _draw_star(draw, 192 * s, 164 * s, 30 * s, 12 * s, col)
        _draw_star(draw, 128 * s, 108 * s, 22 * s, 9 * s, (0, 0, 0, 0))

    elif flash_id == "rose_thorn":
        # Stylized concentric rose petals + stem & leaves
        for r_ring, offset in ((56 * s, 0), (40 * s, 0.5), (24 * s, 1.0)):
            for k in range(5):
                ang = offset + k * 2 * math.pi / 5
                px = cx + math.cos(ang) * (r_ring * 0.45)
                py = 96 * s + math.sin(ang) * (r_ring * 0.45)
                draw.ellipse((px - r_ring * 0.52, py - r_ring * 0.52, px + r_ring * 0.52, py + r_ring * 0.52), outline=col, width=max(3, int(6 * s)))
        draw.ellipse((cx - 12 * s, 84 * s, cx + 12 * s, 108 * s), fill=col)
        draw.line([(cx, 146 * s), (cx - 4 * s, 232 * s)], fill=col, width=max(4, int(8 * s)))
        draw.polygon([(cx, 174 * s), (cx - 44 * s, 156 * s), (cx - 26 * s, 192 * s)], fill=col)
        draw.polygon([(cx, 198 * s), (cx + 46 * s, 180 * s), (cx + 26 * s, 214 * s)], fill=col)

    elif flash_id == "lightning_bolts":
        draw.polygon([(142 * s, 18 * s), (76 * s, 134 * s), (124 * s, 134 * s), (98 * s, 238 * s), (186 * s, 112 * s), (134 * s, 112 * s)], fill=col)

    elif flash_id == "barbed_band":
        draw.line([(6 * s, 118 * s), (250 * s, 118 * s)], fill=col, width=max(3, int(6 * s)))
        draw.line([(6 * s, 138 * s), (250 * s, 138 * s)], fill=col, width=max(3, int(6 * s)))
        for i in range(5):
            bx = (26 + i * 50) * s
            draw.line([(bx - 14 * s, 96 * s), (bx + 14 * s, 160 * s)], fill=col, width=max(3, int(6 * s)))
            draw.line([(bx + 14 * s, 96 * s), (bx - 14 * s, 160 * s)], fill=col, width=max(3, int(6 * s)))
    else:
        _draw_star(draw, cx, cy, 80 * s, 32 * s, col)

    return img


def _render_text_tattoo(
    text: str,
    font_style: str = "gothic",
    ink_rgb: tuple[int, int, int] = (16, 22, 30),
    curve: float = 0.0,
) -> Image.Image:
    clean = (text or "BALL IS LIFE").strip()[:40] or "2K14"
    font = _load_font(font_style, 44)
    dummy = ImageDraw.Draw(Image.new("RGBA", (16, 16)))
    bbox = dummy.textbbox((0, 0), clean, font=font)
    tw = max(20, bbox[2] - bbox[0])
    th = max(20, bbox[3] - bbox[1])
    pad = 24
    canvas = Image.new("RGBA", (tw + pad * 2, th + pad * 2 + int(abs(curve) * 60)), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    col = (*ink_rgb, 255)

    if abs(curve) < 0.05 or len(clean) <= 1:
        draw.text((pad - bbox[0], pad - bbox[1]), clean, font=font, fill=col)
    else:
        # Render letter by letter along a smooth parabolic arch
        widths = []
        for ch in clean:
            cb = dummy.textbbox((0, 0), ch, font=font)
            widths.append(max(8, cb[2] - cb[0] + 2))
        total_w = sum(widths)
        x_cur = (canvas.width - total_w) / 2.0
        base_y = canvas.height / 2.0 - th / 2.0
        for ch, cw in zip(clean, widths):
            mid_norm = ((x_cur + cw * 0.5) - canvas.width * 0.5) / max(1.0, total_w * 0.5)
            dy = curve * 36.0 * (mid_norm * mid_norm - 0.5)
            ch_img = Image.new("RGBA", (cw + 24, th + 24), (0, 0, 0, 0))
            ImageDraw.Draw(ch_img).text((12, 12 - bbox[1]), ch, font=font, fill=col)
            angle = -curve * 24.0 * mid_norm
            ch_rot = ch_img.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
            canvas.alpha_composite(
                ch_rot,
                (int(round(x_cur + cw * 0.5 - ch_rot.width * 0.5)), int(round(base_y + dy + th * 0.5 - ch_rot.height * 0.5))),
            )
            x_cur += cw

    # Crop tightly around non-transparent pixels
    alpha_box = canvas.getbbox()
    if alpha_box:
        canvas = canvas.crop(alpha_box)
    return canvas


def _prepare_uploaded_tattoo(
    img: Image.Image,
    remove_white_bg: bool = True,
    white_thresh: int = 228,
    ink_color: str = "original",
) -> Image.Image:
    rgba = img.convert("RGBA")
    # Limit huge uploaded images for snappy rendering
    if max(rgba.size) > 512:
        rgba.thumbnail((512, 512), Image.Resampling.LANCZOS)

    px = rgba.load()
    w, h = rgba.size

    # Check if image already has meaningful transparency
    alpha_vals = list(rgba.getchannel("A").getdata())
    has_real_alpha = any(a < 240 for a in alpha_vals)

    tint_rgb = None if (not ink_color or ink_color.lower() == "original") else _parse_hex_rgb(ink_color)

    if remove_white_bg and not has_real_alpha:
        thr = max(140, min(252, int(white_thresh)))
        soft_lo = max(100, thr - 55)
        for y in range(h):
            for x in range(w):
                r, g, b, a = px[x, y]
                lum = 0.299 * r + 0.587 * g + 0.114 * b
                if lum >= thr:
                    na = 0
                elif lum <= soft_lo:
                    na = a
                else:
                    na = int(round(a * (thr - lum) / max(1.0, float(thr - soft_lo))))
                if tint_rgb is not None and na > 0:
                    # Preserve darkness detail while tinting to chosen ink color
                    dark = max(0.0, min(1.0, lum / max(1.0, float(thr))))
                    tr = int(round(tint_rgb[0] * (1.0 - dark * 0.35)))
                    tg = int(round(tint_rgb[1] * (1.0 - dark * 0.35)))
                    tb = int(round(tint_rgb[2] * (1.0 - dark * 0.35)))
                    px[x, y] = (tr, tg, tb, na)
                else:
                    px[x, y] = (r, g, b, na)
    elif tint_rgb is not None:
        for y in range(h):
            for x in range(w):
                r, g, b, a = px[x, y]
                if a > 0:
                    px[x, y] = (tint_rgb[0], tint_rgb[1], tint_rgb[2], a)

    bbox = rgba.getbbox()
    if bbox:
        rgba = rgba.crop(bbox)
    return rgba


def _composite_tattoo_layer(
    base_rgb: Image.Image,
    layer: dict[str, Any],
) -> Image.Image:
    """Place a single tattoo layer onto a 512x512 skin texture with realistic sub-dermal ink blending."""
    kind = str(layer.get("kind") or "flash").lower()
    ink_color = str(layer.get("ink_color") or "#141c24")
    ink_rgb = _parse_hex_rgb(ink_color, (20, 28, 36))

    if kind == "image":
        b64 = str(layer.get("image_b64") or "")
        if not b64:
            return base_rgb
        art = _prepare_uploaded_tattoo(
            _b64_to_img(b64),
            remove_white_bg=bool(layer.get("remove_white_bg", True)),
            white_thresh=int(layer.get("white_thresh", 228)),
            ink_color=ink_color,
        )
    elif kind == "text":
        art = _render_text_tattoo(
            text=str(layer.get("text") or "2K14"),
            font_style=str(layer.get("font_style") or "gothic"),
            ink_rgb=ink_rgb,
            curve=float(layer.get("curve", 0.0)),
        )
    else:
        art = render_flash_artwork(str(layer.get("flash_id") or "ph_sun"), size=256, ink_rgb=ink_rgb)

    if layer.get("flip_x"):
        art = ImageOps.mirror(art)
    if layer.get("flip_y"):
        art = ImageOps.flip(art)

    scale = max(0.05, min(2.5, float(layer.get("scale", 0.35))))
    target_max = max(12, int(round(240.0 * scale)))
    aw, ah = art.size
    if aw > 0 and ah > 0:
        ratio = target_max / float(max(aw, ah))
        nw = max(8, int(round(aw * ratio)))
        nh = max(8, int(round(ah * ratio)))
        art = art.resize((nw, nh), Image.Resampling.LANCZOS)

    rot = float(layer.get("rotation", 0.0))
    if abs(rot) > 0.2:
        art = art.rotate(-rot, resample=Image.Resampling.BICUBIC, expand=True)

    blur_r = max(0.0, min(2.5, float(layer.get("blur", 0.45))))
    if blur_r > 0.05:
        art = art.filter(ImageFilter.GaussianBlur(radius=blur_r))

    # Position on 512x512 canvas
    w, h = base_rgb.size
    cx = float(layer.get("x", w * 0.5))
    cy = float(layer.get("y", h * 0.35))
    x0 = int(round(cx - art.width * 0.5))
    y0 = int(round(cy - art.height * 0.5))

    opacity = max(0.05, min(1.0, float(layer.get("opacity", 0.82))))
    blend_mode = str(layer.get("blend_mode") or "realistic_ink").lower()

    out = base_rgb.convert("RGB")
    opx = out.load()
    apx = art.load()
    aw, ah = art.size

    for ay in range(ah):
        ty = y0 + ay
        if ty < 0 or ty >= h:
            continue
        for ax in range(aw):
            tx = x0 + ax
            if tx < 0 or tx >= w:
                continue
            ir, ig, ib, ia = apx[ax, ay]
            if ia == 0:
                continue
            alpha = (ia / 255.0) * opacity
            sr, sg, sb = opx[tx, ty]

            if blend_mode == "normal":
                nr, ng, nb = float(ir), float(ig), float(ib)
            elif blend_mode == "multiply":
                nr = (sr * ir) / 255.0
                ng = (sg * ig) / 255.0
                nb = (sb * ib) / 255.0
            else:
                # Realistic sub-dermal ink: Multiply modulated by skin tone + slight epidermal veil
                # so pores, specular lighting, and muscle shadows show through naturally.
                skin_lum = (0.299 * sr + 0.587 * sg + 0.114 * sb) / 255.0
                mul_r = (sr * (ir * 0.72 + 24.0)) / 255.0
                mul_g = (sg * (ig * 0.76 + 26.0)) / 255.0
                mul_b = (sb * (ib * 0.84 + 32.0)) / 255.0
                veil = 0.14 + 0.08 * skin_lum
                nr = mul_r * (1.0 - veil) + sr * veil
                ng = mul_g * (1.0 - veil) + sg * veil
                nb = mul_b * (1.0 - veil) + sb * veil

            opx[tx, ty] = (
                max(0, min(255, int(round(sr * (1.0 - alpha) + nr * alpha)))),
                max(0, min(255, int(round(sg * (1.0 - alpha) + ng * alpha)))),
                max(0, min(255, int(round(sb * (1.0 - alpha) + nb * alpha)))),
            )
    return out


def _apply_skin_finish(body_rgb: Image.Image, skin_finish: float) -> Image.Image:
    """
    Adjust skin anatomy shading on NBA 2K14 body_arms (upper chest, shoulders, arms; keeps hands crisp):
      skin_finish < 0 (-100..0): Smooth / Female finish — softens harsh male pec lines & arm veins.
      skin_finish > 0 (0..+100): Athletic / Muscular finish — boosts local muscle shadow & vascular definition.
    """
    val = max(-100.0, min(100.0, float(skin_finish)))
    if abs(val) < 1.0:
        return body_rgb

    w, h = body_rgb.size
    # Mask upper chest/back/arms (y = 0..68% — excludes palms/fingers at bottom!)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rectangle((0, 0, w, int(h * 0.68)), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=14))

    if val < 0:
        # Smooth / Female finish
        strength = abs(val) / 100.0
        soft = body_rgb.filter(ImageFilter.GaussianBlur(radius=2.2 + strength * 4.5))
        # Gently lift deep male shadow creases & slight warm feminine glow
        soft = ImageEnhance.Contrast(soft).enhance(1.0 - strength * 0.22)
        soft = ImageEnhance.Brightness(soft).enhance(1.0 + strength * 0.04)
        # Keep subtle micro-texture by blending soft with original
        blended = Image.blend(body_rgb, soft, min(0.82, 0.28 + strength * 0.54))
        return Image.composite(blended, body_rgb, mask)
    else:
        # Muscular / Defined finish
        strength = val / 100.0
        sharp = body_rgb.filter(
            ImageFilter.UnsharpMask(
                radius=max(2.0, 2.5 + strength * 3.0),
                percent=int(95 + strength * 140),
                threshold=2,
            )
        )
        sharp = ImageEnhance.Contrast(sharp).enhance(1.0 + strength * 0.18)
        blended = Image.blend(body_rgb, sharp, min(0.85, 0.25 + strength * 0.55))
        return Image.composite(blended, body_rgb, mask)


def render_player_body_textures(
    base_body_img: Image.Image,
    *,
    base_face_img: Image.Image | None = None,
    albedo_cfg: dict[str, Any] | None = None,
    tattoo_layers: list[dict[str, Any]] | None = None,
) -> tuple[Image.Image, Image.Image | None]:
    """
    Render edited 512x512 body_arms RGBA (and optional 512x512 face_diffuse RGBA if neck tattoos are present).
    """
    cfg = albedo_cfg or {}
    body = base_body_img.convert("RGB").resize((BODY_UV_SIZE, BODY_UV_SIZE), Image.Resampling.LANCZOS)

    tattoo_cleanup = str(cfg.get("tattoo_cleanup") or "off").lower()
    match_face = bool(cfg.get("match_face_skin", False))
    brightness = float(cfg.get("brightness", 1.0))
    warmth = float(cfg.get("warmth", 0.0))
    contrast = float(cfg.get("contrast", 1.0))
    saturation = float(cfg.get("saturation", 1.0))
    skin_finish = float(cfg.get("skin_finish", 0.0))

    if match_face and base_face_img is not None:
        target_rgb = extract_face_neck_rgb(base_face_img)
    else:
        target_rgb = _estimate_body_clean_skin(body)

    needs_pipeline = (
        tattoo_cleanup in ("auto", "deep")
        or match_face
        or abs(brightness - 1.0) > 0.005
        or abs(warmth) > 0.01
        or abs(contrast - 1.0) > 0.005
        or abs(saturation - 1.0) > 0.005
    )
    if needs_pipeline:
        body = match_body_texture(
            body,
            target_skin_rgb=target_rgb,
            remove_tattoos=(tattoo_cleanup in ("auto", "deep")),
            tattoo_mode=tattoo_cleanup,
            body_brightness=brightness,
            body_warmth=warmth,
            body_contrast=contrast,
            body_saturation=saturation,
        ).convert("RGB")

    if abs(skin_finish) >= 1.0:
        body = _apply_skin_finish(body, skin_finish)

    # Composite body tattoo layers
    layers = tattoo_layers or []
    body_layers = [ly for ly in layers if str(ly.get("surface") or "body").lower() != "neck" and not ly.get("hidden")]
    neck_layers = [ly for ly in layers if str(ly.get("surface") or "body").lower() == "neck" and not ly.get("hidden")]

    for ly in body_layers:
        body = _composite_tattoo_layer(body, ly)

    face_out: Image.Image | None = None
    if base_face_img is not None and neck_layers:
        face_rgba = base_face_img.convert("RGBA").resize((BODY_UV_SIZE, BODY_UV_SIZE), Image.Resampling.LANCZOS)
        orig_alpha = face_rgba.getchannel("A")
        face_rgb = face_rgba.convert("RGB")
        for ly in neck_layers:
            face_rgb = _composite_tattoo_layer(face_rgb, ly)
        face_out = face_rgb.convert("RGBA")
        face_out.putalpha(orig_alpha)

    return body.convert("RGBA"), face_out


def inspect_player_body(game_dir: Path, cf_id: int) -> dict[str, Any]:
    """Read an existing player's pngXXXX.iff and return body_arms + face_diffuse previews & info."""
    iff_name = f"png{int(cf_id):04d}.iff"
    iff_path = game_dir / iff_name
    if not iff_path.is_file():
        raise FileNotFoundError(f"{iff_name} was not found in {game_dir}")

    cf = CyberfaceIff.from_file(iff_path)
    body_tex = cf.get_texture_by_role("body_arms")
    face_tex = cf.get_texture_by_role("face_diffuse")
    if body_tex is None:
        raise ValueError(f"{iff_name} does not contain a body_arms texture.")

    body_img = cf.extract_texture(body_tex)
    face_img = cf.extract_texture(face_tex) if face_tex is not None else None
    skin_rgb = _estimate_body_clean_skin(body_img.convert("RGB"))
    neck_rgb = extract_face_neck_rgb(face_img) if face_img is not None else skin_rgb

    return {
        "iff_file": iff_name,
        "iff_path": str(iff_path),
        "body_width": body_tex.width,
        "body_height": body_tex.height,
        "body_fourcc": body_tex.fourcc.decode("ascii", errors="replace"),
        "body_preview": _img_to_b64(body_img),
        "face_preview": _img_to_b64(face_img) if face_img is not None else None,
        "body_skin_rgb": [round(c, 1) for c in skin_rgb],
        "face_neck_rgb": [round(c, 1) for c in neck_rgb],
        "zones_body": BODY_UV_ZONES,
        "zones_neck": NECK_UV_ZONES,
    }


def save_player_body_to_iff(
    game_dir: Path,
    cf_id: int,
    new_body_img: Image.Image,
    *,
    new_face_img: Image.Image | None = None,
    make_backup: bool = True,
) -> dict[str, Any]:
    """Patch body_arms (and optionally face_diffuse for neck tattoos) in an existing pngXXXX.iff."""
    iff_name = f"png{int(cf_id):04d}.iff"
    iff_path = game_dir / iff_name
    if not iff_path.is_file():
        raise FileNotFoundError(f"{iff_name} not found in {game_dir}")

    backup_path = None
    if make_backup:
        bdir = game_dir / "backups"
        bdir.mkdir(parents=True, exist_ok=True)
        orig_bak = bdir / f"{iff_name}.original.bak"
        if not orig_bak.exists():
            shutil.copy2(iff_path, orig_bak)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = bdir / f"{iff_name}.{ts}.bak"
        shutil.copy2(iff_path, backup_path)

    cf = CyberfaceIff.from_file(iff_path)
    if not cf.replace_role_image("body_arms", new_body_img):
        raise ValueError(f"Could not find body_arms texture inside {iff_name}.")

    updated_face = False
    if new_face_img is not None:
        updated_face = cf.replace_role_image("face_diffuse", new_face_img)

    cf.save(iff_path)
    return {
        "iff_file": iff_name,
        "iff_path": str(iff_path),
        "backup_path": str(backup_path) if backup_path else None,
        "updated_face_neck": updated_face,
    }


# ---------------------------------------------------------------------------
# PART 2: GLOBAL.IFF 3D PLAYER BODY ENGINE (4 BODY-TYPE SLOTS)
# ---------------------------------------------------------------------------
class GlobalBodySlot:
    def __init__(
        self,
        name_hash: int,
        sec0_base: int,
        vram_base: int,
        n_verts: int,
        n_idx: int,
        dc_cnt: int,
        attr_pos_sec0: int,
        pos_off: int,
        pos_offset: tuple[float, float, float],
        pos_scale: tuple[float, float, float],
        ib_vram_off: int,
        dc_off: int,
    ):
        self.name_hash = name_hash
        self.sec0_base = sec0_base
        self.vram_base = vram_base
        self.n_verts = n_verts
        self.n_idx = n_idx
        self.dc_cnt = dc_cnt
        self.attr_pos_sec0 = attr_pos_sec0
        self.pos_off = pos_off
        self.pos_offset = pos_offset
        self.pos_scale = pos_scale
        self.ib_vram_off = ib_vram_off
        self.dc_off = dc_off


class GlobalBodyIff:
    """
    Safe 3-section IFF reader & sec0-only writer for NBA 2K14 PC `global.iff`.
    Leaves sec1, sec2, header directory, and reflection tail byte-for-byte untouched
    when modifying morphable stride=8 player body positions in sec0.
    """

    def __init__(self, raw_bytes: bytes):
        if len(raw_bytes) < 0x80:
            raise ValueError("File too small to be a valid NBA 2K14 global.iff.")
        magic, hdr_sz = struct.unpack("<II", raw_bytes[:8])
        if magic != IFF_MAGIC:
            raise ValueError(f"Invalid IFF magic {magic:#010x} (expected {IFF_MAGIC:#010x}).")

        self.original_bytes = raw_bytes
        self.hdr_sz = hdr_sz
        self.num_sections, self.n5, self.num_res, self.n7 = struct.unpack("<4I", raw_bytes[16:32])
        if self.num_sections < 2:
            raise ValueError(f"Expected >= 2 sections in global.iff, found {self.num_sections}.")

        self.sections_meta: list[dict[str, Any]] = []
        last_end = 0
        for s in range(self.num_sections):
            off = 32 + s * 32
            id1, id2, flags, dec_sz, ctype, foff, cmp_sz, unk = struct.unpack("<8I", raw_bytes[off : off + 32])
            tag = raw_bytes[foff : foff + 4]
            is_zlib = tag == b"ZLIB"
            zkind = ctype
            if is_zlib:
                _, _, zkind = struct.unpack(">III", raw_bytes[foff + 4 : foff + 16])
            self.sections_meta.append({
                "hdr_pos": off,
                "id1": id1,
                "id2": id2,
                "flags": flags,
                "dec_sz": dec_sz,
                "ctype": ctype,
                "foff": foff,
                "cmp_sz": cmp_sz,
                "unk": unk,
                "is_zlib": is_zlib,
                "zkind": zkind,
            })
            last_end = max(last_end, foff + cmp_sz)

        self.tail_bytes = raw_bytes[last_end:]
        self.sec0 = bytearray(self._decompress_section(0))
        self._vram_cache: bytes | None = None
        self.body_slots: list[GlobalBodySlot] = self._discover_body_slots()

    @classmethod
    def from_file(cls, path: str | Path) -> "GlobalBodyIff":
        return cls(Path(path).read_bytes())

    def _decompress_section(self, idx: int) -> bytes:
        meta = self.sections_meta[idx]
        foff = meta["foff"]
        cmp_sz = meta["cmp_sz"]
        if meta["is_zlib"]:
            _, zcmp, _ = struct.unpack(">III", self.original_bytes[foff + 4 : foff + 16])
            return zlib.decompress(self.original_bytes[foff + 16 : foff + zcmp])
        return self.original_bytes[foff : foff + cmp_sz]

    def get_vram(self) -> bytes:
        """Lazily un-swizzle sec1 into VRAM buffer (used only for triangle indices when exporting OBJ / 3D preview)."""
        if self._vram_cache is not None:
            return self._vram_cache
        sec1 = self._decompress_section(1)
        st_off = 32 + self.num_sections * 32
        st_cnt = struct.unpack("<I", self.original_bytes[st_off : st_off + 4])[0]
        if 0 < st_cnt < 100000 and st_off + 4 + st_cnt * 8 <= self.hdr_sz:
            entries = []
            pos = st_off + 4
            total_sz = 0
            max_end = 0
            for _ in range(st_cnt):
                val, dst = struct.unpack("<II", self.original_bytes[pos : pos + 8])
                pos += 8
                sz = val >> 10
                entries.append((dst, sz))
                total_sz += sz
                if dst + sz > max_end:
                    max_end = dst + sz
            if total_sz > 0 and total_sz <= len(sec1) and max_end <= 128 * 1024 * 1024:
                vram = bytearray(max(len(sec1), max_end))
                src = 0
                for dst, sz in entries:
                    vram[dst : dst + sz] = sec1[src : src + sz]
                    src += sz
                self._vram_cache = bytes(vram)
                return self._vram_cache
        self._vram_cache = sec1
        return self._vram_cache

    def _rptr(self, base: int, field_off: int) -> int:
        if base + field_off + 4 > len(self.sec0):
            return 0
        v = struct.unpack_from("<I", self.sec0, base + field_off)[0]
        return (field_off + v - 1) if v else 0

    def _discover_body_slots(self) -> list[GlobalBodySlot]:
        raw = self.original_bytes
        sig = struct.pack("<I", TYPE_MODL)
        scan = 32
        seen: set[tuple[int, int]] = set()
        candidates: list[GlobalBodySlot] = []

        while True:
            idx = raw.find(sig, scan, self.hdr_sz)
            if idx == -1:
                break
            scan = idx + 4
            if idx < 4 or idx + 16 > self.hdr_sz:
                continue
            nh = struct.unpack("<I", raw[idx - 4 : idx])[0]
            cnt = struct.unpack("<I", raw[idx + 4 : idx + 8])[0]
            if not (2 <= cnt <= 4) or idx + 8 + cnt * 4 > self.hdr_sz:
                continue
            ptrs = struct.unpack(f"<{cnt}I", raw[idx + 8 : idx + 8 + cnt * 4])
            key = (ptrs[0], ptrs[1])
            if key in seen:
                continue
            seen.add(key)

            s0, vr = ptrs[0], ptrs[1]
            if s0 + 0x60 > len(self.sec0):
                continue
            t4 = self._rptr(s0, 0x48)
            if t4 <= 0 or s0 + t4 + 0xB8 > len(self.sec0):
                continue
            dc_cnt = struct.unpack_from("<I", self.sec0, s0 + t4 + 0x7C)[0]
            dc_off = self._rptr(s0, t4 + 0x80)
            t88 = self._rptr(s0, t4 + 0x88)
            acnt = struct.unpack_from("<I", self.sec0, s0 + t4 + 0x98)[0]
            aoff = self._rptr(s0, t4 + 0x9C)
            n_idx = struct.unpack_from("<I", self.sec0, s0 + t4 + 0xA8)[0]
            ib_rel = struct.unpack_from("<I", self.sec0, s0 + t4 + 0xAC)[0]

            if not (dc_cnt >= 40 and 1 <= acnt <= 16 and t88 > 0 and aoff > 0):
                continue
            if s0 + t88 + 0x38 > len(self.sec0):
                continue
            nv = struct.unpack_from("<I", self.sec0, s0 + t88 + 12)[0]
            s0_stride = struct.unpack_from("<I", self.sec0, s0 + t88 + 0x28)[0]
            s0_ptr = struct.unpack_from("<I", self.sec0, s0 + t88 + 0x30)[0]

            # High-res morphable player body models: stride=8, ~20k-30k verts
            if s0_stride != 8 or not (18000 <= nv <= 35000):
                continue

            pos_off = s0 + (t88 + 0x30) + s0_ptr - 1
            if pos_off < 0 or pos_off + nv * 8 > len(self.sec0):
                continue

            attr_pos_sec0 = s0 + aoff
            pos_offset = (0.0, 0.0, 0.0)
            pos_scale = (100.0, 100.0, 100.0)
            for i in range(acnt):
                ao = s0 + aoff + i * 64
                if ao + 64 > len(self.sec0):
                    break
                ah = struct.unpack_from("<I", self.sec0, ao)[0]
                if ah == ATTR_HASH_POS or i == 0:
                    attr_pos_sec0 = ao
                    pos_offset = struct.unpack_from("<3f", self.sec0, ao + 16)
                    pos_scale = struct.unpack_from("<3f", self.sec0, ao + 32)
                    if ah == ATTR_HASH_POS:
                        break

            ib_vram_off = vr + (ib_rel - 1 if ib_rel else 0)
            candidates.append(
                GlobalBodySlot(
                    name_hash=nh,
                    sec0_base=s0,
                    vram_base=vr,
                    n_verts=nv,
                    n_idx=n_idx,
                    dc_cnt=dc_cnt,
                    attr_pos_sec0=attr_pos_sec0,
                    pos_off=pos_off,
                    pos_offset=pos_offset,
                    pos_scale=pos_scale,
                    ib_vram_off=ib_vram_off,
                    dc_off=dc_off,
                )
            )

        # Keep known hashes first in deterministic order, then any extra modded body slots
        order_map = {h: i for i, h in enumerate(KNOWN_GLOBAL_BODY_HASHES)}
        candidates.sort(key=lambda slot: (order_map.get(slot.name_hash, 99), slot.name_hash))
        return candidates

    def get_slot(self, hash_str: str | int) -> GlobalBodySlot:
        target = int(hash_str, 16) if isinstance(hash_str, str) else int(hash_str)
        for slot in self.body_slots:
            if slot.name_hash == target:
                return slot
        raise KeyError(f"Body model {target:#010x} not found in global.iff")

    def read_slot_positions(self, slot: GlobalBodySlot) -> list[tuple[float, float, float]]:
        ox, oy, oz = slot.pos_offset
        sx, sy, sz = slot.pos_scale
        fx, fy, fz = sx / 32767.0, sy / 32767.0, sz / 32767.0
        buf = self.sec0
        base = slot.pos_off
        verts: list[tuple[float, float, float]] = []
        for i in range(slot.n_verts):
            qx, qy, qz = struct.unpack_from("<3h", buf, base + i * 8)
            verts.append((qx * fx + ox, qy * fy + oy, qz * fz + oz))
        return verts

    def write_slot_positions(self, slot: GlobalBodySlot, verts: list[tuple[float, float, float]]) -> None:
        if len(verts) != slot.n_verts:
            raise ValueError(f"Vertex count mismatch: expected {slot.n_verts}, got {len(verts)}")

        ox, oy, oz = slot.pos_offset
        sx, sy, sz = slot.pos_scale

        # Expand pos_scale cleanly if any sculpted vertex exceeds quantization bounds
        max_dx = max((abs(v[0] - ox) for v in verts), default=1.0)
        max_dy = max((abs(v[1] - oy) for v in verts), default=1.0)
        max_dz = max((abs(v[2] - oz) for v in verts), default=1.0)
        need_expand = (max_dx > sx * 0.985) or (max_dy > sy * 0.985) or (max_dz > sz * 0.985)
        if need_expand:
            sx = max(sx, max_dx * 1.04)
            sy = max(sy, max_dy * 1.04)
            sz = max(sz, max_dz * 1.04)
            slot.pos_scale = (sx, sy, sz)
            struct.pack_into("<3f", self.sec0, slot.attr_pos_sec0 + 32, sx, sy, sz)
            struct.pack_into("<3f", self.sec0, slot.attr_pos_sec0 + 48, 1.0 / sx, 1.0 / sy, 1.0 / sz)

        inv_x = 32767.0 / max(1e-6, sx)
        inv_y = 32767.0 / max(1e-6, sy)
        inv_z = 32767.0 / max(1e-6, sz)
        base = slot.pos_off
        for i, (vx, vy, vz) in enumerate(verts):
            qx = max(-32767, min(32767, int(round((vx - ox) * inv_x))))
            qy = max(-32767, min(32767, int(round((vy - oy) * inv_y))))
            qz = max(-32767, min(32767, int(round((vz - oz) * inv_z))))
            struct.pack_into("<3h", self.sec0, base + i * 8, qx, qy, qz)

    def read_slot_draw_calls(self, slot: GlobalBodySlot) -> list[dict[str, Any]]:
        """Read draw call triangle lists from VRAM for OBJ export & 3D WebGL preview."""
        vram = self.get_vram()
        if slot.ib_vram_off < 0 or slot.ib_vram_off + slot.n_idx * 2 > len(vram):
            return []
        dcs: list[dict[str, Any]] = []
        for i in range(slot.dc_cnt):
            o = slot.sec0_base + slot.dc_off + i * 64
            if o + 64 > len(self.sec0):
                break
            prim, start_idx, idx_cnt, _prim_cnt, _unk, start_v, v_cnt = struct.unpack_from("<7I", self.sec0, o)
            part_hash = struct.unpack_from("<I", self.sec0, o + 56)[0]
            if idx_cnt < 3 or start_idx + idx_cnt > slot.n_idx:
                continue
            idxs = struct.unpack_from(f"<{idx_cnt}H", vram, slot.ib_vram_off + start_idx * 2)
            tris: list[tuple[int, int, int]] = []
            if prim == 5:
                for k in range(len(idxs) - 2):
                    a, b, c = idxs[k], idxs[k + 1], idxs[k + 2]
                    if a == b or b == c or a == c:
                        continue
                    if a >= slot.n_verts or b >= slot.n_verts or c >= slot.n_verts:
                        continue
                    tris.append((a, c, b) if (k & 1) else (a, b, c))
            else:
                for k in range(0, len(idxs) - 2, 3):
                    a, b, c = idxs[k], idxs[k + 1], idxs[k + 2]
                    if a != b and b != c and a != c and max(a, b, c) < slot.n_verts:
                        tris.append((a, b, c))
            if tris:
                dcs.append({
                    "index": i,
                    "part_hash": part_hash,
                    "start_vert": start_v,
                    "vert_cnt": v_cnt,
                    "triangles": tris,
                })
        return dcs

    def save_bytes(self) -> bytes:
        """Recompress ONLY sec0 (preserving sec1, sec2, and tail verbatim!) and update header offsets."""
        header = bytearray(self.original_bytes[: self.hdr_sz])
        blocks: list[bytes] = []
        cursor = self.hdr_sz

        for idx, meta in enumerate(self.sections_meta):
            if idx == 0:
                sec0_bytes = bytes(self.sec0)
                if meta["is_zlib"]:
                    zstream = zlib.compress(sec0_bytes, level=6)
                    new_cmp = 16 + len(zstream)
                    zheader = b"ZLIB" + struct.pack(">III", len(sec0_bytes), new_cmp, int(meta["zkind"]))
                    blk = zheader + zstream
                else:
                    blk = sec0_bytes
                    new_cmp = len(blk)
                struct.pack_into("<I", header, meta["hdr_pos"] + 12, len(sec0_bytes))
            else:
                blk = self.original_bytes[meta["foff"] : meta["foff"] + meta["cmp_sz"]]
                new_cmp = len(blk)

            struct.pack_into("<II", header, meta["hdr_pos"] + 20, cursor, new_cmp)
            blocks.append(blk)
            cursor += new_cmp

        # Update big-endian tail offset at Header[8:12]
        struct.pack_into(">I", header, 8, cursor)
        return bytes(header) + b"".join(blocks) + self.tail_bytes

    def save(self, out_path: str | Path) -> Path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(self.save_bytes())
        return p


def analyze_body_axes(verts: list[tuple[float, float, float]]) -> dict[str, Any]:
    """
    Auto-detect UP (height), LEFT-RIGHT (symmetry), and FRONT-BACK (depth + facing sign)
    for any NBA 2K14 global.iff player body mesh using robust percentiles (immune to stray verts).
    """
    n = len(verts)
    if n < 50:
        return {
            "lr_axis": 0, "up_axis": 1, "fb_axis": 2, "front_sign": 1.0,
            "up_min": 0.0, "up_max": 70.0, "height": 70.0,
            "lr_center": 0.0, "fb_center": 0.0,
            "chest_width": 0.0, "waist_width": 0.0, "waist_depth": 0.0, "hip_width": 0.0,
        }

    # Filter out extreme sentinel vertices if any exist
    xs = sorted(v[0] for v in verts)
    ys = sorted(v[1] for v in verts)
    zs = sorted(v[2] for v in verts)
    lo_i = max(0, int(n * 0.01))
    hi_i = min(n - 1, int(n * 0.99))
    spans = [xs[hi_i] - xs[lo_i], ys[hi_i] - ys[lo_i], zs[hi_i] - zs[lo_i]]
    mids = [(xs[lo_i] + xs[hi_i]) * 0.5, (ys[lo_i] + ys[hi_i]) * 0.5, (zs[lo_i] + zs[hi_i]) * 0.5]

    # Symmetry axis (LR) is almost always X (axis 0, centered near 0); UP is the taller of the remaining two
    lr_axis = min(range(3), key=lambda a: abs(mids[a]))
    rem = [a for a in range(3) if a != lr_axis]
    # Tallest of remaining is UP (body height ~60-190 vs depth ~15-35)
    if spans[rem[0]] >= spans[rem[1]]:
        up_axis, fb_axis = rem[0], rem[1]
    else:
        up_axis, fb_axis = rem[1], rem[0]

    # Sanity check: if lr_axis ended up taller than up_axis (rare), swap
    if spans[lr_axis] > spans[up_axis] * 1.15:
        lr_axis, up_axis = up_axis, lr_axis

    up_vals = [xs, ys, zs][up_axis]
    up_min = up_vals[max(0, int(n * 0.005))]
    up_max = up_vals[min(n - 1, int(n * 0.995))]
    height = max(1e-3, up_max - up_min)

    # Determine UP direction: head/neck is narrower at top than hips, and feet/ankles are near bottom;
    # in 2K14 coordinates, +Y (or +Z) is always UP (higher values = higher on body).
    lr_center = mids[lr_axis]

    # Estimate torso FB center using core torso vertices (u_up in 0.50..0.78, |lr| < 0.14*H)
    torso_fb = []
    feet_fb = []
    chest_lr = []
    waist_lr = []
    waist_fb = []
    hip_lr = []

    for v in verts:
        u_up = (v[up_axis] - up_min) / height
        dlr = v[lr_axis] - lr_center
        fb = v[fb_axis]
        if 0.52 <= u_up <= 0.78 and abs(dlr) <= height * 0.13:
            torso_fb.append(fb)
        if 0.0 <= u_up <= 0.09 and abs(dlr) <= height * 0.18:
            feet_fb.append(fb)
        if 0.68 <= u_up <= 0.76 and abs(dlr) <= height * 0.16:
            chest_lr.append(abs(dlr))
        if 0.56 <= u_up <= 0.64 and abs(dlr) <= height * 0.15:
            waist_lr.append(abs(dlr))
            waist_fb.append(fb)
        if 0.46 <= u_up <= 0.54 and abs(dlr) <= height * 0.16:
            hip_lr.append(abs(dlr))

    torso_fb.sort()
    if len(torso_fb) >= 10:
        fb_lo = torso_fb[int(len(torso_fb) * 0.05)]
        fb_hi = torso_fb[min(len(torso_fb) - 1, int(len(torso_fb) * 0.95))]
        fb_center = (fb_lo + fb_hi) * 0.5
    else:
        fb_center = mids[fb_axis]

    # Feet extend forward (toes!) relative to torso center!
    front_sign = 1.0
    if feet_fb:
        feet_fb.sort()
        feet_mid = (feet_fb[int(len(feet_fb) * 0.05)] + feet_fb[min(len(feet_fb) - 1, int(len(feet_fb) * 0.95))]) * 0.5
        if feet_mid < fb_center - height * 0.005:
            front_sign = -1.0

    def _p90(arr: list[float]) -> float:
        if not arr:
            return 0.0
        s = sorted(arr)
        return s[min(len(s) - 1, int(len(s) * 0.90))]

    waist_depth = (max(waist_fb) - min(waist_fb)) if len(waist_fb) > 10 else 0.0
    return {
        "lr_axis": lr_axis,
        "up_axis": up_axis,
        "fb_axis": fb_axis,
        "front_sign": front_sign,
        "up_min": round(up_min, 3),
        "up_max": round(up_max, 3),
        "height": round(height, 3),
        "lr_center": round(lr_center, 3),
        "fb_center": round(fb_center, 3),
        "chest_width": round(_p90(chest_lr) * 2.0, 2),
        "waist_width": round(_p90(waist_lr) * 2.0, 2),
        "waist_depth": round(waist_depth, 2),
        "hip_width": round(_p90(hip_lr) * 2.0, 2),
    }


def apply_body_sculpt_sliders(
    verts: list[tuple[float, float, float]],
    sliders: dict[str, Any],
    axes: dict[str, Any] | None = None,
) -> list[tuple[float, float, float]]:
    """
    Apply smooth anatomical 3D body & female sculpting directly to an NBA 2K14 global.iff body mesh.
    Locks neck/head attachment zone (u_up > 0.885) at 0 delta so cyberface heads stay 100% seamless!
    """
    ax = axes or analyze_body_axes(verts)
    lr_i = int(ax["lr_axis"])
    up_i = int(ax["up_axis"])
    fb_i = int(ax["fb_axis"])
    f_sign = float(ax["front_sign"])
    up_min = float(ax["up_min"])
    H = max(1e-3, float(ax["height"]))
    lr_c = float(ax["lr_center"])
    fb_c = float(ax["fb_center"])

    bust_size = max(0.0, min(1.5, float(sliders.get("bust_size", 0.0))))
    bust_lift = max(-1.0, min(1.0, float(sliders.get("bust_lift", 0.0))))
    bust_spacing = max(-1.0, min(1.0, float(sliders.get("bust_spacing", 0.0))))
    waist_slim = max(-1.0, min(1.0, float(sliders.get("waist_slim", 0.0))))
    shoulder_w = max(-1.0, min(1.0, float(sliders.get("shoulder_width", 0.0))))
    hip_curve = max(-1.0, min(1.0, float(sliders.get("hip_curve", 0.0))))
    glute_curve = max(-1.0, min(1.0, float(sliders.get("glute_curve", 0.0))))
    arm_thick = max(-1.0, min(1.0, float(sliders.get("arm_thickness", 0.0))))
    leg_thick = max(-1.0, min(1.0, float(sliders.get("leg_thickness", 0.0))))

    if (
        bust_size < 1e-4
        and abs(waist_slim) < 1e-4
        and abs(shoulder_w) < 1e-4
        and abs(hip_curve) < 1e-4
        and abs(glute_curve) < 1e-4
        and abs(arm_thick) < 1e-4
        and abs(leg_thick) < 1e-4
    ):
        return list(verts)

    bust_y = 0.725 + bust_lift * 0.024
    bust_x = 0.048 + bust_spacing * 0.012  # normalized to body height H

    out: list[tuple[float, float, float]] = []
    for v in verts:
        u_up = (v[up_i] - up_min) / H
        u_lr = (v[lr_i] - lr_c) / H
        u_fb = ((v[fb_i] - fb_c) * f_sign) / H  # + = front, - = back

        # Lock top neck/head-join ring seamlessly (u_up >= 0.895 -> 0, smooth ramp 0.865..0.895)
        if u_up >= 0.895:
            out.append(v)
            continue
        neck_lock = 1.0 if u_up <= 0.865 else max(0.0, (0.895 - u_up) / 0.030)

        d_lr = 0.0
        d_up = 0.0
        d_fb = 0.0

        abs_lr = abs(u_lr)
        sign_lr = 1.0 if u_lr >= 0.0 else -1.0

        # 1. Bust / Boobs (dual anterior chest mounds + natural teardrop contour + subtle sternum valley)
        if bust_size > 1e-4 and 0.62 <= u_up <= 0.83 and abs_lr <= 0.145 and u_fb > -0.015:
            front_gate = max(0.0, min(1.0, (u_fb + 0.015) / 0.035))
            # Left & right mound Gaussians
            dy_b = (u_up - bust_y) / 0.044
            dx_l = (u_lr + bust_x) / 0.036
            dx_r = (u_lr - bust_x) / 0.036
            w_l = math.exp(-0.5 * (dx_l * dx_l + dy_b * dy_b))
            w_r = math.exp(-0.5 * (dx_r * dx_r + dy_b * dy_b))
            w_mound = max(w_l, w_r)

            # Subtle sternum cleavage dip right at x=0 so bust looks natural, not a single bar
            cleavage_dip = 1.0 - 0.38 * math.exp(-0.5 * ((u_lr / 0.016) ** 2))
            w_total = w_mound * cleavage_dip * front_gate

            # Forward projection + gentle natural lower-pole gravity drop + slight outward fullness
            d_fb += bust_size * 0.044 * w_total
            d_up -= bust_size * 0.0085 * w_total * (1.0 - bust_lift * 0.45)
            d_lr += sign_lr * bust_size * 0.008 * w_total

            # Slight underbust tuck right below bust (u_up ~ bust_y - 0.055) for crisp jersey drape silhouette
            dy_under = (u_up - (bust_y - 0.058)) / 0.022
            w_under = math.exp(-0.5 * (dy_under * dy_under + (u_lr / 0.095) ** 2)) * front_gate
            d_fb -= bust_size * 0.009 * w_under

        # 2. Waist Slim / Taper (core torso only, leaves hanging arms outside |u_lr| > 0.135 untouched!)
        if abs(waist_slim) > 1e-4 and 0.48 <= u_up <= 0.72 and abs_lr <= 0.135:
            arm_guard = 1.0 if abs_lr <= 0.105 else max(0.0, (0.135 - abs_lr) / 0.030)
            wy = math.exp(-0.5 * (((u_up - 0.605) / 0.058) ** 2)) * arm_guard
            d_lr -= u_lr * waist_slim * 0.22 * wy
            d_fb -= u_fb * waist_slim * 0.14 * wy

        # 3. Shoulder Width (smoothly pulls shoulders AND attached arms inward/outward together!)
        if abs(shoulder_w) > 1e-4 and 0.56 <= u_up <= 0.88:
            sy = math.exp(-0.5 * (((u_up - 0.805) / 0.072) ** 2))
            # Core shoulder zone scales proportionally; outer arm translates smoothly with shoulder tip
            if abs_lr <= 0.13:
                d_lr += u_lr * shoulder_w * 0.16 * sy
            else:
                d_lr += sign_lr * (0.13 * shoulder_w * 0.16) * sy

        # 4. Hip Curve (pelvis/shorts upper zone)
        if abs(hip_curve) > 1e-4 and 0.38 <= u_up <= 0.58 and abs_lr <= 0.155:
            hy = math.exp(-0.5 * (((u_up - 0.495) / 0.052) ** 2))
            d_lr += u_lr * hip_curve * 0.18 * hy

        # 5. Glute Curve (rear pelvis projection)
        if abs(glute_curve) > 1e-4 and 0.40 <= u_up <= 0.56 and abs_lr <= 0.125 and u_fb < 0.0:
            back_gate = max(0.0, min(1.0, (-u_fb) / 0.035))
            gy = math.exp(-0.5 * (((u_up - 0.485) / 0.042) ** 2))
            gx = math.exp(-0.5 * ((abs_lr / 0.085) ** 2))
            d_fb -= glute_curve * 0.028 * gy * gx * back_gate

        # 6. Arm Thickness (radial scaling around arm centerline for |u_lr| > 0.125)
        if abs(arm_thick) > 1e-4 and 0.42 <= u_up <= 0.84 and abs_lr > 0.125:
            arm_blend = min(1.0, (abs_lr - 0.125) / 0.035)
            ay = math.exp(-0.5 * (((u_up - 0.67) / 0.14) ** 2))
            # Scale arm depth & local thickness subtly
            d_fb += u_fb * arm_thick * 0.16 * arm_blend * ay
            d_lr += (u_lr - sign_lr * 0.16) * arm_thick * 0.10 * arm_blend * ay

        # 7. Leg / Thigh Thickness
        if abs(leg_thick) > 1e-4 and 0.06 <= u_up <= 0.46 and abs_lr <= 0.145:
            ly = math.exp(-0.5 * (((u_up - 0.30) / 0.13) ** 2))
            leg_cx = sign_lr * 0.052
            d_lr += (u_lr - leg_cx) * leg_thick * 0.16 * ly
            d_fb += u_fb * leg_thick * 0.16 * ly

        # Convert normalized deltas back into native model units
        coords = [v[0], v[1], v[2]]
        coords[lr_i] += d_lr * H * neck_lock
        coords[up_i] += d_up * H * neck_lock
        coords[fb_i] += d_fb * H * f_sign * neck_lock
        out.append((coords[0], coords[1], coords[2]))

    return out


def inspect_global_bodies(game_dir: Path) -> dict[str, Any]:
    """Scan global.iff and summarize all 4 high-res player body slots with auto-measured proportions."""
    gpath = game_dir / "global.iff"
    if not gpath.is_file():
        return {"exists": False, "path": str(gpath), "slots": []}

    g = GlobalBodyIff.from_file(gpath)
    raw_info = []
    for idx, slot in enumerate(g.body_slots):
        verts = g.read_slot_positions(slot)
        ax = analyze_body_axes(verts)
        raw_info.append({
            "index": idx,
            "hash": f"{slot.name_hash:#010x}",
            "verts": slot.n_verts,
            "draw_calls": slot.dc_cnt,
            "axes": ax,
            "waist_score": ax["waist_width"] + ax["waist_depth"],
        })

    # Rank by waist/torso girth so user can clearly identify slimmest -> widest slot!
    ranked = sorted(range(len(raw_info)), key=lambda i: raw_info[i]["waist_score"])
    rank_labels = [
        "Slimmest Build (Likely Thin / Body Type 0)",
        "Medium-Athletic Build (Likely Body Type 1)",
        "Broad / Muscular Build (Likely Body Type 3)",
        "Widest / Heavy Build (Likely Body Type 2 — Best Female Slot!)",
    ]
    for rank_pos, slot_idx in enumerate(ranked):
        label = rank_labels[rank_pos] if rank_pos < len(rank_labels) else f"Body Slot #{slot_idx + 1}"
        raw_info[slot_idx]["size_rank"] = rank_pos + 1
        raw_info[slot_idx]["suggested_label"] = label

    return {
        "exists": True,
        "path": str(gpath),
        "file_size": gpath.stat().st_size,
        "slots": raw_info,
        "presets": BODY_SCULPT_PRESETS,
    }


def extract_global_body_preview(
    game_dir: Path,
    model_hash: str,
    sliders: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Build a lightweight WebGL preview mesh of a global.iff body slot (with optional live sculpt sliders applied).
    Outputs upright normalized coordinates (X=left-right, Y=up, Z=front) for smooth 360° browser rendering!
    """
    gpath = game_dir / "global.iff"
    if not gpath.is_file():
        raise FileNotFoundError(f"global.iff not found in {game_dir}")

    g = GlobalBodyIff.from_file(gpath)
    slot = g.get_slot(model_hash)
    verts = g.read_slot_positions(slot)
    ax = analyze_body_axes(verts)

    if sliders:
        verts = apply_body_sculpt_sliders(verts, sliders, axes=ax)

    lr_i = int(ax["lr_axis"])
    up_i = int(ax["up_axis"])
    fb_i = int(ax["fb_axis"])
    f_sign = float(ax["front_sign"])
    up_min = float(ax["up_min"])
    H = max(1e-3, float(ax["height"]))
    lr_c = float(ax["lr_center"])
    fb_c = float(ax["fb_center"])

    # Read real triangles from VRAM; select primary visible body/jersey/shorts parts (skip tiny accessory dupes)
    dcs = g.read_slot_draw_calls(slot)
    # Sort draw calls by triangle count so main torso/arms/legs/jersey render cleanly
    dcs.sort(key=lambda d: len(d["triangles"]), reverse=True)

    used_v_map: dict[int, int] = {}
    out_pos: list[float] = []
    out_idx: list[int] = []

    def _add_vert(vi: int) -> int:
        mapped = used_v_map.get(vi)
        if mapped is not None:
            return mapped
        mapped = len(used_v_map)
        used_v_map[vi] = mapped
        v = verts[vi]
        nx = (v[lr_i] - lr_c) / H * 2.0
        ny = ((v[up_i] - up_min) / H - 0.5) * 2.0
        nz = ((v[fb_i] - fb_c) * f_sign) / H * 2.0
        out_pos.extend((round(nx, 4), round(ny, 4), round(nz, 4)))
        return mapped

    # Cap at ~18,000 triangles for instant JSON transfer & silky 60fps WebGL even on integrated GPUs
    max_tris = 18000
    tri_count = 0
    for dc in dcs:
        for a, b, c in dc["triangles"]:
            if tri_count >= max_tris:
                break
            out_idx.extend((_add_vert(a), _add_vert(b), _add_vert(c)))
            tri_count += 1
        if tri_count >= max_tris:
            break

    # Fallback point cloud if VRAM index table couldn't be read
    if tri_count == 0:
        step = max(1, len(verts) // 6000)
        for i in range(0, len(verts), step):
            _add_vert(i)

    return {
        "hash": f"{slot.name_hash:#010x}",
        "verts_total": slot.n_verts,
        "preview_verts": len(used_v_map),
        "preview_tris": tri_count,
        "axes": ax,
        "positions": out_pos,
        "indices": out_idx,
    }


def export_global_body_obj_zip(game_dir: Path, model_hash: str) -> tuple[str, bytes]:
    """Export one global.iff 23,556-vertex player body slot to a ready-to-sculpt Blender .OBJ .ZIP."""
    gpath = game_dir / "global.iff"
    if not gpath.is_file():
        raise FileNotFoundError(f"global.iff not found in {game_dir}")

    g = GlobalBodyIff.from_file(gpath)
    slot = g.get_slot(model_hash)
    verts = g.read_slot_positions(slot)
    ax = analyze_body_axes(verts)
    dcs = g.read_slot_draw_calls(slot)

    lr_i = int(ax["lr_axis"])
    up_i = int(ax["up_axis"])
    fb_i = int(ax["fb_axis"])
    f_sign = float(ax["front_sign"])
    up_min = float(ax["up_min"])
    lr_c = float(ax["lr_center"])
    fb_c = float(ax["fb_center"])
    scale_div = 10.0

    # Store exact reversible export transform in OBJ header comment so import is 100% lossless!
    meta_json = json.dumps({
        "hash": f"{slot.name_hash:#010x}",
        "n_verts": slot.n_verts,
        "lr_axis": lr_i,
        "up_axis": up_i,
        "fb_axis": fb_i,
        "front_sign": f_sign,
        "up_min": up_min,
        "lr_center": lr_c,
        "fb_center": fb_c,
        "scale_div": scale_div,
    })

    obj_lines = [
        f"# NBA 2K14 Global Body Slot {slot.name_hash:#010x} ({slot.n_verts} vertices)",
        f"# NBA2K14_BODY_META {meta_json}",
        "# Blender Sculpt Rules:",
        "#   - DO NOT add/delete vertices (no Remesh, Dyntopo, Decimate, or Subdivide).",
        "#   - Keep 'Keep Vertex Order' / standard Blender 4.x Wavefront OBJ export enabled.",
        "#   - Leave the top neck ring untouched so heads attach seamlessly!",
        f"o global_body_{slot.name_hash:08x}",
    ]

    for v in verts:
        bx = (v[lr_i] - lr_c) / scale_div
        by = (v[up_i] - up_min) / scale_div
        bz = ((v[fb_i] - fb_c) * f_sign) / scale_div
        obj_lines.append(f"v {bx:.6f} {by:.6f} {bz:.6f}")

    for dc in dcs:
        obj_lines.append(f"g part_{dc['index']:03d}_{dc['part_hash']:08x}")
        for a, b, c in dc["triangles"]:
            obj_lines.append(f"f {a + 1} {b + 1} {c + 1}")

    readme = (
        f"NBA 2K14 Body Creator — Blender 3D Body Pack ({slot.name_hash:#010x})\n"
        "====================================================================\n\n"
        "1. In Blender 4.x / 5.x: File -> Import -> Wavefront (.obj)\n"
        "   Select `body_model.obj`.\n"
        "2. Switch to Sculpt Mode (or Edit Mode with Proportional Editing ON).\n"
        "   - IMPORTANT: Do NOT add or delete vertices (no Dyntopo / Remesh / Subdivide).\n"
        "   - Tip: Enable X-Axis Symmetry in Sculpt Mode for symmetrical boobs, waist & shoulders!\n"
        "   - Leave the top neck ring untouched so cyberface heads stay seamless.\n"
        "3. Export: File -> Export -> Wavefront (.obj)\n"
        "   (Keep default Blender 4.x settings: Y Up, -Z Forward).\n"
        "4. Upload the exported .obj back into Body Creator -> 3D Body Studio -> Import Sculpted .OBJ.\n"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"body_{slot.name_hash:08x}.obj", "\n".join(obj_lines) + "\n")
        zf.writestr("README_BLENDER_BODY.txt", readme)

    return f"nba2k14_body_{slot.name_hash:08x}_blender.zip", buf.getvalue()


def parse_body_obj(obj_text: str) -> tuple[list[tuple[float, float, float]], dict[str, Any] | None]:
    meta = None
    verts: list[tuple[float, float, float]] = []
    for raw_line in obj_text.splitlines():
        line = raw_line.strip()
        if line.startswith("# NBA2K14_BODY_META "):
            try:
                meta = json.loads(line[len("# NBA2K14_BODY_META "):].strip())
            except Exception:
                pass
        elif line.startswith("v "):
            parts = line.split()
            if len(parts) >= 4:
                verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
    return verts, meta


def apply_sculpt_to_global_iff(
    app_root: Path,
    game_dir: Path,
    model_hash: str,
    *,
    sliders: dict[str, Any] | None = None,
    obj_text: str | None = None,
    apply_to_all_slots: bool = False,
) -> dict[str, Any]:
    """
    Apply either built-in 3D sliders OR a Blender-sculpted .OBJ to global.iff (with automatic permanent vanilla backup!).
    """
    gpath = game_dir / "global.iff"
    if not gpath.is_file():
        raise FileNotFoundError(f"global.iff not found in {game_dir}")

    # Always guarantee permanent Vanilla Original backup before ANY modification!
    pm = GlobalProfileManager(app_root)
    pm.ensure_vanilla_backup(game_dir)

    g = GlobalBodyIff.from_file(gpath)
    targets = list(g.body_slots) if apply_to_all_slots else [g.get_slot(model_hash)]

    if obj_text:
        obj_verts, meta = parse_body_obj(obj_text)
        if not obj_verts:
            raise ValueError("Uploaded .OBJ file contained 0 vertices.")
        for slot in targets:
            if len(obj_verts) != slot.n_verts:
                raise ValueError(
                    f"Vertex count mismatch for {slot.name_hash:#010x}: "
                    f"expected {slot.n_verts:,} vertices, got {len(obj_verts):,}. "
                    "Make sure Dyntopo/Remesh wasn't used in Blender."
                )
            orig_verts = g.read_slot_positions(slot)
            ax = meta if (meta and "lr_axis" in meta) else analyze_body_axes(orig_verts)
            lr_i = int(ax["lr_axis"])
            up_i = int(ax["up_axis"])
            fb_i = int(ax["fb_axis"])
            f_sign = float(ax["front_sign"])
            up_min = float(ax["up_min"])
            lr_c = float(ax["lr_center"])
            fb_c = float(ax["fb_center"])
            scale_div = float(ax.get("scale_div", 10.0))

            restored: list[tuple[float, float, float]] = []
            for bx, by, bz in obj_verts:
                c = [0.0, 0.0, 0.0]
                c[lr_i] = bx * scale_div + lr_c
                c[up_i] = by * scale_div + up_min
                c[fb_i] = (bz * scale_div) * f_sign + fb_c
                restored.append((c[0], c[1], c[2]))
            g.write_slot_positions(slot, restored)
    elif sliders:
        for slot in targets:
            orig_verts = g.read_slot_positions(slot)
            ax = analyze_body_axes(orig_verts)
            sculpted = apply_body_sculpt_sliders(orig_verts, sliders, axes=ax)
            g.write_slot_positions(slot, sculpted)
    else:
        raise ValueError("Provide either sculpt sliders or a Blender .OBJ file.")

    g.save(gpath)
    return {
        "saved_path": str(gpath),
        "modified_slots": [f"{s.name_hash:#010x}" for s in targets],
        "profiles": pm.list_profiles(game_dir),
    }


# ---------------------------------------------------------------------------
# PART 3: 1-CLICK GLOBAL.IFF BODY PROFILE SWAPPER
# ---------------------------------------------------------------------------
class GlobalProfileManager:
    """Manage saved global.iff body profiles (Vanilla NBA / Mixed Male+Female / All-Female WNBA)."""

    def __init__(self, app_root: Path):
        self.dir = app_root / "body_profiles"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.meta_file = self.dir / "profiles.json"

    def _load_meta(self) -> dict[str, Any]:
        if self.meta_file.is_file():
            try:
                return json.loads(self.meta_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"active_id": "vanilla_original", "profiles": []}

    def _save_meta(self, data: dict[str, Any]) -> None:
        self.meta_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def ensure_vanilla_backup(self, game_dir: Path) -> bool:
        gpath = game_dir / "global.iff"
        if not gpath.is_file():
            return False
        vanilla_file = self.dir / "vanilla_original.iff"
        meta = self._load_meta()
        if not vanilla_file.is_file():
            shutil.copy2(gpath, vanilla_file)
        if not any(p.get("id") == "vanilla_original" for p in meta["profiles"]):
            meta["profiles"].insert(0, {
                "id": "vanilla_original",
                "name": "Vanilla NBA Original (Auto-Backup)",
                "note": "Your untouched original global.iff — always safe to restore in 1 click.",
                "file": "vanilla_original.iff",
                "size": vanilla_file.stat().st_size,
                "created": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "protected": True,
            })
            self._save_meta(meta)
        return True

    def list_profiles(self, game_dir: Path) -> dict[str, Any]:
        self.ensure_vanilla_backup(game_dir)
        meta = self._load_meta()
        valid = []
        for p in meta.get("profiles", []):
            fp = self.dir / p.get("file", "")
            if fp.is_file():
                p["size"] = fp.stat().st_size
                valid.append(p)
        meta["profiles"] = valid
        return meta

    def save_current_as_profile(self, game_dir: Path, name: str, note: str = "") -> dict[str, Any]:
        gpath = game_dir / "global.iff"
        if not gpath.is_file():
            raise FileNotFoundError(f"global.iff not found in {game_dir}")
        self.ensure_vanilla_backup(game_dir)
        clean_name = (name or "Custom Body Profile").strip()[:48]
        slug = re.sub(r"[^a-z0-9]+", "_", clean_name.lower()).strip("_") or "profile"
        pid = f"{slug}_{datetime.now().strftime('%H%M%S')}"
        fname = f"{pid}.iff"
        shutil.copy2(gpath, self.dir / fname)

        meta = self._load_meta()
        meta["profiles"].append({
            "id": pid,
            "name": clean_name,
            "note": (note or "").strip()[:140],
            "file": fname,
            "size": (self.dir / fname).stat().st_size,
            "created": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "protected": False,
        })
        meta["active_id"] = pid
        self._save_meta(meta)
        return self.list_profiles(game_dir)

    def activate_profile(self, game_dir: Path, profile_id: str) -> dict[str, Any]:
        gpath = game_dir / "global.iff"
        self.ensure_vanilla_backup(game_dir)
        meta = self._load_meta()
        target = next((p for p in meta["profiles"] if p["id"] == profile_id), None)
        if not target:
            raise KeyError(f"Body profile '{profile_id}' not found.")
        src = self.dir / target["file"]
        if not src.is_file():
            raise FileNotFoundError(f"Profile file missing: {src}")
        shutil.copy2(src, gpath)
        meta["active_id"] = profile_id
        self._save_meta(meta)
        return {
            "activated": target,
            "profiles": self.list_profiles(game_dir),
        }

    def delete_profile(self, game_dir: Path, profile_id: str) -> dict[str, Any]:
        if profile_id == "vanilla_original":
            raise ValueError("Cannot delete the protected Vanilla NBA Original backup.")
        meta = self._load_meta()
        kept = []
        for p in meta["profiles"]:
            if p["id"] == profile_id:
                fp = self.dir / p["file"]
                if fp.is_file():
                    fp.unlink()
            else:
                kept.append(p)
        meta["profiles"] = kept
        if meta.get("active_id") == profile_id:
            meta["active_id"] = "vanilla_original"
        self._save_meta(meta)
        return self.list_profiles(game_dir)
