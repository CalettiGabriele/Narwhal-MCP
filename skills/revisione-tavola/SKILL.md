---
name: revisione-tavola
description: Checklist di controllo prima dell'export della tavola. Usala dopo preview_sheet e prima di export_sheet.
---

# Revisione tavola

## Scopo
Far vedere all'utente cosa è stato fatto e cosa no, prima che il foglio vada in produzione. La verifica e l'approvazione finali restano di una persona: ogni output è in stato BOZZA.

## Checklist
Guarda `preview_sheet` e riporta l'esito punto per punto:
1. **Selezione**: il pezzo mostrato è quello richiesto? Il criterio in cartiglio corrisponde alla richiesta?
2. **Elementi saltati**: `skipped` di sezioni/viste (blocchi, mesh) o righe di distinta troncate. Se non vuoti, la tavola è incompleta.
3. **Scala**: le scale in didascalia sono quelle volute e leggibili; nessuna vista sovrapposta o fuori cornice.
4. **Retini ed etichette**: presenti sulle sezioni; materiali non riconosciuti col retino di default.
5. **Cartiglio**: campi obbligatori compilati; niente "—" non spiegati; revisione e data corrette.
6. **Distinta**: coerente con la selezione; avvisi su spessore/materiale mancanti sul foglio.
7. **Quote**: controlla `notes` di `annotate_sheet` (quote non create) e che le quote d'ingombro e di posizione non si sovrappongano; le quote di dettaglio non esistono ancora → dichiaralo sempre.
8. **Fedeltà**: oggetti `mesh` hanno sezioni e viste approssimate e nessuna linea nascosta: segnalalo.
9. Se tutto è a posto o l'utente accetta i limiti, chiedi l'approvazione esplicita e solo allora `export_sheet`. Dopo l'export ricorda che il documento è BOZZA e va verificato e approvato da una persona (cartiglio e footer lo riportano).

## Tool MCP coinvolti
preview_sheet, list_drawing_items, export_sheet

## Da definire
- Controlli automatici (quote mancanti o sovrapposte) quando esisteranno le quote

## Riferimenti
references/ (da scrivere)
