"""Draw the app icon (a diamond on a warm rounded square) as icon.png and icon.icns.

    pip install pillow && python packaging/make_icon.py

The generated files are committed, so this only needs re-running to change the design.
"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent / "assets"
ACCENT, CREAM, INK = (200, 100, 59), (251, 238, 231), (255, 255, 255)


def draw(size: int = 1024) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = size * 0.09  # macOS icons leave a margin around the rounded square
    d.rounded_rectangle([pad, pad, size - pad, size - pad], radius=size * 0.2, fill=ACCENT)
    c, r = size / 2, size * 0.26
    d.polygon([(c, c - r), (c + r, c), (c, c + r), (c - r, c)], fill=INK)
    r2 = r * 0.42
    d.polygon([(c, c - r2), (c + r2, c), (c, c + r2), (c - r2, c)], fill=ACCENT)
    # three small "agent" dots under the diamond
    y, dot = c + r + size * 0.07, size * 0.028
    for x in (c - size * 0.1, c, c + size * 0.1):
        d.ellipse([x - dot, y - dot, x + dot, y + dot], fill=CREAM)
    return img


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    big = draw()
    big.resize((512, 512), Image.LANCZOS).save(OUT / "icon.png")
    big.save(OUT / "icon.icns", sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)])
    print(f"Wrote {OUT / 'icon.png'} and {OUT / 'icon.icns'}")
