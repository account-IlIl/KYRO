"""Regenerate the cached runtime images (build machine only, needs Pillow).

The app itself loads plain PNGs through Tk, so Pillow never ships in the exe.
Run this after editing bg.jpg or logo.png.
"""
import os

from PIL import Image, ImageDraw, ImageFilter, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))

HEAD_W, HEAD_H = 2200, 300
GRID = 40
SHADE_TOP, SHADE_BOTTOM = 186, 114


def head_art():
    """Grayscale photo, vertical shade and faint grid for the header band."""
    src = Image.open(os.path.join(HERE, "bg.jpg")).convert("RGB")
    g = ImageOps.grayscale(src).convert("RGB")
    scale = max(HEAD_W / g.width, HEAD_H / g.height) * 1.55
    size = (max(1, int(g.width * scale + 0.5)), max(1, int(g.height * scale + 0.5)))
    g = g.resize(size, Image.Resampling.LANCZOS)
    left = max(0, (g.width - HEAD_W) // 2)
    top = max(0, (g.height - HEAD_H) // 2)
    base = g.crop((left, top, left + HEAD_W, top + HEAD_H)).convert("RGBA")

    shade = Image.new("RGBA", base.size)
    d = ImageDraw.Draw(shade)
    for y in range(HEAD_H):
        a = int(SHADE_TOP + (SHADE_BOTTOM - SHADE_TOP) * (y / (HEAD_H - 1)))
        d.line([(0, y), (HEAD_W, y)], fill=(6, 6, 8, a))
    base = Image.alpha_composite(base, shade)

    grid = Image.new("RGBA", base.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    for x in range(GRID, HEAD_W, GRID):
        gd.line([(x, 0), (x, HEAD_H)], fill=(255, 255, 255, 9))
    for y in range(GRID, HEAD_H, GRID):
        gd.line([(0, y), (HEAD_W, y)], fill=(255, 255, 255, 9))
    base = Image.alpha_composite(base, grid)
    base.convert("RGB").save(os.path.join(HERE, "bg_head.png"), optimize=True)


def logo_halo():
    """Splash mark: logo with a soft white halo behind it."""
    src = Image.open(os.path.join(HERE, "logo.png")).convert("RGBA")
    src = src.resize((216, 216), Image.Resampling.LANCZOS)
    halo = Image.new("RGBA", src.size, (0, 0, 0, 0))
    mask = src.getchannel("A").filter(ImageFilter.GaussianBlur(14))
    mask = mask.point(lambda v: int(v * 0.38))
    halo.paste(Image.new("RGBA", src.size, (255, 255, 255, 255)), (0, 0), mask)
    halo.alpha_composite(src)
    halo.save(os.path.join(HERE, "logo_halo.png"), optimize=True)


def plain(name, size):
    src = Image.open(os.path.join(HERE, "logo.png")).convert("RGBA")
    src.resize(size, Image.Resampling.LANCZOS).save(
        os.path.join(HERE, name), optimize=True)


if __name__ == "__main__":
    head_art()
    logo_halo()
    plain("logo_96.png", (96, 96))
    plain("logo_66.png", (66, 66))
    print("assets written to", HERE)
