from rhino_tavole_mcp import conventions as conv

CONV = {
    "layer_depth": 3,
    "user_text": {"required": ["codice_pezzo", "spessore_mm"], "position": ["ordinata_da", "ordinata_a", "ponte"], "optional": ["descrizione"]},
    "numeric_keys": ["spessore_mm", "ordinata_da", "ordinata_a"],
    "piece_types": ["Brep"],
    "reference_layers": {"ordinate": "Riferimenti::Ordinate"},
}


def o(i, layer="Blocco::Sist::Tipo", type="Brep", **ut):
    return {"id": f"id{i}", "layer": layer, "name": "", "type": type, "user_text": ut}


def codes(report):
    return {g.code: g for g in report.groups}


def test_ok_object_has_no_errors():
    r = conv.check([o(1, codice_pezzo="A", spessore_mm="10", ponte="2")], ["Riferimenti::Ordinate"], CONV)
    assert r.checked == 1 and r.non_conforming == 0 and r.groups == [] and r.reference_layers == {"ordinate": True}


def test_missing_required_numeric_typo_inverted_depth_position():
    r = conv.check([
        o(1, layer="Solo::Due", spessore_mm="diec", codice_pezzo="A", ordinata_da="5", ordinata_a="3", spesore_mm="1"),
        o(2, codice_pezzo=" ", spessore_mm="10"),
    ], [], CONV)
    c = codes(r)
    assert c["non_numerico:spessore_mm"].severity == "errore"
    assert c["ordinate_invertite"].count == 1
    assert c["chiave_simile:spesore_mm"].count == 1
    assert c["layer_profondita"].layers == {"Solo::Due": 1}
    assert c["manca:codice_pezzo"].example_ids == ["id2"]
    assert c["posizione_assente"].severity == "avviso"
    assert r.reference_layers == {"ordinate": False}
    assert r.groups[0].severity == "errore"  # errori prima degli avvisi


def test_references_and_non_pieces_are_skipped():
    r = conv.check([o(1, layer="Riferimenti::Ordinate::X"), o(2, type="Curve")], [], CONV)
    assert r.checked == 0 and r.groups == []


def test_summary_text():
    r = conv.check([o(1)], ["Riferimenti::Ordinate"], CONV)
    text = conv.summary_text(r)
    assert "Controllati 1 pezzi, 1 con problemi." in text and "[errore]" in text
