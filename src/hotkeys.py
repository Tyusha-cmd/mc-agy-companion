"""Win32 global hotkeys (Alt+V / Alt+X / Alt+C / Alt+P) via dedicated RegisterHotKey message loop."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import threading
from typing import Callable

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

MOD_ALT = 0x0001
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

VK_V = 0x56
VK_X = 0x58
VK_C = 0x43
VK_P = 0x50


class HotkeyManager:
    def __init__(self, callbacks: dict[str, Callable[[], None]]) -> None:
        """callbacks keys: 'toggle_mic', 'toggle_proactive', 'look_now', 'open_panel'."""
        self.callbacks = callbacks
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self.registered: dict[str, bool] = {}
        self._stop_requested = False

    def start(self, timeout: float = 3.0) -> dict[str, bool]:
        self._ready.clear()
        self._stop_requested = False
        self._thread = threading.Thread(target=self._run, name="mc-hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=timeout)
        return dict(self.registered)

    def stop(self) -> None:
        self._stop_requested = True
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _run(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        bindings = [
            (1, "toggle_mic", MOD_ALT | MOD_NOREPEAT, VK_V),
            (2, "toggle_proactive", MOD_ALT | MOD_NOREPEAT, VK_X),
            (3, "look_now", MOD_ALT | MOD_NOREPEAT, VK_C),
            (4, "open_panel", MOD_ALT | MOD_NOREPEAT, VK_P),
        ]
        id_to_name: dict[int, str] = {}
        for hid, name, mods, vk in bindings:
            ok = bool(user32.RegisterHotKey(None, hid, mods, vk))
            self.registered[name] = ok
            if ok:
                id_to_name[hid] = name
        self._ready.set()

        msg = wt.MSG()
        while not self._stop_requested:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            if msg.message == WM_HOTKEY:
                name = id_to_name.get(int(msg.wParam))
                if name and name in self.callbacks:
                    try:
                        self.callbacks[name]()
                    except Exception:
                        pass

        for hid in list(id_to_name.keys()):
            user32.UnregisterHotKey(None, hid)
