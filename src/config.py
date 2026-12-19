"""Persistent configuration, MC path auto-detection, model slug mapping, and NL aliases."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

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
