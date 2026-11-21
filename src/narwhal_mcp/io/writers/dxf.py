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
