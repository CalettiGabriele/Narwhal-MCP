"""Operazioni geometriche (dentro il worker): descrizione, sezione, vista (HLR), esportazione modello.

Tutte le coordinate 2D sono (u, v) = (p·xdir, p·up) in coordinate mondo assolute, con xdir = up × (−look).
"""

import json
import math
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, MultiLineString, Polygon
from shapely.ops import linemerge, polygonize

from . import occ


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _unit(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return [c / n for c in v]


def axes(look, up):
    look, up = _unit(look), _unit(up)
    return look, up, _unit(_cross(up, [-c for c in look]))


def _uv(p, xdir, up):
    return (round(sum(p[i] * xdir[i] for i in range(3)), 5), round(sum(p[i] * up[i] for i in range(3)), 5))


def load(root: Path, obj: dict):
    """Carica la geometria di un oggetto: shape OCC, Trimesh o dict di polilinee."""
    p = root / obj["geometry_file"]
    if obj["kind"] == "brep":
        return occ.read_brep(p)
    if obj["kind"] == "mesh":
        import trimesh

        return trimesh.load(str(p), force="mesh")
    return json.loads(p.read_text(encoding="utf-8"))


# --- descrizione ----------------------------------------------------------------------------------------------------
def describe(root: Path, objs: list[dict]) -> list[dict]:
    from OCP.BRepCheck import BRepCheck_Analyzer

    out = []
    for o in objs:
        g = load(root, o)
        d = {"id": o["id"], "kind": o["kind"], "fidelity": o["fidelity"]}
        if o["kind"] == "brep":
            d.update(occ.props(g))
            d.update({"faces": occ.count(g, occ.FACE), "solids": occ.count(g, occ.SOLID),
                      "is_solid": occ.count(g, occ.SOLID) > 0, "is_valid": bool(BRepCheck_Analyzer(g).IsValid())})
        elif o["kind"] == "mesh":
            vol = float(abs(g.volume)) if g.is_watertight else 0.0
            c = g.center_mass if g.is_watertight else g.centroid
            d.update({"faces": int(len(g.faces)), "is_solid": bool(g.is_watertight), "is_valid": bool(g.is_watertight),
                      "volume_mm3": vol, "area_mm2": float(g.area), "centroid": [float(x) for x in c]})
        else:
            lines = g["polylines"]
            d.update({"polylines": len(lines), "length_mm": float(sum(sum(math.dist(a, b) for a, b in zip(pl, pl[1:])) for pl in lines))})
        out.append(d)
    return out


# --- sezione --------------------------------------------------------------------------------------------------------
def _poly_regions(polys: list[Polygon]):
    """Polygonize produce anche i fori come facce piene: si ricostruisce con la profondità di contenimento (pari = esterno)."""
    polys = sorted(polys, key=lambda p: -p.area)
    depth = [sum(1 for q in polys[:i] if q.contains(p.representative_point())) for i, p in enumerate(polys)]
    shells = []
    for i, p in enumerate(polys):
        if depth[i] % 2 == 0:
            holes = [list(q.exterior.coords) for j, q in enumerate(polys) if depth[j] == depth[i] + 1 and p.contains(q.representative_point())]
            shells.append((list(p.exterior.coords), holes))
    return shells


def section(root: Path, objs: list[dict], origin, normal, look, up) -> dict:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Section
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

    look, up, xdir = axes(look, up)
    regions, lines, skipped, warnings = [], [], [], []
    fidelity = "exact"
    for o in objs:
        g = load(root, o)
        if o["kind"] == "brep":
            b = o["bbox"]
            diag = math.dist(b[:3], b[3:])
            center = [(b[i] + b[i + 3]) / 2 for i in range(3)]
            s = math.dist(center, origin) + diag * 2 + 1
            plane = gp_Pln(gp_Pnt(*origin), gp_Dir(*normal))
            pf = BRepBuilderAPI_MakeFace(plane, -s, s, -s, s).Face()
            if occ.count(g, occ.SOLID):
                cut = BRepAlgoAPI_Common(g, pf).Shape()
                for f in occ.explore(cut, occ.FACE):
                    ext, holes = occ.face_loops(occ.as_face(f))
                    if len(ext) < 3:
                        continue
                    allp = ext + [p for h in holes for p in h]
                    xs = [[p[i] for p in allp] for i in range(3)]
                    regions.append({"exterior": [_uv(p, xdir, up) for p in ext],
                                    "holes": [[_uv(p, xdir, up) for p in h] for h in holes], "source_id": o["id"],
                                    "bbox3d": [min(xs[0]), min(xs[1]), min(xs[2]), max(xs[0]), max(xs[1]), max(xs[2])]})
            else:  # guscio/superficie: solo curve di intersezione, regioni dedotte se chiuse
                sec = BRepAlgoAPI_Section(g, plane).Shape()
                segs = []
                for e in occ.explore(sec, occ.EDGE):
                    pts = occ.edge_points(occ.as_edge(e))
                    if len(pts) >= 2:
                        segs.append(LineString([_uv(p, xdir, up) for p in pts]))
                polys = list(polygonize(linemerge(MultiLineString(segs)))) if segs else []
                for ext, holes in _poly_regions(polys):
                    regions.append({"exterior": [(x, y) for x, y in ext[:-1]], "holes": [[(x, y) for x, y in h[:-1]] for h in holes],
                                    "source_id": o["id"], "bbox3d": o["bbox"]})
                if segs and not polys:
                    lines += [[(x, y) for x, y in s.coords] for s in segs]
                warnings.append(f"«{o['name']}»: superficie non solida, regioni dedotte dalle curve di intersezione")
        elif o["kind"] == "mesh":
            import trimesh

            fidelity = "mesh"
            segs3 = trimesh.intersections.mesh_plane(g, normal, origin, return_faces=False)
            segs = [LineString([_uv(a, xdir, up), _uv(b, xdir, up)]) for a, b in segs3 if True]
            if segs:
                merged = linemerge(MultiLineString(segs))
                polys = list(polygonize(merged))
                pts3 = np.asarray(segs3).reshape(-1, 3)
                bb3 = [*map(float, pts3.min(axis=0)), *map(float, pts3.max(axis=0))]
                for ext, holes in _poly_regions(polys):
                    regions.append({"exterior": [(x, y) for x, y in ext[:-1]], "holes": [[(x, y) for x, y in h[:-1]] for h in holes],
                                    "source_id": o["id"], "bbox3d": bb3})
                if not polys:
                    lines += [[(x, y) for x, y in s.coords] for s in (merged.geoms if hasattr(merged, "geoms") else [merged])]
        else:
            skipped.append({"id": o["id"], "type": o["type"], "reason": "curve 2D: nessuna sezione"})
    if fidelity == "mesh":
        warnings.append("Sezione da mesh: contorno approssimato (fedeltà 'mesh')")
    return {"kind": "section", "lines": {"section": [{"points": l, "closed": False} for l in lines]} if lines else {},
            "regions": regions, "look": look, "up": up, "fidelity": fidelity, "warnings": warnings, "skipped": skipped}


# --- vista ----------------------------------------------------------------------------------------------------------
def _hlr(shapes, look, up, xdir):
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape

    ax = gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*[-c for c in look]), gp_Dir(*xdir))
    algo = HLRBRep_Algo()
    for s in shapes:
        algo.Add(s)
    algo.Projector(HLRAlgo_Projector(ax))
    algo.Update()
    algo.Hide()
    t = HLRBRep_HLRToShape(algo)
    vis = [t.VCompound(), t.Rg1LineVCompound(), t.OutLineVCompound()]
    hid = [t.HCompound(), t.Rg1LineHCompound(), t.OutLineHCompound()]
    return vis, hid


def _edges_2d(comps) -> list[list[tuple[float, float]]]:
    out = []
    for c in comps:
        if c is None or c.IsNull():
            continue
        for e in occ.explore(c, occ.EDGE):
            pts = occ.edge_points(occ.as_edge(e))
            if len(pts) >= 2:
                out.append([(round(p[0], 5), round(p[1], 5)) for p in pts])
    return out


def view(root: Path, objs: list[dict], look, up, hidden_lines: bool) -> dict:
    look, up, xdir = axes(look, up)
    shapes, meshes, curves, skipped, warnings = [], [], [], [], []
    for o in objs:
        g = load(root, o)
        (shapes if o["kind"] == "brep" else meshes if o["kind"] == "mesh" else curves).append((o, g))
    visible, hidden = [], []
    if shapes:
        vis, hid = _hlr([g for _o, g in shapes], look, up, xdir)
        visible += _edges_2d(vis)
        if hidden_lines:
            hidden += _edges_2d(hid)
    fidelity = "exact"
    for o, m in meshes:
        fidelity = "mesh"
        visible += _mesh_feature_edges(m, xdir, up)
    if meshes:
        warnings.append("Mesh: spigoli vivi e contorno proiettati, linee nascoste non calcolate (fedeltà 'mesh')")
        if hidden_lines:
            warnings.append("hidden_lines ignorato per le mesh")
    for o, c in curves:
        for pl in c["polylines"]:
            visible.append([_uv((x, y, 0.0), xdir, up) for x, y in pl])
    lines = {"visible": [{"points": l, "closed": False} for l in visible]}
    if hidden:
        lines["hidden"] = [{"points": l, "closed": False} for l in hidden]
    return {"kind": "view", "lines": lines, "regions": [], "look": look, "up": up, "fidelity": fidelity,
            "warnings": warnings, "skipped": skipped}


def _mesh_feature_edges(mesh, xdir, up, angle_deg: float = 30.0):
    """Spigoli con diedro > soglia e bordi aperti, proiettati su (u, v)."""
    v = mesh.vertices
    edges = []
    adj = mesh.face_adjacency
    if len(adj):
        sharp = mesh.face_adjacency_angles > math.radians(angle_deg)
        edges += [tuple(e) for e in mesh.face_adjacency_edges[sharp]]
    # bordi appartenenti a una sola faccia
    e_all = mesh.edges_sorted
    uniq, counts = np.unique(e_all, axis=0, return_counts=True)
    edges += [tuple(e) for e in uniq[counts == 1]]
    segs = [LineString([_uv(v[a], xdir, up), _uv(v[b], xdir, up)]) for a, b in edges]
    if not segs:
        return []
    merged = linemerge(MultiLineString(segs))
    return [[(x, y) for x, y in g.coords] for g in getattr(merged, "geoms", [merged])]


# --- pezzo piastra: faccia piana principale -----------------------------------------------------------------------------
def plate_info(root: Path, objs: list[dict]) -> list[dict]:
    """Per oggetto: normale uscente e area della faccia piana più grande, spessore stimato (volume / area) e se è una piastra."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_REVERSED

    out = []
    for o in objs:
        g = load(root, o)
        info = {"id": o["id"], "plate": False}
        if o["kind"] == "brep":
            best = None
            for f in occ.explore(g, occ.FACE):
                face = occ.as_face(f)
                surf = BRepAdaptor_Surface(face)
                if surf.GetType() == GeomAbs_Plane:
                    n = surf.Plane().Axis().Direction()
                else:   # piano rappresentato da una NURBS (tipico dei 3DM): controllo di planarità con tolleranza 0,01 mm
                    from OCP.BRep import BRep_Tool
                    from OCP.GeomLib import GeomLib_IsPlanarSurface

                    chk = GeomLib_IsPlanarSurface(BRep_Tool.Surface_s(face), 1e-2)
                    if not chk.IsPlanar():
                        continue
                    n = chk.Plan().Axis().Direction()
                area = occ.props(face)["area_mm2"]
                if best is None or area > best[0]:
                    v = [n.X(), n.Y(), n.Z()]
                    if face.Orientation() == TopAbs_REVERSED:
                        v = [-c for c in v]
                    best = (area, v)
            d = occ.props(g)
            if best and d["volume_mm3"] > 0:
                t = d["volume_mm3"] / best[0]
                info.update(normal=best[1], face_area=best[0], thickness=t, plate=bool(t < 0.12 * math.sqrt(best[0])))
        out.append(info)
    return out


# --- spigoli 3D (visualizzatore interattivo) --------------------------------------------------------------------
def edges3d(root: Path, objs: list[dict], deflection: float) -> dict:
    """Per oggetto: spigoli come polilinee 3D (B-rep: edge discretizzati; mesh: spigoli vivi e bordi; curve: polilinee)."""
    out = {}
    for o in objs:
        g = load(root, o)
        lines: list[list[tuple[float, float, float]]] = []
        if o["kind"] == "brep":
            for e in occ.explore(g, occ.EDGE):
                pts = occ.edge_points(occ.as_edge(e), deflection)
                if len(pts) >= 2:
                    lines.append(pts)
        elif o["kind"] == "mesh":
            v = g.vertices
            edges = []
            if len(g.face_adjacency):
                sharp = g.face_adjacency_angles > math.radians(30.0)
                edges += [tuple(e) for e in g.face_adjacency_edges[sharp]]
            uniq, counts = np.unique(g.edges_sorted, axis=0, return_counts=True)
            edges += [tuple(e) for e in uniq[counts == 1]]
            lines += [[tuple(v[a]), tuple(v[b])] for a, b in edges]
        else:
            lines += [[(x, y, 0.0) for x, y in pl] for pl in g["polylines"]]
        seen, uniq = set(), []
        for pl in lines:   # gli edge condivisi tra facce compaiono più volte nell'esplorazione
            r = [(round(float(x), 2), round(float(y), 2), round(float(z), 2)) for x, y, z in pl]
            key = (min(r[0], r[-1]), max(r[0], r[-1]), r[len(r) // 2])
            if key not in seen:
                seen.add(key)
                uniq.append(r)
        out[o["id"]] = uniq
    return {"edges": out}


# --- esportazione modello -------------------------------------------------------------------------------------------
def tessellate(shape, deflection: float = 0.1):
    """Triangolazione di una forma OCC -> (vertici, facce)."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location

    BRepMesh_IncrementalMesh(shape, deflection, False, 0.5, True)
    verts, faces, off = [], [], 0
    for f in occ.explore(shape, occ.FACE):
        face = occ.as_face(f)
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None:
            continue
        trsf = loc.Transformation()
        for i in range(1, tri.NbNodes() + 1):
            p = tri.Node(i).Transformed(trsf)
            verts.append((p.X(), p.Y(), p.Z()))
        rev = face.Orientation() == TopAbs_REVERSED
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            faces.append((a - 1 + off, c - 1 + off, b - 1 + off) if rev else (a - 1 + off, b - 1 + off, c - 1 + off))
        off += tri.NbNodes()
    return np.array(verts), np.array(faces)


def export_model(root: Path, objs: list[dict], fmt: str, path: Path) -> dict:
    import trimesh

    fmt = fmt.lower()
    warnings = []
    if fmt == "step":
        from OCP.BRep import BRep_Builder
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
        from OCP.TopoDS import TopoDS_Compound

        comp, b = TopoDS_Compound(), BRep_Builder()
        b.MakeCompound(comp)
        n = 0
        for o in objs:
            if o["kind"] != "brep":
                warnings.append(f"«{o['name']}» ({o['kind']}) non esportabile in STEP: serve un B-rep")
                continue
            b.Add(comp, load(root, o))
            n += 1
        if not n:
            raise ValueError("Nessun B-rep da esportare in STEP")
        w = STEPControl_Writer()
        w.Transfer(comp, STEPControl_AsIs)
        if w.Write(str(path)) != IFSelect_RetDone:
            raise ValueError("Scrittura STEP fallita")
        return {"files": [str(path)], "warnings": warnings}
    if fmt in ("stl", "obj"):
        meshes = []
        for o in objs:
            g = load(root, o)
            if o["kind"] == "brep":
                v, f = tessellate(g)
                if len(f):
                    meshes.append(trimesh.Trimesh(v, f, process=True))
            elif o["kind"] == "mesh":
                meshes.append(g)
            else:
                warnings.append(f"«{o['name']}» (curve 2D) non esportabile come mesh")
        if not meshes:
            raise ValueError("Nessuna geometria 3D da esportare")
        trimesh.util.concatenate(meshes).export(str(path))
        return {"files": [str(path)], "warnings": warnings}
    raise ValueError(f"Formato di modello non supportato: {fmt} (STEP, STL, OBJ; gli altri sono previsti in Fase 2)")
