"""Dima in scala 1:1 su più pagine (A4/A3) da incollare: linee in mm reali, tacche di registro, barra di controllo da 100 mm."""

import math
from pathlib import Path

from reportlab.lib.colors import Color, black
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

PAGES = {"A4": (210.0, 297.0), "A3": (297.0, 420.0)}
MARGIN = 12.0          # mm non stampabili ai bordi (margine prudente per le stampanti da ufficio)
RED = Color(0.75, 0.15, 0.1)
BLUE = Color(0.12, 0.37, 0.66)


def tiles(width: float, height: float, page: str, overlap: float) -> tuple[int, int, float, float]:
    """(colonne, righe, larghezza utile, altezza utile) per coprire width×height mm."""
    pw, ph = PAGES[page]
    uw, uh = pw - 2 * MARGIN, ph - 2 * MARGIN
    nx = max(1, math.ceil((width - overlap) / (uw - overlap))) if width > uw else 1
    ny = max(1, math.ceil((height - overlap) / (uh - overlap))) if height > uh else 1
    return nx, ny, uw, uh


def write_template_pdf(path: Path, polylines: list[tuple], title: str, page: str = "A4", overlap: float = 10.0,
                       labels: list[tuple[float, float, str]] | None = None) -> dict:
    """`polylines`: [(punti in mm, chiusa)] oppure [(punti, chiusa, stile)] con stile «cut» (contorno, linea piena nera),
    «mark» (marcatura, linea sottile blu) o «mark_back» (marcatura sul retro, tratteggiata). `labels`: [(x, y, testo)].
    Il disegno parte dall'angolo in basso a sinistra del suo ingombro (+ 5 mm)."""
    polylines = [(p[0], p[1], p[2] if len(p) > 2 else "cut") for p in polylines]
    xs = [x for pts, _c, _s in polylines for x, _y in pts]
    ys = [y for pts, _c, _s in polylines for _x, y in pts]
    pad = 5.0
    x0, y0 = min(xs) - pad, min(ys) - pad
    W, H = max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad
    nx, ny, uw, uh = tiles(W, H, page, overlap)
    pw, ph = PAGES[page]
    c = canvas.Canvas(str(path), pagesize=(pw * mm, ph * mm))
    c.setTitle(f"Dima 1:1 - {title}")
    total = nx * ny
    for j in range(ny):
        for i in range(nx):
            ox, oy = x0 + i * (uw - overlap), y0 + j * (uh - overlap)      # angolo della porzione di disegno in questa pagina
            c.saveState()
            path_clip = c.beginPath()
            path_clip.rect(MARGIN * mm, MARGIN * mm, uw * mm, uh * mm)
            c.clipPath(path_clip, stroke=0, fill=0)
            for pts, closed, style in polylines:
                c.setStrokeColor(black if style == "cut" else BLUE)
                c.setLineWidth(0.35 if style == "cut" else 0.25)
                c.setDash(3, 2) if style == "mark_back" else c.setDash()
                p = c.beginPath()
                for k, (x, y) in enumerate(pts):
                    X, Y = (MARGIN + x - ox) * mm, (MARGIN + y - oy) * mm
                    p.moveTo(X, Y) if k == 0 else p.lineTo(X, Y)
                if closed:
                    p.close()
                c.drawPath(p, stroke=1, fill=0)
            c.setDash()
            c.setFillColor(BLUE)
            c.setFont("Helvetica", 7)
            for x, y, text in labels or []:
                c.drawCentredString((MARGIN + x - ox) * mm, (MARGIN + y - oy) * mm, text.replace("(retro)", "(RETRO)"))
            c.restoreState()
            # bordo della zona utile e fascia di sovrapposizione (tratteggiata) per incollare le pagine
            c.setStrokeColor(RED)
            c.setLineWidth(0.2)
            c.rect(MARGIN * mm, MARGIN * mm, uw * mm, uh * mm)
            c.setDash(2, 2)
            if i > 0:
                c.line((MARGIN + overlap) * mm, MARGIN * mm, (MARGIN + overlap) * mm, (MARGIN + uh) * mm)
            if j > 0:
                c.line(MARGIN * mm, (MARGIN + overlap) * mm, (MARGIN + uw) * mm, (MARGIN + overlap) * mm)
            c.setDash()
            for cx, cy in ((MARGIN, MARGIN), (MARGIN + uw, MARGIN), (MARGIN, MARGIN + uh), (MARGIN + uw, MARGIN + uh)):
                c.line((cx - 4) * mm, cy * mm, (cx + 4) * mm, cy * mm)
                c.line(cx * mm, (cy - 4) * mm, cx * mm, (cy + 4) * mm)
            # intestazione e barra di controllo
            c.setFillColor(RED)
            c.setFont("Helvetica", 7)
            name = f"{chr(65 + i)}{j + 1}"
            c.drawString(MARGIN * mm, (ph - MARGIN + 3) * mm,
                         f"BOZZA - DIMA 1:1 - {title} - pagina {name} ({j * nx + i + 1}/{total}) - colonne A-{chr(64 + nx)}, righe 1-{ny}")
            c.setStrokeColor(black)
            c.setLineWidth(0.5)
            c.line(MARGIN * mm, (MARGIN - 6) * mm, (MARGIN + 100) * mm, (MARGIN - 6) * mm)
            for k in range(0, 101, 10):
                c.line((MARGIN + k) * mm, (MARGIN - 6) * mm, (MARGIN + k) * mm, (MARGIN - (8 if k % 50 == 0 else 7)) * mm)
            c.setFillColor(black)
            c.drawString((MARGIN + 103) * mm, (MARGIN - 7) * mm, "100 mm: stampa al 100% (senza adattare alla pagina) e controlla con un righello")
            c.setFillColor(BLUE)
            c.drawString((MARGIN + 103) * mm, (MARGIN - 10.5) * mm, "nero = taglio · blu = marcatura · blu tratteggiato = marcatura sul RETRO")
            c.showPage()
    c.save()
    return {"pages": total, "columns": nx, "rows": ny, "size_mm": [round(W, 1), round(H, 1)], "page": page}
