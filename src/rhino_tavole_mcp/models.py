from typing import Literal

from pydantic import BaseModel, Field


class RhinoStatus(BaseModel):
    bridge_version: str
    rhino_version: str
    file: str | None = Field(None, description="Percorso del 3DM aperto (None se non salvato)")
    units: str
    tolerance: float


class ObjectInfo(BaseModel):
    id: str
    layer: str
    name: str
    type: str
    user_text: dict[str, str]
    bbox: list[float] | None = Field(None, description="[xmin, ymin, zmin, xmax, ymax, zmax]")
    ordinate_da: float | None = Field(None, description="Prima ordinata coperta dall'ingombro (se i riferimenti sono configurati)")
    ordinate_a: float | None = Field(None, description="Ultima ordinata coperta dall'ingombro")


class FindObjectsResult(BaseModel):
    objects: list[ObjectInfo]
    count: int
    truncated: bool = Field(description="True se il limite ha tagliato i risultati")


class LayerCount(BaseModel):
    path: str
    objects: int


class ModelInspection(BaseModel):
    object_count: int
    layers: list[LayerCount]
    types: dict[str, int]
    user_text_keys: dict[str, int] = Field(description="Chiave user text -> numero di oggetti che la hanno")
    bbox: list[float] | None


class ObjectDetail(ObjectInfo):
    geometry: dict[str, float | bool | int | None] = Field(
        description="Brep: faces, is_solid, area, volume. Curve: length, is_closed. Surface: area"
    )


class DescribeObjectsResult(BaseModel):
    objects: list[ObjectDetail]


class DrawingResult(BaseModel):
    item_id: str = Field(description="Id della sezione/vista, usato da place_view")
    kind: Literal["section", "view"]
    layer: str | None = Field(None, description="Layer MCP:: delle curve (sezioni)")
    layers: dict[str, str] | None = Field(None, description="Layer visibili/nascoste (viste)")
    curve_count: int | None = None
    closed_count: int | None = Field(None, description="Curve chiuse = regioni retinabili")
    visible_count: int | None = None
    hidden_count: int | None = None
    direction: str | None = None
    per_object: list[dict] | None = None
    skipped: list[dict] = Field(default_factory=list, description="Oggetti non elaborati, con motivo")
    plane: dict | None = None


class DrawingItems(BaseModel):
    items: list[dict]


class SheetResult(BaseModel):
    item_id: str = Field(description="sheet_id da passare a place_view, annotate_sheet, build_bom, preview_sheet, export_sheet")
    kind: Literal["sheet"]
    layer: str
    page: dict[str, float]
    usable: list[float] = Field(description="Area utile per le viste [x0, y0, x1, y1] in mm di carta")
    fields: dict[str, str] = Field(default_factory=dict, description="Valori del cartiglio (completi)")


class PlacedView(BaseModel):
    sheet_id: str
    item_id: str
    scale: float
    rect: list[float] = Field(description="Ingombro sul foglio [x0, y0, x1, y1] in mm")
    detail_id: str


class AnnotateResult(BaseModel):
    sheet_id: str
    hatched: int
    labelled: int
    dimensioned: int = Field(0, description="Quote create (livello 3)")
    notes: list[str] = Field(default_factory=list, description="Quote non create e perché: da riportare all'utente")
    skipped: list[dict] = Field(default_factory=list)


class BomResult(BaseModel):
    rows: list[dict]
    warnings: list[str] = Field(description="Dati mancanti: lasciati vuoti, mai inventati")
    drawn: dict | None = Field(None, description="Esito del disegno sulla tavola, se richiesto")


class ExportResult(BaseModel):
    sheet_id: str
    files: list[str]


class CleanupResult(BaseModel):
    scope: str
    removed_objects: int
    removed_layers: int | None = None


class ConventionGroup(BaseModel):
    code: str
    severity: Literal["errore", "avviso"]
    description: str
    count: int
    layers: dict[str, int] = Field(description="Layer più coinvolti con numero di oggetti")
    example_ids: list[str] = Field(description="Primi id interessati (max 20)")


class ConventionsReport(BaseModel):
    checked: int = Field(description="Pezzi controllati (esclusi riferimenti e non-pezzi)")
    non_conforming: int
    groups: list[ConventionGroup]
    reference_layers: dict[str, bool]
