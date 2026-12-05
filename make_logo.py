"""Generates assets/logo.png and assets/app.ico (Apple-style squircle icon). Run: python make_logo.py"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageChops

OUT = Path(__file__).resolve().parent / "assets"
OUT.mkdir(exist_ok=True)
S = 2048  # draw big, downscale for smooth edges


def build():
    # diagonal gradient blue -> indigo
    v = Image.linear_gradient("L").resize((S, S))
    h = v.transpose(Image.Transpose.ROTATE_90)
    g = ImageChops.add(v, h, scale=2)
    c1 = Image.new("RGB", (S, S), (64, 196, 255))
    c2 = Image.new("RGB", (S, S), (94, 82, 230))
    base = Image.composite(c2, c1, g).convert("RGBA")

    # soft top gloss
    gloss = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gloss)
    gd.ellipse((-S * 0.2, -S * 0.75, S * 1.2, S * 0.45), fill=(255, 255, 255, 46))
    base = Image.alpha_composite(base, gloss)

    # glyph: arrow into tray
    k = S / 1024.0
    glyph = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(glyph)
    w = int(92 * k)

    def stroke(points):
        d.line([(x * k, y * k) for x, y in points], fill=255, width=w, joint="curve")
        for x, y in (points[0], points[-1]):
            r = w / 2
            d.ellipse((x * k - r, y * k - r, x * k + r, y * k + r), fill=255)

    stroke([(512, 210), (512, 640)])
    stroke([(340, 470), (512, 642), (684, 470)])
    stroke([(290, 715), (290, 805), (734, 805), (734, 715)])

    shadow = Image.new("RGBA", (S, S), (20, 20, 90, 0))
    sh_mask = glyph.filter(ImageFilter.GaussianBlur(26 * k)).point(lambda p: int(p * 0.45))
    shadow.putalpha(ImageChops.offset(sh_mask, 0, int(22 * k)))
    base = Image.alpha_composite(base, shadow)
    white = Image.new("RGBA", (S, S), (255, 255, 255, 255))
    white.putalpha(glyph)
    base = Image.alpha_composite(base, white)

    # squircle mask (Apple icon proportions)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, S - 1, S - 1), radius=int(S * 0.2237), fill=255)
    base.putalpha(mask)
    return base


if __name__ == "__main__":
    img = build()
    img.resize((512, 512), Image.LANCZOS).save(OUT / "logo.png")
    ico = img.resize((256, 256), Image.LANCZOS)
    ico.save(OUT / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("logo written to", OUT)
