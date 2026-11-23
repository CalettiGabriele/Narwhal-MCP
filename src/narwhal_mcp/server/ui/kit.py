"""Pezzi comuni delle MCP App: barra del marchio, timbro BOZZA, foglio tecnico, piè di pagina verso la chat."""

from prefab_ui.components import Div, Svg, Text

from .brand import logo_svg


def brand_bar(task: str, subtitle: str | None = None):
    """Barra in alto: marchio, «Narwhal» + nome dell'attività in arancione, contesto in grigio. Restituisce il contenitore
    per aggiungere azioni a destra (`with brand_bar(...): Button(...)`)."""
    bar = Div(css_class="nw-bar")
    with bar:
        with Div(css_class="nw-brand"):
            Svg(logo_svg(18), aria_label="Narwhal")
            Text("Narwhal", css_class="nw-title")
            Text(task, css_class="nw-title nw-accent")
        if subtitle:
            Text(subtitle, css_class="nw-sub")
        Div(css_class="nw-spacer")
    return bar


def label(text: str):
    return Text(text, css_class="nw-label")


def hint(text: str):
    return Text(text, css_class="nw-hint")


def sheet(svg: str, grid: bool = True):
    """Foglio tecnico (con griglia per il modello, carta liscia per la tavola); `svg` può essere un template `{{ ... }}`."""
    with Div(css_class="nw-sheet" if grid else "nw-sheet nw-plain") as box:
        Svg(svg, width="100%")
    return box
