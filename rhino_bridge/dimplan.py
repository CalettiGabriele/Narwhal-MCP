"""Pianificazione delle quote (livello 3): ingombro e posizione rispetto a ordinate, ponti, diametrale.

Python puro (nessuna dipendenza da Rhino), così si testa fuori da Rhino. Lavora in coordinate di
vista (u orizzontale, v verticale) relative al centro dell'ingombro; il bridge le converte in 3D.
"""

import math


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def view_axes(look, up):
    """(direzione orizzontale, direzione verticale) della vista."""
    return _cross(up, [-look[0], -look[1], -look[2]]), list(up)


def _axis(vec):
    """(indice asse mondo, segno) se il vettore è allineato a un asse, altrimenti None."""
    norm = math.sqrt(sum(c * c for c in vec))
    if norm == 0:
        return None
    k = max(range(3), key=lambda i: abs(vec[i]))
    if abs(vec[k]) / norm < 0.99:
        return None
    return k, (1 if vec[k] > 0 else -1)


def _ponte_below(refs, z, tol=1e-6):
    cands = [(zz, n) for n, zz in refs.get("ponti", []) if zz <= z + tol]
    return max(cands) if cands else None


def _reference(k, refs, bmin, bmax, notes, name):
    """Riferimento per l'asse mondo k: (coordinata riferimento, coordinata bordo pezzo, etichetta) o None."""
    longitudinal = 0 if refs.get("axis", "x") == "x" else 1
    if k == 2:
        hit = _ponte_below(refs, bmin[2])
        if hit is None:
            notes.append("%s: sotto il ponte più basso configurato, quota di posizione verticale non creata" % name)
            return None
        z, n = hit
        if abs(bmin[2] - z) < 1e-6:
            return None
        return z, bmin[2], "PONTE %s" % n
    if k == longitudinal:
        g = refs.get("ordinate") or {}
        if g.get("origin") is None or not g.get("spacing_mm"):
            notes.append("%s: griglia ordinate non configurata, quota di posizione longitudinale non creata" % name)
            return None
        n = g.get("number_at_origin", 0) + (bmin[k] - g["origin"]) / g["spacing_mm"]
        n0 = math.floor(n + 1e-9)
        wr = g["origin"] + (n0 - g.get("number_at_origin", 0)) * g["spacing_mm"]
        if abs(bmin[k] - wr) < 1e-6:
            return None
        return wr, bmin[k], "ORD %g" % n0
    cl = refs.get("centerline", 0.0)
    if bmin[k] <= cl <= bmax[k]:
        notes.append("%s: il pezzo attraversa il piano diametrale, quota trasversale non creata" % name)
        return None
    return cl, (bmin[k] if bmin[k] > cl else bmax[k]), "CL"


def plan(look, up, bmin, bmax, refs, name="pezzo"):
    """Ritorna (quote, note). Ogni quota: {kind, p1:(u,v), p2:(u,v), side, stack, ref_label}.

    side: 'bottom' (quota orizzontale sotto) o 'left' (quota verticale a sinistra); stack: ordine di
    impilamento (1 = più vicina al pezzo) per evitare sovrapposizioni.
    """
    notes = []
    xdir, vdir = view_axes(look, up)
    ax_h, ax_v = _axis(xdir), _axis(vdir)
    if ax_h is None or ax_v is None:
        return [], ["%s: vista non allineata agli assi, quote non create" % name]
    c = [(bmin[i] + bmax[i]) / 2.0 for i in range(3)]

    def rng(info):
        k, s = info
        return sorted((s * (bmin[k] - c[k]), s * (bmax[k] - c[k])))

    (u0, u1), (v0, v1) = rng(ax_h), rng(ax_v)
    dims = [
        {"kind": "ingombro", "p1": (u0, v0), "p2": (u1, v0), "side": "bottom", "stack": 1, "ref_label": None},
        {"kind": "ingombro", "p1": (u0, v0), "p2": (u0, v1), "side": "left", "stack": 1, "ref_label": None},
    ]
    for info, side in ((ax_h, "bottom"), (ax_v, "left")):
        k, s = info
        ref = _reference(k, refs, bmin, bmax, notes, name)
        if ref is None:
            continue
        wr, we, label = ref
        ur, ue = s * (wr - c[k]), s * (we - c[k])
        p1, p2 = ((ur, v0), (ue, v0)) if side == "bottom" else ((u0, ur), (u0, ue))
        dims.append({"kind": "posizione", "p1": p1, "p2": p2, "side": side, "stack": 2, "ref_label": label})
    return dims, notes
