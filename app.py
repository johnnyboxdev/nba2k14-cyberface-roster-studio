"""
NBA 2K14 Cyberface & Roster Studio — Local PC Web Application Server.

Zero external web-framework dependencies (uses Python standard library ThreadingHTTPServer
+ Pillow). Runs locally on the user's Windows PC so it can read/write their NBA 2K14
game directory and %APPDATA%\\2K Sports\\NBA 2K14\\Saves\\*.ROS files directly.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import socket
import sys
import threading
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from PIL import Image

from core.face_pipeline import (
    HAIR_COLOR_PRESETS,
    SCALP_HAIRSTYLES,
    UV_LANDMARKS,
    extract_face_neck_rgb,
    generate_cyberface_textures,
    match_body_texture,
    recolor_hair_texture,
)
from core.iff_engine import CyberfaceIff
from core.jukebox_engine import JukeboxManager
from core.mesh_engine import (
    export_blender_zip,
    inject_meshes_into_iff,
    inspect_obj_against_iff,
    summarize_iff_models,
)
from core.ros_engine import (
    ARCHETYPE_PRESETS,
    GEAR_OPTIONS,
    GEAR_PRESETS,
    GOGGLES_HEADSHAPES,
    POSITIONS,
    RATING_FIELDS,
    SIGNATURE_SKILL_PRESETS,
    SIGNATURE_SKILLS,
    TENDENCY_FIELDS,
    TENDENCY_PRESETS,
    RosterFile,
)
from core.body_engine import (
    BODY_SCULPT_PRESETS,
    BODY_UV_ZONES,
    NECK_UV_ZONES,
    TATTOO_FLASH_PRESETS,
    GlobalProfileManager,
    _b64_to_img,
    _img_to_b64,
    _parse_hex_rgb,
    apply_sculpt_to_global_iff,
    export_global_body_obj_zip,
    extract_global_body_preview,
    inspect_global_bodies,
    inspect_player_body,
    render_flash_artwork,
    render_player_body_textures,
    save_player_body_to_iff,
)
from core.team_art_engine import (
    JERSEY_TEMPLATES,
    extract_current_team_logo,
    generate_jersey_uv_template_zip,
    patch_all_logo_archives,
    patch_jersey_iff,
    render_jersey_uv_textures,
)

APP_ROOT = Path(__file__).resolve().parent
WEB_DIR = APP_ROOT / "web"
EXPORTS_DIR = APP_ROOT / "exports"
JUKEBOX = JukeboxManager(APP_ROOT)
BODY_PROFILES = GlobalProfileManager(APP_ROOT)

RECOMMENDED_BASES = [
    {"id": "0839", "file": "png0839.iff", "name": "Tony Parker", "note": "Sharp jaw, lean nose, clean shaved dome (Best Derek Ramsay shape)"},
    {"id": "0195", "file": "png0195.iff", "name": "Kobe Bryant", "note": "Symmetrical chiseled bald headshape"},
    {"id": "1443", "file": "png1443.iff", "name": "Glen Davis", "note": "Bald dome, full round cheeks & broad jaw (Best stocky/Boss Atan shape)"},
    {"id": "1386", "file": "png1386.iff", "name": "Chuck Hayes", "note": "Round bald head, full cheeks, compact nose & stocky neck"},
    {"id": "1260", "file": "png1260.iff", "name": "Raymond Felton", "note": "Rounder chubby guard face with short buzz cut"},
    {"id": "1033", "file": "png1033.iff", "name": "Boris Diaw", "note": "Chubby stocky build, fuller cheeks & short hair (Best Mr. Long Bomb build)"},
    {"id": "1169", "file": "png1169.iff", "name": "Jameer Nelson", "note": "Compact round bald guard headshape"},
    {"id": "0198", "file": "png0198.iff", "name": "Derek Fisher", "note": "Clean bald dome with wider athletic jaw"},
    {"id": "0822", "file": "png0822.iff", "name": "Zach Randolph", "note": "Broad rugged bald headshape"},
    {"id": "0934", "file": "png0934.iff", "name": "Carlos Boozer", "note": "Wide muscular bald headshape"},
    {"id": "0013", "file": "png0013.iff", "name": "Ray Allen", "note": "Smooth balanced athletic bald skull"},
    {"id": "0802", "file": "png0802.iff", "name": "Shane Battier", "note": "Lean face, straight nose, clean headshape"},
    {"id": "0816", "file": "png0816.iff", "name": "Richard Jefferson", "note": "Smooth bald dome, angular jawline"},
    {"id": "0567", "file": "png0567.iff", "name": "Corey Maggette", "note": "Chiseled muscular bald headshape"},
]

# Verified retail NBA 2K14 3D Hair + Headshape shortcuts (every ID verified from Roster1.ROS)
HAIRSTYLE_BASES = [
    # Stocky / Chubby + Hair
    {"id": "1033", "name": "Boris Diaw", "category": "stocky", "hair": "Short Buzz + Chubby Stocky", "recommended_scalp": "keep_base", "note": "Chubby cheeks & stocky shooter build"},
    {"id": "1260", "name": "Raymond Felton", "category": "stocky", "hair": "Short Crop + Chubby Guard", "recommended_scalp": "keep_base", "note": "Round chubby guard cheeks & neck"},
    {"id": "1431", "name": "Jared Dudley", "category": "stocky", "hair": "Short Buzz + Soft Round Face", "recommended_scalp": "keep_base", "note": "Soft round face & regular stocky frame"},
    {"id": "2464", "name": "Jared Sullinger", "category": "stocky", "hair": "Short Fade + Heavy Build", "recommended_scalp": "keep_base", "note": "Wide full cheeks & thick stocky build"},
    {"id": "1357", "name": "Kyle Lowry", "category": "stocky", "hair": "Short Buzz + Stocky Guard", "recommended_scalp": "keep_base", "note": "Compact bulldog guard build"},
    # Spiky / Styled Short Hair (Great for Filipino / Asian hair!)
    {"id": "1894", "name": "Jeremy Lin", "category": "spiky", "hair": "Spiky Textured Short Hair", "recommended_scalp": "keep_base", "note": "Clean 3D spiky Asian hair & lean jaw"},
    {"id": "1555", "name": "Goran Dragic", "category": "spiky", "hair": "Thick Spiky Crew Cut", "recommended_scalp": "keep_base", "note": "Full dark short styled 3D hair"},
    {"id": "2135", "name": "Jimmer Fredette", "category": "spiky", "hair": "Short Swept Crew Cut", "recommended_scalp": "keep_base", "note": "Clean short 3D hair & fuller cheeks"},
    {"id": "2177", "name": "Chandler Parsons", "category": "spiky", "hair": "Side-Part / Slicked Top", "recommended_scalp": "keep_base", "note": "Modern barbershop side-part & swept top"},
    {"id": "1809", "name": "Gordon Hayward", "category": "spiky", "hair": "Classic Short Swept Hair", "recommended_scalp": "keep_base", "note": "Clean classic short 3D hair"},
    {"id": "1601", "name": "Ricky Rubio", "category": "spiky", "hair": "Thick Shaggy Mop Top", "recommended_scalp": "keep_base", "note": "Fuller dark messy 3D hair"},
    {"id": "1344", "name": "J.J. Redick", "category": "spiky", "hair": "Neat Short Ivy Cut", "recommended_scalp": "keep_base", "note": "Trim short classic basketball cut"},
    {"id": "1317", "name": "Jose Calderon", "category": "spiky", "hair": "Classic Short Dark Hair", "recommended_scalp": "keep_base", "note": "Natural medium-short dark hair"},
    # Messy / Wavy / Long Flow
    {"id": "0358", "name": "Steve Nash", "category": "long", "hair": "Medium Swept Flow", "recommended_scalp": "keep_base", "note": "Classic messy swept-back 3D flow"},
    {"id": "0349", "name": "Dirk Nowitzki", "category": "long", "hair": "Wavy Medium-Long Flow", "recommended_scalp": "keep_base", "note": "Wavy 3D medium hair"},
    {"id": "1126", "name": "Kyle Korver", "category": "long", "hair": "Thick Swept Fringe", "recommended_scalp": "keep_base", "note": "Full thick 3D swept-forward hair"},
    {"id": "1451", "name": "Luis Scola", "category": "long", "hair": "Long Shoulder-Length Hair", "recommended_scalp": "keep_base", "note": "Full long dark 3D flowing hair"},
    {"id": "2699", "name": "Kelly Olynyk", "category": "long", "hair": "Long Surfer Flow", "recommended_scalp": "keep_base", "note": "Long flowing hair"},
    {"id": "1418", "name": "Joakim Noah", "category": "long", "hair": "Man-Bun / Tied Ponytail", "recommended_scalp": "keep_base", "note": "3D tied-back ponytail / man-bun"},
    # Curly / Mini-Fro / Big Afro
    {"id": "1612", "name": "Stephen Curry", "category": "curly", "hair": "Short Tapered Curly", "recommended_scalp": "keep_base", "note": "Clean short curly fade"},
    {"id": "2137", "name": "Klay Thompson", "category": "curly", "hair": "Short Curly Top", "recommended_scalp": "keep_base", "note": "Classic short curly/wavy top"},
    {"id": "1600", "name": "Blake Griffin", "category": "curly", "hair": "Short Textured Curly", "recommended_scalp": "keep_base", "note": "Short curly crop"},
    {"id": "1179", "name": "Anderson Varejao", "category": "curly", "hair": "Wild Curly Mop", "recommended_scalp": "keep_base", "note": "Big wild 3D curly mop"},
    {"id": "1521", "name": "Robin Lopez", "category": "curly", "hair": "Giant 3D Afro / Sideshow", "recommended_scalp": "keep_base", "note": "Huge iconic 3D curly afro"},
    # High-Top / Faux-Hawk / Dreads / Cornrows
    {"id": "2146", "name": "Iman Shumpert", "category": "unique", "hair": "Tall 90s Flat-Top", "recommended_scalp": "keep_base", "note": "Iconic tall 3D flat-top fade"},
    {"id": "2162", "name": "Norris Cole", "category": "unique", "hair": "High-Top Fade", "recommended_scalp": "keep_base", "note": "Clean high-top fade"},
    {"id": "1608", "name": "Brandon Jennings", "category": "unique", "hair": "Faux-Hawk / Gumby Fade", "recommended_scalp": "keep_base", "note": "Sharp faux-hawk fade"},
    {"id": "2153", "name": "Kenneth Faried", "category": "unique", "hair": "3D Dreadlocks", "recommended_scalp": "keep_base", "note": "Full 3D dreadlocks"},
    {"id": "2143", "name": "Kawhi Leonard", "category": "unique", "hair": "3D Cornrows", "recommended_scalp": "keep_base", "note": "Clean 3D cornrows"},
    {"id": "0984", "name": "Chris Andersen", "category": "unique", "hair": "Spiky Mohawk (Birdman)", "recommended_scalp": "keep_base", "note": "3D spiky mohawk"},
    # Bald / Shaved
    {"id": "0839", "name": "Tony Parker", "category": "bald", "hair": "Clean Bald (Lean Jaw)", "recommended_scalp": "bald", "note": "Clean shaved dome, lean jawline"},
    {"id": "1443", "name": "Glen Davis", "category": "bald", "hair": "Clean Bald (Chubby Round)", "recommended_scalp": "bald", "note": "Full round cheeks & bald dome"},
    {"id": "1386", "name": "Chuck Hayes", "category": "bald", "hair": "Clean Bald (Stocky)", "recommended_scalp": "bald", "note": "Round stocky bald head"},
    {"id": "0013", "name": "Ray Allen", "category": "bald", "hair": "Clean Bald (Balanced)", "recommended_scalp": "bald", "note": "Smooth balanced bald headshape"},
]

STAR_ANIMATION_SHORTCUTS = [
    {"label": "Kobe Bryant", "query": "Kobe Bryant", "group": "star", "note": "Iconic fadeaway, smooth jumper & athletic dunks"},
    {"label": "Michael Jordan", "query": "Michael Jordan", "group": "star", "note": "Classic GOAT jumper, fadeaway & acrobatic dunks"},
    {"label": "Stephen Curry", "query": "Stephen Curry", "group": "star", "note": "Quick-release 3PT jumper & silky handles"},
    {"label": "LeBron James", "query": "LeBron James", "group": "star", "note": "Power tomahawk dunks & explosive drives"},
    {"label": "Kyrie Irving", "query": "Kyrie Irving", "group": "star", "note": "Elite dribble combos & acrobatic layups"},
    {"label": "Derrick Rose", "query": "Derrick Rose", "group": "star", "note": "Explosive speed dribble, cradle dunks & floaters"},
    {"label": "Vince Carter", "query": "Vince Carter", "group": "star", "note": "360 windmills & best dunk packages in 2K14"},
    {"label": "Kevin Durant", "query": "Kevin Durant", "group": "star", "note": "High-release smooth jumper & long-stride drives"},
    {"label": "Ray Allen", "query": "Ray Allen", "group": "star", "note": "Pure textbook catch-and-shoot jumpshot"},
    {"label": "Dirk Nowitzki", "query": "Dirk Nowitzki", "group": "star", "note": "Unblockable one-legged post fadeaway"},
    {"label": "Chris Paul", "query": "Chris Paul", "group": "star", "note": "Crisp PG handles, hesitation & mid-range pull-up"},
    {"label": "Dwight Howard", "query": "Dwight Howard", "group": "star", "note": "Dominant standing & contact big-man dunks"},
    # Unique Role Players & Unorthodox Signature Forms
    {"label": "Joakim Noah", "query": "Joakim Noah", "group": "unique", "note": "Tornado side-spin push jumper & free throw"},
    {"label": "Matt Bonner", "query": "Matt Bonner", "group": "unique", "note": "Red Mamba high-arc shoulder catapult set-shot"},
    {"label": "Shawn Marion", "query": "Shawn Marion", "group": "unique", "note": "The Matrix iconic chest-flick push jumper"},
    {"label": "Chuck Hayes", "query": "Chuck Hayes", "group": "unique", "note": "Famous pump-fake hitch-pause free throw"},
    {"label": "Kevin Martin", "query": "Kevin Martin", "group": "unique", "note": "Wild cross-body side-sling release"},
    {"label": "Michael Kidd-Gilchrist", "query": "Michael Kidd-Gilchrist", "group": "unique", "note": "Notorious twisted-elbow hitch jumpshot"},
    {"label": "Jamal Crawford", "query": "Jamal Crawford", "group": "unique", "note": "Signature shake-and-bake hop crossover & layups"},
    {"label": "Manu Ginobili", "query": "Manu Ginobili", "group": "unique", "note": "Crafty Euro-step layups & lefty drives"},
    {"label": "Rajon Rondo", "query": "Rajon Rondo", "group": "unique", "note": "Behind-the-back fake layup & slick PG moves"},
    {"label": "Lance Stephenson", "query": "Lance Stephenson", "group": "unique", "note": "Streetball iso handles & physical bully drives"},
    {"label": "Bill Cartwright", "query": "Bill Cartwright", "group": "unique", "note": "Classic over-the-head crane shot & free throw"},
    {"label": "Carlos Boozer", "query": "Carlos Boozer", "group": "unique", "note": "Behind-the-head catapult jumper & post moves"},
]


def _default_paths() -> dict[str, str]:
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", r"C:\Users\admin\AppData\Roaming")
        saves_dir = str(Path(appdata) / "2K Sports" / "NBA 2K14" / "Saves")
        ros_candidates = [
            Path(saves_dir) / "Roster1.ROS",
        ]
        if Path(saves_dir).exists():
            ros_files = sorted(Path(saves_dir).glob("*.ROS"), key=lambda p: p.stat().st_mtime, reverse=True)
            if ros_files:
                ros_candidates.insert(0, ros_files[0])
        ros_path = str(ros_candidates[0])
        game_candidates = [
            r"E:\Games\Pirate\NBA 2K14\NBA2K14",
            r"C:\Games\NBA 2K14\NBA2K14",
            r"C:\Program Files (x86)\2K Sports\NBA 2K14",
            r"C:\Program Files (x86)\Steam\steamapps\common\NBA 2K14",
        ]
        game_dir = os.environ.get("NBA2K14_GAME_DIR") or next(
            (g for g in game_candidates if Path(g).exists()),
            game_candidates[0],
        )
        return {"game_dir": game_dir, "saves_dir": saves_dir, "ros_path": ros_path}

    # Non-Windows fallback (for testing/dev)
    return {
        "game_dir": os.environ.get("NBA2K14_GAME_DIR", r"E:\Games\Pirate\NBA 2K14\NBA2K14"),
        "saves_dir": os.environ.get("NBA2K14_SAVES_DIR", r"C:\Users\admin\AppData\Roaming\2K Sports\NBA 2K14\Saves"),
        "ros_path": os.environ.get("NBA2K14_ROS_PATH", r"C:\Users\admin\AppData\Roaming\2K Sports\NBA 2K14\Saves\Roster1.ROS"),
    }


def _img_to_data_url(img: Image.Image, fmt: str = "PNG") -> str:
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    mime = "image/png" if fmt.upper() == "PNG" else "image/jpeg"
    return f"data:{mime};base64,{b64}"


def _data_url_to_img(data_url: str) -> Image.Image:
    if "," in data_url:
        _, b64 = data_url.split(",", 1)
    else:
        b64 = data_url
    raw = base64.b64decode(b64)
    return Image.open(io.BytesIO(raw))


def _find_next_free_cf_id(game_dir: Path, start: int = 9001) -> int:
    cf = start
    if game_dir.exists():
        existing = {p.name.lower() for p in game_dir.glob("png*.iff")}
        while f"png{cf:04d}.iff" in existing and cf < 9999:
            cf += 1
    return cf


def _scan_environment(game_dir_str: str, ros_path_str: str) -> dict[str, Any]:
    game_dir = Path(game_dir_str)
    ros_path = Path(ros_path_str)
    saves_dir = ros_path.parent if ros_path.suffix.lower() == ".ros" else ros_path

    # Discover .ROS files in saves_dir
    ros_files: list[str] = []
    if saves_dir.exists() and saves_dir.is_dir():
        ros_files = [str(p) for p in sorted(saves_dir.glob("*.ROS"), key=lambda p: p.stat().st_mtime, reverse=True)]
        if not ros_path.exists() and ros_files:
            ros_path = Path(ros_files[0])

    # Load roster first so every pngXXXX.iff in game_dir can be labeled with its real player name
    roster_info: dict[str, Any] = {
        "loaded": False,
        "error": None,
        "teams": [],
        "custom_players": [],
        "all_players": [],
        "audio_names": [],
        "colleges": [],
    }
    cf_to_player_name: dict[int, str] = {}
    if ros_path.exists() and ros_path.is_file():
        try:
            rf = RosterFile.from_file(ros_path)
            all_pl = rf.list_all_players()
            for pl in all_pl:
                cid_int = pl.get("cf_id")
                if isinstance(cid_int, int) and 0 <= cid_int < 65535 and cid_int not in cf_to_player_name:
                    cf_to_player_name[cid_int] = pl["name"]
            roster_info = {
                "loaded": True,
                "path": str(ros_path),
                "crc_valid": rf.crc_valid_on_load,
                "teams": rf.list_teams(),
                "custom_players": rf.list_custom_players(),
                "all_players": all_pl,
                "audio_names": rf.list_audio_names(),
                "colleges": rf.list_colleges(),
                "next_blank_pid": rf.find_next_blank_player_slot(),
            }
        except Exception as exc:
            roster_info["error"] = str(exc)
    else:
        roster_info["error"] = f"Roster file not found: {ros_path}"

    # Discover ALL base headshape pngXXXX.iff files in game_dir (no 50-file cap!)
    available_bases: list[dict[str, Any]] = []
    if game_dir.exists():
        for rec in RECOMMENDED_BASES:
            p = game_dir / rec["file"]
            if p.exists():
                available_bases.append({**rec, "path": str(p), "recommended": True})
        seen = {b["file"].lower() for b in available_bases}
        extra = sorted(game_dir.glob("png[0-9][0-9][0-9][0-9].iff"))
        for p in extra:
            if p.name.lower() in seen:
                continue
            cid = p.stem[3:]
            real_name = cf_to_player_name.get(int(cid)) if cid.isdigit() else None
            available_bases.append({
                "id": cid,
                "file": p.name,
                "name": real_name or f"Player CF #{cid}",
                "note": f"3D headshape from {real_name}" if real_name else "Found in your NBA 2K14 folder",
                "path": str(p),
                "recommended": False,
            })

    return {
        "game_dir": str(game_dir),
        "game_dir_exists": game_dir.exists(),
        "ros_path": str(ros_path),
        "ros_files": ros_files,
        "available_bases": available_bases,
        "next_cf_id": _find_next_free_cf_id(game_dir),
        "roster": roster_info,
    }


class StudioHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        # Keep console clean
        pass

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def _serve_file(self, path: Path, content_type: str) -> None:
        if not path.exists():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._serve_file(WEB_DIR / "index.html", "text/html; charset=utf-8")
        elif parsed.path == "/styles.css":
            self._serve_file(WEB_DIR / "styles.css", "text/css; charset=utf-8")
        elif parsed.path == "/app.js":
            self._serve_file(WEB_DIR / "app.js", "application/javascript; charset=utf-8")
        elif parsed.path == "/jersey_studio.js":
            self._serve_file(WEB_DIR / "jersey_studio.js", "application/javascript; charset=utf-8")
        elif parsed.path == "/body_creator.js":
            self._serve_file(WEB_DIR / "body_creator.js", "application/javascript; charset=utf-8")
        elif parsed.path == "/api/config":
            self._send_json({
                "defaults": _default_paths(),
                "positions": POSITIONS,
                "rating_fields": [
                    {"key": k, "label": lbl, "group": grp} for k, lbl, grp in RATING_FIELDS
                ],
                "tendency_fields": [
                    {"key": k, "label": lbl, "group": grp} for k, lbl, grp in TENDENCY_FIELDS
                ],
                "archetypes": ARCHETYPE_PRESETS,
                "tendency_presets": TENDENCY_PRESETS,
                "signature_skills": SIGNATURE_SKILLS,
                "signature_skill_presets": SIGNATURE_SKILL_PRESETS,
                "gear_options": GEAR_OPTIONS,
                "gear_presets": GEAR_PRESETS,
                "goggles_headshapes": GOGGLES_HEADSHAPES,
                "hairstyle_bases": HAIRSTYLE_BASES,
                "scalp_hairstyles": SCALP_HAIRSTYLES,
                "hair_color_presets": HAIR_COLOR_PRESETS,
                "jersey_templates": JERSEY_TEMPLATES,
                "star_animation_shortcuts": STAR_ANIMATION_SHORTCUTS,
                "uv_landmarks": UV_LANDMARKS,
                "recommended_bases": RECOMMENDED_BASES,
                "tattoo_flash_presets": TATTOO_FLASH_PRESETS,
                "body_sculpt_presets": BODY_SCULPT_PRESETS,
                "body_uv_zones": BODY_UV_ZONES,
                "neck_uv_zones": NECK_UV_ZONES,
            })
        elif parsed.path == "/api/body/flash":
            qs = parse_qs(parsed.query)
            flash_id = (qs.get("id") or ["ph_sun"])[0]
            color_hex = (qs.get("color") or ["#141c24"])[0]
            img = render_flash_artwork(flash_id, size=192, ink_rgb=_parse_hex_rgb(color_hex))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            data = buf.getvalue()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            self.wfile.write(data)
        elif parsed.path == "/api/body/global-export-obj":
            qs = parse_qs(parsed.query)
            game_dir = Path((qs.get("game_dir") or [""])[0])
            model_hash = (qs.get("hash") or [""])[0]
            try:
                fname, zbytes = export_global_body_obj_zip(game_dir, model_hash)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=400)
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Content-Length", str(len(zbytes)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(zbytes)
        elif parsed.path == "/api/jersey/uv-template":
            zbytes = generate_jersey_uv_template_zip()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", 'attachment; filename="nba2k14_jersey_uv_templates.zip"')
            self.send_header("Content-Length", str(len(zbytes)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(zbytes)
        elif parsed.path == "/api/jersey/presets":
            pdir = EXPORTS_DIR / "jersey_presets"
            presets: list[dict[str, Any]] = []
            if pdir.exists():
                for fp in sorted(pdir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                    try:
                        obj = json.loads(fp.read_text(encoding="utf-8"))
                        presets.append({
                            "id": fp.stem,
                            "name": str(obj.get("name") or fp.stem),
                            "home": obj.get("home") or {},
                            "away": obj.get("away") or {},
                            "alt": obj.get("alt") or {},
                        })
                    except Exception:
                        continue
            self._send_json({"ok": True, "presets": presets})
        elif parsed.path == "/api/jukebox/preview":
            qs = parse_qs(parsed.query)
            vault_id = qs.get("vault_id", [None])[0]
            slot_raw = qs.get("slot_idx", [None])[0]
            game_dir_raw = qs.get("game_dir", [None])[0]
            slot_idx = int(slot_raw) if (slot_raw is not None and slot_raw.isdigit()) else None
            game_dir = Path(game_dir_raw) if game_dir_raw else None
            try:
                audio_bytes, mime = JUKEBOX.get_preview_audio(game_dir, vault_id=vault_id, slot_idx=slot_idx)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=404)
                return

            total_len = len(audio_bytes)
            range_hdr = self.headers.get("Range")
            if range_hdr and range_hdr.startswith("bytes="):
                spec = range_hdr[6:].split(",")[0].strip()
                start_s, _, end_s = spec.partition("-")
                start = int(start_s) if start_s else 0
                end = int(end_s) if end_s else (total_len - 1)
                start = max(0, min(start, total_len - 1))
                end = max(start, min(end, total_len - 1))
                chunk = audio_bytes[start:end + 1]
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Type", mime)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{total_len}")
                self.send_header("Content-Length", str(len(chunk)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(chunk)
                return

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(total_len))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(audio_bytes)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            body = self._read_json()

            if parsed.path == "/api/scan":
                res = _scan_environment(body.get("game_dir", ""), body.get("ros_path", ""))
                self._send_json(res)
                return

            if parsed.path == "/api/base-preview":
                iff_path = Path(body.get("base_iff_path", ""))
                if not iff_path.exists():
                    self._send_json({"error": f"Base IFF not found: {iff_path}"}, status=404)
                    return
                cf = CyberfaceIff.from_file(iff_path)
                diff = cf.extract_role_image("face_diffuse")
                norm = cf.extract_role_image("face_normal")
                bdy = cf.extract_role_image("body_arms")
                hair = cf.extract_role_image("hair_diffuse")
                self._send_json({
                    "summary": cf.summary(),
                    "models": summarize_iff_models(cf),
                    "has_hair_3d": hair is not None,
                    "hair_texture_count": len(cf.get_hair_textures()),
                    "face_diffuse_rgb": _img_to_data_url(diff.convert("RGB")) if diff else None,
                    "face_normal": _img_to_data_url(norm.convert("RGB")) if norm else None,
                    "body_arms": _img_to_data_url(bdy.convert("RGB")) if bdy else None,
                    "hair_diffuse": _img_to_data_url(hair.convert("RGBA")) if hair else None,
                })
                return

            if parsed.path == "/api/preview-hair":
                iff_path = Path(body.get("base_iff_path", ""))
                if not iff_path.exists():
                    self._send_json({"error": f"Base IFF not found: {iff_path}"}, status=404)
                    return
                cf = CyberfaceIff.from_file(iff_path)
                hair = cf.extract_role_image("hair_diffuse")
                if hair is None:
                    self._send_json({"has_hair_3d": False, "hair_diffuse": None})
                    return
                if bool(body.get("recolor_3d_hair", False)):
                    hair = recolor_hair_texture(
                        hair,
                        str(body.get("hair_color") or "#1a1715"),
                        brightness=float(body.get("hair_3d_brightness", 1.0)),
                    )
                self._send_json({
                    "has_hair_3d": True,
                    "hair_diffuse": _img_to_data_url(hair.convert("RGBA")),
                })
                return

            if parsed.path == "/api/export-3d-pack":
                iff_path = Path(body.get("base_iff_path", ""))
                if not iff_path.exists():
                    self._send_json({"error": f"Base IFF not found: {iff_path}"}, status=404)
                    return
                cf = CyberfaceIff.from_file(iff_path)
                base_label = str(body.get("base_label", iff_path.stem) or iff_path.stem)
                face_params = body.get("face_params", {}) or {}
                custom_face_img = None
                if body.get("use_custom_face_texture") and body.get("front_photo"):
                    front_img = _data_url_to_img(body["front_photo"])
                    side_img = _data_url_to_img(body["side_photo"]) if body.get("side_photo") else None
                    gen = generate_cyberface_textures(
                        front_photo=front_img,
                        side_photo=side_img,
                        base_diffuse=cf.extract_role_image("face_diffuse"),
                        base_normal=cf.extract_role_image("face_normal"),
                        base_body=cf.extract_role_image("body_arms"),
                        base_ao=cf.extract_role_image("face_ao"),
                        params=face_params,
                    )
                    custom_face_img = gen.get("face_diffuse")
                custom_hair_img = None
                if bool(face_params.get("recolor_3d_hair", False)):
                    base_hair = cf.extract_role_image("hair_diffuse")
                    if base_hair is not None:
                        custom_hair_img = recolor_hair_texture(
                            base_hair,
                            str(face_params.get("hair_color") or "#1a1715"),
                            brightness=float(face_params.get("hair_3d_brightness", 1.0)),
                        )
                zip_bytes, meta = export_blender_zip(
                    cf,
                    base_label,
                    custom_face_img=custom_face_img,
                    custom_hair_img=custom_hair_img,
                )
                dl_name = f"{meta['slug']}_blender_3d.zip"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", f'attachment; filename="{dl_name}"')
                self.send_header("Content-Length", str(len(zip_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(zip_bytes)
                return

            if parsed.path == "/api/inspect-3d-obj":
                iff_path = Path(body.get("base_iff_path", ""))
                obj_text = str(body.get("obj_text", "") or "")
                expected_role = body.get("expected_role") or None
                if not iff_path.exists():
                    self._send_json({"error": f"Base IFF not found: {iff_path}"}, status=404)
                    return
                if not obj_text.strip():
                    self._send_json({"error": "Empty .OBJ file uploaded."}, status=400)
                    return
                cf = CyberfaceIff.from_file(iff_path)
                res = inspect_obj_against_iff(cf, obj_text, expected_role=expected_role)
                self._send_json(res)
                return

            if parsed.path == "/api/preview-face":
                front_b64 = body.get("front_photo")
                if not front_b64:
                    self._send_json({"error": "Please upload a Front Face photo first."}, status=400)
                    return
                front_img = _data_url_to_img(front_b64)
                side_img = _data_url_to_img(body["side_photo"]) if body.get("side_photo") else None

                base_diff = base_norm = base_body = base_ao = base_hair = None
                base_iff_path = body.get("base_iff_path", "")
                if base_iff_path and Path(base_iff_path).exists():
                    cf = CyberfaceIff.from_file(base_iff_path)
                    base_diff = cf.extract_role_image("face_diffuse")
                    base_norm = cf.extract_role_image("face_normal")
                    base_body = cf.extract_role_image("body_arms")
                    base_ao = cf.extract_role_image("face_ao")
                    base_hair = cf.extract_role_image("hair_diffuse")

                donor_path = body.get("body_donor_iff_path", "")
                if donor_path and Path(donor_path).exists():
                    donor_cf = CyberfaceIff.from_file(donor_path)
                    donor_body = donor_cf.extract_role_image("body_arms")
                    if donor_body is not None:
                        base_body = donor_body

                face_params = body.get("face_params", {}) or {}
                gen = generate_cyberface_textures(
                    front_photo=front_img,
                    side_photo=side_img,
                    base_diffuse=base_diff,
                    base_normal=base_norm,
                    base_body=base_body,
                    base_ao=base_ao,
                    params=face_params,
                )
                hair_preview = base_hair
                if hair_preview is not None and bool(face_params.get("recolor_3d_hair", False)):
                    hair_preview = recolor_hair_texture(
                        hair_preview,
                        str(face_params.get("hair_color") or "#1a1715"),
                        brightness=float(face_params.get("hair_3d_brightness", 1.0)),
                    )
                self._send_json({
                    "preview_rgb": _img_to_data_url(gen["preview_rgb"]),
                    "face_normal": _img_to_data_url(gen["face_normal"].convert("RGB")),
                    "body_arms": _img_to_data_url(gen["body_arms"].convert("RGB")) if gen["body_arms"] else None,
                    "has_hair_3d": hair_preview is not None,
                    "hair_diffuse": _img_to_data_url(hair_preview.convert("RGBA")) if hair_preview else None,
                    "recommended_skin_tone": gen["recommended_skin_tone"],
                    "skin_rgb": gen["skin_rgb"],
                })
                return

            if parsed.path in ("/api/preview-body-only", "/api/patch-body-only"):
                game_dir = Path(body.get("game_dir", ""))
                cf_id = int(body.get("cf_id", 0) or 0)
                target_iff = game_dir / f"png{cf_id:04d}.iff" if (cf_id >= 1 and game_dir.exists()) else Path(body.get("base_iff_path", ""))
                if not target_iff.exists():
                    self._send_json({"error": f"Cyberface file not found: {target_iff}. Check your CF ID or Base Cyberface."}, status=404)
                    return

                cf = CyberfaceIff.from_file(target_iff)
                face_diff = cf.extract_role_image("face_diffuse")
                base_body = cf.extract_role_image("body_arms")

                donor_path = body.get("body_donor_iff_path", "")
                if donor_path and Path(donor_path).exists():
                    donor_cf = CyberfaceIff.from_file(donor_path)
                    donor_body = donor_cf.extract_role_image("body_arms")
                    if donor_body is not None:
                        base_body = donor_body

                if base_body is None:
                    self._send_json({"error": f"No body_arms texture found in {target_iff.name}."}, status=400)
                    return

                target_rgb = extract_face_neck_rgb(face_diff) if face_diff is not None else (130.0, 92.0, 66.0)
                fp = body.get("face_params", {})
                new_body = match_body_texture(
                    base_body,
                    target_rgb,
                    remove_tattoos=bool(fp.get("remove_tattoos", True)),
                    tattoo_mode=str(fp.get("tattoo_mode") or "auto"),
                    body_brightness=float(fp.get("body_brightness", 1.0)),
                    body_warmth=float(fp.get("body_warmth", 0.0)),
                    body_contrast=float(fp.get("body_contrast", 1.0)),
                    body_saturation=float(fp.get("body_saturation", 1.0)),
                )
                if parsed.path == "/api/patch-body-only":
                    cf.replace_role_image("body_arms", new_body)
                    cf.save(target_iff)

                self._send_json({
                    "ok": True,
                    "iff_name": target_iff.name,
                    "face_diffuse_rgb": _img_to_data_url(face_diff.convert("RGB")) if face_diff else None,
                    "body_arms": _img_to_data_url(new_body.convert("RGB")),
                    "neck_rgb": [round(v, 1) for v in target_rgb],
                })
                return

            if parsed.path == "/api/import":
                game_dir = Path(body.get("game_dir", ""))
                ros_path = Path(body.get("ros_path", ""))
                base_iff_path = Path(body.get("base_iff_path", ""))
                front_b64 = body.get("front_photo")

                if not game_dir.exists():
                    self._send_json({"error": f"NBA 2K14 folder does not exist: {game_dir}"}, status=400)
                    return
                if not ros_path.exists():
                    self._send_json({"error": f"Roster .ROS file does not exist: {ros_path}"}, status=400)
                    return

                cf_id = int(body.get("cf_id", 9001))
                if not (1 <= cf_id <= 9999):
                    self._send_json({"error": "CF ID must be between 1 and 9999."}, status=400)
                    return

                # 1. Generate custom cyberface textures and/or inject custom 3D .OBJ head meshes into a NEW pngXXXX.iff
                out_iff_path = game_dir / f"png{cf_id:04d}.iff"
                mesh_3d_cfg = body.get("mesh_3d") if isinstance(body.get("mesh_3d"), dict) else {}
                hihead_obj = (mesh_3d_cfg.get("hihead_obj") or "").strip() or None
                lowhead_obj = (mesh_3d_cfg.get("lowhead_obj") or "").strip() or None
                has_mesh_3d = bool(hihead_obj or lowhead_obj)
                auto_sync_lowhead = bool(mesh_3d_cfg.get("auto_sync_lowhead", True))
                recompute_normals = bool(mesh_3d_cfg.get("recompute_normals", True))

                player_cfg = body.get("player", {})

                def _opt_pid(val: Any) -> int | None:
                    return int(val) if val not in (None, "", -1, "-1") else None

                target_pid = _opt_pid(player_cfg.get("target_pid"))
                if not front_b64 and not has_mesh_3d and target_pid is None:
                    self._send_json(
                        {"error": "Please upload a Front Face photo or a sculpted 3D .OBJ head model before importing a new player."},
                        status=400,
                    )
                    return

                gen: dict[str, Any] = {"recommended_skin_tone": 4}
                face_params = body.get("face_params", {}) or {}
                recolor_3d_hair = bool(face_params.get("recolor_3d_hair", False))
                mesh_3d_res: dict[str, Any] | None = None
                recolored_hair_count = 0
                wrote_iff = False
                if front_b64 or has_mesh_3d or recolor_3d_hair:
                    if not base_iff_path.exists():
                        self._send_json({"error": f"Base cyberface .iff not found: {base_iff_path}"}, status=400)
                        return
                    try:
                        same_file = out_iff_path.resolve() == base_iff_path.resolve()
                    except Exception:
                        same_file = str(out_iff_path).lower() == str(base_iff_path).lower()
                    if same_file:
                        self._send_json(
                            {
                                "error": (
                                    f"Safety guard: Output CF #{cf_id:04d} ({out_iff_path.name}) is the same file as your Base Headshape! "
                                    "Pick a custom CF ID (like 9001+) so the original NBA player's cyberface is never overwritten."
                                )
                            },
                            status=400,
                        )
                        return

                    cf = CyberfaceIff.from_file(base_iff_path)
                    if front_b64:
                        front_img = _data_url_to_img(front_b64)
                        side_img = _data_url_to_img(body["side_photo"]) if body.get("side_photo") else None
                        base_body_img = cf.extract_role_image("body_arms")
                        donor_path = body.get("body_donor_iff_path", "")
                        if donor_path and Path(donor_path).exists():
                            donor_cf = CyberfaceIff.from_file(donor_path)
                            donor_body = donor_cf.extract_role_image("body_arms")
                            if donor_body is not None:
                                base_body_img = donor_body
                        gen = generate_cyberface_textures(
                            front_photo=front_img,
                            side_photo=side_img,
                            base_diffuse=cf.extract_role_image("face_diffuse"),
                            base_normal=cf.extract_role_image("face_normal"),
                            base_body=base_body_img,
                            base_ao=cf.extract_role_image("face_ao"),
                            params=face_params,
                        )
                        cf.replace_role_image("face_diffuse", gen["face_diffuse"])
                        cf.replace_role_image("face_normal", gen["face_normal"])
                        if gen["body_arms"] is not None:
                            cf.replace_role_image("body_arms", gen["body_arms"])

                    if recolor_3d_hair:
                        h_hex = str(face_params.get("hair_color") or "#1a1715")
                        h_br = float(face_params.get("hair_3d_brightness", 1.0))
                        for ht in cf.get_hair_textures():
                            recolored = recolor_hair_texture(cf.extract_texture(ht), h_hex, brightness=h_br)
                            cf.replace_texture(ht, recolored)
                            recolored_hair_count += 1

                    if has_mesh_3d:
                        mesh_3d_res = inject_meshes_into_iff(
                            cf,
                            hihead_obj=hihead_obj,
                            lowhead_obj=lowhead_obj,
                            auto_sync_lowhead=auto_sync_lowhead,
                            recompute_normals=recompute_normals,
                        )

                    cf.save(out_iff_path)
                    wrote_iff = True

                # 2. Update .ROS roster file (with automatic backup + CRC32 recalculation)
                rf = RosterFile.from_file(ros_path)
                height_ft = int(player_cfg.get("height_ft", 6))
                height_in = int(player_cfg.get("height_in", 2))
                height_cm = (height_ft * 12 + height_in) * 2.54

                dunk_pkgs_raw = player_cfg.get("dunk_packages")
                dunk_pkgs = [int(x) for x in dunk_pkgs_raw] if isinstance(dunk_pkgs_raw, list) and len(dunk_pkgs_raw) > 0 else None
                sig_skills_raw = player_cfg.get("signature_skills")
                sig_skills = [int(x) for x in sig_skills_raw] if isinstance(sig_skills_raw, list) else None
                gear_raw = player_cfg.get("gear")
                gear_dict = gear_raw if isinstance(gear_raw, dict) and len(gear_raw) > 0 else None

                upsert_res = rf.upsert_custom_player(
                    first_name=str(player_cfg.get("first_name", "My")),
                    last_name=str(player_cfg.get("last_name", "Player")),
                    cf_id=cf_id,
                    height_cm=height_cm,
                    weight_lbs=float(player_cfg.get("weight_lbs", 195)),
                    jersey=int(player_cfg.get("jersey", 23)),
                    pos1=int(player_cfg.get("pos1", 1)),
                    pos2=int(player_cfg.get("pos2", 2)),
                    hand=int(player_cfg.get("hand", 1)),
                    dunk_hand=int(player_cfg["dunk_hand"]) if player_cfg.get("dunk_hand") not in (None, "") else None,
                    audio_id=int(player_cfg["audio_id"]) if player_cfg.get("audio_id") not in (None, "") else None,
                    college_id=int(player_cfg["college_id"]) if player_cfg.get("college_id") not in (None, "") else None,
                    make_rookie=bool(player_cfg.get("make_rookie", True)),
                    draft_round=int(player_cfg.get("draft_round", 0) or 0),
                    draft_pick=int(player_cfg.get("draft_pick", 0) or 0),
                    skin_tone=int(player_cfg.get("skin_tone", gen["recommended_skin_tone"])),
                    body_type=int(player_cfg.get("body_type", 2)),
                    muscle_tone=int(player_cfg.get("muscle_tone", 1)),
                    birth_year=int(player_cfg.get("birth_year", 1995)),
                    birth_month=int(player_cfg.get("birth_month", 6)),
                    birth_day=int(player_cfg.get("birth_day", 15)),
                    ratings=player_cfg.get("ratings", ARCHETYPE_PRESETS["all_around_star"]),
                    tendencies=player_cfg.get("tendencies"),
                    dunk_packages=dunk_pkgs,
                    signature_skills=sig_skills,
                    gear=gear_dict,
                    anim_shooting_pid=_opt_pid(player_cfg.get("anim_shooting_pid")),
                    anim_moves_pid=_opt_pid(player_cfg.get("anim_moves_pid")),
                    anim_dunks_pid=_opt_pid(player_cfg.get("anim_dunks_pid")),
                    copy_hotzones_pid=_opt_pid(player_cfg.get("copy_hotzones_pid")),
                    assignment_mode=str(player_cfg.get("assignment_mode", "custom_team")),
                    team_id=int(player_cfg.get("team_id", 34)) if player_cfg.get("team_id") is not None else None,
                    make_starter=bool(player_cfg.get("make_starter", True)),
                    custom_team_city=str(player_cfg.get("custom_team_city", "")),
                    custom_team_name=str(player_cfg.get("custom_team_name", "")),
                    custom_team_abbr=str(player_cfg.get("custom_team_abbr", "")),
                    custom_team_color1=str(player_cfg.get("custom_team_color1", "")),
                    custom_team_color2=str(player_cfg.get("custom_team_color2", "")),
                    target_pid=target_pid,
                )
                save_res = rf.save(ros_path, make_backup=True)

                self._send_json({
                    "ok": True,
                    "iff_path": str(out_iff_path) if wrote_iff else None,
                    "iff_size": out_iff_path.stat().st_size if (wrote_iff and out_iff_path.exists()) else 0,
                    "mesh_3d": mesh_3d_res,
                    "recolored_hair_count": recolored_hair_count,
                    "player": upsert_res,
                    "roster": save_res,
                    "next_steps": [
                        "Launch NBA 2K14 on your PC.",
                        f"Go to Options -> Load / Save -> Load -> Roster -> select '{ros_path.stem}'.",
                        f"Find {upsert_res['name']} on {upsert_res['team'].get('label', 'your selected team')} and play!",
                    ],
                })
                return

            if parsed.path == "/api/player-dna":
                ros_path = Path(body.get("ros_path", ""))
                pid = int(body.get("pid", 173))
                if not ros_path.exists():
                    self._send_json({"error": f"Roster file not found: {ros_path}"}, status=404)
                    return
                rf = RosterFile.from_file(ros_path)
                self._send_json({"ok": True, "dna": rf.read_player_dna(pid)})
                return

            if parsed.path == "/api/reset-custom-rookies":
                ros_path = Path(body.get("ros_path", ""))
                if not ros_path.exists():
                    self._send_json({"error": f"Roster file not found: {ros_path}"}, status=404)
                    return
                strip_sleeves = bool(body.get("strip_arm_sleeves", True))
                college_raw = body.get("college_id")
                cid = int(college_raw) if college_raw not in (None, "") else None
                rf = RosterFile.from_file(ros_path)
                reset_res = rf.reset_all_custom_players_to_rookies(
                    strip_arm_sleeves=strip_sleeves,
                    college_id=cid,
                )
                save_res = rf.save(ros_path, make_backup=True)
                self._send_json({"ok": True, "reset": reset_res, "roster": save_res})
                return

            if parsed.path == "/api/team-details":
                ros_path = Path(body.get("ros_path", ""))
                game_dir = Path(body.get("game_dir", ""))
                tid = int(body.get("tid", 34))
                if not ros_path.exists():
                    self._send_json({"error": f"Roster file not found: {ros_path}"}, status=404)
                    return
                rf = RosterFile.from_file(ros_path)
                details = rf.read_team_details(tid)
                art_id = int(details["art_id"])
                home_p = game_dir / details["home_jersey_file"]
                away_p = game_dir / details["away_jersey_file"]
                alt_name = f"ux{art_id:03d}.iff"
                if not (game_dir / alt_name).exists() and (game_dir / f"uy{art_id:03d}.iff").exists():
                    alt_name = f"uy{art_id:03d}.iff"
                alt_p = game_dir / alt_name
                details["home_jersey_exists"] = home_p.exists()
                details["away_jersey_exists"] = away_p.exists()
                details["alt_jersey_file"] = alt_name
                details["alt_jersey_exists"] = alt_p.exists()
                logo_arcs = [
                    bn for bn in ("logos_large", "logos_medium", "logos_small", "logos_tiny")
                    if (game_dir / f"{bn}.iff").exists() and (game_dir / f"{bn}.cdf").exists()
                ]
                details["detected_logo_archives"] = logo_arcs
                cur_logo = extract_current_team_logo(game_dir, art_id) if logo_arcs else None
                details["current_logo_png"] = _img_to_data_url(cur_logo) if cur_logo is not None else None
                self._send_json({"ok": True, "team": details})
                return

            if parsed.path == "/api/save-team":
                ros_path = Path(body.get("ros_path", ""))
                tid = int(body.get("tid", 34))
                if not ros_path.exists():
                    self._send_json({"error": f"Roster file not found: {ros_path}"}, status=404)
                    return
                rf = RosterFile.from_file(ros_path)
                city = str(body.get("city", "")).strip()
                name = str(body.get("name", "")).strip()
                abbr = str(body.get("abbr", "")).strip()
                if city or name or abbr:
                    rf.rename_team(tid, city, name, abbr)
                color1 = str(body.get("color1", "")).strip()
                color2 = str(body.get("color2", "")).strip()
                if color1 or color2:
                    rf.set_team_colors(tid, color1, color2)

                for add_pid in body.get("add_player_pids", []):
                    p = rf.read_player(int(add_pid))
                    rf.add_player_to_team(int(add_pid), tid, make_starter=False, pos1=p["pos1"])
                for rem_pid in body.get("remove_player_pids", []):
                    rf.release_player_to_free_agency(int(rem_pid))
                starter_pids = body.get("starter_pids")
                if isinstance(starter_pids, list) and len(starter_pids) == 5:
                    rf.set_team_starters(tid, [int(x) for x in starter_pids])

                save_res = rf.save(ros_path, make_backup=True)
                self._send_json({
                    "ok": True,
                    "team": rf.read_team_details(tid),
                    "roster": save_res,
                })
                return

            if parsed.path == "/api/repair-roster":
                ros_path = Path(body.get("ros_path", ""))
                if not ros_path.exists():
                    self._send_json({"error": f"Roster file not found: {ros_path}"}, status=404)
                    return
                rf = RosterFile.from_file(ros_path)
                save_res = rf.save(ros_path, make_backup=True)
                self._send_json({
                    "ok": True,
                    "roster": save_res,
                    "repaired": save_res.get("repaired", {}),
                })
                return

            if parsed.path == "/api/jersey/preview-uv":
                design = body.get("design") or {}
                logo_img = _data_url_to_img(body["logo_png"]) if body.get("logo_png") else None
                patch_imgs: dict[str, Image.Image] = {}
                for k, v in (body.get("patch_images") or {}).items():
                    if v:
                        try:
                            patch_imgs[str(k)] = _data_url_to_img(v)
                        except Exception:
                            pass
                custom_top = _data_url_to_img(body["custom_top_png"]) if body.get("custom_top_png") else None
                custom_shorts = _data_url_to_img(body["custom_shorts_png"]) if body.get("custom_shorts_png") else None
                team_back_label = str(body.get("team_back_label") or "").strip()
                gen = render_jersey_uv_textures(
                    design=design,
                    logo_img=logo_img,
                    team_back_label=team_back_label,
                    patch_images=patch_imgs,
                    custom_top_img=custom_top,
                    custom_shorts_img=custom_shorts,
                )
                # Return opaque RGB versions for crisp browser preview (so NBA 2K14's 164 matte alpha doesn't look faded!)
                top_rgb = gen["jersey_diffuse"].convert("RGB")
                shorts_rgb = gen["shorts_diffuse"].convert("RGB")
                self._send_json({
                    "ok": True,
                    "jersey_diffuse_png": _img_to_data_url(top_rgb),
                    "shorts_diffuse_png": _img_to_data_url(shorts_rgb),
                })
                return

            if parsed.path == "/api/jersey/presets/save":
                pname = str(body.get("name") or "Custom Uniform").strip()[:48]
                slug = re.sub(r"[^A-Za-z0-9_-]+", "_", pname).strip("_").lower() or "custom_uniform"
                pdir = EXPORTS_DIR / "jersey_presets"
                pdir.mkdir(parents=True, exist_ok=True)
                fp = pdir / f"{slug}.json"
                payload = {
                    "name": pname,
                    "home": body.get("home") or {},
                    "away": body.get("away") or {},
                    "alt": body.get("alt") or {},
                }
                fp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
                self._send_json({"ok": True, "id": slug, "name": pname})
                return

            if parsed.path == "/api/jersey/presets/delete":
                pid_slug = re.sub(r"[^A-Za-z0-9_-]+", "", str(body.get("id") or ""))
                fp = EXPORTS_DIR / "jersey_presets" / f"{pid_slug}.json"
                if pid_slug and fp.exists():
                    fp.unlink()
                self._send_json({"ok": True})
                return

            if parsed.path == "/api/import-team-art":
                game_dir = Path(body.get("game_dir", ""))
                ros_path = Path(body.get("ros_path", ""))
                tid = int(body.get("tid", 34))
                if not game_dir.exists():
                    self._send_json({"error": f"NBA 2K14 folder not found: {game_dir}"}, status=400)
                    return

                art_id = body.get("art_id")
                team_back_label = f"{body.get('city', '')} {body.get('name', '')}".strip()
                if art_id is None and ros_path.exists():
                    rf_tmp = RosterFile.from_file(ros_path)
                    td = rf_tmp.read_team_details(tid)
                    art_id = td["art_id"]
                    if not team_back_label:
                        team_back_label = f"{td['city']} {td['name']}".strip()
                art_id = int(art_id if art_id is not None else 70)

                logo_img = _data_url_to_img(body["logo_png"]) if body.get("logo_png") else None
                patch_imgs: dict[str, Image.Image] = {}
                for k, v in (body.get("patch_images") or {}).items():
                    if v:
                        try:
                            patch_imgs[str(k)] = _data_url_to_img(v)
                        except Exception:
                            pass

                def _opt_img(d: dict[str, Any], key: str) -> Image.Image | None:
                    raw = d.get(key)
                    return _data_url_to_img(raw) if raw else None

                patched_home = None
                patched_away = None
                patched_alt = None
                patched_logos: list[dict[str, Any]] = []
                warnings: list[str] = []

                if body.get("patch_home", True):
                    home_p = game_dir / f"uh{art_id:03d}.iff"
                    if home_p.exists():
                        h_des = body.get("home_design", {}) or {}
                        patched_home = patch_jersey_iff(
                            home_p,
                            design=h_des,
                            logo_img=logo_img,
                            team_back_label=team_back_label,
                            make_backup=True,
                            patch_images=patch_imgs,
                            custom_top_img=_opt_img(h_des, "custom_top_png"),
                            custom_shorts_img=_opt_img(h_des, "custom_shorts_png"),
                        )
                    else:
                        warnings.append(f"Home jersey file {home_p.name} not found in game folder.")

                if body.get("patch_away", True):
                    away_p = game_dir / f"ua{art_id:03d}.iff"
                    if away_p.exists():
                        a_des = body.get("away_design", {}) or {}
                        patched_away = patch_jersey_iff(
                            away_p,
                            design=a_des,
                            logo_img=logo_img,
                            team_back_label=team_back_label,
                            make_backup=True,
                            patch_images=patch_imgs,
                            custom_top_img=_opt_img(a_des, "custom_top_png"),
                            custom_shorts_img=_opt_img(a_des, "custom_shorts_png"),
                        )
                    else:
                        warnings.append(f"Away jersey file {away_p.name} not found in game folder.")

                if body.get("patch_alt", False):
                    alt_fname = str(body.get("alt_jersey_file") or f"ux{art_id:03d}.iff")
                    alt_p = game_dir / alt_fname
                    if not alt_p.exists() and (game_dir / f"uy{art_id:03d}.iff").exists():
                        alt_p = game_dir / f"uy{art_id:03d}.iff"
                    if alt_p.exists():
                        x_des = body.get("alt_design", {}) or {}
                        patched_alt = patch_jersey_iff(
                            alt_p,
                            design=x_des,
                            logo_img=logo_img,
                            team_back_label=team_back_label,
                            make_backup=True,
                            patch_images=patch_imgs,
                            custom_top_img=_opt_img(x_des, "custom_top_png"),
                            custom_shorts_img=_opt_img(x_des, "custom_shorts_png"),
                        )
                    else:
                        warnings.append(f"Alternate jersey file {alt_p.name} not found for this team slot.")

                if body.get("patch_logos", True) and logo_img is not None:
                    patched_logos = patch_all_logo_archives(game_dir, art_id, logo_img, make_backup=True)
                    if not patched_logos:
                        warnings.append(f"No logos_*.iff/.cdf archives found with slot logo{art_id:03d}.")

                if not (patched_home or patched_away or patched_alt or patched_logos):
                    self._send_json({
                        "error": "Nothing was patched. " + (" ".join(warnings) or "Check that your jersey/logo files exist in the NBA 2K14 folder."),
                    }, status=400)
                    return

                self._send_json({
                    "ok": True,
                    "art_id": art_id,
                    "home_jersey": patched_home,
                    "away_jersey": patched_away,
                    "alt_jersey": patched_alt,
                    "logos": patched_logos,
                    "warnings": warnings,
                })
                return

            if parsed.path == "/api/save-team-design":
                tid = int(body.get("tid", 34))
                out_dir = EXPORTS_DIR / f"team_{tid:02d}"
                out_dir.mkdir(parents=True, exist_ok=True)
                saved_files: list[str] = []
                for key, fname in (
                    ("logo_png", "team_logo.png"),
                    ("home_jersey_png", "jersey_home_preview.png"),
                    ("away_jersey_png", "jersey_away_preview.png"),
                    ("alt_jersey_png", "jersey_alt_preview.png"),
                ):
                    b64 = body.get(key)
                    if b64:
                        img = _data_url_to_img(b64)
                        fp = out_dir / fname
                        img.save(fp, format="PNG")
                        saved_files.append(str(fp))
                self._send_json({"ok": True, "export_dir": str(out_dir), "files": saved_files})
                return

            # ------------------------------------------------------------------
            # Jukebox / Soundtrack Studio API
            # ------------------------------------------------------------------
            if parsed.path == "/api/jukebox/scan":
                game_dir = Path(body.get("game_dir", ""))
                res = JUKEBOX.scan_jukebox(game_dir)
                self._send_json(res)
                return

            if parsed.path == "/api/jukebox/upload":
                game_dir_str = body.get("game_dir", "")
                game_dir = Path(game_dir_str) if game_dir_str else None
                filename = str(body.get("filename") or "custom_song.mp3")
                title = str(body.get("title") or "")
                artist = str(body.get("artist") or "")
                audio_b64 = body.get("audio_b64") or ""
                if not audio_b64:
                    self._send_json({"error": "No audio data received."}, status=400)
                    return
                if "," in audio_b64:
                    audio_b64 = audio_b64.split(",", 1)[1]
                raw_bytes = base64.b64decode(audio_b64)

                decoded_wav_bytes = None
                wav_b64 = body.get("decoded_wav_b64") or ""
                if wav_b64:
                    if "," in wav_b64:
                        wav_b64 = wav_b64.split(",", 1)[1]
                    decoded_wav_bytes = base64.b64decode(wav_b64)

                duration_sec = body.get("duration_sec")
                entry = JUKEBOX.add_custom_song_to_vault(
                    title=title,
                    artist=artist,
                    filename=filename,
                    raw_bytes=raw_bytes,
                    decoded_wav_bytes=decoded_wav_bytes,
                    duration_sec=float(duration_sec) if duration_sec is not None else None,
                    game_dir=game_dir,
                )

                # Optionally assign straight into a target slot after uploading
                target_slot = body.get("target_slot_idx")
                if target_slot is not None and game_dir is not None:
                    try:
                        res = JUKEBOX.assign_vault_song_to_slot(
                            game_dir,
                            int(target_slot),
                            entry["id"],
                            auto_trim_fade=bool(body.get("auto_trim_fade", True)),
                            fill_mode=str(body.get("fill_mode") or "loop"),
                            secondary_vault_id=body.get("secondary_vault_id"),
                        )
                        res["uploaded_song"] = entry
                        self._send_json(res)
                        return
                    except (ValueError, RuntimeError, PermissionError) as exc:
                        # Still saved safely in Vault — return Vault state + helpful error message
                        state_res = JUKEBOX.scan_jukebox(game_dir) if game_dir.exists() else {}
                        self._send_json({
                            "error": str(exc),
                            "uploaded_song": entry,
                            "jukebox": state_res,
                        }, status=400)
                        return

                state_res = JUKEBOX.scan_jukebox(game_dir) if (game_dir and game_dir.exists()) else {"vault": []}
                state_res["uploaded_song"] = entry
                state_res["patch_note"] = f"Added '{entry['title']}' to your Song Vault!"
                self._send_json(state_res)
                return

            if parsed.path == "/api/jukebox/assign":
                game_dir = Path(body.get("game_dir", ""))
                slot_idx = int(body.get("slot_idx", 0))
                vault_id = str(body.get("vault_id") or "")
                auto_trim = bool(body.get("auto_trim_fade", True))
                fill_mode = str(body.get("fill_mode") or "loop")
                secondary_vault_id = body.get("secondary_vault_id")
                try:
                    res = JUKEBOX.assign_vault_song_to_slot(
                        game_dir,
                        slot_idx,
                        vault_id,
                        auto_trim_fade=auto_trim,
                        fill_mode=fill_mode,
                        secondary_vault_id=secondary_vault_id,
                    )
                except (ValueError, RuntimeError, FileNotFoundError, KeyError, PermissionError) as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                self._send_json(res)
                return

            if parsed.path == "/api/jukebox/hide":
                game_dir = Path(body.get("game_dir", ""))
                slot_idx = int(body.get("slot_idx", 0))
                try:
                    res = JUKEBOX.hide_slot(game_dir, slot_idx)
                except PermissionError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                res["patch_note"] = f"Hidden Slot #{slot_idx + 1} (stashed safely in your Song Vault — NBA 2K14 will skip it)."
                self._send_json(res)
                return

            if parsed.path == "/api/jukebox/rename":
                game_dir = Path(body.get("game_dir", ""))
                vault_id = body.get("vault_id")
                slot_idx = body.get("slot_idx")
                title = str(body.get("title") or "")
                artist = str(body.get("artist") or "")
                res = JUKEBOX.rename_entry(
                    game_dir,
                    title=title,
                    artist=artist,
                    vault_id=str(vault_id) if vault_id else None,
                    slot_idx=int(slot_idx) if slot_idx is not None else None,
                )
                res["patch_note"] = "Updated track title & artist label."
                self._send_json(res)
                return

            if parsed.path == "/api/jukebox/delete-vault":
                game_dir = Path(body.get("game_dir", ""))
                vault_id = str(body.get("vault_id") or "")
                try:
                    res = JUKEBOX.delete_vault_song(game_dir, vault_id)
                except (ValueError, KeyError) as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                res["patch_note"] = "Removed custom song from your Song Vault."
                self._send_json(res)
                return

            if parsed.path == "/api/jukebox/restore-all":
                game_dir = Path(body.get("game_dir", ""))
                try:
                    res = JUKEBOX.restore_full_original(game_dir)
                except FileNotFoundError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                self._send_json(res)
                return

            if parsed.path == "/api/jukebox/install-tool":
                filename = str(body.get("filename") or "")
                b64 = str(body.get("binary_b64") or "")
                if "," in b64:
                    b64 = b64.split(",", 1)[1]
                raw_bin = base64.b64decode(b64)
                try:
                    tools = JUKEBOX.install_tool_binary(filename, raw_bin)
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                game_dir_str = body.get("game_dir", "")
                res = JUKEBOX.scan_jukebox(Path(game_dir_str)) if game_dir_str else {"tools": tools}
                res["patch_note"] = f"Installed {filename} into Studio tools folder!"
                self._send_json(res)
                return

            if parsed.path == "/api/jukebox/download-encoder":
                try:
                    tools = JUKEBOX.download_wmaencoders()
                except RuntimeError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                game_dir_str = body.get("game_dir", "")
                res = JUKEBOX.scan_jukebox(Path(game_dir_str)) if game_dir_str else {"tools": tools}
                res["patch_note"] = "Downloaded & installed WMAEncodeRS.exe (xWMA encoder ready)!"
                self._send_json(res)
                return

            # ------------------------------------------------------------------
            # BODY CREATOR (Existing Players Tattoo/Albedo + .ROS Build + global.iff 3D Body)
            # ------------------------------------------------------------------
            if parsed.path == "/api/body/inspect-player":
                game_dir = Path(body.get("game_dir", ""))
                ros_path = Path(body.get("ros_path", ""))
                pid = int(body.get("pid", -1))
                if not ros_path.is_file():
                    self._send_json({"error": f".ROS file not found: {ros_path}"}, status=400)
                    return
                ros = RosterFile.from_file(ros_path)
                player = ros.read_player(pid)
                cf_id = int(player.get("cf_id", 0))
                is_custom = pid >= 1200 or cf_id >= 9000
                body_info: dict[str, Any] = {"has_iff": False, "iff_file": f"png{cf_id:04d}.iff"}
                if cf_id > 0 and game_dir.is_dir():
                    try:
                        body_info = inspect_player_body(game_dir, cf_id)
                        body_info["has_iff"] = True
                    except Exception as exc:
                        body_info["error"] = str(exc)
                self._send_json({
                    "player": player,
                    "is_custom": is_custom,
                    "body": body_info,
                })
                return

            if parsed.path == "/api/body/render-preview":
                game_dir = Path(body.get("game_dir", ""))
                cf_id = int(body.get("cf_id", 0))
                donor_cf_id = body.get("donor_cf_id")
                custom_body_b64 = str(body.get("custom_body_b64") or "")
                albedo_cfg = body.get("albedo_cfg") or {}
                tattoo_layers = body.get("tattoo_layers") or []

                iff_path = game_dir / f"png{cf_id:04d}.iff"
                if not iff_path.is_file() and not custom_body_b64:
                    self._send_json({"error": f"png{cf_id:04d}.iff not found in {game_dir}"}, status=400)
                    return

                cf = CyberfaceIff.from_file(iff_path) if iff_path.is_file() else None
                base_face = cf.extract_role_image("face_diffuse") if cf is not None else None

                if custom_body_b64:
                    base_body = _b64_to_img(custom_body_b64)
                elif donor_cf_id is not None and str(donor_cf_id).strip() != "":
                    d_path = game_dir / f"png{int(donor_cf_id):04d}.iff"
                    if not d_path.is_file():
                        self._send_json({"error": f"Donor png{int(donor_cf_id):04d}.iff not found."}, status=400)
                        return
                    d_cf = CyberfaceIff.from_file(d_path)
                    base_body = d_cf.extract_role_image("body_arms")
                    if base_body is None:
                        self._send_json({"error": "Donor .iff has no body_arms texture."}, status=400)
                        return
                else:
                    base_body = cf.extract_role_image("body_arms") if cf is not None else None
                    if base_body is None:
                        self._send_json({"error": f"png{cf_id:04d}.iff has no body_arms texture."}, status=400)
                        return

                body_out, face_out = render_player_body_textures(
                    base_body,
                    base_face_img=base_face,
                    albedo_cfg=albedo_cfg,
                    tattoo_layers=tattoo_layers,
                )
                self._send_json({
                    "body_preview": _img_to_b64(body_out),
                    "face_preview": _img_to_b64(face_out) if face_out is not None else (_img_to_b64(base_face) if base_face is not None else None),
                    "has_neck_edits": face_out is not None,
                })
                return

            if parsed.path == "/api/body/save-player":
                game_dir = Path(body.get("game_dir", ""))
                ros_path = Path(body.get("ros_path", ""))
                pid = int(body.get("pid", -1))
                cf_id = int(body.get("cf_id", 0))
                donor_cf_id = body.get("donor_cf_id")
                custom_body_b64 = str(body.get("custom_body_b64") or "")
                albedo_cfg = body.get("albedo_cfg") or {}
                tattoo_layers = body.get("tattoo_layers") or []
                build_cfg = body.get("build_cfg") or {}
                save_albedo = bool(body.get("save_albedo", True))
                save_build = bool(body.get("save_build", True))

                result: dict[str, Any] = {"iff": None, "ros": None}

                if save_albedo:
                    iff_path = game_dir / f"png{cf_id:04d}.iff"
                    if not iff_path.is_file():
                        self._send_json({"error": f"png{cf_id:04d}.iff not found in {game_dir}"}, status=400)
                        return
                    cf = CyberfaceIff.from_file(iff_path)
                    base_face = cf.extract_role_image("face_diffuse")
                    if custom_body_b64:
                        base_body = _b64_to_img(custom_body_b64)
                    elif donor_cf_id is not None and str(donor_cf_id).strip() != "":
                        d_path = game_dir / f"png{int(donor_cf_id):04d}.iff"
                        d_cf = CyberfaceIff.from_file(d_path)
                        base_body = d_cf.extract_role_image("body_arms")
                    else:
                        base_body = cf.extract_role_image("body_arms")
                    if base_body is None:
                        self._send_json({"error": "No body_arms texture found to save."}, status=400)
                        return

                    body_out, face_out = render_player_body_textures(
                        base_body,
                        base_face_img=base_face,
                        albedo_cfg=albedo_cfg,
                        tattoo_layers=tattoo_layers,
                    )
                    result["iff"] = save_player_body_to_iff(
                        game_dir,
                        cf_id,
                        body_out,
                        new_face_img=face_out,
                        make_backup=True,
                    )
                    result["body_preview"] = _img_to_b64(body_out)
                    if face_out is not None:
                        result["face_preview"] = _img_to_b64(face_out)

                if save_build and pid >= 0 and ros_path.is_file():
                    ros = RosterFile.from_file(ros_path)
                    updated_player = ros.update_player_build(
                        pid,
                        height_cm=build_cfg.get("height_cm"),
                        weight_lbs=build_cfg.get("weight_lbs"),
                        body_type=build_cfg.get("body_type"),
                        muscle_tone=build_cfg.get("muscle_tone"),
                        skin_tone=build_cfg.get("skin_tone"),
                    )
                    ros_save = ros.save(ros_path, make_backup=True)
                    result["ros"] = {
                        "player": updated_player,
                        "saved_path": ros_save["saved_path"],
                        "backup_path": ros_save["backup_path"],
                    }

                self._send_json(result)
                return

            if parsed.path == "/api/body/global-inspect":
                game_dir = Path(body.get("game_dir", ""))
                info = inspect_global_bodies(game_dir)
                info["profiles"] = BODY_PROFILES.list_profiles(game_dir) if info.get("exists") else {"profiles": []}
                self._send_json(info)
                return

            if parsed.path == "/api/body/global-preview-3d":
                game_dir = Path(body.get("game_dir", ""))
                model_hash = str(body.get("hash") or "")
                sliders = body.get("sliders") or None
                try:
                    mesh = extract_global_body_preview(game_dir, model_hash, sliders=sliders)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                self._send_json(mesh)
                return

            if parsed.path == "/api/body/global-apply-sculpt":
                game_dir = Path(body.get("game_dir", ""))
                model_hash = str(body.get("hash") or "")
                sliders = body.get("sliders") or None
                obj_text = body.get("obj_text") or None
                apply_all = bool(body.get("apply_to_all_slots", False))
                try:
                    res = apply_sculpt_to_global_iff(
                        APP_ROOT,
                        game_dir,
                        model_hash,
                        sliders=sliders,
                        obj_text=obj_text,
                        apply_to_all_slots=apply_all,
                    )
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                self._send_json(res)
                return

            if parsed.path == "/api/body/global-profile-save":
                game_dir = Path(body.get("game_dir", ""))
                name = str(body.get("name") or "Custom Body Profile")
                note = str(body.get("note") or "")
                try:
                    profiles = BODY_PROFILES.save_current_as_profile(game_dir, name, note)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                self._send_json({"profiles": profiles})
                return

            if parsed.path == "/api/body/global-profile-activate":
                game_dir = Path(body.get("game_dir", ""))
                profile_id = str(body.get("profile_id") or "")
                try:
                    res = BODY_PROFILES.activate_profile(game_dir, profile_id)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                self._send_json(res)
                return

            if parsed.path == "/api/body/global-profile-delete":
                game_dir = Path(body.get("game_dir", ""))
                profile_id = str(body.get("profile_id") or "")
                try:
                    profiles = BODY_PROFILES.delete_profile(game_dir, profile_id)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                self._send_json({"profiles": profiles})
                return

            self.send_error(HTTPStatus.NOT_FOUND)
        except Exception as exc:
            traceback.print_exc()
            self._send_json({"error": str(exc)}, status=500)


def _pick_port(preferred: int = 8714) -> int:
    for port in (preferred, preferred + 1, preferred + 2, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    return 8714


def main() -> None:
    no_browser = "--no-browser" in sys.argv
    port = _pick_port(int(os.environ.get("STUDIO_PORT", "8714")))
    url = f"http://127.0.0.1:{port}"
    server = ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)
    print("=" * 60)
    print("  NBA 2K14 Cyberface & Roster Studio")
    print(f"  Running locally at: {url}")
    print("  Keep this window open while using the app. Press Ctrl+C to quit.")
    print("=" * 60)
    if not no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down NBA 2K14 Studio...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
