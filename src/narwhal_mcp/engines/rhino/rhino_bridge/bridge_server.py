"""Bridge MCP dentro Rhino 8.

Avvio: Script Editor di Rhino 8 (Python 3) -> apri questo file -> Run.
Rieseguirlo ferma l'istanza precedente e ne avvia una nuova.

Protocollo: JSON a righe (una richiesta per riga) su 127.0.0.1.
  richiesta: {"command": str, "params": {...}, "request_id": str}
  risposta:  {"request_id": str, "ok": true, "result": {...}} | {"ok": false, "error": str}
Le richieste sono eseguite una alla volta sul thread UI di Rhino. I comandi lunghi (make_section,
make_view) tornano un job_id: lo stato si legge con `job_status`, che non passa dal thread UI.
"""

import json
import os
import socket
import sys
import threading
import traceback

try:
    _here = os.path.dirname(os.path.abspath(__file__))
except NameError:  # alcuni contesti di Script Editor non definiscono __file__
    _here = os.path.join(os.environ.get("RHINO_TAVOLE_REPO", ""), "rhino_bridge")
_root = os.path.dirname(_here)
if _root not in sys.path:
    sys.path.insert(0, _root)

import scriptcontext as sc
import Rhino
import System

from rhino_bridge import jobs
from rhino_bridge.registry import COMMANDS, META, CommandError
import rhino_bridge.commands  # noqa: F401  (registra i comandi)

HOST = "127.0.0.1"
PORT = int(os.environ.get("RHINO_BRIDGE_PORT", "8765"))
UI_TIMEOUT_S = 120
JOB_TIMEOUT_S = 1800
STICKY_KEY = "rhino_tavole_bridge"

_exec_lock = threading.Lock()


def _run_on_ui(fn, timeout=UI_TIMEOUT_S):
    """Esegue fn sul thread UI e ne ritorna il risultato (o rilancia l'eccezione)."""
    box = {}
    done = threading.Event()

    def wrapper():
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001
            box["exc"] = exc
        finally:
            done.set()

    Rhino.RhinoApp.InvokeOnUiThread(System.Action(wrapper))
    if not done.wait(timeout):
        raise CommandError("Timeout: Rhino non ha eseguito il comando in %ss" % timeout)
    if "exc" in box:
        raise box["exc"]
    return box["value"]


def _handle(request):
    rid = request.get("request_id")
    name = request.get("command")
    fn = COMMANDS.get(name)
    if fn is None:
        return {"request_id": rid, "ok": False, "error": "Comando sconosciuto: %s" % name}
    params = request.get("params") or {}
    meta = META[name]
    try:
        if meta["long"]:
            job_id = jobs.get_manager().submit(lambda: fn(params))
            return {"request_id": rid, "ok": True, "result": {"job_id": job_id}}
        if not meta["ui"]:
            return {"request_id": rid, "ok": True, "result": fn(params)}
        with _exec_lock:
            result = _run_on_ui(lambda: fn(params))
        return {"request_id": rid, "ok": True, "result": result}
    except CommandError as exc:
        return {"request_id": rid, "ok": False, "error": str(exc)}
    except Exception:  # noqa: BLE001
        return {"request_id": rid, "ok": False, "error": traceback.format_exc()}


def _serve_client(conn):
    with conn, conn.makefile("rwb") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                response = _handle(json.loads(line))
            except ValueError:
                response = {"request_id": None, "ok": False, "error": "JSON non valido"}
            f.write((json.dumps(response) + "\n").encode("utf-8"))
            f.flush()


class Bridge(object):
    def __init__(self):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((HOST, PORT))
        self._sock.listen(4)
        self._running = True
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def _accept_loop(self):
        while self._running:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                break
            threading.Thread(target=_serve_client, args=(conn,), daemon=True).start()

    def stop(self):
        self._running = False
        try:
            self._sock.close()
        except OSError:
            pass


def _run_job(fn):
    with _exec_lock:
        return _run_on_ui(fn, JOB_TIMEOUT_S)


def start():
    jobs.set_manager(jobs.JobManager(_run_job))
    old = sc.sticky.get(STICKY_KEY)
    if old is not None:
        old.stop()
    sc.sticky[STICKY_KEY] = Bridge()
    Rhino.RhinoApp.WriteLine("MCP bridge in ascolto su %s:%d" % (HOST, PORT))


def stop():
    old = sc.sticky.pop(STICKY_KEY, None)
    if old is not None:
        old.stop()
        Rhino.RhinoApp.WriteLine("MCP bridge fermato")


if __name__ == "__main__":
    start()
