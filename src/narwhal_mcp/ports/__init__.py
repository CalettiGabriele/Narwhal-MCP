"""Porte (piano §3): interfacce che i motori e gli adattatori devono rispettare.

Qualunque motore (`native`, `fake`, in futuro `rhino`) supera la stessa suite di contratto (tests/contract).
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

from ..domain.drawing import DrawingGeometry
from ..domain.models import ModelObject


@dataclass
class ReadResult:
    objects: list[ModelObject]
    units: str = "mm"
    warnings: list[str] = field(default_factory=list)
    health: dict = field(default_factory=dict)


@runtime_checkable
class ModelReader(Protocol):
    """Legge un file e lo normalizza (mm, oggetti con id/layer/attributi), scrivendo la geometria in `derived_dir`."""

    format: str
    extensions: tuple[str, ...]
    capabilities: frozenset[str]  # brep, mesh, curve2d, metadata, units, layers

    def read(self, path: Path, derived_dir: Path, units: str | None = None) -> ReadResult: ...


@runtime_checkable
class GeometryEngine(Protocol):
    """Calcoli geometrici sul modello normalizzato. Le operazioni pesanti non girano nel processo del server."""

    name: str

    def status(self) -> dict: ...

    def readers(self) -> list[ModelReader]: ...

    def describe(self, objs: list[ModelObject], derived_dir: Path) -> list[dict]:
        """Per oggetto: dettagli geometrici (facce, solido, area, volume, baricentro)."""

    def section(self, objs: list[ModelObject], derived_dir: Path, origin: list[float], normal: list[float],
                look: list[float], up: list[float]) -> DrawingGeometry: ...

    def view(self, objs: list[ModelObject], derived_dir: Path, look: list[float], up: list[float],
             hidden_lines: bool) -> DrawingGeometry: ...

    def plate_info(self, objs: list[ModelObject], derived_dir: Path) -> list[dict]:
        """Per oggetto: {plate, normal, face_area, thickness} della faccia piana principale."""

    def vectorize_sketch(self, path: Path, simplify_px: float | None = None) -> dict:
        """Schizzo (immagine) -> contorno e fori in pixel (drawing/sketch.py), in un processo isolato dove possibile."""

    def contacts(self, objs: list[ModelObject], derived_dir: Path, tol: float = 0.05) -> list[dict]:
        """Coppie di pezzi in contatto: {a, b, distance, regions: [{area, length, width, normal_a, centroid, axis, outline}]}."""

    def plate_sections(self, objs: list[ModelObject], derived_dir: Path) -> dict[str, dict]:
        """{id: {info, depths: [{f, regions}] | None}}: sezioni a 10/50/90% dello spessore nel riferimento della vista principale."""

    def plate_views(self, objs: list[ModelObject], derived_dir: Path) -> dict[str, dict]:
        """In una sola chiamata: {id: {info: plate_info, polylines: vista della faccia principale | None}} per ogni oggetto."""

    def face_signature(self, objs: list[ModelObject], derived_dir: Path) -> dict[str, list | None]:
        """Per oggetto: [[area, cx, cy, cz], ...] delle facce (None se non disponibile): confronto di forma tra versioni."""

    def stations(self, objs: list[ModelObject], derived_dir: Path, axis: int, positions: list[float]) -> list[dict]:
        """Sezioni trasversali lungo l'asse longitudinale: [{position, regions: [{exterior, holes}]}] in (trasversale, z)."""

    def mesh3d(self, objs: list[ModelObject], derived_dir: Path, deflection: float | dict[str, float] = 0.5) -> dict[str, dict]:
        """`deflection` è unica o per id oggetto. Per oggetto: {positions, normals, indices} (liste piatte, mm) per l'anteprima ombreggiata; vuoto per le curve 2D."""

    def build_part(self, spec: dict, path: Path) -> dict:
        """Costruisce il pezzo descritto da una specifica (domain/spec.py) e lo scrive in `path` (formato proprio del motore). ValueError se non riesce."""

    def tube_primitives(self, objs: list[ModelObject], derived_dir: Path) -> list[dict]:
        """Per oggetto: {brep, cylinders, tori, planes, unrecognized}, le primitive analitiche di un tubo piegato."""

    def edges3d(self, objs: list[ModelObject], derived_dir: Path, deflection: float = 0.5) -> dict[str, list]:
        """Per oggetto: spigoli come polilinee 3D (per il visualizzatore interattivo)."""

    def export_model(self, objs: list[ModelObject], derived_dir: Path, fmt: str, path: Path) -> None: ...


@runtime_checkable
class Exporter(Protocol):
    """Scrive una scena 2D (o una tabella) in un formato di output."""

    format: str
    extension: str
