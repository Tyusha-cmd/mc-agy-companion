"""Strictly read-only Minecraft 26.2 save inspector (supports split 26.x .dat layout + legacy level.dat)."""

from __future__ import annotations

import gzip
import json
import os
import sys
from pathlib import Path
from typing import Any

import nbtlib

ROOT = Path(__file__).resolve().parent.parent
KB_DIR = ROOT / "kb"


def _detect_saves_dir() -> Path:
    cfg_path = ROOT / "config.json"
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            log_p = str(cfg.get("mc_log_path") or "").strip()
            if log_p:
                cand = Path(log_p).parent.parent / "saves"
                if cand.exists():
                    return cand
        except Exception:
            pass
    cf_inst = Path.home() / "curseforge" / "minecraft" / "Instances"
    if cf_inst.exists():
        dirs = [d for d in cf_inst.iterdir() if d.is_dir() and (d / "saves").exists()]
        if dirs:
            dirs.sort(key=lambda d: (d / "saves").stat().st_mtime, reverse=True)
            return dirs[0] / "saves"
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        return Path(appdata) / ".minecraft" / "saves"
    return Path.home() / ".minecraft" / "saves"


DEFAULT_SAVES_DIR = _detect_saves_dir()

GAMEMODES = {0: "survival", 1: "creative", 2: "adventure", 3: "spectator"}


def _load_items_zh() -> dict[str, str]:
    p = KB_DIR / "items_zh.json"
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def _read_nbt_ro(path: Path) -> Any:
    """Strictly read-only NBT parse (handles gzip-compressed and raw NBT)."""
    with open(path, "rb") as raw_f:
        magic = raw_f.read(2)
        raw_f.seek(0)
        if magic == b"\x1f\x8b":
            with gzip.GzipFile(fileobj=raw_f, mode="rb") as gz:
                return nbtlib.File.parse(gz)
        return nbtlib.File.parse(raw_f)


def _translate_item_id(item_id: str, items_zh: dict[str, str]) -> str:
    if not item_id:
        return ""
    raw = str(item_id)
    if ":" in raw:
        ns, name = raw.split(":", 1)
    else:
        ns, name = "minecraft", raw
    for prefix in (f"item.{ns}.{name}", f"block.{ns}.{name}"):
        if prefix in items_zh:
            return items_zh[prefix]
    return raw


def _safe_float_list(val: Any) -> list[float] | None:
    if val is None:
        return None
    try:
        return [round(float(x), 1) for x in val]
    except Exception:
        return None


def _get_nested(node: Any, *keys: str, default: Any = None) -> Any:
    cur = node
    for k in keys:
        if cur is None:
            return default
        try:
            if k in cur:
                cur = cur[k]
            else:
                return default
        except Exception:
            return default
    return cur


def _py_scalar(val: Any, default: Any = None) -> Any:
    if val is None:
        return default
    if isinstance(val, (nbtlib.tag.Byte, nbtlib.tag.Short, nbtlib.tag.Int, nbtlib.tag.Long)):
        return int(val)
    if isinstance(val, (nbtlib.tag.Float, nbtlib.tag.Double)):
        return round(float(val), 2)
    try:
        return str(val)
    except Exception:
        return default


def _bot_offline_uuid() -> str:
    """Compute Minecraft offline UUIDv3 for configured bot_username so we skip bot .dat/stats."""
    import hashlib
    import uuid

    cfg_path = ROOT / "config.json"
    bot_name = ""
    if cfg_path.exists():
        try:
            bot_name = str(json.loads(cfg_path.read_text(encoding="utf-8")).get("bot_username") or "").strip()
        except Exception:
            bot_name = ""
    if not bot_name:
        return ""
    md5 = bytearray(hashlib.md5(f"OfflinePlayer:{bot_name}".encode("utf-8")).digest())
    md5[6] = (md5[6] & 0x0F) | 0x30
    md5[8] = (md5[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(md5))).lower()


def _find_latest_save(saves_dir: Path, name: str | None = None) -> Path | None:
    if not saves_dir.exists():
        return None
    if name:
        base = saves_dir.resolve()
        candidate = (base / name).resolve()
        if candidate.parent == base and (candidate / "level.dat").exists():
            return candidate
        return None
    saves = [
        d for d in saves_dir.iterdir() if d.is_dir() and (d / "level.dat").exists()
    ]
    if not saves:
        return None
    return max(saves, key=lambda d: (d / "level.dat").stat().st_mtime)


def _extract_hotbar(player: Any, items_zh: dict[str, str]) -> list[dict[str, Any]]:
    inv = _get_nested(player, "Inventory")
    if not inv:
        return []
    result = []
    for slot_item in inv:
        slot = _py_scalar(_get_nested(slot_item, "Slot"), -1)
        if not isinstance(slot, int) or slot < 0 or slot > 8:
            continue
        item_id = str(_get_nested(slot_item, "id", default=""))
        count = _py_scalar(_get_nested(slot_item, "count", default=_get_nested(slot_item, "Count", default=1)), 1)
        result.append(
            {
                "slot": slot + 1,
                "id": item_id,
                "zh": _translate_item_id(item_id, items_zh),
                "count": count,
            }
        )
    result.sort(key=lambda x: x["slot"])
    return result


def read_save_info(saves_dir: Path = DEFAULT_SAVES_DIR, save_name: str | None = None) -> dict[str, Any]:
    save_dir = _find_latest_save(saves_dir, save_name)
    if save_dir is None:
        return {"error": f"No valid Minecraft save found under {saves_dir}"}

    items_zh = _load_items_zh()
    nbt = _read_nbt_ro(save_dir / "level.dat")
    data = _get_nested(nbt, "Data", default=nbt)

    world_name = _py_scalar(_get_nested(data, "LevelName"), save_dir.name)
    version_name = _py_scalar(_get_nested(data, "Version", "Name"), "unknown")
    difficulty = _py_scalar(_get_nested(data, "difficulty_settings", "difficulty"), "unknown")
    total_time = _py_scalar(_get_nested(data, "Time"), 0)

    # Seed: MC 26.x splits into data/minecraft/world_gen_settings.dat
    seed = _get_nested(data, "WorldGenSettings", "seed")
    if seed is None:
        seed = _get_nested(data, "RandomSeed")
    wgs_path = save_dir / "data" / "minecraft" / "world_gen_settings.dat"
    if seed is None and wgs_path.exists():
        wgs = _read_nbt_ro(wgs_path)
        wgs_data = _get_nested(wgs, "data", default=_get_nested(wgs, "Data", default=wgs))
        seed = _get_nested(wgs_data, "seed")
    seed_val = str(int(seed)) if seed is not None else None

    # Weather: MC 26.x splits into data/minecraft/weather.dat
    raining = _py_scalar(_get_nested(data, "raining"))
    thundering = _py_scalar(_get_nested(data, "thundering"))
    weather_path = save_dir / "data" / "minecraft" / "weather.dat"
    if raining is None and weather_path.exists():
        w = _read_nbt_ro(weather_path)
        wd = _get_nested(w, "data", default=_get_nested(w, "Data", default=w))
        raining = _py_scalar(_get_nested(wd, "raining"), 0)
        thundering = _py_scalar(_get_nested(wd, "thundering"), 0)
    weather = "thunder" if thundering else ("rain" if raining else "clear")

    # Day/Time: MC 26.x splits into data/minecraft/world_clocks.dat
    day_time = _py_scalar(_get_nested(data, "DayTime"))
    clocks_path = save_dir / "data" / "minecraft" / "world_clocks.dat"
    if day_time is None and clocks_path.exists():
        cl = _read_nbt_ro(clocks_path)
        cd = _get_nested(cl, "data", default=_get_nested(cl, "Data", default=cl))
        day_time = _py_scalar(_get_nested(cd, "minecraft:overworld", "total_ticks"))
    if day_time is None:
        day_time = total_time if isinstance(total_time, int) else 0

    # Spawn coords
    spawn_x = _py_scalar(_get_nested(data, "SpawnX"))
    spawn_y = _py_scalar(_get_nested(data, "SpawnY"))
    spawn_z = _py_scalar(_get_nested(data, "SpawnZ"))
    if spawn_x is None:
        spawn_pos = _get_nested(data, "spawn", "pos")
        spawn_coords = [int(v) for v in spawn_pos] if spawn_pos is not None else None
    else:
        spawn_coords = [spawn_x, spawn_y, spawn_z]

    # Player data: MC 26.x uses players/data/<uuid>.dat; legacy uses Data.Player (skip companion bot UUID)
    bot_uuid = _bot_offline_uuid()
    player = _get_nested(data, "Player")
    if player is None:
        for cand_dir in (save_dir / "players" / "data", save_dir / "playerdata"):
            if cand_dir.exists():
                pfiles = [p for p in cand_dir.glob("*.dat") if not bot_uuid or p.stem.lower() != bot_uuid]
                pfiles.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                if pfiles:
                    player = _read_nbt_ro(pfiles[0])
                    break

    pos = _safe_float_list(_get_nested(player, "Pos"))
    dimension = _py_scalar(_get_nested(player, "Dimension"), "unknown")
    health = _py_scalar(_get_nested(player, "Health"))
    food = _py_scalar(_get_nested(player, "foodLevel"))
    xp_level = _py_scalar(_get_nested(player, "XpLevel"))
    gm_raw = _py_scalar(_get_nested(player, "playerGameType", default=_get_nested(data, "GameType")))
    gamemode = GAMEMODES.get(gm_raw, str(gm_raw)) if gm_raw is not None else "unknown"
    hotbar = _extract_hotbar(player, items_zh)

    # Stats: MC 26.x uses players/stats/<uuid>.json; legacy uses stats/<uuid>.json (skip companion bot UUID)
    stats_summary: dict[str, Any] = {}
    for stats_dir in (save_dir / "players" / "stats", save_dir / "stats"):
        if stats_dir.exists():
            stat_files = [p for p in stats_dir.glob("*.json") if not bot_uuid or p.stem.lower() != bot_uuid]
            stat_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            if stat_files:
                try:
                    raw_stats = json.loads(stat_files[0].read_text(encoding="utf-8"))
                    custom = raw_stats.get("stats", {}).get("minecraft:custom", {})
                    stats_summary = {
                        "deaths": custom.get("minecraft:deaths", 0),
                        "mob_kills": custom.get("minecraft:mob_kills", 0),
                        "play_time_hours": round(custom.get("minecraft:play_time", 0) / 72000.0, 2),
                    }
                    break
                except Exception:
                    pass

    return {
        "save_folder": save_dir.name,
        "world_name": world_name,
        "mc_version": version_name,
        "difficulty": difficulty,
        "seed": seed_val,
        "day": int(day_time // 24000) if isinstance(day_time, int) else 0,
        "time_of_day": int(day_time % 24000) if isinstance(day_time, int) else 0,
        "total_ticks": total_time,
        "weather": weather,
        "spawn": spawn_coords,
        "player": {
            "dimension": dimension,
            "pos": pos,
            "gamemode": gamemode,
            "health": health,
            "food": food,
            "xp_level": xp_level,
            "hotbar": hotbar,
        },
        "stats": stats_summary,
        "note": "Read-only snapshot from MC 26.2 save files (may lag behind live gameplay until MC autosaves).",
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    save_name = " ".join(sys.argv[1:]).strip() or None
    info = read_save_info(save_name=save_name)
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
