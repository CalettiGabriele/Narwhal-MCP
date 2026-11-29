"""DXF della tavola (ezdxf): un layer per tipo di linea, coordinate in mm di carta."""

from pathlib import Path

import ezdxf
from ezdxf import units
from ezdxf.enums import TextEntityAlignment

from ...drawing.scene import STYLES, Line, Scene, Text

LAYER_NAMES = {"cornice": "FRAME", "cartiglio": "TITLEBLOCK", "visible": "VISIBLE", "hidden": "HIDDEN", "section": "SECTION",
               "retino": "HATCH", "quote": "DIM", "testo": "TEXT", "bozza": "DRAFT", "evidenza": "HIGHLIGHT"}
ACI = {"cornice": 7, "cartiglio": 8, "visible": 7, "hidden": 8, "section": 7, "retino": 8, "quote": 5, "testo": 7, "bozza": 1, "evidenza": 30}
VALID_LW = [0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100, 106, 120, 140, 158, 200, 211]


def _lineweight(width_mm: float) -> int:
    return min(VALID_LW, key=lambda w: abs(w - width_mm * 100))


def write_dxf(scene: Scene, path: Path, title: str = "") -> None:
    doc = ezdxf.new("R2010", setup=True)
    doc.units = units.MM
    for key, name in LAYER_NAMES.items():
        st = STYLES[key]
        doc.layers.add(name, color=ACI[key], linetype="DASHED" if st.dash else "Continuous", lineweight=_lineweight(st.width))
    msp = doc.modelspace()
    for item in scene.items:
        name = LAYER_NAMES[item.layer]
        if isinstance(item, Line):
            msp.add_lwpolyline(item.points, close=item.closed, dxfattribs={"layer": name})
        elif isinstance(item, Text):
            t = msp.add_text(item.text, height=item.height, rotation=item.rotation, dxfattribs={"layer": name})
            align = TextEntityAlignment.MIDDLE_CENTER if item.anchor == "center" else TextEntityAlignment.BOTTOM_LEFT
            t.set_placement((item.x, item.y), align=align)
    doc.saveas(str(path))


CUT_DEFAULT_LAYERS = {"taglio": "CUT", "incisione": "ENGRAVE", "piega": "BEND"}
CUT_NOTE_LAYER = "NOTE"
_CUT_ACI = {"taglio": 1, "incisione": 5, "piega": 3}


def write_cut_dxf(path: Path, outer: list[tuple[float, float]], holes: list[list[tuple[float, float]]],
                  layers: dict[str, str] | None = None, note: str = "", engrave: list[list[tuple[float, float]]] | None = None,
                  engrave_text: list[tuple[float, float, float, str]] | None = None) -> dict[str, str]:
    """DXF per taglio laser/waterjet: unità mm, contorno e aperture come polilinee chiuse sul layer di taglio.

    Il layer NOTE contiene solo un'etichetta (codice, stato, direzione) fuori dal pezzo e non va lavorato. Ritorna i nomi dei layer usati.
    """
    from ezdxf.lldxf.validator import is_valid_layer_name

    names = {**CUT_DEFAULT_LAYERS, **{k: v for k, v in (layers or {}).items() if k in CUT_DEFAULT_LAYERS}}
    for name in [*names.values(), CUT_NOTE_LAYER]:
        if not is_valid_layer_name(name):
            raise ValueError(f"Nome di layer DXF non valido nel profilo d'officina: «{name}»")
    doc = ezdxf.new("R2010", setup=True)
    doc.units = units.MM
    for key, name in names.items():
        doc.layers.add(name, color=_CUT_ACI[key])
    doc.layers.add(CUT_NOTE_LAYER, color=8)
    msp = doc.modelspace()
    for loop in [outer, *holes]:
        msp.add_lwpolyline(loop, close=True, dxfattribs={"layer": names["taglio"]})
    for line in engrave or []:        # marcature: linee di posizionamento dei pezzi da saldare, sul layer di incisione
        msp.add_lwpolyline(line, close=len(line) > 2, dxfattribs={"layer": names["incisione"]})
    for x, y, h, text in engrave_text or []:
        t = msp.add_text(text, height=h, dxfattribs={"layer": names["incisione"]})
        t.set_placement((x, y), align=TextEntityAlignment.MIDDLE_CENTER)
    if note:
        t = msp.add_text(note, height=6.0, dxfattribs={"layer": CUT_NOTE_LAYER})
        t.set_placement((0.0, -15.0), align=TextEntityAlignment.TOP_LEFT)
    doc.saveas(str(path))
    return names


def write_nest_dxf(path: Path, sheet: tuple[float, float], parts: list[dict], layers: dict[str, str] | None = None, note: str = "") -> None:
    """Un foglio di nesting: contorno del foglio ed etichette sul layer NOTE, contorni dei pezzi sul layer di taglio.

    `parts`: {outer, inner (poligoni shapely con origine nell'angolo in basso a sinistra), x, y, rotated, label}."""
    from ezdxf.lldxf.validator import is_valid_layer_name

    names = {**CUT_DEFAULT_LAYERS, **{k: v for k, v in (layers or {}).items() if k in CUT_DEFAULT_LAYERS}}
    for name in [*names.values(), CUT_NOTE_LAYER]:
        if not is_valid_layer_name(name):
            raise ValueError(f"Nome di layer DXF non valido nel profilo d'officina: «{name}»")
    doc = ezdxf.new("R2010", setup=True)
    doc.units = units.MM
    for key, name in names.items():
        doc.layers.add(name, color=_CUT_ACI[key])
    doc.layers.add(CUT_NOTE_LAYER, color=8)
    msp = doc.modelspace()
    L, W = sheet
    msp.add_lwpolyline([(0, 0), (L, 0), (L, W), (0, W)], close=True, dxfattribs={"layer": CUT_NOTE_LAYER})
    for p in parts:
        h = p["outer"].bounds[3] - p["outer"].bounds[1]

        def tr(pt, p=p, h=h):
            x, y = pt
            if p["rotated"]:
                x, y = h - y, x
            return (round(p["x"] + x, 4), round(p["y"] + y, 4))

        for poly in [p["outer"], *p["inner"]]:
            msp.add_lwpolyline([tr(c) for c in list(poly.exterior.coords)[:-1]], close=True, dxfattribs={"layer": names["taglio"]})
        c = p["outer"].representative_point()
        t = msp.add_text(str(p["label"]), height=8.0, dxfattribs={"layer": CUT_NOTE_LAYER})
        t.set_placement(tr((c.x, c.y)), align=TextEntityAlignment.MIDDLE_CENTER)
    if note:
        t = msp.add_text(note, height=10.0, dxfattribs={"layer": CUT_NOTE_LAYER})
        t.set_placement((0.0, -15.0), align=TextEntityAlignment.TOP_LEFT)
    doc.saveas(str(path))
