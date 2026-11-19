# Fase 0 — Esito degli spike

Eseguiti il 25 novembre 2026 su macOS ARM (Python 3.13), come da piano di refactoring. Gli script erano usa-e-getta
(non sono nel repository); le conclusioni e i numeri sono qui.

## S3 — Installazione pulita su OS e architetture
`uv pip compile --only-binary :all:` risolve **solo wheel** per rhino3dm, cadquery-ocp(-novtk), trimesh, ezdxf, shapely,
reportlab, openpyxl, platformdirs, numpy su: macOS arm64 e x86_64, Windows x86_64, Linux x86_64 e aarch64, Python 3.11/3.12/3.13.
Non verificato: Windows ARM. Da confermare in CI (job reali su Windows, macOS ARM, Linux).

Scoperte che cambiano la scelta delle librerie:
- `cadquery-ocp` dipende da `vtk` (~600 MB). **Si usa `cadquery-ocp-novtk`** (~230 MB). Totale ambiente completo: ~320 MB.
- `build123d` trascina ipython, scipy, sympy, lib3mf, ocpsvg: **non si usa**. Si chiamano direttamente le API OCP.
- OCP 8 ha cambiato i nomi: `TColgp_Array2OfPnt` → `OCP.collections.Array2_gp_Pnt` (e simili); i metodi statici sono
  `Classe.Metodo_s(...)` per alcune classi (`BRepGProp`), senza suffisso per altre (`TopoDS`).
- **OCC scrive sullo stdout** (statistiche STEP, avvisi). In un server MCP stdio questo corromperebbe il protocollo.
  Tutto il lavoro OCC gira quindi in un **sottoprocesso** con stdout reindirizzato (già previsto dal piano per i file non fidati).

## S1 — Lettura del 3DM
`rhino3dm` (8.35): legge layer, unità, user text, B-rep (facce, bordi, superfici NURBS, loop con indici dei bordi). **Non ha il meshing**
(`Mesh.CreateFromBrep` assente) e un file creato con rhino3dm non contiene mesh memorizzate (i file salvati da Rhino di solito le hanno).

Prototipo di conversione B-rep → OCC (superficie NURBS + curve 3D dei bordi + sewing + ShapeFix):

| Prova | Esito |
|---|---|
| Scatola | solido valido, volume esatto (50000.0) |
| Cilindro | valido; volume 0.8% sopra l'atteso con l'integrazione predefinita di `BRepGProp`; con tolleranza 1e-4 l'errore scende a 0.0007%: era l'integrazione, non la geometria. Le proprietà di massa usano sempre una tolleranza esplicita |
| Sfera (trim singolari) | valida, volume entro 0.04%; i trim singolari (EdgeIndex -1) si saltano e li ricostruisce ShapeFix |

**Decisione:** il 3DM si legge con strategia a gradini, sempre con fedeltà dichiarata:
1. conversione B-rep → OCC e **controllo** (validità + volume/ingombro coerenti con il file) → `exact`;
2. se fallisce: mesh memorizzata nel file (se presente) → `mesh`, con avviso;
3. altrimenti l'oggetto si salta con avviso «esporta in STEP».
Percorso consigliato per chi usa Rhino: esportare in **STEP**. Servono 3DM reali (superfici trimmate complesse, blocchi) per
misurare il tasso di successo del gradino 1: **non coperto dallo spike** (solo primitive).

## S2 — STEP, linee nascoste, sezioni, DXF
Con OCC puro: piastra con foro → STEP → rilettura: volume identico. HLR (`HLRBRep_Algo`) da 3 direzioni: linee visibili e nascoste
corrette. Sezione con `BRepAlgoAPI_Common(solido, faccia di piano)`: facce-regione con area esatta (700.0 su 700.0 attesi), foro compreso.
Il DXF si scrive con `ezdxf` dalle polilinee (discretizzazione con deflessione 0.05 mm).

## S4 — PDF e DXF uguali sui tre OS
Non verificabile da una macchina sola. Mitigazione: il core genera una scena 2D indipendente dal motore e la scrive con `reportlab`
(PDF), `ezdxf` (DXF) e SVG nativo, senza font di sistema (Helvetica integrato). Il confronto tra OS è nella matrice CI
(golden geometrici con tolleranza, non per hash).

## S5 — Rhino.Compute in Docker
Non eseguito (opzionale). Resta Fase 4.

## Decisioni
- Motore `native` = OCP (novtk) + rhino3dm + trimesh + ezdxf + shapely + reportlab + openpyxl + Pillow. Niente build123d.
- Lavoro pesante in sottoprocesso con timeout (e limite di memoria dove il sistema operativo lo permette: Linux).
- 3DM: conversione con controllo, fallback a mesh, altrimenti STEP. Da misurare su file reali.
