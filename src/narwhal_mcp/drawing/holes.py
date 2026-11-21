"""Fori e aperture interne di una vista (profilo di una lamiera): riconoscimento e tabella per l'officina.

Funzione pura sulle polilinee 2D (u, v) della vista. L'origine delle quote è l'angolo in basso a sinistra dell'ingombro del
profilo esterno: X verso destra, Y verso l'alto, come nella vista.
"""

import math

from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

ROUND = 1   # decimali delle quote in tabella


def _loops(polylines) -> tuple[Polygon | None, list[Polygon]]:
    """(profilo esterno, aperture interne) dalle polilinee visibili della vista."""
    segs = [LineString(pl) for pl in polylines if len(pl) >= 2]
    if not segs:
        return None, []
    faces = list(polygonize(unary_union(segs)))   # unary_union annoda le linee; niente linemerge (fallisce con una sola linea)
    if not faces:
        return None, []
    outer = max(faces, key=lambda p: Polygon(p.exterior).area)
    outer_fill = Polygon(outer.exterior)
    inner = [p for p in faces if p is not outer and outer_fill.contains(p.representative_point()) and p.area > 1.0]
    # una faccia di polygonize che copre un foro è la faccia del foro stesso: va tenuta; quelle annidate in un'altra no
    inner = [p for p in inner if not any(q is not p and Polygon(q.exterior).contains(p.representative_point()) and Polygon(q.exterior).area > Polygon(p.exterior).area for q in inner)]
    return outer_fill, [Polygon(p.exterior) for p in inner]


def _circle(poly: Polygon) -> tuple[float, float, float] | None:
    pts = list(poly.exterior.coords)[:-1]
    if len(pts) < 8:
        return None
    c = poly.centroid
    r = [math.dist((c.x, c.y), p) for p in pts]
    mean = sum(r) / len(r)
    if mean <= 0 or (max(r) - min(r)) > 0.04 * mean:
        return None
    return c.x, c.y, 2.0 * mean


def _rect(poly: Polygon) -> tuple[float, float, float, float] | None:
    box = poly.minimum_rotated_rectangle
    if box.area <= 0 or poly.area < 0.985 * box.area:
        return None
    pts = list(box.exterior.coords)[:-1]
    w, h = math.dist(pts[0], pts[1]), math.dist(pts[1], pts[2])
    a = math.degrees(math.atan2(pts[1][1] - pts[0][1], pts[1][0] - pts[0][0])) % 90
    if min(a, 90 - a) > 2.0:   # ruotato rispetto agli assi della vista: lo si tratta come forma libera
        return None
    minx, miny, maxx, maxy = poly.bounds
    return minx, miny, maxx - minx, maxy - miny


def _slot(poly: Polygon) -> tuple[float, float, float, float] | None:
    """Asola (stadio): rettangolo con le due estremità semicircolari."""
    minx, miny, maxx, maxy = poly.bounds
    w, h = maxx - minx, maxy - miny
    long_, short = max(w, h), min(w, h)
    if short <= 0 or long_ < 1.2 * short:
        return None
    expected = long_ * short - (4 - math.pi) * (short / 2) ** 2
    return (minx, miny, w, h) if abs(poly.area - expected) <= 0.03 * expected else None


def _notches(outer: Polygon) -> list[tuple[float, float, float, float, float | None]]:
    """Tacche arrotondate sul bordo (scoli, intagli): zone concave piccole che una chiusura morfologica riempie e il cui bordo
    è un arco (≥ 5 vertici). Gli angoli rientranti netti non sono tacche. [(x, y, larghezza, profondità, diametro | None)]."""
    import numpy as np

    minx, miny, maxx, maxy = outer.bounds
    r = min(40.0, max(8.0, 0.012 * max(maxx - minx, maxy - miny)))
    diff = outer.buffer(r).buffer(-r).difference(outer)
    ring = list(outer.exterior.coords)[:-1]
    out = []
    for g in getattr(diff, "geoms", [diff]):
        if g.is_empty or g.area < 20.0 or g.area > 30 * r * r * math.pi:
            continue
        zone = g.buffer(0.5)
        pts = [p for p in ring if zone.contains(__import__("shapely").geometry.Point(p))]
        if len(pts) < 5:
            continue
        box = g.minimum_rotated_rectangle
        q = list(box.exterior.coords)[:-1]
        a, b = math.dist(q[0], q[1]), math.dist(q[1], q[2])
        dia = None
        P = np.array(pts)
        A = np.c_[2 * P[:, 0], 2 * P[:, 1], np.ones(len(P))]
        sol, *_ = np.linalg.lstsq(A, (P ** 2).sum(axis=1), rcond=None)
        rad = math.sqrt(max(sol[2] + sol[0] ** 2 + sol[1] ** 2, 0.0))
        if rad > 0 and np.abs(np.hypot(P[:, 0] - sol[0], P[:, 1] - sol[1]) - rad).max() < 0.05 * rad:
            dia = round(2 * rad, 1)
        c = g.centroid
        out.append((c.x, c.y, max(a, b), min(a, b), dia))
    return out


def check_declared(text: str, res: dict) -> list[str]:
    """Confronta le quantità dichiarate nelle note («2 scoli D40», «3 passacavi D25») con i fori trovati nel modello."""
    import re

    warnings = []
    holes = res.get("holes", [])
    for m in re.finditer(r"(\d+)\s*(?:x|×)?\s*([a-zA-Zàèéìòù]+)\s*(?:D|Ø|ø|d=)\s?(\d+(?:[.,]\d+)?)", text or ""):
        n, word, d = int(m.group(1)), m.group(2).lower(), float(m.group(3).replace(",", "."))
        if word in ("mm", "kg", "x"):
            continue
        found = [h for h in holes if (h["kind"] in ("circle", "notch")) and abs((h.get("d") or 0) - d) <= max(1.0, 0.06 * d)]
        if len(found) != n:
            ids = ", ".join(h["id"] for h in found) or "nessuno"
            warnings.append(f"le note dichiarano {n} {word} Ø{d:g} ma nel modello ne risultano {len(found)} ({ids}): quale vale?")
    return warnings


def analyze(polylines, tol_edge_mm: float = 0.0) -> dict:
    """{'origin': (u0, v0), 'size': (L, H), 'holes': [...], 'warnings': [...]}.

    Ogni foro: id (A1, A2… cerchi dello stesso diametro; R1… rettangoli; F1… forme libere), kind, x, y (centro per i cerchi,
    angolo in basso a sinistra per i rettangoli, baricentro per le forme libere), d | w, h, min_edge (distanza dal bordo)."""
    outer, loops = _loops(polylines)
    if outer is None:
        return {"origin": None, "size": None, "holes": [], "warnings": []}
    u0, v0, u1, v1 = outer.bounds
    circles: dict[float, list] = {}
    rects, slots, others = [], [], []
    for p in loops:
        cc = _circle(p)
        edge = outer.exterior.distance(p)
        if cc:
            circles.setdefault(round(cc[2], 1), []).append((cc[0], cc[1], cc[2], edge))
            continue
        rr = _rect(p)
        if rr:
            rects.append((rr, edge))
            continue
        ss = _slot(p)
        if ss:
            slots.append((ss, edge))
        else:
            c = p.centroid
            others.append(((c.x, c.y, p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]), edge))
    holes, warnings = [], []
    notches = _notches(outer)
    for gi, (d, items) in enumerate(sorted(circles.items(), key=lambda kv: -kv[0])):
        letter = chr(ord("A") + gi % 26)
        for k, (cx, cy, dd, edge) in enumerate(sorted(items, key=lambda t: (round(t[1], 0), t[0])), 1):
            holes.append({"id": f"{letter}{k}", "kind": "circle", "x": round(cx - u0, ROUND), "y": round(cy - v0, ROUND),
                          "d": round(dd, 1), "min_edge": round(edge, 1)})
            if edge < 0.5 * dd:
                warnings.append(f"foro {letter}{k} Ø{dd:.0f} a {edge:.0f} mm dal bordo (meno di mezzo diametro)")
    for k, ((x, y, w, h), edge) in enumerate(sorted(rects, key=lambda t: (-t[0][2] * t[0][3])), 1):
        holes.append({"id": f"R{k}", "kind": "rect", "x": round(x - u0, ROUND), "y": round(y - v0, ROUND), "w": round(w, 1),
                      "h": round(h, 1), "min_edge": round(edge, 1)})
    for k, ((x, y, w, h), edge) in enumerate(sorted(slots, key=lambda t: -t[0][2] * t[0][3]), 1):
        holes.append({"id": f"S{k}", "kind": "slot", "x": round(x - u0, ROUND), "y": round(y - v0, ROUND), "w": round(w, 1),
                      "h": round(h, 1), "min_edge": round(edge, 1)})
    for k, ((x, y, w, h), edge) in enumerate(others, 1):
        holes.append({"id": f"F{k}", "kind": "free", "x": round(x - u0, ROUND), "y": round(y - v0, ROUND), "w": round(w, 1),
                      "h": round(h, 1), "min_edge": round(edge, 1)})
    for k, (cx, cy, w, d, dia) in enumerate(sorted(notches, key=lambda t: (-t[2], t[0])), 1):
        holes.append({"id": f"N{k}", "kind": "notch", "x": round(cx - u0, ROUND), "y": round(cy - v0, ROUND), "w": round(w, 1),
                      "h": round(d, 1), "d": dia, "min_edge": 0.0})
    return {"origin": (u0, v0), "size": (round(u1 - u0, 1), round(v1 - v0, 1)), "holes": holes, "warnings": warnings}


def summary(holes: list[dict]) -> str:
    """Es.: «10× Ø18, 1× rettangolare 560×1100, 2× forma libera»."""
    parts = []
    circ: dict[float, int] = {}
    for h in holes:
        if h["kind"] == "circle":
            circ[h["d"]] = circ.get(h["d"], 0) + 1
    parts += [f"{n}× Ø{d:g}" for d, n in sorted(circ.items(), reverse=True)]
    parts += [f"1× rettangolare {h['w']:g}×{h['h']:g}" for h in holes if h["kind"] == "rect"]
    slots = [h for h in holes if h["kind"] == "slot"]
    if slots:
        parts.append(f"{len(slots)}× asola {slots[0]['w']:g}×{slots[0]['h']:g}")
    notches = [h for h in holes if h["kind"] == "notch"]
    if notches:
        parts.append(f"{len(notches)}× tacca sul bordo" + (f" Ø{notches[0]['d']:g}" if notches[0].get("d") else ""))
    free = sum(1 for h in holes if h["kind"] == "free")
    if free:
        parts.append(f"{free}× forma libera")
    return ", ".join(parts) or "nessun foro interno"
