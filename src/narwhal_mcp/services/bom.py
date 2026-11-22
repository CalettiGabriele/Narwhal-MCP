"""Distinta dai metadati (piano §6): una riga per codice, con quantità e massa. Dati mancanti: vuoti e segnalati, mai inventati."""

from ..domain.models import ModelObject


def build_bom_rows(objs: list[ModelObject], attrs: dict[str, dict], details: dict[str, dict], materials: dict) -> tuple[list[dict], list[str], float | None]:
    rows: dict[str, dict] = {}
    warnings: list[str] = []
    for o in objs:
        a = attrs[o.id]
        code = a.get("codice_pezzo")
        if not code:
            code = f"(senza codice) {o.layer} {o.name or o.id[-8:]}".strip()
            warnings.append(f"Oggetto senza codice_pezzo: {o.id} ({o.layer or 'senza layer'})")
        row = rows.setdefault(code, {
            "codice": code,
            "descrizione": a.get("descrizione") or " ".join(x for x in (a.get("tipo_elemento"), o.name) if x),
            "spessore_mm": a.get("spessore_mm", ""), "materiale": a.get("materiale", ""), "qta": 0, "massa_kg": None,
        })
        row["qta"] += 1
        vol = (details.get(o.id) or {}).get("volume_mm3")
        dens = (materials.get(row["materiale"]) or {}).get("density_kg_m3")
        if vol and dens:
            row["massa_kg"] = round((row["massa_kg"] or 0.0) + vol * 1e-9 * dens, 3)
    for r in rows.values():
        missing = [k for k in ("spessore_mm", "materiale") if not r[k]]
        if missing:
            warnings.append(f"{r['codice']}: manca {', '.join(missing)} (lasciato vuoto, non inventato)")
        elif r["massa_kg"] is None:
            warnings.append(f"{r['codice']}: massa non calcolabile (materiale {r['materiale']!r} senza densità o volume nullo)")
    masses = [r["massa_kg"] for r in rows.values() if r["massa_kg"] is not None]
    total = round(sum(masses), 3) if masses else None
    for r in rows.values():
        if r["massa_kg"] is None:
            r["massa_kg"] = ""
    return sorted(rows.values(), key=lambda r: r["codice"]), warnings, total
