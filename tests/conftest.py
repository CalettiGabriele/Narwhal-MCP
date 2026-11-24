import importlib.util
import json
from pathlib import Path

import pytest

from narwhal_mcp.server import state
from narwhal_mcp.services.narwhal import Narwhal
from narwhal_mcp.services.project import Project

ROOT = Path(__file__).parent
SAMPLES = ROOT.parent / "samples"
HAS_NATIVE = all(importlib.util.find_spec(m) for m in ("OCP", "rhino3dm", "trimesh"))


def pytest_collection_modifyitems(config, items):
    if HAS_NATIVE:
        return
    skip = pytest.mark.skip(reason="motore native non disponibile (OCP/rhino3dm/trimesh)")
    for item in items:
        if "native" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _downloads_in_tmp(tmp_path, monkeypatch):
    """I test non scrivono mai nella cartella Download dell'utente."""
    monkeypatch.setenv("NARWHAL_DOWNLOADS", str(tmp_path / "downloads"))


@pytest.fixture
def samples() -> Path:
    return SAMPLES


@pytest.fixture
def fake_file() -> Path:
    return ROOT / "fixtures" / "piastra.fake.json"


@pytest.fixture(params=["fake", pytest.param("native", marks=pytest.mark.native)])
def engine_name(request) -> str:
    return request.param


@pytest.fixture
def project(tmp_path) -> Project:
    return Project.open(tmp_path / "progetto", name="prova")


def _service(engine: str, project: Project) -> Narwhal:
    from narwhal_mcp.engines import get_engine

    return Narwhal(engine=get_engine(engine), project=project)


@pytest.fixture
def nw(engine_name, project) -> Narwhal:
    """Servizio con il motore parametrizzato (fake e native): stessa suite di contratto."""
    return _service(engine_name, project)


@pytest.fixture
def model_path(engine_name, samples, fake_file) -> Path:
    return fake_file if engine_name == "fake" else samples / "piastra_con_foro.step"


@pytest.fixture
def fake_service(project) -> Narwhal:
    nw = _service("fake", project)
    state.set_service(nw)
    yield nw
    state.set_service(None)


@pytest.fixture
def native_service(project) -> Narwhal:
    nw = _service("native", project)
    state.set_service(nw)
    yield nw
    state.set_service(None)
