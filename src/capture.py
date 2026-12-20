"""Win32 foreground Minecraft window capture with privacy guard and frame-diff."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
from pathlib import Path
from typing import Tuple

import mss
import numpy as np
from PIL import Image

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]


class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


def _get_window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _get_process_name(hwnd: int) -> str:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wt.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def get_foreground_mc_window() -> Tuple[int | None, str, dict | None]:
    """Return (hwnd, title, monitor_rect_dict) if foreground window is Minecraft, else (None, title, None)."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None, "", None
    title = _get_window_title(hwnd)
    proc = _get_process_name(hwnd)
    t_low = title.lower()
    is_mc = ("minecraft" in t_low) or (
        proc == "javaw.exe"
        and bool(title)
        and "viaproxy" not in t_low
        and any(k in t_low for k in ("minecraft", "fabric", "neoforge", "forge", "quilt", "26.", "1.2", "1.1"))
    )
    if not is_mc:
        return None, title, None

    rect = RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return hwnd, title, None
    pt_tl = POINT(rect.left, rect.top)
    pt_br = POINT(rect.right, rect.bottom)
    user32.ClientToScreen(hwnd, ctypes.byref(pt_tl))
    user32.ClientToScreen(hwnd, ctypes.byref(pt_br))

    w = pt_br.x - pt_tl.x
    h = pt_br.y - pt_tl.y
    if w < 100 or h < 100:
        return hwnd, title, None
    return hwnd, title, {"left": pt_tl.x, "top": pt_tl.y, "width": w, "height": h}


class ScreenCapturer:
    def __init__(self, output_path: Path, max_dim: int = 1280) -> None:
        self.output_path = output_path
        self.max_dim = max_dim
        self._last_thumb: np.ndarray | None = None

    def is_mc_foreground(self) -> bool:
        hwnd, _, _ = get_foreground_mc_window()
        return hwnd is not None

    def capture(
        self,
        only_mc_foreground: bool = True,
        force: bool = False,
        max_dim_override: int | None = None,
        jpeg_quality: int = 80,
    ) -> tuple[Path | None, float, bool]:
        """Capture MC client area (or primary monitor if force=True).

        Returns (saved_path_or_None, diff_score_0_to_1, is_mc_foreground).
        """
        hwnd, _title, rect = get_foreground_mc_window()
        is_mc = hwnd is not None

        if only_mc_foreground and not is_mc and not force:
            return None, 0.0, False

        with mss.mss() as sct:
            fallback_mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            if rect is not None:
                virt = sct.monitors[0]
                left = max(rect["left"], virt["left"])
                top = max(rect["top"], virt["top"])
                right = min(rect["left"] + rect["width"], virt["left"] + virt["width"])
                bottom = min(rect["top"] + rect["height"], virt["top"] + virt["height"])
                if right > left and bottom > top:
                    region = {"left": left, "top": top, "width": right - left, "height": bottom - top}
                else:
                    region = fallback_mon
            else:
                region = fallback_mon
            raw = sct.grab(region)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

        # Frame diff on compact grayscale thumbnail
        thumb = np.asarray(img.convert("L").resize((64, 36)), dtype=np.float32) / 255.0
        if self._last_thumb is None or self._last_thumb.shape != thumb.shape:
            diff = 1.0
        else:
            diff = float(np.mean(np.abs(thumb - self._last_thumb)))
        self._last_thumb = thumb

        # Resize for fast vision token cost
        w, h = img.size
        cap_dim = max(320, min(1920, int(max_dim_override))) if max_dim_override else self.max_dim
        scale = min(1.0, cap_dim / float(max(w, h)))
        if scale < 1.0:
            img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)

        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.output_path.with_suffix(".tmp.jpg")
        q = max(45, min(95, int(jpeg_quality)))
        img.save(tmp, format="JPEG", quality=q, optimize=True)
        tmp.replace(self.output_path)
        return self.output_path, diff, is_mc
