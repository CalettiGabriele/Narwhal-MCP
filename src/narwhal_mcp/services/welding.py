"""Fase 3: piano di saldatura dai contatti tra i pezzi dell'assieme.

Ogni regione di contatto tra facce piane diventa un giunto: a T (bordo di un pezzo sulla faccia dell'altro, due cordoni d'angolo),
testa a testa (bordo contro bordo, un cordone) o a sovrapposizione (facce larghe, cordoni da confermare). È una proposta da
verificare: tipo di giunto, preparazione, gola e procedimento li decide il responsabile della saldatura.
"""

from .core import NarwhalError

MAX_PARTS = 300


def classify(face_w_a: float, face_w_b: float, t_a: float | None, t_b: float | None) -> tuple[str, int]:
    """(tipo di giunto, numero di cordoni): conta se la faccia a contatto di ciascun pezzo è un suo bordo (larga quanto lo spessore)."""
    edge = lambda w, t: t is not None and abs(w - t) <= max(0.25 * t, 0.5)   # noqa: E731
    ea, eb = edge(face_w_a, t_a), edge(face_w_b, t_b)
    if ea and eb:
        return "testa a testa", 1
    if ea or eb:
        return "a T (angolo)", 2
    if t_a is not None and t_b is not None:
        return "a sovrapposizione", 2
    return "da definire", 0


class WeldingMixin:
    def weld_plan(self, ids=None, codice: str | None = None, query: str | None = None, layer: str | None = None,
                  name: str | None = None, profilo: str = "default", tolleranza_mm: float = 0.05) -> dict:
        """Giunti saldati proposti tra i pezzi selezionati: tipo, lunghezza, cordoni, gola (se il profilo la definisce)."""
        prof = self.shop_profile(profilo)
        ids = self.resolve_parts(ids, codice, query, layer, name)
        if len(ids) < 2:
            raise NarwhalError("Per un piano di saldatura servono almeno due pezzi (un assieme): seleziona per layer o per id")
        if len(ids) > MAX_PARTS:
            raise NarwhalError(f"Troppi pezzi ({len(ids)}): restringi l'assieme (massimo {MAX_PARTS})")
        objs, attrs = self._attrs()
        sel = [objs[i] for i in ids]
        thick = {d["id"]: (d["thickness"] if d.get("plate") else None) for d in self.engine.plate_info(sel, self.project.derived)}
        found = self.engine.contacts(sel, self.project.derived, tolleranza_mm)
        label = lambda i: attrs[i].get("codice_pezzo") or objs[i].name or i   # noqa: E731
        joints, warnings, touched = [], [], set()
        totals: dict[str, float] = {}
        for c in found:
            a, b = c["a"], c["b"]
            if not c["regions"] and c.get("line_length", 0.0) < 2 * min([t for t in (thick.get(a), thick.get(b)) if t] or [5.0]):
                warnings.append(f"{label(a)} – {label(b)}: si toccano solo in un punto o su uno spigolo corto, nessun giunto")
                continue
            touched.update((a, b))
            if not c["regions"]:
                joints.append({"id": f"W{len(joints) + 1}", "a": label(a), "b": label(b), "type": "contatto non piano",
                               "length_mm": round(c["line_length"], 1), "seams": None, "weld_length_mm": None, "throat_mm": None})
                warnings.append(f"{label(a)} – {label(b)}: contatto su superfici non piane (linea di {c['line_length']:.0f} mm): tipo e cordoni da decidere")
                continue
            for r in c["regions"]:
                kind, seams = classify(r["face_width_a"], r["face_width_b"], thick.get(a), thick.get(b))
                tmin = min([t for t in (thick.get(a), thick.get(b)) if t] or [0]) or None
                throat = None
                if kind == "testa a testa":
                    throat = "piena penetrazione"
                elif seams and prof.weld_throat_ratio and tmin:
                    throat = round(prof.weld_throat_ratio * tmin, 1)
                weld = r["length"] * seams if seams else None
                joints.append({"id": f"W{len(joints) + 1}", "a": label(a), "b": label(b), "type": kind,
                               "length_mm": round(r["length"], 1), "contact_width_mm": round(r["width"], 1), "seams": seams,
                               "weld_length_mm": round(weld, 1) if weld else None, "throat_mm": throat,
                               "position_mm": [round(x, 1) for x in r["centroid"]]})
                if weld:
                    totals[kind] = totals.get(kind, 0.0) + weld
        isolated = [label(i) for i in ids if i not in touched]
        if isolated:
            warnings.append(f"{len(isolated)} pezzi senza contatti con gli altri: verifica che il modello sia unito ({', '.join(isolated[:6])})")
        if any(j["type"] == "da definire" for j in joints):
            warnings.append("alcuni giunti non classificati (pezzi non piani o spessori ignoti): tipo e cordoni da decidere")
        if not prof.weld_throat_ratio:
            warnings.append(f"gola dei cordoni non indicata: il profilo «{prof.name}» non ha weld_throat_ratio")
        return {"status": "BOZZA", "profile": prof.name, "joints": joints, "joint_count": len(joints),
                "total_weld_length_mm": {k: round(v, 1) for k, v in totals.items()}, "isolated": isolated, "warnings": warnings,
                "assumptions": ["contatti tra facce piane affacciate entro la tolleranza; lunghezza = lato lungo della regione di contatto",
                                "a T: due cordoni d'angolo lungo tutta la lunghezza; testa a testa: un cordone a piena penetrazione; "
                                "sovrapposizione: due cordoni da confermare",
                                "nessuna preparazione dei lembi, sequenza o procedimento: li decide il responsabile della saldatura",
                                "proposta in stato BOZZA, non un WPS"]}
