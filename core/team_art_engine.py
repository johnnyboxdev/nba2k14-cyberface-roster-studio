"""
NBA 2K14 Team Art Engine — Custom Jersey (.iff) & Team Logo (.iff + .cdf) Patcher.

Verified directly against retail NBA 2K14 PC files (uh070.iff, ua070.iff, logos_medium.iff/cdf):
1. Jersey .iff files (uhXXX.iff = Home, uaXXX.iff = Away):
   - Standard 0xFF3BEF94 IFF container (ZLIB ctype 5 or 6, streaming scatter/gather VRAM).
   - 4 textures (1024x512 DXT5, 699,088 bytes each):
     * 0x20d15abf: Jersey Top Green Normal Map (DXT5nm)
     * 0x82d86378: Jersey Top Diffuse (Front x=0..355, Sides x=355..455 & 900..1005, Back x=455..900, Alpha ~164 matte mesh)
     * 0x582c779c: Shorts Green Normal Map (DXT5nm)
     * 0xfa254e5b: Shorts Diffuse (Waistband y=0..34, Side stripes x=325..405 & 750..830, Alpha ~164 matte mesh)
2. Team Logo archives (logos_large / logos_medium / logos_small / logos_tiny .iff + .cdf):
   - Magic 0xF0985030, n_res TXTR entries (type 0x5C369069), name_hash == CRC32("logoXXX").
   - Table of (2 * n_res) pairs of (cdf_offset <I, cdf_cmp_size <I) directly preceding the UTF-16LE "*.cdf\0" string.
   - Each logo at txtr_idx uses CDF blocks (txtr_idx * 2) = 240B TXTR header and (txtr_idx * 2 + 1) = ZLIB-compressed DDS mipchain.
"""
from __future__ import annotations

import binascii
import os
import shutil
import struct
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .dxt import decode_dxt_surface, encode_dxt_mipchain
from .iff_engine import TYPE_TXTR, CyberfaceIff, IffTexture

LOGO_CDF_MAGIC = 0xF0985030

# Verified NBA 2K14 jersey texture hashes
HASH_JERSEY_NORMAL = 0x20D15ABF
HASH_JERSEY_DIFFUSE = 0x82D86378
HASH_SHORTS_NORMAL = 0x582C779C
HASH_SHORTS_DIFFUSE = 0xFA254E5B


def _backup_file_once(path: Path) -> str | None:
    """Create a timestamped safety backup before overwriting a game file."""
    if not path.exists():
        return None
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bp = path.with_name(f"{path.stem}_backup_{ts}{path.suffix}")
    shutil.copy2(path, bp)
    return str(bp)


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (28, 62, 86)) -> tuple[int, int, int]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) != 6:
        return fallback
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return fallback


def _load_bold_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load an athletic bold TrueType font on Windows or Linux."""
    candidates = [
        # Windows bold athletic fonts
        r"C:\Windows\Fonts\impact.ttf",
        r"C:\Windows\Fonts\ariblk.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf",
        # Linux fallbacks
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ]
    for fp in candidates:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


# =============================================================================
# 1. TEAM LOGO ARCHIVE (.iff + .cdf) ENGINE
# =============================================================================

class LogoCdfArchive:
    """Reader & patcher for NBA 2K14 logos_{large,medium,small,tiny}.iff + .cdf archives."""

    def __init__(self, iff_path: str | Path, cdf_path: str | Path | None = None):
        self.iff_path = Path(iff_path)
        self.iff_bytes = bytearray(self.iff_path.read_bytes())
        if len(self.iff_bytes) < 64:
            raise ValueError(f"Logo archive too small: {self.iff_path}")

        magic, self.hdr_sz = struct.unpack_from("<II", self.iff_bytes, 0)
        if magic != LOGO_CDF_MAGIC:
            raise ValueError(f"Unexpected logo IFF magic {magic:#010x} in {self.iff_path.name}")

        self.num_sections, self.n5, self.num_res, self.n7 = struct.unpack_from("<4I", self.iff_bytes, 16)

        # Dynamically locate UTF-16LE "*.cdf\0" filename at the end of header
        cdf_utf16 = ".cdf".encode("utf-16le")
        pos_cdf = self.iff_bytes.rfind(cdf_utf16, 0, self.hdr_sz)
        if pos_cdf == -1:
            raise ValueError(f"Could not find .cdf reference inside {self.iff_path.name}")
        start_name = pos_cdf
        while start_name >= 2:
            ch = struct.unpack_from("<H", self.iff_bytes, start_name - 2)[0]
            if 0x20 <= ch <= 0x7E:
                start_name -= 2
            else:
                break
        self.cdf_filename = bytes(self.iff_bytes[start_name : self.hdr_sz]).decode("utf-16le").rstrip("\x00")
        self.cdf_path = Path(cdf_path) if cdf_path else (self.iff_path.parent / self.cdf_filename)
        if not self.cdf_path.exists():
            raise FileNotFoundError(f"Companion CDF archive not found: {self.cdf_path}")

        self.num_blocks = self.num_res * 2
        self.tbl_start = start_name - self.num_blocks * 8
        if self.tbl_start < 64:
            raise ValueError(f"Invalid CDF table offset {self.tbl_start:#x} in {self.iff_path.name}")

        # Parse all TXTR entries in order -> txtr_idx maps directly to CDF block pair (txtr_idx*2, txtr_idx*2+1)
        sig = struct.pack("<I", TYPE_TXTR)
        self.hash_to_idx: dict[int, int] = {}
        scan_pos = 32
        idx_counter = 0
        while True:
            found = self.iff_bytes.find(sig, scan_pos, self.tbl_start)
            if found == -1:
                break
            scan_pos = found + 4
            nh = struct.unpack_from("<I", self.iff_bytes, found - 4)[0]
            self.hash_to_idx[nh] = idx_counter
            idx_counter += 1

        # Load CDF blocks into memory as raw ZLIB chunks (fast & lossless for all untouched logos)
        cdf_raw = self.cdf_path.read_bytes()
        self.blocks: list[bytes] = []
        for bi in range(self.num_blocks):
            boff, bsz = struct.unpack_from("<II", self.iff_bytes, self.tbl_start + bi * 8)
            self.blocks.append(cdf_raw[boff : boff + bsz])

    def find_logo_index(self, art_id: int, wordmark: bool = False) -> int | None:
        name = f"logo{art_id:03d}_wm" if wordmark else f"logo{art_id:03d}"
        h = binascii.crc32(name.encode("ascii")) & 0xFFFFFFFF
        return self.hash_to_idx.get(h)

    def _read_logo_meta(self, txtr_idx: int) -> tuple[int, int, bytes, int, int]:
        """Return (width, height, fourcc, dec_data_len, zkind) for txtr_idx."""
        hdr_blk = self.blocks[txtr_idx * 2]
        dat_blk = self.blocks[txtr_idx * 2 + 1]
        if hdr_blk[:4] == b"ZLIB":
            _, hcmp, _ = struct.unpack_from(">III", hdr_blk, 4)
            hdr = zlib.decompress(hdr_blk[16:hcmp])
        else:
            hdr = hdr_blk

        if dat_blk[:4] == b"ZLIB":
            ddec, _, dzkind = struct.unpack_from(">III", dat_blk, 4)
        else:
            ddec, dzkind = len(dat_blk), 0

        fourcc = hdr[8:12]
        if fourcc not in (b"DXT1", b"DXT5", b"DXT3"):
            fourcc = hdr[28:32]
        w, h = struct.unpack_from("<HH", hdr, 104)
        return w, h, fourcc, ddec, dzkind

    def extract_logo(self, art_id: int, wordmark: bool = False) -> Image.Image | None:
        txtr_idx = self.find_logo_index(art_id, wordmark=wordmark)
        if txtr_idx is None:
            return None
        w, h, fourcc, _, _ = self._read_logo_meta(txtr_idx)
        dat_blk = self.blocks[txtr_idx * 2 + 1]
        if dat_blk[:4] == b"ZLIB":
            _, dcmp, _ = struct.unpack_from(">III", dat_blk, 4)
            dat = zlib.decompress(dat_blk[16:dcmp])
        else:
            dat = dat_blk
        level0_sz = (w * h) if fourcc == b"DXT5" else (w * h // 2)
        return decode_dxt_surface(dat[:level0_sz], w, h, fourcc)

    def replace_logo(self, art_id: int, logo_img: Image.Image, wordmark: bool = False) -> dict[str, Any] | None:
        txtr_idx = self.find_logo_index(art_id, wordmark=wordmark)
        if txtr_idx is None:
            return None
        w, h, fourcc, ddec, dzkind = self._read_logo_meta(txtr_idx)

        # Fit uploaded logo cleanly into square (w, h) preserving aspect ratio & transparency
        src = logo_img.convert("RGBA")
        bbox = src.getbbox()
        if bbox:
            src = src.crop(bbox)
        pad = max(2, int(round(min(w, h) * 0.06)))
        max_w = max(4, w - pad * 2)
        max_h = max(4, h - pad * 2)
        scale = min(max_w / max(1, src.width), max_h / max(1, src.height))
        nw = max(4, int(round(src.width * scale)))
        nh = max(4, int(round(src.height * scale)))
        resized = src.resize((nw, nh), Image.Resampling.LANCZOS)

        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        canvas.paste(resized, ((w - nw) // 2, (h - nh) // 2), resized)

        mip_bytes = encode_dxt_mipchain(canvas, w, h, fourcc, ddec)
        if dzkind in (5, 6, 7):
            zstream = zlib.compress(mip_bytes, level=9)
            new_cmp = 16 + len(zstream)
            self.blocks[txtr_idx * 2 + 1] = b"ZLIB" + struct.pack(">III", len(mip_bytes), new_cmp, dzkind) + zstream
        else:
            self.blocks[txtr_idx * 2 + 1] = mip_bytes

        return {
            "archive": self.iff_path.name,
            "art_id": art_id,
            "slot": txtr_idx,
            "size": f"{w}x{h}",
            "fourcc": fourcc.decode("ascii", errors="replace"),
        }

    def save(self, make_backup: bool = True) -> dict[str, Any]:
        iff_backup = _backup_file_once(self.iff_path) if make_backup else None
        cdf_backup = _backup_file_once(self.cdf_path) if make_backup else None

        cursor = 0
        for bi, blk in enumerate(self.blocks):
            struct.pack_into("<II", self.iff_bytes, self.tbl_start + bi * 8, cursor, len(blk))
            cursor += len(blk)

        self.iff_path.write_bytes(bytes(self.iff_bytes))
        self.cdf_path.write_bytes(b"".join(self.blocks))
        return {
            "iff_path": str(self.iff_path),
            "cdf_path": str(self.cdf_path),
            "iff_backup": iff_backup,
            "cdf_backup": cdf_backup,
            "cdf_size": cursor,
        }


def patch_all_logo_archives(
    game_dir: Path,
    art_id: int,
    logo_img: Image.Image,
    make_backup: bool = True,
) -> list[dict[str, Any]]:
    """Patch a team's custom logo across all detected logos_{large,medium,small,tiny}.iff/.cdf archives."""
    results: list[dict[str, Any]] = []
    for base_name in ("logos_large", "logos_medium", "logos_small", "logos_tiny"):
        iff_p = game_dir / f"{base_name}.iff"
        cdf_p = game_dir / f"{base_name}.cdf"
        if not (iff_p.exists() and cdf_p.exists()):
            continue
        arc = LogoCdfArchive(iff_p, cdf_p)
        info = arc.replace_logo(art_id, logo_img, wordmark=False)
        if info is not None:
            saved = arc.save(make_backup=make_backup)
            results.append({**info, **saved})
    return results


def extract_current_team_logo(game_dir: Path, art_id: int) -> Image.Image | None:
    """Extract a team's current in-game logo preview from logos_medium or logos_large."""
    for base_name in ("logos_medium", "logos_large", "logos_small"):
        iff_p = game_dir / f"{base_name}.iff"
        cdf_p = game_dir / f"{base_name}.cdf"
        if iff_p.exists() and cdf_p.exists():
            try:
                arc = LogoCdfArchive(iff_p, cdf_p)
                img = arc.extract_logo(art_id, wordmark=False)
                if img is not None:
                    return img
            except Exception:
                continue
    return None


# =============================================================================
# 2. JERSEY UV TEXTURE GENERATOR & .IFF PATCHER (uhXXX.iff / uaXXX.iff)
# =============================================================================

def _apply_mesh_texture(img: Image.Image, strength: int = 7) -> Image.Image:
    """Add subtle athletic basketball mesh micro-texture so solid fabrics look woven in-game."""
    w, h = img.size
    out = img.copy()
    px = out.load()
    for y in range(0, h, 2):
        shift = (y // 2) & 1
        for x in range(shift, w, 4):
            r, g, b, a = px[x, y]
            px[x, y] = (max(0, r - strength), max(0, g - strength), max(0, b - strength), a)
    return out


def _draw_outlined_text(
    draw: ImageDraw.ImageDraw,
    pos: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int, int],
    outline: tuple[int, int, int, int],
    stroke_w: int = 3,
) -> None:
    draw.text(
        pos,
        text,
        font=font,
        fill=fill,
        anchor="mm",
        stroke_width=stroke_w,
        stroke_fill=outline,
    )


def _paste_logo_centered(
    canvas: Image.Image,
    logo: Image.Image,
    cx: int,
    cy: int,
    max_w: int,
    max_h: int,
    target_alpha: int = 215,
) -> None:
    src = logo.convert("RGBA")
    bbox = src.getbbox()
    if bbox:
        src = src.crop(bbox)
    scale = min(max_w / max(1, src.width), max_h / max(1, src.height))
    nw = max(4, int(round(src.width * scale)))
    nh = max(4, int(round(src.height * scale)))
    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)

    # Paste RGB with original logo cutout alpha, then set fabric/patch specular alpha
    r, g, b, a = resized.split()
    x0, y0 = cx - nw // 2, cy - nh // 2
    canvas.paste(resized, (x0, y0), a)
    # Give logo area clean NBA 2K14 patch specular (~215) where logo is opaque
    cpx = canvas.load()
    apx = a.load()
    for yy in range(nh):
        ty = y0 + yy
        if not (0 <= ty < canvas.height):
            continue
        for xx in range(nw):
            tx = x0 + xx
            if not (0 <= tx < canvas.width):
                continue
            if apx[xx, yy] > 90:
                cr, cg, cb, _ = cpx[tx, ty]
                cpx[tx, ty] = (cr, cg, cb, target_alpha)


def render_jersey_uv_textures(
    design: dict[str, Any],
    logo_img: Image.Image | None = None,
    base_jersey_normal: Image.Image | None = None,
    team_back_label: str = "",
) -> dict[str, Image.Image]:
    """
    Generate exact 1024x512 NBA 2K14 Jersey Top Diffuse, Shorts Diffuse, and Cleaned Jersey Normal Map
    verified against retail uh070.iff / ua070.iff UV layout.
    """
    W, H = 1024, 512
    base_rgb = _hex_to_rgb(design.get("base", "#f8fafc"), (248, 250, 252))
    accent_rgb = _hex_to_rgb(design.get("accent", "#1c3e56"), (28, 62, 86))
    trim_rgb = _hex_to_rgb(design.get("trim", "#fcb654"), (252, 182, 84))
    text_rgb = _hex_to_rgb(design.get("text", "#1c3e56"), (28, 62, 86))
    pattern = str(design.get("pattern", "side_panels"))
    wordmark = str(design.get("wordmark", "")).strip().upper()[:16]
    logo_place = str(design.get("logoPlace", "chest_center"))

    # Retail NBA 2K14 jersey diffuse uses Alpha ~164 for realistic matte mesh fabric
    FABRIC_A = 164
    TRIM_A = 190
    PATCH_A = 215

    # ---- 1. JERSEY TOP DIFFUSE (1024x512) ----
    # Layout verified from uh070.iff TXTR[1]:
    #   Front chest/torso: x = 0..355 (center x = 168)
    #   Side panels:       x = 355..455 (left side) & x = 905..1005 (right side), y = 270..512
    #   Back torso:        x = 455..905 (center x = 678)
    #   Collar & Armhole trim bands: top strip y = 0..24
    j_img = Image.new("RGBA", (W, H), (*base_rgb, FABRIC_A))
    jd = ImageDraw.Draw(j_img)

    if pattern == "pinstripes":
        for x in range(8, W, 18):
            jd.rectangle((x, 24, x + 2, H), fill=(*accent_rgb, FABRIC_A))
    elif pattern == "chest_band":
        # Front chest band + matching back upper band
        jd.rectangle((0, 128, 355, 224), fill=(*accent_rgb, FABRIC_A))
        jd.rectangle((0, 122, 355, 128), fill=(*trim_rgb, TRIM_A))
        jd.rectangle((0, 224, 355, 230), fill=(*trim_rgb, TRIM_A))
        jd.rectangle((455, 128, 905, 210), fill=(*accent_rgb, FABRIC_A))
        jd.rectangle((455, 122, 905, 128), fill=(*trim_rgb, TRIM_A))
        jd.rectangle((455, 210, 905, 216), fill=(*trim_rgb, TRIM_A))
    elif pattern == "chevron":
        # Bold V-chevron across front chest
        poly = [(0, 118), (168, 210), (355, 118), (355, 166), (168, 258), (0, 166)]
        jd.polygon(poly, fill=(*accent_rgb, FABRIC_A))
        jd.line([(0, 118), (168, 210), (355, 118)], fill=(*trim_rgb, TRIM_A), width=6)
        jd.line([(0, 166), (168, 258), (355, 166)], fill=(*trim_rgb, TRIM_A), width=6)

    if pattern in ("side_panels", "chevron"):
        # Side panel stripes matching retail uh070.iff side seams (x=362..446 and x=912..996)
        for sx in (362, 912):
            jd.rectangle((sx, 285, sx + 84, H), fill=(*accent_rgb, FABRIC_A))
            jd.rectangle((sx, 285, sx + 7, H), fill=(*trim_rgb, TRIM_A))
            jd.rectangle((sx + 77, 285, sx + 84, H), fill=(*trim_rgb, TRIM_A))

    # Collar & Armhole trim strips along top edge (y=0..24) — exact coordinates from uh070.iff
    jd.rectangle((50, 0, 292, 22), fill=(*trim_rgb, TRIM_A))
    jd.rectangle((50, 18, 292, 24), fill=(*accent_rgb, TRIM_A))
    jd.rectangle((334, 0, 524, 20), fill=(*trim_rgb, TRIM_A))
    jd.rectangle((822, 0, 1024, 20), fill=(*trim_rgb, TRIM_A))

    j_img = _apply_mesh_texture(j_img, strength=6)
    jd = ImageDraw.Draw(j_img)

    # Chest Wordmark (placed cleanly above NBA 2K14's dynamic front jersey number zone y=245..390)
    if wordmark:
        f_size = 44 if len(wordmark) <= 8 else (36 if len(wordmark) <= 12 else 30)
        font_chest = _load_bold_font(f_size)
        _draw_outlined_text(
            jd,
            (168, 164),
            wordmark,
            font_chest,
            fill=(*text_rgb, PATCH_A),
            outline=(*trim_rgb, PATCH_A),
            stroke_w=3,
        )

    # Optional subtle lower-back team name (exact uh070.iff position x=678, y=448)
    back_txt = (team_back_label or wordmark).strip().upper()[:18]
    if back_txt:
        font_back = _load_bold_font(30 if len(back_txt) <= 12 else 24)
        _draw_outlined_text(
            jd,
            (678, 448),
            back_txt,
            font_back,
            fill=(*text_rgb, PATCH_A),
            outline=(*trim_rgb, PATCH_A),
            stroke_w=2,
        )

    # Custom Team Logo on Jersey
    if logo_img is not None and logo_place != "none":
        if logo_place == "chest_center":
            # Place crisp logo badge on upper-left chest AND subtle crest on back neck
            _paste_logo_centered(j_img, logo_img, 62, 114, 64, 64, target_alpha=PATCH_A)
            _paste_logo_centered(j_img, logo_img, 678, 52, 46, 46, target_alpha=PATCH_A)
        elif logo_place == "left_chest":
            _paste_logo_centered(j_img, logo_img, 62, 118, 68, 68, target_alpha=PATCH_A)
            _paste_logo_centered(j_img, logo_img, 678, 52, 42, 42, target_alpha=PATCH_A)

    # ---- 2. SHORTS DIFFUSE (1024x512) ----
    # Layout verified from uh070.iff TXTR[3]:
    #   Waistband:    y = 0..30
    #   Side panels:  x = 326..406 and x = 754..834 (y = 20..440)
    #   Bottom hem:   y = 486..512
    s_img = Image.new("RGBA", (W, H), (*base_rgb, FABRIC_A))
    sd = ImageDraw.Draw(s_img)

    if pattern == "pinstripes":
        for x in range(8, W, 18):
            sd.rectangle((x, 30, x + 2, 488), fill=(*accent_rgb, FABRIC_A))

    # Waistband & hem trim
    sd.rectangle((0, 0, W, 28), fill=(*accent_rgb, TRIM_A))
    sd.rectangle((0, 28, W, 34), fill=(*trim_rgb, TRIM_A))
    sd.rectangle((0, 488, W, H), fill=(*trim_rgb, TRIM_A))
    sd.rectangle((0, 482, W, 488), fill=(*accent_rgb, TRIM_A))

    if pattern in ("side_panels", "chevron", "chest_band"):
        for sx in (328, 756):
            sd.rectangle((sx, 34, sx + 78, 455), fill=(*accent_rgb, FABRIC_A))
            sd.rectangle((sx, 34, sx + 7, 455), fill=(*trim_rgb, TRIM_A))
            sd.rectangle((sx + 71, 34, sx + 78, 455), fill=(*trim_rgb, TRIM_A))

    s_img = _apply_mesh_texture(s_img, strength=6)

    # Custom Team Logo on BOTH side panels of shorts!
    if logo_img is not None and logo_place != "none":
        _paste_logo_centered(s_img, logo_img, 367, 320, 76, 76, target_alpha=PATCH_A)
        _paste_logo_centered(s_img, logo_img, 795, 320, 76, 76, target_alpha=PATCH_A)

    # ---- 3. CLEAN JERSEY NORMAL MAP (remove old embossed Alba/sponsor stamps while keeping 3D cloth folds) ----
    j_norm: Image.Image | None = None
    if base_jersey_normal is not None:
        norm = base_jersey_normal.convert("RGBA").resize((W, H), Image.Resampling.BILINEAR)
        smooth_norm = norm.filter(ImageFilter.GaussianBlur(radius=6))
        stamp_mask = Image.new("L", (W, H), 0)
        md = ImageDraw.Draw(stamp_mask)
        # Smooth old front chest sponsor/logo areas + lower-back text area
        md.rectangle((10, 90, 330, 430), fill=215)
        md.rectangle((540, 405, 815, 495), fill=225)
        stamp_mask = stamp_mask.filter(ImageFilter.GaussianBlur(radius=10))
        j_norm = Image.composite(smooth_norm, norm, stamp_mask)

    out = {
        "jersey_diffuse": j_img,
        "shorts_diffuse": s_img,
    }
    if j_norm is not None:
        out["jersey_normal"] = j_norm
    return out


def _identify_jersey_textures(iff: CyberfaceIff) -> dict[str, IffTexture]:
    """Identify the 4 jersey textures (jersey_normal, jersey_diffuse, shorts_normal, shorts_diffuse)."""
    by_hash = {t.name_hash: t for t in iff.textures}
    mapping: dict[str, IffTexture] = {}
    if HASH_JERSEY_NORMAL in by_hash:
        mapping["jersey_normal"] = by_hash[HASH_JERSEY_NORMAL]
    if HASH_JERSEY_DIFFUSE in by_hash:
        mapping["jersey_diffuse"] = by_hash[HASH_JERSEY_DIFFUSE]
    if HASH_SHORTS_NORMAL in by_hash:
        mapping["shorts_normal"] = by_hash[HASH_SHORTS_NORMAL]
    if HASH_SHORTS_DIFFUSE in by_hash:
        mapping["shorts_diffuse"] = by_hash[HASH_SHORTS_DIFFUSE]

    if len(mapping) >= 2:
        return mapping

    # Fallback by texture order & green-normal classification for any non-standard jersey .iff
    normals = [t for t in iff.textures if t.role == "face_normal"]
    diffuses = [t for t in iff.textures if t.role != "face_normal"]
    if len(normals) >= 1:
        mapping["jersey_normal"] = normals[0]
    if len(normals) >= 2:
        mapping["shorts_normal"] = normals[1]
    if len(diffuses) >= 1:
        mapping["jersey_diffuse"] = diffuses[0]
    if len(diffuses) >= 2:
        mapping["shorts_diffuse"] = diffuses[1]
    return mapping


def patch_jersey_iff(
    iff_path: Path,
    design: dict[str, Any],
    logo_img: Image.Image | None = None,
    team_back_label: str = "",
    make_backup: bool = True,
) -> dict[str, Any]:
    """Render custom UV textures from design and pack them cleanly into uhXXX.iff or uaXXX.iff."""
    if not iff_path.exists():
        raise FileNotFoundError(f"Jersey file not found: {iff_path}")

    backup_path = _backup_file_once(iff_path) if make_backup else None
    iff = CyberfaceIff.from_file(iff_path)
    roles = _identify_jersey_textures(iff)
    if "jersey_diffuse" not in roles:
        raise ValueError(f"Could not identify jersey diffuse texture inside {iff_path.name}")

    base_jnorm = iff.extract_texture(roles["jersey_normal"]) if "jersey_normal" in roles else None
    generated = render_jersey_uv_textures(
        design=design,
        logo_img=logo_img,
        base_jersey_normal=base_jnorm,
        team_back_label=team_back_label,
    )

    iff.replace_texture(roles["jersey_diffuse"], generated["jersey_diffuse"])
    if "shorts_diffuse" in roles:
        iff.replace_texture(roles["shorts_diffuse"], generated["shorts_diffuse"])
    if "jersey_normal" in roles and "jersey_normal" in generated:
        iff.replace_texture(roles["jersey_normal"], generated["jersey_normal"])

    iff.save(iff_path)
    return {
        "iff_path": str(iff_path),
        "backup_path": backup_path,
        "size": iff_path.stat().st_size,
        "textures_patched": list(generated.keys()),
    }
