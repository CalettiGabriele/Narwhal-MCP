"""Costruzione di un pezzo da specifica (build_from_spec): scrive uno STEP con il nome del pezzo."""

from pathlib import Path

from . import builders


def build_part(spec: dict, path: Path) -> dict:
    from ...domain.spec import PartSpec

    ps = PartSpec.model_validate(spec)
    shape = builders.build_shape(ps)
    info = builders.check_shape(shape)
    path.parent.mkdir(parents=True, exist_ok=True)
    builders.write_step(shape, path, ps.name)
    return {"file": str(path), **info}
