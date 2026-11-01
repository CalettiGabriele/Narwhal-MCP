"""Configurazione di tavola (template, regole di annotazione) e logica pura: distinta, nome file."""

import re
from pathlib import Path

import yaml

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
MISSING = "—"


class SheetConfigError(ValueError):
    pass


def _load(name: str) -> dict:
    path = CONFIG_DIR / name
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}


def load_templates() -> dict:
    return _load("templates.yaml")


def load_annotation_rules() -> dict:
    return _load("annotation_rules.yaml")


def resolve_layout(template: str | None, fmt: str) -> tuple[str, dict, dict]:
    """Ritorna (nome template, parametri del formato, template)."""
    cfg = load_templates()
    name = template or cfg.get("default_template")
    tpl = (cfg.get("templates") or {}).get(name)
    if tpl is None:
        raise SheetConfigError(f"Template sconosciuto: {name!r} (disponibili: {sorted(cfg.get('templates') or {})})")
    spec = (tpl.get("formats") or {}).get(fmt)
    if spec is None:
        raise SheetConfigError(f"Formato {fmt!r} non previsto dal template {name!r} (disponibili: {sorted(tpl.get('formats') or {})})")
    return name, spec, tpl


def allowed_scales() -> list[int]:
    return [int(s) for s in load_templates().get("scales", [])]


def safe_filename(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-") or "tavola"


class _Missing(dict):
    def __missing__(self, key):
        return MISSING


def format_fields(pattern: str, fields: dict) -> str:
    return pattern.format_map(_Missing({k: (v if v not in (None, "") else MISSING) for k, v in fields.items()}))


def build_bom_rows(objects: list[dict]) -> tuple[list[dict], list[str]]:
    """Distinta dai metadati: una riga per codice_pezzo con quantità. Spessore/materiale mancanti restano vuoti.

    Ritorna (righe, avvisi). Oggetti senza codice_pezzo sono raggruppati per layer+nome e segnalati.
    """
    rows: dict[str, dict] = {}
    warnings: list[str] = []
    for o in objects:
        ut = o.get("user_text", {})
        code = ut.get("codice_pezzo")
        if not code:
            code = f"(senza codice) {o['layer']} {o.get('name') or o['id'][:8]}".strip()
            warnings.append(f"Oggetto senza codice_pezzo: {o['id']} ({o['layer']})")
        row = rows.setdefault(
            code,
            {
                "codice": code,
                "descrizione": ut.get("descrizione") or " ".join(x for x in (ut.get("tipo_elemento"), o.get("name")) if x),
                "spessore_mm": ut.get("spessore_mm", ""),
                "materiale": ut.get("materiale", ""),
                "qta": 0,
            },
        )
        row["qta"] += 1
    for r in rows.values():
        missing = [k for k in ("spessore_mm", "materiale") if not r[k]]
        if missing:
            warnings.append(f"{r['codice']}: manca {', '.join(missing)} (lasciato vuoto, non inventato)")
    return sorted(rows.values(), key=lambda r: r["codice"]), warnings
