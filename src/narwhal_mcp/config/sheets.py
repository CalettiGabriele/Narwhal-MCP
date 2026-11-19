"""Configurazione di tavola (template, regole di annotazione) e utilità sui nomi."""

import re
from pathlib import Path

from . import load_yaml

MISSING = "—"


class SheetConfigError(ValueError):
    pass


def load_templates(project_dir: Path | None = None) -> dict:
    return load_yaml("templates.yaml", project_dir)


def load_annotation_rules(project_dir: Path | None = None) -> dict:
    return load_yaml("annotation_rules.yaml", project_dir)


def resolve_layout(template: str | None, fmt: str, project_dir: Path | None = None) -> tuple[str, dict, dict]:
    """Ritorna (nome template, parametri del formato, template)."""
    cfg = load_templates(project_dir)
    name = template or cfg.get("default_template")
    tpl = (cfg.get("templates") or {}).get(name)
    if tpl is None:
        raise SheetConfigError(f"Template sconosciuto: {name!r} (disponibili: {sorted(cfg.get('templates') or {})})")
    spec = (tpl.get("formats") or {}).get(fmt)
    if spec is None:
        raise SheetConfigError(f"Formato {fmt!r} non previsto dal template {name!r} (disponibili: {sorted(tpl.get('formats') or {})})")
    return name, spec, tpl


def allowed_scales(project_dir: Path | None = None) -> list[int]:
    return [int(s) for s in load_templates(project_dir).get("scales", [])]


def safe_filename(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-") or "tavola"


class _Missing(dict):
    def __missing__(self, key):
        return MISSING


def format_fields(pattern: str, fields: dict) -> str:
    return pattern.format_map(_Missing({k: (v if v not in (None, "") else MISSING) for k, v in fields.items()}))
