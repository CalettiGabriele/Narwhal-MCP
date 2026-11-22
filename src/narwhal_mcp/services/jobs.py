"""Job in background per le operazioni lunghe (sezioni, viste, annotazione, export): il client può attendere o interrogare."""

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

MAX_KEPT = 100


class JobManager:
    def __init__(self, workers: int = 2):
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="narwhal-job")
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def submit(self, label: str, fn, *args, **kwargs) -> str:
        job_id = "job-" + uuid.uuid4().hex[:8]
        with self._lock:
            self._jobs[job_id] = {"job_id": job_id, "label": label, "state": "queued", "submitted": time.time()}
            for old in list(self._jobs)[:-MAX_KEPT]:
                self._jobs.pop(old, None)

        def run():
            self._set(job_id, state="running", started=time.time())
            try:
                self._set(job_id, state="done", result=fn(*args, **kwargs), finished=time.time())
            except Exception as exc:  # noqa: BLE001
                self._set(job_id, state="error", error=str(exc), error_type=type(exc).__name__, finished=time.time())

        self._pool.submit(run)
        return job_id

    def _set(self, job_id: str, **fields) -> None:
        with self._lock:
            if job_id in self._jobs:
                self._jobs[job_id].update(fields)

    def status(self, job_id: str) -> dict | None:
        with self._lock:
            j = self._jobs.get(job_id)
            return dict(j) if j else None
