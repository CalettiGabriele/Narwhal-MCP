from narwhal_mcp.drawing import dimplan

REFS = {"axis": "x", "ordinate": {"origin": 0, "number_at_origin": 0, "spacing_mm": 800}, "centerline": 0.0,
        "ponti": [[1, 0], [2, 3000], [3, 6000]]}
LOOK, UP = [-1, 0, 0], [0, 0, 1]


def kinds(dims):
    return [(d["kind"], d["side"], d["stack"], d["ref_label"]) for d in dims]


def test_section_dims_ingombro_and_position():
    dims, notes = dimplan.plan(LOOK, UP, [89600, 1000, 3500], [89620, 2000, 4500], REFS)
    k = kinds(dims)
    assert notes == [] and ("ingombro", "bottom", 1, None) in k and ("ingombro", "left", 1, None) in k
    assert ("posizione", "left", 2, "PONTE 2") in k and any(d[0] == "posizione" and d[3] == "CL" for d in k)
    ponte = next(d for d in dims if d["ref_label"] == "PONTE 2")
    assert abs(abs(ponte["p1"][1] - ponte["p2"][1]) - 500) < 1e-6


def test_unquotable_cases_go_to_notes():
    dims, notes = dimplan.plan(LOOK, UP, [0, -500, -200], [20, 500, 800], REFS, "P1")
    assert not any(d["kind"] == "posizione" for d in dims)
    assert any("diametrale" in n for n in notes) and any("sotto il ponte più basso" in n for n in notes)


def test_plan_view_uses_ordinate_and_centerline():
    dims, _ = dimplan.plan([0, 0, -1], [0, 1, 0], [89700, 500, 3000], [90300, 900, 3020], REFS)
    assert {"ORD 112", "CL"} <= {d["ref_label"] for d in dims if d["kind"] == "posizione"}


def test_on_ordinata_not_dimensioned_and_missing_grid_noted():
    dims, _ = dimplan.plan([0, 0, -1], [0, 1, 0], [89600, 500, 0], [90300, 900, 20], REFS)
    assert not any((d["ref_label"] or "").startswith("ORD") for d in dims)
    _, notes = dimplan.plan([0, 0, -1], [0, 1, 0], [89700, 500, 0], [90300, 900, 20], dict(REFS, ordinate={"origin": None}))
    assert any("griglia ordinate non configurata" in n for n in notes)


def test_unaligned_view_is_noted():
    dims, notes = dimplan.plan([-1, 1, -0.8], [0, 0, 1], [0, 0, 0], [1, 1, 1], REFS)
    assert dims == [] and "non allineata" in notes[0]
