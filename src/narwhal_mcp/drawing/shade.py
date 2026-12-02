"""Anteprime ombreggiate: codifica compatta delle mesh per il visualizzatore e rendering PNG nel core (nessun OCC, nessun GPU).

Il PNG usa uno z-buffer in numpy con ombreggiatura di Gouraud, illuminazione lambertiana a due facce e sovracampionamento 2×:
uguale su ogni sistema operativo. È un'anteprima, non un disegno di produzione.
"""

import base64
import io
import math

import numpy as np
from PIL import Image, ImageDraw

BASE = np.array([176, 188, 200], float)       # grigio-azzurro del materiale
DIM = np.array([205, 210, 215], float)        # contesto quando c'è una selezione
SIGNAL = np.array([232, 89, 12], float)       # arancione segnale (stesso accento dell'interfaccia)
BACKGROUND = (251, 250, 247)
MAX_PNG_TRIANGLES = 200_000


def encode_mesh(m: dict) -> dict | None:
    """{positions, normals, indices} (liste piatte) -> dati compatti: posizioni in uint16 nel proprio ingombro, normali int8,
    indici uint16 (uint32 oltre 65535 vertici), tutto in base64."""
    P = np.asarray(m["positions"], float).reshape(-1, 3)
    if not len(P) or not len(m["indices"]):
        return None
    lo, hi = P.min(axis=0), P.max(axis=0)
    span = np.maximum(hi - lo, 1e-9)
    q = np.round((P - lo) / span * 65535).astype("<u2")
    n = np.clip(np.round(np.asarray(m["normals"], float).reshape(-1, 3) * 127), -127, 127).astype("i1")
    wide = len(P) > 65535
    idx = np.asarray(m["indices"]).astype("<u4" if wide else "<u2")
    b64 = lambda a: base64.b64encode(a.tobytes()).decode("ascii")   # noqa: E731
    return {"lo": [round(x, 3) for x in lo], "hi": [round(x, 3) for x in hi], "p": b64(q), "n": b64(n), "i": b64(idx),
            "i32": wide, "tris": int(len(idx) // 3)}


def decode_mesh(e: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    lo, hi = np.array(e["lo"]), np.array(e["hi"])
    q = np.frombuffer(base64.b64decode(e["p"]), "<u2").reshape(-1, 3).astype(float)
    P = lo + q / 65535 * np.maximum(hi - lo, 1e-9)
    N = np.frombuffer(base64.b64decode(e["n"]), "i1").reshape(-1, 3).astype(float) / 127
    N /= np.maximum(np.linalg.norm(N, axis=1), 1e-9)[:, None]
    I = np.frombuffer(base64.b64decode(e["i"]), "<u4" if e["i32"] else "<u2").reshape(-1, 3).astype(int)
    return P, N, I


def _raster(px, py, depth, inten, rgb, W: int, H: int) -> np.ndarray:
    """Rasterizzazione con z-buffer: un triangolo alla volta sul suo riquadro, ombreggiatura di Gouraud (intensità per vertice)."""
    zbuf = np.full((H, W), np.inf)
    img = np.empty((H, W, 3), np.uint8)
    img[:] = BACKGROUND
    eps = 1e-3
    for k in range(len(px)):
        x, y = px[k], py[k]
        xmin, xmax = max(int(math.floor(x.min())), 0), min(int(math.ceil(x.max())), W - 1)
        ymin, ymax = max(int(math.floor(y.min())), 0), min(int(math.ceil(y.max())), H - 1)
        if xmin > xmax or ymin > ymax:
            continue
        den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
        if abs(den) < 1e-12:
            continue
        gx = np.arange(xmin, xmax + 1) + 0.5
        gy = (np.arange(ymin, ymax + 1) + 0.5)[:, None]
        w0 = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
        w1 = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -eps) & (w1 >= -eps) & (w2 >= -eps)
        if not inside.any():
            continue
        z = w0 * depth[k, 0] + w1 * depth[k, 1] + w2 * depth[k, 2]
        sub = zbuf[ymin:ymax + 1, xmin:xmax + 1]
        upd = inside & (z < sub)
        if not upd.any():
            continue
        sub[upd] = z[upd]
        val = np.clip(w0 * inten[k, 0] + w1 * inten[k, 1] + w2 * inten[k, 2], 0.0, 1.0)
        img[ymin:ymax + 1, xmin:xmax + 1][upd] = np.clip(rgb[k] * val[upd][:, None], 0, 255).astype(np.uint8)
    return img


def render_png(meshes: dict[str, dict], selected: set[str], look, up, size: tuple[int, int] = (960, 640), caption: str = "") -> bytes:
    """Rende le mesh codificate con `encode_mesh`. Con `selected` gli altri oggetti sono attenuati e la selezione è evidenziata."""
    look = np.array(look, float)
    look /= np.linalg.norm(look)
    x = np.cross(np.array(up, float), -look)
    x /= np.linalg.norm(x)
    y = np.cross(-look, x)
    light = -0.35 * x + 0.55 * y - 0.75 * look
    light /= np.linalg.norm(light)
    total = sum(int(e.get("tris", 0)) for e in meshes.values())
    if total > MAX_PNG_TRIANGLES:       # prima di decodificare: niente allocazioni per un modello che non si renderebbe
        raise ValueError(f"Modello troppo grande per l'anteprima ({total} triangoli): seleziona meno oggetti")
    tris, inten, colors = [], [], []
    for oid, enc in meshes.items():
        P, N, I = decode_mesh(enc)
        tris.append(P[I])
        lam = np.abs(N[I] @ light)                                             # illuminazione a due facce, per vertice
        inten.append(0.62 + 0.38 * lam if oid in selected else 0.40 + 0.60 * lam)   # la selezione resta vivida anche in ombra
        base = SIGNAL if oid in selected else (DIM if selected else BASE)
        colors.append(np.tile(base, (len(I), 1)))
    if not tris:
        raise ValueError("Nessuna geometria 3D da mostrare")
    T, S, C = np.concatenate(tris), np.concatenate(inten), np.concatenate(colors)
    if len(T) > MAX_PNG_TRIANGLES:
        raise ValueError(f"Modello troppo grande per l'anteprima ({len(T)} triangoli): seleziona meno oggetti")
    u, v, d = T @ x, T @ y, T @ look                                         # schermo e profondità (maggiore = più lontano)
    W, H = size
    ss = 2 if len(T) <= 60_000 else 1
    margin = 0.06
    scale = min(W * (1 - 2 * margin) / max(np.ptp(u), 1e-9), H * (1 - 2 * margin) / max(np.ptp(v), 1e-9)) * ss
    px = (u - u.min()) * scale + (W * ss - np.ptp(u) * scale) / 2
    py = (H * ss) - ((v - v.min()) * scale + (H * ss - np.ptp(v) * scale) / 2)
    img = Image.fromarray(_raster(px, py, d, S, C, W * ss, H * ss))
    if ss > 1:
        img = img.resize((W, H), Image.LANCZOS)
    if caption:
        ImageDraw.Draw(img).text((12, 10), caption, fill=(90, 100, 110))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
