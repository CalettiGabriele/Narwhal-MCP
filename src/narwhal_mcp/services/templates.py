"""Fase 3: dime in scala 1:1 (PDF su più pagine) dallo sviluppo di una lamiera o da una sezione/vista già creata."""

from ..config.sheets import safe_filename
from .core import NarwhalError

MAX_PAGES = 120


class TemplateMixin:
    def export_template(self, codice: str | None = None, ids=None, item_id: str | None = None, pagina: str = "A4",
                        sovrapposizione_mm: float = 10.0, marcatura: bool = True, profilo: str = "default",
                        folder: str | None = None, deliver: bool = True) -> dict:
        """Dima 1:1: contorno e fori dello sviluppo (con le marcature dei pezzi da saldare) oppure le linee di un disegno."""
        from ..io.writers.template_pdf import PAGES, tiles, write_template_pdf
        from .project import inside

        if pagina not in PAGES:
            raise NarwhalError(f"Pagina non gestita: {pagina} (A4 o A3)")
        if not 0 <= sovrapposizione_mm <= 50:
            raise NarwhalError("La sovrapposizione tra le pagine va da 0 a 50 mm")
        warnings: list[str] = []
        labels: list = []
        if item_id:
            item = self.project.drawing(item_id)
            g = item.geometry
            lines = [([tuple(p) for p in pl.points], pl.closed) for k in ("visible", "section") for pl in g.lines.get(k, [])]
            for r in g.regions:
                lines.append(([tuple(p) for p in r.exterior], True))
                lines += [([tuple(p) for p in h], True) for h in r.holes]
            title = item.label
            if g.fidelity.value != "exact":
                warnings.append(f"geometria {g.fidelity.value}: la dima è approssimata")
        else:
            oids = self.resolve_parts(ids, codice, None)
            if len(oids) != 1:
                raise NarwhalError("La dima si fa per un pezzo alla volta: indica un solo codice o id")
            objs, attrs = self._attrs()
            o, a = objs[oids[0]], attrs[oids[0]]
            fp = self._flat_pattern(o, a, self.shop_profile(profilo), None, False)
            lines = [([tuple(p) for p in list(poly.exterior.coords)], True) for poly in [fp["outer"], *fp["inner"]]]
            if marcatura:
                marks, texts, mw, back = self._markings(o, fp)
                # marcature con stile proprio, distinte dal taglio; quelle sul retro tratteggiate e con la scritta «RETRO»
                lines += [(m, True, "mark_back" if b else "mark") for m, b in zip(marks, back)]
                labels = [(x, y, t) for x, y, _h, t in texts]
                warnings += mw
            title = a.get("codice_pezzo") or o.name
            warnings += [w for w in fp["warnings"] if "laminazione" not in w]
        if not lines:
            raise NarwhalError("Niente da disegnare nella dima")
        xs = [x for item in lines for x, _y in item[0]]
        ys = [y for item in lines for _x, y in item[0]]
        nx, ny, _uw, _uh = tiles(max(xs) - min(xs) + 10, max(ys) - min(ys) + 10, pagina, sovrapposizione_mm)
        if nx * ny > MAX_PAGES:
            raise NarwhalError(f"La dima richiede {nx * ny} pagine {pagina} (oltre {MAX_PAGES}): usa un plotter con il DXF di taglio")
        d = self._export_dir(folder, "dime")
        path = inside(self.project.root, self._unique(d, safe_filename(f"dima-{title}"), "pdf", False))
        info = write_template_pdf(path, lines, title, pagina, sovrapposizione_mm, labels)
        rel = str(path.relative_to(self.project.root))
        out = {"status": "BOZZA", "file": rel, **info, "warnings": warnings,
               "note": "Stampa al 100% senza adattare alla pagina e controlla la barra da 100 mm prima di tagliare o tracciare."}
        if deliver:
            out["delivered"] = self.deliver([rel])
        return out
