"""Il server vero, avviato come sottoprocesso stdio: il canale MCP resta pulito anche con OCC nel mezzo."""

import json
import sys

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from .helpers import run

pytestmark = pytest.mark.native


def test_stdio_server_imports_step_without_corrupting_protocol(tmp_path, samples):
    async def go():
        t = StdioTransport(command=sys.executable, args=["-m", "narwhal_mcp.server"], env={"NARWHAL_HOME": str(tmp_path)})
        async with Client(t) as c:
            st = (await c.call_tool("engine_status", {})).structured_content
            imp = (await c.call_tool("import_model", {"path": str(samples / "assieme_paratia.step")})).structured_content
            found = (await c.call_tool("find_objects", {"layer": "Blocco"})).structured_content
            return st, imp, found

    st, imp, found = run(go())
    assert st["engine"] == "native" and imp["objects"] == 2 and found["count"] == 2


def test_legacy_entrypoint_is_the_same_server():
    import narwhal_mcp.server as new
    import rhino_tavole_mcp.server as old

    assert old.mcp is new.mcp and old.main is new.main
