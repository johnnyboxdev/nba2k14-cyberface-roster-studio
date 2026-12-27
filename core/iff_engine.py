"""
NBA 2K14 .iff Cyberface Unpacker & Packer.

Verified directly against retail NBA 2K14 PC pngXXXX.iff files:
- Magic: 0xFF3BEF94 (little-endian)
- Header[0x04..0x08]: header_size (<I)
- Header[0x08..0x0C]: tail_offset (>I, big-endian offset of 0x161517AA footer)
- Header[0x10..0x14]: num_sections (<I, typically 2)
- Section descriptors at 0x20 (32 bytes each):
    id1, id2, flags, dec_sz, ctype, foff, cmp_sz, unk
    When ctype == 6: foff starts with b'ZLIB' + >III(dec_sz, cmp_sz, 6) + zlib_stream
    where cmp_sz includes the 16-byte ZLIB header.
- Streaming scatter/gather table at 0x20 + num_sections * 32:
    count (<I), followed by `count` pairs of (val <I, vram_dst <I), where size = val >> 10.
    Section 1 stores blocks sequentially in streaming-table order and scatters each block
    into vram[vram_dst : vram_dst + size].
- Resource directory immediately after the 24-entry index table:
    Sequential entries of (name_hash <I, type_hash <I, ptr_count <I, ptrs[ptr_count] <I).
    TXTR type_hash == 0x5C369069, with ptrs = (sec0_hdr_off, vram_data_off).
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from PIL import Image

from .dxt import decode_dxt_surface, encode_dxt_mipchain

IFF_MAGIC = 0xFF3BEF94
TYPE_TXTR = 0x5C369069

# Retail NBA 2K14 stores 3D hair textures (e.g. hash 0x835dc651) as uncompressed
# Direct3D 32-bit A8R8G8B8 (fourcc uint32 = 21 = 0x15, BGRA byte order) for crisp alpha strands!
FMT_A8R8G8B8 = b"\x15\x00\x00\x00"
FMT_X8R8G8B8 = b"\x16\x00\x00\x00"
FMT_A8B8G8R8 = b"\x20\x00\x00\x00"
RAW_RGBA_FORMATS = (FMT_A8R8G8B8, FMT_X8R8G8B8, FMT_A8B8G8R8)
SUPPORTED_FOURCCS = (b"DXT1", b"DXT3", b"DXT5", *RAW_RGBA_FORMATS)
HAIR_HASH_KNOWN = 0x835DC651


def _format_label(fourcc: bytes) -> str:
    if fourcc == FMT_A8R8G8B8:
        return "A8R8G8B8"
    if fourcc == FMT_X8R8G8B8:
        return "X8R8G8B8"
    if fourcc == FMT_A8B8G8R8:
        return "A8B8G8R8"
    return fourcc.decode("ascii", errors="replace")


def _encode_raw_rgba_mipchain(img: Image.Image, width: int, height: int, fourcc: bytes, target_bytes: int) -> bytes:
    """Encode RGBA Pillow image into an uncompressed 32-bit BGRA/BGRX/RGBA mipmap chain matching target_bytes."""
    base = img.convert("RGBA")
    if base.size != (width, height):
        base = base.resize((width, height), Image.Resampling.LANCZOS)

    out = bytearray()
    mw, mh = width, height
    cur = base
    while len(out) < target_bytes:
        if cur.size != (mw, mh):
            cur = base.resize((mw, mh), Image.Resampling.LANCZOS)
        if fourcc == FMT_A8R8G8B8:
            out.extend(cur.tobytes("raw", "BGRA"))
        elif fourcc == FMT_X8R8G8B8:
            r, g, b, _ = cur.split()
            opaque = Image.merge("RGBA", (r, g, b, Image.new("L", cur.size, 255)))
            out.extend(opaque.tobytes("raw", "BGRA"))
        else:
            out.extend(cur.tobytes("raw", "RGBA"))
        if mw == 1 and mh == 1:
            break
        mw = max(1, mw // 2)
        mh = max(1, mh // 2)

    if len(out) < target_bytes:
        out.extend(b"\x00" * (target_bytes - len(out)))
    return bytes(out[:target_bytes])


@dataclass
class IffTexture:
    name_hash: int
    hdr_off: int
    vram_off: int
    byte_len: int
    width: int
    height: int
    fourcc: bytes
    role: str  # 'face_diffuse' | 'face_normal' | 'body_arms' | 'face_ao' | 'other'


class CyberfaceIff:
    def __init__(self, raw_bytes: bytes):
        if len(raw_bytes) < 0x64:
            raise ValueError("File too small to be a valid NBA 2K14 .iff file.")
        magic, hdr_sz = struct.unpack("<II", raw_bytes[:8])
        if magic != IFF_MAGIC:
            raise ValueError(f"Invalid IFF magic {magic:#010x} (expected {IFF_MAGIC:#010x}).")

        self.original_bytes = raw_bytes
        self.hdr_sz = hdr_sz
        self.tail_offset_orig = struct.unpack(">I", raw_bytes[8:12])[0]
        self.num_sections, self.n5, self.num_res, self.n7 = struct.unpack("<4I", raw_bytes[16:32])

        if self.num_sections < 2:
            raise ValueError(f"Expected >= 2 sections in cyberface .iff, found {self.num_sections}.")

        # Parse section descriptors
        self.sections_meta: list[dict] = []
        self.sections_raw: list[bytes] = []
        for s in range(self.num_sections):
            off = 32 + s * 32
            id1, id2, flags, dec_sz, ctype, foff, cmp_sz, unk = struct.unpack("<8I", raw_bytes[off : off + 32])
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
            })
            if raw_bytes[foff : foff + 4] == b"ZLIB":
                zdec, zcmp, zkind = struct.unpack(">III", raw_bytes[foff + 4 : foff + 16])
                self.sections_meta[-1]["is_zlib"] = True
                self.sections_meta[-1]["zkind"] = zkind
                stream = raw_bytes[foff + 16 : foff + zcmp]
                self.sections_raw.append(zlib.decompress(stream))
            else:
                self.sections_meta[-1]["is_zlib"] = False
                self.sections_meta[-1]["zkind"] = ctype
                self.sections_raw.append(raw_bytes[foff : foff + cmp_sz])

        # Footer (reflection / shader metadata after last section)
        last_sec = self.sections_meta[-1]
        computed_tail_off = last_sec["foff"] + last_sec["cmp_sz"]
        self.tail_bytes = raw_bytes[computed_tail_off:]

        # Parse streaming table (immediately after section descriptors)
        stream_tbl_off = 32 + self.num_sections * 32
        self.stream_count = struct.unpack("<I", raw_bytes[stream_tbl_off : stream_tbl_off + 4])[0]
        self.stream_entries: list[tuple[int, int, int]] = []  # (val, vram_dst, size)
        pos = stream_tbl_off + 4
        for _ in range(self.stream_count):
            val, dst = struct.unpack("<II", raw_bytes[pos : pos + 8])
            pos += 8
            self.stream_entries.append((val, dst, val >> 10))

        # Mutable Section 0 buffer (for 3D hi-res head morphable vertex edits)
        self.sec0 = bytearray(self.sections_raw[0])
        self.sec0_dirty = False

        # Un-swizzle Section 1 into contiguous VRAM buffer
        sec1 = self.sections_raw[1]
        max_end = max((dst + sz for _, dst, sz in self.stream_entries), default=len(sec1))
        self.vram = bytearray(max(len(sec1), max_end))
        src = 0
        for _, dst, sz in self.stream_entries:
            self.vram[dst : dst + sz] = sec1[src : src + sz]
            src += sz

        # Resource directory starts immediately after the num_res uint32 offset table
        self.res_dir_off = pos + self.num_res * 4
        self.textures: list[IffTexture] = self._parse_textures(raw_bytes, self.res_dir_off)
        self._classify_textures()

    @classmethod
    def from_file(cls, path: str | Path) -> "CyberfaceIff":
        return cls(Path(path).read_bytes())

    def _extract_valid_txtrs(self, candidates: list[tuple[int, int, int]]) -> list[IffTexture]:
        sec0 = self.sections_raw[0]
        valid: list[tuple[int, int, int, bytes, int, int]] = []
        seen_doff: set[int] = set()
        for nh, hoff, doff in sorted(candidates, key=lambda t: t[2]):
            if doff in seen_doff or doff >= len(self.vram):
                continue
            if hoff + 108 > len(sec0):
                continue
            hdr = sec0[hoff : hoff + 0xF0]
            fourcc = hdr[8:12]
            if fourcc not in SUPPORTED_FOURCCS:
                fourcc = hdr[28:32]
            if fourcc not in SUPPORTED_FOURCCS:
                continue
            w, h = struct.unpack("<HH", hdr[104:108])
            seen_doff.add(doff)
            valid.append((nh, hoff, doff, fourcc, w, h))

        textures: list[IffTexture] = []
        for idx, (nh, hoff, doff, fourcc, w, h) in enumerate(valid):
            next_off = valid[idx + 1][2] if idx + 1 < len(valid) else len(self.vram)
            span = next_off - doff
            if w not in (64, 128, 256, 512, 1024, 2048) or h not in (64, 128, 256, 512, 1024, 2048):
                w = h = 256 if span < 100000 else 512
            textures.append(
                IffTexture(
                    name_hash=nh,
                    hdr_off=hoff,
                    vram_off=doff,
                    byte_len=span,
                    width=w,
                    height=h,
                    fourcc=fourcc,
                    role="other",
                )
            )
        return textures

    def _parse_textures(self, raw_bytes: bytes, start_off: int) -> list[IffTexture]:
        # Primary pass: structured walk from resource directory offset
        raw_txtrs: list[tuple[int, int, int]] = []
        pos = start_off
        while pos + 12 <= self.hdr_sz:
            nh, th, cnt = struct.unpack("<3I", raw_bytes[pos : pos + 12])
            pos += 12
            if cnt > 16 or pos + cnt * 4 > self.hdr_sz:
                break
            ptrs = struct.unpack(f"<{cnt}I", raw_bytes[pos : pos + cnt * 4])
            pos += cnt * 4
            if th == TYPE_TXTR and len(ptrs) >= 2:
                raw_txtrs.append((nh, ptrs[0], ptrs[1]))

        textures = self._extract_valid_txtrs(raw_txtrs)
        if len(textures) >= 2:
            return textures

        # Fallback pass: scan header for TXTR (0x5C369069) signatures (handles 3-section / alternate-layout IFFs)
        sig = struct.pack("<I", TYPE_TXTR)
        scan_txtrs: list[tuple[int, int, int]] = []
        scan_pos = 32
        while True:
            idx = raw_bytes.find(sig, scan_pos, self.hdr_sz)
            if idx == -1:
                break
            scan_pos = idx + 4
            if idx < 4 or idx + 16 > self.hdr_sz:
                continue
            nh = struct.unpack("<I", raw_bytes[idx - 4 : idx])[0]
            cnt = struct.unpack("<I", raw_bytes[idx + 4 : idx + 8])[0]
            if 2 <= cnt <= 4 and idx + 8 + cnt * 4 <= self.hdr_sz:
                ptrs = struct.unpack(f"<{cnt}I", raw_bytes[idx + 8 : idx + 8 + cnt * 4])
                scan_txtrs.append((nh, ptrs[0], ptrs[1]))

        return self._extract_valid_txtrs(scan_txtrs)

    def _classify_textures(self) -> None:
        """Identify face_diffuse, face_normal, body_arms, face_ao, and 3D hair_diffuse / hair_normal dynamically."""
        alpha_list = [t for t in self.textures if t.fourcc in (b"DXT5", b"DXT3", *RAW_RGBA_FORMATS)]
        dxt1_list = [t for t in self.textures if t.fourcc == b"DXT1"]

        green_normals: list[IffTexture] = []
        color_alpha: list[tuple[IffTexture, Image.Image]] = []

        for t in alpha_list:
            img = self.extract_texture(t)
            small_rgb = img.resize((32, 32), Image.Resampling.BILINEAR).convert("RGB")
            px = list(small_rgb.getdata())
            avg_r = sum(p[0] for p in px) / len(px)
            avg_g = sum(p[1] for p in px) / len(px)
            avg_b = sum(p[2] for p in px) / len(px)
            if t.fourcc not in RAW_RGBA_FORMATS and avg_g > avg_r * 1.25 and avg_g > avg_b * 1.25:
                green_normals.append(t)
            else:
                color_alpha.append((t, img))

        # 1. Distinguish face_normal vs hair_normal among green DXT5nm textures
        if green_normals:
            green_normals.sort(
                key=lambda t: (
                    1 if t.name_hash == 0x55FCC17E else 0,
                    1 if (t.width == t.height and t.width >= 512) else 0,
                    t.width * t.height,
                ),
                reverse=True,
            )
            green_normals[0].role = "face_normal"
            for idx, ht in enumerate(green_normals[1:], start=1):
                ht.role = "hair_normal" if idx == 1 else f"hair_normal_{idx}"

        # 2. Distinguish face_diffuse vs 3D hair_diffuse among color DXT5/DXT3/A8R8G8B8 textures
        hair_count = 0
        if color_alpha:
            def _face_score(item: tuple[IffTexture, Image.Image]) -> float:
                t, im = item
                sc = 0.0
                if t.name_hash == 0xAE2D486A:
                    sc += 120.0
                if t.name_hash == HAIR_HASH_KNOWN:
                    sc -= 140.0
                if t.fourcc in RAW_RGBA_FORMATS:
                    sc -= 40.0  # Retail 2K14 uses uncompressed A8R8G8B8 for 3D hair cards!
                if t.width == t.height and t.width >= 512:
                    sc += 45.0
                elif t.width * t.height >= 262144:
                    sc += 20.0
                # Center face skin tone check
                sm = im.resize((32, 32), Image.Resampling.BILINEAR).convert("RGBA")
                sm_px = list(sm.getdata())
                trans_frac = sum(1 for p in sm_px if p[3] < 28) / len(sm_px)
                if trans_frac > 0.20:
                    sc -= 50.0  # Strong alpha cutout transparency => 3D hair strands!
                ctr = sm.crop((9, 9, 23, 22))
                cpx = list(ctr.getdata())
                warm_frac = sum(1 for r, g, b, _ in cpx if r > 65 and r >= g and g >= b - 6) / max(1, len(cpx))
                sc += warm_frac * 35.0
                return sc

            color_alpha.sort(key=_face_score, reverse=True)
            color_alpha[0][0].role = "face_diffuse"
            for ht, _ in color_alpha[1:]:
                hair_count += 1
                ht.role = "hair_diffuse" if hair_count == 1 else f"hair_diffuse_{hair_count}"

        # 3. Classify DXT1 textures: body_arms, face_ao, and any extra solid 3D hair cap texture
        if dxt1_list:
            scored_dxt1: list[tuple[IffTexture, float]] = []
            for t in dxt1_list:
                img = self.extract_texture(t)
                small = img.resize((32, 32), Image.Resampling.BILINEAR).convert("RGB")
                px = list(small.getdata())
                chroma = sum(abs(p[0] - p[1]) + abs(p[1] - p[2]) for p in px) / len(px)
                scored_dxt1.append((t, chroma))

            # Pick body_arms first (known hash 0x1121a627 or largest colorful DXT1)
            body_cand = max(
                scored_dxt1,
                key=lambda item: (
                    1 if item[0].name_hash == 0x1121A627 else 0,
                    1 if item[1] >= 10.0 else 0,
                    item[0].width * item[0].height,
                ),
            )[0]
            body_cand.role = "body_arms"

            # Remaining DXT1s: known AO hash or grayscale => face_ao; colorful extra => 3D hair cap!
            ao_assigned = False
            for t, chroma in scored_dxt1:
                if t is body_cand:
                    continue
                if not ao_assigned and (t.name_hash == 0x1F963CE5 or chroma < 12.0):
                    t.role = "face_ao"
                    ao_assigned = True
                elif not ao_assigned and t.width <= 256 and t.height <= 256 and chroma < 18.0:
                    t.role = "face_ao"
                    ao_assigned = True
                else:
                    hair_count += 1
                    t.role = "hair_diffuse" if hair_count == 1 else f"hair_diffuse_{hair_count}"

    def get_texture_by_role(self, role: str) -> IffTexture | None:
        for t in self.textures:
            if t.role == role:
                return t
        return None

    def get_hair_textures(self) -> list[IffTexture]:
        """Return all 3D hair diffuse textures (hair_diffuse, hair_diffuse_2, ...) in this .iff."""
        return [t for t in self.textures if t.role == "hair_diffuse" or t.role.startswith("hair_diffuse_")]

    def extract_texture(self, tex: IffTexture) -> Image.Image:
        if tex.fourcc in RAW_RGBA_FORMATS:
            level0_sz = tex.width * tex.height * 4
            raw = bytes(self.vram[tex.vram_off : tex.vram_off + level0_sz])
            if tex.fourcc == FMT_A8R8G8B8:
                return Image.frombytes("RGBA", (tex.width, tex.height), raw, "raw", "BGRA")
            if tex.fourcc == FMT_X8R8G8B8:
                return Image.frombytes("RGB", (tex.width, tex.height), raw, "raw", "BGRX").convert("RGBA")
            return Image.frombytes("RGBA", (tex.width, tex.height), raw, "raw", "RGBA")
        level0_sz = (tex.width * tex.height) if tex.fourcc in (b"DXT5", b"DXT3") else (tex.width * tex.height // 2)
        raw = bytes(self.vram[tex.vram_off : tex.vram_off + level0_sz])
        return decode_dxt_surface(raw, tex.width, tex.height, tex.fourcc)

    def extract_role_image(self, role: str) -> Image.Image | None:
        tex = self.get_texture_by_role(role)
        if tex is None:
            return None
        return self.extract_texture(tex)

    def replace_texture(self, tex: IffTexture, new_img: Image.Image) -> None:
        """Encode new_img with full mipmap chain and write into VRAM at tex.vram_off."""
        if tex.fourcc in RAW_RGBA_FORMATS:
            mip_bytes = _encode_raw_rgba_mipchain(new_img, tex.width, tex.height, tex.fourcc, tex.byte_len)
        else:
            mip_bytes = encode_dxt_mipchain(new_img, tex.width, tex.height, tex.fourcc, tex.byte_len)
        self.vram[tex.vram_off : tex.vram_off + tex.byte_len] = mip_bytes

    def replace_role_image(self, role: str, new_img: Image.Image) -> bool:
        tex = self.get_texture_by_role(role)
        if tex is None:
            return False
        self.replace_texture(tex, new_img)
        return True

    def save_bytes(self) -> bytes:
        """Re-swizzle VRAM into Section 1, recompress with ZLIB, update header offsets, and return .iff bytes."""
        # Re-swizzle VRAM -> Section 1 in exact streaming-table order
        new_sec1 = bytearray()
        for _, dst, sz in self.stream_entries:
            new_sec1.extend(self.vram[dst : dst + sz])
        new_sec1_bytes = bytes(new_sec1)

        header = bytearray(self.original_bytes[: self.hdr_sz])
        blocks: list[bytes] = []
        cursor = self.hdr_sz

        for idx, meta in enumerate(self.sections_meta):
            if idx == 0 and self.sec0_dirty:
                new_sec0_bytes = bytes(self.sec0)
                if meta.get("is_zlib", meta["ctype"] in (5, 6)):
                    zstream = zlib.compress(new_sec0_bytes, level=9)
                    new_cmp = 16 + len(zstream)
                    zkind = int(meta.get("zkind", meta["ctype"] or 6))
                    zheader = b"ZLIB" + struct.pack(">III", len(new_sec0_bytes), new_cmp, zkind)
                    blk = zheader + zstream
                else:
                    blk = new_sec0_bytes
                    new_cmp = len(blk)
                struct.pack_into("<I", header, meta["hdr_pos"] + 12, len(new_sec0_bytes))
            elif idx == 1:
                if meta.get("is_zlib", meta["ctype"] in (5, 6)):
                    zstream = zlib.compress(new_sec1_bytes, level=9)
                    new_cmp = 16 + len(zstream)
                    zkind = int(meta.get("zkind", meta["ctype"] or 6))
                    zheader = b"ZLIB" + struct.pack(">III", len(new_sec1_bytes), new_cmp, zkind)
                    blk = zheader + zstream
                else:
                    blk = new_sec1_bytes
                    new_cmp = len(blk)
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

    def summary(self) -> dict:
        return {
            "header_size": self.hdr_sz,
            "num_sections": self.num_sections,
            "stream_chunks": self.stream_count,
            "textures": [
                {
                    "role": t.role,
                    "hash": f"{t.name_hash:#010x}",
                    "fourcc": _format_label(t.fourcc),
                    "width": t.width,
                    "height": t.height,
                    "bytes": t.byte_len,
                }
                for t in self.textures
            ],
        }
