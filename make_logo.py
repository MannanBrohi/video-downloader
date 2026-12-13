"""Builds the Klip icons from assets/klip-mark.png (the K mark of the Klip logo).

Writes assets/logo.png, assets/app.ico, docs/img/logo.png and the extension icons. Run: python make_logo.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent
MARK = ROOT / "assets" / "klip-mark.png"
S = 1024


def tile(size=S, fill=0.74):
    """Squircle tile in soft graphite (the mark has black stripes and a white K, so it needs a mid tone)."""
    top, bottom = (152, 158, 170), (92, 98, 112)
    img = Image.new("RGBA", (size, size))
    d = ImageDraw.Draw(img)
    for y in range(size):
        f = y / (size - 1)
        d.line([(0, y), (size, y)], fill=tuple(int(top[i] * (1 - f) + bottom[i] * f) for i in range(3)) + (255,))
    # soft light from the top edge, like the rest of the liquid-glass look
    glow = Image.new("L", (size, size), 0)
    ImageDraw.Draw(glow).ellipse((-size * 0.3, -size * 0.75, size * 1.3, size * 0.45), fill=60)
    img = Image.composite(Image.new("RGBA", (size, size), (255, 255, 255, 255)), img,
                          glow.filter(ImageFilter.GaussianBlur(size * 0.06)))
    mark = Image.open(MARK).convert("RGBA")
    w = int(size * fill)
    h = int(mark.height * w / mark.width)
    mark = mark.resize((w, h), Image.LANCZOS)
    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    a = Image.new("L", (size, size), 0)
    a.paste(mark.getchannel("A"), ((size - w) // 2 - size // 90, (size - h) // 2 + size // 40))
    shadow.putalpha(a.filter(ImageFilter.GaussianBlur(size * 0.025)).point(lambda p: int(p * 0.35)))
    img = Image.alpha_composite(img, shadow)
    img.alpha_composite(mark, ((size - w) // 2 - size // 90, (size - h) // 2))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=int(size * 0.2237), fill=255)
    img.putalpha(mask)
    return img


def transparent(size=S, fill=0.84):
    """Just the mark on a transparent square, with a faint shadow so the white K still reads on light backgrounds."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    mark = Image.open(MARK).convert("RGBA")
    w = int(size * fill)
    h = int(mark.height * w / mark.width)
    mark = mark.resize((w, h), Image.LANCZOS)
    x, y = (size - w) // 2, (size - h) // 2
    a = Image.new("L", (size, size), 0)
    a.paste(mark.getchannel("A"), (x, y + max(1, size // 60)))
    # a soft shadow behind the whole mark: wide and gentle, plus a tighter one close to the edges
    for blur, strength in ((0.045, 0.55), (0.012, 0.35)):
        shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        shadow.putalpha(a.filter(ImageFilter.GaussianBlur(max(1, size * blur))).point(lambda p, k=strength: int(p * k)))
        img = Image.alpha_composite(img, shadow)
    img.alpha_composite(mark, (x, y))
    return img


if __name__ == "__main__":
    big = transparent()
    small = transparent(fill=0.92)  # tiny sizes: a bigger mark so the stripes stay readable
    logo = big.resize((512, 512), Image.LANCZOS)
    logo.save(ROOT / "assets" / "logo.png")
    logo.save(ROOT / "docs" / "img" / "logo.png")
    frames = [(small if s <= 48 else big).resize((s, s), Image.LANCZOS) for s in (16, 24, 32, 48, 64, 128, 256)]
    frames[-1].save(ROOT / "assets" / "app.ico", sizes=[(f.width, f.height) for f in frames], append_images=frames[:-1])
    for s in (16, 32, 48, 128):
        (small if s <= 48 else big).resize((s, s), Image.LANCZOS).save(ROOT / "extension" / "icons" / f"icon{s}.png")
    print("Klip icons written")
