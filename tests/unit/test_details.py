"""Quote di dettaglio: raccordi e smussi sul contorno, aperture e catene dei rinforzi sulla tavola (funzioni pure)."""
import pytest
from shapely.geometry import Point, Polygon, box

from narwhal_mcp.drawing import holes as holelib


def _texts(poly):
    return sorted(f["text"] for f in holelib.corner_features(poly))


def test_fillets_on_all_corners():
    rounded = box(0, 0, 400, 200).buffer(-12).buffer(12, quad_segs=16)
    assert _texts(rounded) == ["R12"] * 4


def test_symmetric_and_asymmetric_chamfers():
    assert _texts(Polygon([(15, 0), (400, 0), (400, 185), (385, 200), (0, 200), (0, 15)])) == ["15×45°", "15×45°"]
    assert _texts(Polygon([(20, 0), (400, 0), (400, 200), (0, 200), (0, 10)])) in (["10×20"], ["20×10"])


def test_concave_fillet_and_plain_rectangle():
    l_shape = box(0, 0, 300, 100).union(box(0, 0, 100, 300))
    filled = l_shape.union(box(100, 100, 125, 125).difference(Point(125, 125).buffer(25, quad_segs=16)))
    assert _texts(filled) == ["R25"]
    assert holelib.corner_features(box(0, 0, 100, 50)) == []


def test_notches_are_not_reported_as_fillets():
    plate = box(0, 0, 400, 200).difference(Point(200, 0).buffer(20, quad_segs=16))     # scolo semicircolare sul bordo
    assert _texts(plate) == []


def test_fit_circle_is_exact_on_points_of_a_circle():
    pts = list(Point(10, -5).buffer(7.5, quad_segs=32).exterior.coords)[:-1]
    cx, cy, r, err = holelib.fit_circle(pts)
    assert (cx, cy, r) == pytest.approx((10, -5, 7.5), abs=1e-9) and err < 1e-9
    assert holelib.fit_circle([(0, 0), (1, 1)]) is None


def test_stiffener_chain_on_a_composed_section():
    """Sezione con quattro rinforzi sottili lungo u (passo 600) e una lamiera: catena orizzontale 600/600/600."""
    from narwhal_mcp.domain.drawing import DrawingGeometry, DrawingItem, PlacedView, Region, Sheet
    from narwhal_mcp.drawing.compose import compose_sheet

    regions = [Region(exterior=[(0, 0), (2000, 0), (2000, 10), (0, 10)], source_id="lamiera", bbox3d=[0, 0, 0, 2000, 10, 1])]
    for k, x in enumerate((100, 700, 1300, 1900)):
        regions.append(Region(exterior=[(x - 4, 10), (x + 4, 10), (x + 4, 160), (x - 4, 160)], source_id=f"r{k}", bbox3d=[x - 4, 10, 0, x + 4, 160, 1]))
    geo = DrawingGeometry(kind="section", regions=regions, look=[0, 0, -1], up=[0, 1, 0], fidelity="exact")
    item = DrawingItem(id="S1", kind="section", label="s", selection_id="x", object_ids=[], geometry=geo)
    sheet = Sheet(id="T1", template="t", format="A3", page={"width": 420, "height": 297}, margin=10, strip_width=120, title_block_height=60,
                  fields={}, selection_id="x", placed=[PlacedView(item_id="S1", scale=10, rect=[10, 60, 300, 280])], annotations=["quote"])
    rules = {"quote": {"max_pieces_per_section": 2}, "rinforzi": {"tipo_elemento": ["rinforzo"], "layer": []}}
    attrs = {f"r{k}": {"tipo_elemento": "rinforzo"} for k in range(4)}
    _sc, rep = compose_sheet(sheet, {"S1": item}, rules=rules, refs={}, attrs=attrs)
    assert rep["stiffeners"] == {"orizzontale": {"count": 4, "spacing_mm": [600.0, 600.0, 600.0]}}
    attrs["r3"] = {"tipo_elemento": "lamiera"}                                    # non più un rinforzo: catena di 3
    _sc, rep = compose_sheet(sheet, {"S1": item}, rules=rules, refs={}, attrs=attrs)
    assert rep["stiffeners"]["orizzontale"]["count"] == 3
    _sc, rep = compose_sheet(sheet, {"S1": item}, rules={"quote": {}}, refs={}, attrs=attrs)   # nessuna regola: nessuna catena
    assert "stiffeners" not in rep
