"""
Fast DXT1 (BC1) and DXT5 (BC3) texture compression & mipmap generation
for NBA 2K14 .iff cyberface textures.

Uses Pillow's native C DDS encoder when available (Pillow >= 10.3, instant),
with automatic NumPy and pure-Python fallbacks so it works on any Python PC.
"""
from __future__ import annotations

import io
import struct
from PIL import Image

try:
    import numpy as np  # type: ignore
except ImportError:
    np = None  # type: ignore


def _pad_to_4x4(img: Image.Image) -> Image.Image:
    rgba = img.convert("RGBA")
    w, h = rgba.size
    pw = max(4, ((w + 3) // 4) * 4)
    ph = max(4, ((h + 3) // 4) * 4)
    if (pw, ph) == (w, h):
        return rgba
    out = Image.new("RGBA", (pw, ph))
    out.paste(rgba, (0, 0))
    px = out.load()
    for y in range(ph):
        sy = min(y, h - 1)
        for x in range(pw):
            sx = min(x, w - 1)
            if x >= w or y >= h:
                px[x, y] = px[sx, sy]
    return out


def _encode_via_pillow(img: Image.Image, fourcc: bytes) -> bytes | None:
    """Use Pillow's built-in C DDS encoder (returns raw DXT bytes without 128B header)."""
    pf = fourcc.decode("ascii")
    try:
        padded = _pad_to_4x4(img)
        if pf == "DXT1":
            padded = padded.convert("RGB")
        buf = io.BytesIO()
        padded.save(buf, format="DDS", pixel_format=pf)
        data = buf.getvalue()
        if len(data) > 128 and data[:4] == b"DDS ":
            return data[128:]
    except Exception:
        return None
    return None


def _encode_via_python_block(pixels: list[tuple[int, int, int, int]], is_dxt5: bool) -> bytes:
    """Pure-Python single 4x4 block encoder fallback (only used if Pillow <10.3 and no NumPy)."""
    rmin = min(p[0] for p in pixels)
    gmin = min(p[1] for p in pixels)
    bmin = min(p[2] for p in pixels)
    rmax = max(p[0] for p in pixels)
    gmax = max(p[1] for p in pixels)
    bmax = max(p[2] for p in pixels)

    def to565(r: int, g: int, b: int) -> int:
        return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)

    def from565(c: int) -> tuple[float, float, float]:
        return (((c >> 11) & 31) * 255.0 / 31.0, ((c >> 5) & 63) * 255.0 / 63.0, (c & 31) * 255.0 / 31.0)

    c0 = to565(rmax, gmax, bmax)
    c1 = to565(rmin, gmin, bmin)
    if c0 < c1:
        c0, c1 = c1, c0
    if c0 == c1:
        if c0 < 0xFFFF:
            c0 += 1
        else:
            c1 -= 1

    p0 = from565(c0)
    p1 = from565(c1)
    p2 = ((2 * p0[0] + p1[0]) / 3, (2 * p0[1] + p1[1]) / 3, (2 * p0[2] + p1[2]) / 3)
    p3 = ((p0[0] + 2 * p1[0]) / 3, (p0[1] + 2 * p1[1]) / 3, (p0[2] + 2 * p1[2]) / 3)
    pal = (p0, p1, p2, p3)

    bits = 0
    for i, (r, g, b, _) in enumerate(pixels):
        best_j = 0
        best_d = 1e18
        for j, (pr, pg, pb) in enumerate(pal):
            d = (r - pr) ** 2 * 0.30 + (g - pg) ** 2 * 0.59 + (b - pb) ** 2 * 0.11
            if d < best_d:
                best_d = d
                best_j = j
        bits |= (best_j << (2 * i))

    color_blk = struct.pack("<HHI", c0, c1, bits)
    if not is_dxt5:
        return color_blk

    a0 = max(p[3] for p in pixels)
    a1 = min(p[3] for p in pixels)
    if a0 == a1:
        if a0 < 255:
            a0 += 1
        else:
            a1 -= 1
    apal = [
        a0, a1,
        (6 * a0 + 1 * a1) / 7.0,
        (5 * a0 + 2 * a1) / 7.0,
        (4 * a0 + 3 * a1) / 7.0,
        (3 * a0 + 4 * a1) / 7.0,
        (2 * a0 + 5 * a1) / 7.0,
        (1 * a0 + 6 * a1) / 7.0,
    ]
    abits = 0
    for i, (_, _, _, a) in enumerate(pixels):
        best_j = min(range(8), key=lambda j: abs(a - apal[j]))
        abits |= (best_j << (3 * i))
    alpha_blk = bytes([a0, a1]) + abits.to_bytes(6, "little")
    return alpha_blk + color_blk


def _encode_via_numpy(img: Image.Image, fourcc: bytes) -> bytes:
    padded = _pad_to_4x4(img)
    pw, ph = padded.size
    arr = np.array(padded, dtype=np.uint8)
    bh, bw = ph // 4, pw // 4
    blocks = arr.reshape(bh, 4, bw, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * bw, 16, 4)
    rgb = blocks[:, :, :3].astype(np.float32)

    cmin = rgb.min(axis=1)
    cmax = rgb.max(axis=1)
    inset = (cmax - cmin) * (1.0 / 16.0)
    c0_u = np.round(np.clip(cmax - inset, 0, 255)).astype(np.uint16)
    c1_u = np.round(np.clip(cmin + inset, 0, 255)).astype(np.uint16)
    c0 = ((c0_u[:, 0] >> 3) << 11) | ((c0_u[:, 1] >> 2) << 5) | (c0_u[:, 2] >> 3)
    c1 = ((c1_u[:, 0] >> 3) << 11) | ((c1_u[:, 1] >> 2) << 5) | (c1_u[:, 2] >> 3)

    swap = c0 < c1
    c0, c1 = np.where(swap, c1, c0), np.where(swap, c0, c1)
    same = (c0 == c1)
    c0 = np.where(same & (c0 < 0xFFFF), c0 + 1, c0)
    c1 = np.where(same & (c0 == 0xFFFF), c1 - 1, c1)

    def exp565(c):
        return np.stack([
            ((c >> 11) & 31) * (255.0 / 31.0),
            ((c >> 5) & 63) * (255.0 / 63.0),
            (c & 31) * (255.0 / 31.0),
        ], axis=-1).astype(np.float32)

    p0, p1 = exp565(c0), exp565(c1)
    pal = np.stack([p0, p1, (2 * p0 + p1) / 3.0, (p0 + 2 * p1) / 3.0], axis=1)
    diff = rgb[:, :, None, :] - pal[:, None, :, :]
    dist = np.sum(diff * diff * np.array([0.30, 0.59, 0.11], dtype=np.float32), axis=-1)
    idx = np.argmin(dist, axis=-1).astype(np.uint32)
    bits = np.bitwise_or.reduce(idx << (np.arange(16, dtype=np.uint32) * 2)[None, :], axis=1)

    N = blocks.shape[0]
    c_out = np.empty((N, 8), dtype=np.uint8)
    c_out[:, 0] = c0 & 0xFF
    c_out[:, 1] = (c0 >> 8) & 0xFF
    c_out[:, 2] = c1 & 0xFF
    c_out[:, 3] = (c1 >> 8) & 0xFF
    c_out[:, 4] = bits & 0xFF
    c_out[:, 5] = (bits >> 8) & 0xFF
    c_out[:, 6] = (bits >> 16) & 0xFF
    c_out[:, 7] = (bits >> 24) & 0xFF
    if fourcc == b"DXT1":
        return c_out.tobytes()

    alpha = blocks[:, :, 3]
    a0 = alpha.max(axis=1)
    a1 = alpha.min(axis=1)
    same_a = (a0 == a1)
    a0 = np.where(same_a & (a0 < 255), a0 + 1, a0).astype(np.uint8)
    a1 = np.where(same_a & (a0 == 255), a1 - 1, a1).astype(np.uint8)
    f0 = a0.astype(np.float32)[:, None]
    f1 = a1.astype(np.float32)[:, None]
    apal = np.concatenate([f0, f1] + [((7 - k) * f0 + k * f1) / 7.0 for k in range(1, 7)], axis=1)
    aidx = np.argmin(np.abs(alpha.astype(np.float32)[:, :, None] - apal[:, None, :]), axis=-1).astype(np.uint64)
    abits = np.bitwise_or.reduce(aidx << (np.arange(16, dtype=np.uint64) * 3)[None, :], axis=1)
    a_out = np.empty((N, 8), dtype=np.uint8)
    a_out[:, 0] = a0
    a_out[:, 1] = a1
    for b in range(6):
        a_out[:, 2 + b] = ((abits >> np.uint64(b * 8)) & np.uint64(0xFF)).astype(np.uint8)
    return np.concatenate([a_out, c_out], axis=1).tobytes()


def encode_dxt_surface(img: Image.Image, fourcc: bytes) -> bytes:
    """Encode a single mip surface into raw DXT1 or DXT5 bytes."""
    if fourcc not in (b"DXT1", b"DXT5"):
        raise ValueError(f"Unsupported DXT FourCC: {fourcc!r}")

    fast = _encode_via_pillow(img, fourcc)
    if fast is not None:
        return fast
    if np is not None:
        return _encode_via_numpy(img, fourcc)

    padded = _pad_to_4x4(img)
    pw, ph = padded.size
    data = list(padded.getdata())
    is_dxt5 = (fourcc == b"DXT5")
    out = bytearray()
    for by in range(0, ph, 4):
        for bx in range(0, pw, 4):
            blk = [data[(by + dy) * pw + (bx + dx)] for dy in range(4) for dx in range(4)]
            out.extend(_encode_via_python_block(blk, is_dxt5))
    return bytes(out)


def encode_dxt_mipchain(img: Image.Image, width: int, height: int, fourcc: bytes, target_bytes: int) -> bytes:
    """
    Resize image to (width, height) and encode a complete DXT1/DXT5 mipmap chain
    whose total byte size matches target_bytes exactly (required by NBA 2K14 IFF VRAM).
    """
    base = img.convert("RGBA")
    if base.size != (width, height):
        base = base.resize((width, height), Image.Resampling.LANCZOS)

    chunks: list[bytes] = []
    w, h = width, height
    total = 0
    while total < target_bytes:
        surf = base if (w, h) == (width, height) else base.resize((w, h), Image.Resampling.LANCZOS)
        chunk = encode_dxt_surface(surf, fourcc)
        chunks.append(chunk)
        total += len(chunk)
        if w == 1 and h == 1:
            break
        w = max(1, w // 2)
        h = max(1, h // 2)

    raw = b"".join(chunks)
    if len(raw) < target_bytes:
        raw += b"\x00" * (target_bytes - len(raw))
    elif len(raw) > target_bytes:
        raw = raw[:target_bytes]
    return raw


def decode_dxt_surface(raw: bytes, width: int, height: int, fourcc: bytes) -> Image.Image:
    """Decode a single DXT1/DXT5 surface to a PIL RGBA Image using Pillow's DDS decoder."""
    pitch = (width * height) if fourcc == b"DXT5" else (width * height // 2)
    dds_hdr = struct.pack(
        "<4s7I44s2I4s5I5I",
        b"DDS ",
        124,
        0x00081007,
        height,
        width,
        pitch,
        0,
        1,
        b"\x00" * 44,
        32,
        0x4,
        fourcc,
        0, 0, 0, 0, 0,
        0x1000,
        0, 0, 0, 0,
    )
    return Image.open(io.BytesIO(dds_hdr + raw)).convert("RGBA")
