"""Formati P2 in ingresso senza OCC: 3MF (unità, componenti, trasformazioni), glTF con trasformazioni dei nodi, SVG."""
import zipfile

import pytest

from narwhal_mcp.engines.native import ops_read, threemf

pytestmark = pytest.mark.native      # servono trimesh/svgelements; il motore native li porta con sé


def _model(body: str, unit: str = "millimeter") -> str:
    return (f'<?xml version="1.0" encoding="UTF-8"?><model unit="{unit}" xmlns="{threemf.NS}"><resources>{body}</resources></model>')


CUBE = ('<object id="1" name="Cubo" type="model"><mesh><vertices>'
        + "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x in (0, 1) for y in (0, 1) for z in (0, 1))
        + '</vertices><triangles><triangle v1="0" v2="1" v3="3"/><triangle v1="0" v2="3" v3="2"/><triangle v1="4" v2="6" v3="7"/>'
          '<triangle v1="4" v2="7" v3="5"/><triangle v1="0" v2="4" v3="5"/><triangle v1="0" v2="5" v3="1"/>'
          '<triangle v1="2" v2="3" v3="7"/><triangle v1="2" v2="7" v3="6"/><triangle v1="0" v2="2" v3="6"/><triangle v1="0" v2="6" v3="4"/>'
          '<triangle v1="1" v2="5" v3="7"/><triangle v1="1" v2="7" v3="3"/></triangles></mesh></object>')


def _write(path, xml):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", xml)
    return path


def test_3mf_units_are_converted_to_mm(tmp_path):
    f = _write(tmp_path / "c.3mf", _model(CUBE + '<build><item objectid="1"/></build>', unit="inch"))
    r = ops_read.read_mesh(f, tmp_path / "d" / "src", None)
    (o,) = r["objects"]
    assert o["bbox"] == pytest.approx([0, 0, 0, 25.4, 25.4, 25.4]) and o["name"] == "Cubo"
    assert any("Inches" in w and "convertite" in w for w in r["warnings"])


def test_3mf_components_and_item_transforms(tmp_path):
    asm = '<object id="2" name="Assieme" type="model"><components><component objectid="1" transform="1 0 0 0 1 0 0 0 1 10 0 0"/></components></object>'
    f = _write(tmp_path / "a.3mf", _model(CUBE + asm + '<build><item objectid="2" transform="1 0 0 0 1 0 0 0 1 0 5 0"/></build>'))
    r = ops_read.read_mesh(f, tmp_path / "d" / "src", None)
    (o,) = r["objects"]
    assert o["bbox"] == pytest.approx([10, 5, 0, 11, 6, 1])        # traslazione del componente + quella dell'elemento di costruzione


def test_3mf_rejects_garbage_and_empty_build(tmp_path):
    bad = tmp_path / "x.3mf"
    bad.write_bytes(b"not a zip")
    with pytest.raises(Exception):
        ops_read.read_mesh(bad, tmp_path / "d" / "s", None)
    empty = _write(tmp_path / "e.3mf", _model('<build/>'))
    r = ops_read.read_mesh(empty, tmp_path / "d2" / "s", None)
    assert r["objects"] == [] and any("non contiene mesh" in w for w in r["warnings"])
    # risorse presenti ma nessun elemento di costruzione: per la specifica non si stampa nulla
    unbuilt = _write(tmp_path / "u.3mf", _model(CUBE + "<build/>"))
    r = ops_read.read_mesh(unbuilt, tmp_path / "d3" / "s", None)
    assert r["objects"] == [] and any("elementi di costruzione" in w for w in r["warnings"])


def test_3mf_decompressed_size_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(threemf, "MAX_PART_BYTES", 1000)            # modello più grande del limite (decompresso)
    big = _write(tmp_path / "b.3mf", _model(CUBE + '<build><item objectid="1"/></build>' + " " * 5000))
    with pytest.raises(ValueError, match="troppo grande"):
        threemf.load(big)


def test_3mf_component_expansion_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(threemf, "MAX_TRIANGLES", 100)
    comps = "".join(f'<component objectid="1" transform="1 0 0 0 1 0 0 0 1 {k} 0 0"/>' for k in range(20))   # 20 × 12 triangoli
    asm = f'<object id="2" type="model"><components>{comps}</components></object>'
    f = _write(tmp_path / "c.3mf", _model(CUBE + asm + '<build><item objectid="2"/></build>'))
    with pytest.raises(ValueError, match="espansione dei componenti"):
        threemf.load(f)


def test_gltf_is_meters_and_node_transforms_are_applied(tmp_path):
    import numpy as np
    import trimesh

    scene = trimesh.Scene()
    scene.add_geometry(trimesh.creation.box(extents=[0.1, 0.05, 0.02]), node_name="piastra", geom_name="piastra",
                       transform=trimesh.transformations.translation_matrix([1.0, 0, 0]))
    f = tmp_path / "s.glb"
    f.write_bytes(scene.export(file_type="glb"))
    r = ops_read.read_mesh(f, tmp_path / "d" / "src", None)
    (o,) = r["objects"]
    assert np.array(o["bbox"]) == pytest.approx([950, -25, -10, 1050, 25, 10], abs=0.01)     # metri -> mm, con la traslazione del nodo
    assert any("Meters" in w for w in r["warnings"])
    override = ops_read.read_mesh(f, tmp_path / "d2" / "src", "Millimeters")                  # l'utente può forzare le unità
    assert override["objects"][0]["bbox"][3] == pytest.approx(1.05, abs=1e-6)


def test_ply_without_units_assumes_mm_and_says_so(tmp_path):
    import trimesh

    f = tmp_path / "b.ply"
    trimesh.creation.box(extents=[10, 20, 30]).export(str(f))
    r = ops_read.read_mesh(f, tmp_path / "d" / "src", None)
    assert r["objects"][0]["bbox"] == pytest.approx([-5, -10, -15, 5, 10, 15]) and any("assunti mm" in w for w in r["warnings"])


SVG = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="100mm" height="50mm" viewBox="0 0 100 50">
<g inkscape:label="Taglio" id="g1" inkscape:groupmode="layer"><rect x="0" y="0" width="100" height="50"/><circle cx="20" cy="25" r="5"/></g>
<g id="Incisione"><path d="M60,10 C70,10 80,20 80,30 L60,30 Z"/></g><text x="5" y="5">ciao</text></svg>"""


def test_svg_geometry_layers_units_and_orientation(tmp_path):
    f = tmp_path / "a.svg"
    f.write_text(SVG)
    r = ops_read.read_svg(f, tmp_path / "d" / "src", None)
    by = {o["name"]: o for o in r["objects"]}
    assert set(by) == {"Taglio", "Incisione"} and all(o["kind"] == "curve2d" for o in r["objects"])
    # 100 x 50 mm, asse Y verso l'alto: y da -50 a 0
    assert by["Taglio"]["bbox"] == pytest.approx([0, -50, 0, 100, 0, 0], abs=0.01)
    import json
    from pathlib import Path

    lines = json.loads((tmp_path / "d" / "src" / Path(by["Taglio"]["geometry_file"]).name).read_text())["polylines"]
    circle = next(p for p in lines if max(x for x, _ in p) < 30)
    xs, ys = [x for x, _ in circle], [y for _, y in circle]
    assert (max(xs) - min(xs)) == pytest.approx(10, abs=0.05) and (max(ys) - min(ys)) == pytest.approx(10, abs=0.05)
    assert any("Text" in w for w in r["warnings"])


def test_svg_without_physical_size_uses_96_dpi(tmp_path):
    f = tmp_path / "p.svg"
    f.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96"><rect x="0" y="0" width="96" height="96"/></svg>')
    r = ops_read.read_svg(f, tmp_path / "d" / "src", None)
    b = r["objects"][0]["bbox"]
    assert b[3] - b[0] == pytest.approx(25.4, abs=0.01)         # 96 px = 1 pollice
