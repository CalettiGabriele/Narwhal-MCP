"""Formati P2 con geometria reale: andata e ritorno (esporta e reimporta) per ogni formato, con ciò che si conserva e ciò che no."""
import math
from pathlib import Path

import pytest

from narwhal_mcp.services.narwhal import Narwhal

pytestmark = pytest.mark.native
VELIERO = Path(__file__).resolve().parents[2] / "samples" / "veliero_8m_nw80.3dm"
VOLUME = 200 * 100 * 10 - math.pi * 15**2 * 10


def _new(tmp_path, name, monkeypatch):
    monkeypatch.setenv("NARWHAL_HOME", str(tmp_path / f"home-{name}"))
    n = Narwhal()
    n.open_project(str(tmp_path / name), None, None)
    return n


@pytest.fixture
def nw(tmp_path, monkeypatch):
    n = _new(tmp_path, "src", monkeypatch)
    n.build_from_spec({"name": "Piastra X", "codice_pezzo": "X-1", "materiale": "5083",
                       "shape": {"shape": "plate", "length": 200, "width": 100, "thickness": 10,
                                 "holes": [{"kind": "circle", "d": 30, "center": [100, 50]}]}})
    n._oid = n.find_objects()["objects"][0]["id"]
    n._tmp, n._mp = tmp_path, monkeypatch
    return n


def _reimport(nw, fmt):
    """Esporta in `fmt`, reimporta in un progetto nuovo e ritorna (servizio, oggetto, risultato dell'import)."""
    out = nw.export_model(fmt, object_ids=[nw._oid])
    f = nw.project.root / out["files"][0]
    other = _new(nw._tmp, f"back-{fmt}", nw._mp)
    imp = other.import_model(str(f))
    (o,) = other.project.objects().values()
    return other, o, imp, out


def test_iges_roundtrip_keeps_the_exact_solid(nw):
    other, o, imp, _ = _reimport(nw, "iges")
    assert o.fidelity.value == "exact" and o.type == "Brep"
    d = other.engine.describe([o], other.project.derived)[0]
    assert d["volume_mm3"] == pytest.approx(VOLUME, rel=1e-4) and d["is_valid"] and d["is_solid"]
    assert o.bbox == pytest.approx([0, 0, 0, 200, 100, 10], abs=1e-4)


def test_3mf_roundtrip_is_a_mesh_in_mm(nw):
    other, o, imp, out = _reimport(nw, "3mf")
    assert o.fidelity.value == "mesh" and o.bbox == pytest.approx([0, 0, 0, 200, 100, 10], abs=1e-3) and o.name == "Piastra X"
    d = other.engine.describe([o], other.project.derived)[0]
    assert d["volume_mm3"] == pytest.approx(VOLUME, rel=0.01) and d["is_solid"]          # foro tassellato: poco meno di un cerchio
    assert any("tassellati" in w for w in out["warnings"])


def test_glb_roundtrip_converts_meters_back_to_mm(nw):
    other, o, imp, out = _reimport(nw, "glb")
    assert o.bbox == pytest.approx([0, 0, 0, 200, 100, 10], abs=1e-2)
    assert any("metri" in w for w in out["warnings"]) and any("Meters" in w for w in imp["warnings"])


def test_ply_roundtrip(nw):
    _, o, imp, _ = _reimport(nw, "ply")
    assert o.bbox == pytest.approx([0, 0, 0, 200, 100, 10], abs=1e-3) and any("assunti mm" in w for w in imp["warnings"])


def test_3dm_keeps_layers_names_and_user_text_but_not_the_brep(nw, tmp_path, monkeypatch):
    other, o, imp, out = _reimport(nw, "3dm")
    assert o.fidelity.value == "mesh" and o.name == "Piastra X" and o.layer == "Narwhal"          # senza layer di origine: «Narwhal»
    assert o.attributes["codice_pezzo"] == "X-1" and o.attributes["materiale"] == "5083"          # user text = scheda parte
    assert o.bbox == pytest.approx([0, 0, 0, 200, 100, 10], abs=1e-3)
    assert any("B-rep diventano mesh" in w for w in out["warnings"])


def test_3dm_roundtrip_keeps_nested_layers_on_a_real_model(tmp_path, monkeypatch):
    n = _new(tmp_path, "veliero", monkeypatch)
    n.import_model(str(VELIERO))
    rows = n.find_objects(layer="Paratie")["objects"]
    out = n.export_model("3dm", object_ids=[r["id"] for r in rows])
    other = _new(tmp_path, "veliero-back", monkeypatch)
    other.import_model(str(n.project.root / out["files"][0]))
    back = other.project.objects().values()
    assert sorted(o.layer for o in back) == sorted(r["layer"] for r in rows)                      # stesso albero di layer
    assert {o.attributes.get("codice_pezzo") for o in back} == {r["user_text"].get("codice_pezzo") for r in rows}
    assert any("::" in o.layer for o in back)


def test_exports_refuse_what_they_cannot_hold(nw):
    from narwhal_mcp.engines.native.engine import WorkerError      # il motore riporta l'errore del worker; il tool lo mostra con il messaggio

    nw.import_model(str(Path(__file__).resolve().parents[2] / "samples" / "profilo.dxf"))
    dxf_ids = [o["id"] for o in nw.find_objects(object_type="Curve")["objects"]]
    for fmt in ("iges", "3mf", "glb"):
        with pytest.raises(WorkerError, match="Nessun"):
            nw.export_model(fmt, object_ids=dxf_ids)


def test_iges_with_surfaces_only_says_no_volume(tmp_path, monkeypatch):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Pln

    from OCP.IGESControl import IGESControl_Writer
    from OCP.TopoDS import TopoDS_Shape  # noqa: F401

    w = IGESControl_Writer("MM", 0)
    w.AddShape(BRepBuilderAPI_MakeFace(gp_Pln(), -50.0, 50.0, -20.0, 20.0).Face())
    w.ComputeModel()
    f = tmp_path / "superficie.iges"
    w.Write(str(f))
    n = _new(tmp_path, "surf", monkeypatch)
    imp = n.import_model(str(f))
    (o,) = n.project.objects().values()
    assert o.type == "Surface" and any("solo superfici" in x for x in imp["warnings"])


def test_new_formats_are_listed_by_engine_status(nw):
    st = nw.engine_status()
    assert {".iges", ".igs", ".3mf", ".ply", ".gltf", ".glb", ".svg"} <= set(st["formats_in"])
    assert {"iges (export_model)", "3mf (export_model)", "glb (export_model)", "3dm (export_model)"} <= set(st["formats_out"])
