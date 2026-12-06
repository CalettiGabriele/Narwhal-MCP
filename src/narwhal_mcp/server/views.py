"""MCP App di Narwhal (Prefab). Ogni app è un di più: i tool restituiscono sempre anche testo/immagine per la chat.

- Viste verticali, una per attività, aperte da Claude quando servono: `model_explorer` (cosa c'è nel modello),
  `conventions_report` (metadati da sistemare), `selection_confirm` (conferma degli oggetti da usare).
- `studio_app`: il banco di lavoro dal modello alla tavola esportata. Non ripete le viste verticali.

Stile: tema condiviso (`ui.theme`), che eredita colori, font e chiaro/scuro dell'host. prefab-ui è fissato in
pyproject.toml perché l'API cambia spesso.
"""

from prefab_ui.actions import AppendState, CloseOverlay, OpenFilePicker, RequestDisplayMode, SetState, ShowToast, ToggleState, UpdateContext
from prefab_ui.actions.mcp import CallTool, SendMessage
from prefab_ui.app import PrefabApp
from prefab_ui.components import (
    Accordion,
    AccordionItem,
    Badge,
    Button,
    Checkbox,
    Combobox,
    ComboboxOption,
    Column,
    DataTable,
    DataTableColumn,
    Div,
    DropZone,
    Embed,
    Icon,
    Input,
    Loader,
    Popover,
    Row,
    Select,
    SelectOption,
    Switch,
    Tab,
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
    Tabs,
    Text,
)
from prefab_ui.components.control_flow import Elif, Else, ForEach, If

from .ui.kit import brand_bar, hint, label, sheet
from .ui.theme import NARWHAL_THEME

MAX_CANDIDATES = 200
ACCEPT = ".step,.stp,.igs,.iges,.3dm,.stl,.obj,.ply,.3mf,.gltf,.glb,.dxf,.svg"
ERR = ShowToast("{{ $error }}", variant="error")


def _app(title: str, state: dict, on_mount=None) -> PrefabApp:
    return PrefabApp(title=title, state=state, theme=NARWHAL_THEME, on_mount=on_mount)


def _mm(bbox) -> str:
    return " × ".join(f"{bbox[i + 3] - bbox[i]:,.0f}".replace(",", " ") for i in range(3)) + " mm"


# --- Vista verticale: modello ------------------------------------------------------------------------------------------
def model_explorer(data: dict) -> PrefabApp:
    """Cosa contiene il modello: layer, tipi, chiavi user text (ricerca e ordinamento lato client)."""
    total = max(data["object_count"], 1)
    layers = [{"layer": l["path"], "oggetti": l["objects"]} for l in data["layers"]]
    types = [{"tipo": t, "oggetti": n} for t, n in sorted(data["types"].items(), key=lambda kv: -kv[1])]
    keys = [{"chiave": k, "oggetti": n, "copertura": f"{100 * n / total:.0f}%"}
            for k, n in sorted(data["user_text_keys"].items(), key=lambda kv: -kv[1])]
    bbox = data.get("bbox")
    sub = f"{data['object_count']} oggetti · {len(layers)} layer" + (f" · {_mm(bbox)}" if bbox else "")
    with _app("Narwhal · Modello", {"layers": layers, "types": types, "keys": keys}) as app:
        with Column(gap=3, css_class="p-3"):
            brand_bar("Modello", sub)
            with Tabs(value="layer"):
                with Tab(f"Layer · {len(layers)}", value="layer"):
                    DataTable(columns=[DataTableColumn(key="layer", header="Layer", sortable=True),
                                       DataTableColumn(key="oggetti", header="Oggetti", sortable=True)],
                              rows="{{ layers }}", search=len(layers) > 5, search_placeholder="Filtra layer…",
                              paginated=len(layers) > 8, page_size=8)
                with Tab(f"Tipi · {len(types)}", value="tipi"):
                    DataTable(columns=[DataTableColumn(key="tipo", header="Tipo", sortable=True),
                                       DataTableColumn(key="oggetti", header="Oggetti", sortable=True)], rows="{{ types }}")
                with Tab(f"Attributi · {len(keys)}", value="keys"):
                    hint("Copertura sotto il 100%: l'attributo manca su alcuni oggetti.")
                    DataTable(columns=[DataTableColumn(key="chiave", header="Chiave", sortable=True),
                                       DataTableColumn(key="oggetti", header="Oggetti", sortable=True),
                                       DataTableColumn(key="copertura", header="Copertura", sortable=True)],
                              rows="{{ keys }}", search=len(keys) > 5, paginated=len(keys) > 8, page_size=8)
    return app


# --- Vista verticale: convenzioni --------------------------------------------------------------------------------------
def conventions_report(report: dict) -> PrefabApp:
    """Problemi di metadati raggruppati, con gli id di esempio da copiare."""
    rows = [{"gravità": g["severity"], "problema": g["description"], "oggetti": g["count"],
             "layer": ", ".join(f"{l} ({n})" for l, n in g["layers"].items()), "esempi": ", ".join(g["example_ids"][:5])}
            for g in report["groups"]]
    refs = report["reference_layers"]
    ok = not rows
    sub = f"{report['checked']} pezzi · " + ("tutto in regola" if ok else f"{report['non_conforming']} con problemi")
    with _app("Narwhal · Convenzioni", {"rows": rows}) as app:
        with Column(gap=3, css_class="p-3"):
            brand_bar("Convenzioni", sub)
            with Row(gap=2):
                label("Riferimenti nave")
                for name, present in refs.items():
                    Badge(f"{name}", variant="success" if present else "outline")
            if ok:
                hint("Nessun problema: i metadati rispettano le convenzioni.")
            else:
                DataTable(columns=[DataTableColumn(key="gravità", header="Gravità", sortable=True),
                                   DataTableColumn(key="problema", header="Problema", sortable=True),
                                   DataTableColumn(key="oggetti", header="Oggetti", sortable=True),
                                   DataTableColumn(key="layer", header="Layer", sortable=True),
                                   DataTableColumn(key="esempi", header="Id di esempio", sortable=True)],
                          rows="{{ rows }}", search=len(rows) > 5, search_placeholder="Filtra…", paginated=len(rows) > 8, page_size=8)
    return app


# --- Vista verticale: conferma selezione -------------------------------------------------------------------------------
def selection_confirm(objects: list[dict], svg: str, view: str, default_label: str = "") -> PrefabApp:
    """Quali oggetti verranno usati: anteprima evidenziata, spunta per escludere, una sola azione di conferma."""
    shown = objects[:MAX_CANDIDATES]
    state = {f"sel_{i}": True for i in range(len(shown))}
    state.update({"label": default_label, "criteria": "", "confirmed": False})
    with _app("Narwhal · Selezione", state) as app:
        with Column(gap=3, css_class="p-3"):
            brand_bar("Selezione", f"{len(objects)} oggetti da confermare · vista {view}")
            sheet(svg)
            with Table():
                with TableHeader():
                    with TableRow():
                        for h in ("", "Codice", "Nome", "Layer", "Tipo"):
                            TableHead(h)
                with TableBody():
                    for i, o in enumerate(shown):
                        with TableRow():
                            with TableCell():
                                Checkbox(name=f"sel_{i}", value=True)
                            TableCell(o["user_text"].get("codice_pezzo", "—"))
                            TableCell(o["name"] or "—")
                            TableCell(o["layer"] or "—")
                            TableCell(o["type"])
            if len(objects) > len(shown):
                hint(f"Mostrati i primi {len(shown)}: restringi la ricerca per vederli tutti.")
            with If("!confirmed"):
                with Row(gap=2):
                    Input(name="label", placeholder="Nome della selezione (es. Paratia ord. 112)")
                    Button("Conferma", css_class="nw-primary", on_click=CallTool(
                        "confirm_selection",
                        arguments={"ids": [o["id"] for o in shown], "keep": [f"{{{{ sel_{i} }}}}" for i in range(len(shown))],
                                   "label": "{{ label }}", "criteria": "{{ criteria }}"},
                        on_success=SetState("confirmed", True) | ShowToast("Selezione confermata", variant="success")
                        | SendMessage("Ho confermato la selezione nell'anteprima: procedi (usa list_selections per l'id)."),
                        on_error=ERR))
            with If("confirmed"):
                Badge("Confermata", variant="success")
    return app


# --- Studio ------------------------------------------------------------------------------------------------------------
VIEWER_H = "440px"
FAIL = SetState("busy", False) | ERR
FORMATS = [("pdf", "PDF"), ("dxf", "DXF"), ("svg", "SVG"), ("png", "PNG"), ("xlsx", "Distinta XLSX"), ("csv", "Distinta CSV")]


def _scene_ok():
    """Dopo ogni spunta: visualizzatore, albero, riga di stato aggiornati; Claude informato senza risposta."""
    return (SetState("viewer", "{{ $result.viewer }}") | SetState("info", "{{ $result.info }}")
            | SetState("selected", "{{ $result.selected }}") | SetState("tree", "{{ $result.tree }}")
            | SetState("all", "{{ $result.all }}") | SetState("n_sel", "{{ $result.n_sel }}") | SetState("busy", False) | SetState("canvas", "model")
            | UpdateContext(content="Narwhal Studio: oggetti selezionati {{ $result.selected }}."))


def _pick(target: str, on: str | None = "{{ $event }}") -> list:
    args = {"target": target, "selected": "{{ selected }}", "tree": "{{ tree }}", "sources": "{{ sources }}", "query": "{{ q }}", "studio_id": "{{ studio_id }}"}
    if on is not None:
        args["on"] = on
    return [SetState("busy", True), CallTool("studio_pick", arguments=args, on_success=_scene_ok(), on_error=FAIL)]


def _busy(call: CallTool, *before) -> list:
    return [*before, SetState("busy", True), call]


def _toggle(value: str, text: str):
    """Pulsante di un segmento: evidenziato se attivo."""
    with If(f"canvas == '{value}'"):
        Button(text, variant="ghost", size="xs", css_class="nw-seg-on")
    with Else():
        Button(text, variant="ghost", size="xs", on_click=SetState("canvas", value))


def _viewer(html_key: str):
    with Div(css_class="nw-viewer"):
        Embed(html=f"{{{{ {html_key} }}}}", height=VIEWER_H, sandbox="allow-scripts")


def _check(on, partial, action, label: str):
    """Casella di spunta come icona: piena, parziale o vuota. (Checkbox di Prefab non accetta valori dinamici.)"""
    with If(on):
        Button("", icon="square-check-big", variant="ghost", size="icon-xs", css_class="nw-check nw-check-on",
               aria_label=f"Togli {label}", on_click=action)
    if partial is not None:
        with Elif(partial):
            Button("", icon="square-minus", variant="ghost", size="icon-xs", css_class="nw-check nw-check-on",
                   aria_label=f"Seleziona tutto {label}", on_click=action)
    with Else():
        Button("", icon="square", variant="ghost", size="icon-xs", css_class="nw-check", aria_label=f"Seleziona {label}",
               on_click=action)


def _selection_tree():
    """Progetto > layer (o file) > oggetti: spunte annidate, gruppi richiudibili, lente per cercare."""
    with Div(css_class="nw-tree"):
        with Div(css_class="nw-tree-head"):
            _check("all", "n_sel > 0", _pick("all", "{{ !all }}"), "tutto il progetto")
            Text("Tutto il progetto", css_class="nw-tree-title")
            Text("{{ n_sel }} / {{ objects_total }}", css_class="nw-mono nw-sub")
            Div(css_class="nw-spacer")
            with If("search_open"):
                with Div(css_class="nw-search"):
                    Input(name="q", placeholder="Cerca layer, oggetto o codice…", css_class="nw-search-input",
                          on_change=CallTool("studio_search", arguments={"query": "{{ $event }}", "selected": "{{ selected }}",
                                                                         "tree": "{{ tree }}", "sources": "{{ sources }}"},
                                             on_success=SetState("tree", "{{ $result.tree }}")))
                    Button("", icon="x", variant="ghost", size="icon-xs", aria_label="Chiudi ricerca", on_click=[
                        SetState("q", ""), SetState("search_open", False),
                        CallTool("studio_search", arguments={"query": "", "selected": "{{ selected }}", "tree": "{{ tree }}",
                                                             "sources": "{{ sources }}"},
                                 on_success=SetState("tree", "{{ $result.tree }}"))])
            with Else():
                Button("", icon="search", variant="ghost", size="icon-sm", aria_label="Cerca layer o oggetti",
                       on_click=SetState("search_open", True))
        with ForEach("tree") as (i, g):
            with Div(css_class="nw-tree-row"):
                with If(g.open):
                    Button("", icon="chevron-down", variant="ghost", size="icon-xs", aria_label="Chiudi gruppo",
                           on_click=ToggleState(f"tree.{i}.open"))
                with Else():
                    Button("", icon="chevron-right", variant="ghost", size="icon-xs", aria_label="Apri gruppo",
                           on_click=ToggleState(f"tree.{i}.open"))
                _check(g.checked, g.n_sel > 0, _pick(f"L:{g.path}", None), "il gruppo")
                Text(g.label, css_class="nw-tree-label")
                Text(f"{g.n_sel}/{g.count}", css_class="nw-mono nw-sub")
            with If(g.open):
                with ForEach(f"tree.{i}.items") as it:
                    with Div(css_class="nw-tree-row nw-tree-leaf"):
                        _check(it.checked, None, _pick(f"O:{it.id}", None), "l'oggetto")
                        Text(it.name, css_class="nw-tree-label")
                        Text(it.code, css_class="nw-mono nw-sub")
                        Div(css_class="nw-spacer")
                        Text(it.type, css_class="nw-sub")


def _sheet_popover(sheet_args: dict, sheet_done):
    with Popover(title="Nuova tavola", description="Dagli oggetti spuntati (o da tutto il progetto)", side="top"):
        Button("", icon="file-plus", variant="ghost", size="icon-sm", aria_label="Crea tavola")
        with Column(gap=2):
            Input(name="titolo", placeholder="Titolo (es. Paratia ordinata 112)")
            with Select(name="format", value="A3"):
                SelectOption("Formato A3", value="A3")
                SelectOption("Formato A1", value="A1")
            Switch(name="annotate", value=True, label="Retini e quote")
            Switch(name="with_section", value=False, label="Sezione invece delle viste")
            with If("with_section"):
                with Row(gap=2):
                    with Select(name="sec_kind", value="ordinata"):
                        for k, t in (("ordinata", "Ordinata"), ("ponte", "Ponte"), ("quota", "Quota Z"), ("diametrale", "Diametrale")):
                            SelectOption(t, value=k)
                    Input(name="sec_value", placeholder="Valore", input_type="number")
            Button("Crea tavola", css_class="nw-primary",
                   on_click=_busy(CallTool("studio_sheet", arguments=sheet_args, on_success=sheet_done | CloseOverlay(), on_error=FAIL)))


def _download_popover():
    with Popover(title="Scarica", description="Scegli la tavola e i formati", side="top"):
        Button("", icon="download", size="icon-sm", css_class="nw-primary", aria_label="Scarica")
        with Column(gap=2):
            with If("sheets.length"):
                with Select(name="dl_sheet", placeholder="Tavola"):
                    with ForEach("sheets") as sh:
                        SelectOption(sh.label, value=sh.id)
                with Div(css_class="nw-formats"):
                    for k, t in FORMATS:
                        Checkbox(name=f"fmt_{k}", value=k == "pdf", label=t)
                Button("Scarica", icon="download", css_class="nw-primary", on_click=_busy(CallTool(
                    "studio_export", arguments={"sheet_id": "{{ dl_sheet }}", "formats": {k: f"{{{{ fmt_{k} }}}}" for k, _ in FORMATS}},
                    on_success=SetState("busy", False) | ShowToast("{{ $result.message }}", variant="success") | CloseOverlay()
                    | UpdateContext(content="Narwhal Studio: scaricata la tavola {{ dl_sheet }} ({{ $result.message }})."),
                    on_error=FAIL)))
                hint("I file vanno nella cartella Download › Narwhal e restano anche nel progetto.")
            with Else():
                hint("Non ci sono ancora tavole: creane una con l'icona accanto.")


def studio_app(init: dict) -> PrefabApp:
    """Banco di lavoro: area di disegno interattiva (modello 3D o tavola), barra di icone (tavola, scarica) e albero di
    selezione con spunte. Girare e ingrandire avvengono nel browser; le azioni sui dati informano anche Claude."""
    state = {
        "studio_id": init.get("studio_id", ""), "has_model": False, "viewer": "", "info": "", "tree": [], "sources": [],
        "selected": [], "all": False, "n_sel": 0, "objects_total": 0,
        "canvas": "model", "busy": False, "fs": False, "q": "", "search_open": False,
        "sheet_viewer": "", "sheet_id": "", "sheet_info": "", "sheets": [], "dl_sheet": "",
        "titolo": "", "format": "A3", "annotate": True, "with_section": False, "sec_kind": "ordinata", "sec_value": "",
        **{f"fmt_{k}": k == "pdf" for k, _ in FORMATS},
    }
    imported = CallTool(
        "studio_import", arguments={"files": "{{ $event }}", "sources": "{{ sources }}", "studio_id": "{{ studio_id }}"},
        on_success=SetState("viewer", "{{ $result.viewer }}") | SetState("sources", "{{ $result.sources }}")
        | SetState("info", "{{ $result.info }}") | SetState("tree", "{{ $result.tree }}") | SetState("q", "")
        | SetState("selected", []) | SetState("all", False) | SetState("n_sel", 0)
        | SetState("objects_total", "{{ $result.total }}") | SetState("has_model", True) | SetState("canvas", "model")
        | SetState("busy", False) | ShowToast("{{ $result.message }}", variant="success")
        | UpdateContext(content="Narwhal Studio: l'utente ha importato dei file ({{ $result.message }}); oggetti in Studio: "
                                              "{{ $result.total }}, sorgenti {{ $result.sources }}."),
        on_error=FAIL)
    sheet_args = {"selected": "{{ selected }}", "titolo": "{{ titolo }}", "format": "{{ format }}",
                  "annotate": "{{ annotate }}", "with_section": "{{ with_section }}", "sec_kind": "{{ sec_kind }}",
                  "sec_value": "{{ sec_value }}", "sources": "{{ sources }}", "studio_id": "{{ studio_id }}"}
    sheet_done = (SetState("sheet_viewer", "{{ $result.viewer }}") | SetState("sheet_id", "{{ $result.sheet_id }}")
                  | SetState("sheet_info", "{{ $result.info }}")
                  | AppendState("sheets", {"id": "{{ $result.sheet_id }}", "label": "{{ $result.label }}"})
                  | SetState("dl_sheet", "{{ $result.sheet_id }}") | SetState("canvas", "sheet") | SetState("busy", False)
                  | ShowToast("Tavola pronta", variant="success")
                  | UpdateContext(content="Narwhal Studio: creata la tavola {{ $result.sheet_id }} ({{ $result.info }}). "
                                          "Non ancora scaricata."))

    # Alla riapertura (anche giorni dopo, o tornando a una chat) ricarica ciò che quello Studio conteneva.
    restore = CallTool(
        "studio_restore", arguments={"studio_id": "{{ studio_id }}"},
        on_success=(SetState("has_model", "{{ $result.restored }}") | SetState("sources", "{{ $result.sources }}")
                    | SetState("viewer", "{{ $result.viewer }}") | SetState("info", "{{ $result.info }}")
                    | SetState("tree", "{{ $result.tree }}") | SetState("selected", "{{ $result.selected }}")
                    | SetState("all", "{{ $result.all }}") | SetState("n_sel", "{{ $result.n_sel }}")
                    | SetState("objects_total", "{{ $result.total }}") | SetState("sheets", "{{ $result.sheets }}")
                    | SetState("sheet_id", "{{ $result.sheet_id }}") | SetState("sheet_info", "{{ $result.sheet_info }}")
                    | SetState("sheet_viewer", "{{ $result.sheet_viewer }}") | SetState("dl_sheet", "{{ $result.sheet_id }}")))
    with _app("Narwhal Studio", state, on_mount=restore if state["studio_id"] else None) as app:
        with Column(gap=3, css_class="p-3"):
            with brand_bar("Studio"):
                Button("", icon="upload", variant="ghost", size="icon-sm", aria_label="Importa un modello",
                       on_click=OpenFilePicker(accept=ACCEPT, multiple=True, on_success=SetState("busy", True) | imported, on_error=ERR))
                with If("fs"):
                    Button("", icon="minimize-2", variant="ghost", size="icon-sm", aria_label="Riduci",
                           on_click=RequestDisplayMode("inline") | SetState("fs", False))
                with Else():
                    Button("", icon="maximize-2", variant="ghost", size="icon-sm", aria_label="Schermo intero",
                           on_click=RequestDisplayMode("fullscreen") | SetState("fs", True))

            # --- nessun modello: tutto è una zona di trascinamento
            with If("!has_model"):
                DropZone(name="files", icon="box", label="Trascina qui il modello 3D",
                         description="STEP (consigliato), 3DM, STL, OBJ o DXF · il file originale non viene modificato",
                         accept=ACCEPT, multiple=True, css_class="nw-drop", on_change=SetState("busy", True) | imported)
                hint("Oppure scrivi in chat, per esempio: «importa paratia.step e fai la tavola».")

            with If("has_model"):
                with Div(css_class="nw-bar"):
                    with Div(css_class="nw-seg"):
                        _toggle("model", "Modello")
                        _toggle("sheet", "Tavola")
                    Div(css_class="nw-spacer")
                    with If("busy"):
                        Loader(variant="dots", size="sm")
                with If("canvas == 'model'"):
                    _viewer("viewer")
                with If("canvas == 'sheet' && sheet_viewer"):
                    _viewer("sheet_viewer")
                with If("canvas == 'sheet' && !sheet_viewer"):
                    with Div(css_class="nw-sheet nw-sheet-empty"):
                        hint("Ancora nessuna tavola: creala con l'icona qui sotto.")
                # --- riga sotto il disegno: stato a sinistra, azioni a destra
                with Div(css_class="nw-bar"):
                    Text("{{ canvas == 'model' ? info : sheet_info }}", css_class="nw-mono nw-sub")
                    Div(css_class="nw-spacer")
                    _sheet_popover(sheet_args, sheet_done)
                    _download_popover()
                _selection_tree()
    return app
