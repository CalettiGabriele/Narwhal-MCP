"""Controllo di conformità ai metadati (config/conventions.yaml). Logica pura sui dati del bridge."""

import difflib
import math
from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field

MAX_EXAMPLES = 20


class ConventionGroup(BaseModel):
    code: str
    severity: Literal["errore", "avviso"]
    description: str
    count: int
    layers: dict[str, int] = Field(description="Layer più coinvolti con numero di oggetti")
    example_ids: list[str] = Field(description="Primi id interessati (max 20)")


class ConventionsReport(BaseModel):
    checked: int = Field(description="Pezzi controllati (esclusi riferimenti e non-pezzi)")
    non_conforming: int
    groups: list[ConventionGroup]
    reference_layers: dict[str, bool]


def _is_number(text: str) -> bool:
    try:
        return math.isfinite(float(str(text).replace(",", ".")))
    except ValueError:
        return False


def _num(text: str) -> float:
    return float(str(text).replace(",", "."))


def check(objects: list[dict], layers: list[str], conv: dict) -> ConventionsReport:
    ut_cfg = conv.get("user_text", {})
    required = ut_cfg.get("required", [])
    position = ut_cfg.get("position", [])
    known = set(required) | set(position) | set(ut_cfg.get("optional", []))
    numeric = set(conv.get("numeric_keys", []))
    pieces = {t.lower() for t in conv.get("piece_types", [])}
    refs = conv.get("reference_layers", {})
    ref_prefixes = [p.lower() for p in refs.values()]
    depth = conv.get("layer_depth")

    groups: dict[str, dict] = {}

    def add(code, severity, description, obj):
        g = groups.setdefault(code, {"severity": severity, "description": description, "ids": [], "layers": Counter()})
        g["ids"].append(obj["id"])
        g["layers"][obj["layer"]] += 1

    checked = 0
    for o in objects:
        layer_l = o["layer"].lower()
        if any(layer_l == p or layer_l.startswith(p + "::") for p in ref_prefixes):
            continue
        if pieces and o["type"].lower() not in pieces:
            continue
        checked += 1
        ut = o.get("user_text", {})
        for key in required:
            if not str(ut.get(key, "")).strip():
                add(f"manca:{key}", "errore", f"Manca lo user text obbligatorio '{key}'", o)
        for key in ut:
            if key not in known:
                match = difflib.get_close_matches(key, known, n=1, cutoff=0.8)
                if match:
                    add(f"chiave_simile:{key}", "avviso", f"Chiave '{key}' simile a '{match[0]}': refuso?", o)
        for key in numeric:
            if str(ut.get(key, "")).strip() and not _is_number(ut[key]):
                add(f"non_numerico:{key}", "errore", f"'{key}' non è un numero", o)
        da, a = ut.get("ordinata_da", ""), ut.get("ordinata_a", "")
        if _is_number(da) and _is_number(a) and _num(da) > _num(a):
            add("ordinate_invertite", "errore", "ordinata_da maggiore di ordinata_a", o)
        if position and not any(str(ut.get(k, "")).strip() for k in position):
            add("posizione_assente", "avviso", "Nessun attributo di posizione: la posizione sarà ricavata dall'ingombro", o)
        if depth and len(o["layer"].split("::")) != depth:
            add("layer_profondita", "avviso", f"Il percorso layer non ha {depth} livelli ({conv.get('layer_structure', '')})", o)

    layer_set = [l.lower() for l in layers]
    found_refs = {
        name: any(l == path.lower() or l.startswith(path.lower() + "::") for l in layer_set)
        for name, path in refs.items()
    }
    out = [
        ConventionGroup(
            code=code, severity=g["severity"], description=g["description"], count=len(g["ids"]),
            layers=dict(g["layers"].most_common(5)), example_ids=g["ids"][:MAX_EXAMPLES],
        )
        for code, g in groups.items()
    ]
    out.sort(key=lambda g: (g.severity != "errore", -g.count, g.code))
    bad = {i for g in groups.values() for i in g["ids"]}
    return ConventionsReport(
        checked=checked, non_conforming=len(bad), groups=out, reference_layers=found_refs
    )


def summary_text(report: ConventionsReport) -> str:
    lines = [f"Controllati {report.checked} pezzi, {report.non_conforming} con problemi."]
    for name, ok in report.reference_layers.items():
        lines.append(f"Riferimenti {name}: {'presenti' if ok else 'ASSENTI nel modello'}")
    for g in report.groups:
        top = ", ".join(f"{l} ({n})" for l, n in list(g.layers.items())[:3])
        lines.append(f"- [{g.severity}] {g.description}: {g.count} oggetti · layer: {top}")
    if not report.groups:
        lines.append("Nessun problema trovato.")
    return "\n".join(lines)
