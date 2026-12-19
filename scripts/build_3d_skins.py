#!/usr/bin/env python3
"""Generate Xiaoyi's crisp 64x64 Minecraft Slim skins, 4-angle studio previews,
and valid CPM v1 `.cpmproject` 3D models matching assets/avatar.png.

Variants:
  1. mint_3d    : Ice-mint bob hair + emerald diamond hairclip + white/mint headset + sailor tunic + 3D ribbons & pleated skirt
  2. starry_3d  : Ice-mint bob hair + glowing star hairclip + deep indigo-starlight dress + twin flowing star ribbons
"""

from __future__ import annotations

import base64
import io
import json
import math
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

ROOT_DIR = Path(__file__).resolve().parent.parent
SKINS_DIR = ROOT_DIR / "assets" / "skins"
CPM_DIR = ROOT_DIR / "assets" / "cpm"

# ---------------- Color palettes (matching assets/avatar.png) ----------------

MINT_PALETTE = {
    "hair_hi": (218, 250, 248, 255),
    "hair_mid": (176, 232, 232, 255),
    "hair_sh": (128, 198, 206, 255),
    "hair_dp": (92, 160, 174, 255),
    "skin": (255, 232, 218, 255),
    "skin_sh": (244, 208, 192, 255),
    "blush": (255, 184, 188, 255),
    "eye_dk": (22, 92, 96, 255),
    "eye_md": (42, 178, 166, 255),
    "eye_hi": (146, 248, 234, 255),
    "lash": (54, 48, 62, 255),
    "mouth": (226, 126, 128, 255),
    "white": (248, 252, 254, 255),
    "white_sh": (214, 228, 238, 255),
    "headset_w": (242, 248, 252, 255),
    "headset_m": (96, 222, 196, 255),
    "headset_d": (54, 128, 126, 255),
    "gem_hi": (136, 255, 188, 255),
    "gem_md": (36, 208, 118, 255),
    "gem_dk": (18, 134, 72, 255),
    "top_main": (246, 251, 254, 255),
    "top_sh": (208, 226, 236, 255),
    "trim": (86, 204, 194, 255),
    "ribbon": (52, 186, 164, 255),
    "ribbon_dk": (30, 126, 120, 255),
    "skirt": (56, 116, 134, 255),
    "skirt_hi": (88, 178, 184, 255),
    "skirt_dp": (38, 82, 98, 255),
    "sock": (248, 252, 255, 255),
    "sock_trim": (96, 212, 198, 255),
    "shoe": (52, 66, 86, 255),
    "shoe_sole": (32, 42, 58, 255),
}

STARRY_PALETTE = dict(MINT_PALETTE)
STARRY_PALETTE.update({
    "top_main": (38, 48, 96, 255),
    "top_sh": (24, 30, 68, 255),
    "trim": (118, 240, 220, 255),
    "ribbon": (162, 138, 248, 255),
    "ribbon_dk": (98, 76, 188, 255),
    "skirt": (32, 40, 88, 255),
    "skirt_hi": (78, 108, 194, 255),
    "skirt_dp": (20, 24, 58, 255),
    "sock_trim": (168, 146, 250, 255),
    "shoe": (42, 38, 82, 255),
    "shoe_sole": (122, 232, 218, 255),
    "gem_hi": (255, 248, 182, 255),
    "gem_md": (248, 212, 96, 255),
    "gem_dk": (182, 132, 38, 255),
})


def _fill(img: Image.Image, x: int, y: int, w: int, h: int, color: tuple[int, int, int, int]) -> None:
    d = ImageDraw.Draw(img)
    d.rectangle([x, y, x + w - 1, y + h - 1], fill=color)


def _px(img: Image.Image, x: int, y: int, color: tuple[int, int, int, int]) -> None:
    if 0 <= x < img.width and 0 <= y < img.height:
        img.putpixel((x, y), color)


def paint_slim_skin(p: dict[str, tuple[int, int, int, int]], starry: bool = False) -> Image.Image:
    """Paint a crisp 64x64 Minecraft Slim (Alex 3px arm) character skin."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))

    # ==================== HEAD BASE (8x8x8) ====================
    # Top (8..15, 0..7)
    _fill(img, 8, 0, 8, 8, p["hair_mid"])
    _fill(img, 9, 1, 6, 4, p["hair_hi"])
    _fill(img, 8, 6, 8, 2, p["hair_sh"])
    for x in (10, 13):
        _px(img, x, 2, p["white"])

    # Bottom (16..23, 0..7)
    _fill(img, 16, 0, 8, 8, p["skin_sh"])
    _fill(img, 17, 6, 6, 2, p["hair_dp"])

    # Right side (0..7, 8..15)
    _fill(img, 0, 8, 8, 8, p["hair_mid"])
    _fill(img, 0, 13, 8, 3, p["hair_sh"])
    _fill(img, 6, 12, 2, 4, p["skin"])
    _fill(img, 1, 8, 6, 2, p["hair_hi"])

    # Left side (16..23, 8..15)
    _fill(img, 16, 8, 8, 8, p["hair_mid"])
    _fill(img, 16, 13, 8, 3, p["hair_sh"])
    _fill(img, 16, 12, 2, 4, p["skin"])
    _fill(img, 17, 8, 6, 2, p["hair_hi"])

    # Back (24..31, 8..15)
    _fill(img, 24, 8, 8, 8, p["hair_mid"])
    _fill(img, 25, 8, 6, 2, p["hair_hi"])
    _fill(img, 24, 13, 8, 3, p["hair_sh"])
    for x in (25, 27, 29, 30):
        _px(img, x, 14, p["hair_dp"])
        _px(img, x, 15, p["hair_dp"])

    # Front Face (8..15, 8..15)
    _fill(img, 8, 8, 8, 8, p["skin"])
    # Forehead hair & bangs
    _fill(img, 8, 8, 8, 2, p["hair_mid"])
    _fill(img, 9, 8, 6, 1, p["hair_hi"])
    for bx, bh in [(8, 4), (9, 3), (10, 2), (11, 3), (12, 2), (13, 3), (14, 3), (15, 4)]:
        for dy in range(bh):
            _px(img, bx, 8 + dy, p["hair_sh"] if dy == bh - 1 else p["hair_mid"])
    # Side locks
    _px(img, 8, 12, p["hair_mid"])
    _px(img, 8, 13, p["hair_sh"])
    _px(img, 15, 12, p["hair_mid"])
    _px(img, 15, 13, p["hair_sh"])

    # Eyes (2x2 expressive emerald-cyan anime eyes + lashes, centered nicely at y=12..13)
    for ex in (9, 13):
        _px(img, ex, 11, p["lash"])
        _px(img, ex + 1, 11, p["lash"])
        _px(img, ex, 12, p["eye_dk"])
        _px(img, ex + 1, 12, p["eye_md"])
        _px(img, ex, 13, p["eye_md"])
        _px(img, ex + 1, 13, p["eye_hi"])
    # Specular white sparkle in outer-top of each eye
    _px(img, 9, 12, p["white"])
    _px(img, 14, 12, p["white"])
    # Soft blush outside eyes (row 14) and delicate smile on row 15
    _px(img, 9, 14, p["blush"])
    _px(img, 14, 14, p["blush"])
    _px(img, 11, 15, p["mouth"])
    _px(img, 12, 15, p["mouth"])

    # ==================== HEAD OVERLAY / HAT (hair volume + headset + gem clip) ====================
    # Top headband (40..47, 0..7)
    _fill(img, 42, 3, 4, 2, p["headset_w"])
    _fill(img, 40, 3, 2, 2, p["headset_m"])
    _fill(img, 46, 3, 2, 2, p["headset_m"])
    # Soft outer hair crown tufts
    _fill(img, 40, 0, 8, 1, p["hair_hi"])
    _fill(img, 40, 7, 8, 1, p["hair_sh"])

    # Front overlay bangs + emerald hairclip + mic hint (40..47, 8..15)
    for bx in (40, 41, 43, 46, 47):
        _px(img, bx, 8, p["hair_hi"])
    _px(img, 40, 9, p["hair_mid"])
    _px(img, 47, 9, p["hair_mid"])
    _px(img, 40, 14, p["hair_sh"])
    _px(img, 47, 14, p["hair_sh"])
    # Emerald / star hairclip on viewer's right side of bangs (x=45..46, y=9..10)
    _px(img, 45, 9, p["gem_hi"])
    _px(img, 46, 9, p["gem_md"])
    _px(img, 45, 10, p["gem_md"])
    _px(img, 46, 10, p["gem_dk"])
    # Subtle sleek boom mic from left earcup hugging cheek (row 13->14)
    _px(img, 47, 13, p["headset_w"])
    _px(img, 46, 14, p["headset_w"])
    _px(img, 45, 14, p["headset_m"])

    # Right earcup overlay (32..39, 8..15)
    _fill(img, 34, 10, 4, 4, p["headset_w"])
    _fill(img, 35, 11, 2, 2, p["headset_m"])
    _fill(img, 35, 8, 2, 2, p["headset_w"])
    _px(img, 33, 15, p["hair_sh"])
    _px(img, 38, 15, p["hair_sh"])

    # Left earcup overlay (48..55, 8..15)
    _fill(img, 50, 10, 4, 4, p["headset_w"])
    _fill(img, 51, 11, 2, 2, p["headset_m"])
    _fill(img, 51, 8, 2, 2, p["headset_w"])
    _px(img, 49, 15, p["hair_sh"])
    _px(img, 54, 15, p["hair_sh"])

    # Back hair fluffy overlay (56..63, 8..15)
    _fill(img, 56, 8, 8, 2, p["hair_hi"])
    for x in (56, 58, 60, 62, 63):
        _px(img, x, 14, p["hair_sh"])
        _px(img, x, 15, p["hair_dp"])

    # ==================== TORSO BASE (8x12x4) ====================
    # Top (20..27, 16..19)
    _fill(img, 20, 16, 8, 4, p["top_main"])
    _fill(img, 22, 17, 4, 2, p["skin"])
    # Bottom (28..35, 16..19)
    _fill(img, 28, 16, 8, 4, p["skirt_dp"])

    # Front torso (20..27, 20..31)
    _fill(img, 20, 20, 8, 9, p["top_main"])
    _fill(img, 20, 20, 8, 1, p["top_sh"])
    # Sailor collar / starlight neckline
    _fill(img, 22, 20, 4, 2, p["skin"])
    _px(img, 23, 21, p["trim"])
    _px(img, 24, 21, p["trim"])
    _px(img, 21, 20, p["trim"])
    _px(img, 26, 20, p["trim"])
    _px(img, 21, 21, p["trim"])
    _px(img, 26, 21, p["trim"])
    _px(img, 22, 22, p["trim"])
    _px(img, 25, 22, p["trim"])
    # Chest bow + pendant gem
    _fill(img, 22, 23, 4, 1, p["ribbon"])
    _px(img, 23, 23, p["gem_hi"])
    _px(img, 24, 23, p["gem_md"])
    _px(img, 23, 24, p["ribbon_dk"])
    _px(img, 24, 24, p["ribbon_dk"])
    # Skirt waist & hem (20..27, 28..31)
    _fill(img, 20, 28, 8, 4, p["skirt"])
    _fill(img, 20, 28, 8, 1, p["trim"])
    for x in (21, 23, 25, 27):
        _px(img, x, 30, p["skirt_dp"])
        _px(img, x, 31, p["skirt_hi"])
    if starry:
        _px(img, 22, 26, p["gem_hi"])
        _px(img, 25, 29, p["gem_md"])
        _px(img, 21, 30, p["gem_hi"])
        _px(img, 26, 31, p["trim"])

    # Back torso (32..39, 20..31)
    _fill(img, 32, 20, 8, 9, p["top_main"])
    # Sailor collar flap on back
    _fill(img, 33, 20, 6, 4, p["top_sh"] if not starry else p["skirt_hi"])
    _fill(img, 33, 23, 6, 1, p["trim"])
    _fill(img, 32, 28, 8, 4, p["skirt"])
    _fill(img, 32, 28, 8, 1, p["trim"])
    for x in (33, 35, 37, 39):
        _px(img, x, 30, p["skirt_dp"])
    if starry:
        _px(img, 35, 26, p["gem_hi"])
        _px(img, 37, 29, p["gem_md"])

    # Sides (16..19 and 28..31, 20..31)
    for sx in (16, 28):
        _fill(img, sx, 20, 4, 9, p["top_sh"])
        _fill(img, sx, 28, 4, 4, p["skirt"])
        _fill(img, sx, 28, 4, 1, p["trim"])

    # Torso Jacket Overlay (frill / ribbon / gem pendant)
    # Front jacket (20..27, 36..47) — subtle gem accent without overwriting sailor collar
    _fill(img, 20, 44, 8, 2, p["skirt_hi"] if starry else p["white"])
    _fill(img, 20, 45, 8, 1, p["trim"])
    # Back bow overlay (32..39, 36..47)
    _fill(img, 34, 43, 4, 2, p["ribbon"])
    _px(img, 35, 45, p["ribbon_dk"])
    _px(img, 36, 45, p["ribbon_dk"])

    # ==================== ARMS (SLIM 3x12x4) ====================
    def paint_arm(bx: int, by: int) -> None:
        # Top (bx+4..bx+6, by..by+3)
        _fill(img, bx + 4, by, 3, 4, p["top_main"])
        # Bottom (bx+7..bx+9, by..by+3)
        _fill(img, bx + 7, by, 3, 4, p["skin_sh"])
        # Outer, front, inner, back (14px wide for slim arms)
        _fill(img, bx, by + 4, 14, 7, p["top_main"])
        _fill(img, bx, by + 10, 14, 1, p["trim"])
        _fill(img, bx, by + 11, 14, 5, p["skin"])
        _fill(img, bx, by + 15, 14, 1, p["skin_sh"])
        if starry:
            _fill(img, bx, by + 7, 14, 1, p["ribbon"])

    # Right arm (40, 16) + sleeve overlay (40, 32)
    paint_arm(40, 16)
    _fill(img, 40, 41, 14, 2, p["trim"])
    # Left arm (32, 48) + sleeve overlay (48, 48)
    paint_arm(32, 48)
    _fill(img, 48, 57, 14, 2, p["trim"])

    # ==================== LEGS (4x12x4) ====================
    def paint_leg(bx: int, by: int) -> None:
        # Top
        _fill(img, bx + 4, by, 4, 4, p["skirt_dp"])
        # Bottom
        _fill(img, bx + 8, by, 4, 4, p["shoe_sole"])
        # Thigh / skirt edge (0..4)
        _fill(img, bx, by + 4, 16, 2, p["skirt"])
        _fill(img, bx, by + 6, 16, 4, p["skin"])
        # White knee socks (10..13)
        _fill(img, bx, by + 10, 16, 1, p["sock_trim"])
        _fill(img, bx, by + 11, 16, 3, p["sock"])
        # Shoes (14..15)
        _fill(img, bx, by + 14, 16, 1, p["shoe"])
        _fill(img, bx, by + 15, 16, 1, p["shoe_sole"])

    # Right leg (0, 16) & Left leg (16, 48)
    paint_leg(0, 16)
    paint_leg(16, 48)
    # Sock band overlay
    _fill(img, 0, 42, 16, 1, p["sock_trim"])
    _fill(img, 0, 58, 16, 1, p["sock_trim"])

    return img


# ---------------- 4-Angle Studio Preview Renderer (Nearest-Neighbor Crisp) ----------------

def _crop_part(skin: Image.Image, box: tuple[int, int, int, int]) -> Image.Image:
    return skin.crop(box)


def render_character_view(skin: Image.Image, angle: str = "front", scale: int = 8) -> Image.Image:
    """Render clean orthographic / 3/4 view of a 64x64 Slim skin with base + overlay layers."""
    cw, ch = 18 * scale, 36 * scale
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

    def paste_layered(base_box, ov_box, dx, dy, flip_x: bool = False):
        b = _crop_part(skin, base_box)
        if flip_x:
            b = b.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        b_big = b.resize((b.width * scale, b.height * scale), Image.Resampling.NEAREST)
        canvas.alpha_composite(b_big, (int(dx * scale), int(dy * scale)))
        if ov_box is not None:
            o = _crop_part(skin, ov_box)
            if flip_x:
                o = o.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            o_big = o.resize((int(o.width * scale * 1.06), int(o.height * scale * 1.06)), Image.Resampling.NEAREST)
            ox = int(dx * scale - (o_big.width - b_big.width) / 2)
            oy = int(dy * scale - (o_big.height - b_big.height) / 2)
            canvas.alpha_composite(o_big, (ox, oy))

    cx = 9
    if angle == "front":
        paste_layered((8, 8, 16, 16), (40, 8, 48, 16), cx - 4, 2)
        paste_layered((20, 20, 28, 32), (20, 36, 28, 48), cx - 4, 10)
        paste_layered((44, 20, 47, 32), (44, 36, 47, 48), cx - 7, 10)
        paste_layered((36, 52, 39, 64), (52, 52, 55, 64), cx + 4, 10)
        paste_layered((4, 20, 8, 32), (4, 36, 8, 48), cx - 4, 22)
        paste_layered((20, 52, 24, 64), (4, 52, 8, 64), cx, 22)
    elif angle == "back":
        paste_layered((24, 8, 32, 16), (56, 8, 64, 16), cx - 4, 2)
        paste_layered((32, 20, 40, 32), (32, 36, 40, 48), cx - 4, 10)
        paste_layered((51, 20, 54, 32), (51, 36, 54, 48), cx + 4, 10)
        paste_layered((43, 52, 46, 64), (59, 52, 62, 64), cx - 7, 10)
        paste_layered((12, 20, 16, 32), (12, 36, 16, 48), cx, 22)
        paste_layered((28, 52, 32, 64), (12, 52, 16, 64), cx - 4, 22)
    elif angle == "left":
        paste_layered((16, 8, 24, 16), (48, 8, 56, 16), cx - 4, 2)
        paste_layered((28, 20, 32, 32), (28, 36, 32, 48), cx - 2, 10)
        paste_layered((24, 52, 28, 64), (8, 52, 12, 64), cx - 2, 22)
        paste_layered((39, 52, 43, 64), (55, 52, 59, 64), cx - 2, 10)
    else:  # right
        paste_layered((0, 8, 8, 16), (32, 8, 40, 16), cx - 4, 2)
        paste_layered((16, 20, 20, 32), (16, 36, 20, 48), cx - 2, 10)
        paste_layered((0, 20, 4, 32), (0, 36, 4, 48), cx - 2, 22)
        paste_layered((40, 20, 44, 32), (40, 36, 44, 48), cx - 2, 10)

    return canvas


def _load_ui_font(size: int = 16):
    from PIL import ImageFont
    for cand in (
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
    ):
        if Path(cand).exists():
            try:
                return ImageFont.truetype(cand, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def render_studio_sheet(skin: Image.Image, title: str, subtitle: str, accent: tuple[int, int, int], starry: bool = False) -> Image.Image:
    W, H = 960, 470
    bg = Image.new("RGBA", (W, H), (11, 16, 32, 255))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([-80, -90, 500, 400], fill=(*accent, 68))
    gd.ellipse([540, 80, 1080, 520], fill=(167, 139, 250, 58) if starry else (56, 189, 248, 58))
    glow = glow.filter(ImageFilter.GaussianBlur(65))
    bg.alpha_composite(glow)

    panel_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel_layer)
    pd.rounded_rectangle([14, 14, W - 14, H - 14], radius=24, fill=(17, 24, 46, 110), outline=(255, 255, 255, 36), width=2)

    views = [("front", "正面 · Front"), ("right", "右侧 · Right"), ("back", "背面 · Back"), ("left", "左侧 · Left")]
    slot_w = (W - 64) // 4
    label_font = _load_ui_font(14)
    title_font = _load_ui_font(19)
    sub_font = _load_ui_font(13)

    for i, (ang, label) in enumerate(views):
        x0 = 32 + i * slot_w
        cx = x0 + slot_w // 2
        pd.rounded_rectangle([x0 + 8, 86, x0 + slot_w - 8, H - 28], radius=18, fill=(255, 255, 255, 16), outline=(255, 255, 255, 30), width=1)
        pd.ellipse([cx - 54, H - 84, cx + 54, H - 62], fill=(0, 0, 0, 95))

    bg.alpha_composite(panel_layer)

    d = ImageDraw.Draw(bg)
    for i, (ang, label) in enumerate(views):
        x0 = 32 + i * slot_w
        cx = x0 + slot_w // 2
        char_img = render_character_view(skin, angle=ang, scale=8)
        bg.alpha_composite(char_img, (cx - char_img.width // 2, 102))
        bbox = d.textbbox((0, 0), label, font=label_font)
        tw = bbox[2] - bbox[0]
        d.text((cx - tw // 2, H - 52), label, font=label_font, fill=(226, 232, 240, 235))

    d.ellipse([36, 36, 50, 50], fill=(*accent, 255))
    d.text((60, 28), title, font=title_font, fill=(248, 250, 252, 255))
    d.text((60, 53), subtitle, font=sub_font, fill=(148, 163, 184, 240))
    return bg


# ---------------- Valid CPM v1 `.cpmproject` Builder ----------------

def _cube(name: str, pos: list[float], size: list[float], offset: list[float], u: int, v: int,
          color: int = 0xFFFFFF, rot: list[float] | None = None, glow: bool = False,
          mirror: bool = False, mc_scale: float = 0.0, children: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    node: dict[str, Any] = {
        "name": name,
        "show": True,
        "texture": True,
        "textureSize": 1,
        "offset": {"x": offset[0], "y": offset[1], "z": offset[2]},
        "pos": {"x": pos[0], "y": pos[1], "z": pos[2]},
        "rotation": {"x": (rot or [0, 0, 0])[0], "y": (rot or [0, 0, 0])[1], "z": (rot or [0, 0, 0])[2]},
        "size": {"x": size[0], "y": size[1], "z": size[2]},
        "scale": {"x": 1.0, "y": 1.0, "z": 1.0},
        "u": u,
        "v": v,
        "color": color,
        "glow": glow,
        "mirror": mirror,
        "mcScale": mc_scale,
        "recolor": False,
        "hidden": False,
        "children": children or [],
    }
    return node


def _anim_json(name: str, frames: list[dict[str, Any]], duration_ms: int = 1200, loop: bool = False) -> dict[str, Any]:
    return {
        "name": name,
        "additive": False,
        "loop": loop,
        "duration": duration_ms,
        "priority": 0,
        "command": False,
        "layerCtrl": False,
        "order": 0,
        "frames": frames,
    }


def _gesture_frame(part_transforms: list[tuple[str, list[float], list[float]]]) -> dict[str, Any]:
    return {
        "components": [
            {
                "storeID": part_id,
                "pos": {"x": pos[0], "y": pos[1], "z": pos[2]},
                "rot": {"x": rot[0], "y": rot[1], "z": rot[2]},
                "scale": {"x": 1.0, "y": 1.0, "z": 1.0},
                "show": True,
                "color": 0xFFFFFF,
            }
            for part_id, pos, rot in part_transforms
        ]
    }


def build_cpm_project(skin: Image.Image, out_path: Path, model_id: str, starry: bool = False) -> dict[str, Any]:
    """Build a valid CPM v1 .cpmproject ZIP archive with 3D hair/headset/ribbons/skirt + 10 gesture animations."""
    head_children = [
        # 3D side hair tufts
        _cube("HairLock_L", [-4.6, -5.2, -3.5], [1.4, 7.2, 2.2], [0, 0, 0], 16, 8, rot=[0, 0, 6]),
        _cube("HairLock_R", [3.2, -5.2, -3.5], [1.4, 7.2, 2.2], [0, 0, 0], 0, 8, rot=[0, 0, -6]),
        # 3D back bob volume
        _cube("HairBack_Volume", [-4.5, -7.8, 3.3], [9.0, 8.6, 1.8], [0, 0, 0], 24, 8),
        # 3D white & mint gaming headset band + glowing earcups
        _cube("Headset_Band", [-4.9, -8.9, -0.8], [9.8, 1.0, 1.6], [0, 0, 0], 42, 3),
        _cube("Headset_Cup_L", [-5.4, -5.6, -1.6], [1.2, 3.4, 3.2], [0, 0, 0], 48, 10, glow=True),
        _cube("Headset_Cup_R", [4.2, -5.6, -1.6], [1.2, 3.4, 3.2], [0, 0, 0], 34, 10, glow=True),
        _cube("Headset_Mic", [-4.6, -2.1, -4.6], [0.5, 0.5, 3.4], [0, 0, 0], 45, 14, rot=[-12, -18, 0]),
        # Glowing emerald / star hairclip
        _cube("HairClip_Gem", [-3.8, -6.9, -4.7], [1.6, 1.6, 0.7], [0, 0, 0], 45, 9, rot=[0, 0, 18], glow=True),
    ]
    if starry:
        head_children.extend([
            _cube("Star_Hairpin_A", [2.6, -7.2, -4.6], [1.4, 1.4, 0.6], [0, 0, 0], 45, 9, rot=[0, 0, 45], glow=True),
            _cube("TwinRibbon_L", [-5.2, -4.2, 2.2], [1.2, 8.2, 1.2], [0, 0, 0], 34, 43, rot=[12, 0, 14]),
            _cube("TwinRibbon_R", [4.0, -4.2, 2.2], [1.2, 8.2, 1.2], [0, 0, 0], 34, 43, rot=[12, 0, -14]),
        ])

    body_children = [
        # 3D pleated skirt flare
        _cube("Skirt_Front", [-4.4, 8.6, -2.6], [8.8, 3.8, 1.2], [0, 0, 0], 20, 28, rot=[-14, 0, 0]),
        _cube("Skirt_Back", [-4.4, 8.6, 1.4], [8.8, 3.8, 1.2], [0, 0, 0], 32, 28, rot=[14, 0, 0]),
        _cube("Skirt_Side_L", [-4.8, 8.6, -2.2], [1.2, 3.8, 4.4], [0, 0, 0], 16, 28, rot=[0, 0, 14]),
        _cube("Skirt_Side_R", [3.6, 8.6, -2.2], [1.2, 3.8, 4.4], [0, 0, 0], 28, 28, rot=[0, 0, -14]),
        # Chest emerald pendant / ribbon bow
        _cube("Bow_Center", [-1.6, 2.8, -2.5], [3.2, 1.5, 0.7], [0, 0, 0], 22, 23, glow=True),
        _cube("Back_Bow", [-2.4, 7.6, 2.2], [4.8, 2.0, 0.8], [0, 0, 0], 34, 43),
    ]
    if starry:
        body_children.extend([
            _cube("Star_Tail_L", [-2.8, 9.6, 2.8], [1.8, 6.8, 0.6], [0, 0, 0], 32, 43, rot=[22, 0, 10]),
            _cube("Star_Tail_R", [1.0, 9.6, 2.8], [1.8, 6.8, 0.6], [0, 0, 0], 32, 43, rot=[22, 0, -10]),
            _cube("Star_Pendant", [-0.8, 11.4, 3.6], [1.6, 1.6, 0.6], [0, 0, 0], 45, 9, rot=[0, 0, 45], glow=True),
        ])

    elements = [
        {"id": "head", "show": True, "showInEditor": True, "locked": False, "pos": {"x": 0.0, "y": 0.0, "z": 0.0}, "rotation": {"x": 0.0, "y": 0.0, "z": 0.0}, "dup": False, "disableVanillaAnim": False, "name": "", "nameColor": 0, "children": head_children},
        {"id": "body", "show": True, "showInEditor": True, "locked": False, "pos": {"x": 0.0, "y": 0.0, "z": 0.0}, "rotation": {"x": 0.0, "y": 0.0, "z": 0.0}, "dup": False, "disableVanillaAnim": False, "name": "", "nameColor": 0, "children": body_children},
        {"id": "left_arm", "show": True, "showInEditor": True, "locked": False, "pos": {"x": 0.0, "y": 0.0, "z": 0.0}, "rotation": {"x": 0.0, "y": 0.0, "z": 0.0}, "dup": False, "disableVanillaAnim": False, "name": "", "nameColor": 0, "children": []},
        {"id": "right_arm", "show": True, "showInEditor": True, "locked": False, "pos": {"x": 0.0, "y": 0.0, "z": 0.0}, "rotation": {"x": 0.0, "y": 0.0, "z": 0.0}, "dup": False, "disableVanillaAnim": False, "name": "", "nameColor": 0, "children": []},
        {"id": "left_leg", "show": True, "showInEditor": True, "locked": False, "pos": {"x": 0.0, "y": 0.0, "z": 0.0}, "rotation": {"x": 0.0, "y": 0.0, "z": 0.0}, "dup": False, "disableVanillaAnim": False, "name": "", "nameColor": 0, "children": []},
        {"id": "right_leg", "show": True, "showInEditor": True, "locked": False, "pos": {"x": 0.0, "y": 0.0, "z": 0.0}, "rotation": {"x": 0.0, "y": 0.0, "z": 0.0}, "dup": False, "disableVanillaAnim": False, "name": "", "nameColor": 0, "children": []},
    ]

    config_json = {
        "version": 1,
        "skinType": "slim",
        "skinSize": {"x": 64, "y": 64},
        "textures": {"skin": {"customGridSize": False, "anim": []}},
        "modelId": model_id,
        "hideHeadIfSkull": True,
        "removeArmorOffset": True,
        "enableInvisGlow": True,
        "elements": elements,
    }

    # 10 gesture animations matching `bot/src/body.js` & `AGENTS.md` emote names
    gestures = {
        "happy": _anim_json("happy", [
            _gesture_frame([("head", [0, -0.6, 0], [-10, 0, -8]), ("left_arm", [0, 0, 0], [-45, 0, -25]), ("right_arm", [0, 0, 0], [-45, 0, 25])]),
            _gesture_frame([("head", [0, 0.3, 0], [8, 0, 8]), ("left_arm", [0, 0, 0], [-65, 0, -35]), ("right_arm", [0, 0, 0], [-65, 0, 35])]),
        ], 900, loop=True),
        "wave": _anim_json("wave", [
            _gesture_frame([("right_arm", [0, 0, 0], [-135, 0, 25]), ("head", [0, 0, 0], [0, -6, 8])]),
            _gesture_frame([("right_arm", [0, 0, 0], [-145, 0, -15]), ("head", [0, 0, 0], [0, -6, 8])]),
        ], 700, loop=True),
        "shy": _anim_json("shy", [
            _gesture_frame([("head", [0, 0.4, 0], [14, -8, -10]), ("left_arm", [0, 0, 0], [-55, 22, 18]), ("right_arm", [0, 0, 0], [-55, -22, -18])]),
        ], 1200, loop=False),
        "starry": _anim_json("starry", [
            _gesture_frame([("head", [0, -0.3, 0], [-14, 0, 0]), ("left_arm", [0, 0, 0], [-70, 15, 0]), ("right_arm", [0, 0, 0], [-70, -15, 0])]),
        ], 1200, loop=False),
        "angry": _anim_json("angry", [
            _gesture_frame([("head", [0, 0, 0], [8, 12, 0]), ("left_arm", [0, 0, 0], [-15, 0, -35]), ("right_arm", [0, 0, 0], [-15, 0, 35])]),
            _gesture_frame([("head", [0, 0, 0], [8, -12, 0]), ("left_arm", [0, 0, 0], [-20, 0, -38]), ("right_arm", [0, 0, 0], [-20, 0, 38])]),
        ], 700, loop=True),
        "sad": _anim_json("sad", [
            _gesture_frame([("head", [0, 0.6, 0], [26, 0, 0]), ("left_arm", [0, 0.4, 0], [12, 0, 8]), ("right_arm", [0, 0.4, 0], [12, 0, -8])]),
        ], 1600, loop=False),
        "sleepy": _anim_json("sleepy", [
            _gesture_frame([("head", [0, 0.4, 0], [18, 0, -14])]),
            _gesture_frame([("head", [0, 0.5, 0], [24, 0, -10])]),
        ], 1800, loop=True),
        "hug": _anim_json("hug", [
            _gesture_frame([("left_arm", [0, 0, 0], [-85, 22, 0]), ("right_arm", [0, 0, 0], [-85, -22, 0]), ("head", [0, 0, 0], [6, 0, 8])]),
        ], 1400, loop=False),
        "pet": _anim_json("pet", [
            _gesture_frame([("head", [0, 0.6, 0], [10, 0, 14])]),
            _gesture_frame([("head", [0, 0.2, 0], [4, 0, -14])]),
        ], 800, loop=True),
        "think": _anim_json("think", [
            _gesture_frame([("head", [0, 0, 0], [-6, 10, -12]), ("right_arm", [0, 0, 0], [-75, -28, 0])]),
        ], 1500, loop=False),
    }

    skin_buf = io.BytesIO()
    skin.save(skin_buf, format="PNG")
    skin_bytes = skin_buf.getvalue()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("config.json", json.dumps(config_json, ensure_ascii=False, indent=2))
        zf.writestr("skin.png", skin_bytes)
        for gname, gobj in gestures.items():
            zf.writestr(f"animations/g_{gname}.json", json.dumps(gobj, ensure_ascii=False, indent=2))

    # Also write compact base64 bundle pointer for panel export/info
    b64_path = out_path.with_suffix(".b64")
    b64_path.write_text(base64.b64encode(out_path.read_bytes()).decode("ascii"), encoding="ascii")

    return {"project": str(out_path), "size": out_path.stat().st_size, "gestures": list(gestures.keys())}


def main() -> int:
    SKINS_DIR.mkdir(parents=True, exist_ok=True)
    CPM_DIR.mkdir(parents=True, exist_ok=True)

    mint_skin = paint_slim_skin(MINT_PALETTE, starry=False)
    mint_skin.save(SKINS_DIR / "xiaoyi_slim.png")
    mint_sheet = render_studio_sheet(mint_skin, "Xiaoyi Mint 3D", "64x64 Slim + CPM 3D Headset & Skirt", (52, 211, 153), starry=False)
    mint_sheet.save(SKINS_DIR / "xiaoyi_preview.png")
    mint_sheet.save(CPM_DIR / "xiaoyi_mint_3d_preview.png")
    m_info = build_cpm_project(mint_skin, CPM_DIR / "xiaoyi_mint_3d.cpmproject", "xiaoyi_mint_3d", starry=False)

    starry_skin = paint_slim_skin(STARRY_PALETTE, starry=True)
    starry_skin.save(SKINS_DIR / "xiaoyi_starry_slim.png")
    starry_sheet = render_studio_sheet(starry_skin, "Xiaoyi Starry 3D", "64x64 Slim + CPM 3D Starlight Dress", (167, 139, 250), starry=True)
    starry_sheet.save(SKINS_DIR / "xiaoyi_starry_preview.png")
    starry_sheet.save(CPM_DIR / "xiaoyi_starry_3d_preview.png")
    s_info = build_cpm_project(starry_skin, CPM_DIR / "xiaoyi_starry_3d.cpmproject", "xiaoyi_starry_3d", starry=True)

    print(json.dumps({"ok": True, "mint_3d": m_info, "starry_3d": s_info}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
