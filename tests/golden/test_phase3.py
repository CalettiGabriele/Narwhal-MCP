"""Fase 3 con geometria reale: nesting con DXF, piano di saldatura, marcature, dime, schizzi, idrostatica, verifica a flessione."""
import math
from pathlib import Path

import pytest

from narwhal_mcp.services.core import NarwhalError
from narwhal_mcp.services.narwhal import Narwhal

pytestmark = pytest.mark.native
VELIERO = Path(__file__).resolve().parents[2] / "samples" / "veliero_8m_nw80.3dm"


@pytest.fixture
def nw(tmp_path, monkeypatch):
    monkeypatch.setenv("NARWHAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NARWHAL_DOWNLOADS", str(tmp_path / "dl"))
    n = Narwhal()
    n.open_project(str(tmp_path / "proj"), None, None)
    return n


def _plate(nw, code, L, W, t, pos=(0, 0, 0), mat="AH36", **kw):
    shape = {"shape": "plate", "length": L, "width": W, "thickness": t, **kw}
    return nw.build_from_spec({"name": code, "codice_pezzo": code, "materiale": mat, "position": list(pos), "shape": shape})


def _assembly(nw):
    _plate(nw, "P1", 600, 300, 8)
    _plate(nw, "P2", 600, 300, 8, pos=(600, 0, 0))
    nw.build_from_spec({"name": "R1", "codice_pezzo": "R1", "materiale": "AH36", "position": [0, 146, 8],
                        "shape": {"shape": "extrude", "depth": 80, "outline": {"kind": "rect", "w": 600, "h": 8, "center": [300, 4]}}})
    _plate(nw, "D1", 200, 100, 6, pos=(700, 50, 8))
    _plate(nw, "X", 100, 100, 8, pos=(5000, 0, 0))


# --- nesting --------------------------------------------------------------------------------------------------------------------
def test_nest_plates_writes_non_overlapping_sheets(nw):
    import ezdxf
    from shapely.geometry import Polygon

    _plate(nw, "A", 900, 400, 6, mat="5083")
    _plate(nw, "B", 600, 300, 6, mat="5083", holes=[{"kind": "circle", "d": 40, "center": [100, 100]}])
    _plate(nw, "C", 300, 200, 8, mat="5083")
    r = nw.nest_plates(layer="", quantita={"A": 3, "B": 4, "C": 5}, foglio_mm=[2000, 1000], distanza_mm=10, margine_bordo_mm=10, deliver=False)
    groups = {(g["materiale"], g["thickness_mm"]): g for g in r["groups"]}
    assert groups[("5083", 6.0)]["parts_placed"] == 7 and groups[("5083", 8.0)]["parts_placed"] == 5
    for f in r["files"]:
        polys = [Polygon(e.get_points("xy")) for e in ezdxf.readfile(nw.project.root / f).modelspace()
                 if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "CUT"]
        outers = [p for p in polys if not any(q is not p and q.contains(p) for q in polys)]     # i fori stanno dentro i pezzi
        for p in outers:
            assert p.bounds[0] >= 10 - 1e-6 and p.bounds[1] >= 10 - 1e-6 and p.bounds[2] <= 1990 + 1e-6 and p.bounds[3] <= 990 + 1e-6
        assert not any(a.buffer(-0.01).intersects(b.buffer(-0.01)) for i, a in enumerate(outers) for b in outers[i + 1:])
    with pytest.raises(NarwhalError, match="mancano"):
        nw.nest_plates(codice="A")


def test_nest_profiles_uses_developed_tube_length(nw):
    nw.build_from_spec({"name": "T", "codice_pezzo": "T", "materiale": "316L", "shape": {"shape": "tube", "outer_diameter": 33.7, "wall": 2,
                        "bend_radius": 50, "path": [[0, 0, 0], [600, 0, 0], [600, 400, 0]]}})
    r = nw.nest_profiles(codice="T", quantita={"T": 7}, barra_mm=6000, lama_mm=3)
    (g,) = r["groups"]
    assert g["sezione"] == "tubo Ø33.7×2" and g["cuts"][0]["pieces"][0]["length_mm"] == pytest.approx(978.5, abs=0.1)
    assert [len(c["pieces"]) for c in g["cuts"]] == [6, 1]


# --- saldatura e marcature ------------------------------------------------------------------------------------------------------
def test_weld_plan_on_a_small_assembly(nw):
    _assembly(nw)
    r = nw.weld_plan(layer="")
    by = {(j["a"], j["b"]): j for j in r["joints"]}
    assert by[("P1", "P2")]["type"] == "testa a testa" and by[("P1", "P2")]["length_mm"] == pytest.approx(300)
    assert by[("P1", "R1")]["type"] == "a T (angolo)" and by[("P1", "R1")]["weld_length_mm"] == pytest.approx(1200)
    assert by[("P2", "D1")]["type"] == "a sovrapposizione"
    assert ("P2", "R1") not in by                     # si toccano solo su uno spigolo: nessun giunto
    assert r["isolated"] == ["X"]


def test_weld_throat_comes_from_the_profile(nw):
    _assembly(nw)
    d = nw.project.root / "config" / "shop_profiles"
    d.mkdir(parents=True)
    (d / "sald.yaml").write_text("name: sald\nweld_throat_ratio: 0.7\n")
    j = next(j for j in nw.weld_plan(layer="", profilo="sald")["joints"] if j["b"] == "R1")
    assert j["throat_mm"] == pytest.approx(5.6)


def test_cut_file_marking_places_attached_parts(nw):
    import ezdxf

    _plate(nw, "P1", 600, 300, 8)
    nw.build_from_spec({"name": "R1", "codice_pezzo": "R1", "materiale": "AH36", "position": [0, 146, 8],
                        "shape": {"shape": "extrude", "depth": 80, "outline": {"kind": "rect", "w": 600, "h": 8, "center": [300, 4]}}})
    _plate(nw, "S1", 50, 40, 6, pos=(100, 20, -6))
    r = nw.export_cut_file(codice="P1", marcatura=True, deliver=False)
    p = r["parts"][0]
    assert p["markings"] == 2 and any("retro" in w for w in p["warnings"])
    doc = ezdxf.readfile(nw.project.root / p["file"])
    eng = [e for e in doc.modelspace() if e.dxf.layer == "ENGRAVE" and e.dxftype() == "LWPOLYLINE"]
    boxes = sorted(tuple(round(v) for v in (min(x for x, _ in e.get_points("xy")), min(y for _, y in e.get_points("xy")),
                                             max(x for x, _ in e.get_points("xy")), max(y for _, y in e.get_points("xy")))) for e in eng)
    assert boxes == [(0, 146, 600, 154), (100, 20, 150, 60)]
    texts = {e.dxf.text for e in doc.modelspace() if e.dxftype() == "TEXT" and e.dxf.layer == "ENGRAVE"}
    assert texts == {"P1", "R1", "S1 (retro)"}


def test_template_pdf_pages(nw):
    _plate(nw, "P1", 600, 300, 8, corner_radius=20)
    r = nw.export_template(codice="P1", deliver=False)
    assert (r["columns"], r["rows"], r["pages"]) == (4, 2, 8) and (nw.project.root / r["file"]).read_bytes()[:5] == b"%PDF-"
    a3 = nw.export_template(codice="P1", pagina="A3", deliver=False)
    assert a3["pages"] < r["pages"]


# --- schizzo --------------------------------------------------------------------------------------------------------------------
def test_sketch_to_profile_to_part(nw, tmp_path):
    from PIL import Image, ImageDraw

    im = Image.new("L", (1200, 800), 235)
    d = ImageDraw.Draw(im)
    d.line([(100, 100), (1100, 104), (1098, 700), (102, 697), (100, 100)], fill=30, width=7)
    d.ellipse([250, 300, 370, 420], outline=25, width=6)
    d.rectangle([600, 350, 850, 500], outline=30, width=6)
    d.text((500, 150), "PIASTRA 500x300", fill=20)
    d.line([(100, 760), (1100, 760)], fill=30, width=3)
    f = tmp_path / "schizzo.png"
    im.save(f)
    r = nw.sketch_to_2d("Piastra schizzo", path=str(f), larghezza_mm=500)
    assert r["size_mm"][0] == 500 and r["size_mm"][1] == pytest.approx(300, abs=2)
    assert len(r["holes"]) == 2 and any(h.startswith("Ø") for h in r["holes"]) and r["preview_png"]
    circle = next(h for h in r["holes"] if h.startswith("Ø"))
    assert float(circle[1:].split()[0]) == pytest.approx(57, abs=3)            # cerchio da 114 px di mezzeria a 0,5 mm/px
    b = nw.build_from_spec({"name": "Da schizzo", "shape": {"shape": "extrude", "depth": 8, "outline": {"kind": "object", "object_id": r["object_id"]}}})
    assert b["profile_from"]["holes"] == 2
    with pytest.raises(NarwhalError, match="una sola misura"):
        nw.sketch_to_2d("X", path=str(f))


def test_sketch_without_closed_outline_is_refused(nw, tmp_path):
    from PIL import Image, ImageDraw

    im = Image.new("L", (600, 400), 240)
    ImageDraw.Draw(im).line([(50, 50), (550, 60), (540, 350)], fill=20, width=6)
    f = tmp_path / "aperto.png"
    im.save(f)
    with pytest.raises(NarwhalError, match="Nessun contorno chiuso"):
        nw.sketch_to_2d("Aperto", path=str(f), larghezza_mm=100)


# --- idrostatica --------------------------------------------------------------------------------------------------------------------
def test_box_barge_hydrostatics_through_the_engine(nw):
    nw.build_from_spec({"name": "Chiatta", "shape": {"shape": "extrude", "depth": 2000, "outline": {"kind": "rect", "w": 10000, "h": 3000, "center": [5000, 0]}}})
    r = nw.hydrostatics(name="Chiatta", immersione_mm=1000, kg_mm=1000, angoli=[0, 10, 20, 30])
    u = r["upright"]
    assert u["volume_m3"] == pytest.approx(30.0) and u["kb_mm"] == pytest.approx(500) and u["bmt_mm"] == pytest.approx(750, abs=0.5)
    assert u["gmt_mm"] == pytest.approx(250, abs=0.5) and u["displacement_kg"] == pytest.approx(30750)
    for row in r["gz"]:
        p = math.radians(row["heel_deg"])
        assert row["gz_mm"] == pytest.approx(math.sin(p) * (250 + 375 * math.tan(p) ** 2), abs=1.0)
    same = nw.hydrostatics(name="Chiatta", dislocamento_kg=30750, kg_mm=1000, angoli=[0, 10])
    assert same["upright"]["draft_mm"] == pytest.approx(1000, abs=0.5)
    assert not any("inviluppo" in w for w in r["warnings"])


def test_veliero_hydrostatics_from_hull_plating(nw):
    nw.import_model(str(VELIERO))
    ids = [o["id"] for o in nw.find_objects(layer="Fasciame")["objects"]] + [o["id"] for o in nw.find_objects(layer="Coperta")["objects"]]
    r = nw.hydrostatics(ids=ids, stazioni=21)
    u = r["upright"]
    assert u["displacement_kg"] == pytest.approx(nw.analyze_mass_properties()["total_mass_kg"], rel=0.01)   # galleggia alla massa del modello
    assert 0 < u["draft_mm"] < 1300 and u["gmt_mm"] > 0 and abs(u["tcb_mm"]) < 20
    assert r["gz_summary"]["gz_max_mm"] > 0 and any("inviluppo" in w for w in r["warnings"])


# --- flessione --------------------------------------------------------------------------------------------------------------------
def test_load_check_against_beam_formulas(nw):
    nw.build_from_spec({"name": "Barra", "codice_pezzo": "B1", "materiale": "S235",
                        "shape": {"shape": "extrude", "depth": 20, "outline": {"kind": "rect", "w": 1000, "h": 40, "center": [500, 0]}}})
    I = 40 * 20 ** 3 / 12
    r = nw.load_check(codice="B1", schema="appoggiata_centro", carico_n=1000, direzione="z", fattore_sicurezza=1.5)
    assert r["sigma_mpa"] == pytest.approx(1000 * 1000 / 4 * 10 / I, rel=1e-3)
    assert r["deflection_mm"] == pytest.approx(1000 * 1000 ** 3 / (48 * 210000 * I), rel=1e-3) and r["within_allowable"]
    lateral = nw.load_check(codice="B1", schema="mensola_punta", carico_n=200, direzione="y")
    assert lateral["sigma_mpa"] == pytest.approx(200 * 1000 * 20 / (20 * 40 ** 3 / 12), rel=1e-3)
    with pytest.raises(NarwhalError, match="assiale"):
        nw.load_check(codice="B1", carico_n=100, direzione="x")
    with pytest.raises(NarwhalError, match="carico totale"):
        nw.load_check(codice="B1")


def test_load_check_tube_and_welded_aluminium(nw):
    nw.build_from_spec({"name": "Candeliere", "codice_pezzo": "C1", "materiale": "316L",
                        "shape": {"shape": "tube", "outer_diameter": 33.7, "wall": 2, "path": [[0, 0, 0], [0, 0, 600]]}})
    r = nw.load_check(codice="C1", schema="mensola_punta", carico_n=500, direzione="x")
    I = math.pi / 4 * (16.85 ** 4 - 14.85 ** 4)
    assert r["sigma_mpa"] == pytest.approx(500 * 600 * 16.85 / I, rel=0.01)             # cerchi discretizzati: entro 1%
    nw.build_from_spec({"name": "Profilo", "codice_pezzo": "A1", "materiale": "6082",
                        "shape": {"shape": "extrude", "depth": 30, "outline": {"kind": "rect", "w": 800, "h": 30, "center": [400, 0]}}})
    base = nw.load_check(codice="A1", carico_n=500)
    welded = nw.load_check(codice="A1", carico_n=500, saldato=True)
    assert base["yield_mpa"] == 250 and welded["yield_mpa"] == 115 and welded["utilization"] > base["utilization"]


# --- correzioni dopo la revisione indipendente --------------------------------------------------------------------------------
def test_bent_and_stepped_sheets_are_not_flat(nw):
    nw.build_from_spec({"name": "L", "codice_pezzo": "L", "materiale": "AH36", "shape": {"shape": "extrude", "depth": 400,
                        "outline": {"kind": "polygon", "points": [[0, 0], [300, 0], [300, 4], [4, 4], [4, 60], [0, 60]]}}})
    nw.build_from_spec({"name": "G", "codice_pezzo": "G", "materiale": "AH36", "position": [1000, 0, 0], "shape": {"shape": "extrude", "depth": 200,
                        "outline": {"kind": "polygon", "points": [[0, 0], [300, 0], [300, 6], [150, 6], [150, 10], [0, 10]]}}})
    for code in ("L", "G"):
        with pytest.raises(NarwhalError, match="non è una lamiera piana"):
            nw.develop_flat_pattern(codice=code)
        with pytest.raises(NarwhalError, match="non è una lamiera piana"):
            nw.export_cut_file(codice=code, deliver=False)
    _plate(nw, "P", 300, 200, 8, pos=(3000, 0, 0))
    assert nw.develop_flat_pattern(codice="P")["parts"][0]["thickness_mm"] == pytest.approx(8.0)


def test_tiny_openings_are_kept_in_the_cut_file(nw):
    import ezdxf

    _plate(nw, "T", 200, 100, 4, holes=[{"kind": "circle", "d": 0.9, "center": [50, 50]}, {"kind": "circle", "d": 20, "center": [150, 50]}])
    r = nw.export_cut_file(codice="T", deliver=False)
    p = r["parts"][0]
    cut = [e for e in ezdxf.readfile(nw.project.root / p["file"]).modelspace() if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "CUT"]
    assert len(cut) == 3 and any("sotto 1 mm²" in w for w in p["warnings"])      # contorno + foro da 20 + foro da 0,9


def test_oversized_requests_are_refused_not_truncated(nw):
    for k in range(11):
        _plate(nw, f"Q{k}", 100, 100, 5, pos=(k * 200, 0, 0))
    with pytest.raises(NarwhalError, match="al massimo 10"):
        nw.export_cut_file(ids=[o["id"] for o in nw.find_objects()["objects"]], deliver=False)
    with pytest.raises(NarwhalError, match="copie in tutto"):
        nw.nest_plates(codice="Q0", quantita={"Q0": 1001}, foglio_mm=[2000, 1000], distanza_mm=5, margine_bordo_mm=5, deliver=False)
    cm = nw.check_manufacturability(ids=[o["id"] for o in nw.find_objects()["objects"]])
    assert cm["truncated"] and len(cm["not_examined"]) == 1


def test_template_marks_back_side_markings(nw):
    _plate(nw, "P1", 600, 300, 8)
    _plate(nw, "S1", 50, 40, 6, pos=(100, 20, -6))
    r = nw.export_template(codice="P1", deliver=False)
    import re
    import zlib

    raw = (nw.project.root / r["file"]).read_bytes()
    text = b""
    import base64

    for m in re.finditer(rb"stream\r?\n(.*?)endstream", raw, re.S):     # pagine: ASCII85 + FlateDecode (ReportLab)
        data = m.group(1).strip()
        try:
            text += zlib.decompress(base64.a85decode(data[:-2] if data.endswith(b"~>") else data))
        except (ValueError, zlib.error):
            text += data
    assert b"RETRO" in text and b"blu tratteggiato" in text


def test_revisions_see_moved_holes_with_same_volume(nw, tmp_path):
    spec = {"name": "Piastra fori", "codice_pezzo": "PF", "materiale": "AH36",
            "shape": {"shape": "plate", "length": 400, "width": 200, "thickness": 8,
                      "holes": [{"kind": "circle", "d": 20, "center": [100, 50]}, {"kind": "circle", "d": 20, "center": [300, 150]}]}}
    nw.build_from_spec(spec)
    base = nw.project.manifest.current_revision
    moved = {**spec, "shape": {**spec["shape"], "holes": [{"kind": "circle", "d": 20, "center": [100, 150]}, {"kind": "circle", "d": 20, "center": [300, 50]}]}}
    nw.build_from_spec(moved)            # stessi volume, area, ingombro e baricentro: cambia solo dove sono i fori
    res = nw.compare_revisions(da=base, a=nw.project.manifest.current_revision)
    (row,) = res["changed"]
    assert "shape" in row["geometry"] and set(row["geometry"]) == {"shape"}


def test_revisions_reread_inch_dxf_at_the_same_scale(nw, tmp_path):
    import ezdxf

    def write(path, w):
        doc = ezdxf.new()
        doc.header["$INSUNITS"] = 1       # pollici
        doc.modelspace().add_lwpolyline([(0, 0), (w, 0), (w, 2), (0, 2)], close=True, dxfattribs={"layer": "PROFILO"})
        doc.saveas(path)

    f = tmp_path / "profilo.dxf"
    write(f, 4)
    nw.import_model(str(f))
    base = nw.project.manifest.current_revision
    first = list(nw.project.objects().values())[0].bbox
    write(f, 5)                           # nuova versione: 5 pollici invece di 4
    nw.import_model(str(f))
    res = nw.compare_revisions(da=base, a=nw.project.manifest.current_revision)
    (row,) = res["changed"]
    assert first[3] - first[0] == pytest.approx(4 * 25.4)
    assert row["geometry"]["bbox_size_mm"]["da"][0] == pytest.approx(4 * 25.4) and row["geometry"]["bbox_size_mm"]["a"][0] == pytest.approx(5 * 25.4)


# --- secondo giro della revisione --------------------------------------------------------------------------------------------------
def _step_shape(nw, tmp_path, shape, name):
    from narwhal_mcp.engines.native.builders import write_step

    f = tmp_path / f"{name}.step"
    write_step(shape, f, name)
    nw.import_model(str(f))
    return next(o for o in nw.find_objects(name=name)["objects"])


def _disc(r=60.0, t=5.0, chamfer=0.0, hole=0.0, hole_chamfer=0.0):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    s = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), r, t).Shape()
    if hole:
        s = BRepAlgoAPI_Cut(s, BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, -1), gp_Dir(0, 0, 1)), hole / 2, t + 2).Shape()).Shape()

    def chamfer_edges(shape, pick, d):
        mk = BRepFilletAPI_MakeChamfer(shape)
        ex = TopExp_Explorer(shape, TopAbs_EDGE)
        while ex.More():
            e = TopoDS.Edge_s(ex.Current()) if hasattr(TopoDS, "Edge_s") else TopoDS.Edge(ex.Current())
            c = BRepAdaptor_Curve(e)
            p = c.Value((c.FirstParameter() + c.LastParameter()) / 2)
            if pick(p):
                mk.Add(d, e)
            ex.Next()
        return mk.Shape()

    if chamfer:      # smusso sui due spigoli esterni
        s = chamfer_edges(s, lambda p: (p.X() ** 2 + p.Y() ** 2) ** 0.5 > r - 0.1, chamfer)
    if hole_chamfer:  # svasatura solo sul lato superiore del foro
        s = chamfer_edges(s, lambda p: (p.X() ** 2 + p.Y() ** 2) ** 0.5 < hole / 2 + 0.1 and p.Z() > t - 0.1, hole_chamfer)
    return s


def test_chamfered_edge_is_not_a_hole_in_the_cut_file(nw, tmp_path):
    import ezdxf

    o = _step_shape(nw, tmp_path, _disc(chamfer=0.5), "Disco smussato")
    r = nw.export_cut_file(ids=[o["id"]], deliver=False)
    p = r["parts"][0]
    cut = [e for e in ezdxf.readfile(nw.project.root / p["file"]).modelspace() if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "CUT"]
    assert len(cut) == 1 and p["size_mm"][0] == pytest.approx(120, abs=0.1)       # un solo contorno, al bordo più esterno
    assert any("smussati" in w for w in p["warnings"])
    h = _step_shape(nw, tmp_path, _disc(hole=30), "Disco forato")
    r = nw.export_cut_file(ids=[h["id"]], deliver=False)
    cut = [e for e in ezdxf.readfile(nw.project.root / r["parts"][0]["file"]).modelspace() if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "CUT"]
    assert len(cut) == 2


def test_countersink_cuts_only_the_through_hole(nw, tmp_path):
    o = _step_shape(nw, tmp_path, _disc(t=8, hole=20, hole_chamfer=2), "Disco svasato")
    p = nw.develop_flat_pattern(ids=[o["id"]])["parts"][0]
    (hole,) = [h for h in p["hole_table"] if h["kind"] == "circle"]
    assert hole["d"] == pytest.approx(20, abs=0.1)                                   # il foro passante, non la svasatura
    assert any("non passanti" in w for w in p["warnings"])


def test_plate_cache_is_per_project_even_if_the_project_changes_mid_call(nw, tmp_path):
    _plate(nw, "P", 300, 200, 8)
    (o,) = nw.project.objects().values()
    root_a = nw.project.root
    real = nw.engine.plate_sections

    def switching(objs, derived):          # un'altra chiamata apre un altro progetto mentre il motore lavora
        res = real(objs, derived)
        nw.open_project(str(tmp_path / "B"), None, None)
        return res

    nw.engine.plate_sections = switching
    try:
        nw._prefetch_plate_sections([o])
    finally:
        nw.engine.plate_sections = real
    keys = list(nw.__dict__["_plate_cache"])
    assert keys and all(k[1] == str(root_a) for k in keys)          # il risultato di A resta sotto la chiave di A


def test_load_check_is_translation_invariant():
    from narwhal_mcp.services.loads import bending, section_properties

    L = [(0, 0), (10, 0), (10, 2), (2, 2), (2, 10), (0, 10)]
    far = [(x + 1e6, y + 1e6) for x, y in L]
    a = bending(section_properties([{"exterior": L, "holes": []}]), True, 1000.0)
    b = bending(section_properties([{"exterior": far, "holes": []}]), True, 1000.0)
    assert b["I_eff"] == pytest.approx(a["I_eff"], rel=1e-6) and b["sigma"] == pytest.approx(a["sigma"], rel=1e-6)


def test_vanishing_angle_in_the_first_interval():
    from narwhal_mcp.services import hydro

    s = hydro.curve_summary([{"heel_deg": 0, "gz_mm": 10}, {"heel_deg": 20, "gz_mm": -10}])
    assert s["vanishing_angle_deg"] == pytest.approx(10)
    z = hydro.curve_summary([{"heel_deg": 0, "gz_mm": 0}, {"heel_deg": 20, "gz_mm": -10}])
    assert z["vanishing_angle_deg"] is None


def test_face_matching_sees_rotated_bounding_boxes():
    from narwhal_mcp.services.revisions import same_faces

    a = [[100.0, 0, 0, 0, 20, 19.9, 0], [100.0, 0.005, 0, 0, 20, 19.9, 0], [50.0, 5, 5, 0, 10, 5, 0]]
    b = list(reversed(a))
    assert same_faces(a, b, 0.01) and same_faces(b, a, 0.01)
    rotated = [[100.0, 0, 0, 0, 19.9, 20, 0], [100.0, 0.005, 0, 0, 20, 19.9, 0], [50.0, 5, 5, 0, 10, 5, 0]]
    assert not same_faces(a, rotated, 0.01)


# --- terzo giro della revisione --------------------------------------------------------------------------------------------------
def _box_minus(*tools, size=(100.0, 100.0, 10.0)):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    s = BRepPrimAPI_MakeBox(*size).Shape()
    for t in tools:
        s = BRepAlgoAPI_Cut(s, t).Shape()
    return s


def _cyl(x, y, z, d, h, direction=(0, 0, 1)):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(*direction)), d / 2, h).Shape()


def test_inclined_hole_blocks_the_cut(nw, tmp_path):
    s = _box_minus(_cyl(40, 50, -10, 4, 60, (0.7071, 0, 0.7071)))          # foro Ø4 inclinato di 45° in 10 mm
    o = _step_shape(nw, tmp_path, s, "Foro inclinato")
    with pytest.raises(NarwhalError, match="non in modo perpendicolare"):
        nw.export_cut_file(ids=[o["id"]], deliver=False)


def test_plates_with_blind_features_are_refused_not_cut(nw, tmp_path):
    """Fori ciechi contrapposti, cava sul retro, foro cieco accanto a uno passante: oggi la lamiera non risulta piana (facce
    parallele a più distanze) e sviluppo e taglio la rifiutano. Nessun DXF con un foro sbagliato o mancante."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    shapes = {
        "Fori contrapposti": _box_minus(_cyl(50, 50, 4.5, 8, 6), _cyl(50, 50, -1, 8, 5.4)),     # diaframma tra z 4,4 e 4,5
        "Cava retro": _box_minus(BRepPrimAPI_MakeBox(gp_Pnt(30, 45, -1), 40.0, 10.0, 1.5).Shape()),  # cava da 0,5 mm sotto
        "Passante e cieco": _box_minus(_cyl(30, 50, -1, 10, 12), _cyl(70, 50, 5, 10, 6)),
    }
    for name, shape in shapes.items():
        o = _step_shape(nw, tmp_path, shape, name)
        with pytest.raises(NarwhalError, match="non è una lamiera piana"):
            nw.develop_flat_pattern(ids=[o["id"]])
        with pytest.raises(NarwhalError, match="non è una lamiera piana"):
            nw.export_cut_file(ids=[o["id"]], deliver=False)


def test_rotated_ellipse_hole_is_a_change(nw, tmp_path):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeBox
    from OCP.gp import gp_Ax2, gp_Dir, gp_Elips, gp_Pnt, gp_Vec

    from narwhal_mcp.engines.native.builders import write_step

    def plate(angle_deg):
        import math

        a = math.radians(angle_deg)
        el = gp_Elips(gp_Ax2(gp_Pnt(50, 50, -1), gp_Dir(0, 0, 1), gp_Dir(math.cos(a), math.sin(a), 0)), 10.0, 9.925)
        face = BRepBuilderAPI_MakeFace(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(el).Edge()).Wire()).Face()
        return BRepAlgoAPI_Cut(BRepPrimAPI_MakeBox(100.0, 100.0, 10.0).Shape(), BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, 12)).Shape()).Shape()

    f = tmp_path / "ellisse.step"
    write_step(plate(45), f, "Piastra ellisse")
    nw.import_model(str(f))
    base = nw.project.manifest.current_revision
    write_step(plate(-45), f, "Piastra ellisse")
    nw.import_model(str(f))
    res = nw.compare_revisions(da=base, a=nw.project.manifest.current_revision)
    assert res["summary"]["changed"] == 1 and "shape" in res["changed"][0]["geometry"]


def test_face_matching_finds_a_complete_assignment_in_any_order():
    import itertools

    from narwhal_mcp.services.revisions import same_faces

    a = [[100.0, x, 0, 0, 10, 10, 0] for x in (0, 0.008, 0.009)]
    b = [[100.0, x, 0, 0, 10, 10, 0] for x in (0.008, -0.008, 0.012)]
    results = {same_faces(list(pa), list(pb), 0.01) for pa in itertools.permutations(a) for pb in itertools.permutations(b)}
    assert results == {True}
    assert same_faces(b, a, 0.01)
