"""Riferimenti nave: conversione ordinate/ponti <-> coordinate del modello."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

CONFIG_FILE = Path(__file__).resolve().parents[2] / "config" / "ship_references.yaml"
UNBOUNDED = 1e9


class ReferencesError(ValueError):
    pass


class OrdinateGrid(BaseModel):
    origin: float | None = None
    number_at_origin: float = 0
    spacing_mm: float | None = None


class ShipReferences(BaseModel):
    axis: Literal["x", "y"] = "x"
    ordinate: OrdinateGrid = OrdinateGrid()
    centerline: float = 0  # coordinata del piano diametrale sull'asse trasversale
    ponti: dict[int, float] = {}

    @property
    def _axis_index(self) -> int:
        return 0 if self.axis == "x" else 1

    def _grid(self) -> OrdinateGrid:
        g = self.ordinate
        if g.origin is None or not g.spacing_mm:
            raise ReferencesError("Griglia ordinate non configurata in config/ship_references.yaml")
        return g

    def ordinata_to_coord(self, n: float) -> float:
        g = self._grid()
        return g.origin + (n - g.number_at_origin) * g.spacing_mm

    def coord_to_ordinata(self, c: float) -> float:
        g = self._grid()
        return g.number_at_origin + (c - g.origin) / g.spacing_mm

    def ponte_to_z(self, p: int) -> float:
        if p not in self.ponti:
            known = sorted(self.ponti) or "nessuno"
            raise ReferencesError(f"Ponte {p} sconosciuto (configurati: {known})")
        return self.ponti[p]

    def box(
        self,
        ordinata_da: float | None = None,
        ordinata_a: float | None = None,
        ponte_da: int | None = None,
        ponte_a: int | None = None,
    ) -> list[float] | None:
        """Box [xmin,ymin,zmin,xmax,ymax,zmax]; i lati non vincolati sono aperti. None se nessun vincolo."""
        if ordinata_da is None and ordinata_a is None and ponte_da is None and ponte_a is None:
            return None
        box = [-UNBOUNDED] * 3 + [UNBOUNDED] * 3
        if ordinata_da is not None or ordinata_a is not None:
            lo = ordinata_da if ordinata_da is not None else ordinata_a
            hi = ordinata_a if ordinata_a is not None else ordinata_da
            c = sorted((self.ordinata_to_coord(lo), self.ordinata_to_coord(hi)))
            i = self._axis_index
            box[i], box[i + 3] = c
        if ponte_da is not None or ponte_a is not None:
            lo = ponte_da if ponte_da is not None else ponte_a
            hi = ponte_a if ponte_a is not None else ponte_da
            z = sorted((self.ponte_to_z(lo), self.ponte_to_z(hi)))
            box[2], box[5] = z
        return box

    def section_plane(self, kind: str, value: float | None) -> dict:
        """Piano di sezione {origin, normal}. kind: ordinata | ponte | quota (Z) | diametrale."""
        if kind in ("ordinata", "ponte", "quota") and value is None:
            raise ReferencesError(f"Per una sezione '{kind}' serve value")
        if kind == "ordinata":
            c = self.ordinata_to_coord(value)
            origin, normal = ([c, 0, 0], [1, 0, 0]) if self.axis == "x" else ([0, c, 0], [0, 1, 0])
        elif kind in ("ponte", "quota"):
            z = self.ponte_to_z(int(value)) if kind == "ponte" else float(value)
            origin, normal = [0, 0, z], [0, 0, 1]
        elif kind == "diametrale":
            origin, normal = (
                ([0, self.centerline, 0], [0, 1, 0]) if self.axis == "x" else ([self.centerline, 0, 0], [1, 0, 0])
            )
        else:
            raise ReferencesError(f"Tipo di sezione sconosciuto: {kind}")
        return {"origin": origin, "normal": normal}

    def ordinate_range(self, bbox: list[float] | None) -> tuple[float, float] | None:
        """Ordinate coperte dall'ingombro (fallback quando mancano gli attributi di posizione)."""
        if bbox is None:
            return None
        g = self.ordinate
        if g.origin is None or not g.spacing_mm:
            return None
        i = self._axis_index
        a, b = self.coord_to_ordinata(bbox[i]), self.coord_to_ordinata(bbox[i + 3])
        return (round(min(a, b), 2), round(max(a, b), 2))


def merge_boxes(a: list[float] | None, b: list[float] | None) -> list[float] | None:
    """Intersezione di due box (None = nessun vincolo)."""
    if a is None or b is None:
        return a or b
    return [max(a[i], b[i]) for i in range(3)] + [min(a[i], b[i]) for i in range(3, 6)]


def load_references(path: Path = CONFIG_FILE) -> ShipReferences:
    if not path.exists():
        return ShipReferences()
    return ShipReferences(**(yaml.safe_load(path.read_text(encoding="utf-8")) or {}))
