import pytest

pytestmark = pytest.mark.native


def test_worker_timeout_is_a_clear_error():
    from narwhal_mcp.engines.native.engine import WorkerError, run_worker

    with pytest.raises(WorkerError, match="tempo massimo"):
        run_worker("ping", {}, timeout=0.01)


def test_worker_errors_do_not_crash_the_server(tmp_path):
    from narwhal_mcp.engines.native.engine import WorkerError, run_worker

    with pytest.raises(WorkerError, match="Operazione sconosciuta"):
        run_worker("rm-rf", {})
    bad = tmp_path / "rotto.step"
    bad.write_text("non è uno step", encoding="utf-8")
    with pytest.raises(WorkerError):
        run_worker("read", {"format": "step", "path": str(bad), "derived_dir": str(tmp_path / "d"), "units": None})


def test_occ_noise_never_reaches_server_stdout(capfd, samples, tmp_path):
    """OCC scrive sullo stdout (S3): nel worker è reindirizzato, nel processo del server non deve comparire nulla."""
    from narwhal_mcp.engines.native.engine import NativeEngine

    reader = NativeEngine().readers()[0]
    reader.read(samples / "piastra_con_foro.step", tmp_path / "src-0001")
    out, _err = capfd.readouterr()
    assert out == ""
