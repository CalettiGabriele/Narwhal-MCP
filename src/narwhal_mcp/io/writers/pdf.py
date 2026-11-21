"""PDF vettoriale (reportlab, font Helvetica integrato: nessun font di sistema, stesso risultato su ogni OS)."""

import math
from pathlib import Path

from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from ...drawing.scene import STYLES, Line, Scene, Text

FONT = "Helvetica"
FONT_FACTOR = 1.35  # altezza testo (maiuscole) -> corpo carattere


def write_pdf(scene: Scene, path: Path, title: str = "") -> None:
    c = canvas.Canvas(str(path), pagesize=(scene.width * mm, scene.height * mm), invariant=1)
    c.setTitle(title or "Tavola")
    c.setCreator("Narwhal MCP")
    for item in scene.items:
        st = STYLES[item.layer]
        c.setStrokeColorRGB(*[v / 255 for v in st.color])
        c.setFillColorRGB(*[v / 255 for v in st.color])
        if isinstance(item, Line):
            c.setLineWidth(st.width * mm)
            c.setDash(*[d * mm for d in st.dash]) if st.dash else c.setDash()
            p = c.beginPath()
            p.moveTo(item.points[0][0] * mm, item.points[0][1] * mm)
            for x, y in item.points[1:]:
                p.lineTo(x * mm, y * mm)
            if item.closed:
                p.close()
            c.drawPath(p, stroke=1, fill=0)
        elif isinstance(item, Text):
            size = item.height * FONT_FACTOR * mm
            c.saveState()
            c.translate(item.x * mm, item.y * mm)
            c.rotate(item.rotation)
            c.setFont(FONT, size)
            if item.anchor == "center":
                c.drawString(-stringWidth(item.text, FONT, size) / 2, 0, item.text)
            else:
                c.drawString(0, 0, item.text)
            c.restoreState()
    c.showPage()
    c.save()
