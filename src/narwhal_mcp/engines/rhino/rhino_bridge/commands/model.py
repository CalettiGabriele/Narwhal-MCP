"""Comandi di sola lettura sul modello aperto: ping, inspect_model, find_objects."""

import scriptcontext as sc
import Rhino

from rhino_bridge import BRIDGE_VERSION
from rhino_bridge.registry import command, CommandError

MCP_PREFIX = "MCP::"


def _doc():
    doc = sc.doc
    if doc is None:
        raise CommandError("Nessun documento Rhino aperto")
    return doc


def _layer_path(doc, obj):
    layer = doc.Layers.FindIndex(obj.Attributes.LayerIndex)
    return layer.FullPath if layer else ""


def _user_text(obj):
    coll = obj.Attributes.GetUserStrings()
    return {k: coll[k] for k in coll.AllKeys} if coll else {}


def _bbox(obj):
    bb = obj.Geometry.GetBoundingBox(True)
    if not bb.IsValid:
        return None
    return [bb.Min.X, bb.Min.Y, bb.Min.Z, bb.Max.X, bb.Max.Y, bb.Max.Z]


def _model_objects(doc):
    """Oggetti del modello originale: esclude cancellati e layer MCP::."""
    for obj in doc.Objects:
        if obj.IsDeleted:
            continue
        if _layer_path(doc, obj).startswith(MCP_PREFIX):
            continue
        yield obj


@command("ping")
def ping(params):
    doc = _doc()
    return {
        "bridge_version": BRIDGE_VERSION,
        "rhino_version": str(Rhino.RhinoApp.Version),
        "file": doc.Path or None,
        "units": str(doc.ModelUnitSystem),
        "tolerance": doc.ModelAbsoluteTolerance,
    }


@command("inspect_model")
def inspect_model(params):
    doc = _doc()
    layers = {}
    types = {}
    user_keys = {}
    xmin = ymin = zmin = float("inf")
    xmax = ymax = zmax = float("-inf")
    total = 0
    for obj in _model_objects(doc):
        total += 1
        lp = _layer_path(doc, obj)
        layers[lp] = layers.get(lp, 0) + 1
        t = str(obj.ObjectType)
        types[t] = types.get(t, 0) + 1
        for k in _user_text(obj):
            user_keys[k] = user_keys.get(k, 0) + 1
        bb = _bbox(obj)
        if bb:
            xmin, ymin, zmin = min(xmin, bb[0]), min(ymin, bb[1]), min(zmin, bb[2])
            xmax, ymax, zmax = max(xmax, bb[3]), max(ymax, bb[4]), max(zmax, bb[5])
    return {
        "object_count": total,
        "layers": [{"path": p, "objects": n} for p, n in sorted(layers.items())],
        "types": types,
        "user_text_keys": user_keys,
        "bbox": None if total == 0 or xmin == float("inf") else [xmin, ymin, zmin, xmax, ymax, zmax],
    }


def _contains(haystack, needle):
    return needle.lower() in (haystack or "").lower()


@command("find_objects")
def find_objects(params):
    """Filtri: layer/name (sottostringa), user_text {chiave: sottostringa}, object_type, bbox [6] (ingombro che interseca)."""
    doc = _doc()
    layer = params.get("layer")
    name = params.get("name")
    user_text = params.get("user_text") or {}
    otype = params.get("object_type")
    box = params.get("bbox")
    limit = int(params.get("limit", 200))
    out = []
    truncated = False
    for obj in _model_objects(doc):
        lp = _layer_path(doc, obj)
        if layer and not _contains(lp, layer):
            continue
        if name and not _contains(obj.Attributes.Name, name):
            continue
        if otype and str(obj.ObjectType).lower() != otype.lower():
            continue
        ut = _user_text(obj)
        if any(not _contains(ut.get(k), v) for k, v in user_text.items()):
            continue
        bb = _bbox(obj)
        if box and (
            bb is None
            or bb[3] < box[0] or bb[0] > box[3]
            or bb[4] < box[1] or bb[1] > box[4]
            or bb[5] < box[2] or bb[2] > box[5]
        ):
            continue
        if len(out) >= limit:
            truncated = True
            break
        out.append({
            "id": str(obj.Id),
            "layer": lp,
            "name": obj.Attributes.Name or "",
            "type": str(obj.ObjectType),
            "user_text": ut,
            "bbox": bb,
        })
    return {"objects": out, "count": len(out), "truncated": truncated}


def _find(doc, ids):
    import System

    objs, missing = [], []
    for i in ids:
        try:
            obj = doc.Objects.FindId(System.Guid(i))
        except Exception:  # noqa: BLE001  (GUID malformato)
            obj = None
        if obj is None or obj.IsDeleted:
            missing.append(i)
        else:
            objs.append(obj)
    if missing:
        raise CommandError("Oggetti non trovati: %s" % ", ".join(missing))
    return objs


def _geometry_details(obj):
    geo = obj.Geometry
    details = {}
    if isinstance(geo, Rhino.Geometry.Brep):
        details["faces"] = geo.Faces.Count
        details["is_solid"] = geo.IsSolid
        area = Rhino.Geometry.AreaMassProperties.Compute(geo)
        details["area"] = area.Area if area else None
        if geo.IsSolid:
            vol = Rhino.Geometry.VolumeMassProperties.Compute(geo)
            details["volume"] = vol.Volume if vol else None
    elif isinstance(geo, Rhino.Geometry.Curve):
        details["length"] = geo.GetLength()
        details["is_closed"] = geo.IsClosed
    elif isinstance(geo, Rhino.Geometry.Surface):
        area = Rhino.Geometry.AreaMassProperties.Compute(geo)
        details["area"] = area.Area if area else None
    return details


@command("describe_objects")
def describe_objects(params):
    doc = _doc()
    out = []
    for obj in _find(doc, params.get("ids") or []):
        out.append({
            "id": str(obj.Id),
            "layer": _layer_path(doc, obj),
            "name": obj.Attributes.Name or "",
            "type": str(obj.ObjectType),
            "user_text": _user_text(obj),
            "bbox": _bbox(obj),
            "geometry": _geometry_details(obj),
        })
    return {"objects": out}


_VIEWS = {
    "top": "Top",
    "front": "Front",
    "right": "Right",
    "iso": "Perspective",
}


@command("capture_selection")
def capture_selection(params):
    """PNG (base64) del viewport attivo con gli oggetti evidenziati. Ripristina vista e selezione."""
    import System
    from Rhino.Display import DefinedViewportProjection

    doc = _doc()
    objs = _find(doc, params.get("ids") or [])
    if not objs:
        raise CommandError("Nessun oggetto da mostrare")
    view_name = params.get("view", "iso")
    if view_name not in _VIEWS:
        raise CommandError("Vista sconosciuta: %s (ammesse: %s)" % (view_name, ", ".join(sorted(_VIEWS))))
    width, height = int(params.get("width", 1200)), int(params.get("height", 800))

    view = doc.Views.ActiveView
    vp = view.ActiveViewport
    prev_selected = [o.Id for o in doc.Objects.GetSelectedObjects(False, False)]
    bb = Rhino.Geometry.BoundingBox.Empty
    for o in objs:
        bb = Rhino.Geometry.BoundingBox.Union(bb, o.Geometry.GetBoundingBox(True))  # struct: usare la Union statica

    vp.PushViewProjection()
    try:
        doc.Objects.UnselectAll()
        for o in objs:
            doc.Objects.Select(o.Id)
        vp.SetProjection(getattr(DefinedViewportProjection, _VIEWS[view_name]), _VIEWS[view_name], False)
        if view_name == "iso":
            vp.SetCameraDirection(Rhino.Geometry.Vector3d(-1, 1, -0.8), False)
        vp.ZoomBoundingBox(bb)
        view.Redraw()
        bmp = view.CaptureToBitmap(System.Drawing.Size(width, height))
        stream = System.IO.MemoryStream()
        bmp.Save(stream, System.Drawing.Imaging.ImageFormat.Png)
        data = System.Convert.ToBase64String(stream.ToArray())
    finally:
        doc.Objects.UnselectAll()
        for i in prev_selected:
            doc.Objects.Select(i)
        vp.PopViewProjection()
        view.Redraw()
    return {"png_base64": data, "view": view_name, "width": width, "height": height}


@command("dump_metadata")
def dump_metadata(params):
    """Metadati compatti (senza geometria) a pagine, per i controlli di conformità."""
    doc = _doc()
    offset = int(params.get("offset", 0))
    limit = min(int(params.get("limit", 1000)), 2000)
    out = []
    total = 0
    for obj in _model_objects(doc):
        if total >= offset and len(out) < limit:
            out.append({
                "id": str(obj.Id),
                "layer": _layer_path(doc, obj),
                "name": obj.Attributes.Name or "",
                "type": str(obj.ObjectType),
                "user_text": _user_text(obj),
            })
        total += 1
    nxt = offset + limit if offset + limit < total else None
    return {"objects": out, "total": total, "next_offset": nxt}
