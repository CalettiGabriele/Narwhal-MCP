"""Composizione della tavola: cornice, cartiglio, viste in scala, retini, etichette, quote, distinta, stato BOZZA.

Funzione pura e deterministica: (tavola + disegni + attributi + regole) -> scena 2D. Uguale su ogni sistema operativo.
"""

import math

from shapely.geometry import Polygon

from ..config.sheets import format_fields
from ..domain.drawing import DrawingItem, PlacedView, Sheet
from . import dimplan, holes as holelib
from .hatch import PATTERNS, hatch_lines
from .scene import Scene

# margini attorno al disegno dentro il riquadro di una vista (mm di carta): spazio per quote e didascalia
PAD_L, PAD_R, PAD_B, PAD_T = 24.0, 16.0, 30.0, 16.0   # sopra e a destra: catene dei rinforzi e richiami di raggi/smussi
BOM_WEIGHTS = {"codice": 0.20, "descrizione": 0.28, "spessore_mm": 0.10, "materiale": 0.14, "qta": 0.09, "massa_kg": 0.19}
BOM_LABELS = {"codice": "CODICE", "descrizione": "DESCRIZIONE", "spessore_mm": "SP. mm", "materiale": "MATERIALE",
              "qta": "Q.TÀ", "massa_kg": "MASSA kg"}


def view_size(bbox: list[float], scale: float) -> tuple[float, float]:
    """Dimensione del riquadro (mm di carta) per un disegno di ingombro `bbox` (mm) in scala 1:scale."""
    return (bbox[2] - bbox[0]) / scale + PAD_L + PAD_R, (bbox[3] - bbox[1]) / scale + PAD_B + PAD_T


CHAR_W = 0.82   # larghezza media di un carattere / altezza del testo (con il fattore font dei writer)


def fit_height(text, width_mm: float, height_mm: float, min_height: float = 1.7) -> float:
    """Riduce l'altezza del testo (fino a min_height) per farlo stare nella larghezza prima di troncarlo."""
    n = len(str(text))
    return max(min_height, min(height_mm, width_mm / (CHAR_W * n))) if n else height_mm


def fit_text(text, width_mm: float, height_mm: float) -> str:
    """Tronca alla larghezza disponibile."""
    n = max(1, int(width_mm / (height_mm * CHAR_W)))
    text = str(text)
    return text if len(text) <= n else text[: max(1, n - 1)] + "…"


def _fmt(v: float) -> str:
    return f"{v:.0f}" if abs(v) >= 10 else f"{v:.1f}"


def _arrow(scene: Scene, x: float, y: float, dx: float, dy: float, size: float = 1.8) -> None:
    """Freccia (triangolo) con la punta in (x, y) rivolta verso (dx, dy) unitario."""
    px, py = -dy, dx
    bx, by = x - dx * size, y - dy * size
    scene.line("quote", [(x, y), (bx + px * size / 4, by + py * size / 4), (bx - px * size / 4, by - py * size / 4)], closed=True)


def _draw_dim(scene: Scene, a: tuple, b: tuple, side: str, offset: float, text_h: float, ref_label: str | None, value_mm: float) -> None:
    """Quota lineare tra i punti carta a e b, con la linea a distanza `offset`: orizzontale sotto ('bottom') o sopra ('top'),
    verticale a sinistra ('left') o a destra ('right')."""
    if side == "bottom":
        y = min(a[1], b[1]) - offset
        scene.line("quote", [(a[0], a[1]), (a[0], y - 1.5)])
        scene.line("quote", [(b[0], b[1]), (b[0], y - 1.5)])
        x0, x1 = sorted((a[0], b[0]))
        scene.line("quote", [(x0, y), (x1, y)])
        _arrow(scene, x0, y, 1, 0); _arrow(scene, x1, y, -1, 0)
        scene.text("quote", (x0 + x1) / 2, y + 0.8, text_h, _fmt(value_mm), anchor="center")
        if ref_label:
            scene.text("quote", a[0], y - text_h - 1.2, text_h * 0.8, ref_label, anchor="center")
    elif side == "top":
        y = max(a[1], b[1]) + offset
        scene.line("quote", [(a[0], a[1]), (a[0], y + 1.5)])
        scene.line("quote", [(b[0], b[1]), (b[0], y + 1.5)])
        x0, x1 = sorted((a[0], b[0]))
        scene.line("quote", [(x0, y), (x1, y)])
        _arrow(scene, x0, y, 1, 0); _arrow(scene, x1, y, -1, 0)
        scene.text("quote", (x0 + x1) / 2, y + 0.8, text_h, _fmt(value_mm), anchor="center")
    elif side == "right":
        x = max(a[0], b[0]) + offset
        scene.line("quote", [(a[0], a[1]), (x + 1.5, a[1])])
        scene.line("quote", [(b[0], b[1]), (x + 1.5, b[1])])
        y0, y1 = sorted((a[1], b[1]))
        scene.line("quote", [(x, y0), (x, y1)])
        _arrow(scene, x, y0, 0, 1); _arrow(scene, x, y1, 0, -1)
        scene.text("quote", x + text_h + 0.4, (y0 + y1) / 2, text_h, _fmt(value_mm), rotation=90, anchor="center")
    else:
        x = min(a[0], b[0]) - offset
        scene.line("quote", [(a[0], a[1]), (x - 1.5, a[1])])
        scene.line("quote", [(b[0], b[1]), (x - 1.5, b[1])])
        y0, y1 = sorted((a[1], b[1]))
        scene.line("quote", [(x, y0), (x, y1)])
        _arrow(scene, x, y0, 0, 1); _arrow(scene, x, y1, 0, -1)
        scene.text("quote", x - 0.8, (y0 + y1) / 2, text_h, _fmt(value_mm), rotation=90, anchor="center")
        if ref_label:
            scene.text("quote", x - text_h - 1.2, a[1], text_h * 0.8, ref_label, rotation=90, anchor="center")


def _transform(item: DrawingItem, placed: PlacedView):
    bb = item.geometry.bbox()
    x0, y0, _x1, _y1 = placed.rect
    ox, oy = x0 + PAD_L, y0 + PAD_B
    s = placed.scale
    return (lambda u, v: (ox + (u - bb[0]) / s, oy + (v - bb[1]) / s)), bb


def compose_sheet(sheet: Sheet, items: dict[str, DrawingItem], *, rules: dict, refs: dict, attrs: dict[str, dict],
                  bom_rows: list[dict] | None = None, bom_columns: list[str] | None = None,
                  bozza_footer: str = "BOZZA", layers: dict[str, str] | None = None) -> tuple[Scene, dict]:
    W, H = sheet.page["width"], sheet.page["height"]
    m, strip, tbh = sheet.margin, sheet.strip_width, sheet.title_block_height
    sx0 = W - m - strip
    sc = Scene(W, H)
    report = {"hatched": 0, "labelled": 0, "dimensioned": 0, "details": 0, "notes": []}

    # --- cornice, striscia laterale, cartiglio ---------------------------------------------------------------------
    sc.rect("cornice", m, m, W - m, H - m)
    sc.line("cornice", [(sx0, m), (sx0, H - m)])
    tb_top = m + tbh
    sc.line("cornice", [(sx0, tb_top), (W - m, tb_top)])
    fields = dict(sheet.fields)
    fields["stato"] = sheet.status
    cells = [(k.replace("_", " "), v or "—") for k, v in fields.items()]
    cols = 2
    rows = max(1, math.ceil(len(cells) / cols))
    cw, ch = strip / cols, tbh / rows
    for i, (label, value) in enumerate(cells):
        cx0 = sx0 + (i % cols) * cw
        cy1 = tb_top - (i // cols) * ch
        sc.rect("cartiglio", cx0, cy1 - ch, cx0 + cw, cy1)
        sc.text("testo", cx0 + 1.5, cy1 - 3.6, 1.6, fit_text(label.upper(), cw - 3, 1.6))
        layer = "bozza" if label == "stato" and value == "BOZZA" else "testo"
        vh = fit_height(value, cw - 3, 2.5)
        sc.text(layer, cx0 + 1.5, cy1 - ch + 2.0, vh, fit_text(value, cw - 3, vh))
    # footer BOZZA (piano §10): su ogni tavola finché una persona non la approva
    if sheet.status == "BOZZA":
        sc.text("bozza", m, max(1.5, m / 2 - 1), 2.6, bozza_footer)

    # --- viste in scala -----------------------------------------------------------------------------------------------
    pieces_max = int((rules.get("quote") or {}).get("max_pieces_per_section", 6))
    for placed in sheet.placed:
        item = items[placed.item_id]
        xf, bb = _transform(item, placed)
        geo = item.geometry
        for layer, polys in geo.lines.items():
            for pl in polys:
                sc.line(layer if layer in ("visible", "hidden", "section") else "visible", [xf(*p) for p in pl.points], pl.closed)
        for r in geo.regions:
            sc.line("section", [xf(*p) for p in r.exterior], True)
            for h in r.holes:
                sc.line("section", [xf(*p) for p in h], True)
        sc.text("testo", placed.rect[0] + PAD_L, placed.rect[1] + 3.0, 3.0, fit_text(placed.caption or item.label, max(placed.rect[2] - placed.rect[0] - PAD_L, 45.0), 3.0))

        if item.kind == "section":
            _annotate_section(sc, sheet, item, placed, xf, rules, refs, attrs, pieces_max, report, layers or {})
        elif "quote" in sheet.annotations:
            _annotate_view(sc, item, placed, xf, bb, rules, report)

    # --- fori della vista principale: sigle sul disegno e tabella nella striscia -------------------------------------
    hole_rows: list[dict] = []
    for iid in sheet.principal:
        placed = next((p for p in sheet.placed if p.item_id == iid), None)
        if placed is None or iid not in items:
            continue
        item = items[iid]
        xf, _bb = _transform(item, placed)
        res = holelib.analyze([pl.points for pl in item.geometry.lines.get("visible", [])])
        if not res["origin"]:
            continue
        u0, v0 = res["origin"]
        ox, oy = xf(u0, v0)
        sc.line("quote", [(ox - 3, oy), (ox + 3, oy)])
        sc.line("quote", [(ox, oy - 3), (ox, oy + 3)])
        sc.text("quote", ox + 1.2, oy + 1.0, 1.8, "0")
        # sigle sul disegno: i fori vicini (meno di 6 mm di carta) dello stesso gruppo condividono una sola sigla «A1–A3»
        centers = []
        for h in res["holes"]:
            if h["kind"] == "circle":
                centers.append((h, *xf(u0 + h["x"], v0 + h["y"]), h["d"] / placed.scale / 2 + 0.8))
            elif h["kind"] == "notch":
                centers.append((h, *xf(u0 + h["x"], v0 + h["y"]), 1.5))
            else:
                centers.append((h, *xf(u0 + h["x"] + h["w"] / 2, v0 + h["y"] + h["h"] / 2), 0.0))
            hole_rows.append(h)
        used: set[str] = set()
        for h, cx, cy, off in centers:
            if h["id"] in used:
                continue
            group = [(g, gx, gy) for g, gx, gy, _o in centers
                     if g["id"][0] == h["id"][0] and math.dist((gx, gy), (cx, cy)) < 6.0 and g["id"] not in used]
            used.update(g["id"] for g, _x, _y in group)
            text = h["id"] if len(group) == 1 else f"{group[0][0]['id']}–{group[-1][0]['id']}"
            if len(group) > 1:   # sigla di gruppo centrata sopra i fori, fuori dai simboli
                mx = sum(gx for _g, gx, _gy in group) / len(group)
                my = max(gy for _g, _gx, gy in group)
                sc.text("quote", mx, my + 2.2, 1.8, text, anchor="center")
            elif h["kind"] in ("circle", "notch"):
                sc.text("quote", cx + off, cy + (0.8 if h["kind"] == "circle" else -3.0), 1.8, text)
            else:
                sc.text("quote", cx, cy - 0.9, 1.8, text, anchor="center")
        if "quote" in sheet.annotations:
            outer, _inner = holelib.contours([pl.points for pl in item.geometry.lines.get("visible", [])])
            _detail_dims(sc, res, outer, xf, placed.scale, rules.get("dettagli") or {}, report)
        report["notes"].extend(res["warnings"])
        report["holes"] = holelib.summary(res["holes"])
        report["hole_count"] = len(res["holes"])

    # --- distinta, note di lavorazione e fori nella striscia laterale ------------------------------------------------
    zx0, zy0, zx1, zy1 = sx0, tb_top, W - m, H - m
    notes_lines = [("QUOTE: " + n) for n in report["notes"][:4]]
    if len(report["notes"]) > 4:
        notes_lines.append(f"…e altre {len(report['notes']) - 4} note sulle quote")
    for i, line in enumerate(notes_lines):
        sc.text("testo", zx0 + 2, zy0 + 2 + 3.0 * i, 1.8, fit_text(line, strip - 4, 1.8))
    y = zy1 - 2
    if sheet.bom and bom_rows is not None:
        y = _draw_bom(sc, sheet, bom_rows, bom_columns or ["codice", "descrizione", "spessore_mm", "materiale", "qta"],
                      (zx0 + 2, zy0 + 2, zx1 - 2, zy1 - 2), reserved=3.0 * len(notes_lines))
    floor = zy0 + 2 + 3.0 * len(notes_lines) + 2
    if sheet.part_notes:
        y = _draw_notes(sc, "NOTE DI LAVORAZIONE", sheet.part_notes, zx0 + 2, y - 5, zx1 - 2, floor)
    if hole_rows:
        _draw_hole_table(sc, hole_rows, zx0 + 2, y - 5, zx1 - 2, floor)
    return sc, report


def _wrap(text: str, width_mm: float, height: float) -> list[str]:
    n = max(8, int(width_mm / (height * CHAR_W)))
    lines, cur = [], ""
    for word in str(text).split():
        if len(cur) + len(word) + (1 if cur else 0) > n:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    return lines + ([cur] if cur else [])


def _draw_notes(sc: Scene, title: str, notes: list[str], x0: float, y: float, x1: float, floor: float) -> float:
    th = 1.9
    sc.text("testo", x0, y, th, title)
    y -= 4.0
    for note in notes:
        for k, line in enumerate(_wrap(note, x1 - x0 - 3, th)):
            if y < floor:
                sc.text("bozza", x0, floor, th, "…note troncate: vedi scheda pezzo")
                return floor
            sc.text("testo", x0 + (0 if k == 0 else 3), y, th, line)
            y -= 3.2
        y -= 0.8
    return y


def _draw_hole_table(sc: Scene, rows: list[dict], x0: float, y: float, x1: float, floor: float) -> float:
    th, rh = 1.8, 4.0
    sc.text("testo", x0, y, 1.9, "FORI E APERTURE (quote dall'angolo in basso a sinistra: X a destra, Y in alto)")
    y -= 3.0
    cols = [("ID", 0.12), ("FORMA", 0.40), ("X", 0.24), ("Y", 0.24)]
    xs = [x0]
    for _n, w in cols:
        xs.append(xs[-1] + (x1 - x0) * w)
    capacity = int((y - floor) / rh) - 1
    shown = rows[: max(capacity, 0)]
    for rec in [None] + shown:
        for c, (name, _w) in enumerate(cols):
            sc.rect("cartiglio", xs[c], y - rh, xs[c + 1], y)
            if rec is None:
                value = name
            elif name == "ID":
                value = rec["id"]
            elif name == "FORMA":
                value = (f"Ø{rec['d']:g}" if rec["kind"] == "circle" else
                         (f"tacca Ø{rec['d']:g}" if rec.get("d") else f"tacca {rec['w']:g}×{rec['h']:g}") if rec["kind"] == "notch" else
                         f"{'asola ' if rec['kind'] == 'slot' else ''}{rec['w']:g}×{rec['h']:g}" + (" (libera)" if rec["kind"] == "free" else ""))
            elif name == "X":
                value = f"{rec['x']:g}"
            else:
                value = f"{rec['y']:g}"
            sc.text("testo", xs[c] + 1, y - rh + 1.3, th, fit_text(value, xs[c + 1] - xs[c] - 2, th))
        y -= rh
    if len(rows) > len(shown):
        sc.text("bozza", x0, y - 3.0, th, f"…e altri {len(rows) - len(shown)} fori non mostrati")
        y -= 3.0
    return y


def _annotate_section(sc, sheet, item, placed, xf, rules, refs, attrs, pieces_max, report, layers=None):
    geo = item.geometry
    groups: dict[str, list] = {}
    for r in geo.regions:
        groups.setdefault(r.source_id, []).append(r)
    hatch_cfg = rules.get("retini") or {}
    label_cfg = rules.get("etichette") or {}
    quote_cfg = rules.get("quote") or {}

    for sid, regs in groups.items():
        a = attrs.get(sid, {})
        if "retini" in sheet.annotations:
            spec = (hatch_cfg.get("by_material") or {}).get(a.get("materiale")) or hatch_cfg.get("default") or {}
            angles = PATTERNS.get(spec.get("pattern", "Hatch1"), PATTERNS["Hatch1"])
            angles = tuple(x + (float(spec.get("angle_deg", 45)) - 45.0) for x in angles)
            for r in regs:
                for ln in hatch_lines([xf(*p) for p in r.exterior], [[xf(*p) for p in h] for h in r.holes],
                                      2.0 * float(spec.get("scale_page", 1.0)), angles):
                    sc.line("retino", ln)
                report["hatched"] += 1
        if "etichette" in sheet.annotations:
            big = max(regs, key=lambda r: Polygon(r.exterior).area)
            pt = Polygon([xf(*p) for p in big.exterior], [[xf(*p) for p in h] for h in big.holes]).representative_point()
            text = format_fields(label_cfg.get("format") or "{codice_pezzo}", a)
            sc.text("testo", pt.x, pt.y, float(label_cfg.get("height_page_mm", 2.5)), text, anchor="center")
            report["labelled"] += 1

    if "quote" in sheet.annotations and groups:
        items = list(groups.items())
        if len(items) > pieces_max:
            report["notes"].append(f"{item.id}: {len(items)} pezzi (oltre {pieces_max}): solo quote d'ingombro complessivo")
            items = [("complessivo", [r for rs in groups.values() for r in rs])]
        for sid, regs in items:
            boxes = [r.bbox3d for r in regs if r.bbox3d]
            if not boxes:
                report["notes"].append(f"{item.id}/{sid}: ingombro 3D non disponibile, quote non create")
                continue
            bmin = [min(b[i] for b in boxes) for i in range(3)]
            bmax = [max(b[i + 3] for b in boxes) for i in range(3)]
            name = f"{item.id}/{attrs.get(sid, {}).get('codice_pezzo') or sid[-8:]}"
            dims, notes = dimplan.plan(geo.look, geo.up, bmin, bmax, refs, name)
            report["notes"].extend(notes)
            xdir, vdir = dimplan.view_axes(geo.look, geo.up)
            cx = [(bmin[i] + bmax[i]) / 2 for i in range(3)]
            uc = sum(cx[i] * xdir[i] for i in range(3))
            vc = sum(cx[i] * vdir[i] for i in range(3))
            _draw_dims(sc, dims, uc, vc, xf, placed.scale, quote_cfg, report)
        _stiffener_chain(sc, groups, attrs, layers or {}, xf, rules, report, item.id)


def _draw_dims(sc, dims, uc, vc, xf, scale, cfg, report):
    h = float(cfg.get("height_page_mm", 2.5))
    off0, step = float(cfg.get("offset_page_mm", 8)), float(cfg.get("step_page_mm", 7))
    for d in dims:
        (u1, v1), (u2, v2) = d["p1"], d["p2"]
        a, b = xf(uc + u1, vc + v1), xf(uc + u2, vc + v2)
        value = abs(u2 - u1) if d["side"] == "bottom" else abs(v2 - v1)
        _draw_dim(sc, a, b, d["side"], off0 + step * (d["stack"] - 1), h, d["ref_label"], value)
        report["dimensioned"] += 1


def _annotate_view(sc, item, placed, xf, bb, rules, report):
    """Viste (Make2D/HLR): solo quote d'ingombro complessivo, senza riferimenti a ordinate/ponti."""
    cfg = rules.get("quote") or {}
    h = float(cfg.get("height_page_mm", 2.5))
    off0 = float(cfg.get("offset_page_mm", 8))
    a, b, c = xf(bb[0], bb[1]), xf(bb[2], bb[1]), xf(bb[0], bb[3])
    _draw_dim(sc, a, b, "bottom", off0, h, None, bb[2] - bb[0])
    _draw_dim(sc, a, c, "left", off0, h, None, bb[3] - bb[1])
    report["dimensioned"] += 2


# --- quote di dettaglio -----------------------------------------------------------------------------------------------------
def _leader(sc: Scene, x: float, y: float, nx: float, ny: float, text: str, h: float) -> None:
    """Richiamo: dal punto sul pezzo verso l'esterno, gomito orizzontale e testo."""
    ex, ey = x + nx * 7.0, y + ny * 7.0
    right = nx >= 0
    sc.line("quote", [(x, y), (ex, ey), (ex + (4.0 if right else -4.0), ey)])
    _arrow(sc, x, y, -nx, -ny, size=1.4)
    sc.text("quote", ex + (4.8 if right else -4.8 - CHAR_W * h * len(text)), ey - h / 2.5, h, text)


def _detail_dims(sc: Scene, res: dict, outer, xf, scale: float, cfg: dict, report: dict) -> None:
    """Vista principale di una lamiera: dimensioni delle aperture (non dei fori tondi, già in tabella) e richiami di raggi e smussi."""
    h = float(cfg.get("height_page_mm", 2.0))
    min_paper = float(cfg.get("min_opening_page_mm", 8.0))
    max_openings = int(cfg.get("max_openings", 8))
    u0, v0 = res["origin"]
    openings = sorted((o for o in res["holes"] if o["kind"] in ("rect", "slot", "free")), key=lambda o: -o["w"] * o["h"])
    drawn = 0
    for o in openings:
        if drawn >= max_openings:
            report["notes"].append(f"{len(openings) - drawn} aperture quotate solo in tabella (oltre {max_openings})")
            break
        a = xf(u0 + o["x"], v0 + o["y"])
        b = xf(u0 + o["x"] + o["w"], v0 + o["y"])
        c = xf(u0 + o["x"], v0 + o["y"] + o["h"])
        if b[0] - a[0] < min_paper or c[1] - a[1] < min_paper:
            continue
        _draw_dim(sc, c, (b[0], c[1]), "top", 3.0, h, None, o["w"])
        _draw_dim(sc, (b[0], a[1]), (b[0], c[1]), "right", 3.0, h, None, o["h"])
        sc.text("quote", (a[0] + b[0]) / 2, (a[1] + c[1]) / 2 - h / 2, h, o["id"] + (" ≈" if o["kind"] == "free" else ""), anchor="center")
        report["details"] += 2
        drawn += 1
    if outer is None:
        return
    feats = holelib.corner_features(outer)
    by_text: dict[str, list[dict]] = {}
    for f in feats:
        by_text.setdefault(f["text"], []).append(f)
    for text, group in by_text.items():
        f = group[0]
        x, y = xf(f["x"], f["y"])
        _leader(sc, x, y, f["nx"], f["ny"], (f"{len(group)}× " if len(group) > 1 else "") + text, h)
        report["details"] += 1
    if feats:
        report["corners"] = ", ".join((f"{len(g)}× " if len(g) > 1 else "") + t for t, g in by_text.items())


def _stiffener_chain(sc: Scene, groups: dict, attrs: dict, layers: dict, xf, rules: dict, report: dict, item_id: str) -> None:
    """Catene di quote tra gli assi dei rinforzi tagliati dalla sezione.

    Un rinforzo tagliato è sottile in una direzione: chi è sottile lungo u (ordinate in pianta) dà una catena orizzontale,
    chi è sottile lungo v (longitudinali in sezione trasversale) una verticale. Rinforzi sullo stesso asse contano una volta."""
    cfg = rules.get("rinforzi") or {}
    tipi = {t.lower() for t in cfg.get("tipo_elemento") or []}
    tokens = [t.lower() for t in cfg.get("layer") or []]
    if not tipi and not tokens:
        return
    chains: dict[str, list[tuple[float, float, float]]] = {"u": [], "v": []}
    for sid, regs in groups.items():
        tipo = (attrs.get(sid, {}).get("tipo_elemento") or "").lower()
        layer = (layers.get(sid) or "").lower()
        if not (tipo in tipi or any(t in layer for t in tokens)):
            continue
        pts = [p for r in regs for p in r.exterior]
        u0, u1 = min(p[0] for p in pts), max(p[0] for p in pts)
        v0, v1 = min(p[1] for p in pts), max(p[1] for p in pts)
        du, dv = u1 - u0, v1 - v0
        if du < 0.25 * dv:
            chains["u"].append(((u0 + u1) / 2, (u0 + u1) / 2, v1))
        elif dv < 0.25 * du:
            chains["v"].append(((v0 + v1) / 2, u1, (v0 + v1) / 2))
    h = float(cfg.get("height_page_mm", 2.2))
    off = float(cfg.get("offset_page_mm", 8.0))
    out = {}
    for axis, items in chains.items():
        items.sort()
        merged: list[tuple[float, float, float]] = []
        for it in items:                       # stesso asse (entro 1 mm): un solo riferimento
            if merged and abs(it[0] - merged[-1][0]) <= 1.0:
                continue
            merged.append(it)
        if len(merged) < int(cfg.get("min", 2)):
            continue
        if axis == "u":
            line = max(xf(m[1], m[2])[1] for m in merged) + off       # una sola linea di quota per tutta la catena
            for a, b in zip(merged, merged[1:]):
                pa, pb = xf(a[1], a[2]), xf(b[1], b[2])
                _draw_dim(sc, pa, pb, "top", line - max(pa[1], pb[1]), h, None, b[0] - a[0])
        else:
            line = max(xf(m[1], m[2])[0] for m in merged) + off
            for a, b in zip(merged, merged[1:]):
                pa, pb = xf(a[1], a[2]), xf(b[1], b[2])
                _draw_dim(sc, pa, pb, "right", line - max(pa[0], pb[0]), h, None, b[0] - a[0])
        gaps = [round(b[0] - a[0], 1) for a, b in zip(merged, merged[1:])]
        report["details"] += len(gaps)
        out["orizzontale" if axis == "u" else "verticale"] = {"count": len(merged), "spacing_mm": gaps}
        if max(gaps) - min(gaps) > 0.5:
            report["notes"].append(f"{item_id}: passo dei rinforzi non costante ({', '.join(f'{g:.0f}' for g in gaps)} mm)")
    if out:
        report["stiffeners"] = out


def _draw_bom(sc: Scene, sheet: Sheet, rows: list[dict], cols: list[str], zone, reserved: float) -> None:
    x0, y0, x1, ytop = zone
    weights = [BOM_WEIGHTS.get(c, 1.0 / len(cols)) for c in cols]
    total = sum(weights)
    xs = [x0]
    for w in weights:
        xs.append(xs[-1] + (x1 - x0) * w / total)
    rh, th = 5.0, 1.8
    notes = list(sheet.bom_notes)
    capacity = int((ytop - y0 - reserved - 3.0 * len(notes)) / rh) - 1
    shown = rows[: max(capacity, 0)]
    y = ytop
    for record in [None] + shown:
        for c, key in enumerate(cols):
            sc.rect("cartiglio", xs[c], y - rh, xs[c + 1], y)
            value = BOM_LABELS.get(key, key) if record is None else record.get(key, "")
            vh = fit_height(value, xs[c + 1] - xs[c] - 2, th, min_height=1.3)
            sc.text("testo", xs[c] + 1, y - rh + 1.6, vh, fit_text(value, xs[c + 1] - xs[c] - 2, vh))
        y -= rh
    if len(rows) > len(shown):
        notes.append(f"DISTINTA TRONCATA: {len(rows) - len(shown)} righe non mostrate")
    for line in notes:
        y -= 3.0
        if y < y0 + reserved:
            break
        sc.text("bozza", x0, y, th, fit_text(line, x1 - x0, th))
    return y
