"""Retini: linee parallele (o incrociate) ritagliate sulla regione, con fori."""

import math

from shapely.geometry import LineString, Polygon

PATTERNS = {"Hatch1": (45.0,), "Hatch2": (135.0,), "Grid": (0.0, 90.0), "Cross": (45.0, 135.0)}


def hatch_lines(exterior, holes, spacing: float, angles: tuple[float, ...]) -> list[list[tuple[float, float]]]:
    """Linee di retino dentro il poligono (esterno meno fori). Coordinate nella stessa unità del poligono."""
    poly = Polygon(exterior, holes)
    if poly.is_empty or not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty or spacing <= 0:
        return []
    minx, miny, maxx, maxy = poly.bounds
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
    radius = math.hypot(maxx - minx, maxy - miny) / 2 + spacing
    out: list[list[tuple[float, float]]] = []
    for ang in angles:
        a = math.radians(ang)
        dx, dy = math.cos(a), math.sin(a)
        nx, ny = -dy, dx
        n = int(radius / spacing) + 1
        for k in range(-n, n + 1):
            ox, oy = cx + nx * k * spacing, cy + ny * k * spacing
            seg = LineString([(ox - dx * radius, oy - dy * radius), (ox + dx * radius, oy + dy * radius)])
            hit = seg.intersection(poly)
            geoms = getattr(hit, "geoms", [hit])
            for g in geoms:
                if isinstance(g, LineString) and g.length > 1e-6:
                    out.append([(round(x, 4), round(y, 4)) for x, y in g.coords])
    return out
