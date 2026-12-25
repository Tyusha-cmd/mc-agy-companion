"""Mindcraft-style closed-loop self-correction controller for Antigravity Helium brain.

Allows Helium to chain actions and automatically inspect failure reasons / missing items /
pathfinding blocks and replan up to `max_steps` follow-up turns — without ever running
unbounded loops or burning quota when a 1-shot action already succeeded.
"""

from __future__ import annotations

import json
import re
from typing import Any

# Strict allowlist of safe Mineflayer actions Helium may chain or put in custom plans
SAFE_CHAIN_ACTIONS: frozenset[str] = frozenset(
    {
        "stop",
        "follow",
        "come",
        "tp",
        "mine",
        "chop",
        "lumber",
        "forest_chop",
        "torch",
        "guard",
        "fish",
        "chest",
        "scan_chests",
        "sort_chests",
        "scan_villagers",
        "trade_villager",
        "give",
        "sleep",
        "craft",
        "recursive_craft",
        "smelt",
        "equip_best",
        "set_home",
        "go_home",
        "goto_waypoint",
        "set_mode",
        "farm",
        "breed_animals",
        "farm_and_breed",
        "recover_items",
        "enchant_item",
        "brew_potion",
        "elytra_follow",
        "tunnel",
        "clear_mobs",
        "combat_style",
        "retreat",
        "emote",
    }
)

# Async long-running builders: once launched with ok=True, do NOT wait/loop
_ASYNC_LAUNCH_ACTIONS: frozenset[str] = frozenset(
    {"build_preset", "build_schematic", "build_custom", "build_resume", "plan"}
)

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def parse_goal_continue(meta: dict[str, Any] | None, raw_text: str = "") -> bool:
    """Safely extract optional boolean `goal_continue` from structured output or raw JSON."""
    if isinstance(meta, dict):
        so = meta.get("structured_output")
        if isinstance(so, dict) and isinstance(so.get("goal_continue"), bool):
            return bool(so["goal_continue"])
    txt = (raw_text or "").strip()
    if not txt:
        return False
    candidates = [txt]
    for m in _JSON_FENCE_RE.finditer(txt):
        candidates.insert(0, m.group(1).strip())
    lb = txt.find("{")
    rb = txt.rfind("}")
    if 0 <= lb < rb:
        candidates.append(txt[lb : rb + 1])
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict) and isinstance(obj.get("goal_continue"), bool):
                return bool(obj["goal_continue"])
        except Exception:
            continue
    return False


def validate_custom_plan_steps(steps: Any, max_steps: int = 8) -> list[dict[str, Any]]:
    """Sanitize LLM-generated plan steps against the strict Mineflayer action allowlist."""
    if not isinstance(steps, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, raw in enumerate(steps[:max_steps]):
        if not isinstance(raw, dict):
            continue
        act = str(raw.get("action") or "").strip().lower()
        if act not in SAFE_CHAIN_ACTIONS:
            continue
        args = raw.get("args") if isinstance(raw.get("args"), dict) else {}
        if not args:
            # Allow flat step dicts like {"action": "mine", "target": "iron_ore", "count": 4}
            args = {k: v for k, v in raw.items() if k not in ("action", "id", "title", "max_retries")}
        title = str(raw.get("title") or f"{act}").strip()[:60]
        try:
            max_retries = max(0, min(2, int(raw.get("max_retries", 1))))
        except Exception:
            max_retries = 1
        out.append(
            {
                "id": str(raw.get("id") or f"step_{idx + 1}"),
                "action": act,
                "args": args,
                "title": title,
                "max_retries": max_retries,
            }
        )
    return out


class AgentLoopController:
    """Stateless policy helper governing closed-loop follow-up steps."""

    @staticmethod
    def should_continue(
        action: dict[str, Any] | None,
        result: dict[str, Any] | None,
        explicit_continue: bool,
        step: int,
        max_steps: int,
    ) -> bool:
        if step >= max(0, int(max_steps)):
            return False
        if not isinstance(action, dict) or not action.get("action"):
            return False
        act = str(action.get("action") or "").strip().lower()
        res = result if isinstance(result, dict) else {}
        ok = bool(res.get("ok", False))
        # Do not burn follow-up turns after launching an async builder/plan cleanly
        if ok and act in _ASYNC_LAUNCH_ACTIONS:
            return False
        if not ok:
            return True
        return bool(explicit_continue)

    @staticmethod
    def build_feedback_prompt(
        step: int,
        max_steps: int,
        action: dict[str, Any],
        result: dict[str, Any],
        bot_ctx: str = "",
    ) -> str:
        act_name = str(action.get("action") or "")
        ok = bool(result.get("ok", False))
        status = "OK" if ok else "FAILED"
        detail = str(result.get("error") or result.get("message") or "").strip()[:300]
        missing = result.get("missing")
        missing_txt = ""
        if isinstance(missing, list) and missing:
            parts = []
            for m in missing[:6]:
                if isinstance(m, dict):
                    parts.append(f"{m.get('zh') or m.get('name') or m.get('item')}×{m.get('need', 1)}")
            if parts:
                missing_txt = " 缺少: " + ", ".join(parts)
        act_compact = json.dumps(action, ensure_ascii=False)[:220]
        lines = [
            f"[ACTION_FEEDBACK step={step}/{max_steps}]",
            f"action={act_compact}",
            f"status={status} detail={detail or 'done'}{missing_txt}",
        ]
        if bot_ctx:
            lines.append(bot_ctx)
        if not ok:
            lines.append(
                "上一步执行失败。请根据原因自主判断能否换个前置步骤兜底纠错（例如缺工具就先砍树/合成、缺材料就去挖/扫箱子、路不通就换目标）。"
                "如果还能继续自救，给出下一步合法 bot_action（必要时设 \"goal_continue\": true）并简短告诉玩家你在补救什么；"
                "如果确实需要玩家帮忙或无解，就将 bot_action 留空 {} 并直说原因。"
            )
        else:
            lines.append(
                "上一步已成功完成，但你之前标记了 goal_continue=true。请决定下一步 bot_action（若目标已全部完成则 bot_action 留空 {}，不再设 goal_continue），"
                "用 1 句自然口语汇报进度。"
            )
        lines.append('输出合法 JSON: {"reply": "...", "control": {}, "bot_action": {}, "goal_continue": false, "emote": "", "memory_add": []}')
        return "\n".join(lines)
