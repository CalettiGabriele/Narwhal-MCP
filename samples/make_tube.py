"""Tubo piegato di prova (battagliola in tubo 316L, Ø33,7 × 2): creato da zero.

Uso: uv run python samples/make_tube.py  ->  samples/battagliola_316l.step (+ .narwhal.json con i dati di produzione).
`tube_shape` serve anche ai test: `analytic=True` produce cilindri e tori analitici (come l'export STEP di un CAD),
`analytic=False` superfici di estrusione e di rivoluzione (come uno sweep di OpenCASCADE).
"""

import json
import os
from pathlib import Path

from narwhal_mcp.engines.native.builders import _sub, path_segments, tube_shape as _tube_shape, write_step  # noqa: F401

OUT = Path(__file__).parent
# percorso della linea d'asse (vertici in mm) e raggio di piega: tre curve in tre piani diversi
VERTICES = [(0, 0, 0), (600, 0, 0), (600, 400, 0), (600, 400, 300), (900, 700, 300)]
BEND_RADIUS = 50.0
OD, WALL = 33.7, 2.0
def tube_shape(vertices=VERTICES, radius=BEND_RADIUS, od=OD, wall=WALL, analytic=True):
    return _tube_shape(vertices, radius, od, wall, analytic)


def primitives_of_path(vertices=VERTICES, radius=BEND_RADIUS, od=OD, wall=WALL, solid=False) -> dict:
    """Primitive attese dall'estrazione (cilindri e tori) per lo stesso percorso: serve ai test senza OCC."""
    cyl, tor = [], []
    radii = [od / 2] if solid else [od / 2, od / 2 - wall]
    for s in path_segments(vertices, radius):
        for r in radii:
            if s[0] == "l":
                cyl.append({"p0": list(s[1]), "p1": list(s[2]), "r": r})
            else:
                _, a, _, _, centre, axis, ang = s
                tor.append({"center": list(centre), "axis": list(axis), "radial0": list(_sub(a, centre)), "u0": 0.0, "u1": ang,
                            "R": radius, "r": r})
    return {"cylinders": cyl, "tori": tor, "planes": 2, "unrecognized": 0}


def main() -> None:
    os.dup2(2, 1)   # OCC scrive sullo stdout: solo nello script, non nei test
    write_step(tube_shape(), OUT / "battagliola_316l.step", "Battagliola tubo 316L")
    (OUT / "battagliola_316l.step.narwhal.json").write_text(json.dumps({"Battagliola tubo 316L": {
        "codice_pezzo": "NW80-TB-001", "materiale": "316L", "descrizione": "Battagliola in tubo 316L Ø33,7×2, tre curve R50",
        "note_lavorazione": "Tubo piegato a freddo; lucidatura elettrolitica", "revisione": "A"}}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
