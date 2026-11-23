"""Compatibilità: `rhino-tavole-mcp` e `python -m rhino_tavole_mcp.server` avviano il server Narwhal."""

from narwhal_mcp.server import main, mcp  # noqa: F401

if __name__ == "__main__":
    main()
