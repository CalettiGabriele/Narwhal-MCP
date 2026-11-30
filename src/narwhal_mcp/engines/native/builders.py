"""Costruttori OpenCASCADE per build_from_spec (e per i tubi di prova). Solo dentro il worker: OCC scrive sullo stdout."""

import math
from pathlib import Path


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v)


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _add(a, b, k=1.0):
    return tuple(x + k * y for x, y in zip(a, b))


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def path_segments(vertices, radius):
    """[('l', p0, p1) | ('a', p0, mid, p1, centro, asse, angolo)] della linea d'asse con raccordi di raggio `radius`."""
    segs, cur = [], vertices[0]
    for i in range(1, len(vertices) - 1):
        d0, d1 = _unit(_sub(vertices[i], vertices[i - 1])), _unit(_sub(vertices[i + 1], vertices[i]))
        ang = math.acos(max(-1.0, min(1.0, _dot(d0, d1))))
        t = radius * math.tan(ang / 2)
        a, b = _add(vertices[i], d0, -t), _add(vertices[i], d1, t)
        inward = _unit(_add(d1, d0, -_dot(d1, d0)))                # verso il centro: componente di d1 ortogonale a d0
        centre = _add(a, inward, radius)
        mid = _add(centre, _unit(_add(_sub(a, centre), _sub(b, centre))), radius)
        segs.append(("l", cur, a))
        segs.append(("a", a, mid, b, centre, _unit(_cross(d0, d1)), ang))
        cur = b
    segs.append(("l", cur, vertices[-1]))
    return segs


def tube_shape(vertices, radius, od, wall, analytic=True):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipe
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeTorus
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.gp import gp_Ax2, gp_Ax3, gp_Circ, gp_Dir, gp_Pnt, gp_Vec

    segs = path_segments(vertices, radius)
    P = lambda v: gp_Pnt(*[float(c) for c in v])   # noqa: E731
    r_out, r_in = od / 2, od / 2 - wall
    if not analytic:
        w = BRepBuilderAPI_MakeWire()
        for s in segs:
            w.Add(BRepBuilderAPI_MakeEdge(P(s[1]), P(s[2])).Edge() if s[0] == "l"
                  else BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(P(s[1]), P(s[2]), P(s[3])).Value()).Edge())
        d = _unit(_sub(segs[0][2], segs[0][1]))
        ax = gp_Ax2(P(vertices[0]), gp_Dir(*d))
        loop = lambda r: BRepBuilderAPI_MakeFace(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(ax, r)).Edge()).Wire()).Face()  # noqa: E731
        ring = BRepAlgoAPI_Cut(loop(r_out), loop(r_in)).Shape()
        return BRepOffsetAPI_MakePipe(w.Wire(), ring).Shape()

    def piece(s, r_o, r_i):
        """Un pezzo di tubo cavo (cilindro o toro con la parete già tolta)."""
        if s[0] == "l":
            d = _unit(_sub(s[2], s[1]))
            length = math.dist(s[1], s[2])
            if length <= 1e-9:
                return None
            make = lambda r: BRepPrimAPI_MakeCylinder(gp_Ax2(P(s[1]), gp_Dir(*d)), r, length).Shape()   # noqa: E731
        else:
            _, a, _, _, centre, axis, ang = s
            ax = gp_Ax2(P(centre), gp_Dir(*axis), gp_Dir(*_unit(_sub(a, centre))))
            make = lambda r: BRepPrimAPI_MakeTorus(ax, radius, r, ang).Shape()   # noqa: E731
        return BRepAlgoAPI_Cut(make(r_o), make(r_i)).Shape()

    from OCP.BOPAlgo import BOPAlgo_GlueShift
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

    pieces = [x for x in (piece(s, r_out, r_in) for s in segs) if x is not None]
    if len(pieces) == 1:
        return pieces[0]
    from OCP.collections import List_TopoDS_Shape

    args, tools = List_TopoDS_Shape(), List_TopoDS_Shape()
    args.Append(pieces[0])
    for x in pieces[1:]:
        tools.Append(x)
    fuse = BRepAlgoAPI_Fuse()
    fuse.SetArguments(args)
    fuse.SetTools(tools)
    fuse.SetGlue(BOPAlgo_GlueShift)      # i pezzi si toccano solo sulle facce anulari di raccordo
    fuse.Build()
    unify = ShapeUpgrade_UnifySameDomain(fuse.Shape(), True, True, True)
    unify.Build()
    return unify.Shape()


def write_step(shape, path: Path, name: str) -> None:
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    app = XCAFApp_Application.GetApplication_s()
    doc = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
    app.NewDocument(TCollection_ExtendedString("MDTV-XCAF"), doc)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    TDataStd_Name.Set_s(st.AddShape(shape, False), TCollection_ExtendedString(name))
    w = STEPCAFControl_Writer()
    w.Transfer(doc, STEPControl_AsIs)
    w.Write(str(path))


# --- forme parametriche (build_from_spec) -------------------------------------------------------------------------------
def _edge(p0, p1):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.gp import gp_Pnt

    return BRepBuilderAPI_MakeEdge(gp_Pnt(*[float(c) for c in p0]), gp_Pnt(*[float(c) for c in p1])).Edge()


def _arc(p0, pm, p1):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.gp import gp_Pnt

    pt = lambda p: gp_Pnt(*[float(c) for c in p])   # noqa: E731
    return BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(pt(p0), pt(pm), pt(p1)).Value()).Edge()


def _wire(edges):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire

    w = BRepBuilderAPI_MakeWire()
    for e in edges:
        w.Add(e)
    return w.Wire()


def _face(wire):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace

    return BRepBuilderAPI_MakeFace(wire).Face()


def _rounded_rect_edges(x0, y0, x1, y1, r, z):
    if r <= 0:
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        return [_edge((*pts[i], z), (*pts[(i + 1) % 4], z)) for i in range(4)]
    k = r * (1 - math.sqrt(0.5))     # scostamento del punto medio dell'arco dal vertice
    return [_edge((x0 + r, y0, z), (x1 - r, y0, z)), _arc((x1 - r, y0, z), (x1 - k, y0 + k, z), (x1, y0 + r, z)),
            _edge((x1, y0 + r, z), (x1, y1 - r, z)), _arc((x1, y1 - r, z), (x1 - k, y1 - k, z), (x1 - r, y1, z)),
            _edge((x1 - r, y1, z), (x0 + r, y1, z)), _arc((x0 + r, y1, z), (x0 + k, y1 - k, z), (x0, y1 - r, z)),
            _edge((x0, y1 - r, z), (x0, y0 + r, z)), _arc((x0, y0 + r, z), (x0 + k, y0 + k, z), (x0 + r, y0, z))]


def outline_face(o, z: float = 0.0, corner_radius: float = 0.0):
    """Faccia piana dell'outline a quota z. `o` è un modello Circle/Rect/Slot/Polygon (domain/spec.py)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt

    kind = o.kind
    if kind == "circle":
        edge = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(o.center[0], o.center[1], z), gp_Dir(0, 0, 1)), o.d / 2)).Edge()
        return _face(_wire([edge]))
    if kind == "rect":
        cx, cy = o.center
        return _face(_wire(_rounded_rect_edges(cx - o.w / 2, cy - o.h / 2, cx + o.w / 2, cy + o.h / 2, corner_radius, z)))
    if kind == "slot":
        r, half = o.width / 2, (o.length - o.width) / 2
        a = math.radians(o.angle_deg)
        ca, sa = math.cos(a), math.sin(a)
        t = lambda x, y: (o.center[0] + x * ca - y * sa, o.center[1] + x * sa + y * ca, z)   # noqa: E731
        return _face(_wire([_edge(t(-half, -r), t(half, -r)), _arc(t(half, -r), t(half + r, 0), t(half, r)),
                            _edge(t(half, r), t(-half, r)), _arc(t(-half, r), t(-half - r, 0), t(-half, -r))]))
    pts = list(o.points)
    return _face(_wire([_edge((*pts[i], z), (*pts[(i + 1) % len(pts)], z)) for i in range(len(pts))]))


def _prism(face, depth: float):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Vec

    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, depth)).Shape()


def _cut_all(shape, tools):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.collections import List_TopoDS_Shape

    if not tools:
        return shape
    args, tl = List_TopoDS_Shape(), List_TopoDS_Shape()
    args.Append(shape)
    for t in tools:
        tl.Append(t)
    cut = BRepAlgoAPI_Cut()
    cut.SetArguments(args)
    cut.SetTools(tl)
    cut.Build()
    if not cut.IsDone():
        raise ValueError("taglio dei fori non riuscito: controlla che i fori stiano dentro il contorno e non si sovrappongano")
    return cut.Shape()


def _extrude_with_holes(outline, holes, depth: float, corner_radius: float = 0.0):
    body = _prism(outline_face(outline, 0.0, corner_radius), depth)
    return _cut_all(body, [_prism(outline_face(h, -1.0), depth + 2.0) for h in holes])


def build_shape(spec):
    """Costruisce la forma OCC di un PartSpec (domain/spec.py) già validato."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec

    from ...domain.spec import Rect, clean_path

    s = spec.shape
    if s.shape == "plate":
        shape = _extrude_with_holes(Rect(kind="rect", w=s.length, h=s.width, center=(s.length / 2, s.width / 2)), s.holes,
                                    s.thickness, s.corner_radius)
    elif s.shape == "extrude":
        shape = _extrude_with_holes(s.outline, s.holes, s.depth)
    elif s.shape == "revolve":
        face = _face(_wire([_edge((x, 0.0, z), (s.profile[(i + 1) % len(s.profile)][0], 0.0, s.profile[(i + 1) % len(s.profile)][1]))
                            for i, (x, z) in enumerate(s.profile)]))
        shape = BRepPrimAPI_MakeRevol(face, gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), math.radians(s.angle_deg)).Shape()
    else:
        shape = tube_shape(clean_path(s.path), s.bend_radius or 1.0, s.outer_diameter, s.wall, analytic=True)
    if any(spec.position):
        tr = gp_Trsf()
        tr.SetTranslation(gp_Vec(*spec.position))
        shape = BRepBuilderAPI_Transform(shape, tr, True).Shape()
    return shape


def check_shape(shape) -> dict:
    """Validità e volume della forma costruita (errore se non è un solido sensato)."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g, 1e-5, False, False)
    vol = abs(g.Mass())
    if not BRepCheck_Analyzer(shape).IsValid():
        raise ValueError("la forma costruita non è valida (OpenCASCADE): controlla le misure della specifica")
    if vol <= 1e-6:
        raise ValueError("la forma costruita ha volume nullo: controlla le misure della specifica")
    return {"volume_mm3": vol}
