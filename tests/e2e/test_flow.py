"""Flusso completo via protocollo MCP: import -> selezione -> sezione/vista -> tavola -> distinta -> export -> pacchetto."""

import json

import pytest

from .helpers import call, raw

ALL_TOOLS = {
    "engine_status", "rhino_status", "open_project", "import_model", "project_status",
    "inspect_model", "get_ship_references", "find_objects", "describe_objects", "check_conventions",
    "preview_selection", "confirm_selection", "list_selections",
    "make_section", "make_view", "list_drawing_items", "job_status",
    "create_sheet", "place_view", "annotate_sheet", "build_bom", "preview_sheet",
    "export_sheet", "export_package", "export_model", "set_part_properties", "import_metadata", "cleanup",
    "analyze_mass_properties", "check_manufacturability", "develop_flat_pattern", "export_cut_file", "compute_tube_bend_table", "compare_revisions", "build_from_spec",
    "nest_plates", "nest_profiles", "weld_plan", "export_template", "sketch_to_2d", "hydrostatics", "load_check",
}


@pytest.fixture(params=["fake", pytest.param("native", marks=pytest.mark.native)])
def svc(request, fake_service, project):
    if request.param == "native":
        from narwhal_mcp.engines import get_engine
        from narwhal_mcp.server import state
        from narwhal_mcp.services.narwhal import Narwhal

        state.set_service(Narwhal(engine=get_engine("native"), project=project))
    return request.param


@pytest.fixture
def model(svc, samples, fake_file):
    return str(fake_file if svc == "fake" else samples / "piastra_con_foro.step")


def test_catalog_has_every_tool_and_annotations(fake_service):
    from fastmcp import Client

    from narwhal_mcp.server import mcp
    from .helpers import run

    async def go():
        async with Client(mcp) as c:
            return {t.name: t for t in await c.list_tools()}

    tools = run(go())
    assert ALL_TOOLS <= set(tools)
    writers = {n for n, t in tools.items() if not t.annotations.readOnlyHint}
    # Il lavoro di bozza (import, selezione, sezioni, viste, tavola) non chiede consenso; restano con consenso solo gli export,
    # i dati di produzione e la pulizia.
    assert writers == {"export_sheet", "export_package", "export_model", "set_part_properties", "import_metadata", "cleanup", "studio_export", "export_cut_file", "nest_plates", "export_template"}
    assert {n for n in writers if tools[n].annotations.destructiveHint} == {"cleanup"}


def test_alias_and_status(fake_service):
    a, b = call("engine_status"), call("rhino_status")
    assert a == b and a["engine"] == "fake" and ".fake.json" in a["formats_in"]


def test_full_flow(svc, model, project):
    st = call("import_model", {"path": model})
    assert st["objects"] >= 1 and call("project_status")["objects"] >= 1
    found = call("find_objects", {"object_type": "brep"})
    ids = [o["id"] for o in found["objects"]][:1]

    prev = raw("preview_selection", {"ids": ids, "view": "iso"})
    assert [c.type for c in prev.content] == ["text", "image"] and "$prefab" in prev.structured_content
    assert "Mostrala all'utente" in prev.content[0].text

    sel = call("confirm_selection", {"ids": ids, "label": "Piastra", "criteria": "tipo=Brep"})
    assert [s["selection_id"] for s in call("list_selections")] == [sel["selection_id"]]

    sec = call("make_section", {"selection_id": sel["selection_id"], "kind": "quota", "value": 5})
    assert sec["regions"] >= 1 and sec["fidelity"] == "exact"
    view = call("make_view", {"selection_id": sel["selection_id"], "direction": "top"})
    assert view["visible_count"] >= 1

    sheet = call("create_sheet", {"selection_id": sel["selection_id"], "titolo": "Piastra", "codice_tavola": "TAV-1", "autore": "GC"})
    assert sheet["status"] == "BOZZA" and sheet["fields"]["criterio_selezione"] == "tipo=Brep"
    call("place_view", {"sheet_id": sheet["item_id"], "item_id": sec["item_id"], "scale": 10})
    call("place_view", {"sheet_id": sheet["item_id"], "item_id": view["item_id"], "scale": 20})
    ann = call("annotate_sheet", {"sheet_id": sheet["item_id"]})
    assert ann["hatched"] >= 1 and ann["dimensioned"] >= 2
    bom = call("build_bom", {"selection_id": sel["selection_id"], "sheet_id": sheet["item_id"]})
    assert bom["rows"] and bom["drawn"]["rows"] == len(bom["rows"])

    pr = raw("preview_sheet", {"sheet_id": sheet["item_id"]})
    assert [c.type for c in pr.content] == ["text", "image"] and "BOZZA" in pr.content[0].text

    ex = call("export_sheet", {"sheet_id": sheet["item_id"], "formats": ["pdf", "dxf", "svg", "png", "csv", "xlsx", "json"]})
    assert [f.rsplit(".", 1)[1] for f in ex["files"]] == ["pdf", "dxf", "svg", "png", "csv", "xlsx", "json"]
    assert all((project.root / f).stat().st_size > 0 for f in ex["files"]) and "BOZZA" in ex["note"]

    pkg = call("export_package", {"selection_id": sel["selection_id"], "author": "GC"})
    assert pkg["status"] == "BOZZA" and pkg["parts"]
    manifest = json.loads((project.root / pkg["manifest"]).read_text(encoding="utf-8"))
    assert manifest["stato"] == "BOZZA" and manifest["file"] and all(len(h) == 64 for h in manifest["file"].values())
    part_dir = project.root / pkg["parts"][0]["cartella"]
    report = json.loads((part_dir / "rapporto.json").read_text(encoding="utf-8"))
    assert report["stato_documento"] == "BOZZA" and report["verifica"]["geometria_valida"] and report["scala"].startswith("1:")
    assert {p.suffix for p in part_dir.iterdir()} >= {".pdf", ".dxf", ".csv", ".xlsx", ".json"}

    assert {"S", "V"} <= {i["item_id"][0] for i in call("list_drawing_items")["items"]}
    assert call("cleanup", {"scope": "sessione"})["removed_files"] > 0
    assert call("project_status")["objects"] >= 1   # oggetti e sorgenti restano


def test_tools_refuse_unconfirmed_selection(fake_service):
    for name, args in (("make_view", {}), ("make_section", {"kind": "quota", "value": 1}), ("create_sheet", {"titolo": "T", "codice_tavola": "C"}),
                       ("build_bom", {}), ("export_package", {})):
        with pytest.raises(Exception, match="non confermata"):
            call(name, {"selection_id": "sel-x", **args})


def test_confirm_selection_keep_mask(fake_service, fake_file):
    call("import_model", {"path": str(fake_file)})
    ids = [o["id"] for o in call("find_objects")["objects"]]
    sel = call("confirm_selection", {"ids": ids, "label": "x", "keep": [False, True]})
    assert sel["object_ids"] == [ids[1]]
    with pytest.raises(Exception, match="Nessun oggetto"):
        call("confirm_selection", {"ids": ids, "label": "x", "keep": [False, False]})
    with pytest.raises(Exception, match="stessa lunghezza"):
        call("confirm_selection", {"ids": ids, "label": "x", "keep": [True]})


def test_find_by_ordinate_and_ponte(fake_service, fake_file):
    call("import_model", {"path": str(fake_file)})
    # ordinata 0..0.25 (passo 800 => x 0..200) e ponte 1..2 (z 0..3000): trova la piastra, non il rinforzo (x=300..320)
    names = [o["name"] for o in call("find_objects", {"ordinata_da": 0, "ordinata_a": 0.25, "ponte_da": 1, "ponte_a": 2})["objects"]]
    assert names == ["Piastra"]
    with pytest.raises(Exception, match="Ponte 99"):
        call("find_objects", {"ponte_da": 99})


def test_views_return_text_fallback_and_prefab(fake_service, fake_file):
    call("import_model", {"path": str(fake_file)})
    res = raw("inspect_model")
    assert json.loads(res.content[0].text)["object_count"] == 2 and "$prefab" in res.structured_content
    res = raw("check_conventions")
    assert "Controllati 2 pezzi" in res.content[0].text and "$prefab" in res.structured_content
    assert "Manca lo user text obbligatorio 'spessore_mm'" in res.content[0].text   # il rinforzo non lo ha


def test_job_without_wait_then_status(fake_service, fake_file):
    import time

    call("import_model", {"path": str(fake_file)})
    sel = call("confirm_selection", {"ids": [o["id"] for o in call("find_objects")["objects"]], "label": "x"})
    job = call("make_view", {"selection_id": sel["selection_id"], "wait": False})
    assert job["job_id"].startswith("job-")
    for _ in range(100):
        st = call("job_status", {"job_id": job["job_id"]})
        if st["state"] == "done":
            break
        time.sleep(0.02)
    assert st["state"] == "done" and st["result"]["kind"] == "view"
    with pytest.raises(Exception, match="sconosciuto"):
        call("job_status", {"job_id": "job-nope"})


def test_prompts_and_resources(fake_service):
    from fastmcp import Client

    from narwhal_mcp.server import mcp
    from .helpers import run

    async def go():
        async with Client(mcp) as c:
            names = {p.name for p in await c.list_prompts()}
            sez = await c.get_prompt("sezione_ordinata", {"ordinata": "112", "ponte_da": "2", "ponte_a": "3"})
            conv = await c.read_resource("config://conventions")
            ref = await c.read_resource("rhino://ship/references")
            return names, sez.messages[0].content.text, conv[0].text, ref[0].text

    names, sez, conv, ref = run(go())
    assert names == {"tavola_da_descrizione", "sezione_ordinata", "verifica_modello", "pacchetto_di_produzione", "pezzo_da_descrizione"}
    assert "ordinata_da=112" in sez and "ponte_da=2, ponte_a=3" in sez and "codice_pezzo" in conv and '"spacing_mm": 800' in ref


def test_build_from_spec_over_the_protocol(fake_service):
    from fastmcp import Client

    from narwhal_mcp.server import mcp
    from .helpers import run

    async def schema():
        async with Client(mcp) as c:
            return next(t for t in await c.list_tools() if t.name == "build_from_spec")

    t = run(schema())
    props = str(t.inputSchema)
    assert all(k in props for k in ("plate", "extrude", "revolve", "tube", "bend_radius", "corner_radius"))
    r = call("build_from_spec", {"spec": {"name": "Piastra e2e", "codice_pezzo": "E2E-1", "materiale": "AH36",
                                          "shape": {"shape": "plate", "length": 300, "width": 150, "thickness": 6,
                                                    "holes": [{"kind": "circle", "d": 18, "center": [40, 40]}]}}})
    assert r["status"] == "BOZZA" and r["object"]["codice"] == "E2E-1" and r["model_file"].startswith("generated/")
    with pytest.raises(Exception, match="esce dal contorno"):
        raw("build_from_spec", {"spec": {"name": "X", "shape": {"shape": "plate", "length": 10, "width": 10, "thickness": 1,
                                                                "holes": [{"kind": "circle", "d": 50, "center": [5, 5]}]}}})
