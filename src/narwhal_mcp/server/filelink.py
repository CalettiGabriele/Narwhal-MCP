"""Link di download locali per i file esportati.

Un piccolo server HTTP in un thread, solo su 127.0.0.1 (non raggiungibile dalla rete), che serve ESCLUSIVAMENTE i file registrati con
`url_for`: ogni file ha un percorso con un token casuale; nessun elenco di cartelle, nessun accesso ad altri file. Vive finché vive
il server MCP. Non scrive mai su stdout/stderr (il canale stdio del protocollo deve restare pulito).
"""

import mimetypes
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

_lock = threading.Lock()
_files: dict[str, Path] = {}
_server: ThreadingHTTPServer | None = None


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):   # niente log su stderr
        pass

    def do_GET(self):
        parts = self.path.lstrip("/").split("/")
        path = _files.get(parts[0]) if len(parts) == 2 else None
        if path is None or not path.is_file():
            self.send_error(404)
            return
        data = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f'inline; filename="{path.name}"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


def _ensure_server() -> ThreadingHTTPServer:
    global _server
    with _lock:
        if _server is None:
            port = int(os.environ.get("NARWHAL_LINK_PORT", "0"))
            _server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
            threading.Thread(target=_server.serve_forever, name="narwhal-filelink", daemon=True).start()
        return _server


def url_for(path: str | Path) -> str:
    """URL locale (http://127.0.0.1:<porta>/<token>/<nome file>) per scaricare/aprire il file nel browser."""
    p = Path(path).resolve()
    srv = _ensure_server()
    with _lock:
        token = next((t for t, q in _files.items() if q == p), None) or secrets.token_urlsafe(12)
        _files[token] = p
    return f"http://127.0.0.1:{srv.server_address[1]}/{token}/{quote(p.name)}"
