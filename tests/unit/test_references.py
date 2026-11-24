import pytest

from narwhal_mcp.domain.references import ReferencesError, ShipReferences, merge_boxes


def refs():
    return ShipReferences(axis="x", ordinate={"origin": 0, "number_at_origin": 0, "spacing_mm": 800}, ponti={1: 0, 2: 3000, 3: 6000})


def test_ordinata_roundtrip():
    r = refs()
    assert r.ordinata_to_coord(112) == 89600 and r.coord_to_ordinata(89600) == 112


def test_box_open_sides_and_order():
    b = refs().box(ordinata_da=114, ordinata_a=110, ponte_da=2, ponte_a=1)
    assert (b[0], b[3], b[2], b[5]) == (88000, 91200, 0, 3000)
    assert b[1] < -1e8 and b[4] > 1e8


def test_axis_y():
    b = refs().model_copy(update={"axis": "y"}).box(ordinata_da=1)
    assert b[1] == b[4] == 800 and b[0] < -1e8


def test_no_constraints_and_unconfigured():
    assert refs().box() is None
    with pytest.raises(ReferencesError):
        ShipReferences().box(ordinata_da=1)
    assert ShipReferences().ordinate_range([0, 0, 0, 1, 1, 1]) is None


def test_section_planes():
    r = refs()
    assert r.section_plane("ordinata", 112) == {"origin": [89600.0, 0, 0], "normal": [1, 0, 0]}
    assert r.section_plane("ponte", 2)["origin"] == [0, 0, 3000]
    assert r.section_plane("diametrale", None)["normal"] == [0, 1, 0]
    with pytest.raises(ReferencesError, match="serve value"):
        r.section_plane("ordinata", None)
    with pytest.raises(ReferencesError, match="Ponte 99"):
        r.section_plane("ponte", 99)


def test_merge_boxes():
    assert merge_boxes([0, 0, 0, 10, 10, 10], [5, -5, 0, 20, 5, 10]) == [5, 0, 0, 10, 5, 10]
    assert merge_boxes(None, [1] * 6) == [1] * 6
