"""Server FastMCP (stdio). Fase 1 (in corso): sessione, riferimenti nave, ricerca e conferma selezione."""

import asyncio
import base64
import json
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastmcp import Context, FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools.base import ToolResult
from mcp.types import TextContent
from fastmcp.utilities.types import Image
from pydantic import Field

from . import references as refs
from . import conventions as conv
from . import sheetcfg, views
from .bridge_client import BridgeClient, BridgeError
from .models import (
    AnnotateResult,
    BomResult,
    CleanupResult,
    ConventionsReport,
    DescribeObjectsResult,
    DrawingItems,
    DrawingResult,
    ExportResult,
    FindObjectsResult,
    ModelInspection,
    PlacedView,
    RhinoStatus,
    SheetResult,
)
from .selection import ConfirmedSelection, SelectionNotConfirmed, store

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"

mcp = FastMCP(
    "rhino-tavole",
    instructions=(
        "Strumenti per leggere il modello Rhino 8 aperto e produrre tavole di produzione. "
        "Inizia sempre con rhino_status. Flusso di selezione: find_objects -> preview_selection -> "
        "(l'utente conferma) -> confirm_selection. Il modello originale non viene mai modificato."
    ),
)
bridge = BridgeClient()
POLL_INTERVAL_S = 0.5
JOB_TIMEOUT_S = 1800

READ_ONLY = {"readOnlyHint": True}
Ids = Annotated[list[str], Field(min_length=1, description="GUID degli oggetti Rhino")]


async def _call(command: str, params: dict | None = None) -> dict:
    try:
        return await asyncio.to_thread(bridge.call, command, params)
    except BridgeError as exc:
        raise ToolError(str(exc)) from exc


async def _run_job(command: str, params: dict, ctx: Context) -> dict:
    """Avvia un comando lungo del bridge e ne attende l'esito, segnalando progresso al client."""
    job_id = (await _call(command, params))["job_id"]
    waited = 0.0
    while waited <= JOB_TIMEOUT_S:
        status = await _call("job_status", {"job_id": job_id})
        if status["state"] == "done":
            return status["result"]
        if status["state"] == "error":
            raise ToolError(f"{command} fallito: {status['error']}")
        await ctx.report_progress(waited, None, f"{command}: {status['state']} ({waited:.0f}s)")
        await asyncio.sleep(POLL_INTERVAL_S)
        waited += POLL_INTERVAL_S
    raise ToolError(f"{command}: timeout dopo {JOB_TIMEOUT_S}s (job {job_id} ancora in corso in Rhino)")


def _confirmed(selection_id: str):
    try:
        return store.require(selection_id)
    except SelectionNotConfirmed as exc:
        raise ToolError(str(exc)) from exc


def _references() -> refs.ShipReferences:
    return refs.load_references()


@mcp.tool(annotations=READ_ONLY)
async def rhino_status() -> RhinoStatus:
    """Versione bridge e Rhino, file aperto, unità e tolleranza. Primo tool di ogni sessione."""
    return RhinoStatus(**await _call("ping"))


def _text(text: str) -> TextContent:
    return TextContent(type="text", text=text)


@mcp.tool(annotations=READ_ONLY, app=True)
async def inspect_model() -> ToolResult:
    """Panoramica del modello: layer con conteggi, tipi di oggetto, chiavi user text presenti, ingombro.

    Nei client con MCP Apps apre anche l'esploratore del modello; il testo contiene gli stessi dati.
    """
    data = ModelInspection(**await _call("inspect_model")).model_dump()
    return ToolResult(content=[_text(json.dumps(data, ensure_ascii=False))], structured_content=views.model_explorer(data))


PAGE = 1000


@mcp.tool(annotations=READ_ONLY, app=True)
async def check_conventions() -> ToolResult:
    """Controlla la conformità del modello alle convenzioni sui metadati (config://conventions).

    Segnala pezzi senza user text obbligatori, valori non numerici, chiavi con refusi, ordinate invertite,
    layer fuori struttura e riferimenti nave assenti. Sola lettura: non corregge nulla.
    """
    objects, offset = [], 0
    while offset is not None:
        page = await _call("dump_metadata", {"offset": offset, "limit": PAGE})
        objects.extend(page["objects"])
        offset = page["next_offset"]
    layers = [l["path"] for l in (await _call("inspect_model"))["layers"]]
    report = conv.check(objects, layers, conv.load_conventions())
    return ToolResult(
        content=[_text(conv.summary_text(report))],
        structured_content=views.conventions_report(report.model_dump()),
    )


def _ship_references_dict() -> dict:
    r = _references()
    grid = r.ordinate
    configured = grid.origin is not None and bool(grid.spacing_mm)
    return {
        "source": "config/ship_references.yaml",
        "axis": r.axis,
        "ordinate": {**grid.model_dump(), "configured": configured},
        "ponti": r.ponti,
        "example": (
            {"ordinata_100_coord": r.ordinata_to_coord(100), "ordinata_101_coord": r.ordinata_to_coord(101)}
            if configured
            else None
        ),
    }


@mcp.tool(annotations=READ_ONLY)
def get_ship_references() -> dict:
    """Griglia ordinate (origine, passo, asse) e quote dei ponti configurate in config/ship_references.yaml."""
    return _ship_references_dict()


@mcp.tool(annotations=READ_ONLY)
async def find_objects(
    layer: Annotated[str | None, Field(description="Sottostringa del percorso layer (case-insensitive)")] = None,
    name: Annotated[str | None, Field(description="Sottostringa del nome oggetto")] = None,
    user_text: Annotated[
        dict[str, str] | None, Field(description="Coppie chiave -> sottostringa sui user text, tutte da rispettare")
    ] = None,
    object_type: Annotated[str | None, Field(description="Tipo Rhino, es. Brep, Curve, Surface, InstanceReference")] = None,
    ordinata_da: Annotated[float | None, Field(description="Prima ordinata del tratto (include chi la interseca)")] = None,
    ordinata_a: Annotated[float | None, Field(description="Ultima ordinata del tratto")] = None,
    ponte_da: Annotated[int | None, Field(description="Ponte inferiore del tratto in altezza")] = None,
    ponte_a: Annotated[int | None, Field(description="Ponte superiore del tratto in altezza")] = None,
    bbox: Annotated[
        list[float] | None,
        Field(description="[xmin, ymin, zmin, xmax, ymax, zmax] in unità del modello; si interseca con i vincoli ordinate/ponti"),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=1000)] = 200,
) -> FindObjectsResult:
    """Cerca oggetti per layer, nome, user text, tipo, tratto di ordinate/ponti o ingombro. Filtri in AND.

    Con ordinate/ponti il filtro usa l'ingombro degli oggetti (non gli user text di posizione):
    è un'approssimazione, i candidati vanno confermati con preview_selection.
    """
    r = _references()
    try:
        ref_box = r.box(ordinata_da, ordinata_a, ponte_da, ponte_a)
    except refs.ReferencesError as exc:
        raise ToolError(str(exc)) from exc
    params = {
        "layer": layer,
        "name": name,
        "user_text": user_text,
        "object_type": object_type,
        "bbox": refs.merge_boxes(ref_box, bbox),
        "limit": limit,
    }
    result = await _call("find_objects", params)
    for o in result["objects"]:
        rng = r.ordinate_range(o.get("bbox"))
        if rng:
            o["ordinate_da"], o["ordinate_a"] = rng
    return FindObjectsResult(**result)


@mcp.tool(annotations=READ_ONLY)
async def describe_objects(ids: Ids) -> DescribeObjectsResult:
    """Dettaglio di attributi e geometria (facce, solido, area, volume, lunghezza) per disambiguare i candidati."""
    r = _references()
    result = await _call("describe_objects", {"ids": ids})
    for o in result["objects"]:
        rng = r.ordinate_range(o.get("bbox"))
        if rng:
            o["ordinate_da"], o["ordinate_a"] = rng
    return DescribeObjectsResult(**result)


@mcp.tool(annotations=READ_ONLY, app=True)
async def preview_selection(
    ids: Ids,
    view: Annotated[Literal["iso", "top", "front", "right"], Field(description="Vista della cattura")] = "iso",
) -> ToolResult:
    """Immagine del viewport di Rhino con gli oggetti evidenziati, per far confermare la selezione all'utente.

    Cambia temporaneamente la vista attiva di Rhino e la ripristina; non modifica il modello.
    Nei client con MCP Apps mostra anche la vista di conferma con spunta per candidato e pulsante Conferma
    (che chiama confirm_selection); dopo la conferma recupera l'id con list_selections.
    """
    details = await _call("describe_objects", {"ids": ids})
    cap = await _call("capture_selection", {"ids": ids, "view": view})
    rows = [
        f"- {o['id']} · {o['layer']} · {o['name'] or '(senza nome)'} · {o['type']}"
        f" · codice={o['user_text'].get('codice_pezzo', '—')}"
        for o in details["objects"]
    ]
    text = f"Selezione di {len(rows)} oggetti, vista {view}. Mostrala all'utente e chiedi conferma:\n" + "\n".join(rows)
    image = Image(data=base64.b64decode(cap["png_base64"]), format="png").to_image_content()
    return ToolResult(
        content=[_text(text), image],
        structured_content=views.selection_confirm(details["objects"], cap["png_base64"], view),
    )


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False})
async def confirm_selection(
    ids: Ids,
    label: Annotated[str, Field(min_length=1, description="Etichetta breve, es. 'Paratia ord. 112'")],
    criteria: Annotated[str, Field(description="Come è stata ottenuta (filtri usati): finisce nel cartiglio")] = "",
    keep: Annotated[
        list[bool] | None,
        Field(description="Maschera opzionale usata dalla vista interattiva: tiene ids[i] solo se keep[i] è vero"),
    ] = None,
) -> ConfirmedSelection:
    """Registra la selezione che l'utente ha confermato esplicitamente. Chiamalo solo dopo il suo sì.

    Senza un selection_id confermato i tool di tavola rifiutano di procedere.
    """
    if keep is not None:
        if len(keep) != len(ids):
            raise ToolError("keep deve avere la stessa lunghezza di ids")
        ids = [i for i, k in zip(ids, keep) if k]
        if not ids:
            raise ToolError("Nessun oggetto selezionato")
    await _call("describe_objects", {"ids": ids})  # verifica che esistano tutti
    return store.confirm(ids, label, criteria)


@mcp.tool(annotations=READ_ONLY)
def list_selections() -> list[ConfirmedSelection]:
    """Selezioni confermate in questa sessione (anche dalla vista interattiva), con i selection_id da usare."""
    return store.all()


CREATES = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False}
SelectionId = Annotated[str, Field(description="selection_id restituito da confirm_selection")]


@mcp.tool(annotations=CREATES)
async def make_section(
    selection_id: SelectionId,
    kind: Annotated[
        Literal["ordinata", "ponte", "quota", "diametrale"],
        Field(description="ordinata: sezione trasversale; ponte: pianta alla quota del ponte; quota: pianta a Z; diametrale: piano longitudinale"),
    ],
    value: Annotated[float | None, Field(description="Numero ordinata, numero ponte o quota Z. Non serve per 'diametrale'")] = None,
    ctx: Context = None,
) -> DrawingResult:
    """Sezione esatta (Brep/piano) della selezione confermata. Crea curve sul layer MCP::Sezioni::<id>.

    Le curve chiuse sono le regioni da retinare. Blocchi e mesh sono saltati e segnalati in `skipped`.
    Può richiedere decine di secondi su assiemi grandi.
    """
    sel = _confirmed(selection_id)
    try:
        plane = _references().section_plane(kind, value)
    except refs.ReferencesError as exc:
        raise ToolError(str(exc)) from exc
    label = f"{kind}-{value:g}" if value is not None else kind
    result = await _run_job("make_section", {"object_ids": sel.object_ids, "plane": plane, "label": label}, ctx)
    return DrawingResult(**result, plane=plane)


@mcp.tool(annotations=CREATES)
async def make_view(
    selection_id: SelectionId,
    direction: Annotated[Literal["top", "bottom", "front", "back", "right", "left", "iso"], Field(description="Direzione di vista")] = "top",
    hidden_lines: Annotated[bool, Field(description="Include le linee nascoste (layer separato)")] = True,
    ctx: Context = None,
) -> DrawingResult:
    """Vista 2D (Make2D, proiezione parallela) della selezione confermata, con linee visibili e nascoste su layer separati.

    Le curve vengono create a lato del modello, sui layer MCP::Viste::<id>.
    """
    sel = _confirmed(selection_id)
    result = await _run_job(
        "make_view", {"object_ids": sel.object_ids, "direction": direction, "hidden_lines": hidden_lines}, ctx
    )
    return DrawingResult(**result)


@mcp.tool(annotations=READ_ONLY)
async def list_drawing_items() -> DrawingItems:
    """Elenco di sezioni e viste generate nel documento aperto (layer MCP::), per riprendere il lavoro."""
    return DrawingItems(**await _call("list_drawing_items"))


SheetId = Annotated[str, Field(description="item_id restituito da create_sheet")]


def _sheet_cfg_error(exc: Exception) -> ToolError:
    return ToolError(str(exc))


@mcp.tool(annotations=CREATES)
async def create_sheet(
    selection_id: SelectionId,
    titolo: Annotated[str, Field(min_length=1)],
    codice_tavola: Annotated[str, Field(min_length=1, description="Codice della tavola (usato nel nome file)")],
    format: Annotated[str, Field(description="Formato carta del template, es. A3 o A1")] = "A3",
    commessa: str = "",
    revisione: str = "0",
    autore: str = "",
    template: Annotated[str | None, Field(description="Nome template; default da config/templates.yaml")] = None,
) -> SheetResult:
    """Crea il layout Rhino con cornice e cartiglio compilato (file sorgente, data, criterio di selezione, revisione).

    Richiede una selezione confermata: il criterio finisce in cartiglio per la tracciabilità.
    """
    sel = _confirmed(selection_id)
    try:
        tpl_name, spec, tpl = sheetcfg.resolve_layout(template, format)
    except sheetcfg.SheetConfigError as exc:
        raise _sheet_cfg_error(exc) from exc
    status = await _call("ping")
    values = {
        "titolo": titolo,
        "codice_tavola": codice_tavola,
        "commessa": commessa,
        "data": date.today().isoformat(),
        "revisione": revisione,
        "autore": autore,
        "file_sorgente": Path(status["file"]).name if status.get("file") else "non salvato",
        "criterio_selezione": sel.label + (f": {sel.criteria}" if sel.criteria else ""),
    }
    order = tpl.get("title_block_fields") or list(values)
    result = await _call(
        "create_sheet",
        {
            "page": {"width": spec["width"], "height": spec["height"]},
            "margin": spec["margin"],
            "strip_width": spec["strip_width"],
            "title_block_height": spec["title_block_height"],
            "fields": [[f.replace("_", " "), values.get(f, "") or "—"] for f in order],
            "fields_dict": values,
            "code": codice_tavola,
            "template": tpl_name,
        },
    )
    return SheetResult(**result, fields=values)


@mcp.tool(annotations=CREATES)
async def place_view(
    sheet_id: SheetId,
    item_id: Annotated[str, Field(description="item_id di una sezione o vista (make_section / make_view)")],
    scale: Annotated[int, Field(description="Denominatore di scala: 20 = 1:20. Solo le scale in config/templates.yaml")],
    position: Annotated[list[float] | None, Field(description="Centro [x, y] in mm di carta; omesso = posizionamento automatico")] = None,
) -> PlacedView:
    """Inserisce una sezione/vista nella tavola come finestra di dettaglio in scala, con didascalia.

    Se non entra nell'area utile l'errore suggerisce una scala più piccola o un formato maggiore.
    """
    allowed = sheetcfg.allowed_scales()
    if allowed and scale not in allowed:
        raise ToolError(f"Scala 1:{scale} non ammessa. Scale standard: " + ", ".join(f"1:{s}" for s in allowed))
    caption_h = sheetcfg.load_annotation_rules().get("didascalia_height_page_mm", 3.0)
    params = {"sheet_id": sheet_id, "item_id": item_id, "scale": scale, "position": position, "caption_height": caption_h}
    return PlacedView(**await _call("place_view", params))


@mcp.tool(annotations=CREATES)
async def annotate_sheet(
    sheet_id: SheetId,
    rules: Annotated[list[Literal["retini", "etichette", "quote"]], Field(description="Livelli di annotazione da applicare")] = ["retini", "etichette", "quote"],  # noqa: B006
    ctx: Context = None,
) -> AnnotateResult:
    """Annotazione delle sezioni in tavola: retini per materiale, etichette pezzo e quote (livelli 1-3).

    Quote: ingombro del pezzo e posizione rispetto all'ordinata inferiore più vicina, al ponte sottostante e al
    piano diametrale. Ciò che non si riesce a quotare finisce in `notes` (e sul foglio): riportalo all'utente.
    Non ci sono ancora quote di dettaglio (aperture, smussi, distanze tra rinforzi). Rigenerabile.
    """
    cfg = sheetcfg.load_annotation_rules()
    r = _references()
    refs_payload = {
        "axis": r.axis, "ordinate": r.ordinate.model_dump(), "centerline": r.centerline,
        "ponti": [[n, z] for n, z in sorted(r.ponti.items())],
    }
    params = {
        "sheet_id": sheet_id, "rules": rules, "hatch": cfg.get("retini"), "label": cfg.get("etichette"),
        "quote": cfg.get("quote"), "refs": refs_payload,
    }
    return AnnotateResult(**await _run_job("annotate_sheet", params, ctx))


BOM_NOTES_MAX = 3


@mcp.tool(annotations=CREATES)
async def build_bom(
    selection_id: SelectionId,
    sheet_id: Annotated[str | None, Field(description="Se indicato, disegna la distinta sulla tavola")] = None,
) -> BomResult:
    """Distinta dai metadati della selezione confermata (codice, descrizione, spessore, materiale, quantità).

    Spessore e materiale mancanti restano vuoti e sono segnalati in `warnings` (e sulla tavola): non vengono inventati.
    """
    sel = _confirmed(selection_id)
    details = await _call("describe_objects", {"ids": sel.object_ids})
    rows, warnings = sheetcfg.build_bom_rows(details["objects"])
    drawn = None
    if sheet_id:
        tpl = (sheetcfg.load_templates().get("templates") or {}).get(sheetcfg.load_templates().get("default_template"), {})
        notes = warnings[:BOM_NOTES_MAX]
        if len(warnings) > BOM_NOTES_MAX:
            notes.append(f"…e altri {len(warnings) - BOM_NOTES_MAX} avvisi sui dati")
        drawn = await _call(
            "draw_bom",
            {"sheet_id": sheet_id, "rows": rows, "notes": notes,
             "columns": tpl.get("bom_columns") or ["codice", "descrizione", "spessore_mm", "materiale", "qta"]},
        )
    return BomResult(rows=rows, warnings=warnings, drawn=drawn)


@mcp.tool(annotations=READ_ONLY, output_schema=None)
async def preview_sheet(sheet_id: SheetId) -> list:
    """Immagine della tavola (layout Rhino) per l'approvazione dell'utente prima dell'export.

    Porta brevemente il layout in primo piano in Rhino e ripristina la vista attiva.
    """
    cap = await _call("capture_sheet", {"sheet_id": sheet_id})
    text = (
        f"Anteprima della tavola {sheet_id}. Controllala con l'utente (selezione, scala, cartiglio, distinta, "
        "quote non ancora applicate) prima di export_sheet."
    )
    return [text, Image(data=base64.b64decode(cap["png_base64"]), format="png")]


@mcp.tool(annotations=CREATES)
async def export_sheet(
    sheet_id: SheetId,
    formats: Annotated[list[Literal["pdf", "dxf"]], Field(min_length=1)] = ["pdf"],  # noqa: B006
    folder: Annotated[str | None, Field(description="Cartella di destinazione; default: accanto al file 3DM")] = None,
    overwrite: bool = False,
    ctx: Context = None,
) -> ExportResult:
    """Esporta la tavola in PDF vettoriale (e/o DXF). Nome file da config/templates.yaml (codice tavola + revisione).

    Non sovrascrive file esistenti salvo overwrite=true. Chiamalo solo dopo l'approvazione dell'utente.
    """
    params = {
        "sheet_id": sheet_id, "formats": formats, "folder": folder, "overwrite": overwrite,
        "filename": sheetcfg.load_templates().get("filename"),
    }
    return ExportResult(**await _run_job("export_sheet", params, ctx))


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True})
async def cleanup(
    scope: Annotated[Literal["tavola", "sessione"], Field(description="tavola: layout e relativi oggetti; sessione: tutto ciò che è su layer MCP::")],
    sheet_id: Annotated[str | None, Field(description="Obbligatorio per scope=tavola")] = None,
) -> CleanupResult:
    """Rimuove da Rhino solo ciò che il server ha creato (layer MCP:: e layout). Non tocca il modello originale.

    Con scope=sessione elimina anche sezioni e viste: chiedi conferma all'utente prima.
    """
    if scope == "tavola" and not sheet_id:
        raise ToolError("scope=tavola richiede sheet_id")
    return CleanupResult(**await _call("cleanup", {"scope": scope, "sheet_id": sheet_id}))


@mcp.resource("rhino://ship/references")
def ship_references_resource() -> str:
    """Ordinate, ponti, assi."""
    return json.dumps(_ship_references_dict(), ensure_ascii=False, indent=2)


def _config_text(filename: str) -> str:
    path = CONFIG_DIR / filename
    return path.read_text(encoding="utf-8") if path.exists() else f"# {filename} non trovato"


@mcp.resource("config://conventions")
def conventions() -> str:
    """Convenzioni sui metadati del modello in vigore."""
    return _config_text("conventions.yaml")


@mcp.resource("config://templates")
def templates() -> str:
    """Template di tavola disponibili e formati."""
    return _config_text("templates.yaml")


@mcp.resource("config://annotation-rules")
def annotation_rules() -> str:
    """Regole di annotazione correnti."""
    return _config_text("annotation_rules.yaml")


from .prompts import register as _register_prompts  # noqa: E402

_register_prompts(mcp)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
