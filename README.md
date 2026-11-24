# Narwhal MCP

Server MCP per **progettare e produrre pezzi meccanici**, con focus navale e nautico. Dal modello 3D alla tavola di produzione:
sezioni e viste in scala, retini, quote, etichette, distinta, PDF/DXF e pacchetto di produzione. **Funziona senza Rhino**, su
Windows, macOS e Linux (x86 e ARM). Piano di lavoro: [PLAN.md](PLAN.md) · architettura: [docs/architettura.md](docs/architettura.md).

> Ogni output di produzione esce come **BOZZA** (cartiglio, footer, rapporti) finché una persona non lo verifica e lo approva.
> Le verifiche sono controlli a regole con ipotesi esplicite, non approvazioni.

## Installazione

Serve [uv](https://docs.astral.sh/uv/) (installa lui Python e le dipendenze, circa 320 MB).

```bash
uvx --from git+https://github.com/CalettiGabriele/narwhal-mcp narwhal-mcp
```

Oppure da una copia locale (anche scaricata come zip):

```bash
uv sync
uv run narwhal-mcp
```

### Collegare Claude Desktop
`claude_desktop_config.json` (Settings → Developer → Edit Config). Sostituisci il percorso con quello della cartella che contiene
`pyproject.toml`. Su Windows raddoppia le barre (`\\`) o usa `/`, e metti il percorso completo di `uv.exe` (`where.exe uv`).

```json
{
  "mcpServers": {
    "narwhal": {
      "command": "uv",
      "args": ["--directory", "/percorso/di/narwhal-mcp", "run", "narwhal-mcp"]
    }
  }
}
```

Le configurazioni della prima versione (`rhino-tavole-mcp`, `python -m rhino_tavole_mcp.server`) continuano a funzionare.
Esegui prima `uv sync` nella cartella: il primo avvio scarica le dipendenze e altrimenti può andare in timeout.

## Come si usa

1. `engine_status`, `open_project`, `import_model` (consigliato **STEP**; anche 3DM, STL, OBJ, DXF).
2. `find_objects` → `preview_selection` → l'utente conferma → `confirm_selection`.
3. `make_section` / `make_view` → `create_sheet` → `place_view` → `annotate_sheet` → `build_bom`.
4. `preview_sheet` → l'utente approva → `export_sheet` (PDF, DXF, SVG, PNG, CSV, XLSX, JSON) oppure `export_package`.

I prompt `tavola_da_descrizione`, `sezione_ordinata`, `verifica_modello` e `pacchetto_di_produzione` guidano il flusso; le regole
di lavoro stanno nelle [skill](skills/).

### Formati

| Ingresso | Stato | Note |
|---|---|---|
| STEP (.step .stp) | P1 | B-rep esatto, assiemi (percorso assieme → layer), nomi |
| Rhino (.3dm) | P1, «al meglio possibile» | B-rep convertito con controllo; se fallisce mesh memorizzata nel file; altrimenti STEP |
| STL, OBJ | P1 | mesh (fedeltà `mesh`) |
| DXF | P1 | curve 2D per layer |
| IGES, 3MF/PLY/glTF, SVG, schizzi, DWG | Fasi 2-3 | DWG solo con convertitore esterno opzionale |

Uscite: PDF vettoriale, DXF, SVG, PNG, CSV, XLSX, JSON (P1); modello STEP, STL, OBJ con `export_model`. Metadati persi in export
(layer, user text): sidecar `<file>.narwhal.json`, `import_metadata` (JSON/CSV) o `set_part_properties`.

### Percorsi rapidi e Studio
- **`studio`**: banco di lavoro dentro la chat (MCP App), su una sola schermata. In alto l'area di disegno (modello o
  tavola): si gira, si sposta e si ingrandisce col mouse o col trackpad (trascina per ruotare; Maiusc, tasto destro o due
  dita per spostare; rotella o pizzico per lo zoom; doppio clic per inquadrare), senza chiamare il server. Sotto, a destra,
  due icone: «nuova tavola» (titolo, formato, retini e quote, sezione) e «scarica» (scegli tavola e formati: PDF, DXF, SVG,
  PNG, distinta XLSX/CSV; i file vanno in Download › Narwhal, o in `NARWHAL_DOWNLOADS`, e restano nel progetto). In basso
  l'albero di selezione: progetto › layer (o file) › oggetti, con spunte annidate, gruppi richiudibili e una lente che si espande
  per cercare tra layer e oggetti. Studio si apre sempre vuoto: mostra solo i file caricati in quell'apertura.
  Ogni azione che cambia i dati aggiorna anche ciò che Claude sa: puoi continuare scrivendo in chat.
- **Viste verticali**, aperte da Claude quando servono e senza sovrapporsi a Studio: `inspect_model` (cosa c'è nel modello),
  `check_conventions` (metadati da sistemare), `preview_selection` (conferma degli oggetti da usare).
- **Aspetto**: le app prendono font, colori e tema chiaro/scuro dall'host (Claude Desktop, Codex); l'identità Narwhal è il
  marchio (narvalo), un solo accento arancione e il foglio tecnico. Marchio e colori in [docs/brand](docs/brand/README.md).
- **`analyze_model`**: import, panoramica e controllo convenzioni in un solo passo. **`quick_sheet`**: dal modello alla tavola con
  anteprima in un passo, senza conferme intermedie; non esporta nulla.
- **File senza percorso**: `import_model` accetta anche solo il nome (cercato in `<NARWHAL_HOME>/inbox`, Download, Desktop,
  Documenti); `import_model_content` riceve il contenuto (anche a pezzi); `list_inbox` mostra la inbox.
- **Consensi**: import, selezione, sezioni, viste, tavola e distinta sono lavoro di bozza (solo nella cartella progetto) e sono
  dichiarati senza consenso. Chiedono consenso solo `export_*`, `set_part_properties`, `import_metadata` e `cleanup`.
  Se il client chiede comunque conferma, scegli «Sempre consenti» per `narwhal` nelle impostazioni del connettore.

### Dal pezzo al PDF per l'officina
`search_parts` (ricerca libera con motivazione) → `verify_part` (spessore dichiarato e reale, fori troppo vicini al bordo, massa,
dati mancanti) → `quick_sheet` con `codice`/`query` (una lamiera esce con la **vista della faccia principale**, **tabella dei fori
e delle aperture** con le quote dall'angolo, **note di lavorazione**, distinta e scala massima; gli altri pezzi con le tre viste in
terzo diedro, allineate) → `export_sheet`, che copia il PDF anche in **Download › Narwhal** e ne riporta il percorso. La
revisione nel cartiglio è quella del pezzo; autore e commessa si impostano una volta (`set_sheet_defaults`). Insieme al
percorso, `export_sheet` restituisce un **link di download locale** per ogni file (solo `127.0.0.1`, con token casuale, solo i file esportati,
attivo finché il server è acceso) e il **PDF allegato alla risposta** come risorsa (fino a `NARWHAL_EMBED_MAX_KB`, predefinito 1500; `embed=false`
per non allegarlo). Se il client non mostra le risorse allegate, restano il link e il percorso. Le tavole di
tentativi scartati si tolgono con `cleanup(scope="bozze")`.

### Catalogo dei tool
Ricerca e controllo: `search_parts`, `verify_part`, `set_sheet_defaults` · Progetto: `engine_status` (alias `rhino_status`), `open_project`, `import_model`, `project_status` · Ispezione: `inspect_model`,
`get_ship_references`, `find_objects`, `describe_objects`, `check_conventions` · Selezione: `preview_selection`,
`confirm_selection`, `list_selections` · Disegno: `make_section`, `make_view`, `list_drawing_items`, `job_status` · Tavola:
`create_sheet`, `place_view`, `annotate_sheet`, `build_bom`, `preview_sheet` · Esportazione: `export_sheet`, `export_package`,
`export_model` · Dati: `set_part_properties`, `import_metadata` · Manutenzione: `cleanup`.

## Caso di prova realistico
`samples/veliero_8m_nw80.3dm`: cabinato a vela in alluminio da 8 m («NW 80», progetto fittizio costruito da zero): 51 solidi in
31 layer `zona::sistema::tipo` (fasciame a lamiere piane multi-chine, specchio e prua, paratie con porte e scoli, ordinate ad
anello, paramezzale, longitudinali, coperta con aperture, tuga, supporti motore, piede d'albero, landre, timone, deriva e
piastra di fissaggio), ciascuno con codice pezzo, spessore, materiale, ordinate e note di lavorazione. Si rigenera con
`uv run python samples/make_veliero.py`. Non è un progetto reale di cantiere: non esistono file di questo tipo liberi.

## Dove vanno i dati
Tutto sta in una cartella progetto (predefinita `<NARWHAL_HOME>/projects/default`; `NARWHAL_HOME` o la cartella dati dell'utente):
sorgenti immutabili con hash, oggetti normalizzati in mm, schede parti, revisioni, disegni, tavole, export. Le scritture non escono
mai da lì. Configurazione: `config/*.yaml` (template, regole di annotazione, riferimenti nave, convenzioni, materiali); la cartella
`config/` del progetto o `NARWHAL_CONFIG` hanno la precedenza sui valori predefiniti. **I valori attuali sono di esempio.**

## Limiti noti
- Quote: ingombro e posizione rispetto a ordinata/ponte/diametrale (sezioni); sulla vista principale di una lamiera anche tabella di
  fori e aperture (cerchi, rettangoli, asole). Tacche sul bordo, forme libere, saldature e sviluppi non sono quotati.
- Retini ed etichette solo sulle sezioni. Le mesh non hanno linee nascoste; sezioni da mesh sono approssimate.
- 3DM: blocchi, curve e SubD ignorati con avviso; la conversione B-rep è provata su primitive, **non** su modelli navali reali.
- Layout della tavola semplice (viste in righe); il template è generato dal core, non importato da un 3DM aziendale.
- Il motore Rhino (Rhino.Compute in sandbox) è previsto in Fase 4; il codice della prima versione è in `engines/rhino/`.

## Sviluppo
```bash
uv sync
uv run pytest                      # unit, contratto (fake e native), golden, e2e via protocollo MCP, stdio reale
uv run python samples/make_samples.py   # rigenera i modelli di prova
uv run fastmcp dev apps scripts/dev_apps.py   # prova le viste MCP App
```
CI: matrice Windows, macOS ARM, Linux × Python 3.11-3.13, con confronto delle impronte geometriche tra sistemi
(`.github/workflows/ci.yml`). Nessun test richiede Rhino.
