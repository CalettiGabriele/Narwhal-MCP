"""Tubo piegato (battagliola 316L Ø33,7×2, tre curve R50): estrazione dal B-rep e tabella di piega con motore native."""
import math
from pathlib import Path

import pytest
import yaml

from narwhal_mcp.services.core import NarwhalError
from narwhal_mcp.services.narwhal import Narwhal

pytestmark = pytest.mark.native
SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "battagliola_316l.step"


@pytest.fixture
def nw(tmp_path, monkeypatch):
    monkeypatch.setenv("NARWHAL_HOME", str(tmp_path / "home"))
    n = Narwhal()
    n.open_project(str(tmp_path / "proj"), None, None)
    n.import_model(str(SAMPLE))
    return n


def _profile(nw, name, **values):
    d = nw.project.root / "config" / "shop_profiles"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.yaml").write_text(yaml.safe_dump({"name": name, **values}), encoding="utf-8")


def test_bend_table_of_the_sample_matches_hand_calculation(nw):
    r = nw.compute_tube_bend_table(codice="NW80-TB-001")
    p = r["parts"][0]
    assert r["status"] == "BOZZA" and p["outer_diameter_mm"] == pytest.approx(33.7) and p["wall_mm"] == pytest.approx(2.0) and p["hollow"]
    assert [x["feed_mm"] for x in p["rows"][:3]] == pytest.approx([550, 300, 200], abs=0.01)
    assert [b["angle_deg"] for b in p["bends"]] == pytest.approx([90, 90, 90], abs=0.01)
    assert [b["rotation_deg"] for b in p["bends"]] == pytest.approx([0, 90, 135], abs=0.01)
    assert p["developed_length_mm"] == pytest.approx(1659.88, abs=0.05)
    assert p["points_mm"][-1] == pytest.approx([900, 700, 300], abs=0.01) and p["warnings"] == []


def test_mass_matches_the_solid(nw):
    p = nw.compute_tube_bend_table(codice="NW80-TB-001")["parts"][0]
    # sezione anulare × lunghezza sviluppata × 7980 kg/m3 (316L)
    expected = math.pi * (16.85**2 - 14.85**2) * p["developed_length_mm"] * 1e-9 * 7980
    assert p["mass_kg"] == pytest.approx(expected, rel=0.002)
    assert p["mass_kg"] == pytest.approx(nw.analyze_mass_properties(codice="NW80-TB-001")["total_mass_kg"], abs=0.001)


def test_sweep_surfaces_give_the_same_table(tmp_path, nw):
    """Estrusione e rivoluzione (sweep OCC) invece di cilindri e tori analitici: stessa tabella."""
    from samples.make_tube import tube_shape, write_step

    path = tmp_path / "sweep.step"
    write_step(tube_shape(analytic=False), path, "Tubo sweep")
    nw.import_model(str(path))
    (o,) = [o for o in nw.find_objects(name="sweep")["objects"]]
    a = nw.compute_tube_bend_table(codice="NW80-TB-001")["parts"][0]
    b = nw.compute_tube_bend_table(ids=[o["id"]])["parts"][0]
    assert b["developed_length_mm"] == pytest.approx(a["developed_length_mm"], abs=0.01)
    assert [x["rotation_deg"] for x in b["bends"]] == pytest.approx([x["rotation_deg"] for x in a["bends"]], abs=0.01)


def test_default_profile_evaluates_nothing_and_a_custom_one_does(nw):
    d = nw.compute_tube_bend_table(codice="NW80-TB-001")
    assert d["ready"] is None and d["rules_evaluated"] == [] and len(d["rules_not_evaluated"]) == 3
    _profile(nw, "tubi", min_tube_bend_radius_ratio=1.0, min_tube_straight_ratio=2.0, min_tube_end_straight_ratio=5.0)
    ok = nw.compute_tube_bend_table(codice="NW80-TB-001", profilo="tubi")
    assert ok["ready"] is True and len(ok["parts"][0]["checks"]) == 3        # R/D = 1,48; tratti >= 200 mm
    _profile(nw, "stretto", min_tube_bend_radius_ratio=2.0, min_tube_straight_ratio=8.0)    # 2 x 33,7 = 67 mm > R50; 8 x 33,7 = 270 > 200
    bad = nw.compute_tube_bend_table(codice="NW80-TB-001", profilo="stretto")["parts"][0]
    levels = {c["rule"]: c["level"] for c in bad["checks"]}
    assert levels == {"tube_bend_radius": "error", "tube_straight": "error"} and bad["ready"] is False


def test_declared_diameter_is_checked(nw):
    (o,) = nw.find_objects(name="Battagliola")["objects"]
    nw.set_part_properties(properties={"diametro_mm": "42.4", "spessore_mm": "2"}, object_ids=[o["id"]], author="t")
    w = nw.compute_tube_bend_table(codice="NW80-TB-001")["parts"][0]["warnings"]
    assert any("diametro esterno dichiarato 42.4" in x for x in w) and not any("spessore di parete dichiarato" in x for x in w)


def test_non_tubes_are_skipped_with_a_reason(nw, samples):
    nw.import_model(str(samples / "piastra_con_foro.step"))
    ids = [o["id"] for o in nw.find_objects()["objects"]]
    r = nw.compute_tube_bend_table(ids=ids)
    assert len(r["parts"]) == 1 and any("piastra" in s["name"].lower() for s in r["skipped"])
    (plate,) = [o["id"] for o in nw.find_objects(name="Piastra")["objects"]]
    with pytest.raises(NarwhalError, match="Nessuna tabella di piega possibile"):
        nw.compute_tube_bend_table(ids=[plate])
