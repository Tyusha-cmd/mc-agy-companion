"""Python manager for ViaProxy 26.2 bridge + Mineflayer companion bot HTTP API."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from config import CompanionConfig
from viaproxy_mgr import ViaProxyManager, wait_for_tcp

ROOT_DIR = Path(__file__).resolve().parent.parent
BOT_DIR = ROOT_DIR / "bot"
BOT_ENTRY = BOT_DIR / "src" / "index.js"
BUILD_CHECKPOINT_PATH = ROOT_DIR / "runtime" / "build_job.json"


# 0ms fast-command router for short direct voice/chat orders (skips LLM latency & quota!)
FAST_BOT_PATTERNS: list[tuple[re.Pattern[str], dict[str, Any], str]] = [
    (re.compile(r"^(?:停下|别动|原地停下|站住|等一下|停止)$"), {"action": "stop"}, "好嘞，我原地停住啦！"),
    (re.compile(r"^(?:跟我来|跟着我|跟上|陪我走|走吧)$"), {"action": "follow"}, "好耶，我跟着你！"),
    (re.compile(r"^(?:过来|跑过来|到我这来|来我身边)$"), {"action": "come"}, "这就跑过来～"),
    (re.compile(r"^(?:传过来|传到身边|tp过来|瞬移过来)$", re.IGNORECASE), {"action": "tp"}, "咻！我传送过来啦！"),
    (re.compile(r"^(?:开护卫|开启护卫|保护我|打怪模式)$"), {"action": "guard", "enabled": True}, "护卫模式已开，怪交给我！"),
    (re.compile(r"^(?:关护卫|关闭护卫|别打了|停止护卫)$"), {"action": "guard", "enabled": False}, "好，我先把护卫收起来～"),
    (re.compile(r"^(?:插火把|放火把|点个火把|太黑了插火把)$"), {"action": "torch"}, "我插支火把亮亮！"),
    (re.compile(r"^(?:去睡觉|睡觉吧|晚安睡觉)$"), {"action": "sleep"}, "我去找床睡觉啦，晚安～"),
    (re.compile(r"^(?:去钓鱼|钓鱼吧)$"), {"action": "fish", "count": 2}, "我这就去水边甩竿～"),
    (re.compile(r"^(?:存箱子|存共享箱|东西放箱子)$"), {"action": "chest"}, "我去把多余材料放箱子里！"),
    (re.compile(r"^(?:招手|挥挥手|打招呼)$"), {"action": "emote", "target": "wave"}, "嗨嗨！"),
    (re.compile(r"^(?:卖萌|比心|开心一下|笑一个)$"), {"action": "emote", "target": "happy"}, "嘿嘿，超开心～"),
    (re.compile(r"^(?:害羞|脸红)$"), {"action": "emote", "target": "shy"}, "呜，别老夸我啦……"),
    (re.compile(r"^(?:抱抱|求抱抱)$"), {"action": "emote", "target": "hug"}, "抱抱！"),
    (re.compile(r"^(?:摸摸|摸摸头)$"), {"action": "emote", "target": "pet"}, "蹭蹭～"),
    (re.compile(r"^(?:气鼓鼓|生气)$"), {"action": "emote", "target": "angry"}, "哼！气鼓鼓！"),
    (re.compile(r"^(?:暂停建造|先别建了|停工)$"), {"action": "build_pause"}, "好，建造先暂停保存进度啦！"),
    (re.compile(r"^(?:继续建造|接着建|继续施工)$"), {"action": "build_resume"}, "收到，继续施工！"),
    (re.compile(r"^(?:取消建造|不建了)$"), {"action": "build_cancel"}, "已取消当前建造任务。"),
]


def match_fast_bot_command(text: str) -> tuple[dict[str, Any], str] | None:
    """Match crisp direct commands so they execute in 0ms without burning LLM quota."""
    clean = re.sub(r"[，。！？!?,.\s]+$", "", (text or "").strip())
    if not clean or len(clean) > 12:
        return None
    for pat, action, ack in FAST_BOT_PATTERNS:
        if pat.match(clean):
            return dict(action), ack
    return None


class BotBridge:
    def __init__(self, logger: Callable[[str], None] | None = None) -> None:
        self._log = logger or (lambda _m: None)
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self.viaproxy = ViaProxyManager(logger=self._log)
        self.api_port: int = 8781
        self._last_event_id: int = 0
        self._cached_state: dict[str, Any] = {"connected": False}
        self._last_state_fetch: float = 0.0
        self.last_error: str = ""
        self.starting: bool = False

    @staticmethod
    def env_status() -> dict[str, object]:
        node = shutil.which("node") or shutil.which("node.exe") or ""
        modules_ok = (BOT_DIR / "node_modules" / "mineflayer").exists()
        return {
            "node_path": node,
            "deps_installed": modules_ok,
            "viaproxy": ViaProxyManager.status(),
            "ready": bool(node and modules_ok),
        }

    def is_process_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def is_connected(self) -> bool:
        st = self.get_state(max_age_sec=1.0)
        return bool(st.get("connected"))

    def _http_json(self, method: str, path: str, payload: dict[str, Any] | None = None, timeout: float = 2.0) -> tuple[int, dict[str, Any]]:
        url = f"http://127.0.0.1:{self.api_port}{path}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as e:
            try:
                raw = e.read().decode("utf-8", errors="replace")
                return e.code, json.loads(raw)
            except Exception:
                return e.code, {"ok": False, "error": str(e)}
        except Exception as e:
            return 0, {"ok": False, "error": str(e)}

    def connect(self, cfg: CompanionConfig, detected_player: str = "") -> tuple[bool, str]:
        with self._lock:
            self.starting = True
            self.last_error = ""
            self.api_port = int(cfg.bot_api_port or 8781)

        try:
            node = shutil.which("node") or shutil.which("node.exe")
            if not node:
                self.last_error = "未检测到 Node.js（需要 Node 18+）"
                return False, self.last_error
            if not (BOT_DIR / "node_modules" / "mineflayer").exists():
                self.last_error = "bot 依赖尚未安装，请在 bot 目录运行 npm install"
                return False, self.last_error

            self.disconnect()

            connect_host = str(cfg.bot_host or "127.0.0.1").strip()
            connect_port = int(cfg.bot_port or 25565)
            mc_proto_ver = "26.1"

            if cfg.bot_bridge_mode == "viaproxy":
                ok, vp_msg = self.viaproxy.start(
                    backend_host=connect_host,
                    backend_port=connect_port,
                    bind_port=int(cfg.bot_bridge_port or 25566),
                    backend_version=str(cfg.bot_target_version or "26.2"),
                )
                if not ok:
                    self.last_error = vp_msg
                    return False, vp_msg
                connect_host = "127.0.0.1"
                connect_port = int(cfg.bot_bridge_port or 25566)
                mc_proto_ver = "26.1"
            else:
                mc_proto_ver = str(cfg.bot_target_version or "26.1")

            owner = (cfg.bot_owner or detected_player or "").strip()
            env = dict(os.environ)
            env.update({
                "BOT_API_PORT": str(self.api_port),
                "BOT_HOST": connect_host,
                "BOT_PORT": str(connect_port),
                "BOT_USERNAME": str(cfg.bot_username or "Xiaoyi").strip(),
                "BOT_MC_VERSION": mc_proto_ver,
                "BOT_OWNER": owner,
                "BOT_GUARD": "1" if cfg.bot_guard_enabled else "0",
                "BOT_AUTO_TORCH": "1" if cfg.bot_auto_torch else "0",
                "BOT_AUTO_SLEEP": "1" if cfg.bot_auto_sleep else "0",
                "BOT_AUTO_EAT": "1" if cfg.bot_auto_eat else "0",
                "BOT_SKIN_VARIANT": str(cfg.skin_variant or "mint_3d"),
                "BOT_CPM_EMOTES": "1" if cfg.cpm_emotes_enabled else "0",
            })

            creationflags = 0x08000000 if os.name == "nt" else 0
            proc = subprocess.Popen(
                [node, str(BOT_ENTRY)],
                cwd=str(BOT_DIR),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
            with self._lock:
                self._proc = proc
                self._last_event_id = 0

            def _drain() -> None:
                if not proc.stdout:
                    return
                for line in proc.stdout:
                    s = line.strip()
                    if s:
                        self._log(f"[Bot] {s[:200]}")

            threading.Thread(target=_drain, name="bot-stdout", daemon=True).start()

            if not wait_for_tcp("127.0.0.1", self.api_port, timeout_sec=8.0):
                self.last_error = "实体伙伴本地 API 启动超时"
                self.disconnect()
                return False, self.last_error

            return True, f"正在以 {cfg.bot_username} 接入 {cfg.bot_host}:{cfg.bot_port}…"
        finally:
            with self._lock:
                self.starting = False

    def disconnect(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                self._http_json("POST", "/disconnect", {}, timeout=1.0)
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=2.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self.viaproxy.stop()
        self._cached_state = {"connected": False}

    def push_config(self, cfg: CompanionConfig) -> None:
        if not self.is_process_running():
            return
        self._http_json(
            "POST",
            "/config",
            {
                "owner": cfg.bot_owner,
                "guardEnabled": cfg.bot_guard_enabled,
                "autoTorch": cfg.bot_auto_torch,
                "autoSleep": cfg.bot_auto_sleep,
                "autoEat": cfg.bot_auto_eat,
                "skinVariant": cfg.skin_variant,
                "cpmEmotesEnabled": cfg.cpm_emotes_enabled,
            },
            timeout=1.5,
        )

    def send_action(self, action_payload: dict[str, Any]) -> dict[str, Any]:
        act = str(action_payload.get("action") or "").lower()
        if act == "build_pause":
            return self.pause_build()
        if act == "build_resume":
            return self.resume_build()
        if act == "build_cancel":
            return self.cancel_build()
        if not self.is_process_running():
            return {"ok": False, "error": "实体伙伴未连接"}
        code, data = self._http_json("POST", "/action", action_payload, timeout=8.0)
        if code == 0:
            return {"ok": False, "error": data.get("error") or "连接实体伙伴失败"}
        return data

    def start_build(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.is_process_running():
            return {"ok": False, "error": "实体伙伴尚未连接进游戏"}
        # Save checkpoint so user can resume even after MC / app restart
        try:
            BUILD_CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
            BUILD_CHECKPOINT_PATH.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        code, data = self._http_json("POST", "/build/start", payload, timeout=20.0)
        if code == 0:
            return {"ok": False, "error": data.get("error") or "发送蓝图到实体伙伴失败"}
        return data

    def pause_build(self) -> dict[str, Any]:
        code, data = self._http_json("POST", "/build/pause", {}, timeout=4.0)
        if code == 200:
            self._update_checkpoint_status(data.get("status") or {})
        return data if code != 0 else {"ok": False, "error": "实体伙伴未连接"}

    def resume_build(self) -> dict[str, Any]:
        code, data = self._http_json("POST", "/build/resume", {}, timeout=4.0)
        return data if code != 0 else {"ok": False, "error": "实体伙伴未连接"}

    def cancel_build(self) -> dict[str, Any]:
        code, data = self._http_json("POST", "/build/cancel", {}, timeout=4.0)
        self.clear_checkpoint()
        return data if code != 0 else {"ok": True, "message": "已清理建造记录"}

    def _update_checkpoint_status(self, st: dict[str, Any]) -> None:
        if not BUILD_CHECKPOINT_PATH.exists() or not st:
            return
        try:
            cur = json.loads(BUILD_CHECKPOINT_PATH.read_text(encoding="utf-8"))
            if cur.get("jobId") != st.get("jobId"):
                return
            if st.get("status") in ("done", "cancelled"):
                self.clear_checkpoint()
                return
            cur["startIndex"] = int(st.get("currentIndex") or 0)
            cur["placedBlocks"] = int(st.get("placedBlocks") or 0)
            cur["skippedBlocks"] = int(st.get("skippedBlocks") or 0)
            BUILD_CHECKPOINT_PATH.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    @staticmethod
    def get_checkpoint_summary() -> dict[str, Any] | None:
        if not BUILD_CHECKPOINT_PATH.exists():
            return None
        try:
            cur = json.loads(BUILD_CHECKPOINT_PATH.read_text(encoding="utf-8"))
            total = len(cur.get("blocks") or [])
            idx = int(cur.get("startIndex") or 0)
            if total <= 0 or idx >= total:
                return None
            return {
                "jobId": cur.get("jobId"),
                "name": cur.get("name"),
                "mode": cur.get("mode", "precise"),
                "startIndex": idx,
                "totalBlocks": total,
                "origin": cur.get("origin"),
                "rotation": cur.get("rotation", 0),
            }
        except Exception:
            return None

    def resume_checkpoint(self) -> dict[str, Any]:
        if not BUILD_CHECKPOINT_PATH.exists():
            return {"ok": False, "error": "没有未完成的建造断点"}
        try:
            payload = json.loads(BUILD_CHECKPOINT_PATH.read_text(encoding="utf-8"))
            return self.start_build(payload)
        except Exception as e:
            return {"ok": False, "error": f"读取断点失败: {e}"}

    @staticmethod
    def clear_checkpoint() -> None:
        try:
            BUILD_CHECKPOINT_PATH.unlink(missing_ok=True)
        except Exception:
            pass

    def get_state(self, max_age_sec: float = 0.6) -> dict[str, Any]:
        now = time.monotonic()
        if not self.is_process_running():
            return {
                "connected": False,
                "running": False,
                "starting": self.starting,
                "lastError": self.last_error,
                "viaproxyRunning": self.viaproxy.is_running(),
            }
        if now - self._last_state_fetch < max_age_sec:
            return dict(self._cached_state)
        code, data = self._http_json("GET", "/state", None, timeout=1.2)
        if code == 200 and isinstance(data, dict):
            data["running"] = True
            data["starting"] = self.starting
            data["viaproxyRunning"] = self.viaproxy.is_running()
            if data.get("lastError"):
                self.last_error = str(data["lastError"])
            bs = data.get("buildStatus") or {}
            if bs.get("status") in ("building", "paused", "missing_materials") and bs.get("currentIndex", 0) > 0:
                if int(bs["currentIndex"]) % 25 == 0 or bs.get("status") != "building":
                    self._update_checkpoint_status(bs)
            elif bs.get("status") in ("done", "cancelled"):
                self.clear_checkpoint()
            self._cached_state = data
            self._last_state_fetch = now
            return dict(data)
        return dict(self._cached_state)

    def poll_events(self) -> list[dict[str, Any]]:
        if not self.is_process_running():
            return []
        code, data = self._http_json("GET", f"/events?since={self._last_event_id}", None, timeout=1.0)
        if code != 200:
            return []
        evs = data.get("events") or []
        for ev in evs:
            eid = int(ev.get("id") or 0)
            if eid > self._last_event_id:
                self._last_event_id = eid
        return evs

    def format_state_for_prompt(self) -> str:
        st = self.get_state(max_age_sec=0.8)
        if not st.get("connected"):
            return ""
        pos = st.get("pos") or {}
        inv_items = [f"{it['name']}x{it['count']}" for it in (st.get("inventory") or []) if it]
        mobs = [f"{m['name']}({m['dist']}m)" for m in (st.get("nearbyMobs") or [])[:5]]
        task = st.get("activeTask") or {}
        lines = [
            f"[BOT_STATE] 你正以实体伙伴「{st.get('username')}」的身份在 MC 26.2 世界里陪他玩！",
            f"HP={st.get('hp')}/20, 饱食={st.get('food')}/20, 坐标=({pos.get('x')},{pos.get('y')},{pos.get('z')}), 维度={st.get('dimension')}",
            f"主人={st.get('ownerName') or '未知'}, 距离={st.get('ownerDist')}格, 夜晚={st.get('isNight')}, 下雨={st.get('isRaining')}, 护卫={'开' if st.get('guardEnabled') else '关'}",
        ]
        if task:
            lines.append(f"当前任务: {task.get('detail') or task.get('name')}")
        if mobs:
            lines.append("附近生物: " + ", ".join(mobs))
        if inv_items:
            lines.append("随身背包: " + ", ".join(inv_items[:14]))
        return "\n".join(lines)
