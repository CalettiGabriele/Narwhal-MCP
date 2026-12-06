"""Fase 3, parti pure: nesting (MaxRects, FFD), classificazione dei giunti, idrostatica su sezioni, proprietà di sezione, raddrizzamento."""
import math

import pytest

from narwhal_mcp.services import hydro
from narwhal_mcp.services.loads import section_properties
from narwhal_mcp.services.nesting import ffd_cut, maxrects_pack
from narwhal_mcp.services.sketch import straighten
from narwhal_mcp.services.welding import classify


# --- nesting ------------------------------------------------------------------------------------------------------------------
def _overlap(a, b):
    return a["x"] < b["x"] + b["w"] - 1e-9 and b["x"] < a["x"] + a["w"] - 1e-9 and a["y"] < b["y"] + b["h"] - 1e-9 and b["y"] < a["y"] + a["h"] - 1e-9


def test_maxrects_places_without_overlap_inside_the_sheet():
    items = [{"key": i, "w": w, "h": h} for i, (w, h) in enumerate([(500, 300)] * 6 + [(200, 200)] * 10 + [(900, 100)] * 3)]
    sheets, rejected = maxrects_pack(items, 2000, 1000)
    assert not rejected and sum(len(s) for s in sheets) == len(items)
    for placed in sheets:
        for p in placed:
            assert p["x"] >= 0 and p["y"] >= 0 and p["x"] + p["w"] <= 2000 + 1e-9 and p["y"] + p["h"] <= 1000 + 1e-9
        assert not any(_overlap(a, b) for i, a in enumerate(placed) for b in placed[i + 1:])
    assert len(sheets) == 1                         # 1,4 m² di pezzi su un foglio da 2 m²


def test_maxrects_respects_no_rotation_and_rejects_oversize():
    sheets, rejected = maxrects_pack([{"key": "a", "w": 800, "h": 1500, "rotate": False}, {"key": "b", "w": 800, "h": 1500}], 2000, 1000)
    assert [r["key"] for r in rejected] == ["a"] and sheets[0][0]["rotated"]       # solo «b» si può ruotare
    sheets, rejected = maxrects_pack([{"key": "c", "w": 2500, "h": 100}], 2000, 1000)
    assert sheets == [] and rejected[0]["key"] == "c"


def test_ffd_cut_with_kerf():
    pieces = [{"key": i, "length": 1000} for i in range(7)]
    bars, rejected = ffd_cut(pieces, 6000, 3)
    assert [len(b["pieces"]) for b in bars] == [5, 2]            # 6 pezzi = 6000 + 5 tagli > 6000: ne stanno 5
    assert bars[0]["waste"] == pytest.approx(6000 - 5000 - 4 * 3)
    assert ffd_cut([{"key": "x", "length": 7000}], 6000, 3)[1][0]["key"] == "x"


# --- saldatura ----------------------------------------------------------------------------------------------------------------------
def test_joint_classification():
    assert classify(8, 8, 8, 8) == ("testa a testa", 1)          # bordo contro bordo
    assert classify(300, 8, 8, 8) == ("a T (angolo)", 2)         # faccia larga della piastra, bordo del rinforzo
    assert classify(300, 100, 8, 6) == ("a sovrapposizione", 2)
    assert classify(300, 100, None, None) == ("da definire", 0)


# --- idrostatica: chiatta a sezione rettangolare (formule chiuse) ----------------------------------------------------------------
def _box_shapes(L=10000, B=3000, D=2000, n=21):
    from shapely.geometry import box

    dx = L / n
    return [(dx * (i + 0.5), box(-B / 2, 0, B / 2, D)) for i in range(n)], dx


def test_box_barge_upright_hydrostatics():
    shapes, dx = _box_shapes()
    up = hydro.immersed(shapes, dx, 0.0, 1000.0)
    assert up["V"] == pytest.approx(10000 * 3000 * 1000)
    assert up["VCB"] == pytest.approx(500) and up["TCB"] == pytest.approx(0, abs=1e-6)
    assert up["IT"] / up["V"] == pytest.approx(3000 ** 2 / 12 / 1000)        # BM = B²/12T
    assert up["Awp"] == pytest.approx(10000 * 3000)


def test_box_barge_gz_matches_wall_sided_formula():
    shapes, dx = _box_shapes()
    V = 10000 * 3000 * 1000
    rows = hydro.gz_curve(shapes, dx, V, 0.0, 1000.0, [0, 10, 20, 30])        # KG = 1000 -> GM = 500 + 750 - 1000 = 250
    for r in rows:
        p = math.radians(r["heel_deg"])
        assert r["gz_mm"] == pytest.approx(math.sin(p) * (250 + 750 / 2 * math.tan(p) ** 2), abs=0.5)
    s = hydro.curve_summary(rows)
    assert s["gz_max_heel_deg"] == 30 and s["area_0_30_m_rad"] > 0


def test_open_skin_sections_use_the_convex_hull_but_solids_do_not():
    from shapely.geometry import LineString

    skin = LineString([(-1500, 2000), (-1500, 0), (1500, 0), (1500, 2000)]).buffer(5)        # fasciame a U, aperto in alto
    sh, hulls = hydro.station_shapes([{"position": 0, "regions": [{"exterior": list(skin.exterior.coords), "holes": []}]}])
    assert hulls == 1 and sh[0][1].area == pytest.approx(3010 * 2005, rel=0.01)
    solid = [{"position": 0, "regions": [{"exterior": [(0, 0), (100, 0), (100, 50), (0, 50)], "holes": []}]}]
    assert hydro.station_shapes(solid)[1] == 0


def test_capsize_is_reported():
    shapes, dx = _box_shapes()
    rows = hydro.gz_curve(shapes, dx, 10000 * 3000 * 1000, 0.0, 2500.0, [0, 5, 10])      # G alto: GM negativo
    assert rows[1]["gz_mm"] < 0


# --- carichi: proprietà di sezione -----------------------------------------------------------------------------------------------
def test_section_properties_rectangle_and_hollow():
    rect = section_properties([{"exterior": [(0, 0), (40, 0), (40, 20), (0, 20)], "holes": []}])
    assert rect["area_mm2"] == pytest.approx(800) and rect["I_h_mm4"] == pytest.approx(40 * 20 ** 3 / 12) and rect["I_v_mm4"] == pytest.approx(20 * 40 ** 3 / 12)
    box = section_properties([{"exterior": [(0, 0), (100, 0), (100, 100), (0, 100)], "holes": [[(10, 10), (90, 10), (90, 90), (10, 90)]]}])
    assert box["I_h_mm4"] == pytest.approx((100 ** 4 - 80 ** 4) / 12) and box["c_v_mm"] == pytest.approx(50)


# --- schizzi --------------------------------------------------------------------------------------------------------------------
def test_straighten_snaps_nearly_square_shapes():
    pts = straighten([[0, 0], [1000, 6], [1003, 600], [2, 597]])
    xs, ys = sorted({round(p[0], 3) for p in pts}), sorted({round(p[1], 3) for p in pts})
    assert len(xs) == 2 and len(ys) == 2                         # rettangolo esatto
    tilted = straighten([[0, 0], [1000, 200], [800, 1200]])     # lati lontani dagli assi: invariato
    assert tilted == [[0, 0], [1000, 200], [800, 1200]]


# --- correzioni dopo la revisione indipendente --------------------------------------------------------------------------------
def test_gz_summary_is_order_independent_and_honest_about_coverage():
    rows = [{"heel_deg": 40, "gz_mm": 400}, {"heel_deg": 0, "gz_mm": 0}, {"heel_deg": 20, "gz_mm": 300}, {"heel_deg": 30, "gz_mm": 380}]
    a = hydro.curve_summary(rows)
    b = hydro.curve_summary(sorted(rows, key=lambda r: r["heel_deg"]))
    assert a == b and a["area_0_40_m_rad"] > 0
    short = hydro.curve_summary([{"heel_deg": 0, "gz_mm": 0}, {"heel_deg": 20, "gz_mm": 200}])
    assert short["area_0_30_m_rad"] is None and short["area_0_40_m_rad"] is None      # non coperto: non calcolabile, non 0
    assert hydro.normalize_angles([30, 10, 10]) == [0.0, 10.0, 30.0]
    with pytest.raises(Exception):
        hydro.normalize_angles([-5, 10])


def test_unsymmetric_section_uses_the_product_of_inertia():
    from shapely import affinity
    from shapely.geometry import box

    from narwhal_mcp.services.loads import bending

    angle = section_properties([{"exterior": [(0, 0), (10, 0), (10, 2), (2, 2), (2, 10), (0, 10)], "holes": []}])
    assert angle["I_hv_mm4"] == pytest.approx(-177.778, abs=1e-3)
    b = bending(angle, True, 1000.0)
    assert b["unsymmetric"] and angle["I_h_mm4"] / b["I_eff"] == pytest.approx(1.471, abs=1e-3)   # freccia 1,47 volte la formula semplice
    rot = affinity.rotate(box(-20, -5, 20, 5), 30, origin=(0, 0))
    s = section_properties([{"exterior": list(rot.exterior.coords), "holes": []}])
    I1, I2 = 40 * 10 ** 3 / 12, 10 * 40 ** 3 / 12
    assert bending(s, True, 1.0)["I_eff"] == pytest.approx(I1 * I2 / s["I_v_mm4"], rel=1e-9)           # invariante I1·I2
    sym = section_properties([{"exterior": [(0, 0), (40, 0), (40, 20), (0, 20)], "holes": []}])
    sb = bending(sym, True, 1000.0)
    assert not sb["unsymmetric"] and sb["I_eff"] == pytest.approx(40 * 20 ** 3 / 12) and sb["sigma"] == pytest.approx(1000 * 10 / (40 * 20 ** 3 / 12))
