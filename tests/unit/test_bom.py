from narwhal_mcp.domain.models import Fidelity, GeometryKind, ModelObject
from narwhal_mcp.services.bom import build_bom_rows

MATS = {"AH36": {"density_kg_m3": 7850}}


def obj(i, name="", layer="L"):
    return ModelObject(id=f"o{i}", name=name, layer=layer, kind=GeometryKind.BREP, fidelity=Fidelity.EXACT, bbox=[0] * 6)


def test_groups_by_code_sums_mass_and_warns():
    objs = [obj(1, "Paratia"), obj(2), obj(3), obj(4)]
    attrs = {"o1": {"codice_pezzo": "A", "spessore_mm": "10", "materiale": "AH36", "tipo_elemento": "paratia"},
             "o2": {"codice_pezzo": "A", "spessore_mm": "10", "materiale": "AH36"},
             "o3": {"codice_pezzo": "B", "materiale": "AH36"}, "o4": {}}
    details = {"o1": {"volume_mm3": 1e6}, "o2": {"volume_mm3": 1e6}, "o3": {"volume_mm3": 2e6}, "o4": {}}
    rows, warnings, total = build_bom_rows(objs, attrs, details, MATS)
    by = {r["codice"]: r for r in rows}
    assert by["A"]["qta"] == 2 and by["A"]["massa_kg"] == round(2e6 * 1e-9 * 7850, 3) and by["A"]["descrizione"] == "paratia Paratia"
    assert by["B"]["spessore_mm"] == "" and any("B: manca spessore_mm" in w for w in warnings)
    assert any("senza codice_pezzo" in w for w in warnings)
    assert total == round(by["A"]["massa_kg"] + by["B"]["massa_kg"], 3)


def test_unknown_material_leaves_mass_empty_not_invented():
    rows, warnings, total = build_bom_rows([obj(1)], {"o1": {"codice_pezzo": "A", "spessore_mm": "5", "materiale": "XYZ"}},
                                           {"o1": {"volume_mm3": 1e6}}, MATS)
    assert rows[0]["massa_kg"] == "" and total is None and any("massa non calcolabile" in w for w in warnings)
