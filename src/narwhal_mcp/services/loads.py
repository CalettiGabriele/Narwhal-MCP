"""Fase 3: verifiche semplici di carico su un pezzo trattato come trave (Eulero-Bernoulli, elastico lineare).

La sezione si ricava tagliando il pezzo a metà della sua lunghezza (asse più lungo dell'ingombro); carico e schema li dà
l'utente; E e snervamento vengono da materials.yaml (valori tipici). Niente instabilità, fatica, saldature, effetti locali,
concentrazioni di tensione: un controllo di ordine di grandezza con le ipotesi dichiarate, non un calcolo strutturale.
"""

import math

from ..config import load_yaml
from .core import NarwhalError

SCHEMES = {
    # schema: (momento massimo, taglio massimo, freccia massima) con P = carico totale [N], L [mm], E [MPa], I [mm4]
    "mensola_punta": (lambda P, L: P * L, lambda P: P, lambda P, L, E, I: P * L ** 3 / (3 * E * I), "mensola con carico in punta"),
    "mensola_uniforme": (lambda P, L: P * L / 2, lambda P: P, lambda P, L, E, I: P * L ** 3 / (8 * E * I), "mensola con carico uniforme"),
    "appoggiata_centro": (lambda P, L: P * L / 4, lambda P: P / 2, lambda P, L, E, I: P * L ** 3 / (48 * E * I), "trave appoggiata con carico in mezzeria"),
    "appoggiata_uniforme": (lambda P, L: P * L / 8, lambda P: P / 2, lambda P, L, E, I: 5 * P * L ** 3 / (384 * E * I), "trave appoggiata con carico uniforme"),
    "incastrata_centro": (lambda P, L: P * L / 8, lambda P: P / 2, lambda P, L, E, I: P * L ** 3 / (192 * E * I), "trave incastrata con carico in mezzeria"),
    "incastrata_uniforme": (lambda P, L: P * L / 12, lambda P: P / 2, lambda P, L, E, I: P * L ** 3 / (384 * E * I), "trave incastrata con carico uniforme"),
}


def section_properties(regions: list[dict]) -> dict:
    """Area, baricentro e momenti d'inerzia (sui due assi della sezione, per il baricentro) di regioni con fori."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    from shapely import affinity

    shape = unary_union([Polygon(r["exterior"], r["holes"]).buffer(0) for r in regions])
    if shape.is_empty or shape.area <= 0:
        raise NarwhalError("La sezione del pezzo è vuota")
    b0 = shape.bounds        # integrali attorno al centro dell'ingombro: nessuna cancellazione numerica lontano dall'origine
    shape = affinity.translate(shape, -(b0[0] + b0[2]) / 2, -(b0[1] + b0[3]) / 2)
    A, c = shape.area, shape.centroid

    def ring_moments(coords):
        iu = iv = iuv = 0.0      # ∫ v² dA, ∫ u² dA, ∫ uv dA rispetto all'origine, con il segno del verso dell'anello
        for (x0, y0), (x1, y1) in zip(coords, coords[1:]):
            cr = x0 * y1 - x1 * y0
            iu += (y0 * y0 + y0 * y1 + y1 * y1) * cr / 12
            iv += (x0 * x0 + x0 * x1 + x1 * x1) * cr / 12
            iuv += (x0 * y1 + 2 * x0 * y0 + 2 * x1 * y1 + x1 * y0) * cr / 24
        return iu, iv, iuv

    Iu = Iv = Iuv = 0.0
    pts = []
    for g in getattr(shape, "geoms", [shape]):
        for ring, outer in [(g.exterior, True)] + [(h, False) for h in g.interiors]:
            coords = list(ring.coords)
            iu, iv, iuv = ring_moments(coords)
            s = 1 if (iu >= 0) == outer else -1         # anelli esterni positivi, fori negativi, qualunque sia il verso
            Iu += s * iu
            Iv += s * iv
            Iuv += s * iuv
            if outer:
                pts += coords
    Iu -= A * c.y ** 2       # Steiner: al baricentro
    Iv -= A * c.x ** 2
    Iuv -= A * c.x * c.y
    b = shape.bounds
    return {"area_mm2": A, "centroid": (c.x, c.y), "I_h_mm4": Iu, "I_v_mm4": Iv, "I_hv_mm4": Iuv,
            "points": [(x - c.x, y - c.y) for x, y in pts],
            "c_v_mm": max(b[3] - c.y, c.y - b[1]), "c_h_mm": max(b[2] - c.x, c.x - b[0]), "size_mm": (b[2] - b[0], b[3] - b[1])}


def bending(sec: dict, along_v: bool, moment: float) -> dict:
    """Flessione deviata (assi della sezione non principali): tensione massima sui vertici, inerzia efficace nella direzione del
    carico e rapporto tra freccia laterale e freccia nella direzione del carico. Con prodotto d'inerzia nullo è la formula semplice."""
    Iu, Iv, Iuv = sec["I_h_mm4"], sec["I_v_mm4"], sec["I_hv_mm4"]
    D = Iu * Iv - Iuv ** 2
    if D <= 0:
        raise NarwhalError("Sezione degenere: momenti d'inerzia non validi")
    if along_v:      # carico lungo v: momento attorno all'asse u
        stress = [moment * (Iv * v - Iuv * u) / D for u, v in sec["points"]]
        i_eff, lateral = D / Iv, Iuv / Iv
    else:            # carico lungo u: momento attorno all'asse v
        stress = [moment * (Iu * u - Iuv * v) / D for u, v in sec["points"]]
        i_eff, lateral = D / Iu, Iuv / Iu
    return {"sigma": max(abs(s) for s in stress), "I_eff": i_eff, "lateral_ratio": abs(lateral),
            "unsymmetric": abs(Iuv) > 1e-3 * (Iu * Iv) ** 0.5}


class LoadMixin:
    def load_check(self, codice: str | None = None, ids=None, schema: str = "appoggiata_centro", carico_n: float | None = None,
                   direzione: str = "z", lunghezza_mm: float | None = None, fattore_sicurezza: float | None = None,
                   saldato: bool = False) -> dict:
        """Flessione di un pezzo come trave: tensione massima, taglio medio, freccia, utilizzo rispetto allo snervamento."""
        if schema not in SCHEMES:
            raise NarwhalError(f"Schema sconosciuto: {schema} (ammessi: {', '.join(SCHEMES)})")
        if carico_n is None or carico_n <= 0:
            raise NarwhalError("Indica il carico totale in newton (carico_n > 0): non si assume un carico")
        if direzione not in ("x", "y", "z"):
            raise NarwhalError("direzione del carico: x, y o z (asse del modello)")
        if fattore_sicurezza is not None and fattore_sicurezza < 1:
            raise NarwhalError("Il fattore di sicurezza è almeno 1")
        oids = self.resolve_parts(ids, codice, None)
        if len(oids) != 1:
            raise NarwhalError("La verifica è per un pezzo alla volta")
        objs, attrs = self._attrs()
        o, a = objs[oids[0]], attrs[oids[0]]
        b = o.bbox
        ext = [b[k + 3] - b[k] for k in range(3)]
        k = max(range(3), key=lambda i: ext[i])                 # asse della trave
        load_axis = "xyz".index(direzione)
        if load_axis == k:
            raise NarwhalError("Il carico è lungo l'asse del pezzo (sforzo assiale): qui solo flessione")
        L = lunghezza_mm or ext[k]
        normal = [0.0, 0.0, 0.0]
        normal[k] = 1.0
        up = [0.0, 0.0, 1.0] if k != 2 else [0.0, 1.0, 0.0]
        look = [-c for c in normal]
        origin = [(b[i] + b[i + 3]) / 2 for i in range(3)]
        geo = self.engine.section([o], self.project.derived, origin, normal, look, up)
        if not geo.regions:
            raise NarwhalError("Il taglio a metà del pezzo non dà una sezione chiusa (serve un solido)")
        sec = section_properties([{"exterior": r.exterior, "holes": r.holes} for r in geo.regions])
        from ..drawing import dimplan

        xdir, vdir = dimplan.view_axes(look, up)
        along_v = abs(vdir[load_axis]) > 0.9                   # carico lungo l'asse verticale della sezione
        if not along_v and abs(xdir[load_axis]) < 0.9:
            raise NarwhalError("Direzione del carico non allineata alla sezione")
        I_axis = sec["I_h_mm4"] if along_v else sec["I_v_mm4"]
        mats = load_yaml("materials.yaml", self.project.root).get("materials", {})
        m = mats.get(a.get("materiale", "")) or {}
        E = m.get("e_mpa")
        fy = m.get("welded_yield_mpa") if saldato and m.get("welded_yield_mpa") else m.get("yield_mpa")
        if not E or not fy:
            raise NarwhalError(f"Materiale «{a.get('materiale') or '?'}» senza modulo elastico o snervamento in materials.yaml")
        Mf, Vf, df, label = SCHEMES[schema]
        M, V = Mf(carico_n, L), Vf(carico_n)
        bend = bending(sec, along_v, M)
        sigma, I = bend["sigma"], bend["I_eff"]
        tau = V / sec["area_mm2"]
        delta = df(carico_n, L, E, I)
        util = sigma / fy
        out = {"status": "BOZZA", "part": a.get("codice_pezzo") or o.name, "scheme": label, "load_n": carico_n, "load_direction": direzione,
               "span_mm": round(L, 1), "material": a.get("materiale"), "e_mpa": E, "yield_mpa": fy,
               "section": {"area_mm2": round(sec["area_mm2"], 1), "I_axis_mm4": round(I_axis, 1), "I_hv_mm4": round(sec["I_hv_mm4"], 1),
                           "I_eff_mm4": round(I, 1), "W_eff_mm3": round(M / sigma, 1) if sigma else None,
                           "size_mm": [round(x, 1) for x in sec["size_mm"]]},
               "moment_nmm": round(M, 1), "sigma_mpa": round(sigma, 2), "tau_avg_mpa": round(tau, 2), "deflection_mm": round(delta, 3),
               "deflection_ratio": f"L/{L / delta:.0f}" if delta > 0 else None, "utilization": round(util, 3)}
        warnings = []
        if bend["unsymmetric"]:
            out["lateral_deflection_mm"] = round(delta * bend["lateral_ratio"], 3)
            warnings.append("sezione non simmetrica rispetto agli assi del carico: flessione deviata, il pezzo si inflette anche di lato "
                            f"({out['lateral_deflection_mm']} mm); calcolo con il prodotto d'inerzia")
        if fattore_sicurezza:
            out["allowable_mpa"] = round(fy / fattore_sicurezza, 1)
            out["within_allowable"] = sigma <= fy / fattore_sicurezza
        else:
            warnings.append("senza fattore di sicurezza si riporta solo l'utilizzo rispetto allo snervamento")
        if m.get("welded_yield_mpa") and not saldato and m.get("welded_yield_mpa") < fy:
            warnings.append(f"se il pezzo è saldato vicino alla zona più sollecitata lo snervamento scende a {m['welded_yield_mpa']} MPa (saldato=true)")
        if o.fidelity.value != "exact":
            warnings.append(f"geometria {o.fidelity.value}: sezione approssimata")
        if L < 5 * max(sec["size_mm"]):
            warnings.append("pezzo tozzo (luce < 5 volte l'altezza della sezione): la teoria della trave è poco attendibile")
        out["warnings"] = warnings
        out["assumptions"] = ["trave di Eulero-Bernoulli, materiale elastico lineare, piccoli spostamenti",
                              "sezione costante pari a quella a metà lunghezza; luce = lato lungo dell'ingombro se non indicata",
                              "taglio come valore medio V/A; nessuna instabilità (svergolamento, imbozzamento), fatica o verifica delle saldature",
                              "E e snervamento tipici da materials.yaml: da validare con le schede del materiale",
                              "controllo di ordine di grandezza in stato BOZZA: non sostituisce il calcolo di un ingegnere"]
        return out
