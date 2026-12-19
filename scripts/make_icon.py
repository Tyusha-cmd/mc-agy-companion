"""Build crisp squircle assets/icon.png, multi-res assets/icon.ico, and assets/avatar.png from source artwork."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
ICON_PNG = ASSETS_DIR / "icon.png"
ICON_ICO = ASSETS_DIR / "icon.ico"
AVATAR_PNG = ASSETS_DIR / "avatar.png"


def _make_squircle_icon(src_img: Image.Image, size: int = 512, radius_ratio: float = 0.225, rim: bool = True) -> Image.Image:
    """Apply a 2x-supersampled rounded squircle alpha mask and subtle glass rim highlight."""
    ss = 2
    hi = size * ss
    # Center-crop to square if needed
    w, h = src_img.size
    if w != h:
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        src_img = src_img.crop((left, top, left + side, top + side))

    art = src_img.convert("RGBA").resize((hi, hi), Image.Resampling.LANCZOS)

    # Smooth squircle / rounded-rect mask with tiny outer breathing pad so Windows icons never clip
    pad = int(hi * 0.025) if rim else 0
    r = int((hi - 2 * pad) * radius_ratio)
    mask = Image.new("L", (hi, hi), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([pad, pad, hi - 1 - pad, hi - 1 - pad], radius=r, fill=255)

    out = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    out.paste(art, (0, 0), mask)

    if rim:
        rim_layer = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
        rd = ImageDraw.Draw(rim_layer)
        # Subtle cyan-emerald outer glass rim
        rd.rounded_rectangle(
            [pad, pad, hi - 1 - pad, hi - 1 - pad],
            radius=r,
            outline=(110, 231, 220, 125),
            width=max(4, int(hi * 0.008)),
        )
        # Delicate inner white specular edge
        rd.rounded_rectangle(
            [pad + 4, pad + 4, hi - 5 - pad, hi - 5 - pad],
            radius=max(4, r - 4),
            outline=(255, 255, 255, 48),
            width=2,
        )
        rim_layer.putalpha(Image.fromarray(np.minimum(np.asarray(rim_layer.getchannel("A")), np.asarray(mask)), mode="L"))
        out = Image.alpha_composite(out, rim_layer)

    return out.resize((size, size), Image.Resampling.LANCZOS)


def build_from_source(src_path: Path) -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    src = Image.open(src_path)

    icon_512 = _make_squircle_icon(src, size=512, radius_ratio=0.225, rim=True)
    icon_512.save(ICON_PNG, format="PNG")

    icon_512.save(
        ICON_ICO,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )

    avatar_128 = _make_squircle_icon(src, size=128, radius_ratio=0.24, rim=False)
    avatar_128.save(AVATAR_PNG, format="PNG")

    print(
        f"ASSETS BUILT: icon.png={ICON_PNG.stat().st_size}B, "
        f"icon.ico={ICON_ICO.stat().st_size}B, avatar.png={AVATAR_PNG.stat().st_size}B"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Build app icon and avatar assets")
    parser.add_argument("source", nargs="?", type=Path, default=ICON_PNG, help="Source 1:1 PNG image")
    args = parser.parse_args()
    if not args.source.exists():
        raise FileNotFoundError(f"Source artwork not found: {args.source}")
    build_from_source(args.source)


if __name__ == "__main__":
    main()
