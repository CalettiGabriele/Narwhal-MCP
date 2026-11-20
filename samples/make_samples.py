"""Genera i modelli di prova (liberi, creati da zero): STEP, STL, DXF, 3DM. Uso: uv run python samples/make_samples.py"""

import os
import sys
from pathlib import Path

OUT = Path(__file__).parent


def step_files() -> None:
    os.dup2(2, 1)  # OCC scrive sullo stdout
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    def new_doc():
        app = XCAFApp_Application.GetApplication_s()
        doc = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
        app.NewDocument(TCollection_ExtendedString("MDTV-XCAF"), doc)
        return doc, XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

    def name(label, text):
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(text))

    # piastra 200x100x10 con foro D30
    plate = BRepPrimAPI_MakeBox(200, 100, 10).Shape()
    hole = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(100, 50, -1), gp_Dir(0, 0, 1)), 15, 12).Shape()
    doc, st = new_doc()
    name(st.AddShape(BRepAlgoAPI_Cut(plate, hole).Shape(), False), "Piastra con foro")
    w = STEPCAFControl_Writer()
    w.Transfer(doc, STEPControl_AsIs)
    w.Write(str(OUT / "piastra_con_foro.step"))

    # assieme: paratia + rinforzo spostato
    doc, st = new_doc()
    a = st.AddShape(BRepPrimAPI_MakeBox(10, 800, 300).Shape(), False)
    b = st.AddShape(BRepPrimAPI_MakeBox(10, 80, 300).Shape(), False)
    name(a, "Paratia 112")
    name(b, "Rinforzo R1")
    asm = st.NewShape()
    name(asm, "Blocco 12")
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(10, 100, 0))
    st.AddComponent(asm, a, TopLoc_Location())
    st.AddComponent(asm, b, TopLoc_Location(t))
    st.UpdateAssemblies()
    w = STEPCAFControl_Writer()
    w.Transfer(doc, STEPControl_AsIs)
    w.Write(str(OUT / "assieme_paratia.step"))


def stl_file() -> None:
    import numpy as np
    import trimesh

    # profilo a L (60 x 35, spessore 5) estruso di 40: mesh chiusa costruita a mano (nessun motore di triangolazione)
    prof = [(0, 0), (60, 0), (60, 5), (5, 5), (5, 35), (0, 35)]
    h, n = 40.0, len(prof)
    verts = [(x, y, 0.0) for x, y in prof] + [(x, y, h) for x, y in prof]
    faces = []
    for i in range(1, n - 1):                       # coperchi: ventaglio dal vertice 0 (il profilo è a stella)
        faces.append((0, i + 1, i))                 # fondo, normale verso -Z
        faces.append((n, n + i, n + i + 1))         # sopra, normale verso +Z
    for i in range(n):                              # fianchi
        j = (i + 1) % n
        faces += [(i, j, n + j), (i, n + j, n + i)]
    trimesh.Trimesh(np.array(verts), np.array(faces), process=True).export(str(OUT / "staffa.stl"))


def dxf_file() -> None:
    import ezdxf

    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # mm
    doc.layers.add("TAGLIO")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (120, 0), (120, 60), (0, 60)], close=True, dxfattribs={"layer": "TAGLIO"})
    msp.add_circle((60, 30), 10, dxfattribs={"layer": "TAGLIO"})
    doc.saveas(str(OUT / "profilo.dxf"))


def threedm_file() -> None:
    import rhino3dm as r

    f = r.File3dm()
    f.Settings.ModelUnitSystem = r.UnitSystem.Millimeters
    lay = r.Layer()
    lay.Name = "Struttura"
    li = f.Layers.Add(lay)
    # rhino3dm 8: creare un layer figlio con ParentLayerId
    child = r.Layer()
    child.Name = "Paratie"
    child.ParentLayerId = f.Layers[li].Id
    ci = f.Layers.Add(child)
    a = r.ObjectAttributes()
    a.LayerIndex, a.Name = ci, "Paratia 112"
    for k, v in {"codice_pezzo": "P12-045", "tipo_elemento": "paratia", "spessore_mm": "10", "materiale": "AH36"}.items():
        a.SetUserString(k, v)
    f.Objects.AddBrep(r.Brep.CreateFromBox(r.Box(r.BoundingBox(0, 0, 0, 200, 100, 10))), a)
    b = r.ObjectAttributes()
    b.LayerIndex, b.Name = ci, "Tubo"
    b.SetUserString("codice_pezzo", "T12-001")
    f.Objects.AddBrep(r.Cylinder(r.Circle(r.Point3d(300, 50, 0), 20), 150).ToBrep(True, True), b)
    f.Write(str(OUT / "paratia.3dm"), 7)


if __name__ == "__main__":
    step_files()
    stl_file()
    dxf_file()
    threedm_file()
    print("generati:", ", ".join(sorted(p.name for p in OUT.iterdir() if p.suffix in (".step", ".stl", ".dxf", ".3dm"))), file=sys.stderr)
