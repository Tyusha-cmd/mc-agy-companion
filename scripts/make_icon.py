"""Build transparent die-cut chibi assets/icon.png, multi-res icon.ico/icon_chibi.ico, and avatar.png."""

from __future__ import annotations

import argparse
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
ICON_PNG = ASSETS_DIR / "icon.png"
ICON_ICO = ASSETS_DIR / "icon.ico"
ICON_CHIBI_ICO = ASSETS_DIR / "icon_chibi.ico"
AVATAR_PNG = ASSETS_DIR / "avatar.png"


def _cutout_outer_background(src_img: Image.Image, color_tol: float = 38.0) -> Image.Image:
    """Remove ONLY the outer border-connected solid background via BFS flood-fill.

    Preserves interior white details (headphones, eye highlights, specular gloss) 100%.
    Applies clean anti-aliased alpha ramp & color decontamination at the cutout edge.
    """
    rgba = src_img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.float32)
    h, w, _ = arr.shape
    rgb = arr[:, :, :3]

    # Sample background color from the 4 corners (median for robustness)
    corners = np.array(
        [
            rgb[0, 0], rgb[0, w - 1], rgb[h - 1, 0], rgb[h - 1, w - 1],
            rgb[2, 2], rgb[2, w - 3], rgb[h - 3, 2], rgb[h - 3, w - 3],
        ],
        dtype=np.float32,
    )
    bg_color = np.median(corners, axis=0)
    dist = np.linalg.norm(rgb - bg_color[None, None, :], axis=2)

    # Flood-fill strictly from image borders where distance <= color_tol
    is_bg = np.zeros((h, w), dtype=bool)
    q: deque[tuple[int, int]] = deque()
    for x in range(w):
        for y in (0, h - 1):
            if dist[y, x] <= color_tol and not is_bg[y, x]:
                is_bg[y, x] = True
                q.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if dist[y, x] <= color_tol and not is_bg[y, x]:
                is_bg[y, x] = True
                q.append((y, x))

    while q:
        cy, cx = q.popleft()
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < h and 0 <= nx < w and not is_bg[ny, nx]:
                if dist[ny, nx] <= color_tol:
                    is_bg[ny, nx] = True
                    q.append((ny, nx))

    # Build initial alpha mask (255 foreground, 0 background)
    alpha = (~is_bg).astype(np.float32) * 255.0

    # Soft anti-aliased transition only on 1-2px border band adjacent to background
    bg_u8 = Image.fromarray((is_bg.astype(np.uint8) * 255), mode="L")
    bg_dil1 = np.asarray(bg_u8.filter(ImageFilter.MaxFilter(3))) > 0
    bg_dil2 = np.asarray(bg_u8.filter(ImageFilter.MaxFilter(5))) > 0
    edge_band = bg_dil2 & (~is_bg)

    # Soft ramp based on distance from bg_color inside the 2px rim band
    soft_lo = max(8.0, color_tol * 0.45)
    soft_hi = color_tol * 1.95
    ramp = np.clip((dist - soft_lo) / max(1.0, soft_hi - soft_lo), 0.0, 1.0) * 255.0
    alpha = np.where(edge_band, np.minimum(alpha, ramp), alpha)

    # Also zero out any isolated tiny edge fringe specks inside bg_dil1 that are very bright
    near_white_fringe = bg_dil1 & (~is_bg) & (dist < color_tol * 1.25)
    alpha = np.where(near_white_fringe, np.minimum(alpha, ramp * 0.5), alpha)

    # Color decontamination: remove bg_color bleed from semi-transparent edge pixels
    out_rgb = rgb.copy()
    semi = (alpha > 1.0) & (alpha < 250.0) & edge_band
    a_norm = np.clip(alpha / 255.0, 0.08, 1.0)[:, :, None]
    decontam = (rgb - (1.0 - a_norm) * bg_color[None, None, :]) / a_norm
    out_rgb = np.where(semi[:, :, None], np.clip(decontam, 0.0, 255.0), out_rgb)

    out = np.zeros((h, w, 4), dtype=np.uint8)
    out[:, :, :3] = np.clip(out_rgb, 0.0, 255.0).astype(np.uint8)
    out[:, :, 3] = np.clip(alpha, 0.0, 255.0).astype(np.uint8)
    return Image.fromarray(out, mode="RGBA")


def _fit_with_shadow(cutout: Image.Image, size: int = 512, fill_ratio: float = 0.92) -> Image.Image:
    """Trim transparent margins, scale character to ~92%, center with soft floating drop shadow."""
    bbox = cutout.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox()
    if bbox:
        cutout = cutout.crop(bbox)

    cw, ch = cutout.size
    target = int(size * fill_ratio)
    scale = min(target / float(max(1, cw)), target / float(max(1, ch)))
    nw = max(1, int(round(cw * scale)))
    nh = max(1, int(round(ch * scale)))
    fg = cutout.resize((nw, nh), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = (size - nw) // 2
    py = (size - nh) // 2 - int(size * 0.01)

    # Subtle soft drop shadow so cutout pops effortlessly over pastel wallpapers
    a_chan = fg.getchannel("A")
    shadow_alpha = a_chan.point(lambda v: int(v * 0.28)).filter(ImageFilter.GaussianBlur(radius=size * 0.018))
    shadow = Image.new("RGBA", fg.size, (32, 24, 52, 0))
    shadow.putalpha(shadow_alpha)
    canvas.alpha_composite(shadow, dest=(px, py + int(size * 0.018)))
    canvas.alpha_composite(fg, dest=(px, py))
    return canvas


def _build_pastel_avatar(cutout: Image.Image, size: int = 128) -> Image.Image:
    """Create a bright frosted-pastel rounded avatar for the dark glassmorphic HUD subtitle card."""
    ss = 2
    hi = size * ss
    # Soft sky-mint-lavender pastel diagonal gradient backdrop
    yy, xx = np.mgrid[0:hi, 0:hi].astype(np.float32)
    t = (xx * 0.45 + yy * 0.55) / float(hi)
    r = np.clip(210 + 28 * t, 0, 255)
    g = np.clip(242 - 18 * t, 0, 255)
    b = np.clip(252 - 4 * t, 0, 255)
    bg = np.stack([r, g, b, np.full((hi, hi), 255.0)], axis=-1).astype(np.uint8)
    card = Image.fromarray(bg, mode="RGBA")

    bbox = cutout.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox()
    fg_src = cutout.crop(bbox) if bbox else cutout
    cw, ch = fg_src.size
    target = int(hi * 0.94)
    scale = min(target / float(max(1, cw)), target / float(max(1, ch)))
    nw, nh = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
    fg = fg_src.resize((nw, nh), Image.Resampling.LANCZOS)
    card.alpha_composite(fg, dest=((hi - nw) // 2, hi - nh))

    rad = int(hi * 0.24)
    mask = Image.new("L", (hi, hi), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, hi - 1, hi - 1], radius=rad, fill=255)
    card.putalpha(mask)
    return card.resize((size, size), Image.Resampling.LANCZOS)


def _save_multires_ico(icon_512: Image.Image, out_paths: list[Path]) -> None:
    """Save multi-res ICO with gentle crispness enhancement for small desktop sizes (16/32/48)."""
    sizes = [256, 128, 64, 48, 32, 16]
    frames: list[Image.Image] = []
    for s in sizes:
        im = icon_512.resize((s, s), Image.Resampling.LANCZOS)
        if s in (32, 48):
            im = im.filter(ImageFilter.UnsharpMask(radius=0.6, percent=55, threshold=4))
        frames.append(im)
    for p in out_paths:
        frames[0].save(
            p,
            format="ICO",
            append_images=frames[1:],
            sizes=[(s, s) for s in sizes],
        )


def build_from_source(src_path: Path) -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    src = Image.open(src_path)
    cutout = _cutout_outer_background(src, color_tol=38.0)

    icon_512 = _fit_with_shadow(cutout, size=512, fill_ratio=0.92)
    icon_512.save(ICON_PNG, format="PNG")
    _save_multires_ico(icon_512, [ICON_ICO, ICON_CHIBI_ICO])

    avatar_128 = _build_pastel_avatar(cutout, size=128)
    avatar_128.save(AVATAR_PNG, format="PNG")

    print(
        f"CHIBI ASSETS BUILT: icon.png={ICON_PNG.stat().st_size}B, "
        f"icon.ico={ICON_ICO.stat().st_size}B, icon_chibi.ico={ICON_CHIBI_ICO.stat().st_size}B, "
        f"avatar.png={AVATAR_PNG.stat().st_size}B"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Build transparent chibi icon and avatar assets")
    parser.add_argument("source", type=Path, help="Source 1:1 chibi PNG/JPG on solid white background")
    args = parser.parse_args()
    if not args.source.exists():
        raise FileNotFoundError(f"Source artwork not found: {args.source}")
    build_from_source(args.source)


if __name__ == "__main__":
    main()
