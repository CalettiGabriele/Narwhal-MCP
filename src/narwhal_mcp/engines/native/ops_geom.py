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
    """Per oggetto: normale uscente e area della faccia piana più grande, spessore e se è una lamiera PIANA.

    È piana se la faccia più grande ha di fronte facce parallele (normale opposta) di area simile, tutte alla stessa distanza,
    e il volume vale area × distanza: così una lamiera piegata, a gradini o a spessore variabile non passa per piana (il suo
    sviluppo non è la proiezione)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_REVERSED

    out = []
    for o in objs:
        g = load(root, o)
        info = {"id": o["id"], "plate": False}
        if o["kind"] == "brep":
            planes = []           # (area, normale uscente, punto del piano)
            for f in occ.explore(g, occ.FACE):
                face = occ.as_face(f)
                surf = BRepAdaptor_Surface(face)
                if surf.GetType() == GeomAbs_Plane:
                    pl = surf.Plane()
                else:   # piano rappresentato da una NURBS (tipico dei 3DM): controllo di planarità con tolleranza 0,01 mm
                    from OCP.BRep import BRep_Tool
                    from OCP.GeomLib import GeomLib_IsPlanarSurface

                    chk = GeomLib_IsPlanarSurface(BRep_Tool.Surface_s(face), 1e-2)
                    if not chk.IsPlanar():
                        continue
                    pl = chk.Plan()
                n, loc = pl.Axis().Direction(), pl.Location()
                v = [n.X(), n.Y(), n.Z()]
                if face.Orientation() == TopAbs_REVERSED:
                    v = [-c for c in v]
                planes.append((occ.props(face)["area_mm2"], v, [loc.X(), loc.Y(), loc.Z()]))
            best = None
            for area, v, p in planes:
                # a parità di area (le due facce di una lamiera) si guarda dalla faccia rivolta verso l'asse positivo
                # dominante: la vista non risulta specchiata rispetto al modello
                k = max(range(3), key=lambda i: abs(v[i]))
                if best is None or area > best[0] * (1 + 1e-6) or (abs(area - best[0]) <= best[0] * 1e-6 and v[k] > 0 > best[1][k]):
                    best = (area, v, p)
            d = occ.props(g)
            if best and d["volume_mm3"] > 0:
                area, n, p0 = best
                t = d["volume_mm3"] / area
                info.update(normal=n, face_area=area, thickness=t, plane_point=p0)
                opp = [(a, abs(sum((q[i] - p0[i]) * n[i] for i in range(3)))) for a, v, q in planes
                       if sum(v[i] * n[i] for i in range(3)) < -0.999]
                reason = None
                if not opp:
                    reason = "nessuna faccia parallela opposta alla faccia principale"
                else:
                    dists = [dd for _a, dd in opp]
                    t_geom = max(dists)
                    a_opp = sum(a for a, _d in opp)
                    if t_geom <= 0 or max(dists) - min(dists) > max(0.01, 0.01 * t_geom):
                        reason = "facce opposte a distanze diverse (lamiera a gradini o spessore variabile)"
                    elif abs(a_opp - area) > 0.10 * area:
                        reason = "facce opposte di area molto diversa (pieghe, bordi smussati o rinforzi solidali)"
                    elif abs(d["volume_mm3"] - (area + a_opp) / 2 * t_geom) > 0.03 * d["volume_mm3"]:
                        reason = "il volume non è area × spessore (pieghe o parti fuori piano)"
                    else:
                        info["thickness"] = t_geom
                thin = info["thickness"] < 0.12 * math.sqrt(area)
                info["plate"] = bool(thin and reason is None)
                if thin and reason:
                    info["not_flat_reason"] = reason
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


def shaded_mesh(vertices, faces, angle_deg: float = 30.0):
    """Normali per l'ombreggiatura di una mesh: lisce dove le facce che si incontrano in un vertice differiscono poco, piatte sugli
    spigoli vivi. Ritorna (vertici, normali, indici) con i vertici separati per faccia (3 per triangolo)."""
    tri = vertices[faces]                                           # (F, 3, 3)
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = np.linalg.norm(fn, axis=1)
    fn = fn / np.maximum(area, 1e-300)[:, None]
    scale = max(float(np.ptp(vertices, axis=0).max()), 1e-9)
    key = np.round(vertices / (scale * 1e-7)).astype(np.int64)      # vertici coincidenti = stesso punto
    _, vid = np.unique(key, axis=0, return_inverse=True)
    vid = vid.ravel()[faces]                                       # (F, 3)
    n_v = int(vid.max()) + 1
    acc = np.zeros((n_v, 3))
    for k in range(3):
        np.add.at(acc, vid[:, k], fn * area[:, None])
    mean = acc / np.maximum(np.linalg.norm(acc, axis=1), 1e-300)[:, None]
    worst = np.ones(n_v)
    for k in range(3):
        np.minimum.at(worst, vid[:, k], np.einsum("ij,ij->i", fn, mean[vid[:, k]]))
    smooth = worst > math.cos(math.radians(angle_deg))
    normals = np.where(smooth[vid][..., None], mean[vid], fn[:, None, :])     # (F, 3, 3)
    return tri.reshape(-1, 3), normals.reshape(-1, 3), np.arange(3 * len(faces))


def plate_view_vectors(normal) -> tuple[list[float], list[float]]:
    """Direzione di sguardo e verticale per guardare una lamiera dalla sua normale (stessa regola dei servizi)."""
    look = [-c for c in normal]
    up = [0.0, 0.0, 1.0]
    if abs(sum(a * b for a, b in zip(look, up))) > 0.95:
        up = [0.0, 1.0, 0.0]
    d = sum(a * b for a, b in zip(up, look))
    up = [u - d * l for u, l in zip(up, look)]
    n = math.sqrt(sum(c * c for c in up)) or 1.0
    return look, [c / n for c in up]


def plate_views(root: Path, objs: list[dict]) -> dict:
    """In un solo processo: per ogni oggetto plate_info e, se è una lamiera piana, le polilinee visibili della faccia principale."""
    out = {}
    for o, info in zip(objs, plate_info(root, objs)):
        lines = None
        if info.get("plate"):
            look, up = plate_view_vectors(info["normal"])
            g = view(root, [o], look, up, False)
            lines = [pl["points"] for pl in g["lines"].get("visible", [])]
        out[o["id"]] = {"info": info, "polylines": lines}
    return {"views": out}


SECTION_DEPTHS = (0.1, 0.5, 0.9)     # frazioni di spessore sotto la faccia principale


def plate_sections(root: Path, objs: list[dict]) -> dict:
    """Per le lamiere piane: sezioni parallele alla faccia principale a 10%, 50% e 90% dello spessore, nel riferimento della vista
    principale. Danno il contorno di taglio vero: uno smusso o una svasatura non diventano un foro, come può succedere con gli
    spigoli visibili di una vista."""
    out = {}
    for o, info in zip(objs, plate_info(root, objs)):
        depths = None
        if info.get("plate"):
            n, p0, t = info["normal"], info["plane_point"], info["thickness"]
            look, up = plate_view_vectors(n)
            depths = []
            for f in SECTION_DEPTHS:
                origin = [p0[i] - n[i] * t * f for i in range(3)]
                res = section(root, [o], origin, n, look, up)
                depths.append({"f": f, "regions": [{"exterior": r["exterior"], "holes": r["holes"]} for r in res["regions"]]})
            info.update(_plate_footprint(load(root, o), n, p0, t, look, up))
        out[o["id"]] = {"info": info, "depths": depths}
    return {"sections": out}


def _plate_footprint(shape, n, p0, t, look, up) -> dict:
    """Impronta del solido vista lungo la normale: unione delle proiezioni dei triangoli rivolti verso la faccia principale.

    Ogni linea perpendicolare alla lamiera che incontra materiale attraversa almeno una superficie rivolta in su: i buchi
    dell'impronta sono quindi le zone in cui si vede da parte a parte (fori passanti veri, anche se due fori ciechi opposti
    lasciano un diaframma tra le quote campionate). Restituisce anche l'area delle superfici fuori dai due piani della lamiera
    (cave, scritte, smussi, fondi di fori ciechi) che non sono pareti verticali."""
    import numpy as np
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    _look, _up, xdir = axes(look, up)
    bb = occ.bbox(shape)
    size = max(bb[k + 3] - bb[k] for k in range(3))
    v, f = tessellate(shape, max(0.005, min(0.05, size / 5000)))
    if not len(f):
        return {"footprint": None, "off_plane_mm2": 0.0}
    T = v[f]
    nv = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    area2 = np.linalg.norm(nv, axis=1)
    keep = area2 > 1e-12
    T, nv, area2 = T[keep], nv[keep], area2[keep]
    cos = (nv @ np.array(n)) / area2
    depth = (T.mean(axis=1) - np.array(p0)) @ np.array(n)          # 0 sulla faccia principale, -t sulla faccia opposta
    on_planes = (np.abs(depth) < 1e-3 * max(t, 1.0)) | (np.abs(depth + t) < 1e-3 * max(t, 1.0))
    off_plane = float((area2[(np.abs(cos) > 0.05) & ~on_planes] / 2).sum())
    upward = T[cos > 0.05]
    u = upward @ np.array(xdir)
    w = upward @ np.array(_up)
    polys = [Polygon(list(zip(a, b))) for a, b in zip(u, w)]
    fp = unary_union([p for p in polys if p.is_valid and p.area > 0])
    rings = [{"exterior": list(g.exterior.coords), "holes": [list(h.coords) for h in g.interiors]} for g in getattr(fp, "geoms", [fp]) if not g.is_empty]
    return {"footprint": rings, "off_plane_mm2": off_plane}


FACE_SIGNATURE_MAX = 4000


def face_signature(root: Path, objs: list[dict]) -> dict:
    """Per oggetto: [area, baricentro x, y, z] di ogni faccia del B-rep (None per mesh, curve o oltre FACE_SIGNATURE_MAX facce).
    Serve a capire se due versioni hanno la stessa forma anche quando volume, area e ingombro coincidono (fori spostati)."""
    out = {}
    for o in objs:
        if o["kind"] != "brep":
            out[o["id"]] = None
            continue
        g = load(root, o)
        sig = []
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps

        for f in occ.explore(g, occ.FACE):
            face = occ.as_face(f)
            gp = GProp_GProps()
            BRepGProp.SurfaceProperties_s(face, gp, 1e-6, False)
            c = gp.CentreOfMass()
            m = gp.MatrixOfInertia()      # attorno al baricentro della faccia: distingue anche la stessa forma ruotata (ellisse a ±45°)
            bb = occ.bbox(face)
            sig.append([round(gp.Mass(), 4), round(c.X(), 4), round(c.Y(), 4), round(c.Z(), 4),
                        *[round(bb[k + 3] - bb[k], 4) for k in range(3)],
                        *[round(m.Value(i, j), 4) for i, j in ((1, 1), (2, 2), (3, 3), (1, 2), (1, 3), (2, 3))]])
            if len(sig) > FACE_SIGNATURE_MAX:
                sig = None
                break
        out[o["id"]] = sig
    return {"signatures": out}


def stations(root: Path, objs: list[dict], axis: int, positions: list[float]) -> dict:
    """Sezioni trasversali a più posizioni lungo l'asse `axis` (0 = x, 1 = y): regioni in (u, v) per ciascuna."""
    normal = [0.0, 0.0, 0.0]
    normal[axis] = 1.0
    look = [-c for c in normal]
    out = []
    for pos in positions:
        origin = [0.0, 0.0, 0.0]
        origin[axis] = pos
        res = section(root, objs, origin, normal, look, [0, 0, 1])
        out.append({"position": pos, "regions": [{"exterior": r["exterior"], "holes": r["holes"]} for r in res["regions"]]})
    return {"stations": out}


def mesh3d(root: Path, objs: list[dict], deflection) -> dict:
    """Per oggetto: triangoli ombreggiabili {positions, normals, indices} (liste piatte, mm). I B-rep sono tassellati faccia per
    faccia con le normali della superficie (spigoli netti tra le facce, curve lisce dentro); le mesh usano normali lisce solo
    dove l'angolo tra le facce è piccolo. Le curve 2D non hanno triangoli."""
    import trimesh
    from OCP.BRep import BRep_Tool
    from OCP.BRepLib import BRepLib_ToolTriangulatedShape
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location

    out = {}
    for o in objs:
        g = load(root, o)
        pos, nrm, idx, off = [], [], [], 0
        if o["kind"] == "brep":
            BRepMesh_IncrementalMesh(g, deflection[o["id"]] if isinstance(deflection, dict) else deflection, False, 0.5, True)
            for f in occ.explore(g, occ.FACE):
                face = occ.as_face(f)
                loc = TopLoc_Location()
                tri = BRep_Tool.Triangulation_s(face, loc)
                if tri is None:
                    continue
                BRepLib_ToolTriangulatedShape.ComputeNormals_s(face, tri)
                trsf = loc.Transformation()
                rev = face.Orientation() == TopAbs_REVERSED
                fp, fnm, fi = [], [], []
                for i in range(1, tri.NbNodes() + 1):
                    p = tri.Node(i).Transformed(trsf)
                    n = tri.Normal(i).Transformed(trsf)
                    fp.append((p.X(), p.Y(), p.Z()))
                    fnm.append((n.X(), n.Y(), n.Z()))
                for i in range(1, tri.NbTriangles() + 1):
                    a, b, c = tri.Triangle(i).Get()
                    fi.append((a - 1, c - 1, b - 1) if rev else (a - 1, b - 1, c - 1))
                fp, fnm, fi = np.array(fp), np.array(fnm), np.array(fi)
                # le normali devono concordare con l'orientamento dei triangoli (verso l'esterno del solido)
                t = fp[fi]
                geo = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
                if np.einsum("ij,ij->", geo, fnm[fi].mean(axis=1)) < 0:
                    fnm = -fnm
                pos += fp.ravel().tolist()
                nrm += fnm.ravel().tolist()
                idx += (fi + off).ravel().tolist()
                off += len(fp)
        elif o["kind"] == "mesh":
            v, n, i = shaded_mesh(np.asarray(g.vertices, float), np.asarray(g.faces, int))
            pos, nrm, idx = v.ravel().tolist(), n.ravel().tolist(), i.ravel().tolist()
        out[o["id"]] = {"positions": [round(x, 3) for x in pos], "normals": [round(x, 4) for x in nrm], "indices": idx}
    return {"meshes": out}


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
    if fmt in ("3mf", "glb", "iges", "3dm"):
        from .ops_write import WRITERS

        return WRITERS[fmt](root, objs, path)
    if fmt in ("stl", "obj", "ply"):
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
    raise ValueError(f"Formato di modello non supportato: {fmt} (step, iges, stl, obj, ply, 3mf, glb, 3dm)")
