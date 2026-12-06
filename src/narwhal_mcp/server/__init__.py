"""Server MCP (FastMCP, stdio). Tool di dominio sopra i servizi; il ragionamento sul testo lo fa il modello nel client."""

from fastmcp import FastMCP

from . import state  # noqa: F401

mcp = FastMCP(
    "narwhal",
    instructions=(
        "Narwhal: progettazione e produzione di pezzi meccanici (focus navale e nautico), senza Rhino. "
        "Procedi in automatico: nessuna conferma intermedia per le operazioni di bozza (import, selezione, sezioni, viste, tavola). "
        "Chiedi conferma all'utente solo se la richiesta è ambigua o prima di azioni irreversibili o che scrivono file "
        "(export_sheet, export_package, export_model, export_cut_file, cleanup, set_part_properties). "
        "Percorso rapido per un pezzo: analyze_model (import) -> search_parts (individua il pezzo; se `unambiguous` è falso chiedi quale) "
        "-> verify_part (controllo prima dell'officina: riferisci gli avvisi; check_manufacturability aggiunge le regole di producibilità del profilo d'officina e dice quali regole NON ha potuto valutare; analyze_mass_properties dà massa e baricentro; develop_flat_pattern ed export_cut_file danno sviluppo e DXF di taglio delle lamiere piane, con confronto prima di scrivere; compute_tube_bend_table dà la tabella di piega dei tubi da un B-rep STEP; compare_revisions dice cosa è cambiato tra due revisioni, anche tra due versioni dello stesso file, e quali tavole già esportate rifare; build_from_spec costruisce un pezzo semplice da una specifica strutturata: plate, extrude, revolve, tube. NON inventare misure: chiedile all'utente). Officina e progetto (Fase 3): nest_plates e nest_profiles (fogli e barre: chiedi dimensioni, distanze e lama se il profilo non le ha), weld_plan (proposta di giunti), export_cut_file con marcatura, export_template (dima 1:1), sketch_to_2d (schizzo -> profilo: chiedi una misura reale), hydrostatics (idrostatica e GZ indicative), load_check (flessione semplice: chiedi il carico). Sono stime in BOZZA con ipotesi dichiarate: riferiscile sempre -> quick_sheet con `codice` (tavola con vista principale, "
        "tabella fori, note di lavorazione; CONTROLLA i pezzi elencati nella risposta) -> mostra l'anteprima -> dopo l'ok export_sheet "
        "(copia il PDF anche in Download › Narwhal: scrivi il percorso all'utente). Autore e commessa: chiedili una volta e salvali con "
        "set_sheet_defaults. Se componi a mano (make_view, create_sheet, place_view, annotate_sheet) il risultato è lo stesso di quick_sheet: scala automatica, tabella fori, note; riferisci sempre i `warnings` (autore, commessa, note diverse dal modello) prima dell'export. Dopo un tentativo sbagliato usa cleanup(scope='bozze'). "
        "Allegati della chat (percorsi /mnt/user-data/...) NON sono visibili al server: non provare il percorso, leggi il file e usa subito import_model_content o analyze_model con content (un solo tentativo, niente errori intermedi). Per un file già sul computer usa solo il nome (cercato in inbox, Download, Desktop, Documenti) oppure import_model_content. "
        "studio apre l'area interattiva (trascinamento file, vista del modello, tavola, esportazione con conferma). "
        "Flusso dettagliato: find_objects -> make_section/make_view -> create_sheet -> place_view -> annotate_sheet -> build_bom -> "
        "preview_sheet -> export_sheet. Ogni risultato riporta la fedeltà (exact/mesh/approx) e ogni output di produzione è in stato "
        "BOZZA finché una persona non lo approva. Il file originale non viene mai modificato."
    ),
)

from . import prompts, resources, tools  # noqa: E402,F401  (registrano tool, prompt, resource)

tools.register(mcp)
resources.register(mcp)
prompts.register(mcp)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
