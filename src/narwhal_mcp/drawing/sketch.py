"""Schizzo → 2D: da una foto o scansione di uno schizzo a mano (linee scure su fondo chiaro) a contorno e fori vettoriali.

Si cerca il contorno chiuso più grande (l'anello di tratto che racchiude l'area maggiore) e, al suo interno, gli anelli chiusi
abbastanza grandi (i fori). Scritte, quote e segni aperti vengono ignorati e contati. La linea risultante passa a metà del tratto.
Coordinate in pixel con Y verso il basso: la scala in mm la dà chi chiama. Funzione pura: gira nel worker (file non fidati).
"""

import base64
import math

MAX_SIDE = 1600


def vectorize(path: str, simplify_px: float | None = None) -> dict:
    import cv2
    import numpy as np
    from shapely.geometry import Polygon

    data = np.fromfile(path, np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError("Immagine non leggibile (formati: PNG, JPG, BMP, TIFF, WEBP)")
    h0, w0 = img.shape
    k = min(1.0, MAX_SIDE / max(h0, w0))
    if k < 1.0:
        img = cv2.resize(img, (round(w0 * k), round(h0 * k)), interpolation=cv2.INTER_AREA)
    H, W = img.shape
    side = max(H, W)
    blur = cv2.GaussianBlur(img, (5, 5), 0)
    block = max(15, (side // 40) | 1)
    bw = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, 10)
    kk = max(3, round(side / 300))
    bw = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kk, kk)))
    if not bw.any():
        raise ValueError("Nessun tratto riconosciuto: serve uno schizzo con linee scure su fondo chiaro")
    dist = cv2.distanceTransform(bw, cv2.DIST_L2, 5)
    stroke = max(1.0, 2.0 * float(np.percentile(dist[dist > 0], 90)))
    contours, hier = cv2.findContours(bw, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    hier = hier[0]
    comps = []
    for i, c in enumerate(contours):
        if hier[i][3] != -1:
            continue
        holes, child = [], hier[i][2]
        while child != -1:
            holes.append(contours[child])
            child = hier[child][0]
        inner = max(holes, key=cv2.contourArea) if holes else None
        comps.append({"outer": c, "filled": cv2.contourArea(c), "inner": inner, "enclosed": cv2.contourArea(inner) if inner is not None else 0.0})
    rings = [c for c in comps if c["enclosed"] >= 0.3 * c["filled"] and c["enclosed"] > 0]
    if not rings:
        raise ValueError("Nessun contorno chiuso nello schizzo: chiudi il perimetro del pezzo (estremi che si toccano)")
    main = max(rings, key=lambda c: c["enclosed"])
    tol = simplify_px if simplify_px is not None else max(1.0, stroke / 2)

    def poly(cnt):
        pts = [tuple(map(float, p[0])) for p in cnt]
        p = Polygon(pts).buffer(0)
        if p.geom_type != "Polygon":
            p = max(p.geoms, key=lambda g: g.area)
        return p.buffer(stroke / 2, join_style=2).simplify(tol)     # dal bordo interno del tratto alla sua mezzeria

    outline = poly(main["inner"])
    region = Polygon(main["inner"][:, 0, :].astype(float)).buffer(0)
    holes, ignored = [], 0
    for c in comps:
        if c is main:
            continue
        if c["inner"] is None or c["enclosed"] < 0.3 * c["filled"] or c["enclosed"] < 0.002 * main["enclosed"]:
            ignored += 1
            continue
        cx, cy = c["outer"][:, 0, :].mean(axis=0)
        from shapely.geometry import Point

        if not region.contains(Point(cx, cy)):
            ignored += 1
            continue
        p = poly(c["inner"])
        circ = 4 * math.pi * p.area / max(p.length ** 2, 1e-9)
        if circ >= 0.85:
            pts = np.array(p.exterior.coords[:-1])
            A = np.c_[2 * pts[:, 0], 2 * pts[:, 1], np.ones(len(pts))]
            sol, *_ = np.linalg.lstsq(A, (pts ** 2).sum(axis=1), rcond=None)
            r = math.sqrt(max(sol[2] + sol[0] ** 2 + sol[1] ** 2, 0.0))
            holes.append({"circle": [float(sol[0]), float(sol[1]), 2 * r]})
        else:
            holes.append({"polygon": [list(map(float, q)) for q in list(p.exterior.coords)[:-1]]})
    # anteprima di controllo: lo schizzo attenuato con il risultato sopra
    over = cv2.cvtColor((255 - (255 - img) // 3).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    draw = lambda pts, col: cv2.polylines(over, [np.array(pts, np.int32).reshape(-1, 1, 2)], True, col, max(2, round(side / 400)))   # noqa: E731
    draw(list(outline.exterior.coords), (12, 89, 232))
    for hh in holes:
        if "circle" in hh:
            x, y, d = hh["circle"]
            cv2.circle(over, (round(x), round(y)), round(d / 2), (12, 89, 232), max(2, round(side / 400)))
        else:
            draw(hh["polygon"], (12, 89, 232))
    ok, png = cv2.imencode(".png", over)
    return {"outline": [list(map(float, q)) for q in list(outline.exterior.coords)[:-1]], "holes": holes, "stroke_px": stroke,
            "image_px": [W, H], "ignored": ignored, "preview_png": base64.b64encode(png.tobytes()).decode() if ok else None}
