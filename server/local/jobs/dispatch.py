"""
The job routes' entry point in local mode: submit, status, logs and cancel for
ProtoRCD stages, whichever executor runs them.

`system` (where the data is) and `run_on` (where the job runs) pick the executor:

    system   run_on   executor
    local    local    LocalProcessExecutor
    ssh-X    ssh-X    SSHSlurmExecutor, data already on the cluster
    local    ssh-X    SSHSlurmExecutor, uploading the inputs and pulling the outputs back
    ssh-X    local    refused: copy the data to this computer first
"""

import threading
import uuid

import local.settings as settings
from local.files.registry import is_ssh_system
from local.jobs import store
from local.jobs.base import JobError, status_view

_executors = {}
_lock = threading.Lock()


def executor(name):
    with _lock:
        if name not in _executors:
            if name == "local":
                from local.jobs.local_process import LocalProcessExecutor
                _executors[name] = LocalProcessExecutor()
            elif name == "ssh":
                from local.jobs.ssh_slurm import SSHSlurmExecutor
                _executors[name] = SSHSlurmExecutor()
            else:
                raise KeyError(name)
        return _executors[name]


def _route(system, run_on):
    run_on = run_on or settings.LOCAL_SYSTEM
    if run_on == settings.LOCAL_SYSTEM:
        if is_ssh_system(system):
            raise JobError("This data is on a cluster. Run the job on that cluster, or copy the data "
                           "to this computer first.", 400)
        return "local", "L"
    if is_ssh_system(run_on):
        if system not in (settings.LOCAL_SYSTEM, run_on):
            raise JobError("A cluster job can read data on that cluster or on this computer "
                           "(which is uploaded first), not on another cluster.", 400)
        return "ssh", "S"
    raise JobError(f"Unknown place to run the job: {run_on!r}", 400)


def submit(stage, pipeline, body):
    """Submit a ProtoRCD stage. Returns what submit_tapis_job returns:
    {"status": "success", "uuid": id} or {"status": "error", "message", "httpStatus"}."""
    try:
        name, prefix = _route(body["system"], body.get("run_on"))
        job_id = f"{prefix}-{uuid.uuid4().hex}"
        executor(name).submit(job_id, stage, pipeline, body)
    except JobError as e:
        return {"status": "error", "message": e.message, "httpStatus": e.status}
    return {"status": "success", "uuid": job_id}


def get(job_id):
    return store.get(job_id)


def status(job_id):
    job = store.get(job_id)
    return status_view(job) if job else None


def logs(job_id, tail=None):
    job = store.get(job_id)
    if not job:
        return None
    return executor(job["executor"]).logs(job, tail=tail)


def cancel(job_id):
    job = store.get(job_id)
    if not job:
        raise JobError(f"No such job: {job_id}", 404)
    return status_view(executor(job["executor"]).cancel(job))


def tick(name):
    """One monitor pass over the executor's active jobs."""
    ex = executor(name)
    ex.tick(store.active(ex.name))
