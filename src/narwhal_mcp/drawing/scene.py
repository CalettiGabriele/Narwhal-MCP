"""Scena 2D in mm di carta (origine in basso a sinistra): il formato intermedio da cui escono PDF, DXF, SVG e PNG."""

from dataclasses import dataclass, field

Point = tuple[float, float]


@dataclass(frozen=True)
class Style:
    width: float                      # spessore linea in mm
    color: tuple[int, int, int] = (0, 0, 0)
    dash: tuple[float, float] | None = None   # (tratto, vuoto) in mm


# spessori e tipi di linea per layer (piano §Template; valori di esempio da allineare allo standard aziendale)
STYLES: dict[str, Style] = {
    "cornice": Style(0.50),
    "cartiglio": Style(0.25),
    "visible": Style(0.35),
    "hidden": Style(0.18, (80, 80, 80), (2.0, 1.0)),
    "section": Style(0.50),
    "retino": Style(0.13, (90, 90, 90)),
    "quote": Style(0.18, (0, 70, 160)),
    "testo": Style(0.18),
    "bozza": Style(0.18, (190, 30, 30)),
    "evidenza": Style(0.45, (200, 60, 0)),
    "sfondo": Style(0.20, (150, 150, 150)),
}


@dataclass
class Line:
    layer: str
    points: list[Point]
    closed: bool = False


@dataclass
class Text:
    layer: str
    x: float
    y: float
    height: float
    text: str
    rotation: float = 0.0   # gradi, antiorario
    anchor: str = "left"    # left | center


@dataclass
class Scene:
    width: float
    height: float
    items: list = field(default_factory=list)

    def line(self, layer: str, points: list[Point], closed: bool = False) -> None:
        if len(points) >= 2:
            self.items.append(Line(layer, [(float(x), float(y)) for x, y in points], closed))

    def rect(self, layer: str, x0: float, y0: float, x1: float, y1: float) -> None:
        self.line(layer, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], closed=True)

    def text(self, layer: str, x: float, y: float, height: float, text: str, rotation: float = 0.0, anchor: str = "left") -> None:
        if text:
            self.items.append(Text(layer, float(x), float(y), float(height), str(text), rotation, anchor))

    def lines(self) -> list[Line]:
        return [i for i in self.items if isinstance(i, Line)]

    def texts(self) -> list[Text]:
        return [i for i in self.items if isinstance(i, Text)]
