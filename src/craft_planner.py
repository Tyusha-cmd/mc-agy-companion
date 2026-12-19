"""Pure-stdlib recursive multi-step MC 26.2 craft planner & suggestion engine (0 LLM)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
KB_RECIPES_PATH = ROOT_DIR / "kb" / "recipes_index.json"
KB_ITEMS_PATH = ROOT_DIR / "kb" / "items_zh.json"

_RECIPES_CACHE: list[dict[str, Any]] | None = None
_ITEMS_ZH_CACHE: dict[str, str] | None = None

TAG_EXPANSIONS: dict[str, list[str]] = {
    "minecraft:planks": [
        "oak_planks", "spruce_planks", "birch_planks", "jungle_planks",
        "acacia_planks", "dark_oak_planks", "cherry_planks", "pale_oak_planks",
        "mangrove_planks", "bamboo_planks", "crimson_planks", "warped_planks",
    ],
    "minecraft:logs": [
        "oak_log", "spruce_log", "birch_log", "jungle_log",
        "acacia_log", "dark_oak_log", "cherry_log", "pale_oak_log",
        "mangrove_log", "crimson_stem", "warped_stem",
    ],
    "minecraft:logs_that_burn": [
        "oak_log", "spruce_log", "birch_log", "jungle_log",
        "acacia_log", "dark_oak_log", "cherry_log", "pale_oak_log", "mangrove_log",
    ],
    "minecraft:oak_logs": ["oak_log", "stripped_oak_log", "oak_wood"],
    "minecraft:birch_logs": ["birch_log", "stripped_birch_log", "birch_wood"],
    "minecraft:spruce_logs": ["spruce_log", "stripped_spruce_log", "spruce_wood"],
    "minecraft:jungle_logs": ["jungle_log", "stripped_jungle_log", "jungle_wood"],
    "minecraft:acacia_logs": ["acacia_log", "stripped_acacia_log", "acacia_wood"],
    "minecraft:dark_oak_logs": ["dark_oak_log", "stripped_dark_oak_log", "dark_oak_wood"],
    "minecraft:cherry_logs": ["cherry_log", "stripped_cherry_log", "cherry_wood"],
    "minecraft:pale_oak_logs": ["pale_oak_log", "stripped_pale_oak_log", "pale_oak_wood"],
    "minecraft:mangrove_logs": ["mangrove_log", "stripped_mangrove_log", "mangrove_wood"],
    "minecraft:wooden_slabs": [
        "oak_slab", "spruce_slab", "birch_slab", "jungle_slab",
        "acacia_slab", "dark_oak_slab", "cherry_slab", "pale_oak_slab",
        "mangrove_slab", "bamboo_slab",
    ],
    "minecraft:stone_crafting_materials": ["cobblestone", "cobbled_deepslate", "blackstone"],
    "minecraft:stone_tool_materials": ["cobblestone", "cobbled_deepslate", "blackstone"],
    "minecraft:coals": ["coal", "charcoal"],
    "minecraft:wool": [
        "white_wool", "light_gray_wool", "gray_wool", "black_wool", "brown_wool",
        "red_wool", "orange_wool", "yellow_wool", "lime_wool", "green_wool",
        "cyan_wool", "light_blue_wool", "blue_wool", "purple_wool", "magenta_wool", "pink_wool",
    ],
    "minecraft:iron_tool_materials": ["iron_ingot"],
    "minecraft:diamond_tool_materials": ["diamond"],
}

# Exact ingredient counts for common survival/redstone recipes because recipes_index.json
# deduplicates ingredient IDs without preserving the pattern->key mapping.
EXACT_RECIPE_INGREDIENTS: dict[str, tuple[int, bool, list[tuple[str, int]]]] = {
    # item_id: (yield_count, needs_table, [(ingredient_or_tag, qty_per_craft), ...])
    "stick": (4, False, [("#minecraft:planks", 2)]),
    "crafting_table": (1, False, [("#minecraft:planks", 4)]),
    "torch": (4, False, [("#minecraft:coals", 1), ("stick", 1)]),
    "chest": (1, True, [("#minecraft:planks", 8)]),
    "barrel": (1, True, [("#minecraft:planks", 6), ("#minecraft:wooden_slabs", 2)]),
    "furnace": (1, True, [("#minecraft:stone_crafting_materials", 8)]),
    "blast_furnace": (1, True, [("iron_ingot", 5), ("furnace", 1), ("smooth_stone", 3)]),
    "smoker": (1, True, [("furnace", 1), ("#minecraft:logs", 4)]),
    "shield": (1, True, [("#minecraft:planks", 6), ("iron_ingot", 1)]),
    "bundle": (1, False, [("leather", 1), ("string", 1)]),
    "bucket": (1, True, [("iron_ingot", 3)]),
    "shears": (1, False, [("iron_ingot", 2)]),
    "flint_and_steel": (1, False, [("iron_ingot", 1), ("flint", 1)]),
    "spyglass": (1, True, [("amethyst_shard", 1), ("copper_ingot", 2)]),
    "compass": (1, True, [("iron_ingot", 4), ("redstone", 1)]),
    "bow": (1, True, [("stick", 3), ("string", 3)]),
    "fishing_rod": (1, True, [("stick", 3), ("string", 2)]),
    "wooden_pickaxe": (1, True, [("#minecraft:planks", 3), ("stick", 2)]),
    "stone_pickaxe": (1, True, [("#minecraft:stone_tool_materials", 3), ("stick", 2)]),
    "iron_pickaxe": (1, True, [("iron_ingot", 3), ("stick", 2)]),
    "diamond_pickaxe": (1, True, [("diamond", 3), ("stick", 2)]),
    "wooden_axe": (1, True, [("#minecraft:planks", 3), ("stick", 2)]),
    "stone_axe": (1, True, [("#minecraft:stone_tool_materials", 3), ("stick", 2)]),
    "iron_axe": (1, True, [("iron_ingot", 3), ("stick", 2)]),
    "diamond_axe": (1, True, [("diamond", 3), ("stick", 2)]),
    "wooden_sword": (1, True, [("#minecraft:planks", 2), ("stick", 1)]),
    "stone_sword": (1, True, [("#minecraft:stone_tool_materials", 2), ("stick", 1)]),
    "iron_sword": (1, True, [("iron_ingot", 2), ("stick", 1)]),
    "diamond_sword": (1, True, [("diamond", 2), ("stick", 1)]),
    "iron_shovel": (1, True, [("iron_ingot", 1), ("stick", 2)]),
    "iron_helmet": (1, True, [("iron_ingot", 5)]),
    "iron_chestplate": (1, True, [("iron_ingot", 8)]),
    "iron_leggings": (1, True, [("iron_ingot", 7)]),
    "iron_boots": (1, True, [("iron_ingot", 4)]),
    "iron_block": (1, True, [("iron_ingot", 9)]),
    "anvil": (1, True, [("iron_block", 3), ("iron_ingot", 4)]),
    "hopper": (1, True, [("iron_ingot", 5), ("chest", 1)]),
    "piston": (1, True, [("#minecraft:planks", 3), ("cobblestone", 4), ("iron_ingot", 1), ("redstone", 1)]),
    "sticky_piston": (1, False, [("piston", 1), ("slime_ball", 1)]),
    "observer": (1, True, [("cobblestone", 6), ("redstone", 2), ("quartz", 1)]),
    "redstone_torch": (1, False, [("redstone", 1), ("stick", 1)]),
    "repeater": (1, True, [("redstone_torch", 2), ("redstone", 1), ("stone", 3)]),
    "comparator": (1, True, [("redstone_torch", 3), ("quartz", 1), ("stone", 3)]),
    "bookshelf": (1, True, [("#minecraft:planks", 6), ("book", 3)]),
    "book": (1, False, [("paper", 3), ("leather", 1)]),
    "paper": (3, True, [("sugar_cane", 3)]),
    "enchanting_table": (1, True, [("book", 1), ("diamond", 2), ("obsidian", 4)]),
    "lantern": (1, True, [("iron_nugget", 8), ("torch", 1)]),
    "iron_nugget": (9, False, [("iron_ingot", 1)]),
    "bread": (1, True, [("wheat", 3)]),
    "white_bed": (1, True, [("white_wool", 3), ("#minecraft:planks", 3)]),
    "ladder": (3, True, [("stick", 7)]),
    "glass_pane": (16, True, [("glass", 6)]),
}

SMELT_SOURCES: dict[str, str] = {
    "iron_ingot": "raw_iron",
    "gold_ingot": "raw_gold",
    "copper_ingot": "raw_copper",
    "glass": "sand",
    "stone": "cobblestone",
    "smooth_stone": "stone",
    "charcoal": "oak_log",
    "cooked_beef": "beef",
    "cooked_porkchop": "porkchop",
    "cooked_chicken": "chicken",
    "cooked_mutton": "mutton",
    "baked_potato": "potato",
}

SUGGESTION_TARGETS: list[tuple[str, int]] = [
    ("shield", 1),
    ("bundle", 1),
    ("iron_pickaxe", 1),
    ("iron_axe", 1),
    ("bucket", 1),
    ("torch", 4),
    ("anvil", 1),
    ("enchanting_table", 1),
    ("spyglass", 1),
    ("hopper", 1),
    ("piston", 1),
    ("observer", 1),
    ("repeater", 1),
    ("comparator", 1),
    ("bookshelf", 1),
]


def strip_ns(item_id: str) -> str:
    s = str(item_id or "").strip().lower()
    if s.startswith("minecraft:"):
        return s[10:]
    return s


def load_items_zh() -> dict[str, str]:
    global _ITEMS_ZH_CACHE
    if _ITEMS_ZH_CACHE is not None:
        return _ITEMS_ZH_CACHE
    out: dict[str, str] = {}
    if KB_ITEMS_PATH.exists():
        try:
            raw = json.loads(KB_ITEMS_PATH.read_text(encoding="utf-8", errors="replace"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    key = str(k).lower()
                    for prefix in (
                        "item.minecraft.",
                        "block.minecraft.",
                        "entity.minecraft.",
                        "biome.minecraft.",
                        "enchantment.minecraft.",
                        "effect.minecraft.",
                        "minecraft.",
                    ):
                        if key.startswith(prefix):
                            key = key[len(prefix):]
                            break
                    if isinstance(v, str) and key not in out:
                        out[key] = v
        except Exception:
            pass
    _ITEMS_ZH_CACHE = out
    return out


def item_zh(item_id: str) -> str:
    clean = strip_ns(item_id)
    if clean.startswith("#"):
        tag_name = clean[1:].replace("minecraft:", "")
        return {"planks": "任意木板", "logs": "任意原木", "coals": "煤炭/木炭"}.get(tag_name, tag_name)
    return load_items_zh().get(clean, clean)


def load_recipes() -> list[dict[str, Any]]:
    global _RECIPES_CACHE
    if _RECIPES_CACHE is not None:
        return _RECIPES_CACHE
    out: list[dict[str, Any]] = []
    if KB_RECIPES_PATH.exists():
        try:
            raw = json.loads(KB_RECIPES_PATH.read_text(encoding="utf-8", errors="replace"))
            if isinstance(raw, list):
                out = raw
        except Exception:
            pass
    _RECIPES_CACHE = out
    return out


def _index_recipes_by_result(recipes: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    idx: dict[str, list[dict[str, Any]]] = {}
    for r in recipes:
        res = strip_ns(str(r.get("result") or ""))
        if not res:
            continue
        rtype = str(r.get("type") or "")
        if rtype.startswith("crafting_special") or rtype in ("crafting_transmute", "smithing_trim"):
            continue
        idx.setdefault(res, []).append(r)
    return idx


def _normalize_counts(counts: dict[str, int] | list[dict[str, Any]] | None) -> dict[str, int]:
    out: dict[str, int] = {}
    if not counts:
        return out
    if isinstance(counts, dict):
        for k, v in counts.items():
            iid = strip_ns(str(k))
            try:
                qty = int(v)
            except Exception:
                continue
            if iid and qty > 0:
                out[iid] = out.get(iid, 0) + qty
    elif isinstance(counts, list):
        for it in counts:
            if not isinstance(it, dict):
                continue
            iid = strip_ns(str(it.get("name") or it.get("id") or ""))
            try:
                qty = int(it.get("count") or 0)
            except Exception:
                continue
            if iid and qty > 0:
                out[iid] = out.get(iid, 0) + qty
    return out


def _resolve_tag_candidates(tag: str) -> list[str]:
    clean = tag if tag.startswith("minecraft:") else (tag[1:] if tag.startswith("#") else f"minecraft:{tag}")
    if clean in TAG_EXPANSIONS:
        return TAG_EXPANSIONS[clean]
    if tag in TAG_EXPANSIONS:
        return TAG_EXPANSIONS[tag]
    return []


def _choose_recipe_ingredients(item_id: str, recipe_index: dict[str, list[dict[str, Any]]]) -> tuple[str, int, bool, list[tuple[str, int]], str] | None:
    """Return (kind, yield_count, needs_table, [(ing, qty)], recipe_id) for crafting or smelting."""
    if item_id in EXACT_RECIPE_INGREDIENTS:
        y_cnt, needs_table, ings = EXACT_RECIPE_INGREDIENTS[item_id]
        return ("craft", y_cnt, needs_table, ings, f"minecraft:{item_id}")

    cands = recipe_index.get(item_id) or []
    # Prefer crafting_shaped / crafting_shapeless over stonecutting / smelting
    crafting = [r for r in cands if str(r.get("type") or "") in ("crafting_shaped", "crafting_shapeless")]
    if crafting:
        r = crafting[0]
        raw_ings = [str(x) for x in (r.get("ingredients") or []) if x]
        y_cnt = max(1, int(r.get("count") or 1))
        pattern = r.get("pattern")
        needs_table = False
        ing_pairs: list[tuple[str, int]] = []
        if isinstance(pattern, list) and pattern:
            needs_table = len(pattern) > 2 or any(len(str(row)) > 2 for row in pattern)
            slots_used = sum(1 for row in pattern for ch in str(row) if ch != " ")
            if len(raw_ings) == 1:
                ing_pairs = [(raw_ings[0], max(1, slots_used))]
            elif raw_ings:
                # Best effort distribution when key mapping isn't in index
                for idx, ig in enumerate(raw_ings):
                    ing_pairs.append((ig, 1 if idx < len(raw_ings) else 1))
        else:
            needs_table = len(raw_ings) > 4
            ing_pairs = [(ig, 1) for ig in raw_ings]
        if ing_pairs:
            return ("craft", y_cnt, needs_table, ing_pairs, str(r.get("id") or f"minecraft:{item_id}"))

    if item_id in SMELT_SOURCES:
        return ("smelt", 1, False, [(SMELT_SOURCES[item_id], 1)], f"minecraft:{item_id}")

    smelting = [r for r in cands if str(r.get("type") or "") in ("smelting", "blasting", "smoking")]
    if smelting:
        r = smelting[0]
        raw_ings = [str(x) for x in (r.get("ingredients") or []) if x]
        if raw_ings:
            return ("smelt", max(1, int(r.get("count") or 1)), False, [(raw_ings[0], 1)], str(r.get("id") or f"minecraft:{item_id}"))

    return None


def plan_craft(
    target: str,
    qty: int = 1,
    bot_inv: dict[str, int] | list[dict[str, Any]] | None = None,
    chest_totals: dict[str, int] | None = None,
    *,
    max_depth: int = 6,
    recipes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Recursively plan how to obtain/craft `qty` of `target` using bot inventory + indexed chests."""
    target_id = strip_ns(target)
    want_qty = max(1, int(qty or 1))
    if not target_id:
        return {"ok": False, "target": "", "qty": want_qty, "steps": [], "missing": [{"item": "", "zh": "", "need": want_qty, "have": 0}]}

    inv_pool = _normalize_counts(bot_inv)
    chest_pool = _normalize_counts(chest_totals)
    rec_list = recipes if recipes is not None else load_recipes()
    recipe_index = _index_recipes_by_result(rec_list)

    steps: list[dict[str, Any]] = []
    missing_map: dict[str, dict[str, Any]] = {}
    placed_table = False
    placed_furnace = False

    def _add_missing(iid: str, deficit: int, have: int) -> None:
        clean = strip_ns(iid)
        if clean in missing_map:
            missing_map[clean]["need"] += deficit
        else:
            missing_map[clean] = {
                "item": clean,
                "zh": item_zh(clean),
                "need": deficit,
                "have": have,
            }

    def _consume_from_pools(iid: str, need: int, allow_chest: bool = True) -> int:
        used = 0
        from_inv = min(inv_pool.get(iid, 0), need)
        if from_inv > 0:
            inv_pool[iid] -= from_inv
            used += from_inv
        rem = need - used
        if rem > 0 and allow_chest and chest_pool.get(iid, 0) > 0:
            from_chest = min(chest_pool[iid], rem)
            chest_pool[iid] -= from_chest
            steps.append({"kind": "withdraw", "item": iid, "count": from_chest})
            used += from_chest
        return used

    def _ensure_item(ing_spec: str, need: int, depth: int, visiting: set[str], allow_use_existing: bool = True) -> None:
        nonlocal placed_table, placed_furnace
        if need <= 0:
            return

        # Tag resolution: e.g. #minecraft:planks
        if ing_spec.startswith("#"):
            cands = _resolve_tag_candidates(ing_spec[1:])
            if not cands:
                _add_missing(ing_spec, need, 0)
                return
            rem = need
            if allow_use_existing:
                for c in cands:
                    if rem <= 0:
                        break
                    rem -= _consume_from_pools(c, rem)
            if rem > 0:
                # Try crafting concrete candidate that already has raw material (e.g. planks from logs)
                chosen = None
                for c in cands:
                    if c in visiting:
                        continue
                    spec = _choose_recipe_ingredients(c, recipe_index)
                    if not spec:
                        continue
                    # Pick planks whose log exists in inv/chest
                    for sub_ing, _sub_q in spec[3]:
                        sub_cands = _resolve_tag_candidates(sub_ing[1:]) if sub_ing.startswith("#") else [strip_ns(sub_ing)]
                        if any(inv_pool.get(sc, 0) + chest_pool.get(sc, 0) > 0 for sc in sub_cands):
                            chosen = c
                            break
                    if chosen:
                        break
                if chosen and depth < max_depth:
                    _ensure_item(chosen, rem, depth + 1, visiting | {ing_spec}, allow_use_existing=False)
                else:
                    have_total = need - rem
                    _add_missing(ing_spec, rem, have_total)
            return

        iid = strip_ns(ing_spec)
        if iid in visiting:
            _add_missing(iid, need, inv_pool.get(iid, 0) + chest_pool.get(iid, 0))
            return

        rem = need
        if allow_use_existing:
            rem -= _consume_from_pools(iid, rem)
        if rem <= 0:
            return

        if depth >= max_depth:
            _add_missing(iid, rem, inv_pool.get(iid, 0) + chest_pool.get(iid, 0))
            return

        rec = _choose_recipe_ingredients(iid, recipe_index)
        if rec is None:
            _add_missing(iid, rem, inv_pool.get(iid, 0) + chest_pool.get(iid, 0))
            return

        kind, y_cnt, needs_table, ings, rec_id = rec
        times = math.ceil(rem / max(1, y_cnt))
        next_visiting = visiting | {iid}

        for sub_ing, sub_qty in ings:
            _ensure_item(sub_ing, sub_qty * times, depth + 1, next_visiting, allow_use_existing=True)

        if kind == "smelt":
            if not placed_furnace:
                steps.append({"kind": "place_furnace", "item": "furnace", "count": 1})
                placed_furnace = True
            steps.append({
                "kind": "smelt",
                "item": iid,
                "count": rem,
                "craft_times": times,
                "needs_table": False,
                "recipe_id": rec_id,
            })
        else:
            if needs_table and not placed_table:
                steps.append({"kind": "place_table", "item": "crafting_table", "count": 1})
                placed_table = True
            steps.append({
                "kind": "craft",
                "item": iid,
                "count": times * y_cnt,
                "craft_times": times,
                "needs_table": needs_table,
                "recipe_id": rec_id,
            })

        surplus = times * y_cnt - rem
        if surplus > 0:
            inv_pool[iid] = inv_pool.get(iid, 0) + surplus

    # Always attempt to craft the requested target itself (even if user already owns one).
    _ensure_item(target_id, want_qty, 0, set(), allow_use_existing=False)
    missing = list(missing_map.values())
    return {
        "ok": len(missing) == 0,
        "target": target_id,
        "qty": want_qty,
        "steps": steps,
        "missing": missing,
    }


def compute_craft_suggestions(
    bot_inv: dict[str, int] | list[dict[str, Any]] | None = None,
    chest_totals: dict[str, int] | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Return top craftable / almost-craftable useful survival & redstone upgrades."""
    inv = _normalize_counts(bot_inv)
    chests = _normalize_counts(chest_totals)
    recipes = load_recipes()
    craftable: list[dict[str, Any]] = []
    near: list[dict[str, Any]] = []

    for iid, qty in SUGGESTION_TARGETS:
        # Skip tools/upgrades bot already carries in inventory if not consumables
        if iid not in ("torch", "hopper", "piston", "observer", "repeater", "comparator", "bookshelf") and inv.get(iid, 0) > 0:
            continue
        res = plan_craft(iid, qty, bot_inv=inv, chest_totals=chests, recipes=recipes)
        entry = {
            "id": iid,
            "name_zh": item_zh(iid),
            "can_craft": bool(res["ok"]),
            "missing": [
                {"id": m["item"], "zh": m["zh"], "need": m["need"]}
                for m in (res["missing"] or [])[:3]
            ],
        }
        if res["ok"]:
            craftable.append(entry)
        elif len(res["missing"]) <= 2:
            near.append(entry)

    out = craftable + near
    return out[: max(1, min(8, int(limit or 5)))]
