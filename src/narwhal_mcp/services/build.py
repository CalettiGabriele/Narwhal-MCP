"""Fase 2: dal testo al pezzo. build_from_spec costruisce un pezzo semplice da una specifica strutturata e lo importa nel progetto.

Il modello traduce la richiesta in una PartSpec (domain/spec.py); qui la specifica si valida, si costruisce la geometria nel motore,
si importa come un qualsiasi modello (copia immutabile con hash, revisione) e si compila la scheda parte. Nessun codice libero.
"""

import json

from pydantic import ValidationError

from ..config import load_yaml
from ..config.sheets import safe_filename
from ..domain.spec import Extrude, FromObject, PartSpec, Plate, Revolve, Tube, spec_problems
from .core import NarwhalError
from .project import inside

MODEL_EXT = {"native": ".step", "fake": ".fake.json"}
MAX_PROFILE_POINTS = 200_000
MAX_PROFILE_BYTES = 20 * 2**20


def _fmt(v: float) -> str:
    return f"{v:g}"


def _pydantic_message(exc: ValidationError) -> str:
    lines = []
    for e in exc.errors()[:8]:
        loc = ".".join(str(x) for x in e["loc"])
        lines.append(f"- {loc}: {e['msg']}")
    return "\n".join(lines)


class BuildMixin:
    # --- profili da oggetti 2D importati (DXF/SVG) ----------------------------------------------------------------------
    def _profile_loops(self, object_id: str) -> tuple[list, list, dict, list[str]]:
        """(contorno esterno, contorni interni, informazioni, avvisi) di un oggetto curve 2D, come poligoni shapely."""
        from shapely.geometry import LineString
        from shapely.geometry import Polygon as ShPolygon
        from shapely.ops import polygonize, unary_union

        from .project import ProjectError

        try:
            (o,) = self.project.get_objects([object_id])
        except ProjectError as exc:
            raise NarwhalError(f"Profilo: {exc}") from exc
        if o.kind.value != "curve2d":
            raise NarwhalError(f"«{o.name or o.id}» non è un profilo 2D: serve un oggetto da DXF o SVG (curve 2D)")
        gfile = self.project.derived / o.geometry_file
        if gfile.stat().st_size > MAX_PROFILE_BYTES:      # prima di leggerlo: il profilo si elabora nel processo del server
            raise NarwhalError(f"Il profilo «{o.name}» è troppo grande ({gfile.stat().st_size // 2**20} MB): usa un layer solo per il profilo")
        lines = json.loads(gfile.read_text(encoding="utf-8"))["polylines"]
        npts = sum(len(pl) for pl in lines)
        if npts > MAX_PROFILE_POINTS:      # l'unione e la poligonazione girano nel processo del server: budget prima di farle
            raise NarwhalError(f"Il profilo «{o.name}» ha {npts} punti (oltre {MAX_PROFILE_POINTS}): semplifica il disegno o usa un layer solo per il profilo")
        faces = list(polygonize(unary_union([LineString(pl) for pl in lines if len(pl) >= 2])))
        if not faces:
            raise NarwhalError(f"Il profilo «{o.name}» non ha contorni chiusi: chiudi le linee nel disegno (estremi coincidenti)")
        loops = [ShPolygon(f.exterior) for f in faces if f.area > 1e-6]
        outer = max(loops, key=lambda p: p.area)
        outside = [p for p in loops if p is not outer and not outer.contains(p.representative_point())]
        if outside:
            raise NarwhalError(f"Il profilo «{o.name}» contiene {len(outside) + 1} contorni separati: serve un oggetto (layer) per profilo")
        inner = [p for p in loops if p is not outer]
        top = [p for p in inner if not any(q is not p and q.area > p.area and q.contains(p.representative_point()) for q in inner)]
        warnings = []
        if len(top) < len(inner):
            warnings.append(f"profilo «{o.name}»: {len(inner) - len(top)} contorni dentro i fori ignorati (isole)")
        info = {"object_id": o.id, "name": o.name, "layer": o.layer, "holes": len(top)}
        return outer.simplify(0.005), [p.simplify(0.005) for p in top], info, warnings

    @staticmethod
    def _as_outline(poly):
        from ..domain.spec import Circle, Polygon
        from ..drawing import holes as holelib

        if holelib.as_circle(poly):
            # cerchio riconosciuto: centro e diametro ai minimi quadrati, arrotondati al centesimo di mm (i lettori DXF/SVG
            # approssimano gli archi con curve di Bézier, che si scostano di qualche millesimo dal cerchio vero)
            cx, cy, r, _err = holelib.fit_circle(list(poly.exterior.coords)[:-1])
            return Circle(kind="circle", d=round(2 * r, 2), center=(round(cx, 2), round(cy, 2)))
        return Polygon(kind="polygon", points=[(round(x, 4), round(y, 4)) for x, y in list(poly.exterior.coords)[:-1]])

    def _resolve_profiles(self, ps: PartSpec) -> tuple[PartSpec, dict | None, list[str]]:
        s = ps.shape
        if isinstance(s, Extrude) and isinstance(s.outline, FromObject):
            outer, inner, info, w = self._profile_loops(s.outline.object_id)
            shape = s.model_copy(update={"outline": self._as_outline(outer), "holes": [self._as_outline(p) for p in inner] + list(s.holes)})
            return ps.model_copy(update={"shape": shape}), info, w
        if isinstance(s, Revolve) and s.profile_object:
            outer, inner, info, w = self._profile_loops(s.profile_object)
            if inner:
                raise NarwhalError(f"Il profilo di rivoluzione «{info['name']}» ha {len(inner)} contorni interni: serve un solo contorno chiuso")
            pts = [(round(x, 4), round(y, 4)) for x, y in list(outer.exterior.coords)[:-1]]
            shape = s.model_copy(update={"profile": pts, "profile_object": None})
            return ps.model_copy(update={"shape": shape}), info, w
        return ps, None, []

    def build_from_spec(self, spec) -> dict:
        try:
            ps = spec if isinstance(spec, PartSpec) else PartSpec.model_validate(spec)
        except ValidationError as exc:
            raise NarwhalError("Specifica non valida:\n" + _pydantic_message(exc)) from exc
        ps, profile_from, profile_warnings = self._resolve_profiles(ps)
        problems = spec_problems(ps)
        if problems:
            raise NarwhalError("Specifica non valida:\n" + "\n".join(f"- {p}" for p in problems))
        p = self.project
        slug = safe_filename(ps.name)
        gen = p.path("generated")
        gen.mkdir(exist_ok=True)
        model = inside(p.root, gen / f"{slug}{MODEL_EXT.get(self.engine.name, '.step')}")
        spec_file = inside(p.root, gen / f"{slug}.spec.json")
        spec_data = ps.model_dump(mode="json")
        spec_file.write_text(json.dumps(spec_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        try:
            self.engine.build_part(spec_data, model)
        except ValueError as exc:
            raise NarwhalError(f"Costruzione non riuscita: {exc}") from exc
        imp = self.import_model(str(model))
        objs = [o for o in p.objects().values() if o.source_id == imp["source_id"]]
        warnings: list[str] = list(profile_warnings)
        if len(objs) != 1:
            raise NarwhalError(f"Il modello generato contiene {len(objs)} oggetti invece di 1: specifica non gestita")
        obj = objs[0]
        props = {k: v for k, v in {"codice_pezzo": ps.codice_pezzo, "materiale": ps.materiale, "descrizione": ps.descrizione,
                                   "note_lavorazione": ps.note_lavorazione, "direzione_laminazione": ps.direzione_laminazione}.items() if v}
        if isinstance(ps.shape, Plate):
            props["spessore_mm"] = _fmt(ps.shape.thickness)
        elif isinstance(ps.shape, Tube):
            props["diametro_mm"], props["spessore_mm"] = _fmt(ps.shape.outer_diameter), _fmt(ps.shape.wall)
        props.update(ps.attributes)
        if props:
            self.set_part_properties(properties=props, object_ids=[obj.id], author="build_from_spec",
                                     note=f"Generato da specifica: {ps.name}")
        d = self.engine.describe([obj], p.derived)[0]
        mats = load_yaml("materials.yaml", p.root).get("materials", {})
        dens = (mats.get(ps.materiale or "") or {}).get("density_kg_m3")
        mass = round(d["volume_mm3"] * 1e-9 * float(dens), 4) if dens and d.get("volume_mm3") else None
        if not ps.materiale:
            warnings.append("materiale non indicato: massa non calcolabile e distinta incompleta")
        elif dens is None:
            warnings.append(f"materiale «{ps.materiale}» senza densità in materials.yaml: massa non calcolabile")
        required = (load_yaml("conventions.yaml", p.root).get("user_text") or {}).get("required", [])
        missing = [k for k in required if not props.get(k)]
        if missing:
            warnings.append(f"dati di produzione mancanti: {', '.join(missing)} (passali in `attributes` o con set_part_properties)")
        if d.get("is_valid") is False or d.get("is_solid") is False:
            warnings.append("il solido generato non risulta valido o chiuso: controlla le misure")
        if imp.get("replaced"):
            warnings.append(f"nuova versione di «{ps.name}»: ha sostituito la precedente (usa compare_revisions per vedere cosa è cambiato)")
        return {"status": "BOZZA", "object": {"id": obj.id, "name": obj.name, "codice": ps.codice_pezzo or ""}, "source_id": imp["source_id"],
                "already_imported": imp.get("already_imported", False), "replaced": imp.get("replaced"),
                "model_file": str(model.relative_to(p.root)), "spec_file": str(spec_file.relative_to(p.root)),
                "shape": ps.shape.shape, "profile_from": profile_from, "fidelity": obj.fidelity.value, "bbox_mm": [round(c, 2) for c in obj.bbox],
                "volume_mm3": round(d["volume_mm3"], 2) if d.get("volume_mm3") else None, "mass_kg": mass, "warnings": warnings,
                "note": "Pezzo generato da una specifica: le misure vanno confermate con chi lo ha richiesto, stato BOZZA.",
                "next": ["verify_part e check_manufacturability sul pezzo", "quick_sheet per la tavola",
                         "per cambiare una misura richiama build_from_spec con lo stesso nome: sostituisce la versione precedente"]}
