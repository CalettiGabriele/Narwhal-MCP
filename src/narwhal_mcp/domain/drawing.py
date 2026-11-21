"""Geometria 2D prodotta dal motore (sezioni, viste) e documenti di tavola. Coordinate in mm."""

from typing import Literal

from pydantic import BaseModel, Field

from .models import Fidelity

Point2 = tuple[float, float]


class Polyline(BaseModel):
    points: list[Point2]
    closed: bool = False


class Region(BaseModel):
    """Regione piana tagliata (da retinare): anello esterno + fori, con l'oggetto di origine."""

    exterior: list[Point2]
    holes: list[list[Point2]] = Field(default_factory=list)
    source_id: str = ""
    bbox3d: list[float] | None = Field(None, description="Ingombro 3D della regione in coordinate mondo [mm]")


class DrawingGeometry(BaseModel):
    """Risultato 2D di una sezione o vista. (u, v) = proiezione su (xdir, up) in coordinate mondo assolute."""

    kind: Literal["section", "view"]
    lines: dict[str, list[Polyline]] = Field(default_factory=dict, description="visible | hidden | section")
    regions: list[Region] = Field(default_factory=list)
    look: list[float]
    up: list[float]
    fidelity: Fidelity
    warnings: list[str] = Field(default_factory=list)
    skipped: list[dict] = Field(default_factory=list)

    def bbox(self) -> list[float] | None:
        pts = [p for ls in self.lines.values() for pl in ls for p in pl.points]
        pts += [p for r in self.regions for p in r.exterior]
        if not pts:
            return None
        us, vs = [p[0] for p in pts], [p[1] for p in pts]
        return [min(us), min(vs), max(us), max(vs)]


class DrawingItem(BaseModel):
    id: str
    kind: Literal["section", "view"]
    label: str
    selection_id: str
    params: dict = Field(default_factory=dict)
    object_ids: list[str]
    geometry: DrawingGeometry


class PlacedView(BaseModel):
    item_id: str
    scale: float
    rect: list[float] = Field(description="Ingombro sul foglio [x0, y0, x1, y1] in mm di carta")
    caption: str = ""


class Sheet(BaseModel):
    id: str
    template: str
    format: str
    page: dict[str, float]
    margin: float
    strip_width: float
    title_block_height: float
    fields: dict[str, str]
    selection_id: str
    status: Literal["BOZZA", "APPROVATO"] = "BOZZA"
    placed: list[PlacedView] = Field(default_factory=list)
    shelf: dict[str, float] = Field(default_factory=dict)
    annotations: list[str] = Field(default_factory=list, description="retini | etichette | quote applicati")
    bom: bool = False
    bom_rows: list[dict] = Field(default_factory=list)
    bom_notes: list[str] = Field(default_factory=list)
    dim_notes: list[str] = Field(default_factory=list)
    principal: list[str] = Field(default_factory=list, description="viste di cui si tabellano i fori")
    part_notes: list[str] = Field(default_factory=list, description="note di lavorazione stampate in tavola")
    exported: bool = False
    context_done: bool = False   # tabella fori e note già dedotte per questa tavola

    def usable(self) -> list[float]:
        m = self.margin
        return [m + 3, m + 3, self.page["width"] - m - self.strip_width - 3, self.page["height"] - m - 3]
