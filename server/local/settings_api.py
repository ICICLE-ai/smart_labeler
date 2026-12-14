"""
/local/... routes behind the Settings page: allowed folders, job environments and
the systems the file browser and job forms offer.

Registered only in local mode, after local.security has checked the request.
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from flask import Blueprint, abort, jsonify, request

import local.secret_store as secret_store
import local.settings as settings

bp = Blueprint("local_settings", __name__, url_prefix="/local")

_EDITABLE = ("allowed_roots", "show_hidden", "offline", "detect_python", "embed_python",
             "dinov3_repo", "dinov3_weights", "gpu_slots")


def systems():
    """This computer, then each SSH profile, as {value, label} for the system pickers."""
    items = [{"value": settings.LOCAL_SYSTEM, "label": "This computer", "kind": "local"}]
    try:
        from local.ssh import profiles
        items += [{"value": p["system"], "label": f"{p['name']} (SSH)", "kind": "ssh"} for p in profiles.list_all()]
    except Exception as e:  # the profiles table is optional for listing
        print(f"Could not list SSH profiles: {e}")
    return items


@bp.get("/systems")
def get_systems():
    return jsonify(systems())


@bp.get("/settings")
def get_settings():
    cfg = settings.load()
    return jsonify({
        **cfg,
        "hf_token_set": bool(secret_store.hf_token()),
        "data_dir": str(settings.data_dir()),
        "config_dir": str(settings.config_dir()),
        "home": str(Path.home()),
        "platform": sys.platform,
    })


def _check_dirs(values):
    out = []
    for raw in values or []:
        path = os.path.expanduser(str(raw).strip())
        if not path:
            continue
        if not os.path.isabs(path):
            abort(400, description=f"Use a full path for allowed folders: {raw}")
        if not os.path.isdir(path):
            abort(400, description=f"Not a folder on this computer: {raw}")
        out.append(os.path.realpath(path))
    if not out:
        abort(400, description="Allow at least one folder.")
    return sorted(set(out), key=out.index)


def _check_file(value, what):
    value = os.path.expanduser(str(value or "").strip())
    if value and not os.path.isfile(value):
        abort(400, description=f"{what} does not exist: {value}")
    return value


@bp.put("/settings")
def put_settings():
    body = request.get_json(silent=True) or {}
    changes = {k: body[k] for k in _EDITABLE if k in body}
    if "allowed_roots" in changes:
        changes["allowed_roots"] = _check_dirs(changes["allowed_roots"])
    for key, what in (("detect_python", "The detect environment's Python"),
                      ("embed_python", "The embed environment's Python"),
                      ("dinov3_weights", "The DINOv3 weights file")):
        if key in changes:
            changes[key] = _check_file(changes[key], what)
    if "dinov3_repo" in changes:
        repo = os.path.expanduser(str(changes["dinov3_repo"] or "").strip())
        if repo and not os.path.isfile(os.path.join(repo, "hubconf.py")):
            abort(400, description=f"Not a DINOv3 checkout (no hubconf.py): {repo}")
        changes["dinov3_repo"] = repo
    if "gpu_slots" in changes:
        try:
            changes["gpu_slots"] = max(1, min(16, int(changes["gpu_slots"])))
        except (TypeError, ValueError):
            abort(400, description="GPU slots must be a number.")
    for key in ("show_hidden", "offline"):
        if key in changes:
            changes[key] = bool(changes[key])
    settings.update(changes)
    _probe_cache.clear()
    if "allowed_roots" in changes:
        from local import triage_runner
        triage_runner.refresh_roots()
    return get_settings()


# ── Job environments ──────────────────────────────────────────────────────────
_PROBE = r"""
import json, sys
info = {"python": sys.version.split()[0]}
try:
    import torch
    info["torch"] = torch.__version__
    info["cuda"] = torch.cuda.is_available()
    info["cuda_devices"] = [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())]
    info["mps"] = bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())
except Exception as e:
    info["error"] = f"torch: {e}"
for mod in MODULES:
    try:
        __import__(mod)
        info.setdefault("modules", {})[mod] = True
    except Exception as e:
        info.setdefault("modules", {})[mod] = False
print(json.dumps(info))
"""
_MODULES = {"detect": ["sam3", "pycocotools"], "embed": ["bioclip", "open_clip"]}
_probe_cache = {}
_probe_lock = threading.Lock()


def probe(stage, max_age=300):
    """What the stage's environment has (torch, CUDA/MPS, the model packages)."""
    python = os.getenv(f"SMART_LABELER_{stage.upper()}_PYTHON") or settings.get(f"{stage}_python")
    if not python:
        return {"configured": False}
    with _probe_lock:
        cached = _probe_cache.get(stage)
        if cached and cached[0] == python and time.time() - cached[1] < max_age:
            return cached[2]
    if not Path(python).is_file():
        info = {"configured": False, "python_path": python, "error": "The interpreter no longer exists."}
    else:
        code = _PROBE.replace("MODULES", json.dumps(_MODULES[stage]))
        try:
            out = subprocess.run([python, "-c", code], capture_output=True, text=True, timeout=120,
                                 env={**os.environ, "PYTHONNOUSERSITE": "1"})
            info = json.loads(out.stdout.strip().splitlines()[-1]) if out.returncode == 0 else \
                {"error": (out.stderr or out.stdout).strip()[-500:]}
        except (OSError, subprocess.TimeoutExpired, ValueError, IndexError) as e:
            info = {"error": str(e)}
        info.update(configured=True, python_path=python)
    with _probe_lock:
        _probe_cache[stage] = (python, time.time(), info)
    return info


@bp.get("/jobs-env")
def jobs_env():
    refresh = request.args.get("refresh") in ("1", "true")
    return jsonify({stage: probe(stage, max_age=0 if refresh else 300) for stage in ("detect", "embed")})
