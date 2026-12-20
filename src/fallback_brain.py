"""Pure-stdlib OpenAI-compatible fallback LLM client (only used when AGY CLI fails / hits quota)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from agy_brain import parse_companion_envelope


def _is_valid_http_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
        return parsed.scheme in ("http", "https") and bool(parsed.hostname)
    except Exception:
        return False


def _is_local_endpoint(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
        if parsed.scheme not in ("http", "https"):
            return False
        host = (parsed.hostname or "").lower()
        return host in ("127.0.0.1", "localhost", "::1")
    except Exception:
        return False


def _chat_endpoint(base_url: str) -> str:
    clean = (base_url or "").strip().rstrip("/")
    if not _is_valid_http_url(clean):
        raise ValueError(f"非法 API Base URL（仅允许 http/https）: {base_url}")
    if clean.endswith("/chat/completions"):
        return clean
    return f"{clean}/chat/completions"


def parse_full_envelope(raw_text: str) -> tuple[str, dict[str, Any], dict[str, Any], str]:
    """Parse {reply, control, bot_action, emote} JSON from model output with prose fallback."""
    txt = (raw_text or "").strip()
    if not txt:
        return "", {}, {}, ""
    reply, ctrl = parse_companion_envelope(txt)
    bot_action: dict[str, Any] = {}
    emote = ""
    candidates = [txt]
    if "```" in txt:
        parts = txt.split("```")
        for p in parts:
            s = p.strip()
            if s.startswith("json"):
                s = s[4:].strip()
            if s.startswith("{") and s.endswith("}"):
                candidates.insert(0, s)
    # Also scan outermost {...} embedded in prose
    first_b = txt.find("{")
    last_b = txt.rfind("}")
    if 0 <= first_b < last_b:
        candidates.append(txt[first_b : last_b + 1])

    for c in candidates:
        try:
            obj = json.loads(c)
        except Exception:
            continue
        if isinstance(obj, dict):
            if isinstance(obj.get("bot_action"), dict):
                bot_action = obj["bot_action"]
            if isinstance(obj.get("emote"), str):
                emote = obj["emote"].strip().lower()
            break
    return reply, ctrl, bot_action, emote


def extract_memory_add(raw_text: str) -> list[dict[str, Any]]:
    """Extract optional memory_add array from raw JSON envelope without changing parse_full_envelope tuple."""
    txt = (raw_text or "").strip()
    if not txt or "memory_add" not in txt:
        return []
    candidates = [txt]
    if "```" in txt:
        for p in txt.split("```"):
            s = p.strip()
            if s.startswith("json"):
                s = s[4:].strip()
            if s.startswith("{") and s.endswith("}"):
                candidates.insert(0, s)
    first_b = txt.find("{")
    last_b = txt.rfind("}")
    if 0 <= first_b < last_b:
        candidates.append(txt[first_b : last_b + 1])
    for c in candidates:
        try:
            obj = json.loads(c)
        except Exception:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("memory_add"), list):
            out: list[dict[str, Any]] = []
            for it in obj["memory_add"][:6]:
                if isinstance(it, dict) and str(it.get("text") or "").strip():
                    out.append({"text": str(it["text"]).strip(), "tag": str(it.get("tag") or "记忆").strip()})
            return out
    return []


class FallbackBrain:
    @staticmethod
    def _post_chat(
        base_url: str,
        model: str,
        api_key: str,
        messages: list[dict[str, str]],
        timeout_sec: float = 25.0,
        max_tokens: int = 320,
        temperature: float = 0.7,
    ) -> tuple[str, dict[str, Any]]:
        url = _chat_endpoint(base_url)
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "mc-agy-companion/4.0",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        choices = data.get("choices") or []
        content = ""
        if choices:
            msg = choices[0].get("message") or {}
            content = str(msg.get("content") or "")
        return content, data.get("usage") or {}

    @classmethod
    def ask(
        cls,
        prompt_text: str,
        system_prompt: str,
        providers_cfg: dict[str, dict[str, Any]],
        order: list[str] | None = None,
        timeout_sec: float = 25.0,
    ) -> tuple[str, dict[str, Any], dict[str, Any], str, dict[str, Any]]:
        seq = order or list(providers_cfg.keys())
        last_err = "no enabled fallback provider"
        for key in seq:
            p = providers_cfg.get(key)
            if not isinstance(p, dict) or not p.get("enabled"):
                continue
            base_url = str(p.get("base_url") or "").strip()
            model = str(p.get("model") or "").strip()
            api_key = str(p.get("api_key") or "").strip()
            if not base_url or not model or not _is_valid_http_url(base_url):
                continue
            if not api_key and not _is_local_endpoint(base_url):
                continue

            t0 = time.perf_counter()
            try:
                content, usage = cls._post_chat(
                    base_url=base_url,
                    model=model,
                    api_key=api_key,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt_text},
                    ],
                    timeout_sec=timeout_sec,
                    max_tokens=320,
                )
                dt = time.perf_counter() - t0
                reply, ctrl, bot_action, emote = parse_full_envelope(content)
                return reply, ctrl, bot_action, emote, {
                    "status": "SUCCESS",
                    "engine": f"fallback:{key}",
                    "provider_label": str(p.get("label") or key),
                    "model": model,
                    "duration_sec": round(dt, 2),
                    "usage": usage,
                }
            except urllib.error.HTTPError as e:
                body = ""
                try:
                    body = e.read().decode("utf-8", errors="replace")[:180]
                except Exception:
                    pass
                last_err = f"{key} HTTP {e.code}: {body or e.reason}"
            except Exception as e:
                last_err = f"{key}: {e}"

        return "", {}, {}, "", {"status": "ERROR", "engine": "fallback", "error": last_err}

    @classmethod
    def speed_test(cls, provider_cfg: dict[str, Any], timeout_sec: float = 12.0) -> dict[str, Any]:
        base_url = str(provider_cfg.get("base_url") or "").strip()
        model = str(provider_cfg.get("model") or "").strip()
        api_key = str(provider_cfg.get("api_key") or "").strip()
        if not base_url or not model:
            return {"ok": False, "latency_ms": None, "model": model, "error": "请填写 Base URL 和模型名"}
        if not _is_valid_http_url(base_url):
            return {"ok": False, "latency_ms": None, "model": model, "error": "仅支持 http:// 或 https:// 地址"}
        if not api_key and not _is_local_endpoint(base_url):
            return {"ok": False, "latency_ms": None, "model": model, "error": "请先填写 API Key"}

        t0 = time.perf_counter()
        try:
            text, _ = cls._post_chat(
                base_url=base_url,
                model=model,
                api_key=api_key,
                messages=[{"role": "user", "content": "回复OK"}],
                timeout_sec=timeout_sec,
                max_tokens=32,
                temperature=0.0,
            )
            ms = int(round((time.perf_counter() - t0) * 1000))
            return {"ok": True, "latency_ms": ms, "model": model, "sample": text.strip()[:24], "error": ""}
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="replace")[:160]
            except Exception:
                pass
            return {"ok": False, "latency_ms": None, "model": model, "error": f"HTTP {e.code}: {body or e.reason}"}
        except Exception as e:
            return {"ok": False, "latency_ms": None, "model": model, "error": str(e)[:160]}
