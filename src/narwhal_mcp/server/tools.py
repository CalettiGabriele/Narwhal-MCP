"""Catalogo dei tool (piano §6). I nomi della prima versione restano validi; `rhino_status` è un alias di `engine_status`."""

import asyncio
import functools
import json
import shutil
import uuid
import os
from pathlib import Path
from typing import Annotated, Any, Literal

from fastmcp import Context, FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools.base import ToolResult
from fastmcp.utilities.types import Image
import base64

from mcp.types import BlobResourceContents, EmbeddedResource, ResourceLink, TextContent
from pydantic import Field

from ..domain.spec import PartSpec
from ..engines.native.engine import WorkerError
from ..services.core import NarwhalError
from ..services.project import ProjectError
from . import filelink, state, views
from .ui.viewer import model_viewer_html, sheet_viewer_html

READ_ONLY = {"readOnlyHint": True}
CREATES = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False}
# Lavoro di bozza: scrive solo nella cartella progetto di Narwhal (copie, disegni, tavole), rigenerabile e senza toccare i file
# dell'utente. Il client lo tratta come sola lettura e non chiede consenso a ogni passo; restano con consenso gli export in
# exports/, le modifiche ai dati di produzione e la pulizia.
DRAFT = {"readOnlyHint": True, "idempotentHint": True}
DRAFT_TOOLS = {"build_from_spec", "sketch_to_2d", "open_project", "import_model", "import_model_content", "confirm_selection", "make_section", "make_view",
               "create_sheet", "place_view", "annotate_sheet", "build_bom"}
POLL_INTERVAL_S = 0.5
JOB_TIMEOUT_S = 1800

Ids = Annotated[list[str], Field(min_length=1, description="Id degli oggetti (da find_objects)")]
SelectionId = Annotated[str, Field(description="selection_id restituito da confirm_selection")]
SheetId = Annotated[str, Field(description="item_id restituito da create_sheet")]
Wait = Annotated[bool, Field(description="Attendi il risultato (predefinito). Se falso torna un job_id da interrogare con job_status")]

BOZZA_NOTE = "Documento in stato BOZZA: va verificato e approvato da una persona prima della produzione."


def _text(text: str) -> TextContent:
    return TextContent(type="text", text=text)


def guard(fn):
    """Errori attesi del dominio -> errori di tool con messaggio chiaro per il modello."""

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except (NarwhalError, ProjectError, WorkerError, ValueError, FileNotFoundError) as exc:
            raise ToolError(str(exc)) from exc

    return wrapper


async def _call(fn, *args, **kwargs):
    return await asyncio.to_thread(fn, *args, **kwargs)


async def _job(label: str, fn, ctx: Context | None, wait: bool, *args, **kwargs) -> dict:
    """Esegue un'operazione lunga come job: attende segnalando il progresso, oppure torna il job_id."""
    jid = state.jobs.submit(label, fn, *args, **kwargs)
    if not wait:
        return {"job_id": jid, "state": "queued", "label": label}
    waited = 0.0
    while waited <= JOB_TIMEOUT_S:
        st = state.jobs.status(jid)
        if st["state"] == "done":
            return st["result"]
        if st["state"] == "error":
            raise ToolError(f"{label} fallito: {st['error']}")
        if ctx is not None:
            await ctx.report_progress(waited, None, f"{label}: {st['state']} ({waited:.0f}s)")
        await asyncio.sleep(POLL_INTERVAL_S)
        waited += POLL_INTERVAL_S
    raise ToolError(f"{label}: timeout dopo {JOB_TIMEOUT_S}s (job {jid} ancora in corso: usa job_status)")


def _default_label(objects: list[dict]) -> str:
    """Etichetta proposta per una selezione: il nome del pezzo se è uno solo, altrimenti il layer più frequente."""
    if len(objects) == 1:
        return objects[0].get("name") or "Selezione"
    layers = [o.get("layer", "").split("::")[-1] for o in objects if o.get("layer")]
    return max(set(layers), key=layers.count) if layers else "Selezione"


def register(mcp: FastMCP) -> None:
    nw = state.service  # accessore: il servizio può essere sostituito nei test

    # --- Progetto -----------------------------------------------------------------------------------------------------
    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def engine_status() -> dict:
        """Motore in uso, librerie, formati in ingresso e uscita. Primo tool di ogni sessione."""
        return await _call(nw().engine_status)

    @mcp.tool(name="rhino_status", annotations=READ_ONLY, description="Alias di engine_status (compatibilità con la prima versione).")
    @guard
    async def rhino_status() -> dict:
        return await _call(nw().engine_status)

    @mcp.tool(annotations=DRAFT)
    @guard
    async def open_project(
        path: Annotated[str | None, Field(description="Cartella del progetto (creata se manca). Omesso: progetto predefinito in NARWHAL_HOME")] = None,
        name: Annotated[str | None, Field(description="Nome del progetto")] = None,
        longitudinal: Annotated[Literal["x", "y"] | None, Field(description="Asse longitudinale della nave nel modello (predefinito x)")] = None,
    ) -> dict:
        """Apre o crea una cartella progetto: sorgenti immutabili, oggetti normalizzati, schede parti, disegni, tavole, export."""
        return await _call(nw().open_project, path, name, longitudinal)

    @mcp.tool(annotations=DRAFT)
    @guard
    async def import_model(
        path: Annotated[str, Field(description="Percorso sul computer dell'utente OPPURE solo il nome del file (cercato in inbox, Download, Desktop, Documenti). Mai percorsi /mnt/... di Claude: per gli allegati usa import_model_content")],
        units: Annotated[str | None, Field(description="Unità se il file non le contiene (Millimeters, Meters, Inches...)")] = None,
    ) -> dict:
        """Importa un modello nel progetto (copia immutabile con hash), lo normalizza in mm e riporta fedeltà e avvisi.

        Consigliato STEP. Il 3DM è «al meglio possibile»: se un B-rep non si converte con controllo si usa la mesh memorizzata
        (fedeltà 'mesh') altrimenti l'oggetto è saltato con avviso. I metadati persi in export si recuperano con un sidecar
        `<file>.narwhal.json`, import_metadata o set_part_properties.
        """
        return await _call(nw().import_model, path, units)

    @mcp.tool(annotations=DRAFT)
    @guard
    async def import_model_content(
        filename: Annotated[str, Field(description="Nome del file con estensione, es. paratia.step")],
        content: Annotated[str, Field(description="Contenuto del file: testo per STEP/DXF/OBJ, base64 per 3DM/STL binari")],
        encoding: Annotated[Literal["text", "base64"], Field(description="'text' per file testuali, 'base64' per binari")] = "text",
        part: Annotated[int, Field(description="Numero del pezzo (1 se il file è inviato in una volta sola)")] = 1,
        parts: Annotated[int, Field(description="Numero totale di pezzi; il file viene importato all'ultimo")] = 1,
        units: Annotated[str | None, Field(description="Unità se il file non le contiene")] = None,
    ) -> dict:
        """Importa un file di cui si ha il contenuto ma non un percorso sul computer (es. allegato alla chat).

        Usare quando import_model risponde «File non trovato» e il file è disponibile solo a Claude. File grandi: inviare
        a pezzi (part/parts, base64 con pezzi da circa 100 KB); consigliato STEP in testo. Il file finisce nella inbox.
        """
        return await _call(nw().import_model_content, filename, content, encoding, part, parts, units)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def list_inbox() -> dict:
        """Elenca i file nella cartella inbox di Narwhal (dove si possono trascinare i modelli da importare per nome)."""
        return await _call(nw().list_inbox)

    # --- Alto livello e Studio ----------------------------------------------------------------------------------------
    @mcp.tool(annotations=DRAFT)
    @guard
    async def analyze_model(
        path: Annotated[str, Field(description="Percorso completo o solo nome del file (cercato in inbox, Download, Desktop, Documenti)")],
        units: Annotated[str | None, Field(description="Unità se il file non le contiene")] = None,
        content: Annotated[str | None, Field(description="Contenuto del file se è un allegato della chat (percorsi tipo /mnt/user-data/uploads/...): in quel caso passa qui il contenuto e in path il solo nome")] = None,
        encoding: Annotated[Literal["text", "base64"], Field(description="'text' per STEP/DXF/OBJ, 'base64' per 3DM/STL")] = "text",
    ) -> dict:
        """Importa un modello e ne dà subito la panoramica e il controllo convenzioni: un solo passo al posto di
        import_model + inspect_model + check_conventions.

        ATTENZIONE: i percorsi dell'ambiente di Claude (/mnt/user-data/..., allegati della chat) NON esistono sul computer
        dell'utente: non passarli come path. Per un allegato leggi il file e passa `content` (e il solo nome in path)."""
        return await _call(nw().analyze_model, path, units, content, encoding)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def search_parts(
        text: Annotated[str, Field(description="Descrizione libera del pezzo, es. «paratia stagna sala macchine», «ordinata 4», «NW80-PA-002»")],
        limit: Annotated[int, Field(ge=1, le=30)] = 8,
    ) -> dict:
        """Cerca i pezzi per descrizione libera (nome, codice, descrizione, note, layer, tipo, materiale, ordinata) e dice perché
        ogni risultato corrisponde. Usalo PRIMA di disegnare: se i candidati sono simili (`unambiguous` falso) chiedi all'utente."""
        return await _call(nw().search_parts, text, limit)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def verify_part(
        codice: Annotated[str | None, Field(description="Codice pezzo, es. NW80-PA-002")] = None,
        query: Annotated[str | None, Field(description="Descrizione libera, se non c'è il codice")] = None,
        ids: Annotated[list[str] | None, Field(description="Id espliciti (da search_parts o find_objects)")] = None,
    ) -> dict:
        """Controllo prima della consegna in officina: dati di produzione, spessore dichiarato e reale, fori (anche troppo vicini al
        bordo), massa, note di lavorazione, autore e commessa. Riporta all'utente gli avvisi prima di creare la tavola."""
        return await _call(nw().verify_part, ids, codice, query)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def analyze_mass_properties(
        codice: Annotated[str | None, Field(description="Codice pezzo, es. NW80-PA-002")] = None,
        query: Annotated[str | None, Field(description="Descrizione libera, se non c'è il codice")] = None,
        ids: Annotated[list[str] | None, Field(description="Id espliciti (da search_parts o find_objects)")] = None,
        layer: Annotated[str | None, Field(description="Filtro per layer (es. «Paratie»)")] = None,
        name: Annotated[str | None, Field(description="Filtro per nome")] = None,
    ) -> dict:
        """Volume, area, massa e baricentro (mm, kg) per pezzo e per l'insieme, con ordinata del baricentro se i riferimenti nave
        sono configurati. Senza filtri analizza tutto il modello. I pezzi senza solido valido o senza densità del materiale non
        entrano nei totali: sono in `excluded` con il motivo (riferiscilo all'utente, il totale è allora parziale)."""
        return await _call(nw().analyze_mass_properties, ids, codice, query, layer, name)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def develop_flat_pattern(
        codice: Annotated[str | None, Field(description="Codice pezzo, es. NW80-AL-011")] = None,
        query: Annotated[str | None, Field(description="Descrizione libera, se non c'è il codice")] = None,
        ids: Annotated[list[str] | None, Field(description="Id espliciti, al massimo 10")] = None,
        profilo: Annotated[str, Field(description="Profilo d'officina (config/shop_profiles/<nome>.yaml)", pattern=r"^[A-Za-z0-9_-]+$")] = "default",
        direzione: Annotated[Literal["lungo", "corto"] | None, Field(description="Direzione di laminazione/pellicola: lungo = lungo X, corto = lungo Y. Se omessa vale l'attributo direzione_laminazione del pezzo")] = None,
        compensa_kerf: Annotated[bool | None, Field(description="Compensa il kerf del profilo (contorno +kerf/2, fori −kerf/2). Se omesso: sì solo se il profilo definisce kerf_mm")] = None,
    ) -> dict:
        """Sviluppo piano di una lamiera piana: ingombro, area netta, massa, lunghezza di taglio e tabella fori, orientata secondo la
        direzione di laminazione. Solo lamiere piane (le piegate richiedono i sovrametalli del profilo). Riferisci i `warnings`
        (direzione non indicata, spessore diverso dal dichiarato, kerf). Non scrive file: per il DXF usa export_cut_file."""
        return await _call(nw().develop_flat_pattern, ids, codice, query, profilo, direzione, compensa_kerf)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def compute_tube_bend_table(
        codice: Annotated[str | None, Field(description="Codice pezzo, es. NW80-TB-001")] = None,
        query: Annotated[str | None, Field(description="Descrizione libera, se non c'è il codice")] = None,
        ids: Annotated[list[str] | None, Field(description="Id espliciti, al massimo 10")] = None,
        profilo: Annotated[str, Field(description="Profilo d'officina (soglie sulle curve)", pattern=r"^[A-Za-z0-9_-]+$")] = "default",
    ) -> dict:
        """Tabella di piega di un tubo piegato: per ogni curva avanzamento, rotazione e angolo, raggio d'asse, vertici delle tangenti,
        lunghezza sviluppata, massa e controlli con le soglie del profilo (le regole senza soglia NON sono valutate: riferiscilo).
        Serve un B-rep con cilindri e tori (STEP; il 3DM con superfici NURBS non è riconosciuto). Il risultato dichiara le convenzioni
        (rotazione con la regola della mano destra, avanzamento tra i punti di tangenza) e non applica ritorno elastico: stato BOZZA,
        non è un'approvazione."""
        return await _call(nw().compute_tube_bend_table, ids, codice, query, profilo)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def compare_revisions(
        da: Annotated[int | None, Field(ge=0, description="Revisione di partenza (predefinita: la penultima)")] = None,
        a: Annotated[int | None, Field(ge=0, description="Revisione di arrivo (predefinita: l'ultima, vedi project_status)")] = None,
        layer: Annotated[str | None, Field(description="Limita il confronto agli oggetti di questo layer")] = None,
        name: Annotated[str | None, Field(description="Limita il confronto agli oggetti con questo nome")] = None,
        tolleranza_mm: Annotated[float, Field(ge=0, description="Tolleranza lineare per ingombro, posizione e baricentro")] = 0.01,
    ) -> dict:
        """Confronta due revisioni del progetto: pezzi aggiunti, rimossi e modificati (geometria: volume, area, ingombro, baricentro;
        dati di produzione: attributi e stato), variazione di massa e tavole GIÀ ESPORTATE dei pezzi cambiati da rifare
        (`affected_sheets`). Le nuove versioni di un file importato con lo stesso nome sostituiscono la precedente: qui si vede cosa
        è cambiato. Sola lettura, non modifica il progetto. Riferisci le `warnings`."""
        return await _call(nw().compare_revisions, da, a, layer, name, tolleranza_mm)

    @mcp.tool(annotations=DRAFT)
    @guard
    async def build_from_spec(
        spec: Annotated[PartSpec, Field(description="Specifica del pezzo: nome, forma parametrica e dati di produzione")],
    ) -> dict:
        """Costruisce un pezzo SEMPLICE da una specifica strutturata e lo importa nel progetto (STEP esatto, scheda parte compilata).

        Forme: `plate` (piastra con fori circolari, rettangolari, ad asola o poligonali e angoli arrotondati), `extrude` (profilo 2D
        con fori, estruso lungo Z), `revolve` (profilo raggio/quota ruotato attorno a Z), `tube` (tubo cavo con curve di raggio
        costante). Per `extrude` il contorno può venire da un DXF/SVG importato (outline kind=object con l'id dell'oggetto: i contorni
        interni diventano fori, i cerchi restano esatti); per `revolve` usa profile_object (X = raggio, Y = quota). Unità mm e gradi. NON inventare misure: se mancano dimensioni, spessore, materiale o posizione dei fori, CHIEDILE
        all'utente prima di chiamare. Stesso `name` = nuova versione dello stesso pezzo (sostituisce la precedente: vedi
        compare_revisions). Scrive solo nella cartella progetto (generated/). Riferisci `warnings` e che le misure vanno confermate."""
        return await _call(nw().build_from_spec, spec)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def check_manufacturability(
        codice: Annotated[str | None, Field(description="Codice pezzo, es. NW80-PA-002")] = None,
        query: Annotated[str | None, Field(description="Descrizione libera, se non c'è il codice")] = None,
        ids: Annotated[list[str] | None, Field(description="Id espliciti (da search_parts o find_objects), al massimo 10")] = None,
        profilo: Annotated[str, Field(description="Profilo d'officina (config/shop_profiles/<nome>.yaml)", pattern=r"^[A-Za-z0-9_-]+$")] = "default",
    ) -> dict:
        """Controllo di producibilità di lamiere e pezzi con le soglie del profilo d'officina: spessore, ingombro rispetto al foglio,
        Ø minimo dei fori, distanza foro-bordo, distanza tra fori. Le regole senza soglia nel profilo NON sono valutate
        (`rules_not_evaluated`): riferiscilo all'utente e non dire che il pezzo «è producibile». `ready` nullo = nessuna regola valutata.
        È un controllo a regole in stato BOZZA, non un'approvazione."""
        return await _call(nw().check_manufacturability, ids, codice, query, profilo)

    @mcp.tool(annotations=DRAFT)
    @guard
    async def set_sheet_defaults(
        autore: Annotated[str | None, Field(description="Nome di chi redige le tavole")] = None,
        commessa: Annotated[str | None, Field(description="Commessa/progetto da riportare nel cartiglio")] = None,
    ) -> dict:
        """Memorizza autore e commessa del cartiglio per tutte le tavole successive (chiedili all'utente una volta sola)."""
        return await _call(nw().set_sheet_defaults, autore, commessa)

    @mcp.tool(annotations=DRAFT, output_schema=None)
    @guard
    async def quick_sheet(
        codice: Annotated[str | None, Field(description="Codice pezzo (preferibile): es. NW80-PA-002")] = None,
        query: Annotated[str | None, Field(description="Descrizione libera del pezzo; se è ambigua il tool si ferma e propone i candidati")] = None,
        ids: Annotated[list[str] | None, Field(description="Id espliciti (da search_parts/find_objects): verifica i nomi nella risposta")] = None,
        layer: Annotated[str | None, Field(description="Sottostringa del layer da disegnare; omesso = tutto il modello")] = None,
        name: Annotated[str | None, Field(description="Sottostringa del nome oggetto")] = None,
        titolo: str = "",
        codice_tavola: str = "",
        format: Annotated[str, Field(description="A3 o A1")] = "A3",
        views: Annotated[list[Literal["top", "bottom", "front", "back", "right", "left", "iso"]] | None, Field(
            description="Solo se servono viste precise. Omesse: una lamiera esce con la vista della faccia principale, tabella fori e "
                        "note; gli altri pezzi con le tre viste in terzo diedro")] = None,
        sections: Annotated[list[dict] | None, Field(
            description="Sezioni [{kind: ordinata|ponte|quota|diametrale, value: numero}]")] = None,
        scale: Annotated[int | None, Field(description="Denominatore di scala; omesso = la più grande che entra")] = None,
        annotate: bool = True,
        bom: bool = True,
        commessa: str = "",
        autore: str = "",
    ) -> list:
        """Dal pezzo alla tavola in un passo: selezione, vista, scala, quote, tabella dei fori, note di lavorazione, distinta e
        anteprima. Non esporta nulla (usa export_sheet dopo l'ok dell'utente). Indica il pezzo con `codice`, `query` o `ids`: la
        risposta elenca i pezzi disegnati, CONTROLLA che siano quelli giusti. Stato BOZZA."""
        res = await _call(nw().quick_sheet, ids, layer, name, titolo, codice_tavola, format, views, sections, scale, annotate, bom,
                          commessa, autore, codice, query)
        png, rep = await _call(nw().preview_sheet, res["sheet_id"])
        pezzi = "; ".join(f"{p['name']} [{p['codice'] or 'senza codice'}]" for p in res["parts"][:8])
        text = (f"Tavola {res['sheet_id']} creata (BOZZA) per: {pezzi}. {res['mode']}, scala {res['scale']} su {res['format']}, "
                f"revisione pezzo {res['revisione_pezzo']}. Fori: {res['holes'] or 'nessuno / non applicabile'}. "
                f"Note: {'; '.join(res['notes']) or 'nessuna'}. Avvisi distinta: {'; '.join(res['bom_warnings']) or 'nessuno'}. "
                f"Da riferire all'utente: {'; '.join(res['warnings']) or 'nulla'}. Mostrala e chiedi se esportare. {BOZZA_NOTE}")
        return [text, Image(data=png, format="png").to_image_content()]

    app_only = {"ui": {"visibility": ["app"]}}

    def _files_label() -> str:
        names = [Path(src.original_path).name for src in nw().project.manifest.sources]
        return ", ".join(names[-2:]) + (f" e altri {len(names) - 2}" if len(names) > 2 else "")

    async def _model_view(selected: list[str], open_layers: list[str] | None, sources: list[str], query: str = "") -> dict:
        """Visualizzatore 3D interattivo (HTML autonomo) con la selezione evidenziata, albero delle spunte e riga di stato.
        `sources`: solo i file importati in questa apertura di Studio (Studio parte sempre vuoto)."""
        objs, key = await _call(nw().model_edges, sources)
        meshes, unshaded = await _call(nw().model_meshes, sources)
        ids = {o["id"] for o in objs}
        sel = [i for i in selected if i in ids]
        mine = nw().scope_objects(sources)
        fid = sorted({o.fidelity.value for o in mine})
        info = f"{len(objs)} oggetti" + (f" · {len(sel)} selezionati" if sel else "") + (f" · fedeltà {', '.join(fid)}" if fid else "") \
            + (f" · {unshaded} senza ombreggiatura (modello grande)" if unshaded else "")
        tree = await _call(nw().selection_tree, sel, open_layers, sources, query)
        return {"viewer": model_viewer_html(objs, sel, key, meshes), "selected": sel, "info": info, "tree": tree["tree"],
                "all": tree["all"], "n_sel": tree["n_sel"], "total": tree["total"]}

    @mcp.tool(annotations=READ_ONLY, app=True)
    @guard
    async def studio() -> ToolResult:
        """Apre Narwhal Studio: area interattiva dove si trascinano i file, si gira il modello col mouse, si selezionano gli
        oggetti, si crea la tavola e la si esporta con conferma. Usalo quando l'utente vuole lavorare sul modello a vista."""
        sid = uuid.uuid4().hex[:12]   # ogni apertura è uno Studio nuovo e vuoto, con la propria memoria
        return ToolResult(content=[_text("Studio aperto, vuoto: l'utente carica il modello trascinandolo nell'area. Dopo ogni "
                                         "sua azione ricevi l'aggiornamento di ciò che ha importato, selezionato o creato. "
                                         f"(Studio {sid}: ricorda il suo contenuto anche se la chat viene chiusa e riaperta.)")],
                          structured_content=views.studio_app({"studio_id": sid}))

    @mcp.tool(meta=app_only, annotations=READ_ONLY)
    @guard
    async def studio_restore(studio_id: str) -> dict:
        """(Interno dell'app Studio) Riapre ciò che quello Studio conteneva: file, selezione, tavole. Vuoto se è nuovo."""
        data = await _call(nw().studio_load, studio_id)
        sources = [x for x in data.get("sources", []) if any(s.id == x for s in nw().project.manifest.sources)]
        empty = {"restored": False, "sources": [], "viewer": "", "info": "", "tree": [], "selected": [], "all": False, "n_sel": 0,
                 "total": 0, "sheets": [], "sheet_id": "", "sheet_info": "", "sheet_viewer": ""}
        if not sources:
            return empty
        view = await _model_view(data.get("selected", []), None, sources)
        sheets = [x for x in data.get("sheets", []) if (nw().project.root / "sheets" / f"{x['id']}.json").is_file()]
        out = {**empty, "restored": True, "sources": sources, "sheets": sheets, **view}
        if sheets:
            last = sheets[-1]
            r = await _call(nw().render_sheet_svg, last["id"])
            out.update(sheet_id=last["id"], sheet_info=last.get("info", ""), sheet_viewer=sheet_viewer_html(r["svg"], last["id"]))
        return out

    @mcp.tool(meta=app_only, annotations=DRAFT)
    @guard
    async def studio_import(files: list[dict], sources: list[str] | None = None, studio_id: str = "") -> dict:
        """(Interno dell'app Studio) Importa i file trascinati o scelti: [{name, data base64}]; `sources` = già in sessione."""
        r = await _call(nw().import_uploads, files)
        ok = [x for x in r["results"] if "error" not in x]
        bad = [f"{x['file']}: {x['error']}" for x in r["results"] if "error" in x]
        msg = f"Importati {len(ok)} file" + (f" · errori: {'; '.join(bad)}" if bad else "")
        if not ok:
            raise ToolError(msg)
        scope = list(dict.fromkeys([*(sources or []), *[x["source_id"] for x in ok if x.get("source_id")]]))
        if studio_id:
            await _call(nw().studio_update, studio_id, sources=scope, selected=[])
        return {"message": msg, "results": r["results"], "sources": scope, **(await _model_view([], None, scope))}

    @mcp.tool(meta=app_only, annotations=READ_ONLY)
    @guard
    async def studio_pick(target: str = "", on: bool | None = None, selected: list[str] | None = None,
                          tree: list[dict] | None = None, sources: list[str] | None = None, query: str = "",
                          studio_id: str = "") -> dict:
        """(Interno dell'app Studio) Spunta o toglie: 'all', 'none', 'L:<gruppo>', 'O:<id>'; con `query` solo filtra l'albero."""
        open_layers = [g.get("path", "") for g in (tree or []) if isinstance(g, dict) and g.get("open")]
        if target.startswith("L:") and target[2:] not in open_layers:
            open_layers.append(target[2:])
        cur = await _call(nw().apply_pick, target, list(selected or []), on, sources or [])
        if studio_id:
            await _call(nw().studio_update, studio_id, selected=cur, sources=sources or [])
        return await _model_view(cur, open_layers, sources or [], query)

    @mcp.tool(meta=app_only, annotations=READ_ONLY)
    @guard
    async def studio_search(query: str = "", selected: list[str] | None = None, tree: list[dict] | None = None,
                            sources: list[str] | None = None) -> dict:
        """(Interno dell'app Studio) Filtra l'albero per layer, nome, codice o tipo (solo albero: il modello non si ricarica)."""
        open_layers = [g.get("path", "") for g in (tree or []) if isinstance(g, dict) and g.get("open")]
        r = await _call(nw().selection_tree, list(selected or []), open_layers, sources or [], query)
        return {"tree": r["tree"], "n_sel": r["n_sel"], "all": r["all"]}

    @mcp.tool(meta=app_only, annotations=DRAFT)
    @guard
    async def studio_sheet(titolo: str = "", format: str = "A3", annotate: bool = True, with_section: bool = False,
                           sec_kind: str = "", sec_value: str = "", selected: list[str] | None = None,
                           sources: list[str] | None = None, studio_id: str = "") -> dict:
        """(Interno dell'app Studio) Crea la tavola (viste standard oppure una sezione) e ne restituisce il visualizzatore."""
        scope_ids = [o.id for o in nw().scope_objects(sources or [])]
        if not (selected or scope_ids):
            raise ToolError("Importa prima un modello")
        sections, views_ = None, None
        if with_section:
            try:
                val = float(sec_value) if str(sec_value).strip() else None
            except ValueError as exc:
                raise ToolError("Il valore della sezione deve essere un numero") from exc
            sections, views_ = [{"kind": sec_kind or "ordinata", "value": val}], []
        res = await _call(nw().quick_sheet, selected or scope_ids, None, None, titolo, "", format, views_, sections, None, annotate, True)
        r = await _call(nw().render_sheet_svg, res["sheet_id"])
        notes = "; ".join(res["notes"] + res["bom_warnings"][:2]) or "nessuna nota"
        info = f"Scala {res['scale']} su {res['format']} · {notes}"
        label_ = f"{titolo or res['sheet_id']} · {res['format']}"
        if studio_id:
            prev = (await _call(nw().studio_load, studio_id)).get("sheets", [])
            await _call(nw().studio_update, studio_id, sheets=[*prev, {"id": res["sheet_id"], "label": label_, "info": info}])
        return {"viewer": sheet_viewer_html(r["svg"], res["sheet_id"]), "svg": r["svg"], "sheet_id": res["sheet_id"],
                "info": info, "label": label_}

    @mcp.tool(meta=app_only, annotations=CREATES)
    @guard
    async def studio_export(sheet_id: str, formats: dict[str, bool] | None = None) -> dict:
        """(Interno dell'app Studio) Scarica la tavola nei formati scelti: file in exports/ del progetto e copia nella
        cartella Download (NARWHAL_DOWNLOADS, predefinita ~/Downloads/Narwhal). Solo dopo il clic dell'utente."""
        fmts = [f for f, on in (formats or {"pdf": True}).items() if on and f in ("pdf", "dxf", "svg", "png", "csv", "xlsx")]
        if not fmts:
            raise ToolError("Scegli almeno un formato")
        r = await _call(nw().export_sheet, sheet_id, fmts, None, False, True)
        d = r["delivered"]
        names = [Path(f).name for f in d["files"]]
        return {"message": f"Scaricati in {d['folder']}: " + ", ".join(names), "folder": d["folder"], "files": names, "result": r}

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def project_status() -> dict:
        """Stato del progetto: sorgenti, oggetti per fedeltà, selezioni, disegni, tavole, revisione corrente."""
        return await _call(nw().project_status)

    # --- Ispezione ----------------------------------------------------------------------------------------------------
    @mcp.tool(annotations=READ_ONLY, app=True)
    @guard
    async def inspect_model() -> ToolResult:
        """Panoramica del modello: layer con conteggi, tipi, chiavi user text presenti, ingombro (mm).

        Nei client con MCP Apps apre anche l'esploratore del modello; il testo contiene gli stessi dati.
        """
        data = await _call(nw().inspect_model)
        return ToolResult(content=[_text(json.dumps(data, ensure_ascii=False))], structured_content=views.model_explorer(data))

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def get_ship_references() -> dict:
        """Griglia ordinate (origine, passo), quote dei ponti e asse longitudinale in uso (config/ship_references.yaml)."""
        r = await _call(nw().references)
        g = r.ordinate
        configured = g.origin is not None and bool(g.spacing_mm)
        return {"source": "ship_references.yaml", "axis": r.axis, "centerline": r.centerline,
                "ordinate": {**g.model_dump(), "configured": configured}, "ponti": r.ponti,
                "example": {"ordinata_100_coord": r.ordinata_to_coord(100)} if configured else None}

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def find_objects(
        layer: Annotated[str | None, Field(description="Sottostringa del percorso layer (case-insensitive)")] = None,
        name: Annotated[str | None, Field(description="Sottostringa del nome oggetto")] = None,
        user_text: Annotated[dict[str, str] | None, Field(description="Chiave -> sottostringa sugli attributi, tutte da rispettare")] = None,
        object_type: Annotated[str | None, Field(description="Brep, Mesh o Curve")] = None,
        ordinata_da: Annotated[float | None, Field(description="Prima ordinata del tratto")] = None,
        ordinata_a: Annotated[float | None, Field(description="Ultima ordinata del tratto")] = None,
        ponte_da: Annotated[int | None, Field(description="Ponte inferiore del tratto")] = None,
        ponte_a: Annotated[int | None, Field(description="Ponte superiore del tratto")] = None,
        bbox: Annotated[list[float] | None, Field(description="[xmin,ymin,zmin,xmax,ymax,zmax] in mm; si interseca con ordinate/ponti")] = None,
        limit: Annotated[int, Field(ge=1, le=1000)] = 200,
    ) -> dict:
        """Cerca oggetti per layer, nome, attributi, tipo, tratto di ordinate/ponti o ingombro. Filtri in AND.

        Ordinate e ponti si ricavano dall'ingombro degli oggetti (funzionano con qualsiasi formato): sono un'approssimazione,
        i candidati vanno confermati con preview_selection.
        """
        return await _call(nw().find_objects, layer=layer, name=name, user_text=user_text, object_type=object_type,
                           ordinata_da=ordinata_da, ordinata_a=ordinata_a, ponte_da=ponte_da, ponte_a=ponte_a, bbox=bbox, limit=limit)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def describe_objects(ids: Ids) -> dict:
        """Dettaglio per oggetto: attributi, scheda parte, facce, solido, volume, area, baricentro e massa (se il materiale ha densità)."""
        return await _call(nw().describe_objects, ids)

    @mcp.tool(annotations=READ_ONLY, app=True)
    @guard
    async def check_conventions() -> ToolResult:
        """Controlla la conformità ai metadati (config://conventions): user text obbligatori, valori non numerici, refusi,
        ordinate invertite, layer fuori struttura, riferimenti nave assenti. Sola lettura."""
        report = await _call(nw().check_conventions)
        from ..services.conventions import ConventionsReport, summary_text

        return ToolResult(content=[_text(summary_text(ConventionsReport(**report)))], structured_content=views.conventions_report(report))

    # --- Selezione ----------------------------------------------------------------------------------------------------
    @mcp.tool(annotations=READ_ONLY, app=True)
    @guard
    async def preview_selection(
        ids: Ids,
        view: Annotated[Literal["iso", "top", "bottom", "front", "back", "right", "left"], Field(description="Vista dell'anteprima")] = "iso",
    ) -> ToolResult:
        """Immagine della selezione (geometria evidenziata) per mostrare cosa verrà usato. Passo FACOLTATIVO: per un pezzo individuato
        con search_parts/codice vai direttamente a quick_sheet. Generata dal core, non dipende da Rhino.

        Nei client con MCP Apps mostra anche la conferma con spunta per candidato (chiama confirm_selection); dopo la conferma
        recupera l'id con list_selections.
        """
        png, details = await _call(nw().preview_selection, ids, view)
        rows = [f"- {o['id']} · {o['layer'] or '(senza layer)'} · {o['name'] or '(senza nome)'} · {o['type']} · "
                f"fedeltà={o['fidelity']} · codice={o['user_text'].get('codice_pezzo', '—')}" for o in details["objects"]]
        text = f"Selezione di {len(rows)} oggetti, vista {view}. Mostrala all'utente (chiedi conferma solo se è ambigua):\n" + "\n".join(rows)
        svg = (await _call(nw().render_objects_svg, None, view, ids))["svg"]   # contesto in grigio, selezione evidenziata
        return ToolResult(content=[_text(text), Image(data=png, format="png").to_image_content()],
                          structured_content=views.selection_confirm(details["objects"], svg, view, _default_label(details["objects"])))

    @mcp.tool(annotations=DRAFT)
    @guard
    async def confirm_selection(
        ids: Ids,
        label: Annotated[str, Field(description="Etichetta breve, es. 'Paratia ord. 112' (vuota = 'Selezione')")] = "Selezione",
        criteria: Annotated[str, Field(description="Come è stata ottenuta (filtri usati): finisce nel cartiglio")] = "",
        keep: Annotated[list[bool] | None, Field(description="Maschera usata dalla vista interattiva: tiene ids[i] solo se keep[i]")] = None,
    ) -> dict:
        """Registra una selezione e ne dà il selection_id richiesto da viste, sezioni e tavole. Nessuna conferma preliminare: chiedi all'utente solo se la scelta degli oggetti è davvero ambigua."""
        return (await _call(nw().confirm_selection, ids, label.strip() or "Selezione", criteria, keep)).model_dump(mode="json")

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def list_selections() -> list[dict]:
        """Selezioni confermate nel progetto (anche dalla vista interattiva), con i selection_id da usare."""
        return [s.model_dump(mode="json") for s in await _call(nw().list_selections)]

    # --- Disegno ------------------------------------------------------------------------------------------------------
    @mcp.tool(annotations=DRAFT)
    @guard
    async def make_section(
        selection_id: SelectionId,
        kind: Annotated[Literal["ordinata", "ponte", "quota", "diametrale"], Field(
            description="ordinata: sezione trasversale; ponte: pianta alla quota del ponte; quota: pianta a Z (mm); diametrale: piano longitudinale")],
        value: Annotated[float | None, Field(description="Numero ordinata, numero ponte o quota Z. Non serve per 'diametrale'")] = None,
        wait: Wait = True,
        ctx: Context = None,
    ) -> dict:
        """Sezione esatta (B-rep/piano, o da mesh con fedeltà dichiarata) della selezione confermata. Le regioni chiuse si retinano
        con annotate_sheet. Operazione lunga su assiemi grandi: gira come job."""
        return await _job("make_section", nw().make_section, ctx, wait, selection_id, kind, value)

    @mcp.tool(annotations=DRAFT)
    @guard
    async def make_view(
        selection_id: SelectionId,
        direction: Annotated[Literal["top", "bottom", "front", "back", "right", "left", "iso"], Field(description="Direzione di vista")] = "top",
        hidden_lines: Annotated[bool, Field(description="Include le linee nascoste (solo B-rep; layer separato)")] = True,
        wait: Wait = True,
        ctx: Context = None,
    ) -> dict:
        """Vista 2D con linee visibili e nascoste (HLR esatto su B-rep; per le mesh spigoli vivi e contorno, senza nascoste)."""
        return await _job("make_view", nw().make_view, ctx, wait, selection_id, direction, hidden_lines)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def list_drawing_items() -> dict:
        """Sezioni, viste e tavole generate nel progetto, per riprendere il lavoro."""
        return await _call(nw().list_drawing_items)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def job_status(job_id: str) -> dict:
        """Stato di un job (queued | running | done | error) con il risultato quando è finito."""
        st = state.jobs.status(job_id)
        if st is None:
            raise ToolError(f"Job sconosciuto: {job_id}")
        return st

    # --- Tavola -------------------------------------------------------------------------------------------------------
    @mcp.tool(annotations=DRAFT)
    @guard
    async def create_sheet(
        selection_id: SelectionId,
        titolo: Annotated[str, Field(min_length=1)],
        codice_tavola: Annotated[str, Field(min_length=1, description="Codice della tavola (usato nel nome file)")],
        format: Annotated[str, Field(description="Formato carta del template, es. A3 o A1")] = "A3",
        commessa: str = "",
        revisione: str = "0",
        autore: str = "",
        template: Annotated[str | None, Field(description="Nome template; predefinito da templates.yaml")] = None,
    ) -> dict:
        """Crea la tavola con cornice e cartiglio compilato (file sorgente, data, criterio, revisione) in stato BOZZA. Per un singolo
        pezzo usa quick_sheet (un solo passo, con tabella fori e note); questo tool serve per tavole composte a mano."""
        sheet = await _call(nw().create_sheet, selection_id, titolo, codice_tavola, format, commessa, revisione, autore, template)
        return {"item_id": sheet.id, "kind": "sheet", "format": sheet.format, "page": sheet.page, "usable": sheet.usable(),
                "fields": sheet.fields, "status": sheet.status, "warnings": nw().sheet_warnings(sheet)}

    @mcp.tool(annotations=DRAFT)
    @guard
    async def place_view(
        sheet_id: SheetId,
        item_id: Annotated[str, Field(description="item_id di una sezione o vista")],
        scale: Annotated[int | None, Field(description="Denominatore di scala (20 = 1:20). Omesso: la più grande che entra. Se quella chiesta non entra si usa la prima più piccola che entra")] = None,
        position: Annotated[list[float] | None, Field(description="Centro [x, y] in mm di carta; omesso = automatico")] = None,
    ) -> dict:
        """Inserisce una sezione/vista nella tavola, con didascalia. La scala è automatica (la più grande che entra); se ne chiedi una
        che non entra usa la successiva che entra e te lo dice. Per un singolo pezzo è più rapido quick_sheet."""
        return await _call(nw().place_view, sheet_id, item_id, scale, position)

    @mcp.tool(annotations=DRAFT)
    @guard
    async def annotate_sheet(
        sheet_id: SheetId,
        rules: Annotated[list[Literal["retini", "etichette", "quote"]], Field(description="Livelli di annotazione")] = ["retini", "etichette", "quote"],  # noqa: B006
        wait: Wait = True,
        ctx: Context = None,
    ) -> dict:
        """Annotazione: retini per materiale, etichette pezzo e quote (ingombro e posizione rispetto a ordinata, ponte, diametrale).

        Nella vista principale di una lamiera quota anche le aperture e richiama raggi e smussi del contorno; nelle sezioni aggiunge
        la catena delle distanze tra i rinforzi tagliati (`stiffeners`). Ciò che non si riesce a quotare finisce in `notes` (e sul
        foglio): riportalo all'utente. Rigenerabile."""
        return await _job("annotate_sheet", nw().annotate_sheet, ctx, wait, sheet_id, rules)

    @mcp.tool(annotations=DRAFT)
    @guard
    async def build_bom(
        selection_id: SelectionId,
        sheet_id: Annotated[str | None, Field(description="Se indicato, la distinta compare sulla tavola")] = None,
    ) -> dict:
        """Distinta dai metadati (codice, descrizione, spessore, materiale, quantità, massa). Dati mancanti: vuoti e segnalati."""
        return await _call(nw().build_bom, selection_id, sheet_id)

    @mcp.tool(annotations=READ_ONLY, output_schema=None)
    @guard
    async def preview_sheet(sheet_id: SheetId) -> list:
        """Immagine della tavola per l'approvazione, prima dell'export."""
        png, rep = await _call(nw().preview_sheet, sheet_id)
        text = (f"Anteprima della tavola {sheet_id} ({rep['status']}). Viste: {', '.join(rep['views']) or 'nessuna'}. Quote create: "
                f"{rep['dimensioned']}; note: {len(rep['notes'])}. Controllala con l'utente prima di export_sheet. {BOZZA_NOTE}")
        return [text, Image(data=png, format="png").to_image_content()]

    # --- Esportazione -------------------------------------------------------------------------------------------------
    @mcp.tool(annotations=CREATES, output_schema=None)
    @guard
    async def export_sheet(
        sheet_id: SheetId,
        formats: Annotated[list[Literal["pdf", "dxf", "svg", "png", "csv", "xlsx", "json"]], Field(min_length=1, description="Tavola: pdf dxf svg png; distinta: csv xlsx json")] = ["pdf"],  # noqa: B006
        folder: Annotated[str | None, Field(description="Nome della sottocartella in exports/ (non un percorso)")] = None,
        overwrite: bool = False,
        deliver: Annotated[bool, Field(description="Copia anche i file in Download › Narwhal (predefinito) e ne riporta il percorso")] = True,
        embed: Annotated[bool, Field(description="Allega il PDF alla risposta come risorsa (se non supera NARWHAL_EMBED_MAX_KB, predefinito 1500)")] = True,
        wait: Wait = True,
        ctx: Context = None,
    ) -> ToolResult:
        """Esporta la tavola (PDF vettoriale, DXF, SVG, PNG) e/o la distinta (CSV, XLSX, JSON) dentro <progetto>/exports/ e in Download › Narwhal.

        Non sovrascrive file esistenti salvo overwrite=true. Chiamalo solo dopo l'approvazione dell'utente. La risposta contiene il
        percorso dei file (`delivered`), un LINK di download locale per ogni file (aprilo/scrivilo all'utente: si scarica con un clic) e il
        PDF allegato come risorsa, se il client lo mostra. Riferisci anche gli eventuali `warnings` (autore/commessa mancanti, note
        diverse dal modello). Output in stato BOZZA."""
        res = await _job("export_sheet", nw().export_sheet, ctx, wait, sheet_id, formats, folder, overwrite, deliver)
        if "files" not in res:   # job in background: nessun file ancora
            return ToolResult(content=[_text(json.dumps(res))], structured_content=res)
        root = nw().project.root
        paths = [Path(f) for f in (res.get("delivered", {}).get("files") or [])] or [root / f for f in res["files"]]
        links = [{"file": p.name, "url": filelink.url_for(p)} for p in paths if p.is_file()]
        res["links"] = links
        lines = [f"Esportato (BOZZA): {', '.join(p.name for p in paths)}."]
        if res.get("delivered"):
            lines.append(f"Copiato in: {res['delivered']['folder']}")
        lines += [f"Scarica {link['file']}: {link['url']}" for link in links]
        if res.get("warnings"):
            lines.append("Da riferire all'utente: " + "; ".join(res["warnings"]))
        lines.append("Il link funziona sul computer dell'utente finché Narwhal è in esecuzione.")
        content: list = [_text("\n".join(lines))]
        limit = int(os.environ.get("NARWHAL_EMBED_MAX_KB", "1500")) * 1024
        for p in paths:
            uri = filelink.url_for(p)
            mime = {"pdf": "application/pdf", "dxf": "image/vnd.dxf", "svg": "image/svg+xml", "png": "image/png"}.get(p.suffix[1:], "application/octet-stream")
            content.append(ResourceLink(type="resource_link", uri=uri, name=p.name, mimeType=mime))
            if embed and p.suffix == ".pdf" and p.stat().st_size <= limit:
                content.append(EmbeddedResource(type="resource", resource=BlobResourceContents(
                    uri=p.resolve().as_uri(), mimeType=mime, blob=base64.b64encode(p.read_bytes()).decode())))
        return ToolResult(content=content, structured_content=res)

    @mcp.tool(annotations=CREATES)
    @guard
    async def export_package(
        selection_id: SelectionId,
        format: Annotated[str, Field(description="Formato carta, es. A3 o A1")] = "A3",
        formats: Annotated[list[Literal["pdf", "dxf", "svg", "png"]], Field(description="Formati della tavola (distinta CSV/XLSX sempre inclusa)")] = ["pdf", "dxf"],  # noqa: B006
        folder: Annotated[str | None, Field(description="Nome della cartella in exports/")] = None,
        template: str | None = None,
        author: str = "",
        commessa: str = "",
        wait: Wait = True,
        ctx: Context = None,
    ) -> dict:
        """Pacchetto di produzione: per ogni pezzo della selezione una cartella con tavola (3 viste con quote d'ingombro, scala
        standard), distinta CSV/XLSX, rapporto di verifica e revisione; manifest con hash. Tutto marcato BOZZA."""
        return await _job("export_package", nw().export_package, ctx, wait, selection_id, format, template, formats, folder, author, commessa)

    @mcp.tool(annotations=CREATES)
    @guard
    async def export_model(
        format: Annotated[Literal["step", "iges", "stl", "obj", "ply", "3mf", "glb", "3dm"], Field(description="Formato del modello: step e iges (forma esatta), stl obj ply 3mf glb (mesh), 3dm (per tornare a Rhino)")],
        selection_id: SelectionId | None = None,
        object_ids: list[str] | None = None,
        folder: str | None = None,
        overwrite: bool = False,
    ) -> dict:
        """Esporta la geometria selezionata come modello in exports/. STEP e IGES conservano la forma esatta dei B-rep; STL, OBJ, PLY, 3MF
        e GLB (glTF binario, in metri) sono mesh; 3DM porta layer, nomi e user text ma i B-rep diventano mesh (per Rhino con forma
        esatta usa STEP). Riferisci le `warnings`."""
        return await _call(nw().export_model, format, selection_id, object_ids, folder, overwrite)

    @mcp.tool(annotations=CREATES)
    @guard
    async def export_cut_file(
        codice: Annotated[str | None, Field(description="Codice pezzo, es. NW80-AL-011")] = None,
        query: Annotated[str | None, Field(description="Descrizione libera, se non c'è il codice")] = None,
        ids: Annotated[list[str] | None, Field(description="Id espliciti, al massimo 10")] = None,
        profilo: Annotated[str, Field(description="Profilo d'officina (layer DXF e kerf)", pattern=r"^[A-Za-z0-9_-]+$")] = "default",
        direzione: Annotated[Literal["lungo", "corto"] | None, Field(description="Direzione di laminazione/pellicola (vedi develop_flat_pattern)")] = None,
        compensa_kerf: Annotated[bool | None, Field(description="Compensa il kerf del profilo; se omesso solo se il profilo lo definisce")] = None,
        folder: Annotated[str | None, Field(description="Nome della sottocartella in exports/ (non un percorso)")] = None,
        overwrite: bool = False,
        deliver: Annotated[bool, Field(description="Copia anche i file in Download › Narwhal e ne riporta il percorso")] = True,
        marcatura: Annotated[bool, Field(description="Aggiunge sul layer di incisione il codice del pezzo e la posizione dei pezzi da saldare sulla lamiera")] = False,
    ) -> dict:
        """Scrive il DXF di taglio (laser/waterjet, mm) di ogni lamiera piana in exports/taglio/ e in Download › Narwhal: contorno e
        aperture sul layer di taglio del profilo, etichetta sul layer NOTE (da non lavorare). Con marcatura=true incide codice e
        tracce dei pezzi che vi si saldano (quelle sulla faccia opposta sono indicate «retro»). Chiedi conferma prima. Se il kerf è già
        compensato dal software della macchina NON compensarlo qui. Riferisci i `warnings` e l'eventuale `skipped`. Stato BOZZA."""
        return await _call(nw().export_cut_file, ids, codice, query, profilo, direzione, compensa_kerf, folder, overwrite, deliver, marcatura)

    # --- Fase 3: officina e progetto --------------------------------------------------------------------------------------
    @mcp.tool(annotations=CREATES)
    @guard
    async def nest_plates(
        ids: Annotated[list[str] | None, Field(description="Id delle lamiere (da find_objects); in alternativa layer o codice")] = None,
        layer: Annotated[str | None, Field(description="Tutte le lamiere di questo layer")] = None,
        codice: Annotated[str | None, Field(description="Un codice pezzo")] = None,
        quantita: Annotated[dict[str, int] | None, Field(description="Quantità per codice pezzo (o id); predefinito 1 per pezzo")] = None,
        foglio_mm: Annotated[list[float] | None, Field(description="[lunghezza, larghezza] del foglio; se omesso dal profilo d'officina")] = None,
        distanza_mm: Annotated[float | None, Field(ge=0, description="Distanza tra i pezzi; se omessa dal profilo (nesting_margin_mm)")] = None,
        margine_bordo_mm: Annotated[float | None, Field(ge=0, description="Margine dal bordo del foglio; se omesso dal profilo")] = None,
        profilo: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")] = "default",
        compensa_kerf: bool | None = None,
        folder: Annotated[str | None, Field(description="Sottocartella in exports/")] = None,
        deliver: bool = True,
    ) -> dict:
        """Nesting delle lamiere piane sui fogli: un gruppo per materiale e spessore, un DXF di taglio per foglio con i pezzi disposti,
        utilizzo del foglio e pezzi che non entrano. Rettangoli d'ingombro (non forma vera); i pezzi con direzione di laminazione non
        si ruotano. Fogli, distanze e margini: chiedili se il profilo d'officina non li ha. Scrive file: chiedi conferma. BOZZA."""
        return await _call(nw().nest_plates, ids, codice, None, layer, quantita, foglio_mm, distanza_mm, margine_bordo_mm, profilo,
                           compensa_kerf, folder, deliver)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def nest_profiles(
        ids: Annotated[list[str] | None, Field(description="Id di tubi e profili")] = None,
        layer: Annotated[str | None, Field(description="Tutti i pezzi di questo layer")] = None,
        codice: str | None = None,
        quantita: Annotated[dict[str, int] | None, Field(description="Quantità per codice pezzo (o id)")] = None,
        barra_mm: Annotated[float | None, Field(gt=0, description="Lunghezza commerciale della barra; se omessa dal profilo")] = None,
        lama_mm: Annotated[float | None, Field(ge=0, description="Spessore del taglio della lama; se omesso dal profilo")] = None,
        profilo: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")] = "default",
    ) -> dict:
        """Distinta di taglio delle barre: tubi (lunghezza sviluppata) e profili (lato lungo) raggruppati per materiale e sezione,
        disposti sulle barre con lo spessore della lama; sfrido per barra e pezzi troppo lunghi. Chiedi barra e lama se mancano. BOZZA."""
        return await _call(nw().nest_profiles, ids, codice, None, layer, quantita, barra_mm, lama_mm, profilo)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def weld_plan(
        ids: Annotated[list[str] | None, Field(description="Id dei pezzi dell'assieme")] = None,
        layer: Annotated[str | None, Field(description="Tutti i pezzi di questo layer")] = None,
        name: Annotated[str | None, Field(description="Filtro per nome")] = None,
        profilo: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")] = "default",
        tolleranza_mm: Annotated[float, Field(gt=0, le=5)] = 0.05,
    ) -> dict:
        """Piano di saldatura proposto dai contatti tra i pezzi: per giunto tipo (a T, testa a testa, sovrapposizione, non piano),
        lunghezza, numero di cordoni, gola (se il profilo ha weld_throat_ratio), posizione; totali per tipo e pezzi non collegati.
        È una proposta in BOZZA, non un WPS: riferisci warnings e giunti da definire."""
        return await _call(nw().weld_plan, ids, None, None, layer, name, profilo, tolleranza_mm)

    @mcp.tool(annotations=CREATES)
    @guard
    async def export_template(
        codice: Annotated[str | None, Field(description="Codice della lamiera di cui fare la dima (sviluppo)")] = None,
        ids: list[str] | None = None,
        item_id: Annotated[str | None, Field(description="In alternativa: una sezione o vista già creata (make_section / make_view)")] = None,
        pagina: Literal["A4", "A3"] = "A4",
        sovrapposizione_mm: Annotated[float, Field(ge=0, le=50)] = 10.0,
        marcatura: Annotated[bool, Field(description="Per una lamiera: traccia anche i pezzi che vi si saldano")] = True,
        profilo: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")] = "default",
        folder: str | None = None,
        deliver: bool = True,
    ) -> dict:
        """Dima in scala 1:1 da stampare su più pagine A4/A3 e incollare: tacche di registro, fascia di sovrapposizione, barra di
        controllo da 100 mm. Ricorda all'utente di stampare al 100% e controllare la barra. Scrive un PDF: chiedi conferma. BOZZA."""
        return await _call(nw().export_template, codice, ids, item_id, pagina, sovrapposizione_mm, marcatura, profilo, folder, deliver)

    @mcp.tool(annotations=DRAFT, output_schema=None)
    @guard
    async def sketch_to_2d(
        nome: Annotated[str, Field(min_length=1, max_length=60, description="Nome del profilo (diventa il layer)")],
        path: Annotated[str | None, Field(description="Immagine sul computer dell'utente (o solo il nome, cercato in Download ecc.)")] = None,
        content: Annotated[str | None, Field(description="In alternativa: l'immagine in base64 (allegati della chat)")] = None,
        filename: str = "schizzo.png",
        larghezza_mm: Annotated[float | None, Field(gt=0, description="Larghezza reale del contorno (la scala); oppure altezza_mm")] = None,
        altezza_mm: Annotated[float | None, Field(gt=0)] = None,
        raddrizza: Annotated[bool, Field(description="Raddrizza i lati quasi orizzontali o verticali")] = True,
        arrotonda_mm: Annotated[float, Field(ge=0, description="Arrotonda le misure a questo passo (0 = no)")] = 1.0,
    ) -> ToolResult:
        """Da uno schizzo a mano (foto o scansione, linee scure su fondo chiaro, ripreso di fronte) a un profilo 2D nel progetto:
        contorno chiuso più grande e fori chiusi al suo interno, cerchi esatti; scritte e quote ignorate. Serve UNA misura reale
        (larghezza o altezza del contorno): chiedila, non stimarla. Mostra all'utente l'anteprima di controllo e le misure, poi
        build_from_spec con outline {kind: 'object', object_id} per il pezzo 3D."""
        res = await _call(nw().sketch_to_2d, nome, path, content, filename, larghezza_mm, altezza_mm, raddrizza, arrotonda_mm)
        png = res.pop("preview_png", None)
        text = (f"Profilo «{nome}»: {res['size_mm'][0]:g} × {res['size_mm'][1]:g} mm, fori: {', '.join(res['holes']) or 'nessuno'}. "
                f"Oggetto {res['object_id']}. Da riferire: " + "; ".join(res["warnings"]))
        content_out: list = [_text(text)]
        if png:
            content_out.append(Image(data=base64.b64decode(png), format="png").to_image_content())
        return ToolResult(content=content_out, structured_content=res)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def hydrostatics(
        ids: Annotated[list[str] | None, Field(description="Id degli oggetti dello scafo (fasciame e coperta, o un solido chiuso)")] = None,
        layer: Annotated[str | None, Field(description="In alternativa: layer dello scafo")] = None,
        name: str | None = None,
        immersione_mm: Annotated[float | None, Field(gt=0, description="Immersione dal punto più basso dello scafo")] = None,
        dislocamento_kg: Annotated[float | None, Field(gt=0, description="In alternativa: dislocamento; se mancano entrambi, la massa del modello")] = None,
        kg_mm: Annotated[float | None, Field(description="Altezza del baricentro sulla chiglia; se omessa, dal modello")] = None,
        tcg_mm: float = 0.0,
        densita_kg_m3: Annotated[float, Field(gt=0, description="1025 mare, 1000 acqua dolce")] = 1025.0,
        angoli: Annotated[list[float] | None, Field(description="Angoli di sbandamento in gradi")] = None,
        stazioni: Annotated[int, Field(ge=11, le=201)] = 41,
    ) -> dict:
        """Idrostatica allo stato diritto (volume, dislocamento, LCB, KB, galleggiamento, LCF, BM, KM, GM, TPC) e curva GZ con
        GZ massimo, angolo di stabilità nulla e aree sotto la curva. Metodo delle sezioni, assetto fisso: valori indicativi di
        progetto, NON una verifica ISO 12217 o di classe. Riferisci ipotesi e warnings (baricentro dal modello, sezioni aperte)."""
        return await _call(nw().hydrostatics, ids, layer, name, immersione_mm, dislocamento_kg, kg_mm, tcg_mm, densita_kg_m3, angoli, stazioni)

    @mcp.tool(annotations=READ_ONLY)
    @guard
    async def load_check(
        codice: Annotated[str | None, Field(description="Codice del pezzo da verificare come trave")] = None,
        ids: list[str] | None = None,
        schema: Literal["mensola_punta", "mensola_uniforme", "appoggiata_centro", "appoggiata_uniforme", "incastrata_centro",
                        "incastrata_uniforme"] = "appoggiata_centro",
        carico_n: Annotated[float | None, Field(gt=0, description="Carico totale in newton (chiedilo: non si assume)")] = None,
        direzione: Literal["x", "y", "z"] = "z",
        lunghezza_mm: Annotated[float | None, Field(gt=0, description="Luce; se omessa il lato lungo del pezzo")] = None,
        fattore_sicurezza: Annotated[float | None, Field(ge=1)] = None,
        saldato: Annotated[bool, Field(description="Usa lo snervamento in zona saldata (alluminio)")] = False,
    ) -> dict:
        """Verifica semplice a flessione di un pezzo come trave: sezione a metà lunghezza, momento, tensione massima, taglio medio,
        freccia, utilizzo rispetto allo snervamento (valori tipici da materials.yaml). Ipotesi dichiarate: niente instabilità, fatica,
        saldature. Controllo di ordine di grandezza in BOZZA, non sostituisce il calcolo di un ingegnere: dillo all'utente."""
        return await _call(nw().load_check, codice, ids, schema, carico_n, direzione, lunghezza_mm, fattore_sicurezza, saldato)

    # --- Dati ---------------------------------------------------------------------------------------------------------
    @mcp.tool(annotations=CREATES)
    @guard
    async def set_part_properties(
        properties: Annotated[dict[str, str] | None, Field(description="Attributi da impostare: materiale, spessore_mm, codice_pezzo, finitura, direzione_laminazione, tolleranze...")] = None,
        status: Annotated[Literal["bozza", "verificato", "approvato"] | None, Field(description="Stato della scheda parte")] = None,
        selection_id: SelectionId | None = None,
        object_ids: list[str] | None = None,
        author: str = "",
        note: str = "",
    ) -> dict:
        """Imposta i dati di produzione di una o più parti. Ogni modifica crea una revisione; il file originale non cambia mai."""
        return await _call(nw().set_part_properties, properties=properties, status=status, object_ids=object_ids,
                           selection_id=selection_id, author=author, note=note)

    @mcp.tool(annotations=CREATES)
    @guard
    async def import_metadata(
        path: Annotated[str, Field(description="JSON {chiave: {attributo: valore}} o CSV con colonna id | name | codice_pezzo")],
        author: str = "",
    ) -> dict:
        """Recupera metadati persi nell'export (layer, user text) da un file JSON o CSV, associandoli per id, nome o codice. Crea una revisione."""
        return await _call(nw().import_metadata, path, author)

    # --- Manutenzione -------------------------------------------------------------------------------------------------
    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True})
    @guard
    async def cleanup(
        scope: Annotated[Literal["tavola", "bozze", "sessione"], Field(description="tavola: una tavola; bozze: tavole mai esportate e viste non usate in tavole esportate (tentativi scartati); sessione: disegni, tavole ed export generati")],
        sheet_id: Annotated[str | None, Field(description="Obbligatorio per scope=tavola")] = None,
    ) -> dict:
        """Rimuove solo ciò che Narwhal ha generato nella cartella progetto (disegni, tavole, export). Sorgenti, oggetti, schede
        parti e revisioni restano. Con scope=sessione chiedi conferma all'utente prima."""
        return await _call(nw().project.cleanup, scope, sheet_id)
