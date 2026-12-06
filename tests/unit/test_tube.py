"""Tabella di piega dei tubi: calcolo puro su primitive sintetiche (nessun OCC), con risultati verificabili a mano."""
import math
import random

import pytest

from narwhal_mcp.services import tube as tubelib
from samples.make_tube import BEND_RADIUS, OD, VERTICES, WALL, primitives_of_path


def _table(vertices=VERTICES, **kw):
    return tubelib.build_path(**primitives_of_path(vertices, **kw))


def test_known_path_straights_angles_and_rotations():
    t = _table()
    # vertici (0,0,0) (600,0,0) (600,400,0) (600,400,300) (900,700,300), R = 50
    assert t["straights_mm"][:3] == pytest.approx([550.0, 300.0, 200.0], abs=1e-3)
    assert t["straights_mm"][3] == pytest.approx(math.dist((600 + 50 / math.sqrt(2), 400 + 50 / math.sqrt(2), 300), (900, 700, 300)), abs=0.01)    # valori arrotondati a 0,01 mm
    assert [b["angle_deg"] for b in t["bends"]] == pytest.approx([90, 90, 90], abs=1e-3)
    assert [b["rotation_deg"] for b in t["bends"]] == pytest.approx([0, 90, 135], abs=1e-3)   # piano XY -> YZ (+90°) -> 135°
    assert t["developed_length_mm"] == pytest.approx(sum(t["straights_mm"]) + 3 * math.pi / 2 * 50, abs=0.05)
    flat = lambda pts: [c for p in pts for c in p]   # noqa: E731
    assert flat(t["points_mm"]) == pytest.approx(flat(VERTICES), abs=1e-2)                       # i vertici ritrovano il percorso di partenza


def test_diameter_wall_and_ratio():
    t = _table()
    assert t["outer_diameter_mm"] == pytest.approx(OD) and t["wall_mm"] == pytest.approx(WALL) and t["hollow"]
    assert t["bends"][0]["radius_ratio"] == pytest.approx(BEND_RADIUS / OD, abs=0.01)
    solid = _table(solid=True)
    assert solid["wall_mm"] is None and not solid["hollow"]


def test_primitive_order_does_not_matter():
    prim = primitives_of_path()
    base = tubelib.build_path(**prim)
    for seed in range(5):
        rnd = random.Random(seed)
        shuffled = {**prim, "cylinders": rnd.sample(prim["cylinders"], len(prim["cylinders"])), "tori": rnd.sample(prim["tori"], len(prim["tori"]))}
        t = tubelib.build_path(**shuffled)
        assert t["developed_length_mm"] == pytest.approx(base["developed_length_mm"], abs=1e-3)
        # il verso può invertirsi (parte dall'altro estremo): i tratti dritti sono gli stessi o in ordine inverso
        assert t["straights_mm"] in (pytest.approx(base["straights_mm"], abs=1e-3), pytest.approx(base["straights_mm"][::-1], abs=1e-3))


def test_adjacent_bends_have_a_zero_length_straight():
    t = _table([(0, 0, 0), (100, 0, 0), (100, 100, 0), (200, 100, 0)], radius=50.0)     # 100 - 50 - 50 = 0 tra le due curve
    assert t["straights_mm"] == pytest.approx([50.0, 0.0, 50.0], abs=1e-3)
    assert [b["angle_deg"] for b in t["bends"]] == pytest.approx([90, 90], abs=1e-3)
    assert abs(t["bends"][1]["rotation_deg"]) == pytest.approx(180.0, abs=1e-3)        # curva a S: stesso piano, verso opposto = 180°
    assert t["rows"][1]["feed_mm"] == 0.0


def test_straight_tube_has_no_bends():
    t = _table([(0, 0, 0), (500, 0, 0)])
    assert t["bends"] == [] and t["developed_length_mm"] == pytest.approx(500.0) and t["rows"] == [{"n": 1, "feed_mm": 500.0, "rotation_deg": None, "bend_deg": None}]


def test_errors_are_explicit():
    with pytest.raises(tubelib.TubeError, match="NURBS"):
        tubelib.build_path([], [])
    a, b = primitives_of_path([(0, 0, 0), (300, 0, 0)]), primitives_of_path([(0, 500, 0), (300, 500, 0)])
    two = {"cylinders": a["cylinders"] + b["cylinders"], "tori": [], "planes": 4, "unrecognized": 0}
    with pytest.raises(tubelib.TubeError, match="estremità libere"):
        tubelib.build_path(**two)
    y = primitives_of_path([(0, 0, 0), (300, 0, 0)])["cylinders"][0]
    branch = {"cylinders": [y, {"p0": [300, 0, 0], "p1": [300, 200, 0], "r": y["r"]}, {"p0": [300, 0, 0], "p1": [300, 0, 200], "r": y["r"]}],
              "tori": [], "planes": 2, "unrecognized": 0}
    with pytest.raises(tubelib.TubeError, match="ramificato"):
        tubelib.build_path(**branch)


def test_warnings_for_odd_geometry():
    prim = primitives_of_path()
    t = tubelib.build_path(**{**prim, "planes": 3, "unrecognized": 3})
    assert any("3 facce piane" in w for w in t["warnings"]) and any("3 facce non riconosciute" in w for w in t["warnings"])


def test_a_block_with_a_bore_is_not_a_tube():
    prim = primitives_of_path([(0, 0, 0), (30, 0, 0)])
    with pytest.raises(tubelib.TubeError, match="non è un tubo"):
        tubelib.build_path(prim["cylinders"][:1], [], planes=6)
