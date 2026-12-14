"""
Mode switch and local settings.

`SMART_LABELER_MODE=local` turns the server into a single-user app on the user's own
machine: no Tapis login, files and jobs on this computer (or an HPC cluster reached
over SSH), SQLite instead of Postgres, and no calls to any online service. The
`smart-labeler` CLI sets the mode before importing the server; anything else keeps
the hosted behaviour.

User-editable settings live in settings.json under the config directory, written
only through `update()`.
"""

import json
import os
import secrets
import sys
import threading
from pathlib import Path

MODE = os.getenv("SMART_LABELER_MODE", "hosted").strip().lower()
IS_LOCAL = MODE == "local"

APP_NAME = "SmartLabeler"
APP_AUTHOR = "ICICLE"

# The one user local mode has. Pipelines are owned by it like any other user.
LOCAL_USER = "local"
# System id of this computer, in the same places Tapis system ids go.
LOCAL_SYSTEM = "local"
# Prefix of SSH profile system ids: ssh-<slug>. No ":" so it is safe in Windows paths.
SSH_SYSTEM_PREFIX = "ssh-"

_lock = threading.Lock()


def _platform_dirs():
    import platformdirs
    return (Path(platformdirs.user_data_dir(APP_NAME, APP_AUTHOR)),
            Path(platformdirs.user_config_dir(APP_NAME, APP_AUTHOR)))


def data_dir():
    """Database, job folders and logs. SMART_LABELER_DATA_DIR overrides it."""
    override = os.getenv("SMART_LABELER_DATA_DIR")
    path = Path(override) if override else _platform_dirs()[0]
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_dir():
    """settings.json, the launch token and known_hosts. Kept under the data dir when
    that is overridden, so one directory holds a whole installation (handy for tests)."""
    override = os.getenv("SMART_LABELER_DATA_DIR")
    path = Path(override) / "config" if override else _platform_dirs()[1]
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path():
    return Path(os.getenv("SQLITE_PATH") or data_dir() / "smart_labeler.db")


def jobs_dir():
    path = data_dir() / "jobs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_private(path, text):
    """Write a file only the current user can read (best effort on Windows, where
    the user's profile directory is already private)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    if os.name != "nt":
        os.chmod(path, 0o600)


# ── User settings ─────────────────────────────────────────────────────────────
DEFAULTS = {
    # Folders the file browser and jobs may read and write. The home folder unless
    # the user adds more (external drives, /mnt/data, D:\ ...).
    "allowed_roots": None,
    # Show dot-files in the file browser.
    "show_hidden": False,
    # Run jobs with Hugging Face / torch.hub downloads disabled. Turned on by
    # `smart-labeler download-models` once the models are cached.
    "offline": False,
    # Python interpreters of the detect and embed environments (from setup-jobs).
    "detect_python": "",
    "embed_python": "",
    # Local clone of facebookresearch/dinov3, so torch.hub never reaches GitHub.
    "dinov3_repo": "",
    # DINOv3 checkpoint (.pth); Meta gates the download, so the user provides it.
    "dinov3_weights": "",
    # How many local jobs may use the GPU at once.
    "gpu_slots": 1,
}


def _settings_file():
    return config_dir() / "settings.json"


def load():
    """Current settings, defaults filled in."""
    values = dict(DEFAULTS)
    try:
        with open(_settings_file(), encoding="utf-8") as f:
            stored = json.load(f)
        if isinstance(stored, dict):
            values.update({k: v for k, v in stored.items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    if not values["allowed_roots"]:
        values["allowed_roots"] = [str(Path.home())]
    return values


def update(changes):
    """Merge `changes` (known keys only) into settings.json and return the result."""
    with _lock:
        values = load()
        values.update({k: v for k, v in changes.items() if k in DEFAULTS})
        write_private(_settings_file(), json.dumps(values, indent=2))
        return values


def get(key):
    return load()[key]


# ── Launch token ──────────────────────────────────────────────────────────────
def launch_token(rotate=False):
    """The secret every API request must carry. Kept on disk so a restart does not
    log the browser out; `rotate` issues a new one."""
    path = config_dir() / "launch_token"
    with _lock:
        if not rotate:
            try:
                token = path.read_text(encoding="utf-8").strip()
                if len(token) >= 32:
                    return token
            except OSError:
                pass
        token = secrets.token_urlsafe(32)
        write_private(path, token)
        return token


def is_windows():
    return sys.platform.startswith("win")
