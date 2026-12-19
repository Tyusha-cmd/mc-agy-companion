"""Persistent configuration, MC path auto-detection, model slug mapping, and NL aliases."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT_DIR / "config.json"


def detect_default_mc_instance() -> Path:
    """Auto-detect the newest CurseForge Minecraft instance, falling back to %APPDATA%\\.minecraft."""
    cf_instances = Path.home() / "curseforge" / "minecraft" / "Instances"
    if cf_instances.exists():
        candidates: list[tuple[float, Path]] = []
        for d in cf_instances.iterdir():
            if not d.is_dir():
                continue
            log_p = d / "logs" / "latest.log"
            mods_p = d / "mods"
            if log_p.exists():
                candidates.append((log_p.stat().st_mtime, d))
            elif mods_p.exists():
                candidates.append((d.stat().st_mtime, d))
        if candidates:
            candidates.sort(key=lambda item: item[0], reverse=True)
            return candidates[0][1]
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        return Path(appdata) / ".minecraft"
    return Path.home() / ".minecraft"


def detect_default_mc_log_path() -> str:
    return str(detect_default_mc_instance() / "logs" / "latest.log")


# Exact base model prefixes verified from `agy models` (agy 1.6.1)
MODEL_ALIASES: dict[str, str] = {
    "helium": "gemini-helium",
    "gemini-helium": "gemini-helium",
    "氢": "gemini-4-hydrogen",
    "hydrogen": "gemini-4-hydrogen",
    "gemini-4-hydrogen": "gemini-4-hydrogen",
    "neon": "gemini-4-neon",
    "gemini-4-neon": "gemini-4-neon",
    "carbon": "gemini-4-carbon",
    "gemini-4-carbon": "gemini-4-carbon",
}

MODEL_LABELS: dict[str, str] = {
    "gemini-helium": "Helium",
    "gemini-4-hydrogen": "Hydrogen",
    "gemini-4-neon": "Neon",
    "gemini-4-carbon": "Carbon",
}

SUPPORTED_EFFORTS: dict[str, tuple[str, ...]] = {
    "gemini-helium": ("low", "medium", "high", "xhigh"),
    "gemini-4-hydrogen": ("low", "medium", "high", "xhigh"),
    "gemini-4-neon": ("low", "medium", "high", "xhigh"),
    "gemini-4-carbon": ("low", "medium", "high"),
}

EFFORT_LABELS: dict[str, str] = {
    "low": "Low",
    "medium": "Med",
    "high": "High",
    "xhigh": "XHigh",
}

PERSONA_LABELS: dict[str, str] = {
    "lively": "活泼搭子",
    "gentle": "温柔姐姐",
    "pro": "冷静生电",
}

VOICE_ALIASES: dict[str, str] = {
    "xiaoyi": "zh-CN-XiaoyiNeural",
    "小艺": "zh-CN-XiaoyiNeural",
    "活泼": "zh-CN-XiaoyiNeural",
    "xiaoxiao": "zh-CN-XiaoxiaoNeural",
    "晓晓": "zh-CN-XiaoxiaoNeural",
    "温柔": "zh-CN-XiaoxiaoNeural",
    "xiaohan": "zh-CN-XiaohanNeural",
    "晓涵": "zh-CN-XiaohanNeural",
    "冷静": "zh-CN-XiaohanNeural",
    "干练": "zh-CN-XiaohanNeural",
    "yunxi": "zh-CN-YunxiNeural",
    "云希": "zh-CN-YunxiNeural",
    "男声": "zh-CN-YunxiNeural",
    "zh-cn-xiaoyineural": "zh-CN-XiaoyiNeural",
    "zh-cn-xiaoxiaoneural": "zh-CN-XiaoxiaoNeural",
    "zh-cn-xiaohanneural": "zh-CN-XiaohanNeural",
    "zh-cn-yunxineural": "zh-CN-YunxiNeural",
}

VOICE_LABELS: dict[str, str] = {
    "zh-CN-XiaoyiNeural": "晓伊(活泼女声)",
    "zh-CN-XiaoxiaoNeural": "晓晓(温柔女声)",
    "zh-CN-XiaohanNeural": "晓涵(干练女声)",
    "zh-CN-YunxiNeural": "云希(阳光男声)",
}

FREQ_ALIASES: dict[str, int] = {
    "高频": 20,
    "话多": 20,
    "中频": 60,
    "正常": 60,
    "默认": 60,
    "低频": 120,
    "安静": 120,
}

VISION_MODES: dict[str, str] = {
    "smart": "智能省流",
    "always": "始终看屏",
    "off": "关闭看屏",
}

VISION_MODE_ALIASES: dict[str, str] = {
    "smart": "smart",
    "auto": "smart",
    "智能": "smart",
    "省流": "smart",
    "always": "always",
    "on": "always",
    "始终": "always",
    "一直看屏": "always",
    "开启": "always",
    "off": "off",
    "关闭": "off",
    "不看屏": "off",
}

SKIN_VARIANTS: dict[str, str] = {
    "mint_3d": "3D 薄荷少女",
    "starry_3d": "3D 星空裙",
    "vanilla_2d": "原版 2D 皮肤",
}


def default_fallback_providers() -> dict[str, dict[str, Any]]:
    return {
        "deepseek": {
            "label": "DeepSeek",
            "enabled": False,
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key": "",
        },
        "glm": {
            "label": "智谱 GLM",
            "enabled": False,
            "base_url": "https://open.bigmodel.cn/api/paas/v4",
            "model": "glm-4-flash",
            "api_key": "",
        },
        "gemini": {
            "label": "Gemini API",
            "enabled": False,
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
            "model": "gemini-2.5-flash",
            "api_key": "",
        },
        "custom": {
            "label": "自定义 / Ollama",
            "enabled": False,
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "qwen2.5:7b",
            "api_key": "",
        },
    }


def _merge_fallback_providers(raw: Any) -> dict[str, dict[str, Any]]:
    merged = default_fallback_providers()
    if not isinstance(raw, dict):
        return merged
    for key, default_cfg in merged.items():
        val = raw.get(key)
        if isinstance(val, dict):
            for field_name in ("label", "enabled", "base_url", "model", "api_key"):
                if field_name in val and val[field_name] is not None:
                    default_cfg[field_name] = val[field_name]
    return merged


def resolve_model_slug(base_model: str, effort: str) -> str:
    """Resolve (base_model, effort) into exact `agy models` slug (e.g. gemini-helium-medium)."""
    canonical = MODEL_ALIASES.get(base_model.lower().strip(), base_model.strip())
    for suf in ("-xhigh", "-high", "-medium", "-low"):
        if canonical.endswith(suf):
            canonical = canonical[: -len(suf)]
            break
    allowed = SUPPORTED_EFFORTS.get(canonical, ("low", "medium", "high"))
    eff = effort.lower().strip()
    if eff not in allowed:
        eff = "high" if eff == "xhigh" and "high" in allowed else "medium"
    return f"{canonical}-{eff}"


@dataclass
class CompanionConfig:
    start_muted: bool = True
    proactive_enabled: bool = True
    proactive_interval_sec: int = 20
    proactive_diff_threshold: float = 0.06
    model: str = "gemini-helium"
    effort: str = "medium"
    persona: str = "lively"
    voice: str = "zh-CN-XiaoyiNeural"
    tts_rate: str = "+8%"
    chat_prefix: str = ""
    only_capture_when_mc_foreground: bool = True
    mc_log_path: str = ""
    use_json_schema: bool = False
    # v2.0: Smart vision & 0ms local event chatter
    vision_mode: str = "smart"  # "smart" | "always" | "off"
    local_event_chatter: bool = True
    # v2.0: Desktop Control Panel & HUD
    panel_port: int = 8780
    open_panel_on_start: bool = True
    hud_enabled: bool = True
    # v2.0: In-game MC 26.2 Bot & ViaProxy bridge (zero extra items)
    bot_enabled: bool = False
    bot_host: str = "127.0.0.1"
    bot_port: int = 25565
    bot_api_port: int = 8781
    bot_username: str = "Xiaoyi"
    bot_owner: str = ""
    bot_bridge_mode: str = "viaproxy"  # "viaproxy" | "direct"
    bot_bridge_port: int = 25566
    bot_target_version: str = "26.2"
    bot_guard_enabled: bool = True
    bot_auto_torch: bool = True
    bot_auto_sleep: bool = True
    bot_auto_eat: bool = True
    bot_chat_reply: bool = True
    # v2.0: CPM 3D skin & emote sync
    skin_variant: str = "mint_3d"  # "mint_3d" | "starry_3d" | "vanilla_2d"
    cpm_emotes_enabled: bool = True
    # v3.0: Blueprint & schematic builder
    build_mode: str = "precise"  # "precise" | "survival"
    build_consume_materials: bool = True
    build_step_delay_ms: int = 120
    # v2.0: Optional fallback API chain (only when AGY CLI fails / hits quota)
    fallback_enabled: bool = False
    fallback_order: list[str] = field(default_factory=lambda: ["deepseek", "glm", "gemini", "custom"])
    fallback_providers: dict[str, dict[str, Any]] = field(default_factory=default_fallback_providers)


def resolve_mc_instance_from_config(cfg: CompanionConfig) -> Path:
    """Derive MC instance root from cfg.mc_log_path if valid, else auto-detect."""
    if cfg.mc_log_path:
        p = Path(cfg.mc_log_path)
        # .../Instances/<Name>/logs/latest.log
        if p.parent.name.lower() == "logs" and p.parent.parent.exists():
            return p.parent.parent
    return detect_default_mc_instance()


def mask_secret(val: str) -> str:
    s = str(val or "")
    if not s:
        return ""
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:3]}{'*' * min(10, len(s) - 7)}{s[-4:]}"


def config_to_public_dict(cfg: CompanionConfig) -> dict[str, Any]:
    """Serialize config with API keys masked for browser control panel."""
    data = asdict(cfg)
    providers = {}
    for k, v in (data.get("fallback_providers") or {}).items():
        item = dict(v)
        raw_key = str(item.get("api_key") or "")
        item["has_key"] = bool(raw_key)
        item["api_key_masked"] = mask_secret(raw_key)
        item["api_key"] = ""
        providers[k] = item
    data["fallback_providers"] = providers
    return data


def load_config() -> CompanionConfig:
    if not CONFIG_PATH.exists():
        cfg = CompanionConfig(mc_log_path=detect_default_mc_log_path())
        save_config(cfg)
        return cfg
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        defaults = asdict(CompanionConfig())
        merged = {k: raw.get(k, v) for k, v in defaults.items()}
        if not str(merged.get("mc_log_path") or "").strip():
            merged["mc_log_path"] = detect_default_mc_log_path()
        m = str(merged["model"])
        for suf in ("-xhigh", "-high", "-medium", "-low"):
            if m.endswith(suf):
                m = m[: -len(suf)]
                break
        merged["model"] = MODEL_ALIASES.get(m.lower(), m)
        if str(merged.get("vision_mode") or "").lower() not in VISION_MODES:
            merged["vision_mode"] = "smart"
        else:
            merged["vision_mode"] = str(merged["vision_mode"]).lower()
        if str(merged.get("skin_variant") or "") not in SKIN_VARIANTS:
            merged["skin_variant"] = "mint_3d"
        if str(merged.get("build_mode") or "").lower() not in ("precise", "survival"):
            merged["build_mode"] = "precise"
        else:
            merged["build_mode"] = str(merged["build_mode"]).lower()
        try:
            merged["build_step_delay_ms"] = max(40, min(600, int(merged.get("build_step_delay_ms", 120))))
        except Exception:
            merged["build_step_delay_ms"] = 120
        if str(merged.get("bot_bridge_mode") or "").lower() not in ("viaproxy", "direct"):
            merged["bot_bridge_mode"] = "viaproxy"
        else:
            merged["bot_bridge_mode"] = str(merged["bot_bridge_mode"]).lower()
        if not isinstance(merged.get("fallback_order"), list) or not merged["fallback_order"]:
            merged["fallback_order"] = ["deepseek", "glm", "gemini", "custom"]
        merged["fallback_providers"] = _merge_fallback_providers(merged.get("fallback_providers"))
        return CompanionConfig(**merged)
    except Exception:
        cfg = CompanionConfig(mc_log_path=detect_default_mc_log_path())
        save_config(cfg)
        return cfg


def save_config(cfg: CompanionConfig) -> None:
    CONFIG_PATH.write_text(
        json.dumps(asdict(cfg), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
