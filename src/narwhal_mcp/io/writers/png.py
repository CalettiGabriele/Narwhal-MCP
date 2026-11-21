"""PNG di anteprima (Pillow): stesso disegno della scena, rasterizzato con sovracampionamento."""

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ...drawing.scene import STYLES, Line, Scene, Text

FONT_FACTOR = 1.35
SS = 2  # sovracampionamento


def _font_path() -> str | None:
    """Font Vera incluso in reportlab: stessi glifi su ogni OS (il font predefinito di Pillow non ha À, —, …)."""
    import os

    import reportlab

    p = os.path.join(os.path.dirname(reportlab.__file__), "fonts", "Vera.ttf")
    return p if os.path.isfile(p) else None


def _font(size: int):
    path = _font_path()
    return ImageFont.truetype(path, size) if path else ImageFont.load_default(size=size)


def render_png(scene: Scene, dpi: float = 100.0, max_px: int = 2400) -> Image.Image:
    ppm = min(dpi / 25.4, max_px / scene.width) * SS  # pixel per mm
    W, H = int(scene.width * ppm), int(scene.height * ppm)
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)

    def px(p):
        return (p[0] * ppm, H - p[1] * ppm)

    for item in scene.items:
        st = STYLES[item.layer]
        if isinstance(item, Line):
            pts = [px(p) for p in item.points] + ([px(item.points[0])] if item.closed else [])
            w = max(1, round(st.width * ppm))
            if st.dash:
                _dashed(d, pts, st.color, w, st.dash[0] * ppm, st.dash[1] * ppm)
            else:
                d.line(pts, fill=st.color, width=w, joint="curve")
        elif isinstance(item, Text):
            size = max(6, round(item.height * FONT_FACTOR * ppm))
            font = _font(size)
            tw = d.textlength(item.text, font=font)
            layer = Image.new("RGBA", (int(tw) + 4, size * 2), (0, 0, 0, 0))
            ImageDraw.Draw(layer).text((2, size * 0.2), item.text, font=font, fill=st.color + (255,))
            if item.rotation:
                layer = layer.rotate(item.rotation, expand=True)
            x, y = px((item.x, item.y))
            if item.rotation:
                cx = x - (layer.width / 2 if item.anchor == "center" else 0)
                img.paste(layer, (int(cx - size * 0.3), int(y - layer.height / 2)), layer)
            else:
                ax = x - (tw / 2 if item.anchor == "center" else 0)
                img.paste(layer, (int(ax - 2), int(y - size * 1.0)), layer)
    return img.resize((W // SS, H // SS), Image.LANCZOS)


def _dashed(d, pts, color, width, on, off):
    for a, b in zip(pts, pts[1:]):
        length = math.dist(a, b)
        if length == 0:
            continue
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        pos = 0.0
        while pos < length:
            end = min(pos + on, length)
            d.line([(a[0] + ux * pos, a[1] + uy * pos), (a[0] + ux * end, a[1] + uy * end)], fill=color, width=width)
            pos += on + off


def write_png(scene: Scene, path: Path, title: str = "") -> None:
    render_png(scene).save(path, format="PNG")
