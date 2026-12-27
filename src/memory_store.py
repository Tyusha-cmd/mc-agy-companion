"""Persistent JSON memory store: notes, waypoints, shared chest index, craft suggestions.

All writes are atomic (temp file + os.replace) and thread-safe. Data is stored under
runtime/memory_store.json (gitignored) so Minecraft saves stay 100% vanilla-clean.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from craft_planner import compute_craft_suggestions as _planner_craft_suggestions, strip_ns

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STORE_PATH = ROOT_DIR / "runtime" / "memory_store.json"
MAX_NOTES = 80
MAX_CHESTS = 160
MAX_JOURNAL = 120


def _tokenize_for_match(text: str) -> set[str]:
    """Build CJK bigrams + lowercase English/numeric tokens for zero-GPU relevance scoring."""
    s = (text or "").lower()
    tokens: set[str] = set()
    for word in re.findall(r"[a-z0-9_]+", s):
        if len(word) >= 2:
            tokens.add(word)
    cjk_runs = re.findall(r"[\u4e00-\u9fff]+", s)
    for run in cjk_runs:
        if len(run) == 1:
            tokens.add(run)
        else:
            for i in range(len(run) - 1):
                tokens.add(run[i : i + 2])
    return tokens


def _normalize_dim(dim: str) -> str:
    d = str(dim or "minecraft:overworld").strip().lower()
    if not d:
        return "minecraft:overworld"
    if ":" not in d:
        d = f"minecraft:{d}"
    return d


def _chest_key(x: int, y: int, z: int, dimension: str, pair_x: int | None = None, pair_z: int | None = None) -> str:
    dim = _normalize_dim(dimension)
    if pair_x is not None and pair_z is not None:
        return f"{dim}:{min(x, pair_x)},{y},{min(z, pair_z)}"
    return f"{dim}:{x},{y},{z}"


class MemoryStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else DEFAULT_STORE_PATH
        self._lock = threading.RLock()
        self.world_key: str = "default"
        self._data: dict[str, Any] = {
            "version": 7,
            "notes": [],
            "waypoints": [],
            "chests": [],
            "journal": [],
        }
        self._load()

    def set_world_key(self, world_key: str) -> None:
        clean = re.sub(r"[^a-zA-Z0-9_\-:.]+", "_", str(world_key or "default")).strip("_")[:64] or "default"
        with self._lock:
            self.world_key = clean

    def _load(self) -> None:
        with self._lock:
            if not self.path.exists():
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8", errors="replace"))
                if not isinstance(raw, dict):
                    return
                self._data = {
                    "version": int(raw.get("version") or 7),
                    "notes": [n for n in (raw.get("notes") or []) if isinstance(n, dict)],
                    "waypoints": [w for w in (raw.get("waypoints") or []) if isinstance(w, dict)],
                    "chests": [c for c in (raw.get("chests") or []) if isinstance(c, dict)],
                    "journal": [j for j in (raw.get("journal") or []) if isinstance(j, dict)],
                }
            except Exception:
                # Preserve unreadable file as .corrupt backup instead of wiping silently
                try:
                    bak = self.path.with_suffix(".corrupt.json")
                    self.path.replace(bak)
                except Exception:
                    pass

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._data, ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(prefix=".mem_", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, self.path)
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    # ---------- Structured Long-Term Memory Notes ----------

    def add_note(self, text: str, tag: str = "", importance: int = 3, world_key: str | None = None) -> dict[str, Any]:
        clean = str(text or "").strip()[:240]
        if not clean:
            raise ValueError("记忆内容不能为空")
        clean_tag = str(tag or "").strip()[:24]
        try:
            imp = max(1, min(5, int(importance)))
        except Exception:
            imp = 3
        now = time.time()
        wk = world_key if world_key is not None else self.world_key

        with self._lock:
            notes: list[dict[str, Any]] = self._data["notes"]
            # Deduplicate identical text in same world
            for n in notes:
                if n.get("text") == clean and n.get("world_key", "default") == wk:
                    n["ts"] = now
                    n["importance"] = max(int(n.get("importance") or 3), imp)
                    if clean_tag:
                        n["tag"] = clean_tag
                    self._save_locked()
                    return dict(n)

            note = {
                "id": uuid.uuid4().hex[:10],
                "text": clean,
                "tag": clean_tag,
                "importance": imp,
                "world_key": wk,
                "ts": now,
            }
            notes.append(note)
            if len(notes) > MAX_NOTES:
                # Prune lowest importance * recency score
                notes.sort(key=lambda item: float(item.get("importance") or 1) * (1.0 + max(0.0, 1.0 - (now - float(item.get("ts") or 0)) / (86400.0 * 30.0))), reverse=True)
                del notes[MAX_NOTES:]
            self._save_locked()
            return dict(note)

    def delete_note(self, note_id: str) -> bool:
        target = str(note_id or "").strip()
        if not target:
            return False
        with self._lock:
            notes = self._data["notes"]
            before = len(notes)
            self._data["notes"] = [n for n in notes if str(n.get("id")) != target]
            changed = len(self._data["notes"]) != before
            if changed:
                self._save_locked()
            return changed

    def clear_notes(self, world_key: str | None = None) -> int:
        with self._lock:
            notes = self._data["notes"]
            before = len(notes)
            if world_key is None:
                self._data["notes"] = []
            else:
                self._data["notes"] = [n for n in notes if n.get("world_key", "default") != world_key]
            removed = before - len(self._data["notes"])
            if removed:
                self._save_locked()
            return removed

    def list_notes(self, world_key: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            items = self._data["notes"]
            if world_key is not None:
                items = [n for n in items if n.get("world_key", "default") in (world_key, "default")]
            return [dict(n) for n in sorted(items, key=lambda x: float(x.get("ts") or 0), reverse=True)]

    def format_for_prompt(self, query: str = "", max_notes: int = 8) -> str:
        """Select up to `max_notes` pinned/relevant notes + compact waypoints summary for LLM prompt."""
        with self._lock:
            notes = list(self._data["notes"])
            waypoints = list(self._data["waypoints"])
        lines: list[str] = []
        if notes:
            q_toks = _tokenize_for_match(query)
            now = time.time()

            def _score(n: dict[str, Any]) -> float:
                ntoks = _tokenize_for_match(f"{n.get('tag', '')} {n.get('text', '')}")
                overlap = len(q_toks & ntoks) if q_toks else 0
                imp = float(n.get("importance") or 3)
                rec = max(0.0, 1.0 - (now - float(n.get("ts") or 0)) / (86400.0 * 14.0))
                return overlap * 3.0 + imp * 1.2 + rec * 0.8

            top_notes = sorted(notes, key=_score, reverse=True)[: max(1, min(8, max_notes))]
            note_lines = [f"- [{n.get('tag') or '记忆'}] {n.get('text')}" for n in top_notes]
            lines.append("[MEMORY]\n" + "\n".join(note_lines))
        if waypoints:
            wp_strs = [
                f"{w['name']}({int(round(w['x']))},{int(round(w['y']))},{int(round(w['z']))},{str(w.get('dimension','overworld')).replace('minecraft:','')})"
                for w in waypoints[:8]
            ]
            lines.append("[WAYPOINTS] " + " | ".join(wp_strs))
        with self._lock:
            journal = list(self._data.get("journal") or [])
        if journal:
            recent_j = sorted(journal, key=lambda x: float(x.get("ts") or 0), reverse=True)[:3]
            j_lines = [f"- {j.get('title')}" + (f"（{j.get('detail')}）" if j.get("detail") else "") for j in recent_j]
            lines.append("[ADVENTURE_JOURNAL]\n" + "\n".join(j_lines))
        return "\n".join(lines)

    # ---------- Adventure Journal (v7.0 episodic milestones) ----------

    def add_journal(
        self,
        event_type: str,
        title: str,
        detail: str = "",
        pos: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        clean_title = str(title or "").strip()[:80]
        if not clean_title:
            return {}
        now = time.time()
        entry: dict[str, Any] = {
            "id": uuid.uuid4().hex[:10],
            "type": str(event_type or "milestone").strip()[:24],
            "title": clean_title,
            "detail": str(detail or "").strip()[:160],
            "pos": (
                {"x": int(round(float(pos["x"]))), "y": int(round(float(pos["y"]))), "z": int(round(float(pos["z"])))}
                if isinstance(pos, dict) and {"x", "y", "z"}.issubset(pos.keys())
                else None
            ),
            "ts": now,
        }
        with self._lock:
            j_list: list[dict[str, Any]] = self._data.setdefault("journal", [])
            # Avoid duplicate spam within 12 seconds for identical title
            if j_list and j_list[-1].get("title") == clean_title and (now - float(j_list[-1].get("ts") or 0)) < 12.0:
                return dict(j_list[-1])
            j_list.append(entry)
            if len(j_list) > MAX_JOURNAL:
                del j_list[:-MAX_JOURNAL]
            self._save_locked()
            return dict(entry)

    def list_journal(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._data.get("journal") or [])
        items.sort(key=lambda x: float(x.get("ts") or 0), reverse=True)
        return [dict(x) for x in items[: max(1, min(120, int(limit)))]]

    # ---------- Named Waypoints ----------

    def set_waypoint(
        self,
        name: str,
        x: float,
        y: float,
        z: float,
        dimension: str = "minecraft:overworld",
        tag: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        clean_name = str(name or "").strip()[:32]
        if not clean_name:
            raise ValueError("传送点名称不能为空")
        wp = {
            "name": clean_name,
            "x": round(float(x), 1),
            "y": round(float(y), 1),
            "z": round(float(z), 1),
            "dimension": _normalize_dim(dimension),
            "tag": str(tag or "").strip()[:24],
            "note": str(note or "").strip()[:120],
            "updated_at": time.time(),
        }
        with self._lock:
            wps = self._data["waypoints"]
            for i, existing in enumerate(wps):
                if str(existing.get("name") or "").lower() == clean_name.lower():
                    wps[i] = wp
                    self._save_locked()
                    return dict(wp)
            wps.append(wp)
            self._save_locked()
            return dict(wp)

    def delete_waypoint(self, name: str) -> bool:
        target = str(name or "").strip().lower()
        if not target:
            return False
        with self._lock:
            before = len(self._data["waypoints"])
            self._data["waypoints"] = [w for w in self._data["waypoints"] if str(w.get("name") or "").lower() != target]
            changed = len(self._data["waypoints"]) != before
            if changed:
                self._save_locked()
            return changed

    def get_waypoint(self, name: str) -> dict[str, Any] | None:
        target = str(name or "").strip().lower()
        if not target:
            return None
        with self._lock:
            for w in self._data["waypoints"]:
                if str(w.get("name") or "").lower() == target:
                    return dict(w)
        return None

    def list_waypoints(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(w) for w in sorted(self._data["waypoints"], key=lambda x: (0 if x.get("name") == "home" else 1, -float(x.get("updated_at") or 0)))]

    # ---------- Shared Chest Inventory Index ----------

    def upsert_chest(
        self,
        x: int,
        y: int,
        z: int,
        dimension: str,
        items: list[dict[str, Any]],
        kind: str = "chest",
        label: str = "",
        pair_x: int | None = None,
        pair_z: int | None = None,
    ) -> dict[str, Any]:
        ix, iy, iz = int(x), int(y), int(z)
        dim = _normalize_dim(dimension)
        clean_kind = str(kind or "chest").strip().lower() or "chest"
        norm_items_map: dict[str, int] = {}
        for it in (items or []):
            if not isinstance(it, dict):
                continue
            iid = strip_ns(str(it.get("name") or it.get("id") or ""))
            try:
                cnt = int(it.get("count") or 0)
            except Exception:
                continue
            if iid and cnt > 0:
                norm_items_map[iid] = norm_items_map.get(iid, 0) + cnt
        norm_items = [{"name": k, "count": v} for k, v in sorted(norm_items_map.items(), key=lambda kv: (-kv[1], kv[0]))]

        with self._lock:
            chests: list[dict[str, Any]] = self._data["chests"]
            # Normalize double chest key when paired coords are provided or adjacent chest exists
            key = _chest_key(ix, iy, iz, dim, pair_x, pair_z)
            if pair_x is None and pair_z is None and clean_kind in ("chest", "trapped_chest"):
                for existing in chests:
                    if (
                        existing.get("dimension") == dim
                        and existing.get("kind") == clean_kind
                        and int(existing.get("y", -9999)) == iy
                        and abs(int(existing.get("x", 0)) - ix) + abs(int(existing.get("z", 0)) - iz) == 1
                        and existing.get("is_double")
                    ):
                        key = str(existing["key"])
                        break

            rec = {
                "key": key,
                "x": ix if pair_x is None else min(ix, int(pair_x)),
                "y": iy,
                "z": iz if pair_z is None else min(iz, int(pair_z)),
                "dimension": dim,
                "kind": clean_kind,
                "label": str(label or "").strip()[:32],
                "is_double": pair_x is not None and pair_z is not None,
                "updated_at": time.time(),
                "items": norm_items,
            }
            for i, existing in enumerate(chests):
                if existing.get("key") == key:
                    if not rec["label"] and existing.get("label"):
                        rec["label"] = existing["label"]
                    if existing.get("is_double"):
                        rec["is_double"] = True
                    chests[i] = rec
                    self._save_locked()
                    return dict(rec)
            chests.append(rec)
            if len(chests) > MAX_CHESTS:
                chests.sort(key=lambda c: float(c.get("updated_at") or 0), reverse=True)
                del chests[MAX_CHESTS:]
            self._save_locked()
            return dict(rec)

    def sync_from_bot_chests(self, scanned_chests: list[dict[str, Any]]) -> int:
        if not isinstance(scanned_chests, list) or not scanned_chests:
            return 0
        count = 0
        for ch in scanned_chests:
            if not isinstance(ch, dict):
                continue
            try:
                self.upsert_chest(
                    x=int(ch["x"]),
                    y=int(ch["y"]),
                    z=int(ch["z"]),
                    dimension=str(ch.get("dimension") or "minecraft:overworld"),
                    items=list(ch.get("items") or []),
                    kind=str(ch.get("kind") or "chest"),
                    label=str(ch.get("label") or ""),
                    pair_x=int(ch["pairX"]) if ch.get("pairX") is not None else None,
                    pair_z=int(ch["pairZ"]) if ch.get("pairZ") is not None else None,
                )
                count += 1
            except Exception:
                continue
        return count

    def find_item_chests(self, item_name: str) -> list[dict[str, Any]]:
        target = strip_ns(item_name)
        if not target:
            return []
        hits: list[dict[str, Any]] = []
        with self._lock:
            for ch in self._data["chests"]:
                qty = sum(int(it.get("count") or 0) for it in (ch.get("items") or []) if strip_ns(it.get("name", "")) == target)
                if qty > 0:
                    hits.append({
                        "key": ch.get("key"),
                        "x": ch.get("x"),
                        "y": ch.get("y"),
                        "z": ch.get("z"),
                        "dimension": ch.get("dimension"),
                        "kind": ch.get("kind"),
                        "label": ch.get("label", ""),
                        "count": qty,
                    })
        hits.sort(key=lambda h: h["count"], reverse=True)
        return hits

    def total_item_counts(self) -> dict[str, int]:
        totals: dict[str, int] = {}
        with self._lock:
            for ch in self._data["chests"]:
                for it in (ch.get("items") or []):
                    iid = strip_ns(str(it.get("name") or ""))
                    try:
                        cnt = int(it.get("count") or 0)
                    except Exception:
                        continue
                    if iid and cnt > 0:
                        totals[iid] = totals.get(iid, 0) + cnt
        return totals

    def list_chests(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(c) for c in sorted(self._data["chests"], key=lambda x: float(x.get("updated_at") or 0), reverse=True)]

    # ---------- Craftable Suggestions ----------

    def compute_craft_suggestions(
        self,
        bot_inv: dict[str, int] | list[dict[str, Any]] | None = None,
        chest_totals: dict[str, int] | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        totals = chest_totals if chest_totals is not None else self.total_item_counts()
        return _planner_craft_suggestions(bot_inv=bot_inv, chest_totals=totals, limit=limit)
