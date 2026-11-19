"""Entità del dominio (piano §5): Project, Part, Material, ShopProfile, Revision, oggetti normalizzati."""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = 1
PartStatus = Literal["bozza", "verificato", "approvato"]


class Fidelity(str, Enum):
    """Quanto un risultato è fedele alla geometria di partenza (piano §4.1)."""

    EXACT = "exact"    # B-rep esatto
    MESH = "mesh"      # approssimato da mesh
    APPROX = "approx"  # dedotto


class GeometryKind(str, Enum):
    BREP = "brep"
    MESH = "mesh"
    CURVE2D = "curve2d"


class ModelObject(BaseModel):
    """Oggetto del modello normalizzato: unità in mm, attributi liberi, geometria nel motore."""

    id: str
    name: str = ""
    layer: str = ""
    type: str = "Brep"
    kind: GeometryKind
    fidelity: Fidelity
    attributes: dict[str, str] = Field(default_factory=dict, description="User text / attributi (codice_pezzo, materiale, ...)")
    bbox: list[float] | None = Field(None, description="[xmin, ymin, zmin, xmax, ymax, zmax] in mm")
    geometry_file: str | None = Field(None, description="Percorso relativo a derived/ (.brep, .ply, .json)")
    source_id: str = ""


class SourceInfo(BaseModel):
    id: str
    original_path: str
    stored_as: str = Field(description="Copia immutabile in sources/")
    sha256: str
    format: str
    units: str = "mm"
    imported_at: str
    object_count: int = 0
    warnings: list[str] = Field(default_factory=list)
    health: dict = Field(default_factory=dict)


class Axes(BaseModel):
    longitudinal: Literal["x", "y"] = "x"  # trasversale è l'altro asse orizzontale, verticale Z


class ProjectManifest(BaseModel):
    schema_version: int = SCHEMA_VERSION
    name: str
    units: Literal["mm"] = "mm"
    axes: Axes = Axes()
    current_revision: int = 0
    sources: list[SourceInfo] = Field(default_factory=list)
    defaults: dict[str, str] = Field(default_factory=dict, description="autore, commessa predefiniti per il cartiglio")


class Material(BaseModel):
    name: str
    density_kg_m3: float
    galvanic_group: str = ""


class ShopProfile(BaseModel):
    """Parametri d'officina: mai valori fissi nel codice (piano §5). Usati dalla Fase 2."""

    name: str
    bend_allowance_mm: float | None = None
    kerf_mm: float | None = None
    min_bridge_mm: float | None = None
    nesting_margin_mm: float | None = None
    dxf_layers: dict[str, str] = Field(default_factory=dict)


class Part(BaseModel):
    """Scheda parte: attributi di produzione di un oggetto (sovrascrivono quelli del file)."""

    object_id: str
    properties: dict[str, str] = Field(default_factory=dict)
    status: PartStatus = "bozza"
    revision: int = 0


class Revision(BaseModel):
    number: int
    date: str
    author: str
    note: str
    changes: dict = Field(default_factory=dict)
    status: PartStatus = "bozza"


class Selection(BaseModel):
    selection_id: str
    label: str
    criteria: str
    object_ids: list[str]
    confirmed_at: str


# chiavi canoniche degli attributi (stesse della convenzione sui metadati)
CODE, KIND, THICKNESS, MATERIAL, DESCRIPTION = "codice_pezzo", "tipo_elemento", "spessore_mm", "materiale", "descrizione"
