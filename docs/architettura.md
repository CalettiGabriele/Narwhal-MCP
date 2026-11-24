# Architettura

Implementa il piano di refactoring (Narwhal MCP, v1.0 del 25 novembre 2026). Rhino non è mai obbligatorio.

```
Client MCP ── stdio ──▶ narwhal_mcp.server      tool, prompt, resource (FastMCP), viste MCP App (Prefab)
                          ▼
                        narwhal_mcp.services     progetto, import, ricerca, selezione, sezioni/viste, tavola, pacchetto
                          ▼
                        narwhal_mcp.domain       ModelObject, Part, Revision, Selection, Sheet, DrawingGeometry, ShipReferences
                          ▼
                        narwhal_mcp.ports        ModelReader · GeometryEngine · Exporter
                          ▼
  io/ (registro formati)   engines/native (OCP + rhino3dm + trimesh + ezdxf)   engines/fake   engines/rhino (segnaposto)
  drawing/  composizione della tavola → Scene 2D → writers (PDF, DXF, SVG, PNG)
```

## Separazione geometria / disegno / dati di prodotto
- **Geometria**: il motore produce `DrawingGeometry` (polilinee e regioni 2D in mm, con fedeltà e avvisi). Nient'altro esce dal motore.
- **Composizione**: `drawing.compose.compose_sheet` è una funzione pura (tavola + disegni + attributi + regole → `Scene`). Non conosce il motore.
- **Dati di prodotto**: oggetti normalizzati (`derived/objects.json`) + schede parte (`parts.json`) + revisioni (`revisions/`).
  Gli attributi effettivi sono quelli del file sovrascritti dalla scheda parte; il file importato non cambia mai.

## Isolamento
Tutto il lavoro OpenCASCADE e la lettura dei file girano in un sottoprocesso (`engines/native/worker.py`) con timeout
(`NARWHAL_WORKER_TIMEOUT_S`, 180 s) e, su Linux, limite di memoria (`NARWHAL_WORKER_MEM_MB`, 4096). Motivo pratico: OCC scrive
sullo stdout e corromperebbe il canale MCP (S3). Scritture solo dentro la cartella progetto (`services.project.inside`).

## Cartella progetto
```
<progetto>/
  narwhal.project.json   manifest: unità (mm), assi, schema, revisione corrente, sorgenti con hash
  sources/               copie immutabili dei file importati (sola lettura)
  derived/               oggetti normalizzati e geometria (.brep, .ply, .json)
  parts.json  selections.json  state.json
  drawings/  sheets/  exports/  reports/  revisions/
```
Posizione predefinita: `<NARWHAL_HOME>/projects/default` (`NARWHAL_HOME` o cartella dati utente via platformdirs).

## Fedeltà
`exact` (B-rep), `mesh` (approssimato), `approx` (dedotto). Ogni sezione/vista e ogni oggetto la riporta; le mesh non hanno linee
nascoste. Il 3DM si legge con strategia a gradini (vedi [fase-0-spike.md](fase-0-spike.md)).

## Aggiungere un motore o un formato
Un motore implementa `ports.GeometryEngine` e deve superare `tests/contract/` (si aggiunge il suo nome alla fixture `engine_name`).
Un formato è un `ModelReader` con estensioni e capacità dichiarate, restituito da `engine.readers()`.
Il motore Rhino (Fase 4) userà il codice storico in `engines/rhino/`.
