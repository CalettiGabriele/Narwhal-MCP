"""SVG (testo puro, nessuna libreria)."""

from pathlib import Path
from xml.sax.saxutils import escape

from ...drawing.scene import STYLES, Line, Scene, Text

FONT_FACTOR = 1.35


def _rgb(c):
    return "#%02x%02x%02x" % c


def to_svg(scene: Scene) -> str:
    H = scene.height
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{scene.width}mm" height="{H}mm" viewBox="0 0 {scene.width:g} {H:g}">',
        f'<rect x="0" y="0" width="{scene.width:g}" height="{H:g}" fill="white"/>',
    ]
    for item in scene.items:
        st = STYLES[item.layer]
        if isinstance(item, Line):
            pts = " ".join(f"{x:.3f},{H - y:.3f}" for x, y in item.points)
            tag = "polygon" if item.closed else "polyline"
            dash = f' stroke-dasharray="{st.dash[0]:g} {st.dash[1]:g}"' if st.dash else ""
            out.append(f'<{tag} points="{pts}" fill="none" stroke="{_rgb(st.color)}" stroke-width="{st.width:g}"{dash} '
                       f'stroke-linejoin="round"/>')
        elif isinstance(item, Text):
            anchor = "middle" if item.anchor == "center" else "start"
            rot = f' transform="rotate({-item.rotation:g} {item.x:.3f} {H - item.y:.3f})"' if item.rotation else ""
            out.append(f'<text x="{item.x:.3f}" y="{H - item.y:.3f}" font-size="{item.height * FONT_FACTOR:.3f}" '
                       f'font-family="Helvetica, Arial, sans-serif" text-anchor="{anchor}" fill="{_rgb(st.color)}"{rot}>'
                       f"{escape(item.text)}</text>")
    out.append("</svg>")
    return "\n".join(out)


def write_svg(scene: Scene, path: Path, title: str = "") -> None:
    path.write_text(to_svg(scene), encoding="utf-8")
