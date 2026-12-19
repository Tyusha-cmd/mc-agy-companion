"""Search the extracted MC 26.2 + installed mods knowledge base."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KB_DIR = ROOT / "kb"


def _load(name: str):
    path = KB_DIR / name
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None


def search(query: str, limit: int = 12) -> dict:
    q = query.strip().lower()
    if not q:
        return {"error": "Empty query"}

    items = _load("items_zh.json") or {}
    recipes = _load("recipes_index.json") or []
    advancements = _load("advancements_zh.json") or []
    mods = _load("installed_mods.json") or []

    matched_items = []
    for k, v in items.items():
        if q in k.lower() or q in str(v).lower():
            matched_items.append({"key": k, "zh": v})
            if len(matched_items) >= limit:
                break

    matched_recipes = []
    for r in recipes:
        blob = " ".join(
            [
                str(r.get("id", "")),
                str(r.get("result", "")),
                str(r.get("result_zh", "")),
                " ".join(str(x) for x in r.get("ingredients", [])),
                " ".join(str(x) for x in r.get("ingredients_zh", [])),
            ]
        ).lower()
        if q in blob:
            matched_recipes.append(r)
            if len(matched_recipes) >= limit:
                break

    matched_adv = []
    for a in advancements:
        blob = " ".join(
            [
                str(a.get("id", "")),
                str(a.get("title_zh", "")),
                str(a.get("title_en", "")),
                str(a.get("desc_zh", "")),
            ]
        ).lower()
        if q in blob:
            matched_adv.append(a)
            if len(matched_adv) >= limit:
                break

    matched_mods = []
    for m in mods:
        blob = " ".join(
            [
                str(m.get("id", "")),
                str(m.get("name", "")),
                str(m.get("description", "")),
            ]
        ).lower()
        if q in blob:
            matched_mods.append(m)
            if len(matched_mods) >= limit:
                break

    return {
        "query": query,
        "items": matched_items,
        "recipes": matched_recipes,
        "advancements": matched_adv,
        "mods": matched_mods,
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        print("Usage: python tools/mc_kb_lookup.py <keyword>", file=sys.stderr)
        sys.exit(1)
    query = " ".join(sys.argv[1:])
    print(json.dumps(search(query), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
