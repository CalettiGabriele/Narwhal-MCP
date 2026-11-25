import asyncio
import json

from fastmcp import Client

from narwhal_mcp.server import mcp


def run(coro):
    return asyncio.run(coro)


async def _raw(name, args=None):
    async with Client(mcp) as c:
        return await c.call_tool(name, args or {})


def call(name, args=None):
    """Chiama un tool via protocollo MCP e ritorna i dati strutturati (o il JSON del testo per i tool con vista)."""
    res = run(_raw(name, args))
    if res.structured_content is not None and "$prefab" not in res.structured_content:
        data = res.structured_content
        return data.get("result", data) if isinstance(data, dict) and set(data) == {"result"} else data
    return json.loads(res.content[0].text) if res.content and res.content[0].text.startswith(("{", "[")) else res


def raw(name, args=None):
    return run(_raw(name, args))
