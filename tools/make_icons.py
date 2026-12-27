#!/usr/bin/env python3
"""Build every icon the app needs from one image.

    python tools/make_icons.py path/to/your-logo.png [--bg "#1c015a"]

--bg is the solid colour used behind the logo in the Home Screen and maskable icons
(default: the logo's corner colour if it is opaque, otherwise the brand indigo).

With no argument it builds a plain placeholder. Needs Pillow (pip install pillow).
Writes to static/icons/: favicon.ico, icon-48/192/512.png, apple-touch-icon.png,
icon-maskable-512.png (home-screen icon with safe padding) and badge-96.png
(a white silhouette that Android shows in the status bar).
"""
import os, sys
from PIL import Image, ImageChops, ImageDraw, ImageFilter

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "static", "icons")
BRAND = (79, 70, 229)


def placeholder(n=1024):
    g = Image.linear_gradient("L").resize((n, n))
    grad = ImageChops.add(g, g.transpose(Image.Transpose.ROTATE_90), scale=2)  # diagonal blend
    img = Image.composite(Image.new("RGB", (n, n), (124, 58, 237)), Image.new("RGB", (n, n), BRAND), grad).convert("RGBA")
    mask = Image.new("L", (n, n), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, n - 1, n - 1), radius=n // 5, fill=255)
    img.putalpha(mask)
    d = ImageDraw.Draw(img)
    d.line([(n * .28, n * .52), (n * .43, n * .67), (n * .73, n * .35)], fill="white", width=n // 11, joint="curve")
    return img


def load(path):
    img = Image.open(path).convert("RGBA")
    side = max(img.size)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
    return canvas


def opaque(img):
    return img.getchannel("A").getextrema()[0] == 255


def _coverage(mask):
    hist = mask.histogram()
    return sum(hist[128:]) / max(sum(hist), 1)


def silhouette(img, n):
    """White shape on transparent. If the logo is a solid tile, use its light (or dark) mark instead."""
    rgb = img.convert("RGB")
    if opaque(img):  # no transparency: everything unlike the corner colour is the shape
        bg = Image.new("RGB", img.size, rgb.getpixel((0, 0)))
        mask = ImageChops.difference(rgb, bg).convert("L").point(lambda v: 255 if v > 40 else 0)
    else:
        mask = img.getchannel("A")
    if _coverage(mask) > 0.85:  # a filled tile would show as a blob; pick out the mark inside it
        lum = rgb.convert("L")
        inner = Image.new("L", img.size, 0)  # ignore the tile's own edge highlights; the mark sits well inside
        m = int(img.width * 0.14)
        ImageDraw.Draw(inner).rectangle((m, m, img.width - m, img.height - m), fill=255)
        mask = ImageChops.multiply(mask, inner)
        for test in (lambda v: 255 if v > 165 else 0, lambda v: 255 if v < 60 else 0):
            mark = ImageChops.multiply(lum.point(test), mask)
            k = max(3, (img.width // 60) | 1)  # opening: drops thin highlight lines, keeps solid shapes
            mark = mark.filter(ImageFilter.MinFilter(k)).filter(ImageFilter.MaxFilter(k))
            if 0.02 < _coverage(mark) < 0.6:
                mask = mark
                break
    white = Image.new("RGBA", img.size, (255, 255, 255, 255))
    white.putalpha(mask)
    return white.resize((n, n), Image.LANCZOS)


def on_background(img, n, bg, scale=1.0):
    canvas = Image.new("RGBA", (n, n), bg + (255,))
    s = int(n * scale)
    logo = img.resize((s, s), Image.LANCZOS)
    canvas.paste(logo, ((n - s) // 2, (n - s) // 2), logo)  # scale > 1 crops the edges (used to fill the whole square)
    return canvas


def main():
    args = sys.argv[1:]
    bg = None
    if "--bg" in args:
        i = args.index("--bg")
        h = args[i + 1].lstrip("#")
        bg = tuple(int(h[j:j + 2], 16) for j in (0, 2, 4))
        del args[i:i + 2]
    src = load(args[0]) if args else placeholder()
    os.makedirs(OUT, exist_ok=True)
    for n in (48, 192, 512):
        src.resize((n, n), Image.LANCZOS).save(os.path.join(OUT, f"icon-{n}.png"))
    corner = bg or (src.convert("RGB").getpixel((0, 0)) if opaque(src) else BRAND)
    full = 1.1 if bg else 1.0  # with a chosen colour, fill the whole Home Screen square (the phone rounds it)
    on_background(src, 180, corner, full).convert("RGB").save(os.path.join(OUT, "apple-touch-icon.png"))
    on_background(src, 512, corner, 0.72).convert("RGB").save(os.path.join(OUT, "icon-maskable-512.png"))
    silhouette(src, 96).save(os.path.join(OUT, "badge-96.png"))
    src.resize((256, 256), Image.LANCZOS).save(os.path.join(OUT, "favicon.ico"), format="ICO", sizes=[(16, 16), (32, 32), (48, 48)])
    print("Icons written to", os.path.normpath(OUT))


if __name__ == "__main__":
    main()
