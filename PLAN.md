# Piano di implementazione · rhino-tavole-mcp

Riferimento: "Server MCP Rhino 8: dal modello 3D alla tavola di produzione".
Stato: `[x]` fatto, `[ ]` da fare. Ogni step chiude con un criterio verificabile.

## Fase 0 · Fondamenta (questo giro) — obiettivo: primo test end-to-end

Criterio di uscita: Claude Desktop (o `fastmcp dev`) chiama `rhino_status`, `inspect_model`
e `find_objects` e riceve dati veri da Rhino 8 aperto; gli stessi tool funzionano contro un
bridge simulato senza Rhino.

- [x] 0.1 Scaffold repo (`pyproject.toml`, `src/`, `rhino_bridge/`, `config/`, `skills/`, `tests/`)
- [x] 0.2 Protocollo bridge: JSON a righe su TCP `127.0.0.1:8765`, `{command, params, request_id}` → `{request_id, ok, result|error}`
- [x] 0.3 Bridge in Rhino: socket su thread, esecuzione serializzata sul thread UI, registro comandi chiuso (`ping`, `inspect_model`, `find_objects`)
- [x] 0.4 `bridge_client.py` con errore chiaro se Rhino è chiuso
- [x] 0.5 Bridge simulato (`tests/fake_bridge.py`) + fixture del modello
- [x] 0.6 Server FastMCP stdio: `rhino_status`, `inspect_model`, `find_objects` (annotati `readOnlyHint`), resources `config://*`
- [x] 0.7 Skill: cartelle e `SKILL.md` con frontmatter e indice
- [x] 0.8 Test automatici contro il bridge simulato
- [ ] 0.9 **Test manuale in Rhino 8** (vedi README, sezione "Primo test") — lo fai tu, serve Rhino aperto

## Fase 0b · Prerequisiti di dato (in parallelo, non sono codice)

- [ ] Censire 2-3 file 3DM reali con `inspect_model`: layer, user text, riferimenti ordinate/ponti
- [ ] Raccogliere 2 tavole esistenti come riferimento di stile
- [ ] Scegliere i primi tipi di tavola (es. sezione all'ordinata, paratia)
- [ ] Confermare OS e versione esatta di Rhino 8
- [ ] Adattare `config/conventions.yaml` a ciò che i modellatori già fanno

## Fase 1 · MVP: prima tavola stampabile

Fatto 1.1-1.10 (codice completo della fase 1; manca il gate su un 3DM reale). Verificati solo col bridge simulato e i test Python; in Rhino da provare: tutto ciò che usa le API Rhino (`describe_objects`, `capture_selection`, `make_section`, `make_view`, layout/detail, retini, PDF/DXF). Punti più fragili: Make2D (HiddenLineDrawing), visibilità layer per dettaglio, `FilePdf`, export DXF via comando. Limiti noti: blocchi e mesh saltati nelle sezioni; etichette/retini non per le viste Make2D; cartiglio con testi troncati alla cella; area utile con impaginazione a righe semplice. Prossimo: test 0.9 in Rhino e gate con un 3DM reale; poi fase 2 (`check_conventions`, MCP Apps, quote). Le skill hanno regole iniziali con sezioni "Da definire" da riempire con i dati reali.

Gate: da un file reale esce un PDF A3 con cartiglio, una sezione in scala, retini, etichette pezzi e distinta.

- [x] 1.1 `get_ship_references` + `ship_references.yaml` (griglia ordinate, quote ponti) e conversione ordinata→coordinata (valori in config = ESEMPIO)
- [x] 1.2 `find_objects` con box per ordinate/ponti; fallback da ingombro
- [x] 1.3 `describe_objects`, `preview_selection` (cattura viewport PNG), `confirm_selection` (stato lato server, obbligatorio per i tool di tavola)
- [x] 1.4 Job asincroni nel bridge (job id + polling) per sezioni/Make2D lunghe
- [x] 1.5 `make_section` (piano ordinata/ponte/diametrale, regioni chiuse) su layer `MCP::`
- [x] 1.6 `make_view` (Make2D, visibili/nascoste su layer separati)
- [x] 1.7 Template A3/A1 + `templates.yaml`: cornice, striscia laterale e cartiglio sono disegnati dal bridge da config (il 3DM aziendale con blocchi resta da importare: campo `file` riservato, non usato)
- [x] 1.8 `create_sheet`, `place_view` (scale 1:10/20/25/50), `annotate_sheet` (retini + etichette solo sulle sezioni), `build_bom` (disegnata nella striscia laterale)
- [x] 1.9 `preview_sheet` (immagine), `export_sheet` (PDF, poi DXF), `cleanup`
- [x] 1.10 Prompt `tavola_da_descrizione`, `sezione_ordinata`, `verifica_modello`; prime regole nelle skill

## Fase 2 · Viste interattive e quote d'ingombro

- [x] `check_conventions` + report; viste Prefab (versione fissata 0.21.1): esploratore modello, conferma selezione, report convenzioni — tutte con fallback testuale
- [ ] Anteprima tavola con zoom/pan (HTML personalizzato): non fatta, serve un client MCP Apps reale per provare il protocollo; oggi `preview_sheet` restituisce solo l'immagine
- [ ] Provare le viste in un client con MCP Apps (`fastmcp dev apps` o Claude Desktop)
- [x] Quote d'ingombro e di posizione (livello 3): `annotate_sheet` con regola `quote` (impilamento per distanza, note per ciò che non si quota). Pianificazione testata in Python puro; creazione delle dimensioni Rhino (`LinearDimension`) non provata

## Fase 3 · Rifinitura

- [ ] Quote di dettaglio per tipo di elemento (livello 4), eventuali simboli saldatura (livello 5)
- [ ] Valutare plugin C# al posto dello script, o RhinoMCP McNeel a release stabile (bridge già isolato dietro `bridge_client.py`)
- [ ] Packaging come plugin (skill + config server)
