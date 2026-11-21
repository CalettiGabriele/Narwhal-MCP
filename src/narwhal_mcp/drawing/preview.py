"""Anteprima di una selezione: la geometria 2D evidenziata, generata dal core (uguale su ogni OS, non dipende da un viewport)."""

import io

from ..domain.drawing import DrawingGeometry
from ..io.writers.png import render_png
from .scene import Scene


def preview_scene(geom: DrawingGeometry, title: str, width: float = 300.0, height: float = 200.0,
                  highlight: DrawingGeometry | None = None) -> Scene:
    sc = Scene(width, height)
    bb = geom.bbox()
    sc.rect("cornice", 1, 1, width - 1, height - 1)
    if bb:
        w, h = max(bb[2] - bb[0], 1e-6), max(bb[3] - bb[1], 1e-6)
        s = min((width - 30) / w, (height - 40) / h)
        ox, oy = (width - w * s) / 2 - bb[0] * s, (height - 12 - h * s) / 2 - bb[1] * s + 6

        def xf(p):
            return (p[0] * s + ox, p[1] * s + oy)

        base_layer = "sfondo" if highlight is not None else "evidenza"
        for layer, polys in geom.lines.items():
            if layer == "hidden":
                continue
            for pl in polys:
                sc.line(base_layer, [xf(p) for p in pl.points], pl.closed)
        if highlight is not None:
            for layer, polys in highlight.lines.items():
                if layer == "hidden":
                    continue
                for pl in polys:
                    sc.line("evidenza", [xf(p) for p in pl.points], pl.closed)
    sc.text("testo", 6, height - 9, 5, title)
    if geom.fidelity.value != "exact":
        sc.text("bozza", 6, 4, 4, f"fedeltà: {geom.fidelity.value}")
    return sc


def preview_png(geom: DrawingGeometry, title: str) -> bytes:
    buf = io.BytesIO()
    render_png(preview_scene(geom, title), dpi=101.6).save(buf, format="PNG")
    return buf.getvalue()
