"""Tabella di piega di un tubo a partire dalle primitive del B-rep (cilindri e tori). Puro Python, nessuna dipendenza da OCC.

Convenzioni (le stesse del risultato):
- la linea d'asse va dal primo all'ultimo estremo; i tratti dritti sono misurati tra i punti di tangenza (lunghezza da
  avanzare), non fino ai vertici;
- per ogni curva: angolo di piega (deviazione tra i tratti dritti), raggio d'asse e lunghezza dell'arco sull'asse;
- rotazione: angolo attorno alla direzione di avanzamento che porta il piano della curva precedente su quello della curva
  corrente, con la regola della mano destra (la prima curva ha rotazione 0, è il piano di riferimento);
- vertici: intersezione delle tangenti, per la polilinea di controllo.
"""

import math

TWO_PI = 2 * math.pi
MAX_PLANES = 4      # un tubo ha due estremità piane; qualcuna in più (tagli obliqui, spianature) si tollera con un avviso


class TubeError(ValueError):
    pass


def _sub(a, b):
    return [x - y for x, y in zip(a, b)]


def _add(a, b, k=1.0):
    return [x + k * y for x, y in zip(a, b)]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _len(a):
    return math.sqrt(_dot(a, a))


def _unit(a):
    n = _len(a)
    if n < 1e-12:
        raise TubeError("direzione nulla nella linea d'asse")
    return [x / n for x in a]


def _arc_point(arc, u):
    ca, sa = math.cos(u), math.sin(u)
    perp = _cross(arc["n"], arc["rho"])
    return [arc["C"][i] + ca * arc["rho"][i] + sa * perp[i] for i in range(3)]


def _dedupe(items, key):
    seen, out = set(), []
    for it in items:
        k = key(it)
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out


def _r3(v):
    return tuple(round(x, 3) + 0.0 for x in v)


def build_path(cylinders: list[dict], tori: list[dict], planes: int = 0, unrecognized: int = 0) -> dict:
    """Tabella di piega da cilindri {p0, p1, r} e tori {center, axis, radial0, u0, u1, R, r}. TubeError se non è un tubo piegato leggibile."""
    warnings: list[str] = []
    if planes > MAX_PLANES:
        raise TubeError(f"{planes} facce piane: non è un tubo (un tubo ha due facce piane di estremità), forse una piastra o un blocco con fori")
    radii = [c["r"] for c in cylinders] + [t["r"] for t in tori]
    if not radii:
        raise TubeError("nessun cilindro o toro analitico riconosciuto: non è un tubo, oppure le superfici sono NURBS (3DM): esporta in STEP")
    r_out = max(radii)
    tol_r = 1e-3 * r_out + 1e-3
    inner = [r for r in radii if r < r_out - tol_r]
    r_in = max(inner) if inner else None
    if r_in is not None and any(abs(r - r_in) > tol_r for r in inner):
        warnings.append("raggi diversi dal diametro esterno e da quello interno (tubo rastremato o con riduzioni?): usato solo il diametro esterno")
    cyls = _dedupe([c for c in cylinders if abs(c["r"] - r_out) <= tol_r],
                   lambda c: tuple(sorted([_r3(c["p0"]), _r3(c["p1"])])))
    tors = _dedupe([t for t in tori if abs(t["r"] - r_out) <= tol_r],
                   lambda t: (_r3(t["center"]), _r3(t["axis"]), round(t["u0"], 4), round(t["u1"], 4), round(t["R"], 3)))
    items = []
    for c in cyls:
        if _len(_sub(c["p1"], c["p0"])) > 1e-6:
            items.append({"t": "s", "a": c["p0"], "b": c["p1"]})
    for t in tors:
        u0, u1 = t["u0"], t["u1"]
        if u1 < u0:
            u1 += TWO_PI
        if u1 - u0 >= TWO_PI - 1e-6:
            warnings.append("toro completo ignorato (non è una curva del tubo)")
            continue
        arc = {"t": "a", "C": t["center"], "n": _unit(t["axis"]), "rho": t["radial0"], "u0": u0, "u1": u1, "R": t["R"]}
        arc["a"], arc["b"] = _arc_point(arc, u0), _arc_point(arc, u1)
        items.append(arc)
    if not items:
        raise TubeError("nessun tratto del tubo utilizzabile")

    # --- catena dei tratti, dagli estremi liberi -----------------------------------------------------------------------
    tol = max(0.05, 0.02 * r_out)
    ends = [(i, w) for i in range(len(items)) for w in (0, 1)]
    pt = lambda i, w: items[i]["a"] if w == 0 else items[i]["b"]   # noqa: E731
    nbr: dict[tuple[int, int], tuple[int, int]] = {}
    for i, w in ends:
        near = [(j, v) for j, v in ends if j != i and _len(_sub(pt(i, w), pt(j, v))) <= tol]
        if len(near) > 1:
            raise TubeError("tubo ramificato o tratti sovrapposti: la linea d'asse non è una catena semplice")
        if near:
            nbr[(i, w)] = near[0]
    free = [e for e in ends if e not in nbr]
    if not free:
        raise TubeError("il tubo si chiude su sé stesso (anello): non gestito")
    if len(free) != 2:
        raise TubeError(f"percorso non continuo: {len(free)} estremità libere (più tubi nello stesso oggetto o tubo ramificato)")
    order, (i, w) = [], free[0]
    while True:
        order.append((i, w))
        nxt = nbr.get((i, 1 - w))
        if nxt is None:
            break
        i, w = nxt
    if len(order) != len(items):
        raise TubeError("più tubi separati nello stesso oggetto: seleziona un pezzo alla volta")

    # --- elementi orientati nel verso di avanzamento -----------------------------------------------------------------------
    els = []
    for i, w in order:
        it = items[i]
        if it["t"] == "s":
            p0, p1 = (it["a"], it["b"]) if w == 0 else (it["b"], it["a"])
            els.append({"t": "s", "p0": p0, "p1": p1, "d": _unit(_sub(p1, p0))})
        else:
            s = 1.0 if w == 0 else -1.0
            p0, p1 = (it["a"], it["b"]) if w == 0 else (it["b"], it["a"])
            tang = lambda p: _unit([s * x for x in _cross(it["n"], _sub(p, it["C"]))])   # noqa: E731
            els.append({"t": "a", "p0": p0, "p1": p1, "d0": tang(p0), "d1": tang(p1), "R": it["R"], "ang": it["u1"] - it["u0"],
                        "nb": [s * x for x in it["n"]], "C": it["C"]})
    merged: list[dict] = []
    for e in els:
        last = merged[-1] if merged else None
        if last and e["t"] == "s" and last["t"] == "s" and _dot(last["d"], e["d"]) > 1 - 1e-9:
            last["p1"] = e["p1"]
        elif (last and e["t"] == "a" and last["t"] == "a" and _len(_sub(last["C"], e["C"])) <= tol
              and _dot(last["nb"], e["nb"]) > 1 - 1e-9 and abs(last["R"] - e["R"]) <= tol):
            last["p1"], last["d1"], last["ang"] = e["p1"], e["d1"], last["ang"] + e["ang"]
        else:
            merged.append(dict(e))

    straights, bends, expect_straight = [], [], True
    for e in merged:
        if e["t"] == "s":
            straights.append(e)
            expect_straight = False
        else:
            if expect_straight:     # due curve di seguito (o curva all'inizio): tratto dritto di lunghezza zero
                straights.append({"t": "s", "p0": e["p0"], "p1": e["p0"], "d": e["d0"]})
            bends.append(e)
            expect_straight = True
    if expect_straight:
        last = bends[-1] if bends else None
        if last is None:
            raise TubeError("nessun tratto dritto nel tubo")
        straights.append({"t": "s", "p0": last["p1"], "p1": last["p1"], "d": last["d1"]})

    # --- tabella ---------------------------------------------------------------------------------------------------------------
    lengths = [_len(_sub(s["p1"], s["p0"])) for s in straights]
    rows, table_bends, points = [], [], [straights[0]["p0"]]
    non_tangent = 0
    for k, b in enumerate(bends):
        if _dot(straights[k]["d"], b["d0"]) < 0.999 or _dot(straights[k + 1]["d"], b["d1"]) < 0.999:
            non_tangent += 1
        if k == 0:
            rot = 0.0
        else:
            d = straights[k]["d"]
            rot = math.degrees(math.atan2(_dot(d, _cross(bends[k - 1]["nb"], b["nb"])), _dot(bends[k - 1]["nb"], b["nb"])))
        deg = math.degrees(b["ang"])
        vertex = None
        if deg < 179.0:
            vertex = _add(b["p0"], b["d0"], b["R"] * math.tan(b["ang"] / 2))
            points.append(vertex)
        else:
            warnings.append(f"curva {k + 1} di {deg:.0f}°: vertice delle tangenti non definito")
        table_bends.append({"n": k + 1, "angle_deg": round(deg, 2), "radius_mm": round(b["R"], 2), "radius_ratio": round(b["R"] / (2 * r_out), 2),
                            "arc_length_mm": round(b["R"] * b["ang"], 2), "rotation_deg": round(rot, 2), "rotation_deg_360": round(rot % 360.0, 2),
                            "vertex_mm": [round(x, 2) for x in vertex] if vertex else None})
        rows.append({"n": k + 1, "feed_mm": round(lengths[k], 2), "rotation_deg": round(rot, 2), "bend_deg": round(deg, 2)})
    rows.append({"n": len(bends) + 1, "feed_mm": round(lengths[-1], 2), "rotation_deg": None, "bend_deg": None})
    points.append(straights[-1]["p1"])
    if non_tangent:
        warnings.append(f"{non_tangent} raccordi non tangenti tra tratti dritti e curve (curve a spigolo o tubo tagliato in obliquo?): tabella da verificare")
    if planes != 2:
        warnings.append(f"{planes} facce piane invece di 2: estremità non tagliate dritte o pezzo che non è solo un tubo")
    if unrecognized:
        warnings.append(f"{unrecognized} facce non riconosciute come cilindro o toro: la tabella potrebbe non coprire tutto il pezzo")
    arc_total = sum(b["R"] * b["ang"] for b in bends)
    return {"outer_diameter_mm": round(2 * r_out, 3), "wall_mm": round(r_out - r_in, 3) if r_in else None, "hollow": r_in is not None,
            "bends": table_bends, "rows": rows, "straights_mm": [round(x, 2) for x in lengths],
            "points_mm": [[round(x, 2) for x in p] for p in points],
            "developed_length_mm": round(sum(lengths) + arc_total, 2), "straight_total_mm": round(sum(lengths), 2),
            "arc_total_mm": round(arc_total, 2), "warnings": warnings}
