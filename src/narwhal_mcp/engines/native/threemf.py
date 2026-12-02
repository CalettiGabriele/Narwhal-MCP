"""Lettura e scrittura minima del formato 3MF (zip + XML), senza dipendenze oltre alla libreria standard e trimesh.

Si gestiscono mesh, nomi, unità, componenti e trasformazioni degli elementi di costruzione del modello principale. Estensioni
(materiali, produzione, slice) e riferimenti ad altri file del pacchetto sono ignorati con un avviso.
"""

import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np

NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
MODEL_PART = "3D/3dmodel.model"
MAX_PART_BYTES = 512 * 2**20     # contro gli zip bomb: byte decompressi della parte letta (zipfile non ne produce di più)
MAX_TRIANGLES = 20_000_000       # contro l'espansione dei componenti (istanze ripetute): triangoli totali prodotti
UNITS = {"micron": "Microns", "millimeter": "Millimeters", "centimeter": "Centimeters", "inch": "Inches", "foot": "Feet", "meter": "Meters"}


def _tag(el) -> str:
    return el.tag.rsplit("}", 1)[-1]


def _read(z: zipfile.ZipFile, name: str) -> bytes:
    info = z.getinfo(name)
    if info.file_size > MAX_PART_BYTES:
        raise ValueError(f"3MF: la parte «{name}» è troppo grande")
    return z.read(name)


def _model_part(z: zipfile.ZipFile) -> str:
    if "_rels/.rels" in z.namelist():
        root = ET.fromstring(_read(z, "_rels/.rels"))
        for rel in root.iter(f"{{{REL_NS}}}Relationship"):
            if rel.get("Type", "").endswith("/3dmodel"):
                return rel.get("Target", "").lstrip("/")
    return MODEL_PART


def _matrix(text: str | None) -> np.ndarray:
    m = np.eye(4)
    if text:
        v = [float(x) for x in text.split()]
        if len(v) == 12:     # 3x4, convenzione a vettore riga: [x y z 1] · M
            m[:3, :3] = np.array(v[:9]).reshape(3, 3).T
            m[:3, 3] = v[9:]
    return m


def load(path: Path):
    """-> (lista di (nome, vertici, facce) già trasformati nello spazio di costruzione, unità, avvisi)."""
    import trimesh

    warnings: list[str] = []
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(_read(z, _model_part(z)))
    unit = UNITS.get(root.get("unit", "millimeter"), "Millimeters")
    objects: dict[str, dict] = {}
    for obj in root.iter(f"{{{NS}}}object"):
        oid = obj.get("id")
        entry = {"name": obj.get("name") or "", "mesh": None, "components": []}
        mesh = next((c for c in obj if _tag(c) == "mesh"), None)
        if mesh is not None:
            verts = np.array([[float(v.get("x")), float(v.get("y")), float(v.get("z"))] for v in mesh.iter(f"{{{NS}}}vertex")])
            tris = np.array([[int(t.get("v1")), int(t.get("v2")), int(t.get("v3"))] for t in mesh.iter(f"{{{NS}}}triangle")], dtype=int)
            if len(verts) and len(tris):
                entry["mesh"] = (verts, tris)
        for comp in obj.iter(f"{{{NS}}}component"):
            if comp.get("path"):
                warnings.append("3MF: componenti in altri file del pacchetto ignorati")
                continue
            entry["components"].append((comp.get("objectid"), _matrix(comp.get("transform"))))
        objects[oid] = entry

    out: list[tuple[str, np.ndarray, np.ndarray]] = []
    produced = [0]

    def emit(oid: str, tr: np.ndarray, name: str, depth: int = 0) -> None:
        e = objects.get(oid)
        if e is None or depth > 16:
            warnings.append(f"3MF: riferimento all'oggetto {oid} non risolto")
            return
        label = e["name"] or name
        if e["mesh"] is not None:
            v, f = e["mesh"]
            produced[0] += len(f)
            if produced[0] > MAX_TRIANGLES:
                raise ValueError(f"3MF: oltre {MAX_TRIANGLES} triangoli dopo l'espansione dei componenti: file troppo grande o malformato")
            out.append((label, (np.c_[v, np.ones(len(v))] @ tr.T)[:, :3], f))
        for cid, ctr in e["components"]:
            emit(cid, tr @ ctr, label, depth + 1)

    items = [(i.get("objectid"), _matrix(i.get("transform"))) for i in root.iter(f"{{{NS}}}item")]
    if not items:      # per la specifica si costruiscono solo gli oggetti elencati in <build>
        warnings.append("3MF senza elementi di costruzione (<build><item>): nessun oggetto da importare")
    for oid, tr in items:
        emit(oid, tr, f"Oggetto {oid}")
    if not out:
        warnings.append("Il file 3MF non contiene mesh")
    # solo le mesh valide, con la stessa normalizzazione degli altri formati
    meshes = []
    for name, v, f in out:
        m = trimesh.Trimesh(v, f, process=False)
        if len(m.faces):
            meshes.append((name, m))
    return meshes, unit, warnings


def write(path: Path, meshes: list[tuple[str, "object"]]) -> None:
    """Scrive 3MF in millimetri: un oggetto per mesh (nome incluso)."""
    from xml.sax.saxutils import quoteattr

    parts = [f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="{NS}">'
             '<metadata name="Description">BOZZA Narwhal: da verificare e approvare prima della produzione</metadata><resources>']
    for i, (name, m) in enumerate(meshes, 1):
        parts.append(f'<object id="{i}" type="model" name={quoteattr(name or f"Oggetto {i}")}><mesh><vertices>')
        parts.extend(f'<vertex x="{x:.6f}" y="{y:.6f}" z="{z:.6f}"/>' for x, y, z in m.vertices)
        parts.append("</vertices><triangles>")
        parts.extend(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in m.faces)
        parts.append("</triangles></mesh></object>")
    parts.append("</resources><build>")
    parts.extend(f'<item objectid="{i}"/>' for i in range(1, len(meshes) + 1))
    parts.append("</build></model>")
    ctype = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
    rels = (f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{REL_NS}"><Relationship Target="/{MODEL_PART}" Id="rel0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ctype)
        z.writestr("_rels/.rels", rels)
        z.writestr(MODEL_PART, "".join(parts))
