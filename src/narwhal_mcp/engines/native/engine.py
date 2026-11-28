"""Motore native: adattatore verso il worker (sottoprocesso con timeout)."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from ...domain.drawing import DrawingGeometry
from ...domain.models import ModelObject
from ...ports import ReadResult


class WorkerError(Exception):
    pass


def run_worker(op: str, args: dict, timeout: float | None = None) -> dict:
    timeout = timeout or float(os.environ.get("NARWHAL_WORKER_TIMEOUT_S", "180"))
    with tempfile.TemporaryDirectory(prefix="narwhal-") as tmp:
        inp, outp = Path(tmp) / "in.json", Path(tmp) / "out.json"
        inp.write_text(json.dumps(args), encoding="utf-8")
        cmd = [sys.executable, "-X", "utf8", "-m", "narwhal_mcp.engines.native.worker", op, str(inp), str(outp)]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise WorkerError(f"{op}: superato il tempo massimo di {timeout:.0f}s (restringi la selezione o aumenta NARWHAL_WORKER_TIMEOUT_S)") from None
        if not outp.is_file():
            tail = proc.stderr.decode("utf-8", "replace")[-400:]
            raise WorkerError(f"{op}: il processo di calcolo è terminato senza risultato (codice {proc.returncode}). {tail}")
        data = json.loads(outp.read_text(encoding="utf-8"))
    if not data["ok"]:
        raise WorkerError(f"{op}: {data['error']}")
    return data["result"]


class NativeReader:
    def __init__(self, fmt: str, key: str, extensions: tuple[str, ...], capabilities: set[str]):
        self.format, self._key, self.extensions, self.capabilities = fmt, key, extensions, frozenset(capabilities)

    def read(self, path: Path, derived_dir: Path, units: str | None = None) -> ReadResult:
        res = run_worker("read", {"format": self._key, "path": str(path), "derived_dir": str(derived_dir), "units": units})
        return ReadResult([ModelObject(**o) for o in res["objects"]], res["units"], res["warnings"], res["health"])


READERS = [
    NativeReader("STEP", "step", (".step", ".stp"), {"brep", "metadata", "units", "layers"}),
    NativeReader("Rhino 3DM", "3dm", (".3dm",), {"brep", "mesh", "metadata", "units", "layers"}),
    NativeReader("STL/OBJ", "mesh", (".stl", ".obj"), {"mesh"}),
    NativeReader("3MF/PLY/glTF", "mesh", (".3mf", ".ply", ".gltf", ".glb"), {"mesh", "units"}),
    NativeReader("IGES", "iges", (".igs", ".iges"), {"brep"}),
    NativeReader("DXF", "dxf", (".dxf",), {"curve2d", "units", "layers"}),
    NativeReader("SVG", "svg", (".svg",), {"curve2d", "units", "layers"}),
]


class NativeEngine:
    name = "native"

    def status(self) -> dict:
        info = run_worker("ping", {}, timeout=60)
        return {"engine": self.name, "libraries": info, "readers": [r.format for r in READERS]}

    def readers(self):
        return READERS

    def _objs(self, objs: list[ModelObject]) -> list[dict]:
        return [o.model_dump(mode="json") for o in objs]

    def describe(self, objs, derived_dir: Path) -> list[dict]:
        return run_worker("describe", {"root": str(derived_dir), "objects": self._objs(objs)})

    def section(self, objs, derived_dir: Path, origin, normal, look, up) -> DrawingGeometry:
        res = run_worker("section", {"root": str(derived_dir), "objects": self._objs(objs), "origin": origin,
                                     "normal": normal, "look": look, "up": up})
        return DrawingGeometry(**res)

    def view(self, objs, derived_dir: Path, look, up, hidden_lines: bool) -> DrawingGeometry:
        res = run_worker("view", {"root": str(derived_dir), "objects": self._objs(objs), "look": look, "up": up,
                                  "hidden_lines": hidden_lines})
        return DrawingGeometry(**res)

    def plate_info(self, objs, derived_dir: Path) -> list[dict]:
        return run_worker("plate_info", {"root": str(derived_dir), "objects": self._objs(objs)})

    def vectorize_sketch(self, path: Path, simplify_px: float | None = None) -> dict:
        return run_worker("sketch", {"path": str(path), "simplify_px": simplify_px})

    def contacts(self, objs, derived_dir: Path, tol: float = 0.05) -> list[dict]:
        return run_worker("contacts", {"root": str(derived_dir), "objects": self._objs(objs), "tol": tol})["contacts"]

    def plate_sections(self, objs, derived_dir: Path) -> dict:
        return run_worker("plate_sections", {"root": str(derived_dir), "objects": self._objs(objs)})["sections"]

    def plate_views(self, objs, derived_dir: Path) -> dict:
        return run_worker("plate_views", {"root": str(derived_dir), "objects": self._objs(objs)})["views"]

    def face_signature(self, objs, derived_dir: Path) -> dict:
        return run_worker("face_signature", {"root": str(derived_dir), "objects": self._objs(objs)})["signatures"]

    def stations(self, objs, derived_dir: Path, axis: int, positions: list[float]) -> list[dict]:
        return run_worker("stations", {"root": str(derived_dir), "objects": self._objs(objs), "axis": axis, "positions": positions})["stations"]

    def mesh3d(self, objs, derived_dir: Path, deflection: float = 0.5) -> dict:
        return run_worker("mesh3d", {"root": str(derived_dir), "objects": self._objs(objs), "deflection": deflection})["meshes"]

    def build_part(self, spec: dict, path: Path) -> dict:
        return run_worker("build_part", {"spec": spec, "path": str(path)})

    def tube_primitives(self, objs, derived_dir: Path) -> list[dict]:
        return run_worker("tube_primitives", {"root": str(derived_dir), "objects": self._objs(objs)})

    def edges3d(self, objs, derived_dir: Path, deflection: float = 0.5) -> dict:
        return run_worker("edges3d", {"root": str(derived_dir), "objects": self._objs(objs), "deflection": deflection})["edges"]

    def export_model(self, objs, derived_dir: Path, fmt: str, path: Path) -> dict:
        return run_worker("export_model", {"root": str(derived_dir), "objects": self._objs(objs), "format": fmt, "path": str(path)})
