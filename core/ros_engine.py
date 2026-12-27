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

# Verified 0x010B College / School / Country table (544 entries, 171-bit stride, char_off at +48b)
COL0_BASE = 0xECD00 * 8 + 4
COL_STRIDE = 171
NUM_COLLEGES = 544
DEFAULT_COLLEGE_NONE_ID = 304  # "None"
DEFAULT_COLLEGE_PH_ID = 349    # "Philippines"

# Verified 100% bare-arm, zero-accessory gear block (+125B..+137B, 13 bytes)
# Matches Victor Oladipo (188), Anthony Bennett (57), Giannis (36), Udonis Haslem, Tyson Chandler.
# Ensures zero leftover Kobe Bryant (+128B+3..5 = 6, +134B = 0x32) sleeve/color bits ever persist!
CLEAN_GEAR_BYTES_125_137 = bytes([
    0x00, 0x00, 0x00, 0x02, 0xA2, 0x00, 0x00, 0x00, 0x10, 0x2A, 0xAA, 0xAA, 0xA0
])

# Verified blank-slot empty 0x011B career-stat record ID pool (pid 966..1349 -> 0x0525..0x06C7)
BLANK_STAT_ID_MIN = 0x0525
BLANK_STAT_ID_MAX = 0x06C7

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

# Exact verified NBA 2K14 58-tendency table starting at PortraitID + 365B + 4b (8-bit 0..99 values)
TENDENCY_FIELDS: list[tuple[str, str, str]] = [
    ("t_shot", "Overall Shot", "Scoring"),
    ("t_shot_close", "Shot Close", "Scoring"),
    ("t_floater", "Floater / Runner", "Scoring"),
    ("t_shot_mid", "Shot Mid-Range", "Scoring"),
    ("t_shot_3pt", "Shot 3PT", "Scoring"),
    ("t_drive_lane", "Drive the Lane", "Driving"),
    ("t_drive_right", "Drive Right vs Left", "Driving"),
    ("t_pullup", "Pull-Up / Off Dribble", "Scoring"),
    ("t_pump_fake", "Pump Fake", "Scoring"),
    ("t_triple_threat_jab", "Triple Threat Jab", "Driving"),
    ("t_triple_threat_idle", "Triple Threat Pass / Idle", "Playmaking"),
    ("t_triple_threat_shoot", "Triple Threat Shoot", "Scoring"),
    ("t_sizeup", "Sizeup / Iso Setup", "Driving"),
    ("t_crossover", "Crossover", "Driving"),
    ("t_spin", "Spin Move", "Driving"),
    ("t_stepback", "Stepback", "Driving"),
    ("t_half_spin", "Half Spin", "Driving"),
    ("t_double_cross", "Double Crossover", "Driving"),
    ("t_behind_back", "Behind the Back", "Driving"),
    ("t_hesitation", "Hesitation", "Driving"),
    ("t_in_and_out", "In and Out", "Driving"),
    ("t_dribble_drive", "Attack Off Dribble", "Driving"),
    ("t_dribble_combo", "Dribble Combo", "Driving"),
    ("t_finish_strong", "Finish / Use Glass", "Finishing"),
    ("t_attack_basket", "Attack Basket", "Finishing"),
    ("t_pass_out", "Pass Out of Drive", "Playmaking"),
    ("t_euro_hop_layup", "Acrobatic / Euro Layup", "Finishing"),
    ("t_driving_dunk", "Driving Dunk", "Finishing"),
    ("t_crash_hustle", "Crash / Hustle", "Finishing"),
    ("t_draw_foul", "Draw Foul", "Finishing"),
    ("t_post_up", "Post Up", "Post Game"),
    ("t_post_balance", "Post Side Balance", "Post Game"),
    ("t_post_dropstep", "Post Dropstep", "Post Game"),
    ("t_post_spin", "Post Spin", "Post Game"),
    ("t_post_hop", "Post Hop Shot", "Post Game"),
    ("t_post_faceup", "Post Faceup", "Post Game"),
    ("t_post_stepback", "Post Stepback", "Post Game"),
    ("t_post_backdown", "Post Backdown", "Post Game"),
    ("t_post_drive", "Post Drive", "Post Game"),
    ("t_post_hook", "Post Hook / Shimmy", "Post Game"),
    ("t_post_up_under", "Post Up-and-Under", "Post Game"),
    ("t_post_fadeaway", "Post Fadeaway", "Post Game"),
    ("t_post_pass", "Pass Out of Post", "Post Game"),
    ("t_post_shimmy", "Post Shimmy Fade", "Post Game"),
    ("t_putback_tip", "Putback / Offensive Crash", "Finishing"),
    ("t_touches", "Touches", "Playmaking"),
    ("t_standing_dunk", "Standing / Alley-Oop Dunk", "Finishing"),
    ("t_attack_rim", "Attack Rim Aggression", "Finishing"),
    ("t_play_pass_lane", "Play Passing Lane", "Defense"),
    ("t_take_charge", "Take Charge", "Defense"),
    ("t_on_ball_steal", "On-Ball Steal", "Defense"),
    ("t_contest_shot", "Contest Shot", "Defense"),
    ("t_commit_foul", "Commit Foul", "Defense"),
    ("t_help_defense", "Help Defense / Hard Foul", "Defense"),
    ("t_block_shot", "Block Shot", "Defense"),
    ("t_use_pick", "Use Pick & Roll", "Playmaking"),
    ("t_flashy_pass", "Flashy Pass", "Playmaking"),
    ("t_alley_oop_pass", "Dish / Alley-Oop Pass", "Playmaking"),
]

TENDENCY_KEY_TO_IDX = {k: i for i, (k, _, _) in enumerate(TENDENCY_FIELDS)}

TENDENCY_PRESETS: dict[str, dict[str, int]] = {
    "all_around_star": {
        "t_shot": 92, "t_shot_close": 65, "t_floater": 30, "t_shot_mid": 75, "t_shot_3pt": 65,
        "t_drive_lane": 85, "t_drive_right": 52, "t_pullup": 80, "t_pump_fake": 35,
        "t_triple_threat_jab": 45, "t_triple_threat_idle": 55, "t_triple_threat_shoot": 45,
        "t_sizeup": 65, "t_crossover": 60, "t_spin": 45, "t_stepback": 60, "t_half_spin": 40,
        "t_double_cross": 55, "t_behind_back": 45, "t_hesitation": 45, "t_in_and_out": 30,
        "t_dribble_drive": 55, "t_dribble_combo": 35, "t_finish_strong": 75, "t_attack_basket": 72,
        "t_pass_out": 28, "t_euro_hop_layup": 65, "t_driving_dunk": 75, "t_crash_hustle": 50,
        "t_draw_foul": 82, "t_post_up": 45, "t_post_balance": 50, "t_post_dropstep": 10,
        "t_post_spin": 15, "t_post_hop": 25, "t_post_faceup": 25, "t_post_stepback": 10,
        "t_post_backdown": 25, "t_post_drive": 20, "t_post_hook": 15, "t_post_up_under": 10,
        "t_post_fadeaway": 35, "t_post_pass": 20, "t_post_shimmy": 15, "t_putback_tip": 25,
        "t_touches": 88, "t_standing_dunk": 55, "t_attack_rim": 85, "t_play_pass_lane": 78,
        "t_take_charge": 20, "t_on_ball_steal": 74, "t_contest_shot": 80, "t_commit_foul": 25,
        "t_help_defense": 72, "t_block_shot": 45, "t_use_pick": 75, "t_flashy_pass": 55,
        "t_alley_oop_pass": 80,
    },
    "sharpshooter": {
        "t_shot": 90, "t_shot_close": 25, "t_floater": 25, "t_shot_mid": 80, "t_shot_3pt": 96,
        "t_drive_lane": 55, "t_drive_right": 50, "t_pullup": 90, "t_pump_fake": 25,
        "t_triple_threat_jab": 25, "t_triple_threat_idle": 65, "t_triple_threat_shoot": 35,
        "t_sizeup": 55, "t_crossover": 45, "t_spin": 20, "t_stepback": 75, "t_half_spin": 25,
        "t_double_cross": 50, "t_behind_back": 25, "t_hesitation": 30, "t_in_and_out": 20,
        "t_dribble_drive": 35, "t_dribble_combo": 30, "t_finish_strong": 70, "t_attack_basket": 40,
        "t_pass_out": 60, "t_euro_hop_layup": 35, "t_driving_dunk": 15, "t_crash_hustle": 35,
        "t_draw_foul": 65, "t_post_up": 5, "t_post_balance": 50, "t_post_dropstep": 0,
        "t_post_spin": 0, "t_post_hop": 5, "t_post_faceup": 15, "t_post_stepback": 10,
        "t_post_backdown": 5, "t_post_drive": 5, "t_post_hook": 5, "t_post_up_under": 0,
        "t_post_fadeaway": 15, "t_post_pass": 10, "t_post_shimmy": 5, "t_putback_tip": 5,
        "t_touches": 82, "t_standing_dunk": 5, "t_attack_rim": 45, "t_play_pass_lane": 72,
        "t_take_charge": 30, "t_on_ball_steal": 68, "t_contest_shot": 65, "t_commit_foul": 30,
        "t_help_defense": 45, "t_block_shot": 20, "t_use_pick": 88, "t_flashy_pass": 50,
        "t_alley_oop_pass": 85,
    },
    "athletic_slasher": {
        "t_shot": 92, "t_shot_close": 85, "t_floater": 35, "t_shot_mid": 55, "t_shot_3pt": 45,
        "t_drive_lane": 98, "t_drive_right": 52, "t_pullup": 65, "t_pump_fake": 25,
        "t_triple_threat_jab": 40, "t_triple_threat_idle": 65, "t_triple_threat_shoot": 35,
        "t_sizeup": 75, "t_crossover": 75, "t_spin": 65, "t_stepback": 65, "t_half_spin": 55,
        "t_double_cross": 75, "t_behind_back": 55, "t_hesitation": 55, "t_in_and_out": 40,
        "t_dribble_drive": 70, "t_dribble_combo": 45, "t_finish_strong": 85, "t_attack_basket": 85,
        "t_pass_out": 15, "t_euro_hop_layup": 82, "t_driving_dunk": 99, "t_crash_hustle": 55,
        "t_draw_foul": 92, "t_post_up": 45, "t_post_balance": 50, "t_post_dropstep": 15,
        "t_post_spin": 20, "t_post_hop": 20, "t_post_faceup": 20, "t_post_stepback": 10,
        "t_post_backdown": 35, "t_post_drive": 30, "t_post_hook": 20, "t_post_up_under": 10,
        "t_post_fadeaway": 25, "t_post_pass": 20, "t_post_shimmy": 15, "t_putback_tip": 45,
        "t_touches": 88, "t_standing_dunk": 92, "t_attack_rim": 99, "t_play_pass_lane": 85,
        "t_take_charge": 20, "t_on_ball_steal": 80, "t_contest_shot": 90, "t_commit_foul": 20,
        "t_help_defense": 75, "t_block_shot": 65, "t_use_pick": 70, "t_flashy_pass": 60,
        "t_alley_oop_pass": 85,
    },
    "playmaker_pg": {
        "t_shot": 78, "t_shot_close": 45, "t_floater": 65, "t_shot_mid": 65, "t_shot_3pt": 55,
        "t_drive_lane": 96, "t_drive_right": 55, "t_pullup": 78, "t_pump_fake": 15,
        "t_triple_threat_jab": 15, "t_triple_threat_idle": 92, "t_triple_threat_shoot": 8,
        "t_sizeup": 88, "t_crossover": 82, "t_spin": 65, "t_stepback": 60, "t_half_spin": 50,
        "t_double_cross": 80, "t_behind_back": 60, "t_hesitation": 65, "t_in_and_out": 40,
        "t_dribble_drive": 75, "t_dribble_combo": 40, "t_finish_strong": 75, "t_attack_basket": 52,
        "t_pass_out": 48, "t_euro_hop_layup": 45, "t_driving_dunk": 20, "t_crash_hustle": 72,
        "t_draw_foul": 80, "t_post_up": 15, "t_post_balance": 50, "t_post_dropstep": 0,
        "t_post_spin": 0, "t_post_hop": 15, "t_post_faceup": 45, "t_post_stepback": 5,
        "t_post_backdown": 15, "t_post_drive": 15, "t_post_hook": 5, "t_post_up_under": 0,
        "t_post_fadeaway": 15, "t_post_pass": 15, "t_post_shimmy": 10, "t_putback_tip": 10,
        "t_touches": 99, "t_standing_dunk": 5, "t_attack_rim": 55, "t_play_pass_lane": 92,
        "t_take_charge": 35, "t_on_ball_steal": 88, "t_contest_shot": 78, "t_commit_foul": 28,
        "t_help_defense": 85, "t_block_shot": 20, "t_use_pick": 90, "t_flashy_pass": 85,
        "t_alley_oop_pass": 99,
    },
    "dominant_big": {
        "t_shot": 92, "t_shot_close": 85, "t_floater": 25, "t_shot_mid": 60, "t_shot_3pt": 15,
        "t_drive_lane": 35, "t_drive_right": 50, "t_pullup": 15, "t_pump_fake": 25,
        "t_triple_threat_jab": 30, "t_triple_threat_idle": 40, "t_triple_threat_shoot": 60,
        "t_sizeup": 10, "t_crossover": 10, "t_spin": 50, "t_stepback": 10, "t_half_spin": 10,
        "t_double_cross": 5, "t_behind_back": 5, "t_hesitation": 5, "t_in_and_out": 5,
        "t_dribble_drive": 10, "t_dribble_combo": 5, "t_finish_strong": 98, "t_attack_basket": 80,
        "t_pass_out": 20, "t_euro_hop_layup": 35, "t_driving_dunk": 92, "t_crash_hustle": 30,
        "t_draw_foul": 85, "t_post_up": 96, "t_post_balance": 50, "t_post_dropstep": 35,
        "t_post_spin": 40, "t_post_hop": 25, "t_post_faceup": 45, "t_post_stepback": 10,
        "t_post_backdown": 65, "t_post_drive": 30, "t_post_hook": 65, "t_post_up_under": 30,
        "t_post_fadeaway": 45, "t_post_pass": 30, "t_post_shimmy": 25, "t_putback_tip": 75,
        "t_touches": 65, "t_standing_dunk": 99, "t_attack_rim": 95, "t_play_pass_lane": 65,
        "t_take_charge": 10, "t_on_ball_steal": 62, "t_contest_shot": 95, "t_commit_foul": 35,
        "t_help_defense": 75, "t_block_shot": 85, "t_use_pick": 25, "t_flashy_pass": 10,
        "t_alley_oop_pass": 25,
    },
}

# Exact verified NBA 2K14 5 Signature Skill slots (6 bits each, relative to PortraitID).
# Note: The 14 bits between Slot 2 (+304B+7b) and Slot 3 (+306B+4b) store career awards and must not be touched.
SIGNATURE_SKILL_OFFSETS: tuple[int, ...] = (
    303 * 8 + 3,  # Slot 1
    304 * 8 + 1,  # Slot 2
    306 * 8 + 5,  # Slot 3
    307 * 8 + 3,  # Slot 4
    308 * 8 + 1,  # Slot 5
)

# All 38 NBA 2K14 Signature Skills verified directly against retail Roster1.ROS
SIGNATURE_SKILLS: list[dict[str, Any]] = [
    # Scoring & Finishing
    {"id": 1, "name": "Posterizer", "group": "Scoring", "desc": "Triggers contact dunks & boosts dunking over defenders"},
    {"id": 2, "name": "Highlight Film", "group": "Scoring", "desc": "Flashy signature dunks & momentum boost on slams"},
    {"id": 3, "name": "Finisher", "group": "Scoring", "desc": "Reduces contact penalty on contested layups & dunks"},
    {"id": 4, "name": "Acrobat", "group": "Scoring", "desc": "Boosts euro-steps, hop-steps, reverse & change-shot layups"},
    {"id": 5, "name": "Catch and Shoot", "group": "Scoring", "desc": "Shooting boost right off the catch"},
    {"id": 6, "name": "Shot Creator", "group": "Scoring", "desc": "Reduces penalty on pull-ups, stepbacks & off-dribble jumpers"},
    {"id": 7, "name": "Deadeye", "group": "Scoring", "desc": "Reduces defensive closeout penalty on contested jumpers"},
    {"id": 8, "name": "Corner Specialist", "group": "Scoring", "desc": "Boosts 3PT shooting from both corners"},
    {"id": 9, "name": "Screen Outlet", "group": "Scoring", "desc": "Shooting boost right after setting a screen (pick & pop/roll)"},
    {"id": 10, "name": "Post Proficiency", "group": "Scoring", "desc": "Boosts post hooks, fades, dropsteps & up-and-unders"},
    {"id": 20, "name": "Hustle Points", "group": "Scoring", "desc": "Boosts putbacks & shots right after offensive rebounds"},
    {"id": 40, "name": "LeBron Coast to Coast", "group": "Scoring", "desc": "Elite fastbreak speed + contact finishing (LeBron signature)"},
    # Playmaking
    {"id": 11, "name": "Ankle Breaker", "group": "Playmaking", "desc": "Higher chance to stumble defenders on dribble moves"},
    {"id": 12, "name": "Pick & Roll Maestro", "group": "Playmaking", "desc": "Shooting & passing boost coming off a screen"},
    {"id": 13, "name": "One-Man Fastbreak", "group": "Playmaking", "desc": "Speed & ball-handling boost pushing the ball in transition"},
    {"id": 14, "name": "Post Playmaker", "group": "Playmaking", "desc": "Boosts teammates' shots on passes out of the post"},
    {"id": 15, "name": "Dimer", "group": "Playmaking", "desc": "Boosts teammates' shot % off your passes"},
    {"id": 16, "name": "Break Starter", "group": "Playmaking", "desc": "Accurate long outlet passes after grabbing a rebound"},
    {"id": 17, "name": "Alley-Ooper", "group": "Playmaking", "desc": "Higher accuracy throwing alley-oop lobs"},
    {"id": 18, "name": "Flashy Pass", "group": "Playmaking", "desc": "Greatly reduces turnover risk on flashy passes"},
    {"id": 29, "name": "Floor General", "group": "Playmaking", "desc": "Boosts all teammates' offensive awareness while on court"},
    # Defense
    {"id": 21, "name": "Lockdown Defender", "group": "Defense", "desc": "Cancels out opponent's offensive Signature Skills"},
    {"id": 22, "name": "Charge Card", "group": "Defense", "desc": "Higher chance to draw offensive charging fouls"},
    {"id": 23, "name": "Interceptor", "group": "Defense", "desc": "Better steals & deflections in passing lanes"},
    {"id": 24, "name": "Pick Pocket", "group": "Defense", "desc": "Higher success stripping ball handlers cleanly"},
    {"id": 25, "name": "Active Hands", "group": "Defense", "desc": "Strips the ball when opponents gather to shoot or drive"},
    {"id": 26, "name": "Pick Dodger", "group": "Defense", "desc": "Slips cleanly around screens & counters Brick Wall"},
    {"id": 27, "name": "Eraser", "group": "Defense", "desc": "Boosts rim protection & lowers opponent's shot % after blocks"},
    {"id": 28, "name": "Chasedown Artist", "group": "Defense", "desc": "Speed & block boost chasing down fastbreak layups"},
    {"id": 30, "name": "Defensive Anchor", "group": "Defense", "desc": "Boosts all teammates' defensive awareness while on court"},
    # Physical & Intangibles
    {"id": 19, "name": "Brick Wall", "group": "Physical & Mental", "desc": "Sets bone-crushing screens that knock defenders down"},
    {"id": 31, "name": "Bruiser", "group": "Physical & Mental", "desc": "Drains opponent's energy/stamina on every physical bump"},
    {"id": 32, "name": "Scrapper", "group": "Physical & Mental", "desc": "Wins loose balls, boxouts & hustle plays"},
    {"id": 33, "name": "Tenacious Rebounder", "group": "Physical & Mental", "desc": "Dominates boxout battles & pokes rebounds loose"},
    {"id": 34, "name": "Anti-Freeze", "group": "Physical & Mental", "desc": "Prevents going cold after consecutive missed shots"},
    {"id": 35, "name": "Microwave", "group": "Physical & Mental", "desc": "Heats up hot streak in half the made shots"},
    {"id": 36, "name": "Heat Retention", "group": "Physical & Mental", "desc": "Stays on fire twice as long once hot"},
    {"id": 37, "name": "Closer", "group": "Physical & Mental", "desc": "Clutch rating boost in the final minutes & OT"},
]

SIGNATURE_SKILL_BY_ID: dict[int, dict[str, Any]] = {s["id"]: s for s in SIGNATURE_SKILLS}

SIGNATURE_SKILL_PRESETS: dict[str, list[int]] = {
    "all_around_star": [3, 6, 7, 21, 37],
    "sharpshooter": [5, 7, 8, 35, 36],
    "athletic_slasher": [1, 2, 3, 4, 13],
    "playmaker_pg": [11, 12, 15, 18, 29],
    "dominant_big": [1, 10, 19, 27, 33],
    "physical_bruiser": [31, 19, 32, 22, 21],
    "lebron_demigod": [40, 1, 7, 21, 37],
}


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int] | None:
    s = hex_color.strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return None


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{r:02x}{g:02x}{b:02x}"


# Verified NBA 2K14 .ROS Player Gear & Accessories bit-offsets (bit_offset_from_cur, nbits, allowed_max)
GEAR_BIT_LAYOUT: dict[str, tuple[int, int, int]] = {
    "headband":           (125 * 8 + 0, 1, 1),
    "headband_logo":      (138 * 8 + 3, 3, 4),
    "left_arm_sleeve":    (128 * 8 + 0, 3, 7),
    "right_arm_sleeve":   (130 * 8 + 0, 3, 7),
    "left_arm_band":      (127 * 8 + 1, 3, 5),
    "right_arm_band":     (127 * 8 + 4, 3, 4),
    "left_finger_strap":  (130 * 8 + 5, 1, 1),
    "right_finger_strap": (131 * 8 + 0, 1, 1),
    "compression_shorts": (129 * 8 + 6, 1, 1),
    "padded_shorts":      (129 * 8 + 4, 1, 1),
    "left_leg_sleeve":    (131 * 8 + 2, 3, 6),
    "right_leg_sleeve":   (131 * 8 + 6, 3, 5),
    "left_knee":          (132 * 8 + 1, 3, 5),
    "right_knee":         (132 * 8 + 4, 3, 5),
    "left_ankle":         (133 * 8 + 0, 1, 1),
    "right_ankle":        (133 * 8 + 6, 1, 1),
    "socks_length":       (133 * 8 + 1, 3, 4),
}

GEAR_OPTIONS: dict[str, list[dict[str, Any]]] = {
    "headband": [
        {"value": 0, "label": "None"},
        {"value": 1, "label": "Headband"},
    ],
    "headband_logo": [
        {"value": 4, "label": "Front (Default)"},
        {"value": 1, "label": "Left Side (LeBron / Pierce)"},
        {"value": 3, "label": "Right Side (Z-Bo / Cousins)"},
        {"value": 2, "label": "Back"},
        {"value": 0, "label": "Upside Down (Jason Terry)"},
    ],
    "arm_sleeve": [
        {"value": 0, "label": "None"},
        {"value": 2, "label": "Classic Wristband (Wilt / West / Noah)"},
        {"value": 4, "label": "Double Wristband / Forearm (Hakeem / Ewing)"},
        {"value": 5, "label": "Shooter / Arm Sleeve (Melo / Wade / Rose)"},
        {"value": 6, "label": "Padded Arm Sleeve (Chris Paul)"},
        {"value": 7, "label": "Full Padded Sleeve + Band (LeBron)"},
    ],
    "left_arm_band": [
        {"value": 0, "label": "None"},
        {"value": 1, "label": "Thin Forearm Band (Bosh / Hakeem)"},
        {"value": 2, "label": "Bicep Band (Nene)"},
        {"value": 3, "label": "MJ '86 Forearm Band"},
        {"value": 4, "label": "Elbow / Upper Arm Band (MJ '98 / AI / Pierce)"},
        {"value": 5, "label": "Elbow Pad (Kobe '01)"},
    ],
    "right_arm_band": [
        {"value": 0, "label": "None"},
        {"value": 1, "label": "Thin Forearm Band"},
        {"value": 2, "label": "Bicep Band (David West / Pippen)"},
        {"value": 3, "label": "Forearm Band (Bosh / Kukoc)"},
        {"value": 4, "label": "Elbow / Upper Arm Band (Pippen / Marion)"},
    ],
    "compression_shorts": [
        {"value": 1, "label": "Modern Compression Shorts (Visible Under-Shorts)"},
        {"value": 0, "label": "None — Bare Thighs / Retro Shorts Look"},
    ],
    "padded_shorts": [
        {"value": 0, "label": "None"},
        {"value": 1, "label": "Padded / Hex Compression Shorts (Kobe / LeBron / Wade)"},
    ],
    "left_leg_sleeve": [
        {"value": 0, "label": "None"},
        {"value": 1, "label": "Short Calf Sleeve"},
        {"value": 2, "label": "Padded Calf Sleeve (Melo / Pierce / Boozer)"},
        {"value": 4, "label": "Full Leg Sleeve / 3/4 Tights (D-Rose / Al Jefferson)"},
        {"value": 5, "label": "Padded Full Leg Sleeve"},
        {"value": 6, "label": "MJ Iconic Single Left Calf Sleeve"},
    ],
    "right_leg_sleeve": [
        {"value": 0, "label": "None"},
        {"value": 1, "label": "Short Calf Sleeve"},
        {"value": 2, "label": "Padded Calf Sleeve (Melo / Pierce / Boozer)"},
        {"value": 4, "label": "Full Leg Sleeve / 3/4 Tights (D-Rose / Al Jefferson)"},
        {"value": 5, "label": "Padded Full Leg Sleeve"},
    ],
    "knee": [
        {"value": 0, "label": "None"},
        {"value": 1, "label": "Knee Strap (D-Rose / Rondo / Magic)"},
        {"value": 2, "label": "Padded Knee Sleeve / Hex Pad (Kobe / KD / Curry / Wade)"},
        {"value": 3, "label": "Classic Knee Pad (CP3 / Horace Grant / Worthy)"},
        {"value": 4, "label": "Knee Brace (Tim Duncan / Hinrich / Vince Carter)"},
        {"value": 5, "label": "Double Knee Pad (Jamal Crawford / John Wall)"},
    ],
    "socks_length": [
        {"value": 1, "label": "Short (Modern NBA Low)"},
        {"value": 2, "label": "Medium (Crew — LeBron / Melo / Rose)"},
        {"value": 3, "label": "Medium Long (Mid-Calf — MCW / Noel)"},
        {"value": 4, "label": "Long / High Retro Socks (Bird / Russell / Wilt)"},
    ],
}

GEAR_PRESETS: dict[str, dict[str, int]] = {
    "clean": {
        "headband": 0, "headband_logo": 4,
        "left_arm_sleeve": 0, "right_arm_sleeve": 0,
        "left_arm_band": 0, "right_arm_band": 0,
        "left_finger_strap": 0, "right_finger_strap": 0,
        "compression_shorts": 1, "padded_shorts": 0,
        "left_leg_sleeve": 0, "right_leg_sleeve": 0,
        "left_knee": 0, "right_knee": 0,
        "left_ankle": 0, "right_ankle": 0,
        "socks_length": 1,
    },
    "kobe": {
        "headband": 0, "headband_logo": 4,
        "left_arm_sleeve": 0, "right_arm_sleeve": 5,
        "left_arm_band": 0, "right_arm_band": 0,
        "left_finger_strap": 0, "right_finger_strap": 1,
        "compression_shorts": 1, "padded_shorts": 1,
        "left_leg_sleeve": 0, "right_leg_sleeve": 0,
        "left_knee": 0, "right_knee": 2,
        "left_ankle": 0, "right_ankle": 0,
        "socks_length": 1,
    },
    "lebron": {
        "headband": 1, "headband_logo": 1,
        "left_arm_sleeve": 7, "right_arm_sleeve": 7,
        "left_arm_band": 0, "right_arm_band": 0,
        "left_finger_strap": 0, "right_finger_strap": 0,
        "compression_shorts": 1, "padded_shorts": 1,
        "left_leg_sleeve": 0, "right_leg_sleeve": 0,
        "left_knee": 0, "right_knee": 0,
        "left_ankle": 0, "right_ankle": 0,
        "socks_length": 2,
    },
    "melo": {
        "headband": 1, "headband_logo": 4,
        "left_arm_sleeve": 0, "right_arm_sleeve": 5,
        "left_arm_band": 0, "right_arm_band": 0,
        "left_finger_strap": 0, "right_finger_strap": 0,
        "compression_shorts": 1, "padded_shorts": 1,
        "left_leg_sleeve": 2, "right_leg_sleeve": 2,
        "left_knee": 0, "right_knee": 0,
        "left_ankle": 0, "right_ankle": 0,
        "socks_length": 2,
    },
    "drose": {
        "headband": 0, "headband_logo": 4,
        "left_arm_sleeve": 5, "right_arm_sleeve": 0,
        "left_arm_band": 0, "right_arm_band": 0,
        "left_finger_strap": 0, "right_finger_strap": 0,
        "compression_shorts": 1, "padded_shorts": 0,
        "left_leg_sleeve": 4, "right_leg_sleeve": 4,
        "left_knee": 1, "right_knee": 1,
        "left_ankle": 1, "right_ankle": 1,
        "socks_length": 2,
    },
    "mj98": {
        "headband": 0, "headband_logo": 4,
        "left_arm_sleeve": 0, "right_arm_sleeve": 0,
        "left_arm_band": 4, "right_arm_band": 0,
        "left_finger_strap": 0, "right_finger_strap": 0,
        "compression_shorts": 1, "padded_shorts": 0,
        "left_leg_sleeve": 6, "right_leg_sleeve": 0,
        "left_knee": 0, "right_knee": 0,
        "left_ankle": 0, "right_ankle": 0,
        "socks_length": 1,
    },
    "shooter": {
        "headband": 0, "headband_logo": 4,
        "left_arm_sleeve": 0, "right_arm_sleeve": 5,
        "left_arm_band": 0, "right_arm_band": 0,
        "left_finger_strap": 0, "right_finger_strap": 0,
        "compression_shorts": 1, "padded_shorts": 0,
        "left_leg_sleeve": 0, "right_leg_sleeve": 0,
        "left_knee": 2, "right_knee": 2,
        "left_ankle": 0, "right_ankle": 0,
        "socks_length": 3,
    },
    "retro80s": {
        "headband": 0, "headband_logo": 4,
        "left_arm_sleeve": 2, "right_arm_sleeve": 2,
        "left_arm_band": 0, "right_arm_band": 0,
        "left_finger_strap": 0, "right_finger_strap": 0,
        "compression_shorts": 0, "padded_shorts": 0,
        "left_leg_sleeve": 0, "right_leg_sleeve": 0,
        "left_knee": 0, "right_knee": 0,
        "left_ankle": 0, "right_ankle": 0,
        "socks_length": 4,
    },
}

# Verified retail NBA 2K14 3D cyberface bases with built-in 3D Goggles / Glasses / Face Mask
GOGGLES_HEADSHAPES: list[dict[str, str]] = [
    {"id": "0909", "file": "png0909.iff", "name": "Amar'e Stoudemire", "style": "Modern Clear Sports Goggles"},
    {"id": "1019", "file": "png1019.iff", "name": "Kirk Hinrich", "style": "Sleek Black-Strap Sports Goggles"},
    {"id": "1735", "file": "png1735.iff", "name": "Horace Grant ('93 Bulls)", "style": "Iconic 90s Rec-Specs Goggles"},
    {"id": "1977", "file": "png1977.iff", "name": "Kurt Rambis ('87 Lakers)", "style": "Classic 80s Horn-Rimmed Glasses"},
    {"id": "0776", "file": "png0776.iff", "name": "James Worthy ('87 Lakers)", "style": "Classic 80s Wraparound Clear Goggles"},
    {"id": "0579", "file": "png0579.iff", "name": "Richard 'Rip' Hamilton", "style": "Clear Protective Face Mask"},
]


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
        college_tag = self.bb.read_bits(cur + 8 * 8, 16)
        college_id = self.bb.read_bits(cur + 10 * 8, 16) if college_tag == 0x010B else DEFAULT_COLLEGE_NONE_ID
        stat_id = self.bb.read_bits(cur + 18 * 8, 16)
        pos1 = self.bb.read_bits(cur + 25 * 8, 3)
        pos2 = self.bb.read_bits(cur + 25 * 8 + 3, 3)
        hand = self.bb.read_bits(cur + 27 * 8 + 7, 1)  # 0=Left, 1=Right
        dunk_hand = self.bb.read_bits(cur + 28 * 8, 2)  # 0=Left, 1=Right, 2=Either
        cf_id = self.bb.read_bits(cur + 30 * 8 + 2, 16)
        years_pro = self.bb.read_bits(cur + 89 * 8, 5)
        draft_pick = self.bb.read_bits(cur + 195 * 8 + 4, 6)
        draft_round = self.bb.read_bits(cur + 300 * 8 + 5, 2)
        first_season_ptr = self.bb.read_bits(cur + 42 * 8, 16)
        generic_face = self.bb.read_bits(cur + 121 * 8 + 2, 1)
        body_type = self.bb.read_bits(cur + 121 * 8 + 4, 2)
        muscle_tone = self.bb.read_bits(cur + 121 * 8 + 6, 1)
        skin_tone = self.bb.read_bits(cur + 121 * 8 + 7, 3)
        audio_id = self.bb.read_bits(cur + 292 * 8 + 7, 16)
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
            "audio_id": audio_id,
            "college_id": college_id,
            "years_pro": years_pro,
            "draft_round": draft_round,
            "draft_pick": draft_pick,
            "stat_id": stat_id,
            "is_rookie": (years_pro == 0 and first_season_ptr == 0xFFFF),
            "generic_face": bool(generic_face),
            "birth_year": yr,
            "birth_month": mo,
            "birth_day": dy,
            "jersey": jersey,
            "pos1": pos1,
            "pos2": pos2,
            "hand": hand,
            "dunk_hand": dunk_hand,
            "body_type": body_type,
            "muscle_tone": muscle_tone,
            "skin_tone": skin_tone,
            "ratings": ratings,
            "is_blank": last_name.startswith("****") or first_name.startswith("****"),
        }

    def list_colleges(self) -> list[dict[str, Any]]:
        """Read all 544 verified NBA 2K14 Schools / Colleges / Countries directly from the .ROS 0x010B table."""
        items: list[dict[str, Any]] = []
        cid = 0
        while cid < 1024:
            b = COL0_BASE + cid * COL_STRIDE
            if b + COL_STRIDE >= len(self.buf) * 8:
                break
            tag = self.bb.read_bits(b, 16)
            id_val = self.bb.read_bits(b + 16, 16)
            if tag != 0x010B or id_val != cid:
                break
            co = self.bb.read_bits(b + 48, 16)
            name = self.read_utf16(co).strip()
            if name:
                items.append({"id": cid, "name": name})
            cid += 1

        if not items:
            # Safe fallback if a heavily modified roster shifted the 0x010B table
            fallback = [
                (304, "None"), (349, "Philippines"), (180, "High School"),
                (116, "Duke"), (220, "Kentucky"), (306, "North Carolina"),
                (484, "UCLA"), (216, "Kansas"), (450, "Syracuse"),
                (197, "Indiana"), (457, "Texas"), (101, "Davidson"),
                (510, "Wake Forest"), (141, "Florida"), (155, "Georgetown"),
                (91, "Connecticut"), (176, "Harvard"), (491, "UNLV"),
                (240, "Lower Merion (HS)"), (439, "St. Vincent-St. Mary (HS)"),
            ]
            items = [{"id": i, "name": n} for i, n in fallback]

        # Put helpful top choices first (None, Philippines, High School), then alphabetical
        priority_ids = [DEFAULT_COLLEGE_NONE_ID, DEFAULT_COLLEGE_PH_ID, 180]
        by_id = {x["id"]: x for x in items}
        top = [by_id[i] for i in priority_ids if i in by_id]
        rest = sorted((x for x in items if x["id"] not in priority_ids), key=lambda x: x["name"].lower())
        return top + rest

    def read_player_tendencies(self, pid: int) -> dict[str, int]:
        cur = self._player_base(pid)
        out: dict[str, int] = {}
        for i, (key, _, _) in enumerate(TENDENCY_FIELDS):
            val = self.bb.read_bits(cur + (365 + i) * 8 + 4, 8)
            out[key] = min(99, max(0, val))
        return out

    def read_player_dunks(self, pid: int) -> list[int]:
        """Read the 15 NBA 2K14 Dunk Package slots (8-bit each at +172B+1b)."""
        cur = self._player_base(pid)
        return [self.bb.read_bits(cur + 172 * 8 + 1 + i * 8, 8) for i in range(15)]

    def read_player_sig_skills(self, pid: int) -> list[int]:
        """Read the 5 NBA 2K14 Signature Skill (Badge) slots (6 bits each at verified offsets)."""
        cur = self._player_base(pid)
        return [self.bb.read_bits(cur + off, 6) for off in SIGNATURE_SKILL_OFFSETS]

    def write_player_sig_skills(self, pid: int, skills: list[int]) -> list[int]:
        """Write up to 5 distinct NBA 2K14 Signature Skill IDs (0=None) without touching career-award bits."""
        cur = self._player_base(pid)
        cleaned: list[int] = []
        for s in skills:
            v = int(s)
            if v in SIGNATURE_SKILL_BY_ID and v not in cleaned:
                cleaned.append(v)
            if len(cleaned) == 5:
                break
        while len(cleaned) < 5:
            cleaned.append(0)
        for off, val in zip(SIGNATURE_SKILL_OFFSETS, cleaned):
            self.bb.write_bits(cur + off, 6, val)
        return cleaned

    def read_player_gear(self, pid: int) -> dict[str, int]:
        """Read all verified NBA 2K14 Gear & Accessories bitfields for player pid."""
        cur = self._player_base(pid)
        out: dict[str, int] = {}
        for key, (bit_off, nbits, _) in GEAR_BIT_LAYOUT.items():
            out[key] = self.bb.read_bits(cur + bit_off, nbits)
        return out

    def write_player_gear(self, pid: int, gear: dict[str, Any], *, reset_clean: bool = True) -> dict[str, int]:
        """
        Write verified NBA 2K14 Gear & Accessories bitfields safely clamped to valid ranges.
        When reset_clean=True (default), first wipes +125B..+137B to the verified bare-arm baseline
        (CLEAN_GEAR_BYTES_125_137) so zero leftover sleeve/color bits (e.g. Kobe's +128B+3..5=6, +134B=0x32)
        ever survive when the user selects 'None'.
        """
        cur = self._player_base(pid)
        if reset_clean:
            self.bb.write_bytes(cur + 125 * 8, CLEAN_GEAR_BYTES_125_137)
            self.bb.write_bits(cur + 138 * 8 + 3, 3, 4)  # default headband logo front

        written: dict[str, int] = {}
        for key, (bit_off, nbits, max_val) in GEAR_BIT_LAYOUT.items():
            if key in gear and gear[key] is not None:
                v = max(0, min(max_val, int(gear[key])))
                if key == "socks_length":
                    v = max(1, min(4, v))
                self.bb.write_bits(cur + bit_off, nbits, v)
                written[key] = v
        return written

    def read_player_dna(self, pid: int) -> dict[str, Any]:
        """Read full Player DNA: bio, 42 ratings, 58 tendencies, 15 dunk packages, 5 signature skills, gear, and shot signature."""
        p = self.read_player(pid)
        cur = self._player_base(pid)
        tendencies = self.read_player_tendencies(pid)
        dunks = self.read_player_dunks(pid)
        sig_skills = self.read_player_sig_skills(pid)
        gear = self.read_player_gear(pid)
        shot_sig = [self.bb.read_bits(cur + 188 * 8 + i * 7, 7) for i in range(4)]
        p["tendencies"] = tendencies
        p["dunk_packages"] = dunks
        p["signature_skills"] = sig_skills
        p["gear"] = gear
        p["shot_signature"] = shot_sig
        p["active_dunks_count"] = sum(1 for d in dunks if d > 0)
        return p

    def list_audio_names(self) -> list[dict[str, Any]]:
        """Return deduplicated catalog of all voiced NBA 2K14 announcer AudioIDs (+292B+7b) in this .ROS."""
        by_aid: dict[int, dict[str, Any]] = {}
        for pid in range(NUM_PLAYERS):
            if 966 <= pid <= 1383:
                continue
            cur = self._player_base(pid)
            aud = self.bb.read_bits(cur + 292 * 8 + 7, 16)
            if aud in (0, 65535) or aud in by_aid:
                continue
            ln = self.read_utf16(self.bb.read_bits(cur - 26 * 8, 16))
            fn = self.read_utf16(self.bb.read_bits(cur - 22 * 8, 16))
            if not (fn or ln) or ln.startswith("****") or fn.startswith("****"):
                continue
            by_aid[aud] = {
                "audio_id": aud,
                "first_name": fn,
                "last_name": ln,
                "name": f"{fn} {ln}".strip(),
                "label": f"{ln} — {fn} {ln}".strip() if ln else fn,
            }
        items = sorted(by_aid.values(), key=lambda x: (x["last_name"].lower(), x["first_name"].lower()))
        return [
            {
                "audio_id": 65535,
                "first_name": "",
                "last_name": "None",
                "name": "None / Silent (Jersey # Only)",
                "label": "🔇 None / Silent (Jersey # & Position Only — No 'Kobe')",
            },
            *items,
        ]

    def list_all_players(self) -> list[dict[str, Any]]:
        """Return compact searchable catalog of all non-blank players in the .ROS file."""
        team_map = {t["tid"]: t["label"] for t in self.list_teams()}
        out: list[dict[str, Any]] = []
        for pid in range(NUM_PLAYERS):
            if 1350 <= pid <= 1383:
                continue
            cur = self._player_base(pid)
            ln = self.read_utf16(self.bb.read_bits(cur - 26 * 8, 16))
            fn = self.read_utf16(self.bb.read_bits(cur - 22 * 8, 16))
            if not (fn or ln) or ln.startswith("****") or fn.startswith("****"):
                continue
            is_fa1 = self.bb.read_bits(cur - 8 * 8, 16)
            tid1 = self.bb.read_bits(cur - 5 * 8, 8) if is_fa1 == 266 else -1
            jersey = self.bb.read_bits(cur + 5 * 8 + 4, 8)
            pos1 = self.bb.read_bits(cur + 25 * 8, 3)
            cf_id = self.bb.read_bits(cur + 30 * 8 + 2, 16)
            # Quick OVR proxy from key ratings (off_awareness, def_awareness, speed, shot_mid, shot_3pt, layup, ball_handle)
            key_idxs = (0, 1, 2, 3, 6, 13, 20, 26, 33, 34, 36)
            vals = [min(99, max(25, self.bb.read_bits(cur + (323 + idx) * 8 + 4, 8) // 3 + 25)) for idx in key_idxs]
            ovr_est = int(round(sum(vals) / len(vals)))
            out.append({
                "pid": pid,
                "name": f"{fn} {ln}".strip(),
                "team_id": tid1,
                "team_label": team_map.get(tid1, "Free Agent" if tid1 < 0 else f"Team {tid1}"),
                "pos": POSITIONS[pos1] if pos1 < len(POSITIONS) else "SG",
                "jersey": jersey,
                "cf_id": cf_id,
                "ovr": ovr_est,
                "is_custom": 966 <= pid < 1350,
            })
        return out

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

            art_id = self.bb.read_bits(tcur + 34 * 8, 16)
            c1 = _rgb_to_hex(
                self.bb.read_bits(tcur + 50 * 8, 8),
                self.bb.read_bits(tcur + 51 * 8, 8),
                self.bb.read_bits(tcur + 52 * 8, 8),
            )
            c2 = _rgb_to_hex(
                self.bb.read_bits(tcur + 54 * 8, 8),
                self.bb.read_bits(tcur + 55 * 8, 8),
                self.bb.read_bits(tcur + 56 * 8, 8),
            )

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
                "art_id": art_id,
                "color1": c1,
                "color2": c2,
                "player_count": len(roster_pids),
                "roster_pids": roster_pids,
            })
        return teams

    def read_team_details(self, tid: int) -> dict[str, Any]:
        """Read full Team Studio record: bio, RGB colors, art_id, active roster, and Starting 5."""
        tcur = self._team_base(tid)
        name = self.read_utf16(self.bb.read_bits(tcur, 16))
        abbr = self.read_utf16(self.bb.read_bits(tcur + 4 * 8, 16))
        city = self.read_utf16(self.bb.read_bits(tcur + 8 * 8, 16))
        art_id = self.bb.read_bits(tcur + 34 * 8, 16)
        c1 = _rgb_to_hex(
            self.bb.read_bits(tcur + 50 * 8, 8),
            self.bb.read_bits(tcur + 51 * 8, 8),
            self.bb.read_bits(tcur + 52 * 8, 8),
        )
        c2 = _rgb_to_hex(
            self.bb.read_bits(tcur + 54 * 8, 8),
            self.bb.read_bits(tcur + 55 * 8, 8),
            self.bb.read_bits(tcur + 56 * 8, 8),
        )

        roster_pids: list[int] = []
        for k in range(20):
            hi = self.bb.read_bits(tcur - 82 * 8 + k * 32, 16)
            lo = self.bb.read_bits(tcur - 82 * 8 + k * 32 + 16, 16)
            if hi == 0x0103 and lo < NUM_PLAYERS:
                roster_pids.append(lo)

        starters: list[int] = []
        for i in range(5):
            off_b = tcur + (126 + i * 4) * 8
            if self.bb.read_bits(off_b, 16) == 0x0103:
                starters.append(self.bb.read_bits(off_b + 16, 16))

        roster_players: list[dict[str, Any]] = []
        for pid in roster_pids:
            p = self.read_player(pid)
            roster_players.append({
                "pid": pid,
                "name": f"{p['first_name']} {p['last_name']}".strip(),
                "pos": POSITIONS[p["pos1"]] if p["pos1"] < len(POSITIONS) else "SG",
                "jersey": p["jersey"],
                "cf_id": p["cf_id"],
                "is_starter": pid in starters,
                "starter_slot": starters.index(pid) if pid in starters else -1,
            })

        return {
            "tid": tid,
            "city": city,
            "name": name,
            "abbr": abbr,
            "art_id": art_id,
            "home_jersey_file": f"uh{art_id:03d}.iff",
            "away_jersey_file": f"ua{art_id:03d}.iff",
            "color1": c1,
            "color2": c2,
            "roster": roster_players,
            "starting_5": starters,
        }

    def list_custom_players(self) -> list[dict[str, Any]]:
        """List already-created players in the CAP/blank pool (pid 966..1349; 1350..1383 reserved for team strings)."""
        out = []
        for pid in range(966, 1350):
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

    def _reserved_team_string_offsets(self) -> set[int]:
        """Set of all 16-char Name Bank offsets reserved from pid 1350..1383."""
        offs: set[int] = set()
        for pid in range(1350, 1384):
            cur = self._player_base(pid)
            offs.add(self.bb.read_bits(cur - 26 * 8, 16))
            offs.add(self.bb.read_bits(cur - 22 * 8, 16))
        return offs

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
        pool_offs = self._reserved_team_string_offsets()
        if name.strip():
            clean_nm = name.strip()[:16]
            existing_nm_co = self.bb.read_bits(tcur, 16)
            if self.read_utf16(existing_nm_co) != clean_nm:
                if existing_nm_co in pool_offs:
                    self.write_utf16_in_place(existing_nm_co, clean_nm, max_chars=16)
                else:
                    nm_co = self._allocate_team_string_slot(clean_nm, max_chars=16)
                    self.bb.write_bits(tcur, 16, nm_co)
        if abbr.strip():
            clean_ab = abbr.strip().upper()[:4]
            existing_ab_co = self.bb.read_bits(tcur + 4 * 8, 16)
            if self.read_utf16(existing_ab_co) != clean_ab:
                if existing_ab_co in pool_offs:
                    self.write_utf16_in_place(existing_ab_co, clean_ab, max_chars=4)
                else:
                    ab_co = self._allocate_team_string_slot(clean_ab, max_chars=4)
                    self.bb.write_bits(tcur + 4 * 8, 16, ab_co)
        if city.strip():
            clean_ct = city.strip()[:16]
            existing_ct_co = self.bb.read_bits(tcur + 8 * 8, 16)
            if self.read_utf16(existing_ct_co) != clean_ct:
                if existing_ct_co in pool_offs:
                    self.write_utf16_in_place(existing_ct_co, clean_ct, max_chars=16)
                    self.bb.write_bits(tcur + 12 * 8, 16, existing_ct_co)
                else:
                    ct_co = self._allocate_team_string_slot(clean_ct, max_chars=16)
                    self.bb.write_bits(tcur + 8 * 8, 16, ct_co)
                    self.bb.write_bits(tcur + 12 * 8, 16, ct_co)

    def set_team_colors(self, tid: int, color1_hex: str | None = None, color2_hex: str | None = None) -> None:
        """Update Team Primary (+50B..+52B) and Secondary (+54B..+56B) RGB colors in .ROS."""
        tcur = self._team_base(tid)
        if color1_hex:
            rgb1 = _hex_to_rgb(color1_hex)
            if rgb1:
                self.bb.write_bits(tcur + 50 * 8, 8, rgb1[0])
                self.bb.write_bits(tcur + 51 * 8, 8, rgb1[1])
                self.bb.write_bits(tcur + 52 * 8, 8, rgb1[2])
        if color2_hex:
            rgb2 = _hex_to_rgb(color2_hex)
            if rgb2:
                self.bb.write_bits(tcur + 54 * 8, 8, rgb2[0])
                self.bb.write_bits(tcur + 55 * 8, 8, rgb2[1])
                self.bb.write_bits(tcur + 56 * 8, 8, rgb2[2])

    def set_team_starters(self, tid: int, starter_pids: list[int]) -> None:
        """Write 5 distinct starter PIDs cleanly into all 6 lineup tables of team tid."""
        if len(starter_pids) != 5 or len(set(starter_pids)) != 5:
            return
        tcur = self._team_base(tid)
        for table_off in (126, 166, 186, 206, 226, 246):
            for idx, spid in enumerate(starter_pids):
                off_b = tcur + (table_off + idx * 4) * 8
                if self.bb.read_bits(off_b, 16) == 0x0103:
                    self.bb.write_bits(off_b + 16, 16, int(spid))
        self._sanitize_team_lineups(tid)

    def copy_player_dna(
        self,
        src_pid: int,
        dst_pid: int,
        *,
        copy_ratings: bool = False,
        copy_tendencies: bool = False,
        copy_shooting_anim: bool = False,
        copy_moves_anim: bool = False,
        copy_dunks_anim: bool = False,
        copy_hotzones: bool = False,
        copy_sig_skills: bool = False,
    ) -> None:
        """Selectively copy verified bit-ranges from src_pid onto dst_pid."""
        if src_pid == dst_pid or not (0 <= src_pid < NUM_PLAYERS) or not (0 <= dst_pid < NUM_PLAYERS):
            return
        scur = self._player_base(src_pid)
        dcur = self._player_base(dst_pid)

        if copy_hotzones:
            # Real court hot-zones (+98B..+114B = 17 bytes) & play types (+139B..+141B = 3 bytes).
            # NEVER copy +125B..+138B here — that is the Gear & Accessories block!
            self.bb.copy_bits(scur + 98 * 8, dcur + 98 * 8, 17 * 8)
            self.bb.copy_bits(scur + 139 * 8, dcur + 139 * 8, 3 * 8)
        if copy_shooting_anim:
            # Signature shot forms (+154B..+163B+2b = 74 bits) + Jumpshot/Release/Base/FT (+188B..+191B+4b = 28 bits)
            self.bb.copy_bits(scur + 154 * 8, dcur + 154 * 8, 74)
            self.bb.copy_bits(scur + 188 * 8, dcur + 188 * 8, 28)
        if copy_dunks_anim:
            # 15 Dunk Packages: +172B+1b .. +187B+1b (120 bits)
            self.bb.copy_bits(scur + 172 * 8 + 1, dcur + 172 * 8 + 1, 15 * 8)
        if copy_moves_anim:
            # Signature Dribble / Layup / Post / Iso animations: +192B..+205B (14 bytes), preserving DraftPick (+195B+4b)
            saved_pick = self.bb.read_bits(dcur + 195 * 8 + 4, 6)
            self.bb.copy_bits(scur + 192 * 8, dcur + 192 * 8, 14 * 8)
            self.bb.write_bits(dcur + 195 * 8 + 4, 6, saved_pick)
        if copy_sig_skills:
            # 5 Signature Skills (6-bit each at verified offsets, skipping 14-bit career awards)
            self.write_player_sig_skills(dst_pid, self.read_player_sig_skills(src_pid))
        if copy_ratings:
            # All 42 skill ratings: +323B+4b .. +364B+4b (42 bytes)
            self.bb.copy_bits(scur + 323 * 8 + 4, dcur + 323 * 8 + 4, 42 * 8)
        if copy_tendencies:
            # All 58 tendencies: +365B+4b .. +422B+4b (58 bytes)
            self.bb.copy_bits(scur + 365 * 8 + 4, dcur + 365 * 8 + 4, 58 * 8)

    def _sanitize_team_lineups(self, tid: int) -> bool:
        """
        Ensure team tid has deduplicated roster slots, accurate Team.NumPlayers (+43B),
        and zero duplicate or dangling PIDs in all 6 lineup tables (+126B..+266B).
        Returns True if any inconsistency was repaired.
        """
        tcur = self._team_base(tid)
        repaired = False

        raw_pids: list[int] = []
        roster_pids: list[int] = []
        seen_r: set[int] = set()
        for k in range(20):
            hi = self.bb.read_bits(tcur - 82 * 8 + k * 32, 16)
            lo = self.bb.read_bits(tcur - 82 * 8 + k * 32 + 16, 16)
            if hi == 0x0103 and lo < NUM_PLAYERS:
                raw_pids.append(lo)
                if lo not in seen_r:
                    seen_r.add(lo)
                    roster_pids.append(lo)

        if not roster_pids:
            return False

        if len(roster_pids) != len(raw_pids):
            repaired = True
            for k in range(20):
                if k < len(roster_pids):
                    self.bb.write_bits(tcur - 82 * 8 + k * 32, 16, 0x0103)
                    self.bb.write_bits(tcur - 82 * 8 + k * 32 + 16, 16, roster_pids[k])
                else:
                    self.bb.write_bits(tcur - 82 * 8 + k * 32, 32, 0)

        if self.bb.read_bits(tcur + 43 * 8, 8) != len(roster_pids):
            self.bb.write_bits(tcur + 43 * 8, 8, len(roster_pids))
            repaired = True

        roster_set = set(roster_pids)
        for table_off, table_len in ((126, 10), (166, 5), (186, 5), (206, 5), (226, 5), (246, 5)):
            active_slots: list[tuple[int, int]] = []
            for i in range(table_len):
                off_b = tcur + (table_off + i * 4) * 8
                if self.bb.read_bits(off_b, 16) == 0x0103:
                    active_slots.append((off_b, self.bb.read_bits(off_b + 16, 16)))
            if not active_slots:
                continue

            # Keep first valid occurrence of each player in this lineup table
            used: set[int] = set()
            bad_indices: list[int] = []
            for idx, (_, spid) in enumerate(active_slots):
                if spid in roster_set and spid not in used:
                    used.add(spid)
                elif spid not in roster_set:
                    bad_indices.append(idx)
                elif len(used) < len(roster_pids):
                    # Duplicate slot while another valid roster teammate is unused
                    bad_indices.append(idx)

            if bad_indices:
                unused = [p for p in roster_pids if p not in used]
                for idx in bad_indices:
                    off_b, old_p = active_slots[idx]
                    if old_p not in roster_set:
                        repl = unused.pop(0) if unused else roster_pids[idx % len(roster_pids)]
                        self.bb.write_bits(off_b + 16, 16, repl)
                        used.add(repl)
                        repaired = True
                    elif unused:
                        repl = unused.pop(0)
                        self.bb.write_bits(off_b + 16, 16, repl)
                        used.add(repl)
                        repaired = True

        return repaired

    def repair_integrity(self) -> dict[str, int]:
        """
        Verify & automatically repair critical NBA 2K14 .ROS structural invariants:
        1. Every player record's -32B header (0x0103, pid) — fixes corruption from 4-byte copy overflow
           that caused blank names & game crashes when adding a 2nd custom player.
        2. Every player record's SelfID (+296B+7b == pid).
        3. Every active team's NumPlayers (+43B) and duplicate/dangling lineup slots.
        """
        fixed_headers = 0
        fixed_self_ids = 0
        for pid in range(NUM_PLAYERS):
            cur = self._player_base(pid)
            hi = self.bb.read_bits(cur - 32 * 8, 16)
            lo = self.bb.read_bits(cur - 30 * 8, 16)
            if hi != 0x0103 or lo != pid:
                self.bb.write_bits(cur - 32 * 8, 16, 0x0103)
                self.bb.write_bits(cur - 30 * 8, 16, pid)
                fixed_headers += 1
            sid = self.bb.read_bits(cur + 296 * 8 + 7, 16)
            if sid != pid:
                self.bb.write_bits(cur + 296 * 8 + 7, 16, pid)
                fixed_self_ids += 1

        fixed_teams = 0
        for tid in range(NUM_TEAMS):
            if self._sanitize_team_lineups(tid):
                fixed_teams += 1

        return {
            "fixed_player_headers": fixed_headers,
            "fixed_self_ids": fixed_self_ids,
            "fixed_teams": fixed_teams,
        }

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
                # Keep Team.NumPlayers (+43B) in sync and replace dangling lineup refs without creating duplicates
                self.bb.write_bits(tcur + 43 * 8, 8, len(pids))
                self._sanitize_team_lineups(tid)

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

        # Optionally insert into starting 5 lineup slots matching primary position (0..4) without creating duplicates
        if make_starter:
            start_idx = max(0, min(4, pos1))
            # Exact verified 2K14 lineup tables of (0x0103, pid) 32-bit pairs:
            # +126B (10-man active rotation: starters 0..4, bench 5..9)
            # +166B, +186B, +206B, +226B, +246B (five 5-man situational lineups)
            for table_off, table_len in ((126, 10), (166, 5), (186, 5), (206, 5), (226, 5), (246, 5)):
                target_off = tcur + (table_off + start_idx * 4) * 8
                if self.bb.read_bits(target_off, 16) != 0x0103:
                    continue
                old_starter = self.bb.read_bits(target_off + 16, 16)
                # If pid already exists elsewhere in this lineup table, swap old_starter into that slot
                for j in range(table_len):
                    if j == start_idx:
                        continue
                    j_off = tcur + (table_off + j * 4) * 8
                    if self.bb.read_bits(j_off, 16) == 0x0103 and self.bb.read_bits(j_off + 16, 16) == pid:
                        self.bb.write_bits(j_off + 16, 16, old_starter)
                self.bb.write_bits(target_off + 16, 16, pid)

                # For the 10-man rotation (+126B), keep bumped starter on bench slot 9 if not already in rotation
                if table_off == 126 and old_starter != pid:
                    rot_now = [
                        self.bb.read_bits(tcur + (126 + i * 4) * 8 + 16, 16)
                        for i in range(10)
                        if self.bb.read_bits(tcur + (126 + i * 4) * 8, 16) == 0x0103
                    ]
                    if old_starter not in rot_now:
                        bench_off = tcur + (126 + 9 * 4) * 8
                        if self.bb.read_bits(bench_off, 16) == 0x0103:
                            self.bb.write_bits(bench_off + 16, 16, old_starter)

        self._sanitize_team_lineups(tid)

        # Set player's TeamID1 / IsFA1 and TeamID2 / IsFA2
        pcur = self._player_base(pid)
        self.bb.write_bits(pcur - 8 * 8, 16, 266)
        self.bb.write_bits(pcur - 5 * 8, 8, tid)
        self.bb.write_bits(pcur + 257 * 8 + 1, 16, 266)
        self.bb.write_bits(pcur + 260 * 8 + 1, 8, tid)

        return {"team_id": tid, "roster_size": len(slots), "replaced_pid": replaced_pid}

    def release_player_to_free_agency(self, pid: int) -> None:
        """Remove player from all teams and mark them cleanly as a Free Agent."""
        self.remove_player_from_all_teams(pid)
        pcur = self._player_base(pid)
        self.bb.write_bits(pcur - 8 * 8, 16, 0)
        self.bb.write_bits(pcur - 5 * 8, 8, 0)
        self.bb.write_bits(pcur + 257 * 8 + 1, 16, 0)
        self.bb.write_bits(pcur + 260 * 8 + 1, 8, 0)

    def _allocate_clean_stat_id(self, pid: int) -> int:
        """
        Return a clean, unshared empty 0x011B career-stat record ID from the blank-slot pool
        (0x0525..0x06C7) for custom player pid (966..1349).
        """
        used_by_others: set[int] = set()
        for other in range(NUM_PLAYERS):
            if other == pid:
                continue
            ocur = self._player_base(other)
            if self.bb.read_bits(ocur + 16 * 8, 16) == 0x011B:
                used_by_others.add(self.bb.read_bits(ocur + 18 * 8, 16))

        cur = self._player_base(pid)
        cur_tag = self.bb.read_bits(cur + 16 * 8, 16)
        cur_id = self.bb.read_bits(cur + 18 * 8, 16)
        if cur_tag == 0x011B and BLANK_STAT_ID_MIN <= cur_id <= BLANK_STAT_ID_MAX and cur_id not in used_by_others:
            return cur_id

        preferred = BLANK_STAT_ID_MIN + max(0, pid - 966)
        if BLANK_STAT_ID_MIN <= preferred <= BLANK_STAT_ID_MAX and preferred not in used_by_others:
            return preferred

        for cand in range(BLANK_STAT_ID_MIN, BLANK_STAT_ID_MAX + 1):
            if cand not in used_by_others:
                return cand
        return cur_id

    def reset_player_to_rookie(
        self,
        pid: int,
        *,
        draft_round: int = 0,
        draft_pick: int = 0,
        draft_team_id: int | None = None,
        strip_arm_sleeves: bool = False,
    ) -> dict[str, Any]:
        """
        Convert player pid into a true 0-Years-Pro NBA 2K14 Rookie with ZERO career stats,
        ZERO career awards/rings/MVPs, ZERO injury history, and a clean empty 0x011B stat pointer,
        while preserving their 5 Signature Skills, ratings, tendencies, animations, and bio.
        Optionally cleans Kobe's leftover arm-sleeve bits (+128B+3..5 & +134B) while keeping other gear.
        """
        cur = self._player_base(pid)

        # 1. Restore/assign a clean empty 0x011B Career Stat Record ID (never Kobe's 0x000E!)
        clean_stat_id = self._allocate_clean_stat_id(pid)
        self.bb.write_bits(cur + 16 * 8, 16, 0x011B)
        self.bb.write_bits(cur + 18 * 8, 16, clean_stat_id)

        # 2. Clear injury state (+32B+2b .. +38B+7b = 54 bits) so Kobe's Achilles injury is gone
        self.bb.write_bits(cur + 32 * 8 + 2, 54, 0)

        # 3. Clear ALL 18+ Career Season Stat Row Pointers (+40B..+85B -> 0x3F followed by 45x 0xFF)
        self.bb.write_bits(cur + 40 * 8, 8, 0x3F)
        for b in range(41, 86):
            self.bb.write_bits(cur + b * 8, 8, 0xFF)

        # 4. Rookie experience (+88B = 0x0A: 2013 rookie class / 0 Years Pro; +89B..+94B = 0 seasons & 0 playoff history)
        self.bb.write_bits(cur + 88 * 8, 8, 0x0A)
        for b in range(89, 95):
            self.bb.write_bits(cur + b * 8, 8, 0x00)

        # 5. Clear career team/history/flags (+266B..+268B, +299B)
        self.bb.write_bits(cur + 266 * 8, 24, 0)
        self.bb.write_bits(cur + 299 * 8, 8, 0)

        # 6. Zero ALL career awards (Rings, MVPs, Finals MVPs, All-Star, All-NBA) & career totals (+301B..+318B)
        #    while preserving the player's 5 Signature Skills!
        saved_sigs = self.read_player_sig_skills(pid)
        self.bb.write_bytes(cur + 301 * 8, bytes([0x02, 0x80, 0xA0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]))
        self.bb.write_bytes(cur + 313 * 8, bytes([0x00, 0x00, 0x00, 0x02, 0x00, 0x00]))
        self.write_player_sig_skills(pid, saved_sigs)

        # 7. Write Draft Round (+300B+5b, 2b), Draft Pick (+195B+4b, 6b), and Draft Team (+12B..+15B)
        dr = max(0, min(2, int(draft_round)))
        dp = max(0, min(30, int(draft_pick))) if dr > 0 else 0
        self.bb.write_bits(cur + 300 * 8 + 5, 2, dr)
        self.bb.write_bits(cur + 195 * 8 + 4, 6, dp)
        if dr > 0 and draft_team_id is not None and 0 <= int(draft_team_id) < NUM_TEAMS:
            self.bb.write_bits(cur + 12 * 8, 16, 0x010A)
            self.bb.write_bits(cur + 14 * 8, 16, int(draft_team_id))
        else:
            self.bb.write_bits(cur + 12 * 8, 32, 0)

        # 8. Optionally clean leftover Kobe arm-sleeve bits (+128B+3..5 & +134B) and strip sleeves
        if strip_arm_sleeves:
            existing_gear = self.read_player_gear(pid)
            existing_gear["left_arm_sleeve"] = 0
            existing_gear["right_arm_sleeve"] = 0
            self.write_player_gear(pid, existing_gear, reset_clean=True)

        return {"pid": pid, "stat_id": clean_stat_id, "draft_round": dr, "draft_pick": dp}

    def reset_all_custom_players_to_rookies(
        self,
        *,
        strip_arm_sleeves: bool = True,
        college_id: int | None = None,
    ) -> dict[str, Any]:
        """
        Batch-convert every non-blank custom player (pid 966..1349) into a clean 0-Years-Pro Rookie
        with zero career stats/awards and (optionally) clean bare-arm gear (removing leftover Kobe sleeves).
        """
        updated: list[dict[str, Any]] = []
        for pid in range(966, 1350):
            p = self.read_player(pid)
            if p["is_blank"] or not (p["first_name"] or p["last_name"]):
                continue
            res = self.reset_player_to_rookie(pid, draft_round=0, draft_pick=0, strip_arm_sleeves=strip_arm_sleeves)
            if college_id is not None and 0 <= int(college_id) < NUM_COLLEGES:
                cur = self._player_base(pid)
                self.bb.write_bits(cur + 8 * 8, 16, 0x010B)
                self.bb.write_bits(cur + 10 * 8, 16, int(college_id))
            updated.append({"pid": pid, "name": f"{p['first_name']} {p['last_name']}".strip(), "stat_id": res["stat_id"]})
        return {"count": len(updated), "players": updated}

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
        hand: int = 1,  # 0=Left, 1=Right
        dunk_hand: int | None = None,  # 0=Left, 1=Right, 2=Either (defaults to hand)
        audio_id: int | None = None,  # Announcer voice ID (+292B+7b); 65535=Silent/Jersey # only
        college_id: int | None = None,  # School / College / Country ID (+10B, 16b); 304=None, 349=Philippines
        make_rookie: bool = True,  # True -> 0 Years Pro, zero career stats & awards, clean 0x011B StatID
        draft_round: int = 0,  # 0=Undrafted, 1=1st Round, 2=2nd Round
        draft_pick: int = 0,   # 1..30 within round (0 if Undrafted)
        skin_tone: int,
        body_type: int,
        muscle_tone: int,
        birth_year: int,
        birth_month: int,
        birth_day: int,
        ratings: dict[str, int],
        tendencies: dict[str, int] | None = None,
        dunk_packages: list[int] | None = None,
        signature_skills: list[int] | None = None,
        gear: dict[str, int] | None = None,
        anim_shooting_pid: int | None = None,
        anim_moves_pid: int | None = None,
        anim_dunks_pid: int | None = None,
        copy_hotzones_pid: int | None = None,
        assignment_mode: str,  # 'nba_team' | 'custom_team' | 'free_agent'
        team_id: int | None = None,
        make_starter: bool = True,
        custom_team_city: str = "",
        custom_team_name: str = "",
        custom_team_abbr: str = "",
        custom_team_color1: str = "",
        custom_team_color2: str = "",
        target_pid: int | None = None,
        template_pid: int = 188,  # Victor Oladipo: clean 2013 Rookie (0 career stats, 0 awards, bare arms, healthy)
    ) -> dict[str, Any]:
        """
        Create a new custom player in an unused blank slot (or update an existing custom slot),
        preserving all existing NBA stars & teams cleanly.
        """
        is_new = target_pid is None
        pid = self.find_next_blank_player_slot() if target_pid is None else target_pid

        cur = self._player_base(pid)
        # Preserve this slot's own dedicated 16-char Name Bank offsets, unique ASA_ID, and unique empty 0x011B StatID!
        ln_co = self.bb.read_bits(cur - 26 * 8, 16)
        fn_co = self.bb.read_bits(cur - 22 * 8, 16)
        nk_co = self.bb.read_bits(cur - 18 * 8, 16)
        orig_stat_tag = self.bb.read_bits(cur + 16 * 8, 16)
        orig_stat_id = self.bb.read_bits(cur + 18 * 8, 16)
        orig_asa_id = self.bb.read_bits(cur + 271 * 8 + 1, 16)

        if is_new:
            # Clone clean 2013 NBA Rookie template (Victor Oladipo: 0 career stats, 0 awards, bare arms, healthy).
            # CRITICAL: A player record spans [cur - 32B, cur + 423B+4b) = 3644 bits (P_STRIDE):
            #   - [cur - 32B .. cur - 28B) is THIS player's 32-bit record header (0x0103, pid).
            #   - [cur - 28B .. cur + 423B+4b) is the 3612-bit (P_STRIDE - 32) player body.
            # Never copy full P_STRIDE starting at -28B, or it overflows 4 bytes into pid+1's -32B header!
            src_start = self._player_base(template_pid) - 28 * 8
            dst_start = cur - 28 * 8
            self.bb.copy_bits(src_start, dst_start, P_STRIDE - 32)
            # Restore this slot's own dedicated Name Bank pointers, empty 0x011B StatID, and unique ASA_ID!
            self.bb.write_bits(cur - 26 * 8, 16, ln_co)
            self.bb.write_bits(cur - 22 * 8, 16, fn_co)
            self.bb.write_bits(cur - 18 * 8, 16, nk_co)
            if orig_stat_tag == 0x011B:
                self.bb.write_bits(cur + 16 * 8, 16, 0x011B)
                self.bb.write_bits(cur + 18 * 8, 16, orig_stat_id)
            self.bb.write_bits(cur + 271 * 8 + 1, 16, orig_asa_id)

        # Always guarantee THIS player's -32B Record Header (0x0103, pid) AND SelfID (+296B+7b == pid)
        self.bb.write_bits(cur - 32 * 8, 16, 0x0103)
        self.bb.write_bits(cur - 30 * 8, 16, pid)
        self.bb.write_bits(cur + 296 * 8 + 7, 16, pid)

        # Announcer / Commentary Voice AudioID (+292B+7b): never leave new players stuck on a real NBA player's name
        if audio_id is not None:
            self.bb.write_bits(cur + 292 * 8 + 7, 16, max(0, min(65535, int(audio_id))))
        elif is_new:
            self.bb.write_bits(cur + 292 * 8 + 7, 16, 65535)

        # School / College / Country (+8B = 0x010B tag, +10B = 16-bit CollegeID)
        if college_id is not None:
            cid_val = max(0, min(NUM_COLLEGES - 1, int(college_id)))
            self.bb.write_bits(cur + 8 * 8, 16, 0x010B)
            self.bb.write_bits(cur + 10 * 8, 16, cid_val)
        elif is_new:
            self.bb.write_bits(cur + 8 * 8, 16, 0x010B)
            self.bb.write_bits(cur + 10 * 8, 16, DEFAULT_COLLEGE_NONE_ID)

        # Selective Animation & Hot Zone DNA copying (mix-and-match from any real NBA player!)
        if anim_shooting_pid is not None and anim_shooting_pid >= 0:
            self.copy_player_dna(anim_shooting_pid, pid, copy_shooting_anim=True)
        if anim_moves_pid is not None and anim_moves_pid >= 0:
            self.copy_player_dna(anim_moves_pid, pid, copy_moves_anim=True)
        if anim_dunks_pid is not None and anim_dunks_pid >= 0:
            self.copy_player_dna(anim_dunks_pid, pid, copy_dunks_anim=True)
        if copy_hotzones_pid is not None and copy_hotzones_pid >= 0:
            self.copy_player_dna(copy_hotzones_pid, pid, copy_hotzones=True)

        # Optional direct 15-slot Dunk Package ID overrides
        if dunk_packages is not None:
            for idx in range(min(15, len(dunk_packages))):
                dval = max(0, min(63, int(dunk_packages[idx])))
                self.bb.write_bits(cur + 172 * 8 + 1 + idx * 8, 8, dval)

        # Rookie Mode: zero career stats, season history, career awards, injuries, and set draft info
        # Applied AFTER anim_moves_pid so DraftPick (+195B+4b) is never overwritten,
        # and BEFORE signature_skills so chosen badges are written cleanly!
        if make_rookie:
            self.reset_player_to_rookie(
                pid,
                draft_round=draft_round,
                draft_pick=draft_pick,
                draft_team_id=team_id if (draft_round > 0 and team_id is not None and team_id >= 0) else None,
                strip_arm_sleeves=False,
            )

        # Optional 5 Signature Skills (Badges) overrides
        if signature_skills is not None:
            self.write_player_sig_skills(pid, signature_skills)

        # Gear & Accessories overrides (always resets +125B..+137B to clean bare-arm baseline first!)
        if gear is not None:
            self.write_player_gear(pid, gear, reset_clean=True)
        elif is_new:
            self.write_player_gear(pid, GEAR_PRESETS["clean"], reset_clean=True)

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

        # DOB, Jersey #, Positions, Shooting Hand (+27B+7b: 0=Left, 1=Right), Dunk Hand (+28B: 0=Left, 1=Right, 2=Either)
        self.bb.write_bits(cur + 16, 12, max(1950, min(2015, int(birth_year))))
        self.bb.write_bits(cur + 28, 4, max(1, min(12, int(birth_month))))
        self.bb.write_bits(cur + 32, 5, max(1, min(31, int(birth_day))))
        self.bb.write_bits(cur + 5 * 8 + 4, 8, max(0, min(99, int(jersey))))
        self.bb.write_bits(cur + 25 * 8, 3, max(0, min(4, int(pos1))))
        self.bb.write_bits(cur + 25 * 8 + 3, 3, max(0, min(5, int(pos2))))
        sh = 0 if int(hand) == 0 else 1
        dh = sh if dunk_hand is None else max(0, min(2, int(dunk_hand)))
        self.bb.write_bits(cur + 27 * 8 + 7, 1, sh)
        self.bb.write_bits(cur + 28 * 8, 2, dh)

        # All 42 skill ratings
        for key, idx in RATING_KEY_TO_IDX.items():
            if key in ratings:
                val = max(25, min(99, int(ratings[key])))
                encoded = (val - 25) * 3
                self.bb.write_bits(cur + (323 + idx) * 8 + 4, 8, encoded)

        # All 58 player tendencies (+365B+4b .. +422B+4b)
        if tendencies:
            for key, idx in TENDENCY_KEY_TO_IDX.items():
                if key in tendencies:
                    val = max(0, min(99, int(tendencies[key])))
                    self.bb.write_bits(cur + (365 + idx) * 8 + 4, 8, val)

        # Team assignment
        team_info: dict[str, Any] = {"mode": assignment_mode}
        if assignment_mode == "free_agent" or team_id is None or team_id < 0:
            self.release_player_to_free_agency(pid)
            team_info["label"] = "Free Agents"
        else:
            if assignment_mode == "custom_team":
                if custom_team_name.strip() or custom_team_city.strip() or custom_team_abbr.strip():
                    self.rename_team(team_id, custom_team_city, custom_team_name, custom_team_abbr)
                if custom_team_color1 or custom_team_color2:
                    self.set_team_colors(team_id, custom_team_color1, custom_team_color2)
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

    def update_player_build(
        self,
        pid: int,
        *,
        height_cm: float | None = None,
        weight_lbs: float | None = None,
        body_type: int | None = None,
        muscle_tone: int | None = None,
        skin_tone: int | None = None,
    ) -> dict[str, Any]:
        """Safely update an existing player's physical build fields in .ROS without touching DNA/stats."""
        if not (0 <= pid < NUM_PLAYERS):
            raise ValueError(f"Invalid player ID {pid}.")
        cur = self._player_base(pid)
        if height_cm is not None:
            h_clamped = max(145.0, min(236.0, float(height_cm)))
            self.bb.write_bytes(cur - 16 * 8, struct.pack(">f", h_clamped))
        if weight_lbs is not None:
            w_clamped = max(100.0, min(380.0, float(weight_lbs)))
            self.bb.write_bytes(cur - 12 * 8, struct.pack(">f", w_clamped))
        if body_type is not None:
            self.bb.write_bits(cur + 121 * 8 + 4, 2, max(0, min(3, int(body_type))))
        if muscle_tone is not None:
            self.bb.write_bits(cur + 121 * 8 + 6, 1, max(0, min(1, int(muscle_tone))))
        if skin_tone is not None:
            self.bb.write_bits(cur + 121 * 8 + 7, 3, max(0, min(5, int(skin_tone))))
        return self.read_player(pid)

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

        # Auto-heal any corrupted player headers or duplicate lineups before finalizing CRC32
        repair_stats = self.repair_integrity()
        crc = self.update_crc32()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(bytes(self.buf))
        return {
            "saved_path": str(target),
            "backup_path": backup_path,
            "crc32": f"{crc:#010x}",
            "size": len(self.buf),
            "repaired": repair_stats,
        }
