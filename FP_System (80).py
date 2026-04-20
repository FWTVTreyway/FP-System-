import os
import re
import json
import sqlite3
import asyncio
import unicodedata
import time  # added for in-memory dedupe timing
from math import hypot
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, Tuple, List, Set

from discord import app_commands

def _member_in_faction(member, faction_arg) -> bool:
    import discord
    if isinstance(faction_arg, discord.Role):
        roles = getattr(member, "roles", []) or []
        if faction_arg in roles:
            return True
        perms = getattr(member, "guild_permissions", None)
        return bool(perms and (perms.administrator or perms.manage_guild))
    target = (str(faction_arg or "")).strip().lower()
    if not target:
        return False
    for r in getattr(member, "roles", []) or []:
        if getattr(r, "name", "").strip().lower() == target:
            return True
    perms = getattr(member, "guild_permissions", None)
    return bool(perms and (perms.administrator or perms.manage_guild))

SERVER_CHOICES = [
    ("xbox_cherno", "Xbox Cherno"),
    ("xbox_livonia", "Xbox Livonia"),
    ("xbox_frostline", "Xbox Frostline"),
    ("ps_cherno", "PlayStation Cherno"),
    ("ps_livonia", "PlayStation Livonia"),
]

SERVER_NAME_BY_KEY = dict(SERVER_CHOICES)
SERVER_KEY_BY_NAME = {v.lower(): k for k, v in SERVER_CHOICES}

def _canon_server_key_or_none(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    s = s.strip()
    if s in SERVER_NAME_BY_KEY:
        return s
    return SERVER_KEY_BY_NAME.get(s.lower())

async def server_autocomplete(interaction, current: str):
    q = (current or "").lower()
    items = SERVER_CHOICES
    if q:
        items = [it for it in SERVER_CHOICES if q in it[1].lower() or q in it[0].lower()]
    return [app_commands.Choice(name=disp, value=key) for key, disp in items[:25]]

def _member_in_faction(member, faction_name: str) -> bool:
    target = (faction_name or "").strip().lower()
    if not target:
        return False
    try:
        roles = getattr(member, "roles", []) or []
        for r in roles:
            if getattr(r, "name", "").strip().lower() == target:
                return True
    except Exception:
        pass
    try:
        perms = getattr(member, "guild_permissions", None)
        if perms and (getattr(perms, "manage_guild", False) or getattr(perms, "administrator", False)):
            return True
    except Exception:
        pass
    return False

import discord
from discord import app_commands
from discord.ext import commands

try:
    from cogs.Channel_IDs import get_channel_id  # type: ignore
except Exception:
    def get_channel_id(_: str) -> Optional[int]:
        return None

try:
    from zoneinfo import ZoneInfo
    TZ_CENTRAL = ZoneInfo("America/Chicago")
except Exception:
    TZ_CENTRAL = timezone(timedelta(hours=-6))

DATA_DIR = "data"
ZONES_DIR = os.path.join(DATA_DIR, "zones")
DB_PATH = os.path.join(DATA_DIR, "fp.db")

# Season stats minimum start (requested)
SEASON_MIN_START_ISO = "2026-04-08T00:00:00Z"
FACTIONS_JSON = os.path.join(DATA_DIR, "Factions.json")
KILLFEED_JSON = os.path.join(DATA_DIR, "killfeed_events.json")
KILLFEED_CURSORS_JSON = os.path.join(DATA_DIR, "killfeed_cursors.json")
LINKED_PLAYERS_JSON = os.path.join(DATA_DIR, "linked_players.json")
# Legacy link map used by older commands: guild_id -> discord_id -> server_key -> [{account, platform, linked_at, ...}]
LEGACY_LINKS_JSON = os.path.join(DATA_DIR, "links.json")

# Safety: when we modify linked_players.json, always keep a rolling backup.
LINKED_PLAYERS_BACKUP_JSON = os.path.join(DATA_DIR, "linked_players.backup.json")

WEEKLY_RIVALS_FIRST_WEEK_RESET_KEY = "2026-04-06"
WEEKLY_RIVALS_FIRST_WEEK_PAIRS: Dict[str, List[Tuple[str, str]]] = {
    "ps_livonia": [
        ("Hit Squad", "EveryBodyKilla"),
        ("The Claimers", "Cherno Reapers"),
        ("Ghillie Goblins", "Arcadia"),
    ],
    "ps_cherno": [
        ("The Claimers", "Arcadia"),
        ("Seal Team 6", "The Last Republic Of Chernarus"),
    ],
    "xbox_livonia": [
        ("Sadistic Syndicate", "THE HEATHENS OF NATO"),
        ("BAC Nord", "Cowboys From Hell"),
        ("Polis", "Them Drunk 904 Boys"),
    ],
    "xbox_cherno": [
        ("The Outlaws", "P.R.C"),
        ("Sadistic Syndicate", "THE HEATHENS OF NATO"),
        ("Skink Pack", "The Rangers"),
        ("The Shadows Warriors", "Thy Grass Lords"),
    ],
}

PLAT_PLAYSTATION = "PlayStation"
PLAT_XBOX = "Xbox"

DEFAULT_CONFIG = {
    "base_kill": 10,
    "enable_headshot_bonus": False,
    "headshot_bonus": 0,
    "enable_distance_bonus": False,
    "distance_min_m": 0.0,
    "distance_per_meter": 0.0,
    "distance_max_bonus": 0,
    "round_mode": "floor"
}

COMMON_COLORS = {
    "red": 0xED4245,
    "orange": 0xFAA61A,
    "yellow": 0xFEE75C,
    "green": 0x57F287,
    "blue": 0x5865F2,
    "purple": 0xEB459E,
    "teal": 0x1ABC9C,
    "gold": 0xFFC107,
    "grey": 0x99AAB5,
    "gray": 0x99AAB5,
    "black": 0x000000,
    "white": 0xFFFFFF,
}

ADMIN_ROLE_ID = 970914492433174528

MENTION_RE = re.compile(r"<@!?(\d+)>")
LEADING_UNICODE_EMOJI_RE = re.compile(r"^[\U0001F300-\U0001FAFF\U0001F600-\U0001F64F\U0001F680-\U0001F6FF\U00002700-\U000027BF\U00002600-\U000026FF\U0001F1E6-\U0001F1FF]")

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def now_central_str() -> str:
    return datetime.now(TZ_CENTRAL).strftime("%B %d, 2025 • %I:%M %p %Z")

def ensure_dirs():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(ZONES_DIR, exist_ok=True)
    if not os.path.exists(FACTIONS_JSON):
        with open(FACTIONS_JSON, "w", encoding="utf-8") as f:
            json.dump({"factions": []}, f, indent=2)
    if not os.path.exists(KILLFEED_JSON):
        with open(KILLFEED_JSON, "w", encoding="utf-8") as f:
            json.dump([], f, indent=2)

def load_factions() -> Dict[str, Any]:
    ensure_dirs()
    with open(FACTIONS_JSON, "r", encoding="utf-8") as f:
        return json.load(f)

def save_factions(data: Dict[str, Any]) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(FACTIONS_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

def normalize_hex_color(s: Optional[str]) -> Optional[int]:
    if not s:
        return None
    s = s.strip().lower()
    if s in COMMON_COLORS:
        return COMMON_COLORS[s]
    if s.startswith("0x"):
        s = s[2:]
    if s.startswith("#"):
        s = s[1:]
    if len(s) in (3, 6):
        try:
            return int(s, 16)
        except Exception:
            return None
    return None

def normalize_name(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("\u200b", "").replace("\u200d", "").replace("\ufe0f", "")
    s = re.sub(r"<a?:\w+:\d+>", "", s)
    s = s.replace("\\-", "-")
    s = s.replace("\\_", "_")
    s = s.replace("\\ ", " ")
    s = s.replace("\\\\", "\\")
    s = s.replace("\\", "")
    s = re.sub(r"\s+", " ", s).strip()
    return s[:64]

def _canon_db_key(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("\u200b", "").replace("\u200d", "").replace("\ufe0f", "")
    return s.strip().lower()

def _compact_name_key(s: str) -> str:
    x = normalize_name(s).lower().replace("_", " ")
    x = re.sub(r"[^a-z0-9 ]+", " ", x)
    x = re.sub(r"\s+", " ", x).strip()
    return x

def _squash_name_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", _compact_name_key(s))

def _undecorated_variants(s: str) -> List[str]:
    raw = normalize_name(s)
    if not raw:
        return []

    pending = {raw, raw.replace("_", " ")}
    variants: Set[str] = set()
    seen: Set[str] = set()

    while pending:
        cur = normalize_name(pending.pop())
        if not cur:
            continue
        key = cur.lower()
        if key in seen:
            continue
        seen.add(key)
        variants.add(cur)

        m = re.match(r"^\s*[xX][\s_]+(.+?)[\s_]+[xX]\s*$", cur)
        if m:
            pending.add(m.group(1))
        m2 = re.match(r"^\s*[-_~`'\".\s]+(.+?)\s*[-_~`'\".\s]+\s*$", cur)
        if m2:
            pending.add(m2.group(1))

    ordered: List[str] = []
    used: Set[str] = set()
    for v in variants:
        vv = normalize_name(v)
        if not vv:
            continue
        lk = vv.lower()
        if lk in used:
            continue
        used.add(lk)
        ordered.append(vv)
    return ordered

def _canon_server_key(s: str) -> str:
    return re.sub(r"[\s_-]+", "", _canon_db_key(s))

def _canon_family_key(s: str) -> Optional[str]:
    x = (s or "").lower()
    plat = "ps" if ("ps" in x or "playstation" in x) else ("xbox" if "xbox" in x else None)
    world = None
    if "chern" in x or "chernarus" in x:
        world = "cherno"
    elif "livon" in x or "livonia" in x:
        world = "livonia"
    elif "frost" in x or "frostline" in x:
        world = "frostline"
    if plat and world:
        return f"{plat}_{world}"
    return None

def _canon_key_strict_or_family(s: str) -> Optional[str]:
    s = (s or "").strip()
    if "_" in s and s.split("_", 1)[0] in ("ps", "xbox"):
        return s.lower()
    return _canon_family_key(s)

def derive_platform(server_name: str) -> str:
    s = (server_name or "").lower()
    if "playstation" in s or "ps" in s:
        return PLAT_PLAYSTATION
    if "xbox" in s:
        return PLAT_XBOX
    return "Unknown"

def get_faction_entry(data: Dict[str, Any], name: str, server_key: str) -> Optional[Dict[str, Any]]:
    n = _canon_db_key(name)
    sk = _canon_server_key(server_key)
    for f in data.get("factions", []):
        if _canon_db_key(f.get("name", "")) == n and _canon_server_key(f.get("server", "")) == sk:
            return f
    return None

def factions_led_by(data: Dict[str, Any], user_id: int) -> List[Dict[str, Any]]:
    return [f for f in data.get("factions", []) if int(f.get("leader_id", 0)) == int(user_id)]

def factions_for_member(data: Dict[str, Any], user_id: int) -> List[Dict[str, Any]]:
    out = []
    for f in data.get("factions", []):
        if int(f.get("leader_id", 0)) == int(user_id):
            out.append(f)
            continue
        for m in f.get("members", []) or []:
            if int(m.get("id", 0)) == int(user_id):
                out.append(f)
                break
    return out

def faction_has_double_fp(fx: Optional[Dict[str, Any]]) -> bool:
    """Return True if this faction has permanent double FP enabled in Factions.json."""
    try:
        return bool(fx and fx.get("double_fp"))
    except Exception:
        return False

def user_is_admin(member: discord.Member) -> bool:
    try:
        if any(r.id == ADMIN_ROLE_ID for r in (member.roles or [])):
            return True
    except Exception:
        pass
    return bool(member.guild_permissions.manage_guild or member.guild_permissions.administrator)

def requires_admin_role():
    @app_commands.check
    def predicate(interaction: discord.Interaction) -> bool:
        m = interaction.user
        return isinstance(m, discord.Member) and any(r.id == ADMIN_ROLE_ID for r in (m.roles or []))
    return predicate

def add_members_to_faction_json(faction: Dict[str, Any], members: List[discord.Member]) -> None:
    existing_ids = {int(m.get("id", 0)) for m in faction.get("members", [])}
    for m in members:
        if m.id not in existing_ids:
            faction.setdefault("members", []).append({"id": m.id, "name": m.display_name})

def remove_members_from_faction_json(faction: Dict[str, Any], member_ids: List[int]) -> None:
    ids = set(int(x) for x in member_ids)
    faction["members"] = [m for m in faction.get("members", []) if int(m.get("id", 0)) not in ids]

def _safe_iso(s: Optional[str]) -> str:
    try:
        if not s:
            return now_iso()
        x = str(s).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(x)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return now_iso()

def _sql_norm_server(expr: str) -> str:
    return f"lower(replace(replace(replace(trim({expr}),'_',''),'-',''),' ',''))"


def _count_linked_players(data: Dict[str, Any]) -> int:
    try:
        total = 0
        for g in (data.get("guilds", {}) or {}).values():
            total += len(g.get("players", []) or [])
        return total
    except Exception:
        return 0


def _atomic_write_json(path: str, obj: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _backup_file(src: str, dst: str) -> None:
    try:
        if os.path.exists(src):
            with open(src, "r", encoding="utf-8") as f:
                data = json.load(f)
            _atomic_write_json(dst, data)
    except Exception:
        pass


def _server_name_from_key(sk: str) -> str:
    x = (sk or "").lower()
    if x == "xbox_cherno":
        return "Xbox Cherno"
    if x == "xbox_livonia":
        return "Xbox Livonia"
    if x == "xbox_frostline":
        return "Xbox Frostline"
    if x == "ps_cherno":
        return "PlayStation Cherno"
    if x == "ps_livonia":
        return "PlayStation Livonia"
    if x == "ps_frostline":
        return "PlayStation Frostline"
    return sk


def _merge_legacy_links_into_linked_players(lp: Dict[str, Any], legacy: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    """Merge legacy links.json into linked_players.json schema. Returns (merged, new_links_added)."""

    def ensure_player(players: List[Dict[str, Any]], did: int) -> Dict[str, Any]:
        for p in players:
            try:
                if int(p.get("discord_id", 0)) == int(did):
                    return p
            except Exception:
                continue
        p = {"discord_id": int(did), "discord_name": f"Unknown-{did}", "links": []}
        players.append(p)
        return p

    new_added = 0
    lp = lp or {}
    lp.setdefault("guilds", {})
    for gid, users in (legacy or {}).items():
        if not isinstance(users, dict):
            continue
        g = lp["guilds"].setdefault(str(gid), {"players": []})
        players = g.setdefault("players", [])
        if not isinstance(players, list):
            players = []
            g["players"] = players

        for did_str, per_server in users.items():
            try:
                did = int(did_str)
            except Exception:
                continue
            if not isinstance(per_server, dict):
                continue

            p = ensure_player(players, did)
            p.setdefault("links", [])
            if not isinstance(p["links"], list):
                p["links"] = []

            for server_key, arr in per_server.items():
                if not isinstance(arr, list):
                    continue
                for item in arr:
                    if not isinstance(item, dict):
                        continue
                    acct = item.get("account")
                    if not acct:
                        continue
                    sk = str(server_key)
                    gt = str(acct)
                    # Deduplicate by (server_key, gamertag)
                    exists = False
                    for lk in p["links"]:
                        try:
                            if _canon_server_key(lk.get("server_key", "")) == _canon_server_key(sk) and _normalize_gamertag(lk.get("gamertag", "")) == _normalize_gamertag(gt):
                                exists = True
                                break
                        except Exception:
                            continue
                    if exists:
                        continue
                    p["links"].append({
                        "server_key": sk,
                        "server_name": _server_name_from_key(sk),
                        "gamertag": gt,
                        "platform": item.get("platform") or ("xbox" if "xbox" in sk else "playstation" if "ps" in sk else "unknown"),
                        "linked_at": item.get("linked_at") or now_iso(),
                    })
                    new_added += 1

    # Update timestamp if present
    try:
        lp["updated_at"] = now_iso()
    except Exception:
        pass
    return lp, new_added

def load_linked_players() -> Dict[str, Any]:
    """Load linked players.

    Fixes two real-world failure modes:
    1) linked_players.json being accidentally overwritten with a near-empty payload.
    2) servers still writing links into legacy links.json (guild->discord->server_key).

    This loader merges legacy links into the new schema and keeps a rolling backup.
    """
    lp: Dict[str, Any] = {"guilds": {}}
    try:
        if os.path.exists(LINKED_PLAYERS_JSON):
            with open(LINKED_PLAYERS_JSON, "r", encoding="utf-8") as f:
                lp = json.load(f) or {"guilds": {}}
    except Exception:
        lp = {"guilds": {}}

    # If the file looks suspiciously wiped but we have a backup, restore from backup.
    try:
        curr_n = _count_linked_players(lp)
        if curr_n <= 2 and os.path.exists(LINKED_PLAYERS_BACKUP_JSON):
            with open(LINKED_PLAYERS_BACKUP_JSON, "r", encoding="utf-8") as f:
                bak = json.load(f) or {}
            if _count_linked_players(bak) > curr_n:
                lp = bak
                # write restored version back to primary
                _atomic_write_json(LINKED_PLAYERS_JSON, lp)
    except Exception:
        pass

    # Merge legacy links.json into linked_players.json so FP + PlayerCards keep working.
    try:
        if os.path.exists(LEGACY_LINKS_JSON):
            with open(LEGACY_LINKS_JSON, "r", encoding="utf-8") as f:
                legacy = json.load(f) or {}
            merged, added = _merge_legacy_links_into_linked_players(lp, legacy)
            if added > 0:
                # Always backup before we write.
                _backup_file(LINKED_PLAYERS_JSON, LINKED_PLAYERS_BACKUP_JSON)
                _atomic_write_json(LINKED_PLAYERS_JSON, merged)
            lp = merged
    except Exception:
        pass

    # Keep a rolling backup if we have a healthy-sized map.
    try:
        if _count_linked_players(lp) >= 25:
            _atomic_write_json(LINKED_PLAYERS_BACKUP_JSON, lp)
    except Exception:
        pass

    return lp or {"guilds": {}}

def _normalize_gamertag(s: str) -> str:
    x = _compact_name_key(s)
    m = re.match(r"^\s*x\s+(.+?)\s+x\s*$", x, flags=re.IGNORECASE)
    if m:
        x = _compact_name_key(m.group(1))
    return re.sub(r"[^a-z0-9]+", "", x)

def _find_linked_discord_id_for_name(server_key: str, killfeed_name: str, guild_id: Optional[int] = None) -> Optional[int]:
    data = load_linked_players()
    wanted_server = _canon_server_key(server_key)
    wanted_names = {
        _normalize_gamertag(v)
        for v in (_undecorated_variants(killfeed_name) or [killfeed_name])
    }
    wanted_names = {x for x in wanted_names if x}
    def scan_players(players: List[Dict[str, Any]]) -> Optional[int]:
        for p in players or []:
            try:
                for lk in p.get("links", []) or []:
                    if _canon_server_key(lk.get("server_key", "")) != wanted_server:
                        continue
                    if _normalize_gamertag(lk.get("gamertag", "")) in wanted_names:
                        did = p.get("discord_id")
                        return int(did) if did else None
            except Exception:
                continue
        return None
    if guild_id is not None:
        g = data.get("guilds", {}).get(str(guild_id))
        if g:
            hit = scan_players(g.get("players", []))
            if hit:
                return hit
    for g in (data.get("guilds", {}) or {}).values():
        hit = scan_players(g.get("players", []))
        if hit:
            return hit
    return None

def _find_faction_for_discord_on_server(factions_json: Dict[str, Any], server_key: str, discord_id: int) -> Optional[Dict[str, Any]]:
    sk = _canon_server_key(server_key)
    did = int(discord_id)
    for f in factions_json.get("factions", []):
        try:
            if _canon_server_key(f.get("server", "")) != sk:
                continue
            if int(f.get("leader_id", 0)) == did:
                return f
            for m in f.get("members", []) or []:
                if int(m.get("id", 0)) == did:
                    return f
        except Exception:
            continue
    return None

def _match_player_via_links(server_key: str, killfeed_name: str, guild_id: Optional[int]) -> Tuple[Optional[Dict[str, Any]], Optional[int], str]:
    discord_id = _find_linked_discord_id_for_name(server_key, killfeed_name, guild_id=guild_id)
    if not discord_id:
        return None, None, killfeed_name
    data = load_factions()
    fx = _find_faction_for_discord_on_server(data, server_key, int(discord_id))
    if not fx:
        return None, int(discord_id), killfeed_name
    disp = (fx.get("leader_name") if int(fx.get("leader_id", 0)) == int(discord_id)
            else next((m.get("name") for m in fx.get("members", []) if int(m.get("id", 0)) == int(discord_id)), killfeed_name))
    return fx, int(discord_id), disp or killfeed_name

_ZONES_CACHE: Dict[str, Dict[str, Any]] = {}

def map_from_server_display(server_display: str) -> Optional[str]:
    s = (server_display or "").lower()
    if "chern" in s:
        return "chernarus"
    if "livon" in s or "livonia" in s:
        return "livonia"
    if "frost" in s:
        return "frostline"
    return None

def zones_path_for_map(map_name: str) -> str:
    return os.path.join(ZONES_DIR, f"{map_name}.zones.json")

def load_zones(map_name: str) -> Dict[str, Any]:
    if map_name in _ZONES_CACHE:
        return _ZONES_CACHE[map_name]
    ensure_dirs()
    data: Dict[str, Any] = {"map": map_name, "zones": []}
    path = zones_path_for_map(map_name)
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f) or {}
                if isinstance(raw, dict) and isinstance(raw.get("zones"), list):
                    data = raw
    except Exception as e:
        print(f"[FP][Zones] Failed loading {path}: {e}")
    _ZONES_CACHE[map_name] = data
    return data

def _point_in_poly(x: float, z: float, pts: List[List[float]]) -> bool:
    inside = False
    n = len(pts)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, zi = float(pts[i][0]), float(pts[i][1])
        xj, zj = float(pts[j][0]), float(pts[j][1])
        if ((zi > z) != (zj > z)) and (x < (xj - xi) * (z - zi) / (zj - zi + 1e-9) + xi):
            inside = not inside
        j = i
    return inside

def compute_grid(x: Optional[float], z: Optional[float]) -> Optional[str]:
    try:
        if x is None or z is None:
            return None
        gx = int(float(x) // 100)
        gz = int(float(z) // 100)
        return f"{gx:03d} {gz:03d}"
    except Exception:
        return None

def resolve_zone(map_name: Optional[str], x: Optional[float], z: Optional[float]) -> Optional[str]:
    if not map_name or x is None or z is None:
        return None
    zones = load_zones(map_name).get("zones", [])
    zones_sorted = sorted(zones, key=lambda zdef: int(zdef.get("priority", 0)), reverse=True)
    for zd in zones_sorted:
        ztype = (zd.get("type") or "circle").lower()
        try:
            if ztype == "circle":
                cx, cz = float(zd["center"][0]), float(zd["center"][1])
                r = float(zd["radius"])
                if hypot(x - cx, z - cz) <= r:
                    return str(zd.get("name"))
            elif ztype == "polygon":
                pts = zd.get("points") or []
                if _point_in_poly(float(x), float(z), pts):
                    return str(zd.get("name"))
        except Exception:
            continue
    return None

def card_embed(title: str, color: discord.Color, author: Optional[discord.abc.User] = None) -> discord.Embed:
    emb = discord.Embed(title=title, color=color, timestamp=datetime.now(TZ_CENTRAL))
    if author is not None:
        try:
            emb.set_author(name=getattr(author, "display_name", str(author)), icon_url=author.display_avatar.url)
        except Exception:
            emb.set_author(name=getattr(author, "display_name", str(author)))
    emb.set_footer(text="FP System • Central Time")
    return emb

def kv(label: str, value: str) -> str:
    return f"• **{label}:** {value}"

def role_mention_from_fx(guild: Optional[discord.Guild], fx: Optional[Dict[str, Any]]) -> Optional[str]:
    try:
        if not guild or not fx:
            return None
        rid = int(fx.get("role_id", 0))
        if not rid:
            return None
        role = guild.get_role(rid)
        return role.mention if role else None
    except Exception:
        return None

def find_guild_by_role_id(bot: commands.Bot, role_id: int) -> Optional[discord.Guild]:
    for g in bot.guilds:
        if g.get_role(int(role_id)):
            return g
    return bot.guilds[0] if bot.guilds else None

def server_display_from_key(client: commands.Bot, server_key: str) -> str:
    reg = getattr(client, "registry", None)
    if reg:
        entry = reg.get(server_key)
        if entry:
            return entry.display_name
    return server_key

def role_leading_emoji(role: Optional[discord.Role]) -> str:
    try:
        if role is None:
            return ""
        uni = getattr(role, "unicode_emoji", None)
        if uni:
            return f"{uni} "
        nm = (role.name or "").strip()
        m = LEADING_UNICODE_EMOJI_RE.match(nm)
        if m:
            return f"{m.group(0)} "
    except Exception:
        pass
    return ""

async def _resolve_channel_from_keys(guild: discord.Guild, keys: List[str]) -> Optional[discord.abc.Messageable]:
    for k in keys:
        try:
            ch_id = get_channel_id(k)
        except Exception:
            ch_id = None
        if not ch_id:
            continue
        ch = guild.get_channel(ch_id)
        if ch:
            return ch
        try:
            ch = await guild.fetch_channel(ch_id)
            if ch:
                return ch
        except Exception:
            pass
    return None

async def resolve_log_channel(guild: discord.Guild, server_key: str, fallback: discord.abc.Messageable) -> discord.abc.Messageable:
    sk = (server_key or "").strip().lower()
    keys_to_try = [
        f"fp_log_{sk}",
        f"fplog_{sk}",
        f"fp_logs_{sk}",
        f"factionlog_{sk}",
        f"raidlog_{sk}",
    ]
    ch = await _resolve_channel_from_keys(guild, keys_to_try)
    if ch:
        return ch
    return fallback

async def _channel_from_id(guild: discord.Guild, channel_id: int) -> Optional[discord.abc.Messageable]:
    try:
        ch = guild.get_channel(channel_id)
        if ch:
            return ch
        return await guild.fetch_channel(channel_id)
    except Exception:
        return None

async def resolve_kill_log_channel(bot: commands.Bot, guild: discord.Guild, server_key: str, fallback: discord.abc.Messageable) -> discord.abc.Messageable:
    try:
        label = server_display_from_key(bot, server_key)
        plat = derive_platform(label or server_key)
        target_id = None
        if plat.lower().startswith("xbox"):
            target_id = 1429791054345015338
        elif plat.lower().startswith("playstation"):
            target_id = 1429791088432119869
        if target_id:
            ch = await _channel_from_id(guild, int(target_id))
            if ch:
                return ch
    except Exception:
        pass
    return await resolve_log_channel(guild, server_key, fallback)

async def resolve_fp_log_channel(guild: discord.Guild, server_key: str, fallback: discord.abc.Messageable) -> discord.abc.Messageable:
    sk = (server_key or "").strip().lower()
    keys_to_try = [
        f"fp_log_{sk}",
        f"fplog_{sk}",
        f"fp_logs_{sk}",
        f"factionlog_{sk}",
        f"faction_log_{sk}",
        "fp_log", "fplog", "fp_logs", "factionlog",
    ]
    ch = await _resolve_channel_from_keys(guild, keys_to_try)
    if ch:
        return ch
    return fallback

async def ensure_faction_role(
    guild: discord.Guild,
    name: str,
    color_value: Optional[int],
    icon_attachment: Optional[discord.Attachment],
    reason: str,
) -> discord.Role:
    role = None
    name_low = (name or "").lower()
    for r in guild.roles:
        if r.name.lower() == name_low:
            role = r
            break
    if role is None:
        kwargs = {}
        if color_value is not None:
            kwargs["color"] = discord.Color(color_value)
        role = await guild.create_role(name=name, reason=reason, **kwargs)
    else:
        if color_value is not None and (role.color.value != color_value):
            try:
                await role.edit(color=discord.Color(color_value), reason=reason)
            except Exception:
                pass
    if icon_attachment is not None:
        try:
            icon_bytes = await icon_attachment.read()
            await role.edit(icon=icon_bytes, reason=reason)
        except Exception:
            pass
    return role

async def server_autocomplete(interaction: discord.Interaction, current: str):
    reg = getattr(interaction.client, "registry", None)
    if not reg:
        return []
    results = reg.search(current, limit=25)
    return [app_commands.Choice(name=f"{s.display_name}", value=s.key) for s in results]

def _score_match(name: str, current: str) -> int:
    cur = (current or "").strip().lower()
    n = (name or "").strip().lower()
    if not cur:
        return 0
    if n.startswith(cur):
        return 2
    if cur in n:
        return 1
    return 0

async def faction_autocomplete_by_server(interaction: discord.Interaction, current: str):
    data = load_factions()
    sel_server = None
    try:
        ns = getattr(interaction, "namespace", None)
        if ns and hasattr(ns, "server"):
            sel_server = getattr(ns, "server")
    except Exception:
        sel_server = None
    cur = (current or "").strip().lower()
    names_sel: List[str] = []
    names_all: List[str] = []
    for f in data.get("factions", []):
        nm = f.get("name")
        if not nm:
            continue
        names_all.append(nm)
        if sel_server and _canon_server_key(f.get("server", "")) == _canon_server_key(sel_server):
            names_sel.append(nm)
    def uniq_keep_order(seq: List[str]) -> List[str]:
        seen = set()
        out = []
        for s in seq:
            k = (s or "").strip().lower()
            if k not in seen:
                seen.add(k)
                out.append(s)
        return out
    names_sel = uniq_keep_order(names_sel)
    names_all = uniq_keep_order(names_all)
    pool = names_sel if names_sel else names_all
    ranked = sorted(pool, key=lambda n: (-_score_match(n, cur), n.lower()))
    if cur:
        candidates = [n for n in ranked if _score_match(n, cur) > 0]
        if candidates:
            ranked = candidates
    ranked = ranked[:25]
    return [app_commands.Choice(name=n, value=n) for n in ranked]

class FPSQL:
    def __init__(self, path: str):
        ensure_dirs()
        # Single shared connection with generous timeout + busy_timeout to reduce 'database is locked' errors
        self.conn = sqlite3.connect(path, check_same_thread=False, timeout=30.0)
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA synchronous=NORMAL;")
        self.conn.execute("PRAGMA busy_timeout = 5000;")
        self._init_schema()
        self.lock = asyncio.Lock()

    def _table_columns(self, table: str) -> Set[str]:
        try:
            cur = self.conn.execute(f"PRAGMA table_info({table})")
            return {str(r[1]) for r in (cur.fetchall() or [])}
        except Exception:
            return set()

    def _ensure_column(self, table: str, column: str, coltype: str) -> None:
        cols = self._table_columns(table)
        if column not in cols:
            try:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {coltype}")
                self.conn.commit()
                print(f"[FP][DB] Added column {table}.{column} {coltype}")
            except Exception as e:
                print(f"[FP][DB] Failed to add column {table}.{column}: {e}")

    def _init_schema(self):
        c = self.conn.cursor()
        c.execute("""
        CREATE TABLE IF NOT EXISTS fp_players (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            platform TEXT NOT NULL,
            last_seen_at TEXT,
            UNIQUE(name, platform)
        );""")
        c.execute("""
        CREATE TABLE IF NOT EXISTS fp_stats (
            player_id INTEGER PRIMARY KEY,
            fp INTEGER NOT NULL DEFAULT 0,
            kills INTEGER NOT NULL DEFAULT 0,
            headshots INTEGER NOT NULL DEFAULT 0,
            deaths INTEGER NOT NULL DEFAULT 0,
            killstreak_best INTEGER NOT NULL DEFAULT 0,
            longest_shot REAL,
            kd REAL NOT NULL DEFAULT 0,
            updated_at TEXT
        );""")
        c.execute("""
        CREATE TABLE IF NOT EXISTS factions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            server_key TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(name, server_key)
        );""")
        c.execute("""
        CREATE TABLE IF NOT EXISTS faction_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            faction_id INTEGER NOT NULL,
            server_key TEXT NOT NULL,
            fp INTEGER NOT NULL,
            reason TEXT NOT NULL,
            meta TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(faction_id) REFERENCES factions(id) ON DELETE CASCADE
        );""")
        c.execute("""
        CREATE TABLE IF NOT EXISTS raid_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            faction_id INTEGER NOT NULL,
            server_key TEXT NOT NULL,
            base_type TEXT NOT NULL,
            fp_awarded INTEGER NOT NULL,
            message_id INTEGER,
            channel_id INTEGER,
            created_at TEXT NOT NULL,
            FOREIGN KEY(faction_id) REFERENCES factions(id) ON DELETE CASCADE
        );""")
        c.execute("""
        CREATE TABLE IF NOT EXISTS kill_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            server_key TEXT NOT NULL,
            killer_id INTEGER,
            killer_name TEXT,
            victim_id INTEGER,
            victim_name TEXT,
            killer_faction_id INTEGER,
            victim_faction_id INTEGER,
            created_at TEXT NOT NULL,
            weapon TEXT,
            distance_m REAL,
            headshot INTEGER DEFAULT 0,
            message_id INTEGER,
            channel_id INTEGER,
            pos_x REAL,
            pos_z REAL,
            pos_y REAL,
            grid TEXT,
            map TEXT,
            zone TEXT
        );""")
        c.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        );""")
        c.execute("""
        CREATE TABLE IF NOT EXISTS raid_counts_adjust (
            faction_id INTEGER NOT NULL,
            server_key TEXT NOT NULL,
            season_delta INTEGER NOT NULL DEFAULT 0,
            all_time_delta INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (faction_id, server_key),
            FOREIGN KEY(faction_id) REFERENCES factions(id) ON DELETE CASCADE
        );""")
        self.conn.commit()
        self._migrate_server_keys_and_merge()

    def _season_start_iso(self) -> str:
        """Return season_start (UTC ISO). If missing or earlier than SEASON_MIN_START_ISO, clamp to SEASON_MIN_START_ISO."""
        c = self.conn.cursor()
        c.execute("SELECT value FROM settings WHERE key='season_start'")
        raw = (c.fetchone() or [None])[0]
        try:
            raw_s = str(raw).strip() if raw else ""
        except Exception:
            raw_s = ""
        if not raw_s:
            try:
                c.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('season_start', ?)", (SEASON_MIN_START_ISO,))
                self.conn.commit()
            except Exception:
                pass
            return SEASON_MIN_START_ISO
        try:
            dt_raw = self._parse_iso(raw_s)
            dt_min = self._parse_iso(SEASON_MIN_START_ISO)
            if dt_raw < dt_min:
                c.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('season_start', ?)", (SEASON_MIN_START_ISO,))
                self.conn.commit()
                return SEASON_MIN_START_ISO
        except Exception:
            try:
                c.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('season_start', ?)", (SEASON_MIN_START_ISO,))
                self.conn.commit()
            except Exception:
                pass
            return SEASON_MIN_START_ISO
        return raw_s

    def _migrate_server_keys_and_merge(self) -> None:
        c = self.conn.cursor()
        tables = ["factions", "faction_ledger", "kill_logs", "raid_logs", "raid_counts_adjust"]
        distinct_keys: Set[str] = set()
        for t in tables:
            try:
                cur = c.execute(f"SELECT DISTINCT server_key FROM {t}")
                for (sv,) in cur.fetchall() or []:
                    if sv:
                        distinct_keys.add(sv)
            except Exception:
                continue
        rewrite: Dict[str, str] = {}
        for sv in distinct_keys:
            canon = _canon_key_strict_or_family(sv)
            if canon and canon != sv:
                rewrite[sv] = canon
        for old, new in rewrite.items():
            for t in tables:
                try:
                    c.execute(f"UPDATE {t} SET server_key=? WHERE lower(server_key)=lower(?)", (new, old))
                except Exception:
                    pass
        try:
            cur = c.execute("SELECT id, name, server_key FROM factions")
            rows = cur.fetchall() or []
            groups: Dict[Tuple[str, str], List[Tuple[int, str]]] = {}
            for fid, nm, sk in rows:
                fam = _canon_key_strict_or_family(sk) or sk
                key = (_canon_db_key(nm), fam)
                groups.setdefault(key, []).append((int(fid), sk))
            for (nm_key, fam_key), lst in groups.items():
                if len(lst) <= 1:
                    fid, sk = lst[0]
                    canon = _canon_key_strict_or_family(sk) or sk
                    if sk != canon:
                        try:
                            c.execute("UPDATE factions SET server_key=? WHERE id=?", (canon, fid))
                        except Exception:
                            pass
                    continue
                lst_sorted = sorted(lst, key=lambda x: x[0])
                primary_id, _ = lst_sorted[0]
                target_key = fam_key
                try:
                    c.execute("UPDATE factions SET server_key=? WHERE id=?", (target_key, primary_id))
                except Exception:
                    pass
                for dup_id, _ in lst_sorted[1:]:
                    try:
                        c.execute("UPDATE faction_ledger SET faction_id=? WHERE faction_id=?", (primary_id, dup_id))
                        c.execute("UPDATE raid_logs SET faction_id=? WHERE faction_id=?", (primary_id, dup_id))
                        c.execute("UPDATE kill_logs SET killer_faction_id=? WHERE killer_faction_id=?", (primary_id, dup_id))
                        c.execute("UPDATE kill_logs SET victim_faction_id=? WHERE victim_faction_id=?", (primary_id, dup_id))
                        c.execute("UPDATE raid_counts_adjust SET faction_id=? WHERE faction_id=?", (primary_id, dup_id))
                        c.execute("DELETE FROM factions WHERE id=?", (dup_id,))
                    except Exception:
                        pass
        except Exception as e:
            print(f"[FP][DB] migrate merge error: {e}")
        self.conn.commit()
        print("[FP][DB] migration: canonicalized server keys and merged duplicate factions")

    def _get_or_create_faction_id(self, name: str, server_key: str) -> int:
        """
        Robust get/create with retries to avoid 'database is locked' during concurrent operations.
        """
        attempts = 5
        delay = 0.3
        last_err = None
        for attempt in range(1, attempts + 1):
            try:
                c = self.conn.cursor()
                n = _canon_db_key(name)
                want = _canon_key_strict_or_family(server_key) or server_key
                c.execute("SELECT id, server_key FROM factions WHERE lower(trim(name))=? ORDER BY id ASC", (n,))
                rows = c.fetchall() or []
                for fid, sk in rows:
                    have_fam = _canon_key_strict_or_family(sk) or sk
                    if _canon_db_key(have_fam) == _canon_db_key(want):
                        if sk != want:
                            try:
                                c.execute("UPDATE factions SET server_key=? WHERE id=?", (want, int(fid)))
                                self.conn.commit()
                            except Exception:
                                pass
                        return int(fid)
                c.execute("INSERT INTO factions (name, server_key, created_at) VALUES (?,?,?)", (name, want, now_iso()))
                self.conn.commit()
                return int(c.lastrowid)
            except sqlite3.OperationalError as e:
                last_err = e
                if "locked" in str(e).lower() and attempt < attempts:
                    time.sleep(delay)
                    delay = min(1.0, delay + 0.2)
                    continue
                raise
        # If we exhausted retries, re-raise last error
        if last_err:
            raise last_err
        # Fallback shouldn't normally execute
        return -1

    def _parse_iso(self, s: str) -> datetime:
        s = (s or "").replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    def global_multiplier_status(self) -> Tuple[bool, float]:
        try:
            c = self.conn.cursor()
            c.execute("SELECT value FROM settings WHERE key='fp_mult_enabled'")
            en_raw = (c.fetchone() or ["0"])[0]
            c.execute("SELECT value FROM settings WHERE key='fp_mult_value'")
            val_raw = (c.fetchone() or ["1"])[0]
            enabled = str(en_raw).strip().lower() in ("1", "true", "on", "yes")
            try:
                mult = float(val_raw)
            except Exception:
                mult = 1.0
            mult = max(1.0, mult)
            return enabled, mult
        except Exception:
            return False, 1.0

    def set_global_multiplier(self, enabled: bool, multiplier: Optional[float] = None) -> Tuple[bool, float]:
        _prev_enabled, prev_mult = self.global_multiplier_status()
        mult = float(multiplier) if (multiplier is not None) else (prev_mult if prev_mult > 0 else 2.0)
        mult = max(1.0, mult)
        c = self.conn.cursor()
        c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)", ("fp_mult_enabled", "1" if enabled else "0"))
        c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)", ("fp_mult_value", f"{mult}"))
        self.conn.commit()
        return enabled, mult

    def _has_recent_raid_award(self, fid: int, server_key: str, fp_raw: int, fp_adj: int, created_at_iso: str, within_sec: int = 900) -> bool:
        try:
            center = self._parse_iso(created_at_iso)
            lo = (center - timedelta(seconds=max(1, int(within_sec)))).isoformat()
            hi = (center + timedelta(seconds=max(1, int(within_sec)))).isoformat()
            cur = self.conn.cursor()
            cur.execute(f"""
                SELECT id, fp, meta, created_at FROM faction_ledger
                WHERE faction_id=?
                  AND {_sql_norm_server('server_key')}=?
                  AND reason='raid_award'
                  AND created_at BETWEEN ? AND ?
            """, (int(fid), _canon_server_key(server_key), lo, hi))
            rows = cur.fetchall() or []
            for _id, fp_value, meta_str, _cat in rows:
                try:
                    j = json.loads(meta_str or "{}")
                except Exception:
                    j = {}
                raw = int(j.get("raw_fp") or 0)
                if int(fp_value) == int(fp_adj) or raw == int(fp_raw):
                    return True
        except Exception:
            pass
        return False

    def _insert_ledger(self, fid: int, server_key: str, delta_fp: int, reason: str, meta: Dict[str, Any], created_at_iso: str) -> int:
        meta = dict(meta or {})
        raw = int(delta_fp)
        adj = int(delta_fp)
        try:
            enabled, mult = self.global_multiplier_status()
            reason_l = str(reason or '').lower()
            is_admin_fp = (
                'admin_adjust' in reason_l or
                'admin_edit' in reason_l or
                'manage_faction' in reason_l or
                'server_promotion' in reason_l or
                'promotion_award' in reason_l or
                'manual_award' in reason_l
            )
            skip_mult = bool(meta.get('skip_global_multiplier')) or is_admin_fp
            if enabled and adj > 0 and mult != 1.0 and not skip_mult:
                adj_mult = int(round(adj * float(mult)))
                if adj_mult != adj:
                    meta["global_fp_multiplier_applied"] = True
                    meta["global_fp_multiplier"] = float(mult)
                    adj = adj_mult
                    print(f"[FP][Ledger] Multiplier x{mult} applied: raw={raw} -> adj={adj} (reason={reason})")
        except Exception:
            pass
        if (reason or "").lower() in ("raid_award", "kill") and raw > 0:
            try:
                if "raw_fp" not in meta:
                    meta["raw_fp"] = raw
            except Exception:
                pass
        if (reason or "").lower() == "raid_award":
            if self._has_recent_raid_award(fid, server_key, raw, adj, created_at_iso, within_sec=900):
                print(f"[FP][Ledger] Skipped duplicate raid_award (raw={raw}, adj={adj}) within window for fid={fid} sk={server_key}")
                return -1
        cur = self.conn.cursor()
        cur.execute("""
            INSERT INTO faction_ledger (faction_id, server_key, fp, reason, meta, created_at)
            VALUES (?,?,?,?,?,?)
        """, (fid, server_key, int(adj), str(reason or ""), json.dumps(meta), created_at_iso))
        return int(cur.lastrowid)

    def _raid_award_duplicates_window(self, fid: int, server_key: str, center_iso: str, pre_s: int = 120, post_s: int = 180) -> List[Tuple[int, str, int, str, int]]:
        out: List[Tuple[int, str, int, str, int]] = []
        try:
            center_dt = self._parse_iso(center_iso)
            lo = (center_dt - timedelta(seconds=int(pre_s))).isoformat()
            hi = (center_dt + timedelta(seconds=int(post_s))).isoformat()
            cur = self.conn.cursor()
            cur.execute(f"""
                SELECT id, created_at, fp, meta
                FROM faction_ledger
                WHERE faction_id=?
                  AND {_sql_norm_server('server_key')}=?
                  AND reason='raid_award'
                  AND created_at BETWEEN ? AND ?
                ORDER BY created_at ASC, id ASC
            """, (int(fid), _canon_server_key(server_key), lo, hi))
            rows = cur.fetchall() or []
            for rid, cat, fp, meta in rows:
                src = ""
                raw_fp = 0
                try:
                    j = json.loads(meta or "{}")
                    src = str(j.get("source") or j.get("src") or "")
                    raw_fp = int(j.get("raw_fp") or 0)
                except Exception:
                    pass
                out.append((int(rid), str(cat), int(fp), src, int(raw_fp)))
        except Exception:
            pass
        return out

    async def _dedupe_raid_award_after(self, fid: int, server_key: str, created_at_iso: str, delay_s: int = 30, window_pre_s: int = 900, window_post_s: int = 900, pair_sec: int = 480):
        try:
            await asyncio.sleep(max(1, int(delay_s)))
            async with self.lock:
                rows = self._raid_award_duplicates_window(
                    fid, server_key, created_at_iso,
                    pre_s=max(1, int(window_pre_s)),
                    post_s=max(1, int(window_post_s))
                )
                if not rows:
                    return
                parsed = []
                for rid, cat, fp, src, raw_fp in rows:
                    try:
                        dt = self._parse_iso(cat)
                    except Exception:
                        dt = self._parse_iso(created_at_iso)
                    parsed.append({"id": int(rid), "dt": dt, "fp": int(fp), "raw_fp": int(raw_fp or 0), "src": (src or "").lower()})
                parsed.sort(key=lambda r: (r["dt"], r["id"]))
                to_delete: Set[int] = set()
                used: Set[int] = set()
                max_gap = timedelta(seconds=max(1, int(pair_sec)))
                def same_award(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
                    if a["fp"] == b["fp"]:
                        return True
                    if a.get("raw_fp", 0) and a["raw_fp"] == b.get("raw_fp", 0):
                        return True
                    return False
                n = len(parsed)
                i = 0
                while i < n:
                    if parsed[i]["id"] in used:
                        i += 1
                        continue
                    base = parsed[i]
                    cluster_idx = [i]
                    j = i + 1
                    while j < n:
                        if parsed[j]["dt"] - base["dt"] > max_gap:
                            break
                        if same_award(base, parsed[j]):
                            cluster_idx.append(j)
                        j += 1
                    if len(cluster_idx) > 1:
                        cluster = [parsed[k] for k in cluster_idx]
                        cluster.sort(key=lambda r: (r["dt"], r["id"]))
                        log_raid_candidates = [r for r in cluster if r["src"] == "log_raid"]
                        keep = log_raid_candidates[0] if log_raid_candidates else cluster[0]
                        for r in cluster:
                            if r["id"] != keep["id"]:
                                to_delete.add(r["id"])
                            used.add(r["id"])
                        used.add(keep["id"])
                    else:
                        used.add(parsed[i]["id"])
                    i += 1
                if to_delete:
                    cur = self.conn.cursor()
                    cur.executemany("DELETE FROM faction_ledger WHERE id=?", [(rid,) for rid in to_delete])
                    self.conn.commit()
                    print(f"[FP][Ledger] Dedupe removed {len(to_delete)} duplicate raid_award rows for fid={fid} sk={server_key}")
        except Exception as e:
            print(f"[FP][Ledger] dedupe error: {e}")

    async def add_faction_manual_fp(self, faction_name: str, server_key: str, delta_fp: int, meta: Dict[str, Any]) -> Tuple[int, int]:
        async with self.lock:
            fid = self._get_or_create_faction_id(faction_name, server_key)
            meta = dict(meta or {})
            meta.setdefault("faction_id", fid)
            _ = self._insert_ledger(fid, server_key, delta_fp, "admin_adjust", meta, now_iso())
            self.conn.commit()
            return self.faction_totals(faction_name, server_key)

    async def add_faction_manual_fp_scoped(self, faction_name: str, server_key: str, delta_fp: int, meta: Dict[str, Any], scope: str) -> Tuple[int, int]:
        scope = (scope or "both").lower()
        async with self.lock:
            fid = self._get_or_create_faction_id(faction_name, server_key)
            meta = dict(meta or {})
            meta.setdefault("faction_id", fid)
            c = self.conn.cursor()
            c.execute("SELECT value FROM settings WHERE key='season_start'")
            season_start_iso = (c.fetchone() or [now_iso()])[0]
            pre_season_iso = (self._parse_iso(season_start_iso) - timedelta(seconds=1)).isoformat()
            if scope == "both":
                _ = self._insert_ledger(fid, server_key, delta_fp, "admin_adjust", meta, now_iso())
            elif scope == "all_time":
                _ = self._insert_ledger(fid, server_key, delta_fp, "admin_adjust_all_time", meta, pre_season_iso)
            elif scope == "season":
                _ = self._insert_ledger(fid, server_key, delta_fp, "admin_adjust_season", meta, now_iso())
                _ = self._insert_ledger(fid, server_key, -delta_fp, "admin_adjust_season_cancel_all_time", meta, pre_season_iso)
            else:
                _ = self._insert_ledger(fid, server_key, delta_fp, "admin_adjust", meta, now_iso())
            self.conn.commit()
            return self.faction_totals(faction_name, server_key)

    async def log_kill_and_award(self,
                                 killer_faction: str, server_key: str,
                                 killer_id: Optional[int], killer_name: str,
                                 victim_faction: Optional[str],
                                 victim_id: Optional[int], victim_name: str,
                                 created_at_iso: Optional[str] = None,
                                 details: Optional[Dict[str, Any]] = None
                                 ) -> Tuple[bool, Tuple[Tuple[int, int], Tuple[int, int]]]:
        """
        Returns:
          (inserted, ((killer_season, killer_all), (faction_season, faction_all)))
        """
        async with self.lock:
            c = self.conn.cursor()
            server_key = _canon_key_strict_or_family(server_key) or server_key
            created_at = _safe_iso(created_at_iso)
            killer_name_norm = normalize_name(killer_name)
            victim_name_norm = normalize_name(victim_name)

            # Exact timestamp dedupe
            c.execute(f"""
                SELECT id, killer_id, killer_faction_id
                FROM kill_logs
                WHERE {_sql_norm_server('server_key')}=?
                  AND created_at=?
                  AND killer_name=?
                  AND victim_name=?
                LIMIT 1
            """, (_canon_server_key(server_key), created_at, killer_name_norm, victim_name_norm))
            row = c.fetchone()

            # Near-time dedupe (±2 seconds)
            if not row:
                try:
                    center = self._parse_iso(created_at)
                    lo = (center - timedelta(seconds=2)).isoformat()
                    hi = (center + timedelta(seconds=2)).isoformat()
                    c.execute(f"""
                        SELECT id, killer_id, killer_faction_id
                        FROM kill_logs
                        WHERE {_sql_norm_server('server_key')}=?
                          AND created_at BETWEEN ? AND ?
                          AND killer_name=?
                          AND victim_name=?
                        ORDER BY ABS(strftime('%s', created_at) - strftime('%s', ?)) ASC
                        LIMIT 1
                    """, (_canon_server_key(server_key), lo, hi, killer_name_norm, victim_name_norm, created_at))
                    row = c.fetchone()
                except Exception:
                    row = None

            if row:
                row_id, existing_killer_id, existing_killer_fid = (int(row[0]), int(row[1] or 0), int(row[2] or 0))
                season_start = self._season_start_iso()
                killer_all = 0
                killer_season = 0
                if existing_killer_id:
                    c.execute("SELECT COUNT(1) FROM kill_logs WHERE killer_id=?", (existing_killer_id,))
                    killer_all = int(c.fetchone()[0] or 0)
                    c.execute("SELECT COUNT(1) FROM kill_logs WHERE killer_id=? AND created_at>=?",
                              (existing_killer_id, season_start))
                    killer_season = int(c.fetchone()[0] or 0)
                fx_all = 0
                fx_season = 0
                if existing_killer_fid:
                    c.execute(f"SELECT COUNT(1) FROM kill_logs WHERE killer_faction_id=? AND {_sql_norm_server('server_key')}=?",
                              (existing_killer_fid, _canon_server_key(server_key)))
                    fx_all = int(c.fetchone()[0] or 0)
                    c.execute(f"SELECT COUNT(1) FROM kill_logs WHERE killer_faction_id=? AND {_sql_norm_server('server_key')}=? AND created_at>=?",
                              (existing_killer_fid, _canon_server_key(server_key), season_start))
                    fx_season = int(c.fetchone()[0] or 0)
                return False, ((killer_season, killer_all), (fx_season, fx_all))

            killer_fid = self._get_or_create_faction_id(killer_faction, server_key)
            victim_fid = self._get_or_create_faction_id(victim_faction, server_key) if victim_faction else None
            d = details or {}

            # Base FP for a kill, with optional Weekly Rival override and permanent double FP fallback
            if d.get("is_rival_kill"):
                base_fp = int(d.get("fp_award") or 50)
            else:
                base_fp = 10
                if d.get("double_fp"):
                    base_fp *= 2

            c.execute("""
                INSERT INTO kill_logs (server_key, killer_id, killer_name, victim_id, victim_name,
                                       killer_faction_id, victim_faction_id, created_at,
                                       weapon, distance_m, headshot, message_id, channel_id,
                                       pos_x, pos_z, pos_y, grid, map, zone)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                server_key, int(killer_id or 0), killer_name_norm, int(victim_id or 0), victim_name_norm,
                killer_fid, int(victim_fid or 0) if victim_faction else None, created_at,
                d.get("weapon"),
                (float(d["distance_m"]) if (d.get("distance_m") is not None) else None),
                1 if d.get("headshot") else 0,
                (int(d["message_id"]) if d.get("message_id") else None),
                (int(d["channel_id"]) if d.get("channel_id") else None),
                (float(d["pos_x"]) if d.get("pos_x") is not None else None),
                (float(d["pos_z"]) if d.get("pos_z") is not None else None),
                (float(d["pos_y"]) if d.get("pos_y") is not None else None),
                d.get("grid"), d.get("map"), d.get("zone"),
            ))

            _ = self._insert_ledger(
                killer_fid,
                server_key,
                int(base_fp),
                "kill",
                {
                    "source": "killfeed",
                    "double_fp": bool(d.get("double_fp")),
                    "faction_id": killer_fid,
                    "is_rival_kill": bool(d.get("is_rival_kill")),
                    "rival_faction": d.get("rival_faction"),
                    "raw_fp": int(base_fp),
                },
                created_at
            )

            rival_penalty = int(d.get("rival_penalty") or 0)
            if victim_fid and rival_penalty > 0:
                _ = self._insert_ledger(
                    int(victim_fid),
                    server_key,
                    -abs(rival_penalty),
                    "rival_kill_penalty",
                    {
                        "source": "killfeed",
                        "killer_faction_id": killer_fid,
                        "killer_faction": killer_faction,
                        "victim_faction_id": int(victim_fid),
                        "victim_faction": victim_faction,
                        "is_rival_kill": True,
                        "raw_fp": -abs(rival_penalty),
                    },
                    created_at
                )

            season_start = self._season_start_iso()
            c.execute("SELECT COUNT(1) FROM kill_logs WHERE killer_id=?", (int(killer_id or 0),))
            killer_all = int(c.fetchone()[0] or 0)
            c.execute("SELECT COUNT(1) FROM kill_logs WHERE killer_id=? AND created_at>=?",
                      (int(killer_id or 0), season_start))
            killer_season = int(c.fetchone()[0] or 0)
            c.execute(f"SELECT COUNT(1) FROM kill_logs WHERE killer_faction_id=? AND {_sql_norm_server('server_key')}=?",
                      (killer_fid, _canon_server_key(server_key)))
            fx_all = int(c.fetchone()[0] or 0)
            c.execute(f"SELECT COUNT(1) FROM kill_logs WHERE killer_faction_id=? AND {_sql_norm_server('server_key')}=? AND created_at>=?",
                      (killer_fid, _canon_server_key(server_key), season_start))
            fx_season = int(c.fetchone()[0] or 0)
            self.conn.commit()
            return True, ((killer_season, killer_all), (fx_season, fx_all))

    def _raw_raid_counts(self, faction_name: str, server_key: str) -> Tuple[int, int]:
        fid = self._get_or_create_faction_id(faction_name, server_key)
        c = self.conn.cursor()
        c.execute(
            f"SELECT COUNT(1) FROM raid_logs WHERE faction_id=? AND {_sql_norm_server('server_key')}=?",
            (fid, _canon_server_key(server_key)),
        )
        all_time = int(c.fetchone()[0] or 0)
        season_start = self._season_start_iso()
        c.execute(
            f"""
            SELECT COUNT(1)
            FROM raid_logs
            WHERE faction_id=? AND {_sql_norm_server('server_key')}=? AND created_at>=?
            """,
            (fid, _canon_server_key(server_key), season_start),
        )
        season = int(c.fetchone()[0] or 0)
        return season, all_time

    def raid_counts(self, faction_name: str, server_key: str) -> Tuple[int, int]:
        season_raw, all_time_raw = self._raw_raid_counts(faction_name, server_key)
        fid = self._get_or_create_faction_id(faction_name, server_key)
        c = self.conn.cursor()
        c.execute(
            f"""
            SELECT season_delta, all_time_delta
            FROM raid_counts_adjust
            WHERE faction_id=? AND {_sql_norm_server('server_key')}=?
            """,
            (fid, _canon_server_key(server_key)),
        )
        row = c.fetchone() or (0, 0)
        season = max(0, season_raw + int(row[0] or 0))
        all_time = max(0, all_time_raw + int(row[1] or 0))
        return season, all_time

    def _insert_admin_sync_rows(self, fid: int, server_key: str, count: int, created_at_iso: str):
        if count <= 0:
            return
        c = self.conn.cursor()
        rows = [(fid, server_key, "admin_sync", 0, 0, 0, created_at_iso)] * int(count)
        c.executemany("""
            INSERT INTO raid_logs (faction_id, server_key, base_type, fp_awarded, message_id, channel_id, created_at)
            VALUES (?,?,?,?,?,?,?)
        """, rows)

    def _delete_admin_sync_rows(self, fid: int, server_key: str, count: int, in_season_only: bool):
        if count <= 0:
            return
        c = self.conn.cursor()
        params: List[Any] = [fid, _canon_server_key(server_key)]
        where = f"faction_id=? AND {_sql_norm_server('server_key')}=? AND base_type='admin_sync'"
        if in_season_only:
            season_start = self._season_start_iso()
            where += " AND created_at>=?"
            params.append(season_start)
        select_params = tuple(params) + (int(count),)
        c.execute(f"SELECT id FROM raid_logs WHERE {where} ORDER BY created_at DESC LIMIT ?", select_params)
        ids = [int(r[0]) for r in (c.fetchall() or [])]
        if ids:
            q = f"DELETE FROM raid_logs WHERE id IN ({','.join('?' for _ in ids)})"
            c.execute(q, ids)

    async def _sync_raid_logs_to_totals(self, faction_name: str, server_key: str,
                                        new_season: int, new_all_time: int) -> Tuple[int, int]:
        fid = self._get_or_create_faction_id(faction_name, server_key)
        season_start = self._season_start_iso()
        pre_season_iso = (self._parse_iso(season_start) - timedelta(seconds=1)).isoformat()
        now_iso_str = now_iso()
        c = self.conn.cursor()
        season_raw, all_time_raw = self._raw_raid_counts(faction_name, server_key)
        diff_season = int(new_season) - season_raw
        if diff_season > 0:
            self._insert_admin_sync_rows(fid, server_key, diff_season, now_iso_str)
        elif diff_season < 0:
            self._delete_admin_sync_rows(fid, server_key, -diff_season, in_season_only=True)
        season_raw, all_time_raw = self._raw_raid_counts(faction_name, server_key)
        diff_all_time = int(new_all_time) - all_time_raw
        if diff_all_time > 0:
            self._insert_admin_sync_rows(fid, server_key, diff_all_time, pre_season_iso)
        elif diff_all_time < 0:
            to_prune = -diff_all_time
            c.execute(
                f"SELECT id FROM raid_logs WHERE faction_id=? AND {_sql_norm_server('server_key')}=? "
                f"AND base_type='admin_sync' AND created_at<? ORDER BY created_at DESC LIMIT ?",
                (fid, _canon_server_key(server_key), season_start, int(to_prune))
            )
            ids = [int(r[0]) for r in (c.fetchall() or [])]
            if ids:
                q = f"DELETE FROM raid_logs WHERE id IN ({','.join('?' for _ in ids)})"
                c.execute(q, ids)
        season_raw, all_time_raw = self._raw_raid_counts(faction_name, server_key)
        season_gap = int(new_season) - season_raw
        all_gap = int(new_all_time) - all_time_raw
        c.execute("""
            INSERT INTO raid_counts_adjust (faction_id, server_key, season_delta, all_time_delta, updated_at)
            VALUES (?,?,?,?,?)
            ON CONFLICT(faction_id, server_key) DO UPDATE SET
                season_delta=excluded.season_delta,
                all_time_delta=excluded.all_time_delta,
                updated_at=excluded.updated_at
        """, (fid, server_key, int(season_gap), int(all_gap), now_iso_str))
        self.conn.commit()
        return self.raid_counts(faction_name, server_key)

    async def set_raid_counts(self, faction_name: str, server_key: str,
                              new_season: int, new_all_time: int) -> Tuple[int, int, int, int]:
        new_season = max(0, int(new_season))
        new_all_time = max(0, int(new_all_time))
        async with self.lock:
            old_season, old_all_time = self.raid_counts(faction_name, server_key)
            final_season, final_all_time = await self._sync_raid_logs_to_totals(
                faction_name, server_key, new_season, new_all_time
            )
            return old_season, old_all_time, final_season, final_all_time

    def faction_totals(self, faction_name: str, server_key: str) -> Tuple[int, int]:
        fid = self._get_or_create_faction_id(faction_name, server_key)
        c = self.conn.cursor()
        c.execute("SELECT COALESCE(SUM(fp),0) FROM faction_ledger WHERE faction_id=?", (fid,))
        all_time = int(c.fetchone()[0] or 0)
        c.execute("SELECT value FROM settings WHERE key='season_start'")
        season_start = (c.fetchone() or ["1970-01-01T00:00:00Z"])[0]
        c.execute("SELECT COALESCE(SUM(fp),0) FROM faction_ledger WHERE faction_id=? AND created_at>=?",
                  (fid, season_start))
        season = int(c.fetchone()[0] or 0)
        return season, all_time

    def get_killfeed_cursor(self) -> int:
        c = self.conn.cursor()
        c.execute("SELECT value FROM settings WHERE key='killfeed_cursor'")
        return int((c.fetchone() or ["0"])[0])

    def set_killfeed_cursor(self, v: int):
        c = self.conn.cursor()
        c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)", ("killfeed_cursor", str(int(v))))
        self.conn.commit()

    def top_factions(self, server_key: Optional[str], season_only: bool, limit: int = 10) -> List[Tuple[str, str, int]]:
        limit = max(1, min(50, limit))
        c = self.conn.cursor()
        if season_only:
            c.execute("SELECT value FROM settings WHERE key='season_start'")
            season_start = (c.fetchone() or [now_iso()])[0]
            if server_key:
                skn = _canon_key_strict_or_family(server_key) or server_key
                c.execute(f"""
                    SELECT f.name, f.server_key, COALESCE(SUM(l.fp),0) total
                    FROM factions f
                    LEFT JOIN faction_ledger l ON f.id=l.faction_id AND l.created_at>=?
                    WHERE {_sql_norm_server('f.server_key')}=?
                    GROUP BY f.id
                    ORDER BY total DESC
                    LIMIT ?
                """, (season_start, _canon_server_key(skn), limit))
            else:
                c.execute("""
                    SELECT f.name, f.server_key, COALESCE(SUM(l.fp),0) total
                    FROM factions f
                    LEFT JOIN faction_ledger l ON f.id=l.faction_id AND l.created_at>=?
                    GROUP BY f.id ORDER BY total DESC LIMIT ?
                """, (season_start, limit))
        else:
            if server_key:
                skn = _canon_key_strict_or_family(server_key) or server_key
                c.execute(f"""
                    SELECT f.name, f.server_key, COALESCE(SUM(l.fp),0) total
                    FROM factions f LEFT JOIN faction_ledger l ON f.id=l.faction_id
                    WHERE {_sql_norm_server('f.server_key')}=?
                    GROUP BY f.id ORDER BY total DESC LIMIT ?
                """, (_canon_server_key(skn), limit))
            else:
                c.execute("""
                    SELECT f.name, f.server_key, COALESCE(SUM(l.fp),0) total
                    FROM factions f LEFT JOIN faction_ledger l ON f.id=l.faction_id
                    GROUP BY f.id ORDER BY total DESC LIMIT ?
                """, (limit,))
        return [(r[0], r[1], int(r[2] or 0)) for r in (c.fetchall() or [])]

    def get_kill_event_row(self, server_key: str, created_at_iso: str, killer_name: str, victim_name: str) -> Optional[Tuple[int, Optional[int]]]:
        c = self.conn.cursor()
        c.execute(f"""
            SELECT id, killer_id
            FROM kill_logs
            WHERE {_sql_norm_server('server_key')} = ?
              AND created_at = ?
              AND killer_name = ?
              AND victim_name = ?
            LIMIT 1
        """, (_canon_server_key(server_key), _safe_iso(created_at_iso), normalize_name(killer_name), normalize_name(victim_name)))
        row = c.fetchone()
        return (int(row[0]), (int(row[1]) if row[1] is not None else None)) if row else None

    def update_killer_id_if_missing(self, row_id: int, new_killer_id: int) -> bool:
        c = self.conn.cursor()
        c.execute("""
            UPDATE kill_logs
            SET killer_id=?
            WHERE id=? AND (killer_id IS NULL OR killer_id=0)
        """, (int(new_killer_id), int(row_id)))
        self.conn.commit()
        return c.rowcount > 0

    async def insert_raid_log(self, faction_name: str, server_key: str, base_type: str,
                              message_id: Optional[int] = None, channel_id: Optional[int] = None,
                              override_fp: Optional[int] = None) -> Tuple[int, int]:
        async with self.lock:
            server_key = _canon_key_strict_or_family(server_key) or server_key
            fid = self._get_or_create_faction_id(faction_name, server_key)
            bt = (base_type or "").lower()
            if bt in ("custom75", "custom", "custom_base"):
                base_fp = 75
            elif bt in ("pbb50", "player", "player_built"):
                base_fp = 50
            else:
                base_fp = 25

            fp_awarded = int(override_fp) if override_fp is not None else base_fp

            # Simple retry loop to be resilient to short-lived 'database is locked' states
            attempts = 5
            for attempt in range(1, attempts + 1):
                try:
                    c = self.conn.cursor()
                    created_at = now_iso()
                    c.execute("""
                INSERT INTO raid_logs (faction_id, server_key, base_type, fp_awarded, message_id, channel_id, created_at)
                VALUES (?,?,?,?,?,?,?)
            """, (fid, server_key, base_type, int(fp_awarded), int(message_id or 0), int(channel_id or 0), created_at))
                    _ = self._insert_ledger(
                        fid, server_key, int(fp_awarded), "raid_award",
                        {"source": "log_raid", "base_type": base_type, "faction_id": fid},
                        created_at
                    )
                    asyncio.create_task(self._dedupe_raid_award_after(
                        fid, server_key, created_at,
                        delay_s=30, window_pre_s=900, window_post_s=900, pair_sec=480
                    ))
                    self.conn.commit()
                    break
                except sqlite3.OperationalError as e:
                    if "locked" in str(e).lower() and attempt < attempts:
                        # brief backoff then retry
                        await asyncio.sleep(0.5)
                        continue
                    raise

            return self.raid_counts(faction_name, server_key)

def _guess_role_for_faction(guild: Optional[discord.Guild], faction_name: str) -> Optional[discord.Role]:
    try:
        if not guild:
            return None
        nm = (faction_name or "").strip().lower()
        for r in guild.roles:
            if (r.name or "").strip().lower() == nm:
                return r
    except Exception:
        pass
    return None

def ensure_faction_json_entry_for_server(guild: Optional[discord.Guild], faction_name: str, server_key: str) -> Dict[str, Any]:
    data = load_factions()
    fx = get_faction_entry(data, faction_name, server_key)
    if fx:
        return fx
    role = _guess_role_for_faction(guild, faction_name)
    fx = {
        "name": faction_name,
        "server": server_key,
        "leader_id": 0,
        "leader_name": "",
        "role_id": int(role.id) if role else 0,
        "role_name": role.name if role else "",
        "role_color": (f"#{role.color.value:06X}" if role else None),
        "members": [],
        "created_at": now_iso(),
        "updated_at": now_iso(),
        # If a new entry is auto-created here, default to no double FP
        "double_fp": False,
    }
    data.setdefault("factions", []).append(fx)
    save_factions(data)
    print(f"[FP][JSON] Auto-added faction entry for name='{faction_name}' server='{server_key}' (role_id={fx['role_id']})")
    return fx

class FPSystem(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        ensure_dirs()
        self.db = FPSQL(DB_PATH)
        self.config = json.loads(json.dumps(DEFAULT_CONFIG))
        self.lock = asyncio.Lock()

        # Load + repair link files early so FP and PlayerCards can resolve players.
        # This will merge legacy links.json into linked_players.json and restore from backup
        # if the file was accidentally wiped.
        try:
            load_linked_players()
        except Exception:
            pass
        # NOTE: previously we ran a background task here that forced all DB factions
        # back into Factions.json every 10 minutes. That caused deleted factions
        # in Factions.json to be silently re-created. This sync loop has been
        # removed so Factions.json is now the source of truth for which factions
        # should exist, and manual deletions will be respected.
        #
        # self._showcase_sync_task = self.bot.loop.create_task(self._faction_showcase_sync_loop())

        # Environment-gated poller to avoid duplicate processing:
        poll_enabled = str(os.getenv("FP_KILL_POLL", "on")).lower() in ("1", "on", "true", "yes")
        self.killfeed_task = self.bot.loop.create_task(self._killfeed_poll_loop()) if poll_enabled else None
        self._links_seen: Set[Tuple[str, str, int]] = set()
        self.links_watch_task = self.bot.loop.create_task(self._linked_players_watch_loop())

        # In-memory dedupe for race conditions (second-level rounding)
        self._recent_kill_keys: Dict[Tuple[str, str, str, str], float] = {}
        self._recent_kill_window_s = 5.0  # seconds

    # NOTE: _faction_showcase_sync_loop intentionally kept (for reference),
    # but it is no longer scheduled from __init__, so it will not run.
    # If you ever re-enable it, be aware that it will repopulate Factions.json
    # from the DB, including factions you may have deleted from the JSON file.
    async def _faction_showcase_sync_loop(self):
        """(DISABLED) Periodically mirror DB factions into Factions.json and notify Showcase.

        This loop is no longer started by default because it would re-add factions
        to Factions.json after they were manually deleted there.
        """
        await self.bot.wait_until_ready()
        await asyncio.sleep(5)

        while not self.bot.is_closed():
            try:
                c = self.db.conn.cursor()
                c.execute("SELECT name, server_key FROM factions")
                rows = c.fetchall() or []

                db_pairs = {
                    (_canon_db_key(name), _canon_server_key(server))
                    for name, server in rows
                    if name and server
                }

                data = load_factions()
                json_pairs = {
                    (_canon_db_key(f.get("name","")), _canon_server_key(f.get("server","")))
                    for f in (data.get("factions") or [])
                    if f.get("name") and f.get("server")
                }

                changed = False

                for name_key, server_key in db_pairs:
                    if (name_key, server_key) in json_pairs:
                        continue

                    role = None
                    try:
                        for g in self.bot.guilds:
                            role = next(
                                (r for r in g.roles if r.name.strip().lower() == name_key),
                                None
                            )
                            if role:
                                break
                    except Exception:
                        role = None

                    fx = {
                        "name": name_key,
                        "server": server_key,
                        "leader_id": 0,
                        "leader_name": "",
                        "role_id": int(role.id) if role else 0,
                        "role_name": role.name if role else "",
                        "role_color": (f"#{role.color.value:06X}" if role else None),
                        "members": [],
                        "created_at": now_iso(),
                        "updated_at": now_iso(),
                        "double_fp": False,
                    }

                    data.setdefault("factions", []).append(fx)
                    changed = True

                    try:
                        self.bot.dispatch(
                            "admin_create_faction",
                            {"name": name_key, "servers": [server_key]}
                        )
                    except Exception:
                        pass

                if changed:
                    save_factions(data)

            except Exception as e:
                print(f"[FP] showcase sync error: {e}")

            await asyncio.sleep(600)

    def _dedupe_prune(self):
        now_t = time.time()
        to_delete = [k for k, t in self._recent_kill_keys.items() if (now_t - t) > self._recent_kill_window_s]
        for k in to_delete:
            self._recent_kill_keys.pop(k, None)

    def _normalize_server_input(self, server: str) -> Tuple[str, Optional[str]]:
        reg = getattr(self.bot, "registry", None)
        s_in = (server or "").strip()
        s_low = s_in.lower()
        if reg and reg.get(s_in):
            return s_in, getattr(reg.get(s_in), "display_name", s_in)
        if reg:
            for s in reg.list():
                try:
                    if (s.display_name or "").strip().lower() == s_low:
                        return s.key, s.display_name
                except Exception:
                    continue
        def toks(x: str) -> set:
            x = x.lower()
            out = set()
            if "xbox" in x: out.add("xbox")
            if "ps" in x or "playstation" in x or "ps5" in x: out.add("ps")
            if "chern" in x: out.add("cherno")
            if "livon" in x or "livonia" in x: out.add("livonia")
            if "frost" in x: out.add("frostline")
            return out
        if reg:
            want = toks(s_low)
            best = None
            best_score = -1
            for s in reg.list():
                try:
                    have = toks(f"{s.key} {s.display_name}")
                    score = len(want & have)
                    if score > best_score:
                        best = s
                        best_score = score
                except Exception:
                    continue
            if best and best_score > 0:
                return best.key, best.display_name
        return s_in, None

    def _admin_pick_faction(self, faction: Optional[str], server_key: Optional[str]) -> Optional[Dict[str, Any]]:
        data = load_factions()
        cand = []
        for f in data.get("factions", []) or []:
            if faction and _canon_db_key(f.get("name","")) != _canon_db_key(faction):
                continue
            if server_key and _canon_server_key(f.get("server","")) != _canon_server_key(server_key):
                continue
            cand.append(f)
        if len(cand) == 1:
            return cand[0]
        return None

    def _match_player(self, server_key: str, player_name: str) -> Tuple[Optional[Dict[str, Any]], Optional[int], str]:
        data = load_factions()
        wanted_variants = _undecorated_variants(player_name) or [normalize_name(player_name)]
        wanted_norm = {normalize_name(v).lower() for v in wanted_variants if normalize_name(v)}
        wanted_compact = {_compact_name_key(v) for v in wanted_variants if _compact_name_key(v)}
        wanted_squash = {_squash_name_key(v) for v in wanted_variants if _squash_name_key(v)}

        def matches_name(other: str) -> bool:
            other_variants = _undecorated_variants(other) or [normalize_name(other)]
            for v in other_variants:
                if not v:
                    continue
                if normalize_name(v).lower() in wanted_norm:
                    return True
                if _compact_name_key(v) in wanted_compact:
                    return True
                if _squash_name_key(v) in wanted_squash:
                    return True
            return False

        for f in data.get("factions", []):
            if _canon_server_key(f.get("server", "")) != _canon_server_key(server_key):
                continue
            ln = f.get("leader_name") or ""
            if ln and matches_name(ln):
                return f, int(f.get("leader_id", 0)) or None, f.get("leader_name") or player_name
            for m in f.get("members", []) or []:
                nm = m.get("name") or ""
                if nm and matches_name(nm):
                    return f, int(m.get("id", 0)) or None, (m.get("name") or player_name)
        return None, None, player_name

    def _backfill_should_skip_nonfaction(
        self,
        server_key: str,
        attacker: str,
        victim: str,
        guild_hint_id: Optional[int],
    ) -> Tuple[bool, bool]:
        killer_fx, _killer_id, _killer_disp = self._match_player(server_key, attacker)
        victim_fx, _victim_id, _victim_disp = self._match_player(server_key, victim)

        if not killer_fx:
            fx2, _uid2, _disp2 = _match_player_via_links(server_key, attacker, guild_hint_id)
            if fx2:
                killer_fx = fx2

        if not victim_fx:
            fxv, _uidv, _dispv = _match_player_via_links(server_key, victim, guild_hint_id)
            if fxv:
                victim_fx = fxv

        if not killer_fx:
            return True, True
        if victim_fx and _canon_db_key(killer_fx.get("name", "")) == _canon_db_key(victim_fx.get("name", "")):
            return True, False
        return False, False

    def _build_kill_details(self, server_label: str, ev: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        ev = ev or {}
        pos_x = ev.get("pos_x")
        pos_z = ev.get("pos_z")
        pos_y = ev.get("pos_y")
        grid = ev.get("grid") or compute_grid(pos_x, pos_z)
        map_name = map_from_server_display(server_label) or ev.get("map")
        zone = resolve_zone(map_name, float(pos_x) if pos_x is not None else None,
                            float(pos_z) if pos_z is not None else None) if map_name else None
        distance_val = ev.get("distance_m", ev.get("distance"))
        return {
            "weapon": ev.get("weapon"),
            "distance_m": float(distance_val) if (distance_val is not None) else None,
            "headshot": bool(ev.get("headshot") or ev.get("is_headshot") or False),
            "message_id": ev.get("message_id"),
            "channel_id": ev.get("channel_id"),
            "pos_x": pos_x, "pos_z": pos_z, "pos_y": pos_y,
            "grid": grid, "map": map_name, "zone": zone
        }

    def _upsert_fx(self, fx: Dict[str, Any]) -> None:
        data = load_factions()
        target_idx = None
        for i, rec in enumerate(data.get("factions", [])):
            try:
                if _canon_server_key(rec.get("server", "")) == _canon_server_key(fx.get("server", "")) and _canon_db_key(rec.get("name", "")) == _canon_db_key(fx.get("name", "")):
                    target_idx = i
                    break
                if int(rec.get("role_id") or 0) > 0 and int(fx.get("role_id") or 0) > 0 and int(rec.get("role_id")) == int(fx.get("role_id")):
                    target_idx = i
                    break
            except Exception:
                continue
        if target_idx is None:
            data.setdefault("factions", []).append(fx)
        else:
            data["factions"][target_idx] = fx
        save_factions(data)

    async def _leader_faction_autocomplete(self, interaction: discord.Interaction, current: str):
        data = load_factions()
        led = factions_led_by(data, getattr(interaction.user, "id", 0))
        chosen_server = None
        try:
            ns = getattr(interaction, "namespace", None)
            if ns and hasattr(ns, "server"):
                chosen_server = getattr(ns, "server")
        except Exception:
            pass
        names = []
        for f in led:
            if chosen_server and _canon_server_key(f.get("server","")) != _canon_server_key(chosen_server):
                continue
            nm = f.get("name")
            if nm:
                names.append(nm)
        names = sorted({*names})
        cur = (current or "").strip().lower()
        ranked = [n for n in names if not cur or n.lower().startswith(cur) or cur in n.lower()]
        return [app_commands.Choice(name=n, value=n) for n in ranked[:25]]

    async def _leader_server_autocomplete(self, interaction: discord.Interaction, current: str):
        data = load_factions()
        led = factions_led_by(data, getattr(interaction.user, "id", 0))
        keys = sorted({_canon_server_key(f.get("server","")) for f in led if f.get("server")})
        reg = getattr(self.bot, "registry", None)
        items = []
        for k in keys:
            disp = None
            if reg and reg.get(k):
                disp = getattr(reg.get(k), "display_name", k)
            items.append((k, disp or k))
        cur = (current or "").strip().lower()
        ranked = [(k, d) for (k, d) in items if not cur or d.lower().startswith(cur) or cur in d.lower() or k.startswith(cur)]
        return [app_commands.Choice(name=d, value=k) for (k, d) in ranked[:25]]

    def _leader_pick_faction(self, user_id: int, faction: Optional[str], server_key: Optional[str]) -> Optional[Dict[str, Any]]:
        data = load_factions()
        led = factions_led_by(data, user_id)
        cand = []
        for f in led:
            if faction and _canon_db_key(f.get("name","")) != _canon_db_key(faction):
                continue
            if server_key and _canon_server_key(f.get("server","")) != _canon_server_key(server_key):
                continue
            cand.append(f)
        if len(cand) == 1:
            return cand[0]
        if not cand and faction:
            for f in led:
                if _canon_db_key(f.get("name","")) == _canon_db_key(faction):
                    cand.append(f)
        return cand[0] if len(cand) == 1 else None

    async def _sync_role_and_json(self, guild: discord.Guild, fx: Dict[str, Any]) -> Optional[discord.Role]:
        desired_name = fx.get("name") or ""
        desired_color_val = normalize_hex_color(fx.get("role_color")) if fx.get("role_color") else None
        role = None
        rid = int(fx.get("role_id") or 0)
        if rid:
            role = guild.get_role(rid)
        if role is None:
            for r in guild.roles:
                if (r.name or "").strip().lower() == desired_name.strip().lower():
                    role = r
                    break
        role = await ensure_faction_role(guild, desired_name, desired_color_val, None, reason=f"Sync role for '{desired_name}'")
        fx["role_id"] = int(role.id)
        fx["role_name"] = role.name
        fx["role_color"] = f"#{role.color.value:06X}"
        fx.setdefault("double_fp", bool(fx.get("double_fp")))  # preserve any existing setting
        fx["updated_at"] = now_iso()
        self._upsert_fx(fx)
        return role

    def _must_be_leader(self, interaction: discord.Interaction, fx: Optional[dict]) -> bool:
        if not fx:
            return False
        try:
            return int(fx.get("leader_id", 0)) == int(getattr(interaction.user, "id", 0))
        except Exception:
            return False

    async def _killfeed_poll_loop(self):
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            try:
                cursor = self.db.get_killfeed_cursor()
                if not os.path.exists(KILLFEED_JSON):
                    await asyncio.sleep(10)
                    continue
                with open(KILLFEED_JSON, "r", encoding="utf-8") as f:
                    events = json.load(f) or []
                if cursor < len(events):
                    batch = events[cursor:]
                    for ev in batch:
                        attacker = normalize_name(ev.get("attacker") or "")
                        victim = normalize_name(ev.get("victim") or "")
                        server = ev.get("server") or ""
                        evt_ts = ev.get("created_at") or ev.get("timestamp") or ev.get("time")
                        if attacker and victim and server:
                            await self._process_kill(attacker, victim, server, created_at_iso=evt_ts, silent=False, ev_extra=ev)
                        else:
                            print(f"[FP][DEBUG] Kill event skipped (missing fields): attacker='{attacker}' victim='{victim}' server='{server}'")
                        cursor += 1
                    self.db.set_killfeed_cursor(cursor)
            except Exception as e:
                print(f"[FP] Killfeed poll error: {type(e).__name__}: {e}")
            await asyncio.sleep(10)

    def _current_links_set(self) -> Set[Tuple[str, str, int]]:
        out: Set[Tuple[str, str, int]] = set()
        data = load_linked_players()
        for gid, g in (data.get("guilds", {}) or {}).items():
            for p in g.get("players", []) or []:
                did = p.get("discord_id")
                if not did:
                    continue
                for lk in p.get("links", []) or []:
                    sk = _canon_server_key(lk.get("server_key", ""))
                    gt = _normalize_gamertag(lk.get("gamertag", ""))
                    if sk and gt:
                        out.add((sk, gt, int(did)))
        return out

    async def _linked_players_watch_loop(self):
        await self.bot.wait_until_ready()
        try:
            self._links_seen = self._current_links_set()
        except Exception:
            self._links_seen = set()
        while not self.bot.is_closed():
            try:
                curr = self._current_links_set()
                new_links = curr - self._links_seen
                for sk_norm, gt_norm, did in list(new_links)[:50]:
                    server_key = None
                    reg = getattr(self.bot, "registry", None)
                    if reg:
                        for s in reg.list():
                            if _canon_server_key(s.key) == sk_norm:
                                server_key = s.key
                                break
                    server_key = server_key or sk_norm
                    try:
                        await self._auto_backfill_for_link(server_key, gt_norm, did)
                    except Exception as e:
                        print(f"[FP] auto-backfill link failed for {gt_norm}@{server_key}: {e}")
                self._links_seen = curr
            except Exception as e:
                print(f"[FP] link watch error: {type(e).__name__}: {e}")
            await asyncio.sleep(60)

    async def _auto_backfill_for_link(self, server_key: str, gamertag_norm: str, discord_id: int):
        if not os.path.exists(KILLFEED_JSON):
            return
        server_disp = server_display_from_key(self.bot, server_key)
        try:
            with open(KILLFEED_JSON, "r", encoding="utf-8") as f:
                events = json.load(f) or []
        except Exception:
            return
        fixed = 0
        inserted = 0
        for ev in events:
            attacker = normalize_name(ev.get("attacker") or "")
            if _normalize_gamertag(attacker) != gamertag_norm:
                continue
            victim = normalize_name(ev.get("victim") or "")
            ts = ev.get("created_at") or ev.get("timestamp") or ev.get("time")
            if not attacker or not victim or not ts:
                continue
            row = self.db.get_kill_event_row(server_key, _safe_iso(ts), attacker, victim)
            if row:
                row_id, existing_kid = row
                if (existing_kid is None) or (int(existing_kid) == 0):
                    if self.db.update_killer_id_if_missing(row_id, int(discord_id)):
                        fixed += 1
                continue
            try:
                await self._process_kill(attacker, victim, server_disp, created_at_iso=ts, silent=True, ev_extra=ev)
                inserted += 1
            except Exception:
                continue
        if fixed or inserted:
            print(f"[FP] Link auto-backfill for {gamertag_norm}@{server_key}: fixed_killer_id={fixed}, inserted={inserted}")

    def _current_week_reset_key_for_event(self, created_at_iso: Optional[str] = None) -> str:
        try:
            dt = self.db._parse_iso(_safe_iso(created_at_iso))
            dt_c = dt.astimezone(TZ_CENTRAL)
        except Exception:
            dt_c = datetime.now(TZ_CENTRAL)
        today_start = dt_c.replace(hour=0, minute=0, second=0, microsecond=0)
        this_monday = today_start - timedelta(days=today_start.weekday())
        return this_monday.strftime("%Y-%m-%d")

    def _current_week_window_for_event(self, created_at_iso: Optional[str] = None) -> Tuple[str, str]:
        try:
            dt = self.db._parse_iso(_safe_iso(created_at_iso))
            now_c = dt.astimezone(TZ_CENTRAL)
        except Exception:
            now_c = datetime.now(TZ_CENTRAL)
        today_start = now_c.replace(hour=0, minute=0, second=0, microsecond=0)
        this_monday = today_start - timedelta(days=today_start.weekday())
        last_monday = this_monday - timedelta(days=7)
        return last_monday.astimezone(timezone.utc).isoformat(), this_monday.astimezone(timezone.utc).isoformat()

    def _top_rival_for_faction_in_window(self, server_key: str, faction_name: str, week_start_iso: str, week_end_iso: str) -> Optional[str]:
        try:
            fid = self.db._get_or_create_faction_id(faction_name, server_key)
            c = self.db.conn.cursor()
            c.execute(f"""
                SELECT victim_faction_id, COUNT(1) AS c
                FROM kill_logs
                WHERE {_sql_norm_server('server_key')}=?
                  AND created_at >= ?
                  AND created_at < ?
                  AND killer_faction_id=?
                  AND victim_faction_id IS NOT NULL
                  AND killer_faction_id != victim_faction_id
                GROUP BY victim_faction_id
                ORDER BY c DESC, victim_faction_id ASC
                LIMIT 1
            """, (_canon_server_key(server_key), week_start_iso, week_end_iso, int(fid)))
            row = c.fetchone()
            if not row or not row[0]:
                return None
            c.execute("SELECT name FROM factions WHERE id=?", (int(row[0]),))
            hit = c.fetchone()
            return str(hit[0]) if hit and hit[0] else None
        except Exception:
            return None

    def _is_current_weekly_rival_pair(self, server_key: str, killer_faction_name: str, victim_faction_name: Optional[str], created_at_iso: Optional[str] = None) -> bool:
        if not killer_faction_name or not victim_faction_name:
            return False
        sk = (server_key or "").strip().lower()
        killer_key = _canon_db_key(killer_faction_name)
        victim_key = _canon_db_key(victim_faction_name)
        reset_key = self._current_week_reset_key_for_event(created_at_iso)

        if reset_key == WEEKLY_RIVALS_FIRST_WEEK_RESET_KEY:
            for left_name, right_name in WEEKLY_RIVALS_FIRST_WEEK_PAIRS.get(sk, []):
                left_key = _canon_db_key(left_name)
                right_key = _canon_db_key(right_name)
                if {killer_key, victim_key} == {left_key, right_key}:
                    return True
            return False

        week_start_iso, week_end_iso = self._current_week_window_for_event(created_at_iso)
        killer_top = self._top_rival_for_faction_in_window(sk, killer_faction_name, week_start_iso, week_end_iso)
        if killer_top and _canon_db_key(killer_top) == victim_key:
            return True
        victim_top = self._top_rival_for_faction_in_window(sk, victim_faction_name, week_start_iso, week_end_iso)
        if victim_top and _canon_db_key(victim_top) == killer_key:
            return True
        return False

    async def _process_kill(self, attacker: str, victim: str, server_display: str, created_at_iso: Optional[str] = None, silent: bool = False, ev_extra: Optional[Dict[str, Any]] = None):
        # Resolve server_key robustly from server_display or raw key
        server_key = None
        reg = getattr(self.bot, "registry", None)
        s_disp_low = (server_display or "").strip().lower()
        if reg:
            # First pass: exact key or display match
            for s in reg.list():
                key_low = (s.key or "").strip().lower()
                disp_low = (s.display_name or "").strip().lower()
                if s_disp_low == key_low or s_disp_low == disp_low:
                    server_key = s.key
                    break
            # Second pass: substring / fuzzy match
            if not server_key:
                for s in reg.list():
                    key_low = (s.key or "").strip().lower()
                    disp_low = (s.display_name or "").strip().lower()
                    if disp_low and disp_low in s_disp_low:
                        server_key = s.key
                        break
                    if key_low and key_low in s_disp_low:
                        server_key = s.key
                        break
        # If registry is missing or match failed but the display already looks like a key, fall back to it
        if not server_key:
            # Try canonical family mapping
            fam = _canon_key_strict_or_family(server_display)
            if fam:
                server_key = fam
            else:
                # Last-resort: accept the raw display as the key so we don't silently drop kills
                server_key = server_display.strip()
        if not server_key:
            print(f"[FP][DEBUG] _process_kill: unknown server_display='{server_display}' — kill skipped")
            return

        killer_fx, killer_id, killer_disp = self._match_player(server_key, attacker)
        victim_fx, victim_id, victim_disp = self._match_player(server_key, victim)

        guild_hint_id = self.bot.guilds[0].id if self.bot.guilds else None
        if not killer_fx:
            fx2, uid2, disp2 = _match_player_via_links(server_key, attacker, guild_hint_id)
            if fx2 and uid2:
                killer_fx, killer_id, killer_disp = fx2, uid2, disp2
            elif uid2:
                killer_id = uid2
                killer_disp = disp2

        if not victim_fx:
            fxv, uidv, dispv = _match_player_via_links(server_key, victim, guild_hint_id)
            if fxv and uidv:
                victim_fx, victim_id, victim_disp = fxv, uidv, dispv

        # If we still can't resolve a killer faction, log why and bail
        if not killer_fx:
            print(f"[FP][DEBUG] _process_kill: no killer faction for attacker='{attacker}' on server_key='{server_key}' — kill skipped")
            return

        if victim_fx and killer_fx.get("name", "").strip().lower() == victim_fx.get("name", "").strip().lower():
            print(f"[FP][DEBUG] _process_kill: same faction killer='{attacker}' victim='{victim}' on server_key='{server_key}' — kill skipped")
            return

        # Dedupe logic additions
        event_iso = _safe_iso(created_at_iso)
        try:
            ev_sec = self.db._parse_iso(event_iso).replace(microsecond=0).isoformat()
        except Exception:
            ev_sec = event_iso.split(".")[0]
        dedupe_key = (_canon_server_key(server_key),
                      normalize_name(attacker).lower(),
                      normalize_name(victim).lower(),
                      ev_sec)
        self._dedupe_prune()
        now_ts = time.time()
        if dedupe_key in self._recent_kill_keys and (now_ts - self._recent_kill_keys[dedupe_key]) < self._recent_kill_window_s:
            print(f"[FP][DEBUG] _process_kill: in-memory dedupe suppressed duplicate kill attacker='{attacker}' victim='{victim}' at '{ev_sec}' on '{server_key}'")
            return
        self._recent_kill_keys[dedupe_key] = now_ts

        if self.db.get_kill_event_row(server_key, event_iso, attacker, victim):
            print(f"[FP][DEBUG] _process_kill: DB dedupe suppressed existing kill attacker='{attacker}' victim='{victim}' at '{event_iso}' on '{server_key}'")
            return

        killer_fx_name = killer_fx.get("name", "")
        victim_fx_name = victim_fx.get("name") if victim_fx else None
        g = find_guild_by_role_id(self.bot, int(killer_fx.get("role_id", 0)))
        if not g:
            print(f"[FP][DEBUG] _process_kill: no guild found for role_id={killer_fx.get('role_id')} (server_key='{server_key}') — kill logged without embed")
        server_disp = server_display_from_key(self.bot, server_key)
        details = self._build_kill_details(server_disp, ev_extra)
        is_rival_kill = self._is_current_weekly_rival_pair(server_key, killer_fx_name, victim_fx_name, event_iso)
        # Feed JSON-based permanent double FP flag into DB calculation
        details["double_fp"] = faction_has_double_fp(killer_fx)
        details["is_rival_kill"] = bool(is_rival_kill)
        details["rival_faction"] = victim_fx_name
        details["fp_award"] = 50 if is_rival_kill else (20 if faction_has_double_fp(killer_fx) else 10)
        details["rival_penalty"] = 50 if is_rival_kill and victim_fx_name else 0

        inserted, ((killer_season, killer_all), (fx_season, fx_all)) = await self.db.log_kill_and_award(
            killer_fx_name, server_key, killer_id, killer_disp, victim_fx_name, victim_id, victim_disp,
            created_at_iso=event_iso, details=details
        )

        if not inserted:
            print(f"[FP][DEBUG] _process_kill: log_kill_and_award deduped/ignored kill attacker='{attacker}' victim='{victim}' at '{event_iso}' on '{server_key}'")
            return
        print(f"[FP][DEBUG] _process_kill: kill logged attacker='{attacker}' victim='{victim}' server_key='{server_key}' killer_fx='{killer_fx_name}'")

        if silent or not g:
            return

        try:
            ensure_faction_json_entry_for_server(g, killer_fx_name, server_key)
        except Exception:
            pass
        role_mention = role_mention_from_fx(g, killer_fx)
        when = now_central_str()
        emb = card_embed(f"🟢 FP Added — {server_key}", discord.Color.brand_green())
        award_text = "**+50 FP (Weekly Rival Kill)**" if details.get("is_rival_kill") else ("**+20 FP (Permanent Double FP)**" if faction_has_double_fp(killer_fx) else "**+10 FP**")
        lines = [
            kv("Server", f"`{server_key}` • {server_disp}"),
            kv("Faction", role_mention or f"__{killer_fx_name}__"),
            kv("Killer", f"{(f'<@{killer_id}>' if killer_id else killer_disp)}"),
            kv("Victim", f"{(f'<@{victim_id}>' if victim_id else victim_disp)}"),
            kv("Award", award_text),
            kv("Rival Penalty", f"**-50 FP** to __{victim_fx_name}__") if details.get("rival_penalty") else kv("Rival Penalty", "None"),
            kv("Killer Kills", f"Season **{killer_season}** • All-Time **{killer_all}**"),
            kv("Faction Kills", f"Season **{fx_season}** • All-Time **{fx_all}**"),
            kv("Timestamp", when),
        ]
        if details.get("zone") or details.get("grid"):
            lines.insert(5, kv("Location", f"{details.get('zone') or 'Unknown'} • Grid {details.get('grid') or '---'}"))
        emb.description = "\n".join(lines)
        try:
            log_ch = await resolve_kill_log_channel(self.bot, g, server_key, g.system_channel or (g.text_channels[0] if g.text_channels else None))
            await log_ch.send(embed=emb)
        except Exception as e:
            print(f"[FP][DEBUG] _process_kill: failed to send embed for kill: {e}")

    @commands.Cog.listener()
    async def on_killfeed_event(self, event: Dict[str, Any]):
        attacker = normalize_name(event.get("attacker") or "")
        victim = normalize_name(event.get("victim") or "")
        server_name = event.get("server") or ""
        evt_ts = event.get("created_at") or event.get("timestamp") or event.get("time")
        if not attacker or not victim or not server_name:
            print(f"[FP][DEBUG] on_killfeed_event: missing fields attacker='{attacker}' victim='{victim}' server='{server_name}'")
            return
        try:
            await self._process_kill(attacker, victim, server_name, created_at_iso=evt_ts, silent=False, ev_extra=event)
        except Exception as e:
            print(f"[FP] on_killfeed_event failed: {e}")

    @app_commands.command(
        name="manage_faction",
        description="Leaders: manage members or transfer leadership."
    )
    @app_commands.autocomplete(server=server_autocomplete)
    @app_commands.describe(
        server="Server key or name (needed if you lead more than one)",
        faction="Faction (optional if unambiguous)",
        action="Choose an action",
        data="Members: 'add @A @B' or 'remove @A'. Transfer: '@NewLeader'"
    )
    @app_commands.choices(action=[
        app_commands.Choice(name="Manage Members", value="members"),
        app_commands.Choice(name="Transfer Leader", value="transfer"),
    ])
    @app_commands.autocomplete(server=_leader_server_autocomplete, faction=_leader_faction_autocomplete)
    async def manage_faction(
        self,
        interaction: discord.Interaction,
        server: Optional[str],
        faction: Optional[str],
        action: app_commands.Choice[str],
        data: str,
    ):
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.followup.send("❌ Run this inside a server.", ephemeral=True)
            return
        server_key = None
        if server:
            server_key, _ = self._normalize_server_input(server)
        fx = self._leader_pick_faction(getattr(interaction.user, "id", 0), faction, server_key)
        if not fx or not self._must_be_leader(interaction, fx):
            await interaction.followup.send("❌ You must be the leader of the target faction. If you lead more than one, set server and faction.", ephemeral=True)
            return
        server_key = server_key or str(fx.get("server") or "")
        guild = interaction.guild
        role = await self._sync_role_and_json(guild, fx)
        def parse_user_tokens(s: str) -> List[int]:
            ids: List[int] = []
            for m in MENTION_RE.findall(s or ""):
                try:
                    ids.append(int(m))
                except Exception:
                    pass
            for tok in re.split(r"[\s,]+", s or ""):
                t = tok.strip()
                if t and t.isdigit():
                    try:
                        ids.append(int(t))
                    except Exception:
                        pass
            out: List[int] = []
            seen = set()
            for i in ids:
                if i not in seen:
                    seen.add(i)
                    out.append(i)
            return out[:25]
        def get_member_by_any(id_or_name: str) -> Optional[discord.Member]:
            m = MENTION_RE.search(id_or_name or "")
            if m:
                hit = guild.get_member(int(m.group(1)))
                if hit:
                    return hit
            if id_or_name and id_or_name.isdigit():
                hit = guild.get_member(int(id_or_name))
                if hit:
                    return hit
            nm = normalize_name(id_or_name)
            if nm:
                for mem in guild.members:
                    if normalize_name(mem.display_name).lower() == nm.lower():
                        return mem
            return None
        mode = (action.value or "").lower()
        results: List[str] = []
        if mode == "members":
            parts = (data or "").strip().split(None, 1)
            if len(parts) < 2 or parts[0].lower() not in ("add", "remove"):
                await interaction.followup.send("❌ Members usage: add @A @B  OR  remove @A @B", ephemeral=True)
                return
            op, rest = parts[0].lower(), parts[1]
            ids = parse_user_tokens(rest)
            if not ids:
                for tok in re.split(r"[\s,]+", rest or ""):
                    m = get_member_by_any(tok)
                    if m:
                        ids.append(m.id)
                ids = list(dict.fromkeys(ids))
            if not ids:
                await interaction.followup.send("❌ No valid users found.", ephemeral=True)
                return
            members = [guild.get_member(i) for i in ids]
            members = [m for m in members if m]
            if not members:
                await interaction.followup.send("❌ Could not resolve any of those users in this server.", ephemeral=True)
                return
            if op == "add":
                add_members_to_faction_json(fx, members)
                failed: List[str] = []
                if role:
                    for m in members:
                        try:
                            if role not in m.roles:
                                await m.add_roles(role, reason=f"Added to faction '{fx.get('name')}'")
                        except Exception:
                            failed.append(m.mention)
                self._upsert_fx(fx)
                ok = [m.mention for m in members if m.mention not in failed]
                results.append(f"✅ Added: {' '.join(ok) if ok else '(none)'}")
                if failed:
                    results.append(f"⚠️ Failed to assign role to: {' '.join(failed)}")
            else:
                remove_members_from_faction_json(fx, [m.id for m in members])
                failed_r: List[str] = []
                if role:
                    for m in members:
                        try:
                            if role in m.roles:
                                await m.remove_roles(role, reason=f"Removed from faction '{fx.get('name')}'")
                        except Exception:
                            failed_r.append(m.mention)
                self._upsert_fx(fx)
                okr = [m.mention for m in members if m.mention not in failed_r]
                results.append(f"✅ Removed: {' '.join(okr) if okr else '(none)'}")
                if failed_r:
                    results.append(f"⚠️ Failed to remove role from: {' '.join(failed_r)}")
        elif mode == "transfer":
            target_ids = parse_user_tokens(data or "")
            target: Optional[discord.Member] = None
            if target_ids:
                target = guild.get_member(target_ids[0])
            if not target:
                target = get_member_by_any(data or "")
            if not target:
                await interaction.followup.send("❌ Provide the new leader (mention/ID/name).", ephemeral=True)
                return
            old_id = int(fx.get("leader_id") or 0)
            old_name = fx.get("leader_name") or ""
            fx["leader_id"] = int(target.id)
            fx["leader_name"] = target.display_name
            if old_id:
                if not any(int(m.get("id", 0)) == old_id for m in fx.get("members", []) if isinstance(m, dict)):
                    fx.setdefault("members", []).append({"id": old_id, "name": old_name or f"<@{old_id}>"})
            fx["members"] = [m for m in fx.get("members", []) if int(m.get("id", 0)) != int(target.id)]
            fx["updated_at"] = now_iso()
            self._upsert_fx(fx)
            try:
                if role and role not in target.roles:
                    await target.add_roles(role, reason=f"Became leader of '{fx.get('name')}'")
            except Exception:
                pass
            results.append(f"✅ Transferred leadership to {target.mention}")
        else:
            await interaction.followup.send("❌ Unknown action.", ephemeral=True)
            return
        await interaction.followup.send("\n".join(results) if results else "✅ Done.", ephemeral=True)

    @app_commands.command(name='log_raid', description='Log a raid for your faction and post a proof clip.')
    @app_commands.autocomplete(server=server_autocomplete)
    @app_commands.describe(
        server="Server key or display (required if you lead multiple factions)",
        base="Base type",
        video="Upload a video clip as proof (required)",
    )
    @app_commands.choices(base=[
        app_commands.Choice(name="Custom Base (75 FP)", value="custom75"),
        app_commands.Choice(name="Player Built Base (50 FP)", value="pbb50"),
    ])
    async def log_raid(self, interaction: discord.Interaction, base: app_commands.Choice[str], video: discord.Attachment, server: str):
        await interaction.response.defer(ephemeral=True)
        if not isinstance(video, discord.Attachment):
            await interaction.followup.send("Please attach a video file.", ephemeral=True)
            return
        if not (video.content_type or "").lower().startswith("video/"):
            await interaction.followup.send("Invalid file type. Upload a video file.", ephemeral=True)
            return
        server_key, server_label = self._normalize_server_input(server)
        if not server_key:
            await interaction.followup.send("Server is required. Choose from the autocomplete list.", ephemeral=True)
            return
        data = load_factions()
        member_id = int(getattr(interaction.user, "id", 0))
        candidates = [f for f in factions_for_member(data, member_id) if _canon_server_key(f.get("server","")) == _canon_server_key(server_key)]
        if not candidates:
            await interaction.followup.send("You must be in a registered faction on that server to log a raid.", ephemeral=True)
            return
        fx = None
        try:
            member_role_ids = {int(r.id) for r in (interaction.user.roles or [])}
            for f in candidates:
                rid = int(f.get("role_id") or 0)
                if rid and rid in member_role_ids:
                    fx = f
                    break
        except Exception:
            fx = None
        if fx is None:
            fx = candidates[0]
        base_value = getattr(base, "value", None) or str(base)
        base_label = getattr(base, "name", None) or base_value
        try:
            guild = interaction.guild
            fallback = interaction.channel
            log_ch = await resolve_fp_log_channel(guild, server_key, fallback)
        except Exception:
            log_ch = interaction.channel
        role_color = discord.Color.orange()
        try:
            role = guild.get_role(int(fx.get("role_id", 0))) if guild else None
            if role and role.color and role.color.value != 0:
                role_color = role.color
            elif fx.get("role_color"):
                try:
                    role_color = discord.Color(int(str(fx["role_color"]).replace("#",""), 16))
                except Exception:
                    pass
        except Exception:
            pass
        server_display = server_label or server_key
        base_value_norm = (getattr(base, "value", None) or str(base) or "").lower()
        if base_value_norm in ("custom75", "custom", "custom_base"):
            base_fp = 75
        elif base_value_norm in ("pbb50", "player", "player_built"):
            base_fp = 50
        else:
            base_fp = 25

        has_double = faction_has_double_fp(fx)
        fp_awarded = base_fp * 2 if has_double else base_fp

        role_mention = role_mention_from_fx(guild, fx) or fx.get("name","")
        emb = card_embed(f"Raid Logged — {server_display}", role_color, author=interaction.user)
        try:
            mult_enabled, mult_val = self.db.global_multiplier_status()
        except Exception:
            mult_enabled, mult_val = (False, 1.0)
        shown_award = int(round(fp_awarded * (mult_val if mult_enabled and float(mult_val) != 1.0 else 1.0)))
        if mult_enabled and float(mult_val) != 1.0:
            award_text = f"+{shown_award} FP (x{int(mult_val)} multiplier)"
        else:
            award_text = f"+{fp_awarded} FP"
        if has_double:
            award_text += " • Permanent Double FP"
        lbl = str(base_label or '')
        base_type_text = lbl if ('fp' in lbl.lower()) else f"{lbl} ({base_fp} FP)"
        emb.description = (
            f"{kv('Faction', role_mention)}\n"
            f"{kv('Server', server_display)}\n"
            f"{kv('Base Type', base_type_text)}\n"
            f"{kv('Award', award_text)}\n"
        )
        _video_file = None
        try:
            _video_file = await video.to_file(filename=video.filename)
            msg = await log_ch.send(embed=emb, file=_video_file)
        except Exception:
            msg = await log_ch.send(embed=emb)
        season_count, all_count = await self.db.insert_raid_log(
            fx.get('name',''), server_key, base_value,
            message_id=getattr(msg, 'id', 0), channel_id=getattr(log_ch, 'id', 0),
            override_fp=fp_awarded
        )
        try:
            raid_totals_txt = f"Season {season_count} • All-Time {all_count}"
            emb.description += (
                f"{kv('Raid Totals', raid_totals_txt)}\n"
                f"{kv('Timestamp', now_central_str())}"
            )
            await msg.edit(embed=emb)
        except Exception:
            pass
        conf = card_embed("FP Adjusted", discord.Color.green(), author=interaction.user)
        conf.description = (
            f"{kv('Faction', fx.get('name',''))}\n"
            f"{kv('Server', server_display)}\n"
            f"{kv('Totals Now', f'Season {season_count} • All-Time {all_count}') }\n"
            f"{kv('Timestamp', now_central_str())}"
        )
        await interaction.followup.send(embed=conf, ephemeral=True)

    @app_commands.command(
        name="admin_manage_faction",
        description="Admin: manage any faction (add/remove members, rename, color, flag).",    )
    @app_commands.default_permissions(manage_guild=True)
    @requires_admin_role()
    @app_commands.describe(
        server="Server key or display name (recommended to avoid ambiguity)",
        faction="Faction name (autocomplete; if multiple servers use 'server' too)",
        add1="Member to add", add2="Member to add", add3="Member to add", add4="Member to add", add5="Member to add",
        add6="Member to add", add7="Member to add", add8="Member to add", add9="Member to add", add10="Member to add",
        remove1="Member to remove", remove2="Member to remove", remove3="Member to remove", remove4="Member to remove", remove5="Member to remove",
        remove6="Member to remove", remove7="Member to remove", remove8="Member to remove", remove9="Member to remove", remove10="Member to remove",
        new_name="Rename this faction to",
        color="Role color (hex like #FFAA00 or common name (red, blue, ...))",
        flag="Role icon image (updates the faction flag/logo)"
    )
    @app_commands.autocomplete(server=server_autocomplete, faction=faction_autocomplete_by_server)
    async def admin_manage_faction(
        self,
        interaction: discord.Interaction,
        server: Optional[str] = None,
        faction: Optional[str] = None,
        add1: Optional[discord.Member] = None, add2: Optional[discord.Member] = None, add3: Optional[discord.Member] = None,
        add4: Optional[discord.Member] = None, add5: Optional[discord.Member] = None, add6: Optional[discord.Member] = None,
        add7: Optional[discord.Member] = None, add8: Optional[discord.Member] = None, add9: Optional[discord.Member] = None,
        add10: Optional[discord.Member] = None,
        remove1: Optional[discord.Member] = None, remove2: Optional[discord.Member] = None, remove3: Optional[discord.Member] = None,
        remove4: Optional[discord.Member] = None, remove5: Optional[discord.Member] = None, remove6: Optional[discord.Member] = None,
        remove7: Optional[discord.Member] = None, remove8: Optional[discord.Member] = None, remove9: Optional[discord.Member] = None,
        remove10: Optional[discord.Member] = None,
        new_name: Optional[str] = None,
        color: Optional[str] = None,
        flag: Optional[discord.Attachment] = None
    ):
        if not isinstance(interaction.user, discord.Member) or not user_is_admin(interaction.user):
            emb = card_embed("❌ Permission Denied", discord.Color.red(), interaction.user)
            emb.description = "You need Manage Server permission."
            await interaction.response.send_message(embed=emb, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not interaction.guild:
            await interaction.followup.send("❌ Run this inside a server.", ephemeral=True)
            return
        guild = interaction.guild
        server_key = None
        server_disp = None
        if server:
            server_key, server_disp = self._normalize_server_input(server)
        fx = self._admin_pick_faction(faction, server_key)
        if not fx:
            tip = "Provide both faction and server to disambiguate." if faction and not server_key else "Check the name/server."
            await interaction.followup.send(f"❌ Could not find a unique faction match. {tip}", ephemeral=True)
            return
        server_key = server_key or str(fx.get("server") or "")
        server_disp = server_disp or server_display_from_key(self.bot, server_key)
        adds = [m for m in [add1, add2, add3, add4, add5, add6, add7, add8, add9, add10] if m]
        rems = [m for m in [remove1, remove2, remove3, remove4, remove5, remove6, remove7, remove8, remove9, remove10] if m]
        new_name = (new_name or "").strip()
        want_color_val = None
        if color is not None:
            want_color_val = normalize_hex_color(color)
            if want_color_val is None:
                await interaction.followup.send("❌ Invalid color. Use hex like #FFAA00 or a common name (red, blue, green, ...).", ephemeral=True)
                return
        if not (adds or rems or new_name or (want_color_val is not None) or flag):
            await interaction.followup.send("ℹ️ Nothing to do. Provide members to add/remove, a new_name, color, and/or flag.", ephemeral=True)
            return
        results: List[str] = []
        role = await self._sync_role_and_json(guild, fx)
        if adds:
            add_members_to_faction_json(fx, adds)
            failed_add: List[str] = []
            if role:
                for m in adds:
                    try:
                        if role not in m.roles:
                            await m.add_roles(role, reason=f"Added to faction '{fx.get('name')}'")
                    except Exception:
                        failed_add.append(m.mention)
            self._upsert_fx(fx)
            ok_add = [m.mention for m in adds if m.mention not in failed_add]
            results.append(f"✅ Added: {' '.join(ok_add) if ok_add else '(none)'}")
            if failed_add:
                results.append(f"⚠️ Failed to assign role to: {' '.join(failed_add)}")
        if rems:
            remove_members_from_faction_json(fx, [m.id for m in rems])
            failed_rem: List[str] = []
            if role:
                for m in rems:
                    try:
                        if role in m.roles:
                            await m.remove_roles(role, reason=f"Removed from faction '{fx.get('name')}'")
                    except Exception:
                        failed_rem.append(m.mention)
                self._upsert_fx(fx)
            ok_rem = [m.mention for m in rems if m.mention not in failed_rem]
            results.append(f"✅ Removed: {' '.join(ok_rem) if ok_rem else '(none)'}")
            if failed_rem:
                results.append(f"⚠️ Failed to remove role from: {' '.join(failed_rem)}")
        if new_name:
            data = load_factions()
            if get_faction_entry(data, new_name, server_key):
                await interaction.followup.send(f"❌ A faction named '{new_name}' already exists on {server_disp}.", ephemeral=True)
                return
            old_name = fx.get("name", "")
            role = await self._sync_role_and_json(guild, fx)
            try:
                if role and role.name != new_name:
                    await role.edit(name=new_name, reason=f"Faction rename: {old_name} -> {new_name}")
            except Exception as e:
                await interaction.followup.send(f"⚠️ Role rename failed: {e}", ephemeral=True)
                return
            fx["name"] = new_name
            fx["role_name"] = new_name
            fx["updated_at"] = now_iso()
            self._upsert_fx(fx)
            try:
                self.db.rename_faction(old_name, server_key, new_name)  # if implemented
            except Exception:
                pass
            role = await self._sync_role_and_json(guild, fx)
            results.append(f"✅ Renamed to **{new_name}** (role id `{role.id}`)" if role else f"✅ Renamed to **{new_name}**")
        if want_color_val is not None:
            role = await self._sync_role_and_json(guild, fx)
            try:
                if role and role.color.value != want_color_val:
                    await role.edit(color=discord.Color(want_color_val), reason=f"Faction color update: {fx.get('name')}")
            except Exception as e:
                await interaction.followup.send(f"⚠️ Failed to update role color: {e}", ephemeral=True)
                return
            fx["role_color"] = f"#{want_color_val:06X}"
            fx["updated_at"] = now_iso()
            self._upsert_fx(fx)
            results.append(f"✅ Updated color to `#{want_color_val:06X}`")
        if flag is not None:
            current_color_val = normalize_hex_color(fx.get("role_color")) if fx.get("role_color") else None
            try:
                role = await ensure_faction_role(
                    guild,
                    name=fx.get("name", ""),
                    color_value=current_color_val,
                    icon_attachment=flag,
                    reason=f"Faction flag update: {fx.get('name')}"
                )
            except Exception as e:
                await interaction.followup.send(f"⚠️ Failed to update role icon: {e}", ephemeral=True)
                return
            fx["role_id"] = int(role.id)
            fx["role_name"] = role.name
            fx["role_color"] = f"#{role.color.value:06X}"
            fx["updated_at"] = now_iso()
            self._upsert_fx(fx)
            results.append("✅ Updated faction flag (role icon)")
        out = "\n".join(results) if results else f"✅ No changes needed for {fx.get('name')} on {server_disp or server_key}."
        await interaction.followup.send(embed=None, content=out, ephemeral=True)

    @app_commands.command(
        name="admin_fp_multiplier",
        description="Admin: globally multiply all FP earnings until turned off.",    )
    @app_commands.default_permissions(manage_guild=True)
    @requires_admin_role()
    @app_commands.describe(
        state="Turn the FP multiplier 'on' or 'off'",
        multiplier="When 'on', multiply all FP by this number (e.g., 2 for x2, 3 for x3). Optional if already set."
    )
    @app_commands.choices(state=[
        app_commands.Choice(name="On", value="on"),
        app_commands.Choice(name="Off", value="off"),
    ])
    async def admin_fp_multiplier(
        self,
        interaction: discord.Interaction,
        state: app_commands.Choice[str],
        multiplier: Optional[float] = None,
    ):
        if not isinstance(interaction.user, discord.Member) or not user_is_admin(interaction.user):
            emb = card_embed("❌ Permission Denied", discord.Color.red(), interaction.user)
            emb.description = "You need Manage Server permission."
            await interaction.response.send_message(embed=emb, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        prev_enabled, prev_mult = self.db.global_multiplier_status()
        if state.value == "off":
            _enabled, _mult = self.db.set_global_multiplier(False, prev_mult)
            emb = card_embed("🛑 Global FP Multiplier Disabled", discord.Color.red(), interaction.user)
            emb.description = (
                f"{kv('Previous', ('ON' if prev_enabled else 'OFF') + f' • x{prev_mult}')} \n"
                f"{kv('Now', 'OFF')}\n"
                f"{kv('Effect', 'All FP earnings are back to normal.')}"
            )
            await interaction.followup.send(embed=emb, ephemeral=True)
            return
        if multiplier is None:
            if not prev_enabled and (prev_mult <= 1.0):
                await interaction.followup.send("❌ Provide a multiplier when turning ON (e.g., 2 for x2, 3 for x3).", ephemeral=True)
                return
            target_mult = max(1.0, float(prev_mult or 2.0))
        else:
            target_mult = max(1.0, float(multiplier))
        _enabled, mult = self.db.set_global_multiplier(True, target_mult)
        emb = card_embed("✅ Global FP Multiplier Enabled", discord.Color.brand_green(), interaction.user)
        emb.description = (
            f"{kv('Status', 'ON')} \n"
            f"{kv('Multiplier', f'x{mult}')} \n"
            f"{kv('Scope', 'All factions • All servers • All positive FP earnings')} \n"
            f"{kv('Stacking', 'Stacks with Double FP Tokens (multiplicative)')} \n"
            f"{kv('Rounding', 'Nearest whole FP')} \n"
            f"{kv('Disable', 'Use /admin_fp_multiplier state: off')}"
        )
        await interaction.followup.send(embed=emb, ephemeral=True)

    @app_commands.command(
        name="admin_backfill",
        description="Admin: purge kills and re-import from killfeed_events.json using real timestamps",    )
    @app_commands.default_permissions(manage_guild=True)
    @requires_admin_role()
    @app_commands.describe(
        scope="Choose 'all' servers or a single 'server'",
        server="Server key if scope=server (e.g., xbox_cherno)",
        rescan_channels="Also reset killfeed_cursors.json so the tracker re-scans last ~200 msgs",
        no_log_messages="Do not post 'FP Added' embeds during backfill"
    )
    @app_commands.choices(scope=[
        app_commands.Choice(name="All Servers", value="all"),
        app_commands.Choice(name="One Server", value="server"),
    ])
    @app_commands.autocomplete(server=server_autocomplete)
    async def admin_backfill(self, interaction: discord.Interaction,
                             scope: app_commands.Choice[str],
                             server: Optional[str] = None,
                             rescan_channels: bool = False,
                             no_log_messages: bool = True):
        if not isinstance(interaction.user, discord.Member) or not user_is_admin(interaction.user):
            emb = card_embed("❌ Permission Denied", discord.Color.red(), interaction.user)
            emb.description = "You need Manage Server permission."
            await interaction.response.send_message(embed=emb, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not os.path.exists(KILLFEED_JSON):
            emb = card_embed("❌ No killfeed_events.json", discord.Color.red(), interaction.user)
            emb.description = f"File not found: {KILLFEED_JSON}"
            await interaction.followup.send(embed=emb, ephemeral=True)
            return
        with open(KILLFEED_JSON, "r", encoding="utf-8") as f:
            events = json.load(f) or []
        total_events = len(events)
        target_key = None
        if scope.value == "server":
            if not server:
                emb = card_embed("❌ Missing Server", discord.Color.red(), interaction.user)
                emb.description = "Provide the server key when scope=server."
                await interaction.followup.send(embed=emb, ephemeral=True)
                return
            target_key, _ = self._normalize_server_input(server)

        reg2 = getattr(self.bot, "registry", None)
        def event_server_key(server_display: str) -> str:
            mapped_key = None
            s_disp_low = (server_display or "").strip().lower()
            if reg2:
                for s in reg2.list():
                    key_low = (s.key or "").strip().lower()
                    disp_low = (s.display_name or "").strip().lower()
                    if s_disp_low == key_low or s_disp_low == disp_low or (disp_low and disp_low in s_disp_low) or (key_low and key_low in s_disp_low):
                        mapped_key = s.key
                        break
            if not mapped_key:
                fam = _canon_key_strict_or_family(server_display)
                mapped_key = fam if fam else (server_display or "").strip()
            return mapped_key

        if scope.value == "server":
            target_norm = _canon_server_key(target_key)
            target_events = [
                ev for ev in events
                if _canon_server_key(event_server_key(ev.get("server") or "")) == target_norm
            ]
        else:
            target_events = events
        events_considered = len(target_events)

        async with self.db.lock:
            c = self.db.conn.cursor()
            if scope.value == "all":
                c.execute("SELECT COUNT(1) FROM kill_logs")
                kills_before = int(c.fetchone()[0] or 0)
                c.execute("SELECT COUNT(1) FROM faction_ledger WHERE reason='kill'")
                ledger_before = int(c.fetchone()[0] or 0)
                c.execute("DELETE FROM kill_logs")
                c.execute("DELETE FROM faction_ledger WHERE reason='kill'")
                c.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('killfeed_cursor', ?)", (str(total_events),))
                self.db.conn.commit()
                summary_purge = f"Deleted kill_logs={kills_before}, ledger_kill_rows={ledger_before}"
            else:
                c.execute(f"SELECT COUNT(1) FROM kill_logs WHERE {_sql_norm_server('server_key')}=?", (_canon_server_key(target_key),))
                kills_before = int(c.fetchone()[0] or 0)
                c.execute(f"SELECT COUNT(1) FROM faction_ledger WHERE reason='kill' AND {_sql_norm_server('server_key')}=?",
                          (_canon_server_key(target_key),))
                ledger_before = int(c.fetchone()[0] or 0)
                c.execute(f"DELETE FROM kill_logs WHERE {_sql_norm_server('server_key')}=?", (_canon_server_key(target_key),))
                c.execute(f"DELETE FROM faction_ledger WHERE reason='kill' AND {_sql_norm_server('server_key')}=?", (_canon_server_key(target_key),))
                self.db.conn.commit()
                summary_purge = f"Deleted (server={target_key}) kill_logs={kills_before}, ledger_kill_rows={ledger_before}"
        if rescan_channels:
            try:
                if os.path.exists(KILLFEED_CURSORS_JSON):
                    os.remove(KILLFEED_CURSORS_JSON)
            except Exception as e:
                print(f"[FP] Could not remove {KILLFEED_CURSORS_JSON}: {e}")
        processed = 0
        skipped = 0
        faction_skipped = 0
        guild_hint_id = self.bot.guilds[0].id if self.bot.guilds else None
        for idx, ev in enumerate(target_events):
            try:
                attacker = normalize_name(ev.get("attacker") or "")
                victim = normalize_name(ev.get("victim") or "")
                server_display = ev.get("server") or ""
                ts = ev.get("created_at") or ev.get("timestamp") or ev.get("time")
                if not attacker or not victim or not server_display:
                    skipped += 1
                    continue
                server_key_for_match = target_key if scope.value == "server" else event_server_key(server_display)
                should_skip, no_faction_match = self._backfill_should_skip_nonfaction(
                    server_key_for_match,
                    attacker,
                    victim,
                    guild_hint_id,
                )
                if should_skip:
                    skipped += 1
                    if no_faction_match:
                        faction_skipped += 1
                    continue
                await self._process_kill(attacker, victim, server_display, created_at_iso=ts, silent=no_log_messages, ev_extra=ev)
                processed += 1
                if processed % 500 == 0:
                    await asyncio.sleep(0)
            except Exception:
                skipped += 1
                continue
        emb = card_embed("✅ Backfill Complete", discord.Color.brand_green(), interaction.user)
        lines = [kv("Scope", "All Servers" if scope.value == "all" else f"Server: {target_key}")]
        if scope.value == "all":
            lines.append(kv("Events in JSON", f"{total_events}"))
        else:
            lines.append(kv("Events Considered", f"{events_considered}"))
        lines.extend([
            kv("Processed", f"{processed}"),
            kv("Skipped", f"{skipped}"),
            kv("Skipped (No Faction Match)", f"{faction_skipped}"),
            kv("Purge", summary_purge),
            kv("Killfeed Cursors Reset", "Yes" if rescan_channels else "No"),
            kv("Silent Mode", "Yes (no embeds)" if no_log_messages else "No (embeds posted)"),
            kv("Finished", now_central_str()),
        ])
        emb.description = "\n".join(lines)
        await interaction.followup.send(embed=emb, ephemeral=True)

    @app_commands.command(
        name="admin_create_faction",
        description="Create a faction, role, and roster (admin only)",    )
    @app_commands.default_permissions(manage_guild=True)
    @requires_admin_role()
    @app_commands.describe(
        faction_name="Unique faction name",
        server="Server key",
        leader="Faction Leader (Discord user)",
        color="Role color (hex like #FFAA00) or common name (red, blue, green...)",
        flag="Role icon image (optional, requires guild feature)",
        member1="Member (optional)", member2="Member (optional)", member3="Member (optional)",
        member4="Member (optional)", member5="Member (optional)", member6="Member (optional)",
        member7="Member (optional)", member8="Member (optional)", member9="Member (optional)", member10="Member (optional)",
    )
    @app_commands.autocomplete(server=server_autocomplete)
    async def admin_create_faction(
        self,
        interaction: discord.Interaction,
        faction_name: str,
        server: str,
        leader: discord.Member,
        color: Optional[str] = None,
        flag: Optional[discord.Attachment] = None,
        member1: Optional[discord.Member] = None,
        member2: Optional[discord.Member] = None,
        member3: Optional[discord.Member] = None,
        member4: Optional[discord.Member] = None,
        member5: Optional[discord.Member] = None,
        member6: Optional[discord.Member] = None,
        member7: Optional[discord.Member] = None,
        member8: Optional[discord.Member] = None,
        member9: Optional[discord.Member] = None,
        member10: Optional[discord.Member] = None,
    ):
        if not isinstance(interaction.user, discord.Member) or not user_is_admin(interaction.user):
            emb = card_embed("❌ Permission Denied", discord.Color.red(), interaction.user)
            emb.description = "You need Manage Server permission."
            await interaction.response.send_message(embed=emb, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        if not guild:
            emb = card_embed("❌ Not in a Server", discord.Color.red(), interaction.user)
            emb.description = "Run this command inside a Discord server."
            await interaction.followup.send(embed=emb, ephemeral=True)
            return
        color_value = normalize_hex_color(color) if color else None
        try:
            # Create role first to avoid DB contention window with role edits
            pick_members = [x for x in [member1, member2, member3, member4, member5, member6, member7, member8, member9, member10] if x]
            uniq_ids: Dict[int, discord.Member] = {}
            for m in pick_members:
                if m.id != leader.id:
                    uniq_ids[m.id] = m
            resolved = list(uniq_ids.values())
            role = await ensure_faction_role(
                guild, name=faction_name, color_value=color_value, icon_attachment=flag,
                reason=f"Faction role setup by {interaction.user} for '{faction_name}'"
            )
            to_assign: List[discord.Member] = [leader] + resolved
            for m in to_assign:
                try:
                    if role not in m.roles:
                        await m.add_roles(role, reason=f"Faction '{faction_name}' membership")
                except Exception:
                    pass
            # Robust DB insert with retry to avoid 'database is locked'
            async with self.lock:
                data = load_factions()
                if get_faction_entry(data, faction_name, server):
                    emb = card_embed("⚠️ Duplicate Faction", discord.Color.orange(), interaction.user)
                    emb.description = f"A faction named '{faction_name}' already exists on **{server_display_from_key(self.bot, server)}**."
                    await interaction.followup.send(embed=emb, ephemeral=True)
                    return
                new_fx = {
                    "name": faction_name,
                    "server": server,
                    "leader_id": leader.id,
                    "leader_name": leader.display_name,
                    "role_id": role.id,
                    "role_name": role.name,
                    "role_color": f"#{role.color.value:06X}",
                    "members": [{"id": m.id, "name": m.display_name} for m in to_assign],
                    "created_at": now_iso(),
                    "updated_at": now_iso(),
                    "double_fp": False,
                }
                data.setdefault("factions", []).append(new_fx)
                save_factions(data)
                # Retry for DB get/create
                attempts = 5
                delay = 0.3
                for attempt in range(1, attempts + 1):
                    try:
                        _ = self.db._get_or_create_faction_id(faction_name, server)
                        break
                    except sqlite3.OperationalError as e:
                        if "locked" in str(e).lower() and attempt < attempts:
                            await asyncio.sleep(delay)
                            delay = min(1.0, delay + 0.2)
                            continue
                        raise
            log_channel = await resolve_log_channel(guild, server, interaction.channel or interaction.user)
            server_disp = server_display_from_key(self.bot, server)
            emoji = role_leading_emoji(role)
            title = f"{emoji}Faction Created — {server_disp}"
            when = now_central_str()
            emb = card_embed(title, discord.Color.brand_green(), interaction.user)
            member_names_sorted = sorted({m.display_name for m in to_assign})
            members_block = "\n".join(f"  • {n}" for n in member_names_sorted) or "  • None"
            lines = [
                kv("Faction", role.mention if role else f"**{faction_name}**"),
                kv("Server", f"**{server_disp}**"),
                kv("Leader", leader.mention),
            ]
            if role:
                lines.append(kv("Role Color", f"#{role.color.value:06X}"))
            lines += [
                "• **Members:**",
                members_block,
                kv("Timestamp", when),
            ]
            emb.description = "\n".join(lines)
            try:
                await log_channel.send(embed=emb)
            except Exception:
                pass
            confirm = card_embed("✅ Faction Created", discord.Color.brand_green(), interaction.user)
            confirm.description = f"{role.mention if role else f'**{faction_name}**'} on **{server_disp}**\nLeader: {leader.mention}"
            await interaction.followup.send(embed=confirm, ephemeral=True)
        except Exception as e:
            emb = card_embed("❌ Failed to Create Faction", discord.Color.red(), interaction.user)
            emb.description = f"{type(e).__name__}: {e}"
            await interaction.followup.send(embed=emb, ephemeral=True)

    @app_commands.command(
        name="admin_edit_fp_total",
        description="Admin: add or remove FP (with reason). Choose target scope.",    )
    @app_commands.default_permissions(manage_guild=True)
    @requires_admin_role()
    @app_commands.describe(
        faction="Faction name",
        server="Server key (select from list; display names like 'Xbox Livonia' also work)",
        amount="FP to add (positive) or remove (negative). Example: 25 or -25",
        reason="Why you are adjusting FP (appears in logs)",
        silent="If true, do not post a public log embed",
    )
    @app_commands.choices(scope=[
        app_commands.Choice(name="Both (Season + All-Time)", value="both"),
        app_commands.Choice(name="Season Only", value="season"),
        app_commands.Choice(name="All-Time Only", value="all_time"),
    ])
    @app_commands.autocomplete(server=server_autocomplete, faction=faction_autocomplete_by_server)
    async def admin_edit_fp_total(
        self,
        interaction: discord.Interaction,
        faction: str,
        server: str,
        amount: int,
        reason: str,
        scope: app_commands.Choice[str],
        silent: bool = False,
    ):
        if not isinstance(interaction.user, discord.Member) or not user_is_admin(interaction.user):
            emb = card_embed("❌ Permission Denied", discord.Color.red(), interaction.user)
            emb.description = "You need Manage Server permission."
            await interaction.response.send_message(embed=emb, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        server_key, _ = self._normalize_server_input(server)
        faction_name = (faction or "").strip()
        if not faction_name:
            await interaction.followup.send("❌ Provide a faction name.", ephemeral=True)
            return
        if amount == 0:
            await interaction.followup.send("❌ Amount cannot be 0.", ephemeral=True)
            return
        guild = interaction.guild
        fx = ensure_faction_json_entry_for_server(guild, faction_name, server_key)
        meta = {
            "by": int(interaction.user.id),
            "by_name": getattr(interaction.user, "display_name", str(interaction.user)),
            "reason": reason or "",
            "source": "admin_edit_fp_total",
            "faction_id": None,  # will be filled by DB helper
        }
        season_after, all_time_after = await self.db.add_faction_manual_fp_scoped(faction_name, server_key, int(amount), meta, scope=scope.value)
        sign = "+" if amount > 0 else ""
        emb = card_embed("✅ FP Adjusted", discord.Color.brand_green(), interaction.user)
        server_disp = server_display_from_key(self.bot, server_key)
        role_mention = role_mention_from_fx(guild, fx)
        lines = [
            kv("Faction", role_mention or f"**{faction_name}**"),
            kv("Server", f"`{server_key}` • {server_disp}"),
            kv("Change", f"**{sign}{amount} FP** (scope: `{scope.value}`)"),
            kv("Reason", reason or "(none)"),
            kv("Totals Now", f"Season **{season_after}** • All-Time **{all_time_after}**"),
            kv("Timestamp", now_central_str()),
        ]
        emb.description = "\n".join(lines)
        await interaction.followup.send(embed=emb, ephemeral=True)
        if not silent and guild:
            try:
                log_ch = await resolve_fp_log_channel(guild, server_key, interaction.channel or interaction.user)
                await log_ch.send(embed=emb, allowed_mentions=discord.AllowedMentions(roles=True))
            except Exception:
                pass

    @app_commands.command(
        name="admin_edit_raid_totals",
        description="Admin: set Season and All-Time raid totals for a faction on a server.",    )
    @app_commands.default_permissions(manage_guild=True)
    @requires_admin_role()
    @app_commands.describe(
        faction="Faction name",
        server="Server key (select from list; display names like 'Xbox Livonia' also work)",
        season_total="New Season raid total (absolute number)",
        all_time_total="New All-Time raid total (absolute number)",
        silent="If true, do not post a public log embed"
    )
    @app_commands.autocomplete(server=server_autocomplete, faction=faction_autocomplete_by_server)
    async def admin_edit_raid_totals(
        self,
        interaction: discord.Interaction,
        faction: str,
        server: str,
        season_total: int,
        all_time_total: int,
        silent: bool = False
    ):
        if not isinstance(interaction.user, discord.Member) or not user_is_admin(interaction.user):
            emb = card_embed("❌ Permission Denied", discord.Color.red(), interaction.user)
            emb.description = "You need Manage Server permission."
            await interaction.response.send_message(embed=emb, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        server_key, _ = self._normalize_server_input(server)
        faction_name = (faction or "").strip()
        season_total = max(0, int(season_total))
        all_time_total = max(0, int(all_time_total))
        guild = interaction.guild
        fx = ensure_faction_json_entry_for_server(guild, faction_name, server_key)
        requested_season = season_total
        requested_all_time = all_time_total
        old_season, old_all_time, new_season, new_all_time = await self.db.set_raid_counts(
            faction_name, server_key, requested_season, requested_all_time
        )
        server_disp = server_display_from_key(self.bot, server_key)
        role_mention = role_mention_from_fx(guild, fx)
        emb = card_embed("✅ Raid Totals Updated", discord.Color.brand_green(), interaction.user)
        lines = [
            kv("Faction", role_mention or f"**{faction_name}**"),
            kv("Server", f"`{server_key}` • {server_disp}"),
            kv("Requested", f"Season **{requested_season}** • All-Time **{requested_all_time}**"),
            kv("Now (authoritative)", f"Season **{new_season}** • All-Time **{new_all_time}**"),
            kv("Method", "admin_sync on raises; negative deltas in raid_counts_adjust on lowers"),
            kv("Timestamp", now_central_str()),
        ]
        emb.description = "\n".join(lines)
        await interaction.followup.send(embed=emb, ephemeral=True)
        if not silent and guild:
            try:
                log_ch = await resolve_fp_log_channel(guild, server_key, interaction.channel or interaction.user)
                await log_ch.send(embed=emb, allowed_mentions=discord.AllowedMentions(roles=True))
            except Exception:
                pass

async def setup(bot: commands.Bot):
    if bot.get_cog("FPSystem") is None:
        await bot.add_cog(FPSystem(bot))
        print("[FP] FPSystem cog loaded.")
    else:
        print("[FP] FPSystem already loaded; skipping add.")
