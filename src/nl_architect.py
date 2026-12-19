"""Natural-language blueprint compiler & AI architect (declarative JSON ops -> MC 26.2 blueprint)."""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any

from schematic_parser import GENERATED_BLUEPRINTS_DIR, _normalize_blueprint, strip_ns

MAX_DIM_XZ = 24
MAX_DIM_Y = 20
MAX_BLOCKS = 4000
SAFE_ID_RE = re.compile(r"^[a-z0-9_]+$")

ARCHITECT_PROMPT = """你是一个 Minecraft 26.2 建筑蓝图编译器。
请根据用户的中文描述，设计一个结构美观、比例合理、可直接建造的建筑，**只输出合法 JSON 对象**（不要 Markdown 反引号，不要额外文字）。

支持的操作类型 `ops`（坐标均为 0 起始整数，x<=23, y<=19, z<=23）：
- {"op": "fill", "x1": 0, "y1": 0, "z1": 0, "x2": 6, "y2": 0, "z2": 6, "block": "cobblestone", "props": {}}
- {"op": "walls", "x1": 0, "y1": 1, "z1": 0, "x2": 6, "y2": 3, "z2": 6, "block": "oak_planks"}
- {"op": "hollow_box", "x1": 0, "y1": 0, "z1": 0, "x2": 6, "y2": 4, "z2": 6, "block": "spruce_planks"}
- {"op": "roof_gable", "x1": 0, "y1": 4, "z1": 0, "x2": 6, "z2": 6, "block": "spruce_stairs", "cap": "spruce_slab"}
- {"op": "cylinder", "cx": 4, "cz": 4, "r": 3, "y1": 0, "y2": 4, "block": "stone_bricks", "hollow": true}
- {"op": "line", "x1": 0, "y1": 1, "z1": 0, "x2": 0, "y2": 4, "z2": 0, "block": "oak_log"}
- {"op": "set", "x": 3, "y": 1, "z": 6, "block": "oak_door", "props": {"facing": "north", "half": "lower"}}

输出格式：
{"name": "简短中文建筑名", "description": "一句话说明", "ops": [...]}

要求：
1. 尽量使用原版 MC 26.2 常见方块英文 ID（不含 minecraft: 前缀也可以），如 oak_planks / spruce_log / stone_bricks / cherry_planks / glass_pane / lantern。
2. 建筑要有地基、立柱、窗户、门、屋顶和基础照明（lantern / torch）。
3. 删除空气用 `"block": "air"`。总方块数控制在 4000 以内。"""


def _clamp_int(val: Any, hi: int, lo: int = 0) -> int:
    try:
        return max(lo, min(hi, int(round(float(val)))))
    except Exception:
        return lo


def _sanitize_props(props: dict[str, Any] | None) -> dict[str, str]:
    if not isinstance(props, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in props.items():
        ks = str(k).strip().lower()
        vs = str(v).strip().lower()
        if SAFE_ID_RE.match(ks) and SAFE_ID_RE.match(vs):
            out[ks] = vs
    return out


def compile_ops_spec(spec: dict[str, Any], bp_id: str | None = None) -> dict[str, Any]:
    """Compile declarative geometric ops JSON into a normalized MC blueprint with strict ID validation."""
    name = str(spec.get("name") or "AI 定制建筑").strip()[:40]
    desc = str(spec.get("description") or "").strip()[:120]
    ops = spec.get("ops") or []
    grid: dict[tuple[int, int, int], dict[str, Any]] = {}

    def put(x: int, y: int, z: int, block_id: str, props: dict[str, Any] | None = None) -> None:
        if not (0 <= x < MAX_DIM_XZ and 0 <= y < MAX_DIM_Y and 0 <= z < MAX_DIM_XZ):
            return
        bid = strip_ns(block_id)
        if not SAFE_ID_RE.match(bid):
            return
        if bid in ("air", "cave_air", "void_air"):
            grid.pop((x, y, z), None)
            return
        if len(grid) >= MAX_BLOCKS and (x, y, z) not in grid:
            return
        grid[(x, y, z)] = {
            "x": x, "y": y, "z": z, "id": bid,
            "props": _sanitize_props(props),
        }

    for op_item in ops:
        if not isinstance(op_item, dict):
            continue
        op = str(op_item.get("op") or "").lower().strip()
        blk = str(op_item.get("block") or "oak_planks")
        props = op_item.get("props") if isinstance(op_item.get("props"), dict) else {}

        if op == "set":
            put(_clamp_int(op_item.get("x", 0), MAX_DIM_XZ - 1),
                _clamp_int(op_item.get("y", 0), MAX_DIM_Y - 1),
                _clamp_int(op_item.get("z", 0), MAX_DIM_XZ - 1),
                blk, props)
        elif op == "fill":
            x1, x2 = sorted([_clamp_int(op_item.get("x1", 0), MAX_DIM_XZ - 1), _clamp_int(op_item.get("x2", 0), MAX_DIM_XZ - 1)])
            y1, y2 = sorted([_clamp_int(op_item.get("y1", 0), MAX_DIM_Y - 1), _clamp_int(op_item.get("y2", 0), MAX_DIM_Y - 1)])
            z1, z2 = sorted([_clamp_int(op_item.get("z1", 0), MAX_DIM_XZ - 1), _clamp_int(op_item.get("z2", 0), MAX_DIM_XZ - 1)])
            for y in range(y1, y2 + 1):
                for z in range(z1, z2 + 1):
                    for x in range(x1, x2 + 1):
                        put(x, y, z, blk, props)
        elif op == "walls":
            x1, x2 = sorted([_clamp_int(op_item.get("x1", 0), MAX_DIM_XZ - 1), _clamp_int(op_item.get("x2", 0), MAX_DIM_XZ - 1)])
            y1, y2 = sorted([_clamp_int(op_item.get("y1", 0), MAX_DIM_Y - 1), _clamp_int(op_item.get("y2", 0), MAX_DIM_Y - 1)])
            z1, z2 = sorted([_clamp_int(op_item.get("z1", 0), MAX_DIM_XZ - 1), _clamp_int(op_item.get("z2", 0), MAX_DIM_XZ - 1)])
            for y in range(y1, y2 + 1):
                for z in range(z1, z2 + 1):
                    for x in range(x1, x2 + 1):
                        if x in (x1, x2) or z in (z1, z2):
                            put(x, y, z, blk, props)
        elif op == "hollow_box":
            x1, x2 = sorted([_clamp_int(op_item.get("x1", 0), MAX_DIM_XZ - 1), _clamp_int(op_item.get("x2", 0), MAX_DIM_XZ - 1)])
            y1, y2 = sorted([_clamp_int(op_item.get("y1", 0), MAX_DIM_Y - 1), _clamp_int(op_item.get("y2", 0), MAX_DIM_Y - 1)])
            z1, z2 = sorted([_clamp_int(op_item.get("z1", 0), MAX_DIM_XZ - 1), _clamp_int(op_item.get("z2", 0), MAX_DIM_XZ - 1)])
            for y in range(y1, y2 + 1):
                for z in range(z1, z2 + 1):
                    for x in range(x1, x2 + 1):
                        if x in (x1, x2) or y in (y1, y2) or z in (z1, z2):
                            put(x, y, z, blk, props)
        elif op == "roof_gable":
            x1, x2 = sorted([_clamp_int(op_item.get("x1", 0), MAX_DIM_XZ - 1), _clamp_int(op_item.get("x2", 0), MAX_DIM_XZ - 1)])
            z1, z2 = sorted([_clamp_int(op_item.get("z1", 0), MAX_DIM_XZ - 1), _clamp_int(op_item.get("z2", 0), MAX_DIM_XZ - 1)])
            # Accept either "y1" (documented in prompt) or "y"
            raw_y = op_item.get("y1") if op_item.get("y1") is not None else op_item.get("y", 4)
            base_y = _clamp_int(raw_y, MAX_DIM_Y - 1)
            cap = str(op_item.get("cap") or "oak_slab")
            step = 0
            while x1 + step <= x2 - step and base_y + step < MAX_DIM_Y:
                lx = x1 + step
                rx = x2 - step
                ry = base_y + step
                for z in range(z1, z2 + 1):
                    if lx == rx:
                        put(lx, ry, z, cap, {"type": "bottom"} if "slab" in cap else {})
                    else:
                        put(lx, ry, z, blk, {"facing": "east", "half": "bottom"} if "stairs" in blk else props)
                        put(rx, ry, z, blk, {"facing": "west", "half": "bottom"} if "stairs" in blk else props)
                step += 1
        elif op == "cylinder":
            cx = _clamp_int(op_item.get("cx", 4), MAX_DIM_XZ - 1)
            cz = _clamp_int(op_item.get("cz", 4), MAX_DIM_XZ - 1)
            r = _clamp_int(op_item.get("r", 3), 10, lo=1)
            y1, y2 = sorted([_clamp_int(op_item.get("y1", 0), MAX_DIM_Y - 1), _clamp_int(op_item.get("y2", 0), MAX_DIM_Y - 1)])
            hollow = bool(op_item.get("hollow", True))
            for y in range(y1, y2 + 1):
                for z in range(cz - r, cz + r + 1):
                    for x in range(cx - r, cx + r + 1):
                        d2 = (x - cx) ** 2 + (z - cz) ** 2
                        if hollow:
                            if (r - 0.9) ** 2 <= d2 <= (r + 0.35) ** 2:
                                put(x, y, z, blk, props)
                        elif d2 <= (r + 0.35) ** 2:
                            put(x, y, z, blk, props)
        elif op == "line":
            x1 = _clamp_int(op_item.get("x1", 0), MAX_DIM_XZ - 1)
            y1 = _clamp_int(op_item.get("y1", 0), MAX_DIM_Y - 1)
            z1 = _clamp_int(op_item.get("z1", 0), MAX_DIM_XZ - 1)
            x2 = _clamp_int(op_item.get("x2", 0), MAX_DIM_XZ - 1)
            y2 = _clamp_int(op_item.get("y2", 0), MAX_DIM_Y - 1)
            z2 = _clamp_int(op_item.get("z2", 0), MAX_DIM_XZ - 1)
            steps = max(abs(x2 - x1), abs(y2 - y1), abs(z2 - z1), 1)
            for s in range(steps + 1):
                t = s / steps
                put(round(x1 + (x2 - x1) * t), round(y1 + (y2 - y1) * t), round(z1 + (z2 - z1) * t), blk, props)

    return _normalize_blueprint(
        name=name,
        blocks=list(grid.values()),
        source="generated",
        bp_id=bp_id or f"generated:ai_{int(time.time())}_{uuid.uuid4().hex[:6]}.blueprint.json",
        author="AI Architect",
        description=desc,
    )


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Try every fenced JSON block in order, then outermost braces in raw text."""
    txt = (raw_text or "").strip()
    candidates: list[str] = []
    for m in re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", txt, re.DOTALL):
        candidates.append(m.group(1).strip())
    start = txt.find("{")
    end = txt.rfind("}")
    if start >= 0 and end > start:
        candidates.append(txt[start : end + 1])
    candidates.append(txt)

    last_err: Exception | None = None
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict) and isinstance(obj.get("ops"), list):
                return obj
        except Exception as e:
            last_err = e
            continue
    if last_err:
        raise ValueError(f"AI 未返回合法的 ops 蓝图 JSON: {last_err}")
    raise ValueError("AI 未返回合法的 ops 蓝图 JSON")


def generate_and_save_blueprint(description: str, ask_fn) -> dict[str, Any]:
    prompt = f"{ARCHITECT_PROMPT}\n\n用户要求：{description.strip()}"
    raw = ask_fn(prompt)
    spec = extract_json_object(raw)
    slug = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff]+", "_", str(spec.get("name") or "ai_build")).strip("_")[:24] or "ai_build"
    fname = f"{slug}_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}.blueprint.json"
    GENERATED_BLUEPRINTS_DIR.mkdir(parents=True, exist_ok=True)
    bp = compile_ops_spec(spec, bp_id=f"generated:{fname}")
    out_path = GENERATED_BLUEPRINTS_DIR / fname
    out_path.write_text(
        json.dumps(
            {
                "name": bp["name"],
                "author": bp["author"],
                "description": bp["description"],
                "blocks": bp["blocks"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    bp["file_path"] = str(out_path)
    return bp
