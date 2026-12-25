"""Local Minecraft 26.2 JAR texture extractor (Zero-CDN, Zero-Redistribution).

Reads official item/block PNG icons directly from the user's installed Minecraft
client JAR (e.g. CurseForge `Install/versions/26.2/26.2.jar`) into an in-memory
LRU cache so the control panel can display crisp real MC pixel icons without ever
bundling or committing copyrighted Mojang assets into the repository.
"""

from __future__ import annotations

import os
import re
import threading
import zipfile
from collections import OrderedDict
from pathlib import Path
from typing import Any

SAFE_ICON_NAME_RE = re.compile(r"^[a-z0-9_]{1,64}$")

# Fallback alias mapping for common item IDs whose flat texture isn't literally `item/<id>.png`
_ICON_ALIASES: dict[str, tuple[str, ...]] = {
    "chest": ("oak_planks", "spruce_planks"),
    "trapped_chest": ("oak_planks",),
    "ender_chest": ("obsidian",),
    "crafting_table": ("crafting_table_front", "crafting_table_top"),
    "furnace": ("furnace_front", "furnace_side"),
    "blast_furnace": ("blast_furnace_front", "blast_furnace_side"),
    "smoker": ("smoker_front", "smoker_side"),
    "barrel": ("barrel_side", "barrel_top"),
    "enchanting_table": ("enchanting_table_top", "enchanting_table_side"),
    "brewing_stand": ("brewing_stand", "brewing_stand_base"),
    "bed": ("red_wool",),
    "shield": ("iron_block", "oak_planks"),
    "totem_of_undying": ("totem_of_undying",),
    "elytra": ("elytra",),
    "bow": ("bow",),
    "crossbow": ("crossbow_standby", "crossbow"),
    "clock": ("clock_00", "clock"),
    "compass": ("compass_16", "compass_00", "compass"),
    "recovery_compass": ("recovery_compass_16", "recovery_compass_00"),
    "torch": ("torch",),
    "soul_torch": ("soul_torch",),
    "lantern": ("lantern",),
    "water_bucket": ("water_bucket",),
    "lava_bucket": ("lava_bucket",),
    "milk_bucket": ("milk_bucket",),
    "oak_log": ("oak_log", "oak_log_top"),
    "birch_log": ("birch_log", "birch_log_top"),
    "spruce_log": ("spruce_log", "spruce_log_top"),
    "jungle_log": ("jungle_log", "jungle_log_top"),
    "acacia_log": ("acacia_log", "acacia_log_top"),
    "dark_oak_log": ("dark_oak_log", "dark_oak_log_top"),
    "cherry_log": ("cherry_log", "cherry_log_top"),
    "pale_oak_log": ("pale_oak_log", "pale_oak_log_top"),
    "mangrove_log": ("mangrove_log", "mangrove_log_top"),
    "grass_block": ("grass_block_side", "grass_block_top"),
    "sculk_shrieker": ("sculk_shrieker_side", "sculk_shrieker_top"),
    "sculk_sensor": ("sculk_sensor_side", "sculk_sensor_top"),
    "calibrated_sculk_sensor": ("calibrated_sculk_sensor_top", "sculk_sensor_side"),
    "lectern": ("lectern_front", "lectern_top"),
    "stonecutter": ("stonecutter_side", "stonecutter_top"),
    "smithing_table": ("smithing_table_front", "smithing_table_top"),
    "loom": ("loom_front", "loom_side"),
    "cartography_table": ("cartography_table_side1", "cartography_table_top"),
    "fletching_table": ("fletching_table_front", "fletching_table_top"),
    "bookshelf": ("bookshelf",),
    "chiseled_bookshelf": ("chiseled_bookshelf_occupied", "chiseled_bookshelf_empty"),
    "tnt": ("tnt_side", "tnt_top"),
    "hay_block": ("hay_block_side", "hay_block_top"),
    "pumpkin": ("pumpkin_side", "pumpkin_top"),
    "carved_pumpkin": ("carved_pumpkin",),
    "jack_o_lantern": ("jack_o_lantern",),
    "melon": ("melon_side", "melon_top"),
    "cactus": ("cactus_side", "cactus_top"),
    "observer": ("observer_front", "observer_side"),
    "dispenser": ("dispenser_front",),
    "dropper": ("dropper_front",),
    "piston": ("piston_side", "piston_top"),
    "sticky_piston": ("piston_top_sticky", "piston_side"),
    "hopper": ("hopper", "hopper_outside"),
    "repeater": ("repeater",),
    "comparator": ("comparator",),
    "redstone": ("redstone_dust", "redstone"),
    "lapis_lazuli": ("lapis_lazuli",),
    "experience_bottle": ("experience_bottle",),
    "glass": ("glass",),
}


def find_mc_client_jar(mc_log_path: str = "") -> Path | None:
    """Locate the local MC client JAR, preferring 26.2.jar from CurseForge or .minecraft."""
    candidates: list[Path] = []

    # 1. Derive CurseForge Install dir from mc_log_path if possible
    if mc_log_path:
        try:
            p = Path(mc_log_path).resolve()
            for parent in p.parents:
                cf_jar = parent / "Install" / "versions" / "26.2" / "26.2.jar"
                if cf_jar.is_file():
                    return cf_jar
                ver_dir = parent / "Install" / "versions"
                if ver_dir.is_dir():
                    candidates.extend(ver_dir.glob("*/*.jar"))
        except Exception:
            pass

    # 2. Default CurseForge location under user home
    cf_root = Path.home() / "curseforge" / "minecraft" / "Install" / "versions"
    jar_262 = cf_root / "26.2" / "26.2.jar"
    if jar_262.is_file():
        return jar_262
    if cf_root.is_dir():
        candidates.extend(cf_root.glob("*/*.jar"))

    # 3. Standard %APPDATA%/.minecraft/versions
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        mc_root = Path(appdata) / ".minecraft" / "versions"
        mc_262 = mc_root / "26.2" / "26.2.jar"
        if mc_262.is_file():
            return mc_262
        if mc_root.is_dir():
            candidates.extend(mc_root.glob("*/*.jar"))

    # Filter out small/non-client jars and prefer newest mtime
    valid = []
    for j in candidates:
        try:
            if j.is_file() and j.stat().st_size > 1_000_000:
                valid.append((j.stat().st_mtime, j))
        except Exception:
            continue
    if valid:
        valid.sort(key=lambda item: item[0], reverse=True)
        return valid[0][1]
    return None


def normalize_icon_name(raw_name: str) -> str:
    """Validate and normalize an MC item/block name; returns '' if invalid or unsafe."""
    s = str(raw_name or "").strip().lower()
    if s.endswith(".png"):
        s = s[:-4]
    if s.startswith("minecraft:"):
        s = s[10:]
    if not SAFE_ICON_NAME_RE.match(s):
        return ""
    return s


class McIconProvider:
    """Thread-safe lazy ZIP reader + bounded LRU PNG cache for MC item/block textures."""

    def __init__(self, mc_log_path: str = "", jar_path: Path | None = None, cache_size: int = 512) -> None:
        self._mc_log_path = mc_log_path
        self._explicit_jar = Path(jar_path) if jar_path is not None else None
        self._cache_size = max(32, int(cache_size))
        self._lock = threading.Lock()
        self._indexed = False
        self._jar_path: Path | None = None
        self._item_entries: dict[str, str] = {}
        self._block_entries: dict[str, str] = {}
        self._cache: OrderedDict[str, bytes | None] = OrderedDict()

    def _ensure_indexed_locked(self) -> None:
        if self._indexed:
            return
        self._indexed = True
        jar = self._explicit_jar if (self._explicit_jar and self._explicit_jar.is_file()) else find_mc_client_jar(self._mc_log_path)
        if jar is None:
            return
        try:
            items: dict[str, str] = {}
            blocks: dict[str, str] = {}
            with zipfile.ZipFile(jar, "r") as zf:
                for entry in zf.namelist():
                    if not entry.endswith(".png"):
                        continue
                    if entry.startswith("assets/minecraft/textures/item/"):
                        rel = entry[len("assets/minecraft/textures/item/") : -4]
                        if "/" not in rel:
                            items[rel.lower()] = entry
                    elif entry.startswith("assets/minecraft/textures/block/"):
                        rel = entry[len("assets/minecraft/textures/block/") : -4]
                        if "/" not in rel:
                            blocks[rel.lower()] = entry
            self._jar_path = jar
            self._item_entries = items
            self._block_entries = blocks
        except Exception:
            self._jar_path = None
            self._item_entries = {}
            self._block_entries = {}

    def _resolve_entry_locked(self, name: str) -> str | None:
        if name in self._item_entries:
            return self._item_entries[name]
        if name in self._block_entries:
            return self._block_entries[name]
        for suffix in ("_side", "_front", "_top", "_stage7", "_00"):
            cand = name + suffix
            if cand in self._block_entries:
                return self._block_entries[cand]
            if cand in self._item_entries:
                return self._item_entries[cand]
        for alias in _ICON_ALIASES.get(name, ()):
            if alias in self._item_entries:
                return self._item_entries[alias]
            if alias in self._block_entries:
                return self._block_entries[alias]
        # Colored bed fallback
        if name.endswith("_bed"):
            color = name[:-4]
            wool = f"{color}_wool"
            if wool in self._block_entries:
                return self._block_entries[wool]
        # Boat / raft / sign fallback
        if name.endswith("_hanging_sign") and name.replace("_hanging_sign", "_planks") in self._block_entries:
            return self._block_entries[name.replace("_hanging_sign", "_planks")]
        return None

    def get_icon_png(self, raw_name: str) -> bytes | None:
        name = normalize_icon_name(raw_name)
        if not name:
            return None
        with self._lock:
            self._ensure_indexed_locked()
            if name in self._cache:
                self._cache.move_to_end(name)
                return self._cache[name]
            if self._jar_path is None:
                return None
            entry = self._resolve_entry_locked(name)
            data: bytes | None = None
            if entry is not None:
                try:
                    with zipfile.ZipFile(self._jar_path, "r") as zf:
                        data = zf.read(entry)
                except Exception:
                    data = None
            self._cache[name] = data
            self._cache.move_to_end(name)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
            return data

    def stats(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_indexed_locked()
            return {
                "ready": self._jar_path is not None,
                "jar_name": self._jar_path.name if self._jar_path else "",
                "jar_path": str(self._jar_path) if self._jar_path else "",
                "item_count": len(self._item_entries),
                "block_count": len(self._block_entries),
                "cached_icons": len(self._cache),
            }
