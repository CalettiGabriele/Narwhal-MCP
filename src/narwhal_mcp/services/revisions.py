"""Fase 2: confronto tra due revisioni del progetto (versioni del modello e dati di produzione). Sola lettura.

Lo stato a una revisione si ricostruisce dal registro: per ogni file originale la versione importata più recente fino a quella
revisione (i sorgenti sono immutabili, quindi si rileggono) e le schede parti riportate indietro con le modifiche registrate.
Niente viene scritto nel progetto: le riletture vanno in una cartella temporanea.
"""

import math
import tempfile
from collections import Counter
from pathlib import Path

from ..config import load_yaml
from ..domain.models import ModelObject
from .core import NarwhalError

LIST_CAP = 100               # elementi per elenco nel risultato
VOLUME_REL_TOL = 1e-4        # variazione relativa di volume/area sotto cui non è una modifica
ATTR_IGNORED: set[str] = set()


def same_faces(a: list, b: list, tol_mm: float) -> bool:
    """Le due liste di facce si corrispondono una a una entro la tolleranza.

    Ogni faccia: [area, cx, cy, cz, (dx, dy, dz, Ixx, Iyy, Izz, Ixy, Ixz, Iyz)]: area relativa, baricentro e ingombro in mm,
    momenti d'inerzia relativi. L'esito non dipende dall'ordine: si cerca un abbinamento completo (cammini aumentanti)."""
    import bisect

    if len(a) != len(b):
        return False

    def ok(fa, fb):
        if abs(fb[0] - fa[0]) > VOLUME_REL_TOL * max(fa[0], fb[0]) + 1e-6 or math.dist(fa[1:4], fb[1:4]) > tol_mm:
            return False
        if any(abs(x - y) > tol_mm for x, y in zip(fa[4:7], fb[4:7])):
            return False
        ia, ib = fa[7:], fb[7:]
        scale = max([abs(x) for x in ia + ib] + [1e-9])
        return all(abs(x - y) <= 1e-3 * scale for x, y in zip(ia, ib))

    order = sorted(range(len(b)), key=lambda k: b[k][0])          # candidati cercati solo nella finestra di area compatibile
    areas = [b[k][0] for k in order]
    cands = []
    for fa in a:
        lo = bisect.bisect_left(areas, fa[0] * (1 - VOLUME_REL_TOL) - 1e-6)
        hi = bisect.bisect_right(areas, fa[0] * (1 + VOLUME_REL_TOL) + 1e-6)
        cands.append([order[k] for k in range(lo, hi) if ok(fa, b[order[k]])])
    match_b: dict[int, int] = {}

    def augment(i: int, seen: set) -> bool:
        for k in cands[i]:
            if k in seen:
                continue
            seen.add(k)
            if k not in match_b or augment(match_b[k], seen):
                match_b[k] = i
                return True
        return False

    import sys

    sys.setrecursionlimit(max(sys.getrecursionlimit(), 4 * len(a) + 100))
    return all(augment(i, set()) for i in sorted(range(len(a)), key=lambda i: len(cands[i])))


def _num_change(a: float | None, b: float | None, rel: float = VOLUME_REL_TOL, absolute: float = 1e-6) -> dict | None:
    if a is None or b is None:
        return None
    if abs(b - a) <= max(rel * max(abs(a), abs(b)), absolute):
        return None
    out = {"da": round(a, 3), "a": round(b, 3), "delta": round(b - a, 3)}
    if a:
        out["delta_pct"] = round((b - a) / a * 100, 3)
    return out


class RevisionMixin:
    # --- stato a una revisione ---------------------------------------------------------------------------------------
    def _import_revisions(self, revs) -> dict[str, int]:
        return {r.changes["import"]: r.number for r in revs if isinstance(r.changes.get("import"), str)}

    def _active_sources(self, r: int, imported: dict[str, int]) -> list:
        """Per ogni file originale, la versione importata più recente fino alla revisione `r`."""
        best: dict[str, tuple[int, str, object]] = {}
        for s in self.project.manifest.sources:
            n = imported.get(s.id, 0)
            if n > r:
                continue
            key = Path(s.original_path).name
            cand = (n, s.imported_at, s)
            if key not in best or cand[:2] > best[key][:2]:
                best[key] = cand
        return [c[2] for c in best.values()]

    @staticmethod
    def _parts_at(parts: dict, revs, r: int) -> dict[str, dict]:
        """{id oggetto: {properties, status}} alla revisione `r`: si parte dallo stato attuale e si annullano le modifiche successive."""
        state = {i: {"properties": dict(p.properties), "status": p.status} for i, p in parts.items()}
        for rev in sorted((x for x in revs if x.number > r), key=lambda x: -x.number):
            for oid, ch in rev.changes.items():
                if not (isinstance(ch, dict) and "da" in ch):
                    continue            # voci come {"import": ..., "objects": n}
                da = ch["da"]
                cur = state.setdefault(oid, {"properties": {}, "status": "bozza"})
                if isinstance(da.get("properties"), dict) and "status" in da:      # set_part_properties
                    cur["properties"], cur["status"] = dict(da["properties"]), da["status"]
                else:                                                                # import_metadata: solo le proprietà
                    cur["properties"] = dict(da)
        return state

    def _objects_at(self, r: int, revs, imported: dict, parts: dict, tmp: Path, scope) -> tuple[dict[str, dict], list[str]]:
        notes: list[str] = []
        alive = self.project.objects()
        pstate = self._parts_at(parts, revs, r)
        out: dict[str, dict] = {}
        for s in self._active_sources(r, imported):
            objs = [o for o in alive.values() if o.source_id == s.id]
            root = self.project.derived
            if not objs:        # versione sostituita da una più recente: si rilegge il sorgente immutabile
                stored = self.project.root / s.stored_as
                reader = next((rd for rd in self.engine.readers() for e in rd.extensions if stored.name.lower().endswith(e)), None)
                if reader is None or not stored.is_file():
                    notes.append(f"sorgente {s.id} non rileggibile: escluso dal confronto")
                    continue
                # stesse unità del primo import: quelle del file, oppure quelle forzate allora (mai le unità normalizzate «mm»)
                res = reader.read(stored, tmp / s.id, s.import_units)
                objs, root = list(res.objects), tmp
            for o in objs:
                if not scope(o):
                    continue
                ps = pstate.get(o.id, {"properties": {}, "status": "bozza"})
                attrs = {**o.attributes, **ps["properties"]}
                out[o.id] = {"id": o.id, "obj": o, "root": root, "source": s.id, "name": o.name, "layer": o.layer,
                             "codice": attrs.get("codice_pezzo", ""), "attrs": attrs, "status": ps["status"]}
        return out, notes

    # --- abbinamento -------------------------------------------------------------------------------------------------------
    @staticmethod
    def _match(sa: dict, sb: dict):
        ra, rb = dict(sa), dict(sb)
        pairs = [(ra.pop(i), rb.pop(i), "id") for i in [i for i in ra if i in rb]]
        for how, keyfn in (("codice", lambda s: s["codice"] or None), ("nome", lambda s: (s["layer"], s["name"]) if s["name"] else None)):
            ca = Counter(k for k in map(keyfn, ra.values()) if k is not None)
            cb = Counter(k for k in map(keyfn, rb.values()) if k is not None)
            for i, s in list(ra.items()):
                k = keyfn(s)
                if k is not None and ca[k] == 1 and cb.get(k) == 1:
                    j = next(j for j, t in rb.items() if keyfn(t) == k)
                    pairs.append((ra.pop(i), rb.pop(j), how))
        return pairs, list(ra.values()), list(rb.values())

    # --- confronto ---------------------------------------------------------------------------------------------------------
    def compare_revisions(self, da: int | None = None, a: int | None = None, layer: str | None = None, name: str | None = None,
                          tolleranza_mm: float = 0.01) -> dict:
        """Differenze tra la revisione `da` e la revisione `a` (predefinite: la penultima e l'ultima): oggetti aggiunti, rimossi e
        modificati (geometria e dati di produzione), tavole già esportate dei pezzi cambiati, variazione di massa."""
        p = self.project
        revs = p.revisions()
        cur = p.manifest.current_revision
        a = cur if a is None else a
        da = max(a - 1, 0) if da is None else da
        for label, v in (("da", da), ("a", a)):
            if not 0 <= v <= cur:
                raise NarwhalError(f"Revisione «{label}» = {v} inesistente: il progetto è alla revisione {cur}")
        if da == a:
            raise NarwhalError("Servono due revisioni diverse da confrontare")
        if tolleranza_mm < 0:
            raise NarwhalError("tolleranza_mm non può essere negativa")

        def scope(o: ModelObject) -> bool:
            return (not layer or layer.lower() in o.layer.lower()) and (not name or name.lower() in o.name.lower())

        imported = self._import_revisions(revs)
        parts = p.parts()
        mats = load_yaml("materials.yaml", p.root).get("materials", {})
        with tempfile.TemporaryDirectory(prefix="narwhal-rev-") as td:
            tmp = Path(td)
            s1, n1 = self._objects_at(da, revs, imported, parts, tmp / "da", scope)
            s2, n2 = self._objects_at(a, revs, imported, parts, tmp / "a", scope)
            pairs, removed, added = self._match(s1, s2)

            def mass_attrs(attrs):
                return (mats.get(attrs.get("materiale", "")) or {}).get("density_kg_m3")

            # geometria da calcolare solo dove può essere cambiata: sorgenti diverse, materiale cambiato, aggiunti, rimossi
            need: dict[Path, list[ModelObject]] = {}
            for x, y, _ in pairs:
                if x["source"] != y["source"] or x["attrs"].get("materiale") != y["attrs"].get("materiale"):
                    for s in (x, y):
                        need.setdefault(s["root"], []).append(s["obj"])
            for s in removed + added:
                need.setdefault(s["root"], []).append(s["obj"])
            details: dict[tuple[Path, str], dict] = {}
            for root, objs in need.items():
                for d in self.engine.describe(objs, root):
                    details[(root, d["id"])] = d

            sigs: dict[tuple[Path, str], list | None] = {}
            for root, objs in need.items():
                for oid, sig in self.engine.face_signature(objs, root).items():
                    sigs[(root, oid)] = sig
            shape_not_compared = 0

            def det(s):
                return details.get((s["root"], s["id"]))

            def mass(s):
                d, dens = det(s), mass_attrs(s["attrs"])
                return d["volume_mm3"] * 1e-9 * float(dens) if d and d.get("volume_mm3") and dens else None

            changed, unchanged = [], 0
            mass_delta, mass_complete = 0.0, True
            for x, y, how in pairs:
                row: dict = {"codice": y["codice"] or x["codice"], "name": y["name"], "id_da": x["id"], "id_a": y["id"], "matched_by": how}
                geo: dict = {}
                bx, by = x["obj"].bbox, y["obj"].bbox
                if bx and by:
                    sx, sy = [bx[i + 3] - bx[i] for i in range(3)], [by[i + 3] - by[i] for i in range(3)]
                    if any(abs(u - v) > tolleranza_mm for u, v in zip(sx, sy)):
                        geo["bbox_size_mm"] = {"da": [round(v, 2) for v in sx], "a": [round(v, 2) for v in sy]}
                    shift = math.dist([(bx[i] + bx[i + 3]) / 2 for i in range(3)], [(by[i] + by[i + 3]) / 2 for i in range(3)])
                    if shift > tolleranza_mm:
                        geo["shift_mm"] = round(shift, 2)
                dx, dy = det(x), det(y)
                if dx and dy:
                    for key in ("volume_mm3", "area_mm2"):
                        ch = _num_change(dx.get(key), dy.get(key))
                        if ch:
                            geo[key] = ch
                    if dx.get("faces") != dy.get("faces") and dx.get("faces") is not None:
                        geo["faces"] = {"da": dx.get("faces"), "a": dy.get("faces")}
                    if dx.get("centroid") and dy.get("centroid"):
                        cs = math.dist(dx["centroid"], dy["centroid"])
                        if cs > tolleranza_mm:
                            geo["centroid_shift_mm"] = round(cs, 2)
                    if dx.get("is_valid") != dy.get("is_valid"):
                        geo["validity"] = {"da": dx.get("is_valid"), "a": dy.get("is_valid")}
                if x["obj"].fidelity != y["obj"].fidelity:
                    geo["fidelity"] = {"da": x["obj"].fidelity.value, "a": y["obj"].fidelity.value}
                if not geo and x["source"] != y["source"]:      # indicatori uguali: si confronta la forma faccia per faccia
                    sx_, sy_ = sigs.get((x["root"], x["id"])), sigs.get((y["root"], y["id"]))
                    if sx_ is None or sy_ is None:
                        shape_not_compared += 1
                    elif not same_faces(sx_, sy_, tolleranza_mm):
                        geo["shape"] = "facce in posizione o forma diversa (stessi volume, area e ingombro: per esempio fori spostati)"
                attrs = {}
                for k in sorted((set(x["attrs"]) | set(y["attrs"])) - ATTR_IGNORED):
                    u, v = x["attrs"].get(k), y["attrs"].get(k)
                    if u != v:
                        attrs[k] = {"da": u, "a": v}
                status = {"da": x["status"], "a": y["status"]} if x["status"] != y["status"] else None
                if not (geo or attrs or status):
                    unchanged += 1
                    continue
                if geo:
                    row["geometry"] = geo
                if attrs:
                    row["attributes"] = attrs
                if status:
                    row["status"] = status
                mx, my = mass(x), mass(y)
                if mx is not None and my is not None:
                    row["mass_kg"] = {"da": round(mx, 4), "a": round(my, 4), "delta": round(my - mx, 4)}
                    mass_delta += my - mx
                elif "volume_mm3" in geo or "materiale" in attrs:
                    mass_complete = False
                changed.append(row)

            def one(s):
                d, m = det(s), mass(s)
                return {"codice": s["codice"], "name": s["name"], "id": s["id"], "layer": s["layer"],
                        "volume_mm3": round(d["volume_mm3"], 2) if d and d.get("volume_mm3") else None,
                        "mass_kg": round(m, 4) if m is not None else None}

            added_rows, removed_rows = [one(s) for s in added], [one(s) for s in removed]
            for rows, sign in ((added_rows, 1), (removed_rows, -1)):
                for r in rows:
                    if r["mass_kg"] is None:
                        mass_complete = False
                    else:
                        mass_delta += sign * r["mass_kg"]

        changed_ids = {r["id_da"] for r in changed} | {s["id"] for s in removed}
        affected = []
        drawings = {d.id: d for d in p.drawings()}
        for sh in p.sheets():
            hit = sorted({oid for pv in sh.placed for oid in (drawings[pv.item_id].object_ids if pv.item_id in drawings else []) if oid in changed_ids})
            if hit:
                affected.append({"sheet_id": sh.id, "title": sh.fields.get("titolo", ""), "exported": sh.exported, "objects": hit})
        warnings = n1 + n2
        if any(s["exported"] for s in affected):
            warnings.append("alcuni pezzi modificati o rimossi hanno tavole già esportate: vanno rifatte (affected_sheets)")
        if shape_not_compared:
            warnings.append(f"{shape_not_compared} pezzi (mesh o con troppe facce) confrontati solo per volume, area e ingombro: la forma non è verificata")
        if not mass_complete:
            warnings.append("la variazione di massa è parziale: alcuni pezzi senza solido valido o senza densità del materiale")
        left = len(removed) + len(added)
        if left and any(s["codice"] == "" for s in removed + added):
            warnings.append("alcuni oggetti aggiunti o rimossi non hanno codice pezzo e nome univoco: potrebbero essere lo stesso pezzo rinominato")
        timeline = [{"revision": r.number, "date": r.date, "author": r.author, "note": r.note} for r in revs if min(da, a) < r.number <= max(da, a)]
        return {"da": da, "a": a, "revisions": timeline[:LIST_CAP],
                "summary": {"unchanged": unchanged, "shape_not_compared": shape_not_compared, "changed": len(changed), "added": len(added), "removed": len(removed),
                            "mass_delta_kg": round(mass_delta, 3) if (changed or added or removed) else 0.0,
                            "mass_delta_complete": mass_complete},
                "changed": changed[:LIST_CAP], "added": added_rows[:LIST_CAP], "removed": removed_rows[:LIST_CAP],
                "truncated": max(len(changed), len(added_rows), len(removed_rows)) > LIST_CAP,
                "affected_sheets": affected, "warnings": warnings,
                "criteria": ["abbinamento degli oggetti per id, poi per codice_pezzo, poi per layer e nome, solo se univoci",
                            f"geometria: tolleranza lineare {tolleranza_mm:g} mm, volume e area {VOLUME_REL_TOL:.0e} in relativo; "
                            "con indicatori uguali si confrontano le facce una a una (area, baricentro, ingombro, momenti d'inerzia): "
                            "è una firma, non la prova che i contorni siano identici",
                            "«invariato» = nessuna differenza negli indicatori e nelle facce confrontate",
                            "stato di ogni revisione ricostruito dal registro (versioni del modello per file originale e schede parti)"]}
