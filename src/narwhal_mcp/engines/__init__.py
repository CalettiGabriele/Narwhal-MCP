"""Motori geometrici. `native` è il predefinito; `fake` serve ai test; `rhino` è un segnaposto (Fase 4)."""

import os

from ..ports import GeometryEngine


def get_engine(name: str | None = None) -> GeometryEngine:
    name = name or os.environ.get("NARWHAL_ENGINE", "native")
    if name == "native":
        from .native.engine import NativeEngine

        return NativeEngine()
    if name == "fake":
        from .fake.engine import FakeEngine

        return FakeEngine()
    raise ValueError(f"Motore sconosciuto: {name!r} (disponibili: native, fake; rhino previsto in Fase 4)")
