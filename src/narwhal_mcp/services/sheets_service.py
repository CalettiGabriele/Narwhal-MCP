"""Tavola: layout, viste in scala, annotazione, distinta, anteprima, export, pacchetto di produzione."""

import hashlib
import io
import json
import re
from datetime import date, datetime
from pathlib import Path

from ..config import load_yaml
from ..config import sheets as sheetcfg
from ..domain.drawing import PlacedView, Sheet
from ..drawing.compose import compose_sheet, view_size
from ..io.writers import SCENE_WRITERS, TABLE_WRITERS, write_scene
from ..io.writers.png import render_png
from . import bom as bomsvc
from . import conventions as conv
from .core import NarwhalError
from .project import ProjectError, inside, now

SCENE_FORMATS = tuple(SCENE_WRITERS)
TABLE_FORMATS = ("csv", "xlsx", "json")
BOM_NOTES_MAX = 3
STANDARD_VIEWS = ("top", "front", "right")


def _refs_payload(refs) -> dict:
    return {"axis": refs.axis, "ordinate": refs.ordinate.model_dump(), "centerline": refs.centerline,
            "ponti": [[n, z] for n, z in sorted(refs.ponti.items())]}


class SheetMixin:
    # --- creazione ---------------------------------------------------------------------------------------------------
    def create_sheet(self, selection_id: str, titolo: str, codice_tavola: str, format: str = "A3", commessa: str = "",
                     revisione: str = "0", autore: str = "", template: str | None = None) -> Sheet:
        sel = self.require_selection(selection_id)
        defaults = self.project.manifest.defaults
        autore, commessa = autore or defaults.get("autore", "") or self._system_author(), commessa or defaults.get("commessa", "")
        try:
            tpl_name, spec, tpl = sheetcfg.resolve_layout(template, format, self.project.root)
        except sheetcfg.SheetConfigError as exc:
            raise NarwhalError(str(exc)) from exc
        sources = sorted({self.project.objects()[i].source_id for i in sel.object_ids})
        names = {s.id: Path(s.original_path).name for s in self.project.manifest.sources}
        values = {
            "titolo": titolo, "codice_tavola": codice_tavola, "commessa": commessa, "data": date.today().isoformat(),
            "revisione": revisione, "autore": autore, "file_sorgente": ", ".join(names.get(s, s) for s in sources) or "—",
            "criterio_selezione": (sel.criteria if sel.label == titolo and sel.criteria else
                                   sel.label + (f": {sel.criteria}" if sel.criteria else "")),
        }
        order = [f for f in (tpl.get("title_block_fields") or list(values)) if f != "stato"]
        sheet = Sheet(id=self.project.new_id("T", codice_tavola), template=tpl_name, format=format,
                      page={"width": float(spec["width"]), "height": float(spec["height"])}, margin=float(spec["margin"]),
                      strip_width=float(spec["strip_width"]), title_block_height=float(spec["title_block_height"]),
                      fields={f: values.get(f, "") for f in order}, selection_id=selection_id)
        u = sheet.usable()
        sheet.shelf = {"x": u[0], "y_top": u[3], "row_h": 0.0}
        self.project.save_sheet(sheet)
        return sheet

    @staticmethod
    def _system_author() -> str:
        """Nome dell'utente dal sistema (solo per il cartiglio in bozza), se disponibile."""
        import os

        if os.environ.get("NARWHAL_AUTHOR"):
            return os.environ["NARWHAL_AUTHOR"]
        try:
            import pwd

            return pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].strip()
        except Exception:   # noqa: BLE001  (Windows: modulo pwd assente)
            return ""

    # --- viste in scala ----------------------------------------------------------------------------------------------
    def _place(self, sheet: Sheet, item_id: str, scale: int, position=None) -> PlacedView:
        allowed = sheetcfg.allowed_scales(self.project.root)
        if allowed and scale not in allowed:
            raise NarwhalError(f"Scala 1:{scale} non ammessa. Scale standard: " + ", ".join(f"1:{s}" for s in allowed))
        item = self.project.drawing(item_id)
        bb = item.geometry.bbox()
        if bb is None:
            raise NarwhalError(f"{item_id} non contiene geometria")
        pw, ph = view_size(bb, scale)
        ux0, uy0, ux1, uy1 = sheet.usable()
        if position:
            x, ytop = position[0] - pw / 2.0, position[1] + ph / 2.0
        else:
            x, ytop, row_h = sheet.shelf["x"], sheet.shelf["y_top"], sheet.shelf["row_h"]
            if x + pw > ux1:   # nuova riga
                ytop -= row_h
                x, row_h = ux0, 0.0
            if x + pw > ux1 or ytop - ph < uy0:
                fits = [f"1:{sc}" for sc in sorted(allowed) if sc > scale and view_size(bb, sc)[0] <= ux1 - ux0 and view_size(bb, sc)[1] <= uy1 - uy0]
                raise NarwhalError(f"1:{scale} non entra nell'area utile (servono {pw:.0f} × {ph:.0f} mm). "
                                   + (f"Scale che entrano: {', '.join(fits)} (oppure un formato maggiore)." if fits else "Serve un formato maggiore."))
            sheet.shelf = {"x": x + pw + 4.0, "y_top": ytop, "row_h": max(row_h, ph + 4.0)}
        placed = PlacedView(item_id=item_id, scale=float(scale), rect=[x, ytop - ph, x + pw, ytop],
                            caption=f"{item.label} · 1:{scale}")
        sheet.placed.append(placed)
        return placed

    def place_view(self, sheet_id: str, item_id: str, scale: int | None = None, position: list[float] | None = None) -> dict:
        """Inserisce la vista. Senza scala, o se quella chiesta non entra, usa la più grande tra le scale ammesse che entra."""
        sheet = self.project.sheet(sheet_id)
        allowed = sorted(sheetcfg.allowed_scales(self.project.root))
        candidates = [scale] if (scale and not allowed) else [s_ for s_ in allowed if scale is None or s_ >= scale]
        if scale and allowed and scale not in allowed:
            raise NarwhalError(f"Scala 1:{scale} non ammessa. Scale standard: " + ", ".join(f"1:{s_}" for s_ in allowed))
        last: NarwhalError | None = None
        for sc in candidates:
            snapshot = (list(sheet.placed), dict(sheet.shelf))
            try:
                placed = self._place(sheet, item_id, sc, position)
            except NarwhalError as exc:
                sheet.placed, sheet.shelf = snapshot
                last = exc
                continue
            self.project.save_sheet(sheet)
            out = {"sheet_id": sheet_id, **placed.model_dump(), "scale_used": f"1:{sc}"}
            if scale and sc != scale:
                out["note"] = f"1:{scale} non entrava: usata 1:{sc}, la più grande che entra."
            return out
        raise last or NarwhalError("Nessuna scala disponibile")

    # --- composizione ------------------------------------------------------------------------------------------------
    def _ensure_context(self, sheet: Sheet) -> None:
        """Qualunque strumento abbia creato la tavola, un pezzo piatto riceve vista principale con tabella fori e note di lavorazione."""
        if sheet.context_done:
            return
        sheet.context_done = True
        try:
            sel = self.project.require_selection(sheet.selection_id)
        except ProjectError:
            return
        ids = [i for i in sel.object_ids if i in self.project.objects()]
        if not ids or len(ids) > 3:
            return
        _o, attrs = self._attrs()
        if not sheet.part_notes:
            sheet.part_notes = self._part_notes(ids, attrs, {})
        if not sheet.principal and len(ids) == 1:
            info = self.engine.plate_info(self.project.get_objects(ids), self.project.derived)[0]
            if info.get("plate"):
                n = info["normal"]
                for pv in sheet.placed:
                    it = self.project.drawing(pv.item_id)
                    look = it.geometry.look
                    if it.kind == "view" and look and abs(sum(a * b for a, b in zip(look, n))) > 0.9995 * (sum(c * c for c in look) ** 0.5):
                        sheet.principal = [pv.item_id]
                        break

    def sheet_warnings(self, sheet: Sheet) -> list[str]:
        """Cose da riferire all'utente prima di consegnare la tavola in officina."""
        out: list[str] = []
        if not sheet.fields.get("autore"):
            out.append("Autore mancante nel cartiglio: chiedilo all'utente e salvalo con set_sheet_defaults")
        if not sheet.fields.get("commessa"):
            out.append("Commessa mancante nel cartiglio: chiedila all'utente e salvala con set_sheet_defaults")
        if sheet.principal:
            from ..drawing import holes as holelib

            try:
                sel = self.project.require_selection(sheet.selection_id)
                _o, attrs = self._attrs()
                a = attrs.get(sel.object_ids[0], {})
                it = self.project.drawing(sheet.principal[0])
                res = holelib.analyze([pl.points for pl in it.geometry.lines.get("visible", [])])
                out += holelib.check_declared(f"{a.get('descrizione', '')}. {a.get('note_lavorazione', '')}", res)
            except ProjectError:
                pass
        return out

    def _compose(self, sheet: Sheet):
        self._ensure_context(sheet)
        p = self.project
        items = {pv.item_id: p.drawing(pv.item_id) for pv in sheet.placed}
        objs, attrs = self._attrs()
        cfg = sheetcfg.load_templates(p.root)
        tpl = (cfg.get("templates") or {}).get(sheet.template, {})
        return compose_sheet(sheet, items, rules=sheetcfg.load_annotation_rules(p.root), refs=_refs_payload(self.references()),
                             attrs=attrs, bom_rows=sheet.bom_rows if sheet.bom else None,
                             bom_columns=tpl.get("bom_columns"), bozza_footer=cfg.get("bozza_footer", "BOZZA"),
                             layers={i: o.layer for i, o in objs.items()})

    def annotate_sheet(self, sheet_id: str, rules: list[str] | None = None) -> dict:
        rules = rules or ["retini", "etichette", "quote"]
        bad = [r for r in rules if r not in ("retini", "etichette", "quote")]
        if bad:
            raise NarwhalError(f"Regole sconosciute: {bad} (retini, etichette, quote)")
        sheet = self.project.sheet(sheet_id)
        sheet.annotations = list(rules)
        _scene, report = self._compose(sheet)
        sheet.dim_notes = report["notes"]
        self.project.save_sheet(sheet)
        report["warnings"] = self.sheet_warnings(sheet)
        skipped = [{"item_id": pv.item_id, "reason": "retini ed etichette solo per le sezioni"} for pv in sheet.placed
                   if self.project.drawing(pv.item_id).kind != "section" and ("retini" in rules or "etichette" in rules)]
        return {"sheet_id": sheet_id, **report, "skipped": skipped}

    def build_bom(self, selection_id: str, sheet_id: str | None = None) -> dict:
        sel = self.require_selection(selection_id)
        p = self.project
        objs = p.get_objects(sel.object_ids)
        _o, attrs = self._attrs()
        details = {d["id"]: d for d in self.engine.describe(objs, p.derived)}
        mats = load_yaml("materials.yaml", p.root).get("materials", {})
        rows, warnings, total = bomsvc.build_bom_rows(objs, attrs, details, mats)
        drawn = None
        if sheet_id:
            sheet = p.sheet(sheet_id)
            notes = warnings[:BOM_NOTES_MAX]
            if len(warnings) > BOM_NOTES_MAX:
                notes.append(f"…e altri {len(warnings) - BOM_NOTES_MAX} avvisi sui dati")
            if total is not None:
                notes.append(f"Massa totale: {total:.2f} kg")
            sheet.bom, sheet.bom_rows, sheet.bom_notes = True, rows, notes
            p.save_sheet(sheet)
            drawn = {"sheet_id": sheet_id, "rows": len(rows)}
        return {"rows": rows, "warnings": warnings, "total_mass_kg": total, "drawn": drawn}

    # --- anteprima ed export -----------------------------------------------------------------------------------------
    def preview_sheet(self, sheet_id: str) -> tuple[bytes, dict]:
        sheet = self.project.sheet(sheet_id)
        scene, report = self._compose(sheet)
        buf = io.BytesIO()
        render_png(scene, dpi=100.0, max_px=2000).save(buf, format="PNG")
        return buf.getvalue(), {"sheet_id": sheet_id, "status": sheet.status, "views": [pv.caption for pv in sheet.placed],
                                "annotations": sheet.annotations, **report}

    def _export_dir(self, folder: str | None, default: str) -> Path:
        """Le esportazioni stanno SEMPRE dentro <progetto>/exports/: `folder` è un nome, non un percorso."""
        name = folder or default
        if re.search(r"[\\/]|^\.\.?$", name):
            raise NarwhalError("folder deve essere un nome semplice (le esportazioni stanno dentro la cartella progetto)")
        d = self.project.path("exports", sheetcfg.safe_filename(name))
        d.mkdir(parents=True, exist_ok=True)
        return d

    @staticmethod
    def _unique(folder: Path, base: str, ext: str, overwrite: bool) -> Path:
        path = folder / f"{base}.{ext}"
        n = 2
        while not overwrite and path.exists():
            path = folder / f"{base}-{n}.{ext}"
            n += 1
        return path

    def _write_sheet_files(self, sheet: Sheet, formats: list[str], folder: Path, overwrite: bool) -> list[str]:
        cfg = sheetcfg.load_templates(self.project.root)
        base = sheetcfg.safe_filename(sheetcfg.format_fields(cfg.get("filename") or "{codice_tavola}_rev{revisione}", sheet.fields))
        scene, _ = self._compose(sheet)
        files = []
        for fmt in formats:
            path = inside(self.project.root, self._unique(folder, base, fmt, overwrite))
            if fmt in SCENE_WRITERS:
                write_scene(scene, fmt, path, sheet.fields.get("titolo", ""))
            elif fmt in TABLE_WRITERS:
                if not sheet.bom_rows:
                    raise NarwhalError("Nessuna distinta sulla tavola: esegui build_bom con sheet_id prima di esportare CSV/XLSX/JSON")
                cols = ["codice", "descrizione", "spessore_mm", "materiale", "qta", "massa_kg"]
                if fmt == "json":
                    TABLE_WRITERS[fmt]({"stato": sheet.status, "tavola": sheet.id, "distinta": sheet.bom_rows}, path)
                else:
                    TABLE_WRITERS[fmt](sheet.bom_rows, path, cols)
            else:
                raise NarwhalError(f"Formato non supportato: {fmt} (tavola: {', '.join(SCENE_FORMATS)}; distinta: {', '.join(TABLE_FORMATS)})")
            files.append(str(path.relative_to(self.project.root)))
        return files

    @staticmethod
    def downloads_dir() -> Path:
        import os

        return Path(os.environ.get("NARWHAL_DOWNLOADS") or Path.home() / "Downloads" / "Narwhal").expanduser()

    def deliver(self, rels: list[str]) -> dict:
        """Copia i file esportati nella cartella Download di Narwhal (il progetto è in una cartella poco visibile)."""
        import shutil

        dest = self.downloads_dir()
        dest.mkdir(parents=True, exist_ok=True)
        names = []
        for rel in rels:
            src = self.project.root / rel
            if not src.is_file():
                continue
            target, n = dest / src.name, 2
            while target.exists():
                target = dest / f"{src.stem}-{n}{src.suffix}"
                n += 1
            shutil.copy2(src, target)
            names.append(str(target))
        return {"folder": str(dest), "files": names}

    def export_sheet(self, sheet_id: str, formats: list[str] | None = None, folder: str | None = None, overwrite: bool = False,
                     deliver: bool = True) -> dict:
        sheet = self.project.sheet(sheet_id)
        files = self._write_sheet_files(sheet, formats or ["pdf"], self._export_dir(folder, sheet.id), overwrite)
        sheet.exported = True
        self.project.save_sheet(sheet)
        out = {"sheet_id": sheet_id, "status": sheet.status, "files": files, "warnings": self.sheet_warnings(sheet),
               "note": "Documento in stato BOZZA: va verificato e approvato da una persona prima della produzione."}
        if deliver:
            out["delivered"] = self.deliver(files)
        return out

    def export_model(self, fmt: str, selection_id: str | None = None, object_ids: list[str] | None = None,
                     folder: str | None = None, overwrite: bool = False) -> dict:
        ids = self._targets(object_ids, selection_id)
        objs = self.project.get_objects(ids)
        parts = self.project.parts()
        # gli attributi effettivi (file + scheda parte) viaggiano con gli oggetti: servono al 3DM (user text)
        objs = [o.model_copy(update={"attributes": self.project.effective_attributes(o, parts)}) for o in objs]
        d = self._export_dir(folder, "modelli")
        path = inside(self.project.root, self._unique(d, f"modello-{ids[0][-8:]}" if len(ids) == 1 else "modello", fmt.lower(), overwrite))
        try:
            res = self.engine.export_model(objs, self.project.derived, fmt, path)
        except ValueError as exc:
            raise NarwhalError(str(exc)) from exc
        return {"files": [str(Path(f).relative_to(self.project.root)) for f in res["files"]], "warnings": res["warnings"]}

    # --- pacchetto di produzione -------------------------------------------------------------------------------------
    def export_package(self, selection_id: str, format: str = "A3", template: str | None = None, formats: list[str] | None = None,
                       folder: str | None = None, author: str = "", commessa: str = "") -> dict:
        formats = formats or ["pdf", "dxf"]
        sel = self.require_selection(selection_id)
        p = self.project
        objs, attrs = self._attrs()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        pkg = self._export_dir(folder, f"pacchetto-{stamp}")
        scales = sorted(sheetcfg.allowed_scales(p.root))
        warnings: list[str] = []
        parts_out = []
        for oid in sel.object_ids:
            o = objs[oid]
            a = attrs[oid]
            code = a.get("codice_pezzo") or o.name or oid
            sub = self.confirm_selection([oid], label=code, criteria=f"pacchetto di produzione da {selection_id}")
            pdir = pkg / sheetcfg.safe_filename(code)
            pdir.mkdir(parents=True, exist_ok=True)
            item_ids = [self.make_view(sub.selection_id, d, True)["item_id"] for d in STANDARD_VIEWS]
            sheet = None
            for scale in scales:   # la scala più grande (denominatore più piccolo) in cui entrano tutte le viste
                sheet = self.create_sheet(sub.selection_id, o.name or code, code, format, commessa, str(p.manifest.current_revision), author, template)
                try:
                    for it in item_ids:
                        self._place(sheet, it, scale)
                    break
                except NarwhalError:   # scarta la tavola provvisoria
                    (p.root / "sheets" / f"{sheet.id}.json").unlink(missing_ok=True)
                    sheet = None
            if sheet is None:
                warnings.append(f"{code}: le tre viste non entrano in nessuna scala standard su {format}: usa un formato maggiore")
                continue
            sheet.annotations = ["quote"]
            self.project.save_sheet(sheet)
            bom = self.build_bom(sub.selection_id, sheet.id)
            sheet = p.sheet(sheet.id)
            files = self._write_sheet_files(sheet, formats + ["csv", "xlsx"], pdir, True)
            sheet.exported = True
            p.save_sheet(sheet)
            detail = self.engine.describe([o], p.derived)[0]
            problems = [g.model_dump() for g in self._part_problems(o, a)]
            part = p.parts().get(oid)
            report = {
                "stato_documento": "BOZZA", "generato": now(), "codice": code, "oggetto": oid, "fedelta": o.fidelity.value,
                "scala": f"1:{int(sheet.placed[0].scale)}", "tavola": sheet.id, "viste": [pv.caption for pv in sheet.placed],
                "verifica": {"geometria_valida": detail.get("is_valid"), "solido": detail.get("is_solid"),
                             "volume_mm3": detail.get("volume_mm3"), "baricentro": detail.get("centroid"),
                             "massa_kg": bom["rows"][0]["massa_kg"] if bom["rows"] else None, "avvisi_distinta": bom["warnings"]},
                "convenzioni": problems, "quote": "solo ingombro; quote di posizione e di dettaglio da aggiungere a mano",
                "revisione": {"progetto": p.manifest.current_revision, "scheda_parte": part.revision if part else 0,
                              "stato_parte": part.status if part else "bozza"},
                "nota": "Documento in stato BOZZA: va verificato e approvato da una persona prima della produzione.",
            }
            rep_path = inside(p.root, pdir / "rapporto.json")
            rep_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
            files.append(str(rep_path.relative_to(p.root)))
            parts_out.append({"codice": code, "cartella": str(pdir.relative_to(p.root)), "files": files, "scala": report["scala"]})
        manifest = {"stato": "BOZZA", "generato": now(), "progetto": p.manifest.name, "revisione_progetto": p.manifest.current_revision,
                    "selezione": selection_id, "motore": self.engine.name, "parti": parts_out, "avvisi": warnings,
                    "file": {f: hashlib.sha256((p.root / f).read_bytes()).hexdigest() for part in parts_out for f in part["files"]}}
        (pkg / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        import shutil

        dest = self.downloads_dir() / pkg.name
        shutil.copytree(pkg, dest, dirs_exist_ok=True)
        return {"package": str(pkg.relative_to(p.root)), "parts": parts_out, "warnings": warnings, "status": "BOZZA",
                "manifest": str((pkg / "manifest.json").relative_to(p.root)), "delivered": {"folder": str(dest)}}

    def _part_problems(self, o, a) -> list:
        rep = conv.check([{"id": o.id, "layer": o.layer, "name": o.name, "type": o.type, "user_text": a}], [o.layer],
                         load_yaml("conventions.yaml", self.project.root))
        return rep.groups
