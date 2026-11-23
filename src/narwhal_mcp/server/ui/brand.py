"""Marchio Narwhal: un narvalo di profilo, silhouette piatta a un colore (ispirata alla sobrietà dei marchi CAD).

Il disegno usa `currentColor`: prende il colore del testo dell'host (chiaro o scuro) senza varianti separate.
"""

import math

VIEWBOX = "0 0 128 64"

# corpo: testa a sinistra, dorso, peduncolo, pinna caudale biforcuta, ventre
_BODY = (
    "M33 37 C31 27 41 20 56 19 C73 18 88 23 99 30 C102 31.5 104 32 106 31 "
    "C109 25 115 21 121 20 C118 26 114 31 110 34 C115 37 119 42 121 48 "
    "C115 47 109 44 105 40 C103 39.5 101 40 98 41 C86 46 71 48 56 47 C43 46 34 43 33 37 Z"
)
_FIN = "M50 45 L58 46 C54 53 47 56 41 56 C46 54 49 50 50 45 Z"   # stesso verso del corpo: nessun buco dove si sovrappongono
_EYE = (39.5, 31.0, 1.7)
_TUSK_BASE, _TUSK_TIP, _TUSK_W = (35.0, 31.0), (3.0, 9.5), 2.0
_SEGMENTS = [(0.0, 0.2), (0.25, 0.45), (0.5, 0.68), (0.73, 1.0)]   # tagli obliqui: richiamano la spirale della zanna


def _tusk() -> str:
    (bx, by), (tx, ty) = _TUSK_BASE, _TUSK_TIP
    dx, dy = tx - bx, ty - by
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    skew = 1.4   # obliquità dei tagli lungo l'asse

    def pt(t: float, side: float) -> str:
        w = _TUSK_W * (1 - t) ** 0.9
        s = t * length + side * skew * (1 - t)
        return f"{bx + ux * s + nx * w * side:.2f} {by + uy * s + ny * w * side:.2f}"

    parts = []
    for a, b in _SEGMENTS:
        if b >= 1.0:
            parts.append(f"M{pt(a, 1)} L{tx:.2f} {ty:.2f} L{pt(a, -1)} Z")
        else:
            parts.append(f"M{pt(a, 1)} L{pt(b, 1)} L{pt(b, -1)} L{pt(a, -1)} Z")
    return " ".join(parts)


def _eye() -> str:
    x, y, r = _EYE
    return f"M{x - r:.2f} {y:.2f} a{r} {r} 0 1 0 {2 * r} 0 a{r} {r} 0 1 0 {-2 * r} 0 Z"


def mark_path() -> str:
    return f"{_BODY} {_eye()} {_FIN} {_tusk()}"   # occhio in verso opposto: resta vuoto con nonzero


def logo_svg(height: int = 22, color: str = "currentColor", title: str = "Narwhal") -> str:
    """Solo il marchio, alto `height` px, nel colore del testo."""
    w = round(height * 2)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{VIEWBOX}" width="{w}" height="{height}" role="img" '
            f'aria-label="{title}"><path fill="{color}" fill-rule="nonzero" d="{mark_path()}"/></svg>')


def icon_svg(size: int = 64, ink: str = "#0F2233", paper: str = "#FFFFFF") -> str:
    """Icona quadrata (app, favicon, README): narvalo chiaro su fondo inchiostro."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}" role="img" aria-label="Narwhal">'
            f'<rect width="64" height="64" rx="14" fill="{ink}"/>'
            f'<g transform="translate(3 15) scale(0.455)"><path fill="{paper}" fill-rule="nonzero" d="{mark_path()}"/></g></svg>')
