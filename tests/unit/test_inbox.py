import base64
from pathlib import Path

import pytest

from narwhal_mcp.services.narwhal import Narwhal

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "piastra_con_foro.step"


@pytest.fixture
def nw(tmp_path, monkeypatch):
    monkeypatch.setenv("NARWHAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NARWHAL_INBOX", str(tmp_path / "inbox"))
    n = Narwhal()
    n.open_project(str(tmp_path / "proj"), None, None)
    return n


def test_import_by_name_from_inbox(nw, tmp_path):
    nw.inbox_dir()
    (tmp_path / "inbox" / "piastra_con_foro.step").write_bytes(SAMPLE.read_bytes())
    assert nw.import_model("piastra_con_foro.step")["objects"] >= 1


def test_import_content_text(nw):
    r = nw.import_model_content("p.step", SAMPLE.read_text())
    assert r["objects"] >= 1 and r["saved_in_inbox"].endswith("p.step")


def test_import_content_base64_chunks(nw):
    raw = SAMPLE.read_bytes()
    a, b = raw[:1000], raw[1000:]
    assert nw.import_model_content("q.step", base64.b64encode(a).decode(), "base64", 1, 2)["received_part"] == 1
    assert nw.import_model_content("q.step", base64.b64encode(b).decode(), "base64", 2, 2)["objects"] >= 1


def test_not_found_message(nw):
    with pytest.raises(Exception, match="inbox"):
        nw.import_model("non_esiste.step")


def test_sandbox_path_gets_targeted_error(nw):
    with pytest.raises(Exception, match="import_model_content"):
        nw.import_model("/mnt/user-data/uploads/x.step")


def test_analyze_with_content(nw):
    r = nw.analyze_model("/mnt/user-data/uploads/piastra_con_foro.step", content=SAMPLE.read_text())
    assert r["import"]["objects"] >= 1 and r["conventions"]["checked"] >= 1
