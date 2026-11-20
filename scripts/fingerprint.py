"""Impronta geometrica di una tavola prodotta dal motore native: serve a confrontare i risultati tra sistemi operativi (S4).

Uso: python scripts/fingerprint.py <cartella-output> <file.json>
Scrive la tavola (PDF, DXF, SVG) di un caso di prova e un JSON con conteggi e ingombri per layer. Non confronta byte: le
differenze di virgola mobile tra piattaforme sono ammesse entro tolleranza (vedi compare_fingerprints.py).
"""

import json
import os
import re
import sys
import tempfile
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]


def main(out_dir: Path, out_json: Path) -> None:
    os.environ["NARWHAL_HOME"] = tempfile.mkdtemp()
    from narwhal_mcp.services.narwhal import Narwhal

    nw = Narwhal()
    nw.open_project(name="fingerprint")
    nw.import_model(str(ROOT / "samples" / "assieme_paratia.step"))
    nw.import_model(str(ROOT / "samples" / "piastra_con_foro.step"))
    ids = [o["id"] for o in nw.find_objects()["objects"]]
    sel = nw.confirm_selection(ids, "tutto", "fingerprint")
    sec = nw.make_section(sel.selection_id, "quota", 5)
    view = nw.make_view(sel.selection_id, "top")
    sh = nw.create_sheet(sel.selection_id, "Fingerprint", "FP-1", "A3", autore="ci")
    nw.place_view(sh.id, sec["item_id"], 25)
    nw.place_view(sh.id, view["item_id"], 50)
    nw.annotate_sheet(sh.id)
    nw.build_bom(sel.selection_id, sh.id)
    files = nw.export_sheet(sh.id, ["pdf", "dxf", "svg"], folder="fp", overwrite=True)["files"]
    out_dir.mkdir(parents=True, exist_ok=True)
    fp: dict = {"python": sys.version.split()[0], "platform": sys.platform}
    for rel in files:
        src = nw.project.root / rel
        (out_dir / src.name).write_bytes(src.read_bytes())
        if src.suffix == ".dxf":
            layers: dict = {}
            for e in ezdxf.readfile(src).modelspace():
                pts = [(p[0], p[1]) for p in e.get_points()] if e.dxftype() == "LWPOLYLINE" else [tuple(e.dxf.insert)[:2]]
                d = layers.setdefault(e.dxf.layer, {"n": 0, "xs": [], "ys": []})
                d["n"] += 1
                d["xs"] += [p[0] for p in pts]
                d["ys"] += [p[1] for p in pts]
            fp["dxf"] = {k: {"n": v["n"], "bbox": [min(v["xs"]), min(v["ys"]), max(v["xs"]), max(v["ys"])]} for k, v in sorted(layers.items())}
        elif src.suffix == ".pdf":
            m = re.search(rb"/MediaBox \[ ?0 0 ([\d.]+) ([\d.]+) ?\]", src.read_bytes())
            fp["pdf_mediabox"] = [float(m.group(1)), float(m.group(2))]
        elif src.suffix == ".svg":
            fp["svg"] = {"polylines": len(re.findall(r"<poly(?:line|gon)", src.read_text(encoding="utf-8"))),
                         "texts": len(re.findall(r"<text ", src.read_text(encoding="utf-8")))}
    out_json.write_text(json.dumps(fp, indent=1, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
