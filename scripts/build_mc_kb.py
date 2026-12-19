"""Build MC 26.2 + installed mods knowledge base from local CurseForge files."""

from __future__ import annotations

import argparse
import json
import os
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
KB_DIR = ROOT / "kb"


def _detect_mc_install() -> Path:
    cf = Path.home() / "curseforge" / "minecraft" / "Install"
    if (cf / "versions").exists():
        return cf
    appdata = os.environ.get("APPDATA", "")
    if appdata and (Path(appdata) / ".minecraft" / "versions").exists():
        return Path(appdata) / ".minecraft"
    return cf


def _detect_mc_version(install_dir: Path, mods_dir: Path | None = None) -> str:
    # 1. Prefer the exact gameVersion of the detected CurseForge instance (minecraftinstance.json)
    if mods_dir is not None:
        inst_json = mods_dir.parent / "minecraftinstance.json"
        if inst_json.exists():
            try:
                inst = json.loads(inst_json.read_text(encoding="utf-8", errors="replace"))
                gv = str(inst.get("gameVersion") or "").strip()
                if gv and (install_dir / "versions" / gv / f"{gv}.jar").exists():
                    return gv
            except Exception:
                pass
    # 2. Fallback: pick newest non-snapshot jar (preferring 26.x with existing zh_cn asset)
    versions_dir = install_dir / "versions"
    if versions_dir.exists():
        jars = [
            d.name for d in versions_dir.iterdir()
            if d.is_dir() and (d / f"{d.name}.jar").exists() and "snapshot" not in d.name.lower()
        ]
        v26 = sorted([v for v in jars if v.startswith("26.")], reverse=True)
        for cand in v26 + sorted(jars, reverse=True):
            vjson = versions_dir / cand / f"{cand}.json"
            if vjson.exists():
                try:
                    idx_id = json.loads(vjson.read_text(encoding="utf-8")).get("assetIndex", {}).get("id")
                    idx_p = install_dir / "assets" / "indexes" / f"{idx_id}.json"
                    if idx_p.exists():
                        obj = json.loads(idx_p.read_text(encoding="utf-8")).get("objects", {}).get("minecraft/lang/zh_cn.json")
                        if obj and (install_dir / "assets" / "objects" / obj["hash"][:2] / obj["hash"]).exists():
                            return cand
                except Exception:
                    pass
        if v26:
            return v26[0]
        if jars:
            return sorted(jars, reverse=True)[0]
    return "26.2"


def _detect_mods_dir() -> Path | None:
    cfg_path = ROOT / "config.json"
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            log_p = str(cfg.get("mc_log_path") or "").strip()
            if log_p:
                cand = Path(log_p).parent.parent / "mods"
                if cand.exists():
                    return cand
        except Exception:
            pass
    cf_inst = Path.home() / "curseforge" / "minecraft" / "Instances"
    if cf_inst.exists():
        dirs = [d for d in cf_inst.iterdir() if d.is_dir() and (d / "mods").exists()]
        if dirs:
            dirs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
            return dirs[0] / "mods"
    appdata = os.environ.get("APPDATA", "")
    if appdata and (Path(appdata) / ".minecraft" / "mods").exists():
        return Path(appdata) / ".minecraft" / "mods"
    return None


CF_INSTALL = _detect_mc_install()
MODS_DIR = _detect_mods_dir()
MC_VERSION = _detect_mc_version(CF_INSTALL, MODS_DIR)


def _load_zh_and_en(jar: zipfile.ZipFile, install_dir: Path, mc_version: str) -> tuple[dict[str, str], dict[str, str]]:
    en_us: dict[str, str] = {}
    if "assets/minecraft/lang/en_us.json" in jar.namelist():
        en_us = json.loads(jar.read("assets/minecraft/lang/en_us.json").decode("utf-8"))

    zh_cn: dict[str, str] = {}
    version_json_path = install_dir / "versions" / mc_version / f"{mc_version}.json"
    if version_json_path.exists():
        vdata = json.loads(version_json_path.read_text(encoding="utf-8"))
        idx_id = vdata.get("assetIndex", {}).get("id")
        if idx_id:
            idx_path = install_dir / "assets" / "indexes" / f"{idx_id}.json"
            if idx_path.exists():
                idx_data = json.loads(idx_path.read_text(encoding="utf-8"))
                obj = idx_data.get("objects", {}).get("minecraft/lang/zh_cn.json")
                if obj and "hash" in obj:
                    h = obj["hash"]
                    zh_path = install_dir / "assets" / "objects" / h[:2] / h
                    if zh_path.exists():
                        zh_cn = json.loads(zh_path.read_text(encoding="utf-8"))

    return zh_cn, en_us


def _translate_item(item_id: str, zh_cn: dict[str, str], en_us: dict[str, str]) -> str:
    if not item_id:
        return ""
    if item_id.startswith("#"):
        return f"标签:{item_id[1:]}"
    raw = item_id.split(":", 1)[-1]
    ns = item_id.split(":", 1)[0] if ":" in item_id else "minecraft"
    for prefix in (f"item.{ns}.{raw}", f"block.{ns}.{raw}"):
        if prefix in zh_cn:
            return zh_cn[prefix]
        if prefix in en_us:
            return en_us[prefix]
    return item_id


def _flatten_ingredient(ing: Any) -> list[str]:
    out: list[str] = []
    if isinstance(ing, str):
        out.append(ing)
    elif isinstance(ing, list):
        for x in ing:
            out.extend(_flatten_ingredient(x))
    elif isinstance(ing, dict):
        if "item" in ing and isinstance(ing["item"], str):
            out.append(ing["item"])
        elif "tag" in ing and isinstance(ing["tag"], str):
            out.append("#" + ing["tag"])
    return out


def _extract_items_zh(zh_cn: dict[str, str], en_us: dict[str, str]) -> dict[str, str]:
    prefixes = (
        "item.minecraft.",
        "block.minecraft.",
        "entity.minecraft.",
        "biome.minecraft.",
        "enchantment.minecraft.",
        "effect.minecraft.",
    )
    items: dict[str, str] = {}
    keys = set(en_us.keys()) | set(zh_cn.keys())
    for k in sorted(keys):
        if any(k.startswith(p) for p in prefixes):
            items[k] = zh_cn.get(k) or en_us.get(k, "")
    return items


def _extract_recipes(
    jar: zipfile.ZipFile, zh_cn: dict[str, str], en_us: dict[str, str]
) -> list[dict[str, Any]]:
    recipes: list[dict[str, Any]] = []
    for name in sorted(jar.namelist()):
        if not name.startswith("data/minecraft/recipe/") or not name.endswith(".json"):
            continue
        try:
            data = json.loads(jar.read(name).decode("utf-8"))
        except Exception:
            continue
        rid = name.removeprefix("data/minecraft/recipe/").removesuffix(".json")
        rtype = str(data.get("type", "")).removeprefix("minecraft:")
        res = data.get("result")
        res_id = ""
        res_count = 1
        if isinstance(res, dict):
            res_id = str(res.get("id", ""))
            res_count = int(res.get("count", 1))
        elif isinstance(res, str):
            res_id = res

        ingredients: list[str] = []
        if "key" in data and isinstance(data["key"], dict):
            for v in data["key"].values():
                ingredients.extend(_flatten_ingredient(v))
        elif "ingredients" in data:
            ingredients.extend(_flatten_ingredient(data["ingredients"]))
        elif "ingredient" in data:
            ingredients.extend(_flatten_ingredient(data["ingredient"]))
        for extra_k in ("template", "base", "addition"):
            if extra_k in data:
                ingredients.extend(_flatten_ingredient(data[extra_k]))

        # Deduplicate preserving order
        seen = set()
        uniq_ing = []
        for x in ingredients:
            if x not in seen:
                seen.add(x)
                uniq_ing.append(x)

        rec: dict[str, Any] = {
            "id": f"minecraft:{rid}",
            "type": rtype,
            "result": res_id,
            "result_zh": _translate_item(res_id, zh_cn, en_us),
            "count": res_count,
            "ingredients": uniq_ing,
            "ingredients_zh": [_translate_item(x, zh_cn, en_us) for x in uniq_ing],
        }
        if "pattern" in data:
            rec["pattern"] = data["pattern"]
        recipes.append(rec)
    return recipes


def _resolve_text(node: Any, zh_cn: dict[str, str], en_us: dict[str, str]) -> tuple[str, str]:
    if isinstance(node, dict) and "translate" in node:
        key = node["translate"]
        return zh_cn.get(key, en_us.get(key, key)), en_us.get(key, key)
    if isinstance(node, str):
        return node, node
    return "", ""


def _extract_advancements(
    jar: zipfile.ZipFile, zh_cn: dict[str, str], en_us: dict[str, str]
) -> list[dict[str, Any]]:
    advs: list[dict[str, Any]] = []
    for name in sorted(jar.namelist()):
        if not name.startswith("data/minecraft/advancement/") or not name.endswith(".json"):
            continue
        if name.startswith("data/minecraft/advancement/recipes/"):
            continue
        try:
            data = json.loads(jar.read(name).decode("utf-8"))
        except Exception:
            continue
        disp = data.get("display")
        if not disp:
            continue
        aid = name.removeprefix("data/minecraft/advancement/").removesuffix(".json")
        title_zh, title_en = _resolve_text(disp.get("title"), zh_cn, en_us)
        desc_zh, desc_en = _resolve_text(disp.get("description"), zh_cn, en_us)
        advs.append(
            {
                "id": f"minecraft:{aid}",
                "title_zh": title_zh,
                "title_en": title_en,
                "desc_zh": desc_zh,
                "frame": disp.get("frame", "task"),
            }
        )
    return advs


def _extract_enchantments(
    jar: zipfile.ZipFile, zh_cn: dict[str, str], en_us: dict[str, str]
) -> list[dict[str, Any]]:
    enchs: list[dict[str, Any]] = []
    for name in sorted(jar.namelist()):
        if not name.startswith("data/minecraft/enchantment/") or not name.endswith(".json"):
            continue
        try:
            data = json.loads(jar.read(name).decode("utf-8"))
        except Exception:
            continue
        eid = name.removeprefix("data/minecraft/enchantment/").removesuffix(".json")
        name_zh, name_en = _resolve_text(data.get("description"), zh_cn, en_us)
        enchs.append(
            {
                "id": f"minecraft:{eid}",
                "name_zh": name_zh,
                "name_en": name_en,
                "max_level": data.get("max_level", 1),
                "anvil_cost": data.get("anvil_cost", 1),
                "supported_items": data.get("supported_items"),
            }
        )
    return enchs


def _extract_mods(mods_dir: Path | None) -> list[dict[str, Any]]:
    mods: list[dict[str, Any]] = []
    if mods_dir is None or not mods_dir.exists():
        return mods
    for jar_path in sorted(mods_dir.glob("*.jar")):
        try:
            with zipfile.ZipFile(jar_path, "r") as z:
                if "fabric.mod.json" not in z.namelist():
                    continue
                meta = json.loads(z.read("fabric.mod.json").decode("utf-8", errors="replace"), strict=False)
                mods.append(
                    {
                        "file": jar_path.name,
                        "id": meta.get("id", ""),
                        "name": meta.get("name", ""),
                        "version": meta.get("version", ""),
                        "environment": meta.get("environment", "*"),
                        "description": " ".join(str(meta.get("description", "")).split())[:200],
                    }
                )
        except Exception:
            continue
    return mods


def _build_summary(
    mc_version: str,
    mods_dir: Path | None,
    items_count: int,
    recipes_count: int,
    adv_count: int,
    ench_count: int,
    mods: list[dict[str, Any]],
) -> str:
    mod_names = [f"{m['name']} ({m['version']})" for m in mods if m.get("name")]
    mods_line = "、".join(mod_names) if mod_names else "（未检测到模组）"
    inst_name = mods_dir.parent.name if mods_dir is not None else "默认实例"
    text = f"""# MC {mc_version} + {inst_name} 实例知识摘要

- **游戏版本**：Minecraft Java Edition **{mc_version}**
- **本地知识库规模**：{items_count} 条中英译名、{recipes_count} 条合成/烧炼配方、{adv_count} 条进度、{ench_count} 条附魔、{len(mods)} 个已装模组。

## 重要提示（26.x 新版本注意）
- 26.x 使用新版年份版本号（不再叫 1.21.x / 1.22）。
- 涉及冷门配方、物品译名、方块属性、村民交易/掉落或新机制时，**先查本地工具** `python tools/mc_kb_lookup.py <关键词>`，仍不确定再联网查 `minecraft.wiki`，绝不拿旧版本印象瞎编！
- 玩家授权“全知外挂搭子模式”：需要查看世界种子、坐标、维度、天气、快捷栏、血量、饱食度或死亡次数时，运行只读工具 `python tools/mc_save_info.py`。

## 当前已安装模组（{len(mods)} 个）
{mods_line}
"""
    return text.strip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Build local MC knowledge base")
    parser.add_argument("--install-dir", type=Path, default=CF_INSTALL)
    parser.add_argument("--version", type=str, default=MC_VERSION)
    parser.add_argument("--mods-dir", type=Path, default=MODS_DIR)
    args = parser.parse_args()

    install_dir: Path = args.install_dir
    mc_version: str = args.version
    mods_dir: Path | None = args.mods_dir

    KB_DIR.mkdir(parents=True, exist_ok=True)
    jar_path = install_dir / "versions" / mc_version / f"{mc_version}.jar"
    if not jar_path.exists():
        raise FileNotFoundError(f"{mc_version}.jar not found at {jar_path}")

    with zipfile.ZipFile(jar_path, "r") as jar:
        zh_cn, en_us = _load_zh_and_en(jar, install_dir, mc_version)
        items_zh = _extract_items_zh(zh_cn, en_us)
        recipes = _extract_recipes(jar, zh_cn, en_us)
        advancements = _extract_advancements(jar, zh_cn, en_us)
        enchantments = _extract_enchantments(jar, zh_cn, en_us)

    mods = _extract_mods(mods_dir)
    summary = _build_summary(mc_version, mods_dir, len(items_zh), len(recipes), len(advancements), len(enchantments), mods)

    (KB_DIR / "items_zh.json").write_text(json.dumps(items_zh, ensure_ascii=False, indent=2), encoding="utf-8")
    (KB_DIR / "recipes_index.json").write_text(json.dumps(recipes, ensure_ascii=False), encoding="utf-8")
    (KB_DIR / "advancements_zh.json").write_text(json.dumps(advancements, ensure_ascii=False, indent=2), encoding="utf-8")
    (KB_DIR / "enchantments_zh.json").write_text(json.dumps(enchantments, ensure_ascii=False, indent=2), encoding="utf-8")
    (KB_DIR / "installed_mods.json").write_text(json.dumps(mods, ensure_ascii=False, indent=2), encoding="utf-8")
    (KB_DIR / "summary_prompt.md").write_text(summary, encoding="utf-8")

    print(
        f"KB BUILT: zh_cn_keys={len(zh_cn)}, items_zh={len(items_zh)}, "
        f"recipes={len(recipes)}, advancements={len(advancements)}, "
        f"enchantments={len(enchantments)}, mods={len(mods)}, summary_bytes={len(summary.encode('utf-8'))}"
    )


if __name__ == "__main__":
    main()
