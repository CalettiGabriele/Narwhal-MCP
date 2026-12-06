"""compare_revisions: stato ricostruito dal registro, abbinamento degli oggetti, differenze di dati e geometria (motore fake)."""
import json

import pytest

from narwhal_mcp.services.core import NarwhalError

V1 = {"objects": [
    {"name": "Piastra", "layer": "Struttura::Paratie", "attributes": {"codice_pezzo": "P1", "materiale": "AH36", "spessore_mm": "10"}, "bbox": [0, 0, 0, 200, 100, 10]},
    {"name": "Rinforzo", "layer": "Struttura::Rinforzi", "attributes": {"codice_pezzo": "R1", "materiale": "AH36"}, "bbox": [300, 0, 0, 320, 100, 40]},
    {"name": "Staffa", "layer": "Struttura::Staffe", "attributes": {"codice_pezzo": "S1", "materiale": "AH36"}, "bbox": [0, 200, 0, 50, 250, 5]},
]}


def _write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


@pytest.fixture
def nw(fake_service, tmp_path):
    f = tmp_path / "modello.fake.json"
    fake_service.import_model(_write(f, V1))          # revisione 1
    fake_service._file = f
    return fake_service


def _v2(nw):
    """Seconda versione dello stesso file: piastra più spessa, rinforzo spostato, staffa tolta, nuova squadretta."""
    d = json.loads(json.dumps(V1))
    d["objects"][0]["bbox"] = [0, 0, 0, 200, 100, 12]
    d["objects"][1]["bbox"] = [310, 0, 0, 330, 100, 40]
    d["objects"].pop(2)
    d["objects"].append({"name": "Squadretta", "layer": "Struttura::Staffe", "attributes": {"codice_pezzo": "Q1", "materiale": "AH36"}, "bbox": [0, 300, 0, 40, 340, 6]})
    return nw.import_model(_write(nw._file, d))


def test_new_version_of_the_same_file_is_diffed_by_code(nw):
    r2 = _v2(nw)
    assert r2["replaced"]
    res = nw.compare_revisions(da=1, a=nw.project.manifest.current_revision)
    s = res["summary"]
    assert (s["unchanged"], s["changed"], s["added"], s["removed"]) == (0, 2, 1, 1)
    by = {c["codice"]: c for c in res["changed"]}
    p1 = by["P1"]
    assert p1["matched_by"] == "codice" and p1["geometry"]["volume_mm3"]["delta"] == pytest.approx(200 * 100 * 2)
    assert p1["geometry"]["bbox_size_mm"]["a"] == pytest.approx([200, 100, 12])
    assert p1["mass_kg"]["delta"] == pytest.approx(200 * 100 * 2 * 7850e-9, abs=1e-4)
    assert by["R1"]["geometry"]["shift_mm"] == pytest.approx(10.0) and "volume_mm3" not in by["R1"]["geometry"]
    assert [r["codice"] for r in res["added"]] == ["Q1"] and [r["codice"] for r in res["removed"]] == ["S1"]
    expected = 200 * 100 * 2 * 7850e-9 + 40 * 40 * 6 * 7850e-9 - 50 * 50 * 5 * 7850e-9
    assert s["mass_delta_kg"] == pytest.approx(expected, abs=1e-3) and s["mass_delta_complete"]


def test_comparing_a_revision_with_itself_or_out_of_range_is_an_error(nw):
    with pytest.raises(NarwhalError, match="due revisioni diverse"):
        nw.compare_revisions(da=1, a=1)
    with pytest.raises(NarwhalError, match="inesistente"):
        nw.compare_revisions(da=0, a=99)


def test_data_changes_are_reconstructed_from_the_log(nw):
    (o,) = [x for x in nw.find_objects(name="Piastra")["objects"]]
    nw.set_part_properties(properties={"materiale": "S235", "finitura": "zincato"}, object_ids=[o["id"]], author="t")      # rev 2
    nw.set_part_properties(properties={"finitura": "verniciato"}, status="verificato", object_ids=[o["id"]], author="t")   # rev 3
    res = nw.compare_revisions(da=1, a=3)
    (row,) = res["changed"]
    assert row["codice"] == "P1" and row["attributes"] == {"finitura": {"da": None, "a": "verniciato"}, "materiale": {"da": "AH36", "a": "S235"}}
    assert row["status"] == {"da": "bozza", "a": "verificato"} and "geometry" not in row
    assert [r["revision"] for r in res["revisions"]] == [2, 3]
    # un passo alla volta: il materiale cambia alla 2, lo stato alla 3
    step = nw.compare_revisions(da=2, a=3)["changed"][0]
    assert step["attributes"] == {"finitura": {"da": "zincato", "a": "verniciato"}} and step["status"]["a"] == "verificato"
    assert nw.compare_revisions(da=1, a=2)["changed"][0]["mass_kg"]["delta"] == pytest.approx(0.0, abs=1e-9)   # AH36 e S235: stessa densità


def test_reverse_direction_and_no_difference(nw):
    _v2(nw)
    cur = nw.project.manifest.current_revision
    back = nw.compare_revisions(da=cur, a=1)
    assert {r["codice"] for r in back["added"]} == {"S1"} and {r["codice"] for r in back["removed"]} == {"Q1"}
    nw.set_part_properties(properties={"note_lavorazione": "x"}, object_ids=[nw.find_objects(name="Piastra")["objects"][0]["id"]], author="t")
    res = nw.compare_revisions(da=cur, a=cur + 1)
    assert res["summary"]["changed"] == 1 and res["summary"]["added"] == 0 and res["summary"]["unchanged"] >= 1


def test_filters_limit_the_scope(nw):
    _v2(nw)
    cur = nw.project.manifest.current_revision
    only = nw.compare_revisions(da=1, a=cur, layer="Paratie")
    assert [c["codice"] for c in only["changed"]] == ["P1"] and only["summary"]["added"] == 0 and only["summary"]["removed"] == 0


def test_exported_sheets_of_changed_parts_are_flagged(nw):
    ids = [o["id"] for o in nw.find_objects(name="Piastra")["objects"]]
    res = nw.quick_sheet(ids=ids, titolo="Paratia")
    nw.export_sheet(res["sheet_id"], ["pdf"], None, False)
    base = nw.project.manifest.current_revision
    _v2(nw)
    out = nw.compare_revisions(da=base, a=nw.project.manifest.current_revision)
    assert [s["sheet_id"] for s in out["affected_sheets"]] == [res["sheet_id"]] and out["affected_sheets"][0]["exported"]
    assert any("tavole già esportate" in w for w in out["warnings"])


def test_project_is_not_modified_by_a_comparison(nw):
    _v2(nw)
    before = (nw.project.manifest.current_revision, sorted(p.name for p in (nw.project.root / "derived").rglob("*")))
    nw.compare_revisions(da=1, a=before[0])
    after = (nw.project.manifest.current_revision, sorted(p.name for p in (nw.project.root / "derived").rglob("*")))
    assert before == after
