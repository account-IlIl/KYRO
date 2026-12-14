"""Regenerate the cached runtime images (build machine only, needs Pillow).

The app itself loads plain PNGs through Tk, so Pillow never ships in the exe.
Run this after editing bg.jpg or logo.png.
"""
import os

from PIL import Image, ImageDraw, ImageOps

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


def splash_bg():
    """Whole splash art (logo, captions, bar track), alpha binarized.

    Baked so no canvas text has to antialias against the colorkey.
    """
    import re

    from PIL import ImageFont

    img = Image.new("RGBA", (700, 500), (0, 0, 0, 0))
    logo = Image.open(os.path.join(HERE, "logo_260.png")).convert("RGBA")
    img.alpha_composite(logo, ((700 - 260) // 2, 196 - 130))

    def font(name, size):
        for path in (os.path.join(os.environ.get("WINDIR", r"C:\Windows"),
                                  "Fonts", name), name):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
        return ImageFont.load_default()

    d = ImageDraw.Draw(img)
    d.text((350, 350), "S Y S T E M   C L E A N E R",
           font=font("segoeuib.ttf", 17), fill=(152, 152, 164, 255),
           anchor="mm")
    d.line([(200, 376), (500, 376)], fill=(72, 72, 82, 255), width=1)
    d.rounded_rectangle([200, 403, 500, 409], radius=3,
                        fill=(28, 28, 33, 255))
    ui_src = open(os.path.join(HERE, "kyro_ui.py"), encoding="utf-8").read()
    m = re.search(r'VERSION = "([^"]+)"', ui_src)
    version = m.group(1) if m else ""
    if version:
        d.text((350, 448), "v" + version, font=font("consola.ttf", 12),
               fill=(72, 72, 82, 255), anchor="mm")
    alpha = img.getchannel("A").point(lambda v: 255 if v >= 128 else 0)
    img.putalpha(alpha)
    img.save(os.path.join(HERE, "splash_bg.png"), optimize=True)


def splash_mark():
    """Splash logo: transparent, resized (the splash window is colorkeyed).

    Alpha is binarized so semi-transparent edge pixels cannot blend with
    the key color and leave a fringe.
    """
    src = Image.open(os.path.join(HERE, "logo.png")).convert("RGBA")
    src = src.resize((260, 260), Image.Resampling.LANCZOS)
    alpha = src.getchannel("A").point(lambda v: 255 if v >= 128 else 0)
    src.putalpha(alpha)
    src.save(os.path.join(HERE, "logo_260.png"), optimize=True)


def plain(name, size):
    src = Image.open(os.path.join(HERE, "logo.png")).convert("RGBA")
    src.resize(size, Image.Resampling.LANCZOS).save(
        os.path.join(HERE, name), optimize=True)


def icon():
    """Multi-size kyro.ico for the window, tray, exe and installer."""
    src = Image.open(os.path.join(HERE, "logo.png")).convert("RGBA")
    src.save(os.path.join(HERE, "kyro.ico"), format="ICO",
             sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                    (128, 128), (256, 256)])


if __name__ == "__main__":
    head_art()
    splash_mark()
    splash_bg()
    plain("logo_96.png", (96, 96))
    plain("logo_66.png", (66, 66))
    icon()
    print("assets written to", HERE)
