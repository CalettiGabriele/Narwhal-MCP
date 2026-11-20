"""Utilità OpenCASCADE (OCP 8). Solo dentro il worker: OCC scrive sullo stdout e non va importato nel processo del server."""

import math
from pathlib import Path

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID, TopAbs_WIRE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS, TopoDS_Shape

DEFLECTION = 0.05  # mm: tolleranza di discretizzazione delle curve


def read_brep(path: Path) -> TopoDS_Shape:
    shape = TopoDS_Shape()
    if not BRepTools.Read_s(shape, str(path), BRep_Builder()):
        raise ValueError(f"File BREP illeggibile: {path}")
    return shape


def write_brep(shape: TopoDS_Shape, path: Path) -> None:
    if not BRepTools.Write_s(shape, str(path)):
        raise ValueError(f"Scrittura BREP fallita: {path}")


def bbox(shape: TopoDS_Shape) -> list[float]:
    b = Bnd_Box()
    # AddOptimal: ingombro stretto sulla geometria ritagliata. Add_s usa il dominio della superficie e, per le facce piane
    # inclinate con superficie NURBS più grande del ritaglio, darebbe un ingombro molto più largo del pezzo.
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    lo, hi = b.CornerMin(), b.CornerMax()
    return [lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z()]


def explore(shape, kind):
    ex = TopExp_Explorer(shape, kind)
    while ex.More():
        yield ex.Current()
        ex.Next()


def count(shape, kind) -> int:
    return sum(1 for _ in explore(shape, kind))


def props(shape) -> dict:
    """Volume, area, baricentro. Per forme senza volume (gusci) il volume è 0."""
    v, a = GProp_GProps(), GProp_GProps()
    # integrazione con tolleranza: quella predefinita sbaglia fino allo 0,8% sulle superfici NURBS razionali (S1)
    BRepGProp.VolumeProperties_s(shape, v, 1e-5, False, False)
    BRepGProp.SurfaceProperties_s(shape, a, 1e-5, False)
    c = v.CentreOfMass() if v.Mass() > 1e-9 else a.CentreOfMass()
    return {"volume_mm3": abs(v.Mass()), "area_mm2": a.Mass(), "centroid": [c.X(), c.Y(), c.Z()]}


def edge_points(edge, deflection: float = DEFLECTION) -> list[tuple[float, float, float]]:
    curve = BRepAdaptor_Curve(edge)
    d = GCPnts_QuasiUniformDeflection(curve, deflection)
    if not d.IsDone():
        return []
    return [(d.Value(i).X(), d.Value(i).Y(), d.Value(i).Z()) for i in range(1, d.NbPoints() + 1)]


def wire_points(wire) -> list[tuple[float, float, float]]:
    """Punti ordinati lungo un wire (rispettando l'orientamento degli edge)."""
    pts: list[tuple[float, float, float]] = []
    ex = BRepTools_WireExplorer(wire)
    while ex.More():
        e = ex.Current()
        seg = edge_points(e)
        if ex.Orientation().name.endswith("REVERSED"):
            seg = seg[::-1]
        if pts and seg and math.dist(pts[-1], seg[0]) < 1e-6:
            seg = seg[1:]
        pts.extend(seg)
        ex.Next()
    if len(pts) > 2 and math.dist(pts[0], pts[-1]) < 1e-6:
        pts.pop()   # anello chiuso: niente punto duplicato
    return pts


def face_loops(face) -> tuple[list, list[list]]:
    """(anello esterno, [fori]) di una faccia, come liste di punti 3D."""
    outer = BRepTools.OuterWire_s(face)
    exterior, holes = [], []
    for w in explore(face, TopAbs_WIRE):
        wire = TopoDS.Wire(w)
        pts = wire_points(wire)
        if wire.IsSame(outer):
            exterior = pts
        else:
            holes.append(pts)
    return exterior, holes


def as_face(s):
    return TopoDS.Face(s)


def as_edge(s):
    return TopoDS.Edge(s)


SOLID, SHELL, FACE, EDGE = TopAbs_SOLID, TopAbs_SHELL, TopAbs_FACE, TopAbs_EDGE
