import asyncio

import pytest
from fastmcp import Client

from rhino_tavole_mcp import server
from rhino_tavole_mcp.bridge_client import BridgeClient, BridgeUnavailable
from tests.fake_bridge import FakeBridge


@pytest.fixture
def fake():
    srv = FakeBridge().start()
    server.bridge = BridgeClient(port=srv.port)
    server.POLL_INTERVAL_S = 0.01
    server.store._items.clear()
    yield srv
    srv.shutdown()
    srv.server_close()


def run(coro):
    return asyncio.run(coro)


async def _call(name, args=None):
    async with Client(server.mcp) as c:
        return (await c.call_tool(name, args or {})).data


def test_tools_are_registered_read_only(fake):
    async def go():
        async with Client(server.mcp) as c:
            return {t.name: t for t in await c.list_tools()}

    tools = run(go())
    assert {"rhino_status", "inspect_model", "find_objects", "describe_objects", "preview_selection",
            "confirm_selection", "get_ship_references"} <= set(tools)
    writers = {n for n, t in tools.items() if not t.annotations.readOnlyHint}
    assert writers == {"confirm_selection", "make_section", "make_view", "create_sheet", "place_view",
                       "annotate_sheet", "build_bom", "export_sheet", "cleanup"}
    assert {n for n in writers if tools[n].annotations.destructiveHint} == {"cleanup"}


def test_rhino_status(fake):
    data = run(_call("rhino_status"))
    assert data.units == "Millimeters"
    assert data.file.endswith("nave_demo.3dm")


async def _raw(name, args=None):
    async with Client(server.mcp) as c:
        return await c.call_tool(name, args or {})


def test_inspect_model_text_fallback_and_app(fake):
    import json

    res = run(_raw("inspect_model"))
    data = json.loads(res.content[0].text)
    assert data["object_count"] == 4 and data["user_text_keys"]["codice_pezzo"] == 3
    assert "$prefab" in res.structured_content  # vista esploratore per i client con MCP Apps


def test_find_by_layer_and_user_text(fake):
    data = run(_call("find_objects", {"layer": "paratie", "user_text": {"ponte": "2"}}))
    assert [o.name for o in data.objects] == ["Paratia 112"]


def test_find_by_bbox(fake):
    data = run(_call("find_objects", {"bbox": [94000, 0, 3000, 95000, 100, 3100], "object_type": "brep"}))
    assert [o.name for o in data.objects] == ["Paratia 118"]


def test_find_limit_truncates(fake):
    data = run(_call("find_objects", {"limit": 1}))
    assert data.count == 1 and data.truncated


def test_bridge_unavailable_is_explicit():
    with pytest.raises(BridgeUnavailable, match="Apri Rhino"):
        BridgeClient(port=1).call("ping")


def test_conventions_resource(fake):
    async def go():
        async with Client(server.mcp) as c:
            return await c.read_resource("config://conventions")

    assert "codice_pezzo" in run(go())[0].text


P112 = "11111111-0000-0000-0000-000000000001"


def test_find_by_ordinate_and_ponte(fake):
    data = run(_call("find_objects", {"ordinata_da": 111, "ordinata_a": 113, "ponte_da": 1, "ponte_a": 2}))
    names = [o.name for o in data.objects]
    assert "Paratia 112" in names and "Paratia 118" not in names
    p112 = next(o for o in data.objects if o.name == "Paratia 112")
    assert p112.ordinate_da == 112 and p112.ordinate_a == 112.03


def test_unknown_ponte_is_tool_error(fake):
    async def go():
        async with Client(server.mcp) as c:
            await c.call_tool("find_objects", {"ponte_da": 99})

    with pytest.raises(Exception, match="Ponte 99"):
        run(go())


def test_describe_and_preview(fake):
    assert run(_call("describe_objects", {"ids": [P112]})).objects[0].geometry["is_solid"] is True

    async def go():
        async with Client(server.mcp) as c:
            return await c.call_tool("preview_selection", {"ids": [P112], "view": "top"})

    res = run(go())
    kinds = [b.type for b in res.content]
    assert kinds == ["text", "image"]
    assert "P12-045" in res.content[0].text
    assert "$prefab" in res.structured_content


def test_confirm_selection_registers_and_validates(fake):
    sel = run(_call("confirm_selection", {"ids": [P112], "label": "Paratia 112", "criteria": "layer=Paratie"}))
    assert server.store.require(sel.selection_id).object_ids == [P112]
    with pytest.raises(Exception, match="non trovati"):
        run(_call("confirm_selection", {"ids": ["nope"], "label": "x"}))
    with pytest.raises(Exception):
        server.store.require("sel-inesistente")


def _confirm():
    return run(_call("confirm_selection", {"ids": [P112], "label": "P112"})).selection_id


def test_make_section_requires_confirmation(fake):
    with pytest.raises(Exception, match="non confermata"):
        run(_call("make_section", {"selection_id": "sel-x", "kind": "ordinata", "value": 112}))


def test_make_section_ordinata_sends_plane_and_waits_for_job(fake):
    res = run(_call("make_section", {"selection_id": _confirm(), "kind": "ordinata", "value": 112}))
    assert res.kind == "section" and res.curve_count == 2 and res.closed_count == 1
    sent = fake.last_job_params
    assert sent["plane"] == {"origin": [89600.0, 0, 0], "normal": [1, 0, 0]}
    assert sent["object_ids"] == [P112]


def test_make_section_ponte_and_missing_value(fake):
    sel = _confirm()
    run(_call("make_section", {"selection_id": sel, "kind": "ponte", "value": 2}))
    assert fake.last_job_params["plane"]["origin"] == [0, 0, 3000]
    with pytest.raises(Exception, match="serve value"):
        run(_call("make_section", {"selection_id": sel, "kind": "ordinata"}))


def test_make_view(fake):
    res = run(_call("make_view", {"selection_id": _confirm(), "direction": "front"}))
    assert res.visible_count == 10 and res.layers["hidden"].endswith("Nascoste")


def test_job_error_becomes_tool_error(fake):
    with pytest.raises(Exception, match="Make2D non ha prodotto"):
        run(server._run_job("make_view", {"object_ids": [], "direction": "boom"}, _NoCtx()))


class _NoCtx:
    async def report_progress(self, *a, **k):
        pass


def test_list_drawing_items(fake):
    run(_call("make_view", {"selection_id": _confirm(), "direction": "top"}))
    assert len(run(_call("list_drawing_items")).items) == 1


def _last(fake, cmd):
    return next(p for c, p in reversed(fake.calls) if c == cmd)


def _sheet(fake, **kw):
    args = {"selection_id": _confirm(), "titolo": "Paratia 112", "codice_tavola": "TAV-001", "autore": "GC", **kw}
    return run(_call("create_sheet", args))


def test_create_sheet_fills_title_block_with_traceability(fake):
    sel = run(_call("confirm_selection", {"ids": [P112], "label": "Paratia 112", "criteria": "layer=Paratie"}))
    res = run(_call("create_sheet", {"selection_id": sel.selection_id, "titolo": "T", "codice_tavola": "TAV-9"}))
    sent = _last(fake, "create_sheet")
    assert sent["page"] == {"width": 420, "height": 297}
    d = sent["fields_dict"]
    assert d["file_sorgente"] == "nave_demo.3dm" and d["criterio_selezione"] == "Paratia 112: layer=Paratie"
    assert d["revisione"] == "0" and len(d["data"]) == 10
    assert res.item_id == "T1-TAV-9" and res.fields["codice_tavola"] == "TAV-9"


def test_create_sheet_requires_confirmation_and_known_format(fake):
    with pytest.raises(Exception, match="non confermata"):
        run(_call("create_sheet", {"selection_id": "sel-x", "titolo": "T", "codice_tavola": "C"}))
    with pytest.raises(Exception, match="Formato 'A9'"):
        _sheet(fake, format="A9")


def test_place_view_validates_scale(fake):
    sid = _sheet(fake).item_id
    res = run(_call("place_view", {"sheet_id": sid, "item_id": "S1-x", "scale": 20}))
    assert res.scale == 20 and _last(fake, "place_view")["caption_height"] == 3.0
    with pytest.raises(Exception, match="non ammessa"):
        run(_call("place_view", {"sheet_id": sid, "item_id": "S1-x", "scale": 30}))


def test_annotate_sends_rules_config(fake):
    res = run(_call("annotate_sheet", {"sheet_id": "T1-x"}))
    assert res.hatched == 2
    sent = _last(fake, "annotate_sheet")
    assert sent["hatch"]["by_material"]["AH36"]["pattern"] == "Hatch1" and sent["label"]["height_page_mm"] == 2.5


def test_build_bom_draws_and_warns_about_missing_data(fake):
    ids = ["11111111-0000-0000-0000-000000000001", "11111111-0000-0000-0000-000000000003"]
    sel = run(_call("confirm_selection", {"ids": ids, "label": "x"})).selection_id
    res = run(_call("build_bom", {"selection_id": sel, "sheet_id": "T1-x"}))
    by_code = {r["codice"]: r for r in res.rows}
    assert by_code["P12-045"]["materiale"] == "AH36" and by_code["R12-001"]["materiale"] == ""
    assert any("R12-001" in w and "materiale" in w for w in res.warnings)
    assert _last(fake, "draw_bom")["notes"] and res.drawn["rows_shown"] == 2


def test_preview_export_cleanup(fake):
    async def go():
        async with Client(server.mcp) as c:
            return await c.call_tool("preview_sheet", {"sheet_id": "T1-x"})

    assert [b.type for b in run(go()).content] == ["text", "image"]
    res = run(_call("export_sheet", {"sheet_id": "T1-x", "formats": ["pdf", "dxf"]}))
    assert [f.rsplit(".", 1)[1] for f in res.files] == ["pdf", "dxf"]
    assert "{codice_tavola}" in _last(fake, "export_sheet")["filename"]
    assert run(_call("cleanup", {"scope": "sessione"})).removed_layers == 3
    with pytest.raises(Exception, match="richiede sheet_id"):
        run(_call("cleanup", {"scope": "tavola"}))


def test_prompts_registered_and_render(fake):
    async def go():
        async with Client(server.mcp) as c:
            names = {p.name for p in await c.list_prompts()}
            sez = await c.get_prompt("sezione_ordinata", {"ordinata": "112", "ponte_da": "2", "ponte_a": "3"})
            tav = await c.get_prompt("tavola_da_descrizione", {"descrizione": "paratia 112"})
            ver = await c.get_prompt("verifica_modello")
            return names, sez.messages[0].content.text, tav.messages[0].content.text, ver.messages[0].content.text

    names, sez, tav, ver = run(go())
    assert names == {"tavola_da_descrizione", "sezione_ordinata", "verifica_modello"}
    assert "ordinata_da=112" in sez and "ponte_da=2, ponte_a=3" in sez and 'kind="ordinata"' in sez
    assert "paratia 112" in tav and "confirm_selection" in tav
    assert "check_conventions" in ver


def test_every_skill_has_frontmatter_and_known_tools(fake):
    from pathlib import Path
    import re

    async def go():
        async with Client(server.mcp) as c:
            return {t.name for t in await c.list_tools()}

    tools = run(go())
    for path in sorted((Path(__file__).parents[1] / "skills").glob("*/SKILL.md")):
        text = path.read_text(encoding="utf-8")
        m = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", text)
        assert m and m.group(1) == path.parent.name, path
        section = text.split("## Tool MCP coinvolti\n")[1].split("\n\n")[0]
        for tool in re.findall(r"[a-z_]+", section):
            assert tool in tools or tool in {"fase", "arriva", "in"}, f"{path.parent.name}: tool sconosciuto {tool}"


def test_check_conventions_text_and_view(fake):
    res = run(_raw("check_conventions"))
    text = res.content[0].text
    assert "Controllati 2 pezzi, 0 con problemi" in text  # curve e layer di riferimento non sono pezzi
    assert "Riferimenti ponti: ASSENTI" in text
    assert "$prefab" in res.structured_content


def test_confirm_selection_keep_mask_and_list(fake):
    ids = ["11111111-0000-0000-0000-000000000001", "11111111-0000-0000-0000-000000000002"]
    sel = run(_call("confirm_selection", {"ids": ids, "label": "x", "keep": [False, True]}))
    assert sel.object_ids == [ids[1]]
    with pytest.raises(Exception, match="Nessun oggetto"):
        run(_call("confirm_selection", {"ids": ids, "label": "x", "keep": [False, False]}))
    with pytest.raises(Exception, match="stessa lunghezza"):
        run(_call("confirm_selection", {"ids": ids, "label": "x", "keep": [True]}))
    async def go():
        async with Client(server.mcp) as c:
            return await c.call_tool("list_selections", {})
    assert [x["selection_id"] for x in run(go()).structured_content["result"]] == [sel.selection_id]


def test_selection_view_confirm_button_wires_keep_mask(fake):
    res = run(_raw("preview_selection", {"ids": [P112]}))
    action = res.structured_content["view"]
    blob = str(action)
    assert "confirm_selection" in blob and "{{ sel_0 }}" in blob and "{{ label }}" in blob


def test_annotate_sends_quote_config_and_refs(fake):
    res = run(_call("annotate_sheet", {"sheet_id": "T1-x"}))
    assert res.dimensioned == 4 and res.notes == ["nota"]
    sent = _last(fake, "annotate_sheet")
    assert sent["rules"] == ["retini", "etichette", "quote"]
    assert sent["quote"]["max_pieces_per_section"] == 6
    assert sent["refs"]["ponti"][0] == [1, 0] and sent["refs"]["ordinate"]["spacing_mm"] == 800
