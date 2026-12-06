"""build_from_spec con geometria reale: volumi attesi a mano, il pezzo costruito è riconosciuto dagli altri tool."""
import math

import pytest

from narwhal_mcp.services.narwhal import Narwhal

pytestmark = pytest.mark.native


@pytest.fixture
def nw(tmp_path, monkeypatch):
    monkeypatch.setenv("NARWHAL_HOME", str(tmp_path / "home"))
    n = Narwhal()
    n.open_project(str(tmp_path / "proj"), None, None)
    return n


PLATE = {"name": "Piastra rinforzo", "codice_pezzo": "NW80-PR-001", "materiale": "5083", "direzione_laminazione": "lungo",
         "shape": {"shape": "plate", "length": 400, "width": 200, "thickness": 8, "corner_radius": 10,
                   "holes": [{"kind": "circle", "d": 20, "center": [50, 50]}, {"kind": "slot", "length": 60, "width": 20, "center": [200, 100]},
                             {"kind": "rect", "w": 40, "h": 30, "center": [330, 100]}]}}


def test_plate_volume_and_recognised_holes(nw):
    r = nw.build_from_spec(PLATE)
    corners = 4 * (10**2 - math.pi * 10**2 / 4)
    holes = math.pi * 10**2 + ((60 - 20) * 20 + math.pi * 10**2) + 40 * 30
    assert r["volume_mm3"] == pytest.approx((400 * 200 - corners - holes) * 8, rel=1e-4)
    assert r["mass_kg"] == pytest.approx(r["volume_mm3"] * 2.66e-6, rel=1e-4) and r["fidelity"] == "exact"
    v = nw.verify_part(codice="NW80-PR-001")["parts"][0]
    assert any("1× Ø20" in c["text"] and "1× asola 60×20" in c["text"] and "rettangolare 40×30" in c["text"] for c in v["checks"])
    assert any("coerente" in c["text"] for c in v["checks"])


def test_built_plate_goes_through_the_whole_production_flow(nw, tmp_path):
    nw.build_from_spec(PLATE)
    fp = nw.develop_flat_pattern(codice="NW80-PR-001")["parts"][0]
    assert fp["size_mm"] == [400.0, 200.0] and fp["grain"] == "lungo"
    out = nw.export_cut_file(codice="NW80-PR-001", deliver=False)
    assert out["files"] and (nw.project.root / out["files"][0]).is_file()
    sheet = nw.quick_sheet(codice="NW80-PR-001", titolo="Piastra rinforzo")
    assert sheet["status"] == "BOZZA" and "Ø20" in sheet["holes"]


def test_extrude_revolve_and_position(nw):
    bar = nw.build_from_spec({"name": "Barra L", "materiale": "316L", "shape": {"shape": "extrude", "depth": 300,
                              "outline": {"kind": "polygon", "points": [[0, 0], [100, 0], [100, 20], [20, 20], [20, 60], [0, 60]]}}})
    assert bar["volume_mm3"] == pytest.approx(2800 * 300, rel=1e-6)
    ring = nw.build_from_spec({"name": "Flangia", "shape": {"shape": "revolve", "profile": [[20, 0], [60, 0], [60, 10], [30, 10], [30, 40], [20, 40]]},
                               "position": [100, 200, 300]})
    assert ring["volume_mm3"] == pytest.approx(math.pi * ((60**2 - 20**2) * 10 + (30**2 - 20**2) * 30), rel=1e-6)
    assert ring["bbox_mm"] == pytest.approx([40, 140, 300, 160, 260, 340], abs=0.01)
    half = nw.build_from_spec({"name": "Mezza flangia", "shape": {"shape": "revolve", "angle_deg": 180, "profile": [[20, 0], [60, 0], [60, 10], [20, 10]]}})
    assert half["volume_mm3"] == pytest.approx(math.pi * (60**2 - 20**2) * 10 / 2, rel=1e-6)


def test_built_tube_is_read_back_by_the_bend_table(nw):
    nw.build_from_spec({"name": "Tubo prova", "codice_pezzo": "NW80-TB-009", "materiale": "316L",
                        "shape": {"shape": "tube", "outer_diameter": 33.7, "wall": 2, "bend_radius": 50,
                                  "path": [[0, 0, 0], [600, 0, 0], [600, 400, 0], [600, 400, 300]]}})
    t = nw.compute_tube_bend_table(codice="NW80-TB-009")["parts"][0]
    assert [r["feed_mm"] for r in t["rows"][:3]] == pytest.approx([550, 300, 250], abs=0.01)
    assert [b["rotation_deg"] for b in t["bends"]] == pytest.approx([0, 90], abs=0.01)
    assert t["outer_diameter_mm"] == pytest.approx(33.7) and t["wall_mm"] == pytest.approx(2.0) and t["warnings"] == []
    assert not any("dichiarato" in w for w in t["warnings"])        # diametro e parete dichiarati dalla specifica coincidono col modello


def test_new_version_replaces_and_compare_revisions_sees_it(nw):
    a = nw.build_from_spec(PLATE)
    base = nw.project.manifest.current_revision
    thicker = {**PLATE, "shape": {**PLATE["shape"], "thickness": 10}}
    b = nw.build_from_spec(thicker)
    assert b["replaced"] and b["object"]["id"] != a["object"]["id"]
    assert [o["name"] for o in nw.find_objects(name="Piastra rinforzo")["objects"]] == ["Piastra rinforzo"]
    res = nw.compare_revisions(da=base, a=nw.project.manifest.current_revision)
    (row,) = res["changed"]
    assert row["geometry"]["bbox_size_mm"]["da"][2] == pytest.approx(8) and row["geometry"]["bbox_size_mm"]["a"][2] == pytest.approx(10)
    assert row["attributes"]["spessore_mm"] == {"da": "8", "a": "10"}


def test_geometry_errors_are_clear(nw):
    from narwhal_mcp.services.core import NarwhalError

    with pytest.raises(NarwhalError, match="esce dal contorno"):
        nw.build_from_spec({**PLATE, "shape": {**PLATE["shape"], "holes": [{"kind": "circle", "d": 50, "center": [10, 10]}]}})


# --- 2D -> 3D da un profilo importato (DXF/SVG) -------------------------------------------------------------------------------
def _dxf(tmp_path):
    import ezdxf

    doc = ezdxf.new()
    doc.units = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (200, 0), (200, 100), (0, 100)], close=True, dxfattribs={"layer": "PIASTRA"})
    msp.add_circle((50, 50), 15, dxfattribs={"layer": "PIASTRA"})
    msp.add_lwpolyline([(120, 40), (170, 40), (170, 70), (120, 70)], close=True, dxfattribs={"layer": "PIASTRA"})
    msp.add_lwpolyline([(20, 0), (60, 0), (60, 10), (30, 10), (30, 40), (20, 40)], close=True, dxfattribs={"layer": "PROFILO"})
    msp.add_line((0, 0), (10, 0), dxfattribs={"layer": "APERTO"})
    msp.add_line((10, 0), (10, 10), dxfattribs={"layer": "APERTO"})
    msp.add_lwpolyline([(0, 0), (10, 0), (10, 10)], close=True, dxfattribs={"layer": "DUE"})
    msp.add_lwpolyline([(50, 0), (60, 0), (60, 10)], close=True, dxfattribs={"layer": "DUE"})
    f = tmp_path / "profili.dxf"
    doc.saveas(f)
    return f


def test_extrude_from_dxf_profile_keeps_exact_round_holes(nw, tmp_path):
    nw.import_model(str(_dxf(tmp_path)))
    ob = {o["name"]: o["id"] for o in nw.find_objects()["objects"]}
    r = nw.build_from_spec({"name": "Piastra da DXF", "codice_pezzo": "DX-1", "materiale": "AH36",
                            "shape": {"shape": "extrude", "depth": 10, "outline": {"kind": "object", "object_id": ob["PIASTRA"]}}})
    assert r["profile_from"]["holes"] == 2 and r["profile_from"]["layer"] == "PIASTRA"
    assert r["volume_mm3"] == pytest.approx((200 * 100 - math.pi * 15**2 - 50 * 30) * 10, rel=1e-6)
    import json

    holes = json.loads((nw.project.root / r["spec_file"]).read_text())["shape"]["holes"]
    assert any(h["kind"] == "circle" and h["d"] == pytest.approx(30, abs=1e-3) for h in holes)    # foro tondo esatto, non poligono
    v = nw.verify_part(codice="DX-1")["parts"][0]
    assert any("1× Ø30" in c["text"] for c in v["checks"])


def test_revolve_from_dxf_profile(nw, tmp_path):
    nw.import_model(str(_dxf(tmp_path)))
    ob = {o["name"]: o["id"] for o in nw.find_objects()["objects"]}
    r = nw.build_from_spec({"name": "Flangia da DXF", "shape": {"shape": "revolve", "profile_object": ob["PROFILO"]}})
    assert r["volume_mm3"] == pytest.approx(math.pi * ((60**2 - 20**2) * 10 + (30**2 - 20**2) * 30), rel=1e-6)


def test_profile_errors_are_explicit(nw, tmp_path):
    from narwhal_mcp.services.core import NarwhalError

    nw.import_model(str(_dxf(tmp_path)))
    ob = {o["name"]: o["id"] for o in nw.find_objects()["objects"]}
    ext = lambda oid: {"name": "X", "shape": {"shape": "extrude", "depth": 5, "outline": {"kind": "object", "object_id": oid}}}   # noqa: E731
    with pytest.raises(NarwhalError, match="non ha contorni chiusi"):
        nw.build_from_spec(ext(ob["APERTO"]))
    with pytest.raises(NarwhalError, match="contorni separati"):
        nw.build_from_spec(ext(ob["DUE"]))
    with pytest.raises(NarwhalError, match="contorni interni"):
        nw.build_from_spec({"name": "Y", "shape": {"shape": "revolve", "profile_object": ob["PIASTRA"]}})
    nw.build_from_spec(PLATE)
    solid = [o["id"] for o in nw.find_objects(name="Piastra rinforzo")["objects"]][0]
    with pytest.raises(NarwhalError, match="non è un profilo 2D"):
        nw.build_from_spec(ext(solid))


def test_extrude_from_svg_profile(nw, tmp_path):
    f = tmp_path / "staffa.svg"
    f.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 100 50">'
                 '<g id="Staffa"><rect x="0" y="0" width="100" height="50"/><circle cx="25" cy="25" r="8"/></g></svg>')
    nw.import_model(str(f))
    (o,) = nw.find_objects(name="Staffa")["objects"]
    r = nw.build_from_spec({"name": "Staffa da SVG", "shape": {"shape": "extrude", "depth": 4, "outline": {"kind": "object", "object_id": o["id"]}}})
    assert r["volume_mm3"] == pytest.approx((100 * 50 - math.pi * 8**2) * 4, rel=1e-3)
    assert r["bbox_mm"] == pytest.approx([0, -50, 0, 100, 0, 4], abs=0.01)                      # SVG: Y verso l'alto, coordinate del disegno
