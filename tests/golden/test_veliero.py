"""Caso realistico: cabinato a vela in alluminio da 8 m (solidi a facce piane da mesh, layer per sistema, metadati di produzione)."""
from pathlib import Path

import pytest

from narwhal_mcp.services.narwhal import Narwhal

pytestmark = pytest.mark.native
VELIERO = Path(__file__).resolve().parents[2] / "samples" / "veliero_8m_nw80.3dm"


@pytest.fixture(scope="module")
def nw(tmp_path_factory):
    import os

    os.environ["NARWHAL_HOME"] = str(tmp_path_factory.mktemp("home"))
    n = Narwhal()
    n.open_project(str(tmp_path_factory.mktemp("proj")), None, None)
    n.import_model(str(VELIERO))
    return n


def test_import_is_exact_and_conforming(nw):
    assert nw.inspect_model()["object_count"] == 51
    assert all(o.fidelity.value == "exact" for o in nw.project.objects().values())
    assert nw.check_conventions()["non_conforming"] == 0


def test_find_by_name_layer_and_ordinata(nw):
    assert [o["name"] for o in nw.find_objects(name="stagna sala")["objects"]] == ["Paratia ord. 4 - stagna sala macchine"]
    assert len(nw.find_objects(layer="Paratie")["objects"]) == 4
    assert len(nw.find_objects(layer="Fasciame")["objects"]) == 22


def test_plate_geometry_and_mass(nw):
    (o,) = nw.find_objects(name="fissaggio deriva")["objects"]
    row = nw.describe_objects([o["id"]])["objects"][0]
    d, attrs = row["geometry"], row["user_text"]
    # 1400 x 400 x 12 mm meno 10 fori D18 (poligoni a 24 lati: area leggermente inferiore al cerchio)
    expected = 1400 * 400 * 12 - 10 * 3.14159 * 9**2 * 12
    assert d["volume_mm3"] == pytest.approx(expected, rel=0.01)
    assert d["mass_kg"] == pytest.approx(d["volume_mm3"] * 2.66e-6, rel=0.01)
    assert attrs["materiale"] == "5083"


def test_production_sheet_with_bom(nw, tmp_path):
    ids = [o["id"] for o in nw.find_objects(name="stagna sala")["objects"]]
    res = nw.quick_sheet(ids=ids, titolo="Paratia stagna ord. 4", format="A3")
    assert res["status"] == "BOZZA" and res["bom_warnings"] == []
    out = nw.export_sheet(res["sheet_id"], ["pdf", "dxf", "csv"], None, False)
    assert {Path(f).suffix for f in out["files"]} == {".pdf", ".dxf", ".csv"}


# --- miglioramenti dopo la prova reale (Paratia stagna sala macchine) -------------------------------------------------
def test_search_parts_ranks_and_flags_ambiguity(nw):
    r = nw.search_parts("paratia stagna della sala macchine con la porta")
    assert r["matches"][0]["codice"] == "NW80-PA-002" and r["unambiguous"] and r["matches"][0]["motivi"]
    assert nw.search_parts("paratia ordinata 6")["matches"][0]["name"].startswith("Paratia ord. 6")
    amb = nw.search_parts("paratia")
    assert not amb["unambiguous"] and "restringi" in amb["hint"]
    assert nw.search_parts("zzzzqq")["matches"] == []


def test_wrong_ids_and_ambiguous_query_are_refused(nw):
    with pytest.raises(Exception, match="Id sconosciuti"):
        nw.quick_sheet(ids=["non-esiste"])
    with pytest.raises(Exception, match="ambigua"):
        nw.quick_sheet(query="paratia")
    with pytest.raises(Exception, match="Nessun pezzo con codice"):
        nw.quick_sheet(codice="NW80-XX-999")


def test_plate_sheet_has_hole_table_notes_and_part_revision(nw):
    nw.set_sheet_defaults("Test Autore", "COM-1")
    res = nw.quick_sheet(codice="NW80-PA-002", format="A3")
    assert res["mode"].startswith("faccia principale") and res["parts"][0]["codice"] == "NW80-PA-002"
    assert "3× Ø25" in res["holes"] and "560×1100" in res["holes"]
    assert res["revisione_pezzo"] == "A" and res["warnings"] == []          # revisione del pezzo, non del progetto
    sheet = nw.project.sheet(res["sheet_id"])
    assert sheet.fields["revisione"] == "A" and sheet.fields["autore"] == "Test Autore" and sheet.fields["commessa"] == "COM-1"
    assert any("Porta passaggio" in n for n in sheet.part_notes) and len(sheet.principal) == 1
    scene, report = nw._compose(sheet)
    assert report["hole_count"] == 6                                   # 3 passacavi, porta, 2 scoli al bordo


def test_non_plate_uses_aligned_three_views(nw):
    res = nw.quick_sheet(codice="NW80-AL-010")
    assert res["mode"] == "tre viste"
    sheet = nw.project.sheet(res["sheet_id"])
    by = {nw.project.drawing(p.item_id).label: p.rect for p in sheet.placed}
    assert by["top"][0] == by["front"][0] and by["top"][1] >= by["front"][3] - 1e-6      # pianta sopra al fronte, stessa X
    assert by["right"][1] == by["front"][1] and by["right"][0] >= by["front"][2] - 1e-6  # lato a destra, stessa Z


def test_verify_part_catches_mismatches(nw):
    ok = nw.verify_part(codice="NW80-PA-002")["parts"][0]
    assert ok["ready"] and any("coerente" in c["text"] for c in ok["checks"])
    # il peso dichiarato in descrizione deve coincidere col modello: la deriva è stata corretta, quindi nessun avviso
    der = nw.verify_part(codice="NW80-AL-010")["parts"][0]
    assert not any("dichiara circa" in c["text"] for c in der["checks"])
    # spessore dichiarato errato -> errore
    (oid,) = [o["id"] for o in nw.find_objects(name="fissaggio deriva")["objects"]]
    nw.set_part_properties(properties={"spessore_mm": "20"}, object_ids=[oid], author="t")
    bad = nw.verify_part(ids=[oid])["parts"][0]
    assert not bad["ready"] and any("spessore dichiarato" in c["text"] for c in bad["checks"])
    nw.set_part_properties(properties={"spessore_mm": "12"}, object_ids=[oid], author="t")


def test_export_delivers_and_marks_sheet_exported_then_drafts_are_cleaned(nw):
    keep = nw.quick_sheet(codice="NW80-AL-011")
    nw.quick_sheet(codice="NW80-AL-003")                                 # tentativo mai esportato
    out = nw.export_sheet(keep["sheet_id"], ["pdf"], None, False)
    assert out["delivered"]["files"] and all(Path(f).is_file() for f in out["delivered"]["files"])
    rm = nw.project.cleanup("bozze")
    left = {s.id for s in nw.project.sheets()}
    assert keep["sheet_id"] in left and rm["removed_files"] > 0 and all(nw.project.sheet(i).exported for i in left)


# --- seconda prova reale: note e modello devono dire la stessa cosa --------------------------------------------------------
def test_edge_notches_are_found_and_declared_counts_checked(nw):
    res = nw.quick_sheet(codice="NW80-PA-002")
    assert "2× tacca sul bordo Ø40" in res["holes"] and res["warnings"] == [w for w in res["warnings"] if "dichiarano" not in w]
    (o,) = nw.find_objects(name="stagna sala")["objects"]
    nw.set_part_properties(properties={"note_lavorazione": "Porta; 2 scoli D40 al fondo; 5 passacavi D25."}, object_ids=[o["id"]], author="t")
    bad = nw.verify_part(codice="NW80-PA-002")["parts"][0]
    assert not bad["ready"] and any("dichiarano 5 passacavi Ø25" in c["text"] and "ne risultano 3" in c["text"] for c in bad["checks"])
    warn = nw.quick_sheet(codice="NW80-PA-002")["warnings"]
    assert any("dichiarano 5 passacavi" in w for w in warn)
    nw.set_part_properties(properties={"note_lavorazione": "Porta; 2 scoli D40 al fondo; 3 passacavi D25."}, object_ids=[o["id"]], author="t")


def test_scale_search_wastes_no_sheet_ids_and_selection_is_reused(nw):
    before = len(nw.list_selections())
    a = nw.quick_sheet(codice="NW80-PA-002")
    b = nw.quick_sheet(codice="NW80-PA-002")
    n_a, n_b = int(a["sheet_id"].split("-")[0][1:]), int(b["sheet_id"].split("-")[0][1:])
    assert n_b == n_a + 1                                              # numerazione senza buchi
    assert len(nw.list_selections()) <= before + 1                     # la stessa selezione non si moltiplica
    assert nw.project.sheet(a["sheet_id"]).fields["criterio_selezione"] == "codice NW80-PA-002"


def test_reimport_of_a_new_version_replaces_the_old_objects(tmp_path):
    import os
    import shutil

    os.environ["NARWHAL_HOME"] = str(tmp_path / "h")
    n = Narwhal()
    n.open_project(str(tmp_path / "p"), None, None)
    f = tmp_path / "barca.3dm"
    shutil.copy(VELIERO, f)
    n.import_model(str(f))
    f.write_bytes(f.read_bytes() + b"\0")
    r = n.import_model(str(f))
    assert r["replaced"]["objects_removed"] == 51 and len(n.project.objects()) == 51
    assert len(n.search_parts("paratia stagna sala macchine")["matches"]) >= 1
    assert n.search_parts("paratia stagna sala macchine")["unambiguous"]


# --- terza prova: il percorso lungo (selezione, vista, tavola, place_view, annotazioni) deve valere quanto quick_sheet ---------
def _manual(nw, code="NW80-PA-002", scale=10):
    (oid,) = [o["id"] for o in nw.find_objects(name="stagna sala")["objects"]] if code == "NW80-PA-002" else [None]
    sel = nw.confirm_selection([oid], label="", criteria="")
    view = nw.make_view(sel.selection_id, "right", False)
    sheet = nw.create_sheet(sel.selection_id, "Paratia ord. 4", "NW80-PA-002-T9")
    placed = nw.place_view(sheet.id, view["item_id"], scale)
    nw.annotate_sheet(sheet.id, ["retini", "etichette", "quote"])
    nw.build_bom(sel.selection_id, sheet.id)
    return sheet.id, placed


def test_manual_flow_auto_fits_scale_and_gets_hole_table_and_notes(nw):
    sid, placed = _manual(nw, scale=10)                      # 1:10 non entra: prima dava un errore
    assert placed["scale_used"] == "1:20" and "non entrava" in placed["note"]
    sheet = nw.project.sheet(sid)
    assert len(sheet.principal) == 1 and any("passacavi" in n for n in sheet.part_notes)
    _scene, rep = nw._compose(sheet)
    assert "560×1100" in rep["holes"] and "tacca" in rep["holes"] and rep["hole_count"] == 6
    assert sheet.fields["criterio_selezione"] and sheet.fields["titolo"] == "Paratia ord. 4"


def test_place_view_without_scale_and_actionable_errors(nw):
    (oid,) = [o["id"] for o in nw.find_objects(name="stagna sala")["objects"]]
    sel = nw.confirm_selection([oid], label="x")
    v = nw.make_view(sel.selection_id, "right", False)
    sheet = nw.create_sheet(sel.selection_id, "t", "c")
    assert nw.place_view(sheet.id, v["item_id"])["scale_used"] == "1:20"          # scala omessa = la più grande che entra
    s2 = nw.create_sheet(sel.selection_id, "t", "c2")
    with pytest.raises(Exception, match="Scala 1:3 non ammessa"):
        nw.place_view(s2.id, v["item_id"], 3)
    big = nw.find_objects(name="Lamiera di coperta")["objects"][0]["id"]
    sel2 = nw.confirm_selection([big], label="coperta")
    vb = nw.make_view(sel2.selection_id, "top", False)
    s3 = nw.create_sheet(sel2.selection_id, "coperta", "c3")
    placed = nw.place_view(s3.id, vb["item_id"], 20)
    assert placed["scale_used"] in ("1:50", "1:100") and "non entrava" in placed["note"]


def test_sheet_warnings_ask_for_author_and_commessa_and_flag_note_mismatch(nw):
    sid, _ = _manual(nw)
    nw.project.manifest.defaults.clear()
    sh = nw.project.sheet(sid)
    sh.fields["autore"] = sh.fields["commessa"] = ""
    w = nw.sheet_warnings(sh)
    assert any("Autore mancante" in x for x in w) and any("Commessa mancante" in x for x in w)
    (o,) = nw.find_objects(name="stagna sala")["objects"]
    nw.set_part_properties(properties={"note_lavorazione": "7 passacavi D25."}, object_ids=[o["id"]], author="t")
    assert any("dichiarano 7 passacavi" in x for x in nw.sheet_warnings(sh))
    nw.set_part_properties(properties={"note_lavorazione": "Porta; 2 scoli D40 al fondo; 3 passacavi D25."}, object_ids=[o["id"]], author="t")
