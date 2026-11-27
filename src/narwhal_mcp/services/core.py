"""Servizio principale: progetto, import, ispezione, ricerca, selezione, dati di parte.

Sincrono (il lavoro pesante è nel sottoprocesso del motore); il server lo chiama in un thread.
"""

import csv
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

from ..config import home, load_yaml
from ..domain.models import Part, Selection, SourceInfo
from ..domain.references import ReferencesError, ShipReferences, load_references, merge_boxes
from ..engines import get_engine
from ..ports import GeometryEngine
from . import conventions as conv
from .project import Project, ProjectError, now

MAX_FILE_MB = int(os.environ.get("NARWHAL_MAX_FILE_MB", "500"))
CANONICAL_STATUS = ("bozza", "verificato", "approvato")


class NarwhalError(Exception):
    """Errore atteso, con messaggio per l'utente."""


def _contains(hay: str | None, needle: str) -> bool:
    return needle.lower() in (hay or "").lower()


def _overlaps(bb, box) -> bool:
    return not (bb[3] < box[0] or bb[0] > box[3] or bb[4] < box[1] or bb[1] > box[4] or bb[5] < box[2] or bb[2] > box[5])


class NarwhalCore:
    def __init__(self, engine: GeometryEngine | None = None, project: Project | None = None):
        self.engine = engine or get_engine()
        self._project = project

    # --- progetto ---------------------------------------------------------------------------------------------------
    @property
    def project(self) -> Project:
        if self._project is None:
            self._project = Project.open()   # progetto predefinito in NARWHAL_HOME
        return self._project

    def open_project(self, path: str | None = None, name: str | None = None, longitudinal: str | None = None) -> dict:
        self._project = Project.open(path, name)
        if longitudinal:
            if longitudinal not in ("x", "y"):
                raise NarwhalError("longitudinal deve essere 'x' o 'y'")
            self._project.manifest.axes.longitudinal = longitudinal
            self._project.save_manifest()
        return self.project_status()

    def references(self) -> ShipReferences:
        """Riferimenti nave. L'asse longitudinale è quello del progetto (open_project), non quello del file di configurazione."""
        return load_references(self.project.root).model_copy(update={"axis": self.project.manifest.axes.longitudinal})

    def engine_status(self) -> dict:
        st = self.engine.status()
        st["formats_in"] = sorted({e for r in self.engine.readers() for e in r.extensions})
        st["formats_out"] = ["pdf", "dxf", "svg", "png", "csv", "xlsx", "json", "step (export_model)", "iges (export_model)", "stl (export_model)", "obj (export_model)",
                         "ply (export_model)", "3mf (export_model)", "glb (export_model)", "3dm (export_model)"]
        st["fidelity"] = {"exact": "B-rep esatto", "mesh": "approssimato da mesh", "approx": "dedotto"}
        return st

    def project_status(self) -> dict:
        p = self.project
        objs = p.objects()
        fidelity: dict[str, int] = {}
        for o in objs.values():
            fidelity[o.fidelity.value] = fidelity.get(o.fidelity.value, 0) + 1
        return {
            "name": p.manifest.name, "root": str(p.root), "units": p.manifest.units, "axes": p.manifest.axes.model_dump(),
            "current_revision": p.manifest.current_revision,
            "sources": [{"id": s.id, "file": Path(s.original_path).name, "format": s.format, "objects": s.object_count,
                         "sha256": s.sha256[:12], "warnings": len(s.warnings)} for s in p.manifest.sources],
            "objects": len(objs), "fidelity": fidelity, "selections": len(p.selections()),
            "drawings": len(list((p.root / "drawings").glob("*.json"))), "sheets": len(list((p.root / "sheets").glob("*.json"))),
            "engine": self.engine.name,
        }

    # --- import -----------------------------------------------------------------------------------------------------
    # --- ricerca file e import da contenuto ---------------------------------------------------------------------------
    @staticmethod
    def inbox_dir() -> Path:
        d = Path(os.environ["NARWHAL_INBOX"]).expanduser() if os.environ.get("NARWHAL_INBOX") else home() / "inbox"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def search_dirs(self) -> list[Path]:
        h = Path.home()
        return [self.inbox_dir(), h / "Downloads", h / "Desktop", h / "Documents"]

    def resolve_input(self, path: str) -> Path:
        """Percorso esistente oppure solo il nome del file: cerca in inbox, Download, Desktop, Documenti (più recente)."""
        p = Path(path).expanduser()
        if p.is_file():
            return p
        name = p.name
        if str(path).startswith(("/mnt/", "/sessions/", "/tmp/outputs", "/home/claude")):
            raise NarwhalError(
                f"{path} è un percorso dell'ambiente di Claude (allegato della chat), non del computer dell'utente: il server non può "
                "leggerlo. Non ritentare con questo percorso: leggi il contenuto del file e passalo con import_model_content "
                f"(filename={name!r}, encoding 'text' per STEP/DXF/OBJ, 'base64' per 3DM/STL), oppure analyze_model con content.")
        found: list[Path] = []
        for d in self.search_dirs():
            if not d.is_dir():
                continue
            try:
                found += [f for f in d.rglob(name) if f.is_file() and len(f.relative_to(d).parts) <= 3]
            except OSError:
                continue
        if found:
            return max(found, key=lambda f: f.stat().st_mtime)
        places = ", ".join(str(d) for d in self.search_dirs())
        raise NarwhalError(
            f"File non trovato: {path}. Cercato anche per nome in: {places}. Se il file è un allegato della chat il server "
            f"non lo vede: copialo in {self.inbox_dir()} e usa solo il nome, oppure usa import_model_content per passarne il contenuto.")

    def list_inbox(self) -> dict:
        d = self.inbox_dir()
        files = [{"name": f.name, "size_kb": round(f.stat().st_size / 1024, 1)} for f in sorted(d.iterdir()) if f.is_file() and not f.name.startswith(".")]
        return {"inbox": str(d), "files": files}

    def import_model_content(self, filename: str, content: str, encoding: str = "text", part: int = 1, parts: int = 1,
                             units: str | None = None) -> dict:
        """Salva il contenuto passato in chat nella inbox (anche a pezzi) e lo importa quando è completo."""
        import base64
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).name) or "modello"
        if encoding not in ("text", "base64"):
            raise NarwhalError("encoding deve essere 'text' o 'base64'")
        if not 1 <= part <= parts:
            raise NarwhalError("part deve essere tra 1 e parts")
        data = base64.b64decode(content) if encoding == "base64" else content.encode("utf-8")
        inbox = self.inbox_dir()
        tmp = inbox / f".{safe}.partial"
        if part == 1 and tmp.exists():
            tmp.unlink()
        if part > 1 and not tmp.exists():
            raise NarwhalError("Pezzo fuori sequenza: inviare prima part=1")
        with tmp.open("ab") as f:
            f.write(data)
        if part < parts:
            return {"received_part": part, "of": parts, "bytes_so_far": tmp.stat().st_size, "next": "invia il pezzo successivo"}
        final = inbox / safe
        tmp.replace(final)
        r = self.import_model(str(final), units)
        r["saved_in_inbox"] = str(final)
        return r

    def import_model(self, path: str, units: str | None = None) -> dict:
        src_path = self.resolve_input(path)
        if src_path.stat().st_size > MAX_FILE_MB * 2**20:
            raise NarwhalError(f"File oltre il limite di {MAX_FILE_MB} MB (NARWHAL_MAX_FILE_MB)")
        name = src_path.name.lower()
        reader = next((r for r in self.engine.readers() for e in r.extensions if name.endswith(e)), None)
        if reader is None:
            supported = sorted({e for r in self.engine.readers() for e in r.extensions})
            raise NarwhalError(f"Formato non supportato: {src_path.suffix} (supportati: {', '.join(supported)}). "
                               "DWG: convertire prima in DXF con un convertitore esterno.")
        p = self.project
        sha = hashlib.sha256(src_path.read_bytes()).hexdigest()
        existing = next((s for s in p.manifest.sources if s.sha256 == sha), None)
        if existing:
            return {"already_imported": True, **self._source_summary(existing)}
        stem = re.sub(r"[^A-Za-z0-9_-]+", "-", src_path.stem).strip("-") or "modello"
        source_id = f"{stem}-{sha[:6]}"
        stored = p.path("sources", f"{source_id}-{src_path.name}")
        shutil.copy2(src_path, stored)   # copia immutabile: il file originale non viene mai modificato
        stored.chmod(0o444)
        result = reader.read(stored, p.derived / source_id, units)
        objs = p.objects()
        # stesso nome file, contenuto diverso = nuova versione del modello: sostituisce gli oggetti della precedente (il file
        # vecchio resta in sources/). Così le ricerche non trovano due paratie uguali.
        replaced = None
        old = next((x for x in p.manifest.sources if Path(x.original_path).name == src_path.name and x.sha256 != sha), None)
        if old is not None:
            gone = [i for i, o in objs.items() if o.source_id == old.id]
            for i in gone:
                del objs[i]
            replaced = {"source_id": old.id, "objects_removed": len(gone),
                        "note": f"Nuova versione di {src_path.name}: sostituisce i {len(gone)} oggetti della precedente "
                                "(il file vecchio resta in sources/). Le selezioni e le tavole già fatte restano com'erano."}
        for o in result.objects:
            objs[o.id] = o
        p.save_objects(objs)
        info = SourceInfo(id=source_id, original_path=str(src_path.resolve()), stored_as=str(stored.relative_to(p.root)), sha256=sha,
                          format=reader.format, units=result.units, import_units=units, imported_at=now(), object_count=len(result.objects),
                          warnings=result.warnings, health=result.health)
        p.manifest.sources.append(info)
        p.save_manifest()
        sidecar = self._find_sidecar(src_path)
        applied = None
        if sidecar:
            applied = self.import_metadata(str(sidecar), author="narwhal", note=f"Sidecar importato con {src_path.name}")
        p.record_revision("narwhal", f"Import {src_path.name}", {"import": source_id, "objects": len(result.objects)})
        return {"already_imported": False, **self._source_summary(info), "sidecar": applied, **({"replaced": replaced} if replaced else {})}

    @staticmethod
    def _find_sidecar(src: Path) -> Path | None:
        for c in (src.with_name(src.name + ".narwhal.json"), src.with_suffix(".narwhal.json")):
            if c.is_file():
                return c
        return None

    @staticmethod
    def _source_summary(s: SourceInfo) -> dict:
        return {"source_id": s.id, "format": s.format, "objects": s.object_count, "units": s.units, "sha256": s.sha256,
                "warnings": s.warnings, "health": s.health}

    # --- ispezione --------------------------------------------------------------------------------------------------
    def _attrs(self, objs=None) -> tuple[dict, dict]:
        p = self.project
        objs = objs if objs is not None else p.objects()
        parts = p.parts()
        return objs, {i: p.effective_attributes(o, parts) for i, o in objs.items()}

    def inspect_model(self) -> dict:
        objs, attrs = self._attrs()
        layers: dict[str, int] = {}
        types: dict[str, int] = {}
        keys: dict[str, int] = {}
        boxes = []
        for i, o in objs.items():
            layers[o.layer] = layers.get(o.layer, 0) + 1
            types[o.type] = types.get(o.type, 0) + 1
            for k in attrs[i]:
                keys[k] = keys.get(k, 0) + 1
            if o.bbox:
                boxes.append(o.bbox)
        bbox = [min(b[i] for b in boxes) if i < 3 else max(b[i] for b in boxes) for i in range(6)] if boxes else None
        return {"object_count": len(objs), "layers": [{"path": k, "objects": v} for k, v in sorted(layers.items())],
                "types": types, "user_text_keys": keys, "bbox": bbox}

    def check_conventions(self) -> dict:
        objs, attrs = self._attrs()
        rows = [{"id": i, "layer": o.layer, "name": o.name, "type": o.type, "user_text": attrs[i]} for i, o in objs.items()]
        layers = sorted({o.layer for o in objs.values()})
        return conv.check(rows, layers, load_yaml("conventions.yaml", self.project.root)).model_dump()

    def _object_row(self, o, attrs, refs: ShipReferences) -> dict:
        row = {"id": o.id, "layer": o.layer, "name": o.name, "type": o.type, "user_text": attrs, "bbox": o.bbox,
               "fidelity": o.fidelity.value}
        try:
            rng = refs.ordinate_range(o.bbox)
        except ReferencesError:
            rng = None
        if rng:
            row["ordinate_da"], row["ordinate_a"] = rng
        return row

    def find_objects(self, *, layer=None, name=None, user_text=None, object_type=None, ordinata_da=None, ordinata_a=None,
                     ponte_da=None, ponte_a=None, bbox=None, limit=200) -> dict:
        refs = self.references()
        try:
            ref_box = refs.box(ordinata_da, ordinata_a, ponte_da, ponte_a)
        except ReferencesError as exc:
            raise NarwhalError(str(exc)) from exc
        box = merge_boxes(ref_box, bbox)
        objs, attrs = self._attrs()
        out, truncated = [], False
        for i, o in objs.items():
            if layer and not _contains(o.layer, layer):
                continue
            if name and not _contains(o.name, name):
                continue
            if object_type and o.type.lower() != object_type.lower():
                continue
            if user_text and any(not _contains(attrs[i].get(k), v) for k, v in user_text.items()):
                continue
            if box and (o.bbox is None or not _overlaps(o.bbox, box)):
                continue
            if len(out) >= limit:
                truncated = True
                break
            out.append(self._object_row(o, attrs[i], refs))
        return {"objects": out, "count": len(out), "truncated": truncated}

    def describe_objects(self, ids: list[str]) -> dict:
        p = self.project
        objs = p.get_objects(ids)
        parts = p.parts()
        details = {d["id"]: d for d in self.engine.describe(objs, p.derived)}
        mats = load_yaml("materials.yaml", p.root).get("materials", {})
        refs = self.references()
        out = []
        for o in objs:
            attrs = p.effective_attributes(o, parts)
            d = dict(details[o.id])
            geometry = {k: v for k, v in d.items() if k not in ("id", "kind", "fidelity")}
            dens = (mats.get(attrs.get("materiale", "")) or {}).get("density_kg_m3")
            if dens and d.get("volume_mm3"):
                geometry["mass_kg"] = round(d["volume_mm3"] * 1e-9 * dens, 4)
            row = self._object_row(o, attrs, refs)
            row["geometry"] = geometry
            part = parts.get(o.id)
            row["part"] = part.model_dump(mode="json") if part else None
            out.append(row)
        return {"objects": out}

    # --- selezione --------------------------------------------------------------------------------------------------
    def confirm_selection(self, ids: list[str], label: str, criteria: str = "", keep: list[bool] | None = None) -> Selection:
        if keep is not None:
            if len(keep) != len(ids):
                raise NarwhalError("keep deve avere la stessa lunghezza di ids")
            ids = [i for i, k in zip(ids, keep) if k]
            if not ids:
                raise NarwhalError("Nessun oggetto selezionato")
        self.project.get_objects(ids)   # verifica che esistano tutti
        label = label.strip() or "Selezione"
        sel = Selection(selection_id="sel-" + hashlib.sha1(f"{now()}{ids}".encode()).hexdigest()[:8], label=label, criteria=criteria,
                        object_ids=list(dict.fromkeys(ids)), confirmed_at=now())
        self.project.save_selection(sel)
        return sel

    def list_selections(self) -> list[Selection]:
        return list(self.project.selections().values())

    def require_selection(self, selection_id: str) -> Selection:
        try:
            return self.project.require_selection(selection_id)
        except ProjectError as exc:
            raise NarwhalError(str(exc)) from exc

    # --- dati di parte ----------------------------------------------------------------------------------------------
    def _targets(self, object_ids: list[str] | None, selection_id: str | None) -> list[str]:
        if selection_id:
            return self.require_selection(selection_id).object_ids
        if object_ids:
            self.project.get_objects(object_ids)
            return object_ids
        raise NarwhalError("Indica object_ids oppure selection_id")

    def set_part_properties(self, *, properties: dict[str, str] | None = None, status: str | None = None,
                            object_ids: list[str] | None = None, selection_id: str | None = None,
                            author: str = "", note: str = "") -> dict:
        if status is not None and status not in CANONICAL_STATUS:
            raise NarwhalError(f"Stato non valido: {status} (ammessi: {', '.join(CANONICAL_STATUS)})")
        if not properties and status is None:
            raise NarwhalError("Niente da modificare: indica properties e/o status")
        ids = self._targets(object_ids, selection_id)
        p = self.project
        parts = p.parts()
        changes: dict = {}
        for i in ids:
            part = parts.get(i) or Part(object_id=i)
            before = {"properties": dict(part.properties), "status": part.status}
            part.properties.update({str(k): str(v) for k, v in (properties or {}).items()})
            if status:
                part.status = status
            if before != {"properties": part.properties, "status": part.status}:
                part.revision = p.manifest.current_revision + 1
                changes[i] = {"da": before, "a": {"properties": dict(part.properties), "status": part.status}}
            parts[i] = part
        if not changes:
            return {"changed": 0, "revision": p.manifest.current_revision}
        p.save_parts(parts)
        rev = p.record_revision(author, note or "Modifica scheda parte", changes)
        return {"changed": len(changes), "revision": rev.number, "objects": list(changes)}

    def import_metadata(self, path: str, author: str = "", note: str = "") -> dict:
        """JSON {chiave: {attributo: valore}} oppure CSV con colonna chiave (id | name | codice_pezzo)."""
        f = Path(path).expanduser()
        if not f.is_file():
            raise NarwhalError(f"File non trovato: {path}")
        if f.stat().st_size > 50 * 2**20:
            raise NarwhalError("File di metadati troppo grande (>50 MB)")
        if f.suffix.lower() == ".csv":
            with f.open(newline="", encoding="utf-8-sig") as fh:
                rows = list(csv.DictReader(fh))
            keycol = next((c for c in ("id", "name", "nome", "codice_pezzo") if rows and c in rows[0]), None)
            if keycol is None:
                raise NarwhalError("CSV: serve una colonna id, name o codice_pezzo")
            mapping = {r[keycol]: {k: v for k, v in r.items() if k != keycol and v not in (None, "")} for r in rows if r.get(keycol)}
        else:
            data = json.loads(f.read_text(encoding="utf-8"))
            mapping = data.get("objects", data) if isinstance(data, dict) else {}
            if not isinstance(mapping, dict):
                raise NarwhalError("JSON: atteso un oggetto {chiave: {attributo: valore}}")
        objs, attrs = self._attrs()
        applied, unmatched = 0, []
        p = self.project
        parts = p.parts()
        changes: dict = {}
        for key, props in mapping.items():
            hits = [i for i, o in objs.items() if key in (i, o.name) or attrs[i].get("codice_pezzo") == key]
            if not hits:
                unmatched.append(key)
                continue
            for i in hits:
                part = parts.get(i) or Part(object_id=i)
                before = dict(part.properties)
                part.properties.update({str(k): str(v) for k, v in props.items()})
                if before != part.properties:
                    part.revision = p.manifest.current_revision + 1
                    changes[i] = {"da": before, "a": dict(part.properties)}
                parts[i] = part
                applied += 1
        if changes:
            p.save_parts(parts)
            p.record_revision(author, note or f"Metadati importati da {f.name}", changes)
        return {"matched_objects": applied, "changed": len(changes), "unmatched_keys": unmatched}
