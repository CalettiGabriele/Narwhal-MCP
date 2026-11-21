"""Tabelle e dati: CSV, XLSX, JSON."""

import csv
import json
from pathlib import Path


def write_csv(rows: list[dict], path: Path, columns: list[str] | None = None) -> None:
    cols = columns or (list(rows[0]) if rows else [])
    with path.open("w", newline="", encoding="utf-8-sig") as f:  # BOM: Excel riconosce l'UTF-8
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def write_xlsx(rows: list[dict], path: Path, columns: list[str] | None = None, title: str = "Distinta") -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    cols = columns or (list(rows[0]) if rows else [])
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append([r.get(c, "") for c in cols])
    for i, c in enumerate(cols, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = max(10, min(40, max(len(str(c)), *(len(str(r.get(c, ""))) for r in rows), 0) + 2))
    wb.save(path)


def write_json(data, path: Path, columns=None) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
