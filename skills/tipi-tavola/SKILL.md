---
name: tipi-tavola
description: Scelta di viste, sezioni e scale per tipo di tavola (sezione trasversale, pianta ponte, paratia, dettaglio). Usala quando si decide cosa disegnare dopo la conferma della selezione.
---

# Tipi di tavola

## Scopo
Per ogni tipo di tavola: quali sezioni e viste generare, con quali tool e in che scala. Valori tipici da validare con due tavole reali.

## Regole
Scale ammesse (da `config/templates.yaml`): 1:10, 1:20, 1:25, 1:50. Prima di `place_view` stima l'ingombro: se non entra, scala più piccola o formato maggiore (A1).

### Sezione trasversale all'ordinata
- `make_section(kind="ordinata", value=N)`; vista di insieme opzionale `make_view(direction="front")` o `iso`.
- Scala tipica: 1:25 o 1:50 per sezioni d'insieme, 1:10-1:20 per dettagli.
- Annotazione: `annotate_sheet` (retini ed etichette) e `build_bom`.

### Pianta di ponte
- `make_section(kind="ponte", value=N)` per il taglio alla quota del ponte; `make_view(direction="top")` per la vista in pianta.
- Scala tipica: 1:50.

### Paratia
- Sezione trasversale all'ordinata della paratia più vista in `front` o `back` secondo il lato da lavorare; eventuale sezione `diametrale`.
- Scala tipica: 1:25.

### Dettaglio
- Selezione ristretta al pezzo, sezione dove serve, scala 1:10 o 1:20.

## Note operative
- Le sezioni lavorano su Brep/estrusioni/superfici; blocchi e mesh vengono saltati (`skipped`): riportalo.
- Retini ed etichette valgono solo per le sezioni, non per le viste Make2D.
- Prima di Make2D su assiemi grandi restringi la selezione. Le operazioni lunghe girano come job: attendi senza rilanciare.
- Orientamento delle sezioni verticali: si guarda contro la normale del piano (per un'ordinata, verso poppa), Z in alto. Da confermare con lo standard aziendale.

## Tool MCP coinvolti
make_section, make_view, list_drawing_items, place_view

## Da definire
- Orientamento standard di sezioni e viste per tipo
- Elenco definitivo dei tipi di tavola da coprire per primi

## Riferimenti
references/ (da scrivere)
