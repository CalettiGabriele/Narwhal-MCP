"""Verifiche geometriche (con tolleranza, non per hash) sul motore native e sulle tavole prodotte."""

import math

import ezdxf
import pytest

pytestmark = pytest.mark.native


def load(nw, samples, name):
    nw.import_model(str(samples / name))
    return nw.project.get_objects([o["id"] for o in nw.find_objects()["objects"]])


def region_area(r):
    def area(pts):
        return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2

    return area(r.exterior) - sum(area(h) for h in r.holes)


@pytest.fixture
def nwn(project):
    from narwhal_mcp.engines import get_engine
    from narwhal_mcp.services.narwhal import Narwhal

    return Narwhal(engine=get_engine("native"), project=project)


def test_plate_properties_exact(nwn, samples):
    (o,) = load(nwn, samples, "piastra_con_foro.step")
    d = nwn.engine.describe([o], nwn.project.derived)[0]
    assert d["volume_mm3"] == pytest.approx(200 * 100 * 10 - math.pi * 15**2 * 10, rel=1e-6)
    assert d["centroid"] == pytest.approx([100, 50, 5], abs=1e-6) and d["faces"] == 7 and d["is_valid"]


def test_section_through_hole_has_exact_area(nwn, samples):
    (o,) = load(nwn, samples, "piastra_con_foro.step")
    g = nwn.engine.section([o], nwn.project.derived, [100, 0, 0], [1, 0, 0], [-1, 0, 0], [0, 0, 1])
    assert len(g.regions) == 2 and sum(region_area(r) for r in g.regions) == pytest.approx(700.0, rel=1e-6)
    plan = nwn.engine.section([o], nwn.project.derived, [0, 0, 5], [0, 0, 1], [0, 0, -1], [0, 1, 0])
    assert len(plan.regions) == 1 and len(plan.regions[0].holes) == 1
    assert region_area(plan.regions[0]) == pytest.approx(200 * 100 - math.pi * 15**2, rel=2e-3)   # cerchio discretizzato


def test_assembly_names_layers_and_positions(nwn, samples):
    objs = load(nwn, samples, "assieme_paratia.step")
    by = {o.name: o for o in objs}
    assert set(by) == {"Paratia 112", "Rinforzo R1"} and all(o.layer == "Blocco 12" for o in objs)
    assert by["Rinforzo R1"].bbox == pytest.approx([10, 100, 0, 20, 180, 300], abs=1e-3)   # posizione del componente applicata


def test_3dm_brep_conversion_is_exact_with_metadata(nwn, samples):
    objs = load(nwn, samples, "paratia.3dm")
    by = {o.name: o for o in objs}
    assert all(o.fidelity.value == "exact" for o in objs) and by["Paratia 112"].layer == "Struttura::Paratie"
    assert by["Paratia 112"].attributes["materiale"] == "AH36"
    d = {x["id"]: x for x in nwn.engine.describe(objs, nwn.project.derived)}
    assert d[by["Paratia 112"].id]["volume_mm3"] == pytest.approx(200000, rel=1e-6)
    assert d[by["Tubo"].id]["volume_mm3"] == pytest.approx(math.pi * 20**2 * 150, rel=1e-4)   # NURBS razionale: integrazione con tolleranza


def test_mesh_is_declared_mesh_with_warning(nwn, samples):
    (o,) = load(nwn, samples, "staffa.stl")
    assert o.fidelity.value == "mesh" and o.type == "Mesh"
    g = nwn.engine.view([o], nwn.project.derived, [0, 0, -1], [0, 1, 0], True)
    assert g.fidelity.value == "mesh" and any("nascoste" in w for w in g.warnings)
    s = nwn.engine.section([o], nwn.project.derived, [0, 0, 20], [0, 0, 1], [0, 0, -1], [0, 1, 0])
    assert s.fidelity.value == "mesh" and region_area(s.regions[0]) == pytest.approx((60 * 5 + 5 * 30), rel=1e-6)
    d = nwn.engine.describe([o], nwn.project.derived)[0]
    assert d["is_solid"] and d["volume_mm3"] == pytest.approx(18000)


def test_dxf_import_curves_and_units(nwn, samples):
    (o,) = load(nwn, samples, "profilo.dxf")
    assert o.kind.value == "curve2d" and o.layer == "TAGLIO" and o.bbox == pytest.approx([0, 0, 0, 120, 60, 0], abs=1e-3)


def test_step_roundtrip_preserves_volume(nwn, samples):
    (o,) = load(nwn, samples, "piastra_con_foro.step")
    out = nwn.export_model("step", object_ids=[o.id])
    nw2 = type(nwn)(engine=nwn.engine, project=type(nwn.project).open(nwn.project.root.parent / "p2", name="p2"))
    nw2.import_model(str(nwn.project.root / out["files"][0]))
    (o2,) = nw2.project.get_objects([x["id"] for x in nw2.find_objects()["objects"]])
    v1 = nwn.engine.describe([o], nwn.project.derived)[0]["volume_mm3"]
    v2 = nw2.engine.describe([o2], nw2.project.derived)[0]["volume_mm3"]
    assert v2 == pytest.approx(v1, rel=1e-9) and o2.bbox == pytest.approx(o.bbox, abs=1e-6)


def test_exported_dxf_matches_scene_geometry(nwn, samples, project):
    (o,) = load(nwn, samples, "piastra_con_foro.step")
    sel = nwn.confirm_selection([o.id], "piastra")
    v = nwn.make_view(sel.selection_id, "top")
    sh = nwn.create_sheet(sel.selection_id, "Piastra", "G-1", "A3")
    nwn.place_view(sh.id, v["item_id"], 2 if False else 10)
    files = nwn.export_sheet(sh.id, ["dxf"])["files"]
    doc = ezdxf.readfile(project.root / files[0])
    sec_lines = [e for e in doc.modelspace() if e.dxf.layer == "VISIBLE"]
    xs = [p[0] for e in sec_lines for p in e.get_points()]
    # la vista in 1:10 occupa 200/10 = 20 mm di carta in orizzontale
    assert max(xs) - min(xs) == pytest.approx(20.0, abs=0.05)
