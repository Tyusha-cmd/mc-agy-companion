"""Generate assets/icon.ico for the Desktop shortcut."""

from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "icon.ico"


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # Dark rounded tile with emerald border
    d.rounded_rectangle([12, 12, size - 12, size - 12], radius=48, fill=(22, 27, 36, 255), outline=(52, 211, 153, 255), width=14)
    # Minecraft-style block
    d.rectangle([52, 58, size - 52, 108], fill=(52, 211, 153, 255))
    d.rectangle([52, 108, size - 52, size - 52], fill=(122, 87, 60, 255))
    # Subtle pixel grass fringe
    for x in (68, 108, 148, 180):
        d.rectangle([x, 108, x + 22, 126], fill=(52, 211, 153, 255))
    # Friendly eyes
    d.rectangle([82, 134, 110, 166], fill=(248, 250, 252, 255))
    d.rectangle([146, 134, 174, 166], fill=(248, 250, 252, 255))
    d.rectangle([94, 142, 110, 164], fill=(15, 23, 42, 255))
    d.rectangle([158, 142, 174, 164], fill=(15, 23, 42, 255))
    # Smile
    d.rectangle([114, 176, 142, 186], fill=(251, 191, 36, 255))

    img.save(OUT, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    print(f"ICON CREATED: {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
