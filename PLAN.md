# Piano di refactoring · stato di avanzamento

Riferimento: «Narwhal MCP — Piano di refactoring» (v1.0, 25 novembre 2026). Qui lo stato per fase: `[x]` fatto e verificato,
`[~]` fatto ma non verificato fino in fondo, `[ ]` da fare.

## Fase 0 — Spike  ✅
Esito completo in [docs/fase-0-spike.md](docs/fase-0-spike.md).
- [x] S1 lettura 3DM: layer, unità, user text e B-rep letti; conversione B-rep → OCC con controllo funziona su primitive (scatola, cilindro, sfera). **Non provata su modelli navali reali.**
- [x] S2 STEP, HLR, sezioni, DXF corretti con OCC.
- [x] S3 wheel disponibili su macOS arm64/x86_64, Windows x86_64, Linux x86_64/aarch64, Python 3.11-3.13. Scelte: `cadquery-ocp-novtk` (non `cadquery-ocp`: evita ~600 MB di VTK), niente `build123d`.
- [~] S4 PDF/DXF uguali sui tre OS: impronta geometrica + confronto in CI scritti (`scripts/`, `.github/workflows/ci.yml`); **non ancora eseguiti su Windows e Linux**.
- [ ] S5 Rhino.Compute in Docker (opzionale): non eseguito.

## Fase 1 — Core portabile  ✅ (da verificare su file reali e sui tre OS)
1. [x] Repo ristrutturato: `narwhal_mcp/{server,services,domain,ports,io,engines,drawing,config}`; motore `fake`; compatibilità (`rhino-tavole-mcp`, `rhino_tavole_mcp.server`, alias `rhino_status`).
2. [x] Registro formati — in: STEP, 3DM, STL/OBJ, DXF; out: PDF, DXF, SVG, PNG, CSV/XLSX, JSON (+ `export_model` STEP/STL/OBJ).
3. [x] Motore `native`: tutte le funzioni originali (sezioni, viste, tavola, retini, etichette, quote, distinta, export PDF/DXF, cleanup, job).
4. [x] Modello dati minimo (scheda parte, revisioni, materiali, profilo d'officina), pesi e baricentri (`describe_objects`, distinta), `export_package`.
5. [~] CI su Windows, macOS ARM e Linux: workflow scritto, **mai eseguito** (gira al primo push).

Uscita richiesta: «la checklist di 16 punti passa con `native`; una tavola completa su tre OS; parità funzionale».
- [x] Flusso completo (import → pacchetto) coperto da test e2e via protocollo MCP, con `native`, e via stdio reale.
- [~] Tavola completa sui tre OS: verificata solo su macOS ARM.
- [~] Parità funzionale: tutte le funzioni originali presenti. Differenze: l'orientamento di viste e sezioni segue le stesse convenzioni, ma il layout è semplificato (viste in righe, template generato dal core); retini/etichette solo sulle sezioni; quote di posizione solo sulle sezioni.

Test: 79 (unit, contratto su `fake` e `native`, golden geometrici con tolleranza, e2e MCP, sicurezza, isolamento del worker).

### Punti aperti di Fase 1
- Misurare il tasso di conversione del 3DM su 2-3 file reali (decide quanto spingere sul percorso 3DM).
- Compilare i valori reali: `ship_references.yaml`, `templates.yaml`, `annotation_rules.yaml`, `materials.yaml` (oggi di esempio).
- Meccanismo di approvazione: oggi tutto è BOZZA; manca un modo esplicito per passare un documento ad APPROVATO (decisione: chi e come).
- Blocchi (istanze) e curve nel 3DM; colori STEP; SubD.
- XLSX oltre a CSV: fatto. Convenzione assi: X longitudinale (configurabile x|y per progetto). Nomi dei tool: invariati più i nuovi.
- Tre pezzi di riferimento reali (battagliola in tubo 316L, portello in alluminio 5083, piastra di rinforzo).

## Fase 2 — Produzione e nuove entrate  [ ]
- [ ] `develop_flat_pattern`, `export_cut_file` (sviluppo lamiere e DXF per laser/waterjet, orientamento pellicola)
- [ ] `compute_tube_bend_table`, `check_manufacturability`, `analyze_mass_properties`, `compare_revisions`, `build_from_spec`
- [ ] Formati P2: IGES, 3MF, PLY, glTF, SVG; STEP e 3DM in uscita
- [ ] Anteprime 3D ombreggiate (glTF nella MCP App); anteprima tavola con zoom/pan
- [ ] Quote di dettaglio (aperture, smussi, distanze tra rinforzi); 2D → 3D per estrusione e rivoluzione

## Fase 3 — Estensione  [ ]
Nesting, piani di saldatura, dime e marcatura, schizzo → 2D, idrostatica e stabilità di base, verifiche semplici di carico.

## Fase 4 — Evolutive  [ ]
Rhino.Compute in sandbox (motore `rhino`, codice storico in `engines/rhino/`), carene e lamiere a doppia curvatura, FEM, CNC,
schizzo → 3D, `run_script` sandboxato, documentazione per l'ente di classe.
