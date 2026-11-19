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

    def edges3d(self, objs: list[ModelObject], derived_dir: Path, deflection: float = 0.5) -> dict[str, list]:
        """Per oggetto: spigoli come polilinee 3D (per il visualizzatore interattivo)."""

    def export_model(self, objs: list[ModelObject], derived_dir: Path, fmt: str, path: Path) -> None: ...


@runtime_checkable
class Exporter(Protocol):
    """Scrive una scena 2D (o una tabella) in un formato di output."""

    format: str
    extension: str
