"""Servizio completo (composizione dei mixin)."""

from .build import BuildMixin
from .core import NarwhalCore, NarwhalError  # noqa: F401
from .hydro import HydroMixin
from .loads import LoadMixin
from .drawing_service import DrawingMixin
from .production import FlatPatternMixin, ProductionMixin, TubeMixin
from .quick import QuickMixin
from .nesting import NestingMixin
from .sketch import SketchMixin
from .templates import TemplateMixin
from .welding import WeldingMixin
from .revisions import RevisionMixin
from .shading import ShadingMixin
from .sheets_service import SheetMixin


class Narwhal(LoadMixin, HydroMixin, SketchMixin, TemplateMixin, WeldingMixin, NestingMixin, ShadingMixin, BuildMixin, RevisionMixin, TubeMixin, FlatPatternMixin, ProductionMixin, QuickMixin, DrawingMixin, SheetMixin, NarwhalCore):
    pass
