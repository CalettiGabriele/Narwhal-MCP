"""Prompt MCP: flussi guidati corti. Il dettaglio delle regole vive nelle skill (skills/*/SKILL.md)."""

from typing import Annotated

from fastmcp import FastMCP
from pydantic import Field


def register(mcp: FastMCP) -> None:
    @mcp.prompt
    def tavola_da_descrizione(
        descrizione: Annotated[str, Field(description="Componente richiesto, in linguaggio naturale")],
        tipo_tavola: Annotated[str, Field(description="Es. sezione trasversale, paratia, pianta ponte")] = "da proporre",
    ) -> str:
        """Flusso completo: selezione, conferma, tavola, export."""
        return f"""Produci una tavola di produzione.
Componente: {descrizione}
Tipo di tavola: {tipo_tavola}

Segui le skill: interpretazione-richiesta, convenzioni-modello, tipi-tavola, standard-tavola, quotatura-annotazione, revisione-tavola.
1. engine_status, project_status; se il modello non è importato: import_model (STEP consigliato). Poi inspect_model e get_ship_references.
2. find_objects (filtri dalla descrizione), describe_objects se i candidati sono ambigui. Riporta la fedeltà (exact/mesh).
3. preview_selection e chiedi conferma esplicita all'utente; solo dopo il suo sì, confirm_selection.
4. make_section / make_view come da tipi-tavola, poi create_sheet, place_view, annotate_sheet, build_bom con sheet_id.
5. preview_sheet e revisione con la checklist di revisione-tavola. Dichiara cosa non è stato fatto (quote di dettaglio).
6. export_sheet solo dopo l'approvazione dell'utente. Ogni output è in stato BOZZA."""

    @mcp.prompt
    def sezione_ordinata(
        ordinata: Annotated[float, Field(description="Numero dell'ordinata")],
        ponte_da: Annotated[int | None, Field(description="Ponte inferiore del tratto")] = None,
        ponte_a: Annotated[int | None, Field(description="Ponte superiore del tratto")] = None,
    ) -> str:
        """Sezione trasversale standard all'ordinata."""
        ok = ponte_da is not None and ponte_a is not None
        limiti = f" tra il ponte {ponte_da} e il ponte {ponte_a}" if ok else ""
        extra = f", ponte_da={ponte_da}, ponte_a={ponte_a}" if ok else ""
        return f"""Sezione trasversale all'ordinata {ordinata:g}{limiti}.
Segui tipi-tavola (sezione trasversale) e standard-tavola.
1. find_objects con ordinata_da={ordinata:g}, ordinata_a={ordinata:g}{extra}; la ricerca usa l'ingombro, quindi proponi i candidati.
2. preview_selection, conferma esplicita dell'utente, confirm_selection.
3. make_section(kind="ordinata", value={ordinata:g}), create_sheet, place_view in una scala standard, annotate_sheet, build_bom.
4. preview_sheet e revisione; export_sheet solo dopo l'approvazione."""

    @mcp.prompt
    def verifica_modello() -> str:
        """Controllo delle convenzioni sui metadati e report dei problemi."""
        return """Verifica il modello importato rispetto alle convenzioni (skill convenzioni-modello, resource config://conventions).
Usa check_conventions (report per problema) e inspect_model per le chiavi presenti; per approfondire un gruppo cerca con find_objects e describe_objects sugli id di esempio. Riporta anche la fedeltà degli oggetti (project_status).
Riporta: layer incoerenti, chiavi mancanti o scritte in modo diverso, riferimenti Riferimenti::Ordinate / Riferimenti::Ponti assenti, e l'effetto su selezione e distinta. Se i metadati sono andati persi nell'export, proponi import_metadata o set_part_properties. Non modificare il modello originale."""

    @mcp.prompt
    def pezzo_da_descrizione(
        descrizione: Annotated[str, Field(description="Il pezzo da realizzare, in linguaggio naturale")],
    ) -> str:
        """Dall'idea scritta a un pezzo semplice nel progetto (piastra, profilo estruso, solido di rivoluzione, tubo)."""
        return f"""Costruisci questo pezzo: {descrizione}
1. Individua la forma: plate (piastra con fori), extrude (profilo 2D con fori, estruso), revolve (profilo raggio/quota ruotato), tube (tubo con curve). Se nessuna è adatta, dillo: build_from_spec fa solo pezzi semplici.
2. Elenca le misure che servono (dimensioni, spessore, posizione e diametro dei fori, raggi, materiale, codice pezzo). NON inventare quelle mancanti: chiedile all'utente, tutte insieme. Unità mm e gradi; per le piastre l'origine è l'angolo in basso a sinistra.
3. Riassumi la specifica all'utente a parole e fai confermare le misure, poi build_from_spec.
4. Con il risultato: riferisci warnings, massa e ingombro; verify_part e check_manufacturability; offri la tavola (quick_sheet) e, per le lamiere, il DXF di taglio (export_cut_file).
5. Per cambiare una misura richiama build_from_spec con lo stesso nome: sostituisce la versione precedente e compare_revisions mostra la differenza. Ricorda che il pezzo è in stato BOZZA e va verificato da una persona."""

    @mcp.prompt
    def pacchetto_di_produzione(
        descrizione: Annotated[str, Field(description="Pezzi da produrre, in linguaggio naturale")],
        formato: Annotated[str, Field(description="Formato carta")] = "A3",
    ) -> str:
        """Dal modello al pacchetto di produzione (cartella per pezzo: tavola, distinta, rapporto)."""
        return f"""Prepara il pacchetto di produzione per: {descrizione} (formato {formato}).
1. Se serve import_model; poi find_objects e preview_selection con conferma esplicita dell'utente (confirm_selection).
2. check_conventions e describe_objects sui pezzi: segnala dati mancanti (materiale, spessore) e fedeltà 'mesh'. Se mancano, proponi set_part_properties. Poi verify_part e check_manufacturability (riferisci anche le regole non valutate) e, se servono pesi e baricentro, analyze_mass_properties.
3. export_package(selection_id, format="{formato}"): una cartella per pezzo con tavola, distinta CSV/XLSX, rapporto di verifica e revisione.
4. Riassumi per l'utente avvisi e limiti (solo quote d'ingombro, stato BOZZA). Ricorda che verifica e approvazione sono di una persona."""
