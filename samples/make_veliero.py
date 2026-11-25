"""Genera `veliero_8m_nw80.3dm`: modello di cantiere di un cabinato a vela in alluminio da 8 m (progetto fittizio «NW 80»).

Lo scafo è a più spigoli (multi-chine) come nei cantieri che lavorano l'alluminio: il fasciame è fatto di lamiere piane
(sviluppabili), quindi ogni lamiera è un solido con facce piane esatte. Ogni pezzo sta in un layer `zona::sistema::tipo`
e porta i metadati di produzione (codice pezzo, tipo, spessore, materiale, ordinate, ponte, note di lavorazione).

Riferimenti: asse longitudinale X (verso prua), Y a sinistra, Z in alto; unità mm; ordinata 0 = specchio di poppa,
passo ordinate 800 mm; piano di costruzione Z = 0 (fondo scafo a mezzanave).

    uv run python samples/make_veliero.py

Nota: rhino3dm non crea estrusioni (crash noto), quindi i prismi si costruiscono come mesh chiuse e si convertono in
B-rep con `Brep.CreateFromMesh`: le facce restano piane ed esatte.
"""

import math
import sys
from pathlib import Path

import numpy as np
import rhino3dm as r
import shapely
from shapely.geometry import Polygon

OUT = Path(__file__).parent / "veliero_8m_nw80.3dm"
PASSO = 800.0
DECK_Z = 1250.0

# --- scafo: allineamenti (x, y, z) -------------------------------------------------------------------------------------
XS = [0, 2200, 3800, 5600, 7300, 8000]                            # stazioni delle lamiere (l'ultima è la prua piatta)
SHEER_Y = [1050, 1300, 1350, 1050, 420, 60]
CHINE_Z = [480, 400, 350, 400, 650, 900]                          # quota dello spigolo: la sua y si ricava dalla planarità
KEEL_Z0 = 200                                                     # chiglia allo specchio; il resto segue la planarità


def _unit(v):
    v = np.asarray(v, float)
    return v / (np.linalg.norm(v) or 1.0)


def hull_lines():
    """Sheer, spigolo e chiglia. Ogni lamiera è piana per costruzione: dati sheer e primo punto dello spigolo, la y dello
    spigolo successivo (alla quota voluta) e la z della chiglia si ricavano dal piano della lamiera precedente."""
    S = [(x, y, DECK_Z) for x, y in zip(XS, SHEER_Y)]
    C = [(0.0, 950.0, CHINE_Z[0])]
    for i in range(len(XS) - 1):
        p0, p1, c0 = np.array(S[i]), np.array(S[i + 1]), np.array(C[i])
        n = np.cross(p1 - p0, c0 - p0)
        x, z = XS[i + 1], CHINE_Z[i + 1]
        y = p0[1] - (n[0] * (x - p0[0]) + n[2] * (z - p0[2])) / n[1]
        C.append((float(x), float(y), float(z)))
    K = [(0.0, 0.0, float(KEEL_Z0))]
    for i in range(len(XS) - 1):
        c0, c1, k0 = np.array(C[i]), np.array(C[i + 1]), np.array(K[i])
        n = np.cross(c1 - c0, k0 - c0)
        x = XS[i + 1]
        K.append((float(x), 0.0, float(c0[2] - (n[0] * (x - c0[0]) + n[1] * (0 - c0[1])) / n[2])))
    return S, C, K


S, C, K = hull_lines()


def _lerp_chain(chain, x):
    for a, b in zip(chain, chain[1:]):
        if a[0] - 1e-9 <= x <= b[0] + 1e-9 and b[0] > a[0]:
            t = (x - a[0]) / (b[0] - a[0])
            return tuple(a[i] + t * (b[i] - a[i]) for i in range(3))
    raise ValueError(f"x={x} fuori dallo scafo")


def section(x):
    """Sezione trasversale a x: [(y, z)] da sinistra (+y) a destra, chiusa dal ponte."""
    s, c, k = _lerp_chain(S, x), _lerp_chain(C, x), _lerp_chain(K, x)
    return [(s[1], s[2]), (c[1], c[2]), (0.0, k[2]), (-c[1], c[2]), (-s[1], s[2])]


def hull_z(x, y):
    """Quota del fondo/murata a (x, |y|)."""
    s, c, k = _lerp_chain(S, x), _lerp_chain(C, x), _lerp_chain(K, x)
    y = abs(y)
    if y <= c[1]:
        return k[2] + (c[2] - k[2]) * (y / c[1])
    return c[2] + (s[2] - c[2]) * ((y - c[1]) / (s[1] - c[1]))


# --- geometria solida ---------------------------------------------------------------------------------------------------
def _basis(pts):
    p = np.asarray(pts, float)
    n = np.zeros(3)
    for a, b in zip(p, np.roll(p, -1, axis=0)):          # Newell
        n += np.cross(a, b)
    n = _unit(n)
    u = _unit(p[1] - p[0])
    if abs(np.dot(u, n)) > 1e-6:
        u = _unit(u - np.dot(u, n) * n)
    return p[0], u, np.cross(n, u), n


def prism(outer, holes=(), t=6.0, hint=(0, 0, 1), centered=False):
    """Lamiera: poligono piano `outer` (con `holes`) spinto di spessore t nel verso di `hint`. Brep a facce piane esatte."""
    o, u, v, n = _basis(outer)

    def to2(p):
        d = np.subtract(p, o)
        return (float(np.dot(d, u)), float(np.dot(d, v)))

    poly = Polygon([to2(p) for p in outer], [[to2(p) for p in h] for h in holes])
    poly = poly.buffer(0) if not poly.is_valid else poly
    sign = 1.0 if np.dot(n, hint) >= 0 else -1.0
    off = n * t * sign
    base = -off / 2 if centered else np.zeros(3)
    tris = shapely.constrained_delaunay_triangles(poly)
    m = r.Mesh()
    idx: dict[tuple, int] = {}

    def vid(p):
        k = tuple(round(float(c), 4) for c in p)
        if k not in idx:
            m.Vertices.Add(*k)
            idx[k] = len(m.Vertices) - 1
        return idx[k]

    def to3(p2, up):
        return o + u * p2[0] + v * p2[1] + base + (off if up else 0.0)

    faces = []
    for g in tris.geoms:
        a, b, c = list(g.exterior.coords)[:3]
        cr = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        ia, ib, ic = (vid(to3(q, False)) for q in (a, b, c))
        ja, jb, jc = (vid(to3(q, True)) for q in (a, b, c))
        faces += [(ia, ic, ib), (ja, jb, jc)] if cr > 0 else [(ia, ib, ic), (ja, jc, jb)]
    rings = [list(poly.exterior.coords)[:-1]] + [list(h.coords)[:-1] for h in poly.interiors]
    for ri, ring in enumerate(rings):
        area = 0.5 * sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(ring, ring[1:] + ring[:1]))
        ring = ring if (area > 0) == (ri == 0) else ring[::-1]     # esterno antiorario, fori orari
        for p, q in zip(ring, ring[1:] + ring[:1]):
            a, b, c, d = vid(to3(p, False)), vid(to3(q, False)), vid(to3(q, True)), vid(to3(p, True))
            faces.append((a, b, c, d))
    for f in faces:
        m.Faces.AddFace(*f)
    verts = np.array([[m.Vertices[i].X, m.Vertices[i].Y, m.Vertices[i].Z] for i in range(len(m.Vertices))])
    vol = 0.0
    for f in faces:
        tri = [f[0], f[1], f[2]] + ([f[0], f[2], f[3]] if len(f) == 4 else [])
        for k in range(0, len(tri), 3):
            a, b, c = verts[tri[k]], verts[tri[k + 1]], verts[tri[k + 2]]
            vol += np.dot(a, np.cross(b, c)) / 6.0
    if vol < 0:
        m2 = r.Mesh()
        for p in verts:
            m2.Vertices.Add(*p)
        for f in faces:
            m2.Faces.AddFace(*f[::-1])
        m = m2
    m.Normals.ComputeNormals()
    m.Compact()
    b = r.Brep.CreateFromMesh(m, True)
    if b is None or not b.IsSolid:
        raise RuntimeError("prisma non valido")
    return b


def circle(cx, cz, rad, frame, n=None):
    n = n or (24 if rad < 30 else 40 if rad < 100 else 64)
    pts = [(cx + rad * math.cos(2 * math.pi * i / n), cz + rad * math.sin(2 * math.pi * i / n)) for i in range(n)]
    return [frame(*p) for p in pts]


def rect(x0, z0, x1, z1, frame):
    return [frame(x0, z0), frame(x1, z0), frame(x1, z1), frame(x0, z1)]


def slot(x0, z0, x1, z1, frame):
    """Foro di alleggerimento ovale (stadio)."""
    h = (z1 - z0) / 2
    cz, pts = (z0 + z1) / 2, []
    for i in range(17):
        a = -math.pi / 2 + math.pi * i / 16
        pts.append((x1 - h + h * math.cos(a), cz + h * math.sin(a)))
    for i in range(17):
        a = math.pi / 2 + math.pi * i / 16
        pts.append((x0 + h + h * math.cos(a), cz + h * math.sin(a)))
    return [frame(*p) for p in pts]


F_YZ = lambda x: (lambda y, z: (x, y, z))      # noqa: E731  piano trasversale (x costante)
F_XZ = lambda y: (lambda x, z: (x, y, z))      # noqa: E731  piano longitudinale (y costante)
F_XY = lambda z: (lambda x, y: (x, y, z))      # noqa: E731  piano orizzontale (z costante)


# --- file ---------------------------------------------------------------------------------------------------------------
f3 = r.File3dm()
f3.Settings.ModelUnitSystem = r.UnitSystem.Millimeters
_layers: dict[str, int] = {}
codes: dict[str, int] = {}


def layer(path: str) -> int:
    parts = path.split("::")
    cur, parent = "", None
    for p in parts:
        cur = f"{cur}::{p}" if cur else p
        if cur not in _layers:
            lay = r.Layer()
            lay.Name = p
            if parent is not None:
                lay.ParentLayerId = f3.Layers[parent].Id
            _layers[cur] = f3.Layers.Add(lay)
        parent = _layers[cur]
    return parent


def add(geo, path, name, sistema, tipo, spessore, materiale, x0, x1, ponte=1, descr="", note=""):
    codes[sistema] = codes.get(sistema, 0) + 1
    a = r.ObjectAttributes()
    a.LayerIndex, a.Name = layer(path), name
    for k, v in {"codice_pezzo": f"NW80-{sistema}-{codes[sistema]:03d}", "tipo_elemento": tipo, "spessore_mm": f"{spessore:g}",
                 "materiale": materiale, "ordinata_da": f"{min(x0, x1) / PASSO:.2f}".rstrip("0").rstrip("."),
                 "ordinata_a": f"{max(x0, x1) / PASSO:.2f}".rstrip("0").rstrip("."), "ponte": str(ponte),
                 "descrizione": descr or name, "revisione": "A", "note_lavorazione": note}.items():
        if v != "":
            a.SetUserString(k, v)
    f3.Objects.AddBrep(geo, a)


LASER = "Taglio laser/plasma, smusso bordi 2 mm, saldatura MIG continua, sabbiatura e primer epossidico"
CRITICO = "Cordone continuo a tenuta stagna, controllo con liquidi penetranti; sabbiatura e primer epossidico"

# 1. Fasciame: lamiere piane per lato -----------------------------------------------------------------------------------
inside = lambda x: (x, 0.0, 700.0)  # noqa: E731
for side, lato in ((-1, "dritta"), (1, "sinistra")):
    for i in range(len(S) - 1):
        sp, cp = (S[i][0], side * S[i][1], S[i][2]), (C[i][0], side * C[i][1], C[i][2])
        sn, cn = (S[i + 1][0], side * S[i + 1][1], S[i + 1][2]), (C[i + 1][0], side * C[i + 1][1], C[i + 1][2])
        poly = [sp, sn, cn, cp]
        poly = [p for j, p in enumerate(poly) if j == 0 or np.linalg.norm(np.subtract(p, poly[j - 1])) > 1e-6]
        cx = np.mean([p[0] for p in poly])
        add(prism(poly, t=5, hint=np.subtract(inside(cx), np.mean(poly, axis=0))),
            "Scafo::Fasciame::Murate", f"Lamiera di murata {lato} {i + 1}", "FA", "lamiera_fasciame", 5, "5083",
            poly[0][0], poly[1][0], 1, f"Lamiera di murata {lato} n. {i + 1} (tra ordinate {S[i][0] / PASSO:g} e {S[i + 1][0] / PASSO:g})", LASER)
    for i in range(len(C) - 1):
        cp, cn = (C[i][0], side * C[i][1], C[i][2]), (C[i + 1][0], side * C[i + 1][1], C[i + 1][2])
        kp, kn = K[i], K[i + 1]
        poly = [cp, cn, kn, kp]
        poly = [p for j, p in enumerate(poly) if j == 0 or np.linalg.norm(np.subtract(p, poly[j - 1])) > 1e-6]
        cx = np.mean([p[0] for p in poly])
        add(prism(poly, t=6, hint=np.subtract(inside(cx), np.mean(poly, axis=0))),
            "Scafo::Fasciame::Fondo", f"Lamiera di fondo {lato} {i + 1}", "FA", "lamiera_fasciame", 6, "5083",
            poly[0][0], poly[1][0], 1, f"Lamiera di fondo {lato} n. {i + 1}", LASER)

sp = section(0.0)
trans = [(0.0, *p) for p in sp]
add(prism(trans, t=6, hint=(1, 0, 0)), "Scafo::Fasciame::Specchio", "Specchio di poppa", "FA", "lamiera_fasciame", 6, "5083", 0, 0, 1,
    "Specchio di poppa con scarico del pozzetto", CRITICO)

stem = [(XS[-1], p[0], p[1]) for p in ((SHEER_Y[-1], DECK_Z), (-SHEER_Y[-1], DECK_Z), (-C[-1][1], C[-1][2]), (0.0, K[-1][2]), (C[-1][1], C[-1][2]))]
add(prism(stem, t=8, hint=(-1, 0, 0)), "Scafo::Fasciame::Specchio", "Lamiera di prua", "FA", "lamiera_fasciame", 8, "5083", XS[-1], XS[-1], 1,
    "Lamiera di chiusura della prua (ruota piatta)", CRITICO)

# 2. Struttura interna --------------------------------------------------------------------------------------------------
def inner_section(x, shrink=5.0):
    pts = [(y, z) for y, z in section(x)]
    poly = Polygon(pts + [pts[0]]).buffer(-shrink, join_style=2)
    return list(poly.exterior.coords)[:-1]


def bulkhead(ordinata, name, tipo, holes_2d, note, spess=6, in_tuga=False):
    x = ordinata * PASSO
    outer = [(x, y, z) for y, z in (_tuga_outline(x) if in_tuga else inner_section(x))]
    add(prism(outer, [[(x, *p) for p in h] for h in holes_2d], t=spess, hint=(1, 0, 0)),
        "Scafo::Struttura::Paratie", name, "PA", tipo, spess, "5083", x, x, 1, name, note)


TZ = 1700.0


def _tuga_outline(x):
    """Sezione della paratia dentro la tuga: scafo fino al ponte, poi i fianchi della tuga (y = ±645) fino al cielo."""
    sec = inner_section(x)      # [(y, z)] dal fianco sinistro (+y) al destro (-y), chiusa dal ponte
    port_sheer, stbd_sheer = sec[0], sec[-1]
    path = [(-645.0, TZ - 8), (-645.0, stbd_sheer[1]), stbd_sheer] + sec[::-1][1:-1] + [port_sheer, (645.0, port_sheer[1]), (645.0, TZ - 8)]
    return path


fx = F_YZ  # noqa: E731
bulkhead(2, "Paratia ord. 2 - gavone di poppa", "paratia",
         [rect(-230, 300, 230, 600, lambda y, z: (y, z)), circle(0, 160, 25, lambda y, z: (y, z))],
         "Botola di ispezione 460x300; foro D50 per passaggio cavo timoneria. " + LASER)
bulkhead(4, "Paratia ord. 4 - stagna sala macchine", "paratia_stagna",
         [rect(-280, 380, 280, 1480, lambda y, z: (y, z)), circle(-420, 150, 20, lambda y, z: (y, z)), circle(420, 150, 20, lambda y, z: (y, z)),
          circle(-460, 760, 12.5, lambda y, z: (y, z)), circle(-400, 760, 12.5, lambda y, z: (y, z)), circle(-340, 760, 12.5, lambda y, z: (y, z))],
         "Porta passaggio 560x1100; 2 scoli D40 al fondo; 3 passacavi D25. " + CRITICO, in_tuga=True)
bulkhead(6, "Paratia ord. 6 - cabina di prua", "paratia",
         [rect(-250, 450, 250, 1450, lambda y, z: (y, z))], "Porta passaggio 500x1000. " + LASER, in_tuga=True)
bulkhead(9, "Paratia ord. 9 - collisione", "paratia_stagna",
         [circle(0, 360, 25, lambda y, z: (y, z))], "Paratia di collisione stagna; foro D50 per scarico pozzetto ancora. " + CRITICO, spess=8)

for o in (1, 3, 5, 7, 8):
    x = o * PASSO
    pts = [(y, z) for y, z in inner_section(x, 5)]
    outer = Polygon(pts + [pts[0]])
    ring_in = outer.buffer(-70, join_style=2)
    add(prism([(x, *p) for p in list(outer.exterior.coords)[:-1]], [[(x, *p) for p in list(ring_in.exterior.coords)[:-1]]], t=6, hint=(1, 0, 0)),
        "Scafo::Struttura::Ordinate", f"Ordinata ad anello {o}", "OR", "ordinata", 6, "5083", x, x, 1,
        f"Ordinata ad anello n. {o}, anima 70 mm", LASER)

# paramezzale e longitudinali di fondo
x0, x1 = 800.0, 7000.0
keel_pts = [(x, 0.0, hull_z(x, 0) + 5) for x in (x0, 2200, 3800, 5600, x1)]
girder = keel_pts + [(p[0], 0.0, p[2] + 300) for p in reversed(keel_pts)]
add(prism(girder, t=8, hint=(0, 1, 0), centered=True), "Scafo::Struttura::Longitudinali", "Paramezzale", "LO", "longitudinale", 8, "5083",
    x0, x1, 1, "Paramezzale centrale, altezza 300", CRITICO)
for side, lato in ((-1, "dritto"), (1, "sinistro")):
    y = side * 520.0
    pts = [(x, y, hull_z(x, y) + 5) for x in (1600, 2400, 3200, 3800, 4800, 5600, 6400)]
    poly = pts + [(p[0], y, p[2] + 120) for p in reversed(pts)]
    add(prism(poly, t=6, hint=(0, 1, 0), centered=True), "Scafo::Struttura::Longitudinali", f"Longitudinale di fondo {lato}", "LO",
        "longitudinale", 6, "6082", 1600, 6400, 1, f"Longitudinale di fondo {lato}, bandella 120x6", LASER)

# 3. Coperta e tuga ----------------------------------------------------------------------------------------------------
deck_out = [(p[0], p[1], DECK_Z) for p in S] + [(p[0], -p[1], DECK_Z) for p in reversed(S)]
deck_out = [p for j, p in enumerate(deck_out) if j == 0 or np.linalg.norm(np.subtract(p, deck_out[j - 1])) > 1e-6]
if np.linalg.norm(np.subtract(deck_out[0], deck_out[-1])) < 1e-6:
    deck_out.pop()
deck_holes = [rect(700, -600, 2400, 600, F_XY(DECK_Z)), rect(2900, -650, 5200, 650, F_XY(DECK_Z)), rect(6300, -280, 6850, 280, F_XY(DECK_Z))]
deck_holes[0] = [(x, -y, z) for x, y, z in deck_holes[0]][::-1] if False else deck_holes[0]
add(prism(deck_out, deck_holes, t=4, hint=(0, 0, -1)), "Coperta::Coperta::Lamiera", "Lamiera di coperta", "CO", "lamiera_coperta", 4, "5083",
    0, 8000, 2, "Coperta con pozzetto, apertura tuga e boccaporto di prua", LASER + "; antisdrucciolo a rilievo")

add(prism(rect(2900, -650, 5200, 650, F_XY(TZ)), [circle(4400, 0, 150, lambda x, y: (x, y, TZ)), rect(3200, -250, 3800, 250, F_XY(TZ))],
          t=4, hint=(0, 0, -1)),
    "Tuga::Struttura::Lamiere", "Cielo tuga", "TU", "lamiera_tuga", 4, "5083", 2900, 5200, 2,
    "Cielo tuga con passaggio albero D300 e osteriggio 600x500", LASER)
for side, lato in ((-1, "dritta"), (1, "sinistra")):
    add(prism(rect(2900, DECK_Z, 5200, TZ, F_XZ(side * 650.0)), [rect(3300, 1380, 3900, 1600, F_XZ(side * 650.0)), rect(4150, 1380, 4750, 1600, F_XZ(side * 650.0))],
              t=4, hint=(0, -side, 0)),
        "Tuga::Struttura::Lamiere", f"Fiancata tuga {lato}", "TU", "lamiera_tuga", 4, "5083", 2900, 5200, 2,
        f"Fiancata tuga {lato} con due oblò rettangolari 600x220", LASER)
add(prism(rect(-650, DECK_Z, 650, TZ, F_YZ(5200.0)), t=4, hint=(-1, 0, 0)), "Tuga::Struttura::Lamiere", "Fronte tuga", "TU", "lamiera_tuga", 4,
    "5083", 5200, 5200, 2, "Fronte tuga", LASER)
add(prism(rect(-650, DECK_Z, 650, TZ, F_YZ(2900.0)), [rect(-300, 1280, 300, 1650, lambda y, z: (2900.0, y, z))], t=4, hint=(1, 0, 0)),
    "Tuga::Struttura::Lamiere", "Retro tuga con passaggio", "TU", "lamiera_tuga", 4, "5083", 2900, 2900, 2,
    "Retro tuga con apertura di cabina 600x370", LASER)

# 4. Allestimento ------------------------------------------------------------------------------------------------------
zb = hull_z(4400, 0) + 5
add(prism(rect(4250, -150, 4550, 150, F_XY(zb)), [rect(4340, -50, 4460, 50, F_XY(zb))], t=10, hint=(0, 0, 1)),
    "Allestimento::Alberatura::Supporti", "Piede d'albero", "AL", "piastra", 10, "5083", 4250, 4550, 1,
    "Piastra del piede d'albero con tenone 120x100", CRITICO)
for side, lato in ((-1, "dritto"), (1, "sinistro")):
    y = side * 250.0
    zl = hull_z(2400, y) + 5
    add(prism(rect(1800, zl, 3000, zl + 220, F_XZ(y)), [slot(2000, zl + 70, 2300, zl + 150, F_XZ(y)), slot(2500, zl + 70, 2800, zl + 150, F_XZ(y))],
              t=10, hint=(0, 1, 0), centered=True),
        "Allestimento::Meccanica::Supporti", f"Longherone motore {lato}", "AL", "supporto_motore", 10, "6082", 1800, 3000, 1,
        f"Longherone di sostegno motore {lato} con due alleggerimenti", LASER)
add(prism(rect(5200, -250, 5800, 250, F_XY(zb + 0)), [], t=4, hint=(0, 0, 1)), "Allestimento::Impianti::Serbatoi", "Fasciame fondo serbatoio gasolio",
    "AL", "serbatoio", 4, "5083", 5200, 5800, 1, "Fondo del serbatoio gasolio 600x500 (capacità circa 90 l)", CRITICO)
for side, lato in ((-1, "dritta"), (1, "sinistra")):
    for xx, nome, i in ((3700, "sartia", 1), (4300, "sartia bassa", 2)):
        y = side * 1330.0
        add(prism(rect(xx - 30, 1060, xx + 30, 1250, F_XZ(y)) , [circle(xx, 1200, 9, F_XZ(y))], t=8, hint=(0, -side, 0)),
            "Allestimento::Alberatura::Landre", f"Landa {nome} {lato}", "AL", "landa", 8, "316L", xx - 30, xx + 30, 2,
            f"Landa per {nome} {lato}, foro D18 per grillo", "Taglio idrogetto, lucidatura bordi, passivazione")

rudder = [(250, 0), (250, -250), (160, -900), (30, -1100), (-120, -1000), (-190, -250), (-170, 0)]
add(prism([(x, 0.0, z + 0.0) for x, z in [(p[0] + 300, p[1] + 250) for p in rudder]], t=40, hint=(0, 1, 0), centered=True),
    "Allestimento::Timoneria::Timone", "Pala del timone", "AL", "timone", 40, "5083", 100, 550, 1,
    "Pala del timone in lamiera 40 mm, profilo simmetrico approssimato", CRITICO)
fin = [(3300, 0), (4100, 0), (3900, -1300), (3600, -1300)]
add(prism([(x, 0.0, z) for x, z in fin], t=110, hint=(0, 1, 0), centered=True), "Allestimento::Zavorra::Deriva", "Deriva zavorrata", "AL",
    "zavorra", 110, "Pb", 3300, 4100, 1, "Deriva in piombo, circa 900 kg", "Colata e finitura; controllo peso")
holes = [(x, y) for x in (3200, 3500, 3800, 4100, 4300) for y in (-100, 100)]
add(prism(rect(3000, -200, 4400, 200, F_XY(5.0)), [circle(hx, hy, 9, lambda a, b: (a, b, 5.0)) for hx, hy in holes], t=12, hint=(0, 0, 1)),
    "Allestimento::Zavorra::Fissaggio", "Piastra di fissaggio deriva", "AL", "piastra", 12, "5083", 3000, 4400, 1,
    "Piastra di rinforzo per i bulloni della deriva, 10 fori D18", CRITICO)

# 5. Riferimenti (curve, solo per gli strumenti di controllo)
for o in range(0, 11):
    x = o * PASSO
    a = r.ObjectAttributes()
    a.LayerIndex, a.Name = layer("Riferimenti::Ordinate"), f"Ordinata {o}"
    f3.Objects.AddLine(r.Point3d(x, -1500, 0), r.Point3d(x, 1500, 0), a)
a = r.ObjectAttributes()
a.LayerIndex, a.Name = layer("Riferimenti::Ponti"), "Coperta"
f3.Objects.AddLine(r.Point3d(0, 0, DECK_Z), r.Point3d(8000, 0, DECK_Z), a)

f3.Write(str(OUT), 7)
print(f"{OUT.name}: {len(f3.Objects)} oggetti, {len(_layers)} layer, {OUT.stat().st_size / 1024:.0f} KB", file=sys.stderr)
