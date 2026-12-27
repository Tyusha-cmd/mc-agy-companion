#!/usr/bin/env python3
"""Generate Xiaoyi's high-craft 64x64 Minecraft Slim anime skins, studio previews,
and valid CPM v1 `.cpmproject` 3D models.

Variants (v7.0 — complete pixel-art overhaul):
  1. mint_3d    : 青柠学院 (Soft ivory-silver -> muted sage-mint hair, cream cardigan over slate-navy sailor dress)
  2. sakura_3d  : 樱猫卫衣 (Milk-tea rose-blonde hair, cat-ear pastel hoodie, cozy denim skirt & mocha boots)
  3. starry_3d  : 星穹魔女 (Midnight indigo -> glacier blue long hair, antique-gold capelet & starry layered skirt)
"""

from __future__ import annotations

import base64
import io
import json
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT_DIR = Path(__file__).resolve().parent.parent
SKINS_DIR = ROOT_DIR / "assets" / "skins"
CPM_DIR = ROOT_DIR / "assets" / "cpm"

RGBA = tuple[int, int, int, int]


def _c(hx: str, a: int = 255) -> RGBA:
    h = hx.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


# ---------------- Curated Hue-Shifted Anime Palettes ----------------

SKIN_WARM = {
    "s0": _c("#FFFAF6"),  # specular peach highlight
    "s1": _c("#FFF0E6"),  # porcelain peach base
    "s2": _c("#F8DEC9"),  # soft warm mid-shade
    "s3": _c("#EBC5AE"),  # hair-cast forehead / neck AO shadow
    "blush": _c("#F5BEB8"),  # delicate peach-rose blush (subtle!)
    "sclera_hi": _c("#FCFBFC"),
    "sclera_lo": _c("#EAE3E6"),
}

MINT_CFG: dict[str, Any] = {
    "id": "mint_3d",
    "filename": "xiaoyi_slim.png",
    "preview": "xiaoyi_preview.png",
    "cpm_name": "xiaoyi_mint_3d",
    "title": "青柠学院 · Mint Sailor",
    "subtitle": "64x64 Slim · 柔雾薄荷渐变长发 + 奶白针织水手裙",
    "accent": (110, 198, 178),
    "style": "mint",
    "hair": [_c("#365C63"), _c("#53858A"), _c("#74AAA8"), _c("#9BCBC5"), _c("#C2E4DE"), _c("#E4F5F2")],
    "hair_root": [_c("#5C878B"), _c("#84B2B0"), _c("#AAD1CB"), _c("#CBE5DF"), _c("#E2F2EE"), _c("#F5FCFA")],
    "lash": _c("#47525E"),
    "eye": (_c("#1F4E5A"), _c("#2F7F86"), _c("#59B5AE"), _c("#B4EFE5")),
    "ribbon": [_c("#366668"), _c("#4D8E8A"), _c("#74B7AC")],
    "hairclip": [_c("#3D7A6E"), _c("#72C2AD"), _c("#B8ECDC")],
    "top": [_c("#CFD5DD"), _c("#E5E8EE"), _c("#F4F4F5"), _c("#FFFFFF")],
    "collar": [_c("#2B384B"), _c("#3C4E66"), _c("#516885")],
    "collar_line": _c("#DFE7EC"),
    "skirt": [_c("#232F3F"), _c("#324258"), _c("#455A74"), _c("#59708D")],
    "sock": [_c("#D5DCE4"), _c("#ECEFF3"), _c("#FAFCFD")],
    "sock_stripe": _c("#76B5A8"),
    "shoe": [_c("#402A22"), _c("#5E3F33"), _c("#7C5646")],
    "sole": _c("#281A15"),
    "back_hair_len": 7,
}

SAKURA_CFG: dict[str, Any] = {
    "id": "sakura_3d",
    "filename": "xiaoyi_sakura_slim.png",
    "preview": "xiaoyi_sakura_preview.png",
    "cpm_name": "xiaoyi_sakura_3d",
    "title": "樱猫卫衣 · Sakura Hoodie",
    "subtitle": "64x64 Slim · 奶茶粉金猫耳卫衣 + 丹宁百褶裙",
    "accent": (232, 148, 172),
    "style": "sakura",
    "hair": [_c("#724253"), _c("#9C5E70"), _c("#BE7D8C"), _c("#D6A0AA"), _c("#E8C3C8"), _c("#F7E6E4")],
    "hair_root": [_c("#8B5C60"), _c("#B07E7E"), _c("#CFA49F"), _c("#E4C4BD"), _c("#F0DDD7"), _c("#FBF2EE")],
    "lash": _c("#5E3F4A"),
    "eye": (_c("#5D2D46"), _c("#9A4C6B"), _c("#D68598"), _c("#FAD0C2")),
    "ribbon": [_c("#B56278"), _c("#D9869A"), _c("#F2B6C4")],
    "hairclip": [_c("#C67387"), _c("#E89CAF"), _c("#FBD8DF")],
    "top": [_c("#DFB8BE"), _c("#F0D4D6"), _c("#F8E8E6"), _c("#FFF7F5")],
    "collar": [_c("#D89AA8"), _c("#E8B4C0"), _c("#F6D4DC")],
    "collar_line": _c("#FFFFFF"),
    "skirt": [_c("#36455E"), _c("#4A5D7C"), _c("#63799B"), _c("#7D94B5")],
    "sock": [_c("#D9D3D8"), _c("#EFEAEF"), _c("#FCF9FA")],
    "sock_stripe": _c("#E5A2B2"),
    "shoe": [_c("#4A342C"), _c("#6B4C40"), _c("#8B6759")],
    "sole": _c("#2F201B"),
    "back_hair_len": 6,
}

STARRY_CFG: dict[str, Any] = {
    "id": "starry_3d",
    "filename": "xiaoyi_starry_slim.png",
    "preview": "xiaoyi_starry_preview.png",
    "cpm_name": "xiaoyi_starry_3d",
    "title": "星穹魔女 · Starry Atelier",
    "subtitle": "64x64 Slim · 午夜蓝星辰渐变 + 鎏金披肩礼裙",
    "accent": (122, 162, 240),
    "style": "starry",
    "hair": [_c("#191F3A"), _c("#28355E"), _c("#3E5285"), _c("#5C78B2"), _c("#88A9DB"), _c("#CFE0F7")],
    "hair_root": [_c("#1E2546"), _c("#2E3B6B"), _c("#465891"), _c("#657EB8"), _c("#90ACE0"), _c("#DCE8FA")],
    "lash": _c("#252B46"),
    "eye": (_c("#1D235C"), _c("#3A4BA2"), _c("#6F88DC"), _c("#C8D8FF")),
    "ribbon": [_c("#8C6932"), _c("#C49A4E"), _c("#E8CA7A")],
    "hairclip": [_c("#A37D34"), _c("#E2BD62"), _c("#FFF2B8")],
    "top": [_c("#D4DAE6"), _c("#EAEDF4"), _c("#F7F8FB"), _c("#FFFFFF")],
    "collar": [_c("#1A2240"), _c("#28345C"), _c("#3B4D80")],
    "collar_line": _c("#DFC070"),
    "skirt": [_c("#141932"), _c("#1E274B"), _c("#2E3C6E"), _c("#445791")],
    "sock": [_c("#181D34"), _c("#242C4A"), _c("#333E63")],
    "sock_stripe": _c("#D4B05D"),
    "shoe": [_c("#181C2E"), _c("#282F4B"), _c("#3B4469")],
    "sole": _c("#0F1220"),
    "back_hair_len": 8,
}


def _px(img: Image.Image, x: int, y: int, col: RGBA) -> None:
    if 0 <= x < img.width and 0 <= y < img.height:
        img.putpixel((x, y), col)


def _fill(img: Image.Image, x: int, y: int, w: int, h: int, col: RGBA) -> None:
    for yy in range(y, y + h):
        for xx in range(x, x + w):
            _px(img, xx, yy, col)


def _lerp_color(c1: RGBA, c2: RGBA, t: float) -> RGBA:
    t = max(0.0, min(1.0, t))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
        255,
    )


def _hair_tone(cfg: dict[str, Any], u: int, v_frac: float, halo: bool = False) -> RGBA:
    """Compute a silky hue-shifted hair pixel blending root->tips gradient with vertical strands & halo."""
    tip = cfg["hair"]
    root = cfg["hair_root"]
    # Vertical strand variation so hair reads as layered silky locks, never flat paint
    strand_bias = ((u * 7 + 3) % 5 - 2) * 0.055
    t = max(0.0, min(1.0, v_frac + strand_bias))
    # Map v_frac to index 0..5 (0 = deepest shadow, 5 = brightest highlight)
    if halo:
        return _lerp_color(root[3], tip[4], 0.45 if (u % 2 == 0) else 0.72)
    # Slight smooth transition from crown (root) down to lower tips (tip)
    grad = [
        _lerp_color(root[i], tip[i], min(1.0, max(0.0, v_frac * 1.15)))
        for i in range(6)
    ]
    # Vertical wave brightness: alternating soft highlight & shadow strands
    if v_frac < 0.16:
        idx = 4 if (u % 2 == 0) else 3
    elif v_frac < 0.38:
        idx = 4 if (u % 3 == 1) else 3
    elif v_frac < 0.65:
        idx = 3 if (u % 2 == 0) else 2
    elif v_frac < 0.85:
        idx = 2 if (u % 3 != 0) else 1
    else:
        idx = 1 if (u % 2 == 0) else 0
    # Apply subtle strand contrast
    if strand_bias > 0.07 and idx < 5:
        idx += 1
    elif strand_bias < -0.07 and idx > 0:
        idx -= 1
    return grad[idx]


def paint_anime_slim_skin(cfg: dict[str, Any]) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    S = SKIN_WARM
    style = cfg["style"]
    H = cfg["hair"]
    HR = cfg["hair_root"]
    eye_dk, eye_md, eye_hi, eye_gl = cfg["eye"]
    lash = cfg["lash"]
    rib = cfg["ribbon"]
    clip = cfg["hairclip"]
    top = cfg["top"]
    col = cfg["collar"]
    sk = cfg["skirt"]
    sock = cfg["sock"]
    shoe = cfg["shoe"]

    # ==================== 1. HEAD BASE (8x8x8) ====================
    # Top (8..15, 0..7): center hair parting + soft radial sheen
    for y in range(8):
        for x in range(8):
            dist_part = abs(x - 3.5)
            v = 0.08 + (y / 7.0) * 0.28 + (dist_part / 4.0) * 0.18
            halo = (y in (2, 3) and x in (1, 2, 5, 6))
            c = _hair_tone(cfg, x, v, halo=halo)
            if x in (3, 4) and y in (2, 3, 4):
                c = _lerp_color(HR[1], H[2], 0.35)  # subtle crown part depth
            _px(img, 8 + x, y, c)

    # Bottom (16..23, 0..7): warm neck shadow + back hair underside
    for y in range(8):
        for x in range(8):
            if y >= 5:
                _px(img, 16 + x, y, H[1] if x % 2 == 0 else H[0])
            else:
                _px(img, 16 + x, y, S["s2"] if y < 3 else S["s3"])

    # Side heads (Right: 0..7,8..15; Left: 16..23,8..15)
    for is_left, ox in ((False, 0), (True, 16)):
        for y in range(8):
            for x in range(8):
                # Distance from front face edge
                fx = (7 - x) if not is_left else x
                # Peek of warm peach ear/jaw near front-bottom
                if fx <= 1 and y >= 5:
                    _px(img, ox + x, 8 + y, S["s2"] if y == 5 else S["s1"])
                    continue
                if fx == 0 and y == 4:
                    _px(img, ox + x, 8 + y, S["s3"])
                    continue
                halo = (y == 2 and 1 <= x <= 6)
                c = _hair_tone(cfg, x + (3 if is_left else 0), y / 7.0, halo=halo)
                if y == 7:
                    c = H[0] if x % 2 == 0 else H[1]
                _px(img, ox + x, 8 + y, c)

    # Back head (24..31, 8..15): silky curtain + graceful halo ring
    for y in range(8):
        for x in range(8):
            halo = (y == 2 and 1 <= x <= 6) or (y == 3 and x in (0, 7))
            c = _hair_tone(cfg, x, y / 7.0, halo=halo)
            if y == 7 and x in (0, 3, 4, 7):
                c = H[0]
            _px(img, 24 + x, 8 + y, c)

    # Front Face (8..15, 8..15) — THE MOST IMPORTANT 64 PIXELS
    # Clean warm porcelain base with subtle cheek/forehead shading
    for y in range(8):
        for x in range(8):
            if y <= 1:
                c = S["s3"]  # hair-cast forehead shadow
            elif y == 2:
                c = S["s2"]
            elif y == 7 and x in (0, 7):
                c = S["s2"]
            elif y == 7 and x in (3, 4):
                c = S["s0"]  # cute lit chin center
            else:
                c = S["s1"]
            _px(img, 8 + x, 8 + y, c)

    # Base-layer inner bangs (tapered, natural, NEVER a flat brick)
    bang_heights = (5, 4, 3, 2, 2, 3, 4, 5)
    for x, bh in enumerate(bang_heights):
        for y in range(bh):
            # Subtle hair halo row across forehead top
            halo = (y == 1 and x in (1, 2, 5, 6))
            c = _hair_tone(cfg, x, y / 6.0, halo=halo)
            if y == bh - 1:
                c = _lerp_color(c, H[1], 0.35)
            _px(img, 8 + x, 8 + y, c)
    # Soft side framing locks hugging cheek outer edges
    _px(img, 8, 13, H[2]); _px(img, 8, 14, H[1]); _px(img, 8, 15, H[0])
    _px(img, 15, 13, H[2]); _px(img, 15, 14, H[1]); _px(img, 15, 15, H[0])

    # Sparkling NameMC-style 2x2 Anime Gem Eyes (y=12..13, curved upper lash at y=11)
    spec_white = _c("#FFFFFF")
    # Viewer-left eye (x=9..10)
    _px(img, 9, 11, _lerp_color(S["s2"], lash, 0.35))
    _px(img, 10, 11, lash)
    _px(img, 9, 12, spec_white)
    _px(img, 10, 12, eye_dk)
    _px(img, 9, 13, eye_gl)
    _px(img, 10, 13, eye_hi)
    # Viewer-right eye (x=13..14)
    _px(img, 13, 11, lash)
    _px(img, 14, 11, _lerp_color(S["s2"], lash, 0.35))
    _px(img, 13, 12, eye_dk)
    _px(img, 14, 12, spec_white)
    _px(img, 13, 13, eye_hi)
    _px(img, 14, 13, eye_gl)
    # Clean porcelain bridge + tiny gentle blush + subtle warm smile shadow
    _px(img, 11, 12, S["s1"]); _px(img, 12, 12, S["s1"])
    _px(img, 11, 13, S["s0"]); _px(img, 12, 13, S["s0"])
    _px(img, 9, 14, S["blush"])
    _px(img, 14, 14, S["blush"])
    _px(img, 11, 14, _lerp_color(S["s1"], S["blush"], 0.25))
    _px(img, 12, 14, _lerp_color(S["s1"], S["blush"], 0.25))
    # Subtle jaw softness on bottom edge
    _px(img, 9, 15, S["s2"])
    _px(img, 14, 15, S["s2"])

    # ==================== 2. HEAD OVERLAY / HAT (32..63, 0..15) ====================
    # Fluffy layered outer bangs (leaves eyes 100% open & bright!)
    for x in (0, 1, 3, 4, 6, 7):
        _px(img, 40 + x, 8, HR[4] if x in (1, 3, 6) else HR[3])
    _px(img, 40, 9, HR[3]); _px(img, 41, 9, HR[2]); _px(img, 43, 9, HR[2]); _px(img, 44, 9, HR[3]); _px(img, 46, 9, HR[2]); _px(img, 47, 9, HR[3])
    _px(img, 40, 10, H[3]); _px(img, 41, 10, H[1]); _px(img, 44, 10, H[1]); _px(img, 47, 10, H[3])
    # Wispy side strands gently framing lower cheeks
    _px(img, 40, 11, H[2]); _px(img, 40, 12, H[2]); _px(img, 40, 13, H[1]); _px(img, 40, 14, H[0])
    _px(img, 47, 11, H[2]); _px(img, 47, 12, H[2]); _px(img, 47, 13, H[1]); _px(img, 47, 14, H[0])

    # Top overlay subtle crown volume / ahoge & style-specific accessories
    _px(img, 42, 1, HR[4]); _px(img, 45, 1, HR[4])
    _px(img, 40, 0, HR[3]); _px(img, 47, 0, HR[3])
    _px(img, 40, 7, H[2]); _px(img, 47, 7, H[2])

    # Side overlay volume curls (right: 32..39, left: 48..55)
    for ox, is_left in ((32, False), (48, True)):
        _fill(img, ox + 1, 8, 6, 1, HR[4])
        for y in range(1, 5):
            for x in (0, 2, 5, 7):
                if y == 1 and x in (2, 5):
                    _px(img, ox + x, 8 + y, _lerp_color(HR[3], HR[4], 0.5))
        # Lower fluffy hair curl framing neck
        _px(img, ox + (6 if not is_left else 1), 13, H[2])
        _px(img, ox + (6 if not is_left else 1), 14, H[1])
        _px(img, ox + (5 if not is_left else 2), 14, H[2])
        _px(img, ox + (4 if not is_left else 3), 15, H[1])
        _px(img, ox + (6 if not is_left else 1), 15, H[0])

    # Back overlay hair volume (56..63, 8..15)
    for x in range(8):
        _px(img, 56 + x, 8, HR[3] if x % 2 == 0 else HR[4])
    for x in (0, 2, 5, 7):
        _px(img, 56 + x, 13, H[2])
        _px(img, 56 + x, 14, H[1])
    for x in (1, 3, 4, 6):
        _px(img, 56 + x, 15, H[0])

    if style == "mint":
        # Delicate pastel mint side bow clip (tucked cleanly at upper-right temple — NOT over eyes!)
        _px(img, 46, 8, clip[2]); _px(img, 47, 8, clip[1])
        _px(img, 46, 9, clip[1]); _px(img, 47, 9, clip[0])
        _px(img, 48, 8, clip[2]); _px(img, 49, 8, clip[1]); _px(img, 48, 9, clip[1])
        # White-and-mint subtle ribbon headband accent on top
        for x in range(2, 6):
            _px(img, 40 + x, 3, top[3])
        _px(img, 41, 3, clip[1]); _px(img, 46, 3, clip[1])
    elif style == "sakura":
        # Crisp unmistakable 2x2 triangular cat ears on front & side head overlay
        _px(img, 40, 8, H[1]); _px(img, 41, 8, col[0])
        _px(img, 40, 9, col[0]); _px(img, 41, 9, clip[2])
        _px(img, 46, 8, col[0]); _px(img, 47, 8, H[1])
        _px(img, 46, 9, clip[2]); _px(img, 47, 9, col[0])
        # Matching side ear backing (right side: x=33..34, left side: x=53..54)
        _px(img, 33, 8, H[1]); _px(img, 34, 8, col[0])
        _px(img, 33, 9, top[3]); _px(img, 34, 9, clip[2])
        _px(img, 53, 8, col[0]); _px(img, 54, 8, H[1])
        _px(img, 53, 9, clip[2]); _px(img, 54, 9, top[3])
        # Cute hood seam ribbon across top overlay
        for x in range(8):
            _px(img, 40 + x, 4, top[2] if x in (0, 7) else top[3])
        # Cozy side blush pom tufts
        _px(img, 40, 12, clip[1]); _px(img, 47, 12, clip[1])
    else:  # starry
        # Crisp antique-gold crescent/star hairpin on viewer-right upper hair
        _px(img, 46, 9, clip[2]); _px(img, 45, 9, clip[1])
        _px(img, 46, 10, clip[1]); _px(img, 47, 9, clip[0])
        # Subtle starry ribbon band over crown
        for x in range(8):
            _px(img, 40 + x, 3, col[2] if x % 2 == 0 else col[1])
        _px(img, 42, 3, clip[2]); _px(img, 45, 3, clip[1])
        # Delicate silver hair twinkle on left lock
        _px(img, 41, 10, clip[2])

    # ==================== 3. TORSO BASE (8x12x4) ====================
    # Top (20..27, 16..19): neck skin & shoulder knit
    _fill(img, 20, 16, 8, 4, top[2])
    _fill(img, 22, 17, 4, 2, S["s2"])
    _px(img, 23, 17, S["s1"]); _px(img, 24, 17, S["s1"])
    # Bottom (28..35, 16..19)
    _fill(img, 28, 16, 8, 4, sk[0])

    # Front Torso (20..27, 20..31)
    if style == "mint":
        # Cream knit cardigan over crisp slate-navy sailor collar + soft teal ribbon
        _fill(img, 20, 20, 8, 8, top[2])
        # Subtle vertical knit ribbing
        for x in (0, 2, 5, 7):
            for y in range(2, 8):
                _px(img, 20 + x, 20 + y, top[1])
        # Side ambient occlusion under arms
        for y in range(8):
            _px(img, 20, 20 + y, top[0])
            _px(img, 27, 20 + y, top[0])
        # Sailor collar V-shape
        _fill(img, 20, 20, 8, 1, col[1])
        _px(img, 20, 21, col[0]); _px(img, 21, 21, col[1]); _px(img, 22, 21, col[2]); _px(img, 23, 21, S["s2"]); _px(img, 24, 21, S["s2"]); _px(img, 25, 21, col[2]); _px(img, 26, 21, col[1]); _px(img, 27, 21, col[0])
        _px(img, 21, 22, col[0]); _px(img, 22, 22, col[1]); _px(img, 23, 22, top[3]); _px(img, 24, 22, top[3]); _px(img, 25, 22, col[1]); _px(img, 26, 22, col[0])
        # Crisp white collar trim lines
        _px(img, 21, 20, cfg["collar_line"]); _px(img, 26, 20, cfg["collar_line"])
        _px(img, 22, 21, cfg["collar_line"]); _px(img, 25, 21, cfg["collar_line"])
        # Cute ribbon bow
        _px(img, 22, 23, rib[1]); _px(img, 23, 23, rib[2]); _px(img, 24, 23, rib[2]); _px(img, 25, 23, rib[1])
        _px(img, 23, 24, rib[0]); _px(img, 24, 24, rib[0])
        # Soft cardigan buttons & waist hem shadow
        _px(img, 23, 26, col[1]); _px(img, 24, 26, col[2])
        _fill(img, 20, 27, 8, 1, top[0])
    elif style == "sakura":
        # Cozy oversized cream-and-blush hoodie with drawstrings & kangaroo pocket
        _fill(img, 20, 20, 8, 8, top[2])
        # Soft shoulder/top blush yoke
        _fill(img, 20, 20, 8, 2, col[1])
        _fill(img, 21, 20, 6, 1, col[2])
        _px(img, 23, 20, S["s2"]); _px(img, 24, 20, S["s2"])
        # Cute hoodie drawstrings
        _px(img, 22, 21, top[3]); _px(img, 22, 22, top[3]); _px(img, 22, 23, rib[1])
        _px(img, 25, 21, top[3]); _px(img, 25, 22, top[3]); _px(img, 25, 23, rib[1])
        # Kangaroo pocket shading
        _fill(img, 21, 24, 6, 3, col[0])
        _fill(img, 22, 24, 4, 2, col[1])
        _px(img, 22, 24, col[2]); _px(img, 25, 24, col[2])
        # Ribbed bottom hoodie hem
        for x in range(8):
            _px(img, 20 + x, 27, top[0] if x % 2 == 0 else col[0])
        # Tiny heart/sakura emblem on chest
        _px(img, 23, 22, rib[2]); _px(img, 24, 22, rib[1])
    else:  # starry
        # Tailored midnight navy capelet jacket over ivory blouse with gold buttons
        _fill(img, 20, 20, 8, 8, col[1])
        # Crisp white blouse V-front
        _fill(img, 23, 20, 2, 5, top[3])
        _px(img, 23, 20, S["s2"]); _px(img, 24, 20, S["s2"])
        _px(img, 22, 21, top[2]); _px(img, 25, 21, top[2])
        # Antique-gold collar & capelet trim
        _px(img, 22, 20, cfg["collar_line"]); _px(img, 25, 20, cfg["collar_line"])
        _px(img, 23, 22, rib[2]); _px(img, 24, 22, rib[1])
        # Gold buttons & corset waist lacing
        _px(img, 23, 24, clip[2]); _px(img, 24, 25, clip[1])
        _fill(img, 20, 27, 8, 1, rib[0])
        _px(img, 23, 27, clip[2]); _px(img, 24, 27, clip[2])
        # Subtle side shading
        for y in range(8):
            _px(img, 20, 20 + y, col[0]); _px(img, 27, 20 + y, col[0])
        _px(img, 21, 25, col[2]); _px(img, 26, 25, col[2])

    # Pleated Skirt (Front 20..27, 28..31) — rich vertical fold shading!
    for y in range(4):
        for x in range(8):
            # Alternating vertical pleats with lighter crest & deeper valley
            pleat = x % 2
            if y == 0:
                c = sk[0]  # tucked waist shadow
            elif y == 1:
                c = sk[2] if pleat == 0 else sk[1]
            elif y == 2:
                c = sk[3] if pleat == 0 else sk[1]
            else:
                c = sk[2] if pleat == 0 else sk[0]
            if style == "starry" and ((x == 1 and y == 2) or (x == 6 and y == 3)):
                c = clip[2]  # tiny starry shimmer dot
            elif style == "mint" and y == 3:
                c = cfg["collar_line"] if x % 2 == 0 else sk[1]
            _px(img, 20 + x, 28 + y, c)

    # Back Torso (32..39, 20..31) — outfit back + LONG CASCADING HAIR!
    if style == "mint":
        _fill(img, 32, 20, 8, 8, top[2])
        _fill(img, 33, 20, 6, 3, col[1])
        _fill(img, 33, 23, 6, 1, cfg["collar_line"])
        _fill(img, 32, 27, 8, 1, top[0])
    # 3. Also polish back hair overlay on sakura_3d so hood looks cozy & seamless
    elif style == "sakura":
        _fill(img, 32, 20, 8, 8, top[2])
        _fill(img, 32, 20, 8, 3, col[1])
        _fill(img, 32, 27, 8, 1, col[0])
    else:
        _fill(img, 32, 20, 8, 8, col[1])
        _fill(img, 32, 26, 8, 1, col[2])
        _fill(img, 32, 27, 8, 1, rib[0])
        _px(img, 35, 25, clip[2]); _px(img, 36, 25, clip[1])

    # Paint cascading silky back hair over upper back torso!
    bh_len = int(cfg.get("back_hair_len", 7))
    for x in range(8):
        # Soft tapered W-shape hemline for long anime hair
        col_len = bh_len - (1 if x in (0, 7) else 0) - (1 if x == 3 else 0)
        for y in range(col_len):
            v = 0.52 + (y / max(1, bh_len)) * 0.45
            _px(img, 32 + x, 20 + y, _hair_tone(cfg, x + 2, v))

    # Pleated Skirt Back (32..39, 28..31)
    for y in range(4):
        for x in range(8):
            pleat = x % 2
            c = sk[0] if y == 0 else (sk[3] if (y == 2 and pleat == 0) else (sk[2] if pleat == 0 else sk[1]))
            if style == "mint" and y == 3 and x % 2 == 0:
                c = cfg["collar_line"]
            elif style == "starry" and ((x == 2 and y == 2) or (x == 5 and y == 3)):
                c = clip[2]
            _px(img, 32 + x, 28 + y, c)

    # Torso sides (16..19 and 28..31, 20..31)
    for sx in (16, 28):
        base_top = col[1] if style == "starry" else top[1]
        shade_top = col[0] if style == "starry" else top[0]
        for y in range(8):
            for x in range(4):
                _px(img, sx + x, 20 + y, shade_top if (x in (0, 3) or y == 7) else base_top)
        for y in range(4):
            for x in range(4):
                _px(img, sx + x, 28 + y, sk[0] if (y == 0 or x % 2 == 1) else sk[2])

    # Torso 2nd-layer Jacket Overlay (dimensional collar ribbon / cardigan hem / back bow)
    # Front waist trim & bow depth
    if style == "mint":
        _px(img, 22, 39, rib[2]); _px(img, 25, 39, rib[2])
        _px(img, 23, 39, clip[2]); _px(img, 24, 39, rib[1])
        # Skirt 3D hem flare
        for x in range(8):
            _px(img, 20 + x, 46, sk[2] if x % 2 == 0 else sk[1])
            _px(img, 20 + x, 47, cfg["collar_line"] if x % 2 == 0 else sk[0])
    elif style == "sakura":
        # Subtle hoodie hood fold on back + front drawstring tips
        _px(img, 22, 39, top[3]); _px(img, 25, 39, top[3])
        _fill(img, 33, 36, 6, 2, col[1])
        _fill(img, 34, 38, 4, 1, col[0])
    else:
        # Dimensional capelet shoulder edge + tiny gold waist star
        for x in range(8):
            _px(img, 20 + x, 40, col[2] if x % 2 == 0 else col[1])
            _px(img, 20 + x, 41, cfg["collar_line"] if x in (1, 3, 4, 6) else col[0])
        _px(img, 23, 43, clip[2]); _px(img, 24, 43, clip[1])

    # Cute Back Bow on Jacket Overlay
    _px(img, 34, 44, rib[1]); _px(img, 35, 44, rib[2]); _px(img, 36, 44, rib[2]); _px(img, 37, 44, rib[1])
    _px(img, 35, 45, rib[0]); _px(img, 36, 45, rib[0])

    # ==================== 4. ARMS (SLIM 3x12x4) ====================
    def paint_slim_arm(bx: int, by: int, ov_x: int, ov_y: int) -> None:
        sleeve_hi = col[2] if style == "starry" else top[3]
        sleeve_md = col[1] if style == "starry" else top[2]
        sleeve_sh = col[0] if style == "starry" else top[0]
        # Top cap (3x4)
        _fill(img, bx + 4, by, 3, 4, sleeve_hi)
        # Bottom cap (hand palm)
        _fill(img, bx + 7, by, 3, 4, S["s2"])
        # Wrap strip: 14px wide (4+3+4+3)
        for y in range(12):
            for x in range(14):
                if y <= 6:
                    # Smooth cozy long/3-quarter shaded sleeve (no vertical stripe noise!)
                    if y == 0:
                        c = sleeve_hi
                    elif y == 6:
                        c = rib[1] if style == "mint" else (cfg["collar_line"] if style == "starry" else col[1])
                    elif y == 4:
                        c = _lerp_color(sleeve_md, sleeve_sh, 0.45)
                    elif y == 5:
                        c = _lerp_color(sleeve_md, sleeve_sh, 0.85)
                    elif y in (1, 2) and x == 5:
                        c = sleeve_hi
                    else:
                        c = sleeve_md
                elif y == 7:
                    c = top[3] if style != "starry" else col[2]  # soft cuff edge
                elif y == 8:
                    c = S["s3"]  # wrist shadow under cuff
                elif y == 11:
                    c = S["s2"]  # fingers tip shade
                else:
                    c = S["s1"]
                _px(img, bx + x, by + 4 + y, c)
        # Puff cuff overlay on 2nd layer!
        for x in range(14):
            _px(img, ov_x + x, ov_y + 9, sleeve_md)
            _px(img, ov_x + x, ov_y + 10, rib[1] if style != "starry" else cfg["collar_line"])

    paint_slim_arm(40, 16, 40, 32)  # Right arm
    paint_slim_arm(32, 48, 48, 48)  # Left arm

    # ==================== 5. LEGS (4x12x4) ====================
    def paint_leg(bx: int, by: int, ov_x: int, ov_y: int) -> None:
        # Top cap (skirt underside)
        _fill(img, bx + 4, by, 4, 4, sk[0])
        # Bottom cap (shoe sole)
        _fill(img, bx + 8, by, 4, 4, cfg["sole"])
        for y in range(12):
            for x in range(16):
                face_x = x % 4
                is_front = (4 <= x < 8)
                is_back = (12 <= x < 16)
                if y == 0:
                    c = sk[1] if face_x % 2 == 0 else sk[0]
                elif y == 1:
                    c = S["s3"]  # soft skirt shadow on thigh
                elif y <= 4:
                    # Smooth porcelain thigh shading (no harsh horizontal knee highlight bar)
                    if y == 4 and face_x in (1, 2):
                        c = _lerp_color(S["s1"], S["s2"], 0.25)
                    elif face_x in (1, 2):
                        c = S["s1"]
                    else:
                        c = _lerp_color(S["s1"], S["s2"], 0.65)
                elif y == 5:
                    # Thigh-high sock stripe / ribbon cuff!
                    c = cfg["sock_stripe"] if (face_x in (0, 1, 2, 3)) else sock[1]
                elif y <= 9:
                    # Soft shaded thigh-high socks
                    if y == 6 and style == "starry":
                        c = sock[2] if face_x % 2 == 0 else sock[0]  # subtle lace pattern
                    else:
                        c = sock[2] if (is_front and face_x in (1, 2)) else (sock[1] if not is_back else sock[0])
                elif y == 10:
                    # Shoe upper with highlight toe pixel
                    c = shoe[2] if (is_front and face_x in (1, 2)) else shoe[1]
                else:
                    # Crisp darker shoe sole
                    c = shoe[0] if is_front and face_x in (1, 2) else cfg["sole"]
                _px(img, bx + x, by + 4 + y, c)
        # 2nd-layer subtle sock fold band + tiny loafer strap
        for x in range(16):
            _px(img, ov_x + x, ov_y + 9, cfg["sock_stripe"])
            _px(img, ov_x + x, ov_y + 14, shoe[2] if (4 <= x < 8 and x % 2 == 0) else shoe[0])

    paint_leg(0, 16, 0, 32)   # Right leg
    paint_leg(16, 48, 0, 48)  # Left leg

    return img


# ---------------- Crisp 4-Angle Studio Preview Sheet ----------------

def render_character_view(skin: Image.Image, angle: str = "front", scale: int = 8) -> Image.Image:
    cw, ch = 18 * scale, 36 * scale
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

    def paste_layered(base_box, ov_box, dx, dy):
        b = skin.crop(base_box)
        b_big = b.resize((b.width * scale, b.height * scale), Image.Resampling.NEAREST)
        canvas.alpha_composite(b_big, (int(dx * scale), int(dy * scale)))
        if ov_box is not None:
            o = skin.crop(ov_box)
            o_big = o.resize((int(o.width * scale * 1.07), int(o.height * scale * 1.07)), Image.Resampling.NEAREST)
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
    else:
        paste_layered((0, 8, 8, 16), (32, 8, 40, 16), cx - 4, 2)
        paste_layered((16, 20, 20, 32), (16, 36, 20, 48), cx - 2, 10)
        paste_layered((0, 20, 4, 32), (0, 36, 4, 48), cx - 2, 22)
        paste_layered((40, 20, 44, 32), (40, 36, 44, 48), cx - 2, 10)

    return canvas


def _load_ui_font(size: int = 16):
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


def render_studio_sheet(skin: Image.Image, cfg: dict[str, Any]) -> Image.Image:
    W, H = 960, 470
    accent = cfg["accent"]
    bg = Image.new("RGBA", (W, H), (16, 19, 27, 255))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([-60, -80, 520, 380], fill=(*accent, 52))
    gd.ellipse([540, 90, 1080, 520], fill=(*accent, 34))
    glow = glow.filter(ImageFilter.GaussianBlur(70))
    bg.alpha_composite(glow)

    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    pd.rounded_rectangle([14, 14, W - 14, H - 14], radius=22, fill=(24, 28, 38, 128), outline=(255, 255, 255, 28), width=1)

    views = [("front", "正面 · Front"), ("right", "右侧 · Right"), ("back", "背面 · Back"), ("left", "左侧 · Left")]
    slot_w = (W - 64) // 4
    for i in range(4):
        x0 = 32 + i * slot_w
        cx = x0 + slot_w // 2
        pd.rounded_rectangle([x0 + 8, 86, x0 + slot_w - 8, H - 28], radius=16, fill=(255, 255, 255, 14), outline=(255, 255, 255, 22), width=1)
        pd.ellipse([cx - 48, H - 82, cx + 48, H - 64], fill=(0, 0, 0, 88))
    bg.alpha_composite(panel)

    d = ImageDraw.Draw(bg)
    label_font = _load_ui_font(14)
    title_font = _load_ui_font(19)
    sub_font = _load_ui_font(13)
    for i, (ang, label) in enumerate(views):
        x0 = 32 + i * slot_w
        cx = x0 + slot_w // 2
        char_img = render_character_view(skin, angle=ang, scale=8)
        bg.alpha_composite(char_img, (cx - char_img.width // 2, 102))
        bbox = d.textbbox((0, 0), label, font=label_font)
        d.text((cx - (bbox[2] - bbox[0]) // 2, H - 52), label, font=label_font, fill=(226, 232, 240, 230))

    d.ellipse([36, 36, 50, 50], fill=(*accent, 255))
    d.text((60, 28), cfg["title"], font=title_font, fill=(248, 250, 252, 255))
    d.text((60, 53), cfg["subtitle"], font=sub_font, fill=(168, 178, 196, 240))
    return bg


# ---------------- Valid CPM v1 `.cpmproject` Builder ----------------

def _cube(name: str, pos: list[float], size: list[float], offset: list[float], u: int, v: int,
          color: int = 0xFFFFFF, rot: list[float] | None = None, glow: bool = False,
          children: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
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
        "mirror": False,
        "mcScale": 0.0,
        "recolor": False,
        "hidden": False,
        "children": children or [],
    }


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


def build_cpm_project(skin: Image.Image, out_path: Path, model_id: str, style: str = "mint") -> dict[str, Any]:
    head_children = [
        _cube("HairLock_L", [-4.4, -5.0, -3.5], [1.2, 6.8, 1.8], [0, 0, 0], 16, 8, rot=[0, 0, 5]),
        _cube("HairLock_R", [3.2, -5.0, -3.5], [1.2, 6.8, 1.8], [0, 0, 0], 0, 8, rot=[0, 0, -5]),
        _cube("HairBack_Volume", [-4.3, -7.8, 3.2], [8.6, 8.8, 1.6], [0, 0, 0], 24, 8),
    ]
    if style == "mint":
        head_children.append(_cube("Bow_Clip", [-4.2, -7.4, -4.4], [2.0, 1.2, 0.7], [0, 0, 0], 46, 8, rot=[0, 0, 12]))
    elif style == "sakura":
        head_children.extend([
            _cube("CatEar_L", [-3.8, -10.2, -0.6], [2.0, 2.2, 1.2], [0, 0, 0], 40, 8, rot=[0, 0, -10]),
            _cube("CatEar_R", [1.8, -10.2, -0.6], [2.0, 2.2, 1.2], [0, 0, 0], 46, 8, rot=[0, 0, 10]),
        ])
    else:
        head_children.extend([
            _cube("Star_Pin", [-4.0, -7.0, -4.4], [1.4, 1.4, 0.6], [0, 0, 0], 46, 9, rot=[0, 0, 45], glow=True),
            _cube("Ribbon_L", [-4.9, -4.0, 2.2], [1.0, 7.6, 1.0], [0, 0, 0], 34, 44, rot=[10, 0, 12]),
            _cube("Ribbon_R", [3.9, -4.0, 2.2], [1.0, 7.6, 1.0], [0, 0, 0], 34, 44, rot=[10, 0, -12]),
        ])

    body_children = [
        _cube("Skirt_Front", [-4.3, 8.6, -2.5], [8.6, 3.8, 1.0], [0, 0, 0], 20, 28, rot=[-12, 0, 0]),
        _cube("Skirt_Back", [-4.3, 8.6, 1.5], [8.6, 3.8, 1.0], [0, 0, 0], 32, 28, rot=[12, 0, 0]),
        _cube("Skirt_Side_L", [-4.6, 8.6, -2.0], [1.0, 3.8, 4.0], [0, 0, 0], 16, 28, rot=[0, 0, 12]),
        _cube("Skirt_Side_R", [3.6, 8.6, -2.0], [1.0, 3.8, 4.0], [0, 0, 0], 28, 28, rot=[0, 0, -12]),
        _cube("Back_Bow", [-2.2, 7.6, 2.2], [4.4, 1.8, 0.7], [0, 0, 0], 34, 44),
    ]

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

    gestures = {
        "happy": _anim_json("happy", [
            _gesture_frame([("head", [0, -0.5, 0], [-8, 0, -6]), ("left_arm", [0, 0, 0], [-45, 0, -25]), ("right_arm", [0, 0, 0], [-45, 0, 25])]),
            _gesture_frame([("head", [0, 0.2, 0], [6, 0, 6]), ("left_arm", [0, 0, 0], [-65, 0, -35]), ("right_arm", [0, 0, 0], [-65, 0, 35])]),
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

    b64_path = out_path.with_suffix(".b64")
    b64_path.write_text(base64.b64encode(out_path.read_bytes()).decode("ascii"), encoding="ascii")
    return {"project": str(out_path), "size": out_path.stat().st_size, "gestures": list(gestures.keys())}


def main() -> int:
    SKINS_DIR.mkdir(parents=True, exist_ok=True)
    CPM_DIR.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {"ok": True}
    for cfg in (MINT_CFG, SAKURA_CFG, STARRY_CFG):
        skin = paint_anime_slim_skin(cfg)
        skin.save(SKINS_DIR / cfg["filename"])
        sheet = render_studio_sheet(skin, cfg)
        sheet.save(SKINS_DIR / cfg["preview"])
        sheet.save(CPM_DIR / f"{cfg['cpm_name']}_preview.png")
        summary[cfg["id"]] = build_cpm_project(skin, CPM_DIR / f"{cfg['cpm_name']}.cpmproject", cfg["cpm_name"], style=cfg["style"])
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
