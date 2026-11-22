"""Cartella progetto (piano §5): manifest, sorgenti immutabili, oggetti normalizzati, schede parti, selezioni, disegni, tavole.

Tutto ciò che Narwhal scrive sta qui dentro; ogni percorso passa dal controllo `inside`.
"""

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from ..config import home
from ..domain.drawing import DrawingItem, Sheet
from ..domain.models import ModelObject, Part, ProjectManifest, Revision, Selection

T = TypeVar("T", bound=BaseModel)
SUBDIRS = ("sources", "derived", "drawings", "sheets", "exports", "reports", "revisions")
MANIFEST = "narwhal.project.json"


class ProjectError(Exception):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def inside(root: Path, path: Path) -> Path:
    """Garantisce che `path` stia dentro `root` (niente scritture fuori dalla cartella progetto)."""
    root_r, path_r = root.resolve(), path.resolve()
    if root_r != path_r and root_r not in path_r.parents:
        raise ProjectError(f"Percorso fuori dalla cartella progetto: {path}")
    return path_r


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _read_json(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


class Project:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.manifest = ProjectManifest(**_read_json(self.root / MANIFEST, {"name": self.root.name}))

    # --- apertura ---------------------------------------------------------------------------------------------------
    @classmethod
    def open(cls, path: str | Path | None = None, name: str | None = None) -> "Project":
        """Apre (o crea) un progetto. Senza percorso usa `<NARWHAL_HOME>/projects/<name|default>`."""
        root = Path(path).expanduser() if path else home() / "projects" / (name or "default")
        root.mkdir(parents=True, exist_ok=True)
        p = cls(root)
        for d in SUBDIRS:
            (p.root / d).mkdir(exist_ok=True)
        if not (p.root / MANIFEST).is_file():
            p.manifest = ProjectManifest(name=name or root.name)
            p.save_manifest()
        return p

    def save_manifest(self) -> None:
        _write_json(self.root / MANIFEST, self.manifest.model_dump(mode="json"))

    def path(self, *parts: str) -> Path:
        return inside(self.root, self.root.joinpath(*parts))

    @property
    def derived(self) -> Path:
        return self.root / "derived"

    # --- oggetti ----------------------------------------------------------------------------------------------------
    def objects(self) -> dict[str, ModelObject]:
        return {o["id"]: ModelObject(**o) for o in _read_json(self.root / "derived" / "objects.json", [])}

    def save_objects(self, objs: dict[str, ModelObject]) -> None:
        _write_json(self.root / "derived" / "objects.json", [o.model_dump(mode="json") for o in objs.values()])

    def get_objects(self, ids: list[str]) -> list[ModelObject]:
        known = self.objects()
        missing = [i for i in ids if i not in known]
        if missing:
            raise ProjectError("Oggetti non trovati: " + ", ".join(missing))
        return [known[i] for i in ids]

    # --- schede parti -----------------------------------------------------------------------------------------------
    def parts(self) -> dict[str, Part]:
        return {k: Part(**v) for k, v in _read_json(self.root / "parts.json", {}).items()}

    def save_parts(self, parts: dict[str, Part]) -> None:
        _write_json(self.root / "parts.json", {k: v.model_dump(mode="json") for k, v in parts.items()})

    def effective_attributes(self, obj: ModelObject, parts: dict[str, Part] | None = None) -> dict[str, str]:
        """Attributi del file, sovrascritti dalla scheda parte."""
        parts = self.parts() if parts is None else parts
        attrs = dict(obj.attributes)
        if obj.id in parts:
            attrs.update(parts[obj.id].properties)
        return attrs

    # --- selezioni --------------------------------------------------------------------------------------------------
    def selections(self) -> dict[str, Selection]:
        return {k: Selection(**v) for k, v in _read_json(self.root / "selections.json", {}).items()}

    def save_selection(self, sel: Selection) -> None:
        sels = self.selections()
        sels[sel.selection_id] = sel
        _write_json(self.root / "selections.json", {k: v.model_dump(mode="json") for k, v in sels.items()})

    def require_selection(self, selection_id: str) -> Selection:
        try:
            return self.selections()[selection_id]
        except KeyError:
            raise ProjectError(
                f"Selezione {selection_id!r} non confermata: usa preview_selection e confirm_selection prima."
            ) from None

    # --- disegni e tavole -------------------------------------------------------------------------------------------
    def _next(self, prefix: str) -> str:
        state = _read_json(self.root / "state.json", {})
        state[prefix] = state.get(prefix, 0) + 1
        _write_json(self.root / "state.json", state)
        return f"{prefix}{state[prefix]}"

    def new_id(self, prefix: str, label: str = "") -> str:
        slug = "".join(c if c.isalnum() or c in "-_" else "-" for c in label).strip("-")
        return f"{self._next(prefix)}-{slug}" if slug else self._next(prefix)

    def save_drawing(self, item: DrawingItem) -> None:
        _write_json(self.path("drawings", f"{item.id}.json"), item.model_dump(mode="json"))

    def drawing(self, item_id: str) -> DrawingItem:
        p = self.path("drawings", f"{item_id}.json")
        if not p.is_file():
            raise ProjectError(f"Sezione/vista sconosciuta: {item_id} (vedi list_drawing_items)")
        return DrawingItem(**_read_json(p, {}))

    def drawings(self) -> list[DrawingItem]:
        return [DrawingItem(**_read_json(p, {})) for p in sorted((self.root / "drawings").glob("*.json"))]

    def save_sheet(self, sheet: Sheet) -> None:
        _write_json(self.path("sheets", f"{sheet.id}.json"), sheet.model_dump(mode="json"))

    def sheet(self, sheet_id: str) -> Sheet:
        p = self.path("sheets", f"{sheet_id}.json")
        if not p.is_file():
            raise ProjectError(f"Tavola sconosciuta: {sheet_id}")
        return Sheet(**_read_json(p, {}))

    def sheets(self) -> list[Sheet]:
        return [Sheet(**_read_json(p, {})) for p in sorted((self.root / "sheets").glob("*.json"))]

    # --- revisioni --------------------------------------------------------------------------------------------------
    def record_revision(self, author: str, note: str, changes: dict) -> Revision:
        """Ogni modifica ai dati di prodotto crea una revisione (il modello originale non cambia mai)."""
        self.manifest.current_revision += 1
        rev = Revision(number=self.manifest.current_revision, date=now(), author=author or "sconosciuto", note=note, changes=changes)
        _write_json(self.path("revisions", f"r{rev.number:04d}.json"), rev.model_dump(mode="json"))
        self.save_manifest()
        return rev

    def revisions(self) -> list[Revision]:
        return [Revision(**_read_json(p, {})) for p in sorted((self.root / "revisions").glob("r*.json"))]

    # --- pulizia ----------------------------------------------------------------------------------------------------
    def cleanup(self, scope: str, sheet_id: str | None = None) -> dict:
        """Rimuove solo artefatti generati (disegni, tavole, export, report). Sorgenti, oggetti, schede parti e revisioni restano."""
        removed: list[str] = []
        targets: list[Path] = []
        if scope == "tavola":
            if not sheet_id:
                raise ProjectError("scope=tavola richiede sheet_id")
            targets = [self.path("sheets", f"{sheet_id}.json")]
        elif scope == "bozze":
            sheets = self.sheets()
            keep = {pv.item_id for sh in sheets if sh.exported for pv in sh.placed}
            targets = [self.path("sheets", f"{sh.id}.json") for sh in sheets if not sh.exported]
            targets += [p for p in (self.root / "drawings").glob("*.json") if p.stem not in keep]
        elif scope == "sessione":
            for d in ("drawings", "sheets", "exports", "reports"):
                targets += [p for p in (self.root / d).rglob("*") if p.is_file()]
        else:
            raise ProjectError(f"Ambito sconosciuto: {scope} (tavola | bozze | sessione)")
        for p in targets:
            if p.is_file():
                inside(self.root, p).unlink()
                removed.append(str(p.relative_to(self.root)))
        if scope == "sessione":
            for d in ("exports",):  # rimuove le cartelle vuote dei pacchetti
                for sub in sorted((self.root / d).rglob("*"), reverse=True):
                    if sub.is_dir() and not any(sub.iterdir()):
                        sub.rmdir()
        return {"scope": scope, "removed_files": len(removed), "files": removed[:50]}
