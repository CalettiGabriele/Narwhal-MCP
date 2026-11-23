"""Stato condiviso del server: servizio Narwhal e gestore dei job (sostituibili nei test)."""

from ..services.jobs import JobManager
from ..services.narwhal import Narwhal

_service: Narwhal | None = None
jobs = JobManager()


def service() -> Narwhal:
    global _service
    if _service is None:
        _service = Narwhal()
    return _service


def set_service(nw: Narwhal | None) -> None:
    global _service
    _service = nw
