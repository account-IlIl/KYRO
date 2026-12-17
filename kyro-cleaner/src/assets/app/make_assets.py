"""Regenerate the cached runtime images (build machine only, needs Pillow).

The app itself loads plain PNGs through Tk, so Pillow never ships in the exe.
Run this after editing bg.jpg or logo.png.
"""
import math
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


def _sparkle(d, c):
    d.polygon([(40, 6), (48, 32), (74, 40), (48, 48), (40, 74), (32, 48),
               (6, 40), (32, 32)], outline=c, width=4)


def _chip(d, c):
    d.rectangle([24, 24, 56, 56], outline=c, width=4)
    for x in (32, 40, 48):
        d.line([(x, 24), (x, 12)], fill=c, width=4)
        d.line([(x, 56), (x, 68)], fill=c, width=4)
    for y in (32, 40, 48):
        d.line([(24, y), (12, y)], fill=c, width=4)
        d.line([(56, y), (68, y)], fill=c, width=4)


def _disk(d, c):
    d.ellipse([16, 18, 64, 36], outline=c, width=4)
    d.line([(16, 27), (16, 54)], fill=c, width=4)
    d.line([(64, 27), (64, 54)], fill=c, width=4)
    d.arc([16, 36, 64, 72], start=0, end=180, fill=c, width=4)
    d.ellipse([34, 24, 46, 31], fill=c)


def _clock(d, c):
    d.ellipse([12, 12, 68, 68], outline=c, width=4)
    d.line([(40, 40), (40, 24)], fill=c, width=4)
    d.line([(40, 40), (54, 48)], fill=c, width=4)


def _gear(d, c):
    d.ellipse([30, 30, 50, 50], outline=c, width=4)
    for i in range(8):
        a = math.radians(i * 45)
        x1, y1 = 40 + 15 * math.cos(a), 40 + 15 * math.sin(a)
        x2, y2 = 40 + 26 * math.cos(a), 40 + 26 * math.sin(a)
        d.line([(x1, y1), (x2, y2)], fill=c, width=5)


def nav_icons():
    """16-20px outline nav icons in muted and bright variants."""
    muted = (133, 133, 142, 255)
    bright = (250, 250, 250, 255)
    for name, fn in (("cleaner", _sparkle), ("memory", _chip),
                     ("disk", _disk), ("log", _clock), ("settings", _gear)):
        for suffix, color in (("", muted), ("_on", bright)):
            img = Image.new("RGBA", (80, 80), (0, 0, 0, 0))
            fn(ImageDraw.Draw(img), color)
            img.resize((20, 20), Image.Resampling.LANCZOS).save(
                os.path.join(HERE, "icon_%s%s.png" % (name, suffix)),
                optimize=True)


if __name__ == "__main__":
    head_art()
    splash_mark()
    splash_bg()
    plain("logo_96.png", (96, 96))
    plain("logo_66.png", (66, 66))
    plain("logo_32.png", (32, 32))
    icon()
    nav_icons()
    print("assets written to", HERE)
