"""Percorso rapido, import da trascinamento e app Studio (motore fake/native via fixture del progetto)."""
import base64
import json
from pathlib import Path

import pytest

from narwhal_mcp.services.narwhal import Narwhal

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


@pytest.fixture
def nw(tmp_path, monkeypatch):
    monkeypatch.setenv("NARWHAL_HOME", str(tmp_path / "home"))
    n = Narwhal()
    n.open_project(str(tmp_path / "proj"), None, None)
    return n


def test_upload_and_quick_sheet(nw):
    data = base64.b64encode((SAMPLES / "assieme_paratia.step").read_bytes()).decode()
    r = nw.import_uploads([{"name": "assieme_paratia.step", "data": data}, {"name": "x.xyz", "data": base64.b64encode(b"a").decode()}])
    assert r["imported"] == 1 and "error" in r["results"][1]
    res = nw.quick_sheet(titolo="Paratia", codice_tavola="T1", format="A3")
    assert res["status"] == "BOZZA" and res["scale"].startswith("1:")
    svg = nw.render_sheet_svg(res["sheet_id"])["svg"]
    assert svg.startswith("<svg")
    assert nw.render_objects_svg(None, "top")["svg"].startswith("<svg")


def test_studio_app_serializes(nw):
    from narwhal_mcp.server import views

    app = views.studio_app({})
    blob = json.dumps(app.to_json(), default=str)
    for tool in ("studio_import", "studio_pick", "studio_sheet", "studio_export"):
        assert tool in blob
    assert '"Embed"' in blob and "BOZZA" not in blob and "minimize-2" in blob
    assert '"Popover"' in blob and "Accordion" not in blob and "toggleState" in blob and "studio_search" in blob
    assert "Continua in chat" not in blob
    assert "updateContext" in blob and "nw-primary" in blob     # chat allineata; un'unica azione principale in evidenza
    for app in (views.model_explorer({"object_count": 1, "layers": [], "types": {}, "user_text_keys": {}, "bbox": None}),
                views.conventions_report({"groups": [], "checked": 0, "non_conforming": 0, "reference_layers": {}}),
                views.selection_confirm([], "<svg/>", "iso")):
        assert "nw-bar" in json.dumps(app.to_json(), default=str)   # stessa barra del marchio in ogni vista


def test_brand_and_theme():
    from narwhal_mcp.server.ui.brand import icon_svg, logo_svg
    from narwhal_mcp.server.ui.theme import NARWHAL_THEME

    assert logo_svg().startswith("<svg") and "currentColor" in logo_svg() and "<rect" in icon_svg()
    t = NARWHAL_THEME.to_json()
    assert "var(--color-background-primary" in t["light"] and "var(--color-text-primary" in t["dark"]


def test_orbit_highlight_and_section_preview(nw):
    nw.import_model(str(SAMPLES / "assieme_paratia.step"))
    rows = nw.list_objects_rows()
    assert len(rows) == 2 and {"id", "layer", "nome", "tipo", "codice"} <= set(rows[0])
    base = nw.render_objects_svg(None, "iso")["svg"]
    hi = nw.render_objects_svg(None, "iso", [rows[0]["id"]])["svg"]
    assert hi != base and "nw-l-sfondo" in hi and "nw-l-evidenza" in hi   # contesto grigio + selezione evidenziata
    orb = nw.render_objects_svg(None, "iso", None, 20.0, 50.0)
    assert "orbita" in orb["view"] and orb["svg"] != base
    sec = nw.preview_section_svg("quota", 100.0)
    assert sec["svg"].startswith("<svg")


def test_studio_tools_via_protocol(nw, monkeypatch, tmp_path):
    import base64

    from fastmcp import Client

    from narwhal_mcp.server import mcp, state
    from .helpers import run

    monkeypatch.setenv("NARWHAL_DOWNLOADS", str(tmp_path / "dl"))
    state.set_service(nw)
    nw.import_model(str(SAMPLES / "assieme_paratia.step"))          # già nel progetto: Studio non deve vederlo
    plate = base64.b64encode((SAMPLES / "piastra_con_foro.step").read_bytes()).decode()

    async def go():
        async with Client(mcp) as c:
            call = lambda n, a: c.call_tool(n, a)  # noqa: E731
            opened = await call("studio", {})
            sid = "abc123"
            fresh = (await call("studio_restore", {"studio_id": sid})).structured_content
            imp = (await call("studio_import", {"files": [{"name": "piastra_con_foro.step", "data": plate}], "studio_id": sid})).structured_content
            src = imp["sources"]
            ids = [i["id"] for g in imp["tree"] for i in g["items"]]
            a = (await call("studio_pick", {"target": f"O:{ids[0]}", "on": True, "selected": [], "sources": src, "studio_id": sid})).structured_content
            back = (await call("studio_restore", {"studio_id": sid})).structured_content     # «chiudo e riapro»
            other = (await call("studio_restore", {"studio_id": "altro"})).structured_content  # un Studio nuovo è vuoto
            b = (await call("studio_pick", {"target": f"O:{ids[0]}", "selected": a["selected"], "tree": a["tree"], "sources": src})).structured_content
            g = (await call("studio_pick", {"target": "L:" + a["tree"][0]["path"], "on": True, "selected": [], "sources": src})).structured_content
            z = (await call("studio_pick", {"target": "all", "on": False, "selected": ids, "sources": src})).structured_content
            f = (await call("studio_search", {"query": "piastra", "selected": [], "sources": src})).structured_content
            nf = (await call("studio_search", {"query": "zzzz", "selected": [], "sources": src})).structured_content
            s = (await call("studio_sheet", {"titolo": "T", "sources": src, "studio_id": sid})).structured_content
            back2 = (await call("studio_restore", {"studio_id": sid})).structured_content
            e = (await call("studio_export", {"sheet_id": s["sheet_id"], "formats": {"pdf": True, "dxf": True, "xlsx": True, "png": False}})).structured_content
            names = {t.name for t in await c.list_tools()}
            return opened, imp, ids, a, b, g, z, f, nf, s, e, names, fresh, back, other, back2

    opened, imp, ids, a, b, g, z, f, nf, s, e, names, fresh, back, other, back2 = run(go())
    assert opened.structured_content["$prefab"] and "assieme" not in str(opened.structured_content)   # parte sempre vuoto
    assert fresh["restored"] is False and other["restored"] is False and other["tree"] == []
    assert back["restored"] and back["selected"] == ids and back["total"] == 1 and back["tree"][0]["checked"]
    assert back2["sheets"][0]["id"] == s["sheet_id"] and back2["sheet_viewer"].startswith("<!doctype html>")
    assert imp["total"] == 1 and len(ids) == 1 and "piastra" in imp["tree"][0]["label"]               # solo ciò che ho importato
    assert a["selected"] == ids and b["selected"] == [] and g["selected"] == ids and z["selected"] == []
    assert a["viewer"].startswith("<!doctype html>") and ids[0] in a["viewer"] and "{{" not in a["viewer"]
    assert f["tree"] and f["tree"][0]["open"] and nf["tree"] == []                                      # la ricerca filtra
    assert s["viewer"].startswith("<!doctype html>") and s["label"].startswith("T")
    assert sorted(p.rsplit(".", 1)[1] for p in e["files"]) == ["dxf", "pdf", "xlsx"]
    assert all((tmp_path / "dl" / f).is_file() for f in e["files"])               # copia nella cartella Download
    assert "studio_view" not in names and "studio_objects" not in names        # girare e zoomare non chiamano il server


def test_viewer_pages():
    from narwhal_mcp.server.ui.viewer import model_viewer_html, sheet_viewer_html

    h = model_viewer_html([{"id": "a", "lines": [[0, 0, 0, 10, 0, 0]]}], ["a"], "k1")
    for token in ('data-v="iso"', 'id="ccw"', 'id="fit"', "wheel", "pointerdown", "window.name"):
        assert token in h
    assert "</script>" in h and h.count("<script>") == 1
    sv = sheet_viewer_html('<svg viewBox="0 0 10 10"></svg>', "T1")
    assert "<svg" in sv and 'id="fit"' in sv


def test_export_returns_download_links_and_embedded_pdf(nw, monkeypatch):
    import urllib.error
    import urllib.request

    from fastmcp import Client

    from narwhal_mcp.server import mcp, state
    from .helpers import run

    state.set_service(nw)
    nw.import_model(str(SAMPLES / "piastra_con_foro.step"))
    res = nw.quick_sheet(titolo="Piastra", format="A3")

    async def go(embed=True):
        async with Client(mcp) as c:
            return await c.call_tool("export_sheet", {"sheet_id": res["sheet_id"], "formats": ["pdf", "dxf"], "embed": embed, "overwrite": True})

    r = run(go())
    kinds = [c.type for c in r.content]
    assert kinds[0] == "text" and kinds.count("resource_link") == 2 and kinds.count("resource") == 1
    emb = next(c for c in r.content if c.type == "resource")
    assert emb.resource.mimeType == "application/pdf" and len(base64.b64decode(emb.resource.blob)) > 1000
    links = r.structured_content["links"]
    pdf = next(l for l in links if l["file"].endswith(".pdf"))["url"]
    assert pdf in r.content[0].text and pdf.startswith("http://127.0.0.1:")
    body = urllib.request.urlopen(pdf, timeout=5).read()
    assert body[:4] == b"%PDF" and body == base64.b64decode(emb.resource.blob)
    # sicurezza: solo i file registrati, nessun elenco di cartelle, nessun percorso arbitrario
    base = pdf.rsplit("/", 2)[0]
    for bad in (base + "/", base + "/abc/passwd", base + "/../../etc/passwd", pdf.rsplit("/", 2)[0] + "/tokenfalso/x.pdf"):
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(bad, timeout=5)
    # senza allegato niente risorsa incorporata, i link restano
    r2 = run(go(embed=False))
    assert [c.type for c in r2.content].count("resource") == 0 and [c.type for c in r2.content].count("resource_link") == 2
