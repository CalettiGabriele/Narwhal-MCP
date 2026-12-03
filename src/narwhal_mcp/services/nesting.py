"""Fase 3: nesting delle lamiere sui fogli e dei profili/tubi sulle barre.

- Lamiere: algoritmo MaxRects (miglior lato corto) sui rettangoli d'ingombro dello sviluppo, con rotazione di 90° solo per i
  pezzi senza direzione di laminazione; un foglio per gruppo materiale + spessore. Non è un nesting a forma vera: lo spreco
  dentro l'ingombro di pezzi irregolari non si recupera.
- Profili e tubi: taglio di barre (First Fit Decreasing) con lo spessore della lama.
Dimensioni di fogli, barre, margini e lame vengono dalla richiesta o dal profilo d'officina: mai inventate.
"""

import math
from pathlib import Path

from ..config import load_yaml
from ..config.sheets import safe_filename
from .core import NarwhalError
from .production import limit_parts

MAX_PARTS = 200
MAX_COPIES = 1000      # copie totali (quantità comprese) per chiamata: limita memoria e tempo del nesting


# --- algoritmi puri ---------------------------------------------------------------------------------------------------------
def maxrects_pack(items: list[dict], width: float, height: float) -> tuple[list[list[dict]], list[dict]]:
    """Dispone rettangoli {key, w, h, rotate} su fogli w×h (già al netto dei margini). -> (fogli con {key, x, y, w, h, rotated}, scartati)."""
    sheets: list[dict] = []
    rejected = []

    def fits(r, w, h):
        return w <= r[2] + 1e-9 and h <= r[3] + 1e-9

    def place(sheet, it):
        best = None
        for r in sheet["free"]:
            for w, h, rot in ((it["w"], it["h"], False), (it["h"], it["w"], True)):
                if rot and not it.get("rotate", True):
                    continue
                if fits(r, w, h):
                    score = (min(r[2] - w, r[3] - h), max(r[2] - w, r[3] - h))
                    if best is None or score < best[0]:
                        best = (score, r[0], r[1], w, h, rot)
        if best is None:
            return None
        _, x, y, w, h, rot = best
        used = (x, y, w, h)
        new_free = []
        for r in sheet["free"]:
            if x >= r[0] + r[2] or x + w <= r[0] or y >= r[1] + r[3] or y + h <= r[1]:
                new_free.append(r)
                continue
            if x > r[0]:
                new_free.append((r[0], r[1], x - r[0], r[3]))
            if x + w < r[0] + r[2]:
                new_free.append((x + w, r[1], r[0] + r[2] - x - w, r[3]))
            if y > r[1]:
                new_free.append((r[0], r[1], r[2], y - r[1]))
            if y + h < r[1] + r[3]:
                new_free.append((r[0], y + h, r[2], r[1] + r[3] - y - h))
        # via i rettangoli liberi contenuti in altri
        sheet["free"] = [a for i, a in enumerate(new_free)
                         if not any(j != i and a[0] >= b[0] - 1e-9 and a[1] >= b[1] - 1e-9 and a[0] + a[2] <= b[0] + b[2] + 1e-9
                                    and a[1] + a[3] <= b[1] + b[3] + 1e-9 and (a != b or j < i) for j, b in enumerate(new_free))]
        return {"key": it["key"], "x": used[0], "y": used[1], "w": used[2], "h": used[3], "rotated": rot}

    for it in sorted(items, key=lambda i: -i["w"] * i["h"]):
        if not (fits((0, 0, width, height), it["w"], it["h"]) or (it.get("rotate", True) and fits((0, 0, width, height), it["h"], it["w"]))):
            rejected.append(it)
            continue
        for sheet in sheets:
            p = place(sheet, it)
            if p:
                sheet["placed"].append(p)
                break
        else:
            sheet = {"free": [(0.0, 0.0, width, height)], "placed": []}
            sheet["placed"].append(place(sheet, it))
            sheets.append(sheet)
    return [s["placed"] for s in sheets], rejected


def ffd_cut(pieces: list[dict], stock: float, kerf: float) -> tuple[list[dict], list[dict]]:
    """Taglio di barre: pezzi {key, length} su barre di lunghezza `stock`, ogni taglio consuma `kerf`. -> (barre, scartati)."""
    bars: list[dict] = []
    rejected = []
    for p in sorted(pieces, key=lambda q: -q["length"]):
        if p["length"] > stock + 1e-9:
            rejected.append(p)
            continue
        for b in bars:
            need = p["length"] + (kerf if b["pieces"] else 0.0)
            if b["used"] + need <= stock + 1e-9:
                b["pieces"].append(p)
                b["used"] += need
                break
        else:
            bars.append({"pieces": [p], "used": p["length"]})
    for b in bars:
        b["waste"] = stock - b["used"]
    return bars, rejected


# --- servizio -----------------------------------------------------------------------------------------------------------------
class NestingMixin:
    def _quantities(self, ids: list[str], attrs: dict, quantita: dict[str, int] | None) -> dict[str, int]:
        q = {}
        for oid in ids:
            a = attrs[oid]
            n = (quantita or {}).get(a.get("codice_pezzo", ""), (quantita or {}).get(oid, 1))
            if int(n) < 0:
                raise NarwhalError(f"Quantità negativa per {a.get('codice_pezzo') or oid}")
            q[oid] = int(n)
        return q

    def nest_plates(self, ids=None, codice: str | None = None, query: str | None = None, layer: str | None = None,
                    quantita: dict[str, int] | None = None, foglio_mm: list[float] | None = None, distanza_mm: float | None = None,
                    margine_bordo_mm: float | None = None, profilo: str = "default", compensa_kerf: bool | None = None,
                    folder: str | None = None, deliver: bool = True) -> dict:
        """Nesting delle lamiere piane su fogli, un gruppo per materiale e spessore; un DXF di taglio per foglio."""
        from ..io.writers.dxf import write_nest_dxf
        from .project import inside

        prof = self.shop_profile(profilo)
        sheet = foglio_mm or prof.sheet_mm
        gap = distanza_mm if distanza_mm is not None else prof.nesting_margin_mm
        edge = margine_bordo_mm if margine_bordo_mm is not None else prof.sheet_edge_margin_mm
        missing = [n for n, v in (("foglio_mm (o sheet_mm nel profilo)", sheet), ("distanza_mm (o nesting_margin_mm)", gap),
                                  ("margine_bordo_mm (o sheet_edge_margin_mm)", edge)) if v is None]
        if missing:
            raise NarwhalError("Per il nesting mancano: " + "; ".join(missing) + ". Chiedili all'utente o compila il profilo d'officina.")
        if len(sheet) != 2 or min(sheet) <= 0 or gap < 0 or edge < 0:
            raise NarwhalError("Foglio, distanza e margine devono essere positivi (foglio = [lunghezza, larghezza])")
        L, W = max(sheet), min(sheet)
        ids = limit_parts(self.resolve_parts(ids, codice, query, layer), MAX_PARTS, "Nesting")
        objs, attrs = self._attrs()
        qty = self._quantities(ids, attrs, quantita)
        if sum(qty.values()) > MAX_COPIES:
            raise NarwhalError(f"Nesting: {sum(qty.values())} copie in tutto, al massimo {MAX_COPIES} per chiamata: dividi il lotto")
        self._prefetch_plate_views([objs[i] for i in ids if qty[i]])
        groups: dict[tuple, list] = {}
        skipped, warnings = [], []
        for oid in ids:
            if not qty[oid]:
                continue
            o, a = objs[oid], attrs[oid]
            try:
                fp = self._flat_pattern(o, a, prof, None, compensa_kerf)
            except NarwhalError as exc:
                skipped.append({"id": oid, "name": o.name, "reason": str(exc)})
                continue
            if not a.get("materiale"):
                warnings.append(f"«{o.name}» senza materiale: messo nel gruppo «?»")
            key = (a.get("materiale") or "?", round(fp["thickness"], 1))
            groups.setdefault(key, []).append((oid, o, a, fp))
        if not groups:
            raise NarwhalError("Nessuna lamiera piana da disporre: " + "; ".join(s["reason"] for s in skipped))
        out_dir = self._export_dir(folder, "nesting")
        result_groups, files = [], []
        for (mat, t), parts in groups.items():
            items = []
            for oid, o, a, fp in parts:
                b = fp["outer"].bounds
                w, h = b[2] - b[0], b[3] - b[1]
                for k in range(qty[oid]):
                    items.append({"key": (oid, k), "w": w + gap, "h": h + gap, "rotate": not fp["grain"], "part": (oid, o, a, fp)})
            sheets, rejected = maxrects_pack(items, L - 2 * edge + gap, W - 2 * edge + gap)
            lookup = {it["key"]: it for it in items}
            sheet_rows = []
            for n, placed in enumerate(sheets, 1):
                drawn, net = [], 0.0
                for p in placed:
                    oid, o, a, fp = lookup[p["key"]]["part"]
                    drawn.append({"outer": fp["outer"], "inner": fp["inner"], "x": edge + p["x"], "y": edge + p["y"], "rotated": p["rotated"],
                                  "label": a.get("codice_pezzo") or o.name or oid})
                    net += fp["area_mm2"]
                path = inside(self.project.root, self._unique(out_dir, safe_filename(f"foglio-{mat}-{t:g}mm-{n}"), "dxf", False))
                write_nest_dxf(path, (L, W), drawn, prof.dxf_layers, f"BOZZA - {mat} {t:g} mm - foglio {n}/{len(sheets)}")
                rel = str(path.relative_to(self.project.root))
                files.append(rel)
                sheet_rows.append({"sheet": n, "file": rel, "parts": [{"codice": d["label"], "x": round(d["x"], 1), "y": round(d["y"], 1),
                                                                       "rotated_90": d["rotated"]} for d in drawn],
                                   "utilization_pct": round(100 * net / (L * W), 1)})
            for r in rejected:
                oid, o, a, fp = r["part"]
                skipped.append({"id": oid, "name": o.name, "reason": f"più grande del foglio {L:g}×{W:g} con i margini"})
            result_groups.append({"materiale": mat, "thickness_mm": t, "sheets": sheet_rows, "sheet_count": len(sheet_rows),
                                  "parts_placed": sum(len(s["parts"]) for s in sheet_rows)})
        out = {"status": "BOZZA", "sheet_mm": [L, W], "gap_mm": gap, "edge_mm": edge, "groups": result_groups, "files": files,
               "skipped": skipped, "warnings": warnings,
               "assumptions": ["nesting sui rettangoli d'ingombro (non a forma vera): lo spreco dentro l'ingombro dei pezzi irregolari non è recuperato",
                               "rotazione di 90° solo per i pezzi senza direzione di laminazione; la laminazione del foglio è lungo la lunghezza",
                               "un foglio per gruppo materiale + spessore",
                               "utilizzo = area netta dei pezzi / area del foglio"]}
        if deliver and files:
            out["delivered"] = self.deliver(files)
        return out

    def _piece_lengths(self, oid, o, a) -> tuple[float, str, str]:
        """(lunghezza di taglio, chiave di sezione, origine del dato) di un profilo o tubo."""
        prims = self.engine.tube_primitives([o], self.project.derived)[0]
        if prims["brep"] and (prims["cylinders"] or prims["tori"]):
            from . import tube as tubelib

            try:
                path = tubelib.build_path(prims["cylinders"], prims["tori"], prims["planes"], prims["unrecognized"])
                sec = f"tubo Ø{path['outer_diameter_mm']:g}" + (f"×{path['wall_mm']:g}" if path["wall_mm"] else " pieno")
                return path["developed_length_mm"], sec, "lunghezza sviluppata del tubo"
            except tubelib.TubeError:
                pass
        b = o.bbox
        ext = sorted([b[3] - b[0], b[4] - b[1], b[5] - b[2]], reverse=True)
        sec = a.get("profilo") or f"sezione ~{ext[1]:.0f}×{ext[2]:.0f}"
        return ext[0], sec, "lato lungo dell'ingombro" + ("" if a.get("profilo") else " (sezione dedotta dall'ingombro: indica l'attributo «profilo»)")

    def nest_profiles(self, ids=None, codice: str | None = None, query: str | None = None, layer: str | None = None,
                      quantita: dict[str, int] | None = None, barra_mm: float | None = None, lama_mm: float | None = None,
                      profilo: str = "default") -> dict:
        """Distinta di taglio delle barre per profili e tubi: pezzi raggruppati per materiale e sezione, FFD sulle barre."""
        prof = self.shop_profile(profilo)
        stock = barra_mm if barra_mm is not None else prof.bar_length_mm
        kerf = lama_mm if lama_mm is not None else prof.saw_kerf_mm
        missing = [n for n, v in (("barra_mm (o bar_length_mm nel profilo)", stock), ("lama_mm (o saw_kerf_mm)", kerf)) if v is None]
        if missing:
            raise NarwhalError("Per il taglio delle barre mancano: " + "; ".join(missing) + ". Chiedili all'utente o compila il profilo d'officina.")
        if stock <= 0 or kerf < 0:
            raise NarwhalError("Lunghezza barra positiva e lama non negativa")
        ids = limit_parts(self.resolve_parts(ids, codice, query, layer), MAX_PARTS, "Nesting")
        objs, attrs = self._attrs()
        qty = self._quantities(ids, attrs, quantita)
        if sum(qty.values()) > MAX_COPIES:
            raise NarwhalError(f"Taglio barre: {sum(qty.values())} pezzi in tutto, al massimo {MAX_COPIES} per chiamata: dividi il lotto")
        groups: dict[tuple, list] = {}
        notes = set()
        for oid in ids:
            o, a = objs[oid], attrs[oid]
            length, sec, how = self._piece_lengths(oid, o, a)
            notes.add(how)
            for k in range(qty[oid]):
                groups.setdefault((a.get("materiale") or "?", sec), []).append({"key": (oid, k), "length": length,
                                                                               "codice": a.get("codice_pezzo") or o.name or oid})
        rows, rejected_all = [], []
        for (mat, sec), pieces in groups.items():
            bars, rejected = ffd_cut(pieces, stock, kerf)
            rows.append({"materiale": mat, "sezione": sec, "bars": len(bars),
                         "cuts": [{"bar": n, "pieces": [{"codice": p["codice"], "length_mm": round(p["length"], 1)} for p in b["pieces"]],
                                   "waste_mm": round(b["waste"], 1)} for n, b in enumerate(bars, 1)],
                         "total_length_mm": round(sum(p["length"] for p in pieces), 1),
                         "utilization_pct": round(100 * sum(p["length"] for b in bars for p in b["pieces"]) / (len(bars) * stock), 1) if bars else 0.0})
            rejected_all += [{"codice": p["codice"], "length_mm": round(p["length"], 1), "reason": f"più lungo della barra da {stock:g} mm"} for p in rejected]
        return {"status": "BOZZA", "bar_mm": stock, "kerf_mm": kerf, "groups": rows, "rejected": rejected_all,
                "assumptions": sorted(notes) + ["taglio dritto: nessuna maggiorazione per tagli inclinati, piegatura o presa della macchina",
                                                "un taglio di lama tra pezzi consecutivi, nessuno in testa alla barra"]}
