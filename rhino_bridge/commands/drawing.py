"""Geometria 2D: sezioni e viste. Tutto ciò che crea va su layer MCP::, il modello non si tocca.

ATTENZIONE: scritto senza Rhino a disposizione, da verificare in Rhino 8 (soprattutto le API
HiddenLineDrawing, che in RhinoCommon cambiano tra versioni).
"""

import json
import re

import scriptcontext as sc
import Rhino
import System
from Rhino.Geometry import Brep, Curve, Extrusion, Mesh, Point3d, Plane, SubD, Surface, Transform, Vector3d

from rhino_bridge.commands.model import _doc, _find, _user_text
from rhino_bridge.registry import command, CommandError

ITEM_PREFIX = "MCP::item::"
COUNTER_KEY = "MCP::counter"
VIEW_CURSOR_KEY = "MCP::view_cursor_x"
COPIED_USER_TEXT = ("codice_pezzo", "tipo_elemento", "spessore_mm", "materiale")


def _ensure_layer(doc, full_path):
    parent_id = System.Guid.Empty
    path = ""
    index = -1
    for part in full_path.split("::"):
        path = part if not path else path + "::" + part
        index = doc.Layers.FindByFullPath(path, -1)
        if index < 0:
            layer = Rhino.DocObjects.Layer()
            layer.Name = part
            if parent_id != System.Guid.Empty:
                layer.ParentLayerId = parent_id
            index = doc.Layers.Add(layer)
            if index < 0:
                raise CommandError("Impossibile creare il layer %s" % path)
        parent_id = doc.Layers[index].Id
    return index


def _next_number(doc):
    n = int(doc.Strings.GetValue(COUNTER_KEY) or 0) + 1
    doc.Strings.SetString(COUNTER_KEY, str(n))
    return n


def _slug(text):
    return re.sub(r"[^A-Za-z0-9_-]+", "-", str(text)).strip("-") or "x"


def _store_item(doc, item_id, meta):
    doc.Strings.SetString(ITEM_PREFIX + item_id, json.dumps(meta))


def _attributes(layer_index, source=None):
    attrs = Rhino.DocObjects.ObjectAttributes()
    attrs.LayerIndex = layer_index
    if source is not None:
        attrs.SetUserString("source_id", str(source.Id))
        for k, v in _user_text(source).items():
            if k in COPIED_USER_TEXT:
                attrs.SetUserString(k, v)
    return attrs


def _as_brep(geo):
    if isinstance(geo, Brep):
        return geo
    if isinstance(geo, (Extrusion, Surface)):
        return geo.ToBrep()
    return None


@command("make_section", long=True)
def make_section(params):
    """plane: {origin:[x,y,z], normal:[x,y,z]}. Intersezione esatta Brep/piano, curve unite per oggetto."""
    doc = _doc()
    objs = _find(doc, params.get("object_ids") or [])
    p = params.get("plane") or {}
    plane = Plane(Point3d(*p["origin"]), Vector3d(*p["normal"]))
    tol = doc.ModelAbsoluteTolerance

    item_id = "S%d-%s" % (_next_number(doc), _slug(params.get("label", "sezione")))
    layer_path = "MCP::Sezioni::" + item_id
    layer_index = _ensure_layer(doc, layer_path)

    per_object, skipped = [], []
    total = closed = 0
    for obj in objs:
        brep = _as_brep(obj.Geometry)
        if brep is None:
            skipped.append({"id": str(obj.Id), "type": str(obj.ObjectType), "reason": "tipo non supportato (blocchi/mesh non ancora gestiti)"})
            continue
        ok, curves, _points = Rhino.Geometry.Intersect.Intersection.BrepPlane(brep, plane, tol)
        joined = list(Curve.JoinCurves(curves, tol)) if ok and curves else []
        n_closed = 0
        for crv in joined:
            doc.Objects.AddCurve(crv, _attributes(layer_index, obj))
            n_closed += 1 if crv.IsClosed else 0
        per_object.append({"id": str(obj.Id), "curves": len(joined), "closed": n_closed})
        total += len(joined)
        closed += n_closed

    normal = Vector3d(*p["normal"])
    if abs(normal.Z) > 0.9:  # pianta: si guarda dall'alto
        view_dir = {"look": [0, 0, -1], "up": [0, 1, 0]}
    else:  # sezione verticale: si guarda contro la normale, Z in alto
        view_dir = {"look": [-normal.X, -normal.Y, -normal.Z], "up": [0, 0, 1]}
    meta = {"kind": "section", "item_id": item_id, "layer": layer_path, "plane": p, "view": view_dir,
            "object_ids": [str(o.Id) for o in objs], "label": params.get("label", "")}
    _store_item(doc, item_id, meta)
    doc.Views.Redraw()
    return {"item_id": item_id, "kind": "section", "layer": layer_path, "curve_count": total,
            "closed_count": closed, "per_object": per_object, "skipped": skipped}


# direzione di vista -> (direzione di sguardo, vettore up)
_DIRECTIONS = {
    "top": ((0, 0, -1), (0, 1, 0)),
    "bottom": ((0, 0, 1), (0, -1, 0)),
    "front": ((0, 1, 0), (0, 0, 1)),
    "back": ((0, -1, 0), (0, 0, 1)),
    "right": ((-1, 0, 0), (0, 0, 1)),
    "left": ((1, 0, 0), (0, 0, 1)),
    "iso": ((-1, 1, -0.8), (0, 0, 1)),
}


def _viewport(direction, bbox):
    look, up = _DIRECTIONS[direction]
    look = Vector3d(*look)
    look.Unitize()
    radius = bbox.Diagonal.Length / 2.0 + 1.0
    vp = Rhino.DocObjects.ViewportInfo()
    vp.ChangeToParallelProjection(True)
    vp.SetCameraLocation(bbox.Center - look * (2.0 * radius))
    vp.SetCameraDirection(look)
    vp.SetCameraUp(Vector3d(*up))
    vp.SetFrustum(-radius, radius, -radius, radius, 0.1, 4.0 * radius)
    return vp


@command("make_view", long=True)
def make_view(params):
    """Make2D (HiddenLineDrawing) parallelo. Curve visibili/nascoste su layer separati, spostate a lato del modello."""
    doc = _doc()
    objs = _find(doc, params.get("object_ids") or [])
    direction = params.get("direction", "top")
    if direction not in _DIRECTIONS:
        raise CommandError("Direzione sconosciuta: %s (ammesse: %s)" % (direction, ", ".join(sorted(_DIRECTIONS))))
    hidden = bool(params.get("hidden_lines", True))
    tol = doc.ModelAbsoluteTolerance

    bbox = Rhino.Geometry.BoundingBox.Empty
    hlp = Rhino.Geometry.HiddenLineDrawingParameters()
    skipped = []
    added = 0
    for obj in objs:
        geo = obj.Geometry
        if isinstance(geo, (Brep, Extrusion, Mesh, SubD)):
            hlp.AddGeometry(geo, Transform.Identity, obj.Id)
            bbox = Rhino.Geometry.BoundingBox.Union(bbox, geo.GetBoundingBox(True))
            added += 1
        else:
            skipped.append({"id": str(obj.Id), "type": str(obj.ObjectType), "reason": "tipo non supportato (blocchi non ancora gestiti)"})
    if added == 0:
        raise CommandError("Nessun oggetto utilizzabile per la vista")
    hlp.SetViewport(_viewport(direction, bbox))
    hlp.AbsoluteTolerance = tol
    hlp.IncludeHiddenCurves = hidden
    hlp.Flatten = True
    drawing = Rhino.Geometry.HiddenLineDrawing.Compute(hlp, True)
    if drawing is None:
        raise CommandError("Make2D non ha prodotto risultati")

    visible_kind = Rhino.Geometry.HiddenLineDrawingSegment.Visibility.Visible
    curves = {"visible": [], "hidden": []}
    for seg in drawing.Segments:
        crv = seg.CurveGeometry
        if crv is None:
            continue
        key = "visible" if seg.SegmentVisibility == visible_kind else "hidden"
        curves[key].append(crv.DuplicateCurve())

    # sposta il disegno a destra del modello (e delle viste già create)
    all_curves = curves["visible"] + curves["hidden"]
    ubb = Rhino.Geometry.BoundingBox.Empty
    for c in all_curves:
        ubb = Rhino.Geometry.BoundingBox.Union(ubb, c.GetBoundingBox(True))
    cursor = doc.Strings.GetValue(VIEW_CURSOR_KEY)
    cursor = float(cursor) if cursor else doc.Objects.BoundingBox.Max.X + 10000.0
    move = Transform.Translation(cursor - ubb.Min.X, -ubb.Min.Y, -ubb.Min.Z)
    doc.Strings.SetString(VIEW_CURSOR_KEY, str(cursor + (ubb.Max.X - ubb.Min.X) + 5000.0))

    item_id = "V%d-%s" % (_next_number(doc), direction)
    layers = {k: "MCP::Viste::%s::%s" % (item_id, "Visibili" if k == "visible" else "Nascoste") for k in curves}
    counts = {}
    for key, lst in curves.items():
        li = _ensure_layer(doc, layers[key])
        for c in lst:
            c.Transform(move)
            doc.Objects.AddCurve(c, _attributes(li))
        counts[key] = len(lst)

    meta = {"kind": "view", "item_id": item_id, "direction": direction, "hidden_lines": hidden,
            "view": {"look": [0, 0, -1], "up": [0, 1, 0]},  # il Make2D è appiattito sul piano XY
            "layers": layers, "object_ids": [str(o.Id) for o in objs]}
    _store_item(doc, item_id, meta)
    doc.Views.Redraw()
    return {"item_id": item_id, "kind": "view", "direction": direction, "layers": layers,
            "visible_count": counts["visible"], "hidden_count": counts["hidden"], "skipped": skipped}


@command("list_drawing_items")
def list_drawing_items(params):
    doc = _doc()
    items = []
    for key in doc.Strings.GetKeys():
        if key.startswith(ITEM_PREFIX):
            items.append(json.loads(doc.Strings.GetValue(key)))
    return {"items": items}
