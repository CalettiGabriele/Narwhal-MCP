"""Motore `fake`: ogni oggetto è una scatola (ingombro). Stesse porte del motore native, nessuna dipendenza nativa.

Legge file `*.fake.json`: {"objects": [{"name", "layer", "attributes", "bbox": [xmin,ymin,zmin,xmax,ymax,zmax]}]}.
Sezioni solo con piani paralleli agli assi; viste solo lungo gli assi.
"""

import json
from pathlib import Path

from ...domain.drawing import DrawingGeometry
from ...domain.models import ModelObject
from ...ports import ReadResult


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


class FakeReader:
    format = "Fake JSON"
    extensions = (".fake.json",)
    capabilities = frozenset({"brep", "metadata", "layers"})

    def read(self, path: Path, derived_dir: Path, units: str | None = None) -> ReadResult:
        src = derived_dir.name
        data = json.loads(path.read_text(encoding="utf-8"))
        objs = []
        for n, o in enumerate(data["objects"], 1):
            objs.append(ModelObject(id=f"{src}-{n:04d}", name=o.get("name", ""), layer=o.get("layer", ""), type="Brep", kind="brep",
                                    fidelity="exact", attributes=o.get("attributes", {}), bbox=o["bbox"], source_id=src))
        return ReadResult(objs, "mm", [], {"format": "fake", "objects": len(objs)})


class FakeEngine:
    name = "fake"

    def status(self) -> dict:
        return {"engine": self.name, "libraries": {}, "readers": [FakeReader.format]}

    def readers(self):
        return [FakeReader()]

    def describe(self, objs, derived_dir):
        out = []
        for o in objs:
            b = o.bbox
            dx, dy, dz = b[3] - b[0], b[4] - b[1], b[5] - b[2]
            out.append({"id": o.id, "kind": o.kind, "fidelity": o.fidelity, "faces": 6, "solids": 1, "is_solid": True, "is_valid": True,
                        "volume_mm3": dx * dy * dz, "area_mm2": 2 * (dx * dy + dy * dz + dx * dz),
                        "centroid": [(b[i] + b[i + 3]) / 2 for i in range(3)]})
        return out

    @staticmethod
    def _axes(look, up):
        xdir = _cross(up, [-c for c in look])
        return xdir

    def section(self, objs, derived_dir, origin, normal, look, up):
        k = max(range(3), key=lambda i: abs(normal[i]))
        if abs(normal[k]) < 0.99:
            raise ValueError("fake: solo piani di sezione paralleli agli assi")
        xdir = self._axes(look, up)
        regions = []
        for o in objs:
            b = o.bbox
            if not (b[k] - 1e-9 <= origin[k] <= b[k + 3] + 1e-9):
                continue
            corners = []
            for sx, sy, sz in ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)):
                pass
            pts3 = [[b[0], b[1], b[2]], [b[3], b[1], b[2]], [b[3], b[4], b[2]], [b[0], b[4], b[2]],
                    [b[0], b[1], b[5]], [b[3], b[1], b[5]], [b[3], b[4], b[5]], [b[0], b[4], b[5]]]
            pts3 = [[origin[k] if i == k else p[i] for i in range(3)] for p in pts3]
            uv = sorted({(round(sum(p[i] * xdir[i] for i in range(3)), 6), round(sum(p[i] * up[i] for i in range(3)), 6)) for p in pts3})
            u0, u1 = uv[0][0], uv[-1][0]
            v0, v1 = min(p[1] for p in uv), max(p[1] for p in uv)
            reg_bbox = list(b)
            reg_bbox[k] = reg_bbox[k + 3] = origin[k]
            regions.append({"exterior": [(u0, v0), (u1, v0), (u1, v1), (u0, v1)], "holes": [], "source_id": o.id, "bbox3d": reg_bbox})
        return DrawingGeometry(kind="section", regions=regions, look=look, up=up, fidelity="exact")

    def plate_info(self, objs, derived_dir) -> list[dict]:
        out = []
        for o in objs:
            ext = [o.bbox[i + 3] - o.bbox[i] for i in range(3)]
            k = ext.index(min(ext))
            n = [0.0, 0.0, 0.0]
            n[k] = 1.0
            area = 1.0
            for j, e in enumerate(ext):
                area *= e if j != k else 1.0
            t = ext[k]
            out.append({"id": o.id, "plate": t < 0.12 * area ** 0.5, "normal": n, "face_area": area, "thickness": t})
        return out

    def edges3d(self, objs, derived_dir, deflection: float = 0.5) -> dict:
        out = {}
        for o in objs:
            b = o.bbox
            c = [[x, y, z] for x in (b[0], b[3]) for y in (b[1], b[4]) for z in (b[2], b[5])]
            pairs = [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7), (0, 4), (1, 5), (2, 6), (3, 7)]
            out[o.id] = [[c[a], c[b2]] for a, b2 in pairs]
        return out

    def view(self, objs, derived_dir, look, up, hidden_lines):
        xdir = self._axes(look, up)
        vis, hid = [], []
        for o in objs:
            b = o.bbox
            pts3 = [[x, y, z] for x in (b[0], b[3]) for y in (b[1], b[4]) for z in (b[2], b[5])]
            us = [sum(p[i] * xdir[i] for i in range(3)) for p in pts3]
            vs = [sum(p[i] * up[i] for i in range(3)) for p in pts3]
            u0, u1, v0, v1 = min(us), max(us), min(vs), max(vs)
            vis.append({"points": [(u0, v0), (u1, v0), (u1, v1), (u0, v1)], "closed": True})
            if hidden_lines:
                hid.append({"points": [(u0, v0), (u1, v1)], "closed": False})
        lines = {"visible": vis}
        if hid:
            lines["hidden"] = hid
        return DrawingGeometry(kind="view", lines=lines, look=look, up=up, fidelity="exact")

    def export_model(self, objs, derived_dir, fmt, path):
        path.write_text(json.dumps([o.model_dump(mode="json") for o in objs]), encoding="utf-8")
        return {"files": [str(path)], "warnings": ["fake: file di prova, non è un modello reale"]}
