"""Specifica del pezzo (build_from_spec): validazione geometrica senza OCC e orchestrazione con il motore fake."""
import json

import pytest
from pydantic import ValidationError

from narwhal_mcp.domain.spec import PartSpec, spec_bbox, spec_problems
from narwhal_mcp.services.core import NarwhalError


def _plate(**kw):
    base = {"name": "P", "shape": {"shape": "plate", "length": 400, "width": 200, "thickness": 8, "holes": []}}
    base["shape"].update(kw)
    return base


def _problems(d):
    return spec_problems(PartSpec.model_validate(d))


# --- validazione --------------------------------------------------------------------------------------------------------------
def test_valid_specs_have_no_problems():
    assert _problems(_plate(holes=[{"kind": "circle", "d": 20, "center": [50, 50]}, {"kind": "slot", "length": 60, "width": 20, "center": [200, 100]}])) == []
    assert _problems({"name": "F", "shape": {"shape": "revolve", "profile": [[20, 0], [60, 0], [60, 10], [20, 10]]}}) == []
    assert _problems({"name": "T", "shape": {"shape": "tube", "outer_diameter": 33.7, "wall": 2, "path": [[0, 0, 0], [600, 0, 0], [600, 400, 0]], "bend_radius": 50}}) == []


def test_holes_must_be_inside_and_not_overlap():
    out = _problems(_plate(holes=[{"kind": "circle", "d": 20, "center": [5, 50]}]))
    assert any("foro 1" in p and "esce dal contorno" in p for p in out)
    out = _problems(_plate(holes=[{"kind": "circle", "d": 40, "center": [100, 100]}, {"kind": "circle", "d": 40, "center": [120, 100]}]))
    assert any("si sovrappongono" in p for p in out)


def test_corner_radius_rules():
    assert any("troppo grande" in p for p in _problems(_plate(corner_radius=150)))
    assert any("troppo vicino al bordo" in p for p in _problems(_plate(corner_radius=40, holes=[{"kind": "circle", "d": 10, "center": [8, 8]}])))


def test_polygon_must_be_simple():
    bad = {"name": "X", "shape": {"shape": "extrude", "depth": 10, "outline": {"kind": "polygon", "points": [[0, 0], [10, 10], [10, 0], [0, 10]]}}}
    assert any("poligono semplice" in p for p in _problems(bad))


def test_tube_rules():
    t = lambda **kw: {"name": "T", "shape": {"shape": "tube", "outer_diameter": 33.7, "wall": 2, "path": [[0, 0, 0], [100, 0, 0], [100, 100, 0]], **kw}}   # noqa: E731
    assert any("indica bend_radius" in p for p in _problems(t()))
    assert any("deve superare il raggio esterno" in p for p in _problems(t(bend_radius=10)))
    assert _problems(t(bend_radius=80)) == []        # una curva: tangente di 80 mm su tratti da 100
    s_bend = {"name": "T", "shape": {"shape": "tube", "outer_diameter": 33.7, "wall": 2, "bend_radius": 80,
                                     "path": [[0, 0, 0], [100, 0, 0], [100, 100, 0], [200, 100, 0]]}}
    assert any("richiedono 160.0" in p for p in _problems(s_bend))      # tratto di 100 mm tra due curve da 80 mm di tangente
    straight = {"name": "T", "shape": {"shape": "tube", "outer_diameter": 20, "wall": 2, "path": [[0, 0, 0], [300, 0, 0], [600, 0, 0]]}}
    assert _problems(straight) == []              # punti allineati: nessuna curva, nessun raggio richiesto


def test_shape_errors_come_from_the_schema():
    with pytest.raises(ValidationError):
        PartSpec.model_validate(_plate(thickness=-1))
    with pytest.raises(ValidationError):
        PartSpec.model_validate({"name": "T", "shape": {"shape": "tube", "outer_diameter": 20, "wall": 12, "path": [[0, 0, 0], [1, 0, 0]]}})
    with pytest.raises(ValidationError):
        PartSpec.model_validate({"name": "X", "shape": {"shape": "sphere", "d": 10}})
    with pytest.raises(ValidationError):
        PartSpec.model_validate(_plate(length=50000))          # oltre 20 m: quasi certamente un errore di unità


def test_bbox_matches_the_shape():
    assert spec_bbox(PartSpec.model_validate(_plate())) == [0, 0, 0, 400, 200, 8]
    moved = PartSpec.model_validate({**_plate(), "position": [10, 20, 30]})
    assert spec_bbox(moved) == [10, 20, 30, 410, 220, 38]


# --- orchestrazione (motore fake) -------------------------------------------------------------------------------------------------
def test_build_imports_the_part_and_fills_the_part_card(fake_service):
    r = fake_service.build_from_spec({**_plate(), "name": "Piastra A", "codice_pezzo": "PA-1", "materiale": "AH36", "note_lavorazione": "laser"})
    assert r["status"] == "BOZZA" and r["object"]["name"] == "Piastra A" and r["fidelity"] == "exact" and not r["replaced"]
    assert r["model_file"] == "generated/Piastra-A.fake.json" and (fake_service.project.root / r["spec_file"]).is_file()
    row = fake_service.describe_objects([r["object"]["id"]])["objects"][0]
    assert row["user_text"]["codice_pezzo"] == "PA-1" and row["user_text"]["spessore_mm"] == "8"          # spessore dedotto dalla piastra
    assert r["mass_kg"] == pytest.approx(400 * 200 * 8 * 7850e-9, abs=1e-3)
    assert json.loads((fake_service.project.root / r["spec_file"]).read_text())["shape"]["thickness"] == 8


def test_same_spec_twice_is_idempotent_and_changed_spec_replaces(fake_service):
    spec = {**_plate(), "name": "Piastra B", "codice_pezzo": "PB-1", "materiale": "AH36"}
    a = fake_service.build_from_spec(spec)
    b = fake_service.build_from_spec(spec)
    assert b["already_imported"] and b["object"]["id"] == a["object"]["id"]
    c = fake_service.build_from_spec({**spec, "shape": {**spec["shape"], "thickness": 10}})
    assert c["replaced"] and any("nuova versione" in w for w in c["warnings"]) and c["object"]["id"] != a["object"]["id"]
    assert [o["name"] for o in fake_service.find_objects(name="Piastra B")["objects"]] == ["Piastra B"]      # una sola, non due
    # compare_revisions vede la differenza di spessore tra le due versioni
    res = fake_service.compare_revisions(da=2, a=fake_service.project.manifest.current_revision)
    assert res["changed"][0]["geometry"]["bbox_size_mm"]["a"][2] == pytest.approx(10)


def test_warnings_for_missing_data(fake_service):
    r = fake_service.build_from_spec({**_plate(), "name": "Senza dati"})
    text = " ".join(r["warnings"])
    assert "materiale non indicato" in text and "dati di produzione mancanti" in text and "codice_pezzo" in text


def test_invalid_spec_is_refused_before_building(fake_service):
    with pytest.raises(NarwhalError, match="esce dal contorno"):
        fake_service.build_from_spec(_plate(holes=[{"kind": "circle", "d": 20, "center": [5, 50]}]))
    with pytest.raises(NarwhalError, match="Specifica non valida"):
        fake_service.build_from_spec({"name": "X", "shape": {"shape": "sphere"}})
    assert not (fake_service.project.root / "generated").exists() or not list((fake_service.project.root / "generated").glob("*.fake.json"))
