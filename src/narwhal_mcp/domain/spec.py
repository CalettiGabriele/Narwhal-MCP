"""Specifica strutturata di un pezzo semplice (build_from_spec): forme parametriche, nessun codice libero.

Il modello traduce la richiesta dell'utente in questa specifica; il server costruisce la geometria in modo deterministico.
Unità: mm e gradi. Estrusione lungo +Z a partire da z = 0, profilo nel piano XY. Rivoluzione attorno all'asse Z, profilo come
punti (raggio, quota). Un valore che l'utente non ha dato non va inventato: va chiesto.
"""

import math
from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field, field_validator, model_validator

MAX_MM = 20000.0      # limite di buon senso: un pezzo di oltre 20 m è quasi sempre un errore di unità
Dim = Annotated[float, Field(gt=0, le=MAX_MM, description="mm")]
Pt = tuple[float, float]
Pt3 = tuple[float, float, float]


class Circle(BaseModel):
    kind: Literal["circle"]
    d: Dim = Field(description="Diametro")
    center: Pt = (0.0, 0.0)


class Rect(BaseModel):
    kind: Literal["rect"]
    w: Dim = Field(description="Larghezza lungo X")
    h: Dim = Field(description="Altezza lungo Y")
    center: Pt = (0.0, 0.0)


class Slot(BaseModel):
    kind: Literal["slot"]
    length: Dim = Field(description="Lunghezza totale (estremità comprese)")
    width: Dim
    center: Pt = (0.0, 0.0)
    angle_deg: float = Field(0.0, description="Rotazione antioraria rispetto all'asse X")

    @model_validator(mode="after")
    def _longer(self):
        if self.length <= self.width:
            raise ValueError("asola: la lunghezza totale deve superare la larghezza")
        return self


class Polygon(BaseModel):
    kind: Literal["polygon"]
    points: list[Pt] = Field(min_length=3, max_length=5000, description="Vertici in ordine, senza ripetere il primo")


class FromObject(BaseModel):
    """Profilo preso da un oggetto 2D importato (DXF o SVG: un oggetto per layer): il contorno chiuso più grande è il profilo,
    i contorni chiusi al suo interno diventano fori. Coordinate del disegno, in mm."""

    kind: Literal["object"]
    object_id: str = Field(description="Id dell'oggetto curve 2D (da find_objects dopo l'import del DXF/SVG)")


HoleOutline = Annotated[Union[Circle, Rect, Slot, Polygon], Field(discriminator="kind")]
Outline = Annotated[Union[Circle, Rect, Slot, Polygon, FromObject], Field(discriminator="kind")]


class Plate(BaseModel):
    """Piastra rettangolare con fori e angoli arrotondati. Origine nell'angolo in basso a sinistra; i fori hanno il centro misurato da lì."""

    shape: Literal["plate"]
    length: Dim = Field(description="Lungo X")
    width: Dim = Field(description="Lungo Y")
    thickness: Dim
    corner_radius: float = Field(0.0, ge=0, description="Raggio degli angoli (0 = vivi)")
    holes: list[HoleOutline] = Field(default_factory=list, max_length=500)


class Extrude(BaseModel):
    shape: Literal["extrude"]
    outline: Outline = Field(description="Contorno; con kind=object si usa un profilo DXF/SVG importato (i suoi contorni interni sono fori)")
    holes: list[HoleOutline] = Field(default_factory=list, max_length=500)
    depth: Dim = Field(description="Altezza lungo +Z")


class Revolve(BaseModel):
    shape: Literal["revolve"]
    profile: list[Pt] | None = Field(None, min_length=3, max_length=5000, description="Punti (raggio >= 0, quota) del profilo chiuso, in ordine")
    profile_object: str | None = Field(None, description="In alternativa a profile: id di un oggetto 2D importato (DXF/SVG); X del disegno = raggio, Y = quota, asse di rivoluzione in X = 0")
    angle_deg: float = Field(360.0, gt=0, le=360)

    @model_validator(mode="after")
    def _one_profile(self):
        if (self.profile is None) == (self.profile_object is None):
            raise ValueError("rivoluzione: indica profile oppure profile_object (uno solo)")
        return self


class Tube(BaseModel):
    """Tubo cavo lungo una linea d'asse (spezzata con raccordi di raggio costante)."""

    shape: Literal["tube"]
    outer_diameter: Dim
    wall: Dim
    path: list[Pt3] = Field(min_length=2, max_length=50, description="Vertici della linea d'asse (intersezioni delle tangenti)")
    bend_radius: float | None = Field(None, gt=0, le=MAX_MM, description="Raggio d'asse delle curve; obbligatorio se il percorso ha curve")

    @field_validator("wall")
    @classmethod
    def _thin(cls, v, info):
        od = info.data.get("outer_diameter")
        if od is not None and v >= od / 2:
            raise ValueError("parete troppo spessa: deve essere minore del raggio esterno")
        return v


class PartSpec(BaseModel):
    name: str = Field(min_length=1, max_length=80, description="Nome del pezzo. Lo stesso nome = nuova versione dello stesso pezzo")
    shape: Annotated[Union[Plate, Extrude, Revolve, Tube], Field(discriminator="shape")]
    codice_pezzo: str | None = None
    materiale: str | None = Field(None, description="Es. 5083, 316L, AH36: deve essere in materials.yaml perché ci sia la massa")
    descrizione: str | None = None
    note_lavorazione: str | None = None
    direzione_laminazione: Literal["lungo", "corto"] | None = None
    position: Pt3 = Field((0.0, 0.0, 0.0), description="Traslazione del pezzo nel modello (mm)")
    attributes: dict[str, str] = Field(default_factory=dict, description="Altri attributi di produzione (finitura, tolleranze...)")


# --- geometria 2D per validazione e ingombro (nessuna dipendenza da OCC) -----------------------------------------------------
def outline_polygon(o, resolution: int = 64):
    """Poligono shapely dell'outline, per i controlli (cerchi approssimati: serve solo a validare)."""
    from shapely import affinity
    from shapely.geometry import Point, box
    from shapely.geometry import Polygon as ShPolygon

    if isinstance(o, FromObject):
        raise ValueError("profilo da oggetto non ancora risolto")
    if isinstance(o, Circle):
        return Point(*o.center).buffer(o.d / 2, resolution)
    if isinstance(o, Rect):
        return box(o.center[0] - o.w / 2, o.center[1] - o.h / 2, o.center[0] + o.w / 2, o.center[1] + o.h / 2)
    if isinstance(o, Slot):
        r = o.width / 2
        half = (o.length - o.width) / 2
        from shapely.geometry import LineString

        s = LineString([(-half, 0), (half, 0)]).buffer(r, resolution)
        return affinity.translate(affinity.rotate(s, o.angle_deg, origin=(0, 0)), *o.center)
    return ShPolygon(o.points)


def _plate_outline(p: Plate):
    return Rect(kind="rect", w=p.length, h=p.width, center=(p.length / 2, p.width / 2))


def profile_problems(outline, holes: list, label: str = "foro") -> list[str]:
    """Errori geometrici di un profilo con fori (lista vuota = valido)."""
    out = outline_polygon(outline)
    problems = []
    if not out.is_valid or out.area <= 0:
        problems.append("il contorno non è un poligono semplice valido (lati che si incrociano o area nulla)")
        return problems
    polys = []
    for i, h in enumerate(holes, 1):
        hp = outline_polygon(h)
        if not hp.is_valid or hp.area <= 0:
            problems.append(f"{label} {i}: forma non valida")
        elif not out.contains(hp):
            problems.append(f"{label} {i}: esce dal contorno (o lo tocca)")
        else:
            polys.append((i, hp))
    for a in range(len(polys)):
        for b in range(a + 1, len(polys)):
            if polys[a][1].intersects(polys[b][1]):
                problems.append(f"{label} {polys[a][0]} e {polys[b][0]} si sovrappongono")
    return problems


def spec_problems(spec: PartSpec) -> list[str]:
    """Controlli oltre la forma dei dati: geometria sensata, nessuna cosa da indovinare."""
    s = spec.shape
    if isinstance(s, Plate):
        problems = profile_problems(_plate_outline(s), s.holes)
        if s.corner_radius and s.corner_radius >= min(s.length, s.width) / 2:
            problems.append("raggio degli angoli troppo grande: deve essere minore di metà del lato corto")
        if s.corner_radius:
            from shapely.geometry import box

            inner = box(s.corner_radius * 0.3, s.corner_radius * 0.3, s.length - s.corner_radius * 0.3, s.width - s.corner_radius * 0.3)
            if any(not inner.contains(outline_polygon(h)) for h in s.holes if outline_polygon(h).is_valid):
                problems.append("con gli angoli arrotondati un foro cade troppo vicino al bordo: allontanalo o riduci il raggio")
        return problems
    if isinstance(s, Extrude):
        if isinstance(s.outline, FromObject):
            return ["profilo da oggetto non risolto (build_from_spec lo risolve dal progetto)"]
        return profile_problems(s.outline, s.holes)
    if isinstance(s, Revolve):
        if s.profile is None:
            return ["profilo di rivoluzione da oggetto non risolto (build_from_spec lo risolve dal progetto)"]
        problems = []
        if any(r < 0 for r, _ in s.profile):
            problems.append("rivoluzione: il raggio (primo valore dei punti) non può essere negativo")
        from shapely.geometry import Polygon as ShPolygon

        poly = ShPolygon(s.profile)
        if not poly.is_valid or poly.area <= 0:
            problems.append("rivoluzione: il profilo non è un poligono semplice valido")
        return problems
    problems = []
    pts = _dedupe_path(s.path)
    if len(pts) < 2:
        problems.append("tubo: la linea d'asse ha meno di due punti distinti")
        return problems
    bends = path_bends(pts)
    if bends and s.bend_radius is None:
        problems.append("tubo: il percorso ha curve, indica bend_radius")
    if bends and s.bend_radius is not None:
        if s.bend_radius <= s.outer_diameter / 2:
            problems.append("tubo: bend_radius deve superare il raggio esterno del tubo")
        for k, ang in enumerate(bends):
            if ang > math.radians(170):
                problems.append(f"tubo: la curva {k + 1} è di {math.degrees(ang):.0f}°, oltre il limite di 170°")
        tang = [s.bend_radius * math.tan(a / 2) for a in bends]
        for i in range(len(pts) - 1):
            need = (tang[i - 1] if i > 0 else 0.0) + (tang[i] if i < len(bends) else 0.0)
            length = math.dist(pts[i], pts[i + 1])
            if length < need - 1e-6:
                problems.append(f"tubo: il tratto {i + 1} è lungo {length:.1f} mm ma le curve adiacenti ne richiedono {need:.1f}")
    return problems


def _dedupe_path(path) -> list[Pt3]:
    """Toglie i punti coincidenti e quelli allineati (non fanno curva)."""
    pts: list[Pt3] = []
    for p in path:
        if not pts or math.dist(pts[-1], p) > 1e-6:
            pts.append(tuple(p))
    out: list[Pt3] = []
    for i, p in enumerate(pts):
        if 0 < i < len(pts) - 1:
            a = [p[k] - pts[i - 1][k] for k in range(3)]
            b = [pts[i + 1][k] - p[k] for k in range(3)]
            cr = [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
            if math.sqrt(sum(c * c for c in cr)) <= 1e-9 * math.sqrt(sum(c * c for c in a)) * math.sqrt(sum(c * c for c in b)) and \
                    sum(x * y for x, y in zip(a, b)) > 0:
                continue
        out.append(p)
    return out


def path_bends(pts: list[Pt3]) -> list[float]:
    """Angoli di deviazione (rad) ai vertici interni di un percorso già ripulito."""
    out = []
    for i in range(1, len(pts) - 1):
        a = [pts[i][k] - pts[i - 1][k] for k in range(3)]
        b = [pts[i + 1][k] - pts[i][k] for k in range(3)]
        na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
        out.append(math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b)) / (na * nb)))))
    return out


def clean_path(path) -> list[Pt3]:
    return _dedupe_path(path)


def spec_bbox(spec: PartSpec) -> list[float]:
    """Ingombro atteso [xmin, ymin, zmin, xmax, ymax, zmax] (usato dal motore fake e per i controlli)."""
    s, (px, py, pz) = spec.shape, spec.position
    if isinstance(s, Plate):
        b = [0.0, 0.0, 0.0, s.length, s.width, s.thickness]
    elif isinstance(s, Extrude):
        x0, y0, x1, y1 = outline_polygon(s.outline).bounds
        b = [x0, y0, 0.0, x1, y1, s.depth]
    elif isinstance(s, Revolve):
        rmax = max(r for r, _ in s.profile)
        zs = [z for _, z in s.profile]
        b = [-rmax, -rmax, min(zs), rmax, rmax, max(zs)] if s.angle_deg >= 360 else [-rmax, -rmax, min(zs), rmax, rmax, max(zs)]
    else:
        pts = _dedupe_path(s.path)
        r = s.outer_diameter / 2
        b = [min(p[0] for p in pts) - r, min(p[1] for p in pts) - r, min(p[2] for p in pts) - r,
             max(p[0] for p in pts) + r, max(p[1] for p in pts) + r, max(p[2] for p in pts) + r]
    return [b[0] + px, b[1] + py, b[2] + pz, b[3] + px, b[4] + py, b[5] + pz]
