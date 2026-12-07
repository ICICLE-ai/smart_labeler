"""
Smart Labeler Local tests. The server configures itself on import (mode, database),
so the environment is set here, before any server module is imported: a throwaway
data folder and home folder, the null keyring (never the real keychain), and stub
job environments that write ProtoRCD-shaped outputs without torch.

Run from the repository root:  python -m pytest server/tests/local
"""

import os
import stat
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(tempfile.mkdtemp(prefix="sl_local_test_"))
HOME = ROOT / "home"
HOME.mkdir()
STUB = Path(__file__).with_name("stub_job.py")


def _stub_python(name):
    """An executable that runs stub_job.py with this Python, standing in for a job env."""
    path = ROOT / f"{name}-python"
    path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{STUB}" "$@"\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


os.environ.update(
    SMART_LABELER_MODE="local",
    SMART_LABELER_DATA_DIR=str(ROOT / "data"),
    PYTHON_KEYRING_BACKEND="keyring.backends.null.Keyring",
    HOME=str(HOME),
    USERPROFILE=str(HOME),
    SMART_LABELER_DETECT_PYTHON=_stub_python("detect"),
    SMART_LABELER_EMBED_PYTHON=_stub_python("embed"),
)
SERVER = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SERVER))

import local.netguard as netguard  # noqa: E402

netguard.install()


@pytest.fixture(scope="session")
def home():
    return HOME


@pytest.fixture(scope="session")
def app():
    from local import webapp
    return webapp.create_app()


@pytest.fixture(scope="session")
def client(app):
    from werkzeug.test import Client
    return Client(app)


@pytest.fixture(scope="session")
def auth():
    import local.settings as settings
    return {"Tapis-Token": settings.launch_token()}
