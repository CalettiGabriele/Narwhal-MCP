"""Conversione rhino3dm -> OCC (S1): superfici NURBS + curve 3D dei bordi + sewing + ShapeFix, con controllo.

Ritorna (kind, fidelity, payload, bbox, avviso) oppure {"reason": ...} se non si riesce nemmeno a ottenere una mesh.
"""

import math

import numpy as np
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeSolid,
                                BRepBuilderAPI_MakeWire, BRepBuilderAPI_Sewing, BRepBuilderAPI_Transform)
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.collections import (Array1_double, Array1_gp_Pnt, Array1_int, Array2_double, Array2_gp_Pnt)
from OCP.Geom import Geom_BSplineCurve, Geom_BSplineSurface
from OCP.gp import gp_Pnt, gp_Trsf
from OCP.ShapeFix import ShapeFix_Face, ShapeFix_Shape
from OCP.TopoDS import TopoDS

from . import occ


def _knots(kv):
    full = [kv[0]] + [kv[i] for i in range(len(kv))] + [kv[len(kv) - 1]]  # rhino omette il primo e l'ultimo nodo
    vals, mults = [], []
    for k in full:
        if vals and abs(vals[-1] - k) < 1e-12:
            mults[-1] += 1
        else:
            vals.append(k)
            mults.append(1)
    a, b = Array1_double(1, len(vals)), Array1_int(1, len(vals))
    for i, (v, m) in enumerate(zip(vals, mults), 1):
        a.SetValue(i, v)
        b.SetValue(i, m)
    return a, b


def _pnt(p, rational):
    w = p.W if rational else 1.0
    return gp_Pnt(p.X / w, p.Y / w, p.Z / w), w


def _surface(ns):
    """Superficie OCC: un vero piano se la NURBS è piana (così le facce coplanari si fondono e il pezzo resta pulito)."""
    try:
        if ns.IsPlanar(1e-6):
            from OCP.Geom import Geom_Plane
            from OCP.gp import gp_Dir, gp_Pln

            du, dv = ns.Domain(0), ns.Domain(1)
            u, v = (du[0] + du[1]) / 2, (dv[0] + dv[1]) / 2
            p, n = ns.PointAt(u, v), ns.NormalAt(u, v)
            return Geom_Plane(gp_Pln(gp_Pnt(p.X, p.Y, p.Z), gp_Dir(n.X, n.Y, n.Z)))
    except Exception:   # noqa: BLE001
        pass
    return _nurbs_surface(ns)


def _nurbs_surface(ns):
    nu, nv = ns.Points.CountU, ns.Points.CountV
    P, W = Array2_gp_Pnt(1, nu, 1, nv), Array2_double(1, nu, 1, nv)
    for i in range(nu):
        for j in range(nv):
            pt, w = _pnt(ns.Points[i, j], ns.IsRational)
            P.SetValue(i + 1, j + 1, pt)
            W.SetValue(i + 1, j + 1, w)
    ku, mu = _knots(ns.KnotsU)
    kv, mv = _knots(ns.KnotsV)
    return Geom_BSplineSurface(P, W, ku, kv, mu, mv, ns.OrderU - 1, ns.OrderV - 1)


def _curve(nc):
    n = len(nc.Points)
    P, W = Array1_gp_Pnt(1, n), Array1_double(1, n)
    for i in range(n):
        pt, w = _pnt(nc.Points[i], nc.IsRational)
        P.SetValue(i + 1, pt)
        W.SetValue(i + 1, w)
    k, m = _knots(nc.Knots)
    return Geom_BSplineCurve(P, W, k, m, nc.Order - 1)


def _brep_to_shape(b, tol: float = 1e-6):
    edges: dict[int, object] = {}
    sew = BRepBuilderAPI_Sewing(tol)
    for fi in range(len(b.Faces)):
        f = b.Faces[fi]
        srf = _surface(f.ToNurbsSurface())
        mw = BRepBuilderAPI_MakeWire()
        for ti in range(f.OuterLoop.TrimCount):
            tr = f.OuterLoop.Trims[ti]
            if tr.EdgeIndex < 0:   # trim singolare (polo): lo ricostruisce ShapeFix
                continue
            if tr.EdgeIndex not in edges:
                edges[tr.EdgeIndex] = BRepBuilderAPI_MakeEdge(_curve(b.Edges[tr.EdgeIndex].ToNurbsCurve())).Edge()
            mw.Add(edges[tr.EdgeIndex])
        fx = ShapeFix_Face(BRepBuilderAPI_MakeFace(srf, mw.Wire(), True).Face())
        fx.Perform()
        sew.Add(fx.Face())
    sew.Perform()
    fixer = ShapeFix_Shape(sew.SewedShape())
    fixer.Perform()
    shape = _unify(fixer.Shape())
    if not any(True for _ in occ.explore(shape, occ.SOLID)):
        shells = list(occ.explore(shape, occ.SHELL))
        if len(shells) == 1:
            solid = BRepBuilderAPI_MakeSolid(TopoDS.Shell(shells[0])).Solid()
            if occ.props(solid)["volume_mm3"] > 0:
                shape = solid
    return shape


def _unify(shape):
    """Fonde le facce coplanari/cilindriche contigue: i modelli nati da mesh o da booleane hanno facce triangolate che nel
    disegno darebbero spigoli diagonali inesistenti. Se la fusione fallisce resta la forma originale."""
    try:
        from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

        u = ShapeUpgrade_UnifySameDomain(shape, True, True, True)
        u.SetLinearTolerance(0.01)      # i vertici nei file sono arrotondati: piani «uguali» a meno di centesimi di mm
        u.SetAngularTolerance(1e-4)
        u.Build()
        out = u.Shape()
        if out is None or out.IsNull():
            return shape
        fx = ShapeFix_Shape(out)
        fx.Perform()
        out = fx.Shape()
        # la fusione vale solo se resta valida e con lo stesso volume: altrimenti si tiene la forma originale
        if not BRepCheck_Analyzer(out).IsValid():
            return shape
        v0, v1 = occ.props(shape)["volume_mm3"], occ.props(out)["volume_mm3"]
        return out if abs(v1 - v0) <= 1e-4 * max(v0, 1.0) else shape
    except Exception:   # noqa: BLE001
        return shape


def _scaled(shape, factor):
    if abs(factor - 1.0) < 1e-12:
        return shape
    t = gp_Trsf()
    t.SetScale(gp_Pnt(0, 0, 0), factor)
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def _bb_ok(a: list[float], b: list[float]) -> bool:
    diag = math.dist(a[:3], a[3:]) or 1.0
    return all(abs(x - y) <= 1e-3 * diag + 0.01 for x, y in zip(a, b))


def _rhino_bbox(geo, factor):
    """Ingombro atteso. Per i B-rep si usano gli spigoli: GetBoundingBox() delle facce piane trimmate restituisce a volte
    l'estensione della superficie non ritagliata (molto più grande del pezzo) e farebbe scartare una conversione corretta."""
    try:
        edges = [geo.Edges[i].GetBoundingBox() for i in range(len(geo.Edges))]
        if edges:
            lo = [min(getattr(e.Min, a) for e in edges) for a in "XYZ"]
            hi = [max(getattr(e.Max, a) for e in edges) for a in "XYZ"]
            return [v * factor for v in lo + hi]
    except Exception:   # noqa: BLE001
        pass
    bb = geo.GetBoundingBox()
    return [bb.Min.X * factor, bb.Min.Y * factor, bb.Min.Z * factor, bb.Max.X * factor, bb.Max.Y * factor, bb.Max.Z * factor]


def _stored_mesh(brep, factor):
    import trimesh

    verts, faces, off = [], [], 0
    for i in range(len(brep.Faces)):
        m = brep.Faces[i].GetMesh(__import__("rhino3dm").MeshType.Any)
        if m is None:
            return None
        v = np.array([[p.X, p.Y, p.Z] for p in m.Vertices]) * factor
        fc = []
        for j in range(m.Faces.Count):
            a, b, c, d = m.Faces[j]
            fc.append([a, b, c])
            if d != c:
                fc.append([a, c, d])
        verts.append(v)
        faces.append(np.array(fc) + off)
        off += len(v)
    return trimesh.Trimesh(np.vstack(verts), np.vstack(faces), process=True) if verts else None


def convert(geo, factor: float):
    """B-rep/estrusione/superficie 3DM -> ("brep", "exact", shape, bbox, None) | ("mesh", "mesh", Trimesh, bbox, avviso) | None."""
    import rhino3dm as r

    brep = geo
    if isinstance(geo, r.Extrusion):
        brep = geo.ToBrep(False)
    elif not isinstance(geo, r.Brep):
        brep = r.Brep.CreateFromSurface(geo) if hasattr(r.Brep, "CreateFromSurface") else None
    if brep is None:
        return None
    expected = _rhino_bbox(brep, factor)
    reason = ""
    try:
        shape = _scaled(_brep_to_shape(brep), factor)
        got = occ.bbox(shape)
        if not BRepCheck_Analyzer(shape).IsValid():
            reason = "B-rep convertito non valido"
        elif not _bb_ok(expected, got):
            reason = "ingombro del B-rep convertito diverso dal file"
        elif brep.IsSolid and occ.props(shape)["volume_mm3"] <= 0:
            reason = "solido senza volume dopo la conversione"
        else:
            return "brep", "exact", shape, got, None
    except Exception as exc:  # noqa: BLE001
        reason = f"conversione fallita ({type(exc).__name__})"
    mesh = _stored_mesh(brep, factor)
    if mesh is not None:
        b = mesh.bounds
        return "mesh", "mesh", mesh, [*map(float, b[0]), *map(float, b[1])], f"{reason}: usata la mesh memorizzata nel file"
    return {"reason": reason or "conversione non riuscita"}


def convert_mesh(geo, factor: float):
    import trimesh

    verts = np.array([[p.X, p.Y, p.Z] for p in geo.Vertices]) * factor
    faces = []
    for j in range(geo.Faces.Count):
        a, b, c, d = geo.Faces[j]
        faces.append([a, b, c])
        if d != c:
            faces.append([a, c, d])
    if len(verts) == 0 or not faces:
        return None
    m = trimesh.Trimesh(verts, np.array(faces), process=True)
    b = m.bounds
    return "mesh", "mesh", m, [*map(float, b[0]), *map(float, b[1])], None
