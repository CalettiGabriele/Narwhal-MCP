import pytest

from narwhal_mcp.config import find_config, home, load_yaml
from narwhal_mcp.config import sheets as sc


def test_safe_filename_and_format_fields():
    assert sc.format_fields("{a}_rev{b}", {"a": "T1", "b": ""}) == "T1_rev—"
    assert sc.format_fields("{zz}", {}) == "—"
    assert sc.safe_filename("TAV 001/ä") == "TAV-001" and sc.safe_filename("///") == "tavola"


def test_resolve_layout_and_scales():
    name, spec, _tpl = sc.resolve_layout(None, "A1")
    assert name == "aziendale" and spec["width"] == 841 and sc.allowed_scales() == [1, 2, 5, 10, 20, 25, 50, 100]
    with pytest.raises(sc.SheetConfigError):
        sc.resolve_layout("nope", "A3")
    with pytest.raises(sc.SheetConfigError, match="A9"):
        sc.resolve_layout(None, "A9")


def test_config_search_order(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "materials.yaml").write_text("materials: {X: {density_kg_m3: 1}}", encoding="utf-8")
    assert load_yaml("materials.yaml", tmp_path)["materials"] == {"X": {"density_kg_m3": 1}}   # cartella progetto
    assert "AH36" in load_yaml("materials.yaml")["materials"]                                   # valori predefiniti
    env = tmp_path / "env"
    env.mkdir()
    (env / "materials.yaml").write_text("materials: {Y: {density_kg_m3: 2}}", encoding="utf-8")
    monkeypatch.setenv("NARWHAL_CONFIG", str(env))
    assert "Y" in load_yaml("materials.yaml")["materials"]
    assert find_config("inesistente.yaml") is None


def test_home_env(monkeypatch, tmp_path):
    monkeypatch.setenv("NARWHAL_HOME", str(tmp_path))
    assert home() == tmp_path
