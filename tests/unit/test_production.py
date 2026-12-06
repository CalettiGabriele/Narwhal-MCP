"""Fase 2: massa e baricentro, controlli di producibilità con soglie dal profilo d'officina (motore fake)."""
from pathlib import Path

import pytest
import yaml

from narwhal_mcp.services.core import NarwhalError


@pytest.fixture
def nw(fake_service, fake_file):
    fake_service.import_model(str(fake_file))
    return fake_service


def _profile(nw, name: str, **values) -> None:
    d = nw.project.root / "config" / "shop_profiles"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.yaml").write_text(yaml.safe_dump({"name": name, **values}), encoding="utf-8")


def _checks(res: dict, code: str) -> list[dict]:
    return next(p for p in res["parts"] if p["codice"] == code)["checks"]


# --- massa ---------------------------------------------------------------------------------------------------------------
def test_mass_includes_only_parts_with_material_and_reports_the_rest(nw):
    r = nw.analyze_mass_properties()
    assert r["count"] == 2 and r["included"] == 1 and not r["complete"]
    # 200 x 100 x 10 mm in AH36 (7850 kg/m3)
    assert r["total_mass_kg"] == pytest.approx(200 * 100 * 10 * 7850e-9, rel=1e-6)
    assert r["centroid_mm"] == [100.0, 50.0, 5.0]       # il pezzo escluso non sposta il baricentro
    assert [e["name"] for e in r["excluded"]] == ["Rinforzo"] and "materiale" in r["excluded"][0]["reason"]
    assert any("parziali" in w for w in r["warnings"])


def test_mass_by_code_and_unknown_density(nw):
    r = nw.analyze_mass_properties(codice="P12-045")
    assert r["complete"] and r["parts"][0]["mass_kg"] == pytest.approx(1.57, rel=1e-3)
    nw.set_part_properties(properties={"materiale": "Unobtainium"}, object_ids=[r["parts"][0]["id"]], author="t")
    r = nw.analyze_mass_properties(codice="P12-045")
    assert r["total_mass_kg"] == 0 and r["centroid_mm"] is None and "senza densità" in r["excluded"][0]["reason"]


def test_mass_unknown_code_is_a_clean_error(nw):
    with pytest.raises(NarwhalError, match="Nessun pezzo con codice"):
        nw.analyze_mass_properties(codice="NOPE")


# --- producibilità -----------------------------------------------------------------------------------------------------------
def test_default_profile_has_no_thresholds_so_nothing_is_claimed(nw):
    r = nw.check_manufacturability(codice="P12-045")
    assert r["ready"] is None and r["parts"][0]["ready"] is None and r["status"] == "BOZZA"
    assert r["rules_evaluated"] == []
    assert {x["rule"] for x in r["rules_not_evaluated"]} == {"thickness_range", "sheet_size", "hole_diameter", "edge_distance", "ligament"}


def test_thickness_rule_uses_the_profile(nw):
    _profile(nw, "ok", min_thickness_mm=5, max_thickness_mm=20)
    ok = nw.check_manufacturability(codice="P12-045", profilo="ok")
    assert ok["ready"] is True and [x["rule"] for x in ok["rules_evaluated"]] == ["thickness_range"]
    _profile(nw, "stretto", min_thickness_mm=12)         # lamiera da 10 mm
    bad = nw.check_manufacturability(codice="P12-045", profilo="stretto")
    assert bad["ready"] is False and any(c["rule"] == "thickness_range" and c["level"] == "error" for c in _checks(bad, "P12-045"))
    _profile(nw, "sottile", max_thickness_mm=8)
    assert nw.check_manufacturability(codice="P12-045", profilo="sottile")["ready"] is False


def test_sheet_rule_uses_the_cut_contour(nw):
    # il contorno di taglio viene dalle sezioni della lamiera (anche nel motore fake): 200x100 non entra in un foglio 150x100
    _profile(nw, "foglio", max_sheet_mm=[150, 100])
    r = nw.check_manufacturability(codice="P12-045", profilo="foglio")
    assert any(c["rule"] == "sheet_size" and c["level"] == "error" and "200×100" in c["text"] for c in _checks(r, "P12-045"))
    assert r["parts"][0]["ready"] is False
    _profile(nw, "grande", max_sheet_mm=[3000, 1500])
    assert nw.check_manufacturability(codice="P12-045", profilo="grande")["parts"][0]["ready"] is True


def test_non_plate_gets_no_sheet_rules(nw):
    _profile(nw, "ok", min_thickness_mm=5)
    r = nw.check_manufacturability(codice="R12-001", profilo="ok")
    assert any(c["rule"] == "plate" and "non è una lamiera piana" in c["text"] for c in _checks(r, "R12-001"))
    assert r["ready"] is None            # nessuna regola applicabile al pezzo: non si dichiara niente


def test_profile_name_is_validated_and_must_exist(nw):
    with pytest.raises(NarwhalError, match="non valido"):
        nw.check_manufacturability(codice="P12-045", profilo="../materials")
    with pytest.raises(NarwhalError, match="non trovato"):
        nw.check_manufacturability(codice="P12-045", profilo="inesistente")


def test_checks_are_capped(nw):
    r = nw.check_manufacturability(ids=None)
    assert len(r["parts"]) == 2 and r["truncated"] is False


# --- sviluppo lamiere: casi che non servono la geometria nativa ---------------------------------------------------------------
def test_flat_pattern_refuses_non_plates_and_says_why(nw):
    with pytest.raises(NarwhalError, match="non è una lamiera piana"):
        nw.develop_flat_pattern(codice="R12-001")
    with pytest.raises(NarwhalError, match="non è una lamiera piana"):
        nw.export_cut_file(codice="R12-001")


def test_flat_pattern_profile_name_is_validated(nw):
    with pytest.raises(NarwhalError, match="non valido"):
        nw.develop_flat_pattern(codice="P12-045", profilo="../x")


def test_cut_dxf_writer_layers_and_closed_loops(tmp_path):
    import ezdxf

    from narwhal_mcp.io.writers.dxf import write_cut_dxf

    out = tmp_path / "t.dxf"
    layers = write_cut_dxf(out, [(0, 0), (100, 0), (100, 50), (0, 50)], [[(10, 10), (20, 10), (20, 20), (10, 20)]],
                           {"taglio": "TAGLIO"}, "P1 - BOZZA")
    assert layers == {"taglio": "TAGLIO", "incisione": "ENGRAVE", "piega": "BEND"}
    doc = ezdxf.readfile(out)
    assert doc.units == 4          # mm
    polys = [e for e in doc.modelspace() if e.dxftype() == "LWPOLYLINE"]
    assert len(polys) == 2 and all(e.closed and e.dxf.layer == "TAGLIO" for e in polys)
    assert [e.dxf.layer for e in doc.modelspace() if e.dxftype() == "TEXT"] == ["NOTE"]
    with pytest.raises(ValueError, match="layer DXF non valido"):
        write_cut_dxf(out, [(0, 0), (1, 0), (1, 1)], [], {"taglio": "A<B"})
