import time

from narwhal_mcp.services.jobs import JobManager


def wait(jm, jid):
    for _ in range(300):
        st = jm.status(jid)
        if st["state"] in ("done", "error"):
            return st
        time.sleep(0.01)
    raise AssertionError("timeout")


def test_job_done_error_unknown():
    jm = JobManager()
    assert wait(jm, jm.submit("x", lambda a: a * 2, 21))["result"] == 42

    def boom():
        raise ValueError("no")

    st = wait(jm, jm.submit("y", boom))
    assert st["state"] == "error" and st["error"] == "no" and st["error_type"] == "ValueError"
    assert jm.status("job-nope") is None
