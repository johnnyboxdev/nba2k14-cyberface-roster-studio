"""
NBA 2K14 .ROS Binary Roster Reader & Editor.

Verified directly against retail NBA 2K14 PC Roster1.ROS:
- Bytes 0..4: Big-endian CRC32 of data[4:]
- Players table: starts at bit 40652*8, stride 3644 bits (455B + 4b), 1665 slots
  (418 pre-allocated unused blank slots at pid 966..1383 with 16-char UTF-16LE buffers)
- Teams table: starts at bit 894418*8, stride 5764 bits (720B + 4b), 105 valid teams
  (0..29 NBA, 30..33 All-Star/Special, 34..47 Euroleague, 48 2K Sports, 51..84 Classic)
- Name Bank: UTF-16LE null-terminated strings starting at 0x25ED40
"""
from __future__ import annotations

import binascii
import shutil
import struct
from datetime import datetime
from pathlib import Path
from typing import Any

P0_POR = 40652 * 8
P_STRIDE = 3644
NUM_PLAYERS = 1665

T0_NAME = 894418 * 8
T_STRIDE = 5764
NUM_TEAMS = 105

NAME_BASE = 0x25ED40

POSITIONS = ["PG", "SG", "SF", "PF", "C", "None"]

# Exact verified NBA 2K14 42-rating table starting at PortraitID + 323B + 4b
RATING_FIELDS: list[tuple[str, str, str]] = [
    ("shot_close", "Shot Close", "Inside"),
    ("shot_mid", "Shot Mid-Range", "Shooting"),
    ("ball_handle", "Ball Handling", "Playmaking"),
    ("shot_3pt", "Shot 3PT", "Shooting"),
    ("free_throw", "Free Throw", "Shooting"),
    ("low_post_off", "Low Post Offense", "Inside"),
    ("layup", "Layup", "Inside"),
    ("standing_layup", "Standing Layup", "Inside"),
    ("driving_layup", "Driving Layup", "Inside"),
    ("spin_layup", "Spin Layup", "Inside"),
    ("euro_layup", "Euro Step Layup", "Inside"),
    ("hop_layup", "Hop Step Layup", "Inside"),
    ("runner", "Runner / Floater", "Inside"),
    ("dunk", "Driving Dunk", "Inside"),
    ("standing_dunk", "Standing Dunk", "Inside"),
    ("shot_traffic", "Shot In Traffic", "Shooting"),
    ("shot_off_dribble", "Shot Off Dribble", "Shooting"),
    ("hustle", "Hustle", "Defense"),
    ("off_hand_dribble", "Off-Hand Dribble", "Playmaking"),
    ("ball_security", "Ball Security", "Playmaking"),
    ("pass", "Passing", "Playmaking"),
    ("low_post_def", "Low Post Defense", "Defense"),
    ("post_control", "Post Control", "Inside"),
    ("block", "Block", "Defense"),
    ("hands", "Hands", "Playmaking"),
    ("steal", "Steal", "Defense"),
    ("speed", "Speed", "Athleticism"),
    ("stamina", "Stamina", "Athleticism"),
    ("emotion", "Emotion", "Mental"),
    ("vertical", "Vertical", "Athleticism"),
    ("off_rebound", "Offensive Rebound", "Rebounding"),
    ("def_rebound", "Defensive Rebound", "Rebounding"),
    ("durability", "Durability", "Athleticism"),
    ("def_awareness", "Defensive Awareness", "Defense"),
    ("off_awareness", "Offensive Awareness", "Mental"),
    ("consistency", "Consistency", "Mental"),
    ("on_ball_def", "On-Ball Defense", "Defense"),
    ("quickness", "Quickness", "Athleticism"),
    ("potential", "Potential", "Mental"),
    ("strength", "Strength", "Athleticism"),
    ("post_fadeaway", "Post Fadeaway", "Shooting"),
    ("post_hook", "Post Hook", "Inside"),
]

RATING_KEY_TO_IDX = {k: i for i, (k, _, _) in enumerate(RATING_FIELDS)}

# Archetype presets for one-click attribute filling
ARCHETYPE_PRESETS: dict[str, dict[str, int]] = {
    "all_around_star": {
        "shot_close": 90, "shot_mid": 88, "ball_handle": 88, "shot_3pt": 86, "free_throw": 86,
        "low_post_off": 78, "layup": 92, "standing_layup": 88, "driving_layup": 92,
        "spin_layup": 88, "euro_layup": 90, "hop_layup": 88, "runner": 86,
        "dunk": 88, "standing_dunk": 75, "shot_traffic": 88, "shot_off_dribble": 88,
        "hustle": 90, "off_hand_dribble": 86, "ball_security": 86, "pass": 85,
        "low_post_def": 76, "post_control": 80, "block": 72, "hands": 92, "steal": 84,
        "speed": 90, "stamina": 95, "emotion": 65, "vertical": 88,
        "off_rebound": 68, "def_rebound": 78, "durability": 94, "def_awareness": 86,
        "off_awareness": 92, "consistency": 90, "on_ball_def": 88, "quickness": 90,
        "potential": 95, "strength": 80, "post_fadeaway": 84, "post_hook": 74,
    },
    "sharpshooter": {
        "shot_close": 82, "shot_mid": 95, "ball_handle": 84, "shot_3pt": 98, "free_throw": 95,
        "low_post_off": 65, "layup": 86, "standing_layup": 80, "driving_layup": 85,
        "spin_layup": 80, "euro_layup": 82, "hop_layup": 84, "runner": 90,
        "dunk": 65, "standing_dunk": 50, "shot_traffic": 88, "shot_off_dribble": 94,
        "hustle": 82, "off_hand_dribble": 82, "ball_security": 86, "pass": 82,
        "low_post_def": 62, "post_control": 65, "block": 50, "hands": 92, "steal": 76,
        "speed": 86, "stamina": 94, "emotion": 60, "vertical": 76,
        "off_rebound": 52, "def_rebound": 64, "durability": 92, "def_awareness": 80,
        "off_awareness": 94, "consistency": 94, "on_ball_def": 78, "quickness": 88,
        "potential": 92, "strength": 66, "post_fadeaway": 86, "post_hook": 58,
    },
    "athletic_slasher": {
        "shot_close": 94, "shot_mid": 80, "ball_handle": 88, "shot_3pt": 76, "free_throw": 80,
        "low_post_off": 76, "layup": 96, "standing_layup": 92, "driving_layup": 97,
        "spin_layup": 94, "euro_layup": 95, "hop_layup": 94, "runner": 88,
        "dunk": 98, "standing_dunk": 88, "shot_traffic": 92, "shot_off_dribble": 84,
        "hustle": 92, "off_hand_dribble": 86, "ball_security": 84, "pass": 80,
        "low_post_def": 74, "post_control": 76, "block": 80, "hands": 92, "steal": 88,
        "speed": 96, "stamina": 96, "emotion": 70, "vertical": 98,
        "off_rebound": 75, "def_rebound": 80, "durability": 94, "def_awareness": 84,
        "off_awareness": 88, "consistency": 88, "on_ball_def": 88, "quickness": 96,
        "potential": 95, "strength": 84, "post_fadeaway": 76, "post_hook": 70,
    },
    "playmaker_pg": {
        "shot_close": 84, "shot_mid": 86, "ball_handle": 97, "shot_3pt": 85, "free_throw": 90,
        "low_post_off": 62, "layup": 92, "standing_layup": 84, "driving_layup": 92,
        "spin_layup": 92, "euro_layup": 92, "hop_layup": 92, "runner": 94,
        "dunk": 68, "standing_dunk": 45, "shot_traffic": 86, "shot_off_dribble": 90,
        "hustle": 90, "off_hand_dribble": 96, "ball_security": 95, "pass": 98,
        "low_post_def": 58, "post_control": 62, "block": 52, "hands": 96, "steal": 92,
        "speed": 94, "stamina": 96, "emotion": 65, "vertical": 82,
        "off_rebound": 54, "def_rebound": 68, "durability": 92, "def_awareness": 86,
        "off_awareness": 96, "consistency": 92, "on_ball_def": 88, "quickness": 96,
        "potential": 94, "strength": 68, "post_fadeaway": 74, "post_hook": 55,
    },
    "dominant_big": {
        "shot_close": 95, "shot_mid": 78, "ball_handle": 64, "shot_3pt": 68, "free_throw": 75,
        "low_post_off": 94, "layup": 90, "standing_layup": 96, "driving_layup": 86,
        "spin_layup": 80, "euro_layup": 76, "hop_layup": 82, "runner": 72,
        "dunk": 94, "standing_dunk": 98, "shot_traffic": 92, "shot_off_dribble": 70,
        "hustle": 92, "off_hand_dribble": 64, "ball_security": 74, "pass": 74,
        "low_post_def": 96, "post_control": 94, "block": 96, "hands": 90, "steal": 70,
        "speed": 74, "stamina": 92, "emotion": 65, "vertical": 86,
        "off_rebound": 94, "def_rebound": 96, "durability": 94, "def_awareness": 94,
        "off_awareness": 90, "consistency": 90, "on_ball_def": 78, "quickness": 72,
        "potential": 94, "strength": 96, "post_fadeaway": 86, "post_hook": 94,
    },
    "demigod_99": {k: 99 for k, _, _ in RATING_FIELDS},
}


class BitBuffer:
    """MSB-first bit-level reader/writer matching NBA 2K14's non-byte-aligned .ROS streams."""

    def __init__(self, data: bytearray):
        self.data = data

    def read_bits(self, bit_pos: int, nbits: int) -> int:
        v = 0
        d = self.data
        for i in range(nbits):
            p = bit_pos + i
            v = (v << 1) | ((d[p >> 3] >> (7 - (p & 7))) & 1)
        return v

    def write_bits(self, bit_pos: int, nbits: int, value: int) -> None:
        d = self.data
        for i in range(nbits):
            bit = (value >> (nbits - 1 - i)) & 1
            p = bit_pos + i
            byte_idx = p >> 3
            mask = 1 << (7 - (p & 7))
            if bit:
                d[byte_idx] |= mask
            else:
                d[byte_idx] &= (~mask & 0xFF)

    def read_bytes(self, bit_pos: int, nbytes: int) -> bytes:
        return bytes(self.read_bits(bit_pos + i * 8, 8) for i in range(nbytes))

    def write_bytes(self, bit_pos: int, raw: bytes) -> None:
        for i, b in enumerate(raw):
            self.write_bits(bit_pos + i * 8, 8, b)

    def copy_bits(self, src_bit: int, dst_bit: int, nbits: int) -> None:
        # Byte-at-a-time where possible for speed
        full_bytes = nbits // 8
        rem_bits = nbits % 8
        for i in range(full_bytes):
            b = self.read_bits(src_bit + i * 8, 8)
            self.write_bits(dst_bit + i * 8, 8, b)
        if rem_bits:
            v = self.read_bits(src_bit + full_bytes * 8, rem_bits)
            self.write_bits(dst_bit + full_bytes * 8, rem_bits, v)


class RosterFile:
    def __init__(self, raw_bytes: bytes, path: Path | None = None):
        self.path = path
        self.buf = bytearray(raw_bytes)
        self.bb = BitBuffer(self.buf)
        self._verify_header()

    @classmethod
    def from_file(cls, path: str | Path) -> "RosterFile":
        p = Path(path)
        return cls(p.read_bytes(), path=p)

    def _verify_header(self) -> None:
        if len(self.buf) < 2_500_000:
            raise ValueError("File is too small to be a valid NBA 2K14 .ROS roster file.")
        stored_crc = struct.unpack(">I", self.buf[:4])[0]
        calc_crc = binascii.crc32(self.buf[4:]) & 0xFFFFFFFF
        self.crc_valid_on_load = (stored_crc == calc_crc)

        # Sanity-check Player 0 Height/Weight and Team 0..29 structure
        p0_h = struct.unpack(">f", self.bb.read_bytes(P0_POR - 16 * 8, 4))[0]
        if not (140.0 <= p0_h <= 250.0):
            raise ValueError(
                f"Roster layout mismatch (Player 0 height={p0_h:.2f}). "
                "Make sure this is an NBA 2K14 PC .ROS roster file."
            )

    def read_utf16(self, char_off: int, max_len: int = 32) -> str:
        p = NAME_BASE + char_off * 2
        if p < NAME_BASE or p >= len(self.buf) - 1:
            return ""
        chars: list[str] = []
        for _ in range(max_len):
            if p >= len(self.buf) - 1:
                break
            c = struct.unpack_from("<H", self.buf, p)[0]
            p += 2
            if c == 0:
                break
            chars.append(chr(c))
        return "".join(chars)

    def string_capacity(self, char_off: int) -> int:
        """Measure existing null-terminated UTF-16LE slot length (in characters)."""
        p = NAME_BASE + char_off * 2
        n = 0
        while p + 1 < len(self.buf) and n < 64:
            if struct.unpack_from("<H", self.buf, p)[0] == 0:
                break
            n += 1
            p += 2
        return n

    def write_utf16_in_place(self, char_off: int, text: str, max_chars: int = 16) -> None:
        """Write a UTF-16LE null-terminated string safely inside a pre-allocated slot."""
        clean = text.strip()[:max_chars]
        p = NAME_BASE + char_off * 2
        # Clear up to max_chars + 1 (preserving null terminator)
        for i in range(max_chars):
            ch = ord(clean[i]) if i < len(clean) else 0
            struct.pack_into("<H", self.buf, p + i * 2, ch)
        struct.pack_into("<H", self.buf, p + max_chars * 2, 0)

    def _player_base(self, pid: int) -> int:
        return P0_POR + pid * P_STRIDE

    def _team_base(self, tid: int) -> int:
        return T0_NAME + tid * T_STRIDE

    def read_player(self, pid: int) -> dict[str, Any]:
        cur = self._player_base(pid)
        ln_co = self.bb.read_bits(cur - 26 * 8, 16)
        fn_co = self.bb.read_bits(cur - 22 * 8, 16)
        last_name = self.read_utf16(ln_co)
        first_name = self.read_utf16(fn_co)
        height_cm = struct.unpack(">f", self.bb.read_bytes(cur - 16 * 8, 4))[0]
        weight_lbs = struct.unpack(">f", self.bb.read_bytes(cur - 12 * 8, 4))[0]
        is_fa1 = self.bb.read_bits(cur - 8 * 8, 16)
        tid1 = self.bb.read_bits(cur - 5 * 8, 8)
        por = self.bb.read_bits(cur, 16)
        yr = self.bb.read_bits(cur + 16, 12)
        mo = self.bb.read_bits(cur + 28, 4)
        dy = self.bb.read_bits(cur + 32, 5)
        jersey = self.bb.read_bits(cur + 5 * 8 + 4, 8)
        pos1 = self.bb.read_bits(cur + 25 * 8, 3)
        pos2 = self.bb.read_bits(cur + 25 * 8 + 3, 3)
        cf_id = self.bb.read_bits(cur + 30 * 8 + 2, 16)
        generic_face = self.bb.read_bits(cur + 121 * 8 + 2, 1)
        body_type = self.bb.read_bits(cur + 121 * 8 + 4, 2)
        muscle_tone = self.bb.read_bits(cur + 121 * 8 + 6, 1)
        skin_tone = self.bb.read_bits(cur + 121 * 8 + 7, 3)
        ratings = {}
        for i, (key, _, _) in enumerate(RATING_FIELDS):
            raw_v = self.bb.read_bits(cur + (323 + i) * 8 + 4, 8)
            ratings[key] = min(99, max(25, raw_v // 3 + 25))

        return {
            "pid": pid,
            "first_name": first_name,
            "last_name": last_name,
            "fn_char_off": fn_co,
            "ln_char_off": ln_co,
            "height_cm": round(height_cm, 2),
            "weight_lbs": round(weight_lbs, 1),
            "on_team": is_fa1 == 266,
            "team_id": tid1 if is_fa1 == 266 else -1,
            "portrait_id": por,
            "cf_id": cf_id,
            "generic_face": bool(generic_face),
            "birth_year": yr,
            "birth_month": mo,
            "birth_day": dy,
            "jersey": jersey,
            "pos1": pos1,
            "pos2": pos2,
            "body_type": body_type,
            "muscle_tone": muscle_tone,
            "skin_tone": skin_tone,
            "ratings": ratings,
            "is_blank": last_name.startswith("****") or first_name.startswith("****"),
        }

    def list_teams(self) -> list[dict[str, Any]]:
        teams: list[dict[str, Any]] = []
        for tid in range(NUM_TEAMS):
            tcur = self._team_base(tid)
            nm_co = self.bb.read_bits(tcur, 16)
            ab_co = self.bb.read_bits(tcur + 4 * 8, 16)
            ct_co = self.bb.read_bits(tcur + 8 * 8, 16)
            name = self.read_utf16(nm_co)
            abbr = self.read_utf16(ab_co)
            city = self.read_utf16(ct_co)

            roster_pids: list[int] = []
            for k in range(20):
                hi = self.bb.read_bits(tcur - 82 * 8 + k * 32, 16)
                lo = self.bb.read_bits(tcur - 82 * 8 + k * 32 + 16, 16)
                if hi == 0x0103 and lo < NUM_PLAYERS:
                    roster_pids.append(lo)

            if tid < 30:
                cat = "NBA"
            elif 34 <= tid <= 47:
                cat = "Euroleague"
            elif tid == 48:
                cat = "Special"
            elif 51 <= tid <= 84:
                cat = "Classic"
            elif tid in (30, 31, 32, 33, 85, 86, 87, 88, 89, 90):
                cat = "Special"
            else:
                cat = "Unused"

            # Skip tutorial & empty unused slots from main dropdowns unless useful
            if tid in (49, 50) or cat == "Unused":
                continue

            full_label = f"{city} {name}".strip() if city and city.lower() not in name.lower() else name
            teams.append({
                "tid": tid,
                "city": city,
                "name": name,
                "abbr": abbr,
                "label": full_label,
                "category": cat,
                "player_count": len(roster_pids),
                "roster_pids": roster_pids,
            })
        return teams

    def list_custom_players(self) -> list[dict[str, Any]]:
        """List already-created players in the CAP/blank pool (pid 966..1383)."""
        out = []
        for pid in range(966, 1384):
            p = self.read_player(pid)
            if not p["is_blank"] and (p["first_name"] or p["last_name"]):
                out.append({
                    "pid": pid,
                    "name": f"{p['first_name']} {p['last_name']}".strip(),
                    "cf_id": p["cf_id"],
                    "team_id": p["team_id"],
                    "jersey": p["jersey"],
                    "pos": POSITIONS[p["pos1"]] if p["pos1"] < len(POSITIONS) else "SG",
                })
        return out

    def find_next_blank_player_slot(self) -> int:
        """Return the first unused blank slot in pid 966..1349 (reserving 1350..1383 for custom team names)."""
        for pid in range(966, 1350):
            cur = self._player_base(pid)
            ln = self.read_utf16(self.bb.read_bits(cur - 26 * 8, 16))
            fn = self.read_utf16(self.bb.read_bits(cur - 22 * 8, 16))
            if ln.startswith("****") and fn.startswith("****"):
                return pid
        raise RuntimeError("No unused blank player slots remaining in this roster file!")

    def _allocate_team_string_slot(self, text: str, max_chars: int = 16) -> int:
        """
        Allocate an unused 16-char string buffer from high reserved slots (pid 1350..1383)
        so renaming a custom team never truncates or overflows short original strings.
        """
        for pid in range(1383, 1349, -1):
            cur = self._player_base(pid)
            for off_b in (-26, -22):
                co = self.bb.read_bits(cur + off_b * 8, 16)
                existing = self.read_utf16(co)
                if existing.startswith("****"):
                    self.write_utf16_in_place(co, text, max_chars=max_chars)
                    return co
        raise RuntimeError("No unused string slots available for custom team name.")

    def rename_team(self, tid: int, city: str, name: str, abbr: str) -> None:
        tcur = self._team_base(tid)
        if name.strip():
            nm_co = self._allocate_team_string_slot(name.strip(), max_chars=16)
            self.bb.write_bits(tcur, 16, nm_co)
        if abbr.strip():
            ab_co = self._allocate_team_string_slot(abbr.strip().upper()[:4], max_chars=4)
            self.bb.write_bits(tcur + 4 * 8, 16, ab_co)
        if city.strip():
            ct_co = self._allocate_team_string_slot(city.strip(), max_chars=16)
            self.bb.write_bits(tcur + 8 * 8, 16, ct_co)
            self.bb.write_bits(tcur + 12 * 8, 16, ct_co)

    def remove_player_from_all_teams(self, pid: int) -> None:
        for tid in range(NUM_TEAMS):
            tcur = self._team_base(tid)
            # Compact roster slots if pid is present
            pids = []
            found = False
            for k in range(20):
                hi = self.bb.read_bits(tcur - 82 * 8 + k * 32, 16)
                lo = self.bb.read_bits(tcur - 82 * 8 + k * 32 + 16, 16)
                if hi == 0x0103 and lo == pid:
                    found = True
                elif hi == 0x0103:
                    pids.append(lo)
            if found:
                for k in range(20):
                    if k < len(pids):
                        self.bb.write_bits(tcur - 82 * 8 + k * 32, 16, 0x0103)
                        self.bb.write_bits(tcur - 82 * 8 + k * 32 + 16, 16, pids[k])
                    else:
                        self.bb.write_bits(tcur - 82 * 8 + k * 32, 32, 0)
                # Keep Team.NumPlayers (+43B) in sync with active roster count
                self.bb.write_bits(tcur + 43 * 8, 8, len(pids))
                # Clear any dangling references to pid in this team's 35 lineup slots (+126B..+266B)
                if pids:
                    fallback = pids[0]
                    for slot_i in range(35):
                        off_b = tcur + (126 + slot_i * 4) * 8
                        if self.bb.read_bits(off_b, 16) == 0x0103 and self.bb.read_bits(off_b + 16, 16) == pid:
                            self.bb.write_bits(off_b + 16, 16, fallback)

    def add_player_to_team(self, pid: int, tid: int, make_starter: bool = True, pos1: int = 1) -> dict[str, Any]:
        """Assign pid to team tid (never overwriting stars; puts in open slot or last bench slot)."""
        self.remove_player_from_all_teams(pid)
        tcur = self._team_base(tid)

        # Read existing roster slots
        slots: list[int] = []
        for k in range(20):
            hi = self.bb.read_bits(tcur - 82 * 8 + k * 32, 16)
            lo = self.bb.read_bits(tcur - 82 * 8 + k * 32 + 16, 16)
            if hi == 0x0103 and lo < NUM_PLAYERS:
                slots.append(lo)

        replaced_pid = None
        if len(slots) < 15:
            slots.append(pid)
        else:
            # Replace last bench slot (index 14) so starters stay untouched
            replaced_pid = slots[14]
            slots[14] = pid
            # Mark replaced player as Free Agent cleanly
            rcur = self._player_base(replaced_pid)
            self.bb.write_bits(rcur - 8 * 8, 16, 0)
            self.bb.write_bits(rcur - 5 * 8, 8, 0)
            self.bb.write_bits(rcur + 257 * 8 + 1, 16, 0)
            self.bb.write_bits(rcur + 260 * 8 + 1, 8, 0)

        # Write updated roster array AND update Team.NumPlayers (+43B)!
        for k in range(20):
            if k < len(slots):
                self.bb.write_bits(tcur - 82 * 8 + k * 32, 16, 0x0103)
                self.bb.write_bits(tcur - 82 * 8 + k * 32 + 16, 16, slots[k])
            else:
                self.bb.write_bits(tcur - 82 * 8 + k * 32, 32, 0)
        self.bb.write_bits(tcur + 43 * 8, 8, len(slots))

        # Optionally insert into starting 5 lineup slots matching primary position (0..4)
        if make_starter:
            start_idx = max(0, min(4, pos1))
            # Exact verified 2K14 lineup tables of (0x0103, pid) 32-bit pairs:
            # +126B (10-man active rotation: starters 0..4, bench 5..9)
            # +166B, +186B, +206B, +226B, +246B (five 5-man situational lineups)
            rot_pids: list[int] = []
            for i in range(10):
                off_b = tcur + (126 + i * 4) * 8
                if self.bb.read_bits(off_b, 16) == 0x0103:
                    rot_pids.append(self.bb.read_bits(off_b + 16, 16))
            old_starter = rot_pids[start_idx] if start_idx < len(rot_pids) else None

            for table_off in (126, 166, 186, 206, 226, 246):
                off_b = tcur + (table_off + start_idx * 4) * 8
                if self.bb.read_bits(off_b, 16) == 0x0103:
                    self.bb.write_bits(off_b + 16, 16, pid)

            # Keep bumped starter in the 10-man bench rotation (slot 9) if not already on bench
            if old_starter is not None and old_starter != pid and old_starter not in rot_pids[5:]:
                bench_off = tcur + (126 + 9 * 4) * 8
                if self.bb.read_bits(bench_off, 16) == 0x0103:
                    self.bb.write_bits(bench_off + 16, 16, old_starter)

        # Set player's TeamID1 / IsFA1 and TeamID2 / IsFA2
        pcur = self._player_base(pid)
        self.bb.write_bits(pcur - 8 * 8, 16, 266)
        self.bb.write_bits(pcur - 5 * 8, 8, tid)
        self.bb.write_bits(pcur + 257 * 8 + 1, 16, 266)
        self.bb.write_bits(pcur + 260 * 8 + 1, 8, tid)

        return {"team_id": tid, "roster_size": len(slots), "replaced_pid": replaced_pid}

    def upsert_custom_player(
        self,
        *,
        first_name: str,
        last_name: str,
        cf_id: int,
        height_cm: float,
        weight_lbs: float,
        jersey: int,
        pos1: int,
        pos2: int,
        skin_tone: int,
        body_type: int,
        muscle_tone: int,
        birth_year: int,
        birth_month: int,
        birth_day: int,
        ratings: dict[str, int],
        assignment_mode: str,  # 'nba_team' | 'custom_team' | 'free_agent'
        team_id: int | None = None,
        make_starter: bool = True,
        custom_team_city: str = "",
        custom_team_name: str = "",
        custom_team_abbr: str = "",
        target_pid: int | None = None,
        template_pid: int = 173,  # Kobe Bryant clean active template (animations, jumpshot, gear)
    ) -> dict[str, Any]:
        """
        Create a new custom player in an unused blank slot (or update an existing custom slot),
        preserving all existing NBA stars & teams cleanly.
        """
        is_new = target_pid is None
        pid = self.find_next_blank_player_slot() if target_pid is None else target_pid

        cur = self._player_base(pid)
        # Preserve this slot's own dedicated 16-char Name Bank offsets!
        ln_co = self.bb.read_bits(cur - 26 * 8, 16)
        fn_co = self.bb.read_bits(cur - 22 * 8, 16)
        nk_co = self.bb.read_bits(cur - 18 * 8, 16)

        if is_new:
            # Clone clean active NBA player template (animations, valid flags, tendencies, shoes, contracts)
            # Player record spans from -28B to +427B+4b relative to PortraitID
            src_start = self._player_base(template_pid) - 28 * 8
            dst_start = cur - 28 * 8
            self.bb.copy_bits(src_start, dst_start, P_STRIDE)
            # Restore this slot's own dedicated Name Bank pointers AND SelfID (+296B+7b)!
            self.bb.write_bits(cur - 26 * 8, 16, ln_co)
            self.bb.write_bits(cur - 22 * 8, 16, fn_co)
            self.bb.write_bits(cur - 18 * 8, 16, nk_co)
            self.bb.write_bits(cur + 296 * 8 + 7, 16, pid)

        # Always guarantee SelfID matches this slot's pid
        self.bb.write_bits(cur + 296 * 8 + 7, 16, pid)

        # Write UTF-16LE First & Last Name into this slot's 16-char buffers
        self.write_utf16_in_place(fn_co, first_name or "Player", max_chars=16)
        self.write_utf16_in_place(ln_co, last_name or "Custom", max_chars=16)

        # Physical bio
        h_cm = max(155.0, min(235.0, float(height_cm)))
        w_lbs = max(130.0, min(360.0, float(weight_lbs)))
        self.bb.write_bytes(cur - 16 * 8, struct.pack(">f", h_cm))
        self.bb.write_bytes(cur - 12 * 8, struct.pack(">f", w_lbs))

        # Cyberface & Portrait IDs + GenericFace = 0 (REQUIRED so NBA 2K14 loads pngXXXX.iff!)
        self.bb.write_bits(cur, 16, cf_id)
        self.bb.write_bits(cur + 30 * 8 + 2, 16, cf_id)
        self.bb.write_bits(cur + 121 * 8 + 2, 1, 0)

        # Appearance (BodyType 2b, MuscleTone 1b, SkinTone 3b)
        self.bb.write_bits(cur + 121 * 8 + 4, 2, max(0, min(3, int(body_type))))
        self.bb.write_bits(cur + 121 * 8 + 6, 1, max(0, min(1, int(muscle_tone))))
        self.bb.write_bits(cur + 121 * 8 + 7, 3, max(0, min(5, int(skin_tone))))

        # DOB, Jersey #, Positions
        self.bb.write_bits(cur + 16, 12, max(1950, min(2015, int(birth_year))))
        self.bb.write_bits(cur + 28, 4, max(1, min(12, int(birth_month))))
        self.bb.write_bits(cur + 32, 5, max(1, min(31, int(birth_day))))
        self.bb.write_bits(cur + 5 * 8 + 4, 8, max(0, min(99, int(jersey))))
        self.bb.write_bits(cur + 25 * 8, 3, max(0, min(4, int(pos1))))
        self.bb.write_bits(cur + 25 * 8 + 3, 3, max(0, min(5, int(pos2))))

        # All 42 skill ratings
        for key, idx in RATING_KEY_TO_IDX.items():
            if key in ratings:
                val = max(25, min(99, int(ratings[key])))
                encoded = (val - 25) * 3
                self.bb.write_bits(cur + (323 + idx) * 8 + 4, 8, encoded)

        # Team assignment
        team_info: dict[str, Any] = {"mode": assignment_mode}
        if assignment_mode == "free_agent" or team_id is None or team_id < 0:
            self.remove_player_from_all_teams(pid)
            self.bb.write_bits(cur - 8 * 8, 16, 0)
            self.bb.write_bits(cur - 5 * 8, 8, 0)
            self.bb.write_bits(cur + 257 * 8 + 1, 16, 0)
            self.bb.write_bits(cur + 260 * 8 + 1, 8, 0)
            team_info["label"] = "Free Agents"
        else:
            if assignment_mode == "custom_team" and (custom_team_name.strip() or custom_team_city.strip()):
                self.rename_team(team_id, custom_team_city, custom_team_name, custom_team_abbr)
            res = self.add_player_to_team(pid, team_id, make_starter=make_starter, pos1=pos1)
            team_info.update(res)
            tcur = self._team_base(team_id)
            tn = self.read_utf16(self.bb.read_bits(tcur, 16))
            tc = self.read_utf16(self.bb.read_bits(tcur + 8 * 8, 16))
            team_info["label"] = f"{tc} {tn}".strip()

        return {
            "pid": pid,
            "is_new": is_new,
            "name": f"{first_name} {last_name}".strip(),
            "cf_id": cf_id,
            "team": team_info,
        }

    def update_crc32(self) -> int:
        crc = binascii.crc32(self.buf[4:]) & 0xFFFFFFFF
        struct.pack_into(">I", self.buf, 0, crc)
        return crc

    def save(self, out_path: str | Path | None = None, make_backup: bool = True) -> dict[str, Any]:
        target = Path(out_path) if out_path else self.path
        if target is None:
            raise ValueError("No output path specified for .ROS file.")

        backup_path: str | None = None
        if make_backup and target.exists():
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            bp = target.with_name(f"{target.stem}_backup_{ts}{target.suffix}")
            shutil.copy2(target, bp)
            backup_path = str(bp)

        crc = self.update_crc32()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(bytes(self.buf))
        return {
            "saved_path": str(target),
            "backup_path": backup_path,
            "crc32": f"{crc:#010x}",
            "size": len(self.buf),
        }
