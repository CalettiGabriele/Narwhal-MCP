# Marchio Narwhal (bozza)

- `narwhal-mark.svg`: il marchio, narvalo di profilo a un colore. Nelle app usa il colore del testo dell'host.
- `narwhal-icon.svg`: icona quadrata (narvalo chiaro su inchiostro).
- Sorgente: `src/narwhal_mcp/server/ui/brand.py` (il disegno è generato da codice: modificarlo lì e rigenerare).

Colori: inchiostro `#0F2233`, accento arancione segnale `#E8590C` (unico colore d'accento: azione principale e selezione),
carta `#FBFAF7`. Le app ereditano font, colori di base e tema chiaro/scuro dall'host (Claude Desktop, Codex) tramite le
variabili standard delle MCP Apps; il tema è in `src/narwhal_mcp/server/ui/theme.py`.
