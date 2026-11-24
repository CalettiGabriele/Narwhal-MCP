---
name: convenzioni-modello
description: Convenzioni su layer e user text del modello (da qualsiasi formato) e cosa fare con oggetti non conformi. Usala per ispezione, verifica o selezione.
---

# Convenzioni del modello

## Scopo
Sapere quali metadati ci si può aspettare e cosa succede a selezione e distinta quando mancano. La proposta di partenza (da validare) è in `config://conventions`.

## Regole
1. Layer: `<zona/blocco>::<sistema>::<tipo elemento>`, ad esempio `Blocco 12::Struttura::Paratie`. I riferimenti stanno in `Riferimenti::Ordinate` e `Riferimenti::Ponti`.
2. User text obbligatori: `codice_pezzo`, `tipo_elemento`, `spessore_mm`, `materiale`. Di posizione: `ordinata_da`, `ordinata_a`, `ponte`. Opzionali: `descrizione`, `revisione`, `note_lavorazione`.
3. Verifica con `check_conventions` (report per problema, layer coinvolti, id di esempio) e `inspect_model`: confronta i conteggi di `user_text_keys` con `object_count`. Una chiave presente su meno oggetti del totale indica oggetti non conformi; cercali con `find_objects` per layer.
4. Mai inventare spessore o materiale: non si ricavano dalla geometria. Se mancano la distinta li lascia vuoti e la tavola lo segnala (`build_bom` → `warnings`).
5. Se mancano gli attributi di posizione, la posizione si ricava dall'ingombro e dalla griglia ordinate (`ordinate_da/ordinate_a` nei risultati): più approssimata, sempre da confermare.
6. Formati senza metadati (STEP, STL, OBJ): layer e user text mancano o si riducono al nome del componente. Recuperali con un sidecar `<file>.narwhal.json`, `import_metadata` (JSON o CSV) o `set_part_properties`: ogni modifica crea una revisione e il file importato non cambia mai. Ordinate e ponti non servono: si ricavano dall'ingombro.
7. Controlla la fedeltà (`project_status`, `describe_objects`): `exact` = B-rep, `mesh` = approssimato. Dillo all'utente quando un oggetto è `mesh`.
7. Il modello originale non si modifica mai. Se servono correzioni ai metadati, riportale all'utente come elenco, non applicarle.

## Tool MCP coinvolti
inspect_model, check_conventions, find_objects, describe_objects, build_bom

## Da definire
- Convenzione definitiva dopo il censimento (adattarsi a ciò che i modellatori già fanno)
- Codifica dei pezzi (`codice_pezzo`): struttura e unicità
- Come trattare blocchi (InstanceReference): oggi saltati da sezioni e viste

## Riferimenti
references/ (da scrivere)
