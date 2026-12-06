# Guida al test

Narwhal non richiede più Rhino. Questa guida serve a chi vuole provare il server su un computer nuovo e, soprattutto, **su file reali**:
i test automatici usano solo modelli sintetici in `samples/`, quindi il tasso di successo su modelli navali veri è ancora da misurare.

## 1. Installazione e test automatici
```bash
git clone https://github.com/CalettiGabriele/narwhal-mcp.git
cd narwhal-mcp
uv sync
uv run pytest        # deve essere tutto verde (richiede circa 1 minuto)
```
Windows: installa `uv` con `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`. Python non serve:
lo scarica `uv`. Da zip di GitHub, usa la cartella che contiene `pyproject.toml` (spesso `narwhal-mcp-main/narwhal-mcp-main`).

## 2. Collegare il client
Vedi il README (Claude Desktop). Se il server non compare: JSON valido? percorso della cartella giusta? `uv sync` eseguito? Claude
chiuso anche dalla barra di sistema? Log in `%APPDATA%\Claude\logs` (Windows) o `~/Library/Logs/Claude` (macOS).
Prova a mano: `uv run python -m narwhal_mcp.server` deve restare in attesa senza scrivere nulla.

## 3. Prova con i modelli di esempio
Chiedi al client di importare, in quest'ordine, i file di `samples/`: `piastra_con_foro.step`, `assieme_paratia.step`, `paratia.3dm`,
`staffa.stl`, `profilo.dxf`. Per ognuno: `import_model`, `inspect_model`, `check_conventions`.

## 4. Prova con un modello vero (la parte che conta)
Con un **STEP** (preferibile) e/o un **3DM** reale, un pezzo alla volta:

| # | Tool | Cosa verificare |
|---|------|-----------------|
| 1 | `import_model` | numero di oggetti atteso; `warnings` e `health.conversion` (3DM: quanti `exact`, `mesh`, `skipped`) |
| 2 | `inspect_model`, `check_conventions` | layer e attributi plausibili; riferimenti nave presenti? |
| 3 | `find_objects` (layer, nome, ordinata/ponte) | trova ciò che ci si aspetta (dopo aver messo in `config/ship_references.yaml` i valori reali) |
| 4 | `describe_objects` | volume, baricentro, massa coerenti con quanto noto |
| 5 | `preview_selection` | immagine riconoscibile; fedeltà dichiarata |
| 6 | `confirm_selection`, `make_section` (ordinata/ponte), `make_view` | regioni chiuse, orientamento giusto, tempi |
| 7 | `create_sheet`, `place_view`, `annotate_sheet`, `build_bom` | scala, retini, etichette, quote e `notes`; distinta con dati mancanti segnalati |
| 8 | `preview_sheet`, `export_sheet` (pdf, dxf) | PDF vettoriale in scala (misura una quota sulla stampa a 100%); DXF apribile nel CAD |
| 9 | `export_package` | una cartella per pezzo; `rapporto.json` e `manifest.json` sensati; tutto marcato BOZZA |
| 10 | `set_part_properties`, `import_metadata` | i dati cambiano, nasce una revisione, il file originale non cambia |

Se un oggetto 3DM non si converte: prova ad esportarlo in STEP da Rhino e confronta. Segnala sempre il caso (anche un file ridotto).

## 5. Tre domande sul veliero di prova
Importa `samples/veliero_8m_nw80.3dm` e prova, una alla volta (il pezzo atteso è tra parentesi):

1. «In officina devono fare la paratia stagna della sala macchine, quella con la porta di passaggio. Trovala, preparami la
   tavola in PDF per gli operai e dimmi cosa manca.» (`NW80-PA-002`: 6 mm, 5083, 3 passacavi Ø25, porta 560×1100, 2 scoli Ø40)
2. «Gli operai devono tagliare la piastra che tiene la deriva alla barca: individuala, fammi la tavola con massa e materiale e
   dammi il PDF.» (`NW80-AL-011`: 1400×400×12, 10 fori Ø18)
3. «Il carpentiere deve costruire il supporto del motore sul lato sinistro, quello con i due fori di alleggerimento: cercalo,
   fai la tavola e segnalami i dati mancanti.» (longherone motore sinistro, 2 asole 300×80; da non confondere con il destro)

Cosa verificare: il pezzo giusto al primo colpo, la tabella dei fori, le note di lavorazione, la revisione «A» nel cartiglio,
gli avvisi su autore e commessa, il PDF in `Download › Narwhal` e il link nella risposta.

## 6. Cosa riportare
Tool e parametri, messaggio di errore completo, sistema operativo e architettura, versione di Python (`uv run python -V`) e, se
possibile, il file di prova. Il piano e i limiti noti sono in [PLAN.md](PLAN.md) e nel README.
