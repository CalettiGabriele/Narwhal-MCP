"""Sezioni, viste e anteprime."""

from ..domain.drawing import DrawingGeometry, DrawingItem
from ..domain.references import ReferencesError
from ..drawing.preview import preview_png
from .core import NarwhalError

VIEWS = {  # direzione di sguardo, vettore up
    "top": ([0, 0, -1], [0, 1, 0]), "bottom": ([0, 0, 1], [0, -1, 0]),
    "front": ([0, 1, 0], [0, 0, 1]), "back": ([0, -1, 0], [0, 0, 1]),
    "right": ([-1, 0, 0], [0, 0, 1]), "left": ([1, 0, 0], [0, 0, 1]),
    "iso": ([-1, 1, -0.8], [0, 0, 1]),
}


def _summary(item: DrawingItem, extra: dict | None = None) -> dict:
    g = item.geometry
    return {"item_id": item.id, "kind": item.kind, "label": item.label, "fidelity": g.fidelity.value, "warnings": g.warnings,
            "skipped": g.skipped, **(extra or {})}


class DrawingMixin:
    def make_section(self, selection_id: str, kind: str, value: float | None = None) -> dict:
        sel = self.require_selection(selection_id)
        try:
            plane = self.references().section_plane(kind, value)
        except ReferencesError as exc:
            raise NarwhalError(str(exc)) from exc
        normal = plane["normal"]
        if abs(normal[2]) > 0.9:   # pianta: si guarda dall'alto
            look, up = [0, 0, -1], [0, 1, 0]
        else:                       # sezione verticale: si guarda contro la normale, Z in alto
            look, up = [-normal[0], -normal[1], -normal[2]], [0, 0, 1]
        objs = self.project.get_objects(sel.object_ids)
        geom: DrawingGeometry = self.engine.section(objs, self.project.derived, plane["origin"], normal, look, up)
        label = f"{kind}-{value:g}" if value is not None else kind
        item = DrawingItem(id=self.project.new_id("S", label), kind="section", label=label, selection_id=selection_id,
                           params={"kind": kind, "value": value, "plane": plane}, object_ids=sel.object_ids, geometry=geom)
        self.project.save_drawing(item)
        return _summary(item, {"regions": len(geom.regions), "closed_count": len(geom.regions),
                               "open_curves": len(geom.lines.get("section", [])), "plane": plane,
                               "per_object": [{"id": i, "regions": sum(1 for r in geom.regions if r.source_id == i)} for i in sel.object_ids]})

    def make_view(self, selection_id: str, direction: str = "top", hidden_lines: bool = True) -> dict:
        sel = self.require_selection(selection_id)
        if direction not in VIEWS:
            raise NarwhalError(f"Direzione sconosciuta: {direction} (ammesse: {', '.join(VIEWS)})")
        look, up = VIEWS[direction]
        objs = self.project.get_objects(sel.object_ids)
        geom = self.engine.view(objs, self.project.derived, look, up, hidden_lines)
        item = DrawingItem(id=self.project.new_id("V", direction), kind="view", label=direction, selection_id=selection_id,
                           params={"direction": direction, "hidden_lines": hidden_lines}, object_ids=sel.object_ids, geometry=geom)
        self.project.save_drawing(item)
        return _summary(item, {"direction": direction, "visible_count": len(geom.lines.get("visible", [])),
                               "hidden_count": len(geom.lines.get("hidden", []))})

    def make_view_vec(self, selection_id: str, look: list[float], up: list[float], label: str, hidden_lines: bool = False) -> dict:
        """Vista con direzione di sguardo qualsiasi (es. faccia principale di una lamiera inclinata)."""
        sel = self.require_selection(selection_id)
        objs = self.project.get_objects(sel.object_ids)
        geom = self.engine.view(objs, self.project.derived, look, up, hidden_lines)
        item = DrawingItem(id=self.project.new_id("V", label), kind="view", label=label, selection_id=selection_id,
                           params={"look": look, "up": up, "hidden_lines": hidden_lines}, object_ids=sel.object_ids, geometry=geom)
        self.project.save_drawing(item)
        return _summary(item, {"visible_count": len(geom.lines.get("visible", []))})

    def list_drawing_items(self) -> dict:
        items = [{"item_id": i.id, "kind": i.kind, "label": i.label, "selection_id": i.selection_id, "fidelity": i.geometry.fidelity.value}
                 for i in self.project.drawings()]
        sheets = [{"item_id": s.id, "kind": "sheet", "format": s.format, "status": s.status, "views": [p.item_id for p in s.placed]}
                  for s in self.project.sheets()]
        return {"items": items + sheets}

    def preview_selection(self, ids: list[str], view: str = "iso") -> tuple[bytes, dict]:
        if view not in VIEWS:
            raise NarwhalError(f"Vista sconosciuta: {view} (ammesse: {', '.join(VIEWS)})")
        details = self.describe_objects(ids)
        objs = self.project.get_objects(ids)
        try:
            return self.render_shaded_png(ids, view), details          # anteprima ombreggiata: solo la selezione
        except (NarwhalError, ValueError):                              # solo curve 2D o troppi triangoli: fil di ferro come prima
            look, up = VIEWS[view]
            geom = self.engine.view(objs, self.project.derived, look, up, False)
            return preview_png(geom, f"{len(ids)} oggetti · vista {view}"), details
