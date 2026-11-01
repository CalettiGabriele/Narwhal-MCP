# rhino-tavole-mcp

Server MCP (FastMCP, stdio) che legge un modello Rhino 8 tramite un bridge locale e, nelle fasi
successive, produce tavole di produzione. Piano e stato: [PLAN.md](PLAN.md).

Per provare il codice in Rhino vedi [TESTING.md](TESTING.md).

Stato attuale (fasi 1 e 2 in parte): `rhino_status`, `inspect_model`, `get_ship_references`, `find_objects` (anche per ordinate/ponti), `describe_objects`, `preview_selection`, `confirm_selection`, `make_section`, `make_view`, `list_drawing_items`, `check_conventions`, `list_selections`, `create_sheet`, `place_view`, `annotate_sheet`, `build_bom`, `preview_sheet`, `export_sheet`, `cleanup`, prompts `tavola_da_descrizione`, `sezione_ordinata`, `verifica_modello`, resources `config://*` e `rhino://ship/references`.

**Prima dell'uso reale** compila `config/ship_references.yaml`: i valori attuali sono un esempio. La ricerca per ordinate/ponti usa l'ingombro degli oggetti, non i user text.

## Setup

```bash
uv sync
uv run pytest
```

## Primo test senza Rhino (bridge simulato)

```bash
uv run python -m tests.fake_bridge
```

In un altro terminale, apri l'inspector del server:

```bash
uv run fastmcp dev src/rhino_tavole_mcp/server.py
```

## Primo test con Rhino 8

1. Apri un 3DM in Rhino 8.
2. Menu `Tools > Script Editor`, apri `rhino_bridge/bridge_server.py`, premi Run.
   Nella riga di comando di Rhino compare `MCP bridge in ascolto su 127.0.0.1:8765`.
   Se lo script non trova il pacchetto, imposta `RHINO_TAVOLE_REPO` al percorso di questo repo.
3. Dal client: `rhino_status`, `inspect_model`, `find_objects` (es. `layer="Paratie"`), poi `preview_selection` sugli id trovati (cambia e ripristina la vista attiva di Rhino) e `confirm_selection`.

Il bridge esegue solo comandi registrati in `rhino_bridge/commands/`, tutti in sola lettura in questa fase.
Il bridge è in sola lettura sul modello originale; sezioni e viste scrivono solo su layer `MCP::` (e chiavi `MCP::` nelle document strings). Sezioni e viste girano come job (`job_id` + `job_status`); il server attende e segnala il progresso.
Dopo aver modificato i file del bridge, riavvia l'interprete Python dello Script Editor (i moduli restano in cache). Rieseguire lo script riavvia il bridge; porta configurabile con `RHINO_BRIDGE_PORT`.

## Flusso di una tavola (quando il bridge è provato)

`find_objects` → `preview_selection` → utente conferma → `confirm_selection` → `make_section` / `make_view` →
`create_sheet` → `place_view` (scala 1:10/20/25/50) → `annotate_sheet` → `build_bom` (con `sheet_id`) →
`preview_sheet` → utente approva → `export_sheet` (PDF, DXF). `cleanup` rimuove solo i layer `MCP::` e i layout creati.
Layout, cartiglio e regole di annotazione si configurano in `config/templates.yaml` e `config/annotation_rules.yaml`
(valori attuali = esempio). `annotate_sheet` applica anche quote d'ingombro e di posizione (ordinata inferiore, ponte sottostante, diametrale); quote di dettaglio e saldature non ci sono. La revisione umana in Rhino è obbligatoria.

`inspect_model`, `check_conventions` e `preview_selection` aprono viste interattive (MCP Apps) nei client che le supportano: provale con `uv run fastmcp dev apps src/rhino_tavole_mcp/server.py`. Il testo restituito resta la fonte per gli altri client.

## Collegare Claude Desktop

In `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "rhino-tavole": {
      "command": "uv",
      "args": ["--directory", "/Users/gabrielecalettti/Desktop/Personal/rhino-to-2d", "run", "rhino-tavole-mcp"]
    }
  }
}
```
