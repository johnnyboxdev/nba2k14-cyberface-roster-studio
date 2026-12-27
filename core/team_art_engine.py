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
import io
import math
import os
import shutil
import struct
import zipfile
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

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
# 2. PRO JERSEY UV TEXTURE GENERATOR & .IFF PATCHER (uhXXX / uaXXX / uxXXX)
# =============================================================================

JERSEY_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "shohoku",
        "name": "Shohoku Classic",
        "tag": "Anime / 90s Bulls",
        "desc": "Iconic Slam Dunk crimson red & crisp white home/away with triple-stripe collar & armholes and arched bold typography.",
        "home": {
            "base": "#f8fafc",
            "base2": "#e2e8f0",
            "accent": "#c8102e",
            "trim": "#c8102e",
            "trim2": "#111318",
            "text": "#c8102e",
            "outline1": "#111318",
            "outline2": "#ffffff",
            "pattern": "shohoku_classic",
            "collar_style": "triple_stripe",
            "shorts_style": "classic_stripe",
            "wordmark": "SHOHOKU",
            "wordmark_style": "arched",
            "wordmark_font": "athletic_block",
            "wordmark_size": 1.05,
            "wordmark_y": 0,
            "wordmark_outline": "double",
            "back_text": "",
            "show_back_text": False,
            "fabric_mesh": 7,
            "fresh_normal": True,
            "number": "10",
            "preview_name": "SAKURAGI",
        },
        "away": {
            "base": "#c8102e",
            "base2": "#9f0c24",
            "accent": "#111318",
            "trim": "#ffffff",
            "trim2": "#111318",
            "text": "#ffffff",
            "outline1": "#111318",
            "outline2": "#c8102e",
            "pattern": "shohoku_classic",
            "collar_style": "triple_stripe",
            "shorts_style": "classic_stripe",
            "wordmark": "SHOHOKU",
            "wordmark_style": "arched",
            "wordmark_font": "athletic_block",
            "wordmark_size": 1.05,
            "wordmark_y": 0,
            "wordmark_outline": "double",
            "back_text": "",
            "show_back_text": False,
            "fabric_mesh": 7,
            "fresh_normal": True,
            "number": "10",
            "preview_name": "SAKURAGI",
        },
    },
    {
        "id": "pba_sublimated",
        "name": "PBA Sublimated Pro",
        "tag": "Modern PBA",
        "desc": "Modern Philippine league sublimated fade with sharp geometric side blades, shoulder sponsor slots, and slanted wordmark.",
        "home": {
            "base": "#f8fafc",
            "base2": "#dbeafe",
            "accent": "#b91c1c",
            "trim": "#1d4ed8",
            "trim2": "#f59e0b",
            "text": "#1e3a8a",
            "outline1": "#f59e0b",
            "outline2": "#ffffff",
            "pattern": "pba_sublimated",
            "collar_style": "double_stripe",
            "shorts_style": "pba_geometric",
            "wordmark": "MANILA",
            "wordmark_style": "slanted",
            "wordmark_font": "condensed",
            "wordmark_size": 1.08,
            "wordmark_y": 2,
            "wordmark_outline": "double",
            "back_text": "PILIPINAS",
            "show_back_text": True,
            "fabric_mesh": 8,
            "fresh_normal": True,
            "number": "7",
            "preview_name": "RAMOS",
        },
        "away": {
            "base": "#1e3a8a",
            "base2": "#091538",
            "accent": "#dc2626",
            "trim": "#f59e0b",
            "trim2": "#ffffff",
            "text": "#ffffff",
            "outline1": "#f59e0b",
            "outline2": "#091538",
            "pattern": "pba_sublimated",
            "collar_style": "double_stripe",
            "shorts_style": "pba_geometric",
            "wordmark": "MANILA",
            "wordmark_style": "slanted",
            "wordmark_font": "condensed",
            "wordmark_size": 1.08,
            "wordmark_y": 2,
            "wordmark_outline": "double",
            "back_text": "PILIPINAS",
            "show_back_text": True,
            "fabric_mesh": 8,
            "fresh_normal": True,
            "number": "7",
            "preview_name": "RAMOS",
        },
    },
    {
        "id": "gilas",
        "name": "Gilas Pilipinas",
        "tag": "National Team",
        "desc": "Authentic Gilas Pilipinas White Home, Royal Blue Away & Red Alternate with vertical Philippine flag side panels running down the jersey & shorts, PHI waistband badge, and clean PILIPINAS chest script.",
        "home": {
            "base": "#f8fafc",
            "base2": "#edf2f7",
            "accent": "#0022b8",
            "trim": "#dc0a14",
            "trim2": "#fcd116",
            "text": "#0022b8",
            "outline1": "#0022b8",
            "outline2": "#ffffff",
            "pattern": "gilas_flag",
            "collar_style": "match_base",
            "shorts_style": "gilas_flag",
            "wordmark": "PILIPINAS",
            "wordmark_style": "straight",
            "wordmark_font": "bold_sans",
            "wordmark_size": 1.02,
            "wordmark_y": -10,
            "wordmark_outline": "none",
            "back_text": "",
            "show_back_text": False,
            "fabric_mesh": 6,
            "fresh_normal": True,
            "number": "24",
            "preview_name": "RAMOS",
        },
        "away": {
            "base": "#0022b8",
            "base2": "#00188c",
            "accent": "#0022b8",
            "trim": "#dc0a14",
            "trim2": "#fcd116",
            "text": "#ffd100",
            "outline1": "#00188c",
            "outline2": "#ffd100",
            "pattern": "gilas_flag",
            "collar_style": "match_base",
            "shorts_style": "gilas_flag",
            "wordmark": "PILIPINAS",
            "wordmark_style": "straight",
            "wordmark_font": "bold_sans",
            "wordmark_size": 1.02,
            "wordmark_y": -10,
            "wordmark_outline": "none",
            "back_text": "",
            "show_back_text": False,
            "fabric_mesh": 6,
            "fresh_normal": True,
            "number": "24",
            "preview_name": "RAMOS",
        },
        "alt": {
            "base": "#dc0a14",
            "base2": "#b00710",
            "accent": "#0022b8",
            "trim": "#dc0a14",
            "trim2": "#fcd116",
            "text": "#ffffff",
            "outline1": "#b00710",
            "outline2": "#ffffff",
            "pattern": "gilas_flag",
            "collar_style": "match_base",
            "shorts_style": "gilas_flag",
            "wordmark": "PILIPINAS",
            "wordmark_style": "straight",
            "wordmark_font": "bold_sans",
            "wordmark_size": 1.02,
            "wordmark_y": -10,
            "wordmark_outline": "none",
            "back_text": "",
            "show_back_text": False,
            "fabric_mesh": 6,
            "fresh_normal": True,
            "number": "24",
            "preview_name": "RAMOS",
        },
    },
    {
        "id": "retro_90s",
        "name": "Retro 90s Pinstripe",
        "tag": "90s Hardwood",
        "desc": "Classic 90s pinstripes with bold diamond-cut shorts inserts, wishbone collar, and drop-shadow block lettering.",
        "home": {
            "base": "#f8fafc",
            "base2": "#f1f5f9",
            "accent": "#111827",
            "trim": "#dc2626",
            "trim2": "#111827",
            "text": "#dc2626",
            "outline1": "#111827",
            "outline2": "#ffffff",
            "pattern": "pinstripes",
            "collar_style": "wishbone",
            "shorts_style": "diamond_cut",
            "wordmark": "KINGS",
            "wordmark_style": "arched",
            "wordmark_font": "classic_serif",
            "wordmark_size": 1.08,
            "wordmark_y": 0,
            "wordmark_outline": "shadow",
            "back_text": "",
            "show_back_text": False,
            "fabric_mesh": 8,
            "fresh_normal": True,
            "number": "23",
            "preview_name": "JORDAN",
        },
        "away": {
            "base": "#111318",
            "base2": "#1e222b",
            "accent": "#dc2626",
            "trim": "#dc2626",
            "trim2": "#ffffff",
            "text": "#ffffff",
            "outline1": "#dc2626",
            "outline2": "#111318",
            "pattern": "pinstripes",
            "collar_style": "wishbone",
            "shorts_style": "diamond_cut",
            "wordmark": "KINGS",
            "wordmark_style": "arched",
            "wordmark_font": "classic_serif",
            "wordmark_size": 1.08,
            "wordmark_y": 0,
            "wordmark_outline": "shadow",
            "back_text": "",
            "show_back_text": False,
            "fabric_mesh": 8,
            "fresh_normal": True,
            "number": "23",
            "preview_name": "JORDAN",
        },
    },
    {
        "id": "clean_modern",
        "name": "Clean Modern Pro",
        "tag": "Minimalist",
        "desc": "Sleek modern arena uniform with smooth vertical fade, minimalist solid trim, and crisp bold sans typography.",
        "home": {
            "base": "#f8fafc",
            "base2": "#e2e8f0",
            "accent": "#0f766e",
            "trim": "#0f766e",
            "trim2": "#14b8a6",
            "text": "#0f172a",
            "outline1": "#14b8a6",
            "outline2": "#ffffff",
            "pattern": "side_panels",
            "collar_style": "solid_trim",
            "shorts_style": "minimal_trim",
            "wordmark": "METRO",
            "wordmark_style": "straight",
            "wordmark_font": "bold_sans",
            "wordmark_size": 1.0,
            "wordmark_y": 0,
            "wordmark_outline": "single",
            "back_text": "",
            "show_back_text": False,
            "fabric_mesh": 6,
            "fresh_normal": True,
            "number": "1",
            "preview_name": "PLAYER",
        },
        "away": {
            "base": "#0f172a",
            "base2": "#134e4a",
            "accent": "#14b8a6",
            "trim": "#2dd4bf",
            "trim2": "#0f172a",
            "text": "#f8fafc",
            "outline1": "#0f766e",
            "outline2": "#0f172a",
            "pattern": "vertical_fade",
            "collar_style": "solid_trim",
            "shorts_style": "minimal_trim",
            "wordmark": "METRO",
            "wordmark_style": "straight",
            "wordmark_font": "bold_sans",
            "wordmark_size": 1.0,
            "wordmark_y": 0,
            "wordmark_outline": "single",
            "back_text": "",
            "show_back_text": False,
            "fabric_mesh": 6,
            "fresh_normal": True,
            "number": "1",
            "preview_name": "PLAYER",
        },
    },
]

# Default patch coordinates in NBA 2K14 1024x512 UV space (top or shorts)
DEFAULT_PATCH_ANCHORS: dict[str, dict[str, Any]] = {
    "chest_logo": {"target": "top", "cx": 176, "cy": 168, "max_w": 196, "max_h": 112},
    "left_shoulder": {"target": "top", "cx": 74, "cy": 112, "max_w": 64, "max_h": 64},
    "right_shoulder": {"target": "top", "cx": 278, "cy": 112, "max_w": 64, "max_h": 64},
    "lower_chest": {"target": "top", "cx": 176, "cy": 442, "max_w": 138, "max_h": 58},
    "back_neck": {"target": "top", "cx": 680, "cy": 54, "max_w": 56, "max_h": 44},
    "shorts_left": {"target": "shorts", "cx": 367, "cy": 324, "max_w": 84, "max_h": 84},
    "shorts_right": {"target": "shorts", "cx": 795, "cy": 324, "max_w": 84, "max_h": 84},
}


def _load_jersey_font(size: int, font_style: str = "athletic_block") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load an authentic athletic font matching the chosen jersey typography family."""
    families: dict[str, list[str]] = {
        "athletic_block": [
            r"C:\Windows\Fonts\impact.ttf",
            r"C:\Windows\Fonts\ariblk.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ],
        "condensed": [
            r"C:\Windows\Fonts\arialnb.ttf",
            r"C:\Windows\Fonts\impact.ttf",
            r"C:\Windows\Fonts\bahnschrift.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ],
        "classic_serif": [
            r"C:\Windows\Fonts\georgiab.ttf",
            r"C:\Windows\Fonts\timesbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        ],
        "bold_sans": [
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\calibrib.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        ],
    }
    candidates = families.get(font_style, families["athletic_block"]) + [
        r"C:\Windows\Fonts\arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for fp in candidates:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, max(8, int(size)))
            except Exception:
                continue
    return ImageFont.load_default()


def _make_gradient_bg(
    w: int,
    h: int,
    c1: tuple[int, int, int],
    c2: tuple[int, int, int],
    alpha: int = 164,
    vertical: bool = True,
) -> Image.Image:
    """Fast smooth 2-color sublimation gradient background using Pillow 1D ramp + resize."""
    if c1 == c2:
        return Image.new("RGBA", (w, h), (*c1, alpha))
    steps = 128
    if vertical:
        ramp = Image.new("RGBA", (1, steps))
        px = ramp.load()
        for i in range(steps):
            t = i / (steps - 1)
            px[0, i] = (
                int(round(c1[0] * (1 - t) + c2[0] * t)),
                int(round(c1[1] * (1 - t) + c2[1] * t)),
                int(round(c1[2] * (1 - t) + c2[2] * t)),
                alpha,
            )
    else:
        ramp = Image.new("RGBA", (steps, 1))
        px = ramp.load()
        for i in range(steps):
            t = i / (steps - 1)
            px[i, 0] = (
                int(round(c1[0] * (1 - t) + c2[0] * t)),
                int(round(c1[1] * (1 - t) + c2[1] * t)),
                int(round(c1[2] * (1 - t) + c2[2] * t)),
                alpha,
            )
    return ramp.resize((w, h), Image.Resampling.BILINEAR)


def _apply_pro_micromesh(img: Image.Image, strength: int = 7) -> Image.Image:
    """Fast, authentic basketball honeycomb micromesh pinhole fabric weave (preserves alpha!)."""
    s = max(0, min(20, int(strength)))
    if s <= 0:
        return img.copy()
    w, h = img.size
    # Build tiny 4x4 athletic pinhole mesh tile and multiply cleanly in C via ImageChops
    tile = Image.new("RGB", (4, 4), (255, 255, 255))
    tpx = tile.load()
    dark = max(180, 255 - s * 4)
    mid = max(210, 255 - s * 2)
    tpx[0, 0] = (dark, dark, dark)
    tpx[1, 0] = (mid, mid, mid)
    tpx[2, 2] = (dark, dark, dark)
    tpx[3, 2] = (mid, mid, mid)
    # Tile to full (w, h)
    mesh = Image.new("RGB", (w, h))
    # Doubling blit: 4x4 -> 64x64 -> full size in <2 ms
    blk = Image.new("RGB", (64, 64))
    for yy in range(0, 64, 4):
        for xx in range(0, 64, 4):
            blk.paste(tile, (xx, yy))
    for yy in range(0, h, 64):
        for xx in range(0, w, 64):
            mesh.paste(blk, (xx, yy))

    r, g, b, a = img.convert("RGBA").split()
    rgb = Image.merge("RGB", (r, g, b))
    woven = ImageChops.multiply(rgb, mesh)
    wr, wg, wb = woven.split()
    return Image.merge("RGBA", (wr, wg, wb, a))


def _blend_color(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, float(t)))
    return (
        int(round(c1[0] * (1.0 - t) + c2[0] * t)),
        int(round(c1[1] * (1.0 - t) + c2[1] * t)),
        int(round(c1[2] * (1.0 - t) + c2[2] * t)),
    )


def _draw_sunburst_rays(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    radius: int,
    n_rays: int,
    color: tuple[int, int, int, int],
    clip_box: tuple[int, int, int, int],
    start_deg: float = -165.0,
    end_deg: float = -15.0,
) -> None:
    """Draw sharp Gilas Pilipinas / PBA sunburst rays inside a clipped panel."""
    x0, y0, x1, y1 = clip_box
    span = end_deg - start_deg
    step = span / max(1, n_rays)
    for i in range(n_rays):
        a0 = math.radians(start_deg + i * step + step * 0.18)
        a1 = math.radians(start_deg + i * step + step * 0.62)
        p1 = (
            max(x0, min(x1, int(round(cx + math.cos(a0) * radius)))),
            max(y0, min(y1, int(round(cy + math.sin(a0) * radius)))),
        )
        p2 = (
            max(x0, min(x1, int(round(cx + math.cos(a1) * radius)))),
            max(y0, min(y1, int(round(cy + math.sin(a1) * radius)))),
        )
        draw.polygon([(cx, cy), p1, p2], fill=color)


def _draw_ph_flag_side_panel(
    draw: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    *,
    blue_rgb: tuple[int, int, int] = (0, 34, 184),
    red_rgb: tuple[int, int, int] = (220, 10, 20),
    gold_rgb: tuple[int, int, int] = (252, 209, 22),
    fabric_a: int = 164,
    trim_a: int = 192,
    flip_lr: bool = False,
) -> None:
    """
    Draw the iconic vertical Gilas Pilipinas Philippine flag side panel right under the armhole:
    - Split Royal Blue + Crimson Red vertical stripes running straight down to the hem
    - Crisp white equilateral triangle at the top under the armhole
    - Golden 8-ray Philippine sun + 3 corner stars inside the white triangle!
    """
    cx = (x0 + x1) // 2
    pw = x1 - x0
    tri_h = int(round(pw * 0.92))
    left_c = red_rgb if flip_lr else blue_rgb
    right_c = blue_rgb if flip_lr else red_rgb

    # Vertical split blue + red stripes from top to bottom hem
    draw.rectangle((x0, y0, cx, y1), fill=(*left_c, fabric_a))
    draw.rectangle((cx, y0, x1, y1), fill=(*right_c, fabric_a))

    # Crisp white top triangle under the armhole
    tri_pts = [(x0, y0), (x1, y0), (cx, y0 + tri_h)]
    draw.polygon(tri_pts, fill=(252, 253, 255, trim_a))

    # Golden 8-ray Philippine sun centered in the white triangle
    sun_cx = cx
    sun_cy = y0 + int(round(tri_h * 0.36))
    sun_r = max(5, int(round(pw * 0.11)))
    ray_outer = max(10, int(round(pw * 0.25)))
    for i in range(8):
        ang = math.radians(i * 45.0)
        perp = ang + math.pi / 2.0
        rw = max(1.5, pw * 0.032)
        p_tip = (sun_cx + math.cos(ang) * ray_outer, sun_cy + math.sin(ang) * ray_outer)
        p_l = (sun_cx + math.cos(perp) * rw, sun_cy + math.sin(perp) * rw)
        p_r = (sun_cx - math.cos(perp) * rw, sun_cy - math.sin(perp) * rw)
        draw.polygon([p_tip, p_l, p_r], fill=(*gold_rgb, trim_a))
    draw.ellipse((sun_cx - sun_r, sun_cy - sun_r, sun_cx + sun_r, sun_cy + sun_r), fill=(*gold_rgb, trim_a))

    # Three tiny golden 5-point stars at the three triangle corners
    star_r = max(2.5, pw * 0.055)
    star_pos = [
        (x0 + pw * 0.17, y0 + tri_h * 0.14),
        (x1 - pw * 0.17, y0 + tri_h * 0.14),
        (cx, y0 + tri_h * 0.77),
    ]
    for sx, sy in star_pos:
        pts = []
        for k in range(10):
            a = math.radians(-90 + k * 36)
            rr = star_r if (k % 2 == 0) else (star_r * 0.44)
            pts.append((sx + math.cos(a) * rr, sy + math.sin(a) * rr))
        draw.polygon(pts, fill=(*gold_rgb, trim_a))


def _draw_collar_and_armholes(
    jd: ImageDraw.ImageDraw,
    collar_style: str,
    trim1: tuple[int, int, int],
    trim2: tuple[int, int, int],
    accent: tuple[int, int, int],
    trim_a: int = 192,
    base_rgb: tuple[int, int, int] = (248, 250, 252),
) -> None:
    """Draw collar & armhole ribbing along NBA 2K14's verified uh070/ua070 top strip (y=0..26)."""
    # Regions: front/back collar (x=46..296 & 580..780), left/right armholes (x=330..528 & 820..1024)
    bands = [(46, 296, 24), (330, 528, 22), (820, 1024, 22)]
    for x0, x1, h_band in bands:
        if collar_style == "match_base":
            # Clean self-colored Gilas / modern Nike knit collar matching jersey body
            rib = _blend_color(base_rgb, (0, 0, 0), 0.04)
            jd.rectangle((x0, 0, x1, h_band - 2), fill=(*rib, trim_a))
        elif collar_style == "triple_stripe":
            # Authentic Shohoku / 90s Bulls 3-band knit rib: trim1 | trim2 | trim1
            b1 = max(4, h_band // 3)
            b2 = max(4, (h_band * 2) // 3)
            jd.rectangle((x0, 0, x1, b1), fill=(*trim1, trim_a))
            jd.rectangle((x0, b1, x1, b2), fill=(*trim2, trim_a))
            jd.rectangle((x0, b2, x1, h_band), fill=(*trim1, trim_a))
        elif collar_style == "double_stripe":
            mid = h_band // 2
            jd.rectangle((x0, 0, x1, mid), fill=(*trim1, trim_a))
            jd.rectangle((x0, mid, x1, h_band), fill=(*trim2, trim_a))
        elif collar_style == "wishbone":
            jd.rectangle((x0, 0, x1, h_band - 5), fill=(*trim1, trim_a))
            jd.rectangle((x0, h_band - 5, x1, h_band), fill=(*trim2, trim_a))
        else:
            # Clean modern solid knit collar
            jd.rectangle((x0, 0, x1, h_band - 2), fill=(*trim1, trim_a))

    if collar_style == "wishbone":
        # Classic V / wishbone insert just below front neck center (x=176, y=24..58)
        jd.polygon([(148, 24), (204, 24), (176, 62)], fill=(*trim1, trim_a))
        jd.polygon([(156, 24), (196, 24), (176, 52)], fill=(*trim2, trim_a))


def _draw_styled_wordmark(
    canvas: Image.Image,
    text: str,
    cx: int,
    cy: int,
    max_width: int,
    font_size: int,
    font_style: str,
    curve_style: str,
    fill_rgb: tuple[int, int, int],
    outline1_rgb: tuple[int, int, int],
    outline2_rgb: tuple[int, int, int],
    outline_mode: str = "double",
    patch_alpha: int = 218,
) -> None:
    """
    Render pro athletic jersey typography (arched / straight / slanted / wave) with
    single outline, double tackle-twill outline, or drop shadow onto canvas cleanly.
    """
    txt = (text or "").strip().upper()
    if not txt:
        return

    # Auto-fit font size so long city names never spill onto armholes
    f_sz = max(16, int(round(font_size)))
    font = _load_jersey_font(f_sz, font_style)
    tmp_draw = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    bbox = tmp_draw.textbbox((0, 0), txt, font=font, stroke_width=4)
    tw = max(1, bbox[2] - bbox[0])
    if tw > max_width:
        f_sz = max(14, int(round(f_sz * (max_width / tw))))
        font = _load_jersey_font(f_sz, font_style)

    # Render each glyph onto a high-res transparent buffer for crisp arched/slanted placement
    glyph_imgs: list[tuple[Image.Image, int]] = []
    total_adv = 0
    pad = 14
    for ch in txt:
        if ch == " ":
            adv = max(8, f_sz // 3)
            glyph_imgs.append((Image.new("RGBA", (adv, f_sz + pad * 2), (0, 0, 0, 0)), adv))
            total_adv += adv
            continue
        gb = tmp_draw.textbbox((0, 0), ch, font=font, stroke_width=5)
        gw = max(6, gb[2] - gb[0])
        gh = max(10, gb[3] - gb[1])
        cell_w = gw + pad * 2
        cell_h = gh + pad * 2
        cell = Image.new("RGBA", (cell_w, cell_h), (0, 0, 0, 0))
        cd = ImageDraw.Draw(cell)
        tx, ty = pad - gb[0], pad - gb[1]

        if outline_mode == "shadow":
            cd.text((tx + 4, ty + 4), ch, font=font, fill=(*outline1_rgb, 245))
            cd.text((tx, ty), ch, font=font, fill=(*fill_rgb, 255), stroke_width=2, stroke_fill=(*outline1_rgb, 255))
        elif outline_mode == "double":
            cd.text((tx, ty), ch, font=font, fill=(*outline2_rgb, 255), stroke_width=5, stroke_fill=(*outline2_rgb, 255))
            cd.text((tx, ty), ch, font=font, fill=(*outline1_rgb, 255), stroke_width=3, stroke_fill=(*outline1_rgb, 255))
            cd.text((tx, ty), ch, font=font, fill=(*fill_rgb, 255))
        elif outline_mode == "single":
            cd.text((tx, ty), ch, font=font, fill=(*fill_rgb, 255), stroke_width=3, stroke_fill=(*outline1_rgb, 255))
        else:
            cd.text((tx, ty), ch, font=font, fill=(*fill_rgb, 255))

        if curve_style == "slanted":
            # Athletic forward italic shear
            cell = cell.transform(
                (cell_w + 14, cell_h),
                Image.Transform.AFFINE,
                (1.0, 0.22, -6.0, 0.0, 1.0, 0.0),
                resample=Image.Resampling.BICUBIC,
            )
        adv = gw + max(1, f_sz // 24)
        glyph_imgs.append((cell, adv))
        total_adv += adv

    # Composite glyphs onto a clean strip layer, then paste with NBA 2K14 twill specular alpha
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    cur_x = cx - total_adv / 2.0
    half_span = max(1.0, total_adv / 2.0)

    for g_img, adv in glyph_imgs:
        gx_center = cur_x + adv / 2.0
        norm = (gx_center - cx) / half_span  # -1..+1
        dy = 0.0
        angle = 0.0
        if curve_style == "arched":
            # Classic Shohoku / Bulls / Gilas upward chest arch
            arch_lift = min(28.0, total_adv * 0.12)
            dy = (norm * norm) * arch_lift - arch_lift * 0.45
            angle = -norm * 14.0
        elif curve_style == "wave":
            dy = math.sin(norm * math.pi) * 10.0
            angle = -math.cos(norm * math.pi) * 8.0
        elif curve_style == "slanted":
            dy = -norm * 7.0

        placed = g_img.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True) if abs(angle) > 0.4 else g_img
        px0 = int(round(gx_center - placed.width / 2.0))
        py0 = int(round(cy + dy - placed.height / 2.0))
        layer.alpha_composite(placed, (px0, py0))
        cur_x += adv

    # Composite RGB cleanly onto canvas and apply crisp twill specular alpha where opaque
    l_alpha = layer.split()[3]
    canvas.paste(layer, (0, 0), l_alpha)
    bbox_l = l_alpha.getbbox()
    if bbox_l:
        cpx = canvas.load()
        apx = l_alpha.load()
        for yy in range(max(0, bbox_l[1]), min(canvas.height, bbox_l[3])):
            for xx in range(max(0, bbox_l[0]), min(canvas.width, bbox_l[2])):
                if apx[xx, yy] > 95:
                    cr, cg, cb, _ = cpx[xx, yy]
                    cpx[xx, yy] = (cr, cg, cb, patch_alpha)


def _paste_logo_centered(
    canvas: Image.Image,
    logo: Image.Image,
    cx: int,
    cy: int,
    max_w: int,
    max_h: int,
    target_alpha: int = 218,
) -> None:
    src = logo.convert("RGBA")
    bbox = src.getbbox()
    if bbox:
        src = src.crop(bbox)
    scale = min(max_w / max(1, src.width), max_h / max(1, src.height))
    nw = max(4, int(round(src.width * scale)))
    nh = max(4, int(round(src.height * scale)))
    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)

    a = resized.split()[3]
    x0, y0 = cx - nw // 2, cy - nh // 2
    canvas.paste(resized, (x0, y0), a)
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


def _generate_stitched_normal_map(
    base_normal: Image.Image | None,
    width: int,
    height: int,
    *,
    is_shorts: bool = False,
    mesh_strength: int = 7,
) -> Image.Image | None:
    """
    Clean old embossed team stamps from a base NBA 2K14 jersey/shorts normal map while
    preserving natural 3D cloth folds and adding subtle basketball micromesh + seam bump!
    Output is exact NBA 2K14 DXT5nm format: (R=0, G=128-dh/dx, B=0, A=128+dh/dy).
    """
    if base_normal is None:
        return None
    norm = base_normal.convert("RGBA").resize((width, height), Image.Resampling.BILINEAR)
    smooth_norm = norm.filter(ImageFilter.GaussianBlur(radius=6))
    stamp_mask = Image.new("L", (width, height), 0)
    md = ImageDraw.Draw(stamp_mask)
    if is_shorts:
        # Smooth old shorts side-leg logo stamps while preserving natural hip/hem cloth wrinkles
        md.rectangle((315, 210, 420, 430), fill=220)
        md.rectangle((742, 210, 848, 430), fill=220)
    else:
        # Smooth old front chest sponsor/wordmark + lower-back text stamps
        md.rectangle((10, 75, 345, 435), fill=220)
        md.rectangle((540, 395, 825, 498), fill=225)
    stamp_mask = stamp_mask.filter(ImageFilter.GaussianBlur(radius=10))
    cleaned = Image.composite(smooth_norm, norm, stamp_mask)

    if mesh_strength <= 0:
        return cleaned

    # Add subtle high-frequency micromesh fabric bump onto G (Nx) and A (Ny)
    _, g_ch, _, a_ch = cleaned.split()
    amp = max(2, min(14, int(round(mesh_strength * 1.1))))
    # Build tiny 4x4 tangent bump tile centered at 128
    g_tile = Image.new("L", (4, 4), 128)
    a_tile = Image.new("L", (4, 4), 128)
    gt, at = g_tile.load(), a_tile.load()
    gt[0, 0] = 128 - amp
    gt[1, 0] = 128 + amp
    gt[2, 2] = 128 - amp
    gt[3, 2] = 128 + amp
    at[0, 0] = 128 - amp
    at[0, 1] = 128 + amp
    at[2, 2] = 128 - amp
    at[2, 3] = 128 + amp

    def _tile_l(t4: Image.Image) -> Image.Image:
        b64 = Image.new("L", (64, 64))
        for yy in range(0, 64, 4):
            for xx in range(0, 64, 4):
                b64.paste(t4, (xx, yy))
        full = Image.new("L", (width, height))
        for yy in range(0, height, 64):
            for xx in range(0, width, 64):
                full.paste(b64, (xx, yy))
        return full

    # Blend subtle mesh delta around neutral 128 using ImageChops.blend (zero Python pixel loop)
    g_out = ImageChops.blend(g_ch, _tile_l(g_tile), 0.14)
    a_out = ImageChops.blend(a_ch, _tile_l(a_tile), 0.14)
    zero = Image.new("L", (width, height), 0)
    return Image.merge("RGBA", (zero, g_out, zero, a_out))


def render_jersey_uv_textures(
    design: dict[str, Any],
    logo_img: Image.Image | None = None,
    base_jersey_normal: Image.Image | None = None,
    base_shorts_normal: Image.Image | None = None,
    team_back_label: str = "",
    patch_images: dict[str, Image.Image] | None = None,
    custom_top_img: Image.Image | None = None,
    custom_shorts_img: Image.Image | None = None,
) -> dict[str, Image.Image]:
    """
    Generate exact 1024x512 NBA 2K14 Jersey Top Diffuse, Shorts Diffuse, and Cleaned/Stitched
    Normal Maps verified against retail uh070.iff / ua070.iff UV layout.
    """
    W, H = 1024, 512
    base_rgb = _hex_to_rgb(design.get("base", "#f8fafc"), (248, 250, 252))
    base2_rgb = _hex_to_rgb(design.get("base2") or design.get("base", "#f8fafc"), base_rgb)
    accent_rgb = _hex_to_rgb(design.get("accent", "#1c3e56"), (28, 62, 86))
    trim_rgb = _hex_to_rgb(design.get("trim", "#fcb654"), (252, 182, 84))
    trim2_rgb = _hex_to_rgb(design.get("trim2") or design.get("accent", "#111318"), accent_rgb)
    text_rgb = _hex_to_rgb(design.get("text", "#1c3e56"), (28, 62, 86))
    outline1_rgb = _hex_to_rgb(design.get("outline1") or design.get("trim", "#111318"), trim_rgb)
    outline2_rgb = _hex_to_rgb(design.get("outline2") or design.get("base", "#ffffff"), base_rgb)

    pattern = str(design.get("pattern", "side_panels"))
    collar_style = str(design.get("collar_style", "triple_stripe" if pattern == "shohoku_classic" else "double_stripe"))
    shorts_style = str(design.get("shorts_style", "classic_stripe"))
    wordmark = str(design.get("wordmark", "")).strip().upper()[:18]
    wordmark_style = str(design.get("wordmark_style", "arched"))
    wordmark_font = str(design.get("wordmark_font", "athletic_block"))
    wordmark_size = max(0.55, min(1.65, float(design.get("wordmark_size", 1.0))))
    wordmark_y = max(-60, min(70, int(round(float(design.get("wordmark_y", 0))))))
    wordmark_outline = str(design.get("wordmark_outline", "double"))
    show_back_text = bool(design.get("show_back_text", True))
    back_text_raw = str(design.get("back_text", "")).strip()
    fabric_mesh = max(0, min(18, int(round(float(design.get("fabric_mesh", 7))))))
    fresh_normal = bool(design.get("fresh_normal", True))
    logo_place = str(design.get("logoPlace", "chest_center"))
    patches_cfg = design.get("patches") if isinstance(design.get("patches"), dict) else {}
    p_imgs = patch_images or {}

    FABRIC_A = 164
    TRIM_A = 192
    PATCH_A = 218

    # =========================================================================
    # 1. JERSEY TOP DIFFUSE (1024x512)
    # =========================================================================
    if custom_top_img is not None:
        # Direct Photoshop / Canva 1024x512 PNG upload!
        raw_top = custom_top_img.convert("RGBA").resize((W, H), Image.Resampling.LANCZOS)
        r, g, b, _ = raw_top.split()
        j_img = Image.merge("RGBA", (r, g, b, Image.new("L", (W, H), FABRIC_A)))
    else:
        use_grad = pattern in ("vertical_fade", "pba_sublimated", "gilas_rays")
        j_img = _make_gradient_bg(W, H, base_rgb, base2_rgb if use_grad else base_rgb, alpha=FABRIC_A, vertical=True)
        jd = ImageDraw.Draw(j_img)

        if pattern == "shohoku_classic":
            # Authentic Slam Dunk Shohoku / 90s Bulls: crisp body + subtle vertical side seam piping
            for sx in (364, 914):
                jd.rectangle((sx + 26, 278, sx + 56, H), fill=(*trim_rgb, TRIM_A))
                jd.rectangle((sx + 34, 278, sx + 48, H), fill=(*trim2_rgb, TRIM_A))
        elif pattern == "pba_sublimated":
            # Bold PBA-style geometric diagonal blades on sides + angular shoulder yokes
            yoke_c = _blend_color(base_rgb, accent_rgb, 0.28)
            jd.polygon([(0, 24), (125, 24), (62, 148), (0, 118)], fill=(*yoke_c, FABRIC_A))
            jd.polygon([(355, 24), (230, 24), (293, 148), (355, 118)], fill=(*yoke_c, FABRIC_A))
            jd.polygon([(455, 24), (585, 24), (515, 142), (455, 108)], fill=(*yoke_c, FABRIC_A))
            jd.polygon([(905, 24), (775, 24), (845, 142), (905, 108)], fill=(*yoke_c, FABRIC_A))
            # Sharp diagonal geometric blades on side gussets + front/back lower flank
            for sx in (356, 906):
                jd.polygon([(sx, 272), (sx + 94, 272), (sx + 94, H), (sx, H)], fill=(*accent_rgb, FABRIC_A))
                jd.polygon([(sx, 272), (sx + 40, 272), (sx + 94, 415), (sx + 94, 462), (sx, 315)], fill=(*trim_rgb, TRIM_A))
                jd.polygon([(sx, 365), (sx + 94, 495), (sx + 94, H), (sx, 415)], fill=(*trim2_rgb, TRIM_A))
            # Subtle diagonal chest speed accent lines (keeps number zone clean!)
            jd.polygon([(0, 395), (96, 458), (96, 488), (0, 425)], fill=(*accent_rgb, FABRIC_A))
            jd.polygon([(355, 395), (259, 458), (259, 488), (355, 425)], fill=(*accent_rgb, FABRIC_A))
        elif pattern == "gilas_flag":
            # Authentic Gilas Pilipinas: clean solid torso + vertical Philippine Flag side panels under armholes!
            _draw_ph_flag_side_panel(
                jd, 358, 272, 452, H,
                blue_rgb=accent_rgb, red_rgb=trim_rgb, gold_rgb=trim2_rgb,
                fabric_a=FABRIC_A, trim_a=TRIM_A, flip_lr=False,
            )
            _draw_ph_flag_side_panel(
                jd, 908, 272, 1002, H,
                blue_rgb=accent_rgb, red_rgb=trim_rgb, gold_rgb=trim2_rgb,
                fabric_a=FABRIC_A, trim_a=TRIM_A, flip_lr=True,
            )
        elif pattern == "gilas_rays":
            # Rising 8-ray Philippine sunburst across lower chest & lower back + speed side stripes
            ray_c = _blend_color(base_rgb, trim2_rgb, 0.24)
            _draw_sunburst_rays(jd, 176, 520, 430, 8, (*ray_c, FABRIC_A), (0, 75, 355, H), -162, -18)
            _draw_sunburst_rays(jd, 680, 520, 440, 8, (*ray_c, FABRIC_A), (455, 75, 905, H), -162, -18)
            # Bold tri-color Philippine side panels (accent + trim + gold trim2)
            for sx in (360, 910):
                jd.rectangle((sx, 275, sx + 88, H), fill=(*accent_rgb, FABRIC_A))
                jd.rectangle((sx, 275, sx + 14, H), fill=(*trim_rgb, TRIM_A))
                jd.rectangle((sx + 14, 275, sx + 22, H), fill=(*trim2_rgb, TRIM_A))
                jd.rectangle((sx + 66, 275, sx + 74, H), fill=(*trim2_rgb, TRIM_A))
                jd.rectangle((sx + 74, 275, sx + 88, H), fill=(*trim_rgb, TRIM_A))
        elif pattern == "diagonal_sash":
            # Classic diagonal sash across front chest & back
            jd.polygon([(0, 42), (92, 42), (355, 345), (355, 435), (275, 435), (0, 125)], fill=(*accent_rgb, FABRIC_A))
            jd.line([(92, 42), (355, 345)], fill=(*trim_rgb, TRIM_A), width=7)
            jd.line([(0, 125), (275, 435)], fill=(*trim_rgb, TRIM_A), width=7)
            jd.polygon([(455, 345), (718, 42), (810, 42), (905, 130), (545, 435), (455, 435)], fill=(*accent_rgb, FABRIC_A))
        elif pattern == "pinstripes":
            for x in range(8, W, 18):
                jd.rectangle((x, 24, x + 2, H), fill=(*accent_rgb, FABRIC_A))
        elif pattern == "chest_band":
            jd.rectangle((0, 124, 355, 226), fill=(*accent_rgb, FABRIC_A))
            jd.rectangle((0, 116, 355, 124), fill=(*trim_rgb, TRIM_A))
            jd.rectangle((0, 226, 355, 234), fill=(*trim_rgb, TRIM_A))
            jd.rectangle((455, 124, 905, 212), fill=(*accent_rgb, FABRIC_A))
            jd.rectangle((455, 116, 905, 124), fill=(*trim_rgb, TRIM_A))
            jd.rectangle((455, 212, 905, 220), fill=(*trim_rgb, TRIM_A))
        elif pattern == "chevron":
            poly = [(0, 114), (176, 212), (355, 114), (355, 166), (176, 264), (0, 166)]
            jd.polygon(poly, fill=(*accent_rgb, FABRIC_A))
            jd.line([(0, 114), (176, 212), (355, 114)], fill=(*trim_rgb, TRIM_A), width=6)
            jd.line([(0, 166), (176, 264), (355, 166)], fill=(*trim_rgb, TRIM_A), width=6)
        elif pattern == "diamond_retro":
            # Classic 90s geometric diamond side panels
            for sx in (358, 908):
                cx_s = sx + 45
                jd.polygon([(cx_s, 275), (sx + 90, 392), (cx_s, H), (sx, 392)], fill=(*accent_rgb, FABRIC_A))
                jd.polygon([(cx_s, 295), (sx + 78, 392), (cx_s, H - 18), (sx + 12, 392)], outline=(*trim_rgb, TRIM_A), width=5)

        if pattern in ("side_panels", "chevron", "vertical_fade"):
            for sx in (362, 912):
                jd.rectangle((sx, 282, sx + 84, H), fill=(*accent_rgb, FABRIC_A))
                jd.rectangle((sx, 282, sx + 7, H), fill=(*trim_rgb, TRIM_A))
                jd.rectangle((sx + 77, 282, sx + 84, H), fill=(*trim_rgb, TRIM_A))

        # Collar & Armhole Ribbing
        _draw_collar_and_armholes(jd, collar_style, trim_rgb, trim2_rgb, accent_rgb, trim_a=TRIM_A, base_rgb=base_rgb)

        # Realistic micromesh fabric grain
        j_img = _apply_pro_micromesh(j_img, strength=fabric_mesh)

        # Styled Chest Wordmark (sits cleanly above dynamic NBA 2K14 jersey number y=245..390)
        if wordmark:
            base_fsize = 46 if len(wordmark) <= 8 else (38 if len(wordmark) <= 12 else 30)
            _draw_styled_wordmark(
                j_img,
                text=wordmark,
                cx=176,
                cy=166 + wordmark_y,
                max_width=264,
                font_size=int(round(base_fsize * wordmark_size)),
                font_style=wordmark_font,
                curve_style=wordmark_style,
                fill_rgb=text_rgb,
                outline1_rgb=outline1_rgb,
                outline2_rgb=outline2_rgb,
                outline_mode=wordmark_outline,
                patch_alpha=PATCH_A,
            )

        # Optional Lower-Back Team / Sponsor Text (exact uh070.iff position x=680, y=448)
        if show_back_text:
            back_txt = (back_text_raw or team_back_label).strip().upper()[:18]
            if back_txt:
                _draw_styled_wordmark(
                    j_img,
                    text=back_txt,
                    cx=680,
                    cy=448,
                    max_width=260,
                    font_size=28 if len(back_txt) <= 12 else 22,
                    font_style=wordmark_font,
                    curve_style="straight",
                    fill_rgb=text_rgb,
                    outline1_rgb=outline1_rgb,
                    outline2_rgb=outline2_rgb,
                    outline_mode="single" if wordmark_outline != "none" else "none",
                    patch_alpha=PATCH_A,
                )

    # =========================================================================
    # 2. SHORTS DIFFUSE (1024x512)
    # =========================================================================
    if custom_shorts_img is not None:
        raw_sh = custom_shorts_img.convert("RGBA").resize((W, H), Image.Resampling.LANCZOS)
        r, g, b, _ = raw_sh.split()
        s_img = Image.merge("RGBA", (r, g, b, Image.new("L", (W, H), FABRIC_A)))
    else:
        use_sgrad = pattern in ("vertical_fade", "pba_sublimated", "gilas_rays") or shorts_style == "pba_geometric"
        s_img = _make_gradient_bg(W, H, base_rgb, base2_rgb if use_sgrad else base_rgb, alpha=FABRIC_A, vertical=True)
        sd = ImageDraw.Draw(s_img)

        if pattern == "pinstripes":
            for x in range(8, W, 18):
                sd.rectangle((x, 32, x + 2, 480), fill=(*accent_rgb, FABRIC_A))

        # Waistband (y=0..34) & Bottom Hem Trim (y=478..512)
        if shorts_style == "gilas_flag" or collar_style == "match_base":
            # Clean self-colored Gilas waistband & hem with subtle stitch seam
            wb = _blend_color(base_rgb, (0, 0, 0), 0.04)
            sd.rectangle((0, 0, W, 32), fill=(*wb, TRIM_A))
            sd.rectangle((0, 32, W, 34), fill=(*_blend_color(base_rgb, (0, 0, 0), 0.14), TRIM_A))
        elif collar_style == "triple_stripe":
            sd.rectangle((0, 0, W, 11), fill=(*trim_rgb, TRIM_A))
            sd.rectangle((0, 11, W, 22), fill=(*trim2_rgb, TRIM_A))
            sd.rectangle((0, 22, W, 34), fill=(*trim_rgb, TRIM_A))
            sd.rectangle((0, 478, W, 489), fill=(*trim_rgb, TRIM_A))
            sd.rectangle((0, 489, W, 500), fill=(*trim2_rgb, TRIM_A))
            sd.rectangle((0, 500, W, H), fill=(*trim_rgb, TRIM_A))
        else:
            sd.rectangle((0, 0, W, 24), fill=(*accent_rgb, TRIM_A))
            sd.rectangle((0, 24, W, 34), fill=(*trim_rgb, TRIM_A))
            sd.rectangle((0, 484, W, H), fill=(*trim_rgb, TRIM_A))
            sd.rectangle((0, 476, W, 484), fill=(*accent_rgb, TRIM_A))

        # Side leg inserts (x=326..408 & x=754..836)
        if shorts_style == "gilas_flag":
            # Authentic Gilas split Royal Blue + Crimson Red vertical stripes running seamlessly to the hem!
            for idx_s, sx in enumerate((326, 754)):
                mid_s = sx + 41
                lc = trim_rgb if idx_s == 1 else accent_rgb
                rc = accent_rgb if idx_s == 1 else trim_rgb
                sd.rectangle((sx, 34, mid_s, H), fill=(*lc, FABRIC_A))
                sd.rectangle((mid_s, 34, sx + 82, H), fill=(*rc, FABRIC_A))
            # Crisp "PHI" front-center waistband mark (matches uh070.iff front waist center x=580)
            phi_font = _load_jersey_font(20, "bold_sans")
            sd.text((580, 17), "PHI", font=phi_font, fill=(*text_rgb, PATCH_A), anchor="mm")
        elif shorts_style == "diamond_cut":
            # Authentic 90s Bulls / Shohoku angled diamond side panel
            for sx in (324, 752):
                cx_s = sx + 43
                sd.polygon([(cx_s, 46), (sx + 86, 255), (cx_s, 466), (sx, 255)], fill=(*accent_rgb, FABRIC_A))
                sd.polygon([(cx_s, 62), (sx + 74, 255), (cx_s, 450), (sx + 12, 255)], outline=(*trim_rgb, TRIM_A), width=6)
                sd.polygon([(cx_s, 72), (sx + 66, 255), (cx_s, 440), (sx + 20, 255)], outline=(*trim2_rgb, TRIM_A), width=3)
        elif shorts_style == "pba_geometric":
            for sx in (324, 752):
                sd.rectangle((sx, 34, sx + 86, 476), fill=(*accent_rgb, FABRIC_A))
                sd.polygon([(sx, 60), (sx + 86, 175), (sx + 86, 225), (sx, 110)], fill=(*trim_rgb, TRIM_A))
                sd.polygon([(sx, 270), (sx + 86, 385), (sx + 86, 435), (sx, 320)], fill=(*trim2_rgb, TRIM_A))
        elif shorts_style == "gilas_rays":
            ray_c = _blend_color(base_rgb, trim2_rgb, 0.22)
            for sx in (326, 754):
                _draw_sunburst_rays(sd, sx + 41, 478, 360, 6, (*ray_c, FABRIC_A), (sx - 35, 36, sx + 115, 476), -145, -35)
                sd.rectangle((sx, 34, sx + 14, 476), fill=(*trim_rgb, TRIM_A))
                sd.rectangle((sx + 14, 34, sx + 22, 476), fill=(*trim2_rgb, TRIM_A))
                sd.rectangle((sx + 60, 34, sx + 68, 476), fill=(*trim2_rgb, TRIM_A))
                sd.rectangle((sx + 68, 34, sx + 82, 476), fill=(*trim_rgb, TRIM_A))
        elif shorts_style == "classic_stripe":
            for sx in (328, 756):
                sd.rectangle((sx, 34, sx + 78, 476), fill=(*accent_rgb, FABRIC_A))
                sd.rectangle((sx, 34, sx + 9, 476), fill=(*trim_rgb, TRIM_A))
                sd.rectangle((sx + 69, 34, sx + 78, 476), fill=(*trim_rgb, TRIM_A))
                if collar_style == "triple_stripe":
                    sd.rectangle((sx + 26, 34, sx + 52, 476), fill=(*trim2_rgb, TRIM_A))
        # minimal_trim leaves legs clean with waistband & bottom hem stripes only

        s_img = _apply_pro_micromesh(s_img, strength=fabric_mesh)

    # =========================================================================
    # 3. DRAGGABLE LOGOS & SPONSOR PATCHES (Top & Shorts)
    # =========================================================================
    has_explicit_patches = bool(patches_cfg)
    if has_explicit_patches:
        for slot_key, anchor in DEFAULT_PATCH_ANCHORS.items():
            cfg = patches_cfg.get(slot_key)
            if not isinstance(cfg, dict) or not cfg.get("visible", False):
                continue
            src_mode = str(cfg.get("source", "team"))
            img_to_paste: Image.Image | None = None
            if src_mode == "custom" and slot_key in p_imgs:
                img_to_paste = p_imgs[slot_key]
            elif src_mode == "team":
                img_to_paste = logo_img
            elif slot_key in p_imgs:
                img_to_paste = p_imgs[slot_key]
            if img_to_paste is None:
                continue
            sc = max(0.3, min(2.4, float(cfg.get("scale", 1.0))))
            dx = int(round(float(cfg.get("dx", 0))))
            dy = int(round(float(cfg.get("dy", 0))))
            cx = int(anchor["cx"]) + dx
            cy = int(anchor["cy"]) + dy
            mw = max(12, int(round(anchor["max_w"] * sc)))
            mh = max(12, int(round(anchor["max_h"] * sc)))
            target_canvas = j_img if anchor["target"] == "top" else s_img
            _paste_logo_centered(target_canvas, img_to_paste, cx, cy, mw, mh, target_alpha=PATCH_A)
    elif logo_img is not None and logo_place != "none":
        # Backwards compatibility for legacy logoPlace presets
        if logo_place in ("chest_center", "left_chest"):
            _paste_logo_centered(j_img, logo_img, 72, 114, 64, 64, target_alpha=PATCH_A)
            _paste_logo_centered(j_img, logo_img, 680, 54, 48, 48, target_alpha=PATCH_A)
        _paste_logo_centered(s_img, logo_img, 367, 324, 78, 78, target_alpha=PATCH_A)
        _paste_logo_centered(s_img, logo_img, 795, 324, 78, 78, target_alpha=PATCH_A)

    # =========================================================================
    # 4. CLEANED + MICROMESH NORMAL MAPS (Top & Shorts)
    # =========================================================================
    out: dict[str, Image.Image] = {
        "jersey_diffuse": j_img,
        "shorts_diffuse": s_img,
    }
    if fresh_normal:
        j_norm = _generate_stitched_normal_map(base_jersey_normal, W, H, is_shorts=False, mesh_strength=fabric_mesh)
        if j_norm is not None:
            out["jersey_normal"] = j_norm
        s_norm = _generate_stitched_normal_map(base_shorts_normal, W, H, is_shorts=True, mesh_strength=fabric_mesh)
        if s_norm is not None:
            out["shorts_normal"] = s_norm
    return out


def generate_jersey_uv_template_zip() -> bytes:
    """Build a downloadable .ZIP with labeled 1024x512 Jersey Top + Shorts UV templates for Photoshop/Canva."""
    W, H = 1024, 512
    font_lg = _load_jersey_font(22, "bold_sans")
    font_sm = _load_jersey_font(14, "bold_sans")

    def _draw_box(d: ImageDraw.ImageDraw, box: tuple[int, int, int, int], color: tuple[int, int, int], title: str, sub: str = ""):
        x0, y0, x1, y1 = box
        d.rectangle(box, fill=(*color, 48), outline=(*color, 235), width=3)
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        d.text((cx, cy - (10 if sub else 0)), title, font=font_lg if (x1 - x0) > 150 else font_sm, fill=(255, 255, 255, 255), anchor="mm")
        if sub:
            d.text((cx, cy + 14), sub, font=font_sm, fill=(226, 232, 240, 235), anchor="mm")

    # Top UV guide
    top = Image.new("RGBA", (W, H), (15, 23, 42, 255))
    td = ImageDraw.Draw(top)
    _draw_box(td, (0, 26, 355, H), (59, 130, 246), "FRONT TORSO", "x=0..355 | Center x=176")
    _draw_box(td, (30, 120, 325, 224), (249, 115, 22), "CHEST WORDMARK", "Keep above number!")
    _draw_box(td, (76, 240, 276, 392), (239, 68, 68), "DYNAMIC # ZONE", "2K14 draws player # here")
    _draw_box(td, (42, 78, 108, 146), (168, 85, 247), "L SHLDR", "Sponsor")
    _draw_box(td, (244, 78, 310, 146), (168, 85, 247), "R SHLDR", "Sponsor")
    _draw_box(td, (355, 270, 455, H), (16, 185, 129), "L SIDE", "355..455")
    _draw_box(td, (455, 26, 905, H), (14, 165, 233), "BACK TORSO", "x=455..905 | Center x=680")
    _draw_box(td, (644, 30, 716, 82), (234, 179, 8), "NECK", "Flag/Logo")
    _draw_box(td, (545, 92, 815, 152), (239, 68, 68), "DYNAMIC PLAYER NAME", "2K14 draws name here")
    _draw_box(td, (565, 168, 795, 385), (239, 68, 68), "DYNAMIC BACK #", "2K14 draws back # here")
    _draw_box(td, (545, 418, 815, 482), (249, 115, 22), "LOWER BACK TEXT", "Team / Sponsor")
    _draw_box(td, (905, 270, 1005, H), (16, 185, 129), "R SIDE", "905..1005")
    _draw_box(td, (46, 0, 296, 24), (250, 204, 21), "COLLAR RIB", "")
    _draw_box(td, (330, 0, 528, 22), (250, 204, 21), "ARMHOLE L", "")
    _draw_box(td, (820, 0, 1024, 22), (250, 204, 21), "ARMHOLE R", "")

    # Shorts UV guide
    sh = Image.new("RGBA", (W, H), (15, 23, 42, 255))
    sd = ImageDraw.Draw(sh)
    _draw_box(sd, (0, 0, W, 34), (250, 204, 21), "WAISTBAND TRIM (y=0..34)", "")
    _draw_box(sd, (0, 34, 326, 478), (59, 130, 246), "LEFT LEG BODY", "x=0..326")
    _draw_box(sd, (326, 34, 408, 478), (16, 185, 129), "L SIDE", "Logo y=324")
    _draw_box(sd, (408, 34, 754, 478), (14, 165, 233), "FRONT / BACK BODY", "x=408..754")
    _draw_box(sd, (754, 34, 836, 478), (16, 185, 129), "R SIDE", "Logo y=324")
    _draw_box(sd, (836, 34, W, 478), (59, 130, 246), "RIGHT LEG", "")
    _draw_box(sd, (0, 478, W, H), (250, 204, 21), "BOTTOM HEM TRIM (y=478..512)", "")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname, im in (
            ("jersey_top_uv_template_1024x512.png", top),
            ("shorts_uv_template_1024x512.png", sh),
        ):
            ib = io.BytesIO()
            im.save(ib, format="PNG")
            zf.writestr(fname, ib.getvalue())
        zf.writestr(
            "README_PHOTOSHOP_CANVA.txt",
            "NBA 2K14 Pro Jersey UV Templates (1024x512)\n"
            "==========================================\n"
            "1. Open jersey_top_uv_template_1024x512.png or shorts_uv_template_1024x512.png\n"
            "   in Photoshop, GIMP, or Canva (keep exact 1024x512 resolution!).\n"
            "2. Paint your custom jersey design on a new layer above the guide, then hide the guide.\n"
            "   - Keep the RED 'DYNAMIC # / NAME' zones clean so NBA 2K14 draws each player's real number!\n"
            "3. Export as PNG and upload it in Team & Jersey Studio -> 'Photoshop / Canva' tab.\n"
            "   You can preview it immediately on the 3D mannequin and import it straight into uhXXX/uaXXX.iff!\n",
        )
    return buf.getvalue()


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
    normals = [t for t in iff.textures if t.role in ("face_normal", "hair_normal")]
    diffuses = [t for t in iff.textures if t.role not in ("face_normal", "hair_normal")]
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
    patch_images: dict[str, Image.Image] | None = None,
    custom_top_img: Image.Image | None = None,
    custom_shorts_img: Image.Image | None = None,
) -> dict[str, Any]:
    """Render custom UV textures from design and pack them cleanly into uhXXX.iff / uaXXX.iff / uxXXX.iff."""
    if not iff_path.exists():
        raise FileNotFoundError(f"Jersey file not found: {iff_path}")

    backup_path = _backup_file_once(iff_path) if make_backup else None
    iff = CyberfaceIff.from_file(iff_path)
    roles = _identify_jersey_textures(iff)
    if "jersey_diffuse" not in roles:
        raise ValueError(f"Could not identify jersey diffuse texture inside {iff_path.name}")

    base_jnorm = iff.extract_texture(roles["jersey_normal"]) if "jersey_normal" in roles else None
    base_snorm = iff.extract_texture(roles["shorts_normal"]) if "shorts_normal" in roles else None
    generated = render_jersey_uv_textures(
        design=design,
        logo_img=logo_img,
        base_jersey_normal=base_jnorm,
        base_shorts_normal=base_snorm,
        team_back_label=team_back_label,
        patch_images=patch_images,
        custom_top_img=custom_top_img,
        custom_shorts_img=custom_shorts_img,
    )

    iff.replace_texture(roles["jersey_diffuse"], generated["jersey_diffuse"])
    if "shorts_diffuse" in roles:
        iff.replace_texture(roles["shorts_diffuse"], generated["shorts_diffuse"])
    if "jersey_normal" in roles and "jersey_normal" in generated:
        iff.replace_texture(roles["jersey_normal"], generated["jersey_normal"])
    if "shorts_normal" in roles and "shorts_normal" in generated:
        iff.replace_texture(roles["shorts_normal"], generated["shorts_normal"])

    iff.save(iff_path)
    return {
        "iff_path": str(iff_path),
        "backup_path": backup_path,
        "size": iff_path.stat().st_size,
        "textures_patched": list(generated.keys()),
    }
