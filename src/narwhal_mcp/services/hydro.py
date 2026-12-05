"""Fase 3: idrostatica e stabilità di base con il metodo delle sezioni (regola del punto medio su N stazioni).

Lo scafo è descritto dalle sue sezioni trasversali: ogni sezione si chiude riempiendo l'area racchiusa dal fasciame (o, se il
fasciame non si chiude, con il suo inviluppo convesso, dichiarato). Assetto fisso (nessun equilibrio longitudinale con lo
sbandamento), acqua a densità costante, nessuna superficie libera, nessun allagamento progressivo: sono valori indicativi per
il progetto, NON una verifica di stabilità secondo ISO 12217 o un regolamento.
"""

import math

from .core import NarwhalError

DEFAULT_ANGLES = [0, 5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 70, 80, 90]


# --- calcolo puro sulle sezioni (unità: mm, kg) ---------------------------------------------------------------------------------
def station_shapes(stations: list[dict]) -> tuple[list[tuple[float, object]], int]:
    """[(posizione, poligono pieno della sezione)], numero di sezioni chiuse con l'inviluppo convesso."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    out, hulls = [], 0
    for st in stations:
        polys = []
        for r in st["regions"]:
            p = Polygon(r["exterior"], r["holes"]).buffer(0)
            if not p.is_empty:
                polys.append(p)
        if not polys:
            continue
        u = unary_union(polys)
        parts = getattr(u, "geoms", [u])
        filled = unary_union([Polygon(g.exterior) for g in parts])
        if filled.area <= u.area * 1.02 and u.area < 0.5 * u.convex_hull.area:   # strisce sottili che non racchiudono un'area
            filled = u.convex_hull
            hulls += 1
        out.append((st["position"], filled))
    return out, hulls


def _slice(shape, phi: float, zw: float):
    """Parte immersa della sezione inclinata di `phi` gradi e tratti della galleggiamento: (poligono, [(t0, t1)])."""
    from shapely import affinity
    from shapely.geometry import LineString, box

    s = affinity.rotate(shape, phi, origin=(0, 0)) if phi else shape
    minx, miny, maxx, maxy = s.bounds
    wet = s.intersection(box(minx - 1, miny - 1, maxx + 1, zw)) if zw > miny else None
    segs = []
    if miny < zw < maxy:
        cut = s.intersection(LineString([(minx - 1, zw), (maxx + 1, zw)]))
        for g in getattr(cut, "geoms", [cut]):
            if g.geom_type == "LineString" and g.length > 0:
                xs = [c[0] for c in g.coords]
                segs.append((min(xs), max(xs)))
    return wet, segs


def immersed(shapes, dx: float, phi: float, zw: float) -> dict:
    V = Mx = Mt = Mz = Awp = Fx = Ft = 0.0
    wl = []
    for x, shape in shapes:
        wet, segs = _slice(shape, phi, zw)
        if wet is not None and not wet.is_empty and wet.area > 0:
            a = wet.area * dx
            c = wet.centroid
            V += a
            Mx += a * x
            Mt += a * c.x
            Mz += a * c.y
        for t0, t1 in segs:
            b = (t1 - t0) * dx
            Awp += b
            Fx += b * x
            Ft += b * (t0 + t1) / 2
            wl.append((x, t0, t1))
    out = {"V": V, "Awp": Awp}
    if V > 0:
        out.update(LCB=Mx / V, TCB=Mt / V, VCB=Mz / V)
    if Awp > 0:
        lcf, tcf = Fx / Awp, Ft / Awp
        it = sum(((t1 - t0) ** 3 / 12 + (t1 - t0) * ((t0 + t1) / 2 - tcf) ** 2) * dx for _x, t0, t1 in wl)
        il = sum((t1 - t0) * (x - lcf) ** 2 * dx + (t1 - t0) * dx ** 3 / 12 for x, t0, t1 in wl)
        out.update(LCF=lcf, TCF=tcf, IT=it, IL=il)
    return out


def level_for_volume(shapes, dx: float, phi: float, target: float) -> float:
    """Quota della galleggiamento (nel riferimento inclinato) che dà il volume `target`, per bisezione."""
    from shapely import affinity

    lo = min(affinity.rotate(s, phi, origin=(0, 0)).bounds[1] for _x, s in shapes)
    hi = max(affinity.rotate(s, phi, origin=(0, 0)).bounds[3] for _x, s in shapes)
    if immersed(shapes, dx, phi, hi)["V"] < target * (1 - 1e-9):
        raise NarwhalError("Il dislocamento richiesto supera il volume dello scafo: affonderebbe")
    for _ in range(50):
        mid = (lo + hi) / 2
        if immersed(shapes, dx, phi, mid)["V"] < target:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-3:
            break
    return (lo + hi) / 2


def gz_curve(shapes, dx: float, volume: float, g_t: float, g_z: float, angles: list[float]) -> list[dict]:
    rows = []
    for phi in angles:
        zw = level_for_volume(shapes, dx, phi, volume)
        b = immersed(shapes, dx, phi, zw)
        r = math.radians(phi)
        gt = g_t * math.cos(r) - g_z * math.sin(r)            # G ruotato nel riferimento inclinato (asse trasversale)
        rows.append({"heel_deg": phi, "gz_mm": gt - b["TCB"]})
    return rows


def normalize_angles(angles: list[float] | None) -> list[float]:
    """Angoli di sbandamento ordinati, senza doppioni, con lo 0 incluso; tra 0 e 180 gradi."""
    vals = sorted({float(a) for a in (angles or DEFAULT_ANGLES)} | {0.0})
    if vals[0] < 0 or vals[-1] > 180:
        raise NarwhalError("Angoli di sbandamento tra 0 e 180 gradi")
    if len(vals) < 2:
        raise NarwhalError("Serve almeno un angolo di sbandamento oltre lo 0")
    return vals


def curve_summary(rows: list[dict]) -> dict:
    """GZ massimo, angolo di stabilità nulla e aree sotto la curva (m·rad) fino a 30°, 40° e tra 30° e 40°.

    Le righe si ordinano per angolo; un'area il cui intervallo non è coperto dai campioni vale None (non calcolabile), non 0."""
    rows = sorted(rows, key=lambda r: r["heel_deg"])
    best = max(rows, key=lambda r: r["gz_mm"])
    vanish = None
    for a, b in zip(rows, rows[1:]):
        if a["gz_mm"] > 0 >= b["gz_mm"]:        # anche dal primo intervallo (GZ iniziale positivo con baricentro decentrato)
            vanish = a["heel_deg"] + (b["heel_deg"] - a["heel_deg"]) * a["gz_mm"] / (a["gz_mm"] - b["gz_mm"])
            break

    def area(lo, hi):
        if rows[0]["heel_deg"] > lo or rows[-1]["heel_deg"] < hi:
            return None
        tot = 0.0
        for a, b in zip(rows, rows[1:]):
            x0, x1 = max(a["heel_deg"], lo), min(b["heel_deg"], hi)
            if x1 <= x0:
                continue
            f = lambda x: a["gz_mm"] + (b["gz_mm"] - a["gz_mm"]) * (x - a["heel_deg"]) / (b["heel_deg"] - a["heel_deg"])   # noqa: E731
            tot += (f(x0) + f(x1)) / 2 * math.radians(x1 - x0)
        return round(tot / 1000, 4)

    return {"gz_max_mm": round(best["gz_mm"], 1), "gz_max_heel_deg": best["heel_deg"],
            "vanishing_angle_deg": round(vanish, 1) if vanish is not None else None,
            "area_0_30_m_rad": area(0, 30), "area_0_40_m_rad": area(0, 40), "area_30_40_m_rad": area(30, 40)}


# --- servizio -----------------------------------------------------------------------------------------------------------------
class HydroMixin:
    def hydrostatics(self, ids=None, layer: str | None = None, name: str | None = None, immersione_mm: float | None = None,
                     dislocamento_kg: float | None = None, kg_mm: float | None = None, tcg_mm: float = 0.0,
                     densita_kg_m3: float = 1025.0, angoli: list[float] | None = None, stazioni: int = 41) -> dict:
        """Idrostatica allo stato diritto e curva GZ. Lo scafo sono gli oggetti indicati (fasciame e coperta o un solido chiuso)."""
        if not ids and not layer and not name:
            raise NarwhalError("Indica lo scafo: gli oggetti del fasciame (e della coperta) per layer, nome o id")
        angles = normalize_angles(angoli)
        if not 11 <= stazioni <= 201:
            raise NarwhalError("Stazioni tra 11 e 201")
        if densita_kg_m3 <= 0:
            raise NarwhalError("Densità dell'acqua positiva (1025 mare, 1000 acqua dolce)")
        ids = self.resolve_parts(ids, None, None, layer, name)
        objs = self.project.get_objects(ids)
        solids = [o for o in objs if o.kind.value != "curve2d"]
        if not solids:
            raise NarwhalError("Nessun oggetto 3D nello scafo indicato")
        axis = 0 if self.project.manifest.axes.longitudinal == "x" else 1
        lo = min(o.bbox[axis] for o in solids)
        hi = max(o.bbox[axis + 3] for o in solids)
        zmin = min(o.bbox[2] for o in solids)
        L = hi - lo
        dx = L / stazioni
        positions = [lo + dx * (i + 0.5) for i in range(stazioni)]
        raw = self.engine.stations(solids, self.project.derived, axis, positions)
        if axis == 1:        # con asse longitudinale Y la coordinata trasversale della sezione è -x: si riporta a +x
            for st in raw:
                for r in st["regions"]:
                    r["exterior"] = [(-u, v) for u, v in r["exterior"]]
                    r["holes"] = [[(-u, v) for u, v in h] for h in r["holes"]]
        shapes, hulls = station_shapes(raw)
        if len(shapes) < 3:
            raise NarwhalError("Le sezioni dello scafo non contengono aree: servono solidi (fasciame con spessore o scafo chiuso)")
        warnings = []
        if hulls:
            warnings.append(f"{hulls} sezioni su {len(shapes)} non chiuse dal fasciame: usato l'inviluppo convesso (sovrastima nelle zone concave)")
        rho = densita_kg_m3 * 1e-9          # kg/mm³
        g_from_model = None
        if kg_mm is None or (immersione_mm is None and dislocamento_kg is None):
            mp = self.analyze_mass_properties()
            if mp["total_mass_kg"] > 0:
                g_from_model = mp
                if not mp["complete"]:
                    warnings.append(f"massa e baricentro dal modello sono parziali: {len(mp['excluded'])} pezzi senza massa")
                warnings.append("baricentro dal modello: solo la struttura modellata, senza carichi, equipaggio, liquidi e motore se non modellati")
        if immersione_mm is None and dislocamento_kg is None:
            if not g_from_model:
                raise NarwhalError("Indica l'immersione (immersione_mm) o il dislocamento (dislocamento_kg): il modello non ha masse calcolabili")
            dislocamento_kg = g_from_model["total_mass_kg"]
            warnings.append(f"dislocamento = massa del modello ({dislocamento_kg:.0f} kg)")
        if immersione_mm is not None:
            if immersione_mm <= 0:
                raise NarwhalError("Immersione positiva (dalla chiglia, in mm)")
            zw = zmin + immersione_mm
            volume = immersed(shapes, dx, 0.0, zw)["V"]
        else:
            if dislocamento_kg <= 0:
                raise NarwhalError("Dislocamento positivo")
            volume = dislocamento_kg / rho
            zw = level_for_volume(shapes, dx, 0.0, volume)
        up = immersed(shapes, dx, 0.0, zw)
        if up["V"] <= 0 or "IT" not in up:
            raise NarwhalError("Con questa immersione lo scafo non è in acqua (o è tutto sommerso)")
        kb = up["VCB"] - zmin
        bmt, bml = up["IT"] / up["V"], up["IL"] / up["V"]
        tcg = tcg_mm
        if kg_mm is None and g_from_model:
            c = g_from_model["centroid_mm"]
            kg_mm = c[2] - zmin
            tcg = c[1 - axis] if tcg_mm == 0.0 else tcg_mm
        res = {"status": "BOZZA",
               "upright": {"draft_mm": round(zw - zmin, 1), "volume_m3": round(up["V"] * 1e-9, 4), "displacement_kg": round(up["V"] * rho, 1),
                           "lcb_mm": round(up["LCB"], 1), "tcb_mm": round(up["TCB"], 1), "kb_mm": round(kb, 1),
                           "waterplane_m2": round(up["Awp"] * 1e-6, 4), "lcf_mm": round(up["LCF"], 1),
                           "bmt_mm": round(bmt, 1), "bml_mm": round(bml, 1), "kmt_mm": round(kb + bmt, 1),
                           "tpc_kg_per_cm": round(up["Awp"] * 10 * rho, 1)},
               "stations": len(shapes), "water_density_kg_m3": densita_kg_m3, "warnings": warnings}
        if kg_mm is not None:
            gm = kb + bmt - kg_mm
            res["upright"].update(kg_mm=round(kg_mm, 1), gmt_mm=round(gm, 1))
            if gm <= 0:
                warnings.append("GM negativo o nullo: lo scafo così caricato non è stabile da diritto")
            rows = gz_curve(shapes, dx, up["V"], tcg, zmin + kg_mm, angles)
            res["gz"] = [{"heel_deg": r["heel_deg"], "gz_mm": round(r["gz_mm"], 1)} for r in rows]
            res["gz_summary"] = curve_summary(rows)
        else:
            warnings.append("senza KG (kg_mm) né masse nel modello la curva GZ non si calcola")
        res["assumptions"] = ["metodo delle sezioni (regola del punto medio) su stazioni equidistanti lungo l'asse longitudinale",
                              "assetto longitudinale fisso: nessun equilibrio di assetto durante lo sbandamento",
                              "sezioni piene: l'area racchiusa dal fasciame conta come volume (spessore incluso); aperture e allagamenti non considerati",
                              "nessuna correzione per superfici libere; densità dell'acqua costante",
                              "valori indicativi di progetto: nessuna verifica normativa (ISO 12217, regolamenti di classe)"]
        return res
