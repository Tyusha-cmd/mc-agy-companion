"""Main coordinator for the MC 26.2 AGY Companion desktop app."""

from __future__ import annotations

import ctypes
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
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
from capture import ScreenCapturer
from config import (
    CompanionConfig,
    CONFIG_PATH,
    EFFORT_LABELS,
    MODEL_ALIASES,
    MODEL_LABELS,
    PERSONA_LABELS,
    VOICE_ALIASES,
    VOICE_LABELS,
    load_config,
    save_config,
)
from hotkeys import HotkeyManager
from hud import CompanionHUD
from log_watcher import LogWatcher
from tray import CompanionTray

RUNTIME_DIR = ROOT_DIR / "runtime"
LOG_FILE = RUNTIME_DIR / "companion.log"
SCREEN_PATH = RUNTIME_DIR / "latest_screen.jpg"
MODELS_DIR = ROOT_DIR / "models"
SENSE_VOICE_DIR = MODELS_DIR / "sense-voice"
VAD_PATH = MODELS_DIR / "silero_vad.onnx"
SCHEMA_PATH = ROOT_DIR / "runtime" / "response_schema.json"

MUTEX_NAME = "Global\\MC_AGY_Companion_SingleInstance_v1"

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
                "model": {"type": ["string", "null"]},
                "effort": {"type": ["string", "null"]},
                "persona": {"type": ["string", "null"]},
                "voice": {"type": ["string", "null"]},
            },
            "additionalProperties": False,
        },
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


@dataclass
class TurnRequest:
    source: str  # "voice" | "chat" | "proactive" | "look_now" | "death" | "advancement"
    text: str
    emotion: str = ""
    force_capture: bool = False


class CompanionApp:
    def __init__(self, logger: logging.Logger) -> None:
        self.logger = logger
        self.cfg: CompanionConfig = load_config()
        self.listening = not self.cfg.start_muted
        self.busy = False
        self._stop_event = threading.Event()
        self._turn_q: queue.Queue[TurnRequest] = queue.Queue()
        self._last_interaction = time.monotonic()
        self._last_proactive = time.monotonic()
        self._last_proactive_diff = 0.0

        self.hud = CompanionHUD()
        self.tts = TTSPlayer()
        self.capturer = ScreenCapturer(SCREEN_PATH, max_dim=1280)
        self.log_watcher = LogWatcher(Path(self.cfg.mc_log_path), chat_prefix=self.cfg.chat_prefix)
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
        )
        self.hotkeys = HotkeyManager(
            {
                "toggle_mic": self.toggle_mic,
                "toggle_proactive": self.toggle_proactive,
                "look_now": self.look_now,
                "show_guide": lambda: self.show_guide(duration_ms=9500),
            }
        )
        self.tray = CompanionTray(
            {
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

    def _model_short(self) -> str:
        return MODEL_LABELS.get(self.cfg.model, self.cfg.model)

    def _effort_short(self) -> str:
        return EFFORT_LABELS.get(self.cfg.effort, self.cfg.effort)

    def _speaker_badge(self) -> str:
        voice_name = VOICE_LABELS.get(self.cfg.voice, self.cfg.voice).split("(", 1)[0]
        persona_name = PERSONA_LABELS.get(self.cfg.persona, self.cfg.persona)
        return f"✦ {voice_name} · {persona_name}"

    def _status_summary(self, phase: str | None = None) -> tuple[str, str, str, str]:
        if self.cfg.proactive_enabled:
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
        self.hud.show_toast(text, duration_ms=2600, border_color=color)
        self.tts.play_chime(chime)
        self._refresh_status()

    # ---------- User actions / hotkeys ----------

    def show_guide(self, duration_ms: int = 9500) -> None:
        freq_str = f"{self.cfg.proactive_interval_sec}s" if self.cfg.proactive_enabled else "已关"
        rows = [
            ("Alt+V", "开启 / 暂停持续语音聊天（按一次一直聊，再按静音）", "#34D399"),
            ("Alt+X", f"开启 / 关闭主动看屏（当前 {freq_str} · 死亡与进度自动接话）", "#FBBF24"),
            ("Alt+C", "立刻看一眼屏幕 / 打断当前 AI 语音播报", "#38BDF8"),
            ("MC聊天框", "直接打字就能聊 · 也可口头改频率 / 模型 / 思考强度 / 声线", "#A78BFA"),
        ]
        badge = "默认静音" if not self.listening else "正在收音"
        hint = f"{max(1, round(duration_ms / 1000))}秒后自动隐藏" if duration_ms > 0 else ""
        self.hud.show_guide(
            title="MC 陪玩搭子已就绪",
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
            self._notify(f"👀 已开启主动看屏（每 {self.cfg.proactive_interval_sec} 秒）", chime="toggle_on", color="#22C55E")
        else:
            self._notify("💤 已关闭主动看屏搭话", chime="toggle_off", color="#94A3B8")

    def _set_freq(self, sec: int, label: str | None = None) -> None:
        sec = max(15, min(300, int(sec)))
        self.cfg.proactive_enabled = True
        self.cfg.proactive_interval_sec = sec
        save_config(self.cfg)
        self._notify(f"⏱ 主动看屏频率已设为 {label or f'{sec}秒'}", chime="change", color="#38BDF8")

    def _set_model_effort(self, model_key: str | None = None, effort_key: str | None = None) -> None:
        new_model = self.cfg.model
        new_effort = self.cfg.effort
        if model_key:
            mk = model_key.lower().strip()
            new_model = MODEL_ALIASES.get(mk, model_key)
        if effort_key:
            ek = effort_key.lower().strip()
            if ek in ("low", "medium", "high", "xhigh"):
                new_effort = ek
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
        self._notify("🔄 已重置对话记忆（新会话）", chime="change", color="#F59E0B")

    def _on_barge_in(self) -> None:
        if self.tts.is_speaking:
            self.logger.info("Barge-in detected: stopping TTS")
            self.tts.stop()
            self.hud.hide_subtitle()

    def _on_voice_utterance(self, text: str, emotion: str) -> None:
        self.logger.info(f"STT [{emotion}]: {text}")
        self._last_interaction = time.monotonic()
        self._turn_q.put(TurnRequest(source="voice", text=text, emotion=emotion, force_capture=False))

    # ---------- Control application from NL ----------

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

    def _build_prompt(self, req: TurnRequest, img_path: Path | None, recent_logs: list[str]) -> str:
        parts = [
            f"[PERSONA: {self.cfg.persona}]",
            f"[STATE: model={self._model_short()}({self.cfg.effort}), proactive={'on' if self.cfg.proactive_enabled else 'off'}({self.cfg.proactive_interval_sec}s), voice={VOICE_LABELS.get(self.cfg.voice, self.cfg.voice)}]",
        ]
        if img_path is not None:
            parts.append("[SCREENSHOT: runtime/latest_screen.jpg]")
        if req.emotion:
            parts.append(f"[EMOTION: {req.emotion}]")
        if recent_logs:
            parts.append("[RECENT_MC_LOG]\n" + "\n".join(recent_logs[-6:]))

        if req.source == "proactive":
            parts.append("[PROACTIVE_CHECK] 你现在主动瞄了一眼他的 MC 屏幕。结合画面轻松吐槽、夸奖、提醒或给点小建议（1-2句）。如果实在没啥变化可聊就返回空 reply。")
        elif req.source == "death":
            parts.append(f"[GAME_EVENT: DEATH] {req.text} — 快接一句！先看画面再吐槽或安慰。")
        elif req.source == "advancement":
            parts.append(f"[GAME_EVENT: ADVANCEMENT] {req.text} — 快恭喜他一句！")
        elif req.source == "chat":
            parts.append(f"[MC_CHAT] {req.text}")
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
                img_path, diff, is_mc = self.capturer.capture(
                    only_mc_foreground=self.cfg.only_capture_when_mc_foreground,
                    force=req.force_capture,
                )
                if req.source == "proactive" and (img_path is None or (not is_mc and self.cfg.only_capture_when_mc_foreground)):
                    self.logger.info("Proactive skipped: MC not foreground")
                    continue
                if req.source == "proactive" and diff < self.cfg.proactive_diff_threshold:
                    self.logger.info(f"Proactive skipped: low frame diff ({diff:.3f})")
                    continue

                prompt = self._build_prompt(req, img_path, self.log_watcher.recent_lines())
                self.logger.info(f"TURN START [{req.source}] img={'yes' if img_path else 'no'} diff={diff:.3f}")
                reply, ctrl, meta = self.brain.ask(prompt)
                self.logger.info(f"TURN END meta={meta} ctrl={ctrl} reply={reply[:120]}")

                self._apply_control(ctrl)

                if reply:
                    self._last_interaction = time.monotonic()
                    self._refresh_status("speaking")
                    badge = self._speaker_badge()
                    self.hud.show_subtitle(reply, speaker=badge, accent="#38BDF8", hint="Alt+C 打断", duration_ms=0)
                    self.tts.speak_blocking(
                        reply,
                        voice=self.cfg.voice,
                        rate=self.cfg.tts_rate,
                        on_end=lambda: self.hud.show_subtitle(reply, speaker=badge, accent="#34D399", hint="", duration_ms=4200),
                    )
                elif meta.get("status") == "ERROR":
                    self.hud.show_toast("⚠ AGY 调用出错，请查看日志", duration_ms=3000, border_color="#EF4444")
            except Exception as e:
                self.logger.exception(f"Worker error: {e}")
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
                    if ev.kind == "chat":
                        self._last_interaction = time.monotonic()
                        self._turn_q.put(TurnRequest(source="chat", text=ev.text, force_capture=False))
                    elif ev.kind in ("death", "advancement") and self.cfg.proactive_enabled:
                        self._turn_q.put(TurnRequest(source=ev.kind, text=ev.text, force_capture=False))

                # Proactive timer check
                if self.cfg.proactive_enabled and not self.busy and self._turn_q.empty() and not self.tts.is_speaking:
                    now = time.monotonic()
                    interval = max(15, self.cfg.proactive_interval_sec)
                    if (now - self._last_proactive >= interval) and (now - self._last_interaction >= min(interval, 15)):
                        if not self.cfg.only_capture_when_mc_foreground or self.capturer.is_mc_foreground():
                            self._last_proactive = now
                            self._turn_q.put(TurnRequest(source="proactive", text="", force_capture=False))
            except Exception as e:
                self.logger.error(f"Watcher error: {e}")

    def start(self) -> None:
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        SCHEMA_PATH.write_text(json_dumps_pretty(RESPONSE_SCHEMA), encoding="utf-8")

        def _on_hud_ready() -> None:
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

        self.hud.run_loop(on_ready=_on_hud_ready)

    def shutdown(self) -> None:
        self.logger.info("Shutting down MC AGY Companion...")
        self._stop_event.set()
        self.tts.stop()
        self.stt.stop()
        self.hotkeys.stop()
        self.brain.stop()
        self.tray.stop()
        self.hud.schedule_quit()


def json_dumps_pretty(obj: Any) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False, indent=2)


def run_self_test() -> int:
    logger = _setup_logging()
    cfg = load_config()
    print(f"SELF-TEST config: model={cfg.model}, effort={cfg.effort}, start_muted={cfg.start_muted}, proactive={cfg.proactive_enabled}({cfg.proactive_interval_sec}s)")
    try:
        agy_exe = resolve_agy_executable()
        print(f"SELF-TEST agy_exe: {agy_exe}")
    except Exception as e:
        print(f"SELF-TEST agy_exe WARNING: {e}")

    hud = CompanionHUD()
    hud.init_window()
    hud.set_status("已静音  ·  高频 20s  ·  Helium Med", border_color="#34D399", dot_color="#34D399", pulse=True)
    hud.show_toast("自检 Toast 正常 · 已启用高频看屏", duration_ms=1000, border_color="#38BDF8")
    hud.show_subtitle("你好呀！新版圆角毛玻璃字幕已经上线啦，不用再打 @ai 了。", speaker="✦ 晓伊 · 活泼搭子", accent="#38BDF8", hint="Alt+C 打断", duration_ms=1000)
    hud.pump_once()
    hud.destroy()
    print("SELF-TEST HUD: OK")

    hk = HotkeyManager({"toggle_mic": lambda: None, "toggle_proactive": lambda: None, "look_now": lambda: None})
    regs = hk.start()
    hk.stop()
    print(f"SELF-TEST hotkeys: {regs}")

    tray = CompanionTray({k: (lambda: None) for k in ("toggle_mic","toggle_proactive","look_now","show_guide","set_freq_high","set_freq_med","set_freq_low","set_freq_off","set_model_helium_med","set_model_helium_high","set_model_hydrogen_med","set_model_neon_med","open_config","open_log","reset_session","quit")})
    icon = tray.create("muted")
    assert icon is not None
    print("SELF-TEST tray: OK")

    assert SENSE_VOICE_DIR.joinpath("model.int8.onnx").exists(), "Missing SenseVoice model!"
    assert VAD_PATH.exists(), "Missing Silero VAD model!"
    print("SELF-TEST models: OK")
    return 0


def main() -> None:
    if "--self-test" in sys.argv:
        sys.exit(run_self_test())

    logger = _setup_logging()
    mutex = _acquire_single_instance_mutex()
    if mutex is None:
        logger.info("Another instance is already running. Exiting.")
        sys.exit(0)

    app = CompanionApp(logger)
    try:
        app.start()
    finally:
        app.shutdown()


if __name__ == "__main__":
    main()
