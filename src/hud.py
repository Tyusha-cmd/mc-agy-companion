"""AAA Win32 UpdateLayeredWindow per-pixel alpha glassmorphic overlay HUD.

Uses 3 independent click-through topmost layered popup windows:
  1. Top-right Status Capsule (breathing orb / thinking dots / audio equalizer + micro-chips)
  2. Top-center Floating Toast (fade + vertical slide)
  3. Bottom RPG-style Dialogue Subtitle Card (glowing companion avatar, speaker badge, keycap hint)

Rendered at 2x supersampling in Pillow RGBA with real Gaussian drop shadows and
uploaded via premultiplied BGRA to Win32 UpdateLayeredWindow (zero jagged edges,
zero focus stealing, zero mouse blocking).
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import math
import queue
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ---------------- Win32 constants & ctypes prototypes ----------------

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080

SW_SHOWNOACTIVATE = 4
SW_HIDE = 0
HWND_TOPMOST = wt.HWND(-1)
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002

ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
DIB_RGB_COLORS = 0
BI_RGB = 0

WM_DESTROY = 0x0002
WM_TIMER = 0x0113
WM_QUIT = 0x0012
TIMER_ID = 1
TIMER_MS = 33  # ~30 FPS smooth animation

SM_CXSCREEN = 0
SM_CYSCREEN = 1

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wt.LONG), ("cy", wt.LONG)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", wt.LONG),
        ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HICON),
    ]


# Explicit 64-bit safe argtypes/restypes
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE

user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t

user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wt.ATOM

user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
]
user32.CreateWindowExW.restype = wt.HWND

user32.DestroyWindow.argtypes = [wt.HWND]
user32.DestroyWindow.restype = wt.BOOL

user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindow.restype = wt.BOOL

user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.SetWindowPos.restype = wt.BOOL

user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t

user32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]
user32.KillTimer.restype = wt.BOOL

user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC

user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.ReleaseDC.restype = ctypes.c_int

user32.UpdateLayeredWindow.argtypes = [
    wt.HWND, wt.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
    wt.HDC, ctypes.POINTER(POINT), wt.COLORREF,
    ctypes.POINTER(BLENDFUNCTION), wt.DWORD,
]
user32.UpdateLayeredWindow.restype = wt.BOOL

gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC

gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.DeleteDC.restype = wt.BOOL

gdi32.CreateDIBSection.argtypes = [
    wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT,
    ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD,
]
gdi32.CreateDIBSection.restype = wt.HBITMAP

gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ

gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteObject.restype = wt.BOOL

_WND_CLASS_NAME = "MC_AGY_GlassOverlay_v2"
_CLASS_REGISTERED = False


def _enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


# ---------------- Fonts & Color helpers ----------------

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def _load_font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    key = ("bold" if bold else "reg", size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    candidates = (
        [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\simhei.ttf"]
        if bold
        else [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\simhei.ttf"]
    )
    font: ImageFont.FreeTypeFont | None = None
    for path in candidates:
        if Path(path).exists():
            try:
                font = ImageFont.truetype(path, size=size)
                break
            except Exception:
                continue
    if font is None:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def _hex_rgb(hx: str) -> tuple[int, int, int]:
    h = (hx or "").lstrip("#")
    if len(h) != 6:
        return (56, 189, 248)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except Exception:
        return (56, 189, 248)


def _rgba(hx: str, alpha: int) -> tuple[int, int, int, int]:
    r, g, b = _hex_rgb(hx)
    return (r, g, b, max(0, min(255, int(alpha))))


def _text_width(font: ImageFont.FreeTypeFont, text: str) -> float:
    try:
        return float(font.getlength(text))
    except Exception:
        box = font.getbbox(text)
        return float(box[2] - box[0])


def _wrap_cjk_text(text: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    """Smooth CJK/mixed-language character wrapping respecting exact glyph widths."""
    lines: list[str] = []
    for para in (text or "").splitlines() or [""]:
        if not para:
            lines.append("")
            continue
        cur = ""
        for ch in para:
            cand = cur + ch
            if cur and _text_width(font, cand) > max_w:
                lines.append(cur)
                cur = ch
            else:
                cur = cand
        if cur:
            lines.append(cur)
    return lines or [""]


# ---------------- 2x Supersampled Glassmorphic Renderers ----------------

SS = 2  # 2x supersampling for silky anti-aliased rounded borders & gradients
SHADOW_PAD = 16  # transparent shadow halo padding around card (1x px)


def _make_glass_card(
    card_w: int,
    card_h: int,
    radius: int,
    accent_hex: str,
    pad: int = SHADOW_PAD,
    rim_alpha: int = 115,
    top_rgb: tuple[int, int, int] = (20, 26, 40),
    top_a: int = 216,
    bot_rgb: tuple[int, int, int] = (11, 15, 24),
    bot_a: int = 234,
    shadow_alpha: int = 135,
    shadow_blur: int = 10,
    ambient_glow: bool = False,
) -> tuple[Image.Image, int, int]:
    """Create a 2x-supersampled frosted obsidian glass card with Gaussian drop shadow.

    Returns (rgba_2x_canvas, card_x0_2x, card_y0_2x).
    """
    tw = (card_w + pad * 2) * SS
    th = (card_h + pad * 2) * SS
    cx0 = pad * SS
    cy0 = pad * SS
    cx1 = cx0 + card_w * SS - 1
    cy1 = cy0 + card_h * SS - 1
    r = min(radius * SS, (cx1 - cx0) // 2, (cy1 - cy0) // 2)

    base = Image.new("RGBA", (tw, th), (0, 0, 0, 0))

    # 1. Soft drop shadow shifted slightly downward
    shadow = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    dy = 4 * SS
    sd.rounded_rectangle([cx0 + 1, cy0 + dy, cx1 - 1, cy1 + dy], radius=r, fill=(0, 0, 0, shadow_alpha))
    if ambient_glow:
        # Subtle colored aura beneath the active card
        sd.rounded_rectangle([cx0, cy0 + 2 * SS, cx1, cy1 + 2 * SS], radius=r, fill=_rgba(accent_hex, 52))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=shadow_blur * SS * 0.65))
    base = Image.alpha_composite(base, shadow)

    # 2. Frosted obsidian vertical gradient body clipped to rounded mask
    mask = Image.new("L", (tw, th), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([cx0, cy0, cx1, cy1], radius=r, fill=255)

    gh = max(1, cy1 - cy0 + 1)
    t = np.linspace(0.0, 1.0, gh, dtype=np.float32)[:, None]
    grad_arr = np.zeros((th, tw, 4), dtype=np.uint8)
    for c in range(3):
        grad_arr[cy0 : cy1 + 1, cx0 : cx1 + 1, c] = (top_rgb[c] * (1.0 - t) + bot_rgb[c] * t).astype(np.uint8)
    grad_arr[cy0 : cy1 + 1, cx0 : cx1 + 1, 3] = (top_a * (1.0 - t) + bot_a * t).astype(np.uint8)
    grad_img = Image.fromarray(grad_arr, mode="RGBA")
    grad_img.putalpha(Image.fromarray(np.minimum(np.asarray(grad_img.getchannel("A")), np.asarray(mask)), mode="L"))
    base = Image.alpha_composite(base, grad_img)

    # 3. Subtle radial sheen in top-left inside the glass
    sheen = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    shd = ImageDraw.Draw(sheen)
    shd.ellipse(
        [cx0 - card_w * SS * 0.15, cy0 - card_h * SS * 0.85, cx0 + card_w * SS * 0.72, cy0 + card_h * SS * 0.55],
        fill=_rgba(accent_hex, 24),
    )
    sheen = sheen.filter(ImageFilter.GaussianBlur(radius=14 * SS))
    sheen.putalpha(Image.fromarray(np.minimum(np.asarray(sheen.getchannel("A")), np.asarray(mask)), mode="L"))
    base = Image.alpha_composite(base, sheen)

    # 4. Crisp outer colored rim + delicate inner white top specular edge
    od = ImageDraw.Draw(base)
    od.rounded_rectangle([cx0, cy0, cx1, cy1], radius=r, outline=_rgba(accent_hex, rim_alpha), width=2)
    od.rounded_rectangle([cx0 + 2, cy0 + 2, cx1 - 2, cy1 - 2], radius=max(2, r - 2), outline=(255, 255, 255, 22), width=2)
    # Bright crisp top glass highlight segment
    hl_pad = max(r // 2, 16 * SS)
    if cx1 - cx0 > hl_pad * 2 + 10:
        od.line([(cx0 + hl_pad, cy0 + 2), (cx1 - hl_pad, cy0 + 2)], fill=(255, 255, 255, 58), width=2)

    return base, cx0, cy0


def _draw_radial_glow(canvas: Image.Image, cx: int, cy: int, radius: int, color_hex: str, peak_alpha: int = 120) -> None:
    d_size = radius * 2
    glow = Image.new("RGBA", (d_size, d_size), (0, 0, 0, 0))
    yy, xx = np.ogrid[:d_size, :d_size]
    dist = np.sqrt((xx - radius) ** 2 + (yy - radius) ** 2) / max(1.0, float(radius))
    falloff = np.clip(1.0 - dist, 0.0, 1.0) ** 2.2
    arr = np.zeros((d_size, d_size, 4), dtype=np.uint8)
    r, g, b = _hex_rgb(color_hex)
    arr[:, :, 0] = r
    arr[:, :, 1] = g
    arr[:, :, 2] = b
    arr[:, :, 3] = (falloff * peak_alpha).astype(np.uint8)
    glow = Image.fromarray(arr, mode="RGBA")
    canvas.alpha_composite(glow, dest=(cx - radius, cy - radius))


_AVATAR_CACHE: Image.Image | None = None
_AVATAR_PATH = Path(__file__).resolve().parent.parent / "assets" / "avatar.png"


def _load_avatar_image() -> Image.Image | None:
    global _AVATAR_CACHE
    if _AVATAR_CACHE is not None:
        return _AVATAR_CACHE
    if _AVATAR_PATH.exists():
        try:
            _AVATAR_CACHE = Image.open(_AVATAR_PATH).convert("RGBA")
            return _AVATAR_CACHE
        except Exception:
            return None
    return None


def _draw_companion_avatar(canvas: Image.Image, x: int, y: int, size_2x: int, accent_hex: str, phase_t: float) -> None:
    """Render the high-craft companion avatar (assets/avatar.png) with soft radial glow & crisp rim."""
    cx = x + size_2x // 2
    cy = y + size_2x // 2
    pulse = 0.5 + 0.5 * math.sin(phase_t * 2.0)
    _draw_radial_glow(canvas, cx, cy, int(size_2x * 0.88), accent_hex, peak_alpha=int(75 + 30 * pulse))

    av_src = _load_avatar_image()
    r = int(size_2x * 0.24)
    if av_src is not None:
        av = av_src.resize((size_2x, size_2x), Image.Resampling.LANCZOS)
        # Ensure clean rounded alpha mask
        mask = Image.new("L", (size_2x, size_2x), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, size_2x - 1, size_2x - 1], radius=r, fill=255)
        av.putalpha(Image.fromarray(np.minimum(np.asarray(av.getchannel("A")), np.asarray(mask)), mode="L"))
        canvas.alpha_composite(av, dest=(x, y))
        d = ImageDraw.Draw(canvas)
        d.rounded_rectangle([x, y, x + size_2x - 1, y + size_2x - 1], radius=r, outline=_rgba(accent_hex, 165), width=2)
        d.rounded_rectangle([x + 2, y + 2, x + size_2x - 3, y + size_2x - 3], radius=max(2, r - 2), outline=(255, 255, 255, 55), width=1)
        return

    # Minimal fallback if assets/avatar.png hasn't been generated yet
    d = ImageDraw.Draw(canvas)
    d.rounded_rectangle([x, y, x + size_2x, y + size_2x], radius=r, fill=(18, 25, 38, 245), outline=_rgba(accent_hex, 150), width=2)
    inner_r = int(size_2x * 0.22)
    d.ellipse([cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r], fill=_rgba(accent_hex, 235))


def _draw_equalizer(draw: ImageDraw.ImageDraw, x0: int, cy: int, color_hex: str, phase_t: float, bar_w: int = 6, gap: int = 5, max_h: int = 28) -> int:
    """Draw 4 animated audio equalizer bars centered vertically at cy. Returns total width."""
    speeds = (3.4, 4.9, 4.1, 5.5)
    offsets = (0.0, 1.3, 2.5, 0.7)
    for i in range(4):
        s = 0.28 + 0.72 * abs(math.sin(phase_t * speeds[i] + offsets[i]))
        bh = max(bar_w, int(max_h * s))
        bx = x0 + i * (bar_w + gap)
        draw.rounded_rectangle([bx, cy - bh // 2, bx + bar_w, cy + bh // 2], radius=bar_w // 2, fill=_rgba(color_hex, 245))
    return 4 * bar_w + 3 * gap


def _draw_live_waveform(
    draw: ImageDraw.ImageDraw,
    x0: int,
    cy: int,
    color_hex: str,
    level: float,
    phase_t: float,
    bar_w: int = 5,
    gap: int = 3,
    max_h: int = 16,
) -> int:
    lvl = max(0.08, min(1.0, float(level)))
    for i in range(5):
        envelope = 0.55 + 0.45 * math.sin(phase_t * 10.0 + i * 1.15)
        center_weight = 1.0 - abs(i - 2) * 0.22
        bh = max(4, int(max_h * lvl * envelope * center_weight))
        bx = x0 + i * (bar_w + gap)
        draw.rounded_rectangle([bx, cy - bh // 2, bx + bar_w, cy + bh // 2], radius=bar_w // 2, fill=_rgba(color_hex, 245))
    return 5 * bar_w + 4 * gap


def render_status_capsule(
    status_label: str,
    freq_chip: str,
    model_chip: str,
    phase: str,
    accent_hex: str,
    phase_t: float,
    audio_level: float = 0.0,
    companion_line: str = "",
) -> Image.Image:
    """Render top-right frosted glass status capsule with live waveform & optional companion mini-line."""
    f_status = _load_font(True, 14 * SS)
    f_chip = _load_font(True, 11 * SS)
    f_model = _load_font(False, 11 * SS)

    w_status = _text_width(f_status, status_label)
    w_freq = _text_width(f_chip, freq_chip) + 18 * SS if freq_chip else 0
    w_model = _text_width(f_model, model_chip) + 18 * SS if model_chip else 0
    w_comp = _text_width(f_model, companion_line) if companion_line else 0

    ind_w = 26 * SS if phase in ("speaking", "thinking") else (28 * SS if (phase == "listening" and audio_level > 0.08) else 20 * SS)
    pad_l = 16 * SS
    pad_r = 14 * SS
    gap_sm = 8 * SS

    inner_w = pad_l + ind_w + 8 * SS + w_status
    if freq_chip:
        inner_w += gap_sm + w_freq
    if model_chip:
        inner_w += gap_sm + w_model
    inner_w += pad_r

    if companion_line:
        inner_w = max(inner_w, pad_l + w_comp + pad_r)

    card_w = int(math.ceil(inner_w / SS))
    card_h = 58 if companion_line else 40
    canvas, cx0, cy0 = _make_glass_card(
        card_w,
        card_h,
        radius=18 if companion_line else 20,
        accent_hex=accent_hex,
        rim_alpha=135 if phase != "muted" else 85,
        shadow_alpha=130,
        shadow_blur=9,
        ambient_glow=(phase != "muted"),
    )
    d = ImageDraw.Draw(canvas)
    mid_y = cy0 + ((36 if companion_line else card_h) * SS) // 2

    # Animated indicator on the left
    ind_x = cx0 + pad_l
    if phase == "speaking":
        if audio_level > 0.05:
            _draw_live_waveform(d, ind_x + 1, mid_y, accent_hex, audio_level, phase_t, bar_w=2 * SS + 1, gap=2 * SS, max_h=16 * SS)
        else:
            _draw_equalizer(d, ind_x + 2, mid_y, accent_hex, phase_t, bar_w=3 * SS, gap=2 * SS + 1, max_h=16 * SS)
    elif phase == "thinking":
        for i in range(3):
            bounce = math.sin(phase_t * 5.2 - i * 0.9)
            dy = int(bounce * 3.5 * SS)
            dot_x = ind_x + (4 + i * 8) * SS
            a = int(170 + 85 * (0.5 + 0.5 * bounce))
            d.ellipse([dot_x - 3 * SS, mid_y - 3 * SS + dy, dot_x + 3 * SS, mid_y + 3 * SS + dy], fill=_rgba(accent_hex, a))
    elif phase == "listening":
        if audio_level > 0.08:
            _draw_live_waveform(d, ind_x + 1, mid_y, accent_hex, audio_level, phase_t, bar_w=2 * SS + 1, gap=2 * SS, max_h=15 * SS)
        else:
            s = 0.5 + 0.5 * math.sin(phase_t * 3.0)
            ox = ind_x + 8 * SS
            _draw_radial_glow(canvas, ox, mid_y, int((11 + 4 * s) * SS), accent_hex, peak_alpha=int(95 + 70 * s))
            d = ImageDraw.Draw(canvas)
            ring_r = int((6.5 + 2.5 * s) * SS)
            d.ellipse([ox - ring_r, mid_y - ring_r, ox + ring_r, mid_y + ring_r], outline=_rgba(accent_hex, int(110 + 90 * s)), width=2)
            dot_r = int(4.5 * SS)
            d.ellipse([ox - dot_r, mid_y - dot_r, ox + dot_r, mid_y + dot_r], fill=_rgba(accent_hex, 255))
    else:
        ox = ind_x + 8 * SS
        dot_r = int(4.5 * SS)
        d.ellipse([ox - dot_r - 2 * SS, mid_y - dot_r - 2 * SS, ox + dot_r + 2 * SS, mid_y + dot_r + 2 * SS], outline=(100, 116, 139, 90), width=2)
        d.ellipse([ox - dot_r, mid_y - dot_r, ox + dot_r, mid_y + dot_r], fill=(100, 116, 139, 210))

    cur_x = ind_x + ind_w + 8 * SS
    d.text((cur_x, mid_y), status_label, font=f_status, fill=(248, 250, 252, 255), anchor="lm")
    cur_x += w_status + gap_sm

    # Frosted micro-chips
    chip_h = 22 * SS
    if freq_chip:
        d.rounded_rectangle(
            [cur_x, mid_y - chip_h // 2, cur_x + w_freq, mid_y + chip_h // 2],
            radius=chip_h // 2,
            fill=_rgba(accent_hex, 36 if phase != "muted" else 22),
            outline=_rgba(accent_hex, 80 if phase != "muted" else 42),
            width=1,
        )
        d.text((cur_x + w_freq / 2, mid_y), freq_chip, font=f_chip, fill=_rgba(accent_hex, 245) if phase != "muted" else (148, 163, 184, 235), anchor="mm")
        cur_x += w_freq + gap_sm

    if model_chip:
        d.rounded_rectangle(
            [cur_x, mid_y - chip_h // 2, cur_x + w_model, mid_y + chip_h // 2],
            radius=chip_h // 2,
            fill=(255, 255, 255, 16),
            outline=(255, 255, 255, 30),
            width=1,
        )
        d.text((cur_x + w_model / 2, mid_y), model_chip, font=f_model, fill=(203, 213, 225, 235), anchor="mm")

    if companion_line:
        line_y = cy0 + 44 * SS
        d.line([(cx0 + pad_l, cy0 + 34 * SS), (cx0 + card_w * SS - pad_r, cy0 + 34 * SS)], fill=(255, 255, 255, 20), width=1)
        d.text((cx0 + pad_l, line_y), companion_line, font=f_model, fill=(210, 222, 236, 235), anchor="lm")

    return canvas.resize((card_w + SHADOW_PAD * 2, card_h + SHADOW_PAD * 2), Image.Resampling.LANCZOS)


def render_toast_pill(text: str, accent_hex: str) -> Image.Image:
    """Render top-center frosted glass toast notification (returns 1x RGBA Image)."""
    f_toast = _load_font(True, 13 * SS)
    tw = _text_width(f_toast, text)
    card_w = max(210, min(720, int(math.ceil((tw + 60 * SS) / SS))))
    card_h = 42
    canvas, cx0, cy0 = _make_glass_card(
        card_w,
        card_h,
        radius=21,
        accent_hex=accent_hex,
        rim_alpha=155,
        top_rgb=(24, 33, 52),
        top_a=228,
        bot_rgb=(13, 18, 30),
        bot_a=240,
        shadow_alpha=145,
        shadow_blur=11,
        ambient_glow=True,
    )
    mid_y = cy0 + (card_h * SS) // 2
    gx = cx0 + 22 * SS
    _draw_radial_glow(canvas, gx, mid_y, 12 * SS, accent_hex, peak_alpha=125)
    d = ImageDraw.Draw(canvas)
    d.ellipse([gx - 4 * SS, mid_y - 4 * SS, gx + 4 * SS, mid_y + 4 * SS], fill=_rgba(accent_hex, 255))
    d.text((gx + 15 * SS, mid_y), text, font=f_toast, fill=(248, 250, 252, 255), anchor="lm")

    return canvas.resize((card_w + SHADOW_PAD * 2, card_h + SHADOW_PAD * 2), Image.Resampling.LANCZOS)


def render_subtitle_card(
    text: str,
    speaker_name: str,
    speaker_badge: str,
    accent_hex: str,
    hint: str,
    max_card_w: int,
    phase_t: float,
) -> Image.Image:
    """Render bottom RPG-style frosted glass dialogue card with companion avatar."""
    f_name = _load_font(True, 13 * SS)
    f_badge = _load_font(True, 10 * SS)
    f_hint = _load_font(False, 10 * SS)
    f_key = _load_font(True, 9 * SS)
    f_body = _load_font(False, 15 * SS)

    pad_l = 18 * SS
    pad_r = 22 * SS
    avatar_sz = 48 * SS
    col_gap = 15 * SS

    max_body_px = (max_card_w * SS) - pad_l - avatar_sz - col_gap - pad_r
    lines = _wrap_cjk_text(text, f_body, max_body_px)
    line_h = int(22.5 * SS)
    body_h = len(lines) * line_h
    max_line_w = max((_text_width(f_body, ln) for ln in lines), default=160 * SS)

    w_name = _text_width(f_name, speaker_name)
    w_badge = _text_width(f_badge, speaker_badge) + 14 * SS if speaker_badge else 0
    w_eq = 24 * SS if hint else 0
    hint_key, hint_tail = ("Alt+C", "打断") if "Alt+C" in (hint or "") else ("", hint or "")
    w_hint = ((_text_width(f_key, hint_key) + 12 * SS + 5 * SS) if hint_key else 0) + (_text_width(f_hint, hint_tail) if hint_tail else 0)

    header_w = w_name + (8 * SS + w_badge if speaker_badge else 0) + (10 * SS + w_eq if hint else 0) + (28 * SS + w_hint if w_hint else 0)
    content_w = max(max_line_w, header_w, 240 * SS)
    card_w = min(max_card_w, int(math.ceil((pad_l + avatar_sz + col_gap + content_w + pad_r) / SS)))
    card_h = max(84, int(math.ceil((15 * SS + 24 * SS + 8 * SS + body_h + 18 * SS) / SS)))

    canvas, cx0, cy0 = _make_glass_card(
        card_w,
        card_h,
        radius=18,
        accent_hex=accent_hex,
        rim_alpha=125,
        top_rgb=(17, 23, 36),
        top_a=224,
        bot_rgb=(9, 13, 21),
        bot_a=240,
        shadow_alpha=155,
        shadow_blur=12,
        ambient_glow=True,
    )

    # Vertical glowing accent bar cleanly tucked inside the rounded corner arc
    bar_x = cx0 + 7 * SS
    bar_pad = 22 * SS
    d = ImageDraw.Draw(canvas)
    d.rounded_rectangle([bar_x, cy0 + bar_pad, bar_x + 3 * SS, cy0 + card_h * SS - bar_pad], radius=2, fill=_rgba(accent_hex, 215))

    # Companion avatar centered vertically
    av_x = cx0 + pad_l + 6 * SS
    av_y = cy0 + (card_h * SS - avatar_sz) // 2
    _draw_companion_avatar(canvas, av_x, av_y, avatar_sz, accent_hex, phase_t)

    d = ImageDraw.Draw(canvas)
    tx0 = av_x + avatar_sz + col_gap
    header_y = cy0 + 24 * SS

    # Speaker name
    d.text((tx0, header_y), speaker_name, font=f_name, fill=_rgba(accent_hex, 255), anchor="lm")
    hx = tx0 + w_name + 8 * SS

    # Tiny frosted persona badge
    if speaker_badge:
        bh = 18 * SS
        d.rounded_rectangle(
            [hx, header_y - bh // 2, hx + w_badge, header_y + bh // 2],
            radius=bh // 2,
            fill=_rgba(accent_hex, 38),
            outline=_rgba(accent_hex, 95),
            width=1,
        )
        d.text((hx + w_badge / 2, header_y), speaker_badge, font=f_badge, fill=(226, 232, 240, 245), anchor="mm")
        hx += w_badge + 10 * SS

    # Mini speaking equalizer beside badge
    if hint:
        _draw_equalizer(d, int(hx), header_y, accent_hex, phase_t, bar_w=3 * SS, gap=2 * SS, max_h=12 * SS)

    # Right-side sleek keycap hint
    if hint:
        rx = cx0 + card_w * SS - pad_r
        if hint_tail:
            tw_t = _text_width(f_hint, hint_tail)
            d.text((rx, header_y), hint_tail, font=f_hint, fill=(148, 163, 184, 215), anchor="rm")
            rx -= tw_t + 5 * SS
        if hint_key:
            kw = _text_width(f_key, hint_key) + 12 * SS
            kh = 18 * SS
            d.rounded_rectangle(
                [rx - kw, header_y - kh // 2, rx, header_y + kh // 2],
                radius=5 * SS,
                fill=(255, 255, 255, 24),
                outline=(255, 255, 255, 62),
                width=1,
            )
            d.text((rx - kw / 2, header_y), hint_key, font=f_key, fill=(226, 232, 240, 235), anchor="mm")

    # Subtle hairline divider under header
    div_y = cy0 + 40 * SS
    d.line([(tx0, div_y), (cx0 + card_w * SS - pad_r, div_y)], fill=(255, 255, 255, 20), width=1)

    # Subtitle body lines
    by = cy0 + 49 * SS
    for i, ln in enumerate(lines):
        d.text((tx0, by + i * line_h), ln, font=f_body, fill=(241, 245, 249, 255), anchor="la")

    return canvas.resize((card_w + SHADOW_PAD * 2, card_h + SHADOW_PAD * 2), Image.Resampling.LANCZOS)


def render_guide_card(
    title: str = "MC 陪玩搭子已就绪",
    badge: str = "默认静音",
    hint: str = "9秒后自动隐藏",
    rows: list[tuple[str, str, str]] | None = None,
    accent_hex: str = "#34D399",
    phase_t: float = 1.0,
) -> Image.Image:
    """Render a sleek frosted-glass startup quick-start guide card with keycap badges."""
    if rows is None:
        rows = [
            ("Alt+V", "开启 / 暂停持续语音聊天（按一次一直聊，再按静音）", "#34D399"),
            ("Alt+X", "开启 / 关闭主动看屏（高频 20s · 死亡与进度自动接话）", "#FBBF24"),
            ("Alt+C", "立刻看一眼屏幕 / 打断当前 AI 语音播报", "#38BDF8"),
            ("MC聊天框", "直接打字就能聊 · 也可口头改频率 / 模型 / 思考强度 / 声线", "#A78BFA"),
        ]

    f_title = _load_font(True, 14 * SS)
    f_badge = _load_font(True, 10 * SS)
    f_hint = _load_font(False, 10 * SS)
    f_key = _load_font(True, 10 * SS)
    f_desc = _load_font(False, 12 * SS)

    pad_l = 22 * SS
    pad_r = 24 * SS
    avatar_sz = 42 * SS
    header_h = 52 * SS
    row_h = 30 * SS
    key_col_w = max(_text_width(f_key, k) + 20 * SS for k, _, _ in rows)
    key_col_w = max(key_col_w, 72 * SS)

    max_desc_w = max(_text_width(f_desc, desc) for _, desc, _ in rows)
    title_w = _text_width(f_title, title)
    badge_w = _text_width(f_badge, badge) + 16 * SS if badge else 0
    hint_w = _text_width(f_hint, hint) if hint else 0

    header_need = avatar_sz + 14 * SS + title_w + (10 * SS + badge_w if badge else 0) + (28 * SS + hint_w if hint else 0)
    rows_need = key_col_w + 14 * SS + max_desc_w
    card_w = max(460, min(680, int(math.ceil((pad_l + max(header_need, rows_need) + pad_r) / SS))))
    card_h = int(math.ceil((16 * SS + header_h + 10 * SS + len(rows) * row_h + 16 * SS) / SS))

    canvas, cx0, cy0 = _make_glass_card(
        card_w,
        card_h,
        radius=20,
        accent_hex=accent_hex,
        rim_alpha=145,
        top_rgb=(17, 25, 38),
        top_a=230,
        bot_rgb=(9, 13, 21),
        bot_a=244,
        shadow_alpha=165,
        shadow_blur=13,
        ambient_glow=True,
    )

    # Avatar + header row
    av_x = cx0 + pad_l
    av_y = cy0 + 16 * SS + (header_h - avatar_sz) // 2
    _draw_companion_avatar(canvas, av_x, av_y, avatar_sz, accent_hex, phase_t)

    d = ImageDraw.Draw(canvas)
    hx = av_x + avatar_sz + 14 * SS
    hy = cy0 + 16 * SS + header_h // 2

    d.text((hx, hy), title, font=f_title, fill=(248, 250, 252, 255), anchor="lm")
    bx = hx + title_w + 10 * SS
    if badge:
        bh = 20 * SS
        d.rounded_rectangle(
            [bx, hy - bh // 2, bx + badge_w, hy + bh // 2],
            radius=bh // 2,
            fill=_rgba(accent_hex, 38),
            outline=_rgba(accent_hex, 110),
            width=1,
        )
        d.text((bx + badge_w / 2, hy), badge, font=f_badge, fill=_rgba(accent_hex, 255), anchor="mm")

    if hint:
        d.text((cx0 + card_w * SS - pad_r, hy), hint, font=f_hint, fill=(148, 163, 184, 215), anchor="rm")

    # Subtle hairline divider
    div_y = cy0 + 16 * SS + header_h + 2 * SS
    d.line([(cx0 + pad_l, div_y), (cx0 + card_w * SS - pad_r, div_y)], fill=(255, 255, 255, 24), width=1)

    # Keycap shortcut rows
    ry0 = div_y + 10 * SS
    kh = 22 * SS
    for idx, (key_txt, desc_txt, k_accent) in enumerate(rows):
        ry = ry0 + idx * row_h + row_h // 2
        d.rounded_rectangle(
            [cx0 + pad_l, ry - kh // 2, cx0 + pad_l + key_col_w, ry + kh // 2],
            radius=6 * SS,
            fill=_rgba(k_accent, 34),
            outline=_rgba(k_accent, 130),
            width=1,
        )
        d.text((cx0 + pad_l + key_col_w / 2, ry), key_txt, font=f_key, fill=_rgba(k_accent, 255), anchor="mm")
        d.text((cx0 + pad_l + key_col_w + 14 * SS, ry), desc_txt, font=f_desc, fill=(226, 232, 240, 245), anchor="lm")

    return canvas.resize((card_w + SHADOW_PAD * 2, card_h + SHADOW_PAD * 2), Image.Resampling.LANCZOS)


# ---------------- Win32 Layered Popup Window Wrapper ----------------

def _rgba_to_premultiplied_bgra(img: Image.Image) -> tuple[bytes, int, int]:
    arr = np.asarray(img.convert("RGBA"), dtype=np.uint16)
    h, w, _ = arr.shape
    alpha = arr[:, :, 3:4]
    rgb = (arr[:, :, :3] * alpha + 127) // 255
    bgra = np.empty((h, w, 4), dtype=np.uint8)
    bgra[:, :, 0] = rgb[:, :, 2]
    bgra[:, :, 1] = rgb[:, :, 1]
    bgra[:, :, 2] = rgb[:, :, 0]
    bgra[:, :, 3] = arr[:, :, 3]
    return bgra.tobytes(), w, h


def _ensure_window_class(wndproc: WNDPROC) -> None:
    global _CLASS_REGISTERED
    if _CLASS_REGISTERED:
        return
    hinst = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.style = 0
    wc.lpfnWndProc = wndproc
    wc.cbClsExtra = 0
    wc.cbWndExtra = 0
    wc.hInstance = hinst
    wc.hIcon = None
    wc.hCursor = None
    wc.hbrBackground = None
    wc.lpszMenuName = None
    wc.lpszClassName = _WND_CLASS_NAME
    wc.hIconSm = None
    atom = user32.RegisterClassExW(ctypes.byref(wc))
    if atom or ctypes.get_last_error() == 1410:
        _CLASS_REGISTERED = True


class _LayeredOverlayWindow:
    def __init__(self, title: str) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        ex_style = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        self.hwnd = user32.CreateWindowExW(
            ex_style, _WND_CLASS_NAME, title, WS_POPUP,
            0, 0, 10, 10, None, None, hinst, None,
        )
        self.visible = False
        self.last_pos = (0, 0)
        self.last_size = (0, 0)

    def present(self, img: Image.Image, x: int, y: int, alpha_0_255: int = 255) -> None:
        if not self.hwnd:
            return
        if alpha_0_255 <= 1:
            self.hide()
            return
        data, w, h = _rgba_to_premultiplied_bgra(img)
        screen_dc = user32.GetDC(None)
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        bits_ptr = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(screen_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0)
        old_obj = None
        try:
            if hbmp and bits_ptr.value:
                ctypes.memmove(bits_ptr.value, data, len(data))
                old_obj = gdi32.SelectObject(mem_dc, hbmp)
                pt_dst = POINT(int(x), int(y))
                sz = SIZE(w, h)
                pt_src = POINT(0, 0)
                blend = BLENDFUNCTION(AC_SRC_OVER, 0, max(0, min(255, int(alpha_0_255))), AC_SRC_ALPHA)
                user32.UpdateLayeredWindow(
                    self.hwnd, screen_dc, ctypes.byref(pt_dst), ctypes.byref(sz),
                    mem_dc, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA,
                )
                self.last_pos = (int(x), int(y))
                self.last_size = (w, h)
                if not self.visible:
                    user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
                    user32.SetWindowPos(self.hwnd, HWND_TOPMOST, int(x), int(y), w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
                    self.visible = True
        finally:
            if old_obj:
                gdi32.SelectObject(mem_dc, old_obj)
            if hbmp:
                gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(mem_dc)
            user32.ReleaseDC(None, screen_dc)

    def hide(self) -> None:
        if self.hwnd and self.visible:
            user32.ShowWindow(self.hwnd, SW_HIDE)
            self.visible = False

    def destroy(self) -> None:
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
            self.visible = False


# ---------------- Public Thread-Safe CompanionHUD ----------------

def _split_status_parts(text: str) -> tuple[str, str, str]:
    """Parse '收音中  ·  高频 20s  ·  Helium Med' into (label, freq_chip, model_chip)."""
    parts = [p.strip() for p in (text or "").split("·") if p.strip()]
    if len(parts) >= 3:
        return parts[0], parts[1], " · ".join(parts[2:])
    if len(parts) == 2:
        return parts[0], parts[1], ""
    return text.strip(), "", ""


def _split_speaker_parts(speaker: str) -> tuple[str, str]:
    """Parse '✦ 晓伊 · 活泼搭子' into ('晓伊', '活泼搭子')."""
    clean = (speaker or "").replace("✦", "").strip()
    parts = [p.strip() for p in clean.split("·") if p.strip()]
    if len(parts) >= 2:
        return parts[0], parts[1]
    return clean or "陪玩搭子", ""


class CompanionHUD:
    """Thread-safe AAA glassmorphic click-through HUD running on the main thread."""

    def __init__(self) -> None:
        self._q: queue.Queue[tuple[str, tuple]] = queue.Queue()
        self._screen_w = 1920
        self._screen_h = 1080
        self._win_status: _LayeredOverlayWindow | None = None
        self._win_toast: _LayeredOverlayWindow | None = None
        self._win_sub: _LayeredOverlayWindow | None = None
        self._wndproc_ref: WNDPROC | None = None
        self._quit_flag = False
        self._visible = True

        # Status state
        self._status_label = "已静音"
        self._status_freq = "高频 20s"
        self._status_model = "Helium Med"
        self._status_phase = "muted"
        self._status_accent = "#64748B"
        self._status_audio_level = 0.0
        self._status_companion_line = ""
        self._status_dirty = True
        self._last_status_anim = 0.0

        # Toast state
        self._toast_img: Image.Image | None = None
        self._toast_start = 0.0
        self._toast_dur_s = 0.0
        self._toast_visible = False

        # Subtitle state
        self._sub_text = ""
        self._sub_speaker = "晓伊"
        self._sub_badge = "活泼搭子"
        self._sub_accent = "#38BDF8"
        self._sub_hint = ""
        self._sub_start = 0.0
        self._sub_dur_s = 0.0
        self._sub_visible = False
        self._sub_is_guide = False
        self._sub_img_cache: Image.Image | None = None
        self._last_sub_anim = 0.0

        self._t0 = time.monotonic()

    def init_window(self) -> None:
        _enable_dpi_awareness()
        self._screen_w = int(user32.GetSystemMetrics(SM_CXSCREEN)) or 1920
        self._screen_h = int(user32.GetSystemMetrics(SM_CYSCREEN)) or 1080

        def _wndproc(hwnd, msg, wp, lp):
            if msg == WM_TIMER:
                self._tick()
                return 0
            if msg == WM_DESTROY:
                return 0
            return user32.DefWindowProcW(hwnd, msg, wp, lp)

        self._wndproc_ref = WNDPROC(_wndproc)
        _ensure_window_class(self._wndproc_ref)

        self._win_status = _LayeredOverlayWindow("MC_AGY_Status")
        self._win_toast = _LayeredOverlayWindow("MC_AGY_Toast")
        self._win_sub = _LayeredOverlayWindow("MC_AGY_Subtitle")
        self._status_dirty = True
        self._tick()

    # ---------- Thread-safe API ----------

    def set_status(
        self,
        text: str,
        border_color: str = "#475569",
        dot_color: str | None = None,
        pulse: bool = False,
        phase: str | None = None,
    ) -> None:
        self._q.put(("status", (text, border_color, dot_color or border_color, pulse, phase)))

    def set_telemetry(self, audio_level: float = 0.0, companion_line: str = "") -> None:
        self._q.put(("telemetry", (float(audio_level or 0.0), str(companion_line or "")[:48])))

    def show_toast(self, text: str, duration_ms: int = 2600, border_color: str = "#38BDF8") -> None:
        self._q.put(("toast", (text, duration_ms, border_color)))

    def show_subtitle(
        self,
        text: str,
        speaker: str = "✦ 晓伊 · 活泼搭子",
        accent: str = "#38BDF8",
        hint: str = "",
        duration_ms: int = 5500,
    ) -> None:
        self._q.put(("subtitle", (text, speaker, accent, hint, duration_ms)))

    def show_guide(
        self,
        title: str = "MC 陪玩搭子已就绪",
        badge: str = "默认静音",
        hint: str = "9秒后自动隐藏",
        rows: list[tuple[str, str, str]] | None = None,
        accent: str = "#34D399",
        duration_ms: int = 9500,
    ) -> None:
        self._q.put(("guide", (title, badge, hint, rows, accent, duration_ms)))

    def hide_subtitle(self) -> None:
        self._q.put(("hide_subtitle", ()))

    def set_visible(self, enabled: bool) -> None:
        self._q.put(("visible", (bool(enabled),)))

    def schedule_quit(self) -> None:
        self._q.put(("quit", ()))

    def run_loop(self, on_ready: Callable[[], None] | None = None) -> None:
        if self._win_status is None:
            self.init_window()
        assert self._win_status is not None and self._win_status.hwnd is not None
        user32.SetTimer(self._win_status.hwnd, TIMER_ID, TIMER_MS, None)
        if on_ready:
            threading.Timer(0.15, on_ready).start()

        msg = wt.MSG()
        while not self._quit_flag:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        self.destroy()

    def pump_once(self) -> None:
        self._tick()

    def destroy(self) -> None:
        for w in (self._win_status, self._win_toast, self._win_sub):
            if w is not None:
                if w is self._win_status and w.hwnd:
                    try:
                        user32.KillTimer(w.hwnd, TIMER_ID)
                    except Exception:
                        pass
                w.destroy()
        self._win_status = None
        self._win_toast = None
        self._win_sub = None

    # ---------- Internal tick & rendering ----------

    def _drain_queue(self) -> None:
        now = time.monotonic()
        while True:
            try:
                kind, args = self._q.get_nowait()
            except queue.Empty:
                break
            if kind == "status":
                text, border, dot, pulse, phase = args
                label, freq, model = _split_status_parts(text)
                if phase is None:
                    if "思考" in label:
                        phase = "thinking"
                    elif "播报" in label:
                        phase = "speaking"
                    elif "收音" in label or pulse:
                        phase = "listening"
                    else:
                        phase = "muted"
                self._status_label = label
                self._status_freq = freq
                self._status_model = model
                self._status_phase = phase
                self._status_accent = dot if phase != "muted" else "#64748B"
                self._status_dirty = True
            elif kind == "telemetry":
                lvl, cline = args
                changed = (cline != self._status_companion_line) or (abs(lvl - self._status_audio_level) > 0.05)
                self._status_audio_level = max(0.0, min(1.0, lvl))
                self._status_companion_line = cline
                if changed:
                    self._status_dirty = True
            elif kind == "toast":
                text, dur_ms, accent = args
                self._toast_img = render_toast_pill(text, accent)
                self._toast_start = now
                self._toast_dur_s = max(0.8, dur_ms / 1000.0) if dur_ms > 0 else 9999.0
                self._toast_visible = True
            elif kind == "subtitle":
                text, speaker, accent, hint, dur_ms = args
                name, badge = _split_speaker_parts(speaker)
                self._sub_text = text
                self._sub_speaker = name
                self._sub_badge = badge
                self._sub_accent = accent
                self._sub_hint = hint
                self._sub_start = now
                self._sub_dur_s = dur_ms / 1000.0 if dur_ms > 0 else 0.0
                self._sub_visible = True
                self._sub_is_guide = False
                self._sub_img_cache = None
                self._last_sub_anim = 0.0
            elif kind == "guide":
                title, badge, hint, rows, accent, dur_ms = args
                self._sub_img_cache = render_guide_card(
                    title=title, badge=badge, hint=hint, rows=rows, accent_hex=accent, phase_t=now - self._t0
                )
                self._sub_start = now
                self._sub_dur_s = dur_ms / 1000.0 if dur_ms > 0 else 0.0
                self._sub_visible = True
                self._sub_is_guide = True
                self._sub_hint = ""
                self._last_sub_anim = now
            elif kind == "hide_subtitle":
                self._sub_visible = False
                self._sub_is_guide = False
                self._sub_img_cache = None
                if self._win_sub:
                    self._win_sub.hide()
            elif kind == "visible":
                (en,) = args
                self._visible = bool(en)
                if not self._visible:
                    for w in (self._win_status, self._win_toast, self._win_sub):
                        if w:
                            w.hide()
                else:
                    self._status_dirty = True
            elif kind == "quit":
                self._quit_flag = True
                user32.PostQuitMessage(0)
                return

    def _tick(self) -> None:
        self._drain_queue()
        if self._quit_flag or not self._visible:
            return
        now = time.monotonic()
        phase_t = now - self._t0

        # 1. Status pill (re-render smoothly when active, only once when muted)
        if self._win_status:
            need_status = self._status_dirty or (
                self._status_phase != "muted" and (now - self._last_status_anim >= 0.055)
            )
            if need_status:
                img = render_status_capsule(
                    self._status_label,
                    self._status_freq,
                    self._status_model,
                    self._status_phase,
                    self._status_accent,
                    phase_t,
                    audio_level=self._status_audio_level,
                    companion_line=self._status_companion_line,
                )
                x = self._screen_w - img.width - 8
                y = 6
                self._win_status.present(img, x, y, 255)
                self._status_dirty = False
                self._last_status_anim = now

        # 2. Toast pill (fade-in 0.18s + gentle slide down, fade-out 0.35s)
        if self._win_toast and self._toast_visible and self._toast_img is not None:
            elapsed = now - self._toast_start
            if elapsed >= self._toast_dur_s:
                self._win_toast.hide()
                self._toast_visible = False
            else:
                if elapsed < 0.18:
                    u = elapsed / 0.18
                    eased = 1.0 - (1.0 - u) ** 3
                    alpha = int(255 * eased)
                    y = int(4 + 12 * eased)
                elif elapsed > self._toast_dur_s - 0.35:
                    u = (self._toast_dur_s - elapsed) / 0.35
                    alpha = int(255 * max(0.0, u))
                    y = 16
                else:
                    alpha = 255
                    y = 16
                x = (self._screen_w - self._toast_img.width) // 2
                self._win_toast.present(self._toast_img, x, y, alpha)

        # 3. Subtitle card (fade-in 0.16s + subtle slide up, mini equalizer animation while speaking)
        if self._win_sub and self._sub_visible:
            elapsed = now - self._sub_start
            if self._sub_dur_s > 0 and elapsed >= self._sub_dur_s:
                self._win_sub.hide()
                self._sub_visible = False
                self._sub_img_cache = None
            else:
                need_re = self._sub_img_cache is None or (
                    not self._sub_is_guide and bool(self._sub_hint) and now - self._last_sub_anim >= 0.08
                )
                if need_re:
                    max_card_w = min(900, int(self._screen_w * 0.56))
                    self._sub_img_cache = render_subtitle_card(
                        self._sub_text,
                        self._sub_speaker,
                        self._sub_badge,
                        self._sub_accent,
                        self._sub_hint,
                        max_card_w=max_card_w,
                        phase_t=phase_t,
                    )
                    self._last_sub_anim = now
                assert self._sub_img_cache is not None
                if elapsed < 0.18:
                    u = elapsed / 0.18
                    eased = 1.0 - (1.0 - u) ** 3
                    alpha = int(255 * eased)
                    slide = int(10 * (1.0 - eased))
                elif self._sub_dur_s > 0 and elapsed > self._sub_dur_s - 0.45:
                    u = (self._sub_dur_s - elapsed) / 0.45
                    alpha = int(255 * max(0.0, u))
                    slide = 0
                else:
                    alpha = 255
                    slide = 0
                x = (self._screen_w - self._sub_img_cache.width) // 2
                y = self._screen_h - self._sub_img_cache.height - 118 + slide
                self._win_sub.present(self._sub_img_cache, x, y, alpha)


# ---------------- Visual Preview Generator ----------------

def render_preview_png(output_path: Path) -> Path:
    """Render a 1280x720 dark twilight Minecraft-style mockup showing all 3 glass HUD elements."""
    W, H = 1280, 720
    # Twilight sky -> distant misty terrain gradient backdrop
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    t = yy / float(H)
    r = np.clip(18 + 38 * t - 12 * (t ** 2) + 22 * np.exp(-((t - 0.46) ** 2) / 0.03), 0, 255)
    g = np.clip(28 + 52 * t - 18 * (t ** 2) + 34 * np.exp(-((t - 0.48) ** 2) / 0.04), 0, 255)
    b = np.clip(52 + 44 * t - 26 * (t ** 2) + 28 * np.exp(-((t - 0.44) ** 2) / 0.04), 0, 255)
    bg = np.stack([r, g, b, np.full((H, W), 255.0)], axis=-1).astype(np.uint8)
    scene = Image.fromarray(bg, mode="RGBA")
    sd = ImageDraw.Draw(scene)

    # Stylized distant voxel mountain silhouettes + subtle moon glow for realistic game-HUD contrast
    _draw_radial_glow(scene, 930, 175, 130, "#93C5FD", peak_alpha=75)
    sd = ImageDraw.Draw(scene)
    sd.rectangle([910, 155, 950, 195], fill=(226, 238, 255, 220))
    # Distant voxel hills
    rng = np.random.default_rng(7)
    for col in range(0, W, 32):
        h_blk = 430 + int(35 * math.sin(col * 0.008)) + int(rng.integers(-16, 16))
        sd.rectangle([col, h_blk, col + 32, H], fill=(22, 34, 48, 210))
    for col in range(0, W, 32):
        h_blk = 505 + int(28 * math.cos(col * 0.011)) + int(rng.integers(-12, 12))
        sd.rectangle([col, h_blk, col + 32, H], fill=(16, 27, 36, 235))
        sd.rectangle([col, h_blk, col + 32, h_blk + 8], fill=(34, 72, 62, 235))

    # Subtle mock MC hotbar at very bottom (composited via RGBA layer so transparency renders accurately)
    hb_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    hbd = ImageDraw.Draw(hb_layer)
    hb_w, hb_h = 364, 44
    hb_x, hb_y = (W - hb_w) // 2, H - hb_h - 16
    hbd.rounded_rectangle([hb_x, hb_y, hb_x + hb_w, hb_y + hb_h], radius=6, fill=(14, 16, 22, 160), outline=(255, 255, 255, 50), width=1)
    for i in range(9):
        sx = hb_x + 4 + i * 40
        hbd.rectangle(
            [sx, hb_y + 4, sx + 36, hb_y + 40],
            fill=(255, 255, 255, 16 if i != 1 else 36),
            outline=(255, 255, 255, 38 if i != 1 else 210),
            width=1 if i != 1 else 2,
        )
    scene.alpha_composite(hb_layer)

    # Composite the 3 actual HUD renders
    # 1. Top-right active speaking status pill
    pill = render_status_capsule("播报中", "高频 20s", "Helium · Med", "speaking", "#38BDF8", phase_t=1.25)
    scene.alpha_composite(pill, dest=(W - pill.width - 8, 6))

    # 2. Additional state showcase stacked subtly below top-right (label: 4 states preview)
    pill_l = render_status_capsule("收音中", "高频 20s", "Helium · Med", "listening", "#34D399", phase_t=0.8)
    pill_t = render_status_capsule("思考中", "高频 20s", "Helium · Med", "thinking", "#FBBF24", phase_t=1.1)
    pill_m = render_status_capsule("已静音", "高频 20s", "Helium · Med", "muted", "#64748B", phase_t=0.0)
    scene.alpha_composite(pill_l, dest=(W - pill_l.width - 8, 66))
    scene.alpha_composite(pill_t, dest=(W - pill_t.width - 8, 126))
    scene.alpha_composite(pill_m, dest=(W - pill_m.width - 8, 186))

    # 3. Top-center toast notification
    toast = render_toast_pill("已切换为 高频 20s · Helium (Medium)", "#A855F7")
    scene.alpha_composite(toast, dest=((W - toast.width) // 2, 16))

    # 4. Bottom RPG-style dialogue subtitle card
    sub = render_subtitle_card(
        "前方右边那个洞口光线不对劲，十有八九连着深暗之域！你现在身上没带多少羊毛，别一头冲进去又被监守者送回家啦。",
        speaker_name="晓伊",
        speaker_badge="活泼搭子",
        accent_hex="#38BDF8",
        hint="Alt+C 打断",
        max_card_w=720,
        phase_t=1.45,
    )
    scene.alpha_composite(sub, dest=((W - sub.width) // 2, H - sub.height - 96))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    scene.convert("RGB").save(output_path, format="PNG")
    return output_path


def render_guide_preview_png(output_path: Path) -> Path:
    """Render a 1280x720 preview of the Startup Quick-Start Guide Card."""
    W, H = 1280, 720
    yy, _ = np.mgrid[0:H, 0:W].astype(np.float32)
    t = yy / float(H)
    r = np.clip(18 + 30 * t - 10 * (t ** 2), 0, 255)
    g = np.clip(26 + 44 * t - 16 * (t ** 2), 0, 255)
    b = np.clip(48 + 38 * t - 22 * (t ** 2), 0, 255)
    bg = np.stack([r, g, b, np.full((H, W), 255.0)], axis=-1).astype(np.uint8)
    scene = Image.fromarray(bg, mode="RGBA")
    pill = render_status_capsule("已静音", "高频 20s", "Helium · Med", "muted", "#64748B", phase_t=0.0)
    scene.alpha_composite(pill, dest=(W - pill.width - 8, 6))
    guide = render_guide_card()
    scene.alpha_composite(guide, dest=((W - guide.width) // 2, H - guide.height - 96))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    scene.convert("RGB").save(output_path, format="PNG")
    return output_path
