"""compare_revisions con geometria reale: due versioni dello stesso STEP (piastra con foro) confrontate con i volumi attesi."""
import math

import pytest

from narwhal_mcp.services.narwhal import Narwhal

pytestmark = pytest.mark.native


def _plate(thick: float, hole_d: float):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    box = BRepPrimAPI_MakeBox(200, 100, thick).Shape()
    hole = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(100, 50, -1), gp_Dir(0, 0, 1)), hole_d / 2, thick + 2).Shape()
    return BRepAlgoAPI_Cut(box, hole).Shape()


@pytest.fixture
def nw(tmp_path, monkeypatch):
    from samples.make_tube import write_step

    monkeypatch.setenv("NARWHAL_HOME", str(tmp_path / "home"))
    n = Narwhal()
    n.open_project(str(tmp_path / "proj"), None, None)
    f = tmp_path / "piastra.step"
    write_step(_plate(10, 30), f, "Piastra paratia")
    n.import_model(str(f))                              # revisione 1
    n.set_part_properties(properties={"codice_pezzo": "PA-1", "materiale": "5083"}, object_ids=[o["id"] for o in n.find_objects()["objects"]], author="t")
    n._step = f
    n._write = lambda shape: write_step(shape, f, "Piastra paratia")
    return n


def test_geometry_changes_between_two_versions_of_the_same_file(nw):
    v1 = nw.project.manifest.current_revision
    nw._write(_plate(12, 36))                           # più spessa e foro più grande, stesso nome file
    assert nw.import_model(str(nw._step))["replaced"]
    nw.set_part_properties(properties={"codice_pezzo": "PA-1", "materiale": "5083"}, object_ids=[o["id"] for o in nw.find_objects()["objects"]], author="t")
    res = nw.compare_revisions(da=v1, a=nw.project.manifest.current_revision)
    assert res["summary"]["changed"] == 1 and res["summary"]["added"] == res["summary"]["removed"] == 0
    (row,) = res["changed"]
    vol1, vol2 = 200 * 100 * 10 - math.pi * 15**2 * 10, 200 * 100 * 12 - math.pi * 18**2 * 12
    g = row["geometry"]
    assert row["matched_by"] == "codice" and g["volume_mm3"]["da"] == pytest.approx(vol1, rel=1e-4) and g["volume_mm3"]["a"] == pytest.approx(vol2, rel=1e-4)
    assert g["bbox_size_mm"]["da"][2] == pytest.approx(10) and g["bbox_size_mm"]["a"][2] == pytest.approx(12)
    assert row["mass_kg"]["delta"] == pytest.approx((vol2 - vol1) * 1e-9 * 2660, rel=1e-3)
    assert res["summary"]["mass_delta_complete"]


def test_unchanged_geometry_is_reported_as_unchanged(nw):
    v1 = nw.project.manifest.current_revision
    (o,) = nw.find_objects()["objects"]
    nw.set_part_properties(properties={"note_lavorazione": "tagliare a laser"}, object_ids=[o["id"]], author="t")
    res = nw.compare_revisions(da=v1, a=v1 + 1)
    (row,) = res["changed"]
    assert "geometry" not in row and row["attributes"] == {"note_lavorazione": {"da": None, "a": "tagliare a laser"}}
