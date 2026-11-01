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
1. rhino_status, poi inspect_model e get_ship_references.
2. find_objects (filtri dalla descrizione), describe_objects se i candidati sono ambigui.
3. preview_selection e chiedi conferma esplicita all'utente; solo dopo il suo sì, confirm_selection.
4. make_section / make_view come da tipi-tavola, poi create_sheet, place_view, annotate_sheet, build_bom con sheet_id.
5. preview_sheet e revisione con la checklist di revisione-tavola. Dichiara cosa non è stato fatto (quote).
6. export_sheet solo dopo l'approvazione dell'utente."""

    @mcp.prompt
    def sezione_ordinata(
        ordinata: Annotated[float, Field(description="Numero dell'ordinata")],
        ponte_da: Annotated[int | None, Field(description="Ponte inferiore del tratto")] = None,
        ponte_a: Annotated[int | None, Field(description="Ponte superiore del tratto")] = None,
    ) -> str:
        """Sezione trasversale standard all'ordinata."""
        limiti = f" tra il ponte {ponte_da} e il ponte {ponte_a}" if ponte_da is not None and ponte_a is not None else ""
        extra = (
            f", ponte_da={ponte_da}, ponte_a={ponte_a}" if ponte_da is not None and ponte_a is not None else ""
        )
        return f"""Sezione trasversale all'ordinata {ordinata:g}{limiti}.
Segui tipi-tavola (sezione trasversale) e standard-tavola.
1. find_objects con ordinata_da={ordinata:g}, ordinata_a={ordinata:g}{extra}; la ricerca usa l'ingombro, quindi proponi i candidati.
2. preview_selection, conferma esplicita dell'utente, confirm_selection.
3. make_section(kind="ordinata", value={ordinata:g}), create_sheet, place_view in una scala standard, annotate_sheet, build_bom.
4. preview_sheet e revisione; export_sheet solo dopo l'approvazione."""

    @mcp.prompt
    def verifica_modello() -> str:
        """Controllo delle convenzioni sui metadati e report dei problemi."""
        return """Verifica il modello aperto rispetto alle convenzioni (skill convenzioni-modello, resource config://conventions).
Usa check_conventions (report per problema) e inspect_model per le chiavi user text presenti; per approfondire un gruppo cerca con find_objects e describe_objects sugli id di esempio.
Riporta: layer incoerenti, chiavi mancanti o scritte in modo diverso, riferimenti Riferimenti::Ordinate / Riferimenti::Ponti assenti, e l'effetto su selezione e distinta. Non modificare il modello."""
