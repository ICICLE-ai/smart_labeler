"""The ssh_profile table. A profile's system id ("ssh-<id>") is how file paths, job
forms and jobs refer to the cluster, in the places Tapis system ids go."""

import json
import secrets
import time

import local.settings as settings
from db import execute_query

execute_query(
    """CREATE TABLE IF NOT EXISTS ssh_profile(
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        username TEXT NOT NULL,
        hostname TEXT NOT NULL,
        port INTEGER DEFAULT 22,
        key_path TEXT DEFAULT '',
        jump_host TEXT DEFAULT '',
        scratch_dir TEXT DEFAULT '',
        default_mode TEXT DEFAULT 'batch',
        cluster TEXT DEFAULT '{}',
        send_hf_token BOOLEAN DEFAULT FALSE,
        created TEXT NOT NULL
    )""",
    None,
)

FIELDS = ("name", "username", "hostname", "port", "key_path", "jump_host", "scratch_dir", "default_mode",
          "cluster", "send_hf_token")


def _decode(row):
    row = dict(row)
    try:
        row["cluster"] = json.loads(row.get("cluster") or "{}")
    except ValueError:
        row["cluster"] = {}
    row["send_hf_token"] = bool(row.get("send_hf_token"))
    row["system"] = settings.SSH_SYSTEM_PREFIX + row["id"]
    return row


def _encode(key, value):
    if key == "cluster" and not isinstance(value, str):
        return json.dumps(value or {})
    if key == "send_hf_token":
        return bool(value)
    return value


def list_all():
    return [_decode(r) for r in execute_query("SELECT * FROM ssh_profile ORDER BY name, id", None)]


def get(profile_id):
    rows = execute_query("SELECT * FROM ssh_profile WHERE id = %s", (profile_id,))
    return _decode(rows[0]) if rows else None


def get_by_system(system):
    if not system or not system.startswith(settings.SSH_SYSTEM_PREFIX):
        return None
    return get(system[len(settings.SSH_SYSTEM_PREFIX):])


def create(values):
    profile_id = secrets.token_hex(4)  # 8 chars of [0-9a-f]: a valid ssh-<id> system id
    values = {k: _encode(k, v) for k, v in values.items() if k in FIELDS}
    cols = ["id", "created"] + list(values)
    execute_query(
        f"INSERT INTO ssh_profile ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
        (profile_id, time.strftime("%Y-%m-%dT%H:%M:%S%z"), *values.values()),
    )
    return get(profile_id)


def update(profile_id, values):
    values = {k: _encode(k, v) for k, v in values.items() if k in FIELDS}
    if values:
        execute_query(
            f"UPDATE ssh_profile SET {', '.join(f'{k} = %s' for k in values)} WHERE id = %s",
            (*values.values(), profile_id),
        )
    return get(profile_id)


def delete(profile_id):
    execute_query("DELETE FROM ssh_profile WHERE id = %s", (profile_id,))


def public(profile):
    """A profile as the UI shows it (it holds no secrets, but keep the shape explicit)."""
    from local.ssh import pool
    return {**{k: profile[k] for k in ("id", "system", "created", *FIELDS)}, "state": pool.state(profile)}
