"""Esportazione del modello nei formati P2 (dentro il worker): IGES, 3MF, glTF binario (GLB), 3DM.

STEP, STL, OBJ e PLY sono in ops_geom.export_model. Ogni funzione ritorna {"files": [...], "warnings": [...]}.
"""

from pathlib import Path

from . import occ
from .ops_geom import load, tessellate


def _mesh_objects(root: Path, objs: list[dict], warnings: list[str], what: str) -> list[tuple[str, object]]:
    import trimesh

    out = []
    for o in objs:
        g = load(root, o)
        name = o.get("name") or o["id"]
        if o["kind"] == "brep":
            v, f = tessellate(g)
            if len(f):
                out.append((name, trimesh.Trimesh(v, f, process=True)))
        elif o["kind"] == "mesh":
            out.append((name, g))
        else:
            warnings.append(f"«{name}» (curve 2D) non esportabile in {what}")
    if not out:
        raise ValueError(f"Nessuna geometria 3D da esportare in {what}")
    return out


def export_3mf(root: Path, objs: list[dict], path: Path) -> dict:
    from . import threemf

    warnings: list[str] = ["3MF: i B-rep sono tassellati (fedeltà 'mesh'); unità millimetri"]
    threemf.write(path, _mesh_objects(root, objs, warnings, "3MF"))
    return {"files": [str(path)], "warnings": warnings}


def export_glb(root: Path, objs: list[dict], path: Path) -> dict:
    import trimesh

    warnings: list[str] = ["glTF: per specifica in metri (il modello è convertito da mm); i B-rep sono tassellati (fedeltà 'mesh')"]
    scene, seen = trimesh.Scene(), {}
    for name, m in _mesh_objects(root, objs, warnings, "glTF"):
        m = m.copy()
        m.apply_scale(0.001)
        seen[name] = seen.get(name, 0) + 1
        node = name if seen[name] == 1 else f"{name}#{seen[name]}"
        scene.add_geometry(m, node_name=node, geom_name=node)
    path.write_bytes(scene.export(file_type="glb"))
    return {"files": [str(path)], "warnings": warnings}


def export_iges(root: Path, objs: list[dict], path: Path) -> dict:
    from OCP.IGESControl import IGESControl_Writer

    warnings: list[str] = []
    w = IGESControl_Writer("MM", 1)      # modo 1: solidi B-rep (entità 186) invece di sole facce
    n = 0
    for o in objs:
        if o["kind"] != "brep":
            warnings.append(f"«{o['name']}» ({o['kind']}) non esportabile in IGES: serve un B-rep")
            continue
        w.AddShape(load(root, o))
        n += 1
    if not n:
        raise ValueError("Nessun B-rep da esportare in IGES")
    w.ComputeModel()
    if not w.Write(str(path)):
        raise ValueError("Scrittura IGES fallita")
    return {"files": [str(path)], "warnings": warnings}


def export_3dm(root: Path, objs: list[dict], path: Path) -> dict:
    """3DM per tornare a Rhino: layer, nomi e user text si conservano; i B-rep diventano mesh (per la forma esatta usa STEP)."""
    import rhino3dm

    f = rhino3dm.File3dm()
    f.Settings.ModelUnitSystem = rhino3dm.UnitSystem.Millimeters
    layers: dict[str, int] = {}

    def layer_index(full: str) -> int:
        full = full or "Narwhal"
        parent_id, parts = None, full.split("::")
        for k in range(len(parts)):
            key = "::".join(parts[: k + 1])
            if key not in layers:
                ly = rhino3dm.Layer()
                ly.Name = parts[k]
                if parent_id is not None:
                    ly.ParentLayerId = parent_id
                layers[key] = f.Layers.Add(ly)
            parent_id = f.Layers[layers[key]].Id
        return layers[full]

    warnings = ["3DM: i B-rep diventano mesh (fedeltà 'mesh') perché rhino3dm non scrive B-rep: per la forma esatta usa STEP. "
                "Si conservano layer, nomi e user text; colori e materiali no."]
    n = 0
    for o in objs:
        g = load(root, o)
        attrs = rhino3dm.ObjectAttributes()
        attrs.Name = o.get("name") or o["id"]
        attrs.LayerIndex = layer_index(o.get("layer", ""))
        for k, v in (o.get("attributes") or {}).items():
            attrs.SetUserString(str(k), str(v))
        if o["kind"] == "curve2d":
            for pl in g["polylines"]:
                pts = rhino3dm.Point3dList(len(pl))
                for x, y in pl:
                    pts.Add(float(x), float(y), 0.0)
                f.Objects.AddCurve(rhino3dm.PolylineCurve(pts), attrs)
            n += 1
            continue
        if o["kind"] == "brep":
            import numpy as np

            v, fc = tessellate(g)
        else:
            v, fc = g.vertices, g.faces
        if not len(fc):
            warnings.append(f"«{attrs.Name}»: nessuna faccia da esportare")
            continue
        mesh = rhino3dm.Mesh()
        for x, y, z in v:
            mesh.Vertices.Add(float(x), float(y), float(z))
        for a, b, c in fc:
            mesh.Faces.AddFace(int(a), int(b), int(c))
        mesh.Normals.ComputeNormals()
        mesh.Compact()
        f.Objects.AddMesh(mesh, attrs)
        n += 1
    if not n:
        raise ValueError("Nessuna geometria da esportare in 3DM")
    if not f.Write(str(path), 7):
        raise ValueError("Scrittura 3DM fallita")
    return {"files": [str(path)], "warnings": warnings}


WRITERS = {"3mf": export_3mf, "glb": export_glb, "iges": export_iges, "3dm": export_3dm}
