"""Fase 2: analisi di massa e controlli di producibilità.

Sono controlli a regole con soglie dal profilo d'officina (`config/shop_profiles/*.yaml`), mai valori fissi nel codice:
una soglia vuota significa «regola non valutata», non «regola rispettata». Il risultato non è un'approvazione.
"""

import math
import re

from ..config import load_yaml
from ..domain.models import ShopProfile
from ..domain.references import ReferencesError
from ..drawing import holes as holelib
from . import tube as tubelib
from .core import NarwhalError

MAX_PARTS_CHECKED = 10    # ogni lamiera richiede una vista (HLR) nel motore
LIST_IDS = 8              # quanti id elencare in un controllo raggruppato

RULES = {
    "thickness_range": "spessore entro i limiti di lavorazione",
    "sheet_size": "ingombro entro il foglio/macchina",
    "hole_diameter": "diametro minimo dei fori",
    "edge_distance": "distanza minima foro-bordo",
    "ligament": "distanza minima tra fori circolari",
}


def limit_parts(ids: list[str], limit: int, what: str) -> list[str]:
    """Rifiuta le richieste oltre il limite invece di troncarle in silenzio: nessun pezzo resta fuori senza che si sappia."""
    if len(ids) > limit:
        raise NarwhalError(f"{what}: {len(ids)} pezzi richiesti, al massimo {limit} per chiamata. Dividi la richiesta (per layer o per codice).")
    return ids


def _ids(items: list[str]) -> str:
    return ", ".join(items[:LIST_IDS]) + (f" … (+{len(items) - LIST_IDS})" if len(items) > LIST_IDS else "")


class ProductionMixin:
    # --- profilo d'officina -------------------------------------------------------------------------------------------
    def shop_profile(self, name: str = "default") -> ShopProfile:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name or ""):
            raise NarwhalError("Nome del profilo d'officina non valido: solo lettere, cifre, «-» e «_»")
        data = load_yaml(f"shop_profiles/{name}.yaml", self.project.root)
        if not data:
            raise NarwhalError(f"Profilo d'officina «{name}» non trovato: crea config/shop_profiles/{name}.yaml")
        data.setdefault("name", name)
        return ShopProfile(**data)

    # --- analisi geometrica di una lamiera (condivisa con verify_part) -----------------------------------------------
    CACHE_MAX = 2000
    EDGE_TOL_MM2 = 0.5        # differenze di contorno o vuoti non passanti sotto questa area non si segnalano

    def _cache_key(self, kind: str, o, root=None) -> tuple:
        # progetto + id + file di geometria: lo stesso id in un altro progetto (stesso file con unità diverse) non si confonde
        return (kind, str(root if root is not None else self.project.root), o.id, o.geometry_file)

    def _cache_put(self, key, value) -> None:
        cache = self.__dict__.setdefault("_plate_cache", {})
        cache[key] = value
        while len(cache) > self.CACHE_MAX:
            cache.pop(next(iter(cache)))

    def _prefetch_plate_sections(self, objs) -> None:
        """Una sola chiamata al motore per molte lamiere (invece di una o due per pezzo)."""
        root, derived = self.project.root, self.project.derived      # lo stesso progetto per lettura, calcolo e cache
        cache = self.__dict__.setdefault("_plate_cache", {})
        todo = [o for o in objs if self._cache_key("sec", o, root) not in cache]
        if todo:
            res = self.engine.plate_sections(todo, derived)
            for o in todo:
                v = res[o.id]
                self._cache_put(self._cache_key("sec", o, root), (v["info"], v["depths"]))

    _prefetch_plate_views = _prefetch_plate_sections      # nome usato dai chiamanti precedenti

    def _plate_cut(self, o) -> tuple[dict, list | None, list[str]]:
        """(plate_info, anelli del contorno di taglio | None se non è una lamiera piana, avvisi).

        Bordo: il più esterno delle sezioni a 10/50/90% dello spessore (smussi e cianfrini si lavorano dopo il taglio).
        Fori: le aperture a metà spessore che si vedono da parte a parte nell'impronta del solido (nessuna superficie rivolta in
        su sopra di esse). Un'apertura che c'è a tutte le quote ma non si vede da parte a parte (foro inclinato, fori ciechi
        contrapposti con diaframma) blocca il pezzo: il taglio 2D non la riprodurrebbe."""
        from shapely.geometry import Polygon
        from shapely.ops import unary_union

        root, derived = self.project.root, self.project.derived
        key = self._cache_key("sec", o, root)
        hit = self.__dict__.get("_plate_cache", {}).get(key)
        if hit is None:
            v = self.engine.plate_sections([o], derived)[o.id]
            hit = (v["info"], v["depths"])
            self._cache_put(key, hit)
        info, depths = hit
        if not depths:
            return info, None, []
        name = o.name or o.id
        parts = lambda g: [x for x in getattr(g, "geoms", [g]) if not x.is_empty and x.geom_type == "Polygon"]   # noqa: E731
        solids = [unary_union([Polygon(r["exterior"], r["holes"]).buffer(0) for r in d["regions"]]) for d in depths]
        if any(sd.is_empty for sd in solids):
            raise NarwhalError(f"«{name}»: la sezione della lamiera è vuota a una delle quote controllate")
        if len(parts(solids[1])) > 1:
            raise NarwhalError(f"«{name}»: a metà spessore la lamiera è in più parti separate, non è un solo pezzo da tagliare")
        filled = [unary_union([Polygon(x.exterior) for x in parts(sd)]) for sd in solids]
        outline = unary_union(filled)
        if outline.geom_type != "Polygon":
            outline = max(parts(outline), key=lambda x: x.area)
        voids = [Polygon(outline.exterior).difference(sd) for sd in solids]
        warnings = []
        fp = info.get("footprint")
        if fp is None:       # senza impronta (motore fake, mesh): vuoti presenti a tutte e tre le quote
            holes = [h for h in parts(voids[0].intersection(voids[1]).intersection(voids[2])) if h.area > 1e-9]
        else:
            shadow = unary_union([Polygon(r["exterior"], r["holes"]).buffer(0) for r in fp])
            see = Polygon(outline.exterior).difference(shadow)
            holes, blind_area = [], 0.0
            for h in parts(voids[1]):
                ratio = h.intersection(see).area / h.area if h.area > 0 else 0.0
                if ratio >= 0.95:            # si vede da parte a parte: foro passante (contorno esatto dalla sezione)
                    holes.append(h)
                elif h.intersects(voids[0]) and h.intersects(voids[2]):
                    c = h.representative_point()
                    raise NarwhalError(f"«{name}»: l'apertura vicino a ({c.x:.0f}, {c.y:.0f}) attraversa lo spessore ma non in modo "
                                       "perpendicolare (foro inclinato, o fori ciechi contrapposti con un diaframma): il taglio 2D "
                                       "non la riproduce. Correggi il modello o prepara il grezzo e la lavorazione a parte.")
                else:
                    blind_area += h.area
            for v_ in (voids[0], voids[2]):          # vuoti solo vicino a una faccia (svasature, cave): non si tagliano
                blind_area += sum(x.area for x in parts(v_.difference(unary_union(holes) if holes else Polygon())))
            if blind_area > self.EDGE_TOL_MM2:
                warnings.append(f"lavorazioni non passanti (svasature, cave, fori ciechi: {blind_area:.0f} mm²): nel taglio solo i fori passanti")
        net = outline.area - sum(h.area for h in holes)
        if outline.area - filled[1].area > self.EDGE_TOL_MM2 or net - float(info.get("face_area") or net) > self.EDGE_TOL_MM2:
            # sezioni diverse, oppure faccia principale più piccola del profilo: smussi anche più sottili del 10% dello spessore
            warnings.append("bordi o fori smussati o cianfrinati: il taglio segue il contorno più esterno e i fori passanti, "
                            "smussi e cianfrini si lavorano dopo")
        if float(info.get("off_plane_mm2") or 0.0) > self.EDGE_TOL_MM2 and not warnings:
            warnings.append("superfici fuori dai due piani della lamiera (cave, scritte, fondi di fori ciechi, anche sul retro): "
                            "nel taglio solo contorno e fori passanti, il resto si lavora a parte")
        rings = [list(outline.exterior.coords)] + [list(h.exterior.coords) for h in holes]
        return info, rings, warnings

    def _plate_view(self, o) -> tuple[dict, list | None]:
        """(plate_info, anelli del contorno di taglio | None se il pezzo non è una lamiera piana)."""
        info, rings, _w = self._plate_cut(o)
        return info, rings

    def _plate_analysis(self, o) -> tuple[dict, dict | None]:
        """(plate_info, analisi dei fori sul contorno di taglio | None se il pezzo non è una lamiera piana)."""
        info, rings, _w = self._plate_cut(o)
        return info, (None if rings is None else holelib.analyze(rings))

    # --- massa e baricentro ------------------------------------------------------------------------------------------
    def analyze_mass_properties(self, ids=None, codice: str | None = None, query: str | None = None,
                                layer: str | None = None, name: str | None = None) -> dict:
        """Volume, area, massa e baricentro per pezzo e per l'insieme. Senza filtri analizza tutto il modello.

        La massa richiede un solido valido e un materiale con densità: gli altri pezzi sono elencati in `excluded` con il motivo
        e non entrano nei totali (non si stimano valori).
        """
        ids = self.resolve_parts(ids, codice, query, layer, name)
        objs, attrs = self._attrs()
        sel = [objs[i] for i in ids]
        details = {d["id"]: d for d in self.engine.describe(sel, self.project.derived)}
        mats = load_yaml("materials.yaml", self.project.root).get("materials", {})
        rows, excluded = [], []
        total, moment = 0.0, [0.0, 0.0, 0.0]
        fidelities: dict[str, int] = {}
        for o in sel:
            d, a = details[o.id], attrs[o.id]
            fid = o.fidelity.value
            fidelities[fid] = fidelities.get(fid, 0) + 1
            mat = a.get("materiale", "")
            dens = (mats.get(mat) or {}).get("density_kg_m3")
            row = {"id": o.id, "name": o.name, "codice": a.get("codice_pezzo", ""), "materiale": mat, "fidelity": fid,
                   "volume_mm3": round(d["volume_mm3"], 2) if "volume_mm3" in d else None,
                   "area_mm2": round(d["area_mm2"], 2) if "area_mm2" in d else None,
                   "centroid_mm": [round(c, 2) + 0.0 for c in d["centroid"]] if d.get("centroid") else None,
                   "density_kg_m3": dens, "mass_kg": None}
            why = None
            if "volume_mm3" not in d:
                why = "curva 2D: nessun volume"
            elif d.get("is_solid") is False or d.get("is_valid") is False:
                why = "il solido non è valido o non è chiuso: volume e massa non affidabili"
            elif not d["volume_mm3"] > 0:
                why = "nessun volume (guscio o superficie)"
            elif not mat:
                why = "materiale non indicato"
            elif dens is None:
                why = f"materiale «{mat}» senza densità in materials.yaml"
            if why:
                excluded.append({"id": o.id, "name": o.name, "reason": why})
            else:
                mass = d["volume_mm3"] * 1e-9 * float(dens)
                row["mass_kg"] = round(mass, 4)
                total += mass
                moment = [m + mass * c for m, c in zip(moment, d["centroid"])]
            rows.append(row)
        warnings = []
        if fidelities.get("mesh"):
            warnings.append(f"{fidelities['mesh']} oggetti da mesh: volume e baricentro sono approssimati dalla mesh chiusa")
        if excluded:
            warnings.append(f"{len(excluded)} oggetti esclusi dai totali (vedi `excluded`): massa e baricentro d'insieme sono parziali")
        out = {"count": len(rows), "included": len(rows) - len(excluded), "complete": not excluded, "total_mass_kg": round(total, 3),
               "centroid_mm": None, "centroid_ordinata": None, "parts": rows, "excluded": excluded, "warnings": warnings,
               "assumptions": ["densità uniforme per oggetto, da materials.yaml (valori tipici da validare con le schede del fornitore)",
                               "baricentro d'insieme = media pesata sulla massa dei baricentri dei singoli solidi",
                               "unità: mm, mm², mm³, kg"]}
        if total > 0:
            c = [m / total for m in moment]
            out["centroid_mm"] = [round(x, 2) + 0.0 for x in c]
            try:
                refs = self.references()
                out["centroid_ordinata"] = round(refs.coord_to_ordinata(c[0 if refs.axis == "x" else 1]), 2)
            except ReferencesError:
                pass
        return out

    # --- producibilità -----------------------------------------------------------------------------------------------
    def check_manufacturability(self, ids=None, codice: str | None = None, query: str | None = None,
                                profilo: str = "default") -> dict:
        """Controlli di producibilità di lamiere e pezzi con le soglie del profilo d'officina.

        `ready` è vero se nessuna regola valutata è violata, falso se ne è violata almeno una, nullo se il profilo non definisce
        alcuna soglia. Non è un'approvazione: stato BOZZA.
        """
        prof = self.shop_profile(profilo)
        ids = self.resolve_parts(ids, codice, query)
        truncated = len(ids) > MAX_PARTS_CHECKED
        not_examined = ids[MAX_PARTS_CHECKED:]
        ids = ids[:MAX_PARTS_CHECKED]
        objs, attrs = self._attrs()
        self._prefetch_plate_views([objs[i] for i in ids])
        active = {
            "thickness_range": prof.min_thickness_mm is not None or prof.max_thickness_mm is not None,
            "sheet_size": bool(prof.max_sheet_mm and len(prof.max_sheet_mm) == 2),
            "hole_diameter": prof.min_hole_diameter_ratio is not None,
            "edge_distance": prof.min_edge_distance_ratio is not None,
            "ligament": prof.min_ligament_ratio is not None,
        }
        parts = []
        for oid in ids:
            o, a = objs[oid], attrs[oid]
            checks: list[dict] = []

            def add(level, rule, text):
                checks.append({"level": level, "rule": rule, "text": text})

            if o.fidelity.value != "exact":
                add("warn", "fidelity", f"geometria {o.fidelity.value}: misure non esatte, meglio un modello STEP/3DM con B-rep")
            d = self.engine.describe([o], self.project.derived)[0]
            if d.get("is_valid") is False or d.get("is_solid") is False:
                add("error", "solid", "il solido non è valido o non è chiuso: spessore e fori non sono affidabili")
            info, res = self._plate_analysis(o)
            if res is None:
                add("info", "plate", "non è una lamiera piana: le regole su spessore e fori non si applicano")
            else:
                t = float(info["thickness"])
                add("info", "plate", f"lamiera: spessore {t:.1f} mm, ingombro {res['size'][0]:g}×{res['size'][1]:g} mm" if res["size"]
                    else f"lamiera: spessore {t:.1f} mm")
                if active["thickness_range"]:
                    lo, hi = prof.min_thickness_mm, prof.max_thickness_mm
                    if lo is not None and t < lo:
                        add("error", "thickness_range", f"spessore {t:.1f} mm sotto il minimo del profilo ({lo:g} mm)")
                    elif hi is not None and t > hi:
                        add("error", "thickness_range", f"spessore {t:.1f} mm sopra il massimo del profilo ({hi:g} mm)")
                    else:
                        add("ok", "thickness_range", f"spessore {t:.1f} mm entro i limiti del profilo")
                if active["sheet_size"] and not res["size"]:
                    add("warn", "sheet_size", "ingombro della lamiera non determinabile dalla vista: regola sul foglio non valutata per questo pezzo")
                elif active["sheet_size"]:
                    sheet, size = sorted(prof.max_sheet_mm, reverse=True), sorted(res["size"], reverse=True)
                    if size[0] > sheet[0] or size[1] > sheet[1]:
                        add("error", "sheet_size", f"ingombro {size[0]:g}×{size[1]:g} mm oltre il foglio massimo {sheet[0]:g}×{sheet[1]:g} mm")
                    else:
                        add("ok", "sheet_size", f"ingombro {size[0]:g}×{size[1]:g} mm entro il foglio {sheet[0]:g}×{sheet[1]:g} mm")
                holes = res["holes"]
                circles = [h for h in holes if h["kind"] == "circle"]
                if active["hole_diameter"] and circles:
                    lim = prof.min_hole_diameter_ratio * t
                    bad = [h["id"] for h in circles if h["d"] < lim]
                    add("error" if bad else "ok", "hole_diameter",
                        f"fori sotto il Ø minimo {lim:.1f} mm ({prof.min_hole_diameter_ratio:g}× spessore): {_ids(bad)}" if bad
                        else f"{len(circles)} fori circolari tutti ≥ Ø{lim:.1f} mm")
                if active["edge_distance"]:
                    lim = prof.min_edge_distance_ratio * t
                    cand = [h for h in holes if h["kind"] != "notch"]    # le tacche sul bordo non hanno una distanza dal bordo
                    bad = [h["id"] for h in cand if h["min_edge"] < lim]
                    if cand:
                        add("error" if bad else "ok", "edge_distance",
                            f"fori a meno di {lim:.1f} mm dal bordo ({prof.min_edge_distance_ratio:g}× spessore): {_ids(bad)}" if bad
                            else f"{len(cand)} aperture tutte a ≥ {lim:.1f} mm dal bordo")
                if active["ligament"] and len(circles) > 1:
                    lim = prof.min_ligament_ratio * t
                    bad = []
                    for i, h1 in enumerate(circles):
                        for h2 in circles[i + 1:]:
                            gap = math.dist((h1["x"], h1["y"]), (h2["x"], h2["y"])) - (h1["d"] + h2["d"]) / 2
                            if gap < lim:
                                bad.append(f"{h1['id']}-{h2['id']}")
                    add("error" if bad else "ok", "ligament",
                        f"coppie di fori a meno di {lim:.1f} mm tra i bordi ({prof.min_ligament_ratio:g}× spessore): {_ids(bad)}" if bad
                        else f"fori circolari tutti a ≥ {lim:.1f} mm tra i bordi")
                free = [h["id"] for h in holes if h["kind"] == "free"]
                if free:
                    add("warn", "free_form", f"aperture di forma libera ({_ids(free)}): valutata solo la distanza dal bordo, non il diametro")
            evaluated = any(c["rule"] in RULES and c["level"] in ("ok", "error") for c in checks)   # almeno una regola davvero valutata
            ready = False if any(c["level"] == "error" for c in checks) else (True if evaluated else None)
            parts.append({"id": oid, "name": o.name, "codice": a.get("codice_pezzo", ""), "fidelity": o.fidelity.value,
                          "ready": ready, "checks": checks})
        flags = [p["ready"] for p in parts]
        ready = False if False in flags else (None if None in flags else True)
        return {"status": "BOZZA", "profile": prof.name, "ready": ready, "parts": parts, "truncated": truncated,
                "not_examined": not_examined,
                "rules_evaluated": [{"rule": r, "label": RULES[r]} for r, on in active.items() if on],
                "rules_not_evaluated": [{"rule": r, "label": RULES[r], "reason": f"soglia non impostata nel profilo «{prof.name}»"}
                                        for r, on in active.items() if not on],
                "assumptions": ["controllo a regole con le soglie del profilo d'officina: non è un'approvazione e non sostituisce la verifica di una persona",
                                "spessore = volume / area della faccia piana principale; fori dalla vista in pianta della lamiera",
                                "distanze tra fori valutate solo tra fori circolari; le tacche sul bordo non hanno distanza dal bordo",
                                "le soglie sono multipli dello spessore, definiti dal profilo"]}


GRAIN_VALUES = ("lungo", "corto")


def _rotate90(polylines):
    """Ruota di 90° (antiorario) le polilinee 2D: (u, v) -> (-v, u)."""
    return [[(-v, u) for u, v in pl] for pl in polylines]


class FlatPatternMixin:
    """Sviluppo delle lamiere piane e DXF di taglio (Fase 2). Le lamiere piegate richiedono sovrametalli di piega reali: non ancora."""

    def _flat_pattern(self, o, a: dict, prof: ShopProfile, direzione: str | None, compensa_kerf: bool | None) -> dict:
        from shapely.geometry import Polygon

        info, polylines, cut_warnings = self._plate_cut(o)
        if polylines is None:
            why = f" ({info['not_flat_reason']})" if info.get("not_flat_reason") else ""
            raise NarwhalError(f"«{o.name or o.id}» non è una lamiera piana{why}: lo sviluppo è disponibile solo per le lamiere piane "
                               "(le lamiere piegate richiedono i sovrametalli di piega del profilo d'officina)")
        warnings: list[str] = list(cut_warnings)
        grain = (direzione or a.get("direzione_laminazione") or "").strip().lower() or None
        rotated = False
        if grain and grain not in GRAIN_VALUES:
            warnings.append(f"direzione di laminazione «{grain}» non riconosciuta (ammessi: {', '.join(GRAIN_VALUES)}): nessuna rotazione")
            grain = None
        elif grain is None:
            warnings.append("direzione di laminazione/pellicola non indicata (direzione_laminazione = lungo | corto): "
                            "il disegno resta orientato come nella tavola")
        outer, inner = holelib.contours(polylines, 1e-9)      # anelli esatti dalle sezioni: nessuna soglia di rumore
        if outer is None:
            raise NarwhalError(f"Contorno di «{o.name or o.id}» non ricavabile dalla vista: controlla il modello (verify_part)")
        if grain:
            x0, y0, x1, y1 = outer.bounds
            if (grain == "lungo") != ((x1 - x0) >= (y1 - y0)):
                polylines, rotated = _rotate90(polylines), True
                outer, inner = holelib.contours(polylines, 1e-9)
        ux, uy = outer.bounds[0], outer.bounds[1]
        from shapely.affinity import translate

        from ..drawing import dimplan

        look, up = self._view_vectors(info["normal"])
        frame = {"xdir": dimplan.view_axes(look, up)[0], "up": list(up), "rotated": rotated, "offset": (ux, uy), "normal": list(info["normal"])}

        outer = translate(outer, -ux, -uy).simplify(0.005, preserve_topology=True)
        inner = [translate(p, -ux, -uy).simplify(0.005, preserve_topology=True) for p in inner]
        tiny = sum(1 for p in inner if p.area < holelib.TABLE_MIN_AREA)
        if tiny:
            warnings.append(f"{tiny} aperture sotto 1 mm² (tenute nel taglio, assenti dalla tabella fori): probabilmente non tagliabili, verificare il modello")
        res = holelib.analyze(polylines)    # tabella fori nello stesso sistema di coordinate (angolo in basso a sinistra = origine)
        kerf = prof.kerf_mm
        apply_kerf = bool(kerf) if compensa_kerf is None else bool(compensa_kerf)
        if apply_kerf and not kerf:
            warnings.append(f"compensazione del kerf richiesta ma il profilo «{prof.name}» non definisce kerf_mm: non applicata")
            apply_kerf = False
        dropped = 0
        if apply_kerf:
            half = kerf / 2.0
            outer = outer.buffer(half, join_style=2, mitre_limit=5.0)
            kept = []
            for p in inner:
                q = p.buffer(-half, join_style=2, mitre_limit=5.0)
                if q.is_empty or not isinstance(q, Polygon):
                    dropped += 1
                else:
                    kept.append(q)
            inner = kept
            if dropped:
                warnings.append(f"{dropped} aperture più strette del kerf sparite dopo la compensazione: controlla i fori piccoli")
        if o.fidelity.value != "exact":
            warnings.append(f"geometria {o.fidelity.value}: il contorno è poligonale (da mesh), meglio un modello con B-rep")
        for w in res["warnings"]:
            warnings.append(w)
        thickness = float(info["thickness"])
        declared = a.get("spessore_mm")
        try:
            if declared and abs(float(declared) - thickness) > max(0.3, 0.05 * float(declared)):
                warnings.append(f"spessore dichiarato {declared} mm ma nel modello è {thickness:.1f} mm: quale vale?")
        except ValueError:
            warnings.append(f"spessore «{declared}» non numerico")
        cut_len = outer.exterior.length + sum(p.exterior.length for p in inner)
        area = outer.area - sum(p.area for p in inner)
        return {"frame": frame, "outer": outer, "inner": inner, "thickness": thickness, "size": res["size"], "holes": res["holes"],
                "rotated": rotated, "grain": grain, "kerf_applied": kerf if apply_kerf else None, "kerf_profile": kerf,
                "cut_length_mm": round(cut_len, 1), "area_mm2": round(area, 1), "warnings": warnings}

    def _pattern_summary(self, o, a: dict, fp: dict, mats: dict) -> dict:
        dens = (mats.get(a.get("materiale", "")) or {}).get("density_kg_m3")
        mass = round(fp["area_mm2"] * fp["thickness"] * 1e-9 * float(dens), 4) if dens else None
        return {"id": o.id, "name": o.name, "codice": a.get("codice_pezzo", ""), "materiale": a.get("materiale", ""),
                "thickness_mm": round(fp["thickness"], 2), "size_mm": list(fp["size"]) if fp["size"] else None,
                "area_mm2": fp["area_mm2"], "mass_kg": mass, "cut_length_mm": fp["cut_length_mm"],
                "holes": holelib.summary(fp["holes"]), "hole_table": fp["holes"],
                "grain": fp["grain"], "rotated_90": fp["rotated"],
                "kerf_mm": fp["kerf_applied"], "kerf_in_profile": fp["kerf_profile"],
                "warnings": fp["warnings"]}

    def develop_flat_pattern(self, ids=None, codice: str | None = None, query: str | None = None, profilo: str = "default",
                             direzione: str | None = None, compensa_kerf: bool | None = None) -> dict:
        """Sviluppo piano delle lamiere piane: contorno e aperture, ingombro, massa netta, lunghezza di taglio, tabella fori."""
        prof = self.shop_profile(profilo)
        ids = limit_parts(self.resolve_parts(ids, codice, query), MAX_PARTS_CHECKED, "Sviluppo")
        objs, attrs = self._attrs()
        self._prefetch_plate_views([objs[i] for i in ids])
        mats = load_yaml("materials.yaml", self.project.root).get("materials", {})
        parts, skipped = [], []
        for oid in ids:
            try:
                fp = self._flat_pattern(objs[oid], attrs[oid], prof, direzione, compensa_kerf)
            except NarwhalError as exc:
                skipped.append({"id": oid, "name": objs[oid].name, "reason": str(exc)})
                continue
            parts.append(self._pattern_summary(objs[oid], attrs[oid], fp, mats))
        if not parts:
            raise NarwhalError("Nessuno sviluppo possibile: " + "; ".join(s["reason"] for s in skipped))
        return {"status": "BOZZA", "profile": prof.name, "parts": parts, "skipped": skipped,
                "assumptions": ["solo lamiere piane (nessuna piega); vista dal lato della normale uscente della faccia principale",
                                "origine nell'angolo in basso a sinistra dell'ingombro; unità mm",
                                "direzione_laminazione: «lungo» = direzione di laminazione/pellicola lungo X, «corto» = lungo Y",
                                "massa netta = area sviluppata × spessore × densità da materials.yaml"]}

    @staticmethod
    def flat_point(frame: dict, p) -> tuple[float, float]:
        """Punto 3D del pezzo -> coordinate dello sviluppo (stesse di contorno e fori del DXF di taglio)."""
        u = sum(p[i] * frame["xdir"][i] for i in range(3))
        v = sum(p[i] * frame["up"][i] for i in range(3))
        if frame["rotated"]:
            u, v = -v, u
        return (u - frame["offset"][0], v - frame["offset"][1])

    def _markings(self, o, fp: dict) -> tuple[list, list, list[str], list[bool]]:
        """Marcature sullo sviluppo: posizione dei pezzi che si saldano sulla faccia della lamiera e codice del pezzo."""
        objs, attrs = self._attrs()
        b, tol = o.bbox, 0.05
        near = [x for x in objs.values() if x.id != o.id and x.kind.value == "brep"
                and not any(x.bbox[k] > b[k + 3] + tol or b[k] > x.bbox[k + 3] + tol for k in range(3))]
        lines, texts, warnings, back_flags = [], [], [], []
        n = fp["frame"]["normal"]
        back = 0
        if near:
            for c in self.engine.contacts([o, *near], self.project.derived, tol):
                if o.id not in (c["a"], c["b"]):
                    continue
                other = c["b"] if c["a"] == o.id else c["a"]
                for r in c["regions"]:
                    face_n = r["normal_a"] if c["a"] == o.id else [-x for x in r["normal_a"]]
                    side = sum(face_n[i] * n[i] for i in range(3))
                    if abs(side) < 0.99:
                        continue                       # contatto sul bordo (testa a testa): niente da marcare sulla faccia
                    if side < 0:
                        back += 1
                    pts = [self.flat_point(fp["frame"], p) for p in r["outline"]]
                    lines.append([(round(x, 3), round(y, 3)) for x, y in pts])
                    back_flags.append(side < 0)
                    cx, cy = self.flat_point(fp["frame"], r["centroid"])
                    label = attrs[other].get("codice_pezzo") or objs[other].name
                    texts.append((round(cx, 3), round(cy, 3), max(3.0, min(8.0, r["width"] * 0.8)), label + (" (retro)" if side < 0 else "")))
        if back:
            warnings.append(f"{back} marcature riguardano la faccia opposta a quella del disegno (indicate «retro»)")
        from shapely.geometry import Polygon

        rp = Polygon(fp["outer"].exterior, [h.exterior for h in fp["inner"]]).representative_point()     # mai dentro un foro
        code = attrs[o.id].get("codice_pezzo") or o.name
        texts.append((round(rp.x, 3), round(rp.y, 3), 10.0, code))
        return lines, texts, warnings, back_flags

    def export_cut_file(self, ids=None, codice: str | None = None, query: str | None = None, profilo: str = "default",
                        direzione: str | None = None, compensa_kerf: bool | None = None, folder: str | None = None,
                        overwrite: bool = False, deliver: bool = True, marcatura: bool = False) -> dict:
        """DXF di taglio (laser/waterjet) per ogni lamiera piana, nei layer del profilo d'officina, dentro exports/taglio/."""
        from ..config.sheets import safe_filename
        from ..io.writers.dxf import write_cut_dxf
        from .project import inside

        prof = self.shop_profile(profilo)
        ids = limit_parts(self.resolve_parts(ids, codice, query), MAX_PARTS_CHECKED, "File di taglio")
        objs, attrs = self._attrs()
        self._prefetch_plate_views([objs[i] for i in ids])
        mats = load_yaml("materials.yaml", self.project.root).get("materials", {})
        d = self._export_dir(folder, "taglio")
        files, parts, skipped = [], [], []
        for oid in ids:
            o, a = objs[oid], attrs[oid]
            try:
                fp = self._flat_pattern(o, a, prof, direzione, compensa_kerf)
            except NarwhalError as exc:
                skipped.append({"id": oid, "name": o.name, "reason": str(exc)})
                continue
            code = a.get("codice_pezzo") or o.name or oid
            path = inside(self.project.root, self._unique(d, f"{safe_filename(code)}-taglio", "dxf", overwrite))
            note = f"{code} - BOZZA - {a.get('materiale', '?')} {fp['thickness']:.1f} mm - " + \
                   (f"direzione laminazione: {fp['grain']}" if fp["grain"] else "direzione laminazione non indicata") + \
                   (f" - kerf {fp['kerf_applied']:g} mm applicato" if fp["kerf_applied"] else " - senza compensazione kerf")
            engrave, engrave_text = None, None
            if marcatura:
                engrave, engrave_text, mw, _back = self._markings(o, fp)
                fp["warnings"] += mw
            try:
                layers = write_cut_dxf(path, [(round(x, 4), round(y, 4)) for x, y in list(fp["outer"].exterior.coords)[:-1]],
                                       [[(round(x, 4), round(y, 4)) for x, y in list(p.exterior.coords)[:-1]] for p in fp["inner"]],
                                       prof.dxf_layers, note, engrave, engrave_text)
            except ValueError as exc:
                raise NarwhalError(str(exc)) from exc
            files.append(str(path.relative_to(self.project.root)))
            summary = self._pattern_summary(o, a, fp, mats)
            summary.update(file=files[-1], layers=layers)
            if marcatura:
                summary["markings"] = len(engrave or [])
            parts.append(summary)
        if not parts:
            raise NarwhalError("Nessun file di taglio scritto: " + "; ".join(s["reason"] for s in skipped))
        out = {"status": "BOZZA", "profile": prof.name, "files": files, "parts": parts, "skipped": skipped,
               "note": "File in stato BOZZA: va verificato e approvato da una persona prima del taglio. Il layer NOTE è solo un'etichetta, non va lavorato."}
        if deliver:
            out["delivered"] = self.deliver(files)
        return out


TUBE_RULES = {
    "tube_bend_radius": "raggio d'asse minimo delle curve",
    "tube_straight": "tratto dritto minimo tra due curve",
    "tube_end_straight": "tratto dritto minimo alle estremità",
}


class TubeMixin:
    def compute_tube_bend_table(self, ids=None, codice: str | None = None, query: str | None = None, profilo: str = "default") -> dict:
        """Tabella di piega di un tubo (avanzamento, rotazione, angolo per curva), lunghezza sviluppata e controlli sul profilo."""
        prof = self.shop_profile(profilo)
        ids = limit_parts(self.resolve_parts(ids, codice, query), MAX_PARTS_CHECKED, "Tabella di piega")
        objs, attrs = self._attrs()
        sel = [objs[i] for i in ids]
        prims = {p["id"]: p for p in self.engine.tube_primitives(sel, self.project.derived)}
        details = {d["id"]: d for d in self.engine.describe(sel, self.project.derived)}
        mats = load_yaml("materials.yaml", self.project.root).get("materials", {})
        active = {"tube_bend_radius": prof.min_tube_bend_radius_ratio is not None,
                  "tube_straight": prof.min_tube_straight_ratio is not None,
                  "tube_end_straight": prof.min_tube_end_straight_ratio is not None}
        parts, skipped = [], []
        for o in sel:
            a, pr = attrs[o.id], prims[o.id]
            if not pr["brep"]:
                skipped.append({"id": o.id, "name": o.name, "reason": f"geometria {o.fidelity.value}: serve un B-rep con cilindri e tori (esporta il tubo in STEP)"})
                continue
            try:
                path = tubelib.build_path(pr["cylinders"], pr["tori"], pr["planes"], pr["unrecognized"])
            except tubelib.TubeError as exc:
                skipped.append({"id": o.id, "name": o.name, "reason": str(exc)})
                continue
            warnings = list(path["warnings"])
            od, wall = path["outer_diameter_mm"], path["wall_mm"]
            for key, real, label in (("diametro_mm", od, "diametro esterno"), ("spessore_mm", wall, "spessore di parete")):
                declared = a.get(key)
                if not declared:
                    continue
                try:
                    if real is None or abs(float(declared) - real) > max(0.1, 0.02 * real):
                        warnings.append(f"{label} dichiarato {declared} mm ma nel modello è {real if real is not None else 'non rilevabile (tubo pieno?)'}: quale vale?")
                except ValueError:
                    warnings.append(f"{key} «{declared}» non numerico")
            if not path["hollow"]:
                warnings.append("nessuna superficie interna: tubo pieno (barra) o modello senza foro")
            dens = (mats.get(a.get("materiale", "")) or {}).get("density_kg_m3")
            vol = details[o.id].get("volume_mm3")
            mass = round(vol * 1e-9 * float(dens), 4) if dens and vol else None
            checks: list[dict] = []
            diam = od
            if active["tube_bend_radius"] and path["bends"]:
                lim = prof.min_tube_bend_radius_ratio * diam
                bad = [str(b["n"]) for b in path["bends"] if b["radius_mm"] < lim - 1e-6]
                checks.append({"level": "error" if bad else "ok", "rule": "tube_bend_radius",
                               "text": f"curve sotto il raggio minimo {lim:.1f} mm ({prof.min_tube_bend_radius_ratio:g}× diametro): {_ids(bad)}" if bad
                               else f"{len(path['bends'])} curve tutte con raggio ≥ {lim:.1f} mm"})
            if active["tube_straight"] and len(path["straights_mm"]) > 2:
                lim = prof.min_tube_straight_ratio * diam
                inner = path["straights_mm"][1:-1]
                bad = [str(k + 2) for k, x in enumerate(inner) if x < lim - 1e-6]
                checks.append({"level": "error" if bad else "ok", "rule": "tube_straight",
                               "text": f"tratti dritti tra curve sotto {lim:.1f} mm ({prof.min_tube_straight_ratio:g}× diametro), tratti n. {_ids(bad)}" if bad
                               else f"{len(inner)} tratti dritti tra curve tutti ≥ {lim:.1f} mm"})
            if active["tube_end_straight"] and path["bends"]:
                lim = prof.min_tube_end_straight_ratio * diam
                ends = path["straights_mm"][0], path["straights_mm"][-1]
                bad = [n for n, x in zip(("iniziale", "finale"), ends) if x < lim - 1e-6]
                checks.append({"level": "error" if bad else "ok", "rule": "tube_end_straight",
                               "text": f"tratto dritto {' e '.join(bad)} sotto {lim:.1f} mm ({prof.min_tube_end_straight_ratio:g}× diametro)" if bad
                               else f"tratti dritti di estremità ≥ {lim:.1f} mm"})
            evaluated = any(c["level"] in ("ok", "error") for c in checks)
            ready = False if any(c["level"] == "error" for c in checks) else (True if evaluated else None)
            parts.append({"id": o.id, "name": o.name, "codice": a.get("codice_pezzo", ""), "materiale": a.get("materiale", ""),
                          "outer_diameter_mm": od, "wall_mm": wall, "hollow": path["hollow"], "bend_count": len(path["bends"]),
                          "developed_length_mm": path["developed_length_mm"], "straight_total_mm": path["straight_total_mm"],
                          "arc_total_mm": path["arc_total_mm"], "mass_kg": mass,
                          "mass_per_m_kg": round(mass / (path["developed_length_mm"] / 1000), 4) if mass else None,
                          "rows": path["rows"], "bends": path["bends"], "points_mm": path["points_mm"],
                          "checks": checks, "ready": ready, "warnings": warnings})
        if not parts:
            raise NarwhalError("Nessuna tabella di piega possibile: " + "; ".join(s["reason"] for s in skipped))
        flags = [p["ready"] for p in parts]
        return {"status": "BOZZA", "profile": prof.name, "ready": False if False in flags else (None if None in flags else True),
                "parts": parts, "skipped": skipped,
                "rules_evaluated": [{"rule": r, "label": TUBE_RULES[r]} for r, on in active.items() if on],
                "rules_not_evaluated": [{"rule": r, "label": TUBE_RULES[r], "reason": f"soglia non impostata nel profilo «{prof.name}»"}
                                        for r, on in active.items() if not on],
                "conventions": ["avanzamento = tratto dritto tra i punti di tangenza, misurato lungo l'asse del tubo",
                                "rotazione = angolo attorno alla direzione di avanzamento dal piano della curva precedente a quello della corrente, "
                                "regola della mano destra; la prima curva ha rotazione 0",
                                "raggio e lunghezza dell'arco sull'asse del tubo; lunghezza sviluppata = tratti dritti + archi",
                                "vertici (points_mm) = intersezione delle tangenti, per la polilinea di controllo"],
                "assumptions": ["geometria nominale del modello: nessuna correzione di ritorno elastico, allungamento o appiattimento",
                                "i parametri della macchina (utensile, ritorno elastico) non sono nel profilo e vanno applicati dall'officina",
                                "controllo a regole in stato BOZZA: non è un'approvazione"]}
