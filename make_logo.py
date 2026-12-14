"""Builds every Kilopo icon from the vector drawing in kilopo_icon.py.

Writes assets/logo.png, assets/app.ico, docs/img/logo.png and the extension icons. Run: python make_logo.py
(needs: pip install cairocffi pillow)
"""
import io
from pathlib import Path

from PIL import Image

from kilopo_icon import icon

ROOT = Path(__file__).resolve().parent


def render(size):
    buf = io.BytesIO()
    icon(size).write_to_png(buf)
    return Image.open(io.BytesIO(buf.getvalue())).convert("RGBA")


if __name__ == "__main__":
    logo = render(512)
    logo.save(ROOT / "assets" / "logo.png")
    logo.save(ROOT / "docs" / "img" / "logo.png")
    frames = [render(s) for s in (16, 24, 32, 48, 64, 128, 256)]
    frames[-1].save(ROOT / "assets" / "app.ico", sizes=[(f.width, f.height) for f in frames], append_images=frames[:-1])
    for s in (16, 32, 48, 128):
        render(s).save(ROOT / "extension" / "icons" / f"icon{s}.png")
    print("Kilopo icons written")
