"""Local Minecraft 26.2 JAR texture extractor (Zero-CDN, Zero-Redistribution).

Reads official item/block PNG icons directly from the user's installed Minecraft
client JAR (e.g. CurseForge `Install/versions/26.2/26.2.jar`) into an in-memory
LRU cache so the control panel can display crisp real MC pixel icons without ever
bundling or committing copyrighted Mojang assets into the repository.
"""

from __future__ import annotations

import io
import os
import re
import threading
import zipfile
from collections import OrderedDict
from pathlib import Path
from typing import Any

from PIL import Image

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
        self._atlas_cache: tuple[bytes, dict[str, Any]] | None = None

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
                "atlas_ready": self._atlas_cache is not None,
            }

    def get_block_atlas(self) -> tuple[bytes, dict[str, Any]]:
        """Build & cache a 256x256 (16x16 grid of 16x16 tiles) RGBA texture atlas from local 26.2.jar.

        Automatically biome-tints grayscale masks (grass top, leaves, water) while preserving already
        colored textures (e.g. cherry_leaves). Falls back to crisp procedural pixel-grain tiles when
        the JAR is unavailable (e.g. headless CI) so the Three.js 3D POV always renders cleanly.
        """
        with self._lock:
            if self._atlas_cache is not None:
                return self._atlas_cache
            self._ensure_indexed_locked()

            TILE_PX = 16
            GRID = 16
            ATLAS_PX = TILE_PX * GRID

            # (top_tex, side_tex, bottom_tex, alpha_cutout_or_translucent, fallback_rgb)
            CATALOG: dict[str, tuple[str, str, str, bool, tuple[int, int, int]]] = {
                "grass_block": ("grass_block_top", "grass_block_side", "dirt", False, (108, 168, 78)),
                "dirt": ("dirt", "dirt", "dirt", False, (134, 96, 67)),
                "coarse_dirt": ("coarse_dirt", "coarse_dirt", "coarse_dirt", False, (119, 85, 59)),
                "podzol": ("podzol_top", "podzol_side", "dirt", False, (92, 62, 36)),
                "mycelium": ("mycelium_top", "mycelium_side", "dirt", False, (111, 98, 108)),
                "mud": ("mud", "mud", "mud", False, (60, 57, 61)),
                "stone": ("stone", "stone", "stone", False, (128, 128, 128)),
                "granite": ("granite", "granite", "granite", False, (149, 103, 85)),
                "diorite": ("diorite", "diorite", "diorite", False, (188, 188, 188)),
                "andesite": ("andesite", "andesite", "andesite", False, (136, 136, 136)),
                "cobblestone": ("cobblestone", "cobblestone", "cobblestone", False, (122, 122, 122)),
                "mossy_cobblestone": ("mossy_cobblestone", "mossy_cobblestone", "mossy_cobblestone", False, (106, 122, 92)),
                "stone_bricks": ("stone_bricks", "stone_bricks", "stone_bricks", False, (122, 122, 122)),
                "bricks": ("bricks", "bricks", "bricks", False, (150, 97, 83)),
                "deepslate": ("deepslate_top", "deepslate", "deepslate_top", False, (78, 78, 84)),
                "cobbled_deepslate": ("cobbled_deepslate", "cobbled_deepslate", "cobbled_deepslate", False, (77, 77, 80)),
                "bedrock": ("bedrock", "bedrock", "bedrock", False, (86, 86, 86)),
                "sand": ("sand", "sand", "sand", False, (219, 207, 163)),
                "red_sand": ("red_sand", "red_sand", "red_sand", False, (190, 102, 33)),
                "sandstone": ("sandstone_top", "sandstone", "sandstone_bottom", False, (216, 203, 155)),
                "gravel": ("gravel", "gravel", "gravel", False, (131, 127, 126)),
                "clay": ("clay", "clay", "clay", False, (160, 166, 179)),
                "water": ("water_still", "water_still", "water_still", True, (62, 120, 224)),
                "lava": ("lava_still", "lava_still", "lava_still", False, (228, 98, 28)),
                "obsidian": ("obsidian", "obsidian", "obsidian", False, (24, 18, 38)),
                "oak_log": ("oak_log_top", "oak_log", "oak_log_top", False, (109, 85, 50)),
                "spruce_log": ("spruce_log_top", "spruce_log", "spruce_log_top", False, (58, 37, 16)),
                "birch_log": ("birch_log_top", "birch_log", "birch_log_top", False, (216, 215, 210)),
                "jungle_log": ("jungle_log_top", "jungle_log", "jungle_log_top", False, (85, 68, 25)),
                "acacia_log": ("acacia_log_top", "acacia_log", "acacia_log_top", False, (103, 96, 86)),
                "dark_oak_log": ("dark_oak_log_top", "dark_oak_log", "dark_oak_log_top", False, (60, 46, 26)),
                "cherry_log": ("cherry_log_top", "cherry_log", "cherry_log_top", False, (162, 108, 108)),
                "pale_oak_log": ("pale_oak_log_top", "pale_oak_log", "pale_oak_log_top", False, (186, 180, 174)),
                "oak_planks": ("oak_planks", "oak_planks", "oak_planks", False, (162, 130, 78)),
                "spruce_planks": ("spruce_planks", "spruce_planks", "spruce_planks", False, (114, 84, 48)),
                "birch_planks": ("birch_planks", "birch_planks", "birch_planks", False, (192, 175, 121)),
                "dark_oak_planks": ("dark_oak_planks", "dark_oak_planks", "dark_oak_planks", False, (66, 43, 20)),
                "cherry_planks": ("cherry_planks", "cherry_planks", "cherry_planks", False, (226, 178, 172)),
                "oak_leaves": ("oak_leaves", "oak_leaves", "oak_leaves", True, (86, 152, 54)),
                "spruce_leaves": ("spruce_leaves", "spruce_leaves", "spruce_leaves", True, (62, 108, 68)),
                "birch_leaves": ("birch_leaves", "birch_leaves", "birch_leaves", True, (118, 158, 76)),
                "jungle_leaves": ("jungle_leaves", "jungle_leaves", "jungle_leaves", True, (68, 158, 44)),
                "acacia_leaves": ("acacia_leaves", "acacia_leaves", "acacia_leaves", True, (108, 150, 56)),
                "dark_oak_leaves": ("dark_oak_leaves", "dark_oak_leaves", "dark_oak_leaves", True, (60, 118, 44)),
                "cherry_leaves": ("cherry_leaves", "cherry_leaves", "cherry_leaves", True, (244, 178, 204)),
                "pale_oak_leaves": ("pale_oak_leaves", "pale_oak_leaves", "pale_oak_leaves", True, (152, 158, 150)),
                "coal_ore": ("coal_ore", "coal_ore", "coal_ore", False, (96, 96, 96)),
                "iron_ore": ("iron_ore", "iron_ore", "iron_ore", False, (148, 134, 124)),
                "gold_ore": ("gold_ore", "gold_ore", "gold_ore", False, (168, 152, 92)),
                "copper_ore": ("copper_ore", "copper_ore", "copper_ore", False, (132, 126, 112)),
                "redstone_ore": ("redstone_ore", "redstone_ore", "redstone_ore", False, (148, 96, 96)),
                "lapis_ore": ("lapis_ore", "lapis_ore", "lapis_ore", False, (96, 108, 160)),
                "diamond_ore": ("diamond_ore", "diamond_ore", "diamond_ore", False, (102, 168, 168)),
                "emerald_ore": ("emerald_ore", "emerald_ore", "emerald_ore", False, (96, 168, 118)),
                "deepslate_iron_ore": ("deepslate_iron_ore", "deepslate_iron_ore", "deepslate_iron_ore", False, (98, 90, 86)),
                "deepslate_diamond_ore": ("deepslate_diamond_ore", "deepslate_diamond_ore", "deepslate_diamond_ore", False, (68, 118, 122)),
                "crafting_table": ("crafting_table_top", "crafting_table_front", "oak_planks", False, (152, 112, 68)),
                "furnace": ("furnace_top", "furnace_front", "furnace_top", False, (118, 118, 118)),
                "chest": ("oak_planks", "oak_planks", "oak_planks", False, (156, 112, 54)),
                "barrel": ("barrel_top", "barrel_side", "barrel_bottom", False, (134, 100, 62)),
                "bookshelf": ("oak_planks", "bookshelf", "oak_planks", False, (142, 108, 66)),
                "glass": ("glass", "glass", "glass", True, (192, 224, 240)),
                "glowstone": ("glowstone", "glowstone", "glowstone", False, (226, 198, 108)),
                "hay_block": ("hay_block_top", "hay_block_side", "hay_block_top", False, (186, 152, 52)),
                "farmland": ("farmland", "dirt", "dirt", False, (112, 74, 42)),
                "dirt_path": ("dirt_path_top", "dirt_path_side", "dirt", False, (168, 140, 84)),
                "snow_block": ("snow", "snow", "snow", False, (240, 248, 252)),
                "ice": ("ice", "ice", "ice", True, (152, 192, 244)),
                "packed_ice": ("packed_ice", "packed_ice", "packed_ice", False, (138, 180, 244)),
                "netherrack": ("netherrack", "netherrack", "netherrack", False, (112, 52, 50)),
                "soul_sand": ("soul_sand", "soul_sand", "soul_sand", False, (84, 64, 52)),
                "basalt": ("basalt_top", "basalt_side", "basalt_top", False, (84, 84, 90)),
                "blackstone": ("blackstone_top", "blackstone", "blackstone_top", False, (46, 42, 50)),
                "end_stone": ("end_stone", "end_stone", "end_stone", False, (220, 222, 156)),
                "sculk": ("sculk", "sculk", "sculk", False, (12, 34, 44)),
                "sculk_catalyst": ("sculk_catalyst_top", "sculk_catalyst_side", "sculk_catalyst_bottom", False, (18, 52, 62)),
                "sculk_shrieker": ("sculk_shrieker_top", "sculk_shrieker_side", "sculk_shrieker_bottom", False, (16, 48, 58)),
                "moss_block": ("moss_block", "moss_block", "moss_block", False, (88, 122, 52)),
                "white_wool": ("white_wool", "white_wool", "white_wool", False, (232, 236, 238)),
                "red_wool": ("red_wool", "red_wool", "red_wool", False, (176, 52, 46)),
                "pumpkin": ("pumpkin_top", "pumpkin_side", "pumpkin_top", False, (206, 126, 32)),
                "melon": ("melon_top", "melon_side", "melon_top", False, (118, 168, 48)),
                "cactus": ("cactus_top", "cactus_side", "cactus_bottom", False, (86, 134, 52)),
                "sugar_cane": ("sugar_cane", "sugar_cane", "sugar_cane", True, (148, 198, 92)),
                "torch": ("torch", "torch", "torch", True, (244, 212, 92)),
                "lantern": ("lantern", "lantern", "lantern", True, (244, 192, 96)),
            }

            BIOME_TINTS: dict[str, tuple[int, int, int]] = {
                "grass_block_top": (142, 212, 108),
                "oak_leaves": (112, 194, 78),
                "spruce_leaves": (86, 146, 88),
                "birch_leaves": (142, 190, 96),
                "jungle_leaves": (92, 192, 62),
                "acacia_leaves": (136, 186, 72),
                "dark_oak_leaves": (84, 152, 58),
                "water_still": (72, 150, 245),
                "sugar_cane": (158, 216, 108),
            }

            def _is_mostly_grayscale(im: Image.Image) -> bool:
                px = list(im.get_flattened_data()) if hasattr(im, "get_flattened_data") else list(im.getdata())
                total = 0
                gray = 0
                for r, g, b, a in px:
                    if a < 16:
                        continue
                    total += 1
                    if max(abs(r - g), abs(g - b), abs(r - b)) <= 14:
                        gray += 1
                return total > 0 and (gray / total) >= 0.72

            def _tint_tile(im: Image.Image, rgb: tuple[int, int, int]) -> Image.Image:
                out = Image.new("RGBA", im.size)
                src = im.load()
                dst = out.load()
                for y in range(im.height):
                    for x in range(im.width):
                        r, g, b, a = src[x, y]
                        dst[x, y] = (
                            (r * rgb[0]) // 255,
                            (g * rgb[1]) // 255,
                            (b * rgb[2]) // 255,
                            a,
                        )
                return out

            def _make_procedural_tile(rgb: tuple[int, int, int], alpha: bool = False) -> Image.Image:
                im = Image.new("RGBA", (TILE_PX, TILE_PX))
                px = im.load()
                a_val = 200 if alpha else 255
                for y in range(TILE_PX):
                    for x in range(TILE_PX):
                        # Crisp subtle Minecraft-style pixel grain
                        h = ((x * 73 + y * 139 + rgb[0] * 17 + rgb[1] * 31) % 21) - 10
                        border = -8 if (x in (0, 15) or y in (0, 15)) else 0
                        d = h + border
                        px[x, y] = (
                            max(0, min(255, rgb[0] + d)),
                            max(0, min(255, rgb[1] + d)),
                            max(0, min(255, rgb[2] + d)),
                            a_val,
                        )
                return im

            atlas = Image.new("RGBA", (ATLAS_PX, ATLAS_PX), (0, 0, 0, 0))
            tile_idx_map: dict[str, int] = {}
            next_idx = 0

            # Tile 0: neutral stone fallback
            atlas.paste(_make_procedural_tile((132, 138, 146)), (0, 0))
            tile_idx_map["__default__"] = 0
            next_idx = 1

            zf: zipfile.ZipFile | None = None
            try:
                if self._jar_path is not None and self._jar_path.is_file():
                    zf = zipfile.ZipFile(self._jar_path, "r")

                def _get_tile(tex_name: str, fallback_rgb: tuple[int, int, int], is_alpha: bool) -> int:
                    nonlocal next_idx
                    if tex_name in tile_idx_map:
                        return tile_idx_map[tex_name]
                    if next_idx >= GRID * GRID:
                        return 0
                    tile_im: Image.Image | None = None
                    entry = self._block_entries.get(tex_name)
                    if zf is not None and entry is not None:
                        try:
                            with Image.open(io.BytesIO(zf.read(entry))) as raw_im:
                                rgba = raw_im.convert("RGBA")
                                # Handle animated vertical strip textures (e.g. water_still 16x512)
                                if rgba.height > rgba.width and rgba.width > 0:
                                    rgba = rgba.crop((0, 0, rgba.width, rgba.width))
                                if rgba.size != (TILE_PX, TILE_PX):
                                    rgba = rgba.resize((TILE_PX, TILE_PX), Image.Resampling.NEAREST)
                                if tex_name in BIOME_TINTS and _is_mostly_grayscale(rgba):
                                    rgba = _tint_tile(rgba, BIOME_TINTS[tex_name])
                                if tex_name == "water_still":
                                    # Keep alpha opaque; Three.js waterMat handles crisp uniform translucency
                                    src = rgba.load()
                                    for yy in range(TILE_PX):
                                        for xx in range(TILE_PX):
                                            rr, gg, bb, aa = src[xx, yy]
                                            src[xx, yy] = (rr, gg, bb, min(aa, 235))
                                tile_im = rgba
                        except Exception:
                            tile_im = None
                    if tile_im is None:
                        tile_im = _make_procedural_tile(fallback_rgb, alpha=is_alpha)
                    idx = next_idx
                    next_idx += 1
                    gx = (idx % GRID) * TILE_PX
                    gy = (idx // GRID) * TILE_PX
                    atlas.paste(tile_im, (gx, gy))
                    tile_idx_map[tex_name] = idx
                    return idx

                blocks_manifest: dict[str, dict[str, Any]] = {}
                for blk_name, (t_tex, s_tex, b_tex, is_alpha, fb_rgb) in CATALOG.items():
                    ti = _get_tile(t_tex, fb_rgb, is_alpha)
                    si = _get_tile(s_tex, fb_rgb, is_alpha)
                    bi = _get_tile(b_tex, fb_rgb, is_alpha)
                    blocks_manifest[blk_name] = {
                        "top": ti,
                        "side": si,
                        "bottom": bi,
                        "alpha": bool(is_alpha),
                    }
            finally:
                if zf is not None:
                    zf.close()

            buf = io.BytesIO()
            atlas.save(buf, format="PNG")
            manifest = {
                "grid": GRID,
                "tilePx": TILE_PX,
                "tilesUsed": next_idx,
                "source": self._jar_path.name if self._jar_path else "procedural",
                "defaultTile": 0,
                "blocks": blocks_manifest,
            }
            self._atlas_cache = (buf.getvalue(), manifest)
            return self._atlas_cache
