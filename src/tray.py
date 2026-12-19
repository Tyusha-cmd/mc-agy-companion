"""System tray icon (uses assets/icon.png with crisp status dot badge) and fallback menu."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

import pystray
from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
ICON_PNG_PATH = ROOT_DIR / "assets" / "icon.png"

_BASE_ICON_CACHE: Image.Image | None = None


def _load_base_icon(size: int = 64) -> Image.Image:
    global _BASE_ICON_CACHE
    if ICON_PNG_PATH.exists():
        try:
            if _BASE_ICON_CACHE is None:
                _BASE_ICON_CACHE = Image.open(ICON_PNG_PATH).convert("RGBA")
            return _BASE_ICON_CACHE.resize((size, size), Image.Resampling.LANCZOS).copy()
        except Exception:
            pass
    # Fallback rounded badge if icon.png is missing
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([2, 2, size - 3, size - 3], radius=14, fill=(20, 26, 40, 255), outline=(56, 189, 248, 255), width=4)
    d.ellipse([size // 4, size // 4, size * 3 // 4, size * 3 // 4], fill=(52, 211, 153, 255))
    return img


def make_status_image(state: str = "muted", size: int = 64) -> Image.Image:
    """Return high-craft app icon with a crisp bottom-right live status dot badge."""
    img = _load_base_icon(size)
    d = ImageDraw.Draw(img)
    accent = {
        "muted": (100, 116, 139, 255),      # slate
        "listening": (34, 197, 94, 255),    # emerald green
        "thinking": (251, 191, 36, 255),    # warm gold
        "speaking": (56, 189, 248, 255),    # sky blue
    }.get(state, (100, 116, 139, 255))

    dot_d = max(16, int(size * 0.34))
    pad = max(1, int(size * 0.03))
    x1 = size - pad
    y1 = size - pad
    x0 = x1 - dot_d
    y0 = y1 - dot_d
    # Dark outer ring for sharp contrast over taskbar & icon artwork
    ring = max(2, int(size * 0.05))
    d.ellipse([x0 - ring, y0 - ring, x1 + ring, y1 + ring], fill=(15, 20, 32, 255))
    d.ellipse([x0, y0, x1, y1], fill=accent)
    return img


class CompanionTray:
    def __init__(self, actions: dict[str, Callable[[], None]]) -> None:
        self.actions = actions
        self._icon: pystray.Icon | None = None
        self._thread: threading.Thread | None = None

    def _build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem("打开独立控制面板 (Alt+P)", lambda: self.actions["open_panel"](), default=True),
            pystray.MenuItem("连接 / 断开实体伙伴", lambda: self.actions["toggle_bot"]()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("切换收音 (Alt+V)", lambda: self.actions["toggle_mic"]()),
            pystray.MenuItem("切换主动看屏 (Alt+X)", lambda: self.actions["toggle_proactive"]()),
            pystray.MenuItem("立刻看屏 / 打断 (Alt+C)", lambda: self.actions["look_now"]()),
            pystray.MenuItem("显示快捷键提示", lambda: self.actions["show_guide"]()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "主动频率",
                pystray.Menu(
                    pystray.MenuItem("高频 (20秒 · 默认)", lambda: self.actions["set_freq_high"]()),
                    pystray.MenuItem("中频 (60秒)", lambda: self.actions["set_freq_med"]()),
                    pystray.MenuItem("低频 (120秒)", lambda: self.actions["set_freq_low"]()),
                    pystray.MenuItem("关闭主动搭话", lambda: self.actions["set_freq_off"]()),
                ),
            ),
            pystray.MenuItem(
                "切换模型",
                pystray.Menu(
                    pystray.MenuItem("Helium (Medium)", lambda: self.actions["set_model_helium_med"]()),
                    pystray.MenuItem("Helium (High)", lambda: self.actions["set_model_helium_high"]()),
                    pystray.MenuItem("Hydrogen (Medium)", lambda: self.actions["set_model_hydrogen_med"]()),
                    pystray.MenuItem("Neon (Medium)", lambda: self.actions["set_model_neon_med"]()),
                ),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("打开配置文件", lambda: self.actions["open_config"]()),
            pystray.MenuItem("打开运行日志", lambda: self.actions["open_log"]()),
            pystray.MenuItem("重置对话记忆", lambda: self.actions["reset_session"]()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", lambda: self.actions["quit"]()),
        )

    def create(self, state: str = "muted") -> pystray.Icon:
        self._icon = pystray.Icon(
            "mc_agy_companion",
            make_status_image(state),
            "MC 26.2 AGY 陪玩搭子",
            menu=self._build_menu(),
        )
        return self._icon

    def start_background(self, state: str = "muted") -> None:
        if self._icon is None:
            self.create(state)
        assert self._icon is not None
        self._thread = threading.Thread(target=self._icon.run, name="mc-tray", daemon=True)
        self._thread.start()

    def set_state(self, state: str, tooltip: str | None = None) -> None:
        if self._icon is None:
            return
        try:
            self._icon.icon = make_status_image(state)
            if tooltip:
                self._icon.title = tooltip[:120]
        except Exception:
            pass

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None
