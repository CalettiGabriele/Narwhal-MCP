"""Tavola: layout Rhino, viste in scala, retini/etichette, distinta, anteprima, export, cleanup.

ATTENZIONE: scritto senza Rhino a disposizione, da verificare in Rhino 8. Punti più fragili:
viewport dei dettagli, visibilità layer per dettaglio, FilePdf/ViewCaptureSettings, export DXF.
Il bridge non tocca mai oggetti fuori dai layer MCP::.
"""

import json
import math
import os

import scriptcontext as sc
import Rhino
import System
from Rhino.DocObjects import ActiveSpace
from Rhino.Geometry import Point2d, Point3d, Plane, Polyline, Vector3d

from rhino_bridge import dimplan
from rhino_bridge.commands.drawing import ITEM_PREFIX, _ensure_layer, _next_number, _slug, _store_item
from rhino_bridge.commands.model import _doc, _find, _user_text
from rhino_bridge.registry import command, CommandError

SHEET_LAYER = "MCP::Tavola::"
MM = Rhino.UnitSystem.Millimeters


class _Missing(dict):
    def __missing__(self, key):
        return "—"


def _meta(doc, item_id):
    raw = doc.Strings.GetValue(ITEM_PREFIX + str(item_id))
    if not raw:
        raise CommandError("Elemento sconosciuto: %s (vedi list_drawing_items)" % item_id)
    return json.loads(raw)


def _is_mcp(path):
    return path == "MCP" or path.startswith("MCP::")


def _page_view(doc, sheet):
    for pv in doc.Views.GetPageViews():
        if pv.PageName == sheet["item_id"]:
            return pv
    raise CommandError("Il layout %s non esiste più in Rhino (cleanup o chiuso a mano?)" % sheet["item_id"])


def _layer_index(doc, path):
    return doc.Layers.FindByFullPath(path, -1)


def _objects_on(doc, path):
    idx = _layer_index(doc, path)
    if idx < 0:
        return []
    return list(doc.Objects.FindByLayer(doc.Layers[idx]) or [])


def _delete_objects(doc, objs):
    n = 0
    for o in objs:
        if doc.Objects.Delete(o.Id, True):
            n += 1
    return n


class _Page(object):
    """Disegno in spazio carta, coordinate in mm di carta (origine in basso a sinistra)."""

    def __init__(self, doc, view, layer_index):
        self.doc, self.view, self.layer = doc, view, layer_index
        self.f = Rhino.RhinoMath.UnitScale(MM, doc.PageUnitSystem)

    def attrs(self):
        a = Rhino.DocObjects.ObjectAttributes()
        a.LayerIndex = self.layer
        a.ViewportId = self.view.MainViewport.Id
        a.Space = ActiveSpace.PageSpace
        return a

    def pt(self, x, y):
        return Point3d(x * self.f, y * self.f, 0)

    def line(self, x0, y0, x1, y1):
        return self.doc.Objects.AddLine(self.pt(x0, y0), self.pt(x1, y1), self.attrs())

    def rect(self, x0, y0, x1, y1):
        pl = Polyline([self.pt(x0, y0), self.pt(x1, y0), self.pt(x1, y1), self.pt(x0, y1), self.pt(x0, y0)])
        return self.doc.Objects.AddPolyline(pl, self.attrs())

    def text(self, s, x, y, h):
        return _add_text(self.doc, s, Plane(self.pt(x, y), Vector3d.ZAxis), h * self.f, self.attrs())


def _add_text(doc, s, plane, height, attrs):
    te = Rhino.Geometry.TextEntity.Create(s, plane, doc.DimStyles.Current, False, 0.0, 0.0)
    te.TextHeight = height
    return doc.Objects.AddText(te, attrs)


def _fit(text, width_mm, height_mm):
    """Tronca il testo alla larghezza disponibile (stima: 0.6 * altezza per carattere)."""
    n = max(1, int(width_mm / (height_mm * 0.6)))
    text = str(text)
    return text if len(text) <= n else text[: max(1, n - 1)] + "…"


@command("create_sheet")
def create_sheet(params):
    """Crea il layout con cornice, striscia laterale e cartiglio compilato (livello 1 di annotazione)."""
    doc = _doc()
    W, H = float(params["page"]["width"]), float(params["page"]["height"])
    m = float(params["margin"])
    strip = float(params["strip_width"])
    tbh = float(params["title_block_height"])
    fields = params["fields"]  # [[etichetta, valore], ...]

    sheet_id = "T%d-%s" % (_next_number(doc), _slug(params.get("code", "tavola")))
    layer_path = SHEET_LAYER + sheet_id
    li = _ensure_layer(doc, layer_path)
    f = Rhino.RhinoMath.UnitScale(MM, doc.PageUnitSystem)
    view = doc.Views.AddPageView(sheet_id, W * f, H * f)
    if view is None:
        raise CommandError("Rhino non ha creato il layout")
    page = _Page(doc, view, li)

    sx0 = W - m - strip
    page.rect(m, m, W - m, H - m)
    page.line(sx0, m, sx0, H - m)
    tb_top = m + tbh
    page.line(sx0, tb_top, W - m, tb_top)
    cols = 2
    rows = int(math.ceil(len(fields) / float(cols)))
    cw, ch = strip / cols, tbh / rows
    for i, (label, value) in enumerate(fields):
        x0 = sx0 + (i % cols) * cw
        y1 = tb_top - (i // cols) * ch
        page.rect(x0, y1 - ch, x0 + cw, y1)
        page.text(_fit(str(label).upper(), cw - 3, 1.6), x0 + 1.5, y1 - 3.6, 1.6)
        page.text(_fit(value, cw - 3, 2.5), x0 + 1.5, y1 - ch + 2.0, 2.5)

    meta = {
        "kind": "sheet", "item_id": sheet_id, "layer": layer_path, "fields": params.get("fields_dict", {}),
        "page": {"width": W, "height": H}, "margin": m, "strip": [sx0, m, W - m, H - m],
        "bom_zone": [sx0, tb_top, W - m, H - m],
        "usable": [m + 3, m + 3, sx0 - 3, H - m - 3],
        "shelf": {"x": m + 3, "y_top": H - m - 3, "row_h": 0.0},
        "placed": [], "bom_objects": [],
    }
    _store_item(doc, sheet_id, meta)
    view.Redraw()
    return {"item_id": sheet_id, "kind": "sheet", "layer": layer_path, "page": meta["page"], "usable": meta["usable"]}


def _dot(p, v):
    return p.X * v[0] + p.Y * v[1] + p.Z * v[2]


def _item_layers(item):
    return [item["layer"]] if item["kind"] == "section" else list(item["layers"].values())


@command("place_view")
def place_view(params):
    """Inserisce una sezione/vista come finestra di dettaglio in scala 1:N, con didascalia."""
    doc = _doc()
    sheet = _meta(doc, params["sheet_id"])
    item = _meta(doc, params["item_id"])
    if item["kind"] not in ("section", "view"):
        raise CommandError("%s non è una sezione o una vista" % item["item_id"])
    scale = float(params["scale"])
    page_view = _page_view(doc, sheet)
    look, up = item["view"]["look"], item["view"]["up"]
    xdir = [up[1] * -look[2] - up[2] * -look[1], up[2] * -look[0] - up[0] * -look[2], up[0] * -look[1] - up[1] * -look[0]]

    bbox = Rhino.Geometry.BoundingBox.Empty
    for path in _item_layers(item):
        for o in _objects_on(doc, path):
            bbox = Rhino.Geometry.BoundingBox.Union(bbox, o.Geometry.GetBoundingBox(True))
    if not bbox.IsValid:
        raise CommandError("%s non contiene geometria" % item["item_id"])
    corners = bbox.GetCorners()
    xs = [_dot(c, xdir) for c in corners]
    ys = [_dot(c, up) for c in corners]
    mm = Rhino.RhinoMath.UnitScale(doc.ModelUnitSystem, MM)
    pw = (max(xs) - min(xs)) * mm / scale + 16.0
    ph = (max(ys) - min(ys)) * mm / scale + 18.0

    ux0, uy0, ux1, uy1 = sheet["usable"]
    if params.get("position"):
        cx, cy = params["position"]
        x, ytop = cx - pw / 2.0, cy + ph / 2.0
    else:
        shelf = sheet["shelf"]
        x, ytop = shelf["x"], shelf["y_top"]
        if x + pw > ux1:  # nuova riga
            ytop -= shelf["row_h"]
            x = ux0
            shelf["row_h"] = 0.0
        if x + pw > ux1 or ytop - ph < uy0:
            raise CommandError(
                "Non entra nell'area utile (%.0f x %.0f mm): usa una scala più piccola o un formato maggiore" % (pw, ph)
            )
        shelf["x"], shelf["y_top"] = x + pw + 4.0, ytop
        shelf["row_h"] = max(shelf["row_h"], ph + 4.0)
    rect = [x, ytop - ph, x + pw, ytop]

    detail = page_view.AddDetailView(
        item["item_id"], Point2d(x + 4, rect[1] + 10), Point2d(x + pw - 4, ytop - 4),
        Rhino.Display.DefinedViewportProjection.Top,
    )
    if detail is None:
        raise CommandError("Rhino non ha creato la finestra di dettaglio")
    vp = detail.Viewport
    vp.ChangeToParallelProjection(True)
    lookv, upv = Vector3d(*look), Vector3d(*up)
    center = bbox.Center
    info = Rhino.DocObjects.ViewportInfo(vp)
    info.SetCameraLocation(center - lookv * bbox.Diagonal.Length)
    info.SetCameraDirection(lookv)
    info.SetCameraUp(upv)
    vp.SetViewProjection(info, True)
    detail.CommitViewportChanges()
    detail.DetailGeometry.SetScale(scale, MM, 1.0, MM)
    detail.DetailGeometry.IsProjectionLocked = True
    detail.CommitChanges()

    # nel dettaglio resta visibile solo l'elemento (e i genitori dei suoi layer)
    keep = [p.lower() for p in _item_layers(item)]
    vid = detail.Viewport.Id
    for i in range(doc.Layers.Count):
        layer = doc.Layers[i]
        if layer.IsDeleted:
            continue
        fp = layer.FullPath.lower()
        visible = any(fp == k or fp.startswith(k + "::") or k.startswith(fp + "::") for k in keep)
        layer.SetPerViewportVisible(vid, visible)
        doc.Layers.Modify(layer, i, True)

    page = _Page(doc, page_view, _layer_index(doc, sheet["layer"]))
    caption = "%s · 1:%g" % (item.get("label") or item["item_id"], scale)
    page.text(_fit(caption, pw - 8, params.get("caption_height", 3.0)), x + 4, rect[1] + 3, params.get("caption_height", 3.0))

    sheet["placed"].append({"item_id": item["item_id"], "kind": item["kind"], "scale": scale,
                            "rect": rect, "detail_id": str(detail.Id)})
    _store_item(doc, sheet["item_id"], sheet)
    page_view.Redraw()
    return {"sheet_id": sheet["item_id"], "item_id": item["item_id"], "scale": scale,
            "rect": rect, "detail_id": str(detail.Id)}


@command("annotate_sheet", long=True)
def annotate_sheet(params):
    """Livello 1-2: retini sulle regioni tagliate (per materiale) ed etichette pezzo. Rigenerabile."""
    doc = _doc()
    sheet = _meta(doc, params["sheet_id"])
    rules = params.get("rules") or ["retini", "etichette"]
    hatch_cfg = params.get("hatch") or {}
    quote_cfg = params.get("quote") or {}
    refs = params.get("refs") or {}
    notes = []
    dimensioned = 0
    label_cfg = params.get("label") or {}
    tol = doc.ModelAbsoluteTolerance
    mm = Rhino.RhinoMath.UnitScale(doc.ModelUnitSystem, MM)
    hatched = labelled = 0
    skipped = []

    for placed in sheet["placed"]:
        if placed["kind"] != "section":
            skipped.append({"item_id": placed["item_id"], "reason": "etichette e retini solo per sezioni"})
            continue
        item = _meta(doc, placed["item_id"])
        scale = placed["scale"]
        hatch_layer, label_layer = item["layer"] + "::Retini", item["layer"] + "::Etichette"
        for path in (hatch_layer, label_layer, item["layer"] + "::Quote"):
            _delete_objects(doc, _objects_on(doc, path))

        by_source = {}
        for o in _objects_on(doc, item["layer"]):
            g = o.Geometry
            if isinstance(g, Rhino.Geometry.Curve) and g.IsClosed and g.IsPlanar(tol):
                by_source.setdefault(o.Attributes.GetUserString("source_id"), []).append(o)

        look, up = item["view"]["look"], item["view"]["up"]
        zax = Vector3d(-look[0], -look[1], -look[2])
        xax = Vector3d.CrossProduct(Vector3d(*up), zax)

        for source_id, objs in by_source.items():
            ut = {k: objs[0].Attributes.GetUserString(k) for k in ("codice_pezzo", "tipo_elemento", "spessore_mm", "materiale")}
            curves = [o.Geometry for o in objs]
            if "retini" in rules:
                spec = (hatch_cfg.get("by_material") or {}).get(ut.get("materiale")) or hatch_cfg.get("default") or {}
                idx = doc.HatchPatterns.FindName(spec.get("pattern", "Hatch1"))
                if idx < 0:
                    idx = doc.HatchPatterns.CurrentHatchPatternIndex
                hs = Rhino.Geometry.Hatch.Create(
                    curves, idx, math.radians(float(spec.get("angle_deg", 45))),
                    float(spec.get("scale_page", 1.0)) * scale / mm, tol,
                )
                attrs = Rhino.DocObjects.ObjectAttributes()
                attrs.LayerIndex = _ensure_layer(doc, hatch_layer)
                for h in hs or []:
                    doc.Objects.AddHatch(h, attrs)
                    hatched += 1
            if "etichette" in rules:
                biggest = max(curves, key=lambda c: Rhino.Geometry.AreaMassProperties.Compute(c).Area)
                centroid = Rhino.Geometry.AreaMassProperties.Compute(biggest).Centroid
                text = (label_cfg.get("format") or "{codice_pezzo}").format_map(_Missing({k: v or "—" for k, v in ut.items()}))
                attrs = Rhino.DocObjects.ObjectAttributes()
                attrs.LayerIndex = _ensure_layer(doc, label_layer)
                height = float(label_cfg.get("height_page_mm", 2.5)) * scale / mm
                _add_text(doc, text, Plane(centroid, xax, Vector3d(*up)), height, attrs)
                labelled += 1
        if "quote" in rules and by_source:
            dimensioned += _add_quotes(doc, item, scale, by_source, refs, quote_cfg, notes)

    # note sulle quote non create: restano sul foglio, in fondo alla striscia laterale
    page_view = _page_view(doc, sheet)
    page = _Page(doc, page_view, _layer_index(doc, sheet["layer"]))
    for gid in sheet.get("dim_note_objects", []):
        doc.Objects.Delete(System.Guid(gid), True)
    zx0, zy0, zx1, _zy1 = sheet["bom_zone"]
    shown = (["QUOTE: " + n for n in notes[:4]] + (["…e altre %d note sulle quote" % (len(notes) - 4)] if len(notes) > 4 else [])) if "quote" in rules else []
    ids = []
    for i, line in enumerate(shown):
        ids.append(page.text(_fit(line, zx1 - zx0 - 4, 1.8), zx0 + 2, zy0 + 2 + 3.0 * i, 1.8))
    sheet["dim_note_objects"] = [str(g) for g in ids if g]
    sheet["dim_notes_count"] = len(shown)
    _store_item(doc, sheet["item_id"], sheet)
    doc.Views.Redraw()
    return {"sheet_id": sheet["item_id"], "hatched": hatched, "labelled": labelled, "dimensioned": dimensioned,
            "notes": notes, "skipped": skipped}


def _make_dimstyle(height, arrow):
    ds = Rhino.DocObjects.DimensionStyle()
    ds.TextHeight = height
    ds.ArrowLength = arrow
    ds.LengthResolution = 0
    return ds


def _add_quotes(doc, item, scale, groups, refs, cfg, notes):
    """Quote del livello 3 per una sezione. Ritorna il numero di quote create; i problemi vanno in notes."""
    mm = Rhino.RhinoMath.UnitScale(doc.ModelUnitSystem, MM)
    k = scale / mm  # unità modello per mm di carta
    height = float(cfg.get("height_page_mm", 2.5)) * k
    offset0 = float(cfg.get("offset_page_mm", 8)) * k
    step = float(cfg.get("step_page_mm", 7)) * k
    layer = _ensure_layer(doc, item["layer"] + "::Quote")
    attrs = Rhino.DocObjects.ObjectAttributes()
    attrs.LayerIndex = layer
    ds = _make_dimstyle(height, height)
    look, up = item["view"]["look"], item["view"]["up"]
    xdir, vdir = dimplan.view_axes(look, up)
    xv, vv = Vector3d(*xdir), Vector3d(*vdir)
    plane_x = xv
    maxp = int(cfg.get("max_pieces_per_section", 6))

    items = list(groups.items())
    if len(items) > maxp:
        notes.append("%s: %d pezzi (oltre %d): solo quote d'ingombro complessivo, niente quote per pezzo" % (item["item_id"], len(items), maxp))
        items = [("complessivo", [o for _sid, objs in items for o in objs])]
    created = 0
    for source_id, objs in items:
        bb = Rhino.Geometry.BoundingBox.Empty
        for o in objs:
            bb = Rhino.Geometry.BoundingBox.Union(bb, o.Geometry.GetBoundingBox(True))
        label = objs[0].Attributes.GetUserString("codice_pezzo") or str(source_id)[:8]
        dims, dnotes = dimplan.plan(
            look, up, [bb.Min.X, bb.Min.Y, bb.Min.Z], [bb.Max.X, bb.Max.Y, bb.Max.Z], refs,
            "%s/%s" % (item["item_id"], label),
        )
        notes.extend(dnotes)
        c = bb.Center
        plane = Plane(c, xv, vv)

        def pt(uv):
            return c + xv * uv[0] + vv * uv[1]

        for d in dims:
            try:
                a, b = pt(d["p1"]), pt(d["p2"])
                mid = (a + b) / 2.0
                off = offset0 + step * (d["stack"] - 1)
                on_line = mid + (vv * -off if d["side"] == "bottom" else xv * -off)
                dim = Rhino.Geometry.LinearDimension.Create(
                    Rhino.Geometry.AnnotationType.Aligned, ds, plane, plane_x, a, b, on_line, 0.0
                )
                doc.Objects.AddLinearDimension(dim, attrs)
                created += 1
                if d["ref_label"]:
                    _add_text(doc, d["ref_label"], Plane(a, xv, vv), height, attrs)
            except Exception as exc:  # noqa: BLE001
                notes.append("%s/%s: quota %s non creata (%s)" % (item["item_id"], label, d["kind"], exc))
    return created


_BOM_WEIGHTS = {"codice": 0.26, "descrizione": 0.34, "spessore_mm": 0.12, "materiale": 0.16, "qta": 0.12}
_BOM_LABELS = {"codice": "CODICE", "descrizione": "DESCRIZIONE", "spessore_mm": "SP. mm", "materiale": "MATERIALE", "qta": "Q.TÀ"}


@command("draw_bom")
def draw_bom(params):
    """Disegna la distinta nella striscia laterale, sopra il cartiglio, con le note di avviso sotto."""
    doc = _doc()
    sheet = _meta(doc, params["sheet_id"])
    page = _Page(doc, _page_view(doc, sheet), _layer_index(doc, sheet["layer"]))
    for gid in sheet.get("bom_objects", []):
        doc.Objects.Delete(System.Guid(gid), True)
    created = []

    cols, rows, notes = params["columns"], params["rows"], params.get("notes") or []
    x0, y0, x1, ytop = sheet["bom_zone"]
    x0, x1, ytop, y0 = x0 + 2, x1 - 2, ytop - 2, y0 + 2
    weights = [_BOM_WEIGHTS.get(c, 1.0 / len(cols)) for c in cols]
    total = sum(weights)
    xs = [x0]
    for w in weights:
        xs.append(xs[-1] + (x1 - x0) * w / total)
    rh, th = 5.0, 1.8
    notes_h = 3.0 * len(notes) + 3.0 * sheet.get("dim_notes_count", 0)
    capacity = int((ytop - y0 - notes_h) / rh) - 1
    shown = rows[: max(capacity, 0)]
    y = ytop
    for r, record in enumerate([None] + shown):
        for c, key in enumerate(cols):
            created.append(page.rect(xs[c], y - rh, xs[c + 1], y))
            value = _BOM_LABELS.get(key, key) if record is None else record.get(key, "")
            created.append(page.text(_fit(value, xs[c + 1] - xs[c] - 2, th), xs[c] + 1, y - rh + 1.6, th))
        y -= rh
    truncated = len(rows) - len(shown)
    lines = list(notes)
    if truncated > 0:
        lines.append("DISTINTA TRONCATA: %d righe non mostrate" % truncated)
    for line in lines:
        y -= 3.0
        if y < y0:
            break
        created.append(page.text(_fit(line, x1 - x0, th), x0, y, th))
    sheet["bom_objects"] = [str(g) for g in created if g]
    _store_item(doc, sheet["item_id"], sheet)
    page.view.Redraw()
    return {"sheet_id": sheet["item_id"], "rows_shown": len(shown), "rows_truncated": max(truncated, 0)}


@command("capture_sheet")
def capture_sheet(params):
    """PNG (base64) del layout. Ripristina la vista attiva."""
    doc = _doc()
    sheet = _meta(doc, params["sheet_id"])
    view = _page_view(doc, sheet)
    W, H = sheet["page"]["width"], sheet["page"]["height"]
    width = int(params.get("width", 1600))
    height = int(round(width * H / W))
    prev = doc.Views.ActiveView
    try:
        doc.Views.ActiveView = view
        f = Rhino.RhinoMath.UnitScale(MM, doc.PageUnitSystem)
        view.MainViewport.ZoomBoundingBox(Rhino.Geometry.BoundingBox(0, 0, 0, W * f, H * f, 0))
        view.Redraw()
        bmp = view.CaptureToBitmap(System.Drawing.Size(width, height))
        stream = System.IO.MemoryStream()
        bmp.Save(stream, System.Drawing.Imaging.ImageFormat.Png)
        data = System.Convert.ToBase64String(stream.ToArray())
    finally:
        if prev is not None:
            doc.Views.ActiveView = prev
    return {"png_base64": data, "width": width, "height": height}


def _unique_path(folder, base, ext, overwrite):
    path = os.path.join(folder, base + "." + ext)
    n = 2
    while not overwrite and os.path.exists(path):
        path = os.path.join(folder, "%s-%d.%s" % (base, n, ext))
        n += 1
    return path


def _export_pdf(doc, view, path, W, H):
    try:
        dpi = 300.0
        size = System.Drawing.Size(int(W / 25.4 * dpi), int(H / 25.4 * dpi))
        settings = Rhino.Display.ViewCaptureSettings(view, size, dpi)
        settings.RasterMode = False  # vettoriale
        settings.OutputColor = Rhino.Display.ViewCaptureSettings.ColorMode.PrintColor
        pdf = Rhino.FileIO.FilePdf.Create()
        pdf.AddPage(settings)
        if not pdf.Write(path):
            raise RuntimeError("Write ha restituito False")
    except Exception as exc:  # noqa: BLE001
        raise CommandError(
            "Export PDF non riuscito (%s). API FilePdf da verificare in Rhino 8; in alternativa stampa il layout %s a mano."
            % (exc, view.PageName)
        )


def _export_dxf(doc, sheet, path):
    prev = [o.Id for o in doc.Objects.GetSelectedObjects(False, False)]
    try:
        doc.Objects.UnselectAll()
        paths = [sheet["layer"]]
        for placed in sheet["placed"]:
            paths.extend(_item_layers(_meta(doc, placed["item_id"])))
        for lp in paths:
            idx = _layer_index(doc, lp)
            if idx < 0:
                continue
            prefix = lp.lower()
            for i in range(doc.Layers.Count):
                layer = doc.Layers[i]
                if not layer.IsDeleted and (layer.FullPath.lower() == prefix or layer.FullPath.lower().startswith(prefix + "::")):
                    for o in doc.Objects.FindByLayer(layer) or []:
                        doc.Objects.Select(o.Id)
        Rhino.RhinoApp.RunScript('-_Export "%s" _Enter' % path, False)
        if not os.path.exists(path):
            raise CommandError("Export DXF non riuscito: il comando Export non ha prodotto il file")
    finally:
        doc.Objects.UnselectAll()
        for i in prev:
            doc.Objects.Select(i)


@command("export_sheet", long=True)
def export_sheet(params):
    doc = _doc()
    sheet = _meta(doc, params["sheet_id"])
    view = _page_view(doc, sheet)
    folder = params.get("folder") or (os.path.dirname(doc.Path) if doc.Path else None)
    if not folder:
        raise CommandError("Il file non è salvato: indica una cartella di export")
    folder = os.path.expanduser(folder)
    if not os.path.isdir(folder):
        os.makedirs(folder)
    pattern = params.get("filename") or "{codice_tavola}_rev{revisione}"
    base = _slug(pattern.format_map(_Missing(sheet.get("fields", {}))))
    W, H = sheet["page"]["width"], sheet["page"]["height"]
    outputs = []
    for fmt in params.get("formats") or ["pdf"]:
        path = _unique_path(folder, base, fmt, bool(params.get("overwrite", False)))
        if fmt == "pdf":
            _export_pdf(doc, view, path, W, H)
        elif fmt == "dxf":
            _export_dxf(doc, sheet, path)
        else:
            raise CommandError("Formato non supportato: %s" % fmt)
        outputs.append(path)
    return {"sheet_id": sheet["item_id"], "files": outputs}


@command("cleanup")
def cleanup(params):
    """Rimuove solo ciò che sta su layer MCP:: (e le relative chiavi MCP:: del documento)."""
    doc = _doc()
    scope = params.get("scope")
    removed = 0
    if scope == "tavola":
        sheet = _meta(doc, params["sheet_id"])
        for pv in doc.Views.GetPageViews():
            if pv.PageName == sheet["item_id"]:
                pv.Close()
        removed += _delete_objects(doc, _objects_on(doc, sheet["layer"]))
        idx = _layer_index(doc, sheet["layer"])
        if idx >= 0:
            doc.Layers.Delete(idx, True)
        doc.Strings.Delete(ITEM_PREFIX + sheet["item_id"])
        return {"scope": scope, "removed_objects": removed}
    if scope != "sessione":
        raise CommandError("Ambito sconosciuto: %s (tavola | sessione)" % scope)

    sheet_ids = []
    for key in doc.Strings.GetKeys():
        if key.startswith(ITEM_PREFIX):
            if json.loads(doc.Strings.GetValue(key)).get("kind") == "sheet":
                sheet_ids.append(key[len(ITEM_PREFIX):])
    for pv in doc.Views.GetPageViews():
        if pv.PageName in sheet_ids:
            pv.Close()
    doomed = [o for o in doc.Objects if not o.IsDeleted
              and _is_mcp(doc.Layers.FindIndex(o.Attributes.LayerIndex).FullPath)]
    removed += _delete_objects(doc, doomed)
    layers = [(doc.Layers[i].FullPath, i) for i in range(doc.Layers.Count)
              if not doc.Layers[i].IsDeleted and _is_mcp(doc.Layers[i].FullPath)]
    for _path, i in sorted(layers, key=lambda t: -t[0].count("::")):
        doc.Layers.Delete(i, True)
    for key in list(doc.Strings.GetKeys()):
        if key.startswith("MCP::"):
            doc.Strings.Delete(key)
    doc.Views.Redraw()
    return {"scope": scope, "removed_objects": removed, "removed_layers": len(layers)}
