"""Persistent streaming wrapper around the official `agy` CLI (uses user's AGY quota)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from config import resolve_model_slug

JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def resolve_agy_executable() -> str:
    on_path = shutil.which("agy") or shutil.which("agy.exe")
    if on_path:
        return on_path
    fallback = Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"
    if fallback.exists():
        return str(fallback)
    raise FileNotFoundError("Official `agy` CLI not found. Please install it first.")


def parse_companion_envelope(raw_text: str) -> tuple[str, dict[str, Any]]:
    """Robustly parse {reply, control} JSON from model output with plain-text fallback."""
    txt = (raw_text or "").strip()
    if not txt:
        return "", {}

    candidates = [txt]
    for m in JSON_FENCE_RE.finditer(txt):
        candidates.insert(0, m.group(1).strip())
    # Also try extracting outermost {...} if model added text around it
    first_brace = txt.find("{")
    last_brace = txt.rfind("}")
    if 0 <= first_brace < last_brace:
        candidates.append(txt[first_brace : last_brace + 1])

    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict) and "reply" in obj:
                reply = str(obj.get("reply") or "").strip()
                ctrl = obj.get("control")
                if not isinstance(ctrl, dict):
                    ctrl = {}
                # Strip any stray markdown symbols from spoken reply
                reply = re.sub(r"[*_`#]+", "", reply).strip()
                return reply, ctrl
        except Exception:
            continue

    # Plain-text fallback
    cleaned = re.sub(r"```.*?```", "", txt, flags=re.DOTALL)
    cleaned = re.sub(r"[*_`#]+", "", cleaned).strip()
    return cleaned, {}


class AgyBrain:
    def __init__(
        self,
        workspace_dir: Path,
        model: str,
        effort: str,
        use_json_schema: bool = False,
        schema_path: Path | None = None,
        max_turns_before_recycle: int = 40,
        logger=None,
    ) -> None:
        self.workspace_dir = workspace_dir
        self.model = model
        self.effort = effort
        self.use_json_schema = use_json_schema
        self.schema_path = schema_path
        self.max_turns_before_recycle = max_turns_before_recycle
        self._logger = logger or (lambda msg: None)

        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self.conversation_id: str | None = None
        self.turn_count = 0

    def _log(self, msg: str) -> None:
        try:
            self._logger(f"[AgyBrain] {msg}")
        except Exception:
            pass

    def _build_cmd(self, resume_id: str | None) -> list[str]:
        agy_exe = resolve_agy_executable()
        model_slug = resolve_model_slug(self.model, self.effort)
        cmd = [
            agy_exe,
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--model",
            model_slug,
            "--mode",
            "auto",
        ]
        if resume_id:
            cmd.extend(["--conversation", resume_id])
        if self.use_json_schema and self.schema_path and self.schema_path.exists():
            cmd.extend(["--json-schema", str(self.schema_path)])
        return cmd

    def _start_locked(self, resume_id: str | None = None) -> None:
        self._stop_locked()
        cmd = self._build_cmd(resume_id)
        self._log(f"Starting persistent agy: {' '.join(cmd)}")
        creationflags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        self._proc = subprocess.Popen(
            cmd,
            cwd=str(self.workspace_dir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
        )
        # Drain stderr in daemon thread so pipe never fills
        proc = self._proc

        def _drain_stderr() -> None:
            if not proc.stderr:
                return
            for line in proc.stderr:
                s = line.strip()
                if s:
                    self._log(f"stderr: {s[:240]}")

        threading.Thread(target=_drain_stderr, name="agy-stderr", daemon=True).start()

    def _stop_locked(self) -> None:
        if self._proc is None:
            return
        proc = self._proc
        self._proc = None
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=3.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def reset_conversation(self) -> None:
        with self._lock:
            self.conversation_id = None
            self.turn_count = 0
            self._stop_locked()
            self._log("Conversation reset.")

    def reconfigure(self, model: str | None = None, effort: str | None = None) -> bool:
        """Hot-restart persistent process with updated model/effort while resuming conversation."""
        with self._lock:
            new_model = model or self.model
            new_effort = effort or self.effort
            if new_model == self.model and new_effort == self.effort:
                return False
            self.model = new_model
            self.effort = new_effort
            # Restart cleanly on next turn (or immediately) preserving conversation_id
            self._stop_locked()
            self._log(f"Reconfigured to model={self.model} effort={self.effort} (will resume={self.conversation_id})")
            return True

    def ask(self, prompt_text: str, timeout_sec: float = 90.0) -> tuple[str, dict[str, Any], dict[str, Any]]:
        """Send one turn and return (reply_text, control_dict, meta_dict)."""
        with self._lock:
            if self.turn_count >= self.max_turns_before_recycle:
                self._log(f"Recycling conversation after {self.turn_count} turns.")
                self.conversation_id = None
                self.turn_count = 0
                self._stop_locked()

            if self._proc is None or self._proc.poll() is not None:
                self._start_locked(resume_id=self.conversation_id)

            assert self._proc is not None and self._proc.stdin is not None and self._proc.stdout is not None
            payload = json.dumps(
                {"event": "user", "message": {"content": prompt_text}},
                ensure_ascii=False,
            )
            t0 = time.perf_counter()
            try:
                self._proc.stdin.write(payload + "\n")
                self._proc.stdin.flush()
            except Exception as e:
                self._log(f"Write failed ({e}), restarting without resume...")
                self._start_locked(resume_id=None)
                assert self._proc is not None and self._proc.stdin is not None and self._proc.stdout is not None
                self._proc.stdin.write(payload + "\n")
                self._proc.stdin.flush()

            response_text = ""
            structured_out = None
            status = "UNKNOWN"
            error_msg = ""
            usage: dict[str, Any] = {}
            deadline = time.monotonic() + timeout_sec

            while True:
                if time.monotonic() > deadline:
                    self._log("Turn timed out; terminating agy process.")
                    self._stop_locked()
                    return "刚才脑子卡壳超时啦，你再说一遍试试。", {}, {"status": "TIMEOUT"}

                line = self._proc.stdout.readline()
                if not line:
                    rc = self._proc.poll()
                    self._log(f"EOF from agy stdout (rc={rc})")
                    self._stop_locked()
                    return "", {}, {"status": "EOF", "rc": rc}

                try:
                    ev = json.loads(line)
                except Exception:
                    continue

                ev_type = ev.get("event")
                if ev_type == "init":
                    cid = ev.get("conversation_id")
                    if cid:
                        self.conversation_id = cid
                        self._log(f"Session init: conversation_id={cid}")
                elif ev_type == "result":
                    res = ev.get("result") or {}
                    cid = res.get("conversation_id")
                    if cid:
                        self.conversation_id = cid
                    status = str(res.get("status", "UNKNOWN"))
                    response_text = str(res.get("response", ""))
                    structured_out = res.get("structured_output")
                    error_msg = str(res.get("error", ""))
                    usage = res.get("usage") or {}
                    break

            dt = time.perf_counter() - t0
            self.turn_count += 1
            meta = {
                "status": status,
                "error": error_msg,
                "duration_sec": round(dt, 2),
                "conversation_id": self.conversation_id,
                "usage": usage,
                "raw_response": response_text,
                "structured_output": structured_out,
            }

            if status != "SUCCESS":
                self._log(f"Non-success result: {meta}")
                if "authentication required" in error_msg.lower() or "login" in error_msg.lower():
                    return "agy 命令行还没登录哦，先在终端跑一次 agy login 登录一下吧。", {}, meta
                return "", {}, meta

            if isinstance(structured_out, dict) and "reply" in structured_out:
                reply = re.sub(r"[*_`#]+", "", str(structured_out.get("reply") or "")).strip()
                ctrl = structured_out.get("control") if isinstance(structured_out.get("control"), dict) else {}
                return reply, ctrl, meta

            reply, ctrl = parse_companion_envelope(response_text)
            return reply, ctrl, meta
