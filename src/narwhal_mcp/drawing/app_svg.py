"""SVG per le MCP App: niente dimensioni fisse né fondo bianco, linee con classi `nw-l-<layer>` che il tema colora
(chiaro/scuro). Restano anche gli attributi di colore come ripiego se il CSS non arriva."""

from xml.sax.saxutils import escape

from ..domain.drawing import DrawingGeometry
from .scene import STYLES, Line, Scene, Text

FONT_FACTOR = 1.35
_WIDTH_PX = {"section": 1.6, "evidenza": 2.0, "cornice": 1.3, "hidden": 0.7, "retino": 0.6, "quote": 0.8, "sfondo": 0.9,
             "cartiglio": 0.7, "testo": 0.7, "bozza": 0.8}


def _rgb(c):
    return "#%02x%02x%02x" % c


def scene_to_app_svg(scene: Scene, label: str = "Disegno") -> str:
    H = scene.height
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {scene.width:g} {H:g}" preserveAspectRatio="xMidYMid meet" '
           f'role="img" aria-label="{escape(label)}">']
    for item in scene.items:
        st = STYLES[item.layer]
        if isinstance(item, Line):
            pts = " ".join(f"{x:.2f},{H - y:.2f}" for x, y in item.points)
            tag = "polygon" if item.closed else "polyline"
            dash = ' stroke-dasharray="4 2"' if st.dash else ""
            w = _WIDTH_PX.get(item.layer, 1.1)
            out.append(f'<{tag} class="nw-l nw-l-{item.layer}" points="{pts}" fill="none" stroke="{_rgb(st.color)}" '
                       f'stroke-width="{w}" vector-effect="non-scaling-stroke"{dash}/>')
        elif isinstance(item, Text):
            anchor = "middle" if item.anchor == "center" else "start"
            rot = f' transform="rotate({-item.rotation:g} {item.x:.2f} {H - item.y:.2f})"' if item.rotation else ""
            out.append(f'<text class="nw-t nw-t-{item.layer}" x="{item.x:.2f}" y="{H - item.y:.2f}" '
                       f'font-size="{item.height * FONT_FACTOR:.2f}" font-family="ui-sans-serif, system-ui, sans-serif" '
                       f'text-anchor="{anchor}" fill="{_rgb(st.color)}"{rot}>{escape(item.text)}</text>')
    out.append("</svg>")
    return "".join(out)


def canvas_scene(geom: DrawingGeometry, highlight: DrawingGeometry | None = None, width: float = 320.0,
                 height: float = 200.0, margin: float = 10.0) -> Scene:
    """Solo la geometria, centrata e scalata: titolo, cornice e informazioni stanno nell'interfaccia, non nell'immagine."""
    sc = Scene(width, height)
    bb = geom.bbox()
    if not bb:
        return sc
    w, h = max(bb[2] - bb[0], 1e-6), max(bb[3] - bb[1], 1e-6)
    s = min((width - 2 * margin) / w, (height - 2 * margin) / h)
    ox, oy = (width - w * s) / 2 - bb[0] * s, (height - h * s) / 2 - bb[1] * s

    def draw(g: DrawingGeometry, layer: str):
        for name, polys in g.lines.items():
            if name == "hidden":
                continue
            for pl in polys:
                sc.line(layer, [(p[0] * s + ox, p[1] * s + oy) for p in pl.points], pl.closed)

    draw(geom, "sfondo" if highlight is not None else "visible")
    if highlight is not None:
        draw(highlight, "evidenza")
    return sc
