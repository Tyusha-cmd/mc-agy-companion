"""System tray icon and fallback menu using pystray."""

from __future__ import annotations

import threading
from typing import Callable

import pystray
from PIL import Image, ImageDraw


def make_status_image(state: str = "muted", size: int = 64) -> Image.Image:
    """Create a crisp Minecraft-inspired companion cube icon colored by state."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Background rounded badge
    accent = {
        "muted": (100, 116, 139),      # slate
        "listening": (34, 197, 94),    # emerald green
        "thinking": (234, 179, 8),     # gold
        "speaking": (56, 189, 248),    # sky blue
    }.get(state, (100, 116, 139))

    d.rounded_rectangle([2, 2, size - 3, size - 3], radius=12, fill=(24, 28, 36, 255), outline=(*accent, 255), width=4)
    # Grass-block top cap
    d.rectangle([14, 16, size - 15, 28], fill=(*accent, 255))
    # Dirt/stone body
    d.rectangle([14, 28, size - 15, size - 15], fill=(120, 88, 62, 255))
    # Cute companion eyes
    d.rectangle([22, 34, 28, 42], fill=(248, 250, 252, 255))
    d.rectangle([size - 29, 34, size - 23, 42], fill=(248, 250, 252, 255))
    d.rectangle([24, 36, 27, 41], fill=(15, 23, 42, 255))
    d.rectangle([size - 27, 36, size - 24, 41], fill=(15, 23, 42, 255))
    return img


class CompanionTray:
    def __init__(self, actions: dict[str, Callable[[], None]]) -> None:
        self.actions = actions
        self._icon: pystray.Icon | None = None
        self._thread: threading.Thread | None = None

    def _build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem("切换收音 (Alt+V)", lambda: self.actions["toggle_mic"]()),
            pystray.MenuItem("切换主动看屏 (Alt+X)", lambda: self.actions["toggle_proactive"]()),
            pystray.MenuItem("立刻看屏 / 打断 (Alt+C)", lambda: self.actions["look_now"]()),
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
