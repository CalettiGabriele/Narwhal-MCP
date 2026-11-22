"""Operazioni di alto livello: meno passaggi (e meno consensi) per i flussi più comuni, e anteprime SVG per l'app Studio."""

from datetime import datetime

import math
import re
from pathlib import Path

from ..config import sheets as sheetcfg
from ..drawing.app_svg import canvas_scene, scene_to_app_svg
from .core import NarwhalError
from .drawing_service import VIEWS
from .sheets_service import STANDARD_VIEWS

SVG_W, SVG_H = 320.0, 190.0


class QuickMixin:
    # --- import -------------------------------------------------------------------------------------------------------
    def analyze_model(self, path: str, units: str | None = None, content: str | None = None, encoding: str = "text") -> dict:
        """Import + panoramica + controllo convenzioni in un solo passo (con `content` il file arriva dalla chat, senza percorso)."""
        imp = self.import_model_content(Path(path).name, content, encoding, 1, 1, units) if content else self.import_model(path, units)
        conv_report = self.check_conventions()
        return {"import": imp, "model": self.inspect_model(),
                "conventions": {"checked": conv_report["checked"], "non_conforming": conv_report["non_conforming"],
                                "problems": [g["description"] for g in conv_report["groups"]][:10]}}

    def import_uploads(self, files: list[dict]) -> dict:
        """File arrivati dal trascinamento nell'app (base64): salvati in inbox e importati."""
        results = []
        for f in files:
            try:
                results.append({"file": f["name"], **self.import_model_content(f["name"], f["data"], "base64", 1, 1)})
            except (NarwhalError, ValueError) as exc:
                results.append({"file": f.get("name", "?"), "error": str(exc)})
        return {"results": results, "imported": sum(1 for r in results if "error" not in r)}

    # --- anteprime SVG ------------------------------------------------------------------------------------------------
    @staticmethod
    def _orbit(az: float, el: float):
        a, e = math.radians(az), math.radians(max(-89.0, min(89.0, el)))
        cam = (math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e))
        return [-c for c in cam], [0, 0, 1]

    def render_objects_svg(self, ids: list[str] | None, view: str = "iso", selected: list[str] | None = None,
                           az: float | None = None, el: float | None = None) -> dict:
        """Anteprima SVG; con `selected` gli oggetti scelti sono evidenziati sul resto; az/el (gradi) orbitano attorno al modello."""
        if az is not None or el is not None:
            az, el = -45.0 if az is None else az, 30.0 if el is None else max(-89.0, min(89.0, el))
            look, up = self._orbit(az, el)
            view = f"orbita {az:.0f}°/{el:.0f}°"
        elif view in VIEWS:
            look, up = VIEWS[view]
        else:
            raise NarwhalError(f"Vista sconosciuta: {view} (ammesse: {', '.join(VIEWS)})")
        objs = self.project.get_objects(ids) if ids else list(self.project.objects().values())
        if not objs:
            raise NarwhalError("Nessun oggetto: importa prima un modello")
        geom = self.engine.view(objs, self.project.derived, look, up, False)
        hi = None
        if selected:
            sel_objs = self.project.get_objects(selected)
            hi = self.engine.view(sel_objs, self.project.derived, look, up, False) if sel_objs else None
        sc = canvas_scene(geom, hi, SVG_W, SVG_H)
        return {"svg": scene_to_app_svg(sc, f"Modello, vista {view}"), "objects": len(objs), "view": view, "fidelity": geom.fidelity.value}

    # --- dati per il visualizzatore interattivo ------------------------------------------------------------------------
    def scope_objects(self, sources: list[str] | None = None) -> list:
        """Oggetti dell'ambito: con `sources` solo quelli dei file importati in questa sessione di Studio."""
        objs = list(self.project.objects().values())
        return [o for o in objs if o.source_id in set(sources)] if sources is not None else objs

    def model_edges(self, sources: list[str] | None = None) -> tuple[list[dict], str]:
        """Spigoli 3D degli oggetti dell'ambito (cache per oggetto in derived/edges3d) e una chiave che cambia col modello."""
        import hashlib
        import json

        objs = self.scope_objects(sources)
        if not objs:
            return [], ""
        cache = self.project.derived / "edges3d"
        cache.mkdir(parents=True, exist_ok=True)
        lo = [min(o.bbox[k] for o in objs) for k in range(3)]
        hi = [max(o.bbox[k + 3] for o in objs) for k in range(3)]
        diag = sum((b - a) ** 2 for a, b in zip(lo, hi)) ** 0.5
        defl = min(50.0, max(0.05, diag / 2000))
        missing = [o for o in objs if not (cache / f"{o.id}.json").is_file()]
        if missing:
            for oid, lines in self.engine.edges3d(missing, self.project.derived, defl).items():
                flat = [[c for p in pl for c in p] for pl in lines]
                (cache / f"{oid}.json").write_text(json.dumps(flat, separators=(",", ":")), encoding="utf-8")
        out = [{"id": o.id, "lines": json.loads((cache / f"{o.id}.json").read_text(encoding="utf-8"))} for o in objs]
        key = hashlib.sha1(",".join(sorted(o.id for o in objs)).encode()).hexdigest()[:10]
        return out, key

    # --- memoria di Studio: ogni apertura (studio_id) ricorda file, selezione e tavole, anche dopo giorni ---------------
    def _studio_file(self, studio_id: str) -> Path:
        sid = re.sub(r"[^A-Za-z0-9_-]", "", studio_id or "")
        if not sid:
            raise NarwhalError("studio_id mancante")
        d = self.project.path("studio")
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{sid}.json"

    def studio_load(self, studio_id: str) -> dict:
        import json

        f = self._studio_file(studio_id)
        try:
            return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
        except ValueError:
            return {}

    def studio_update(self, studio_id: str, **fields) -> dict:
        """Aggiorna e salva lo stato di quell'apertura di Studio (non tocca gli altri Studio)."""
        import json

        data = self.studio_load(studio_id)
        data.update({k: v for k, v in fields.items() if v is not None})
        data["updated"] = datetime.now().isoformat(timespec="seconds")
        self._studio_file(studio_id).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data

    # --- albero di selezione dello Studio -----------------------------------------------------------------------------
    def selection_tree(self, selected: list[str], open_layers: list[str] | None = None, sources: list[str] | None = None,
                       query: str = "") -> dict:
        """Progetto -> layer -> oggetti, con le spunte calcolate dalla selezione. Con `query` restano i gruppi e gli oggetti che
        corrispondono (nome, codice, tipo o layer) e i gruppi si aprono; i conteggi restano quelli reali."""
        objs = self.scope_objects(sources)
        q = query.strip().lower()
        sel = set(selected)
        open_set = set(open_layers or [])
        groups: dict[str, list] = {}
        for o in sorted(objs, key=lambda o: (self._group_key(o), (o.name or o.id))):
            groups.setdefault(self._group_key(o), []).append(o)
        files = {src.id: Path(src.original_path).name for src in self.project.manifest.sources}
        _o, attrs = self._attrs()
        tree = []
        for layer, items in groups.items():
            label = (files.get(layer[1:], layer[1:]) if layer.startswith("@")
                     else " › ".join(p for p in layer.replace("::", "/").split("/") if p))
            n_sel = sum(1 for o in items if o.id in sel)
            rows = [{"id": o.id, "name": o.name or o.id, "code": attrs[o.id].get("codice_pezzo", ""), "type": o.type,
                     "checked": o.id in sel} for o in items]
            is_open = layer in open_set or len(groups) == 1
            if q:
                group_hit = q in label.lower() or q in layer.lower()
                rows = rows if group_hit else [r for r in rows if q in f"{r['name']} {r['code']} {r['type']}".lower()]
                if not rows:
                    continue
                is_open = True
            tree.append({"path": layer, "label": label, "count": len(items), "n_sel": n_sel, "checked": n_sel == len(items),
                         "open": is_open, "items": rows})
        return {"tree": tree, "all": bool(objs) and len(sel) == len(objs), "n_sel": len(sel), "total": len(objs)}

    @staticmethod
    def _group_key(o) -> str:
        """Gruppo dell'albero: il layer, oppure il file di origine per gli oggetti senza layer."""
        return o.layer or f"@{o.source_id}"

    def apply_pick(self, target: str, selected: list[str], on: bool | None = None, sources: list[str] | None = None) -> list[str]:
        """Selezione dopo un'azione: 'all', 'none', 'L:<layer>' (tutto il layer), 'O:<id>' (un oggetto). `on` forza lo stato."""
        objs = {o.id: o for o in self.scope_objects(sources)}
        cur = [i for i in selected if i in objs]
        if target == "all":
            return list(objs) if on is not False else []
        if target == "none":
            return []
        if target.startswith("L:"):
            ids = [i for i, o in objs.items() if self._group_key(o) == target[2:]]
            turn_on = on if on is not None else not all(i in cur for i in ids)
            return [i for i in cur if i not in ids] + (ids if turn_on else [])
        if target.startswith("O:"):
            oid = target[2:]
            turn_on = on if on is not None else oid not in cur
            return [i for i in cur if i != oid] + ([oid] if turn_on and oid in objs else [])
        return cur

    def list_sheets(self) -> list[dict]:
        return [{"id": s.id, "label": f"{s.fields.get('titolo') or s.id} · {s.format}"} for s in self.project.sheets()][::-1]

    def list_objects_rows(self, layer: str | None = None, limit: int = 300) -> list[dict]:
        found = self.find_objects(layer=layer, limit=limit)
        return [{"id": o["id"], "layer": o["layer"], "nome": o["name"] or "—", "tipo": o["type"],
                 "codice": o["user_text"].get("codice_pezzo", "—")} for o in found["objects"]]

    def preview_section_svg(self, kind: str, value: float | None, ids: list[str] | None = None) -> dict:
        """Sezione di prova (non finisce in una tavola) per scegliere il valore prima di crearla."""
        ids = ids or [o.id for o in self.project.objects().values()]
        sel = self.confirm_selection(ids, label="Anteprima sezione", criteria="anteprima")
        info = self.make_section(sel.selection_id, kind, value)
        geom = self.project.drawing(info["item_id"]).geometry
        sc = canvas_scene(geom, None, SVG_W, SVG_H)
        return {"svg": scene_to_app_svg(sc, f"Sezione {kind}"), "item_id": info["item_id"], "warnings": info.get("warnings", [])}

    def render_sheet_svg(self, sheet_id: str) -> dict:
        sheet = self.project.sheet(sheet_id)
        scene, report = self._compose(sheet)
        return {"svg": scene_to_app_svg(scene, f"Tavola {sheet_id}"), "status": sheet.status, "views": [pv.caption for pv in sheet.placed], **report}

    # --- ricerca dei pezzi --------------------------------------------------------------------------------------------
    _STOP = {"il", "lo", "la", "i", "gli", "le", "un", "una", "di", "del", "della", "dello", "dei", "delle", "da", "dal", "dalla",
             "in", "con", "su", "sul", "sulla", "per", "tra", "fra", "e", "a", "al", "alla", "che", "quello", "quella", "pezzo",
             "parte", "tavola", "pdf", "operai", "officina", "fammi", "preparami", "trova", "cerca", "voglio", "mi", "serve",
             "the", "of", "and"}

    @staticmethod
    def _norm(text: str) -> str:
        import unicodedata

        t = unicodedata.normalize("NFKD", str(text).lower())
        return "".join(c for c in t if not unicodedata.combining(c))

    def search_parts(self, text: str, limit: int = 8) -> dict:
        """Ricerca libera dei pezzi: parole in nome, codice, descrizione, note, layer, tipo, materiale; «ord. 4» o «ordinata 4»
        confrontano anche le ordinate. Restituisce i migliori con il motivo di ogni corrispondenza."""
        objs, attrs = self._attrs()
        q = self._norm(text)
        ords = {float(x) for x in re.findall(r"ord(?:inata|\.)?\s*([0-9]+(?:[.,][0-9]+)?)", q.replace(",", "."))}
        tokens = [t for t in re.findall(r"[a-z0-9]+", q) if t not in self._STOP and len(t) > 1]
        codes = re.findall(r"[a-z]{1,4}[0-9]*-[a-z0-9-]+", q)
        weights = (("name", 3.0, "nome"), ("code", 4.0, "codice"), ("descr", 2.0, "descrizione"), ("note", 1.0, "note"),
                   ("layer", 1.0, "layer"), ("type", 1.5, "tipo"), ("mat", 1.0, "materiale"))
        scored = []
        for oid, o in objs.items():
            a = attrs[oid]
            fields = {"name": o.name or "", "code": a.get("codice_pezzo", ""), "descr": a.get("descrizione", ""),
                      "note": a.get("note_lavorazione", ""), "layer": o.layer or "", "type": a.get("tipo_elemento", ""),
                      "mat": a.get("materiale", "")}
            norm = {k: self._norm(v) for k, v in fields.items()}
            score, why = 0.0, []
            for c in codes:
                if c and c in norm["code"]:
                    score += 10
                    why.append(f"codice «{fields['code']}»")
            for t in tokens:
                for key, w, label in weights:
                    if t in norm[key]:
                        score += w
                        why.append(f"«{t}» in {label}")
                        break
            if ords:
                try:
                    lo, hi = float(a.get("ordinata_da", "x")), float(a.get("ordinata_a", "x"))
                    if any(abs(lo - x) < 1e-6 and abs(hi - x) < 1e-6 for x in ords):
                        score += 4
                        why.append(f"posizione ordinata {lo:g}")
                except ValueError:
                    pass
            if score > 0:
                scored.append((score, oid, o, a, why))
        scored.sort(key=lambda t: -t[0])
        top = scored[:limit]
        best = top[0][0] if top else 0
        return {"query": text, "count": len(scored),
                "matches": [{"id": oid, "name": o.name, "codice": a.get("codice_pezzo", ""), "layer": o.layer, "tipo": a.get("tipo_elemento", ""),
                             "spessore_mm": a.get("spessore_mm", ""), "materiale": a.get("materiale", ""), "score": round(sc, 1),
                             "motivi": list(dict.fromkeys(why))[:5]} for sc, oid, o, a, why in top],
                "unambiguous": bool(top) and (len(top) == 1 or top[0][0] >= 1.5 * top[1][0]),
                "hint": ("Un solo candidato netto." if top and (len(top) == 1 or top[0][0] >= 1.5 * top[1][0]) else
                         "Più candidati simili: chiedi all'utente quale, oppure restringi con codice o ordinata." if top else
                         "Nessuna corrispondenza: prova altre parole, il codice pezzo o find_objects per layer.")}

    def resolve_parts(self, ids=None, codice: str | None = None, query: str | None = None, layer=None, name=None) -> list[str]:
        """Id dei pezzi da disegnare: da id espliciti, codice pezzo, ricerca libera (solo se netta) o filtri layer/nome."""
        objs, attrs = self._attrs()
        if ids:
            missing = [i for i in ids if i not in objs]
            if missing:
                raise NarwhalError(f"Id sconosciuti: {', '.join(missing[:5])}. Usa search_parts o find_objects per ottenere gli id giusti.")
            return list(ids)
        if codice:
            hit = [i for i, a in attrs.items() if self._norm(a.get("codice_pezzo", "")) == self._norm(codice)]
            if not hit:
                raise NarwhalError(f"Nessun pezzo con codice «{codice}»: prova search_parts.")
            return hit
        if query:
            r = self.search_parts(query)
            if not r["matches"]:
                raise NarwhalError(f"Nessun pezzo corrisponde a «{query}»: prova altre parole o find_objects.")
            if not r["unambiguous"]:
                cands = "; ".join(f"{m['name']} [{m['codice']}]" for m in r["matches"][:4])
                raise NarwhalError(f"«{query}» è ambigua. Candidati: {cands}. Chiedi all'utente quale, oppure passa il codice pezzo.")
            return [r["matches"][0]["id"]]
        if layer or name:
            found = self.find_objects(layer=layer, name=name, limit=1000)
            ids = [o["id"] for o in found["objects"]]
            if not ids:
                raise NarwhalError("Nessun oggetto corrisponde ai filtri: controlla layer/nome con find_objects")
            return ids
        return list(objs)

    # --- tavola in un colpo -------------------------------------------------------------------------------------------
    def _part_notes(self, ids: list[str], attrs: dict, infos: dict) -> list[str]:
        notes: list[str] = []
        for oid in ids[:6]:
            a = attrs[oid]
            head = " · ".join(x for x in (a.get("codice_pezzo"), f"Materiale {a['materiale']}" if a.get("materiale") else "",
                                           f"Spessore {a['spessore_mm']} mm" if a.get("spessore_mm") else "") if x)
            if len(ids) > 1 and head:
                notes.append(head)
            elif head:
                notes.append(head)
            if a.get("descrizione"):
                notes.append(a["descrizione"])
            if a.get("note_lavorazione"):
                notes.append(a["note_lavorazione"])
        notes += list(sheetcfg.load_templates(self.project.root).get("general_notes") or [])
        return notes

    @staticmethod
    def _view_vectors(normal) -> tuple[list[float], list[float]]:
        look = [-c for c in normal]
        up = [0.0, 0.0, 1.0]
        if abs(sum(a * b for a, b in zip(look, up))) > 0.95:
            up = [0.0, 1.0, 0.0]
        d = sum(a * b for a, b in zip(up, look))
        up = [u - d * l for u, l in zip(up, look)]
        n = math.sqrt(sum(c * c for c in up)) or 1.0
        return look, [c / n for c in up]

    def _place_ortho(self, sheet, front, top, right, scale: int) -> bool:
        """Terzo diedro: fronte in basso a sinistra, pianta sopra (stessa X), lato a destra (stessa Z). False se non entra."""
        from ..domain.drawing import PlacedView
        from ..drawing.compose import view_size

        sizes = {k: view_size(v.geometry.bbox(), scale) for k, v in (("f", front), ("t", top), ("r", right))}
        wl = max(sizes["f"][0], sizes["t"][0])
        total_w, total_h = wl + sizes["r"][0], sizes["f"][1] + sizes["t"][1]
        ux0, uy0, ux1, uy1 = sheet.usable()
        if total_w > ux1 - ux0 or total_h > uy1 - uy0:
            return False
        x0, y0 = ux0, uy1 - total_h
        fy = y0
        ty = fy + sizes["f"][1]
        for key, item, (x, y) in (("f", front, (x0, fy)), ("t", top, (x0, ty)), ("r", right, (x0 + wl, fy))):
            w, h = sizes[key]
            sheet.placed.append(PlacedView(item_id=item.id, scale=float(scale), rect=[x, y, x + w, y + h],
                                           caption=f"{item.label} · 1:{scale}"))
        return True

    def quick_sheet(self, ids: list[str] | None = None, layer: str | None = None, name: str | None = None, titolo: str = "",
                    codice_tavola: str = "", format: str = "A3", views: list[str] | None = None,
                    sections: list[dict] | None = None, scale: int | None = None, annotate: bool = True, bom: bool = True,
                    commessa: str = "", autore: str = "", codice: str | None = None, query: str | None = None) -> dict:
        """Dal pezzo alla tavola in un passaggio. Una lamiera (un solo pezzo piatto) esce con la vista della faccia principale,
        tabella dei fori, note di lavorazione e scala massima; gli altri casi con le tre viste in terzo diedro. Non esporta."""
        ids = self.resolve_parts(ids, codice, query, layer, name)
        objs_all, attrs = self._attrs()
        parts = [{"id": i, "name": objs_all[i].name, "codice": attrs[i].get("codice_pezzo", ""), "layer": objs_all[i].layer} for i in ids]
        label = titolo or (parts[0]["name"] if len(ids) == 1 else name or layer or "Selezione")
        crit = (f"codice {codice}" if codice else f"ricerca «{query}»" if query else
                "automatica: " + ", ".join(f"{k}={v}" for k, v in (("layer", layer), ("nome", name)) if v) if (layer or name) else
                "oggetti indicati")
        sel = next((x for x in self.list_selections() if x.object_ids == list(dict.fromkeys(ids)) and x.label == label
                    and x.criteria == crit), None) or self.confirm_selection(ids, label=label, criteria=crit)
        selected_objs = self.project.get_objects(ids)
        plate = None
        if views is None and not sections and len(ids) == 1:
            info = self.engine.plate_info(selected_objs, self.project.derived)[0]
            if info.get("plate"):
                plate = info
        warnings: list[str] = []
        principal: list[str] = []
        ortho = False
        if plate:
            look, up = self._view_vectors(plate["normal"])
            item_ids = [self.make_view_vec(sel.selection_id, look, up, "Vista principale")["item_id"]]
            principal = list(item_ids)
        else:
            vs = views if views is not None else ([] if sections else list(STANDARD_VIEWS))
            item_ids = [self.make_view(sel.selection_id, d, True)["item_id"] for d in vs]
            ortho = set(vs) == set(STANDARD_VIEWS) and len(vs) == 3 and not sections
            for s_ in sections or []:
                item_ids.append(self.make_section(sel.selection_id, s_["kind"], s_.get("value"))["item_id"])
        if not item_ids:
            raise NarwhalError("Indica almeno una vista o una sezione")
        revs = {attrs[i].get("revisione") for i in ids if attrs[i].get("revisione")}
        revisione = revs.pop() if len(revs) == 1 else str(self.project.manifest.current_revision)
        code = codice_tavola or (parts[0]["codice"] if len(ids) == 1 and parts[0]["codice"] else datetime.now().strftime("TAV-%Y%m%d-%H%M"))
        scales = [scale] if scale else sorted(sheetcfg.allowed_scales(self.project.root))
        sheet = self.create_sheet(sel.selection_id, label, code, format, commessa, revisione, autore)   # una sola tavola: niente id sprecati
        placed_ok = False
        for sc in scales:
            sheet.placed, u = [], sheet.usable()
            sheet.shelf = {"x": u[0], "y_top": u[3], "row_h": 0.0}
            try:
                if ortho:
                    d = {self.project.drawing(i).label: self.project.drawing(i) for i in item_ids}
                    if not self._place_ortho(sheet, d["front"], d["top"], d["right"], sc):
                        raise NarwhalError("non entra")
                else:
                    for it in item_ids:
                        self._place(sheet, it, sc)
                placed_ok = True
                break
            except NarwhalError:
                continue
        if not placed_ok:
            (self.project.root / "sheets" / f"{sheet.id}.json").unlink(missing_ok=True)
            raise NarwhalError(f"Le viste non entrano su {format} nelle scale ammesse: prova un formato maggiore (es. A1) o meno viste")
        sheet.principal = principal
        sheet.part_notes = self._part_notes(ids, attrs, {}) if (plate or len(ids) <= 3) else []
        self.project.save_sheet(sheet)
        notes: list[str] = []
        if annotate:
            ann = self.annotate_sheet(sheet.id, ["retini", "etichette", "quote"])
            notes += ann.get("notes", [])
        bom_warnings: list[str] = []
        if bom:
            bom_warnings = self.build_bom(sel.selection_id, sheet.id)["warnings"]
        if not (autore or self.project.manifest.defaults.get("autore")):
            warnings.append(f"Autore nel cartiglio: «{final_author}» (dal sistema). Se non è giusto chiedilo all'utente e usa "
                            "set_sheet_defaults" if (final_author := self.project.sheet(sheet.id).fields.get("autore")) else
                            "Autore non indicato nel cartiglio: chiedilo all'utente (set_sheet_defaults lo ricorda per le prossime tavole)")
        if not (commessa or self.project.manifest.defaults.get("commessa")):
            warnings.append("Commessa non indicata nel cartiglio")
        final = self.project.sheet(sheet.id)
        _scene, rep = self._compose(final)
        if principal and len(ids) == 1:
            from ..drawing import holes as holelib

            it = self.project.drawing(principal[0])
            res = holelib.analyze([pl.points for pl in it.geometry.lines.get("visible", [])])
            warnings += holelib.check_declared(f"{attrs[ids[0]].get('descrizione', '')}. {attrs[ids[0]].get('note_lavorazione', '')}", res)
        return {"sheet_id": sheet.id, "selection_id": sel.selection_id, "objects": len(ids), "parts": parts, "items": item_ids,
                "scale": f"1:{int(final.placed[0].scale)}", "format": format, "notes": notes + rep.get("notes", []),
                "holes": rep.get("holes", ""), "mode": "faccia principale (lamiera)" if plate else "tre viste" if ortho else "viste/sezioni",
                "revisione_pezzo": revisione, "bom_warnings": bom_warnings[:10], "warnings": warnings, "status": "BOZZA"}

    # --- predefiniti del cartiglio -------------------------------------------------------------------------------------
    def set_sheet_defaults(self, autore: str | None = None, commessa: str | None = None) -> dict:
        d = self.project.manifest.defaults
        if autore is not None:
            d["autore"] = autore
        if commessa is not None:
            d["commessa"] = commessa
        self.project.save_manifest()
        return {"defaults": dict(d)}

    # --- controllo prima della consegna in officina ----------------------------------------------------------------------
    def verify_part(self, ids=None, codice: str | None = None, query: str | None = None) -> dict:
        """Controllo di un pezzo prima della tavola: dati di produzione, spessore dichiarato e reale, fori, massa."""
        from ..config import load_yaml
        from ..drawing import holes as holelib

        ids = self.resolve_parts(ids, codice, query)[:5]
        objs, attrs = self._attrs()
        mats = load_yaml("materials.yaml", self.project.root).get("materials", {})
        required = (load_yaml("conventions.yaml", self.project.root).get("user_text") or {}).get("required", [])
        out = []
        for oid in ids:
            o, a = objs[oid], attrs[oid]
            checks: list[dict] = []

            def add(level, text):
                checks.append({"level": level, "text": text})

            if o.fidelity.value != "exact":
                add("warn", f"geometria {o.fidelity.value}: misure non esatte, meglio un modello STEP/3DM con B-rep")
            else:
                add("ok", "geometria esatta (B-rep)")
            d = self.engine.describe([o], self.project.derived)[0]
            if d.get("is_valid") is False or d.get("is_solid") is False:
                add("error", "il solido non è valido o non è chiuso: la massa e le viste non sono affidabili")
            missing = [k for k in required if not a.get(k)]
            add("error" if missing else "ok", f"dati di produzione mancanti: {', '.join(missing)}" if missing else "dati di produzione presenti")
            mat = a.get("materiale")
            if mat and mat not in mats:
                add("warn", f"materiale «{mat}» senza densità in materials.yaml: massa non calcolabile")
            elif mat in mats and d.get("volume_mm3"):
                mass = d["volume_mm3"] * float(mats[mat]["density_kg_m3"]) * 1e-9
                add("ok", f"massa {mass:.2f} kg")
                m = re.search(r"circa\s+(\d+(?:[.,]\d+)?)\s*kg", a.get("descrizione", "") + " " + a.get("note_lavorazione", ""), re.I)
                if m and abs(float(m.group(1).replace(",", ".")) - mass) > 0.15 * mass:
                    add("warn", f"la descrizione dichiara circa {m.group(1)} kg ma il modello pesa {mass:.0f} kg: quale vale?")
            info = self.engine.plate_info([o], self.project.derived)[0]
            holes_txt = ""
            if info.get("plate"):
                declared = a.get("spessore_mm")
                real = info["thickness"]
                try:
                    if declared and abs(float(declared) - real) > max(0.3, 0.05 * float(declared)):
                        add("error", f"spessore dichiarato {declared} mm ma nel modello è {real:.1f} mm: quale vale?")
                    elif declared:
                        add("ok", f"spessore {declared} mm coerente col modello ({real:.1f} mm)")
                except ValueError:
                    add("warn", f"spessore «{declared}» non numerico")
                look, up = self._view_vectors(info["normal"])
                geom = self.engine.view([o], self.project.derived, look, up, False)
                res = holelib.analyze([pl.points for pl in geom.lines.get("visible", [])])
                holes_txt = holelib.summary(res["holes"])
                add("ok", f"lamiera {res['size'][0]:g}×{res['size'][1]:g} mm, fori: {holes_txt}" if res["size"] else "lamiera")
                for w in res["warnings"]:
                    add("warn", w)
                free = [h for h in res["holes"] if h["kind"] == "free"]
                if free:
                    add("warn", f"{len(free)} aperture di forma libera: in tavola solo ingombro e posizione, aggiungi un dettaglio")
                for w in holelib.check_declared(f"{a.get('descrizione', '')}. {a.get('note_lavorazione', '')}", res):
                    add("error", w)
            else:
                add("warn", "non è una lamiera piana: la tavola avrà tre viste e solo le quote d'ingombro, senza tabella fori")
            if not a.get("note_lavorazione"):
                add("warn", "nessuna nota di lavorazione (taglio, saldatura, trattamento) da stampare sulla tavola")
            dflt = self.project.manifest.defaults
            if not dflt.get("autore") or not dflt.get("commessa"):
                add("warn", "autore e/o commessa non impostati: compariranno vuoti nel cartiglio (set_sheet_defaults)")
            out.append({"id": oid, "name": o.name, "codice": a.get("codice_pezzo", ""), "revisione": a.get("revisione", ""),
                        "ready": not any(c["level"] == "error" for c in checks), "holes": holes_txt, "checks": checks})
        return {"parts": out, "ready": all(p["ready"] for p in out)}
