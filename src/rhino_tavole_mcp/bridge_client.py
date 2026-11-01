"""Client verso il bridge in Rhino. Unico punto che conosce il protocollo: sostituibile."""

import json
import os
import socket
import uuid
from typing import Any


class BridgeError(Exception):
    """Il bridge ha risposto con un errore."""


class BridgeUnavailable(BridgeError):
    """Rhino chiuso o bridge non avviato."""


class BridgeClient:
    def __init__(self, host: str | None = None, port: int | None = None, timeout: float = 130.0):
        self.host = host or os.environ.get("RHINO_BRIDGE_HOST", "127.0.0.1")
        self.port = port or int(os.environ.get("RHINO_BRIDGE_PORT", "8765"))
        self.timeout = timeout

    def call(self, command: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        request = {"command": command, "params": params or {}, "request_id": uuid.uuid4().hex}
        try:
            with socket.create_connection((self.host, self.port), timeout=5) as sock:
                sock.settimeout(self.timeout)
                sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
                with sock.makefile("rb") as f:
                    line = f.readline()
        except (ConnectionRefusedError, socket.timeout, OSError) as exc:
            raise BridgeUnavailable(
                f"Bridge non raggiungibile su {self.host}:{self.port}. "
                "Apri Rhino 8 ed esegui rhino_bridge/bridge_server.py dallo Script Editor."
            ) from exc
        if not line:
            raise BridgeUnavailable("Il bridge ha chiuso la connessione senza rispondere")
        response = json.loads(line)
        if not response.get("ok"):
            raise BridgeError(response.get("error", "errore sconosciuto"))
        return response["result"]
