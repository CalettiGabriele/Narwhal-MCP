"""Fase 3: schizzo → 2D. Dall'immagine vettorializzata a un DXF in mm nel progetto (generated/), importato come profilo 2D che
build_from_spec può estrudere o ruotare. La scala la dà l'utente con una misura nota: nessuna dimensione inventata."""

import base64
import math
import tempfile
from pathlib import Path

from ..config.sheets import safe_filename
from .core import NarwhalError

MAX_IMAGE_MB = 20
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp")
SNAP_DEG = 4.0


def _clean(pts: list[list[float]]) -> list[list[float]]:
    """Toglie i vertici allineati o doppi lasciati dal raddrizzamento."""
    from shapely.geometry import Polygon

    p = Polygon(pts).simplify(0.01)
    return [list(q) for q in list(p.exterior.coords)[:-1]] if p.is_valid and not p.is_empty else pts


def straighten(pts: list[list[float]], tol_deg: float = SNAP_DEG) -> list[list[float]]:
    """Raddrizza i lati quasi orizzontali o quasi verticali (entro `tol_deg`) di un poligono chiuso."""
    pts = [list(p) for p in pts]
    n = len(pts)
    for _ in range(2):
        for i in range(n):
            a, b = pts[i], pts[(i + 1) % n]
            ang = abs(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))) % 180
            if min(ang, 180 - ang) <= tol_deg:
                y = (a[1] + b[1]) / 2
                a[1] = b[1] = y
            elif abs(ang - 90) <= tol_deg:
                x = (a[0] + b[0]) / 2
                a[0] = b[0] = x
    return _clean(pts)


class SketchMixin:
    def sketch_to_2d(self, nome: str, path: str | None = None, content: str | None = None, filename: str = "schizzo.png",
                     larghezza_mm: float | None = None, altezza_mm: float | None = None, raddrizza: bool = True,
                     arrotonda_mm: float = 1.0) -> dict:
        """Schizzo -> profilo 2D importato nel progetto. La scala viene da larghezza_mm o altezza_mm del contorno (una sola)."""
        import ezdxf

        from .project import inside

        if (larghezza_mm is None) == (altezza_mm is None):
            raise NarwhalError("Serve una sola misura nota del contorno per la scala: larghezza_mm oppure altezza_mm (chiedila all'utente)")
        known = larghezza_mm if larghezza_mm is not None else altezza_mm
        if not known or known <= 0:
            raise NarwhalError("La misura nota deve essere positiva")
        if arrotonda_mm < 0:
            raise NarwhalError("arrotonda_mm non può essere negativo")
        with tempfile.TemporaryDirectory(prefix="narwhal-sketch-") as td:
            if content:
                if not filename.lower().endswith(IMAGE_EXT):
                    raise NarwhalError(f"Formato immagine non gestito: {filename} ({', '.join(IMAGE_EXT)})")
                data = base64.b64decode(content)
                src = Path(td) / ("schizzo" + Path(filename).suffix.lower())
                src.write_bytes(data)
            elif path:
                src = self.resolve_input(path)
                if not src.name.lower().endswith(IMAGE_EXT):
                    raise NarwhalError(f"Formato immagine non gestito: {src.suffix} ({', '.join(IMAGE_EXT)})")
            else:
                raise NarwhalError("Indica il file dello schizzo (path) oppure il suo contenuto (content in base64)")
            if src.stat().st_size > MAX_IMAGE_MB * 2**20:
                raise NarwhalError(f"Immagine oltre {MAX_IMAGE_MB} MB")
            try:
                v = self.engine.vectorize_sketch(src)
            except Exception as exc:        # ValueError nel motore fake, WorkerError («sketch: ValueError: …») nel worker
                raise NarwhalError(str(exc).split("ValueError: ", 1)[-1]) from exc
        outline = straighten(v["outline"]) if raddrizza else v["outline"]
        xs, ys = [p[0] for p in outline], [p[1] for p in outline]
        span = (max(xs) - min(xs)) if larghezza_mm is not None else (max(ys) - min(ys))
        if span <= 0:
            raise NarwhalError("Contorno degenere nello schizzo")
        s = known / span
        x0, y1 = min(xs), max(ys)
        snap = (lambda q: round(q / arrotonda_mm) * arrotonda_mm) if arrotonda_mm else (lambda q: q)   # noqa: E731
        mm = lambda p: (snap((p[0] - x0) * s), snap((y1 - p[1]) * s))   # noqa: E731  Y verso l'alto, origine in basso a sinistra
        out_pts = [mm(p) for p in outline]
        holes_mm = []
        for h in v["holes"]:
            if "circle" in h:
                cx, cy, d = h["circle"]
                c = mm((cx, cy))
                holes_mm.append({"kind": "circle", "center": c, "d": snap(d * s) or d * s})
            else:
                pts = straighten(h["polygon"]) if raddrizza else h["polygon"]
                holes_mm.append({"kind": "polygon", "points": [mm(p) for p in pts]})
        p = self.project
        gen = p.path("generated")
        gen.mkdir(exist_ok=True)
        slug = safe_filename(nome)
        layer = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in nome)[:60] or "SCHIZZO"
        dxf = inside(p.root, gen / f"{slug}-schizzo.dxf")
        doc = ezdxf.new("R2010")
        doc.units = 4
        msp = doc.modelspace()
        msp.add_lwpolyline(out_pts, close=True, dxfattribs={"layer": layer})
        for h in holes_mm:
            if h["kind"] == "circle":
                msp.add_circle(h["center"], h["d"] / 2, dxfattribs={"layer": layer})
            else:
                msp.add_lwpolyline(h["points"], close=True, dxfattribs={"layer": layer})
        doc.saveas(str(dxf))
        imp = self.import_model(str(dxf))
        objs = [o for o in p.objects().values() if o.source_id == imp["source_id"]]
        warnings = ["schizzo: le misure vengono dalla scala data e sono approssimate; controllale prima di costruire il pezzo",
                    "la foto deve essere presa di fronte: la prospettiva non viene corretta"]
        if v["ignored"]:
            warnings.append(f"{v['ignored']} segni ignorati (scritte, quote, linee aperte o fuori dal contorno)")
        size = [round(max(q[0] for q in out_pts) - min(q[0] for q in out_pts), 1), round(max(q[1] for q in out_pts) - min(q[1] for q in out_pts), 1)]
        return {"status": "BOZZA", "object_id": objs[0].id if objs else None, "dxf": str(dxf.relative_to(p.root)), "size_mm": size,
                "vertices": len(out_pts), "holes": [(f"Ø{h['d']:g} in ({h['center'][0]:g}, {h['center'][1]:g})" if h["kind"] == "circle"
                                                     else f"poligono di {len(h['points'])} vertici") for h in holes_mm],
                "scale_mm_per_px": round(s, 4), "stroke_mm": round(v["stroke_px"] * s, 2), "rounding_mm": arrotonda_mm,
                "straightened": raddrizza, "replaced": imp.get("replaced"), "warnings": warnings, "preview_png": v.get("preview_png"),
                "next": "build_from_spec con shape extrude e outline {kind: 'object', object_id} (o revolve con profile_object)"}
