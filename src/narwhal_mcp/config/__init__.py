"""Caricamento della configurazione e percorsi dati (piattaforma-indipendenti)."""

import os
from pathlib import Path

import yaml
from platformdirs import user_data_path


def home() -> Path:
    """Cartella dati di Narwhal: NARWHAL_HOME oppure la cartella dati dell'utente."""
    env = os.environ.get("NARWHAL_HOME")
    return Path(env).expanduser() if env else user_data_path("narwhal", appauthor=False)


def defaults_dir() -> Path:
    """Valori predefiniti: nel pacchetto installato (`_defaults`) oppure `config/` del repository."""
    packaged = Path(__file__).resolve().parents[1] / "_defaults"
    return packaged if packaged.is_dir() else Path(__file__).resolve().parents[3] / "config"


def find_config(name: str, project_dir: Path | None = None) -> Path | None:
    """Ordine di ricerca: cartella progetto/config, NARWHAL_CONFIG, valori predefiniti."""
    candidates = []
    if project_dir is not None:
        candidates.append(project_dir / "config" / name)
    if os.environ.get("NARWHAL_CONFIG"):
        candidates.append(Path(os.environ["NARWHAL_CONFIG"]).expanduser() / name)
    candidates.append(defaults_dir() / name)
    return next((c for c in candidates if c.is_file()), None)


def load_yaml(name: str, project_dir: Path | None = None) -> dict:
    path = find_config(name, project_dir)
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path else {}
