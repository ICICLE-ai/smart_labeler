"""
The whole local app as one WSGI application:

    /api/...       the Flask API (flask_server.app), mounted under /api so its routes
                   never clash with the browser app's (/protorcd/configure/5 vs /protorcd/5)
    /_launch?k=    checks the launch token, sets the session cookie, redirects to /
    /config.json   runtime settings for the browser app (what the hosted build's
                   Remix loader passes from the environment)
    everything else  the built browser app, with index.html for client-side routes

HTML pages carry a Content-Security-Policy that only allows this origin (and the
local triage WebSocket), so the browser itself refuses to contact anything online.
"""

import base64
import hashlib
import json
import re
import urllib.parse

from flask import Flask, abort, jsonify, make_response, redirect, request, send_from_directory
from werkzeug.middleware.dispatcher import DispatcherMiddleware

import local.security as security
import local.settings as settings
from local import paths

_NOT_BUILT = """<!doctype html><meta charset="utf-8"><title>Smart Labeler</title>
<body style="font-family:system-ui;max-width:40rem;margin:4rem auto;line-height:1.5">
<h1>Smart Labeler is running</h1>
<p>The browser app has not been built. In the repository run:</p>
<pre>cd client && npm ci && SL_TARGET=local npm run build</pre>
<p>then restart <code>smart-labeler</code>. The API is at <code>/api</code>.</p></body>"""


def _script_hashes(html):
    """CSP hashes of the inline scripts Remix puts in index.html."""
    hashes = []
    for body in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, flags=re.S):
        if body.strip():
            digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
            hashes.append(f"'sha256-{digest}'")
    return hashes


def csp(script_hashes=()):
    return "; ".join([
        "default-src 'self'",
        "script-src 'self' " + " ".join(script_hashes),
        # Mantine and Emotion inject styles at runtime.
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' blob: data:",
        "font-src 'self' data:",
        # The triage WebSocket is on another loopback port.
        "connect-src 'self' ws://127.0.0.1:* http://127.0.0.1:*",
        "worker-src 'self' blob:",
        "frame-src 'none'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ])


def runtime_config(origin):
    """What the browser app reads from /config.json."""
    from local.settings_api import systems

    api = f"{origin}/api"
    return {
        "ENV": {
            "mode": "local",
            "apiBaseUrl": api,
            # The browser's direct Tapis Files calls are answered by /api/v3/files/...
            "tapisBaseUrl": api,
            "sam3Endpoint": "",
            "sam3VideoUrl": "",
            "sam3VideoAuth": "none",
            "allowedSystems": json.dumps([{"value": s["value"], "label": s["label"]} for s in systems()]),
            "defaultSystem": settings.LOCAL_SYSTEM,
            "embedders": None,
            "proposers": None,
            "annotatorType": "PROTORCD",
            "docUrl": "",
            "demoVideoUrl": "",
            "jobPollMs": 3000,
            "features": {"sam3": False, "patra": False, "help": False, "videoSeg": False,
                         "upload": True, "legacyPipelines": False},
        }
    }


def create_static_app():
    web = paths.web_dir()
    index_html = (web / "index.html").read_text(encoding="utf-8") if web else None
    policy = csp(_script_hashes(index_html) if index_html else ())
    static = Flask("smart_labeler_web", static_folder=None)

    @static.before_request
    def _host_only():
        if not security.is_loopback_host(request.host):
            abort(403)

    @static.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        if resp.mimetype == "text/html":
            resp.headers["Content-Security-Policy"] = policy
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @static.get("/_launch")
    def launch():
        if not security.token_ok(request.args.get("k")):
            return make_response("This link is out of date. Run smart-labeler again to open the app.", 401)
        resp = redirect("/", code=302)
        # The JSON shape TapisUI writes, which the client's cookie readers expect.
        value = urllib.parse.quote(json.dumps({"access_token": settings.launch_token()}), safe="")
        resp.set_cookie(security.COOKIE_NAME, value, samesite="Strict", path="/", max_age=30 * 24 * 3600,
                        httponly=False)
        return resp

    @static.get("/config.json")
    def config_json():
        resp = jsonify(runtime_config(f"{request.scheme}://{request.host}"))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @static.get("/", defaults={"path": ""})
    @static.get("/<path:path>")
    def spa(path):
        if web is None:
            resp = make_response(_NOT_BUILT)
            resp.mimetype = "text/html"
            return resp
        target = (web / path).resolve() if path else None
        if target and target.is_file() and web.resolve() in target.parents:
            return send_from_directory(web, path, max_age=3600 if path.startswith("assets/") else 0)
        resp = make_response(index_html)
        resp.mimetype = "text/html"
        return resp

    return static


def create_app():
    import flask_server

    return DispatcherMiddleware(create_static_app(), {"/api": flask_server.app})
