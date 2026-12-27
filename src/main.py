"""Main coordinator for MC 26.2 AGY Companion v6.0 (Skinview3D + Real MC Icons + Closed-Loop Agent + POV)."""

from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import queue
import re
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

# Ensure src imports resolve cleanly when launched from pythonw.exe / VBS
SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from agy_brain import AgyBrain, resolve_agy_executable
from agent_loop import AgentLoopController, parse_goal_continue, validate_custom_plan_steps
from audio_stt import VoiceListener
from audio_tts import TTSPlayer
from blueprint_presets import get_preset, list_presets
from bot_bridge import BotBridge, match_fast_bot_command
from capture import ScreenCapturer
from config import (
    COMPANION_MODES,
    CONFIG_PATH,
    CompanionConfig,
    EFFORT_LABELS,
    MODEL_ALIASES,
    MODEL_LABELS,
    PANEL_THEMES,
    PERSONA_LABELS,
    PTT_KEYS,
    QUOTA_SAVER_MODES,
    SCENE_PRESETS,
    SKIN_VARIANTS,
    SUPPORTED_EFFORTS,
    VISION_MODE_ALIASES,
    VOICE_ALIASES,
    VOICE_LABELS,
    VOICE_SFX_MODES,
    VOICE_TRIGGER_MODES,
    clamp_port,
    config_to_public_dict,
    load_config,
    resolve_mc_instance_from_config,
    save_config,
)
from craft_planner import item_zh, plan_craft, strip_ns as craft_strip_ns
from fallback_brain import FallbackBrain, extract_memory_add, parse_full_envelope
from hotkeys import HotkeyManager
from hud import CompanionHUD
from log_watcher import LogWatcher
from mc_icons import McIconProvider
from memory_store import MemoryStore
from skin_manager import SkinManager
from bilibili_blueprint import resolve_bilibili_blueprint
from nl_architect import generate_and_save_blueprint
from panel_server import PanelServer, launch_panel_window
from plan_runner import PlanRunner
from schematic_parser import (
    RUNTIME_SCHEMATICS_DIR,
    get_layer_slice,
    load_schematic_by_id,
    rotate_blueprint,
    scan_schematic_files,
    summarize_blueprint,
)
from tray import CompanionTray

RUNTIME_DIR = ROOT_DIR / "runtime"
LOG_FILE = RUNTIME_DIR / "companion.log"
SCREEN_PATH = RUNTIME_DIR / "latest_screen.jpg"
MODELS_DIR = ROOT_DIR / "models"
SENSE_VOICE_DIR = MODELS_DIR / "sense-voice"
VAD_PATH = MODELS_DIR / "silero_vad.onnx"
SCHEMA_PATH = RUNTIME_DIR / "response_schema.json"
AGENTS_MD_PATH = ROOT_DIR / "AGENTS.md"

MUTEX_NAME = "Global\\MC_AGY_Companion_SingleInstance_v1"

SCREEN_KEYWORDS = ("看屏幕", "看看这", "屏幕上", "看一眼", "画面", "截屏", "这是什么", "这是啥", "帮我看")

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "control": {
            "type": "object",
            "properties": {
                "listening": {"type": ["boolean", "null"]},
                "proactive_enabled": {"type": ["boolean", "null"]},
                "proactive_interval_sec": {"type": ["integer", "null"]},
                "vision_mode": {"type": ["string", "null"]},
                "model": {"type": ["string", "null"]},
                "effort": {"type": ["string", "null"]},
                "persona": {"type": ["string", "null"]},
                "voice": {"type": ["string", "null"]},
            },
            "additionalProperties": False,
        },
        "bot_action": {"type": "object"},
        "goal_continue": {"type": "boolean"},
        "emote": {"type": "string"},
        "memory_add": {"type": "array"},
    },
    "required": ["reply", "control"],
    "additionalProperties": False,
}


def compute_material_diff(
    materials: list[dict[str, Any]],
    bot_inv: list[dict[str, Any] | None] | None,
    chest_totals: dict[str, int] | None,
) -> list[dict[str, Any]]:
    """Compute material diff comparing blueprint BOM against bot inventory + shared chest totals."""
    inv_map: dict[str, int] = {}
    for it in (bot_inv or []):
        if not isinstance(it, dict):
            continue
        iid = craft_strip_ns(str(it.get("name") or it.get("id") or ""))
        try:
            cnt = int(it.get("count") or 0)
        except Exception:
            continue
        if iid and cnt > 0:
            inv_map[iid] = inv_map.get(iid, 0) + cnt

    chest_map: dict[str, int] = {}
    for k, v in (chest_totals or {}).items():
        iid = craft_strip_ns(str(k))
        try:
            cnt = int(v)
        except Exception:
            continue
        if iid and cnt > 0:
            chest_map[iid] = chest_map.get(iid, 0) + cnt

    out: list[dict[str, Any]] = []
    for m in (materials or []):
        if not isinstance(m, dict):
            continue
        iid = craft_strip_ns(str(m.get("id") or ""))
        if not iid:
            continue
        need = max(0, int(m.get("count") or 0))
        have_bot = inv_map.get(iid, 0)
        have_chest = chest_map.get(iid, 0)
        total = have_bot + have_chest
        if total >= need:
            status = "ok"
        elif total > 0:
            status = "partial"
        else:
            status = "missing"
        out.append({
            "id": iid,
            "zh": str(m.get("zh") or item_zh(iid)),
            "need": need,
            "have_bot": have_bot,
            "have_chest": have_chest,
            "status": status,
        })
    return out


def _setup_logging() -> logging.Logger:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("mc_companion")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(fh)
        if sys.stderr is not None:
            sh = logging.StreamHandler(sys.stderr)
            sh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
            logger.addHandler(sh)
    return logger


def _acquire_single_instance_mutex() -> int | None:
    if os.name != "nt":
        return 1
    k32 = ctypes.windll.kernel32
    handle = k32.CreateMutexW(None, False, MUTEX_NAME)
    ERROR_ALREADY_EXISTS = 183
    if not handle:
        return None
    if k32.GetLastError() == ERROR_ALREADY_EXISTS:
        k32.CloseHandle(handle)
        return None
    return handle


def detect_cpm_mod(cfg: CompanionConfig) -> tuple[bool, str]:
    inst = resolve_mc_instance_from_config(cfg)
    mods_dir = inst / "mods"
    if not mods_dir.exists():
        return False, ""
    for f in mods_dir.iterdir():
        if f.suffix.lower() == ".jar" and "customplayermodels" in f.name.lower():
            return True, f.name
    return False, ""


def read_save_summary_fast(cfg: CompanionConfig) -> dict[str, Any]:
    script = ROOT_DIR / "tools" / "mc_save_info.py"
    if not script.exists():
        return {}
    try:
        res = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4.0,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        raw = json.loads((res.stdout or "").strip())
        if not isinstance(raw, dict):
            return {}
        weather_zh = {"clear": "晴朗", "rain": "下雨", "thunder": "雷暴"}.get(str(raw.get("weather") or "").lower(), str(raw.get("weather") or "--"))
        player = raw.get("player") or {}
        pos = player.get("pos") or []
        coords = f"{int(round(pos[0]))}, {int(round(pos[1]))}, {int(round(pos[2]))}" if len(pos) == 3 else "--"
        tod = int(raw.get("time_of_day") or 0)
        time_label = f"第 {raw.get('day')} 天 · {'夜晚' if 12541 <= tod <= 23458 else '白天'}" if raw.get("day") is not None else "--"
        return {
            "world_name": str(raw.get("world_name") or raw.get("save_folder") or "--"),
            "day": raw.get("day"),
            "weather": weather_zh,
            "coords": coords,
            "time_label": time_label,
            "mc_version": str(raw.get("mc_version") or "26.2"),
            "deaths": (raw.get("stats") or {}).get("deaths"),
            "play_time_hours": (raw.get("stats") or {}).get("play_time_hours"),
        }
    except Exception:
        return {}


@dataclass
class TurnRequest:
    source: str
    text: str
    emotion: str = ""
    force_capture: bool = False


class CompanionApp:
    def __init__(self, logger: logging.Logger) -> None:
        self.logger = logger
        self.cfg: CompanionConfig = load_config()
        self.listening = not self.cfg.start_muted
        self.busy = False
        self.phase = "muted"
        self._stop_event = threading.Event()
        self._shutdown_lock = threading.Lock()
        self._did_shutdown = False
        self._turn_q: queue.Queue[TurnRequest] = queue.Queue()
        self._last_interaction = time.monotonic()
        self._last_proactive = time.monotonic()
        self._last_local_chatter = 0.0
        self._idle_vision_streak = 0
        self._quota_stats: dict[str, int] = {
            "local_0ms_handled": 0,
            "vision_skipped_idle": 0,
            "delta_chars_saved": 0,
            "eco_routed": 0,
        }
        self._last_usage: dict[str, Any] = {}
        self._chat_history: deque[dict[str, Any]] = deque(maxlen=80)
        self._save_summary_cache: dict[str, Any] = {}
        self._save_summary_at: float = 0.0
        self._save_summary_refreshing = False
        self._system_prompt = AGENTS_MD_PATH.read_text(encoding="utf-8", errors="replace") if AGENTS_MD_PATH.exists() else ""

        self._bp_lock = threading.Lock()
        self._bp_cache: dict[tuple[str, str, int], dict[str, Any]] = {}
        self._speak_guard_lock = threading.Lock()
        self._speak_thread_active = False
        self._agent_loop_state: dict[str, Any] = {
            "active": False,
            "step": 0,
            "max_steps": self.cfg.agent_loop_max_steps,
            "trace": [],
        }

        self.memory = MemoryStore()
        self.plan_runner = PlanRunner()
        self.mc_icons = McIconProvider(mc_log_path=self.cfg.mc_log_path)
        self.skin_manager = SkinManager()

        # v7.0: decoupled action channel + 0s interruption token
        self._action_q: queue.Queue[dict[str, Any]] = queue.Queue()
        self._action_gen_lock = threading.Lock()
        self._action_gen = 0
        self._action_cancel_event = threading.Event()
        self._action_busy = False

        self.hud = CompanionHUD()
        self.tts = TTSPlayer()
        self.capturer = ScreenCapturer(SCREEN_PATH, max_dim=1280)
        self.log_watcher = LogWatcher(
            Path(self.cfg.mc_log_path),
            chat_prefix=self.cfg.chat_prefix,
            ignore_senders={self.cfg.bot_username} if self.cfg.bot_username else set(),
        )
        self.bot_bridge = BotBridge(logger=lambda m: self.logger.info(m))
        self.brain = AgyBrain(
            workspace_dir=ROOT_DIR,
            model=self.cfg.model,
            effort=self.cfg.effort,
            use_json_schema=self.cfg.use_json_schema,
            schema_path=SCHEMA_PATH,
            max_turns_before_recycle=self.cfg.auto_compact_turns,
            logger=lambda m: self.logger.info(m),
        )
        self.stt = VoiceListener(
            sense_voice_dir=SENSE_VOICE_DIR,
            vad_model_path=VAD_PATH,
            on_utterance=self._on_voice_utterance,
            on_barge_in=self._on_barge_in,
            is_tts_speaking=lambda: self.tts.is_speaking,
            num_threads=4,
            get_last_tts_end=lambda: self.tts.last_spoken_end,
        )
        self.hotkeys = HotkeyManager(
            {
                "toggle_mic": self.toggle_mic,
                "toggle_proactive": self.toggle_proactive,
                "look_now": self.look_now,
                "open_panel": self.open_panel,
            }
        )
        self.panel = PanelServer(
            {
                "get_state": self._panel_get_state,
                "get_logs": self._panel_get_logs,
                "get_mc_icon": self.mc_icons.get_icon_png,
                "get_mc_atlas_png": lambda: self.mc_icons.get_block_atlas()[0],
                "get_mc_atlas_manifest": lambda: self.mc_icons.get_block_atlas()[1],
                "get_bot_pov": self._panel_get_bot_pov,
                "get_journal": lambda: self.memory.list_journal(40),
                "skin_list": self.skin_manager.list_skins,
                "skin_custom_png": self.skin_manager.get_custom_png,
                "skin_upload": self._panel_skin_upload,
                "skin_fetch": self._panel_skin_fetch,
                "skin_delete": self._panel_skin_delete,
                "update_config": self._panel_update_config,
                "command": self._panel_command,
                "apply_preset": self._panel_apply_preset,
                "memory": self._panel_memory,
                "waypoints": self._panel_waypoints,
                "bot_connect": self._panel_bot_connect,
                "bot_disconnect": self._panel_bot_disconnect,
                "bot_action": self._panel_bot_action,
                "skin_switch": self._panel_skin_switch,
                "setup_cpm": self._panel_setup_cpm,
                "setup_viaproxy": self._panel_setup_viaproxy,
                "fallback_test": self._panel_fallback_test,
                "list_schematics": self._panel_list_schematics,
                "schematic_inspect": self._panel_schematic_inspect,
                "schematic_layer": self._panel_schematic_layer,
                "schematic_material_diff": self._panel_schematic_material_diff,
                "schematic_upload": self._panel_schematic_upload,
                "schematic_generate": self._panel_schematic_generate,
                "schematic_bilibili": self._panel_schematic_bilibili,
                "build_start": self._panel_build_start,
                "build_pause": lambda _b: self.bot_bridge.pause_build(),
                "build_resume": lambda _b: self.bot_bridge.resume_build(),
                "build_cancel": lambda _b: self.bot_bridge.cancel_build(),
                "build_resume_checkpoint": lambda _b: self.bot_bridge.resume_checkpoint(),
            },
            port=self.cfg.panel_port,
            logger=lambda m: self.logger.info(m),
        )
        self.tray = CompanionTray(
            {
                "open_panel": self.open_panel,
                "toggle_bot": self.toggle_bot_connection,
                "toggle_mic": self.toggle_mic,
                "toggle_proactive": self.toggle_proactive,
                "look_now": self.look_now,
                "show_guide": lambda: self.show_guide(duration_ms=9500),
                "set_freq_high": lambda: self._set_freq(20, "高频 20s"),
                "set_freq_med": lambda: self._set_freq(60, "中频 60s"),
                "set_freq_low": lambda: self._set_freq(120, "低频 120s"),
                "set_freq_off": lambda: self._set_proactive(False),
                "set_model_helium_med": lambda: self._set_model_effort("helium", "medium"),
                "set_model_helium_high": lambda: self._set_model_effort("helium", "high"),
                "set_model_hydrogen_med": lambda: self._set_model_effort("hydrogen", "medium"),
                "set_model_neon_med": lambda: self._set_model_effort("neon", "medium"),
                "open_config": lambda: os.startfile(str(CONFIG_PATH)),
                "open_log": lambda: os.startfile(str(LOG_FILE)),
                "reset_session": self._reset_session,
                "quit": self.shutdown,
            }
        )

    # ---------- Formatting helpers ----------

    def _model_short(self) -> str:
        return MODEL_LABELS.get(self.cfg.model, self.cfg.model)

    def _effort_short(self) -> str:
        return EFFORT_LABELS.get(self.cfg.effort, self.cfg.effort)

    def _speaker_badge(self) -> str:
        voice_name = VOICE_LABELS.get(self.cfg.voice, self.cfg.voice).split("(", 1)[0]
        persona_name = PERSONA_LABELS.get(self.cfg.persona, self.cfg.persona)
        return f"✦ {voice_name} · {persona_name}"

    def _record_chat(self, role: str, text: str, speaker: str = "", meta: str = "") -> None:
        item = {
            "role": role,
            "text": text,
            "speaker": speaker or ("你" if role == "user" else "晓伊"),
            "meta": meta,
            "time": datetime.now().strftime("%H:%M:%S"),
        }
        self._chat_history.append(item)
        try:
            self.panel.events.publish("chat_final", item)
        except Exception:
            pass

    def _dispatch_bot_action_async(self, bot_action: dict[str, Any], engine_label: str = "", goal_continue: bool = False) -> None:
        """Enqueue bot action onto the decoupled action channel and immediately interrupt any prior running action."""
        b_act = str(bot_action.get("action") or "").lower()
        if not b_act:
            return
        with self._action_gen_lock:
            self._action_gen += 1
            my_gen = self._action_gen
            was_busy = self._action_busy
            self._action_cancel_event.set()
            self._action_cancel_event = threading.Event()
            cancel_ev = self._action_cancel_event
        if was_busy and b_act not in ("stop",):
            try:
                self.bot_bridge.send_action({"action": "stop"})
            except Exception:
                pass
        self._action_q.put({
            "gen": my_gen,
            "cancel_ev": cancel_ev,
            "action": dict(bot_action),
            "engine_label": engine_label,
            "goal_continue": goal_continue,
        })

    def _action_worker_loop(self) -> None:
        """Dedicated background lane for Mineflayer actions + bounded Helium closed-loop self-correction."""
        while not self._stop_event.is_set():
            try:
                job = self._action_q.get(timeout=0.25)
            except queue.Empty:
                continue
            my_gen = int(job["gen"])
            cancel_ev: threading.Event = job["cancel_ev"]
            bot_action: dict[str, Any] = job["action"]
            if cancel_ev.is_set() or my_gen != self._action_gen or not self.bot_bridge.is_connected():
                continue

            self._action_busy = True
            try:
                b_act = str(bot_action.get("action") or "").lower()
                if b_act == "build_preset":
                    self._nl_build_preset(str(bot_action.get("target") or ""))
                    continue
                if b_act == "build_schematic":
                    self._nl_build_schematic(str(bot_action.get("target") or ""))
                    continue
                if b_act == "build_custom":
                    self._nl_build_custom(str(bot_action.get("description") or bot_action.get("target") or ""))
                    continue

                goal_cont = bool(job.get("goal_continue", False))
                cur_action: dict[str, Any] = bot_action
                cur_res = self._panel_bot_action(cur_action)
                max_loop = max(1, min(5, int(self.cfg.agent_loop_max_steps))) if self.cfg.agent_loop_enabled else 0
                trace: list[dict[str, Any]] = [{
                    "step": 0,
                    "action": str(cur_action.get("action") or ""),
                    "ok": bool(cur_res.get("ok", False)),
                    "detail": str(cur_res.get("error") or cur_res.get("message") or "")[:120],
                }]
                self._agent_loop_state = {"active": False, "step": 0, "max_steps": max_loop, "trace": trace}
                self.panel.events.publish("loop_step", dict(self._agent_loop_state))

                loop_step = 0
                while (
                    self.cfg.agent_loop_enabled
                    and not self._stop_event.is_set()
                    and not cancel_ev.is_set()
                    and my_gen == self._action_gen
                    and self.bot_bridge.is_connected()
                    and AgentLoopController.should_continue(cur_action, cur_res, goal_cont, loop_step, max_loop)
                ):
                    loop_step += 1
                    self._agent_loop_state = {
                        "active": True,
                        "step": loop_step,
                        "max_steps": max_loop,
                        "trace": list(trace),
                    }
                    self.panel.events.publish("loop_step", dict(self._agent_loop_state))
                    fb_bot_ctx = self.bot_bridge.format_state_for_prompt(use_delta=True)
                    fb_prompt = AgentLoopController.build_feedback_prompt(loop_step, max_loop, cur_action, cur_res, fb_bot_ctx)
                    self.logger.info(f"AGENT LOOP step={loop_step}/{max_loop} prev={cur_action.get('action')} ok={cur_res.get('ok')}")
                    fb_reply, fb_ctrl, fb_meta = self.brain.ask(fb_prompt)
                    if cancel_ev.is_set() or my_gen != self._action_gen or fb_meta.get("status") != "SUCCESS":
                        break
                    self._apply_control(fb_ctrl)
                    fb_action: dict[str, Any] = {}
                    fb_emote = ""
                    fb_mem: list[Any] = []
                    so_fb = fb_meta.get("structured_output")
                    if isinstance(so_fb, dict):
                        if isinstance(so_fb.get("bot_action"), dict):
                            fb_action = so_fb["bot_action"]
                        if isinstance(so_fb.get("emote"), str):
                            fb_emote = so_fb["emote"].strip().lower()
                        if isinstance(so_fb.get("memory_add"), list):
                            fb_mem = so_fb["memory_add"]
                    elif fb_meta.get("raw_response"):
                        r_fb, c_fb, ba_fb, em_fb = parse_full_envelope(str(fb_meta["raw_response"]))
                        if r_fb and not fb_reply:
                            fb_reply = r_fb
                        if c_fb and not fb_ctrl:
                            self._apply_control(c_fb)
                        if ba_fb:
                            fb_action = ba_fb
                        if em_fb:
                            fb_emote = em_fb
                        fb_mem = extract_memory_add(str(fb_meta["raw_response"]))
                    for m_item in fb_mem[:3]:
                        if isinstance(m_item, dict) and str(m_item.get("text") or "").strip():
                            try:
                                self.memory.add_note(str(m_item["text"]), tag=str(m_item.get("tag") or "记忆"))
                            except Exception:
                                pass
                    if fb_emote and self.cfg.cpm_emotes_enabled:
                        self.bot_bridge.send_action({"action": "emote", "target": fb_emote})
                    goal_cont = parse_goal_continue(fb_meta, str(fb_meta.get("raw_response") or ""))
                    if fb_reply:
                        self._speak_async_if_idle(fb_reply, engine=f"行动反馈 {loop_step}/{max_loop}")
                    if not fb_action or not fb_action.get("action") or cancel_ev.is_set() or my_gen != self._action_gen:
                        break
                    cur_action = fb_action
                    fb_act_name = str(cur_action.get("action") or "").lower()
                    if fb_act_name in ("build_preset", "build_schematic", "build_custom"):
                        cur_res = {"ok": True, "message": f"已转交建造：{fb_act_name}"}
                        if fb_act_name == "build_preset":
                            threading.Thread(target=self._nl_build_preset, args=(str(cur_action.get("target") or ""),), daemon=True).start()
                        elif fb_act_name == "build_schematic":
                            threading.Thread(target=self._nl_build_schematic, args=(str(cur_action.get("target") or ""),), daemon=True).start()
                        else:
                            threading.Thread(target=self._nl_build_custom, args=(str(cur_action.get("description") or cur_action.get("target") or ""),), daemon=True).start()
                    else:
                        cur_res = self._panel_bot_action(cur_action)
                    trace.append({
                        "step": loop_step,
                        "action": fb_act_name,
                        "ok": bool(cur_res.get("ok", False)),
                        "detail": str(cur_res.get("error") or cur_res.get("message") or "")[:120],
                    })
                self._agent_loop_state = {
                    "active": False,
                    "step": loop_step,
                    "max_steps": max_loop,
                    "trace": trace[-8:],
                }
                self.panel.events.publish("loop_step", dict(self._agent_loop_state))
            except Exception as e:
                self.logger.exception(f"Action worker error: {e}")
            finally:
                with self._action_gen_lock:
                    if my_gen == self._action_gen:
                        self._action_busy = False

    def _telemetry_loop(self) -> None:
        """Stream lightweight audio waveform levels & HUD companion mini-line (~7 Hz when active)."""
        last_sent = 0.0
        last_comp = ""
        while not self._stop_event.is_set():
            self._stop_event.wait(0.14)
            if self._stop_event.is_set():
                break
            mic_lvl = float(getattr(self.stt, "current_rms", 0.0)) if self.listening else 0.0
            tts_lvl = float(getattr(self.tts, "current_level", 0.0)) if self.tts.is_speaking else 0.0
            awake = bool(self.stt.is_awake_window()) if hasattr(self.stt, "is_awake_window") else False
            active_lvl = tts_lvl if self.tts.is_speaking else mic_lvl
            comp_line = ""
            if self.bot_bridge.is_connected():
                st = self.bot_bridge.get_state(max_age_sec=1.5)
                hp = st.get("health")
                dist = st.get("ownerDistance")
                task = st.get("activeTask") or {}
                t_name = str(task.get("name") or "")[:8]
                parts = []
                if hp is not None:
                    parts.append(f"♥{int(round(float(hp)))}/20")
                if dist is not None:
                    parts.append(f"{float(dist):.1f}m")
                if t_name:
                    parts.append(t_name)
                comp_line = " · ".join(parts)
            if self.cfg.hud_enabled and (active_lvl > 0.04 or comp_line != last_comp):
                last_comp = comp_line
                try:
                    self.hud.set_telemetry(audio_level=active_lvl, companion_line=comp_line)
                except Exception:
                    pass
            now = time.monotonic()
            if self.panel.events.subscriber_count() > 0 and (active_lvl > 0.03 or awake or (now - last_sent > 1.2)):
                last_sent = now
                try:
                    self.panel.events.publish("audio_level", {
                        "mic": round(mic_lvl, 3),
                        "tts": round(tts_lvl, 3),
                        "awake": awake,
                        "speaking": bool(self.tts.is_speaking),
                    })
                except Exception:
                    pass

    def _current_mood(self) -> str:
        st = self.bot_bridge.get_state(max_age_sec=1.5)
        mood_obj = st.get("mood")
        if isinstance(mood_obj, dict) and mood_obj.get("mood"):
            return str(mood_obj["mood"])
        return "cheerful"

    def _should_capture_screen(self, req: TurnRequest) -> bool:
        if req.force_capture:
            return True
        if req.text and any(kw in req.text for kw in SCREEN_KEYWORDS):
            return True
        if self.cfg.vision_mode == "off":
            return False
        if self.cfg.vision_mode == "smart" and self.bot_bridge.is_connected():
            return False
        return True

    def _status_summary(self, phase: str | None = None) -> tuple[str, str, str, str]:
        bot_on = self.bot_bridge.is_connected()
        if bot_on and self.cfg.vision_mode == "smart":
            freq_txt = "联机省流"
        elif self.cfg.proactive_enabled:
            if self.cfg.proactive_interval_sec <= 30:
                freq_txt = f"高频 {self.cfg.proactive_interval_sec}s"
            elif self.cfg.proactive_interval_sec >= 90:
                freq_txt = f"低频 {self.cfg.proactive_interval_sec}s"
            else:
                freq_txt = f"主动 {self.cfg.proactive_interval_sec}s"
        else:
            freq_txt = "主动关"
        tail = f"{freq_txt}  ·  {self._model_short()} · {self._effort_short()}"
        if phase == "thinking":
            return f"思考中  ·  {tail}", "#F59E0B", "thinking", "#FBBF24"
        if phase == "speaking":
            return f"播报中  ·  {tail}", "#38BDF8", "speaking", "#38BDF8"
        if self.listening:
            return f"收音中  ·  {tail}", "#22C55E", "listening", "#34D399"
        return f"已静音  ·  {tail}", "#475569", "muted", "#64748B"

    def _refresh_status(self, phase: str | None = None) -> None:
        text, border, icon_state, dot_color = self._status_summary(phase)
        self.phase = icon_state
        if self.cfg.hud_enabled:
            self.hud.set_status(
                text,
                border_color=border,
                dot_color=dot_color,
                pulse=(icon_state != "muted"),
                phase=icon_state,
            )
        self.tray.set_state(icon_state, f"MC陪玩：{text}")

    def _notify(self, text: str, chime: str = "change", color: str = "#38BDF8") -> None:
        self.logger.info(f"TOAST: {text}")
        if self.cfg.hud_enabled:
            self.hud.show_toast(text, duration_ms=2600, border_color=color)
        if self.cfg.voice_sfx_mode != "silent":
            self.tts.play_chime(chime)
        self._refresh_status()

    # ---------- User actions / hotkeys ----------

    def open_panel(self) -> None:
        launch_panel_window(self.panel.port, logger=lambda m: self.logger.info(m))

    def toggle_bot_connection(self) -> None:
        if self.bot_bridge.is_process_running():
            self.bot_bridge.disconnect()
            self._notify("🔌 已断开实体伙伴", chime="toggle_off", color="#94A3B8")
        else:
            threading.Thread(target=self._connect_bot_async, daemon=True).start()

    def _connect_bot_async(self) -> tuple[bool, str]:
        if self.log_watcher.last_lan_port and self.cfg.bot_port == 25565:
            self.cfg.bot_port = self.log_watcher.last_lan_port
            save_config(self.cfg)
        self._notify(f"🤖 正在接入 {self.cfg.bot_host}:{self.cfg.bot_port}…", chime="ping", color="#38BDF8")
        ok, msg = self.bot_bridge.connect(self.cfg, detected_player=self.log_watcher.detected_player)
        if not ok:
            self._notify(f"⚠ 连接失败：{msg[:48]}", chime="error", color="#EF4444")
        else:
            # Push saved waypoints once bot API is listening
            wps = self.memory.list_waypoints()
            if wps:
                threading.Timer(2.0, lambda: self.bot_bridge.send_action({"action": "sync_waypoints", "waypoints": wps})).start()
            self._refresh_status()
        return ok, msg

    def show_guide(self, duration_ms: int = 9500) -> None:
        if not self.cfg.hud_enabled:
            return
        freq_str = f"{self.cfg.proactive_interval_sec}s" if self.cfg.proactive_enabled else "已关"
        rows = [
            ("Alt+P", "打开星雾薄荷控制台（3D 皮肤 · 传送点 · 记忆 · 蓝图差量）", "#A78BFA"),
            ("Alt+V", "开启 / 暂停持续语音聊天（按一次一直聊，再按静音）", "#34D399"),
            ("Alt+X", f"开启 / 关闭主动看屏（当前 {freq_str} · 联机实体后自动省流停看屏）", "#FBBF24"),
            ("Alt+C", "立刻看一眼屏幕 / 打断当前 AI 语音播报", "#38BDF8"),
        ]
        badge = "默认静音" if not self.listening else "正在收音"
        hint = f"{max(1, round(duration_ms / 1000))}秒后自动隐藏" if duration_ms > 0 else ""
        self.hud.show_guide(
            title="晓伊 · MC 26.2 陪玩 v5.0 已就绪",
            badge=badge,
            hint=hint,
            rows=rows,
            accent="#34D399",
            duration_ms=duration_ms,
        )

    def toggle_mic(self) -> None:
        self.hud.hide_subtitle()
        self.listening = not self.listening
        self.stt.set_listening(self.listening)
        if self.listening:
            self._notify("🟢 已开启持续收音（随时说话，Alt+V 静音）", chime="mic_on", color="#22C55E")
        else:
            self.tts.stop()
            self._notify("🔴 已暂停收音静音（Alt+V 恢复）", chime="mic_off", color="#94A3B8")

    def toggle_proactive(self) -> None:
        self.hud.hide_subtitle()
        self._set_proactive(not self.cfg.proactive_enabled)

    def _set_proactive(self, enabled: bool) -> None:
        self.cfg.proactive_enabled = enabled
        save_config(self.cfg)
        if enabled:
            self._notify(f"👀 已开启主动搭话（每 {self.cfg.proactive_interval_sec} 秒）", chime="toggle_on", color="#22C55E")
        else:
            self._notify("💤 已关闭主动搭话", chime="toggle_off", color="#94A3B8")

    def _set_freq(self, sec: int, label: str | None = None) -> None:
        sec = max(15, min(300, int(sec)))
        self.cfg.proactive_enabled = True
        self.cfg.proactive_interval_sec = sec
        save_config(self.cfg)
        self._notify(f"⏱ 主动频率已设为 {label or f'{sec}秒'}", chime="change", color="#38BDF8")

    def _set_model_effort(self, model_key: str | None = None, effort_key: str | None = None) -> None:
        new_model = self.cfg.model
        new_effort = self.cfg.effort
        if model_key:
            new_model = MODEL_ALIASES.get(model_key.lower().strip(), model_key)
        allowed = SUPPORTED_EFFORTS.get(new_model, ("low", "medium", "high"))
        if effort_key and effort_key.lower().strip() in ("low", "medium", "high", "xhigh"):
            new_effort = effort_key.lower().strip()
        if new_effort not in allowed:
            new_effort = "high" if new_effort == "xhigh" and "high" in allowed else "medium"
        if new_model == self.cfg.model and new_effort == self.cfg.effort:
            return
        self.cfg.model = new_model
        self.cfg.effort = new_effort
        save_config(self.cfg)
        self.brain.reconfigure(model=new_model, effort=new_effort)
        self._notify(f"🧠 已切换为 {self._model_short()} ({self._effort_short()})", chime="change", color="#A855F7")

    def look_now(self) -> None:
        if self.tts.is_speaking:
            self.tts.stop()
            self.hud.hide_subtitle()
            self._notify("✋ 已打断播报，马上看一眼屏幕", chime="ping", color="#F59E0B")
        else:
            self._notify("👀 正在看一眼屏幕…", chime="ping", color="#38BDF8")
        self._turn_q.put(TurnRequest(source="look_now", text="帮我看看我现在屏幕上的情况，简单聊聊或提个醒。", force_capture=True))

    def _reset_session(self) -> None:
        self.brain.reset_conversation()
        self.bot_bridge.reset_prompt_state()
        self._idle_vision_streak = 0
        self._chat_history.clear()
        self._notify("🔄 已重置对话记忆（新会话；长期便签与传送点保留）", chime="change", color="#F59E0B")

    def _on_barge_in(self) -> None:
        if self.tts.is_speaking:
            self.logger.info("Barge-in detected: stopping TTS")
            self.tts.stop()
            self.hud.hide_subtitle()

    def _on_voice_utterance(self, text: str, emotion: str) -> None:
        self.logger.info(f"STT [{emotion}]: {text}")
        self._enqueue_user_text("voice", text, emotion=emotion)

    def _speak_async_if_idle(self, reply: str, engine: str = "", send_to_mc: bool = False) -> None:
        if not reply:
            return
        with self._speak_guard_lock:
            if self._speak_thread_active or self.tts.is_speaking:
                return
            self._speak_thread_active = True

        def _runner() -> None:
            try:
                self._speak_and_display(reply, engine=engine, send_to_mc=send_to_mc)
            finally:
                with self._speak_guard_lock:
                    self._speak_thread_active = False

        threading.Thread(target=_runner, name="mc-tts-fast", daemon=True).start()

    def _enqueue_user_text(self, source: str, text: str, emotion: str = "") -> None:
        self._last_interaction = time.monotonic()
        self._record_chat("user", text, speaker="你", meta=source)
        fast = match_fast_bot_command(text)
        if fast is not None:
            action_payload, ack = fast
            if action_payload.get("action") == "apply_preset":
                preset_id = str(action_payload.get("preset") or "co_op")
                out = self._panel_apply_preset({"preset": preset_id})
                reply = ack if out.get("ok") else (out.get("error") or ack)
                self._speak_async_if_idle(reply, engine="0ms场景预设", send_to_mc=False)
                return
            if action_payload.get("action") == "set_voice_sfx":
                mode = str(action_payload.get("mode") or "animalese")
                if mode in VOICE_SFX_MODES:
                    self.cfg.voice_sfx_mode = mode
                    save_config(self.cfg)
                self._speak_async_if_idle(ack, engine="0ms本地指令", send_to_mc=False)
                return
            if self.bot_bridge.is_connected():
                out = self._panel_bot_action(action_payload)
                reply = ack if out.get("ok") else (out.get("error") or ack)
                self._speak_async_if_idle(reply, engine="0ms本地指令", send_to_mc=False)
                return
        self._turn_q.put(TurnRequest(source=source, text=text, emotion=emotion, force_capture=False))

    # ---------- Output & NL Control ----------

    def _speak_and_display(self, reply: str, engine: str = "", send_to_mc: bool = True) -> None:
        if not reply:
            return
        self._last_interaction = time.monotonic()
        self._record_chat("assistant", reply, speaker="晓伊", meta=engine)
        if send_to_mc and self.cfg.bot_chat_reply and self.bot_bridge.is_connected():
            safe_msg = reply.strip()
            if safe_msg and not safe_msg.startswith("/"):
                self.bot_bridge.send_action({"action": "chat", "message": safe_msg})
        self._refresh_status("speaking")
        badge = self._speaker_badge()
        if self.cfg.hud_enabled:
            self.hud.show_subtitle(reply, speaker=badge, accent="#38BDF8", hint="Alt+C 打断", duration_ms=0)
        self.tts.speak_blocking(
            reply,
            voice=self.cfg.voice,
            rate=self.cfg.tts_rate,
            mode=self.cfg.voice_sfx_mode,
            persona=self.cfg.persona,
            mood=self._current_mood(),
            on_end=(lambda: self.hud.show_subtitle(reply, speaker=badge, accent="#34D399", hint="", duration_ms=4200)) if self.cfg.hud_enabled else None,
        )

    def _apply_control(self, ctrl: dict[str, Any]) -> None:
        if not ctrl:
            return
        changes: list[str] = []

        if isinstance(ctrl.get("listening"), bool) and ctrl["listening"] != self.listening:
            self.listening = ctrl["listening"]
            self.stt.set_listening(self.listening)
            changes.append("收音开" if self.listening else "已静音")

        if isinstance(ctrl.get("proactive_enabled"), bool) and ctrl["proactive_enabled"] != self.cfg.proactive_enabled:
            self.cfg.proactive_enabled = ctrl["proactive_enabled"]
            changes.append("主动搭话开" if self.cfg.proactive_enabled else "主动搭话关")

        if isinstance(ctrl.get("proactive_interval_sec"), (int, float)):
            sec = max(15, min(300, int(ctrl["proactive_interval_sec"])))
            if sec != self.cfg.proactive_interval_sec:
                self.cfg.proactive_interval_sec = sec
                self.cfg.proactive_enabled = True
                changes.append(f"主动频率{sec}秒")

        if isinstance(ctrl.get("vision_mode"), str) and ctrl["vision_mode"].strip():
            vm = VISION_MODE_ALIASES.get(ctrl["vision_mode"].lower().strip(), "")
            if vm and vm != self.cfg.vision_mode:
                self.cfg.vision_mode = vm
                changes.append(f"看屏:{vm}")

        model_req = ctrl.get("model")
        effort_req = ctrl.get("effort")
        new_model = self.cfg.model
        new_effort = self.cfg.effort
        if isinstance(model_req, str) and model_req.strip():
            new_model = MODEL_ALIASES.get(model_req.lower().strip(), self.cfg.model)
        if isinstance(effort_req, str) and effort_req.lower().strip() in ("low", "medium", "high", "xhigh"):
            new_effort = effort_req.lower().strip()
        allowed = SUPPORTED_EFFORTS.get(new_model, ("low", "medium", "high"))
        if new_effort not in allowed:
            new_effort = "high" if new_effort == "xhigh" and "high" in allowed else "medium"
        if new_model != self.cfg.model or new_effort != self.cfg.effort:
            self.cfg.model = new_model
            self.cfg.effort = new_effort
            self.brain.reconfigure(model=new_model, effort=new_effort)
            changes.append(f"{self._model_short()}({self._effort_short()})")

        persona_req = ctrl.get("persona")
        if isinstance(persona_req, str) and persona_req.lower().strip() in PERSONA_LABELS:
            p = persona_req.lower().strip()
            if p != self.cfg.persona:
                self.cfg.persona = p
                changes.append(f"人设:{PERSONA_LABELS[p]}")

        voice_req = ctrl.get("voice")
        if isinstance(voice_req, str) and voice_req.strip():
            v = VOICE_ALIASES.get(voice_req.lower().strip(), "")
            if v and v != self.cfg.voice:
                self.cfg.voice = v
                changes.append(f"声线:{VOICE_LABELS.get(v, v)}")

        if changes:
            save_config(self.cfg)
            self._notify("⚙ 已调整：" + " · ".join(changes), chime="change", color="#A855F7")

    # ---------- Prompt building & turn loop ----------

    def _build_prompt(self, req: TurnRequest, img_path: Path | None, recent_logs: list[str], bot_ctx: str) -> str:
        parts = [
            f"[PERSONA: {self.cfg.persona}]",
            f"[STATE: model={self._model_short()}({self.cfg.effort}), vision={self.cfg.vision_mode}, proactive={'on' if self.cfg.proactive_enabled else 'off'}({self.cfg.proactive_interval_sec}s), voice={VOICE_LABELS.get(self.cfg.voice, self.cfg.voice)}, sfx={self.cfg.voice_sfx_mode}]",
        ]
        if bot_ctx:
            parts.append(bot_ctx)
        mem_block = self.memory.format_for_prompt(query=req.text, max_notes=8)
        if mem_block:
            parts.append(mem_block)
        if img_path is not None:
            parts.append("[SCREENSHOT: runtime/latest_screen.jpg]")
        if req.emotion:
            parts.append(f"[EMOTION: {req.emotion}]")
        if recent_logs:
            parts.append("[RECENT_MC_LOG]\n" + "\n".join(recent_logs[-6:]))

        if req.source == "proactive":
            parts.append("[PROACTIVE_CHECK] 你现在主动关心一下他。结合屏幕或实体状态轻松吐槽、夸奖、提醒或给点小建议（1-2句）。实在没啥可聊就返回空 reply。")
        elif req.source == "death":
            parts.append(f"[GAME_EVENT: DEATH] {req.text} — 快接一句！吐槽或安慰他一下。")
        elif req.source == "advancement":
            parts.append(f"[GAME_EVENT: ADVANCEMENT] {req.text} — 快恭喜他一句！")
        elif req.source == "chat":
            parts.append(f"[MC_CHAT] {req.text}")
        elif req.source == "panel":
            parts.append(f"[PANEL_CHAT] {req.text}")
        else:
            parts.append(f"[USER] {req.text}")
        return "\n".join(parts)

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                req = self._turn_q.get(timeout=0.2)
            except queue.Empty:
                continue

            self.busy = True
            self._refresh_status("thinking")
            try:
                want_screen = self._should_capture_screen(req)
                img_path: Path | None = None
                diff = 1.0
                if want_screen:
                    qs = self.cfg.quota_saver_mode
                    cap_dim = 960 if qs in ("balanced", "eco") else 1280
                    cap_q = 72 if qs in ("balanced", "eco") else 82
                    img_path, diff, is_mc = self.capturer.capture(
                        only_mc_foreground=self.cfg.only_capture_when_mc_foreground,
                        force=req.force_capture,
                        max_dim_override=cap_dim,
                        jpeg_quality=cap_q,
                    )
                    if req.source == "proactive" and (img_path is None or (not is_mc and self.cfg.only_capture_when_mc_foreground)):
                        continue
                    if req.source == "proactive" and diff < self.cfg.proactive_diff_threshold:
                        self._idle_vision_streak = min(4, self._idle_vision_streak + 1)
                        self._quota_stats["vision_skipped_idle"] += 1
                        continue
                    self._idle_vision_streak = 0
                elif req.source == "proactive" and not self.bot_bridge.is_connected():
                    continue

                use_delta = self.cfg.quota_saver_mode != "max"
                bot_ctx = self.bot_bridge.format_state_for_prompt(use_delta=use_delta)
                self._quota_stats["delta_chars_saved"] = self.bot_bridge.delta_chars_saved
                prompt = self._build_prompt(req, img_path, self.log_watcher.recent_lines(), bot_ctx)
                self.logger.info(f"TURN START [{req.source}] img={'yes' if img_path else 'no'} bot={'yes' if bot_ctx else 'no'} diff={diff:.3f}")

                if self.cfg.quota_saver_mode == "eco" and req.source == "proactive":
                    self._quota_stats["eco_routed"] += 1
                    raw_eco = self.brain.ask_eco(prompt, timeout_sec=35.0, model="gemini-4-hydrogen", effort="low")
                    reply, ctrl, meta = "", {}, {"status": "SUCCESS", "raw_response": raw_eco, "duration_sec": 0.0, "usage": {}}
                    r0, c0, _ba0, _em0 = parse_full_envelope(raw_eco)
                    reply, ctrl = r0, c0
                    engine_label = "AGY Eco(持久H-Low)"
                else:
                    def _on_delta(partial_txt: str) -> None:
                        try:
                            self.panel.events.publish("chat_delta", {"text": partial_txt, "speaker": "晓伊"})
                        except Exception:
                            pass

                    reply, ctrl, meta = self.brain.ask(prompt, on_text_delta=_on_delta)
                    engine_label = f"AGY {self._model_short()}"
                bot_action: dict[str, Any] = {}
                emote = ""
                memory_add: list[Any] = []

                if meta.get("status") == "SUCCESS":
                    so = meta.get("structured_output")
                    if isinstance(so, dict):
                        if isinstance(so.get("bot_action"), dict):
                            bot_action = so["bot_action"]
                        if isinstance(so.get("emote"), str):
                            emote = so["emote"].strip().lower()
                        if isinstance(so.get("memory_add"), list):
                            memory_add = so["memory_add"]
                    elif meta.get("raw_response"):
                        r2, c2, ba2, em2 = parse_full_envelope(str(meta["raw_response"]))
                        if r2 and not reply:
                            reply = r2
                        if c2 and not ctrl:
                            ctrl = c2
                        if ba2:
                            bot_action = ba2
                        if em2:
                            emote = em2
                        if not memory_add:
                            memory_add = extract_memory_add(str(meta["raw_response"]))
                    self._last_usage = {
                        "engine": engine_label,
                        "duration_sec": meta.get("duration_sec"),
                        **(meta.get("usage") or {}),
                    }
                elif self.cfg.fallback_enabled:
                    self.logger.info("Primary AGY failed; trying fallback API chain...")
                    reply, ctrl, bot_action, emote, fb_meta = FallbackBrain.ask(
                        prompt_text=prompt,
                        system_prompt=self._system_prompt,
                        providers_cfg=self.cfg.fallback_providers,
                        order=self.cfg.fallback_order,
                    )
                    engine_label = f"备用 {fb_meta.get('provider_label', '')}".strip()
                    meta = fb_meta
                    if fb_meta.get("status") == "SUCCESS":
                        self._last_usage = {
                            "engine": engine_label,
                            "duration_sec": fb_meta.get("duration_sec"),
                            **(fb_meta.get("usage") or {}),
                        }
                        self._notify(f"⚡ AGY 暂不可用，已自动切至 {engine_label}", chime="change", color="#F59E0B")

                self.logger.info(f"TURN END engine={engine_label} meta={meta.get('status')} ctrl={ctrl} bot_action={bot_action} emote={emote}")
                self._apply_control(ctrl)

                for m_item in memory_add[:4]:
                    if isinstance(m_item, dict) and str(m_item.get("text") or "").strip():
                        try:
                            self.memory.add_note(str(m_item["text"]), tag=str(m_item.get("tag") or "记忆"))
                        except Exception:
                            pass

                if bot_action and self.bot_bridge.is_connected():
                    goal_cont = parse_goal_continue(meta, str(meta.get("raw_response") or ""))
                    self._dispatch_bot_action_async(bot_action, engine_label=engine_label, goal_continue=goal_cont)
                if emote and self.bot_bridge.is_connected() and self.cfg.cpm_emotes_enabled:
                    self.bot_bridge.send_action({"action": "emote", "target": emote})

                if reply:
                    self._speak_and_display(reply, engine=engine_label)
                elif meta.get("status") == "ERROR":
                    if self.cfg.hud_enabled:
                        self.hud.show_toast("⚠ 模型调用出错，请查看日志或启用备用 API", duration_ms=3000, border_color="#EF4444")
            except Exception as e:
                self.logger.exception(f"Worker error: {e}")
                if self.cfg.hud_enabled:
                    self.hud.show_toast(f"⚠ 出错：{str(e)[:40]}", duration_ms=3000, border_color="#EF4444")
            finally:
                self.busy = False
                self._refresh_status()

    def _watcher_loop(self) -> None:
        last_chest_sync = 0.0
        while not self._stop_event.is_set():
            time.sleep(0.6)
            try:
                events = self.log_watcher.poll()
                for ev in events:
                    self.logger.info(f"LOG EVENT [{ev.kind}]: {ev.text}")
                    if ev.kind == "lan_opened":
                        new_port = int(ev.text)
                        if new_port != self.cfg.bot_port:
                            self.cfg.bot_port = new_port
                            save_config(self.cfg)
                        self._notify(f"🌐 检测到局域网已开放（端口 {new_port}），点控制台可一键进游戏！", chime="ping", color="#34D399")
                    elif ev.kind == "player_joined" and not self.cfg.bot_owner and ev.text.lower() != (self.cfg.bot_username or "").lower():
                        self.cfg.bot_owner = ev.text
                        save_config(self.cfg)
                    elif ev.kind == "chat":
                        self._enqueue_user_text("chat", ev.text)
                    elif ev.kind in ("death", "advancement") and self.cfg.proactive_enabled:
                        self._turn_q.put(TurnRequest(source=ev.kind, text=ev.text, force_capture=False))

                # Auto-sync scannedChests from bot into persistent MemoryStore
                if self.bot_bridge.is_process_running():
                    now = time.monotonic()
                    if now - last_chest_sync > 4.0:
                        last_chest_sync = now
                        bst = self.bot_bridge.get_state(max_age_sec=1.0)
                        chests = bst.get("scannedChests") or []
                        if chests:
                            self.memory.sync_from_bot_chests(chests)

                    for bev in self.bot_bridge.poll_events():
                        kind = str(bev.get("kind") or "")
                        txt = str(bev.get("text") or "")
                        now = time.monotonic()
                        if kind == "waypoint_set" and isinstance(bev.get("waypoint"), dict):
                            wp = bev["waypoint"]
                            self.memory.set_waypoint(
                                wp.get("name", "home"),
                                wp.get("x", 0), wp.get("y", 0), wp.get("z", 0),
                                wp.get("dimension", "minecraft:overworld"),
                                tag=wp.get("tag", "基地"),
                            )
                        if kind == "bot_death" and isinstance(bev.get("waypoint"), dict):
                            wp = bev["waypoint"]
                            self.memory.set_waypoint(
                                "last_death",
                                wp.get("x", 0), wp.get("y", 0), wp.get("z", 0),
                                wp.get("dimension", "minecraft:overworld"),
                                tag="阵亡点",
                            )
                            self.memory.add_note(
                                f"阵亡于 ({int(round(wp.get('x',0)))},{int(round(wp.get('y',0)))},{int(round(wp.get('z',0)))})",
                                tag="阵亡", importance=4,
                            )
                            self.memory.add_journal("death", "晓伊意外阵亡", f"坐标 ({int(round(wp.get('x',0)))}, {int(round(wp.get('y',0)))}, {int(round(wp.get('z',0)))})", pos=wp)
                        if kind == "build_done" and txt:
                            self.memory.add_note(txt, tag="建造", importance=3)
                            self.memory.add_journal("build", "蓝图建造完成", txt)
                        if kind in ("dimension_change", "villager_found", "mlg_save", "owner_low_hp") and txt:
                            self.memory.add_journal(kind, txt)

                        if kind in ("permission_warn", "build_missing", "build_error", "plan_failed"):
                            self._notify(f"⚠ {txt}", chime="error", color="#F59E0B")
                            self._speak_async_if_idle(txt, engine="系统提醒", send_to_mc=False)
                        elif kind in ("build_done", "build_milestone", "task_done"):
                            chime = "build_done" if kind == "build_done" else "happy"
                            self._notify(f"🏗 {txt}", chime=chime, color="#34D399")
                            self._speak_async_if_idle(txt, engine="建造汇报", send_to_mc=False)
                        elif kind == "creeper_dodge":
                            self._notify(f"💥 {txt}", chime="creeper", color="#EF4444")
                        elif kind in ("lava_escape", "retreat", "nether_warn", "stuck_alert", "deep_dark_avoid"):
                            self._notify(f"⚠ {txt}", chime="low_hp", color="#F59E0B")
                            if self.cfg.local_event_chatter and kind == "deep_dark_avoid" and (now - self._last_local_chatter > 12.0):
                                self._last_local_chatter = now
                                self._quota_stats["local_0ms_handled"] += 1
                                self._speak_async_if_idle(txt, engine="0ms避险", send_to_mc=False)
                        elif kind in ("fireball_deflect", "totem_saved", "creaking_heart", "lumber_done", "combat_kill", "mlg_save", "shield_break", "enderman_roof", "villager_found", "dimension_change"):
                            self._quota_stats["local_0ms_handled"] += 1
                            color = "#22D3EE" if kind in ("fireball_deflect", "mlg_save", "dimension_change") else "#34D399"
                            icon = "💧" if kind == "mlg_save" else ("🧭" if kind == "dimension_change" else ("🧑‍🌾" if kind == "villager_found" else "⚔"))
                            self._notify(f"{icon} {txt}", chime="happy", color=color)
                            if self.cfg.local_event_chatter and kind != "combat_kill" and (now - self._last_local_chatter > 10.0):
                                self._last_local_chatter = now
                                self._speak_async_if_idle(txt, engine="0ms战报", send_to_mc=False)
                        elif self.cfg.local_event_chatter and kind in ("rain_start", "night_fall", "low_hp", "spawned", "bot_death", "inv_full") and (now - self._last_local_chatter > 18.0):
                            self._last_local_chatter = now
                            self._quota_stats["local_0ms_handled"] += 1
                            chime = "low_hp" if kind == "low_hp" else "ping"
                            self._speak_async_if_idle(txt, engine="0ms本地事件", send_to_mc=False)
                            if kind == "low_hp" and self.cfg.voice_sfx_mode != "silent":
                                self.tts.play_chime(chime)

                if self.cfg.proactive_enabled and not self.busy and self._turn_q.empty() and not self.tts.is_speaking:
                    now = time.monotonic()
                    base_interval = max(15, self.cfg.proactive_interval_sec)
                    backoff_mult = (2 ** min(self._idle_vision_streak, 2)) if self.cfg.quota_saver_mode in ("balanced", "eco") else 1
                    interval = min(180, base_interval * backoff_mult)
                    if (now - self._last_proactive >= interval) and (now - self._last_interaction >= min(base_interval, 15)):
                        bot_on = self.bot_bridge.is_connected()
                        if bot_on and self.cfg.vision_mode == "smart":
                            self._last_proactive = now
                        elif not self.cfg.only_capture_when_mc_foreground or self.capturer.is_mc_foreground():
                            self._last_proactive = now
                            self._turn_q.put(TurnRequest(source="proactive", text="", force_capture=False))
            except Exception as e:
                self.logger.error(f"Watcher error: {e}")

    def _trigger_save_summary_refresh(self) -> None:
        if self._save_summary_refreshing:
            return
        self._save_summary_refreshing = True

        def _bg() -> None:
            try:
                summary = read_save_summary_fast(self.cfg)
                self._save_summary_cache = summary
                self._save_summary_at = time.monotonic()
                if summary.get("world_name"):
                    self.memory.set_world_key(f"{summary['world_name']}_{self.cfg.bot_host}:{self.cfg.bot_port}")
            finally:
                self._save_summary_refreshing = False

        threading.Thread(target=_bg, name="mc-save-summary", daemon=True).start()

    # ---------- Control Panel API handlers ----------

    def _panel_get_state(self) -> dict[str, Any]:
        now = time.monotonic()
        if now - self._save_summary_at > 20.0:
            self._trigger_save_summary_refresh()
        cpm_ok, cpm_file = detect_cpm_mod(self.cfg)
        bot_env = BotBridge.env_status()
        inst = resolve_mc_instance_from_config(self.cfg)
        sch_files = scan_schematic_files(inst)
        bot_st = self.bot_bridge.get_state()
        chest_totals = self.memory.total_item_counts()
        plan_steps = bot_st.get("plan_steps") or self.plan_runner.get_steps()
        bot_mode = bot_st.get("mode") or bot_st.get("companionMode") or self.cfg.companion_mode
        bot_state = dict(bot_st)
        bot_state["plan_steps"] = plan_steps
        bot_state["mode"] = bot_mode
        bot_state["reflex_stats"] = bot_st.get("reflex_stats") or {
            "creeperDodges": 0, "lavaEscapes": 0, "unstucks": 0, "itemsCollected": 0, "lastReflex": "",
        }
        bot_state["mood"] = bot_st.get("mood") or {"mood": "cheerful", "energy": 88}

        return {
            "phase": self.phase,
            "listening": self.listening,
            "busy": self.busy,
            "model_label": self._model_short(),
            "effort_label": self._effort_short(),
            "detected_lan_port": self.log_watcher.last_lan_port,
            "detected_player": self.log_watcher.detected_player,
            "companion_mode": self.cfg.companion_mode,
            "voice_sfx_mode": self.cfg.voice_sfx_mode,
            "survival_reflexes": self.cfg.survival_reflexes,
            "quota_saver_mode": self.cfg.quota_saver_mode,
            "active_preset": self.cfg.active_preset,
            "scene_presets": SCENE_PRESETS,
            "context_stats": self.brain.get_context_stats(),
            "quota_stats": {
                **self._quota_stats,
                "delta_chars_saved": self.bot_bridge.delta_chars_saved,
                "cache_read": self._last_usage.get("cache_read", 0),
            },
            "config": config_to_public_dict(self.cfg),
            "bot": bot_state,
            "bot_state": bot_state,
            "build_checkpoint": BotBridge.get_checkpoint_summary(),
            "memory_notes": self.memory.list_notes(),
            "journal": self.memory.list_journal(30),
            "skins": self.skin_manager.list_skins(),
            "waypoints": self.memory.list_waypoints(),
            "shared_chests": self.memory.list_chests(),
            "craft_suggestions": self.memory.compute_craft_suggestions(bot_inv=bot_st.get("inventory"), chest_totals=chest_totals, limit=5),
            "env": {
                "cpm_installed": cpm_ok,
                "cpm_filename": cpm_file,
                "bot_deps_installed": bot_env["deps_installed"],
                "viaproxy": bot_env["viaproxy"],
                "agy_ok": True,
                "mic_ready": self.stt.mic_ready,
                "mic_device": self.stt.mic_device,
                "mic_error": self.stt.last_error,
                "schematics_count": len(sch_files),
                "mc_icons": self.mc_icons.stats(),
            },
            "agent_loop": dict(self._agent_loop_state),
            "save_summary": self._save_summary_cache,
            "chat_history": list(self._chat_history),
            "last_usage": self._last_usage,
        }

    def _panel_get_bot_pov(self) -> dict[str, Any]:
        if not self.bot_bridge.is_connected():
            return {"ok": False, "connected": False, "pov": None}
        pov = self.bot_bridge.get_pov()
        if not isinstance(pov, dict) or not pov.get("ok"):
            return {"ok": False, "connected": True, "pov": None}
        return {"ok": True, "connected": True, "pov": pov}

    def _panel_get_logs(self, limit: int = 120) -> list[str]:
        if not LOG_FILE.exists():
            return []
        try:
            lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
            return lines[-max(10, min(500, limit)):]
        except Exception:
            return []

    def _panel_memory(self, body: dict[str, Any]) -> dict[str, Any]:
        op = str(body.get("op") or "add").lower().strip()
        if op == "add":
            note = self.memory.add_note(
                text=str(body.get("text") or ""),
                tag=str(body.get("tag") or ""),
                importance=body.get("importance", 3),
            )
            return {"ok": True, "note": note, "memory_notes": self.memory.list_notes()}
        if op == "delete":
            removed = self.memory.delete_note(str(body.get("id") or ""))
            return {"ok": removed, "memory_notes": self.memory.list_notes()}
        if op == "clear":
            cnt = self.memory.clear_notes()
            return {"ok": True, "removed": cnt, "memory_notes": []}
        return {"ok": False, "error": f"未知 memory 操作: {op}"}

    def _panel_waypoints(self, body: dict[str, Any]) -> dict[str, Any]:
        op = str(body.get("op") or "set").lower().strip()
        if op == "set":
            name = str(body.get("name") or "").strip()
            if not name:
                return {"ok": False, "error": "传送点名称不能为空"}
            st = self.bot_bridge.get_state(max_age_sec=0.8)
            pos = st.get("pos") or {}
            x = float(body["x"]) if body.get("x") is not None else float(pos.get("x", 0))
            y = float(body["y"]) if body.get("y") is not None else float(pos.get("y", 64))
            z = float(body["z"]) if body.get("z") is not None else float(pos.get("z", 0))
            dim = str(body.get("dimension") or st.get("dimension") or "minecraft:overworld")
            wp = self.memory.set_waypoint(name, x, y, z, dim, tag=str(body.get("tag") or ""), note=str(body.get("note") or ""))
            if self.bot_bridge.is_connected():
                self.bot_bridge.send_action({"action": "sync_waypoints", "waypoints": [wp]})
            return {"ok": True, "waypoint": wp, "waypoints": self.memory.list_waypoints()}
        if op == "delete":
            ok = self.memory.delete_waypoint(str(body.get("name") or ""))
            return {"ok": ok, "waypoints": self.memory.list_waypoints()}
        if op == "go":
            name = str(body.get("name") or "home").strip()
            wp = self.memory.get_waypoint(name)
            if not wp:
                return {"ok": False, "error": f"找不到传送点: {name}"}
            return self.bot_bridge.send_action({"action": "goto_waypoint", **wp})
        return {"ok": False, "error": f"未知 waypoints 操作: {op}"}

    def _panel_update_config(self, body: dict[str, Any]) -> dict[str, Any]:
        reconfig_brain = False
        push_bot = False
        for k, v in body.items():
            if k == "fallback_providers" and isinstance(v, dict):
                for pk, pv in v.items():
                    if pk in self.cfg.fallback_providers and isinstance(pv, dict):
                        cur = self.cfg.fallback_providers[pk]
                        for fk in ("enabled", "base_url", "model"):
                            if fk in pv:
                                cur[fk] = pv[fk]
                        if pv.get("clear_api_key"):
                            cur["api_key"] = ""
                        elif isinstance(pv.get("api_key"), str) and pv["api_key"].strip():
                            cur["api_key"] = pv["api_key"].strip()
                continue
            if not hasattr(self.cfg, k):
                continue
            if k == "model":
                nv = MODEL_ALIASES.get(str(v).lower().strip(), str(v))
                if nv in MODEL_LABELS and nv != self.cfg.model:
                    self.cfg.model = nv
                    reconfig_brain = True
            elif k == "effort":
                ev = str(v).lower().strip()
                if ev in ("low", "medium", "high", "xhigh"):
                    allowed = SUPPORTED_EFFORTS.get(self.cfg.model, ("low", "medium", "high"))
                    if ev not in allowed:
                        ev = "high" if ev == "xhigh" and "high" in allowed else "medium"
                    if ev != self.cfg.effort:
                        self.cfg.effort = ev
                        reconfig_brain = True
            elif k == "persona":
                pv = str(v).lower().strip()
                if pv in PERSONA_LABELS:
                    self.cfg.persona = pv
            elif k == "voice_sfx_mode":
                sv = str(v).lower().strip()
                if sv in VOICE_SFX_MODES:
                    self.cfg.voice_sfx_mode = sv
            elif k == "companion_mode":
                cm = str(v).lower().strip()
                if cm in COMPANION_MODES:
                    self.cfg.companion_mode = cm
                    push_bot = True
            elif k == "survival_reflexes":
                self.cfg.survival_reflexes = bool(v)
                push_bot = True
            elif k == "autonomous_life":
                self.cfg.autonomous_life = bool(v)
                push_bot = True
            elif k == "proactive_interval_sec":
                self.cfg.proactive_interval_sec = max(15, min(300, int(v)))
            elif k == "vision_mode":
                vm = VISION_MODE_ALIASES.get(str(v).lower().strip(), "smart")
                self.cfg.vision_mode = vm
            elif k == "quota_saver_mode":
                qs = str(v).lower().strip()
                if qs in QUOTA_SAVER_MODES:
                    self.cfg.quota_saver_mode = qs
                    self._idle_vision_streak = 0
            elif k == "active_preset":
                ap = str(v).lower().strip()
                if ap in SCENE_PRESETS:
                    self.cfg.active_preset = ap
            elif k == "auto_compact_turns":
                turns = max(12, min(80, int(v)))
                self.cfg.auto_compact_turns = turns
                self.brain.max_turns_before_recycle = turns
            elif k == "clear_bilibili_cookie" and bool(v):
                self.cfg.bilibili_cookie = ""
            elif k == "bilibili_cookie" and isinstance(v, str):
                cleaned_ck = v.replace("\r", "").replace("\n", "").strip()
                if cleaned_ck:
                    self.cfg.bilibili_cookie = cleaned_ck
            elif k == "hud_enabled":
                self.cfg.hud_enabled = bool(v)
                self.hud.set_visible(self.cfg.hud_enabled)
            elif k == "bot_username":
                clean_user = str(v).strip() or "Xiaoyi"
                self.cfg.bot_username = clean_user
                self.log_watcher.set_ignore_senders({clean_user})
                push_bot = True
            elif k in ("bot_port", "bot_api_port", "bot_bridge_port", "panel_port"):
                setattr(self.cfg, k, clamp_port(v, getattr(self.cfg, k)))
            elif k == "bot_bridge_mode":
                br = str(v).lower().strip()
                if br in ("viaproxy", "direct"):
                    self.cfg.bot_bridge_mode = br
            elif k in ("bot_guard_enabled", "bot_auto_torch", "bot_auto_sleep", "bot_auto_eat", "bot_chat_reply", "bot_enabled", "cpm_emotes_enabled"):
                setattr(self.cfg, k, bool(v))
                push_bot = True
            elif k == "skin_variant":
                if str(v) in SKIN_VARIANTS:
                    self.cfg.skin_variant = str(v)
                    push_bot = True
            elif k == "bot_host":
                self.cfg.bot_host = str(v).strip() or "127.0.0.1"
            elif k == "bot_owner":
                self.cfg.bot_owner = str(v).strip()
                push_bot = True
            elif k == "bot_target_version":
                self.cfg.bot_target_version = str(v).strip() or "26.2"
            elif k == "build_mode":
                self.cfg.build_mode = "survival" if str(v).lower() == "survival" else "precise"
            elif k == "build_consume_materials":
                self.cfg.build_consume_materials = bool(v)
            elif k == "build_step_delay_ms":
                self.cfg.build_step_delay_ms = max(40, min(600, int(v)))
            elif k == "agent_loop_enabled":
                self.cfg.agent_loop_enabled = bool(v)
            elif k == "agent_loop_max_steps":
                self.cfg.agent_loop_max_steps = max(1, min(5, int(v)))
            elif k == "voice_trigger_mode":
                vt = str(v).lower().strip()
                if vt in VOICE_TRIGGER_MODES:
                    self.cfg.voice_trigger_mode = vt
                    self.stt.configure_trigger(self.cfg.voice_trigger_mode, self.cfg.wake_words, self.cfg.ptt_key)
            elif k == "wake_words":
                self.cfg.wake_words = str(v).strip()[:160]
                self.stt.configure_trigger(self.cfg.voice_trigger_mode, self.cfg.wake_words, self.cfg.ptt_key)
            elif k == "ptt_key":
                pk = str(v).lower().strip()
                if pk in PTT_KEYS:
                    self.cfg.ptt_key = pk
                    self.stt.configure_trigger(self.cfg.voice_trigger_mode, self.cfg.wake_words, self.cfg.ptt_key)
            elif k == "auto_corpse_run":
                self.cfg.auto_corpse_run = bool(v)
                push_bot = True
            elif k == "panel_theme":
                pt = str(v).lower().strip()
                if pt in PANEL_THEMES:
                    self.cfg.panel_theme = pt
            elif k in ("proactive_enabled", "local_event_chatter", "only_capture_when_mc_foreground", "start_muted", "open_panel_on_start", "use_json_schema", "fallback_enabled"):
                setattr(self.cfg, k, bool(v))
            elif k in ("voice", "tts_rate", "chat_prefix", "mc_log_path"):
                setattr(self.cfg, k, str(v))
            elif k == "fallback_order" and isinstance(v, list):
                self.cfg.fallback_order = [str(x) for x in v if isinstance(x, str)]

        save_config(self.cfg)
        if reconfig_brain:
            self.brain.reconfigure(model=self.cfg.model, effort=self.cfg.effort)
        if push_bot:
            self.bot_bridge.push_config(self.cfg)
        self._refresh_status()
        return {"ok": True, "config": config_to_public_dict(self.cfg)}

    def _panel_apply_preset(self, body: dict[str, Any]) -> dict[str, Any]:
        preset_id = str(body.get("preset") or body.get("id") or "").lower().strip()
        preset = SCENE_PRESETS.get(preset_id)
        if not preset:
            return {"ok": False, "error": f"未知场景预设: {preset_id}"}
        vals = dict(preset.get("values") or {})
        vals["active_preset"] = preset_id
        out = self._panel_update_config(vals)
        label = str(preset.get("label") or preset_id)
        self._notify(f"✨ 已切换场景预设：{label}", chime="change", color="#34D399")
        return {
            **out,
            "preset": preset_id,
            "label": label,
            "message": f"已切换到「{label}」",
        }

    def _panel_command(self, body: dict[str, Any]) -> dict[str, Any]:
        action = str(body.get("action") or "")
        if action == "toggle_mic":
            self.toggle_mic()
            return {"ok": True, "message": "已切换收音状态"}
        if action == "toggle_proactive":
            self.toggle_proactive()
            return {"ok": True, "message": "已切换主动搭话"}
        if action == "look_now":
            self.look_now()
            return {"ok": True, "message": "正在看一眼屏幕…"}
        if action == "reset_session":
            self._reset_session()
            return {"ok": True, "message": "对话记忆已清空"}
        if action == "compact_context":
            res = self.brain.compact_conversation(use_model=True)
            self._notify(f"🗜 上下文已压缩并无缝续接（第 {res['compaction_count']} 次）", chime="change", color="#38BDF8")
            return {**res, "context_stats": self.brain.get_context_stats(), "message": "上下文已压缩并无缝续接"}
        if action == "show_guide":
            self.show_guide(duration_ms=9500)
            return {"ok": True, "message": "已重放快捷键引导"}
        if action == "test_voice":
            threading.Thread(
                target=self.tts.speak_blocking,
                args=("你好呀！我是晓伊，现在正在陪你玩 Minecraft 二十六点二！",),
                kwargs={
                    "voice": self.cfg.voice,
                    "rate": self.cfg.tts_rate,
                    "mode": self.cfg.voice_sfx_mode,
                    "persona": self.cfg.persona,
                    "mood": self._current_mood(),
                },
                daemon=True,
            ).start()
            return {"ok": True, "message": "正在播放音色试听…"}
        if action == "send_chat":
            txt = str(body.get("text") or "").strip()
            if not txt:
                return {"ok": False, "error": "消息不能为空"}
            self._enqueue_user_text("panel", txt)
            return {"ok": True, "message": "已发送给晓伊"}
        return {"ok": False, "error": f"未知命令: {action}"}

    def _panel_bot_connect(self, _body: dict[str, Any]) -> dict[str, Any]:
        threading.Thread(target=self._connect_bot_async, daemon=True).start()
        return {"ok": True, "message": f"正在通过 {self.cfg.bot_bridge_mode} 连接 {self.cfg.bot_host}:{self.cfg.bot_port}…"}

    def _panel_bot_disconnect(self, _body: dict[str, Any]) -> dict[str, Any]:
        self.bot_bridge.disconnect()
        self._refresh_status()
        return {"ok": True, "message": "已断开实体伙伴"}

    def _panel_bot_action(self, body: dict[str, Any]) -> dict[str, Any]:
        action = str(body.get("action") or "").strip().lower()
        payload = dict(body)

        if action == "set_mode":
            mode = str(body.get("target") or body.get("mode") or "follow").lower().strip()
            if mode in COMPANION_MODES:
                self.cfg.companion_mode = mode
                save_config(self.cfg)
            payload = {"action": "set_mode", "target": mode}
            return self.bot_bridge.send_action(payload)

        if action == "recursive_craft":
            target = str(body.get("target") or "").strip()
            qty = max(1, min(32, int(body.get("count") or 1)))
            if not payload.get("steps"):
                st = self.bot_bridge.get_state(max_age_sec=0.8)
                plan = plan_craft(target, qty, bot_inv=st.get("inventory"), chest_totals=self.memory.total_item_counts())
                if not plan["ok"]:
                    miss = ", ".join(f"{m['zh']}×{m['need']}" for m in plan["missing"][:4])
                    return {"ok": False, "error": f"缺少材料，暂时无法递归合成 {item_zh(target)}：{miss}", "missing": plan["missing"]}
                payload["steps"] = plan["steps"]
            return self.bot_bridge.send_action(payload)

        if action == "plan":
            target = str(body.get("target") or "").strip()
            if target and not body.get("steps"):
                try:
                    snap = self.plan_runner.load_macro(target)
                except KeyError as e:
                    return {"ok": False, "error": str(e)}
                payload = {"action": "plan", "name": snap["name"], "steps": snap["steps"]}
            elif isinstance(body.get("steps"), list):
                safe_steps = validate_custom_plan_steps(body["steps"])
                if not safe_steps:
                    return {"ok": False, "error": "计划步骤无效或不在安全动作白名单内"}
                snap = self.plan_runner.load_steps(str(body.get("name") or "多步计划"), safe_steps)
                payload = {"action": "plan", "name": snap["name"], "steps": snap["steps"]}
            return self.bot_bridge.send_action(payload)

        if action == "go_home":
            home = self.memory.get_waypoint("home")
            if home:
                payload = {"action": "goto_waypoint", **home}
            return self.bot_bridge.send_action(payload)

        if action == "goto_waypoint" and body.get("name") and body.get("x") is None:
            wp = self.memory.get_waypoint(str(body["name"]))
            if wp:
                payload = {"action": "goto_waypoint", **wp}
            return self.bot_bridge.send_action(payload)

        out = self.bot_bridge.send_action(payload)
        if action == "set_home" and out.get("ok") and isinstance(out.get("waypoint"), dict):
            wp = out["waypoint"]
            self.memory.set_waypoint("home", wp["x"], wp["y"], wp["z"], wp.get("dimension", "minecraft:overworld"), tag="基地")
        if action == "guard" and isinstance(out.get("guardEnabled"), bool):
            self.cfg.bot_guard_enabled = out["guardEnabled"]
            save_config(self.cfg)
        return out

    def _panel_skin_switch(self, body: dict[str, Any]) -> dict[str, Any]:
        variant = str(body.get("variant") or "mint_3d").strip()
        if not self.skin_manager.is_valid_variant(variant) and variant not in SKIN_VARIANTS:
            return {"ok": False, "error": "不支持的皮肤方案"}
        self.cfg.skin_variant = variant
        save_config(self.cfg)
        if self.bot_bridge.is_connected():
            self.bot_bridge.send_action({"action": "set_skin", "target": variant})
        label = SKIN_VARIANTS.get(variant) or variant.replace("custom:", "")
        return {"ok": True, "variant": variant, "message": f"已切换到「{label}」"}

    def _panel_skin_upload(self, body: dict[str, Any]) -> dict[str, Any]:
        name = str(body.get("name") or "my_skin").strip()
        data_b64 = str(body.get("data_b64") or "")
        model = str(body.get("model") or "slim")
        info = self.skin_manager.save_uploaded_skin(name, data_b64, model=model)
        return {"ok": True, "skin": info, "skins": self.skin_manager.list_skins(), "message": f"已导入皮肤「{info['label']}」"}

    def _panel_skin_fetch(self, body: dict[str, Any]) -> dict[str, Any]:
        username = str(body.get("username") or "").strip()
        info = self.skin_manager.fetch_mojang_skin(username)
        return {"ok": True, "skin": info, "skins": self.skin_manager.list_skins(), "message": f"已拉取正版皮肤「{username}」"}

    def _panel_skin_delete(self, body: dict[str, Any]) -> dict[str, Any]:
        sid = str(body.get("id") or "").strip()
        ok = self.skin_manager.delete_custom_skin(sid)
        if not ok:
            return {"ok": False, "error": "内置皮肤不可删除，或文件不存在"}
        if self.cfg.skin_variant == sid:
            self.cfg.skin_variant = "mint_3d"
            save_config(self.cfg)
        return {"ok": True, "skins": self.skin_manager.list_skins(), "message": "已删除自定义皮肤"}

    def _panel_setup_cpm(self, _body: dict[str, Any]) -> dict[str, Any]:
        res = subprocess.run(
            [sys.executable, str(ROOT_DIR / "scripts" / "setup_cpm.py")],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        if res.returncode == 0:
            return {"ok": True, "message": "CPM 26.2 模组已就绪（重启 MC 后生效）"}
        return {"ok": False, "error": (res.stderr or res.stdout or "安装失败")[:180]}

    def _panel_setup_viaproxy(self, _body: dict[str, Any]) -> dict[str, Any]:
        res = subprocess.run(
            [sys.executable, str(ROOT_DIR / "scripts" / "setup_viaproxy.py")],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        if res.returncode == 0:
            return {"ok": True, "message": "ViaProxy 3.5.1 已就绪！"}
        return {"ok": False, "error": (res.stderr or res.stdout or "下载失败")[:180]}

    def _panel_fallback_test(self, body: dict[str, Any]) -> dict[str, Any]:
        key = str(body.get("provider") or "")
        saved = self.cfg.fallback_providers.get(key, {})
        cfg_obj = {
            "base_url": str(body.get("base_url") or saved.get("base_url") or ""),
            "model": str(body.get("model") or saved.get("model") or ""),
            "api_key": str(body.get("api_key") or saved.get("api_key") or ""),
        }
        return FallbackBrain.speed_test(cfg_obj)

    # ---------- v3.0 / v4.0 Blueprint & Schematic Builder handlers ----------

    def _get_blueprint_rotated(self, source: str, bp_id: str, rotation: int = 0) -> dict[str, Any]:
        rot = (int(rotation or 0) // 90 * 90) % 360
        cache_key = (source, bp_id, rot)
        with self._bp_lock:
            if cache_key in self._bp_cache:
                return self._bp_cache[cache_key]
        if source == "preset":
            bp = get_preset(bp_id)
        else:
            bp = load_schematic_by_id(bp_id, resolve_mc_instance_from_config(self.cfg))
        bp_rot = rotate_blueprint(bp, rot)
        with self._bp_lock:
            if len(self._bp_cache) > 12:
                self._bp_cache.clear()
            self._bp_cache[cache_key] = bp_rot
        return bp_rot

    def _resolve_build_origin(self, body: dict[str, Any]) -> dict[str, int]:
        anchor = str(body.get("anchor") or "bot")
        st = self.bot_bridge.get_state(max_age_sec=0.5)
        if anchor == "manual" and isinstance(body.get("origin"), dict):
            o = body["origin"]
            return {"x": int(o.get("x", 0)), "y": int(o.get("y", 64)), "z": int(o.get("z", 0))}
        if anchor == "player" and isinstance(st.get("ownerPos"), dict):
            op = st["ownerPos"]
            return {"x": int(round(op["x"])) + 2, "y": int(round(op["y"])), "z": int(round(op["z"])) + 2}
        if isinstance(st.get("pos"), dict):
            bp = st["pos"]
            return {"x": int(round(bp["x"])) + 2, "y": int(round(bp["y"])), "z": int(round(bp["z"])) + 2}
        return {"x": 0, "y": 64, "z": 0}

    def _panel_list_schematics(self) -> dict[str, Any]:
        inst = resolve_mc_instance_from_config(self.cfg)
        return {
            "files": scan_schematic_files(inst),
            "presets": list_presets(),
            "checkpoint": BotBridge.get_checkpoint_summary(),
        }

    def _panel_schematic_inspect(self, body: dict[str, Any]) -> dict[str, Any]:
        source = str(body.get("source") or "preset")
        bp_id = str(body.get("id") or "")
        rot = int(body.get("rotation") or 0)
        y = int(body.get("y") or 0)
        bp = self._get_blueprint_rotated(source, bp_id, rot)
        return {"ok": True, "blueprint": summarize_blueprint(bp, include_layer_y=y)}

    def _panel_schematic_layer(self, body: dict[str, Any]) -> dict[str, Any]:
        source = str(body.get("source") or "preset")
        bp_id = str(body.get("id") or "")
        rot = int(body.get("rotation") or 0)
        y = int(body.get("y") or 0)
        bp = self._get_blueprint_rotated(source, bp_id, rot)
        return {"ok": True, "layer": get_layer_slice(bp, y)}

    def _panel_schematic_material_diff(self, body: dict[str, Any]) -> dict[str, Any]:
        source = str(body.get("source") or "preset")
        bp_id = str(body.get("id") or "")
        rot = int(body.get("rotation") or 0)
        bp = self._get_blueprint_rotated(source, bp_id, rot)
        bot_st = self.bot_bridge.get_state(max_age_sec=0.8)
        items = compute_material_diff(bp.get("materials") or [], bot_st.get("inventory"), self.memory.total_item_counts())
        return {"ok": True, "items": items}

    def _panel_schematic_upload(self, body: dict[str, Any]) -> dict[str, Any]:
        raw_name = Path(str(body.get("filename") or "upload.litematic")).name
        # Strip leading dots & NTFS-reserved characters
        fname = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", raw_name).lstrip(". ").strip() or "upload.litematic"
        low = fname.lower()
        if not (low.endswith(".litematic") or low.endswith(".schem")):
            return {"ok": False, "error": "仅支持 .litematic 或 .schem 投影文件"}
        raw_b64 = str(body.get("content_b64") or "")
        if not raw_b64:
            return {"ok": False, "error": "上传内容为空"}
        try:
            data = base64.b64decode(raw_b64, validate=True)
        except Exception:
            return {"ok": False, "error": "Base64 文件编码非法"}
        RUNTIME_SCHEMATICS_DIR.mkdir(parents=True, exist_ok=True)
        dest = (RUNTIME_SCHEMATICS_DIR / fname).resolve()
        if dest.parent != RUNTIME_SCHEMATICS_DIR.resolve():
            return {"ok": False, "error": "非法文件名路径"}
        dest.write_bytes(data)
        with self._bp_lock:
            self._bp_cache.clear()
        bp_id = f"uploaded:{fname}"
        bp = self._get_blueprint_rotated("file", bp_id, 0)
        return {"ok": True, "message": f"已导入「{bp['name']}」（{bp['total_blocks']} 块）", "blueprint": summarize_blueprint(bp, include_layer_y=0)}

    def _panel_schematic_generate(self, body: dict[str, Any]) -> dict[str, Any]:
        desc = str(body.get("description") or "").strip()
        if not desc:
            return {"ok": False, "error": "请先输入你想建造的建筑描述"}

        def _ask_architect(prompt: str) -> str:
            # Use isolated one-shot AGY session so live companion history isn't polluted!
            try:
                return self.brain.ask_isolated(prompt, timeout_sec=65.0)
            except Exception as e:
                self.logger.warning(f"Isolated AGY architect failed ({e}), trying fallback...")
            if self.cfg.fallback_enabled:
                fb_reply, _c, _ba, _em, _m = FallbackBrain.ask(
                    prompt_text=prompt,
                    system_prompt="你是 Minecraft 建筑蓝图编译器，只输出合法 JSON。",
                    providers_cfg=self.cfg.fallback_providers,
                    order=self.cfg.fallback_order,
                )
                if fb_reply:
                    return fb_reply
            raise RuntimeError("AGY 未返回有效蓝图 JSON，请稍后再试或开启备用 API")

        bp = generate_and_save_blueprint(desc, _ask_architect)
        with self._bp_lock:
            self._bp_cache[(bp["source"], bp["id"], 0)] = bp
        return {"ok": True, "message": f"已生成「{bp['name']}」（{bp['total_blocks']} 块）", "blueprint": summarize_blueprint(bp, include_layer_y=0)}

    def _panel_schematic_bilibili(self, body: dict[str, Any]) -> dict[str, Any]:
        url = str(body.get("url") or "").strip()
        if not url:
            return {"ok": False, "error": "请输入 B 站视频链接或 BV 号"}
        allow_draft = body.get("allow_ai_draft", True) is not False

        def _ask_bili_architect(prompt: str) -> str:
            return self.brain.ask_isolated(prompt, timeout_sec=65.0)

        res = resolve_bilibili_blueprint(
            url,
            ask_architect_fn=_ask_bili_architect,
            allow_ai_draft=allow_draft,
            cookie=self.cfg.bilibili_cookie,
        )
        if res.get("ok") and res.get("blueprint"):
            bp_sum = res["blueprint"]
            with self._bp_lock:
                self._bp_cache.clear()
        return res

    def _panel_build_start(self, body: dict[str, Any]) -> dict[str, Any]:
        source = str(body.get("source") or "preset")
        bp_id = str(body.get("id") or "")
        rot = int(body.get("rotation") or 0)
        mode = "survival" if body.get("mode") == "survival" else "precise"
        consume = bool(body.get("consumeMaterials", self.cfg.build_consume_materials))
        delay_ms = max(40, min(600, int(body.get("delayMs") or self.cfg.build_step_delay_ms)))
        self.cfg.build_mode = mode
        self.cfg.build_consume_materials = consume
        self.cfg.build_step_delay_ms = delay_ms
        save_config(self.cfg)

        bp = self._get_blueprint_rotated(source, bp_id, rot)
        origin = self._resolve_build_origin(body)
        payload = {
            "jobId": f"build_{int(time.time())}",
            "name": bp["name"],
            "mode": mode,
            "consumeMaterials": consume,
            "delayMs": delay_ms,
            "origin": origin,
            "rotation": rot,
            "totalLayers": int(bp["size"]["y"]),
            "blocks": bp["blocks"],
            "startIndex": 0,
        }
        return self.bot_bridge.start_build(payload)

    def _nl_build_preset(self, preset_id: str) -> None:
        try:
            self._panel_build_start({"source": "preset", "id": preset_id, "anchor": "player"})
        except Exception as e:
            self._notify(f"⚠ 启动预设建造失败：{str(e)[:40]}", chime="error", color="#F59E0B")

    def _nl_build_schematic(self, keyword: str) -> None:
        try:
            if not keyword.strip():
                raise ValueError("投影关键词不能为空")
            self._panel_build_start({"source": "file", "id": keyword, "anchor": "player"})
        except Exception as e:
            self._notify(f"⚠ 找不到投影「{keyword}」：{str(e)[:40]}", chime="error", color="#F59E0B")

    def _nl_build_custom(self, description: str) -> None:
        try:
            self._notify("📐 正在为你设计蓝图…", chime="ping", color="#A78BFA")
            out = self._panel_schematic_generate({"description": description})
            bp = out.get("blueprint") or {}
            if bp.get("id"):
                res = self._panel_build_start({"source": bp["source"], "id": bp["id"], "anchor": "player"})
                if res.get("ok"):
                    self._notify(f"🏗 蓝图就绪，开始建造「{bp['name']}」！", chime="change", color="#34D399")
        except Exception as e:
            self._notify(f"⚠ 蓝图生成失败：{str(e)[:40]}", chime="error", color="#F59E0B")

    # ---------- Lifecycle ----------

    def start(self) -> None:
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        SCHEMA_PATH.write_text(json.dumps(RESPONSE_SCHEMA, ensure_ascii=False, indent=2), encoding="utf-8")

        def _on_hud_ready() -> None:
            self.hud.set_visible(self.cfg.hud_enabled)
            actual_port = self.panel.start()
            if actual_port != self.cfg.panel_port:
                self.cfg.panel_port = actual_port
                save_config(self.cfg)
            self._refresh_status()
            regs = self.hotkeys.start()
            self.logger.info(f"Hotkeys registered: {regs}")
            self.tray.start_background("listening" if self.listening else "muted")
            self.stt.configure_trigger(self.cfg.voice_trigger_mode, self.cfg.wake_words, self.cfg.ptt_key)
            self.stt.set_listening(self.listening)
            self.stt.start()
            threading.Thread(target=self._worker_loop, name="mc-worker", daemon=True).start()
            threading.Thread(target=self._action_worker_loop, name="mc-action-worker", daemon=True).start()
            threading.Thread(target=self._telemetry_loop, name="mc-telemetry", daemon=True).start()
            threading.Thread(target=self._watcher_loop, name="mc-watcher", daemon=True).start()

            failed_keys = [k for k, ok in regs.items() if not ok]
            if failed_keys:
                self._notify(f"⚠ 部分热键被占用: {failed_keys}", chime="error", color="#F59E0B")
            else:
                if self.cfg.voice_sfx_mode != "silent":
                    self.tts.play_chime("ping")
                self._refresh_status()
            self.show_guide(duration_ms=9500)
            if self.cfg.open_panel_on_start:
                threading.Timer(0.6, self.open_panel).start()

        self.hud.run_loop(on_ready=_on_hud_ready)

    def shutdown(self) -> None:
        with self._shutdown_lock:
            if self._did_shutdown:
                return
            self._did_shutdown = True
        self.logger.info("Shutting down MC AGY Companion v7.0...")
        self._stop_event.set()
        self.bot_bridge.disconnect()
        self.panel.stop()
        self.tts.stop()
        self.stt.stop()
        self.hotkeys.stop()
        self.brain.stop()
        self.tray.stop()
        self.hud.schedule_quit()


def run_self_test() -> int:
    import tempfile
    import urllib.request

    _setup_logging()
    cfg = load_config()
    print(f"SELF-TEST config: model={cfg.model}, effort={cfg.effort}, vision_mode={cfg.vision_mode}, companion_mode={cfg.companion_mode}, voice_sfx_mode={cfg.voice_sfx_mode}, panel_port={cfg.panel_port}")
    print(f"SELF-TEST agy_exe: {resolve_agy_executable()}")

    hud = CompanionHUD()
    hud.init_window()
    hud.set_status("已静音  ·  智能省流  ·  Helium Med", border_color="#34D399", dot_color="#34D399", pulse=True)
    hud.show_toast("自检 Toast 正常 · v5.0 控制台就绪", duration_ms=1000, border_color="#38BDF8")
    hud.pump_once()
    hud.destroy()
    print("SELF-TEST HUD: OK")

    hk = HotkeyManager({k: (lambda: None) for k in ("toggle_mic", "toggle_proactive", "look_now", "open_panel")})
    regs = hk.start()
    hk.stop()
    print(f"SELF-TEST hotkeys: {regs}")

    tray_keys = (
        "open_panel", "toggle_bot", "toggle_mic", "toggle_proactive", "look_now", "show_guide",
        "set_freq_high", "set_freq_med", "set_freq_low", "set_freq_off",
        "set_model_helium_med", "set_model_helium_high", "set_model_hydrogen_med", "set_model_neon_med",
        "open_config", "open_log", "reset_session", "quit",
    )
    tray = CompanionTray({k: (lambda: None) for k in tray_keys})
    assert tray.create("muted") is not None
    print("SELF-TEST tray: OK")

    assert SENSE_VOICE_DIR.joinpath("model.int8.onnx").exists(), "Missing SenseVoice model!"
    assert VAD_PATH.exists(), "Missing Silero VAD model!"
    print("SELF-TEST models: OK")

    assert match_fast_bot_command("跟我来")[0]["action"] == "follow"
    assert match_fast_bot_command("停下！")[0]["action"] == "stop"
    assert match_fast_bot_command("设家")[0]["action"] == "set_home"
    assert match_fast_bot_command("回家")[0]["action"] == "go_home"
    assert match_fast_bot_command("今天挖到钻石啦好开心") is None
    print("SELF-TEST fast_cmd_router: OK")

    with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8") as tf:
        temp_log = Path(tf.name)
    try:
        lw = LogWatcher(temp_log)
        with open(temp_log, "a", encoding="utf-8") as f:
            f.write("[19:30:00] [Server thread/INFO]: Started serving on 54321\n")
            f.write("[19:30:01] [Render thread/INFO]: [System] [CHAT] 本地游戏已在端口 54321 上开启\n")
        evs = lw.poll()
        assert lw.last_lan_port == 54321, f"Expected 54321, got {lw.last_lan_port}"
        assert any(e.kind == "lan_opened" for e in evs)
        print("SELF-TEST log_lan_detect: OK")
    finally:
        temp_log.unlink(missing_ok=True)

    r, c, ba, em = parse_full_envelope('{"reply":"走起","control":{"vision_mode":"smart"},"bot_action":{"action":"follow"},"emote":"happy"}')
    assert r == "走起" and c.get("vision_mode") == "smart" and ba.get("action") == "follow" and em == "happy"
    print("SELF-TEST fallback_parser: OK")

    ps = PanelServer({"get_state": lambda: {"ok": True, "config": config_to_public_dict(cfg)}}, port=0)
    pport = ps.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{pport}/api/state", timeout=3.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data.get("ok") is True
        with urllib.request.urlopen(f"http://127.0.0.1:{pport}/", timeout=3.0) as resp:
            html = resp.read().decode("utf-8")
            assert ("MC 26.2" in html or "Atelier" in html or "晓伊" in html)
        print(f"SELF-TEST panel_http (port {pport}): OK")
    finally:
        ps.stop()

    cpm_ok, cpm_file = detect_cpm_mod(cfg)
    print(f"SELF-TEST CPM_26.2: installed={cpm_ok} file={cpm_file}")
    print(f"SELF-TEST bot_env: {BotBridge.env_status()}")
    return 0


def main() -> None:
    if "--self-test" in sys.argv:
        sys.exit(run_self_test())

    logger = _setup_logging()
    mutex = _acquire_single_instance_mutex()
    if mutex is None:
        cfg = load_config()
        launch_panel_window(cfg.panel_port, logger=lambda m: logger.info(m))
        logger.info("Another instance is already running; opened control panel.")
        sys.exit(0)

    app = CompanionApp(logger)
    try:
        app.start()
    finally:
        app.shutdown()


if __name__ == "__main__":
    main()
