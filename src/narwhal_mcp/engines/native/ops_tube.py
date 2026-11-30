"""Tubi piegati: primitive analitiche (cilindri e tori) dal B-rep.

Riconosce cilindri e tori analitici (export STEP di un CAD) e le superfici di estrusione e di rivoluzione di un cerchio
(sweep di OpenCASCADE). Una superficie NURBS (tipica del 3DM) non viene riconosciuta: va esportata in STEP.
Qui solo l'estrazione con OCC; il calcolo della tabella di piega è puro Python (services/tube.py).
"""

from pathlib import Path

from . import occ
from .ops_geom import load


def _v(x) -> list[float]:
    return [x.X(), x.Y(), x.Z()]


def _radial(c, axis_loc, axis_dir):
    """Vettore dall'asse al punto c (componente ortogonale all'asse)."""
    d = [c[i] - axis_loc[i] for i in range(3)]
    t = sum(d[i] * axis_dir[i] for i in range(3))
    return [d[i] - t * axis_dir[i] for i in range(3)]


def primitives(root: Path, objs: list[dict]) -> list[dict]:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import (GeomAbs_Circle, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_SurfaceOfExtrusion,
                             GeomAbs_SurfaceOfRevolution, GeomAbs_Torus)

    out = []
    for o in objs:
        row = {"id": o["id"], "brep": o["kind"] == "brep", "cylinders": [], "tori": [], "planes": 0, "unrecognized": 0}
        if o["kind"] == "brep":
            g = load(root, o)
            for f in occ.explore(g, occ.FACE):
                s = BRepAdaptor_Surface(occ.as_face(f))
                t = s.GetType()
                u0, u1, v0, v1 = s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter()
                if t == GeomAbs_Plane:
                    row["planes"] += 1
                elif t == GeomAbs_Cylinder:
                    c = s.Cylinder()
                    loc, d = _v(c.Location()), _v(c.Axis().Direction())
                    row["cylinders"].append({"p0": [loc[i] + d[i] * v0 for i in range(3)], "p1": [loc[i] + d[i] * v1 for i in range(3)],
                                             "r": c.Radius()})
                elif t == GeomAbs_Torus:
                    tor = s.Torus()
                    pos = tor.Position()
                    x = [c * tor.MajorRadius() for c in _v(pos.XDirection())]
                    row["tori"].append({"center": _v(pos.Location()), "axis": _v(pos.Direction()), "radial0": x, "u0": u0, "u1": u1,
                                        "R": tor.MajorRadius(), "r": tor.MinorRadius()})
                elif t == GeomAbs_SurfaceOfExtrusion and s.BasisCurve().GetType() == GeomAbs_Circle:
                    circ = s.BasisCurve().Circle()
                    loc, d = _v(circ.Location()), _v(s.Direction())
                    row["cylinders"].append({"p0": [loc[i] + d[i] * v0 for i in range(3)], "p1": [loc[i] + d[i] * v1 for i in range(3)],
                                             "r": circ.Radius()})
                elif t == GeomAbs_SurfaceOfRevolution and s.BasisCurve().GetType() == GeomAbs_Circle:
                    circ = s.BasisCurve().Circle()
                    ax = s.AxeOfRevolution()
                    aloc, adir = _v(ax.Location()), _v(ax.Direction())
                    rad = _radial(_v(circ.Location()), aloc, adir)
                    big_r = sum(c * c for c in rad) ** 0.5
                    if big_r < 1e-9:    # cerchio sull'asse: è una sfera o un disco, non una piega
                        row["unrecognized"] += 1
                        continue
                    t_ax = sum((_v(circ.Location())[i] - aloc[i]) * adir[i] for i in range(3))
                    row["tori"].append({"center": [aloc[i] + t_ax * adir[i] for i in range(3)], "axis": adir, "radial0": rad,
                                        "u0": u0, "u1": u1, "R": big_r, "r": circ.Radius()})
                else:
                    row["unrecognized"] += 1
        out.append(row)
    return out
