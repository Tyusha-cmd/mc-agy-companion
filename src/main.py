"""Main coordinator for MC 26.2 AGY Companion v2.0 (Control Panel + Smart Vision + In-Game Bot + CPM 3D)."""

from __future__ import annotations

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
from audio_stt import VoiceListener
from audio_tts import TTSPlayer
from blueprint_presets import get_preset, list_presets
from bot_bridge import BotBridge, match_fast_bot_command
from capture import ScreenCapturer
from config import (
    CompanionConfig,
    CONFIG_PATH,
    EFFORT_LABELS,
    MODEL_ALIASES,
    MODEL_LABELS,
    PERSONA_LABELS,
    SKIN_VARIANTS,
    VISION_MODE_ALIASES,
    VOICE_ALIASES,
    VOICE_LABELS,
    config_to_public_dict,
    load_config,
    resolve_mc_instance_from_config,
    save_config,
)
from fallback_brain import FallbackBrain, parse_full_envelope
from hotkeys import HotkeyManager
from hud import CompanionHUD
from log_watcher import LogWatcher
from nl_architect import compile_ops_spec, generate_and_save_blueprint
from panel_server import PanelServer, launch_panel_window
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
        "emote": {"type": "string"},
    },
    "required": ["reply", "control"],
    "additionalProperties": False,
}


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
    """Read-only compact JSON summary from tools/mc_save_info.py."""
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
    source: str  # "voice" | "chat" | "panel" | "proactive" | "look_now" | "death" | "advancement"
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
        self._turn_q: queue.Queue[TurnRequest] = queue.Queue()
        self._last_interaction = time.monotonic()
        self._last_proactive = time.monotonic()
        self._last_local_chatter = 0.0
        self._last_usage: dict[str, Any] = {}
        self._chat_history: deque[dict[str, Any]] = deque(maxlen=80)
        self._save_summary_cache: dict[str, Any] = {}
        self._save_summary_at: float = 0.0
        self._system_prompt = AGENTS_MD_PATH.read_text(encoding="utf-8", errors="replace") if AGENTS_MD_PATH.exists() else ""

        self._bp_cache: dict[tuple[str, str, int], dict[str, Any]] = {}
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
                "update_config": self._panel_update_config,
                "command": self._panel_command,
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
                "schematic_upload": self._panel_schematic_upload,
                "schematic_generate": self._panel_schematic_generate,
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
        self._chat_history.append({
            "role": role,
            "text": text,
            "speaker": speaker or ("你" if role == "user" else "晓伊"),
            "meta": meta,
            "time": datetime.now().strftime("%H:%M:%S"),
        })

    def _should_capture_screen(self, req: TurnRequest) -> bool:
        """Smart Vision Mode: auto-skip screenshots when bot is connected unless explicitly asked."""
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
            self._refresh_status()
        return ok, msg

    def show_guide(self, duration_ms: int = 9500) -> None:
        if not self.cfg.hud_enabled:
            return
        freq_str = f"{self.cfg.proactive_interval_sec}s" if self.cfg.proactive_enabled else "已关"
        rows = [
            ("Alt+P", "打开独立毛玻璃控制台（3D 皮肤 · 背包 · 联机桥接 · 备用API）", "#A78BFA"),
            ("Alt+V", "开启 / 暂停持续语音聊天（按一次一直聊，再按静音）", "#34D399"),
            ("Alt+X", f"开启 / 关闭主动看屏（当前 {freq_str} · 联机实体后自动省流停看屏）", "#FBBF24"),
            ("Alt+C", "立刻看一眼屏幕 / 打断当前 AI 语音播报", "#38BDF8"),
        ]
        badge = "默认静音" if not self.listening else "正在收音"
        hint = f"{max(1, round(duration_ms / 1000))}秒后自动隐藏" if duration_ms > 0 else ""
        self.hud.show_guide(
            title="晓伊 · MC 26.2 陪玩 v2.0 已就绪",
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
        if effort_key and effort_key.lower().strip() in ("low", "medium", "high", "xhigh"):
            new_effort = effort_key.lower().strip()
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
        self._chat_history.clear()
        self._notify("🔄 已重置对话记忆（新会话）", chime="change", color="#F59E0B")

    def _on_barge_in(self) -> None:
        if self.tts.is_speaking:
            self.logger.info("Barge-in detected: stopping TTS")
            self.tts.stop()
            self.hud.hide_subtitle()

    def _on_voice_utterance(self, text: str, emotion: str) -> None:
        self.logger.info(f"STT [{emotion}]: {text}")
        self._enqueue_user_text("voice", text, emotion=emotion)

    def _enqueue_user_text(self, source: str, text: str, emotion: str = "") -> None:
        self._last_interaction = time.monotonic()
        self._record_chat("user", text, speaker="你", meta=source)
        # 0ms fast bot command routing (saves latency & AGY quota!)
        if self.bot_bridge.is_connected():
            fast = match_fast_bot_command(text)
            if fast is not None:
                action_payload, ack = fast
                out = self.bot_bridge.send_action(action_payload)
                reply = ack if out.get("ok") else (out.get("error") or ack)
                self._speak_and_display(reply, engine="0ms本地指令", send_to_mc=False)
                return
        self._turn_q.put(TurnRequest(source=source, text=text, emotion=emotion, force_capture=False))

    # ---------- Output & NL Control ----------

    def _speak_and_display(self, reply: str, engine: str = "", send_to_mc: bool = True) -> None:
        if not reply:
            return
        self._last_interaction = time.monotonic()
        self._record_chat("assistant", reply, speaker="晓伊", meta=engine)
        if send_to_mc and self.cfg.bot_chat_reply and self.bot_bridge.is_connected():
            self.bot_bridge.send_action({"action": "chat", "message": reply})
        self._refresh_status("speaking")
        badge = self._speaker_badge()
        if self.cfg.hud_enabled:
            self.hud.show_subtitle(reply, speaker=badge, accent="#38BDF8", hint="Alt+C 打断", duration_ms=0)
        self.tts.speak_blocking(
            reply,
            voice=self.cfg.voice,
            rate=self.cfg.tts_rate,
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
            f"[STATE: model={self._model_short()}({self.cfg.effort}), vision={self.cfg.vision_mode}, proactive={'on' if self.cfg.proactive_enabled else 'off'}({self.cfg.proactive_interval_sec}s), voice={VOICE_LABELS.get(self.cfg.voice, self.cfg.voice)}]",
        ]
        if bot_ctx:
            parts.append(bot_ctx)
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
                    img_path, diff, is_mc = self.capturer.capture(
                        only_mc_foreground=self.cfg.only_capture_when_mc_foreground,
                        force=req.force_capture,
                    )
                    if req.source == "proactive" and (img_path is None or (not is_mc and self.cfg.only_capture_when_mc_foreground)):
                        continue
                    if req.source == "proactive" and diff < self.cfg.proactive_diff_threshold:
                        continue
                elif req.source == "proactive" and not self.bot_bridge.is_connected():
                    continue

                bot_ctx = self.bot_bridge.format_state_for_prompt()
                prompt = self._build_prompt(req, img_path, self.log_watcher.recent_lines(), bot_ctx)
                self.logger.info(f"TURN START [{req.source}] img={'yes' if img_path else 'no'} bot={'yes' if bot_ctx else 'no'} diff={diff:.3f}")

                reply, ctrl, meta = self.brain.ask(prompt)
                bot_action: dict[str, Any] = {}
                emote = ""
                engine_label = f"AGY {self._model_short()}"

                # Parse extended envelope (bot_action + emote) from AGY raw_response / structured_output
                if meta.get("status") == "SUCCESS":
                    so = meta.get("structured_output")
                    if isinstance(so, dict):
                        if isinstance(so.get("bot_action"), dict):
                            bot_action = so["bot_action"]
                        if isinstance(so.get("emote"), str):
                            emote = so["emote"].strip().lower()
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

                if bot_action and self.bot_bridge.is_connected():
                    b_act = str(bot_action.get("action") or "").lower()
                    if b_act == "build_preset":
                        threading.Thread(target=self._nl_build_preset, args=(str(bot_action.get("target") or ""),), daemon=True).start()
                    elif b_act == "build_schematic":
                        threading.Thread(target=self._nl_build_schematic, args=(str(bot_action.get("target") or ""),), daemon=True).start()
                    elif b_act == "build_custom":
                        threading.Thread(target=self._nl_build_custom, args=(str(bot_action.get("description") or bot_action.get("target") or ""),), daemon=True).start()
                    else:
                        self.bot_bridge.send_action(bot_action)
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
                    elif ev.kind == "player_joined" and not self.cfg.bot_owner and ev.text != self.cfg.bot_username:
                        self.cfg.bot_owner = ev.text
                        save_config(self.cfg)
                    elif ev.kind == "chat":
                        self._enqueue_user_text("chat", ev.text)
                    elif ev.kind in ("death", "advancement") and self.cfg.proactive_enabled:
                        self._turn_q.put(TurnRequest(source=ev.kind, text=ev.text, force_capture=False))

                # Poll Mineflayer bot events for 0ms local chatter + build/permission alerts (zero LLM burn!)
                if self.bot_bridge.is_process_running():
                    for bev in self.bot_bridge.poll_events():
                        kind = str(bev.get("kind") or "")
                        txt = str(bev.get("text") or "")
                        now = time.monotonic()
                        if kind in ("permission_warn", "build_missing", "build_error"):
                            self._notify(f"⚠ {txt}", chime="error", color="#F59E0B")
                            if txt and not self.tts.is_speaking:
                                threading.Thread(target=self._speak_and_display, args=(txt, "系统提醒", False), daemon=True).start()
                        elif kind in ("build_done", "build_milestone"):
                            self._notify(f"🏗 {txt}", chime="change", color="#34D399")
                            if txt and not self.tts.is_speaking:
                                threading.Thread(target=self._speak_and_display, args=(txt, "建造汇报", False), daemon=True).start()
                        elif self.cfg.local_event_chatter and kind in ("rain_start", "night_fall", "low_hp", "spawned", "bot_death") and (now - self._last_local_chatter > 18.0):
                            self._last_local_chatter = now
                            if txt and not self.tts.is_speaking:
                                threading.Thread(target=self._speak_and_display, args=(txt, "0ms本地事件", False), daemon=True).start()

                # Proactive check timer
                if self.cfg.proactive_enabled and not self.busy and self._turn_q.empty() and not self.tts.is_speaking:
                    now = time.monotonic()
                    interval = max(15, self.cfg.proactive_interval_sec)
                    if (now - self._last_proactive >= interval) and (now - self._last_interaction >= min(interval, 15)):
                        bot_on = self.bot_bridge.is_connected()
                        if bot_on and self.cfg.vision_mode == "smart":
                            # Smart mode: don't burn periodic AGY vision turns while playing together!
                            self._last_proactive = now
                        elif not self.cfg.only_capture_when_mc_foreground or self.capturer.is_mc_foreground():
                            self._last_proactive = now
                            self._turn_q.put(TurnRequest(source="proactive", text="", force_capture=False))
            except Exception as e:
                self.logger.error(f"Watcher error: {e}")

    # ---------- Control Panel API handlers ----------

    def _panel_get_state(self) -> dict[str, Any]:
        now = time.monotonic()
        if now - self._save_summary_at > 20.0:
            self._save_summary_cache = read_save_summary_fast(self.cfg)
            self._save_summary_at = now
        cpm_ok, cpm_file = detect_cpm_mod(self.cfg)
        bot_env = BotBridge.env_status()
        inst = resolve_mc_instance_from_config(self.cfg)
        sch_files = scan_schematic_files(inst)
        return {
            "phase": self.phase,
            "listening": self.listening,
            "busy": self.busy,
            "model_label": self._model_short(),
            "effort_label": self._effort_short(),
            "detected_lan_port": self.log_watcher.last_lan_port,
            "detected_player": self.log_watcher.detected_player,
            "config": config_to_public_dict(self.cfg),
            "bot": self.bot_bridge.get_state(),
            "build_checkpoint": BotBridge.get_checkpoint_summary(),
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
            },
            "save_summary": self._save_summary_cache,
            "chat_history": list(self._chat_history),
            "last_usage": self._last_usage,
        }

    def _panel_get_logs(self, limit: int = 120) -> list[str]:
        if not LOG_FILE.exists():
            return []
        try:
            lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
            return lines[-max(10, min(500, limit)):]
        except Exception:
            return []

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
                        # Preserve existing API key if blank
                        if isinstance(pv.get("api_key"), str) and pv["api_key"].strip():
                            cur["api_key"] = pv["api_key"].strip()
                continue
            if not hasattr(self.cfg, k):
                continue
            if k == "model":
                nv = MODEL_ALIASES.get(str(v).lower().strip(), str(v))
                if nv != self.cfg.model:
                    self.cfg.model = nv
                    reconfig_brain = True
            elif k == "effort":
                ev = str(v).lower().strip()
                if ev in ("low", "medium", "high", "xhigh") and ev != self.cfg.effort:
                    self.cfg.effort = ev
                    reconfig_brain = True
            elif k == "proactive_interval_sec":
                self.cfg.proactive_interval_sec = max(15, min(300, int(v)))
            elif k == "vision_mode":
                vm = VISION_MODE_ALIASES.get(str(v).lower().strip(), "smart")
                self.cfg.vision_mode = vm
            elif k == "hud_enabled":
                self.cfg.hud_enabled = bool(v)
                self.hud.set_visible(self.cfg.hud_enabled)
            elif k == "bot_username":
                self.cfg.bot_username = str(v).strip() or "Xiaoyi"
                self.log_watcher.set_ignore_senders({self.cfg.bot_username})
                push_bot = True
            elif k.startswith("bot_") or k in ("cpm_emotes_enabled", "skin_variant"):
                setattr(self.cfg, k, v)
                push_bot = True
            elif k == "build_step_delay_ms":
                self.cfg.build_step_delay_ms = max(40, min(600, int(v)))
            else:
                setattr(self.cfg, k, v)

        save_config(self.cfg)
        if reconfig_brain:
            self.brain.reconfigure(model=self.cfg.model, effort=self.cfg.effort)
        if push_bot:
            self.bot_bridge.push_config(self.cfg)
        self._refresh_status()
        return {"ok": True, "config": config_to_public_dict(self.cfg)}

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
        if action == "show_guide":
            self.show_guide(duration_ms=9500)
            return {"ok": True, "message": "已重放快捷键引导"}
        if action == "test_voice":
            threading.Thread(
                target=self.tts.speak_blocking,
                args=("你好呀！我是晓伊，现在正在陪你玩 Minecraft 二十六点二！",),
                kwargs={"voice": self.cfg.voice, "rate": self.cfg.tts_rate},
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
        out = self.bot_bridge.send_action(body)
        if body.get("action") == "guard" and isinstance(out.get("guardEnabled"), bool):
            self.cfg.bot_guard_enabled = out["guardEnabled"]
            save_config(self.cfg)
        return out

    def _panel_skin_switch(self, body: dict[str, Any]) -> dict[str, Any]:
        variant = str(body.get("variant") or "mint_3d")
        if variant not in SKIN_VARIANTS:
            return {"ok": False, "error": "不支持的皮肤方案"}
        self.cfg.skin_variant = variant
        save_config(self.cfg)
        if self.bot_bridge.is_connected():
            self.bot_bridge.send_action({"action": "set_skin", "target": variant})
        return {"ok": True, "message": f"已切换到「{SKIN_VARIANTS[variant]}」"}

    def _panel_setup_cpm(self, _body: dict[str, Any]) -> dict[str, Any]:
        res = subprocess.run(
            [sys.executable, str(ROOT_DIR / "scripts" / "setup_cpm.py")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        if res.returncode == 0:
            return {"ok": True, "message": "CPM 26.2 模组已就绪（重启 MC 后生效）"}
        return {"ok": False, "error": (res.stderr or res.stdout or "安装失败")[:180]}

    def _panel_setup_viaproxy(self, _body: dict[str, Any]) -> dict[str, Any]:
        res = subprocess.run(
            [sys.executable, str(ROOT_DIR / "scripts" / "setup_viaproxy.py")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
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

    # ---------- v3.0 Blueprint & Schematic Builder handlers ----------

    def _get_blueprint_rotated(self, source: str, bp_id: str, rotation: int = 0) -> dict[str, Any]:
        rot = (int(rotation or 0) // 90 * 90) % 360
        cache_key = (source, bp_id, rot)
        if cache_key in self._bp_cache:
            return self._bp_cache[cache_key]
        if source == "preset":
            bp = get_preset(bp_id)
        else:
            bp = load_schematic_by_id(bp_id, resolve_mc_instance_from_config(self.cfg))
        bp_rot = rotate_blueprint(bp, rot)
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

    def _panel_schematic_upload(self, body: dict[str, Any]) -> dict[str, Any]:
        import base64
        fname = Path(str(body.get("filename") or "upload.litematic")).name
        low = fname.lower()
        if not (low.endswith(".litematic") or low.endswith(".schem")):
            return {"ok": False, "error": "仅支持 .litematic 或 .schem 投影文件"}
        raw_b64 = str(body.get("content_b64") or "")
        if not raw_b64:
            return {"ok": False, "error": "上传内容为空"}
        data = base64.b64decode(raw_b64)
        RUNTIME_SCHEMATICS_DIR.mkdir(parents=True, exist_ok=True)
        dest = RUNTIME_SCHEMATICS_DIR / fname
        dest.write_bytes(data)
        self._bp_cache.clear()
        bp_id = f"uploaded:{fname}"
        bp = self._get_blueprint_rotated("file", bp_id, 0)
        return {"ok": True, "message": f"已导入「{bp['name']}」（{bp['total_blocks']} 块）", "blueprint": summarize_blueprint(bp, include_layer_y=0)}

    def _panel_schematic_generate(self, body: dict[str, Any]) -> dict[str, Any]:
        desc = str(body.get("description") or "").strip()
        if not desc:
            return {"ok": False, "error": "请先输入你想建造的建筑描述"}

        def _ask_architect(prompt: str) -> str:
            reply, _ctrl, meta = self.brain.ask(prompt)
            if meta.get("status") == "SUCCESS" and meta.get("raw_response"):
                return str(meta["raw_response"])
            if reply:
                return reply
            if self.cfg.fallback_enabled:
                fb_reply, _c, _ba, _em, _m = FallbackBrain.ask(
                    prompt_text=prompt,
                    system_prompt="你是 Minecraft 建筑蓝图编译器，只输出合法 JSON。",
                    providers_cfg=self.cfg.fallback_providers,
                    order=self.cfg.fallback_order,
                )
                return fb_reply
            raise RuntimeError("AGY 未返回有效蓝图 JSON，请稍后再试或开启备用 API")

        bp = generate_and_save_blueprint(desc, _ask_architect)
        self._bp_cache[(bp["source"], bp["id"], 0)] = bp
        return {"ok": True, "message": f"已生成「{bp['name']}」（{bp['total_blocks']} 块）", "blueprint": summarize_blueprint(bp, include_layer_y=0)}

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
            self.cfg.panel_port = actual_port
            self._refresh_status()
            regs = self.hotkeys.start()
            self.logger.info(f"Hotkeys registered: {regs}")
            self.tray.start_background("listening" if self.listening else "muted")
            self.stt.set_listening(self.listening)
            self.stt.start()
            threading.Thread(target=self._worker_loop, name="mc-worker", daemon=True).start()
            threading.Thread(target=self._watcher_loop, name="mc-watcher", daemon=True).start()

            failed_keys = [k for k, ok in regs.items() if not ok]
            if failed_keys:
                self._notify(f"⚠ 部分热键被占用: {failed_keys}", chime="error", color="#F59E0B")
            else:
                self.tts.play_chime("ping")
                self._refresh_status()
            self.show_guide(duration_ms=9500)
            if self.cfg.open_panel_on_start:
                threading.Timer(0.6, self.open_panel).start()

        self.hud.run_loop(on_ready=_on_hud_ready)

    def shutdown(self) -> None:
        self.logger.info("Shutting down MC AGY Companion v2.0...")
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
    print(f"SELF-TEST config: model={cfg.model}, effort={cfg.effort}, vision_mode={cfg.vision_mode}, panel_port={cfg.panel_port}")
    print(f"SELF-TEST agy_exe: {resolve_agy_executable()}")

    # 1. HUD check
    hud = CompanionHUD()
    hud.init_window()
    hud.set_status("已静音  ·  智能省流  ·  Helium Med", border_color="#34D399", dot_color="#34D399", pulse=True)
    hud.show_toast("自检 Toast 正常 · v2.0 控制台就绪", duration_ms=1000, border_color="#38BDF8")
    hud.pump_once()
    hud.destroy()
    print("SELF-TEST HUD: OK")

    # 2. Hotkeys check (Alt+V/X/C/P)
    hk = HotkeyManager({k: (lambda: None) for k in ("toggle_mic", "toggle_proactive", "look_now", "open_panel")})
    regs = hk.start()
    hk.stop()
    print(f"SELF-TEST hotkeys: {regs}")

    # 3. Tray check
    tray_keys = (
        "open_panel", "toggle_bot", "toggle_mic", "toggle_proactive", "look_now", "show_guide",
        "set_freq_high", "set_freq_med", "set_freq_low", "set_freq_off",
        "set_model_helium_med", "set_model_helium_high", "set_model_hydrogen_med", "set_model_neon_med",
        "open_config", "open_log", "reset_session", "quit",
    )
    tray = CompanionTray({k: (lambda: None) for k in tray_keys})
    assert tray.create("muted") is not None
    print("SELF-TEST tray: OK")

    # 4. Models check
    assert SENSE_VOICE_DIR.joinpath("model.int8.onnx").exists(), "Missing SenseVoice model!"
    assert VAD_PATH.exists(), "Missing Silero VAD model!"
    print("SELF-TEST models: OK")

    # 5. Fast bot command router check
    assert match_fast_bot_command("跟我来")[0]["action"] == "follow"
    assert match_fast_bot_command("停下！")[0]["action"] == "stop"
    assert match_fast_bot_command("今天挖到钻石啦好开心") is None
    print("SELF-TEST fast_cmd_router: OK")

    # 6. LAN port detection regex check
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

    # 7. Fallback envelope parser check
    r, c, ba, em = parse_full_envelope('{"reply":"走起","control":{"vision_mode":"smart"},"bot_action":{"action":"follow"},"emote":"happy"}')
    assert r == "走起" and c.get("vision_mode") == "smart" and ba.get("action") == "follow" and em == "happy"
    print("SELF-TEST fallback_parser: OK")

    # 8. Panel HTTP server smoke test
    ps = PanelServer({"get_state": lambda: {"ok": True, "config": config_to_public_dict(cfg)}}, port=0)
    pport = ps.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{pport}/api/state", timeout=3.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data.get("ok") is True
        with urllib.request.urlopen(f"http://127.0.0.1:{pport}/", timeout=3.0) as resp:
            html = resp.read().decode("utf-8")
            assert "MC 26.2 陪玩控制台" in html
        print(f"SELF-TEST panel_http (port {pport}): OK")
    finally:
        ps.stop()

    # 9. CPM & ViaProxy readiness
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
        # Already running: open/focus the desktop control panel instead of silently exiting!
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
