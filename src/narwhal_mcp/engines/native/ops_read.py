"""Lettura dei formati in ingresso (dentro il worker). Ogni funzione ritorna un dict compatibile con `ReadResult`.

Normalizzazione: unità in mm, un oggetto per solido/mesh/layer, geometria scritta in `derived_dir`, fedeltà dichiarata.
"""

import json
import math
from pathlib import Path

from . import occ

UNIT_TO_MM = {"Millimeters": 1.0, "Centimeters": 10.0, "Meters": 1000.0, "Kilometers": 1e6, "Microns": 1e-3,
              "Inches": 25.4, "Feet": 304.8, "Yards": 914.4, "Miles": 1609344.0}


def _obj(src: str, n: int, *, name, layer, type_, kind, fidelity, attrs, bbox, gfile) -> dict:
    return {"id": f"{src}-{n:04d}", "name": name, "layer": layer, "type": type_, "kind": kind, "fidelity": fidelity,
            "attributes": attrs, "bbox": bbox, "geometry_file": gfile, "source_id": src}


def _health(objs: list[dict], extra: dict) -> dict:
    sigs = [(tuple(round(v, 2) for v in o["bbox"]), o["type"]) for o in objs if o.get("bbox")]
    return {"objects": len(objs), "duplicates": len(sigs) - len(set(sigs)),
            "empty": sum(1 for o in objs if not o.get("bbox")), **extra}


# --- STEP -----------------------------------------------------------------------------------------------------------
def read_step(path: Path, derived_dir: Path, units: str | None = None) -> dict:
    from OCP.collections import Sequence_TDF_Label as Labels
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool

    src = derived_dir.name
    derived_dir.mkdir(parents=True, exist_ok=True)
    app = XCAFApp_Application.GetApplication_s()
    doc = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
    app.NewDocument(TCollection_ExtendedString("MDTV-XCAF"), doc)
    rd = STEPCAFControl_Reader()
    rd.SetNameMode(True)
    if rd.ReadFile(str(path)) != IFSelect_RetDone:
        raise ValueError("File STEP non leggibile")
    rd.Transfer(doc)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

    def name_of(label) -> str:
        n = TDataStd_Name()
        return n.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(), n) else ""

    leaves: list[tuple[str, list[str], object]] = []   # (nome, percorso assieme, forma)

    def walk(label, trail: list[str]) -> None:
        nm = name_of(label)
        if XCAFDoc_ShapeTool.IsAssembly_s(label):
            comps = Labels()
            XCAFDoc_ShapeTool.GetComponents_s(label, comps)
            for i in range(1, comps.Length() + 1):
                walk(comps.Value(i), trail + ([nm] if nm else []))
        elif XCAFDoc_ShapeTool.IsReference_s(label):
            ref = TDF_Label()
            XCAFDoc_ShapeTool.GetReferredShape_s(label, ref)
            shape = XCAFDoc_ShapeTool.GetShape_s(label)  # con la posizione del componente
            if XCAFDoc_ShapeTool.IsAssembly_s(ref):
                comps = Labels()
                XCAFDoc_ShapeTool.GetComponents_s(ref, comps)
                tr = trail + ([name_of(ref)] if name_of(ref) else [])
                for i in range(1, comps.Length() + 1):
                    walk(comps.Value(i), tr)
            else:
                leaves.append((name_of(ref) or nm, trail, shape))
        else:
            leaves.append((nm, trail, XCAFDoc_ShapeTool.GetShape_s(label)))

    free = Labels()
    st.GetFreeShapes(free)
    for i in range(1, free.Length() + 1):
        walk(free.Value(i), [])

    objs, warnings, n = [], [], 0
    for nm, trail, shape in leaves:
        parts = [s for s in occ.explore(shape, occ.SOLID)] or [shape]   # compound di più solidi -> un oggetto ciascuno
        for k, part in enumerate(parts, 1):
            n += 1
            label = nm or f"Solido {n}"
            if len(parts) > 1:
                label = f"{label}#{k}"
            occ.write_brep(part, derived_dir / f"{n:04d}.brep")
            objs.append(_obj(src, n, name=label, layer="::".join(trail), type_="Brep", kind="brep", fidelity="exact",
                             attrs={}, bbox=occ.bbox(part), gfile=f"{src}/{n:04d}.brep"))
    if not objs:
        warnings.append("Il file STEP non contiene solidi")
    return {"objects": objs, "units": "mm", "warnings": warnings, "health": _health(objs, {"format": "step"})}


# --- 3DM ------------------------------------------------------------------------------------------------------------
def _layer_paths(f3) -> dict:
    layers = {i: l for i, l in enumerate(f3.Layers)}
    by_id = {str(l.Id): l for l in layers.values()}

    def path(l):
        parts = [l.Name]
        seen = set()
        while str(l.ParentLayerId) in by_id and str(l.ParentLayerId) not in seen and str(l.ParentLayerId) != "00000000-0000-0000-0000-000000000000":
            seen.add(str(l.ParentLayerId))
            l = by_id[str(l.ParentLayerId)]
            parts.append(l.Name)
        return "::".join(reversed(parts))

    return {i: path(l) for i, l in layers.items()}


def _user_text(geo, attrs) -> dict:
    out = {}
    try:
        for kv in attrs.GetUserStrings():
            out[str(kv[0])] = str(kv[1])
    except Exception:  # noqa: BLE001
        pass
    return out


def read_3dm(path: Path, derived_dir: Path, units: str | None = None) -> dict:
    """3DM: B-rep -> OCC con controllo; se fallisce, mesh memorizzata nel file; altrimenti si salta con avviso."""
    import rhino3dm as r

    from . import convert3dm

    src = derived_dir.name
    derived_dir.mkdir(parents=True, exist_ok=True)
    f3 = r.File3dm.Read(str(path))
    if f3 is None:
        raise ValueError("File 3DM non leggibile")
    unit_name = str(f3.Settings.ModelUnitSystem).split(".")[-1]
    factor = UNIT_TO_MM.get(units and units.capitalize() or unit_name)
    warnings: list[str] = []
    if factor is None:
        factor = 1.0
        warnings.append(f"Unità {unit_name} non riconosciute: assunti mm")
    layers = _layer_paths(f3)

    objs, n = [], 0
    stats = {"exact": 0, "mesh": 0, "skipped": 0}
    for o in f3.Objects:
        geo, at = o.Geometry, o.Attributes
        otype = type(geo).__name__
        name = at.Name or ""
        layer = layers.get(at.LayerIndex, "")
        label = name or f"{otype} {n + 1}"
        if otype in ("Brep", "Extrusion", "Surface", "NurbsSurface"):
            res = convert3dm.convert(geo, factor)
        elif otype == "Mesh":
            res = convert3dm.convert_mesh(geo, factor)
        else:
            stats["skipped"] += 1
            if otype not in ("Point", "TextDot", "Hatch", "Curve", "NurbsCurve", "PolylineCurve", "LineCurve", "ArcCurve"):
                warnings.append(f"Oggetto «{label}» ({otype}) non supportato: ignorato")
            continue
        if res is None or isinstance(res, dict):
            stats["skipped"] += 1
            why = res["reason"] if isinstance(res, dict) else "oggetto vuoto"
            warnings.append(f"«{label}» ({layer or 'senza layer'}): {why} e nessuna mesh nel file: esporta in STEP da Rhino")
            continue
        n += 1
        kind, fidelity, payload, bbox, warn = res
        if warn:
            warnings.append(f"«{label}»: {warn}")
        if kind == "brep":
            occ.write_brep(payload, derived_dir / f"{n:04d}.brep")
            gfile = f"{src}/{n:04d}.brep"
        else:
            payload.export(str(derived_dir / f"{n:04d}.ply"))
            gfile = f"{src}/{n:04d}.ply"
        stats[fidelity] += 1
        objs.append(_obj(src, n, name=label, layer=layer, type_="Brep" if kind == "brep" else "Mesh", kind=kind,
                         fidelity=fidelity, attrs=_user_text(geo, at), bbox=bbox, gfile=gfile))
    health = _health(objs, {"format": "3dm", "conversion": stats, "file_units": unit_name})
    if stats["mesh"]:
        warnings.append(f"{stats['mesh']} oggetti letti solo come mesh (fedeltà 'mesh'): linee nascoste e sezioni approssimate")
    return {"objects": objs, "units": "mm", "warnings": warnings, "health": health}


# --- STL / OBJ ------------------------------------------------------------------------------------------------------
def read_mesh(path: Path, derived_dir: Path, units: str | None = None) -> dict:
    import trimesh

    src = derived_dir.name
    derived_dir.mkdir(parents=True, exist_ok=True)
    loaded = trimesh.load(str(path), force=None)
    geoms = dict(loaded.geometry) if hasattr(loaded, "geometry") else {path.stem: loaded}
    factor = UNIT_TO_MM.get((units or "Millimeters").capitalize(), 1.0)
    warnings = [] if units else ["Il formato non contiene le unità: assunti mm (usa il parametro units per cambiarle)"]
    objs, n = [], 0
    for name, m in geoms.items():
        if not isinstance(m, trimesh.Trimesh) or len(m.faces) == 0:
            continue
        n += 1
        m = m.copy()
        m.apply_scale(factor)
        m.export(str(derived_dir / f"{n:04d}.ply"))
        b = m.bounds
        objs.append(_obj(src, n, name=str(name), layer="", type_="Mesh", kind="mesh", fidelity="mesh", attrs={},
                         bbox=[*map(float, b[0]), *map(float, b[1])], gfile=f"{src}/{n:04d}.ply"))
    health = _health(objs, {"format": path.suffix.lower().lstrip("."),
                            "non_watertight": sum(1 for o in objs if not _watertight(derived_dir / Path(o["geometry_file"]).name))})
    warnings.append("Mesh: fedeltà 'mesh' (sezioni e viste approssimate, linee nascoste non calcolate)")
    return {"objects": objs, "units": "mm", "warnings": warnings, "health": health}


def _watertight(p: Path) -> bool:
    import trimesh

    return bool(trimesh.load(str(p), force="mesh").is_watertight)


# --- DXF ------------------------------------------------------------------------------------------------------------
def read_dxf(path: Path, derived_dir: Path, units: str | None = None) -> dict:
    import ezdxf
    from ezdxf import path as dxfpath

    src = derived_dir.name
    derived_dir.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.readfile(str(path))
    code = doc.header.get("$INSUNITS", 0)
    unit = {1: "Inches", 2: "Feet", 4: "Millimeters", 5: "Centimeters", 6: "Meters"}.get(code)
    warnings: list[str] = []
    if units:
        unit = units.capitalize()
    if unit is None:
        unit = "Millimeters"
        warnings.append("DXF senza unità ($INSUNITS): assunti mm")
    factor = UNIT_TO_MM.get(unit, 1.0)
    by_layer: dict[str, list[list[list[float]]]] = {}
    ignored: dict[str, int] = {}
    for e in doc.modelspace():
        t = e.dxftype()
        if t in ("LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "ELLIPSE", "SPLINE"):
            try:
                pts = [[v.x * factor, v.y * factor] for v in dxfpath.make_path(e).flattening(0.05 / max(factor, 1e-9))]
            except Exception:  # noqa: BLE001
                ignored[t] = ignored.get(t, 0) + 1
                continue
            if len(pts) >= 2:
                by_layer.setdefault(e.dxf.layer, []).append(pts)
        else:
            ignored[t] = ignored.get(t, 0) + 1
    if ignored:
        warnings.append("Entità DXF ignorate (solo curve 2D in Fase 1): " + ", ".join(f"{k}×{v}" for k, v in sorted(ignored.items())))
    objs, n = [], 0
    for layer, lines in sorted(by_layer.items()):
        n += 1
        (derived_dir / f"{n:04d}.json").write_text(json.dumps({"polylines": lines}), encoding="utf-8")
        xs = [p[0] for pl in lines for p in pl]
        ys = [p[1] for pl in lines for p in pl]
        objs.append(_obj(src, n, name=layer, layer=layer, type_="Curve", kind="curve2d", fidelity="exact", attrs={},
                         bbox=[min(xs), min(ys), 0.0, max(xs), max(ys), 0.0], gfile=f"{src}/{n:04d}.json"))
    return {"objects": objs, "units": "mm", "warnings": warnings, "health": _health(objs, {"format": "dxf", "file_units": unit})}
