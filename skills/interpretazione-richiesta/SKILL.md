---
name: interpretazione-richiesta
description: Traduce una richiesta di tavola o componente in filtri di ricerca (sinonimi navali, ordinate, ponti, tipo di tavola). Usala a ogni richiesta di tavola o componente, prima di find_objects.
---

# Interpretazione della richiesta

## Scopo
Passare da "sezione all'ordinata 112 tra secondo e terzo ponte" a una chiamata a `find_objects` e a un tipo di tavola, senza indovinare.

## Regole
1. Parti da `engine_status` (o l'alias `rhino_status`) e `project_status`; se il modello non è importato, `import_model` (STEP consigliato). Poi `inspect_model` e `get_ship_references`. Se la griglia ordinate non è configurata (`configured: false`) dillo: la ricerca per ordinate non è disponibile, ripiega su layer, nome e user text.
2. Estrai dalla frase: componente (paratia, rinforzo, ordinaria, baccaglio...), ordinata o tratto di ordinate, ponti, blocco/zona, tipo di tavola.
3. Mappa ai filtri: ordinate → `ordinata_da/ordinata_a`; ponti → `ponte_da/ponte_a`; componente e zona → `layer`, `name`, `user_text` (`tipo_elemento`, `codice_pezzo`). Usa sottostringhe corte: i filtri sono sottostringhe, non corrispondenze esatte.
4. "Tra il secondo e il terzo ponte" = `ponte_da=2, ponte_a=3`. Il filtro per ordinate/ponti usa l'ingombro degli oggetti: include anche ciò che attraversa il tratto, quindi i candidati sono sempre da confermare.
5. Se la ricerca restituisce 0 risultati, allarga un filtro alla volta e riportalo all'utente. Se ne restituisce troppi (`truncated: true` o decine di oggetti), restringi con layer o user text prima di mostrare l'anteprima.
6. Chiedi chiarimenti quando: il tipo di tavola non è deducibile, ci sono più componenti plausibili con codici diversi, l'ordinata non esiste nella griglia. Non chiedere ciò che `inspect_model` o `get_ship_references` rispondono.
7. Proponi più candidati (con `describe_objects`) invece di sceglierne uno quando differiscono per codice, spessore o ponte.
8. Mai chiamare `confirm_selection` senza un sì esplicito dell'utente dopo `preview_selection`.

## Tool MCP coinvolti
engine_status, project_status, import_model, inspect_model, get_ship_references, find_objects, describe_objects, preview_selection, confirm_selection

## Da definire (serve il censimento dei 3DM reali)
- Sinonimi navali effettivi usati nei nomi di layer e oggetti
- Come i modellatori scrivono ordinate e ponti negli attributi

## Riferimenti
references/ (da scrivere)
