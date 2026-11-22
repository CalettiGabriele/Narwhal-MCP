"""Servizio completo (composizione dei mixin)."""

from .core import NarwhalCore, NarwhalError  # noqa: F401
from .drawing_service import DrawingMixin
from .quick import QuickMixin
from .sheets_service import SheetMixin


class Narwhal(QuickMixin, DrawingMixin, SheetMixin, NarwhalCore):
    pass
