"""Confronta le impronte prodotte su sistemi operativi diversi: conteggi uguali, ingombri entro tolleranza (mm di carta)."""

import json
import sys
from pathlib import Path

TOL = 0.05


def close(a, b) -> bool:
    return all(abs(x - y) <= TOL for x, y in zip(a, b)) and len(a) == len(b)


def main(paths: list[str]) -> int:
    fps = {p: json.loads(Path(p).read_text(encoding="utf-8")) for p in paths}
    ref_name, ref = next(iter(fps.items()))
    bad = []
    for name, fp in fps.items():
        if fp["pdf_mediabox"] != ref["pdf_mediabox"] and not close(fp["pdf_mediabox"], ref["pdf_mediabox"]):
            bad.append(f"{name}: formato PDF diverso")
        if fp["svg"] != ref["svg"]:
            bad.append(f"{name}: SVG {fp['svg']} != {ref['svg']}")
        if fp["dxf"].keys() != ref["dxf"].keys():
            bad.append(f"{name}: layer DXF diversi")
            continue
        for layer, d in fp["dxf"].items():
            if d["n"] != ref["dxf"][layer]["n"]:
                bad.append(f"{name}: layer {layer}: {d['n']} entità invece di {ref['dxf'][layer]['n']}")
            elif not close(d["bbox"], ref["dxf"][layer]["bbox"]):
                bad.append(f"{name}: layer {layer}: ingombro {d['bbox']} != {ref['dxf'][layer]['bbox']}")
    print(f"Confrontate {len(fps)} impronte (riferimento: {ref_name}): " + ("TUTTE UGUALI" if not bad else "DIFFERENZE"))
    for b in bad:
        print(" -", b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
