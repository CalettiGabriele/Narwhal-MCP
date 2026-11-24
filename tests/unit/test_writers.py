import re

import ezdxf
import pytest
from PIL import Image

from narwhal_mcp.drawing.hatch import hatch_lines
from narwhal_mcp.drawing.scene import Scene
from narwhal_mcp.io.writers import write_scene
from narwhal_mcp.io.writers import tables


def scene() -> Scene:
    s = Scene(420, 297)
    s.rect("cornice", 10, 10, 410, 287)
    s.line("hidden", [(20, 20), (100, 20), (100, 80)])
    s.text("testo", 50, 50, 4, "Prova · 1:20 — à")
    s.text("quote", 30, 60, 3, "120", rotation=90, anchor="center")
    s.text("bozza", 10, 3, 3, "BOZZA")
    return s


def test_pdf_is_vector_a3(tmp_path):
    write_scene(scene(), "pdf", tmp_path / "t.pdf")
    data = (tmp_path / "t.pdf").read_bytes()
    assert data.startswith(b"%PDF")
    m = re.search(rb"/MediaBox \[ ?0 0 ([\d.]+) ([\d.]+) ?\]", data)
    assert abs(float(m.group(1)) - 420 * 72 / 25.4) < 0.1 and abs(float(m.group(2)) - 297 * 72 / 25.4) < 0.1
    assert b"/XObject" not in data and b"/Subtype /Image" not in data   # vettoriale: nessuna immagine raster


def test_pdf_is_deterministic(tmp_path):
    write_scene(scene(), "pdf", tmp_path / "a.pdf")
    write_scene(scene(), "pdf", tmp_path / "b.pdf")
    assert (tmp_path / "a.pdf").read_bytes() == (tmp_path / "b.pdf").read_bytes()


def test_dxf_layers_and_geometry(tmp_path):
    write_scene(scene(), "dxf", tmp_path / "t.dxf")
    doc = ezdxf.readfile(tmp_path / "t.dxf")
    assert {"FRAME", "HIDDEN", "TEXT", "DIM", "DRAFT"} <= {l.dxf.name for l in doc.layers}
    frame = next(e for e in doc.modelspace() if e.dxf.layer == "FRAME")
    xs = [p[0] for p in frame.get_points()]
    assert (min(xs), max(xs)) == (10, 410) and frame.closed
    assert doc.layers.get("HIDDEN").dxf.linetype == "DASHED"


def test_svg_and_png(tmp_path):
    write_scene(scene(), "svg", tmp_path / "t.svg")
    svg = (tmp_path / "t.svg").read_text(encoding="utf-8")
    assert 'viewBox="0 0 420 297"' in svg and "BOZZA" in svg and "stroke-dasharray" in svg
    write_scene(scene(), "png", tmp_path / "t.png")
    assert Image.open(tmp_path / "t.png").size[0] > 1000


def test_unknown_format(tmp_path):
    with pytest.raises(ValueError, match="non supportato"):
        write_scene(scene(), "gif", tmp_path / "t.gif")


def test_tables(tmp_path):
    rows = [{"codice": "A", "qta": 2, "massa_kg": 1.5}]
    tables.write_csv(rows, tmp_path / "t.csv", ["codice", "qta", "massa_kg"])
    assert (tmp_path / "t.csv").read_text(encoding="utf-8-sig").splitlines() == ["codice,qta,massa_kg", "A,2,1.5"]
    tables.write_xlsx(rows, tmp_path / "t.xlsx", ["codice", "qta", "massa_kg"])
    from openpyxl import load_workbook

    ws = load_workbook(tmp_path / "t.xlsx").active
    assert [c.value for c in ws[1]] == ["codice", "qta", "massa_kg"] and ws["B2"].value == 2


def test_hatch_clips_to_region_with_hole():
    ext = [(0, 0), (20, 0), (20, 20), (0, 20)]
    hole = [(8, 8), (12, 8), (12, 12), (8, 12)]
    solid = hatch_lines(ext, [], 2.0, (45.0,))
    holed = hatch_lines(ext, [hole], 2.0, (45.0,))
    assert solid and len(holed) > len(solid) - 1
    assert all(0 <= x <= 20 and 0 <= y <= 20 for ln in solid for x, y in ln)
    assert not any(8 < x < 12 and 8 < y < 12 for ln in holed for x, y in ln)   # niente retino nel foro
    assert hatch_lines(ext, [], 2.0, (0.0, 90.0))   # griglia
