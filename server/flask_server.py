import os
import io
import json
import mimetypes
import time

import urllib.parse
import base64
import re
import secrets

import requests

import numpy as np
import cv2

from flask import send_file, abort, redirect, make_response, jsonify, request, Response
from flask_cors import CORS
from flask_openapi3 import OpenAPI, APIBlueprint, Tag
from flask_openapi3.models.info import Info
from flask_openapi3.models.security_scheme import SecurityScheme
from flask_openapi3.models.security_scheme_in_type import SecuritySchemeInType as SchemeIn

from db import *
from steps import *
from schemas import (
    PipePath, ConfigPath, DigidSystemPath, DigidPath, SystemPath,
    PipeIdSystemPath, PipeIdIdPath, PipeIdOdIdPath, IdPath, IdsPath,
    PipeIdPath, PipeIdConfigIdPath, JobIdPath, PipeJobPath,
    McIdPath, SecretNamePath,
    PipelineCreate, PipelineUpdate, PipelineOut,
    IdOut, MessageOut,
    AnnotatorConfigCreate, AnnotatorConfigUpdate, AnnotatorConfigOut,
    ImgQuery, DirQuery, DirContentsQuery, ImgsInDirQuery, SaveFileQuery,
    BatchImgRequest, BatchImgResponse, FileListOut, ImgListOut, ImgsOut, DirContentsOut,
    ObjectDetectionPipelineOut, QueryImageConfigOut, QueryImageConfigUpdate,
    ClassSupportsQuery, ClassSupportsRequest,
    ObjectDetectionRequest, ObjectClassificationRequest,
    ClassSupportTensorUpdate, ObjectDetectionUpdate,
    JobStatusOut, IsAdminOut,
    VaultSecretWrite, VaultSecretRead,
    ProtoRCDDetectJobRequest, ProtoRCDEmbedJobRequest, ProtoRCDTriageFilesRequest,
    ProtoRCDTriageSessionRequest,
    ProtoRCDExportQuery, ProtoRCDReviewRequest, ProtoRCDScriptRequest, ProtoRCDScriptPath,
)
import protorcd
import protorcd_scripts
from pydantic import ValidationError
from werkzeug.exceptions import HTTPException
from protorcd import TriageError
from local.settings import IS_LOCAL


os.environ.setdefault("APP_CONFIG_PATH", "./config.yaml")
os.environ.setdefault("FRONT_URL", "https://localhost:5174")
os.environ.setdefault("COOKIE_DOMAIN", "localhost")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"
PATRA_BASE_NEW = os.getenv("PATRA_BASE_NEW", "https://patrabackend.pods.icicleai.tapis.io")
TAPIS_BASE_URL = os.getenv("TAPIS_BASE_URL", "https://icicleai.tapis.io")
TENANT = os.getenv("TENANT", "icicleai")

if IS_LOCAL:
    # Smart Labeler Local: one user, no Tapis. See local/__init__.py.
    import local.security as local_security
    import local.secret_store as local_secrets
    from local.files.base import FileError
    from local.files.registry import files_for
    from local.jobs import dispatch as local_jobs
    from local.jobs.base import JobError
else:
    from iciflaskn import auth
    from iciflaskn.config import config

tapis_token_scheme = SecurityScheme(type="apiKey", name="Tapis-Token", security_scheme_in=SchemeIn.HEADER)

app = OpenAPI(
    __name__,
    info=Info(title="Smart Labeler API", version="1.0.0"),
    security_schemes={"TapisToken": tapis_token_scheme},
    template_folder="templates",
    # The Swagger/Redoc pages load their scripts from a CDN, which local mode must not reach.
    doc_ui=not IS_LOCAL,
)
app.config["TEMPLATES_AUTO_RELOAD"] = True

if IS_LOCAL:
    # No CORS: only the app's own pages may call it (see local/security.py).
    local_security.install(app)
else:
    CORS(
        app,
        resources={r"/*": {"origins": "*"}},
        allow_headers=["Tapis-Token", "Content-Type", "Authorization"],
        methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    )


# ── Auth helper ───────────────────────────────────────────────────────────────
def getAuth(req):
    if IS_LOCAL:
        return local_security.get_auth(req)
    token = req.headers.get("Tapis-Token")
    if not token:
        abort(401, description="Missing Tapis-Token header")
    try:
        username = auth.get_username(token)
    except Exception as e:
        # First call after a cold pod start occasionally hits a transient
        # network/DNS error reaching Tapis's userinfo endpoint; one retry
        # clears it without masking a genuinely invalid token below.
        print(f"getAuth: get_username failed, retrying once: {e}")
        try:
            username = auth.get_username(token)
        except Exception as e2:
            print(f"getAuth: get_username failed on retry: {e2}")
            abort(403, description="Tapis authentication failed — please log back in")
    return token, username


# ── Blueprints ────────────────────────────────────────────────────────────────
_auth_sec = [{"TapisToken": []}]

auth_blp = APIBlueprint("auth", __name__, url_prefix="",
                        abp_tags=[Tag(name="Auth", description="OAuth2 / session endpoints")])

pipes_blp = APIBlueprint("pipelines", __name__, url_prefix="",
                         abp_tags=[Tag(name="Pipelines", description="Pipeline CRUD")],
                         abp_security=_auth_sec)

annot_blp = APIBlueprint("annotator", __name__, url_prefix="",
                         abp_tags=[Tag(name="Annotator", description="Annotator configurations")],
                         abp_security=_auth_sec)

files_blp = APIBlueprint("files", __name__, url_prefix="",
                         abp_tags=[Tag(name="Files", description="File and image access")],
                         abp_security=_auth_sec)

od_blp = APIBlueprint("object_detection", __name__, url_prefix="",
                      abp_tags=[Tag(name="ObjectDetection", description="Object detection pipelines and jobs")],
                      abp_security=_auth_sec)

jobs_blp = APIBlueprint("jobs", __name__, url_prefix="",
                        abp_tags=[Tag(name="Jobs", description="Tapis job management")],
                        abp_security=_auth_sec)

admin_blp = APIBlueprint("admin", __name__, url_prefix="",
                         abp_tags=[Tag(name="Admin", description="Admin utilities")],
                         abp_security=_auth_sec)

patra_blp = APIBlueprint("patra", __name__, url_prefix="/patra",
                         abp_tags=[Tag(name="Patra", description="Patra model cards")],
                         abp_security=_auth_sec)

vault_blp = APIBlueprint("vault", __name__, url_prefix="/api/vault",
                         abp_tags=[Tag(name="Vault", description="Tapis vault secrets")],
                         abp_security=_auth_sec)

protorcd_blp = APIBlueprint("protorcd", __name__, url_prefix="/protorcd",
                            abp_tags=[Tag(name="ProtoRCD", description=(
                                "ProtoRCD detection: proposal and embedding jobs, the "
                                "human-in-the-loop triage session, then review in the annotator"))],
                            abp_security=_auth_sec)


# INSID3 (in-context segmentation). The browser never sees the service's API key:
# requests go through this server, which checks the Tapis login, adds the key and
# forwards the user's Tapis token so INSID3 can read the image from Tapis itself.
INSID3_ENDPOINT = os.getenv("INSID3_ENDPOINT", "").rstrip("/")
INSID3_API_KEY = os.getenv("INSID3_API_KEY", "")
INSID3_TIMEOUT_SECONDS = float(os.getenv("INSID3_TIMEOUT_SECONDS", "300"))

insid3_blp = APIBlueprint("insid3", __name__, url_prefix="/insid3",
                          abp_tags=[Tag(name="INSID3", description=(
                              "Reference-guided segmentation: objects drawn or labelled on an "
                              "image find the others like them on the same image"))],
                          abp_security=_auth_sec)

# ── Auth endpoints ────────────────────────────────────────────────────────────
@auth_blp.get("/tapisui-entry", doc_ui=True, summary="TapisUI iframe entry (deprecated)")
def tapisUI_entry():
    jwt = request.args.get("jwt")
    if not jwt:
        abort(400, description="No JWT in request")
    username = auth.get_username(jwt)
    response = make_response(redirect(os.environ["FRONT_URL"], code=302))
    domain = os.environ["COOKIE_DOMAIN"]
    response.set_cookie("token", jwt, domain=domain, secure=False)
    response.set_cookie("username", username, domain=domain, secure=False)
    return response


@auth_blp.get("/login", summary="Begin OAuth2 login flow")
def login():
    authenticated, _, _ = auth.is_logged_in()
    if authenticated:
        return {"path": "/", "code": 302}
    callback_url = f"{config['app_base_url']}/oauth2/callback"
    tapis_url = (
        f"{TAPIS_BASE_URL}/v3/oauth2/authorize"
        f"?client_id={config['client_id']}&redirect_uri={callback_url}&response_type=code"
    )
    return {"path": tapis_url, "code": 302}


@auth_blp.get("/oauth2/callback", summary="OAuth2 authorization code callback")
def callback():
    code = request.args.get("code")
    if not code:
        abort(400, description=f"No code in request; debug: {request.args}")
    url = f"{TAPIS_BASE_URL}/v3/oauth2/tokens"
    data = {
        "code": code,
        "redirect_uri": f"{config['app_base_url']}/oauth2/callback",
        "grant_type": "authorization_code",
    }
    try:
        resp = requests.post(url, data=data, auth=(config["client_id"], config["client_key"]))
        resp.raise_for_status()
        token = resp.json()["result"]["access_token"]["access_token"]
    except Exception as e:
        abort(500, description=f"Error generating Tapis token: {e}")
    username = auth.get_username(token)
    response = make_response(redirect(os.environ["FRONT_URL"], code=302))
    domain = os.environ["COOKIE_DOMAIN"]
    response.set_cookie("token", token, domain=domain, secure=COOKIE_SECURE)
    response.set_cookie("username", username, domain=domain, secure=COOKIE_SECURE)
    return response


# ── Pipelines ─────────────────────────────────────────────────────────────────
@pipes_blp.get("/pipes", summary="List all pipelines for the authenticated user",
               responses={"200": PipelineOut})
def getpipes():
    token, user = getAuth(request)
    pipelines = get_pipelines(user)
    return jsonify([
        {
            "pid": p["pipelineid"],
            "name": p["name"],
            "description": p["description"],
            "slurmaccount": p["slurmaccount"],
            "reservation": p.get("reservation") or "",
            "is_demo": p["pipelineuser"] == 0,
            "type": p.get("type", "DETECTION"),
        }
        for p in pipelines
    ])


@pipes_blp.get("/pipe/<int:pipe_id>", summary="Get a single pipeline by ID",
               responses={"200": PipelineOut})
def getpipe(path: PipePath):
    token, user = getAuth(request)
    rows = is_user_pipeline(path.pipe_id, user)
    if not rows:
        abort(404, description=f"Pipeline not found: {path.pipe_id}")
    p = rows[0]
    return jsonify({
        "pid": p["pipelineid"],
        "name": p["name"],
        "description": p["description"],
        "slurmaccount": p["slurmaccount"],
        "reservation": p.get("reservation") or "",
        "is_demo": p["pipelineuser"] == 0,
        "type": p.get("type", "DETECTION"),
    })


@pipes_blp.post("/pipe/create", summary="Create a new pipeline",
                responses={"201": IdOut})
def newpipe(body: PipelineCreate):
    token, user = getAuth(request)
    pid = create_pipeline(user, body.model_dump())
    return jsonify({"id": int(pid)}), 201


@pipes_blp.put("/pipe/update/<int:pipe_id>", summary="Update a pipeline",
               responses={"200": MessageOut})
def updatepipe(path: PipePath, body: PipelineUpdate):
    token, user = getAuth(request)
    test_pipe(path.pipe_id, user)
    update_pipeline(path.pipe_id, user, body.model_dump(exclude_none=True))
    return jsonify({"message": "Pipeline updated."})


@pipes_blp.delete("/pipe/delete/<int:pipe_id>", summary="Delete a pipeline",
                  responses={"200": MessageOut})
def deletepipe(path: PipePath):
    token, user = getAuth(request)
    test_pipe(path.pipe_id, user)
    try:
        delete_pipeline(path.pipe_id, user)
    except PipelineDeleteError as e:
        # This used to return 200 "Pipeline deleted." no matter what happened, so a
        # failed delete was indistinguishable from a successful one: the list simply
        # still had the pipeline in it, with nothing said.
        abort(409, description=e.message)
    return jsonify({"message": "Pipeline deleted."})


# ── Annotator Configuration ───────────────────────────────────────────────────
@annot_blp.get("/annotator-configuration/<int:pipe_id>",
               summary="List annotator configurations for a pipeline",
               responses={"200": AnnotatorConfigOut})
def get_annotator_config(path: PipePath):
    token, user = getAuth(request)
    test_pipe(path.pipe_id, user)
    configs = get_all_annotator_configurations(path.pipe_id)
    return jsonify([
        {
            "id": r["id"],
            "system": r["system"],
            "srcImgDir": r["srcimgdir"],
            "annotationFilePath": r["annotationfilepath"],
            "fileType": r.get("filetype", "default"),
            # Falls back to the image system so rows written before this column
            # existed keep behaving exactly as they did.
            "annotationSystem": r.get("annotationsystem") or r["system"],
            "parentPipelineId": r["parentpipelineid"],
        }
        for r in configs
    ])


@annot_blp.post("/annotator-configuration/<int:pipe_id>",
                summary="Create an annotator configuration",
                responses={"201": IdOut})
def create_annotator_config(path: PipePath, body: AnnotatorConfigCreate):
    token, user = getAuth(request)
    test_pipe(path.pipe_id, user)
    if is_demo_pipeline(path.pipe_id) and not is_admin_user(user):
        abort(403, description="Only admins can configure demo pipelines.")
    config_id = create_annotator_configuration(path.pipe_id, body.model_dump())
    return jsonify({"id": config_id}), 201


@annot_blp.put("/annotator-configuration/config/<int:config_id>",
               summary="Update an annotator configuration",
               responses={"200": MessageOut})
def update_annotator_config(path: ConfigPath, body: AnnotatorConfigUpdate):
    token, user = getAuth(request)
    cfg = get_annotator_configuration_by_id(path.config_id)
    if cfg and is_demo_pipeline(cfg["parentpipelineid"]) and not is_admin_user(user):
        abort(403, description="Only admins can configure demo pipelines.")
    if update_annotator_configuration(path.config_id, body.model_dump(exclude_none=True)):
        return jsonify({"message": "Annotator configuration updated."})
    abort(400, description="No valid fields to update.")


@annot_blp.delete("/annotator-configuration/config/<int:config_id>",
                  summary="Delete an annotator configuration",
                  responses={"200": MessageOut})
def delete_annotator_config(path: ConfigPath):
    token, user = getAuth(request)
    delete_annotator_configuration(path.config_id)
    return jsonify({"message": "Annotator configuration deleted."})


# ── Files ─────────────────────────────────────────────────────────────────────
def _local_files(system):
    """The local-mode file backend for `system`, or None in the hosted deployment."""
    return files_for(system) if IS_LOCAL else None


def _mimetype(name):
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def fetch_file_from_tapis(system, file_path, token):
    backend = _local_files(system)
    if backend:
        name = os.path.basename(file_path.rstrip("/"))
        return backend.read_bytes(file_path), _mimetype(name), name
    clean_path = file_path.replace("tapis://", "").lstrip("/")
    headers = {"X-Tapis-Token": token}
    url = f"{TAPIS_BASE_URL}/v3/files/content/{system}/{clean_path}"
    print(f"Fetching file from {url}")
    resp = requests.get(url, headers=headers)
    if resp.status_code != 200:
        raise Exception(f"Tapis file fetch failed: {resp.text}")
    return resp.content, resp.headers.get("Content-Type", "application/octet-stream"), os.path.basename(clean_path)


@files_blp.get("/get-img/<digid>/<system>",
               summary="Fetch an image from Tapis; TIFF is auto-converted to JPEG")
def get_img(path: DigidSystemPath, query: ImgQuery):
    raw = query.imgURL or query.filePath
    if not raw:
        abort(400, description="Missing imgURL or filePath query parameter")
    imgURL = raw.replace("tapis://", "")
    token, user = getAuth(request)
    backend = _local_files(path.system)
    if backend:
        con, mimetype = backend.read_bytes(imgURL), _mimetype(imgURL)
    else:
        headers = {"X-Tapis-Token": token}
        url = f"{TAPIS_BASE_URL}/v3/files/content/{path.system}/{imgURL}"
        resp = requests.get(url, headers=headers)
        con = resp.content
        mimetype = resp.headers.get("Content-Type", "application/octet-stream")
    filename = os.path.basename(imgURL)
    if mimetype.lower() == "image/tiff" or filename.lower().endswith((".tif", ".tiff")):
        try:
            nparr = np.frombuffer(con, np.uint8)
            img_np = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
            if img_np is None:
                abort(500, description="Could not decode TIFF image")
            ok, encoded = cv2.imencode(".jpeg", img_np, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
            if not ok:
                abort(500, description="Could not encode image to JPEG")
            return send_file(io.BytesIO(encoded.tobytes()), mimetype="image/jpeg",
                             download_name=os.path.splitext(filename)[0] + ".jpg")
        except Exception as e:
            abort(500, description=f"TIFF conversion failed: {e}")
    return send_file(io.BytesIO(con), mimetype=mimetype, download_name=filename)


@files_blp.get("/get_file/<digid>/<system>",
               summary="Fetch a single file from Tapis")
def get_file(path: DigidSystemPath, query: ImgQuery):
    raw_path = query.filePath or query.imgURL
    if not raw_path:
        abort(400, description="Missing filePath or imgURL query parameter")
    token, _ = getAuth(request)
    try:
        content, mimetype, filename = fetch_file_from_tapis(path.system, raw_path, token)
        return send_file(io.BytesIO(content), mimetype=mimetype, as_attachment=False, download_name=filename)
    except HTTPException:
        raise
    except Exception as e:
        if IS_LOCAL and isinstance(e, FileError):
            raise
        abort(500, description=str(e))


@files_blp.get("/get_files/<digid>/<system>",
               summary="List files in a Tapis directory",
               responses={"200": FileListOut})
def get_files(path: DigidSystemPath, query: DirQuery):
    token, user = getAuth(request)
    dirPath = query.dir.replace("tapis://", "")
    backend = _local_files(path.system)
    if backend:
        return jsonify({"files": [f["path"] for f in backend.list(dirPath) if f["type"] == "file"]})
    headers = {"X-Tapis-Token": token}
    url = f"{TAPIS_BASE_URL}/v3/files/ops/{path.system}/{urllib.parse.quote(dirPath, safe='/-_')}"
    resp = requests.get(url, headers=headers)
    if resp.status_code != 200:
        abort(resp.status_code, description=f"Error fetching files: {resp.text}")
    results = resp.json().get("result", [])
    return jsonify({"files": [f["path"] for f in results if f["type"] == "file"]})


@files_blp.get("/getimgs/<digid>",
               summary="List images and label count for a pipeline data directory",
               responses={"200": ImgListOut})
@files_blp.post("/getimgs/<digid>")
def get_imgs(path: DigidPath):
    token, user = getAuth(request)
    headers = {"X-Tapis-Token": token}
    url = f"{TAPIS_BASE_URL}/v3/files/ops/{get_data_dir(path.digid).replace('tapis://','')}"
    resp = requests.get(url, headers=headers)
    list_of_files = [f["name"] for f in resp.json()["result"] if f["type"] == "file"]
    return jsonify({"img": list_of_files, "num": get_numlabels(path.digid)})


@files_blp.get("/get-imgs-in-dir/<digid>/<system>",
               summary="List image paths in a directory (auto-paginated)",
               responses={"200": ImgsOut})
@files_blp.post("/get-imgs-in-dir/<digid>/<system>")
def get_imgs_in_dir(path: DigidSystemPath, query: ImgsInDirQuery):
    token, user = getAuth(request)
    supported = [".JPEG", ".JPG", ".PNG", ".TIF", ".TIFF"]
    backend = _local_files(path.system)
    if backend:
        imgs = [f["path"] for f in backend.list(query.dir, limit=10**6)
                if f["type"] == "file" and f["name"].upper().endswith(tuple(supported))]
        return jsonify({"imgs": imgs[:query.n]})
    headers = {"X-Tapis-Token": token}
    url = f"{TAPIS_BASE_URL}/v3/files/ops/{path.system}/{urllib.parse.quote(query.dir, safe='/-_')}"
    offset, list_of_files, count = 0, [], 0
    while True:
        resp = requests.get(url, headers=headers, params={"offset": offset, "limit": 1000})
        if resp.status_code != 200:
            break
        results = resp.json().get("result", [])
        if not results:
            break
        for f in results:
            if count >= query.n:
                break
            if f["type"] == "file" and f["name"].upper().endswith(tuple(supported)):
                list_of_files.append(f["path"])
                count += 1
        if len(results) < 1000 or count >= query.n:
            break
        offset += 1000
    return jsonify({"imgs": list_of_files})


@files_blp.get("/get-dir-contents/<digid>/<system>",
               summary="List subdirectories and images at a path (single level)",
               responses={"200": DirContentsOut})
def get_dir_contents(path: DigidSystemPath, query: DirContentsQuery):
    token, user = getAuth(request)
    supported = (".JPEG", ".JPG", ".PNG", ".TIF", ".TIFF")
    backend = _local_files(path.system)
    if backend:
        try:
            results = backend.list(query.dir)
        except FileError:
            return jsonify({"dirs": [], "imgs": []})
    else:
        headers = {"X-Tapis-Token": token}
        url = f"{TAPIS_BASE_URL}/v3/files/ops/{path.system}/{urllib.parse.quote(query.dir, safe='/-_')}"
        resp = requests.get(url, headers=headers, params={"offset": 0, "limit": 1000})
        if resp.status_code != 200:
            return jsonify({"dirs": [], "imgs": []})
        results = resp.json().get("result", [])
    clean_dir = query.dir.strip("/")
    dirs, imgs = [], []
    for item in results:
        if item["type"] == "dir" and item.get("path", "").strip("/") != clean_dir:
            dirs.append({"name": item["name"], "path": item["path"]})
        elif item["type"] == "file" and item["name"].upper().endswith(supported):
            imgs.append(item["path"])
    return jsonify({"dirs": dirs, "imgs": imgs})


@files_blp.post("/get_imgs_batch/<digid>/<system>",
                summary="Fetch multiple images in parallel as base64-encoded strings",
                responses={"200": BatchImgResponse})
def get_imgs_batch(path: DigidSystemPath, body: BatchImgRequest):
    from concurrent.futures import ThreadPoolExecutor
    token, user = getAuth(request)
    backend = _local_files(path.system)

    def fetch_and_encode(file_path):
        clean = file_path.replace("tapis://", "").lstrip("/")
        headers = {"X-Tapis-Token": token}
        url = f"{TAPIS_BASE_URL}/v3/files/content/{path.system}/{clean}"
        try:
            if backend:
                try:
                    con, mimetype = backend.read_bytes(clean), _mimetype(clean)
                except FileError as e:
                    return {"path": file_path, "error": f"HTTP {e.status}"}
            else:
                r = requests.get(url, headers=headers, timeout=30)
                if r.status_code != 200:
                    return {"path": file_path, "error": f"HTTP {r.status_code}"}
                con = r.content
                mimetype = r.headers.get("Content-Type", "application/octet-stream")
            filename = os.path.basename(clean)
            if mimetype.lower() == "image/tiff" or filename.lower().endswith((".tif", ".tiff")):
                try:
                    nparr = np.frombuffer(con, np.uint8)
                    img_np = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                    if img_np is not None:
                        ok, enc = cv2.imencode(".jpeg", img_np, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
                        if ok:
                            con, mimetype = enc.tobytes(), "image/jpeg"
                except Exception as e:
                    print(f"TIFF conversion failed for {filename}: {e}")
            return {"path": file_path, "data": base64.b64encode(con).decode(), "mime": mimetype}
        except Exception as e:
            return {"path": file_path, "error": str(e)}

    with ThreadPoolExecutor(max_workers=min(10, len(body.files) or 1)) as ex:
        results = list(ex.map(fetch_and_encode, body.files))
    return jsonify({"images": results})


@files_blp.post("/save-file/<system>",
                summary="Upload a file to Tapis",
                responses={"200": MessageOut})
def save_file(path: SystemPath, query: SaveFileQuery):
    token, user = getAuth(request)
    file = request.get_data(as_text=True)
    if not file:
        abort(400, description="No file content in the request")
    backend = _local_files(path.system)
    if backend:
        backend.write_bytes(query.path, file.encode())
        return jsonify({"message": "File saved successfully"})
    url = f"{TAPIS_BASE_URL}/v3/files/ops/{path.system}/{urllib.parse.quote(query.path, safe='/-_')}"
    file_stream = io.BytesIO(file.encode())
    files = [("file", (f"ann-{time.time()}.json", file_stream, "application/json"))]
    resp = requests.post(url, headers={"X-Tapis-Token": token}, files=files)
    if resp.status_code != 200:
        abort(resp.status_code, description=f"Error saving file: {resp.text}")
    return jsonify({"message": "File saved successfully"})


# ── Object Detection Pipeline ─────────────────────────────────────────────────
@od_blp.get("/get_object_detection_pipeline/<id>",
            summary="Get object detection pipeline (legacy route)")
def get_od_pipeline(path: IdPath):
    token, user = getAuth(request)
    return jsonify(get_object_detection_pipeline(path.id))


@od_blp.get("/get-object-detection-pipeline/<int:pipeId>",
            summary="Get object detection pipeline config including active query image config",
            responses={"200": ObjectDetectionPipelineOut})
def getObjectDetectionPipeline(path: PipeIdPath):
    token, user = getAuth(request)
    pipeline = get_object_detection_pipeline(path.pipeId)
    if not pipeline:
        abort(404, description=f"Pipeline not found: {path.pipeId}")
    data = {
        "id": pipeline["detectionid"],
        "system": pipeline["system"],
        "srcImgDir": pipeline["srcimgdir"],
        "annotationFilePath": pipeline["annotationfilepath"],
        "model_ids": pipeline["model_ids"],
        "method": pipeline["method"],
        "device": pipeline["device"],
        "outputDir": pipeline["outputdir"],
        "cropSize": pipeline["cropsize"],
        "generateClassSupportJobId": pipeline["generate_class_supports_job_id"],
        "classSupportsPath": pipeline["class_supports_tensor_file_path"],
        "current_query_image_configuration": pipeline["current_query_image_configuration"],
        "name": pipeline["name"],
        "crop_sizes": pipeline["crop_sizes"],
        "model_names": pipeline["model_names"],
        "is_demo": bool(pipeline.get("is_demo", False)),
    }
    if data["current_query_image_configuration"]:
        qic = get_query_image_configuration(data["current_query_image_configuration"])
        if qic:
            data["query_image_configuration"] = {
                "id": qic["id"],
                "objectnessThreshold": qic["objectnessthreshold"],
                "nmsIoUThreshold": qic["nmsiouthreshold"],
                "similarityThreshold": qic["similaritythreshold"],
                "queryImagePath": qic["queryimagepath"],
                "outputDir": qic["outputdir"],
                "device": qic["device"],
                "method": qic["method"],
                "objectnessThresholdJobId": qic["objectnessthresholdjobid"],
                "detectionJobId": qic["detectionjobid"],
                "system": qic["system"],
                "object_feature_tensor_file_path": qic["object_feature_tensor_file_path"],
                "name": qic["name"],
                "classification_name": qic.get("classification_name", ""),
                "proposer_ids": qic["proposer_ids"],
                "embedder_ids": qic["embedder_ids"],
                "is_sahi": qic["is_sahi"],
                "tile_size": qic["tile_size"],
                "overlap_ratio": qic["overlap_ratio"],
                "batch_size": qic["batch_size"],
                "proposer_models": qic.get("proposer_models", ""),
                "embedder_models": qic.get("embedder_models", ""),
                "class_support_paths": qic.get("class_support_paths", ""),
                "proposal_tensor_paths": qic.get("proposal_tensor_paths", ""),
            }
    return jsonify(data)


def job_submission_response(res, what):
    """
    Turn a submit_tapis_job result into an honest HTTP response.

    A failed submission used to be returned as-is, which meant a body saying
    {"status": "error"} went out with HTTP 200 and the UI reported the job as
    submitted. Anything other than a confirmed UUID is an error here, carrying
    the status Tapis gave us and the reason it gave.
    """
    if isinstance(res, dict) and res.get("status") == "success" and res.get("uuid"):
        return jsonify(res)

    reason = (res or {}).get("message") if isinstance(res, dict) else None
    status = (res or {}).get("httpStatus") if isinstance(res, dict) else None
    # Tapis's own 4xx are the user's to fix (bad path, no allocation, expired
    # token); everything else is a failure on the way to Tapis.
    if not isinstance(status, int) or status < 400 or status > 599 or status >= 500:
        status = 502

    message = reason or "Tapis gave no reason for refusing the job."
    print(f"{what} was NOT submitted (HTTP {status}): {message}")
    # Deliberately jsonify rather than abort(): Flask renders an aborted
    # HTTPException as an HTML page unless an error handler says otherwise, and
    # an HTML blob is not something the UI can put in front of a user. The
    # reason is repeated under the keys the client already looks for.
    return jsonify({
        "status": "error",
        "description": message,
        "message": message,
        "detail": reason,
        "httpStatus": status,
    }), status


@od_blp.post("/generate_class_supports/<ids>",
             summary="Submit a Tapis job to generate class support tensors")
def generate_class_supports(path: IdsPath, query: ClassSupportsQuery, body: ClassSupportsRequest):
    token, user = getAuth(request)
    secret = None
    try:
        secret = read_vault_secret("hftoken", user, token, False)
    except Exception as e:
        print(f"Error reading vault secret: {e}")

    models = []
    if query.optimize_crop_size:
        models = ["owlv2"]
    else:
        for model_id in body.model_ids.split(","):
            model_id = model_id.strip()
            if not model_id:
                continue
            resp = patra_download_mc(model_id, token, body.newPatra)
            if isinstance(resp, tuple):
                print(f"Error fetching model {model_id}: {resp[0]}")
                continue
            model_data = resp.get_json() if hasattr(resp, "get_json") else resp
            models.append(model_data.get("ai_model", {}).get("name", ""))

    job_body = {
        **body.model_dump(),
        "model_names": ",".join(models),
        "models": models,
    }

    if not query.optimize_crop_size:
        create_object_detection_entry(path.ids, job_body)
    else:
        cropSize = 1024
        raw = body.cropSize
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
                cropSize = int(parsed[0]) if isinstance(parsed, list) and parsed else 1024
            except Exception:
                pass
        elif isinstance(raw, int):
            cropSize = raw
        update_object_detection(path.ids, {"cropSize": cropSize, "crop_sizes": body.crop_sizes})

    return job_submission_response(
        ObjectDetectionClassSupports.run(path.ids, token, job_body, secret),
        "The class support generation job",
    )


@od_blp.post("/object-detection/<pipeid>/<int:id>",
             summary="Submit a Tapis object detection job; use id=0 to create a new config")
def object_detection(path: PipeIdIdPath, body: ObjectDetectionRequest):
    token, user = getAuth(request)
    secret = None
    try:
        secret = read_vault_secret("hftoken", user, token, False)
    except Exception as e:
        print(f"Error reading vault secret: {e}")

    embedder_names, proposer_names = [], []
    try:
        for mid in [m.strip() for m in body.embedder_ids.split(",") if m.strip()]:
            resp = patra_download_mc(mid, token, body.newPatra)
            if not isinstance(resp, tuple):
                name = (resp.get_json() if hasattr(resp, "get_json") else resp).get("ai_model", {}).get("name", "")
                if name:
                    embedder_names.append(name)
        for mid in [m.strip() for m in body.proposer_ids.split(",") if m.strip()]:
            resp = patra_download_mc(mid, token, body.newPatra)
            if not isinstance(resp, tuple):
                name = (resp.get_json() if hasattr(resp, "get_json") else resp).get("ai_model", {}).get("name", "")
                if name:
                    proposer_names.append(name)
    except Exception as e:
        print(f"Error downloading embedder/proposer models: {e}")

    job_body = {
        **body.model_dump(exclude={"newPatra"}),
        "id": path.id,
        "embedder_models": ",".join(embedder_names),
        "proposer_models": ",".join(proposer_names),
    }

    if path.id == 0:
        create_query_image_configuration(path.pipeid, job_body)
    else:
        update_query_image_configuration(path.id, job_body)

    actual_id = path.id
    if path.id == 0:
        actual_id = get_latest_query_image_configuration_id(path.pipeid)
        job_body["id"] = actual_id

    job_body["embedder_ids"] = ",".join(embedder_names)
    job_body["proposer_ids"] = ",".join(proposer_names)

    return job_submission_response(
        ObjectDetection.run(path.pipeid, token, job_body, secret),
        "The object detection job",
    )


@od_blp.post("/object-classification/<pipeid>/<od_id>",
             summary="Submit a Tapis object classification job")
def object_classification(path: PipeIdOdIdPath, body: ObjectClassificationRequest):
    token, user = getAuth(request)
    secret = None
    try:
        secret = read_vault_secret("hftoken", user, token, False)
    except Exception as e:
        print(f"Error reading vault secret: {e}")

    job_body = body.model_dump()
    # `name` on this row belongs to the proposal job that created the
    # configuration. Writing the classification job's name there renamed the
    # proposal, so the classification name is stored in its own column and the
    # Tapis job below still gets the name the user typed.
    config_updates = {k: v for k, v in job_body.items() if k != "name"}
    config_updates["classification_name"] = job_body.get("name", "")
    update_query_image_configuration(body.id, config_updates)

    models = []
    for p in body.class_support_paths.split(" "):
        parts = os.path.basename(p).split("_")
        if len(parts) > 2:
            models.append(parts[2])
    job_body["models"] = " ".join(models)

    return job_submission_response(
        ObjectClassification.run(path.pipeid, token, job_body, secret),
        "The classification job",
    )


@od_blp.post("/update_class_support_tensor_file_path/<ids>",
             summary="Update the class support tensor file path for an object detection entry",
             responses={"200": MessageOut})
def update_class_support_tensor_file_path(path: IdsPath, body: ClassSupportTensorUpdate):
    token, user = getAuth(request)
    update_object_detection(path.ids, {
        "class_supports_tensor_file_path": body.class_support_tensor_file_path,
        "cropSize": body.crop_size,
    })
    return jsonify({"message": "Class support tensor file path updated."})


@od_blp.get("/get_all_query_image_configurations/<int:pipeId>",
            summary="List all query image configurations for a pipeline",
            responses={"200": QueryImageConfigOut})
def get_all_query_image_configurations(path: PipeIdPath):
    token, user = getAuth(request)
    return jsonify(get_all_query_configurations(path.pipeId))


@od_blp.post("/update_current_query_image_configuration/<int:pipeId>/<int:configId>",
             summary="Update a query image configuration",
             responses={"200": MessageOut})
def update_current_query_image_configuration(path: PipeIdConfigIdPath, body: QueryImageConfigUpdate):
    token, user = getAuth(request)
    if update_query_image_configuration(path.configId, body.model_dump(exclude_none=True)):
        return jsonify({"message": "Current query image configuration updated."})
    abort(400, description="Failed to update current query image configuration.")


@od_blp.post("/update_object_detection_entry/<int:pipeId>",
             summary="Update an object detection entry",
             responses={"200": MessageOut})
def update_object_detection_entry(path: PipeIdPath, body: ObjectDetectionUpdate):
    token, user = getAuth(request)
    if update_object_detection(path.pipeId, body.model_dump(exclude_none=True)):
        return jsonify({"message": "Object detection entry updated."})
    abort(400, description="Failed to update object detection entry.")


# ── Jobs ──────────────────────────────────────────────────────────────────────
def _get_tapis_job_status(job_id, tapis_token):
    url = f"{TAPIS_BASE_URL}/v3/jobs/{job_id}"
    resp = requests.get(url, headers={"X-Tapis-Token": tapis_token, "Content-Type": "application/json"})
    if resp.status_code == 200:
        result = resp.json()["result"]
        return {
            "job_id": result.get("uuid"),
            "status": result.get("status"),
            "condition": result.get("condition"),
            "message": result.get("lastMessage"),
            "execSystemOutputDir": result.get("execSystemOutputDir"),
            "execSystemId": result.get("execSystemId"),
        }
    return None


@jobs_blp.get("/get_job_status/<job_id>",
              summary="Get the status of a Tapis job",
              responses={"200": JobStatusOut})
def get_job_status(path: JobIdPath):
    token, user = getAuth(request)
    result = local_jobs.status(path.job_id) if IS_LOCAL else _get_tapis_job_status(path.job_id, token)
    if result is None:
        abort(404, description=f"Job not found: {path.job_id}")
    return jsonify(result)


@jobs_blp.get("/download_job_logs/<job_id>",
              summary="Download tapisjob.out log for a job")
def download_job_logs(path: JobIdPath):
    token, user = getAuth(request)
    if IS_LOCAL:
        tail = request.args.get("tail", type=int)
        text = local_jobs.logs(path.job_id, tail=tail)
        if text is None:
            abort(404, description=f"No log yet for job {path.job_id}")
        return Response(text, mimetype="text/plain")
    status = _get_tapis_job_status(path.job_id, token)
    if not status:
        abort(500, description=f"Failed to get job status for {path.job_id}")
    exec_dir = status.get("execSystemOutputDir")
    system = status.get("execSystemId")
    if not exec_dir or not system:
        abort(404, description=f"No output dir found for job {path.job_id}")
    try:
        content, mimetype, filename = fetch_file_from_tapis(system, exec_dir + "/tapisjob.out", token)
        return send_file(io.BytesIO(content), mimetype=mimetype, as_attachment=False, download_name=filename)
    except Exception as e:
        abort(500, description=str(e))


@jobs_blp.get("/cancel-job/<int:pipeId>/<jobId>",
              summary="Cancel a running Tapis job",
              responses={"200": MessageOut})
def cancelCurrentJob(path: PipeJobPath):
    token, user = getAuth(request)
    if IS_LOCAL:
        try:
            job = local_jobs.cancel(path.jobId)
        except JobError as e:
            abort(e.status, description=e.message)
        return jsonify({"message": "Job cancellation successful.", "status": job["status"]})
    resp = requests.post(
        url=f"{TAPIS_BASE_URL}/v3/jobs/{path.jobId}/cancel",
        headers={"X-Tapis-Token": token},
    )
    if resp.status_code == 200:
        if resp.json().get("result", {}).get("status") == "CANCELED":
            return jsonify({"message": "Job cancellation successful."})
        return jsonify({"message": "Cancellation request sent but job not yet CANCELED."})
    abort(404, description="Job cancellation failed.")


# ── Admin ─────────────────────────────────────────────────────────────────────
@admin_blp.get("/is-admin",
               summary="Check whether the authenticated user is an admin",
               responses={"200": IsAdminOut})
def check_is_admin():
    token, user = getAuth(request)
    return jsonify({"is_admin": is_admin_user(user)})


# ── Patra ─────────────────────────────────────────────────────────────────────
@patra_blp.get("/list", summary="List all Patra model cards")
def patra_list():
    token, user = getAuth(request)
    try:
        resp = requests.get(f"{PATRA_BASE_NEW}/modelcards", headers={"X-Tapis-Token": token})
        if resp.status_code != 200:
            abort(404, description="Failed to fetch Patra model cards")
        return jsonify(resp.json())
    except Exception as e:
        abort(502, description=str(e))


@patra_blp.get("/download_mc/<mc_id>", summary="Fetch a single Patra model card by ID")
def patra_download_mc_route(path: McIdPath):
    new = request.args.get("new", "false").lower() == "true"
    token, user = getAuth(request)
    return patra_download_mc(path.mc_id, token, new=new)


def patra_download_mc(mc_id, token, new=False):
    if not mc_id:
        abort(400, description="id param required")
    try:
        resp = requests.get(f"{PATRA_BASE_NEW}/modelcard/{mc_id}", headers={"X-Tapis-Token": token})
        if resp.status_code != 200:
            abort(404, description="Failed to fetch Patra model card")
        return jsonify(resp.json())
    except Exception as e:
        abort(502, description=str(e))


# ── Vault ─────────────────────────────────────────────────────────────────────
@vault_blp.post("/secret/<secret_name>",
                summary="Store a secret in the Tapis vault")
def create_vault_secret(path: SecretNamePath, body: VaultSecretWrite):
    token, user = getAuth(request)
    if IS_LOCAL:
        value = body.data.get("HF_TOKEN") if isinstance(body.data, dict) else None
        if not value:
            abort(400, description="Expected {\"data\": {\"HF_TOKEN\": ...}}")
        local_secrets.set(path.secret_name, value)
        return jsonify({"status": "success", "message": "Saved on this computer.", "result": None})
    url = f"{TAPIS_BASE_URL}/v3/security/vault/secret/user/{path.secret_name}"
    payload = {"tenant": TENANT, "user": user, "data": body.data}
    try:
        resp = requests.post(url, headers={"X-Tapis-Token": token, "Content-Type": "application/json"}, json=payload)
        return jsonify(resp.json()), resp.status_code
    except Exception as e:
        abort(500, description=str(e))


@vault_blp.get("/secret/<secret_name>",
               summary="Read a secret from the Tapis vault (value is masked)",
               responses={"200": VaultSecretRead})
def read_vault_secret_route(path: SecretNamePath):
    token, user = getAuth(request)
    try:
        res = read_vault_secret(path.secret_name, user, token)
        if res is not None:
            return jsonify({"secret": res})
        abort(404, description="Secret not found")
    except Exception as e:
        abort(500, description=str(e))


@vault_blp.delete("/secret/<secret_name>",
                  summary="Destroy a secret from the Tapis vault",
                  responses={"200": MessageOut})
def destroy_vault_secret(path: SecretNamePath):
    token, user = getAuth(request)
    if IS_LOCAL:
        local_secrets.delete(path.secret_name)
        return jsonify({"message": "Secret deleted."})
    url = f"{TAPIS_BASE_URL}/v3/security/vault/secret/destroy/user/{path.secret_name}"
    payload = {"tenant": TENANT, "user": user, "versions": []}
    try:
        resp = requests.post(url, headers={"X-Tapis-Token": token, "Content-Type": "application/json"}, json=payload)
        return jsonify(resp.json()), resp.status_code
    except Exception as e:
        abort(500, description=str(e))


def read_vault_secret(secret_name, user, token, mask=True):
    if IS_LOCAL:
        secret = local_secrets.get(secret_name)
        if mask and secret and len(secret) > 3:
            return secret[:3] + "*****************"
        return secret
    url = f"{TAPIS_BASE_URL}/v3/security/vault/secret/user/{secret_name}?tenant={TENANT}&user={user}"
    try:
        resp = requests.get(url, headers={"X-Tapis-Token": token})
        resp_json = json.loads(resp.content)
        if resp.status_code == 200 and "result" in resp_json:
            secret = resp_json["result"].get("secretMap", {}).get("HF_TOKEN", None)
            if mask and secret and len(secret) > 3:
                return secret[:3] + "*****************"
            return secret
        return None
    except Exception:
        return None


def test_pipe(pipeline, user):
    is_user_pipeline(pipeline, user)


# ── ProtoRCD ──────────────────────────────────────────────────────────────────
@app.errorhandler(TriageError)
def _triage_error(e):
    # Same keys the client reads from job-submission failures.
    return jsonify({"status": "error", "description": e.message, "detail": e.message}), e.status


@protorcd_blp.errorhandler(HTTPException)
def _protorcd_http_error(e):
    # abort() renders HTML by default, which the UI cannot show; answer in JSON under
    # the keys the client reads, so every refusal on these routes explains itself.
    return jsonify({"status": "error", "description": e.description, "detail": e.description}), e.code


def _own_pipeline(pipe_id, user):
    if not is_user_pipeline(pipe_id, user):
        abort(404, description=f"Pipeline not found: {pipe_id}")


def _protorcd_view(pipe_id):
    rec = get_protorcd(pipe_id)
    return {
        "detect_config": rec["detect_config"] or None,
        "detect_job_id": rec["detect_job_id"] or None,
        "embed_jobs": rec["embed_jobs"],
        "triage_files": rec["triage_files"] or None,
        "triage_session_id": rec["triage_session_id"] or None,
        "triage_config": rec["triage_config"] or None,
        "review": rec["review"] or None,
        # The newest self-run script of each stage, by stage.
        "scripts": latest_protorcd_scripts(pipe_id),
        "script_defaults": {"account": get_slurmaccount(pipe_id) or "", "images": protorcd_scripts.DEFAULT_IMAGES},
        "triage_service_configured": protorcd.configured(),
        "mode": "local" if IS_LOCAL else "hosted",
        "proposals_file": PROTORCD_PROPOSALS_FILE,
    }


def _hf_secret(user, token):
    try:
        return read_vault_secret("hftoken", user, token, False)
    except Exception as e:
        print(f"Error reading vault secret: {e}")
        return None


@protorcd_blp.get("/<int:pipeId>", summary="ProtoRCD job configs, job ids and triage session")
def protorcd_get(path: PipeIdPath):
    token, user = getAuth(request)
    _own_pipeline(path.pipeId, user)
    return jsonify(_protorcd_view(path.pipeId))


@protorcd_blp.post("/<int:pipeId>/detect-job",
                   summary="Submit the ProtoRCD proposal job (SAM3 -> proposals.coco.json)")
def protorcd_detect_job(path: PipeIdPath, body: ProtoRCDDetectJobRequest):
    token, user = getAuth(request)
    _own_pipeline(path.pipeId, user)
    _check_prompts(body, tapis=not IS_LOCAL)
    if IS_LOCAL:
        config = body.model_dump()
        return job_submission_response(
            record_protorcd_job(local_jobs.submit("detect", path.pipeId, config), "ProtoRCD detect",
                                lambda sid: update_protorcd(path.pipeId, {"detect_config": config,
                                                                          "detect_job_id": sid})),
            "The ProtoRCD proposal job",
        )
    return job_submission_response(
        ProtoRCDDetect.run(path.pipeId, token, body.model_dump(), _hf_secret(user, token)),
        "The ProtoRCD proposal job",
    )


@protorcd_blp.post("/<int:pipeId>/embed-job",
                   summary="Submit a ProtoRCD embedding job (one .npz per selected model)")
def protorcd_embed_job(path: PipeIdPath, body: ProtoRCDEmbedJobRequest):
    token, user = getAuth(request)
    _own_pipeline(path.pipeId, user)
    _check_models(body)
    if IS_LOCAL:
        config = body.model_dump()

        def record(sid):
            add_protorcd_embed_job(path.pipeId, sid, config)
            update_protorcd(path.pipeId, {"triage_dataset_id": "", "triage_dataset_key": ""})

        return job_submission_response(
            record_protorcd_job(local_jobs.submit("embed", path.pipeId, config), "ProtoRCD embed", record),
            "The ProtoRCD embedding job",
        )
    return job_submission_response(
        ProtoRCDEmbed.run(path.pipeId, token, body.model_dump(), _hf_secret(user, token)),
        "The ProtoRCD embedding job",
    )


def _check_prompts(body, tapis):
    # Tapis joins app arguments into one command line, so its prompts must be single
    # words; a script quotes each one.
    pattern = r"[A-Za-z0-9_\-]+" if tapis else r"[A-Za-z0-9_\- ]+"
    bad = [p for p in body.text_prompt if not re.fullmatch(pattern, p)]
    if bad:
        abort(400, description=(f"Text prompts must be single words for Tapis jobs: {bad}" if tapis else
                                f"Text prompts may hold letters, digits, spaces, '-' and '_': {bad}"))


def _check_models(body):
    unknown = [m for m in body.models if m not in ("dinov3", "dinov3_debiased", "bioclip")]
    if unknown or not body.models:
        abort(400, description=f"Unknown embedding models: {unknown or 'none selected'}")
    if len(set(body.models)) != len(body.models):
        abort(400, description="Each model may be selected once.")


@protorcd_blp.post("/<int:pipeId>/scripts",
                   summary="Render a stage as scripts to run on the cluster without Tapis (sbatch and interactive)")
def protorcd_create_script(path: PipeIdPath, body: ProtoRCDScriptRequest):
    token, user = getAuth(request)
    _own_pipeline(path.pipeId, user)
    schema = ProtoRCDDetectJobRequest if body.stage == "detect" else ProtoRCDEmbedJobRequest
    try:
        config = schema.model_validate(body.config)
    except ValidationError as e:
        abort(400, description="; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()))
    if body.stage == "detect":
        _check_prompts(config, tapis=False)
    else:
        _check_models(config)
    config = config.model_dump()
    cluster = body.cluster.model_dump()
    # Local mode's paths are absolute on the machine they name; only Tapis systems have a root.
    root = "" if IS_LOCAL else protorcd_scripts.system_root(config["system"], token, TAPIS_BASE_URL)
    script_id = secrets.token_urlsafe(24)
    rendered = {mode: protorcd_scripts.render(body.stage, config, cluster, root=root, pipeline_id=path.pipeId,
                                              mode=mode, script_id=script_id)
                for mode in ("batch", "interactive")}
    outputs = protorcd_scripts.outputs(body.stage, config)
    add_protorcd_script(script_id, path.pipeId, body.stage, config, cluster, outputs,
                        rendered["batch"], rendered["interactive"])
    if body.stage == "detect":
        # The embedding form is pre-filled from the latest proposal run, Tapis or not.
        update_protorcd(path.pipeId, {"detect_config": config, "detect_job_id": ""})
    return jsonify(latest_protorcd_scripts(path.pipeId)[body.stage]), 201


# Deliberately unauthenticated: fetched with curl on the cluster. The id is 192 random
# bits and the script holds no secrets (see protorcd_scripts).
@protorcd_blp.get("/scripts/<script_id>/<name>",
                  summary="Download a generated script (no token needed; the link is the secret)")
def protorcd_download_script(path: ProtoRCDScriptPath):
    name = path.name
    if name not in ("sbatch.sh", "interactive.sh"):
        abort(404, description="Unknown script.")
    row = get_protorcd_script(path.script_id)
    if row is None:
        abort(404, description="No such script.")
    content = row["batch"] if name == "sbatch.sh" else row["interactive"]
    return Response(content, mimetype="text/x-shellscript",
                    headers={"Content-Disposition": f'inline; filename="protorcd-{row["stage"]}-{name}"'})


def _triage_inputs(rec, token):
    """(inputs, None) from the user's own files when set, else from the finished embed
    jobs; or (None, why not yet)."""
    if rec["triage_files"]:
        return protorcd.files_inputs(rec["triage_files"]), None
    statuses = {}
    for job in rec["embed_jobs"]:
        status = local_jobs.status(job["job_id"]) if IS_LOCAL else _get_tapis_job_status(job["job_id"], token)
        statuses[job["job_id"]] = status.get("status") if status else None
    return protorcd.select_inputs(rec["embed_jobs"], statuses)


@protorcd_blp.put("/<int:pipeId>/triage/files",
                  summary="Triage existing proposals and embeddings instead of the embedding jobs' outputs")
def protorcd_set_triage_files(path: PipeIdPath, body: ProtoRCDTriageFilesRequest):
    token, user = getAuth(request)
    _own_pipeline(path.pipeId, user)
    files = {k: v.strip() for k, v in body.model_dump().items()}
    if files["dinov3Path"] == files["bioclipPath"]:
        abort(400, description="The DINOv3 and BioCLIP embeddings must be two different files.")
    update_protorcd(path.pipeId, {"triage_files": files})
    return jsonify(_protorcd_view(path.pipeId))


@protorcd_blp.delete("/<int:pipeId>/triage/files",
                     summary="Go back to triaging the embedding jobs' outputs")
def protorcd_clear_triage_files(path: PipeIdPath):
    token, user = getAuth(request)
    _own_pipeline(path.pipeId, user)
    update_protorcd(path.pipeId, {"triage_files": {}})
    return jsonify(_protorcd_view(path.pipeId))


@protorcd_blp.get("/<int:pipeId>/triage/inputs",
                  summary="Whether triage can start, and which files it would use")
def protorcd_triage_inputs(path: PipeIdPath):
    token, user = getAuth(request)
    _own_pipeline(path.pipeId, user)
    inputs, problem = _triage_inputs(get_protorcd(path.pipeId), token)
    return jsonify({"ready": inputs is not None, "inputs": inputs, "problem": problem})


@protorcd_blp.post("/<int:pipeId>/triage/session",
                   summary="Start a triage session on the embedding jobs' outputs or the user's own files")
def protorcd_start_triage(path: PipeIdPath, body: ProtoRCDTriageSessionRequest):
    token, user = getAuth(request)
    _own_pipeline(path.pipeId, user)
    rec = get_protorcd(path.pipeId)
    inputs, problem = _triage_inputs(rec, token)
    if inputs is None:
        raise TriageError(problem, 409)

    labels = {str(i + 1): name.strip() for i, name in enumerate(body.labels)}
    if any(not name for name in labels.values()) or len(set(labels.values())) != len(labels):
        abort(400, description="Class names must be non-empty and distinct.")

    key = protorcd.dataset_key(inputs, labels)
    dataset_id = rec["triage_dataset_id"]
    if rec["triage_dataset_key"] != key or not protorcd.dataset_exists(dataset_id):
        dataset_id = protorcd.register_dataset(f"pipeline {path.pipeId}", inputs, labels, token)
        update_protorcd(path.pipeId, {"triage_dataset_id": dataset_id, "triage_dataset_key": key})

    # A pipeline has one active session; starting another replaces it.
    if rec["triage_session_id"]:
        try:
            protorcd.delete_session(rec["triage_session_id"])
        except TriageError as e:
            print(f"Could not delete previous triage session: {e.message}")

    config = body.model_dump(exclude={"labels"})
    state = protorcd.create_session(dataset_id, config)
    update_protorcd(path.pipeId, {
        "triage_session_id": state["session_id"],
        # The inputs are kept so crops and exports use this session's files even after
        # newer embedding jobs finish.
        "triage_config": {**config, "labels": body.labels, "inputs": inputs},
    })
    return jsonify(protorcd.connection(state)), 201


@protorcd_blp.get("/<int:pipeId>/triage/session",
                  summary="Reconnect to the pipeline's triage session")
def protorcd_get_triage(path: PipeIdPath):
    token, user = getAuth(request)
    _own_pipeline(path.pipeId, user)
    rec = get_protorcd(path.pipeId)
    if not rec["triage_session_id"]:
        abort(404, description="This pipeline has no triage session.")
    state = protorcd.get_session(rec["triage_session_id"])
    if state is None:
        update_protorcd(path.pipeId, {"triage_session_id": ""})
        abort(404, description="The triage session no longer exists; start a new one.")
    # Classes added during the session become the defaults for the next one.
    labels = [name for _, name in sorted((state.get("labels") or {}).items(), key=lambda kv: int(kv[0]))]
    config = rec["triage_config"] or {}
    if labels and labels != config.get("labels"):
        update_protorcd(path.pipeId, {"triage_config": {**config, "labels": labels}})
    return jsonify(protorcd.connection(state))


@protorcd_blp.delete("/<int:pipeId>/triage/session",
                     summary="Discard the pipeline's triage session")
def protorcd_delete_triage(path: PipeIdPath):
    token, user = getAuth(request)
    _own_pipeline(path.pipeId, user)
    rec = get_protorcd(path.pipeId)
    if rec["triage_session_id"]:
        protorcd.delete_session(rec["triage_session_id"])
        update_protorcd(path.pipeId, {"triage_session_id": ""})
    return jsonify({"message": "Triage session discarded."})


@protorcd_blp.get("/<int:pipeId>/triage/export",
                  summary="COCO file of the triage labels; optionally also saved on the HPC system")
def protorcd_export(path: PipeIdPath, query: ProtoRCDExportQuery):
    token, user = getAuth(request)
    _own_pipeline(path.pipeId, user)
    rec = get_protorcd(path.pipeId)
    if not rec["triage_session_id"]:
        abort(404, description="This pipeline has no triage session.")
    coco = protorcd.export(rec["triage_session_id"], query.include_background)
    saved_path = None
    if query.save:
        inputs = rec["triage_config"].get("inputs")
        if not inputs:
            abort(409, description="This session predates saving exports; start a new session to save on HPC.")
        saved_path = f"{inputs['output_dir']}/triage_{rec['triage_session_id']}.coco.json"
        protorcd.save_to_tapis(inputs["system"], saved_path, json.dumps(coco).encode(), token)
    return jsonify({"saved_path": saved_path, "coco": coco})


def _point_annotator_at(pipe_id, system, image_dir, annotation_path):
    """Make the pipeline's annotator open these images with this annotation file."""
    config = {"system": system, "srcImgDir": image_dir, "annotationFilePath": annotation_path,
              "fileType": "coco", "annotationSystem": system}
    configs = get_all_annotator_configurations(pipe_id)
    if configs:
        # The annotator opens the newest configuration.
        update_annotator_configuration(configs[-1]["id"], config)
    else:
        create_annotator_configuration(pipe_id, config)


@protorcd_blp.post("/<int:pipeId>/review",
                   summary="Open the triage results in the annotator: write a review file on HPC and point the annotator at it")
def protorcd_review(path: PipeIdPath, body: ProtoRCDReviewRequest):
    token, user = getAuth(request)
    _own_pipeline(path.pipeId, user)
    rec = get_protorcd(path.pipeId)
    session_id = rec["triage_session_id"]
    if not session_id:
        abort(404, description="This pipeline has no triage session.")
    inputs = rec["triage_config"].get("inputs")
    if not inputs:
        abort(409, description="This session predates review files; start a new session to review it in the annotator.")

    # Reopen the last review of this session unless asked for a fresh one: the
    # reviewer saves their edits into that file, and rebuilding would lose them.
    review = rec["review"]
    if review.get("session_id") == session_id and not body.rebuild:
        _point_annotator_at(path.pipeId, inputs["system"], inputs["image_dir"], review["path"])
        return jsonify(review)

    export = protorcd.export(session_id, include_background=True)
    proposals = protorcd.read_json_from_tapis(inputs["system"], inputs["coco"], token) if body.includeUndecided else None
    coco = protorcd.review_coco(export, proposals, flag_auto=body.flagAuto, include_background=body.includeBackground)
    # A new file every time, so an earlier review (and its saved edits) is never overwritten.
    stamp = time.strftime("%Y%m%d-%H%M%S")
    review_path = f"{inputs['output_dir']}/triage_{session_id}.review-{stamp}.coco.json"
    protorcd.save_to_tapis(inputs["system"], review_path, json.dumps(coco).encode(), token, what="the review file")
    _point_annotator_at(path.pipeId, inputs["system"], inputs["image_dir"], review_path)

    flags = [a.get("flag") for a in coco["annotations"]]
    review = {
        "session_id": session_id,
        "path": review_path,
        "system": inputs["system"],
        "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "options": body.model_dump(exclude={"rebuild"}),
        "counts": {
            "boxes": len(flags),
            "auto_decided": flags.count(protorcd.REVIEW_FLAG_AUTO),
            "needs_review": flags.count(protorcd.REVIEW_FLAG_NEEDS_REVIEW),
        },
    }
    update_protorcd(path.pipeId, {"review": review})
    return jsonify(review), 201


# ── INSID3 ────────────────────────────────────────────────────────────────────
@insid3_blp.errorhandler(HTTPException)
def _insid3_http_error(e):
    # JSON with `detail`, the key the canvas shows when a prediction fails.
    return jsonify({"status": "error", "detail": e.description}), e.code


def _insid3_unavailable():
    return jsonify({"status": "not_configured",
                    "detail": "INSID3 is not configured on this server (INSID3_ENDPOINT is unset)."}), 503


def _upstream_detail(resp):
    try:
        return resp.json().get("detail")
    except (ValueError, AttributeError):
        return None


@insid3_blp.get("/health", summary="Whether the INSID3 service is configured and ready")
def insid3_health():
    getAuth(request)
    if not INSID3_ENDPOINT:
        return _insid3_unavailable()
    try:
        upstream = requests.get(f"{INSID3_ENDPOINT}/health/ready", timeout=15)
    except requests.RequestException as exc:
        return jsonify({"status": "unreachable", "detail": f"INSID3 service is unreachable: {exc}"}), 502
    try:
        payload = upstream.json()
    except ValueError:
        payload = {"status": "unavailable", "detail": upstream.text[:500]}
    return jsonify(payload), upstream.status_code


@insid3_blp.post("/predict_reference",
                 summary="Segment objects like the given references (proxied to INSID3 /predict_reference)")
def insid3_predict_reference():
    """Body is INSID3's ReferenceSegmentationRequest, passed through unchanged; the
    response is INSID3's SAM3-style SegmentationResponse."""
    token, _username = getAuth(request)
    if not INSID3_ENDPOINT:
        return _insid3_unavailable()
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400, description="Expected a JSON object")
    headers = {"token": token}
    if INSID3_API_KEY:
        headers["X-INSID3-Key"] = INSID3_API_KEY
    try:
        upstream = requests.post(f"{INSID3_ENDPOINT}/predict_reference", json=body,
                                 headers=headers, timeout=INSID3_TIMEOUT_SECONDS)
    except requests.Timeout:
        abort(504, description="INSID3 took too long to answer")
    except requests.RequestException as exc:
        abort(502, description=f"INSID3 service is unreachable: {exc}")
    if upstream.status_code == 401 and _upstream_detail(upstream) == "Invalid INSID3 service key":
        # This server's key, not the user, was refused (a bad Tapis token is
        # also a 401, and passes through): say so rather than suggest logging in.
        abort(502, description="INSID3 refused this server's API key; check INSID3_API_KEY")
    return Response(upstream.content, status=upstream.status_code,
                    content_type=upstream.headers.get("Content-Type", "application/json"))


# ── Register blueprints ───────────────────────────────────────────────────────
if not IS_LOCAL:
    # Tapis login, the legacy Tapis-only detection pipeline and PATRA have no
    # local counterpart; local mode is the ProtoRCD pipeline.
    app.register_api(auth_blp)
    app.register_api(od_blp)
    app.register_api(patra_blp)
    # INSID3 reads images from Tapis with the user's token.
    app.register_api(insid3_blp)
app.register_api(pipes_blp)
app.register_api(annot_blp)
app.register_api(files_blp)
app.register_api(jobs_blp)
app.register_api(admin_blp)
app.register_api(vault_blp)
app.register_api(protorcd_blp)

if IS_LOCAL:
    from local.files.tapis_emulation import bp as _tapis_files_bp
    from local.settings_api import bp as _local_settings_bp
    from local.ssh.api import bp as _local_ssh_bp
    from local.ssh.pool import SSHError

    app.register_blueprint(_tapis_files_bp)
    app.register_blueprint(_local_settings_bp)
    app.register_blueprint(_local_ssh_bp)

    @app.errorhandler(SSHError)
    def _ssh_error(e):
        return jsonify({"status": "error", "description": e.message, "detail": e.message,
                        "message": e.message, **e.details}), e.status

    @app.errorhandler(FileError)
    def _file_error(e):
        return jsonify({"status": "error", "description": e.message, "detail": e.message,
                        "message": e.message}), e.status

    @app.errorhandler(JobError)
    def _job_error(e):
        return jsonify({"status": "error", "description": e.message, "detail": e.message,
                        "message": e.message}), e.status

    @app.errorhandler(HTTPException)
    def _http_error(e):
        # JSON everywhere, so the UI can show why a request was refused.
        return jsonify({"status": "error", "description": e.description, "detail": e.description,
                        "message": e.description}), e.code


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--host", type=str, help="Host IP")
    parser.add_argument("--port", type=int, default=11112, help="Port")
    parser.add_argument("--interactive", type=int, default=0)
    args = parser.parse_args()

    if IS_LOCAL:
        # Never reachable from other machines: there is no login (see local/security.py).
        # `smart-labeler serve` is the normal way to run local mode.
        app.run(threaded=True, port=args.port, host="127.0.0.1")
    elif args.interactive:
        app.run(host=args.host, port=args.port, threaded=False)
    else:
        app.run(threaded=True, port=11112, host="0.0.0.0")
