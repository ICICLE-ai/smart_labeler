"""
The slice of the Tapis Files API the browser calls directly, served from local files.

The client and its packages (file explorer, image loading, path checks, uploads)
call {tapisBaseUrl}/v3/files/... themselves. Local mode points tapisBaseUrl at this
server, so they work unchanged against this computer and SSH profiles:

    GET  /v3/files/ops/<system>/<path>?offset&limit   listing ({"result": [...]})
    POST /v3/files/ops/<system>/<path>                multipart "file": upload to <path>
    POST /v3/files/ops/<system>[/<path>]              JSON {"path": p}: mkdir
    GET  /v3/files/content/<system>/<path>            file bytes (Range supported locally)
"""

import io
import mimetypes
import os
import posixpath

from flask import Blueprint, jsonify, request, send_file

from local.files.base import FileError, tapis_path
from local.files.registry import files_for

bp = Blueprint("tapis_files_emulation", __name__)


def _error(e):
    return jsonify({"status": "error", "message": e.message, "result": None}), e.status


@bp.errorhandler(FileError)
def _file_error(e):
    return _error(e)


def _int_arg(name, default, lo, hi):
    try:
        return max(lo, min(hi, int(request.args.get(name, default))))
    except ValueError:
        return default


@bp.get("/v3/files/ops/<system>")
@bp.get("/v3/files/ops/<system>/")
@bp.get("/v3/files/ops/<system>/<path:p>")
def list_files(system, p=""):
    items = files_for(system).list(
        p,
        offset=_int_arg("offset", 0, 0, 10**9),
        limit=_int_arg("limit", 1000, 1, 10000),
        hidden=request.args.get("hidden") in ("1", "true"),
    )
    return jsonify({"status": "success", "message": "ok", "result": items})


@bp.post("/v3/files/ops/<system>")
@bp.post("/v3/files/ops/<system>/")
@bp.post("/v3/files/ops/<system>/<path:p>")
def upload_or_mkdir(system, p=""):
    backend = files_for(system)
    upload = request.files.get("file")
    if upload is not None:
        target = tapis_path(p)
        if target == "/":
            raise FileError("Give the path of the file to write.", 400)
        backend.write_bytes(target, upload.read())
        return jsonify({"status": "success", "message": f"Uploaded {target}", "result": None})
    body = request.get_json(silent=True) or {}
    if not body.get("path"):
        raise FileError("Send a file (multipart 'file') or a JSON body with 'path'.", 400)
    target = tapis_path(posixpath.join(tapis_path(p), body["path"].lstrip("/")))
    backend.mkdir(target)
    return jsonify({"status": "success", "message": f"Created {target}", "result": None})


@bp.get("/v3/files/content/<system>/<path:p>")
def file_content(system, p):
    backend = files_for(system)
    native = backend.local_path(p)
    if native is not None:
        if not os.path.isfile(native):
            raise FileError(f"{tapis_path(p)} is not a file.", 404 if not os.path.exists(native) else 400)
        return send_file(native, conditional=True, max_age=0)
    name = posixpath.basename(tapis_path(p))
    return send_file(io.BytesIO(backend.read_bytes(p)),
                     mimetype=mimetypes.guess_type(name)[0] or "application/octet-stream",
                     download_name=name)
