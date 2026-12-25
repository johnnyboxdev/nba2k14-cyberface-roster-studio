"""
NBA 2K14 Jukebox / Soundtrack Engine & Song Vault.

Reads, backs up, hides/mutes, swaps, and patches custom tracks inside NBA 2K14's
`jukeboxmusic.bin` (chunked XAudio2 xWMA / WMAv2 archive) without ever shifting
chunk file offsets or corrupting playback.

Chunk layout inside `jukeboxmusic.bin` (verified against NBA 2K13/2K14 retail):
  +0x00 (4B) : Magic 0xD2BEA169 LE (`b"\\x69\\xa1\\xbe\\xd2"`)
  +0x04 (4B) : Channels (uint32 LE, typically 2)
  +0x08 (4B) : BlockAlign (uint32 LE, bytes per WMAv2 packet, e.g. 1485 / 2230 / 4459)
  +0x0C (4B) : PacketCount (uint32 LE, typically 10, fewer on the final chunk of a song)
  +0x10 (4B) : SampleRate (uint32 LE, typically 44100)
  +0x14 (4B) : TotalDecodedBytes (uint32 LE — MUST equal the last entry of this chunk's dpds)
  +0x24 (4B) : ChunkID (uint32 LE — resets to 0 at the start of every song)
  +0x38      : Partial `dpds` table (PacketCount * uint32 LE, relative to start of this chunk)
  +0x38 + 4*PacketCount : Raw WMAv2 packet data (PacketCount * BlockAlign bytes)
"""
from __future__ import annotations

import array
import io
import json
import math
import os
import shutil
import stat
import struct
import subprocess
import tempfile
import time
import urllib.request
import uuid
import wave
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def _ensure_writable(path: Path) -> None:
    """Clear Windows Read-Only attribute on a file if set so r+b writes succeed."""
    if not path.exists():
        return
    try:
        mode = path.stat().st_mode
        if not (mode & stat.S_IWRITE):
            os.chmod(path, mode | stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass
    if os.name == "nt":
        try:
            subprocess.run(["attrib", "-R", str(path)], capture_output=True, check=False)
        except Exception:
            pass


def _open_bin_rw(bin_path: Path):
    """Open jukeboxmusic.bin in r+b mode after clearing any Read-Only flag, with a helpful error if locked."""
    _ensure_writable(bin_path)
    try:
        return bin_path.open("r+b")
    except PermissionError as exc:
        raise PermissionError(
            f"Windows blocked writing to {bin_path.name}. "
            "1) Make sure NBA 2K14 is completely closed (check Task Manager for nba2k14.exe). "
            "2) If the game is already closed, right-click Launch_2K14_Studio.bat → 'Run as administrator' "
            "or right-click jukeboxmusic.bin → Properties → uncheck 'Read-only'."
        ) from exc

WMAENCODERS_ZIP_URL = (
    "https://github.com/MSIVST/WMAEncodeRS/releases/download/v0.6.0/WMAEncodeRS-v0.6.0-win-x64.zip"
)
WMAENCODERS_LATEST_API = "https://api.github.com/repos/MSIVST/WMAEncodeRS/releases/latest"

CHUNK_MAGIC = b"\x69\xa1\xbe\xd2"
CHUNK_HEADER_SIZE = 0x38
VALID_SAMPLE_RATES = {22050, 32000, 44100, 48000}
VALID_CHANNELS = {1, 2, 6}

# Official NBA 2K14 20-song soundtrack (used to suggest track labels matched by duration)
OFFICIAL_2K14_TRACKS: list[dict[str, Any]] = [
    {"title": "Cool 2 Be Southern", "artist": "Big K.R.I.T.", "approx_sec": 203},
    {"title": "Lost!", "artist": "Coldplay", "approx_sec": 236},
    {"title": "Paradise (On Earth)", "artist": "Cris Cab", "approx_sec": 197},
    {"title": "Get Lucky", "artist": "Daft Punk ft. Pharrell", "approx_sec": 248},
    {"title": "Started From the Bottom", "artist": "Drake", "approx_sec": 174},
    {"title": "Not Afraid", "artist": "Eminem", "approx_sec": 248},
    {"title": "Long Run", "artist": "Fly Union", "approx_sec": 225},
    {"title": "Clint Eastwood", "artist": "Gorillaz", "approx_sec": 341},
    {"title": "Radioactive", "artist": "Imagine Dragons", "approx_sec": 186},
    {"title": "Can't Stop Me", "artist": "Jadakiss", "approx_sec": 165},
    {"title": "The Ruler's Back", "artist": "Jay-Z", "approx_sec": 229},
    {"title": "Who Do We Think We Are", "artist": "John Legend ft. Rick Ross", "approx_sec": 292},
    {"title": "All of the Lights", "artist": "Kanye West", "approx_sec": 299},
    {"title": "Now or Never", "artist": "Kendrick Lamar ft. Mary J. Blige", "approx_sec": 257},
    {"title": "Can't Hold Us", "artist": "Macklemore & Ryan Lewis", "approx_sec": 258},
    {"title": "Hate Me Now", "artist": "Nas ft. Puff Daddy", "approx_sec": 284},
    {"title": "In the Air Tonight", "artist": "Phil Collins", "approx_sec": 334},
    {"title": "Blurred Lines", "artist": "Robin Thicke ft. T.I. & Pharrell", "approx_sec": 263},
    {"title": "Elevator", "artist": "The Black Keys", "approx_sec": 224},
    {"title": "Howlin' for You", "artist": "The Black Keys", "approx_sec": 191},
]

# Typical xWMA bitrate candidates (bits/sec) supported by Microsoft xWMAEncode
XWMA_BITRATES_BY_SR: dict[int, list[int]] = {
    44100: [48000, 96000, 192000, 32000],
    48000: [48000, 64000, 96000, 160000, 192000],
    32000: [48000, 32000, 192000],
    22050: [48000, 32000, 192000],
}

# Known block_align -> preferred xWMAEncode bitrate hints for 44100 Hz stereo
BLOCK_ALIGN_BITRATE_HINT: dict[int, int] = {
    1485: 32000,
    1487: 32000,
    2230: 48000,
    2232: 48000,
    4459: 96000,
    5945: 128000,
    8917: 192000,
}


@dataclass
class JukeboxChunk:
    offset: int
    channels: int
    block_align: int
    packet_count: int
    sample_rate: int
    total_decoded_bytes: int
    chunk_id: int
    dpds_offset: int
    data_offset: int
    data_size: int
    dpds: list[int]


@dataclass
class JukeboxSongSlot:
    slot_idx: int
    chunks: list[JukeboxChunk]
    channels: int
    block_align: int
    sample_rate: int
    total_packets: int
    total_decoded_bytes: int
    active_duration_sec: float
    is_hidden: bool


# ---------------------------------------------------------------------------
# Tool Discovery
# ---------------------------------------------------------------------------

def detect_audio_tools(app_root: Path, game_dir: Path | None = None) -> dict[str, Any]:
    """Locate xWMAEncode.exe, WMAEncodeRS.exe, and ffmpeg on the user's PC."""
    tools_dir = app_root / "tools"

    xwma_candidates: list[tuple[str, Path]] = [
        ("xwmaencode", tools_dir / "xWMAEncode.exe"),
        ("xwmaencode", tools_dir / "xwmaencode.exe"),
        ("wmaencoders", tools_dir / "WMAEncodeRS.exe"),
        ("wmaencoders", tools_dir / "wmaencoders.exe"),
        ("xwmaencode", app_root / "xWMAEncode.exe"),
        ("xwmaencode", app_root / "xwmaencode.exe"),
        ("wmaencoders", app_root / "WMAEncodeRS.exe"),
        ("wmaencoders", app_root / "wmaencoders.exe"),
    ]
    if game_dir is not None:
        xwma_candidates.extend([
            ("xwmaencode", game_dir / "xWMAEncode.exe"),
            ("xwmaencode", game_dir / "xwmaencode.exe"),
            ("wmaencoders", game_dir / "WMAEncodeRS.exe"),
        ])

    # Standard DirectX SDK (June 2010) & Windows SDK paths
    if os.name == "nt":
        for prog in (os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                     os.environ.get("ProgramFiles", r"C:\Program Files")):
            for sub in (
                r"Microsoft DirectX SDK (June 2010)\Utilities\bin\x86\xWMAEncode.exe",
                r"Microsoft DirectX SDK (June 2010)\Utilities\bin\x64\xWMAEncode.exe",
            ):
                xwma_candidates.append(("xwmaencode", Path(prog) / sub))

    xwma_path: str | None = None
    encoder_kind: str | None = None
    for kind, cand in xwma_candidates:
        if cand.exists() and cand.is_file():
            xwma_path = str(cand)
            encoder_kind = kind
            break
    if not xwma_path:
        which_x = shutil.which("xWMAEncode") or shutil.which("xWMAEncode.exe") or shutil.which("xwmaencode")
        if which_x:
            xwma_path = which_x
            encoder_kind = "xwmaencode"
        else:
            which_rs = shutil.which("WMAEncodeRS") or shutil.which("WMAEncodeRS.exe") or shutil.which("wmaencoders")
            if which_rs:
                xwma_path = which_rs
                encoder_kind = "wmaencoders"

    ffmpeg_candidates: list[Path] = [
        tools_dir / "ffmpeg.exe",
        tools_dir / "ffmpeg",
        app_root / "ffmpeg.exe",
    ]
    ffmpeg_path: str | None = None
    for cand in ffmpeg_candidates:
        if cand.exists() and cand.is_file():
            ffmpeg_path = str(cand)
            break
    if not ffmpeg_path:
        which_ff = shutil.which("ffmpeg")
        if which_ff:
            ffmpeg_path = which_ff

    encoder_name = Path(xwma_path).name if xwma_path else None
    return {
        "xwma_encode": xwma_path,
        "encoder_kind": encoder_kind,
        "encoder_name": encoder_name,
        "has_xwma_encode": bool(xwma_path),
        "ffmpeg": ffmpeg_path,
        "has_ffmpeg": bool(ffmpeg_path),
        "tools_dir": str(tools_dir),
    }


# ---------------------------------------------------------------------------
# Binary Parser for jukeboxmusic.bin
# ---------------------------------------------------------------------------

def _try_parse_chunk(buf: bytes | memoryview, offset: int, file_size: int) -> JukeboxChunk | None:
    if offset + CHUNK_HEADER_SIZE > file_size:
        return None
    if buf[offset:offset + 4] != CHUNK_MAGIC:
        return None

    channels, block_align, packet_count, sample_rate, total_decoded = struct.unpack_from("<5I", buf, offset + 4)
    if channels not in VALID_CHANNELS:
        return None
    if not (128 <= block_align <= 32768):
        return None
    if not (1 <= packet_count <= 256):
        return None
    if sample_rate not in VALID_SAMPLE_RATES:
        return None

    chunk_id = struct.unpack_from("<I", buf, offset + 0x24)[0]
    if chunk_id > 50000:
        return None

    dpds_offset = offset + CHUNK_HEADER_SIZE
    dpds_bytes = packet_count * 4
    data_offset = dpds_offset + dpds_bytes
    data_size = packet_count * block_align
    if data_offset + data_size > file_size:
        return None

    dpds = list(struct.unpack_from(f"<{packet_count}I", buf, dpds_offset))
    # Sanity: non-decreasing dpds entries (allow all-zero for hidden/skipped chunks)
    prev = 0
    for val in dpds:
        if val < prev:
            return None
        prev = val

    return JukeboxChunk(
        offset=offset,
        channels=channels,
        block_align=block_align,
        packet_count=packet_count,
        sample_rate=sample_rate,
        total_decoded_bytes=total_decoded,
        chunk_id=chunk_id,
        dpds_offset=dpds_offset,
        data_offset=data_offset,
        data_size=data_size,
        dpds=dpds,
    )


def parse_jukebox_bin(bin_path: Path) -> list[JukeboxSongSlot]:
    """Scan jukeboxmusic.bin and group all validated xWMA chunks into song slots."""
    raw = bin_path.read_bytes()
    file_size = len(raw)
    mv = memoryview(raw)

    chunks: list[JukeboxChunk] = []
    pos = 0
    while pos < file_size:
        hit = raw.find(CHUNK_MAGIC, pos)
        if hit == -1:
            break
        chunk = _try_parse_chunk(mv, hit, file_size)
        if chunk is None:
            pos = hit + 4
            continue
        chunks.append(chunk)
        # Jump directly past this chunk's payload so we never match random payload bytes
        pos = chunk.data_offset + chunk.data_size

    if not chunks:
        raise ValueError(
            f"No valid NBA 2K14 xWMA audio chunks (magic 69 A1 BE D2) were found in {bin_path.name}."
        )

    # Group chunks into songs whenever chunk_id resets to 0 (or decreases)
    grouped: list[list[JukeboxChunk]] = []
    current: list[JukeboxChunk] = []
    for ch in chunks:
        if current and (ch.chunk_id == 0 or ch.chunk_id <= current[-1].chunk_id):
            grouped.append(current)
            current = [ch]
        else:
            current.append(ch)
    if current:
        grouped.append(current)

    slots: list[JukeboxSongSlot] = []
    for idx, ch_list in enumerate(grouped):
        first = ch_list[0]
        total_packets = sum(c.packet_count for c in ch_list)
        total_decoded = sum(c.total_decoded_bytes for c in ch_list)
        bytes_per_sec_pcm = max(1, first.sample_rate * first.channels * 2)
        active_sec = total_decoded / bytes_per_sec_pcm
        slots.append(JukeboxSongSlot(
            slot_idx=idx,
            chunks=ch_list,
            channels=first.channels,
            block_align=first.block_align,
            sample_rate=first.sample_rate,
            total_packets=total_packets,
            total_decoded_bytes=total_decoded,
            active_duration_sec=round(active_sec, 2),
            is_hidden=(total_decoded == 0),
        ))
    return slots


# ---------------------------------------------------------------------------
# RIFF XWMA Parser & Builder (Pure Python)
# ---------------------------------------------------------------------------

def parse_xwma_bytes(data: bytes) -> dict[str, Any]:
    """Parse a RIFF/XWMA (.xwma / .xwm) file into format header, dpds table, and raw WMA packets."""
    if len(data) < 28 or data[0:4] != b"RIFF" or data[8:12] != b"XWMA":
        raise ValueError("Not a valid RIFF XWMA file (expected 'RIFF' ... 'XWMA' header).")

    pos = 12
    fmt_info: dict[str, int] | None = None
    dpds: list[int] = []
    audio_data: bytes = b""

    while pos + 8 <= len(data):
        chunk_id = data[pos:pos + 4]
        chunk_size = struct.unpack_from("<I", data, pos + 4)[0]
        payload_start = pos + 8
        payload_end = min(len(data), payload_start + chunk_size)
        payload = data[payload_start:payload_end]

        if chunk_id == b"fmt " and len(payload) >= 16:
            fmt_tag, channels, sample_rate, avg_bps, block_align, bits_per_sample = struct.unpack_from("<HHIIHH", payload, 0)
            fmt_info = {
                "format_tag": fmt_tag,
                "channels": channels,
                "sample_rate": sample_rate,
                "avg_bytes_per_sec": avg_bps,
                "block_align": block_align,
                "bits_per_sample": bits_per_sample,
            }
        elif chunk_id == b"dpds":
            count = len(payload) // 4
            dpds = list(struct.unpack_from(f"<{count}I", payload, 0))
        elif chunk_id == b"data":
            audio_data = payload

        # RIFF chunks are word-aligned (2-byte padded if odd size)
        pos = payload_start + chunk_size + (chunk_size & 1)

    if not fmt_info:
        raise ValueError("XWMA file is missing its 'fmt ' header chunk.")
    if not dpds or not audio_data:
        raise ValueError("XWMA file is missing 'dpds' or 'data' chunks.")

    pcm_bps = max(1, fmt_info["sample_rate"] * fmt_info["channels"] * 2)
    duration_sec = dpds[-1] / pcm_bps

    return {
        "fmt": fmt_info,
        "dpds": dpds,
        "data": audio_data,
        "packet_count": len(dpds),
        "duration_sec": round(duration_sec, 2),
    }


def build_xwma_bytes(
    channels: int,
    sample_rate: int,
    block_align: int,
    dpds: list[int],
    audio_data: bytes,
    avg_bytes_per_sec: int | None = None,
) -> bytes:
    """Build a standard RIFF XWMA file from raw WMAv2 packets and a cumulative dpds table."""
    if avg_bytes_per_sec is None or avg_bytes_per_sec <= 0:
        hint_bps = BLOCK_ALIGN_BITRATE_HINT.get(block_align)
        if hint_bps:
            avg_bytes_per_sec = hint_bps // 8
        else:
            pcm_bps = max(1, sample_rate * channels * 2)
            dur = (dpds[-1] / pcm_bps) if dpds and dpds[-1] > 0 else 1.0
            avg_bytes_per_sec = max(4000, int(round(len(audio_data) / max(0.1, dur))))

    # WAVEFORMATEX (18 bytes): format_tag=0x0161 (WMAv2), channels, sr, avg_bps, block_align, bits=16, cbSize=0
    fmt_payload = struct.pack("<HHIIHHH", 0x0161, channels, sample_rate, avg_bytes_per_sec, block_align, 16, 0)
    dpds_payload = struct.pack(f"<{len(dpds)}I", *dpds) if dpds else b""

    def _riff_chunk(tag: bytes, payload: bytes) -> bytes:
        pad = b"\x00" if (len(payload) & 1) else b""
        return tag + struct.pack("<I", len(payload)) + payload + pad

    body = (
        b"XWMA"
        + _riff_chunk(b"fmt ", fmt_payload)
        + _riff_chunk(b"dpds", dpds_payload)
        + _riff_chunk(b"data", audio_data)
    )
    return b"RIFF" + struct.pack("<I", len(body)) + body


def extract_slot_as_xwma(bin_path: Path, slot: JukeboxSongSlot) -> bytes:
    """Reassemble a song slot's chunks from jukeboxmusic.bin into a standalone RIFF XWMA byte stream."""
    raw = bin_path.read_bytes()
    cum_dpds: list[int] = []
    audio_parts: list[bytes] = []
    running_base = 0

    for ch in slot.chunks:
        chunk_payload = raw[ch.data_offset:ch.data_offset + ch.data_size]
        audio_parts.append(chunk_payload)
        for rel in ch.dpds:
            cum_dpds.append(running_base + rel)
        if ch.dpds:
            running_base += ch.dpds[-1]

    # Trim trailing silent/padded packets where dpds stopped advancing
    while len(cum_dpds) > 1 and cum_dpds[-1] == cum_dpds[-2]:
        cum_dpds.pop()
    full_audio = b"".join(audio_parts)
    if cum_dpds:
        full_audio = full_audio[:len(cum_dpds) * slot.block_align]

    return build_xwma_bytes(
        channels=slot.channels,
        sample_rate=slot.sample_rate,
        block_align=slot.block_align,
        dpds=cum_dpds,
        audio_data=full_audio,
    )


# ---------------------------------------------------------------------------
# Pure-Python WAV Helpers (Inspect, Trim + Smooth Fade-Out, Resample check)
# ---------------------------------------------------------------------------

def inspect_wav_bytes(wav_bytes: bytes) -> dict[str, Any]:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        nf = wf.getnframes()
        dur = nf / max(1, sr)
    return {
        "channels": ch,
        "sample_width": sw,
        "sample_rate": sr,
        "num_frames": nf,
        "duration_sec": round(dur, 2),
    }


def trim_and_fade_wav_bytes(
    wav_bytes: bytes,
    max_duration_sec: float,
    fade_out_sec: float = 2.5,
) -> bytes:
    """Trim a 16-bit PCM WAV file to <= max_duration_sec with a smooth cosine fade-out."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        nf = wf.getnframes()
        raw_frames = wf.readframes(nf)

    if sw != 2:
        raise ValueError("WAV trimming requires 16-bit PCM WAV input.")

    max_frames = max(1, int(math.floor(max_duration_sec * sr)))
    if nf <= max_frames:
        return wav_bytes

    samples = array.array("h")
    samples.frombytes(raw_frames[:max_frames * ch * 2])

    fade_frames = min(max_frames, int(round(fade_out_sec * sr)))
    fade_start_frame = max_frames - fade_frames
    if fade_frames > 0:
        for f in range(fade_frames):
            # Smooth raised-cosine fade from 1.0 -> 0.0
            t = f / max(1, fade_frames - 1)
            gain = 0.5 * (1.0 + math.cos(math.pi * t))
            base = (fade_start_frame + f) * ch
            for c in range(ch):
                samples[base + c] = int(round(samples[base + c] * gain))

    out = io.BytesIO()
    with wave.open(out, "wb") as wout:
        wout.setnchannels(ch)
        wout.setsampwidth(2)
        wout.setframerate(sr)
        wout.writeframes(samples.tobytes())
    return out.getvalue()


def _read_pcm16_wav(wav_bytes: bytes) -> tuple[array.array, int, int]:
    """Read 16-bit PCM WAV bytes into (samples_array, sample_rate, channels)."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        nf = wf.getnframes()
        raw = wf.readframes(nf)
    if sw != 2:
        raise ValueError("Audio filler requires 16-bit PCM WAV input.")
    samples = array.array("h")
    samples.frombytes(raw)
    return samples, sr, ch


def _write_pcm16_wav(samples: array.array, sr: int, ch: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as wout:
        wout.setnchannels(ch)
        wout.setsampwidth(2)
        wout.setframerate(sr)
        wout.writeframes(samples.tobytes())
    return out.getvalue()


def _match_pcm_format(samples: array.array, sr: int, ch: int, target_sr: int, target_ch: int) -> array.array:
    """Convert mono<->stereo and resample linearly if sample rate differs."""
    cur = samples
    cur_ch = ch
    if cur_ch != target_ch:
        nf = len(cur) // max(1, cur_ch)
        conv = array.array("h", [0]) * (nf * target_ch)
        if cur_ch == 1 and target_ch == 2:
            for i in range(nf):
                v = cur[i]
                conv[i * 2] = v
                conv[i * 2 + 1] = v
        else:
            for i in range(nf):
                s = sum(cur[i * cur_ch + c] for c in range(cur_ch)) // cur_ch
                for c in range(target_ch):
                    conv[i * target_ch + c] = s
        cur = conv
        cur_ch = target_ch

    if sr != target_sr and sr > 0 and target_sr > 0:
        in_frames = len(cur) // cur_ch
        out_frames = max(1, int(round(in_frames * (target_sr / float(sr)))))
        res = array.array("h", [0]) * (out_frames * cur_ch)
        ratio = (in_frames - 1) / float(max(1, out_frames - 1))
        for i in range(out_frames):
            pos = i * ratio
            i0 = int(pos)
            i1 = min(in_frames - 1, i0 + 1)
            frac = pos - i0
            for c in range(cur_ch):
                v0 = cur[i0 * cur_ch + c]
                v1 = cur[i1 * cur_ch + c]
                res[i * cur_ch + c] = int(round(v0 + (v1 - v0) * frac))
        cur = res

    return cur


def _apply_tail_fade(samples: array.array, sr: int, ch: int, fade_sec: float) -> None:
    """Apply an in-place raised-cosine fade-out on the tail of `samples`."""
    total_frames = len(samples) // ch
    fade_frames = min(total_frames, int(round(fade_sec * sr)))
    if fade_frames <= 1:
        return
    start_f = total_frames - fade_frames
    for f in range(fade_frames):
        t = f / float(fade_frames - 1)
        gain = 0.5 * (1.0 + math.cos(math.pi * t))
        base = (start_f + f) * ch
        for c in range(ch):
            samples[base + c] = int(round(samples[base + c] * gain))


def _concat_with_crossfade(
    seg_a: array.array,
    seg_b: array.array,
    sr: int,
    ch: int,
    crossfade_sec: float = 1.4,
) -> array.array:
    """Join two PCM segments with a smooth equal-power cosine crossfade (zero clicks, zero dead air)."""
    fa = len(seg_a) // ch
    fb = len(seg_b) // ch
    xf = min(fa // 4, fb // 4, int(round(crossfade_sec * sr)))
    if xf <= 1:
        out = array.array("h", seg_a)
        out.extend(seg_b)
        return out

    # Keep non-overlapping head of A, mix overlap zone, append tail of B
    out = array.array("h", seg_a[:(fa - xf) * ch])
    overlap = array.array("h", [0]) * (xf * ch)
    a_off = (fa - xf) * ch
    for f in range(xf):
        t = f / float(xf - 1)
        # Equal-power fade curves: cos(pi/2 * t) and sin(pi/2 * t)
        g_a = math.cos(0.5 * math.pi * t)
        g_b = math.sin(0.5 * math.pi * t)
        idx = f * ch
        for c in range(ch):
            mixed = int(round(seg_a[a_off + idx + c] * g_a + seg_b[idx + c] * g_b))
            overlap[idx + c] = max(-32768, min(32767, mixed))
    out.extend(overlap)
    out.extend(seg_b[xf * ch:])
    return out


def fill_short_wav_bytes(
    primary_wav: bytes,
    target_duration_sec: float,
    *,
    fill_mode: str = "loop",
    secondary_wav: bytes | None = None,
    crossfade_sec: float = 1.4,
    fade_out_sec: float = 2.5,
) -> tuple[bytes, str]:
    """
    Eliminate trailing silence when a custom song is shorter than a fixed-length NBA 2K14 slot.

    fill_mode:
      - "loop"   : repeats the song with smooth equal-power crossfades until target_duration_sec,
                   finishing with a 2.5s cosine fade-out.
      - "mashup" : appends `secondary_wav` with a smooth 1.4s DJ crossfade (and loops if still short),
                   trimming cleanly to target_duration_sec with a 2.5s fade-out.
      - "silence": keeps original length untouched.

    Returns (result_wav_bytes, action_tag) where action_tag is "unchanged" | "looped" | "mashup".
    """
    mode = (fill_mode or "silence").strip().lower()
    if mode not in ("loop", "mashup"):
        return primary_wav, "unchanged"

    p_samples, sr, ch = _read_pcm16_wav(primary_wav)
    p_dur = (len(p_samples) // ch) / float(max(1, sr))
    target_frames = max(1, int(math.floor(target_duration_sec * sr)))

    # If already within 2.5s of slot capacity, no filler needed
    if p_dur >= target_duration_sec - 2.5:
        return primary_wav, "unchanged"

    if mode == "mashup" and secondary_wav is not None:
        s_raw, s_sr, s_ch = _read_pcm16_wav(secondary_wav)
        s_samples = _match_pcm_format(s_raw, s_sr, s_ch, sr, ch)
        combined = _concat_with_crossfade(p_samples, s_samples, sr, ch, crossfade_sec=crossfade_sec)
        # If 2 songs combined are STILL shorter than the slot, loop cleanly until full
        turn = 0
        while (len(combined) // ch) < target_frames and turn < 6:
            nxt = p_samples if (turn % 2 == 0) else s_samples
            combined = _concat_with_crossfade(combined, nxt, sr, ch, crossfade_sec=crossfade_sec)
            turn += 1
        if (len(combined) // ch) > target_frames:
            combined = combined[:target_frames * ch]
        _apply_tail_fade(combined, sr, ch, fade_out_sec)
        return _write_pcm16_wav(combined, sr, ch), "mashup"

    # Default "loop" mode (or mashup fallback if no 2nd track available)
    combined = array.array("h", p_samples)
    passes = 0
    while (len(combined) // ch) < target_frames and passes < 8:
        combined = _concat_with_crossfade(combined, p_samples, sr, ch, crossfade_sec=crossfade_sec)
        passes += 1
    if (len(combined) // ch) > target_frames:
        combined = combined[:target_frames * ch]
    _apply_tail_fade(combined, sr, ch, fade_out_sec)
    return _write_pcm16_wav(combined, sr, ch), "looped"


# ---------------------------------------------------------------------------
# Audio Conversion (WAV <-> xWMA via xWMAEncode.exe, Any <-> WAV via ffmpeg)
# ---------------------------------------------------------------------------

def convert_to_pcm_wav_with_ffmpeg(
    src_path: Path,
    dst_wav: Path,
    ffmpeg_path: str,
    sample_rate: int = 44100,
    channels: int = 2,
    max_duration_sec: float | None = None,
    fade_out_sec: float = 2.5,
) -> None:
    cmd = [ffmpeg_path, "-y", "-i", str(src_path)]
    if max_duration_sec is not None and max_duration_sec > 1.0:
        cmd.extend(["-t", f"{max_duration_sec:.3f}"])
        fade_start = max(0.0, max_duration_sec - fade_out_sec)
        cmd.extend(["-af", f"afade=t=out:st={fade_start:.3f}:d={min(fade_out_sec, max_duration_sec):.3f}"])
    cmd.extend([
        "-ar", str(sample_rate),
        "-ac", str(channels),
        "-sample_fmt", "s16",
        str(dst_wav),
    ])
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dst_wav.exists():
        raise RuntimeError(f"ffmpeg failed to decode audio: {proc.stderr.strip()[-300:]}")


def encode_wav_to_xwma(
    wav_path: Path,
    xwma_encode_path: str,
    target_block_align: int,
    sample_rate: int = 44100,
    encoder_kind: str = "xwmaencode",
) -> tuple[bytes, dict[str, Any]]:
    """
    Encode a 16-bit PCM WAV into XAudio2 RIFF XWMA using either Microsoft's xWMAEncode.exe
    or the open-source WMAEncodeRS.exe (built on Windows Media runtime), automatically
    selecting the bitrate that matches `target_block_align`.
    """
    candidates: list[int] = []
    hint = BLOCK_ALIGN_BITRATE_HINT.get(target_block_align)
    if hint:
        candidates.append(hint)
    extra_rates = (
        [48000, 96000, 128000, 192000, 64000, 32000]
        if encoder_kind == "wmaencoders"
        else XWMA_BITRATES_BY_SR.get(sample_rate, [48000, 96000, 192000, 32000])
    )
    for br in extra_rates:
        if br not in candidates:
            candidates.append(br)

    best_bytes: bytes | None = None
    best_parsed: dict[str, Any] | None = None
    last_err = ""

    with tempfile.TemporaryDirectory(prefix="2k14_xwma_") as td:
        for br in candidates:
            out_xwma = Path(td) / f"out_{br}.xwma"
            if encoder_kind == "wmaencoders":
                cmd = [
                    xwma_encode_path,
                    str(wav_path),
                    str(out_xwma),
                    "--xwma",
                    "-b", str(max(20, br // 1000)),
                    "--out-samplerate", str(sample_rate),
                    "-s",
                ]
            else:
                cmd = [xwma_encode_path, "-b", str(br), str(wav_path), str(out_xwma)]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode != 0 or not out_xwma.exists():
                last_err = proc.stderr.strip() or proc.stdout.strip()
                continue
            raw = out_xwma.read_bytes()
            parsed = parse_xwma_bytes(raw)
            best_bytes = raw
            best_parsed = parsed
            if parsed["fmt"]["block_align"] == target_block_align:
                return raw, parsed

    if best_bytes is not None and best_parsed is not None:
        return best_bytes, best_parsed
    raise RuntimeError(f"xWMA encoder failed on {wav_path.name}: {last_err}")


def decode_xwma_to_wav(
    xwma_bytes: bytes,
    tools: dict[str, Any],
) -> bytes:
    """Decode RIFF XWMA bytes into browser-playable WAV using xWMAEncode.exe, WMAEncodeRS.exe, or ffmpeg."""
    with tempfile.TemporaryDirectory(prefix="2k14_dec_") as td:
        in_xwm = Path(td) / "track.xwma"
        out_wav = Path(td) / "track.wav"
        in_xwm.write_bytes(xwma_bytes)

        if tools.get("xwma_encode"):
            kind = tools.get("encoder_kind") or "xwmaencode"
            cmd = (
                [tools["xwma_encode"], str(in_xwm), str(out_wav), "-s"]
                if kind == "wmaencoders"
                else [tools["xwma_encode"], str(in_xwm), str(out_wav)]
            )
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 44:
                return out_wav.read_bytes()

        if tools.get("ffmpeg"):
            proc = subprocess.run(
                [tools["ffmpeg"], "-y", "-i", str(in_xwm), str(out_wav)],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 44:
                return out_wav.read_bytes()

    raise RuntimeError(
        "To preview original in-game xWMA songs in the browser, click 'Auto-Download xWMA Encoder' "
        f"in the Jukebox banner (or place xWMAEncode.exe / WMAEncodeRS.exe in {tools.get('tools_dir')})."
    )


# ---------------------------------------------------------------------------
# Jukebox Vault & Slot Patching Manager
# ---------------------------------------------------------------------------

def _guess_official_labels(slots: list[JukeboxSongSlot]) -> list[tuple[str, str]]:
    """
    Match detected slots to the official 20-song NBA 2K14 soundtrack by closest duration
    (only when 20 active slots are present; otherwise use clean numbered defaults).
    """
    n = len(slots)
    if n != len(OFFICIAL_2K14_TRACKS):
        return [(f"Jukebox Track #{i + 1:02d}", "NBA 2K14 Soundtrack") for i in range(n)]

    # Greedy closest-duration matching (user can always rename any track in the UI)
    remaining = list(OFFICIAL_2K14_TRACKS)
    assigned: list[tuple[str, str] | None] = [None] * n
    # Sort slots by active duration descending for stable matching
    order = sorted(range(n), key=lambda i: slots[i].active_duration_sec, reverse=True)
    for idx in order:
        dur = slots[idx].active_duration_sec
        if dur <= 1.0:
            continue
        best_j = min(range(len(remaining)), key=lambda j: abs(remaining[j]["approx_sec"] - dur))
        track = remaining.pop(best_j)
        assigned[idx] = (track["title"], track["artist"])

    result: list[tuple[str, str]] = []
    for i in range(n):
        if assigned[i] is not None:
            result.append(assigned[i])  # type: ignore[arg-type]
        elif remaining:
            track = remaining.pop(0)
            result.append((track["title"], track["artist"]))
        else:
            result.append((f"Jukebox Track #{i + 1:02d}", "NBA 2K14 Soundtrack"))
    return result


class JukeboxManager:
    """Manages NBA 2K14's jukeboxmusic.bin and the persistent Song Vault."""

    def __init__(self, app_root: Path):
        self.app_root = app_root
        self.vault_dir = app_root / "jukebox_vault"
        self.originals_dir = self.vault_dir / "originals"
        self.custom_dir = self.vault_dir / "custom"
        self.cache_dir = self.vault_dir / "cache"
        self.manifest_path = self.vault_dir / "manifest.json"
        for d in (self.vault_dir, self.originals_dir, self.custom_dir, self.cache_dir):
            d.mkdir(parents=True, exist_ok=True)

    def _load_manifest(self) -> dict[str, Any]:
        if self.manifest_path.exists():
            try:
                return json.loads(self.manifest_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"bin_path": "", "original_backup": "", "slots": {}, "vault": []}

    def _save_manifest(self, manifest: dict[str, Any]) -> None:
        self.manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    def _save_raw_slot_snapshot(self, bin_path: Path, slot: JukeboxSongSlot, dest_path: Path) -> None:
        """Save exact per-chunk dpds + WMA payload bytes so restoring to the same slot is bit-identical."""
        raw = bin_path.read_bytes()
        chunks_meta = []
        payload_blobs: list[bytes] = []
        for ch in slot.chunks:
            blob = raw[ch.data_offset:ch.data_offset + ch.data_size]
            chunks_meta.append({
                "offset": ch.offset,
                "packet_count": ch.packet_count,
                "total_decoded_bytes": ch.total_decoded_bytes,
                "dpds": ch.dpds,
                "data_size": ch.data_size,
            })
            payload_blobs.append(blob)
        header = json.dumps({
            "slot_idx": slot.slot_idx,
            "channels": slot.channels,
            "block_align": slot.block_align,
            "sample_rate": slot.sample_rate,
            "chunks": chunks_meta,
        }).encode("utf-8")
        with dest_path.open("wb") as f:
            f.write(struct.pack("<I", len(header)))
            f.write(header)
            for b in payload_blobs:
                f.write(b)

    def _load_raw_slot_snapshot(self, snap_path: Path) -> tuple[dict[str, Any], list[bytes]]:
        raw = snap_path.read_bytes()
        hdr_len = struct.unpack_from("<I", raw, 0)[0]
        meta = json.loads(raw[4:4 + hdr_len].decode("utf-8"))
        pos = 4 + hdr_len
        blobs: list[bytes] = []
        for ch in meta["chunks"]:
            sz = int(ch["data_size"])
            blobs.append(raw[pos:pos + sz])
            pos += sz
        return meta, blobs

    def scan_jukebox(self, game_dir: Path) -> dict[str, Any]:
        """Scan <game_dir>/jukeboxmusic.bin, auto-backup originals into the Vault, and return full state."""
        bin_path = game_dir / "jukeboxmusic.bin"
        tools = detect_audio_tools(self.app_root, game_dir)
        manifest = self._load_manifest()

        if not bin_path.exists():
            return {
                "found": False,
                "bin_path": str(bin_path),
                "error": f"jukeboxmusic.bin was not found in {game_dir}. Check your NBA 2K14 main folder path.",
                "tools": tools,
                "slots": [],
                "vault": manifest.get("vault", []),
                "has_original_backup": False,
            }

        # 1. Create untouched full backup on first scan (copyfile avoids copying Read-Only flags)
        bak_path = game_dir / "jukeboxmusic.bin.original.bak"
        if not bak_path.exists():
            shutil.copyfile(bin_path, bak_path)

        slots = parse_jukebox_bin(bin_path)
        manifest["bin_path"] = str(bin_path)
        manifest["original_backup"] = str(bak_path)

        # 2. Ensure every original song is safely archived in the Song Vault
        vault_list: list[dict[str, Any]] = manifest.setdefault("vault", [])
        vault_by_id = {v["id"]: v for v in vault_list}
        guessed = _guess_official_labels(slots)
        slots_meta: dict[str, Any] = manifest.setdefault("slots", {})

        # If we have an untouched backup, extract originals from the backup if missing
        orig_source_bin = bak_path if bak_path.exists() else bin_path
        orig_slots_for_archive: list[JukeboxSongSlot] | None = None

        for slot in slots:
            skey = str(slot.slot_idx)
            orig_id = f"orig_{slot.slot_idx + 1:02d}"
            snap_file = self.originals_dir / f"{orig_id}.binchunks"
            xwma_file = self.originals_dir / f"{orig_id}.xwma"

            if orig_id not in vault_by_id or not snap_file.exists() or not xwma_file.exists():
                if orig_slots_for_archive is None:
                    orig_slots_for_archive = parse_jukebox_bin(orig_source_bin) if orig_source_bin != bin_path else slots
                if slot.slot_idx < len(orig_slots_for_archive):
                    oslot = orig_slots_for_archive[slot.slot_idx]
                    self._save_raw_slot_snapshot(orig_source_bin, oslot, snap_file)
                    xwma_bytes = extract_slot_as_xwma(orig_source_bin, oslot)
                    xwma_file.write_bytes(xwma_bytes)
                    title, artist = guessed[slot.slot_idx]
                    if orig_id not in vault_by_id:
                        entry = {
                            "id": orig_id,
                            "source": "original",
                            "origin_slot": slot.slot_idx,
                            "title": title,
                            "artist": artist,
                            "duration_sec": oslot.active_duration_sec,
                            "packet_count": oslot.total_packets,
                            "block_align": oslot.block_align,
                            "sample_rate": oslot.sample_rate,
                            "channels": oslot.channels,
                            "snap_file": str(snap_file.relative_to(self.vault_dir)),
                            "xwma_file": str(xwma_file.relative_to(self.vault_dir)),
                            "created_at": int(time.time()),
                        }
                        vault_list.append(entry)
                        vault_by_id[orig_id] = entry

            # Ensure slot manifest entry exists
            orig_entry = vault_by_id.get(orig_id, {})
            if skey not in slots_meta:
                slots_meta[skey] = {
                    "slot_idx": slot.slot_idx,
                    "original_vault_id": orig_id,
                    "assigned_vault_id": None if slot.is_hidden else orig_id,
                    "title": orig_entry.get("title", f"Jukebox Track #{slot.slot_idx + 1:02d}"),
                    "artist": orig_entry.get("artist", "NBA 2K14 Soundtrack"),
                    "max_duration_sec": orig_entry.get("duration_sec", slot.active_duration_sec),
                    "max_packets": slot.total_packets,
                    "status": "hidden" if slot.is_hidden else "original",
                }
            else:
                # Sync live hidden state from binary
                sm = slots_meta[skey]
                sm["max_packets"] = slot.total_packets
                if not sm.get("max_duration_sec"):
                    sm["max_duration_sec"] = orig_entry.get("duration_sec", slot.active_duration_sec)
                if slot.is_hidden:
                    sm["status"] = "hidden"
                    sm["assigned_vault_id"] = None
                elif sm.get("status") == "hidden":
                    # Restored externally
                    sm["status"] = "original"
                    sm["assigned_vault_id"] = orig_id

        self._save_manifest(manifest)

        return self._build_response(bin_path, slots, manifest, tools)

    def _build_response(
        self,
        bin_path: Path,
        slots: list[JukeboxSongSlot],
        manifest: dict[str, Any],
        tools: dict[str, Any],
    ) -> dict[str, Any]:
        vault_by_id = {v["id"]: v for v in manifest.get("vault", [])}
        slots_meta = manifest.get("slots", {})
        active_vault_ids: dict[str, list[int]] = {}

        slot_rows: list[dict[str, Any]] = []
        for s in slots:
            sm = slots_meta.get(str(s.slot_idx), {})
            assigned_id = sm.get("assigned_vault_id")
            secondary_id = sm.get("secondary_vault_id")
            if assigned_id and not s.is_hidden:
                active_vault_ids.setdefault(assigned_id, []).append(s.slot_idx)
            if secondary_id and not s.is_hidden:
                active_vault_ids.setdefault(secondary_id, []).append(s.slot_idx)
            assigned_v = vault_by_id.get(assigned_id) if assigned_id else None
            sec_v = vault_by_id.get(secondary_id) if secondary_id else None
            orig_v = vault_by_id.get(sm.get("original_vault_id", ""))
            if assigned_v and sec_v:
                title = f"{assigned_v['title']} + {sec_v['title']}"
                artist = f"{assigned_v['artist']} / {sec_v['artist']}"
            elif assigned_v:
                title = assigned_v["title"]
                artist = assigned_v["artist"]
            else:
                title = sm.get("title") or f"Track #{s.slot_idx + 1:02d}"
                artist = sm.get("artist") or "NBA 2K14 Soundtrack"

            status = "hidden" if s.is_hidden else sm.get("status", "original")
            slot_rows.append({
                "slot_idx": s.slot_idx,
                "slot_number": s.slot_idx + 1,
                "title": title,
                "artist": artist,
                "original_title": orig_v["title"] if orig_v else title,
                "original_artist": orig_v["artist"] if orig_v else artist,
                "original_vault_id": sm.get("original_vault_id"),
                "assigned_vault_id": None if s.is_hidden else assigned_id,
                "secondary_vault_id": None if s.is_hidden else secondary_id,
                "fill_tag": None if s.is_hidden else sm.get("fill_tag"),
                "status": status,
                "is_hidden": s.is_hidden,
                "chunk_count": len(s.chunks),
                "total_packets": s.total_packets,
                "block_align": s.block_align,
                "sample_rate": s.sample_rate,
                "channels": s.channels,
                "active_duration_sec": s.active_duration_sec,
                "max_duration_sec": round(float(sm.get("max_duration_sec") or s.active_duration_sec or 0.0), 2),
            })

        vault_rows: list[dict[str, Any]] = []
        for v in manifest.get("vault", []):
            used_in = active_vault_ids.get(v["id"], [])
            can_preview = bool(v.get("preview_file")) or bool(v.get("wav_file")) or bool(
                v.get("xwma_file") and (tools.get("has_xwma_encode") or tools.get("has_ffmpeg"))
            )
            vault_rows.append({
                "id": v["id"],
                "source": v.get("source", "custom"),
                "origin_slot": v.get("origin_slot"),
                "title": v.get("title", "Untitled"),
                "artist": v.get("artist", ""),
                "duration_sec": round(float(v.get("duration_sec") or 0.0), 2),
                "packet_count": v.get("packet_count"),
                "block_align": v.get("block_align"),
                "sample_rate": v.get("sample_rate"),
                "channels": v.get("channels"),
                "has_xwma": bool(v.get("xwma_file")),
                "has_wav": bool(v.get("wav_file")),
                "can_preview": can_preview,
                "active_in_slots": [idx + 1 for idx in used_in],
                "is_hidden_original": (v.get("source") == "original" and len(used_in) == 0),
                "filename": v.get("original_filename", ""),
            })

        bak_path = Path(manifest.get("original_backup", ""))
        return {
            "found": True,
            "bin_path": str(bin_path),
            "bin_size_mb": round(bin_path.stat().st_size / (1024 * 1024), 2),
            "has_original_backup": bak_path.exists() if str(bak_path) else False,
            "tools": tools,
            "slots": slot_rows,
            "vault": vault_rows,
            "summary": {
                "total_slots": len(slot_rows),
                "active_slots": sum(1 for r in slot_rows if not r["is_hidden"]),
                "hidden_slots": sum(1 for r in slot_rows if r["is_hidden"]),
                "custom_slots": sum(1 for r in slot_rows if r["status"] == "custom"),
                "vault_custom_count": sum(1 for v in vault_rows if v["source"] == "custom"),
                "vault_hidden_originals": sum(1 for v in vault_rows if v["is_hidden_original"]),
            },
        }

    # -----------------------------------------------------------------------
    # Patch Operations
    # -----------------------------------------------------------------------

    def _write_xwma_into_slot(
        self,
        bin_path: Path,
        slot: JukeboxSongSlot,
        dpds: list[int],
        audio_data: bytes,
    ) -> dict[str, Any]:
        """Write an xWMA stream (dpds + raw WMA packets) into a slot in-place without shifting offsets."""
        total_slot_packets = slot.total_packets
        padded_dpds = list(dpds[:total_slot_packets])
        if not padded_dpds:
            padded_dpds = [0] * total_slot_packets
        else:
            last_val = padded_dpds[-1]
            while len(padded_dpds) < total_slot_packets:
                padded_dpds.append(last_val)

        total_bytes_needed = total_slot_packets * slot.block_align
        if len(audio_data) < total_bytes_needed:
            padded_audio = audio_data + (b"\x00" * (total_bytes_needed - len(audio_data)))
        else:
            padded_audio = audio_data[:total_bytes_needed]

        pkt_cursor = 0
        byte_cursor = 0
        prev_cum = 0

        with _open_bin_rw(bin_path) as f:
            for ch in slot.chunks:
                pc = ch.packet_count
                chunk_abs_dpds = padded_dpds[pkt_cursor:pkt_cursor + pc]
                chunk_rel_dpds = [max(0, v - prev_cum) for v in chunk_abs_dpds]
                chunk_total_decoded = chunk_rel_dpds[-1] if chunk_rel_dpds else 0
                if chunk_abs_dpds:
                    prev_cum = chunk_abs_dpds[-1]

                chunk_bytes = padded_audio[byte_cursor:byte_cursor + ch.data_size]
                if len(chunk_bytes) < ch.data_size:
                    chunk_bytes += b"\x00" * (ch.data_size - len(chunk_bytes))

                # 1. Update TotalDecodedBytes (+0x14)
                f.seek(ch.offset + 0x14)
                f.write(struct.pack("<I", chunk_total_decoded))

                # 2. Update partial dpds table (+0x38)
                f.seek(ch.dpds_offset)
                f.write(struct.pack(f"<{pc}I", *chunk_rel_dpds))

                # 3. Update raw WMAv2 payload
                f.seek(ch.data_offset)
                f.write(chunk_bytes)

                pkt_cursor += pc
                byte_cursor += ch.data_size

        return {
            "written_packets": min(len(dpds), total_slot_packets),
            "slot_packets": total_slot_packets,
            "total_decoded_bytes": prev_cum,
        }

    def hide_slot(self, game_dir: Path, slot_idx: int) -> dict[str, Any]:
        """
        Hide/mute a song slot in jukeboxmusic.bin (writes zero-length skip chunks so the game
        skips cleanly past it). The song itself remains safely stored in the Song Vault.
        """
        bin_path = game_dir / "jukeboxmusic.bin"
        if not bin_path.exists():
            raise FileNotFoundError(f"jukeboxmusic.bin not found in {game_dir}")

        # Ensure backup & manifest are initialized first
        self.scan_jukebox(game_dir)
        manifest = self._load_manifest()
        slots = parse_jukebox_bin(bin_path)
        if not (0 <= slot_idx < len(slots)):
            raise IndexError(f"Invalid slot index {slot_idx}")
        slot = slots[slot_idx]

        # Write zeroed dpds + TotalDecodedBytes=0 + zeroed payload across all chunks of this slot
        with _open_bin_rw(bin_path) as f:
            for ch in slot.chunks:
                f.seek(ch.offset + 0x14)
                f.write(struct.pack("<I", 0))
                f.seek(ch.dpds_offset)
                f.write(b"\x00" * (ch.packet_count * 4))
                f.seek(ch.data_offset)
                f.write(b"\x00" * ch.data_size)

        sm = manifest["slots"].setdefault(str(slot_idx), {})
        sm["status"] = "hidden"
        sm["assigned_vault_id"] = None
        sm["secondary_vault_id"] = None
        sm["fill_tag"] = None
        self._save_manifest(manifest)

        return self.scan_jukebox(game_dir)

    def add_custom_song_to_vault(
        self,
        title: str,
        artist: str,
        filename: str,
        raw_bytes: bytes,
        decoded_wav_bytes: bytes | None = None,
        duration_sec: float | None = None,
        game_dir: Path | None = None,
    ) -> dict[str, Any]:
        """Store a user-uploaded custom song (.mp3/.wav/.m4a/.ogg/.flac/.xwma) in the Song Vault."""
        tools = detect_audio_tools(self.app_root, game_dir)
        manifest = self._load_manifest()

        song_id = f"custom_{uuid.uuid4().hex[:10]}"
        ext = Path(filename).suffix.lower() or ".bin"
        safe_title = (title or Path(filename).stem or "Custom Track").strip()[:80]
        safe_artist = (artist or "Custom Song").strip()[:80]

        entry: dict[str, Any] = {
            "id": song_id,
            "source": "custom",
            "title": safe_title,
            "artist": safe_artist,
            "original_filename": filename,
            "created_at": int(time.time()),
        }

        if ext in (".xwma", ".xwm"):
            parsed = parse_xwma_bytes(raw_bytes)
            xwma_path = self.custom_dir / f"{song_id}.xwma"
            xwma_path.write_bytes(raw_bytes)
            entry.update({
                "xwma_file": str(xwma_path.relative_to(self.vault_dir)),
                "duration_sec": parsed["duration_sec"],
                "packet_count": parsed["packet_count"],
                "block_align": parsed["fmt"]["block_align"],
                "sample_rate": parsed["fmt"]["sample_rate"],
                "channels": parsed["fmt"]["channels"],
            })
        else:
            # Store original uploaded file for crisp browser preview
            orig_path = self.custom_dir / f"{song_id}{ext}"
            orig_path.write_bytes(raw_bytes)
            entry["preview_file"] = str(orig_path.relative_to(self.vault_dir))

            wav_path = self.custom_dir / f"{song_id}.wav"
            if decoded_wav_bytes:
                wav_info = inspect_wav_bytes(decoded_wav_bytes)
                wav_path.write_bytes(decoded_wav_bytes)
                entry["wav_file"] = str(wav_path.relative_to(self.vault_dir))
                entry["duration_sec"] = wav_info["duration_sec"]
                entry["sample_rate"] = wav_info["sample_rate"]
                entry["channels"] = wav_info["channels"]
            elif ext == ".wav":
                wav_info = inspect_wav_bytes(raw_bytes)
                if wav_info["sample_rate"] == 44100 and wav_info["channels"] == 2 and wav_info["sample_width"] == 2:
                    wav_path.write_bytes(raw_bytes)
                    entry["wav_file"] = str(wav_path.relative_to(self.vault_dir))
                elif tools.get("ffmpeg"):
                    convert_to_pcm_wav_with_ffmpeg(orig_path, wav_path, tools["ffmpeg"], 44100, 2)
                    entry["wav_file"] = str(wav_path.relative_to(self.vault_dir))
                entry["duration_sec"] = wav_info["duration_sec"]
                entry["sample_rate"] = 44100
                entry["channels"] = 2
            elif tools.get("ffmpeg"):
                convert_to_pcm_wav_with_ffmpeg(orig_path, wav_path, tools["ffmpeg"], 44100, 2)
                wav_info = inspect_wav_bytes(wav_path.read_bytes())
                entry["wav_file"] = str(wav_path.relative_to(self.vault_dir))
                entry["duration_sec"] = wav_info["duration_sec"]
                entry["sample_rate"] = wav_info["sample_rate"]
                entry["channels"] = wav_info["channels"]
            else:
                entry["duration_sec"] = round(float(duration_sec or 0.0), 2)

        manifest.setdefault("vault", []).insert(0, entry)
        self._save_manifest(manifest)
        return entry

    def _resolve_vault_wav_bytes(
        self,
        song: dict[str, Any],
        slot: JukeboxSongSlot,
        tools: dict[str, Any],
    ) -> bytes | None:
        """Obtain 16-bit PCM WAV bytes for any Vault song (custom WAV, preview_file via ffmpeg, or .xwma decode)."""
        if song.get("wav_file") and (self.vault_dir / song["wav_file"]).exists():
            return (self.vault_dir / song["wav_file"]).read_bytes()
        if song.get("preview_file") and tools.get("ffmpeg"):
            with tempfile.TemporaryDirectory(prefix="2k14_wav_") as td:
                tmp_wav = Path(td) / "norm.wav"
                convert_to_pcm_wav_with_ffmpeg(
                    self.vault_dir / song["preview_file"],
                    tmp_wav,
                    tools["ffmpeg"],
                    sample_rate=slot.sample_rate,
                    channels=slot.channels,
                )
                return tmp_wav.read_bytes()
        if song.get("xwma_file") and (self.vault_dir / song["xwma_file"]).exists():
            if tools.get("has_xwma_encode") or tools.get("has_ffmpeg"):
                return decode_xwma_to_wav((self.vault_dir / song["xwma_file"]).read_bytes(), tools)
        return None

    def assign_vault_song_to_slot(
        self,
        game_dir: Path,
        slot_idx: int,
        vault_id: str,
        auto_trim_fade: bool = True,
        fill_mode: str = "loop",
        secondary_vault_id: str | None = None,
    ) -> dict[str, Any]:
        """
        Assign any Vault song (custom upload or original/hidden track) into a jukeboxmusic.bin slot.

        fill_mode controls what happens when a song is shorter than the fixed-length NBA 2K14 slot:
          - "loop"    : smoothly repeats the track with 1.4s equal-power crossfades until full
          - "mashup"  : crossfades into a 2nd song from the Vault (`secondary_vault_id`, or "auto")
          - "silence" : leaves the track at its original length (trailing silence)
        """
        bin_path = game_dir / "jukeboxmusic.bin"
        if not bin_path.exists():
            raise FileNotFoundError(f"jukeboxmusic.bin not found in {game_dir}")

        self.scan_jukebox(game_dir)
        manifest = self._load_manifest()
        tools = detect_audio_tools(self.app_root, game_dir)
        slots = parse_jukebox_bin(bin_path)
        if not (0 <= slot_idx < len(slots)):
            raise IndexError(f"Invalid slot index {slot_idx}")
        slot = slots[slot_idx]

        vault_list = manifest.get("vault", [])
        vault_by_id = {v["id"]: v for v in vault_list}
        song = vault_by_id.get(vault_id)
        if not song:
            raise KeyError(f"Song '{vault_id}' was not found in the Song Vault.")

        sm = manifest["slots"].setdefault(str(slot_idx), {})
        max_dur = float(sm.get("max_duration_sec") or 0.0)
        norm_fill = (fill_mode or "loop").strip().lower()
        if norm_fill not in ("loop", "mashup", "silence"):
            norm_fill = "loop"

        # Fast lossless path: restoring an original song right back to its own original slot!
        if (
            song.get("source") == "original"
            and song.get("origin_slot") == slot_idx
            and song.get("snap_file")
        ):
            snap_path = self.vault_dir / song["snap_file"]
            if snap_path.exists():
                meta, blobs = self._load_raw_slot_snapshot(snap_path)
                if len(meta["chunks"]) == len(slot.chunks):
                    with _open_bin_rw(bin_path) as f:
                        for ch, mch, blob in zip(slot.chunks, meta["chunks"], blobs):
                            f.seek(ch.offset + 0x14)
                            f.write(struct.pack("<I", int(mch["total_decoded_bytes"])))
                            f.seek(ch.dpds_offset)
                            f.write(struct.pack(f"<{ch.packet_count}I", *[int(x) for x in mch["dpds"]]))
                            f.seek(ch.data_offset)
                            f.write(blob)
                    sm["status"] = "original"
                    sm["assigned_vault_id"] = vault_id
                    sm["secondary_vault_id"] = None
                    sm["fill_tag"] = None
                    sm["title"] = song["title"]
                    sm["artist"] = song["artist"]
                    self._save_manifest(manifest)
                    res = self.scan_jukebox(game_dir)
                    res["patch_note"] = f"Restored '{song['title']}' bit-for-bit into Slot #{slot_idx + 1}."
                    return res

        # General path: obtain xWMA bytes matching slot.block_align & slot.sample_rate
        xwma_bytes: bytes | None = None
        xwma_parsed: dict[str, Any] | None = None
        trimmed = False
        fill_action = "unchanged"
        used_secondary_song: dict[str, Any] | None = None

        song_dur_est = float(song.get("duration_sec") or 0.0)
        wants_short_fill = (
            norm_fill in ("loop", "mashup")
            and max_dur > 6.0
            and song_dur_est > 1.0
            and song_dur_est < max_dur - 3.5
            and (bool(song.get("wav_file")) or bool(song.get("preview_file")) or bool(tools.get("has_xwma_encode")))
        )

        # 1. Reuse cached .xwma ONLY when we don't need to trim OR loop/mashup-fill it
        if song.get("xwma_file") and not wants_short_fill:
            xp = self.vault_dir / song["xwma_file"]
            if xp.exists():
                cand_bytes = xp.read_bytes()
                cand_parsed = parse_xwma_bytes(cand_bytes)
                if cand_parsed["fmt"]["block_align"] == slot.block_align:
                    if cand_parsed["packet_count"] <= slot.total_packets or not song.get("wav_file"):
                        xwma_bytes = cand_bytes
                        xwma_parsed = cand_parsed

        # 2. Otherwise prepare WAV (trim or loop/mashup to fill slot) & encode to xWMA
        if xwma_bytes is None:
            if not tools.get("has_xwma_encode"):
                raise RuntimeError(
                    "An xWMA encoder is needed to convert MP3/WAV songs for NBA 2K14. "
                    "Click the '⬇️ Auto-Download xWMA Encoder (272 KB)' button at the top of Jukebox Studio "
                    "(or place xWMAEncode.exe / WMAEncodeRS.exe in tools\\)."
                )

            wav_bytes = self._resolve_vault_wav_bytes(song, slot, tools)
            if not wav_bytes:
                raise RuntimeError(
                    "Could not prepare PCM WAV for this track. Please re-upload the song (MP3/WAV) "
                    "in your browser so it decodes automatically."
                )

            wav_info = inspect_wav_bytes(wav_bytes)
            target_fill_dur = max(2.0, max_dur - 0.6) if max_dur > 2.0 else wav_info["duration_sec"]

            if max_dur > 2.0 and wav_info["duration_sec"] > max_dur:
                if not auto_trim_fade:
                    fit_slots = [
                        f"#{int(k) + 1} ({v.get('title', '')}, {v.get('max_duration_sec', 0):.0f}s)"
                        for k, v in manifest.get("slots", {}).items()
                        if float(v.get("max_duration_sec") or 0) >= wav_info["duration_sec"]
                    ]
                    hint_msg = (
                        f" Compatible slots: {', '.join(fit_slots[:5])}."
                        if fit_slots
                        else " Enable 'Auto-Trim + Smooth Fade-Out' to fit it cleanly into any slot."
                    )
                    raise ValueError(
                        f"'{song['title']}' is {wav_info['duration_sec']:.1f}s long, which exceeds "
                        f"Slot #{slot_idx + 1}'s capacity ({max_dur:.1f}s).{hint_msg}"
                    )
                wav_bytes = trim_and_fade_wav_bytes(wav_bytes, target_fill_dur, fade_out_sec=2.5)
                trimmed = True
            elif max_dur > 6.0 and wav_info["duration_sec"] < max_dur - 3.5 and norm_fill in ("loop", "mashup"):
                sec_wav: bytes | None = None
                if norm_fill == "mashup":
                    sec_song: dict[str, Any] | None = None
                    if secondary_vault_id and secondary_vault_id != "auto":
                        cand = vault_by_id.get(secondary_vault_id)
                        if cand and cand["id"] != vault_id:
                            sec_song = cand
                    else:
                        # Smart auto-pick: prefer another custom song whose duration best fills the gap
                        remaining_gap = max(10.0, target_fill_dur - wav_info["duration_sec"])
                        cands = [v for v in vault_list if v["id"] != vault_id and v.get("source") == "custom"]
                        if not cands:
                            cands = [v for v in vault_list if v["id"] != vault_id]
                        if cands:
                            sec_song = min(
                                cands,
                                key=lambda v: abs(float(v.get("duration_sec") or 0.0) - remaining_gap),
                            )
                    if sec_song is not None:
                        sec_wav = self._resolve_vault_wav_bytes(sec_song, slot, tools)
                        if sec_wav is not None:
                            used_secondary_song = sec_song

                wav_bytes, fill_action = fill_short_wav_bytes(
                    wav_bytes,
                    target_fill_dur,
                    fill_mode="mashup" if sec_wav is not None else "loop",
                    secondary_wav=sec_wav,
                    crossfade_sec=1.4,
                    fade_out_sec=2.5,
                )

            enc_kind = tools.get("encoder_kind") or "xwmaencode"
            with tempfile.TemporaryDirectory(prefix="2k14_enc_") as td:
                tmp_wav = Path(td) / "input.wav"
                tmp_wav.write_bytes(wav_bytes)
                xwma_bytes, xwma_parsed = encode_wav_to_xwma(
                    tmp_wav,
                    tools["xwma_encode"],
                    target_block_align=slot.block_align,
                    sample_rate=slot.sample_rate,
                    encoder_kind=enc_kind,
                )

                # If packet rounding still produced 1-3 extra packets, trim slightly and re-encode once
                if xwma_parsed["packet_count"] > slot.total_packets and (auto_trim_fade or fill_action != "unchanged") and max_dur > 4.0:
                    ratio = (slot.total_packets - 1) / max(1, xwma_parsed["packet_count"])
                    safer_dur = max(2.0, inspect_wav_bytes(wav_bytes)["duration_sec"] * ratio - 0.5)
                    wav_bytes = trim_and_fade_wav_bytes(wav_bytes, safer_dur, fade_out_sec=2.5)
                    tmp_wav.write_bytes(wav_bytes)
                    xwma_bytes, xwma_parsed = encode_wav_to_xwma(
                        tmp_wav,
                        tools["xwma_encode"],
                        target_block_align=slot.block_align,
                        sample_rate=slot.sample_rate,
                        encoder_kind=enc_kind,
                    )
                    if fill_action == "unchanged":
                        trimmed = True

            # Cache encoded .xwma ONLY if unmodified (neither trimmed nor looped/mashupped)
            if not trimmed and fill_action == "unchanged" and xwma_bytes and xwma_parsed["fmt"]["block_align"] == slot.block_align:
                cached_xwma = self.custom_dir / f"{vault_id}.xwma"
                cached_xwma.write_bytes(xwma_bytes)
                song["xwma_file"] = str(cached_xwma.relative_to(self.vault_dir))
                song["packet_count"] = xwma_parsed["packet_count"]
                song["block_align"] = xwma_parsed["fmt"]["block_align"]

        assert xwma_parsed is not None
        if xwma_parsed["fmt"]["block_align"] != slot.block_align:
            raise ValueError(
                f"Block-align mismatch: encoded track has BlockAlign={xwma_parsed['fmt']['block_align']}, "
                f"but Slot #{slot_idx + 1} requires BlockAlign={slot.block_align}."
            )

        if xwma_parsed["packet_count"] > slot.total_packets:
            if not auto_trim_fade:
                raise ValueError(
                    f"'{song['title']}' has {xwma_parsed['packet_count']} WMA packets, exceeding Slot #{slot_idx + 1}'s "
                    f"{slot.total_packets}-packet capacity. Pick a longer slot or enable Auto-Trim."
                )
            trimmed = True

        self._write_xwma_into_slot(bin_path, slot, xwma_parsed["dpds"], xwma_parsed["data"])

        sm["assigned_vault_id"] = vault_id
        sm["secondary_vault_id"] = used_secondary_song["id"] if used_secondary_song else None
        sm["fill_tag"] = fill_action if fill_action != "unchanged" else None
        if used_secondary_song:
            sm["title"] = f"{song['title']} + {used_secondary_song['title']}"
            sm["artist"] = f"{song['artist']} / {used_secondary_song['artist']}"
        else:
            sm["title"] = song["title"]
            sm["artist"] = song["artist"]
        if song.get("source") == "original" and song.get("origin_slot") == slot_idx and not used_secondary_song:
            sm["status"] = "original"
        elif song.get("source") == "original" and not used_secondary_song:
            sm["status"] = "swapped"
        else:
            sm["status"] = "custom"
        self._save_manifest(manifest)

        res = self.scan_jukebox(game_dir)
        if fill_action == "mashup" and used_secondary_song:
            note = f"Created 2-Song Mashup '{song['title']} + {used_secondary_song['title']}' in Slot #{slot_idx + 1} (zero silence!)."
        elif fill_action == "looped":
            note = f"Auto-looped '{song['title']}' with smooth crossfade to fill Slot #{slot_idx + 1} (zero silence!)."
        elif trimmed:
            note = f"Assigned '{song['title']}' into Slot #{slot_idx + 1} (auto-trimmed with smooth fade-out to fit slot)."
        else:
            note = f"Assigned '{song['title']}' into Slot #{slot_idx + 1}."
        res["patch_note"] = note
        return res

    def rename_entry(
        self,
        game_dir: Path,
        title: str,
        artist: str,
        vault_id: str | None = None,
        slot_idx: int | None = None,
    ) -> dict[str, Any]:
        manifest = self._load_manifest()
        clean_title = title.strip()[:80]
        clean_artist = artist.strip()[:80]

        if vault_id:
            for v in manifest.get("vault", []):
                if v["id"] == vault_id:
                    if clean_title:
                        v["title"] = clean_title
                    v["artist"] = clean_artist
                    break
            for sm in manifest.get("slots", {}).values():
                if sm.get("assigned_vault_id") == vault_id:
                    if clean_title:
                        sm["title"] = clean_title
                    sm["artist"] = clean_artist
        elif slot_idx is not None:
            sm = manifest.get("slots", {}).get(str(slot_idx))
            if sm:
                if clean_title:
                    sm["title"] = clean_title
                sm["artist"] = clean_artist
                aid = sm.get("assigned_vault_id") or sm.get("original_vault_id")
                if aid:
                    for v in manifest.get("vault", []):
                        if v["id"] == aid:
                            if clean_title:
                                v["title"] = clean_title
                            v["artist"] = clean_artist
                            break

        self._save_manifest(manifest)
        return self.scan_jukebox(game_dir)

    def delete_vault_song(self, game_dir: Path, vault_id: str) -> dict[str, Any]:
        manifest = self._load_manifest()
        target = next((v for v in manifest.get("vault", []) if v["id"] == vault_id), None)
        if not target:
            raise KeyError("Song not found in Vault.")
        if target.get("source") == "original":
            raise ValueError("Original NBA 2K14 songs are permanently protected in the Vault so you can always restore them.")

        for key in ("preview_file", "wav_file", "xwma_file"):
            rel = target.get(key)
            if rel:
                p = self.vault_dir / rel
                if p.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass

        manifest["vault"] = [v for v in manifest.get("vault", []) if v["id"] != vault_id]
        for sm in manifest.get("slots", {}).values():
            if sm.get("assigned_vault_id") == vault_id:
                sm["assigned_vault_id"] = None
        self._save_manifest(manifest)
        return self.scan_jukebox(game_dir)

    def restore_full_original(self, game_dir: Path) -> dict[str, Any]:
        bin_path = game_dir / "jukeboxmusic.bin"
        bak_path = game_dir / "jukeboxmusic.bin.original.bak"
        if not bak_path.exists():
            raise FileNotFoundError(
                f"Original backup not found at {bak_path}. Make sure you scanned once before modifying."
            )
        _ensure_writable(bin_path)
        try:
            shutil.copyfile(bak_path, bin_path)
        except PermissionError as exc:
            raise PermissionError(
                f"Windows blocked restoring {bin_path.name}. Make sure NBA 2K14 is completely closed, "
                "or run Launch_2K14_Studio.bat as administrator."
            ) from exc

        manifest = self._load_manifest()
        vault_by_id = {v["id"]: v for v in manifest.get("vault", [])}
        for skey, sm in manifest.get("slots", {}).items():
            orig_id = sm.get("original_vault_id")
            orig_v = vault_by_id.get(orig_id, {})
            sm["status"] = "original"
            sm["assigned_vault_id"] = orig_id
            sm["secondary_vault_id"] = None
            sm["fill_tag"] = None
            if orig_v:
                sm["title"] = orig_v.get("title", sm.get("title", ""))
                sm["artist"] = orig_v.get("artist", sm.get("artist", ""))
        self._save_manifest(manifest)

        res = self.scan_jukebox(game_dir)
        res["patch_note"] = "Restored the complete original NBA 2K14 soundtrack from jukeboxmusic.bin.original.bak!"
        return res

    def get_preview_audio(
        self,
        game_dir: Path | None,
        vault_id: str | None = None,
        slot_idx: int | None = None,
    ) -> tuple[bytes, str]:
        """Return (audio_bytes, mime_type) for in-browser <audio> playback."""
        manifest = self._load_manifest()
        tools = detect_audio_tools(self.app_root, game_dir)
        vault_by_id = {v["id"]: v for v in manifest.get("vault", [])}

        target = None
        if vault_id:
            target = vault_by_id.get(vault_id)
        elif slot_idx is not None:
            sm = manifest.get("slots", {}).get(str(slot_idx), {})
            aid = sm.get("assigned_vault_id")
            if aid:
                target = vault_by_id.get(aid)

        if target:
            # 1. Direct browser-playable original upload (MP3/WAV/M4A/OGG/FLAC)
            if target.get("preview_file"):
                p = self.vault_dir / target["preview_file"]
                if p.exists():
                    mime_map = {
                        ".mp3": "audio/mpeg",
                        ".wav": "audio/wav",
                        ".ogg": "audio/ogg",
                        ".m4a": "audio/mp4",
                        ".flac": "audio/flac",
                        ".aac": "audio/aac",
                    }
                    return p.read_bytes(), mime_map.get(p.suffix.lower(), "application/octet-stream")

            # 2. Cached WAV
            if target.get("wav_file"):
                p = self.vault_dir / target["wav_file"]
                if p.exists():
                    return p.read_bytes(), "audio/wav"

            # 3. Decode cached .xwma to WAV on demand (and cache it!)
            if target.get("xwma_file"):
                cache_wav = self.cache_dir / f"{target['id']}_preview.wav"
                if cache_wav.exists():
                    return cache_wav.read_bytes(), "audio/wav"
                xp = self.vault_dir / target["xwma_file"]
                if xp.exists():
                    wav_bytes = decode_xwma_to_wav(xp.read_bytes(), tools)
                    cache_wav.write_bytes(wav_bytes)
                    return wav_bytes, "audio/wav"

        # 4. Fallback: extract live slot directly from jukeboxmusic.bin
        if slot_idx is not None and game_dir is not None:
            bin_path = game_dir / "jukeboxmusic.bin"
            if bin_path.exists():
                slots = parse_jukebox_bin(bin_path)
                if 0 <= slot_idx < len(slots) and not slots[slot_idx].is_hidden:
                    xwma_bytes = extract_slot_as_xwma(bin_path, slots[slot_idx])
                    wav_bytes = decode_xwma_to_wav(xwma_bytes, tools)
                    return wav_bytes, "audio/wav"

        raise FileNotFoundError("Audio preview is not available for this track.")

    def install_tool_binary(self, filename: str, raw_bytes: bytes) -> dict[str, Any]:
        """Allow the user to upload xWMAEncode.exe, WMAEncodeRS.exe, or ffmpeg.exe right into <APP_ROOT>/tools/."""
        base = Path(filename).name
        lower = base.lower()
        name_map = {
            "xwmaencode.exe": "xWMAEncode.exe",
            "wmaencoders.exe": "WMAEncodeRS.exe",
            "ffmpeg.exe": "ffmpeg.exe",
            "ffmpeg": "ffmpeg",
        }
        if lower not in name_map:
            raise ValueError("Please select xWMAEncode.exe, WMAEncodeRS.exe, or ffmpeg.exe.")
        tools_dir = self.app_root / "tools"
        tools_dir.mkdir(parents=True, exist_ok=True)
        dest = tools_dir / name_map[lower]
        dest.write_bytes(raw_bytes)
        return detect_audio_tools(self.app_root)

    def download_wmaencoders(self) -> dict[str, Any]:
        """
        1-click download of the open-source WMAEncodeRS.exe (272 KB, MIT/LGPL) from GitHub Releases
        into <APP_ROOT>/tools/WMAEncodeRS.exe. Uses Windows' built-in Windows Media runtime to encode
        and decode XAudio2 .xwma files without needing the 571 MB DirectX SDK!
        """
        tools_dir = self.app_root / "tools"
        tools_dir.mkdir(parents=True, exist_ok=True)
        dest = tools_dir / "WMAEncodeRS.exe"

        urls_to_try = [WMAENCODERS_ZIP_URL]
        # Also discover latest release zip URL dynamically if pinned version changes
        try:
            req = urllib.request.Request(
                WMAENCODERS_LATEST_API,
                headers={"User-Agent": "NBA2K14-Studio/2.0", "Accept": "application/vnd.github+json"},
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                rel = json.loads(resp.read().decode("utf-8"))
            for asset in rel.get("assets", []):
                aname = str(asset.get("name", "")).lower()
                aurl = str(asset.get("browser_download_url", ""))
                if aname.endswith(".zip") and "win" in aname and aurl and aurl not in urls_to_try:
                    urls_to_try.insert(0, aurl)
        except Exception:
            pass

        last_err = ""
        for zip_url in urls_to_try:
            try:
                req = urllib.request.Request(zip_url, headers={"User-Agent": "NBA2K14-Studio/2.0"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    zip_bytes = resp.read()
                with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                    exe_member = next(
                        (m for m in zf.namelist() if Path(m).name.lower() == "wmaencoders.exe"),
                        None,
                    )
                    if not exe_member:
                        raise RuntimeError("WMAEncodeRS.exe was not found inside the downloaded archive.")
                    dest.write_bytes(zf.read(exe_member))
                return detect_audio_tools(self.app_root)
            except Exception as exc:
                last_err = str(exc)

        raise RuntimeError(
            f"Could not download WMAEncodeRS from GitHub ({last_err}). "
            "Check your internet connection or manually download WMAEncodeRS-win-x64.zip from "
            "https://github.com/MSIVST/WMAEncodeRS/releases and upload WMAEncodeRS.exe using the Install button."
        )
