# Guida al primo test in Rhino 8

Per chi ha Rhino 8. Il codice è stato scritto senza Rhino a disposizione: i test automatici passano solo contro
un bridge simulato, quindi **tutto ciò che tocca Rhino è da verificare**. Lo scopo di questo giro è trovare dove si rompe.

## Prerequisiti
- Rhino 8 con licenza, sullo stesso computer del client MCP (Windows o macOS)
- [uv](https://docs.astral.sh/uv/) (installa Python e dipendenze)
- Un file 3DM di prova (meglio uno reale, con layer e user text; va bene anche uno piccolo)
- Opzionale: Claude Desktop (o altro client MCP). Senza client si può comunque provare il bridge da Rhino e il server con `fastmcp dev`.

## Setup
```bash
git clone https://github.com/CalettiGabriele/narwhal-mcp.git
cd narwhal-mcp
uv sync
uv run pytest        # deve dare tutto verde (bridge simulato, senza Rhino)
```

## Avvio del bridge in Rhino
1. Apri il 3DM in Rhino 8.
2. `Tools > Script Editor`, apri `rhino_bridge/bridge_server.py` (Python 3), premi Run.
3. Nella riga di comando di Rhino deve comparire `MCP bridge in ascolto su 127.0.0.1:8765`.
   Se dà errore di import, imposta la variabile d'ambiente `RHINO_TAVOLE_REPO` al percorso della cartella clonata e riavvia Rhino.
4. Dopo ogni modifica ai file del bridge: riavvia l'interprete Python dello Script Editor (i moduli restano in cache).

## Collegare il client
Claude Desktop, `claude_desktop_config.json` (sostituisci il percorso con quello della tua clone):
```json
{
  "mcpServers": {
    "rhino-tavole": {
      "command": "uv",
      "args": ["--directory", "/percorso/di/narwhal-mcp", "run", "rhino-tavole-mcp"]
    }
  }
}
```
Senza client: `uv run fastmcp dev apps src/rhino_tavole_mcp/server.py` apre un inspector in cui chiamare i tool a mano.

## Prima di cominciare: configurazione
`config/ship_references.yaml` contiene **valori di esempio** (passo ordinate 800, ponti a 0/3000/6000). Per testare la ricerca e le
sezioni per ordinata/ponte sostituiscili con quelli reali del modello (coordinate nelle unità del modello, asse longitudinale `x` o `y`).

## Checklist (in ordine; ogni punto dipende dal precedente)
Per ogni punto annota: ok / non funziona + **messaggio di errore completo** (o screenshot). Chiedi al client di chiamare i tool indicati.

| # | Tool | Cosa verificare | Rischio |
|---|------|-----------------|---------|
| 1 | `rhino_status` | versione Rhino, file, unità, tolleranza corretti | basso |
| 2 | `inspect_model` | conteggi layer/tipi/user text plausibili; con MCP Apps si apre l'esploratore | basso |
| 3 | `check_conventions` | report sensato; gli id di esempio esistono in Rhino | basso |
| 4 | `find_objects` (layer, user_text) | trova gli oggetti attesi | basso |
| 5 | `describe_objects` | facce, solido, area, volume, lunghezza | medio |
| 6 | `preview_selection` | immagine con oggetti evidenziati; **la vista attiva e la selezione di Rhino vengono ripristinate** | alto (cattura viewport) |
| 7 | `confirm_selection` (o pulsante nella vista) | restituisce `selection_id`; `list_selections` lo mostra | basso |
| 8 | `make_section` (ordinata e ponte) | curve su layer `MCP::Sezioni::...`, `closed_count` > 0 sulle regioni chiuse | alto |
| 9 | `make_view` (top, front, iso) | curve visibili/nascoste su layer `MCP::Viste::...`, a destra del modello; orientamento giusto | alto (Make2D) |
| 10 | `create_sheet` (A3) | layout con cornice e cartiglio compilato, testi leggibili | alto |
| 11 | `place_view` (scala 1:20) | finestra di dettaglio in scala, mostra solo l'elemento, didascalia | alto |
| 12 | `annotate_sheet` | retini, etichette pezzo, quote; leggi `notes` | alto |
| 13 | `build_bom` con `sheet_id` | distinta nella striscia laterale, avvisi per dati mancanti | medio |
| 14 | `preview_sheet` | immagine del layout | medio |
| 15 | `export_sheet` (pdf, poi dxf) | file creati, PDF vettoriale e in scala | alto (`FilePdf`, comando Export) |
| 16 | `cleanup` (tavola, poi sessione) | rimuove solo layer/layout `MCP::`; il modello originale resta intatto | medio |

## Controlli trasversali
- Il modello originale non deve mai cambiare (confronta layer e oggetti prima/dopo; salva una copia del 3DM prima di iniziare).
- Se Rhino si blocca durante `make_view`/`make_section`: annota il numero di oggetti e il tempo.
- Le scale del layout: misura una quota nota sul PDF stampato a 100% e confrontala con il modello.

## Cosa riportare
Per ogni punto che fallisce: tool chiamato e parametri, messaggio di errore completo, versione esatta di Rhino 8 e sistema operativo,
e (se utile) il 3DM o una versione ridotta. Il piano e i limiti noti sono in [PLAN.md](PLAN.md).
