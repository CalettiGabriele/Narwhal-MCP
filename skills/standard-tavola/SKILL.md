---
name: standard-tavola
description: Regole per creare il foglio di una tavola di produzione (formato, template, cartiglio, nome file). Usala quando si crea o si esporta una tavola.
---

# Standard tavola

## Scopo
Creare fogli coerenti e tracciabili. I parametri meccanici stanno in `config://templates` e `config://annotation-rules`: qui si spiega quando e perché usarli, senza duplicarli.

## Regole
1. Ordine: `create_sheet` → `place_view` (una per vista/sezione) → `annotate_sheet` → `build_bom` con `sheet_id` → `preview_sheet` → `export_sheet`.
2. `create_sheet` richiede una selezione confermata: il criterio di selezione finisce nel cartiglio con file sorgente, data e revisione. Non aggirarlo.
3. Formato: A3 per tavole singole e dettagli, A1 per assiemi o più viste. Il template attuale è di esempio, generato dal bridge.
4. Cartiglio: `titolo` e `codice_tavola` sono obbligatori; compila `commessa`, `autore` e `revisione` quando l'utente li fornisce, altrimenti chiedili o lasciali vuoti (compaiono come "—"). Non inventarli. I testi lunghi sono troncati nella cella.
5. Scale solo tra quelle ammesse; `place_view` rifiuta le altre.
6. Nome file: `{codice_tavola}_rev{revisione}` (da config). `export_sheet` non sovrascrive file esistenti: aggiunge un suffisso, salvo `overwrite=true` richiesto dall'utente.
7. Esporta solo dopo che l'utente ha approvato `preview_sheet`. DXF è un sottoprodotto opzionale.
8. Tutto ciò che il server crea sta sui layer `MCP::`; `cleanup(scope="tavola")` rimuove il layout, `scope="sessione"` anche sezioni e viste (chiedi conferma).

## Tool MCP coinvolti
create_sheet, place_view, annotate_sheet, build_bom, preview_sheet, export_sheet, cleanup

## Da definire
- Template aziendale reale (blocchi, stili di quota e testo, tipi e spessori di linea per layer)
- Retini per materiale secondo lo standard
- Cartiglio: campi obbligatori definitivi

## Riferimenti
references/cartiglio.md (da scrivere)
