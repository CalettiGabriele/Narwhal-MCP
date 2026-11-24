---
name: quotatura-annotazione
description: Cosa annotare oggi (retini, etichette pezzo, distinta) e cosa non è ancora coperto (quote, saldature). Usala durante e dopo l'annotazione della tavola.
---

# Quotatura e annotazione

## Scopo
Annotare per livelli, dal più affidabile al più difficile, dichiarando sempre cosa manca.

## Stato attuale
- Livello 1-2 disponibili: cartiglio, viste in scala, retini per materiale, etichette pezzo (`{codice_pezzo} · t{spessore_mm} · {materiale}`), distinta da metadati.
- Livello 3 disponibile (regola `quote` di `annotate_sheet`): quote d'ingombro del pezzo e di posizione rispetto all'ordinata inferiore più vicina, al ponte sottostante e al piano diametrale; oltre 6 pezzi per sezione solo l'ingombro complessivo.
- Livelli 4-5 (quote di dettaglio come aperture, smussi, distanze tra rinforzi; saldature): fasi successive.

## Regole
1. Esegui `annotate_sheet` dopo aver posizionato tutte le sezioni; è rigenerabile. Retini ed etichette riguardano solo le sezioni.
2. Retino per materiale da `config://annotation-rules`; materiale mancante → retino di default, e va detto.
3. Dati mancanti nelle etichette compaiono come "—": segnalali all'utente invece di completarli.
4. Con `build_bom` passa `sheet_id`: gli avvisi sui dati mancanti finiscono anche sulla tavola.
5. Riporta sempre `notes` di `annotate_sheet`: sono le quote non create (pezzo che attraversa il diametrale, sotto il ponte più basso, griglia ordinate mancante, troppi pezzi). Non vanno omesse in silenzio; compaiono anche sul foglio.
6. Le quote sono calcolate sull'ingombro 3D esatto delle regioni di sezione, mai sulle viste proiettate. Sulle viste (non sezioni) si quota solo l'ingombro complessivo. Mancano ancora le quote di dettaglio: dichiaralo, la tavola non basta per l'officina senza quotatura manuale in Rhino.

## Tool MCP coinvolti
annotate_sheet, build_bom

## Da definire
- Cosa quotare sempre (ingombri, posizione rispetto a ordinate e ponti, spessori)
- Stile delle etichette e note standard
- Simboli di saldatura: nel modello o a mano?

## Riferimenti
references/ (da scrivere)
