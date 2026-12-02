"""Anteprime 3D ombreggiate: mesh compatte per il visualizzatore interattivo e immagine PNG per la chat."""

import json

from ..drawing import shade
from .core import NarwhalError

MAX_VIEWER_TRIANGLES = 500_000      # oltre, il visualizzatore resta in fil di ferro per gli oggetti che non entrano
MAX_PNG_OBJECTS = 400


class ShadingMixin:
    def _object_meshes(self, objs: list) -> tuple[dict[str, dict], list[str]]:
        """Mesh codificate per oggetto (cache in derived/mesh3d). La finezza dipende dalle dimensioni dell'oggetto, non dall'insieme."""
        cache = self.project.derived / "mesh3d"
        cache.mkdir(parents=True, exist_ok=True)
        missing = [o for o in objs if o.kind.value != "curve2d" and not (cache / f"{o.id}.json").is_file()]
        if missing:     # una sola chiamata al motore, con la finezza propria di ciascun oggetto
            defl = {o.id: min(50.0, max(0.02, sum((o.bbox[k + 3] - o.bbox[k]) ** 2 for k in range(3)) ** 0.5 / 500)) for o in missing}
            raw = self.engine.mesh3d(missing, self.project.derived, defl)
            for o in missing:
                enc = shade.encode_mesh(raw[o.id]) if raw.get(o.id) else None
                (cache / f"{o.id}.json").write_text(json.dumps(enc, separators=(",", ":")), encoding="utf-8")
        out, skipped = {}, []
        for o in objs:
            f = cache / f"{o.id}.json"
            enc = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None
            if enc:
                out[o.id] = enc
            elif o.kind.value != "curve2d":
                skipped.append(o.id)
        return out, skipped

    def model_meshes(self, sources: list[str] | None = None) -> tuple[list[dict], int]:
        """Mesh ombreggiabili degli oggetti dell'ambito per il visualizzatore, con tetto ai triangoli. -> (mesh, oggetti non ombreggiati)."""
        meshes, skipped = self._object_meshes(self.scope_objects(sources))
        out, total, over = [], 0, 0
        for oid, enc in meshes.items():
            if total + enc["tris"] > MAX_VIEWER_TRIANGLES:
                over += 1
                continue
            total += enc["tris"]
            out.append({"id": oid, **enc})
        return out, over + len(skipped)

    def render_shaded_png(self, ids: list[str], view: str = "iso", selected: list[str] | None = None, context: bool = False) -> bytes:
        """PNG ombreggiato di `ids` (con `context` anche il resto del modello attenuato). Errore se non c'è geometria 3D."""
        from .drawing_service import VIEWS

        if view not in VIEWS:
            raise NarwhalError(f"Vista sconosciuta: {view} (ammesse: {', '.join(VIEWS)})")
        objs = self.project.get_objects(ids)
        if context:
            known = {o.id for o in objs}
            objs = objs + [o for o in self.project.objects().values() if o.id not in known][:MAX_PNG_OBJECTS]
        meshes, _ = self._object_meshes(objs)
        if not meshes:
            raise NarwhalError("Nessuna geometria 3D da ombreggiare (solo curve 2D?)")
        look, up = VIEWS[view]
        n = len(ids)
        return shade.render_png(meshes, set(selected if selected is not None else (ids if context else ())), look, up,
                                caption=f"{n} {'oggetto' if n == 1 else 'oggetti'} · vista {view}")
