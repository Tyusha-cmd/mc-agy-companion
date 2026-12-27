"""Persistent streaming wrapper around the official `agy` CLI with auto-compaction & persistent eco worker."""

from __future__ import annotations

import json
import os
import queue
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
                reply = re.sub(r"[*_`#]+", "", reply).strip()
                return reply, ctrl
        except Exception:
            continue

    cleaned = re.sub(r"```.*?```", "", txt, flags=re.DOTALL)
    cleaned = re.sub(r"[*_`#]+", "", cleaned).strip()
    return cleaned, {}


def extract_partial_reply(acc_text: str) -> str:
    """Safely extract in-progress JSON \"reply\" value from partial streaming text."""
    txt = (acc_text or "").strip()
    if not txt:
        return ""
    m = re.search(r'"reply"\s*:\s*"((?:[^"\\]|\\.)*)', txt)
    if not m:
        return ""
    raw = m.group(1)
    # Decode basic JSON escapes without failing on trailing incomplete escape
    raw = raw.rstrip("\\")
    try:
        decoded = json.loads(f'"{raw}"')
    except Exception:
        decoded = raw.replace("\\n", " ").replace('\\"', '"')
    return re.sub(r"[*_`#]+", "", decoded).replace("\n", " ").strip()


def _spawn_stdout_reader(proc: subprocess.Popen) -> queue.Queue[str | None]:
    """Read stdout lines on a daemon thread so caller can enforce true non-blocking timeouts."""
    line_q: queue.Queue[str | None] = queue.Queue()

    def _reader() -> None:
        try:
            if proc.stdout:
                for line in proc.stdout:
                    line_q.put(line)
        except Exception:
            pass
        finally:
            line_q.put(None)

    threading.Thread(target=_reader, name="agy-stdout", daemon=True).start()
    return line_q


class AgyBrain:
    def __init__(
        self,
        workspace_dir: Path,
        model: str,
        effort: str,
        use_json_schema: bool = False,
        schema_path: Path | None = None,
        max_turns_before_recycle: int = 36,
        logger=None,
    ) -> None:
        self.workspace_dir = workspace_dir
        self.model = model
        self.effort = effort
        self.use_json_schema = use_json_schema
        self.schema_path = schema_path
        self.max_turns_before_recycle = max(12, int(max_turns_before_recycle))
        self._logger = logger or (lambda msg: None)

        self._proc: subprocess.Popen | None = None
        self._stdout_q: queue.Queue[str | None] | None = None
        self._lock = threading.Lock()
        self.conversation_id: str | None = None
        self.turn_count = 0

        # v5.0: rolling context compaction & handoff summary
        self._recent_turns: list[tuple[str, str]] = []
        self.compacted_summary: str = ""
        self.compaction_count: int = 0
        self._pending_handoff: bool = False

        # v5.0: persistent lightweight eco worker (reuses prompt cache, avoids per-tick cold start)
        self._eco_lock = threading.Lock()
        self._eco_proc: subprocess.Popen | None = None
        self._eco_stdout_q: queue.Queue[str | None] | None = None
        self._eco_conversation_id: str | None = None
        self._eco_turn_count: int = 0
        self.eco_max_turns: int = 28
        self._eco_model: str = ""
        self._eco_effort: str = ""

    def _log(self, msg: str) -> None:
        try:
            self._logger(f"[AgyBrain] {msg}")
        except Exception:
            pass

    def _build_cmd(
        self,
        resume_id: str | None,
        *,
        use_schema: bool | None = None,
        model_override: str | None = None,
        effort_override: str | None = None,
    ) -> list[str]:
        agy_exe = resolve_agy_executable()
        model_slug = resolve_model_slug(model_override or self.model, effort_override or self.effort)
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
        want_schema = self.use_json_schema if use_schema is None else use_schema
        if want_schema and self.schema_path and self.schema_path.exists():
            cmd.extend(["--json-schema", str(self.schema_path)])
        return cmd

    def _start_locked(self, resume_id: str | None = None) -> None:
        self._stop_locked()
        cmd = self._build_cmd(resume_id)
        self._log(f"Starting persistent agy: {' '.join(cmd)}")
        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.Popen(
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
        self._proc = proc
        self._stdout_q = _spawn_stdout_reader(proc)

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
            self._stdout_q = None
            return
        proc = self._proc
        self._proc = None
        self._stdout_q = None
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

    def _stop_eco_locked(self) -> None:
        if self._eco_proc is None:
            self._eco_stdout_q = None
            return
        proc = self._eco_proc
        self._eco_proc = None
        self._eco_stdout_q = None
        try:
            if proc.stdin:
                proc.stdin.close()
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

    def _start_eco_locked(self, model: str, effort: str, resume_id: str | None = None) -> None:
        self._stop_eco_locked()
        cmd = self._build_cmd(
            resume_id=resume_id,
            use_schema=False,
            model_override=model,
            effort_override=effort,
        )
        self._eco_model = model
        self._eco_effort = effort
        self._log(f"Starting persistent eco agy: {' '.join(cmd)}")
        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.Popen(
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
        self._eco_proc = proc
        self._eco_stdout_q = _spawn_stdout_reader(proc)

        def _drain_eco_stderr() -> None:
            if not proc.stderr:
                return
            for line in proc.stderr:
                s = line.strip()
                if s:
                    self._log(f"eco-stderr: {s[:200]}")

        threading.Thread(target=_drain_eco_stderr, name="agy-eco-stderr", daemon=True).start()

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()
        with self._eco_lock:
            self._stop_eco_locked()

    def reset_conversation(self) -> None:
        with self._lock:
            self.conversation_id = None
            self.turn_count = 0
            self._recent_turns.clear()
            self.compacted_summary = ""
            self._pending_handoff = False
            self._stop_locked()
            self._log("Conversation reset.")
        with self._eco_lock:
            self._eco_conversation_id = None
            self._eco_turn_count = 0
            self._stop_eco_locked()

    def _extract_user_excerpt(self, prompt_text: str) -> str:
        txt = (prompt_text or "").strip()
        for tag in ("[USER]", "[PANEL_CHAT]", "[MC_CHAT]", "[GAME_EVENT:", "[PROACTIVE_CHECK]"):
            idx = txt.rfind(tag)
            if idx >= 0:
                snippet = txt[idx:].splitlines()[0]
                return snippet[:220].strip()
        lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
        return (lines[-1] if lines else txt)[:220].strip()

    def build_local_handoff_summary(self, max_chars: int = 650) -> str:
        """Deterministically digest prior summary + recent turns into a compact continuity handoff."""
        parts: list[str] = []
        if self.compacted_summary:
            prior = self.compacted_summary.strip()
            parts.append(prior[:260])
        recent = self._recent_turns[-10:]
        if recent:
            bullets = []
            for u_txt, a_txt in recent:
                u_short = re.sub(r"\s+", " ", u_txt).strip()[:70]
                a_short = re.sub(r"\s+", " ", a_txt).strip()[:85]
                if u_short or a_short:
                    bullets.append(f"- 玩家：{u_short} -> 晓伊：{a_short}")
            if bullets:
                parts.append("最近对话要点：\n" + "\n".join(bullets))
        merged = "\n".join(parts).strip()
        if len(merged) > max_chars:
            merged = merged[-max_chars:].lstrip()
        return merged

    def _ask_compact_prompt_locked(self, timeout_sec: float = 18.0) -> str:
        if self._proc is None or self._proc.poll() is not None or self._stdout_q is None or self._proc.stdin is None:
            return ""
        compact_prompt = (
            "[SYSTEM_COMPACT] 请用不超过220字总结当前对话的共同目标、刚聊过的话题和未完成约定，"
            '输出纯JSON {"reply": "摘要内容"}。'
        )
        payload = json.dumps({"event": "user", "message": {"content": compact_prompt}}, ensure_ascii=False)
        try:
            self._proc.stdin.write(payload + "\n")
            self._proc.stdin.flush()
        except Exception:
            return ""
        deadline = time.monotonic() + timeout_sec
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                return ""
            try:
                line = self._stdout_q.get(timeout=min(rem, 0.5))
            except queue.Empty:
                continue
            if line is None:
                return ""
            try:
                ev = json.loads(line)
            except Exception:
                continue
            if ev.get("event") == "result":
                res = ev.get("result") or {}
                if str(res.get("status")) != "SUCCESS":
                    return ""
                so = res.get("structured_output")
                if isinstance(so, dict) and so.get("reply"):
                    return str(so["reply"]).strip()
                reply, _ctrl = parse_companion_envelope(str(res.get("response") or ""))
                return reply.strip()

    def _compact_locked(self, extra_notes: str = "", use_model: bool = True) -> dict[str, Any]:
        summary = ""
        if use_model and self._proc is not None and self._proc.poll() is None and self.turn_count >= 4:
            self._log("Auto-compacting live conversation via model summary...")
            summary = self._ask_compact_prompt_locked(timeout_sec=18.0)
        if not summary:
            summary = self.build_local_handoff_summary(max_chars=650)
        if extra_notes.strip():
            summary = f"{summary}\n补充：{extra_notes.strip()}".strip() if summary else extra_notes.strip()
        if len(summary) > 700:
            summary = summary[:700].rstrip()
        self.compacted_summary = summary
        self._pending_handoff = bool(summary)
        self.compaction_count += 1
        self.conversation_id = None
        self.turn_count = 0
        self._stop_locked()
        self._log(f"Compacted session #{self.compaction_count} ({len(summary)} chars).")
        return {
            "ok": True,
            "compaction_count": self.compaction_count,
            "summary_chars": len(summary),
            "summary": summary,
        }

    def compact_conversation(self, extra_notes: str = "", use_model: bool = True) -> dict[str, Any]:
        """Compact active conversation into a rolling handoff summary and recycle process cleanly."""
        with self._lock:
            return self._compact_locked(extra_notes=extra_notes, use_model=use_model)

    def get_context_stats(self) -> dict[str, Any]:
        with self._lock:
            tc = self.turn_count
            mt = self.max_turns_before_recycle
            cc = self.compaction_count
            summ = self.compacted_summary
        with self._eco_lock:
            et = self._eco_turn_count
        return {
            "turn_count": tc,
            "max_turns": mt,
            "compaction_count": cc,
            "has_summary": bool(summ),
            "summary_preview": (summ[:140] + "…") if len(summ) > 140 else summ,
            "eco_turns": et,
        }

    def ask_eco(
        self,
        prompt_text: str,
        timeout_sec: float = 35.0,
        model: str = "gemini-4-hydrogen",
        effort: str = "low",
    ) -> str:
        """Send proactive eco turn to a persistent lightweight worker (reuses prompt cache)."""
        with self._lock:
            handoff_snap = self.compacted_summary
            tail_turns = list(self._recent_turns[-2:])

        with self._eco_lock:
            need_restart = (
                self._eco_proc is None
                or self._eco_proc.poll() is not None
                or self._eco_stdout_q is None
                or self._eco_model != model
                or self._eco_effort != effort
            )
            if self._eco_turn_count >= self.eco_max_turns:
                self._log(f"Recycling persistent eco worker after {self._eco_turn_count} turns.")
                self._eco_conversation_id = None
                self._eco_turn_count = 0
                need_restart = True

            is_fresh_session = self._eco_conversation_id is None
            if need_restart:
                self._start_eco_locked(model=model, effort=effort, resume_id=self._eco_conversation_id)
                self._eco_model = model
                self._eco_effort = effort

            outbound = prompt_text
            if is_fresh_session and (handoff_snap or tail_turns):
                ctx_lines = []
                if handoff_snap:
                    ctx_lines.append(handoff_snap[:360])
                for u_txt, a_txt in tail_turns:
                    ctx_lines.append(f"最近：玩家={u_txt[:60]} / 晓伊={a_txt[:70]}")
                outbound = f"[MAIN_CONTEXT_BRIEF]\n" + "\n".join(ctx_lines) + "\n\n" + prompt_text

            assert self._eco_proc is not None and self._eco_proc.stdin is not None and self._eco_stdout_q is not None
            payload = json.dumps({"event": "user", "message": {"content": outbound}}, ensure_ascii=False)
            try:
                self._eco_proc.stdin.write(payload + "\n")
                self._eco_proc.stdin.flush()
            except Exception:
                self._eco_conversation_id = None
                self._start_eco_locked(model=model, effort=effort, resume_id=None)
                assert self._eco_proc is not None and self._eco_proc.stdin is not None and self._eco_stdout_q is not None
                self._eco_proc.stdin.write(payload + "\n")
                self._eco_proc.stdin.flush()

            deadline = time.monotonic() + timeout_sec
            while True:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    self._log("Eco turn timed out; restarting eco worker.")
                    self._stop_eco_locked()
                    return ""
                try:
                    line = self._eco_stdout_q.get(timeout=min(rem, 0.5))
                except queue.Empty:
                    continue
                if line is None:
                    self._stop_eco_locked()
                    return ""
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                ev_type = ev.get("event")
                if ev_type == "init" and ev.get("conversation_id"):
                    self._eco_conversation_id = ev["conversation_id"]
                elif ev_type == "result":
                    res = ev.get("result") or {}
                    if res.get("conversation_id"):
                        self._eco_conversation_id = res["conversation_id"]
                    self._eco_turn_count += 1
                    if str(res.get("status")) != "SUCCESS":
                        return ""
                    return str(res.get("response") or "")

    def reconfigure(self, model: str | None = None, effort: str | None = None) -> bool:
        with self._lock:
            new_model = model or self.model
            new_effort = effort or self.effort
            if new_model == self.model and new_effort == self.effort:
                return False
            self.model = new_model
            self.effort = new_effort
            self._stop_locked()
            self._log(f"Reconfigured to model={self.model} effort={self.effort} (will resume={self.conversation_id})")
            return True

    def ask_isolated(
        self,
        prompt_text: str,
        timeout_sec: float = 65.0,
        model_override: str | None = None,
        effort_override: str | None = None,
    ) -> str:
        """Run a one-shot non-polluting agy prompt without touching the live companion session."""
        cmd = self._build_cmd(
            resume_id=None,
            use_schema=False,
            model_override=model_override,
            effort_override=effort_override,
        )
        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.Popen(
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
        line_q = _spawn_stdout_reader(proc)
        try:
            assert proc.stdin is not None
            payload = json.dumps({"event": "user", "message": {"content": prompt_text}}, ensure_ascii=False)
            proc.stdin.write(payload + "\n")
            proc.stdin.flush()
            deadline = time.monotonic() + timeout_sec
            while True:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise TimeoutError("AI 蓝图生成超时")
                try:
                    line = line_q.get(timeout=min(rem, 0.5))
                except queue.Empty:
                    continue
                if line is None:
                    raise RuntimeError("agy 进程提前结束")
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                if ev.get("event") == "result":
                    res = ev.get("result") or {}
                    if str(res.get("status")) != "SUCCESS":
                        raise RuntimeError(str(res.get("error") or "agy 返回非成功状态"))
                    return str(res.get("response") or "")
        finally:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def ask(
        self,
        prompt_text: str,
        timeout_sec: float = 90.0,
        on_text_delta=None,
    ) -> tuple[str, dict[str, Any], dict[str, Any]]:
        """Send one turn and return (reply_text, control_dict, meta_dict). Optionally streams partial reply deltas."""
        with self._lock:
            if self.turn_count >= self.max_turns_before_recycle:
                self._log(f"Auto-compacting & recycling conversation after {self.turn_count} turns.")
                self._compact_locked(use_model=True)

            if self._proc is None or self._proc.poll() is not None or self._stdout_q is None:
                self._start_locked(resume_id=self.conversation_id)

            outbound_prompt = prompt_text
            sent_handoff = False
            if self._pending_handoff and self.compacted_summary:
                outbound_prompt = f"[CONVERSATION_HANDOFF_SUMMARY]\n{self.compacted_summary}\n\n{prompt_text}"
                sent_handoff = True

            assert self._proc is not None and self._proc.stdin is not None and self._stdout_q is not None
            payload = json.dumps(
                {"event": "user", "message": {"content": outbound_prompt}},
                ensure_ascii=False,
            )
            t0 = time.perf_counter()
            try:
                self._proc.stdin.write(payload + "\n")
                self._proc.stdin.flush()
            except Exception as e:
                self._log(f"Write failed ({e}), restarting without resume...")
                self._start_locked(resume_id=None)
                assert self._proc is not None and self._proc.stdin is not None and self._stdout_q is not None
                self._proc.stdin.write(payload + "\n")
                self._proc.stdin.flush()
            if sent_handoff:
                self._pending_handoff = False

            response_text = ""
            structured_out = None
            status = "UNKNOWN"
            error_msg = ""
            usage: dict[str, Any] = {}
            deadline = time.monotonic() + timeout_sec
            line_q = self._stdout_q
            stream_acc = ""
            last_emitted_reply = ""
            last_emit_at = 0.0

            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._log("Turn timed out; terminating agy process.")
                    self._stop_locked()
                    return "刚才脑子卡壳超时啦，你再说一遍试试。", {}, {"status": "TIMEOUT"}

                try:
                    line = line_q.get(timeout=min(remaining, 0.5))
                except queue.Empty:
                    continue

                if line is None:
                    rc = self._proc.poll() if self._proc else None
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
                elif on_text_delta is not None and ev_type in ("assistant", "delta", "content_block_delta", "message_delta", "text"):
                    chunk = ""
                    if isinstance(ev.get("text"), str):
                        chunk = ev["text"]
                    elif isinstance(ev.get("delta"), str):
                        chunk = ev["delta"]
                    elif isinstance(ev.get("delta"), dict) and isinstance(ev["delta"].get("text"), str):
                        chunk = ev["delta"]["text"]
                    elif isinstance(ev.get("message"), dict) and isinstance(ev["message"].get("content"), str):
                        chunk = ev["message"]["content"]
                    if chunk:
                        stream_acc += chunk
                        now_m = time.monotonic()
                        if now_m - last_emit_at >= 0.06:
                            partial = extract_partial_reply(stream_acc)
                            if partial and partial != last_emitted_reply:
                                last_emitted_reply = partial
                                last_emit_at = now_m
                                try:
                                    on_text_delta(partial)
                                except Exception:
                                    pass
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
            else:
                reply, ctrl = parse_companion_envelope(response_text)
            self._recent_turns.append((self._extract_user_excerpt(prompt_text), reply[:220]))
            if len(self._recent_turns) > 16:
                del self._recent_turns[:-16]
            return reply, ctrl, meta
