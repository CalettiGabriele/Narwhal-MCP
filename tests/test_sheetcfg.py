import pytest

from rhino_tavole_mcp import sheetcfg


def obj(i, layer="L", **ut):
    return {"id": f"{i:08d}-0000", "layer": layer, "name": "", "user_text": ut}


def test_bom_groups_by_code_and_counts():
    rows, warnings = sheetcfg.build_bom_rows([
        obj(1, codice_pezzo="A", spessore_mm="10", materiale="AH36", tipo_elemento="paratia"),
        obj(2, codice_pezzo="A", spessore_mm="10", materiale="AH36"),
        obj(3, codice_pezzo="B", materiale="S235"),
    ])
    assert [(r["codice"], r["qta"]) for r in rows] == [("A", 2), ("B", 1)]
    assert rows[0]["descrizione"] == "paratia"
    assert rows[1]["spessore_mm"] == ""
    assert warnings == ["B: manca spessore_mm (lasciato vuoto, non inventato)"]


def test_bom_object_without_code_is_flagged():
    rows, warnings = sheetcfg.build_bom_rows([obj(1, layer="X::Y")])
    assert rows[0]["codice"].startswith("(senza codice)") and any("senza codice_pezzo" in w for w in warnings)


def test_format_fields_marks_missing():
    assert sheetcfg.format_fields("{a}_rev{b}", {"a": "T1", "b": ""}) == "T1_rev—"
    assert sheetcfg.format_fields("{zz}", {}) == "—"
    assert sheetcfg.safe_filename("TAV 001/ä") == "TAV-001"


def test_resolve_layout_and_scales():
    name, spec, tpl = sheetcfg.resolve_layout(None, "A1")
    assert name == "aziendale" and spec["width"] == 841
    assert sheetcfg.allowed_scales() == [10, 20, 25, 50]
    with pytest.raises(sheetcfg.SheetConfigError):
        sheetcfg.resolve_layout("nope", "A3")
