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

    def plate_sections(self, objs, derived_dir) -> dict:
        from ..native.ops_geom import plate_view_vectors

        out = {}
        for o, info in zip(objs, self.plate_info(objs, derived_dir)):
            depths = None
            if info.get("plate"):
                n, p0, t = info["normal"], info["plane_point"], info["thickness"]
                look, up = plate_view_vectors(n)
                depths = []
                for f in (0.1, 0.5, 0.9):
                    g = self.section([o], derived_dir, [p0[i] - n[i] * t * f for i in range(3)], n, look, up)
                    depths.append({"f": f, "regions": [{"exterior": r.exterior, "holes": r.holes} for r in g.regions]})
            out[o.id] = {"info": info, "depths": depths}
        return out

    def plate_views(self, objs, derived_dir) -> dict:
        from ..native.ops_geom import plate_view_vectors   # solo matematica: nessun OCC importato

        out = {}
        for o, info in zip(objs, self.plate_info(objs, derived_dir)):
            lines = None
            if info.get("plate"):
                look, up = plate_view_vectors(info["normal"])
                lines = [pl.points for pl in self.view([o], derived_dir, look, up, False).lines.get("visible", [])]
            out[o.id] = {"info": info, "polylines": lines}
        return out

    def face_signature(self, objs, derived_dir) -> dict:
        """Il fake ha solo scatole: la forma è l'ingombro, quindi le sei facce si ricavano dal box."""
        out = {}
        for o in objs:
            x0, y0, z0, x1, y1, z1 = o.bbox
            cx, cy, cz = (x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2
            dx, dy, dz = x1 - x0, y1 - y0, z1 - z0
            out[o.id] = [[dy * dz, x0, cy, cz, 0, dy, dz], [dy * dz, x1, cy, cz, 0, dy, dz], [dx * dz, cx, y0, cz, dx, 0, dz],
                         [dx * dz, cx, y1, cz, dx, 0, dz], [dx * dy, cx, cy, z0, dx, dy, 0], [dx * dy, cx, cy, z1, dx, dy, 0]]
        return out

    def contacts(self, objs, derived_dir, tol: float = 0.05) -> list[dict]:
        """Il fake non calcola i contatti tra solidi."""
        return []

    def vectorize_sketch(self, path, simplify_px=None) -> dict:
        from ...drawing.sketch import vectorize

        return vectorize(str(path), simplify_px)

    def stations(self, objs, derived_dir, axis: int, positions: list[float]) -> list[dict]:
        """Il fake taglia gli ingombri: ogni oggetto è un parallelepipedo."""
        out = []
        t = 1 if axis == 0 else 0
        for pos in positions:
            regs = []
            for o in objs:
                b = o.bbox
                if b[axis] <= pos <= b[axis + 3]:
                    lo, hi = (b[t], b[t + 3]) if axis == 0 else (-b[t + 3], -b[t])
                    regs.append({"exterior": [(lo, b[2]), (hi, b[2]), (hi, b[5]), (lo, b[5])], "holes": []})
            out.append({"position": pos, "regions": regs})
        return out

    def mesh3d(self, objs, derived_dir, deflection: float = 0.5) -> dict:
        """Il fake dà un parallelepipedo per oggetto (24 vertici con normali piatte, 12 triangoli)."""
        out = {}
        for o in objs:
            x0, y0, z0, x1, y1, z1 = o.bbox
            pos, nrm, idx = [], [], []
            faces = [((1, 0, 0), [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)]), ((-1, 0, 0), [(x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1)]),
                     ((0, 1, 0), [(x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1)]), ((0, -1, 0), [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]),
                     ((0, 0, 1), [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]), ((0, 0, -1), [(x0, y1, z0), (x1, y1, z0), (x1, y0, z0), (x0, y0, z0)])]
            for k, (n, quad) in enumerate(faces):
                for p in quad:
                    pos += list(p)
                    nrm += list(n)
                b = 4 * k
                idx += [b, b + 1, b + 2, b, b + 2, b + 3]
            out[o.id] = {"positions": pos, "normals": nrm, "indices": idx}
        return out

    def build_part(self, spec: dict, path) -> dict:
        """Il fake scrive un oggetto con l'ingombro atteso (box): basta a provare l'orchestrazione del servizio."""
        from ...domain.spec import PartSpec, spec_bbox

        ps = PartSpec.model_validate(spec)
        b = spec_bbox(ps)
        path.write_text(json.dumps({"objects": [{"name": ps.name, "layer": "", "attributes": {}, "bbox": b}]}), encoding="utf-8")
        return {"file": str(path), "volume_mm3": (b[3] - b[0]) * (b[4] - b[1]) * (b[5] - b[2])}

    def tube_primitives(self, objs, derived_dir) -> list[dict]:
        """Il motore fake non ha superfici analitiche: nessun tubo riconoscibile."""
        return [{"id": o.id, "brep": False, "cylinders": [], "tori": [], "planes": 0, "unrecognized": 0} for o in objs]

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
            p0 = [o.bbox[i] for i in range(3)]
            p0[k] = o.bbox[k + 3]
            out.append({"id": o.id, "plate": t < 0.12 * area ** 0.5, "normal": n, "face_area": area, "thickness": t, "plane_point": p0})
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
