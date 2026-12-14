"""What every local-mode executor provides, and the errors it raises."""

import os

from local.jobs import store


class JobError(Exception):
    """A job that cannot be submitted or controlled; `message` is for the user."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def status_view(job):
    """A job as /get_job_status answers for Tapis jobs, plus where it ran."""
    return {
        "job_id": job["id"],
        "status": job["status"],
        "condition": None,
        "message": job["message"],
        "execSystemOutputDir": job["output_dir"],
        "execSystemId": job["run_on"],
        "executor": job["executor"],
        "remoteJobId": job["remote_job_id"] or None,
        "created": job["created"],
        "started": job["started"] or None,
        "ended": job["ended"] or None,
        "mode": (job["extra"] or {}).get("mode"),
    }


def tail_file(path, lines=None, max_bytes=4 << 20):
    """The file's text, or its last `lines` lines. None if there is no file yet."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    with open(path, "rb") as f:
        if lines:
            f.seek(max(0, size - min(max_bytes, 256 * 1024)))
        elif size > max_bytes:
            f.seek(size - max_bytes)
        text = f.read().decode("utf-8", errors="replace")
    # tqdm progress bars rewrite one line with \r; keep only the latest state.
    text = "\n".join(line.rsplit("\r", 1)[-1] for line in text.split("\n"))
    if lines:
        text = "\n".join(text.split("\n")[-lines:])
    return text


class Executor:
    """One way of running jobs. All methods take store rows (dicts)."""

    name = ""
    tick_seconds = 2.0

    def submit(self, job_id, stage, pipeline, body):
        """Validate, record the job (store.create) and return the row."""
        raise NotImplementedError

    def tick(self, jobs):
        """Advance the executor's active jobs: start queued ones, poll running ones."""
        raise NotImplementedError

    def cancel(self, job):
        raise NotImplementedError

    def logs(self, job, tail=None):
        raise NotImplementedError

    @staticmethod
    def fail(job, message):
        return store.update(job["id"], status=store.FAILED, message=message)
