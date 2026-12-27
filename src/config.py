"""Persistent configuration (atomic save + validation), MC path auto-detection, model slug mapping."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT_DIR / "config.json"
_CONFIG_LOCK = threading.RLock()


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
    "mint_3d": "青柠学院",
    "sakura_3d": "樱猫卫衣",
    "starry_3d": "星穹魔女",
    "vanilla_2d": "原版 2D 皮肤",
}

COMPANION_MODES: dict[str, str] = {
    "follow": "陪玩跟随",
    "free": "自由陪伴",
    "base_keeper": "基地管家",
    "miner": "矿洞搭子",
    "builder": "建筑助手",
    "guard": "护卫模式",
}

VOICE_SFX_MODES: dict[str, str] = {
    "edge_tts": "Edge-TTS 语音",
    "animalese": "森语气泡音效",
    "silent": "纯字幕静音",
}

VOICE_TRIGGER_MODES: dict[str, str] = {
    "continuous": "持续收音",
    "wake_word": "唤醒词触发",
    "ptt": "按键说话 (PTT)",
}

PTT_KEYS: dict[str, str] = {
    "ralt": "右 Alt",
    "f8": "F8 键",
    "caps": "CapsLock",
    "xbutton1": "鼠标侧键1",
}

PANEL_THEMES: dict[str, str] = {
    "slate": "曜黑工作台",
    "sakura": "樱雾奶白",
    "nebula": "星夜曜紫",
    "mint": "星雾薄荷",
}

QUOTA_SAVER_MODES: dict[str, str] = {
    "balanced": "均衡省流",
    "eco": "极限省流",
    "max": "全开体验",
}

SCENE_PRESETS: dict[str, dict[str, Any]] = {
    "co_op": {
        "label": "日常开黑",
        "desc": "均衡陪玩、自动护卫与省流看屏",
        "values": {
            "companion_mode": "follow",
            "vision_mode": "smart",
            "quota_saver_mode": "balanced",
            "proactive_enabled": True,
            "proactive_interval_sec": 25,
            "local_event_chatter": True,
            "bot_guard_enabled": True,
            "survival_reflexes": True,
            "voice_sfx_mode": "edge_tts",
        },
    },
    "quota_eco": {
        "label": "极致省额",
        "desc": "不看屏 + 持久轻量副脑 + 本地播报",
        "values": {
            "companion_mode": "follow",
            "vision_mode": "off",
            "quota_saver_mode": "eco",
            "proactive_enabled": True,
            "proactive_interval_sec": 90,
            "local_event_chatter": True,
            "bot_guard_enabled": True,
            "survival_reflexes": True,
            "voice_sfx_mode": "animalese",
        },
    },
    "architect": {
        "label": "生电建造",
        "desc": "精准还原投影、暂停自动打怪防干扰",
        "values": {
            "companion_mode": "builder",
            "vision_mode": "smart",
            "quota_saver_mode": "balanced",
            "build_mode": "precise",
            "bot_guard_enabled": False,
            "proactive_enabled": True,
            "proactive_interval_sec": 45,
        },
    },
    "cave_miner": {
        "label": "矿洞探险",
        "desc": "自动插火把 + 深暗避险 + 水桶防摔 + 全怪护卫",
        "values": {
            "companion_mode": "miner",
            "vision_mode": "smart",
            "quota_saver_mode": "balanced",
            "bot_guard_enabled": True,
            "bot_auto_torch": True,
            "survival_reflexes": True,
            "proactive_enabled": True,
            "proactive_interval_sec": 35,
        },
    },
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


def clamp_port(val: Any, default: int) -> int:
    try:
        p = int(val)
        return p if 1 <= p <= 65535 else default
    except Exception:
        return default


def resolve_model_slug(base_model: str, effort: str) -> str:
    canonical = MODEL_ALIASES.get(str(base_model).lower().strip(), str(base_model).strip())
    for suf in ("-xhigh", "-high", "-medium", "-low"):
        if canonical.endswith(suf):
            canonical = canonical[: -len(suf)]
            break
    allowed = SUPPORTED_EFFORTS.get(canonical, ("low", "medium", "high"))
    eff = str(effort).lower().strip()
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
    voice_sfx_mode: str = "edge_tts"  # "edge_tts" | "animalese" | "silent"
    tts_rate: str = "+8%"
    chat_prefix: str = ""
    only_capture_when_mc_foreground: bool = True
    mc_log_path: str = ""
    use_json_schema: bool = False
    vision_mode: str = "smart"  # "smart" | "always" | "off"
    quota_saver_mode: str = "balanced"  # "balanced" | "eco" | "max"
    active_preset: str = "co_op"
    auto_compact_turns: int = 36
    bilibili_cookie: str = ""
    local_event_chatter: bool = True
    panel_port: int = 8780
    open_panel_on_start: bool = True
    hud_enabled: bool = True
    # v4.0: Companion mode & tactical survival reflexes
    companion_mode: str = "follow"  # "follow" | "base_keeper" | "miner" | "builder" | "guard"
    survival_reflexes: bool = True
    # In-game MC 26.2 Bot & ViaProxy bridge (zero extra items)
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
    skin_variant: str = "mint_3d"  # "mint_3d" | "starry_3d" | "vanilla_2d"
    cpm_emotes_enabled: bool = True
    build_mode: str = "precise"  # "precise" | "survival"
    build_consume_materials: bool = True
    build_step_delay_ms: int = 120
    # v6.0: Helium closed-loop agent, voice wake-word/PTT, corpse recovery & theme
    agent_loop_enabled: bool = True
    agent_loop_max_steps: int = 3
    voice_trigger_mode: str = "continuous"  # "continuous" | "wake_word" | "ptt"
    wake_words: str = "晓伊,小伊,小艺,xiaoyi"
    ptt_key: str = "ralt"  # "ralt" | "f8" | "caps" | "xbutton1"
    auto_corpse_run: bool = False
    autonomous_life: bool = True
    panel_theme: str = "slate"  # "slate" | "sakura" | "nebula" | "mint"
    fallback_enabled: bool = False
    fallback_order: list[str] = field(default_factory=lambda: ["deepseek", "glm", "gemini", "custom"])
    fallback_providers: dict[str, dict[str, Any]] = field(default_factory=default_fallback_providers)


def resolve_mc_instance_from_config(cfg: CompanionConfig) -> Path:
    if cfg.mc_log_path:
        p = Path(cfg.mc_log_path)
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
    raw_cookie = str(data.get("bilibili_cookie") or "")
    data["has_bilibili_cookie"] = bool(raw_cookie)
    data["bilibili_cookie_masked"] = mask_secret(raw_cookie)
    data["bilibili_cookie"] = ""
    return data


def _validate_merged_dict(merged: dict[str, Any]) -> dict[str, Any]:
    if not str(merged.get("mc_log_path") or "").strip():
        merged["mc_log_path"] = detect_default_mc_log_path()

    m = str(merged.get("model") or "gemini-helium")
    for suf in ("-xhigh", "-high", "-medium", "-low"):
        if m.endswith(suf):
            m = m[: -len(suf)]
            break
    canonical_model = MODEL_ALIASES.get(m.lower().strip(), m.strip())
    if canonical_model not in MODEL_LABELS:
        canonical_model = "gemini-helium"
    merged["model"] = canonical_model

    allowed_efforts = SUPPORTED_EFFORTS.get(canonical_model, ("low", "medium", "high"))
    eff = str(merged.get("effort") or "medium").lower().strip()
    if eff not in allowed_efforts:
        eff = "high" if eff == "xhigh" and "high" in allowed_efforts else "medium"
    merged["effort"] = eff

    persona = str(merged.get("persona") or "lively").lower().strip()
    merged["persona"] = persona if persona in PERSONA_LABELS else "lively"

    v_sfx = str(merged.get("voice_sfx_mode") or "edge_tts").lower().strip()
    merged["voice_sfx_mode"] = v_sfx if v_sfx in VOICE_SFX_MODES else "edge_tts"

    cm = str(merged.get("companion_mode") or "follow").lower().strip()
    merged["companion_mode"] = cm if cm in COMPANION_MODES else "follow"

    merged["survival_reflexes"] = bool(merged.get("survival_reflexes", True))

    qs = str(merged.get("quota_saver_mode") or "balanced").lower().strip()
    merged["quota_saver_mode"] = qs if qs in QUOTA_SAVER_MODES else "balanced"

    ap = str(merged.get("active_preset") or "co_op").lower().strip()
    merged["active_preset"] = ap if ap in SCENE_PRESETS else "co_op"

    try:
        merged["auto_compact_turns"] = max(12, min(80, int(merged.get("auto_compact_turns", 36))))
    except Exception:
        merged["auto_compact_turns"] = 36

    merged["bilibili_cookie"] = str(merged.get("bilibili_cookie") or "").replace("\r", "").replace("\n", "").strip()

    try:
        merged["proactive_interval_sec"] = max(15, min(300, int(merged.get("proactive_interval_sec", 20))))
    except Exception:
        merged["proactive_interval_sec"] = 20
    try:
        diff = float(merged.get("proactive_diff_threshold", 0.06))
        merged["proactive_diff_threshold"] = max(0.01, min(0.5, diff))
    except Exception:
        merged["proactive_diff_threshold"] = 0.06

    merged["panel_port"] = clamp_port(merged.get("panel_port"), 8780)
    merged["bot_port"] = clamp_port(merged.get("bot_port"), 25565)
    merged["bot_api_port"] = clamp_port(merged.get("bot_api_port"), 8781)
    merged["bot_bridge_port"] = clamp_port(merged.get("bot_bridge_port"), 25566)

    vm = str(merged.get("vision_mode") or "smart").lower().strip()
    merged["vision_mode"] = vm if vm in VISION_MODES else "smart"

    sv = str(merged.get("skin_variant") or "mint_3d").strip()
    if sv in SKIN_VARIANTS or (sv.startswith("custom:") and 2 <= len(sv[7:]) <= 40):
        merged["skin_variant"] = sv
    else:
        merged["skin_variant"] = "mint_3d"

    bm = str(merged.get("build_mode") or "precise").lower().strip()
    merged["build_mode"] = bm if bm in ("precise", "survival") else "precise"

    try:
        merged["build_step_delay_ms"] = max(40, min(600, int(merged.get("build_step_delay_ms", 120))))
    except Exception:
        merged["build_step_delay_ms"] = 120

    merged["agent_loop_enabled"] = bool(merged.get("agent_loop_enabled", True))
    try:
        merged["agent_loop_max_steps"] = max(1, min(5, int(merged.get("agent_loop_max_steps", 3))))
    except Exception:
        merged["agent_loop_max_steps"] = 3

    vt = str(merged.get("voice_trigger_mode") or "continuous").lower().strip()
    merged["voice_trigger_mode"] = vt if vt in VOICE_TRIGGER_MODES else "continuous"
    merged["wake_words"] = str(merged.get("wake_words") or "晓伊,小伊,小艺,xiaoyi").strip()[:160]
    pk = str(merged.get("ptt_key") or "ralt").lower().strip()
    merged["ptt_key"] = pk if pk in PTT_KEYS else "ralt"
    merged["auto_corpse_run"] = bool(merged.get("auto_corpse_run", False))
    merged["autonomous_life"] = bool(merged.get("autonomous_life", True))
    pt = str(merged.get("panel_theme") or "slate").lower().strip()
    merged["panel_theme"] = pt if pt in PANEL_THEMES else "slate"

    br = str(merged.get("bot_bridge_mode") or "viaproxy").lower().strip()
    merged["bot_bridge_mode"] = br if br in ("viaproxy", "direct") else "viaproxy"

    if not isinstance(merged.get("fallback_order"), list) or not merged["fallback_order"]:
        merged["fallback_order"] = ["deepseek", "glm", "gemini", "custom"]
    else:
        merged["fallback_order"] = [str(x) for x in merged["fallback_order"] if isinstance(x, str)]
    merged["fallback_providers"] = _merge_fallback_providers(merged.get("fallback_providers"))
    return merged


def load_config(path: Path | None = None) -> CompanionConfig:
    target = Path(path) if path is not None else CONFIG_PATH
    with _CONFIG_LOCK:
        if not target.exists():
            cfg = CompanionConfig(mc_log_path=detect_default_mc_log_path())
            save_config(cfg, path=target)
            return cfg
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("config JSON must be an object")
            defaults = asdict(CompanionConfig())
            merged = {k: raw.get(k, v) for k, v in defaults.items()}
            merged = _validate_merged_dict(merged)
            return CompanionConfig(**merged)
        except Exception:
            # Preserve unreadable/corrupt file as .corrupt.bak before writing defaults
            try:
                if target.exists():
                    shutil.copy2(target, target.with_suffix(".corrupt.bak"))
            except Exception:
                pass
            cfg = CompanionConfig(mc_log_path=detect_default_mc_log_path())
            save_config(cfg, path=target)
            return cfg


def save_config(cfg: CompanionConfig, path: Path | None = None) -> None:
    target = Path(path) if path is not None else CONFIG_PATH
    with _CONFIG_LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        # Validate before saving so invalid in-memory states don't persist
        validated = _validate_merged_dict(asdict(cfg))
        payload = json.dumps(validated, ensure_ascii=False, indent=2)
        if target.exists():
            try:
                shutil.copy2(target, target.with_suffix(".bak"))
            except Exception:
                pass
        fd, tmp_name = tempfile.mkstemp(prefix=".cfg_", suffix=".tmp", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, target)
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
