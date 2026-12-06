"""Dati di parte, metadati recuperabili, revisioni, limiti di sicurezza."""

import json

import pytest

from .helpers import call


@pytest.fixture
def loaded(fake_service, fake_file):
    call("import_model", {"path": str(fake_file)})
    return {o["name"]: o["id"] for o in call("find_objects")["objects"]}


def test_set_part_properties_creates_revision_and_overrides(loaded, project):
    before = project.manifest.current_revision
    res = call("set_part_properties", {"object_ids": [loaded["Rinforzo"]], "properties": {"spessore_mm": "8", "materiale": "316L"},
                                       "status": "verificato", "author": "GC", "note": "dati officina"})
    assert res["changed"] == 1 and res["revision"] == before + 1
    d = call("describe_objects", {"ids": [loaded["Rinforzo"]]})["objects"][0]
    assert d["user_text"]["materiale"] == "316L" and d["part"]["status"] == "verificato" and d["geometry"]["mass_kg"] > 0
    assert json.loads(next((project.root / "revisions").glob(f"r{res['revision']:04d}.json")).read_text(encoding="utf-8"))["author"] == "GC"
    assert call("set_part_properties", {"object_ids": [loaded["Rinforzo"]], "properties": {"spessore_mm": "8"}})["changed"] == 0   # nessun cambiamento
    with pytest.raises(Exception, match="Niente da modificare"):
        call("set_part_properties", {"object_ids": [loaded["Rinforzo"]]})
    with pytest.raises(Exception, match="object_ids oppure selection_id"):
        call("set_part_properties", {"properties": {"a": "b"}})


def test_original_attributes_never_change(loaded, project):
    call("set_part_properties", {"object_ids": [loaded["Piastra"]], "properties": {"materiale": "316L"}})
    raw_obj = project.objects()[loaded["Piastra"]]
    assert raw_obj.attributes["materiale"] == "AH36"   # il modello importato resta com'era: la scheda parte lo sovrascrive


def test_import_metadata_json_and_csv(loaded, tmp_path):
    j = tmp_path / "meta.json"
    j.write_text(json.dumps({"Rinforzo": {"materiale": "5083"}, "P12-045": {"descrizione": "Paratia"}, "inesistente": {"a": "b"}}), encoding="utf-8")
    res = call("import_metadata", {"path": str(j), "author": "GC"})
    assert res["matched_objects"] == 2 and res["unmatched_keys"] == ["inesistente"]
    c = tmp_path / "meta.csv"
    c.write_text("codice_pezzo,finitura\nR12-001,zincato\n", encoding="utf-8")
    assert call("import_metadata", {"path": str(c)})["changed"] == 1
    assert call("describe_objects", {"ids": [loaded["Rinforzo"]]})["objects"][0]["user_text"]["finitura"] == "zincato"
    bad = tmp_path / "x.csv"
    bad.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(Exception, match="colonna id"):
        call("import_metadata", {"path": str(bad)})


def test_sidecar_is_applied_on_import(fake_service, tmp_path, fake_file):
    src = tmp_path / "m.fake.json"
    src.write_text(fake_file.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "m.fake.json.narwhal.json").write_text(json.dumps({"objects": {"Rinforzo": {"materiale": "S235"}}}), encoding="utf-8")
    res = call("import_model", {"path": str(src)})
    assert res["sidecar"]["changed"] == 1
    rid = next(o["id"] for o in call("find_objects", {"name": "Rinforzo"})["objects"])
    assert call("describe_objects", {"ids": [rid]})["objects"][0]["user_text"]["materiale"] == "S235"


def test_import_rejections(fake_service, tmp_path, monkeypatch):
    with pytest.raises(Exception, match="non trovato"):
        call("import_model", {"path": str(tmp_path / "nope.step")})
    (tmp_path / "x.dwg").write_bytes(b"AC1027")
    with pytest.raises(Exception, match="DWG: convertire prima in DXF"):
        call("import_model", {"path": str(tmp_path / "x.dwg")})
    from narwhal_mcp.services import core

    monkeypatch.setattr(core, "MAX_FILE_MB", 0)
    (tmp_path / "big.fake.json").write_text("{}", encoding="utf-8")
    with pytest.raises(Exception, match="limite"):
        call("import_model", {"path": str(tmp_path / "big.fake.json")})


def test_exports_stay_inside_project(loaded, project):
    sel = call("confirm_selection", {"ids": list(loaded.values()), "label": "x"})
    sheet = call("create_sheet", {"selection_id": sel["selection_id"], "titolo": "T", "codice_tavola": "C"})
    for bad in ("../fuori", "a/b", "..", "a\\b"):
        with pytest.raises(Exception, match="nome semplice"):
            call("export_sheet", {"sheet_id": sheet["item_id"], "formats": ["pdf"], "folder": bad})
    with pytest.raises(Exception, match="build_bom"):
        call("export_sheet", {"sheet_id": sheet["item_id"], "formats": ["csv"]})
    ok = call("export_sheet", {"sheet_id": sheet["item_id"], "formats": ["pdf"], "folder": "mio"})
    again = call("export_sheet", {"sheet_id": sheet["item_id"], "formats": ["pdf"], "folder": "mio"})
    assert ok["files"] != again["files"] and again["files"][0].endswith("-2.pdf")   # non sovrascrive
    over = call("export_sheet", {"sheet_id": sheet["item_id"], "formats": ["pdf"], "folder": "mio", "overwrite": True})
    assert over["files"] == ok["files"]
    assert all(str((project.root / f).resolve()).startswith(str(project.root.resolve())) for f in ok["files"] + again["files"])


def test_place_view_scale_and_fit(loaded, tmp_path):
    big = tmp_path / "grande.fake.json"
    big.write_text(json.dumps({"objects": [{"name": "Trave", "bbox": [0, 0, 0, 5000, 200, 10]}]}), encoding="utf-8")
    call("import_model", {"path": str(big)})
    trave = next(o["id"] for o in call("find_objects", {"name": "Trave"})["objects"])
    sel = call("confirm_selection", {"ids": [trave], "label": "trave"})
    view = call("make_view", {"selection_id": sel["selection_id"], "direction": "top"})
    sheet = call("create_sheet", {"selection_id": sel["selection_id"], "titolo": "T", "codice_tavola": "C"})
    with pytest.raises(Exception, match="non ammessa"):
        call("place_view", {"sheet_id": sheet["item_id"], "item_id": view["item_id"], "scale": 30})
    # 5000 mm a 1:10 = 500 mm > area utile: non è più un errore, si usa la prima scala che entra e lo si dice
    fb = call("place_view", {"sheet_id": sheet["item_id"], "item_id": view["item_id"], "scale": 10})
    assert fb["scale"] in (25, 50) and "non entrava" in fb["note"] and fb["scale_used"] == f"1:{int(fb['scale'])}"
    sheet2 = call("create_sheet", {"selection_id": sel["selection_id"], "titolo": "T", "codice_tavola": "C2"})
    assert call("place_view", {"sheet_id": sheet2["item_id"], "item_id": view["item_id"]})["scale"] in (25, 50)   # scala omessa
    assert call("place_view", {"sheet_id": sheet2["item_id"], "item_id": view["item_id"], "scale": 100})["scale"] == 100


def test_export_model_formats(loaded):
    sel = call("confirm_selection", {"ids": list(loaded.values()), "label": "x"})
    assert call("export_model", {"format": "stl", "selection_id": sel["selection_id"]})["files"][0].endswith(".stl")
    with pytest.raises(Exception):
        call("export_model", {"format": "dwg", "selection_id": sel["selection_id"]})   # DWG: solo con convertitore esterno
