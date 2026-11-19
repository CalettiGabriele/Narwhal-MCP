"""Job asincroni: i comandi lunghi tornano subito un job_id, lo stato si legge con `job_status`.

Python puro (nessuna dipendenza da Rhino), così si testa fuori da Rhino. I job girano uno alla
volta su un thread worker; `runner` decide dove eseguire la funzione (nel bridge: thread UI).
"""

import queue
import threading
import time
import traceback
import uuid

MAX_KEPT = 100


class JobManager(object):
    def __init__(self, runner):
        self._runner = runner
        self._jobs = {}
        self._order = []
        self._queue = queue.Queue()
        self._lock = threading.Lock()
        threading.Thread(target=self._work, daemon=True).start()

    def submit(self, fn):
        job_id = "job-" + uuid.uuid4().hex[:8]
        with self._lock:
            self._jobs[job_id] = {"state": "queued", "submitted": time.time()}
            self._order.append(job_id)
            for old in self._order[:-MAX_KEPT]:
                self._jobs.pop(old, None)
            self._order = self._order[-MAX_KEPT:]
        self._queue.put((job_id, fn))
        return job_id

    def status(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job, job_id=job_id) if job else None

    def _set(self, job_id, **fields):
        with self._lock:
            if job_id in self._jobs:
                self._jobs[job_id].update(fields)

    def _work(self):
        while True:
            job_id, fn = self._queue.get()
            self._set(job_id, state="running", started=time.time())
            try:
                result = self._runner(fn)
                self._set(job_id, state="done", result=result, finished=time.time())
            except Exception as exc:  # noqa: BLE001
                # CommandError (atteso) -> solo messaggio; altro -> traceback
                msg = str(exc) if type(exc).__name__ == "CommandError" else traceback.format_exc()
                self._set(job_id, state="error", error=msg, finished=time.time())


_manager = None


def set_manager(manager):
    global _manager
    _manager = manager


def get_manager():
    if _manager is None:
        raise RuntimeError("JobManager non inizializzato")
    return _manager
