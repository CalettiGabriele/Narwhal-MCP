"""Bridge simulato: risponde come Rhino da dati registrati (tests/fixtures/model.json).

Uso standalone (per provare il server MCP senza Rhino):
    uv run python -m tests.fake_bridge            # porta 8765
    RHINO_BRIDGE_PORT=9000 uv run python -m tests.fake_bridge
"""

import json
import os
import socketserver
import threading
from pathlib import Path

PNG_1X1 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
SHEET_COMMANDS = {
    "create_sheet": lambda p: {"item_id": "T1-" + p["code"], "kind": "sheet", "layer": "MCP::Tavola::T1",
                               "page": p["page"], "usable": [13, 13, 287, 284]},
    "place_view": lambda p: {"sheet_id": p["sheet_id"], "item_id": p["item_id"], "scale": p["scale"],
                             "rect": [13, 100, 200, 284], "detail_id": "d-1"},
    "annotate_sheet": lambda p: {"sheet_id": p["sheet_id"], "hatched": 2, "labelled": 2, "dimensioned": 4, "notes": ["nota"], "skipped": []},
    "draw_bom": lambda p: {"sheet_id": p["sheet_id"], "rows_shown": len(p["rows"]), "rows_truncated": 0},
    "capture_sheet": lambda p: {"png_base64": PNG_1X1, "width": 1, "height": 1},
    "export_sheet": lambda p: {"sheet_id": p["sheet_id"], "files": [f"/tmp/out/{p['filename']}.{f}" for f in p["formats"]]},
    "cleanup": lambda p: {"scope": p["scope"], "removed_objects": 7, "removed_layers": 3 if p["scope"] == "sessione" else None},
}
FIXTURE = Path(__file__).parent / "fixtures" / "model.json"


def _contains(hay, needle):
    return needle.lower() in (hay or "").lower()


def _overlaps(bb, box):
    return not (
        bb[3] < box[0] or bb[0] > box[3] or bb[4] < box[1] or bb[1] > box[4] or bb[5] < box[2] or bb[2] > box[5]
    )


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        data = self.server.data
        for line in self.rfile:
            req = json.loads(line)
            rid, cmd, p = req["request_id"], req["command"], req.get("params") or {}
            objs = [o for o in data["objects"] if not o["layer"].startswith("MCP::")]
            if cmd == "ping":
                res = data["ping"]
            elif cmd == "inspect_model":
                layers, types, keys = {}, {}, {}
                for o in objs:
                    layers[o["layer"]] = layers.get(o["layer"], 0) + 1
                    types[o["type"]] = types.get(o["type"], 0) + 1
                    for k in o["user_text"]:
                        keys[k] = keys.get(k, 0) + 1
                bbs = [o["bbox"] for o in objs if o["bbox"]]
                bbox = [min(b[i] for b in bbs) if i < 3 else max(b[i] for b in bbs) for i in range(6)] if bbs else None
                res = {
                    "object_count": len(objs),
                    "layers": [{"path": k, "objects": v} for k, v in sorted(layers.items())],
                    "types": types,
                    "user_text_keys": keys,
                    "bbox": bbox,
                }
            elif cmd == "find_objects":
                out = []
                for o in objs:
                    if p.get("layer") and not _contains(o["layer"], p["layer"]):
                        continue
                    if p.get("name") and not _contains(o["name"], p["name"]):
                        continue
                    if p.get("object_type") and o["type"].lower() != p["object_type"].lower():
                        continue
                    if any(not _contains(o["user_text"].get(k), v) for k, v in (p.get("user_text") or {}).items()):
                        continue
                    if p.get("bbox") and (o["bbox"] is None or not _overlaps(o["bbox"], p["bbox"])):
                        continue
                    out.append(o)
                limit = int(p.get("limit", 200))
                res = {"objects": out[:limit], "count": len(out[:limit]), "truncated": len(out) > limit}
            elif cmd == "dump_metadata":
                off, lim = int(p.get("offset", 0)), int(p.get("limit", 1000))
                page = [{k: o[k] for k in ("id", "layer", "name", "type", "user_text")} for o in objs[off:off + lim]]
                res = {"objects": page, "total": len(objs), "next_offset": off + lim if off + lim < len(objs) else None}
            elif cmd in ("describe_objects", "capture_selection"):
                by_id = {o["id"]: o for o in objs}
                missing = [i for i in p.get("ids", []) if i not in by_id]
                if missing:
                    self._send({"request_id": rid, "ok": False, "error": "Oggetti non trovati: " + ", ".join(missing)})
                    continue
                if cmd == "describe_objects":
                    res = {"objects": [{**by_id[i], "geometry": {"faces": 6, "is_solid": True}} for i in p["ids"]]}
                else:
                    res = {"png_base64": PNG_1X1, "view": p.get("view", "iso"), "width": 1, "height": 1}
            elif cmd in ("make_section", "make_view"):
                n = len(self.server.jobs) + 1
                if p.get("direction") == "boom":
                    result = None
                elif cmd == "make_section":
                    result = {"item_id": f"S{n}-{p['label']}", "kind": "section", "layer": f"MCP::Sezioni::S{n}",
                              "curve_count": 2 * len(p["object_ids"]), "closed_count": len(p["object_ids"]),
                              "per_object": [], "skipped": []}
                else:
                    result = {"item_id": f"V{n}-{p['direction']}", "kind": "view", "direction": p["direction"],
                              "layers": {"visible": "MCP::Viste::V::Visibili", "hidden": "MCP::Viste::V::Nascoste"},
                              "visible_count": 10, "hidden_count": 4, "skipped": []}
                self.server.jobs[f"job-{n}"] = {"polls": 0, "result": result, "params": p}
                res = {"job_id": f"job-{n}"}
            elif cmd in SHEET_COMMANDS:
                self.server.calls.append((cmd, p))
                canned = SHEET_COMMANDS[cmd](p)
                if cmd in ("annotate_sheet", "export_sheet"):
                    n = len(self.server.jobs) + 1
                    self.server.jobs[f"job-{n}"] = {"polls": 0, "result": canned, "params": p}
                    res = {"job_id": f"job-{n}"}
                else:
                    res = canned
            elif cmd == "job_status":
                job = self.server.jobs.get(p["job_id"])
                if job is None:
                    self._send({"request_id": rid, "ok": False, "error": "Job sconosciuto"})
                    continue
                job["polls"] += 1
                if job["polls"] < 2:
                    res = {"job_id": p["job_id"], "state": "running"}
                elif job["result"] is None:
                    res = {"job_id": p["job_id"], "state": "error", "error": "Make2D non ha prodotto risultati"}
                else:
                    res = {"job_id": p["job_id"], "state": "done", "result": job["result"]}
                self.server.last_job_params = job["params"]
            elif cmd == "list_drawing_items":
                res = {"items": [{"item_id": k, "kind": "x"} for k in self.server.jobs]}
            else:
                self._send({"request_id": rid, "ok": False, "error": f"Comando sconosciuto: {cmd}"})
                continue
            self._send({"request_id": rid, "ok": True, "result": res})

    def _send(self, obj):
        self.wfile.write((json.dumps(obj) + "\n").encode())


class FakeBridge(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, port=0):
        super().__init__(("127.0.0.1", port), Handler)
        self.data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.jobs = {}
        self.calls = []
        self.last_job_params = None

    @property
    def port(self):
        return self.server_address[1]

    def start(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self


if __name__ == "__main__":
    port = int(os.environ.get("RHINO_BRIDGE_PORT", "8765"))
    srv = FakeBridge(port)
    print(f"Bridge simulato su 127.0.0.1:{srv.port}")
    srv.serve_forever()
