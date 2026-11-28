"""Contatti tra i pezzi di un assieme (dentro il worker): per i piani di saldatura e le marcature.

Due solidi sono in contatto se la loro distanza è sotto la tolleranza. Per le facce piane affacciate (normali opposte, stesso
piano) si calcola la regione di contatto: area, lunghezza e larghezza del rettangolo minimo, asse lungo in 3D."""

import math
from pathlib import Path

from . import occ
from .ops_geom import load


def _sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def _dot(a, b):
    return sum(a[i] * b[i] for i in range(3))


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _unit(a):
    n = math.sqrt(_dot(a, a))
    return [c / n for c in a]


def _planar_faces(shape) -> list[dict]:
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.GeomLib import GeomLib_IsPlanarSurface
    from OCP.TopAbs import TopAbs_REVERSED

    out = []
    for f in occ.explore(shape, occ.FACE):
        face = occ.as_face(f)
        surf = BRepAdaptor_Surface(face)
        if surf.GetType() == GeomAbs_Plane:
            pl = surf.Plane()
        else:
            chk = GeomLib_IsPlanarSurface(BRep_Tool.Surface_s(face), 1e-2)
            if not chk.IsPlanar():
                continue
            pl = chk.Plan()
        d, o = pl.Axis().Direction(), pl.Location()
        n = [d.X(), d.Y(), d.Z()]
        if face.Orientation() == TopAbs_REVERSED:
            n = [-c for c in n]
        ext, holes = occ.face_loops(face)
        if len(ext) >= 3:
            out.append({"n": n, "o": [o.X(), o.Y(), o.Z()], "ext": [list(p) for p in ext], "holes": [[list(p) for p in h] for h in holes]})
    for f in out:      # larghezza propria della faccia (lato corto del rettangolo minimo): dice se è un bordo del pezzo
        n = f["n"]
        e1 = _unit(_cross(n, [1, 0, 0] if abs(n[0]) < 0.9 else [0, 1, 0]))
        r = _poly(f, f["o"], e1, _cross(n, e1)).minimum_rotated_rectangle
        q = list(r.exterior.coords)[:-1] if r.geom_type == "Polygon" else []
        f["width"] = min(math.dist(q[0], q[1]), math.dist(q[1], q[2])) if len(q) == 4 else 0.0
    return out


def _poly(face, origin, e1, e2):
    from shapely.geometry import Polygon

    to2 = lambda p: (_dot(_sub(p, origin), e1), _dot(_sub(p, origin), e2))   # noqa: E731
    poly = Polygon([to2(p) for p in face["ext"]], [[to2(p) for p in h] for h in face["holes"] if len(h) >= 3])
    return poly if poly.is_valid else poly.buffer(0)


def contacts(root: Path, objs: list[dict], tol: float) -> dict:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    shapes = {o["id"]: load(root, o) for o in objs if o["kind"] == "brep"}
    boxes = {k: occ.bbox(s) for k, s in shapes.items()}
    faces: dict[str, list] = {}
    keys = list(shapes)
    out = []
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            ba, bb = boxes[a], boxes[b]
            if any(ba[k] > bb[k + 3] + tol or bb[k] > ba[k + 3] + tol for k in range(3)):
                continue
            dist = BRepExtrema_DistShapeShape(shapes[a], shapes[b])
            if not dist.IsDone() or dist.Value() > tol:
                continue
            for k in (a, b):
                if k not in faces:
                    faces[k] = _planar_faces(shapes[k])
            regions = []
            for fa in faces[a]:
                for fb in faces[b]:
                    if _dot(fa["n"], fb["n"]) > -0.999 or abs(_dot(_sub(fb["o"], fa["o"]), fa["n"])) > tol:
                        continue
                    n = fa["n"]
                    e1 = _unit(_cross(n, [1, 0, 0] if abs(n[0]) < 0.9 else [0, 1, 0]))
                    e2 = _cross(n, e1)
                    inter = _poly(fa, fa["o"], e1, e2).intersection(_poly(fb, fa["o"], e1, e2))
                    if inter.is_empty or inter.area <= tol * tol:
                        continue
                    rect = inter.minimum_rotated_rectangle
                    pts = list(rect.exterior.coords)[:-1]
                    s1, s2 = math.dist(pts[0], pts[1]), math.dist(pts[1], pts[2])
                    mid = lambda i, j: ((pts[i][0] + pts[j][0]) / 2, (pts[i][1] + pts[j][1]) / 2)   # noqa: E731
                    # asse lungo: dal punto medio di un lato corto a quello dell'altro
                    m0, m1 = (mid(3, 0), mid(1, 2)) if s1 >= s2 else (mid(0, 1), mid(2, 3))
                    to3 = lambda u, v: [fa["o"][k] + u * e1[k] + v * e2[k] for k in range(3)]   # noqa: E731
                    c = inter.centroid
                    regions.append({"area": inter.area, "length": max(s1, s2), "width": min(s1, s2), "normal_a": n,
                                    "face_width_a": fa["width"], "face_width_b": fb["width"],
                                    "centroid": to3(c.x, c.y), "axis": [to3(*m0), to3(*m1)],
                                    "outline": [to3(x, y) for x, y in list(rect.exterior.coords)[:-1]]})
            line = 0.0
            if not regions:      # nessuna faccia piana in comune: lunghezza della linea di contatto (tubo su piano, spigoli)
                from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
                from OCP.BRepGProp import BRepGProp
                from OCP.GProp import GProp_GProps

                sec = BRepAlgoAPI_Section(shapes[a], shapes[b])
                g = GProp_GProps()
                BRepGProp.LinearProperties_s(sec.Shape(), g)
                line = g.Mass()
            out.append({"a": a, "b": b, "distance": dist.Value(), "regions": regions, "line_length": line})
    return {"contacts": out}
