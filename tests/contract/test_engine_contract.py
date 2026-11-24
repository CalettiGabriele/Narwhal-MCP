"""Suite di contratto (piano §9): ogni motore (fake, native, in futuro rhino) deve superare le stesse prove."""

import pytest

from narwhal_mcp.domain.models import ModelObject


@pytest.fixture
def imported(nw, model_path):
    res = nw.import_model(str(model_path))
    objs = nw.project.get_objects([o["id"] for o in nw.find_objects()["objects"]])
    return nw, res, objs


def _bb_ok(inner, outer, tol=1e-6):
    return all(inner[i] >= outer[i] - tol for i in range(3)) and all(inner[i] <= outer[i] + tol for i in range(3, 6))


def test_status_and_readers(nw):
    st = nw.engine_status()
    assert st["engine"] == nw.engine.name and st["formats_in"]


def test_import_normalizes_objects(imported):
    nw, res, objs = imported
    assert res["objects"] >= 1 and not res["already_imported"]
    for o in objs:
        assert isinstance(o, ModelObject) and o.fidelity.value in ("exact", "mesh", "approx") and len(o.bbox) == 6
        assert o.bbox[0] <= o.bbox[3] and o.id.startswith(o.source_id)


def test_import_is_idempotent_and_sources_immutable(imported, model_path):
    nw, res, _ = imported
    again = nw.import_model(str(model_path))
    assert again["already_imported"] and again["source_id"] == res["source_id"]
    stored = nw.project.root / nw.project.manifest.sources[0].stored_as
    assert stored.read_bytes() == model_path.read_bytes() and not stored.stat().st_mode & 0o222


def test_describe_has_volume_and_centroid(imported):
    nw, _, objs = imported
    for d in nw.engine.describe(objs, nw.project.derived):
        assert d["volume_mm3"] > 0 and len(d["centroid"]) == 3 and d["is_solid"]


def test_section_regions_carry_source_and_3d_bbox(imported):
    nw, _, objs = imported
    o = objs[0]
    mid = [(o.bbox[i] + o.bbox[i + 3]) / 2 for i in range(3)]
    g = nw.engine.section([o], nw.project.derived, mid, [1, 0, 0], [-1, 0, 0], [0, 0, 1])
    assert g.kind == "section" and g.regions and g.fidelity.value in ("exact", "mesh")
    for r in g.regions:
        assert r.source_id == o.id and len(r.exterior) >= 3 and _bb_ok(r.bbox3d, o.bbox, 1e-3)
        assert abs(r.bbox3d[0] - mid[0]) < 1e-6 and abs(r.bbox3d[3] - mid[0]) < 1e-6   # sul piano di taglio


def test_section_outside_object_is_empty(imported):
    nw, _, objs = imported
    o = objs[0]
    g = nw.engine.section([o], nw.project.derived, [o.bbox[3] + 1000, 0, 0], [1, 0, 0], [-1, 0, 0], [0, 0, 1])
    assert g.regions == []


def test_views_have_visible_lines_in_object_extent(imported):
    nw, _, objs = imported
    o = objs[0]
    for look, up, w, h in (([0, 0, -1], [0, 1, 0], o.bbox[3] - o.bbox[0], o.bbox[4] - o.bbox[1]),
                           ([0, 1, 0], [0, 0, 1], o.bbox[3] - o.bbox[0], o.bbox[5] - o.bbox[2])):
        g = nw.engine.view([o], nw.project.derived, look, up, True)
        bb = g.bbox()
        assert g.lines["visible"] and abs((bb[2] - bb[0]) - w) < 1e-3 and abs((bb[3] - bb[1]) - h) < 1e-3
    assert nw.engine.view([o], nw.project.derived, [0, 0, -1], [0, 1, 0], False).lines.get("hidden") in (None, [])


def test_export_model_writes_file(imported, tmp_path):
    nw, _, objs = imported
    res = nw.export_model("step", object_ids=[objs[0].id]) if nw.engine.name == "native" else nw.export_model("stl", object_ids=[objs[0].id])
    assert (nw.project.root / res["files"][0]).stat().st_size > 0
