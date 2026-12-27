"""
NBA 2K14 .iff 3D Cyberface Mesh Exporter & Re-Importer (Blender .OBJ Workflow).

Pure Python stdlib + Pillow (zero NumPy/SciPy dependency so it runs out-of-the-box on Windows!).

Verified directly against retail NBA 2K14 PC pngXXXX.iff files:
- 3D Model resources have type_hash == 0xE26C9B5D with ptrs = (sec0_off, vram_off).
- Typical cyberface .iff contains TWO 3D head models sharing the same bounding space:
    1. Hi-Res Head ('hihead', e.g. 2,259 verts, 12 draw parts, facial morph targets):
       - Split stream: morphable int16x4 XYZ positions live in Section 0 (stride 8),
         while normals/tangents/UV0/bone-weights live in VRAM (stride 28) and
         uint16 triangle-strip indices live in VRAM.
       - Morph targets are relative deltas, so sculpting base positions preserves
         blinking, talking, and facial animations cleanly.
    2. In-Game Low-LOD Head ('lowhead', e.g. 838 verts, 3 draw parts):
       - Single interleaved 36-byte VRAM stream (pos + normal + tangent + UV0 + skinning)
         and uint16 triangle-strip indices in VRAM.
- Exports standard Wavefront .OBJ + .MTL + face_diffuse.png inside a ready-to-open .ZIP
  for modern Blender 3.x / 4.x (zero legacy plugins required).
- Re-imports edited .OBJ vertices into a cloned pngXXXX.iff (never modifying the base file),
  automatically recomputes smooth vertex normals, expands quantization scale if needed,
  and optionally auto-syncs the Low-LOD head mesh from the sculpted Hi-Res head deltas.
"""
from __future__ import annotations

import io
import math
import re
import struct
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from PIL import Image

from .iff_engine import CyberfaceIff

TYPE_MODL = 0xE26C9B5D

# Known NBA 2K14 vertex attribute hashes (first uint32 of 64-byte attribute descriptor)
ATTR_HASH_POS = 0x46E6CB71
ATTR_HASH_NORM = 0x57B6A2FA
ATTR_HASH_TANG = 0xA77313E4
ATTR_HASH_UV0 = 0xF51CD0CF

# Known NBA 2K14 head sub-mesh draw call hashes -> friendly Blender material names
PART_HASH_MATERIAL: dict[int, str] = {
    0x2F196752: "Face_Skin",
    0x5EC8ED69: "Headband",
    0x909132AB: "Eyes",
    0xA9F683F0: "Eyes",
    0x1C0BE1F0: "Eyes",
    0xCD3B2A78: "Eyes",
    0x2452D789: "Mouth_Teeth",
    0x77A57A50: "Mouth_Teeth",
    0xC500527A: "Mouth_Teeth",
    0x67077CE1: "Mouth_Teeth",
    0x2C837072: "Mouth_Teeth",
    0x155F1399: "Mouth_Teeth",
}

# Blender export transform: center around head midpoint (0, 62.5, 0) and scale / 10 (decimeters)
# so the head opens upright at (0, 0, 0) ~3.3 units tall — ideal for Blender Sculpt Mode brushes.
BLENDER_CENTER_Y = 62.5
BLENDER_SCALE = 10.0

Vec3 = tuple[float, float, float]
Vec2 = tuple[float, float]


@dataclass
class DrawCall:
    index: int
    part_hash: int
    material: str
    prim_type: int
    start_idx: int
    idx_cnt: int
    start_vert: int
    vert_cnt: int
    triangles: list[tuple[int, int, int]] = field(default_factory=list)


@dataclass
class IffModel:
    role: str  # 'hihead' | 'lowhead' | 'extra_N'
    label: str
    name_hash: int
    sec0_base: int
    vram_base: int
    t4_off: int
    attr_pos_sec0: int  # Absolute offset in sec0 of Position Attr descriptor (+16=offset, +32=scale, +48=inv_scale)
    pos_offset: Vec3
    pos_scale: Vec3
    n_verts: int
    n_idx: int
    ib_vram_off: int
    pos_in_sec0: bool
    pos_off: int        # Absolute offset in sec0 (if pos_in_sec0) or vram (otherwise)
    pos_stride: int
    attr_vram_off: int  # Absolute offset in vram for normals/UVs
    attr_stride: int
    norm_rel_off: int   # Byte offset of int16x4 normal within attr_stride (or -1)
    uv_rel_off: int     # Byte offset of int16x2 UV0 within attr_stride (or -1)
    uv_offset: Vec2 = (0.0, 0.0)
    uv_scale: Vec2 = (1.0, 1.0)
    draw_calls: list[DrawCall] = field(default_factory=list)


def _rel_ptr(buf: bytes | bytearray, base: int, field_off: int) -> int:
    val = struct.unpack_from("<I", buf, base + field_off)[0]
    return (field_off + val - 1) if val else 0


def _discover_raw_models(cf: CyberfaceIff) -> list[tuple[int, int, int]]:
    """Find all 0xE26C9B5D model directory entries as (name_hash, sec0_off, vram_off)."""
    raw = cf.original_bytes
    found: list[tuple[int, int, int]] = []
    seen: set[tuple[int, int]] = set()

    pos = cf.res_dir_off
    while pos + 12 <= cf.hdr_sz:
        nh, th, cnt = struct.unpack("<3I", raw[pos : pos + 12])
        pos += 12
        if cnt > 16 or pos + cnt * 4 > cf.hdr_sz:
            break
        ptrs = struct.unpack(f"<{cnt}I", raw[pos : pos + cnt * 4])
        pos += cnt * 4
        if th == TYPE_MODL and len(ptrs) >= 2:
            key = (ptrs[0], ptrs[1])
            if key not in seen:
                seen.add(key)
                found.append((nh, ptrs[0], ptrs[1]))

    if found:
        return found

    # Fallback signature scan across header (matches CyberfaceIff._parse_textures fallback)
    sig = struct.pack("<I", TYPE_MODL)
    scan_pos = 32
    while True:
        idx = raw.find(sig, scan_pos, cf.hdr_sz)
        if idx == -1:
            break
        scan_pos = idx + 4
        if idx < 4 or idx + 16 > cf.hdr_sz:
            continue
        nh = struct.unpack("<I", raw[idx - 4 : idx])[0]
        cnt = struct.unpack("<I", raw[idx + 4 : idx + 8])[0]
        if 2 <= cnt <= 4 and idx + 8 + cnt * 4 <= cf.hdr_sz:
            ptrs = struct.unpack(f"<{cnt}I", raw[idx + 8 : idx + 8 + cnt * 4])
            key = (ptrs[0], ptrs[1])
            if key not in seen:
                seen.add(key)
                found.append((nh, ptrs[0], ptrs[1]))
    return found


def _unwind_strip(indices: tuple[int, ...]) -> list[tuple[int, int, int]]:
    """Convert NBA 2K14 triangle strip (with degenerate stitchers) to outward-wound triangles."""
    tris: list[tuple[int, int, int]] = []
    for k in range(len(indices) - 2):
        a, b, c = indices[k], indices[k + 1], indices[k + 2]
        if a == b or b == c or a == c:
            continue
        if k & 1:
            tris.append((a, c, b))
        else:
            tris.append((a, b, c))
    return tris


def _parse_single_model(cf: CyberfaceIff, nh: int, sec0_base: int, vram_base: int) -> IffModel | None:
    sec0 = cf.sec0
    vram = cf.vram
    if sec0_base + 0x60 > len(sec0):
        return None

    t4_off = _rel_ptr(sec0, sec0_base, 0x48)
    if t4_off <= 0 or sec0_base + t4_off + 0xB8 > len(sec0):
        return None

    dc_cnt = struct.unpack_from("<I", sec0, sec0_base + t4_off + 0x7C)[0]
    dc_off = _rel_ptr(sec0, sec0_base, t4_off + 0x80)
    t88_off = _rel_ptr(sec0, sec0_base, t4_off + 0x88)
    attr_cnt = struct.unpack_from("<I", sec0, sec0_base + t4_off + 0x98)[0]
    attr_off = _rel_ptr(sec0, sec0_base, t4_off + 0x9C)
    n_idx = struct.unpack_from("<I", sec0, sec0_base + t4_off + 0xA8)[0]
    ib_rel = struct.unpack_from("<I", sec0, sec0_base + t4_off + 0xAC)[0]

    if not (1 <= dc_cnt <= 64 and 1 <= attr_cnt <= 16 and t88_off > 0 and attr_off > 0 and n_idx >= 3):
        return None

    n_verts = struct.unpack_from("<I", sec0, sec0_base + t88_off + 12)[0]
    if not (10 <= n_verts <= 50000):
        return None

    ib_vram_off = vram_base + (ib_rel - 1 if ib_rel else 0)
    if ib_vram_off + n_idx * 2 > len(vram):
        return None

    # Parse 64-byte vertex attribute descriptors
    attr_pos_sec0 = sec0_base + attr_off
    pos_offset: Vec3 = (0.0, 50.0, 0.0)
    pos_scale: Vec3 = (70.0, 70.0, 70.0)
    uv_offset: Vec2 = (0.0, 0.0)
    uv_scale: Vec2 = (1.0, 1.0)
    norm_rel_off = -1
    uv_rel_off = -1

    for i in range(attr_cnt):
        ao = sec0_base + attr_off + i * 64
        if ao + 64 > len(sec0):
            break
        ahash = struct.unpack_from("<I", sec0, ao)[0]
        if ahash == ATTR_HASH_POS or i == 0:
            attr_pos_sec0 = ao
            pos_offset = struct.unpack_from("<3f", sec0, ao + 16)
            pos_scale = struct.unpack_from("<3f", sec0, ao + 32)
        elif ahash == ATTR_HASH_NORM:
            norm_rel_off = struct.unpack_from("<B", sec0, ao + 9)[0] * 2
        elif ahash == ATTR_HASH_UV0:
            uv_rel_off = struct.unpack_from("<B", sec0, ao + 9)[0] * 2
            uo = struct.unpack_from("<2f", sec0, ao + 16)
            us = struct.unpack_from("<2f", sec0, ao + 32)
            if abs(us[0]) > 1e-4 and abs(us[1]) > 1e-4:
                uv_offset = (float(uo[0]), float(uo[1]))
                uv_scale = (float(us[0]), float(us[1]))

    # Parse Stream 0 (and Stream 1 if split morphable head)
    s0_stride = struct.unpack_from("<I", sec0, sec0_base + t88_off + 0x28)[0]
    s0_ptr = struct.unpack_from("<I", sec0, sec0_base + t88_off + 0x30)[0]

    if s0_stride == 8:
        pos_in_sec0 = True
        pos_off = sec0_base + (t88_off + 0x30) + s0_ptr - 1
        pos_stride = 8
        s1_stride = struct.unpack_from("<I", sec0, sec0_base + t88_off + 0x70)[0]
        s1_ptr = struct.unpack_from("<I", sec0, sec0_base + t88_off + 0x78)[0]
        attr_vram_off = vram_base + s1_ptr - 1
        attr_stride = s1_stride
        if norm_rel_off < 0 or norm_rel_off + 8 > attr_stride:
            norm_rel_off = 0
        if uv_rel_off < 0 or uv_rel_off + 4 > attr_stride:
            uv_rel_off = 16
        if pos_off + n_verts * pos_stride > len(sec0) or attr_vram_off + n_verts * attr_stride > len(vram):
            return None
    else:
        pos_in_sec0 = False
        pos_off = vram_base + s0_ptr - 1
        pos_stride = s0_stride
        attr_vram_off = pos_off
        attr_stride = s0_stride
        if norm_rel_off < 0 or norm_rel_off + 8 > attr_stride:
            norm_rel_off = 8
        if uv_rel_off < 0 or uv_rel_off + 4 > attr_stride:
            uv_rel_off = 24
        if pos_off + n_verts * pos_stride > len(vram):
            return None

    # Parse draw calls & unwind triangle strips
    draw_calls: list[DrawCall] = []
    largest_dc_idx = 0
    largest_v_cnt = -1
    for i in range(dc_cnt):
        o = sec0_base + dc_off + i * 64
        if o + 64 > len(sec0):
            break
        prim, start_idx, idx_cnt, _prim_cnt, _unk, start_v, v_cnt = struct.unpack_from("<7I", sec0, o)
        part_hash = struct.unpack_from("<I", sec0, o + 56)[0]
        if start_idx + idx_cnt > n_idx:
            continue
        idxs = struct.unpack_from(f"<{idx_cnt}H", vram, ib_vram_off + start_idx * 2)
        tris = _unwind_strip(idxs) if prim == 5 else [
            (idxs[k], idxs[k + 1], idxs[k + 2]) for k in range(0, len(idxs) - 2, 3)
        ]
        mat = PART_HASH_MATERIAL.get(part_hash, f"Part_{i}")
        if v_cnt > largest_v_cnt:
            largest_v_cnt = v_cnt
            largest_dc_idx = len(draw_calls)
        draw_calls.append(
            DrawCall(
                index=i,
                part_hash=part_hash,
                material=mat,
                prim_type=prim,
                start_idx=start_idx,
                idx_cnt=idx_cnt,
                start_vert=start_v,
                vert_cnt=v_cnt,
                triangles=tris,
            )
        )

    if draw_calls and not any(dc.material == "Face_Skin" for dc in draw_calls):
        draw_calls[largest_dc_idx].material = "Face_Skin"

    return IffModel(
        role="model",
        label="3D Model",
        name_hash=nh,
        sec0_base=sec0_base,
        vram_base=vram_base,
        t4_off=t4_off,
        attr_pos_sec0=attr_pos_sec0,
        pos_offset=pos_offset,
        pos_scale=pos_scale,
        n_verts=n_verts,
        n_idx=n_idx,
        ib_vram_off=ib_vram_off,
        pos_in_sec0=pos_in_sec0,
        pos_off=pos_off,
        pos_stride=pos_stride,
        attr_vram_off=attr_vram_off,
        attr_stride=attr_stride,
        norm_rel_off=norm_rel_off,
        uv_rel_off=uv_rel_off,
        uv_offset=uv_offset,
        uv_scale=uv_scale,
        draw_calls=draw_calls,
    )


def parse_iff_models(cf: CyberfaceIff) -> list[IffModel]:
    """Parse and classify all 3D head models inside a CyberfaceIff ('hihead' and 'lowhead')."""
    raw_entries = _discover_raw_models(cf)
    models: list[IffModel] = []
    for nh, s0, vr in raw_entries:
        m = _parse_single_model(cf, nh, s0, vr)
        if m is not None:
            models.append(m)

    models.sort(key=lambda m: (1 if m.pos_in_sec0 else 0, m.n_verts), reverse=True)
    for idx, m in enumerate(models):
        if idx == 0:
            m.role = "hihead"
            m.label = f"Hi-Res Head ({m.n_verts:,} verts — Close-Up & Menus)"
        elif idx == 1:
            m.role = "lowhead"
            m.label = f"In-Game Head LOD ({m.n_verts:,} verts — Gameplay Camera)"
        else:
            m.role = f"extra_{idx}"
            m.label = f"Extra Mesh #{idx} ({m.n_verts:,} verts)"
    return models


def get_model_by_role(cf: CyberfaceIff, role: str) -> IffModel | None:
    for m in parse_iff_models(cf):
        if m.role == role:
            return m
    return None


def read_model_arrays(cf: CyberfaceIff, model: IffModel) -> tuple[list[Vec3], list[Vec3], list[Vec2]]:
    """Read (positions, normals, uvs) in native NBA 2K14 coordinates."""
    n = model.n_verts
    src_pos = cf.sec0 if model.pos_in_sec0 else cf.vram
    ox, oy, oz = model.pos_offset
    sx, sy, sz = model.pos_scale
    uox, uoy = model.uv_offset
    usx, usy = model.uv_scale
    inv_32767 = 1.0 / 32767.0

    positions: list[Vec3] = []
    normals: list[Vec3] = []
    uvs: list[Vec2] = []

    p_off = model.pos_off
    p_str = model.pos_stride
    a_off = model.attr_vram_off
    a_str = model.attr_stride
    n_rel = model.norm_rel_off
    u_rel = model.uv_rel_off
    vram = cf.vram

    for i in range(n):
        ix, iy, iz = struct.unpack_from("<3h", src_pos, p_off + i * p_str)
        positions.append((ix * inv_32767 * sx + ox, iy * inv_32767 * sy + oy, iz * inv_32767 * sz + oz))

        ao = a_off + i * a_str
        nx, ny, nz = struct.unpack_from("<3h", vram, ao + n_rel)
        fx, fy, fz = nx * inv_32767, ny * inv_32767, nz * inv_32767
        nl = math.sqrt(fx * fx + fy * fy + fz * fz)
        if nl > 1e-6:
            normals.append((fx / nl, fy / nl, fz / nl))
        else:
            normals.append((0.0, 1.0, 0.0))

        iu, iv = struct.unpack_from("<2h", vram, ao + u_rel)
        uvs.append((iu * inv_32767 * usx + uox, iv * inv_32767 * usy + uoy))

    return positions, normals, uvs


def recompute_smooth_normals(positions: list[Vec3], draw_calls: list[DrawCall]) -> list[Vec3]:
    """Compute area-weighted smooth vertex normals across all triangles for crisp in-game lighting."""
    n = len(positions)
    ax = [0.0] * n
    ay = [0.0] * n
    az = [0.0] * n

    for dc in draw_calls:
        for i0, i1, i2 in dc.triangles:
            p0x, p0y, p0z = positions[i0]
            p1x, p1y, p1z = positions[i1]
            p2x, p2y, p2z = positions[i2]
            ux, uy, uz = p1x - p0x, p1y - p0y, p1z - p0z
            vx, vy, vz = p2x - p0x, p2y - p0y, p2z - p0z
            fnx = uy * vz - uz * vy
            fny = uz * vx - ux * vz
            fnz = ux * vy - uy * vx
            ax[i0] += fnx; ay[i0] += fny; az[i0] += fnz
            ax[i1] += fnx; ay[i1] += fny; az[i1] += fnz
            ax[i2] += fnx; ay[i2] += fny; az[i2] += fnz

    out: list[Vec3] = []
    for i in range(n):
        nx, ny, nz = ax[i], ay[i], az[i]
        l = math.sqrt(nx * nx + ny * ny + nz * nz)
        if l > 1e-9:
            out.append((nx / l, ny / l, nz / l))
        else:
            out.append((0.0, 1.0, 0.0))
    return out


def _clamp_i16(v: float) -> int:
    iv = int(round(v))
    if iv > 32767:
        return 32767
    if iv < -32767:
        return -32767
    return iv


def write_model_positions(
    cf: CyberfaceIff,
    model: IffModel,
    new_positions: list[Vec3],
    *,
    recompute_normals: bool = True,
) -> dict[str, Any]:
    """
    Quantize and inject new_positions (native NBA 2K14 coordinates) back into cf.sec0 (hihead)
    or cf.vram (lowhead), auto-expanding pos_scale if needed, and updating smooth vertex normals.
    """
    n = model.n_verts
    if len(new_positions) != n:
        raise ValueError(f"Vertex count mismatch for {model.role}: expected {n}, got {len(new_positions)}.")

    ox, oy, oz = model.pos_offset
    sx, sy, sz = model.pos_scale
    cur_scale = max(abs(sx), abs(sy), abs(sz), 1e-4)

    max_abs = 0.0
    for x, y, z in new_positions:
        dx = abs(x - ox)
        dy = abs(y - oy)
        dz = abs(z - oz)
        if dx > max_abs:
            max_abs = dx
        if dy > max_abs:
            max_abs = dy
        if dz > max_abs:
            max_abs = dz

    scale_expanded = False
    if max_abs > cur_scale * 0.96:
        new_s = max_abs * 1.08
        sx = sy = sz = new_s
        inv_s = 1.0 / new_s
        struct.pack_into("<3f", cf.sec0, model.attr_pos_sec0 + 32, new_s, new_s, new_s)
        struct.pack_into("<3f", cf.sec0, model.attr_pos_sec0 + 48, inv_s, inv_s, inv_s)
        old_rad = struct.unpack_from("<f", cf.sec0, model.sec0_base + model.t4_off + 0x10)[0]
        if new_s > old_rad:
            struct.pack_into("<f", cf.sec0, model.sec0_base + model.t4_off + 0x10, float(new_s))
        cf.sec0_dirty = True
        scale_expanded = True

    inv_sx = 32767.0 / sx
    inv_sy = 32767.0 / sy
    inv_sz = 32767.0 / sz
    target_buf = cf.sec0 if model.pos_in_sec0 else cf.vram
    p_off = model.pos_off
    p_str = model.pos_stride

    for i, (x, y, z) in enumerate(new_positions):
        struct.pack_into(
            "<3h",
            target_buf,
            p_off + i * p_str,
            _clamp_i16((x - ox) * inv_sx),
            _clamp_i16((y - oy) * inv_sy),
            _clamp_i16((z - oz) * inv_sz),
        )
    if model.pos_in_sec0:
        cf.sec0_dirty = True

    if recompute_normals and model.norm_rel_off >= 0:
        new_norms = recompute_smooth_normals(new_positions, model.draw_calls)
        a_off = model.attr_vram_off
        a_str = model.attr_stride
        n_rel = model.norm_rel_off
        for i, (nx, ny, nz) in enumerate(new_norms):
            struct.pack_into(
                "<3h",
                cf.vram,
                a_off + i * a_str + n_rel,
                _clamp_i16(nx * 32767.0),
                _clamp_i16(ny * 32767.0),
                _clamp_i16(nz * 32767.0),
            )

    return {
        "role": model.role,
        "verts_updated": n,
        "scale_expanded": scale_expanded,
        "recomputed_normals": recompute_normals,
    }


def write_model_uvs(
    cf: CyberfaceIff,
    model: IffModel,
    new_uvs: list[Vec2],
    *,
    orig_uvs: list[Vec2] | None = None,
) -> dict[str, Any]:
    """
    Quantize and inject edited UV0 coordinates (DirectX space: u in [0,1], v=0 top..1 bottom)
    back into cf.vram for hihead or lowhead. Only touches vertices whose UV actually changed.
    """
    n = model.n_verts
    if len(new_uvs) != n:
        raise ValueError(f"UV count mismatch for {model.role}: expected {n}, got {len(new_uvs)}.")
    if model.uv_rel_off < 0:
        return {"uvs_updated": 0, "max_uv_delta": 0.0}

    if orig_uvs is None:
        _, _, orig_uvs = read_model_arrays(cf, model)

    a_off = model.attr_vram_off
    a_str = model.attr_stride
    u_rel = model.uv_rel_off
    uox, uoy = model.uv_offset
    usx, usy = model.uv_scale
    inv_usx = 32767.0 / (usx if abs(usx) > 1e-4 else 1.0)
    inv_usy = 32767.0 / (usy if abs(usy) > 1e-4 else 1.0)

    updated = 0
    max_delta = 0.0
    for i, ((nu, nv), (ou, ov)) in enumerate(zip(new_uvs, orig_uvs)):
        d = math.hypot(nu - ou, nv - ov)
        if d > max_delta:
            max_delta = d
        if d > 5e-4:
            cu = max(0.0, min(1.0, nu))
            cv = max(0.0, min(1.0, nv))
            struct.pack_into(
                "<2h",
                cf.vram,
                a_off + i * a_str + u_rel,
                _clamp_i16((cu - uox) * inv_usx),
                _clamp_i16((cv - uoy) * inv_usy),
            )
            updated += 1

    return {"uvs_updated": updated, "max_uv_delta": round(max_delta, 4)}


def export_model_to_obj_and_mtl(
    cf: CyberfaceIff,
    model: IffModel,
    *,
    mtl_filename: str,
    face_tex_filename: str = "face_diffuse.png",
    hair_tex_filename: str | None = None,
) -> tuple[str, str]:
    """
    Export a single NBA 2K14 3D head model to standard Wavefront .OBJ + .MTL for Blender 3.x / 4.x / 5.x.
    Exports as ONE unified mesh object so Blender preserves exact vertex indices 100%.
    """
    positions, normals, uvs = read_model_arrays(cf, model)

    obj_lines: list[str] = [
        f"# NBA 2K14 Cyberface 3D Model ({model.role}) exported by NBA 2K14 Studio",
        f"# NBA2K14_ROLE {model.role}",
        f"# NBA2K14_VERTS {model.n_verts}",
        "# NBA2K14_SPACE centered_dm",
        "# BLENDER TIP: Move/Sculpt vertices freely, but DO NOT add/delete vertices (no Remesh/Dyntopo/Subdivide).",
        f"mtllib {mtl_filename}",
        f"o NBA2K14_{model.role}",
    ]

    inv_s = 1.0 / BLENDER_SCALE
    for x, y, z in positions:
        obj_lines.append(f"v {x * inv_s:.6f} {(y - BLENDER_CENTER_Y) * inv_s:.6f} {z * inv_s:.6f}")

    # DirectX V=0 top -> OBJ/Blender V=1 top
    for u, v in uvs:
        obj_lines.append(f"vt {u:.6f} {1.0 - v:.6f}")

    for nx, ny, nz in normals:
        obj_lines.append(f"vn {nx:.5f} {ny:.5f} {nz:.5f}")

    used_mats: list[str] = []
    for dc in model.draw_calls:
        if not dc.triangles:
            continue
        if dc.material not in used_mats:
            used_mats.append(dc.material)
        obj_lines.append(f"usemtl {dc.material}")
        obj_lines.append("s 1")
        for a, b, c in dc.triangles:
            a1, b1, c1 = a + 1, b + 1, c + 1
            obj_lines.append(f"f {a1}/{a1}/{a1} {b1}/{b1}/{b1} {c1}/{c1}/{c1}")

    mtl_lines: list[str] = [
        "# NBA 2K14 Cyberface Materials for Blender",
        "",
        "newmtl Face_Skin",
        "Kd 1.000 1.000 1.000",
        "Ks 0.080 0.080 0.080",
        "Ns 24.0",
        f"map_Kd {face_tex_filename}",
        "",
        "newmtl Headband",
        "Kd 0.220 0.240 0.300",
        "Ks 0.050 0.050 0.050",
        "Ns 10.0",
        "",
        "newmtl Eyes",
        "Kd 0.920 0.920 0.920",
        "Ks 0.600 0.600 0.600",
        "Ns 96.0",
        "",
        "newmtl Mouth_Teeth",
        "Kd 0.780 0.500 0.480",
        "Ks 0.150 0.150 0.150",
        "Ns 32.0",
    ]
    for m in used_mats:
        if m not in ("Face_Skin", "Headband", "Eyes", "Mouth_Teeth"):
            if hair_tex_filename:
                mtl_lines += [
                    "",
                    f"newmtl {m}",
                    "Kd 1.000 1.000 1.000",
                    "Ks 0.100 0.100 0.100",
                    "Ns 28.0",
                    f"map_Kd {hair_tex_filename}",
                    f"map_d {hair_tex_filename}",
                ]
            else:
                mtl_lines += [
                    "",
                    f"newmtl {m}",
                    "Kd 0.140 0.120 0.110",
                    "Ks 0.080 0.080 0.080",
                    "Ns 20.0",
                ]

    return "\n".join(obj_lines) + "\n", "\n".join(mtl_lines) + "\n"


def export_blender_zip(
    cf: CyberfaceIff,
    base_name: str,
    *,
    custom_face_img: Image.Image | None = None,
    custom_hair_img: Image.Image | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """
    Bundle hihead.obj + lowhead.obj + .mtl + face_diffuse.png (+ hair_diffuse.png if 3D hair exists)
    + README_BLENDER.txt into a .zip.
    """
    models = parse_iff_models(cf)
    if not models:
        raise ValueError("No 3D head models (0xE26C9B5D) found inside this .iff file.")

    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", base_name.strip() or "nba2k14_head").strip("_") or "nba2k14_head"
    face_img = custom_face_img if custom_face_img is not None else cf.extract_role_image("face_diffuse")
    if face_img is None:
        face_img = Image.new("RGB", (512, 512), (185, 145, 115))
    else:
        face_img = face_img.convert("RGB")

    face_buf = io.BytesIO()
    face_img.save(face_buf, format="PNG")
    face_png_bytes = face_buf.getvalue()

    hair_img = custom_hair_img if custom_hair_img is not None else cf.extract_role_image("hair_diffuse")
    hair_png_bytes: bytes | None = None
    hair_tex_name: str | None = None
    if hair_img is not None:
        hair_buf = io.BytesIO()
        hair_img.convert("RGBA").save(hair_buf, format="PNG")
        hair_png_bytes = hair_buf.getvalue()
        hair_tex_name = "hair_diffuse.png"

    zip_buf = io.BytesIO()
    exported_files: list[str] = []
    model_meta: list[dict[str, Any]] = []

    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("face_diffuse.png", face_png_bytes)
        exported_files.append("face_diffuse.png")
        if hair_png_bytes is not None and hair_tex_name is not None:
            zf.writestr(hair_tex_name, hair_png_bytes)
            exported_files.append(hair_tex_name)

        for m in models:
            if m.role not in ("hihead", "lowhead"):
                continue
            obj_name = f"{slug}_{m.role}.obj"
            mtl_name = f"{slug}_{m.role}.mtl"
            obj_txt, mtl_txt = export_model_to_obj_and_mtl(
                cf,
                m,
                mtl_filename=mtl_name,
                face_tex_filename="face_diffuse.png",
                hair_tex_filename=hair_tex_name,
            )
            zf.writestr(obj_name, obj_txt.encode("utf-8"))
            zf.writestr(mtl_name, mtl_txt.encode("utf-8"))
            exported_files.extend([obj_name, mtl_name])
            model_meta.append({
                "role": m.role,
                "label": m.label,
                "obj_file": obj_name,
                "verts": m.n_verts,
                "triangles": sum(len(dc.triangles) for dc in m.draw_calls),
            })

        readme = (
            f"NBA 2K14 3D Cyberface Blender Pack ({slug})\n"
            "====================================================\n\n"
            "FILES INCLUDED:\n"
            + "\n".join(f"  - {m['obj_file']}  ({m['label']}, {m['verts']} verts)" for m in model_meta)
            + "\n  - face_diffuse.png  (skin texture automatically mapped in Blender!)\n\n"
            "HOW TO SCULPT IN BLENDER (3.x / 4.x — NO PLUGINS NEEDED):\n"
            "  1. Extract this ZIP folder on your PC.\n"
            "  2. In Blender: File -> Import -> Wavefront (.obj) -> pick *_hihead.obj.\n"
            "     (Keep default Forward: -Z, Up: Y. Switch Viewport Shading to Material Preview to see the face skin!)\n"
            "  3. Switch to Sculpt Mode (or Edit Mode) and reshape the nose, jaw, cheeks, ears, forehead, or skull.\n"
            "     IMPORTANT: Use Grab / Smooth / Inflate / Elastic Deform / Move — DO NOT add or delete vertices\n"
            "     (keep Dyntopo OFF and do not Remesh or Subdivide) so facial animations & UVs stay 100% intact!\n"
            "     TIP: In Edit Mode -> Material Properties, you can select 'Headband' and press H to hide it while sculpting.\n"
            "  4. Export: File -> Export -> Wavefront (.obj) -> save as your_sculpt_hihead.obj.\n"
            "     (Keep default Forward: -Z, Up: Y.)\n"
            "  5. Upload your sculpted .obj in NBA 2K14 Studio -> Face Studio -> Optional 3D Head Model.\n"
            "     - You only HAVE to sculpt *_hihead.obj: Studio can auto-sync the In-Game Low-LOD head automatically!\n"
            "     - Or sculpt & upload *_lowhead.obj too for full manual control.\n"
            "     - Studio ALWAYS writes a brand-new pngXXXX.iff (e.g. png9001.iff), so the base player is NEVER overwritten!\n"
        )
        zf.writestr("README_BLENDER.txt", readme.encode("utf-8"))
        exported_files.append("README_BLENDER.txt")

    return zip_buf.getvalue(), {"slug": slug, "files": exported_files, "models": model_meta}


def parse_obj_mesh(obj_text: str) -> tuple[list[Vec3], dict[int, list[Vec2]], dict[str, Any]]:
    """
    Parse Wavefront .OBJ vertex positions ('v x y z') and per-vertex UV coordinates
    ('vt u v' mapped through 'f v/vt/...') in exact file order, auto-converting
    centered Blender decimeters back into native NBA 2K14 coordinates and flipping
    OBJ V=1-top back to DirectX V=0-top.
    """
    verts: list[Vec3] = []
    uvs_raw: list[Vec2] = []
    vt_by_vidx: dict[int, list[Vec2]] = defaultdict(list)
    declared_space: str | None = None
    declared_role: str | None = None

    for line in obj_text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            if "NBA2K14_SPACE" in s:
                parts = s.split()
                if len(parts) >= 3:
                    declared_space = parts[2].strip().lower()
            elif "NBA2K14_ROLE" in s:
                parts = s.split()
                if len(parts) >= 3:
                    declared_role = parts[2].strip().lower()
            continue
        if s.startswith("v "):
            parts = s.split()
            if len(parts) >= 4:
                verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif s.startswith("vt "):
            parts = s.split()
            if len(parts) >= 3:
                # OBJ/Blender V=1 top -> DirectX V=0 top
                uvs_raw.append((float(parts[1]), 1.0 - float(parts[2])))
        elif s.startswith("f ") and uvs_raw:
            n_v = len(verts)
            n_vt = len(uvs_raw)
            for tok in s.split()[1:]:
                if "/" not in tok:
                    continue
                sub = tok.split("/")
                if len(sub) < 2 or not sub[0] or not sub[1]:
                    continue
                vi = int(sub[0])
                ti = int(sub[1])
                vi = (vi - 1) if vi > 0 else (n_v + vi)
                ti = (ti - 1) if ti > 0 else (n_vt + ti)
                if 0 <= vi < n_v and 0 <= ti < n_vt:
                    uv = uvs_raw[ti]
                    cur = vt_by_vidx[vi]
                    if not cur or all(abs(uv[0] - c[0]) > 1e-6 or abs(uv[1] - c[1]) > 1e-6 for c in cur):
                        cur.append(uv)

    if not verts:
        raise ValueError("No vertices ('v x y z') found in uploaded .OBJ file.")

    min_y = min(v[1] for v in verts)
    max_y = max(v[1] for v in verts)
    y_mid = 0.5 * (min_y + max_y)
    height = max_y - min_y

    if declared_space == "raw_2k" or (y_mid > 30.0 and height > 12.0):
        space = "raw_2k"
        native = verts
    else:
        space = "centered_dm"
        native = [
            (x * BLENDER_SCALE, y * BLENDER_SCALE + BLENDER_CENTER_Y, z * BLENDER_SCALE)
            for (x, y, z) in verts
        ]

    bmin = [round(min(v[c] for v in native), 3) for c in range(3)]
    bmax = [round(max(v[c] for v in native), 3) for c in range(3)]

    return native, dict(vt_by_vidx), {
        "vertex_count": len(native),
        "uv_count": len(uvs_raw),
        "detected_space": space,
        "declared_role": declared_role,
        "bbox_min": bmin,
        "bbox_max": bmax,
    }


def parse_obj_vertices(obj_text: str) -> tuple[list[Vec3], dict[str, Any]]:
    """Backwards-compatible wrapper returning only vertex positions and metadata."""
    native, _, info = parse_obj_mesh(obj_text)
    return native, info


def _resolve_obj_uvs(vt_by_vidx: dict[int, list[Vec2]], orig_uvs: list[Vec2]) -> list[Vec2]:
    """Resolve per-vertex UVs from OBJ face references against the base model's original UVs."""
    if not vt_by_vidx:
        return list(orig_uvs)
    out: list[Vec2] = []
    for i, ou in enumerate(orig_uvs):
        cands = vt_by_vidx.get(i)
        if not cands:
            out.append(ou)
        elif len(cands) == 1:
            out.append(cands[0])
        else:
            best = min(cands, key=lambda c: (c[0] - ou[0]) ** 2 + (c[1] - ou[1]) ** 2)
            out.append(best)
    return out


def _uv_stats(new_uvs: list[Vec2], orig_uvs: list[Vec2]) -> tuple[float, float]:
    n = len(orig_uvs)
    max_d = 0.0
    moved = 0
    for (nu, nv), (ou, ov) in zip(new_uvs, orig_uvs):
        d = math.hypot(nu - ou, nv - ov)
        if d > max_d:
            max_d = d
        if d > 5e-4:
            moved += 1
    return max_d, (moved * 100.0 / n if n else 0.0)


def _displacement_stats(a: list[Vec3], b: list[Vec3]) -> tuple[float, float, float]:
    n = len(a)
    max_d = 0.0
    sum_d = 0.0
    moved = 0
    for (ax, ay, az), (bx, by, bz) in zip(a, b):
        dx, dy, dz = ax - bx, ay - by, az - bz
        d = math.sqrt(dx * dx + dy * dy + dz * dz)
        if d > max_d:
            max_d = d
        sum_d += d
        if d > 0.02:
            moved += 1
    return max_d, (sum_d / n if n else 0.0), (moved * 100.0 / n if n else 0.0)


def inspect_obj_against_iff(
    cf: CyberfaceIff,
    obj_text: str,
    expected_role: str | None = None,
) -> dict[str, Any]:
    """Validate an uploaded .OBJ against the selected base .iff and compute sculpt & UV stats."""
    models = parse_iff_models(cf)
    if not models:
        raise ValueError("Base .iff contains no 3D head models.")

    native_verts, vt_by_vidx, info = parse_obj_mesh(obj_text)
    n_obj = len(native_verts)

    matched: IffModel | None = None
    if expected_role:
        matched = next((m for m in models if m.role == expected_role), None)
        if matched and matched.n_verts != n_obj:
            other = next((m for m in models if m.n_verts == n_obj), None)
            hint = f" (Hint: this .OBJ matches '{other.role}' with {other.n_verts:,} verts!)" if other else ""
            return {
                "ok": False,
                "error": (
                    f"Vertex count mismatch for {expected_role}: base head has {matched.n_verts:,} vertices, "
                    f"but uploaded .OBJ has {n_obj:,} vertices.{hint} "
                    "Make sure you did not add/delete vertices (Dyntopo/Remesh/Subdivide OFF) in Blender."
                ),
                "expected_verts": matched.n_verts,
                "uploaded_verts": n_obj,
                "detected_role": other.role if other else None,
            }
    else:
        matched = next((m for m in models if m.n_verts == n_obj), None)
        if matched is None:
            choices = ", ".join(f"{m.role}={m.n_verts:,}" for m in models if m.role in ("hihead", "lowhead"))
            return {
                "ok": False,
                "error": (
                    f"Uploaded .OBJ has {n_obj:,} vertices, which does not match this base head ({choices}). "
                    "Make sure you selected the same Base Headshape you exported from, and kept vertex count unchanged in Blender."
                ),
                "uploaded_verts": n_obj,
            }

    assert matched is not None
    orig_pos, _, orig_uvs = read_model_arrays(cf, matched)
    max_delta, mean_delta, moved_pct = _displacement_stats(native_verts, orig_pos)
    resolved_uvs = _resolve_obj_uvs(vt_by_vidx, orig_uvs)
    max_uv_delta, moved_uv_pct = _uv_stats(resolved_uvs, orig_uvs)

    return {
        "ok": True,
        "role": matched.role,
        "label": matched.label,
        "verts": n_obj,
        "detected_space": info["detected_space"],
        "max_displacement": round(max_delta, 3),
        "avg_displacement": round(mean_delta, 3),
        "moved_vertices_pct": round(moved_pct, 1),
        "max_uv_delta": round(max_uv_delta, 4),
        "moved_uvs_pct": round(moved_uv_pct, 1),
    }


def _model_face_skin_verts(model: IffModel) -> set[int]:
    skin_vs: set[int] = set()
    for dc in model.draw_calls:
        if dc.material == "Face_Skin":
            for a, b, c in dc.triangles:
                skin_vs.add(a)
                skin_vs.add(b)
                skin_vs.add(c)
    return skin_vs if skin_vs else set(range(model.n_verts))


def _transfer_sculpt_deltas(
    orig_hi: list[Vec3],
    new_hi: list[Vec3],
    orig_low: list[Vec3],
    k: int = 4,
) -> list[Vec3]:
    """
    Smoothly transfer 3D vertex sculpt displacements (new_hi - orig_hi) onto the
    Low-LOD head mesh via spatial-hashed inverse-distance weighted k-NN (pure Python, ~15ms).
    """
    deltas_hi = [
        (nh[0] - oh[0], nh[1] - oh[1], nh[2] - oh[2])
        for oh, nh in zip(orig_hi, new_hi)
    ]
    if max((abs(d[0]) + abs(d[1]) + abs(d[2]) for d in deltas_hi), default=0.0) < 1e-5:
        return list(orig_low)

    # Spatial hash grid (cell = 2.0 cm) for fast O(1) neighbor lookup
    cell_sz = 2.0
    inv_cell = 1.0 / cell_sz
    grid: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for idx, (hx, hy, hz) in enumerate(orig_hi):
        grid[(int(math.floor(hx * inv_cell)), int(math.floor(hy * inv_cell)), int(math.floor(hz * inv_cell)))].append(idx)

    out: list[Vec3] = []
    for lx, ly, lz in orig_low:
        cx = int(math.floor(lx * inv_cell))
        cy = int(math.floor(ly * inv_cell))
        cz = int(math.floor(lz * inv_cell))

        cands: list[int] = []
        for rad in (1, 2):
            cands.clear()
            for dx in range(-rad, rad + 1):
                for dy in range(-rad, rad + 1):
                    for dz in range(-rad, rad + 1):
                        bucket = grid.get((cx + dx, cy + dy, cz + dz))
                        if bucket:
                            cands.extend(bucket)
            if len(cands) >= k:
                break
        if len(cands) < k:
            cands = list(range(len(orig_hi)))

        dists: list[tuple[float, int]] = []
        for idx in cands:
            hx, hy, hz = orig_hi[idx]
            d2 = (lx - hx) ** 2 + (ly - hy) ** 2 + (lz - hz) ** 2
            dists.append((d2, idx))
        dists.sort(key=lambda t: t[0])

        w_sum = 0.0
        tx = ty = tz = 0.0
        for d2, idx in dists[:k]:
            w = 1.0 / (math.sqrt(d2) + 0.05)
            ddx, ddy, ddz = deltas_hi[idx]
            tx += ddx * w
            ty += ddy * w
            tz += ddz * w
            w_sum += w
        inv_w = 1.0 / w_sum if w_sum > 0 else 0.0
        out.append((lx + tx * inv_w, ly + ty * inv_w, lz + tz * inv_w))

    return out


def _transfer_uv_deltas(
    orig_hi_pos: list[Vec3],
    orig_hi_uv: list[Vec2],
    new_hi_uv: list[Vec2],
    hi_skin_verts: set[int],
    orig_lo_pos: list[Vec3],
    orig_lo_uv: list[Vec2],
    lo_skin_verts: set[int],
    k: int = 4,
) -> list[Vec2]:
    """
    Smoothly transfer Face_Skin UV edits from Hi-Res Head onto Low-LOD Head
    so texture alignment matches in both close-ups and gameplay camera.
    """
    skin_list = sorted(hi_skin_verts)
    if not skin_list:
        return list(orig_lo_uv)

    deltas_hi = {
        idx: (new_hi_uv[idx][0] - orig_hi_uv[idx][0], new_hi_uv[idx][1] - orig_hi_uv[idx][1])
        for idx in skin_list
    }
    if max((abs(du) + abs(dv) for du, dv in deltas_hi.values()), default=0.0) < 5e-4:
        return list(orig_lo_uv)

    cell_sz = 2.0
    inv_cell = 1.0 / cell_sz
    grid: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for idx in skin_list:
        hx, hy, hz = orig_hi_pos[idx]
        grid[(int(math.floor(hx * inv_cell)), int(math.floor(hy * inv_cell)), int(math.floor(hz * inv_cell)))].append(idx)

    out = list(orig_lo_uv)
    for li in lo_skin_verts:
        lx, ly, lz = orig_lo_pos[li]
        cx = int(math.floor(lx * inv_cell))
        cy = int(math.floor(ly * inv_cell))
        cz = int(math.floor(lz * inv_cell))

        cands: list[int] = []
        for rad in (1, 2):
            cands.clear()
            for dx in range(-rad, rad + 1):
                for dy in range(-rad, rad + 1):
                    for dz in range(-rad, rad + 1):
                        bucket = grid.get((cx + dx, cy + dy, cz + dz))
                        if bucket:
                            cands.extend(bucket)
            if len(cands) >= k:
                break
        if len(cands) < k:
            cands = skin_list

        dists: list[tuple[float, int]] = []
        for idx in cands:
            hx, hy, hz = orig_hi_pos[idx]
            d2 = (lx - hx) ** 2 + (ly - hy) ** 2 + (lz - hz) ** 2
            dists.append((d2, idx))
        dists.sort(key=lambda t: t[0])

        w_sum = 0.0
        tu = tv = 0.0
        for d2, idx in dists[:k]:
            w = 1.0 / (math.sqrt(d2) + 0.05)
            du, dv = deltas_hi[idx]
            tu += du * w
            tv += dv * w
            w_sum += w
        inv_w = 1.0 / w_sum if w_sum > 0 else 0.0
        ou, ov = orig_lo_uv[li]
        out[li] = (
            max(0.0, min(1.0, ou + tu * inv_w)),
            max(0.0, min(1.0, ov + tv * inv_w)),
        )
    return out


def inject_meshes_into_iff(
    cf: CyberfaceIff,
    *,
    hihead_obj: str | None = None,
    lowhead_obj: str | None = None,
    auto_sync_lowhead: bool = True,
    recompute_normals: bool = True,
) -> dict[str, Any]:
    """
    Inject custom sculpted .OBJ meshes (3D positions AND edited UVs) into an open CyberfaceIff.
    - If hihead_obj is supplied and lowhead_obj is NOT supplied (and auto_sync_lowhead=True),
      automatically transfers both the 3D sculpt AND Face_Skin UV edits onto the In-Game Low-LOD head!
    """
    models = parse_iff_models(cf)
    by_role = {m.role: m for m in models}
    applied: list[dict[str, Any]] = []

    m_hi: IffModel | None = None
    orig_hi_pos: list[Vec3] | None = None
    new_hi_pos: list[Vec3] | None = None
    orig_hi_uv: list[Vec2] | None = None
    new_hi_uv: list[Vec2] | None = None

    if hihead_obj:
        m_hi = by_role.get("hihead")
        if m_hi is None:
            raise ValueError("Selected base .iff does not contain a Hi-Res Head ('hihead') model.")
        orig_hi_pos, _, orig_hi_uv = read_model_arrays(cf, m_hi)
        new_hi_pos, vt_by_vidx, info = parse_obj_mesh(hihead_obj)
        if len(new_hi_pos) != m_hi.n_verts:
            raise ValueError(
                f"Hi-Res Head .OBJ vertex count mismatch: expected {m_hi.n_verts:,} verts, got {len(new_hi_pos):,} verts. "
                "Make sure you exported from this same Base Headshape and did not add/delete vertices in Blender."
            )
        res = write_model_positions(cf, m_hi, new_hi_pos, recompute_normals=recompute_normals)
        new_hi_uv = _resolve_obj_uvs(vt_by_vidx, orig_hi_uv)
        uv_res = write_model_uvs(cf, m_hi, new_hi_uv, orig_uvs=orig_hi_uv)
        max_d, _, _ = _displacement_stats(new_hi_pos, orig_hi_pos)
        res["detected_space"] = info["detected_space"]
        res["max_displacement"] = round(max_d, 3)
        res.update(uv_res)
        applied.append(res)

    if lowhead_obj:
        m_lo = by_role.get("lowhead")
        if m_lo is None:
            raise ValueError("Selected base .iff does not contain an In-Game Low-LOD Head ('lowhead') model.")
        orig_lo_pos, _, orig_lo_uv = read_model_arrays(cf, m_lo)
        new_lo_pos, vt_by_vidx, info = parse_obj_mesh(lowhead_obj)
        if len(new_lo_pos) != m_lo.n_verts:
            raise ValueError(
                f"In-Game Low-LOD .OBJ vertex count mismatch: expected {m_lo.n_verts:,} verts, got {len(new_lo_pos):,} verts. "
                "Make sure you exported from this same Base Headshape and did not add/delete vertices in Blender."
            )
        res = write_model_positions(cf, m_lo, new_lo_pos, recompute_normals=recompute_normals)
        new_lo_uv = _resolve_obj_uvs(vt_by_vidx, orig_lo_uv)
        uv_res = write_model_uvs(cf, m_lo, new_lo_uv, orig_uvs=orig_lo_uv)
        max_d, _, _ = _displacement_stats(new_lo_pos, orig_lo_pos)
        res["detected_space"] = info["detected_space"]
        res["max_displacement"] = round(max_d, 3)
        res.update(uv_res)
        applied.append(res)
    elif auto_sync_lowhead and m_hi is not None and orig_hi_pos is not None and new_hi_pos is not None and "lowhead" in by_role:
        m_lo = by_role["lowhead"]
        orig_lo_pos, _, orig_lo_uv = read_model_arrays(cf, m_lo)
        synced_lo_pos = _transfer_sculpt_deltas(orig_hi_pos, new_hi_pos, orig_lo_pos)
        res = write_model_positions(cf, m_lo, synced_lo_pos, recompute_normals=recompute_normals)
        uv_res = {"uvs_updated": 0, "max_uv_delta": 0.0}
        if orig_hi_uv is not None and new_hi_uv is not None:
            synced_lo_uv = _transfer_uv_deltas(
                orig_hi_pos, orig_hi_uv, new_hi_uv, _model_face_skin_verts(m_hi),
                orig_lo_pos, orig_lo_uv, _model_face_skin_verts(m_lo),
            )
            uv_res = write_model_uvs(cf, m_lo, synced_lo_uv, orig_uvs=orig_lo_uv)
        max_d, _, _ = _displacement_stats(synced_lo_pos, orig_lo_pos)
        res["auto_synced_from_hihead"] = True
        res["max_displacement"] = round(max_d, 3)
        res.update(uv_res)
        applied.append(res)

    return {"applied": applied}


def summarize_iff_models(cf: CyberfaceIff) -> list[dict[str, Any]]:
    """Compact JSON summary of 3D head models inside a CyberfaceIff for the UI."""
    out: list[dict[str, Any]] = []
    for m in parse_iff_models(cf):
        if m.role not in ("hihead", "lowhead"):
            continue
        out.append({
            "role": m.role,
            "label": m.label,
            "verts": m.n_verts,
            "triangles": sum(len(dc.triangles) for dc in m.draw_calls),
            "parts": len(m.draw_calls),
        })
    return out
