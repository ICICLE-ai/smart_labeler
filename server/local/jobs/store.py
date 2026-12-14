"""The local_job table: every job local mode started, wherever it runs."""

import json
import time

from db import execute_query

# Tapis job statuses, which the client already knows how to show.
QUEUED = "QUEUED"
PENDING = "PENDING"
STAGING_INPUTS = "STAGING_INPUTS"
SUBMITTING_JOB = "SUBMITTING_JOB"
RUNNING = "RUNNING"
ARCHIVING = "ARCHIVING"
FINISHED = "FINISHED"
FAILED = "FAILED"
CANCELLED = "CANCELLED"
TERMINAL = (FINISHED, FAILED, CANCELLED)

execute_query(
    """CREATE TABLE IF NOT EXISTS local_job(
        id TEXT PRIMARY KEY,
        pipeline INTEGER,
        stage TEXT NOT NULL,
        executor TEXT NOT NULL,
        system TEXT NOT NULL,
        run_on TEXT NOT NULL,
        status TEXT NOT NULL,
        message TEXT DEFAULT '',
        pid INTEGER,
        pid_ctime REAL,
        remote_job_id TEXT DEFAULT '',
        workdir TEXT DEFAULT '',
        log_path TEXT DEFAULT '',
        output_dir TEXT DEFAULT '',
        cmd TEXT DEFAULT '',
        config TEXT DEFAULT '',
        extra TEXT DEFAULT '',
        created TEXT NOT NULL,
        started TEXT DEFAULT '',
        ended TEXT DEFAULT '',
        exit_code INTEGER
    )""",
    None,
)

_JSON = ("cmd", "config", "extra")
_FIELDS = ("pipeline", "stage", "executor", "system", "run_on", "status", "message", "pid", "pid_ctime",
           "remote_job_id", "workdir", "log_path", "output_dir", "cmd", "config", "extra", "started",
           "ended", "exit_code")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _encode(key, value):
    return json.dumps(value) if key in _JSON and not isinstance(value, str) else value


def _decode(row):
    row = dict(row)
    for key in _JSON:
        try:
            row[key] = json.loads(row.get(key) or "null")
        except ValueError:
            row[key] = None
    if not isinstance(row.get("extra"), dict):
        row["extra"] = {}
    return row


def create(job_id, **fields):
    fields = {k: v for k, v in fields.items() if k in _FIELDS}
    cols = ["id", "created"] + list(fields)
    values = [job_id, now()] + [_encode(k, v) for k, v in fields.items()]
    execute_query(
        f"INSERT INTO local_job ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
        tuple(values),
    )
    return get(job_id)


def get(job_id):
    rows = execute_query("SELECT * FROM local_job WHERE id = %s", (job_id,))
    return _decode(rows[0]) if rows else None


def update(job_id, **fields):
    fields = {k: v for k, v in fields.items() if k in _FIELDS}
    if not fields:
        return get(job_id)
    if fields.get("status") in TERMINAL and "ended" not in fields:
        fields["ended"] = now()
    sets = ", ".join(f"{k} = %s" for k in fields)
    execute_query(f"UPDATE local_job SET {sets} WHERE id = %s",
                  tuple(_encode(k, v) for k, v in fields.items()) + (job_id,))
    return get(job_id)


def update_extra(job_id, **changes):
    job = get(job_id)
    extra = {**(job["extra"] if job else {}), **changes}
    return update(job_id, extra=extra)


def active(executor=None):
    """Jobs that may still change, oldest first."""
    placeholders = ", ".join(["%s"] * len(TERMINAL))
    q = f"SELECT * FROM local_job WHERE status NOT IN ({placeholders})"
    values = list(TERMINAL)
    if executor:
        q += " AND executor = %s"
        values.append(executor)
    return [_decode(r) for r in execute_query(q + " ORDER BY created, id", tuple(values))]
