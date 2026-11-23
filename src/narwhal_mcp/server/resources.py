"""Resource MCP: dati di contesto in sola lettura."""

import json

from fastmcp import FastMCP

from ..config import find_config
from . import state


def _config_text(name: str) -> str:
    path = find_config(name, state.service().project.root)
    return path.read_text(encoding="utf-8") if path else f"# {name} non trovato"


def register(mcp: FastMCP) -> None:
    @mcp.resource("config://conventions")
    def conventions() -> str:
        """Convenzioni sui metadati in vigore."""
        return _config_text("conventions.yaml")

    @mcp.resource("config://templates")
    def templates() -> str:
        """Template di tavola, formati e scale ammesse."""
        return _config_text("templates.yaml")

    @mcp.resource("config://annotation-rules")
    def annotation_rules() -> str:
        """Regole di annotazione correnti (retini, etichette, quote)."""
        return _config_text("annotation_rules.yaml")

    @mcp.resource("config://materials")
    def materials() -> str:
        """Materiali e densità usati per masse e distinta."""
        return _config_text("materials.yaml")

    @mcp.resource("narwhal://project/status")
    def project_status() -> str:
        """Stato del progetto aperto."""
        return json.dumps(state.service().project_status(), ensure_ascii=False, indent=2)

    @mcp.resource("narwhal://ship/references")
    def ship_references() -> str:
        """Ordinate, ponti, asse longitudinale."""
        r = state.service().references()
        return json.dumps({"axis": r.axis, "centerline": r.centerline, "ordinate": r.ordinate.model_dump(), "ponti": r.ponti},
                          ensure_ascii=False, indent=2)

    @mcp.resource("rhino://ship/references")
    def ship_references_legacy() -> str:
        """Alias di narwhal://ship/references (compatibilità)."""
        return ship_references()
