"""
The ProtoRCD triage service (jobs/protorcd/triage), run inside this process for local mode.

It listens on 127.0.0.1 on a free port, in a background thread, and reads the
proposals and embeddings in place from the allowed folders (nothing is uploaded or
copied anywhere else). A random service token protects it, because a WebSocket is
not covered by the browser's same-origin rules: any web page could otherwise open
one to 127.0.0.1. The browser only ever gets a session's own token, as in the hosted
deployment.
"""

import secrets
import socket
import sys
import threading
import time
from pathlib import Path

import local.settings as settings
from local import paths

_settings = None
_server = None


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _roots():
    return [Path(r).resolve() for r in settings.get("allowed_roots")] + [settings.data_dir().resolve()]


def refresh_roots():
    """Apply a change of the allowed folders to the running service."""
    if _settings is not None:
        _settings.allowed_local_roots[:] = _roots()


def start(app_origin=None):
    """Start the service once; returns its base URL."""
    global _settings, _server
    if _server is not None:
        return protorcd_url()
    triage_dir = str(paths.triage_root())
    if triage_dir not in sys.path:
        sys.path.insert(0, triage_dir)
    import uvicorn
    from triage_service.app import create_app
    from triage_service.config import Settings

    import protorcd

    token = secrets.token_urlsafe(32)
    _settings = Settings(
        data_dir=settings.data_dir() / "triage",
        allowed_local_roots=_roots(),
        api_token=token,
        cors_origins=[app_origin] if app_origin else [],
        s3_endpoint_url=None,
        log_level="WARNING",
    )
    port = _free_port()
    config = uvicorn.Config(create_app(_settings), host="127.0.0.1", port=port, log_level="warning",
                            access_log=False, lifespan="on")
    _server = uvicorn.Server(config)
    threading.Thread(target=_server.run, name="triage-service", daemon=True).start()
    for _ in range(200):
        if _server.started:
            break
        time.sleep(0.05)
    url = f"http://127.0.0.1:{port}"
    # protorcd reads these module globals on every call.
    protorcd.TRIAGE_SERVICE_URL = url
    protorcd.TRIAGE_PUBLIC_URL = url
    protorcd.TRIAGE_API_TOKEN = token
    return url


def protorcd_url():
    import protorcd
    return protorcd.TRIAGE_SERVICE_URL


def stop():
    if _server is not None:
        _server.should_exit = True
