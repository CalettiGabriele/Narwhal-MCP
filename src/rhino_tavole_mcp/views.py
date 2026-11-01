"""Viste interattive (MCP Apps, Prefab). Ogni vista è un di più: i tool restituiscono sempre anche testo/immagine.

prefab-ui è fissato in pyproject.toml: l'API cambia spesso.
"""

from prefab_ui.actions import SetState, ShowToast
from prefab_ui.actions.mcp import CallTool, SendMessage
from prefab_ui.app import PrefabApp
from prefab_ui.components import (
    Badge,
    Button,
    Card,
    CardContent,
    CardHeader,
    CardTitle,
    Checkbox,
    Column,
    DataTable,
    DataTableColumn,
    Grid,
    Heading,
    Image,
    Input,
    Metric,
    Muted,
    Row,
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
from prefab_ui.components.control_flow import If

MAX_CANDIDATES = 200


def model_explorer(data: dict) -> PrefabApp:
    """Esploratore del modello: layer, tipi, chiavi user text (ricerca e filtro lato client)."""
    total = max(data["object_count"], 1)
    layers = [{"path": l["path"], "objects": l["objects"]} for l in data["layers"]]
    types = [{"tipo": t, "oggetti": n} for t, n in sorted(data["types"].items(), key=lambda kv: -kv[1])]
    keys = [
        {"chiave": k, "oggetti": n, "copertura": f"{100 * n / total:.0f}%", "completa": n >= data["object_count"]}
        for k, n in sorted(data["user_text_keys"].items(), key=lambda kv: -kv[1])
    ]
    bbox = data.get("bbox")
    with PrefabApp(state={"layers": layers, "types": types, "keys": keys}) as app:
        with Column(gap=4, css_class="p-4"):
            Heading("Modello aperto", level=2)
            with Grid(columns=3, gap=3):
                Metric(label="Oggetti", value=str(data["object_count"]))
                Metric(label="Layer", value=str(len(layers)))
                Metric(label="Chiavi user text", value=str(len(keys)))
            if bbox:
                Muted("Ingombro: " + " × ".join(f"{bbox[i + 3] - bbox[i]:,.0f}" for i in range(3)) + " (unità modello)")
            with Tabs(value="layer"):
                with Tab("Layer", value="layer"):
                    DataTable(
                        columns=[DataTableColumn(key="path", header="Layer", sortable=True),
                                 DataTableColumn(key="objects", header="Oggetti", sortable=True)],
                        rows="{{ layers }}", search=True, search_placeholder="Filtra layer…", paginated=True,
                    )
                with Tab("Tipi", value="tipi"):
                    DataTable(
                        columns=[DataTableColumn(key="tipo", header="Tipo", sortable=True),
                                 DataTableColumn(key="oggetti", header="Oggetti", sortable=True)],
                        rows="{{ types }}",
                    )
                with Tab("User text", value="keys"):
                    Muted("Una chiave presente su meno oggetti del totale indica metadati incompleti.")
                    DataTable(
                        columns=[DataTableColumn(key="chiave", header="Chiave", sortable=True),
                                 DataTableColumn(key="oggetti", header="Oggetti", sortable=True),
                                 DataTableColumn(key="copertura", header="Copertura")],
                        rows="{{ keys }}", search=True,
                    )
    return app


def conventions_report(report: dict) -> PrefabApp:
    """Report convenzioni: problemi raggruppati, filtro per testo, id di esempio da copiare."""
    rows = [
        {
            "gravita": g["severity"],
            "problema": g["description"],
            "oggetti": g["count"],
            "layer": ", ".join(f"{l} ({n})" for l, n in g["layers"].items()),
            "id_esempio": ", ".join(g["example_ids"][:5]),
        }
        for g in report["groups"]
    ]
    errors = sum(1 for g in report["groups"] if g["severity"] == "errore")
    refs = report["reference_layers"]
    with PrefabApp(state={"rows": rows}) as app:
        with Column(gap=4, css_class="p-4"):
            Heading("Conformità ai metadati", level=2)
            with Grid(columns=3, gap=3):
                Metric(label="Pezzi controllati", value=str(report["checked"]))
                Metric(label="Con problemi", value=str(report["non_conforming"]))
                Metric(label="Tipi di errore", value=str(errors))
            with Row(gap=2):
                for name, ok in refs.items():
                    Badge(f"{name}: {'presenti' if ok else 'assenti'}", variant="success" if ok else "destructive")
            if not rows:
                Text("Nessun problema trovato.")
            else:
                Muted("Seleziona il testo di una cella (id) per copiarlo; filtra per problema o layer.")
                DataTable(
                    columns=[DataTableColumn(key="gravita", header="Gravità", sortable=True),
                             DataTableColumn(key="problema", header="Problema", sortable=True),
                             DataTableColumn(key="oggetti", header="Oggetti", sortable=True),
                             DataTableColumn(key="layer", header="Layer coinvolti"),
                             DataTableColumn(key="id_esempio", header="Id di esempio")],
                    rows="{{ rows }}", search=True, search_placeholder="Filtra…", paginated=True,
                )
    return app


def selection_confirm(objects: list[dict], png_base64: str, view: str, default_label: str = "") -> PrefabApp:
    """Conferma selezione: immagine + candidati con spunta; Conferma chiama il tool confirm_selection."""
    shown = objects[:MAX_CANDIDATES]
    state = {f"sel_{i}": True for i in range(len(shown))}
    state.update({"label": default_label, "criteria": "selezione da anteprima"})
    with PrefabApp(state=state) as app:
        with Column(gap=4, css_class="p-4"):
            Heading("Conferma la selezione", level=2)
            Muted(f"{len(objects)} oggetti evidenziati, vista {view}. Togli la spunta a quelli da escludere.")
            Image(src=f"data:image/png;base64,{png_base64}", alt="Selezione evidenziata", width="100%")
            with Table():
                with TableHeader():
                    with TableRow():
                        for h in ("", "Codice", "Layer", "Nome", "Tipo"):
                            TableHead(h)
                with TableBody():
                    for i, o in enumerate(shown):
                        with TableRow():
                            with TableCell():
                                Checkbox(name=f"sel_{i}", value=True)
                            TableCell(o["user_text"].get("codice_pezzo", "—"))
                            TableCell(o["layer"])
                            TableCell(o["name"] or "—")
                            TableCell(o["type"])
            if len(objects) > len(shown):
                Muted(f"Mostrati i primi {len(shown)}: restringi la ricerca per vederli tutti.")
            Input(name="label", placeholder="Etichetta della selezione")
            Button(
                "Conferma selezione",
                on_click=CallTool(
                    "confirm_selection",
                    arguments={
                        "ids": [o["id"] for o in shown],
                        "keep": [f"{{{{ sel_{i} }}}}" for i in range(len(shown))],
                        "label": "{{ label }}",
                        "criteria": "{{ criteria }}",
                    },
                    on_success=SetState("confirmed", True)
                    | ShowToast("Selezione confermata", variant="success")
                    | SendMessage("Ho confermato la selezione dall'anteprima: procedi (usa list_selections per l'id)."),
                    on_error=ShowToast("{{ $error }}", variant="error"),
                ),
            )
            with If("confirmed"):
                Badge("Confermata", variant="success")
    return app
