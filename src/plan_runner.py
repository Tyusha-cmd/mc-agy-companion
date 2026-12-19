"""Deterministic multi-step plan queue with built-in 0-LLM macro plans & recovery hints."""

from __future__ import annotations

import threading
import time
from typing import Any

MACRO_PLANS: dict[str, tuple[str, list[dict[str, Any]]]] = {
    "gear_up_iron": (
        "筹备铁工具",
        [
            {"action": "equip_best", "args": {}, "title": "先换上现有最佳护甲"},
            {"action": "mine", "args": {"target": "iron_ore", "count": 6}, "title": "开采铁矿 ×6"},
            {"action": "smelt", "args": {"target": "iron_ingot", "count": 6}, "title": "烧炼铁锭 ×6"},
            {"action": "recursive_craft", "args": {"target": "iron_pickaxe", "count": 1}, "title": "合成铁镐"},
            {"action": "recursive_craft", "args": {"target": "shield", "count": 1}, "title": "合成盾牌防爆"},
            {"action": "equip_best", "args": {}, "title": "装备新铁镐与盾牌"},
        ],
    ),
    "tidy_base": (
        "整理共享箱",
        [
            {"action": "go_home", "args": {}, "title": "返回基地"},
            {"action": "scan_chests", "args": {"maxDist": 16}, "title": "扫描附近共享箱库存"},
            {"action": "chest", "args": {}, "title": "分类存入多余物资"},
            {"action": "scan_chests", "args": {"maxDist": 16}, "title": "更新共享箱索引"},
        ],
    ),
    "night_prep": (
        "回基地休整",
        [
            {"action": "go_home", "args": {}, "title": "返回基地"},
            {"action": "torch", "args": {}, "title": "检查照明插火把"},
            {"action": "chest", "args": {}, "title": "清理背包存箱"},
            {"action": "sleep", "args": {}, "title": "上床睡觉跳过黑夜"},
        ],
    ),
    "farm_wheat_cycle": (
        "收菜补种",
        [
            {"action": "farm", "args": {"count": 16}, "title": "收割成熟作物并自动补种"},
            {"action": "scan_chests", "args": {"maxDist": 16}, "title": "刷新附近箱子索引"},
            {"action": "chest", "args": {}, "title": "把多余收成存进共享箱"},
        ],
    ),
    "forest_lumber": (
        "森林砍树补苗",
        [
            {"action": "equip_best", "args": {}, "title": "装备最优斧头与护甲"},
            {"action": "lumber", "args": {"count": 4, "seek_forest": True}, "title": "寻林连砍 4 棵树并回访捡苗补种"},
            {"action": "chest", "args": {}, "title": "把多余原木存回共享箱"},
        ],
    ),
}


MACRO_ALIASES: dict[str, str] = {
    "iron_tools": "gear_up_iron",
    "sort_chests": "tidy_base",
    "rest_home": "night_prep",
    "farm": "farm_wheat_cycle",
    "lumber_forest": "forest_lumber",
    "chop_forest": "forest_lumber",
}


def build_recovery_hint(action: str, error_msg: str) -> dict[str, Any]:
    """Return a cheap deterministic recovery hint for a failed step."""
    err = str(error_msg or "").lower()
    if "缺" in err or "missing" in err or "材料不足" in err:
        return {"kind": "gather_or_withdraw", "message": "尝试先扫描附近箱子或采集缺少的基础材料"}
    if "工作台" in err or "table" in err:
        return {"kind": "place_table", "message": "尝试合成或放置工作台后重试"}
    if "熔炉" in err or "furnace" in err:
        return {"kind": "place_furnace", "message": "尝试在附近寻找或放置熔炉后重试"}
    if "卡" in err or "stuck" in err or "path" in err or "寻路" in err:
        return {"kind": "unstuck_retry", "message": "尝试跳跃脱困并重新寻路"}
    if "床" in err or "bed" in err:
        return {"kind": "skip_or_home", "message": "先返回基地或在附近放置床"}
    return {"kind": "retry", "message": f"重试步骤「{action}」"}


class PlanRunner:
    """Thread-safe queue holding active multi-step companion plan state."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.plan_name: str = ""
        self.steps: list[dict[str, Any]] = []
        self.updated_at: float = 0.0

    def load_macro(self, macro_id: str) -> dict[str, Any]:
        raw = str(macro_id or "").strip().lower()
        key = MACRO_ALIASES.get(raw, raw)
        if key not in MACRO_PLANS:
            raise KeyError(f"未知多步计划: {macro_id}")
        title, raw_steps = MACRO_PLANS[key]
        return self.load_steps(title, raw_steps)

    def load_steps(self, name: str, raw_steps: list[dict[str, Any]], max_retries: int = 2) -> dict[str, Any]:
        with self._lock:
            self.plan_name = str(name or "多步计划")[:40]
            self.steps = []
            for idx, st in enumerate(raw_steps):
                if not isinstance(st, dict):
                    continue
                self.steps.append({
                    "id": idx + 1,
                    "action": str(st.get("action") or "").strip().lower(),
                    "args": dict(st.get("args") or {}),
                    "title": str(st.get("title") or st.get("action") or f"步骤 {idx + 1}")[:48],
                    "status": "pending",
                    "retries": 0,
                    "max_retries": max(0, min(4, int(st.get("max_retries", max_retries)))),
                    "error": "",
                })
            self.updated_at = time.time()
            return self.snapshot()

    def mark_active(self, step_id: int) -> None:
        with self._lock:
            for st in self.steps:
                if st["id"] == step_id:
                    st["status"] = "active"
                    st["error"] = ""
                    break
            self.updated_at = time.time()

    def mark_done(self, step_id: int) -> None:
        with self._lock:
            for st in self.steps:
                if st["id"] == step_id:
                    st["status"] = "done"
                    st["error"] = ""
                    break
            self.updated_at = time.time()

    def mark_failed(self, step_id: int, error: str) -> dict[str, Any]:
        with self._lock:
            for st in self.steps:
                if st["id"] == step_id:
                    st["retries"] += 1
                    st["error"] = str(error or "")[:160]
                    hint = build_recovery_hint(st["action"], st["error"])
                    if st["retries"] <= st["max_retries"]:
                        st["status"] = "pending"
                        return {"retry": True, "hint": hint, "step": dict(st)}
                    st["status"] = "failed"
                    return {"retry": False, "hint": hint, "step": dict(st)}
            return {"retry": False, "hint": {}, "step": {}}

    def get_steps(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(st) for st in self.steps]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "name": self.plan_name,
                "steps": [dict(st) for st in self.steps],
                "updated_at": self.updated_at,
            }

    def clear(self) -> None:
        with self._lock:
            self.plan_name = ""
            self.steps = []
            self.updated_at = time.time()
