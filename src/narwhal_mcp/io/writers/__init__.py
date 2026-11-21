"""Scrittori: scena 2D -> PDF, DXF, SVG, PNG; tabelle -> CSV, XLSX, JSON."""

from pathlib import Path

from ...drawing.scene import Scene
from .dxf import write_dxf
from .png import write_png
from .pdf import write_pdf
from .svg import write_svg
from .tables import write_csv, write_json, write_xlsx

SCENE_WRITERS = {"pdf": write_pdf, "dxf": write_dxf, "svg": write_svg, "png": write_png}
TABLE_WRITERS = {"csv": write_csv, "xlsx": write_xlsx, "json": write_json}


def write_scene(scene: Scene, fmt: str, path: Path, title: str = "") -> None:
    try:
        writer = SCENE_WRITERS[fmt]
    except KeyError:
        raise ValueError(f"Formato di tavola non supportato: {fmt} (disponibili: {', '.join(sorted(SCENE_WRITERS))})") from None
    path.parent.mkdir(parents=True, exist_ok=True)
    writer(scene, path, title)
