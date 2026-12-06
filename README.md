<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/hero-dark.svg">
  <img alt="Narwhal MCP: il modello 3D di un veliero si disegna in fil di ferro, una sezione isola la paratia stagna e la paratia diventa una tavola quotata" src="docs/readme/hero-light.svg" width="100%">
</picture>

<p>
  <img alt="Python 3.11–3.13" src="https://img.shields.io/badge/python-3.11%E2%80%933.13-0F2233?style=flat-square&labelColor=3A4652">
  <img alt="MCP server" src="https://img.shields.io/badge/MCP-server-E8590C?style=flat-square&labelColor=0F2233">
  <img alt="FastMCP 3" src="https://img.shields.io/badge/FastMCP-3-0F2233?style=flat-square&labelColor=3A4652">
  <img alt="OpenCASCADE" src="https://img.shields.io/badge/geometria-OpenCASCADE-0F2233?style=flat-square&labelColor=3A4652">
  <img alt="Senza Rhino" src="https://img.shields.io/badge/Rhino-non%20serve-0F2233?style=flat-square&labelColor=3A4652">
  <img alt="Windows, macOS, Linux" src="https://img.shields.io/badge/Windows%20%C2%B7%20macOS%20%C2%B7%20Linux-x86%20%26%20ARM-0F2233?style=flat-square&labelColor=3A4652">
</p>

**Chiedi in chat la tavola di un pezzo, e consegnala in officina.**
Narwhal è un server MCP che porta i modelli 3D di navi e barche dentro Claude (e negli altri client MCP). Gli dai un file
STEP o Rhino: trova il pezzo che descrivi a parole, controlla che i dati siano coerenti, disegna la tavola in scala con
quote, tabella dei fori, note di lavorazione e distinta, e ti restituisce il PDF e il DXF. Tutto gira sul tuo computer,
**senza Rhino**.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/flow-dark.svg">
    <img alt="Una frase in chat diventa quattro chiamate automatiche (search_parts, verify_part, quick_sheet, export_sheet) e una tavola PDF scaricabile" src="docs/readme/flow-light.svg" width="100%">
  </picture>
</p>

<p align="center"><sub>Dati reali: il server sul modello di esempio <code>samples/veliero_8m_nw80.3dm</code>, pezzo NW80-PA-002.</sub></p>

> [!IMPORTANT]
> Ogni tavola esce in **BOZZA** (cartiglio, piè di pagina, rapporti) finché una persona non la verifica e la approva.
> I controlli di Narwhal sono regole con ipotesi esplicite, non approvazioni.

## Indice
[Cosa puoi chiedere](#cosa-puoi-chiedere) · [Avvio rapido](#avvio-rapido) · [Guardalo all'opera](#guardalo-allopera) ·
[Come funziona](#come-funziona) · [Formati](#formati) · [Tutti i tool](#tutti-i-tool) · [Configurazione](#configurazione) ·
[Il veliero di prova](#il-veliero-di-prova) · [Limiti](#limiti) · [Sviluppo](#sviluppo)

## Cosa puoi chiedere

| Chiedi a Claude… | Il server | Ottieni |
|---|---|---|
| *«Importa il modello e dimmi cosa contiene»* | `analyze_model` | Pezzi, layer, attributi, ingombro e i metadati da sistemare |
| *«Trova la paratia stagna della sala macchine»* | `search_parts` | I candidati in ordine, con il motivo di ogni corrispondenza; se è ambiguo te lo dice |
| *«Controlla che sia pronta per l'officina»* | `verify_part` | Spessore dichiarato e reale, fori troppo vicini al bordo, note che non tornano col modello, massa |
| *«Fammi la tavola da dare agli operai»* | `quick_sheet` | La tavola in scala: vista della faccia principale, quote, tabella dei fori, note di lavorazione, distinta |
| *«Va bene, esportala»* | `export_sheet` | PDF e DXF in `Download › Narwhal`, un link di download locale e il PDF allegato alla risposta |
| *«Una sezione all'ordinata 112, con retini ed etichette»* | `make_section` · `annotate_sheet` | Sezione esatta del B-rep, retini per materiale, quote rispetto a ordinata, ponte e diametrale, catena delle distanze tra i rinforzi tagliati |
| *«Il pacchetto di produzione del blocco 12»* | `export_package` | Una cartella per pezzo con tavola, distinta, rapporto di verifica e manifest con hash |
| *«Apri lo Studio»* | `studio` | L'area interattiva: trascini il file, giri il modello **ombreggiato** (o a fili), spunti i pezzi, crei e scarichi la tavola |

> [!TIP]
> Non serve conoscere i tool. Scrivi quello che ti serve come lo diresti a un collega: Narwhal cerca, controlla, disegna
> e ti fa vedere l'anteprima. Ti chiede conferma solo prima di scrivere i file e quando la tua richiesta è ambigua.

## Avvio rapido

**1. Installa** (serve [uv](https://docs.astral.sh/uv/), che scarica da solo Python e le dipendenze, circa 320 MB)

```bash
git clone https://github.com/CalettiGabriele/Narwhal-MCP.git
cd Narwhal-MCP
uv sync
```

**2. Collega Claude Desktop.** Apri `claude_desktop_config.json` (Impostazioni › Sviluppatore › Modifica configurazione)
e aggiungi:

```json
{
  "mcpServers": {
    "narwhal": {
      "command": "uv",
      "args": ["--directory", "/percorso/assoluto/di/Narwhal-MCP", "run", "narwhal-mcp"]
    }
  }
}
```

Chiudi Claude Desktop del tutto (Cmd+Q, o dalla barra di sistema su Windows) e riaprilo. Se non trova `uv`, metti il
percorso completo (`which uv`, oppure `where.exe uv` su Windows); su Windows usa `/` o `\\` nei percorsi.

**3. Chiedi.** Prova con la barca di esempio:

> Importa `/percorso/assoluto/di/Narwhal-MCP/samples/veliero_8m_nw80.3dm` e fammi la tavola della paratia stagna della
> sala macchine, da dare agli operai.

<details>
<summary><b>Altri modi di installarlo e di passargli i file</b></summary>

- **Senza clonare:** `uvx --from git+https://github.com/CalettiGabriele/Narwhal-MCP narwhal-mcp`
- **Da zip di GitHub:** usa la cartella che contiene `pyproject.toml` (spesso `Narwhal-MCP-main/Narwhal-MCP-main`).
- **Allegati della chat:** il server non vede i file allegati (stanno nell'ambiente di Claude), quindi Claude gliene passa il
  contenuto con `import_model_content`. Per file grandi è più comodo trascinarli nello Studio, oppure metterli in
  `<NARWHAL_HOME>/inbox`, in Download, sul Desktop o in Documenti e indicare solo il nome.
- **Configurazioni della prima versione** (`rhino-tavole-mcp`, `python -m rhino_tavole_mcp.server`): continuano a funzionare.
</details>

<details>
<summary><b>Troppe richieste di consenso?</b></summary>

Le chiede Claude Desktop, non il server. Narwhal dichiara come «sola lettura» tutto il lavoro di bozza (import, ricerca,
viste, tavole), che scrive solo nella sua cartella progetto. Nelle impostazioni del connettore puoi scegliere «Sempre
consenti» per questi tool e lasciare la conferma solo a quelli che scrivono file o dati: `export_sheet`, `export_package`,
`export_model`, `set_part_properties`, `import_metadata`, `cleanup`.
</details>

## Guardalo all'opera

### La tavola che arriva in officina
> *«Fammi la tavola della paratia stagna della sala macchine.»*

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/sheet-dark.svg">
  <img alt="La tavola reale della paratia NW80-PA-002 che si compone: cornice e cartiglio, profilo, quote, note di lavorazione, tabella dei fori, timbro BOZZA" src="docs/readme/sheet-light.svg" width="100%">
</picture>

Questa è la tavola vera che il server produce dal modello di esempio. Narwhal riconosce che il pezzo è una lamiera e la
disegna vista di faccia, alla scala più grande che entra nel foglio. Poi aggiunge:
- la **tabella dei fori e delle aperture**, con le quote dall'angolo in basso a sinistra: i tre passacavi Ø25, la porta
  560×1100 e i due scoli Ø40 intagliati sul bordo;
- le **note di lavorazione** prese dal modello e le note generali del template;
- la **distinta** con la massa (41,6 kg in alluminio 5083);
- la **revisione del pezzo**, l'autore e la commessa nel cartiglio.

Se le note dichiarano tre passacavi e il modello ne ha due, te lo segnala prima della consegna.

### Narwhal Studio
> *«Apri lo Studio.»*

<p align="center"><img alt="Narwhal Studio: il modello del veliero ruota con la paratia evidenziata in arancione, poi la stessa schermata mostra la tavola" src="docs/readme/studio.gif" width="760"></p>

Un banco di lavoro dentro la chat (MCP App).
- **Il modello:** trascini il file, lo giri, lo sposti e lo ingrandisci col mouse o col trackpad. Avviene tutto nel
  browser, senza chiamare il server.
- **La selezione:** spunti i pezzi nell'albero progetto › layer › oggetto, con una lente per cercare.
- **Tavola e download:** la crei e la scarichi dalle due icone in basso a destra.

Ogni Studio ricorda il proprio contenuto anche se chiudi e riapri la chat, e uno nuovo parte sempre vuoto. Claude vede quello
che fai: puoi continuare scrivendo, per esempio «aggiungi una sezione sul pezzo che ho spuntato».

Le app usano i colori, i font e il tema chiaro o scuro del client (Claude Desktop, Codex); l'identità di Narwhal sta nel
marchio, in un solo accento arancione e nel foglio tecnico. Marchio e colori: [docs/brand](docs/brand/README.md).

<table>
<tr>
<td width="50%" valign="top">

### Ricerca con le sue ragioni
> *«La paratia stagna della sala macchine, quella con la porta.»*

`search_parts` cerca in nome, codice, descrizione, note, layer, tipo, materiale e ordinate, e restituisce i candidati con
il motivo («stagna» nel nome, «porta» nelle note). Se due candidati si somigliano si ferma e chiede, invece di disegnare il
pezzo sbagliato.

</td>
<td width="50%" valign="top">

### Controllo prima della consegna
> *«È pronta per l'officina?»*

`verify_part` confronta lo spessore dichiarato con quello del solido, conta i fori dichiarati nelle note e quelli del
modello, segnala fori troppo vicini al bordo, materiali senza densità, note di lavorazione mancanti, autore e commessa
vuoti.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### Il file arriva dove serve
> *«Ok, esporta.»*

`export_sheet` scrive PDF vettoriale e DXF nel progetto e in `Download › Narwhal`. Nella risposta mette un link locale
(`127.0.0.1`, solo i file esportati) e allega il PDF come risorsa, così il client può mostrarlo.

</td>
<td width="50%" valign="top">

### Sezioni, retini e quote navali
> *«Sezione all'ordinata 112 del blocco 12.»*

Sezioni esatte del B-rep per ordinata, ponte, quota o diametrale, retini per materiale, etichette con il codice pezzo e
quote di posizione rispetto a ordinata, ponte e diametrale. Per i pezzi non piatti, tre viste in terzo diedro allineate.

</td>
</tr>
</table>

## Come funziona

```mermaid
flowchart LR
  A["STEP · IGES · 3DM · STL · OBJ<br/>3MF · PLY · glTF · DXF · SVG"] --> R["lettori<br/>(normalizzano in mm)"]
  R --> P[("cartella progetto<br/>sorgenti immutabili, revisioni")]
  P --> E["motore geometrico<br/>OpenCASCADE in un processo isolato"]
  E --> D["viste, sezioni,<br/>fori, masse"]
  D --> S["tavola<br/>scena 2D deterministica"]
  S --> W["PDF · DXF · SVG · PNG<br/>CSV · XLSX · JSON"]
  C(("Claude · Codex<br/>MCP")) <--> T["tool + MCP App"]
  T --> P
  T --> S
```

- **Il file originale non cambia mai.** Viene copiato nel progetto con il suo hash. Una nuova versione con lo stesso nome
  sostituisce gli oggetti della precedente.
- **Ogni modifica ai dati di prodotto crea una revisione.** Le scritture restano nella cartella progetto; fanno eccezione le
  copie in Download, fatte su tua richiesta.
- **La geometria gira in un sottoprocesso** con tempo e memoria limitati: un file malformato non blocca la chat.
- **La tavola è una scena 2D deterministica:** stesso modello, stessa tavola, su Windows, macOS e Linux.
- **Un motore «fake»** su scatole permette di provare tutto il flusso senza dipendenze geometriche.

Architettura completa in [docs/architettura.md](docs/architettura.md), piano di lavoro in [PLAN.md](PLAN.md).

## Formati

| Ingresso | Come viene letto |
|---|---|
| **STEP** (.step .stp), consigliato | B-rep esatto, assiemi (il percorso dell'assieme diventa il layer), nomi |
| **Rhino** (.3dm) | B-rep convertito con controllo (facce piane fuse, ingombro, validità); se non riesce, la mesh salvata nel file; altrimenti si consiglia lo STEP |
| **IGES** (.igs .iges) | B-rep esatto; se il file ha solo superfici, si cuciono in gusci e si avvisa che mancano volume e massa |
| **STL, OBJ, PLY** | Mesh (fedeltà `mesh`, dichiarata in ogni risultato) |
| **3MF** (.3mf) | Mesh con nomi, unità del file, componenti e trasformazioni |
| **glTF** (.gltf .glb) | Mesh con le trasformazioni dei nodi; le unità sono metri per specifica e vengono convertite in mm |
| **DXF** | Curve 2D per layer |
| **SVG** | Tracciati vettoriali 2D per gruppo o layer di Inkscape, in mm (96 px = 1 pollice), asse Y verso l'alto; testo, immagini e stile ignorati |

**In uscita**, la tavola esce come PDF vettoriale, DXF, SVG o PNG, e la distinta come CSV, XLSX o JSON. Il modello si
esporta con `export_model` in STEP e IGES (forma esatta), STL, OBJ, PLY, 3MF e GLB (mesh) e 3DM per tornare a Rhino: il 3DM
porta layer, nomi e user text, ma i B-rep diventano mesh, quindi per la forma esatta in Rhino si usa STEP. DWG resta fuori:
serve un convertitore esterno. Gli attributi persi in un export (layer, user text) si recuperano con un
sidecar `<file>.narwhal.json`, con `import_metadata` o con `set_part_properties`.

## Tutti i tool

<details>
<summary><b>50 tool per il modello (compreso l'alias <code>rhino_status</code>), più 6 interni allo Studio</b></summary>

| Gruppo | Tool |
|---|---|
| Percorso rapido | `analyze_model` · `search_parts` · `verify_part` · `quick_sheet` · `studio` |
| Produzione (Fase 2) | `analyze_mass_properties` · `check_manufacturability` · `develop_flat_pattern` · `export_cut_file` · `compute_tube_bend_table` · `compare_revisions` · `build_from_spec` |
| Officina e progetto (Fase 3) | `nest_plates` · `nest_profiles` · `weld_plan` · `export_template` · `sketch_to_2d` · `hydrostatics` · `load_check` |
| Progetto | `engine_status` (alias `rhino_status`) · `open_project` · `import_model` · `import_model_content` · `list_inbox` · `project_status` |
| Ispezione | `inspect_model` · `get_ship_references` · `find_objects` · `describe_objects` · `check_conventions` |
| Selezione | `preview_selection` · `confirm_selection` · `list_selections` |
| Disegno | `make_section` · `make_view` · `list_drawing_items` · `job_status` |
| Tavola | `create_sheet` · `place_view` · `annotate_sheet` · `build_bom` · `preview_sheet` · `set_sheet_defaults` |
| Esportazione | `export_sheet` · `export_package` · `export_model` |
| Dati | `set_part_properties` · `import_metadata` |
| Manutenzione | `cleanup` (una tavola, le bozze scartate o l'intera sessione) |

Tutti dichiarano se scrivono o no. Chiedono conferma solo `export_*`, `set_part_properties`, `import_metadata` e
`cleanup`. I prompt `tavola_da_descrizione`, `sezione_ordinata`, `verifica_modello` e `pacchetto_di_produzione` guidano i
flussi più comuni; le regole di lavoro stanno nelle [skill](skills/).
</details>

## Configurazione

| Variabile | A cosa serve | Predefinito |
|---|---|---|
| `NARWHAL_HOME` | Cartella dei dati (progetti, inbox) | cartella dati dell'utente |
| `NARWHAL_CONFIG` | Cartella con i propri `*.yaml` (template, materiali, riferimenti nave) | `config/` del pacchetto |
| `NARWHAL_DOWNLOADS` | Dove copiare i file esportati | `~/Downloads/Narwhal` |
| `NARWHAL_EMBED_MAX_KB` | PDF più grandi di così non vengono allegati alla risposta | `1500` |
| `NARWHAL_LINK_PORT` | Porta dei link di download locali | scelta dal sistema |
| `NARWHAL_AUTHOR` | Autore nel cartiglio, se non impostato con `set_sheet_defaults` | nome utente del sistema |
| `NARWHAL_INBOX` | Cartella in cui cercare i file indicati solo per nome | `<NARWHAL_HOME>/inbox` |
| `NARWHAL_ENGINE` | `native` o `fake` | `native` |
| `NARWHAL_WORKER_TIMEOUT_S` · `NARWHAL_WORKER_MEM_MB` · `NARWHAL_MAX_FILE_MB` | Limiti del processo geometrico e dei file | `180` · `4096` · `500` |

La cartella `config/` contiene template e scale, regole di annotazione, riferimenti nave (ordinate, ponti), convenzioni sui
metadati, materiali con densità e profili d'officina. **I valori attuali sono esempi** da allineare allo standard del
cantiere; la cartella `config/` del progetto ha la precedenza.

## Il veliero di prova

`samples/veliero_8m_nw80.3dm` è un cabinato a vela in alluminio da 8 m (*NW 80*, progetto fittizio costruito da zero, perché
file di cantiere liberi non ne esistono):
- **51 solidi in 31 layer** `zona::sistema::tipo`.
- **Struttura:** fasciame multi-chine a lamiere piane, specchio e prua, paratie con porte e scoli, ordinate ad anello,
  paramezzale e longitudinali.
- **Coperta e allestimento:** coperta con le sue aperture, tuga, supporti motore, piede d'albero, landre, timone, deriva e
  la sua piastra di fissaggio.
- **Dati di produzione su ogni pezzo:** codice, spessore, materiale, ordinate e note di lavorazione.

Si rigenera con `uv run python samples/make_veliero.py`. Le domande per provarlo sono in [TESTING.md](TESTING.md).

## Limiti

- **Quote:** sulle lamiere ci sono ingombro e tabella di fori, aperture, asole e tacche sul bordo; sulle sezioni, le
  posizioni rispetto a ordinata, ponte e diametrale. Restano fuori quote di dettaglio sul disegno, forme libere (solo
  ingombro e posizione), saldature e sviluppi.
- **Retini ed etichette:** solo sulle sezioni. Le mesh non hanno linee nascoste e le loro sezioni sono approssimate.
- **3DM:** blocchi, curve e SubD vengono ignorati con avviso. La conversione è provata sul veliero di prova, non ancora su
  modelli di cantiere reali.
- **Download dal client:** il PDF allegato e il link dipendono da cosa mostra il client; la copia in Download funziona
  sempre.
- **Motore Rhino:** il codice della prima versione, basato su Rhino, è in `engines/rhino/`. L'integrazione con
  Rhino.Compute è prevista in una fase successiva.

## Sviluppo

```bash
uv sync
uv run pytest                                  # unit, contratto (fake e native), golden, e2e via protocollo MCP e stdio reale
uv run python samples/make_samples.py          # rigenera i modelli di prova semplici
uv run fastmcp dev apps scripts/dev_apps.py    # prova le MCP App nel browser
uv run python docs/readme/make_readme_art.py   # rigenera le animazioni del README dai dati reali
uv run python docs/readme/make_studio_gif.py   # registra la GIF dello Studio (servono Chrome e ffmpeg)
```

La CI gira su Windows, macOS ARM e Linux con Python 3.11-3.13 e confronta le impronte geometriche tra i sistemi
([`.github/workflows/ci.yml`](.github/workflows/ci.yml)). Nessun test richiede Rhino.
