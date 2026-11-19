from rhino_bridge import jobs
from rhino_bridge.registry import command, CommandError


@command("job_status", ui=False)
def job_status(params):
    status = jobs.get_manager().status(params.get("job_id"))
    if status is None:
        raise CommandError("Job sconosciuto: %s" % params.get("job_id"))
    return status
