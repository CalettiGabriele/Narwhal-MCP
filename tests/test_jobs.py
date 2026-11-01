import time

from rhino_bridge.jobs import JobManager


def wait(mgr, jid):
    for _ in range(200):
        st = mgr.status(jid)
        if st["state"] in ("done", "error"):
            return st
        time.sleep(0.01)
    raise AssertionError("timeout")


def test_job_done_and_sequential_order():
    order = []
    mgr = JobManager(lambda fn: fn())
    a = mgr.submit(lambda: order.append("a") or 1)
    b = mgr.submit(lambda: order.append("b") or 2)
    assert wait(mgr, a)["result"] == 1 and wait(mgr, b)["result"] == 2
    assert order == ["a", "b"]


def test_job_error_and_unknown():
    def boom():
        raise ValueError("x")

    mgr = JobManager(lambda fn: fn())
    st = wait(mgr, mgr.submit(boom))
    assert st["state"] == "error" and "ValueError" in st["error"]
    assert mgr.status("job-nope") is None
