"""Anteprime ombreggiate: codifica delle mesh, rendering PNG (z-buffer), viewer HTML. Motore fake + funzioni pure."""
import base64
import io

import numpy as np
import pytest
from PIL import Image

from narwhal_mcp.drawing import shade
from narwhal_mcp.server.ui.viewer import model_viewer_html


def _cube(lo=(0, 0, 0), hi=(10, 20, 30)):
    from narwhal_mcp.engines.fake.engine import FakeEngine
    from narwhal_mcp.domain.models import ModelObject

    o = ModelObject(id="c", name="c", kind="brep", fidelity="exact", bbox=[*lo, *hi])
    return FakeEngine().mesh3d([o], None)["c"]


def test_encode_decode_roundtrip_is_within_quantization():
    m = _cube((100, 200, 300), (1100, 700, 600))
    e = shade.encode_mesh(m)
    P, N, I = shade.decode_mesh(e)
    orig = np.asarray(m["positions"]).reshape(-1, 3)
    span = np.array(e["hi"]) - np.array(e["lo"])
    assert np.abs(P - orig).max() <= span.max() / 65535 + 1e-9                      # uint16 nel proprio ingombro
    assert np.allclose(np.linalg.norm(N, axis=1), 1.0, atol=1e-6) and I.shape == (12, 3) and e["tris"] == 12 and not e["i32"]
    assert shade.encode_mesh({"positions": [], "normals": [], "indices": []}) is None


def test_large_meshes_use_32bit_indices():
    n = 70_000
    pos = np.zeros((n, 3))
    pos[:, 0] = np.arange(n)
    m = {"positions": pos.ravel().tolist(), "normals": [0, 0, 1] * n, "indices": [0, 1, n - 1]}
    e = shade.encode_mesh(m)
    assert e["i32"] and shade.decode_mesh(e)[2].tolist() == [[0, 1, n - 1]]


def _png(meshes, selected=(), look=(0, 0, -1), up=(0, 1, 0), size=(200, 120)):
    return Image.open(io.BytesIO(shade.render_png(meshes, set(selected), look, up, size))).convert("RGB")


def test_png_has_shaded_object_on_paper_background():
    img = _png({"c": shade.encode_mesh(_cube())})
    assert img.size == (200, 120)
    px = np.asarray(img)
    assert tuple(px[0, 0]) == shade.BACKGROUND                                     # angolo = carta
    assert tuple(px[60, 100]) != shade.BACKGROUND                                  # il centro è occupato dal pezzo


def test_selection_is_highlighted_and_context_dimmed():
    a, b = shade.encode_mesh(_cube((0, 0, 0), (10, 10, 10))), shade.encode_mesh(_cube((20, 0, 0), (30, 10, 10)))
    img = np.asarray(_png({"a": a, "b": b}, selected={"a"}, size=(300, 100))).astype(int)
    left, right = img[50, 60], img[50, 240]                                        # a sinistra l'oggetto «a» (selezionato)
    assert left[0] > left[2] + 60                                                  # arancione: rosso ≫ blu
    assert abs(right[0] - right[2]) < 40                                           # grigio: contesto
    plain = np.asarray(_png({"a": a, "b": b}, size=(300, 100))).astype(int)
    assert abs(plain[50, 60][0] - plain[50, 60][2]) < 40                           # senza selezione nessuno è evidenziato


def test_zbuffer_hides_what_is_behind():
    """Un cubo piccolo dietro uno grande, visto dall'alto, non deve vedersi: con il pittore sbagliato spunterebbe."""
    big = shade.encode_mesh(_cube((0, 0, 100), (100, 100, 110)))
    small = shade.encode_mesh(_cube((40, 40, 0), (60, 60, 10)))
    only_big = np.asarray(_png({"big": big}))
    both = np.asarray(_png({"big": big, "small": small}))
    assert np.array_equal(only_big, both)                                          # dall'alto (look -Z) il piccolo è sotto: invisibile


def test_png_refuses_empty_input_and_giant_models():
    with pytest.raises(ValueError, match="Nessuna geometria"):
        shade.render_png({}, set(), (0, 0, -1), (0, 1, 0))
    big = {"lo": [0, 0, 0], "hi": [1, 1, 1], "p": base64.b64encode(np.zeros((3, 3), "<u2").tobytes()).decode(), "n": base64.b64encode(np.zeros((3, 3), "i1").tobytes()).decode(),
           "i": base64.b64encode(np.zeros((shade.MAX_PNG_TRIANGLES + 1, 3), "<u2").tobytes()).decode(), "i32": False, "tris": shade.MAX_PNG_TRIANGLES + 1}
    with pytest.raises(ValueError, match="troppo grande"):
        shade.render_png({"x": big}, set(), (0, 0, -1), (0, 1, 0))


# --- viewer e servizio -------------------------------------------------------------------------------------------------
def test_viewer_embeds_meshes_and_keeps_wireframe_fallback():
    enc = shade.encode_mesh(_cube())
    objs = [{"id": "c", "lines": [[0, 0, 0, 10, 0, 0, 10, 20, 0]]}]
    html = model_viewer_html(objs, ["c"], "k", [{"id": "c", **enc}])
    assert '"meshes":[{"id":"c"' in html and 'data-m="shade"' in html and 'data-m="wire"' in html and "<canvas id=\"gl\">" in html
    plain = model_viewer_html(objs, [], "k")                                            # senza mesh: nessuna ombreggiatura, ma funziona
    assert '"meshes":[]' in plain and "initGL" in plain


def test_service_meshes_are_cached_and_scoped(fake_service, fake_file):
    fake_service.import_model(str(fake_file))
    meshes, unshaded = fake_service.model_meshes()
    assert len(meshes) == 2 and unshaded == 0 and all(m["tris"] == 12 for m in meshes)
    assert len(list((fake_service.project.derived / "mesh3d").glob("*.json"))) == 2
    assert fake_service.model_meshes(sources=["nessuno"])[0] == []                      # ambito vuoto


def test_service_png_and_preview_selection(fake_service, fake_file):
    fake_service.import_model(str(fake_file))
    ids = [o["id"] for o in fake_service.find_objects()["objects"]]
    png = fake_service.render_shaded_png(ids[:1], "iso")
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    ctx = fake_service.render_shaded_png(ids[:1], "top", context=True)
    assert ctx != png
    got, details = fake_service.preview_selection(ids[:1], "front")
    assert got[:8] == b"\x89PNG\r\n\x1a\n" and details["objects"][0]["id"] == ids[0]
    from narwhal_mcp.services.core import NarwhalError

    with pytest.raises(NarwhalError, match="Vista sconosciuta"):
        fake_service.render_shaded_png(ids[:1], "sotto-sopra")
