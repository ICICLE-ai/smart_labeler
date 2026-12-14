"""
Who may talk to the local server, in place of Tapis login.

Local mode has no login, so the server itself has to make sure that only the user's
own browser tab, opened by the `smart-labeler` launcher, can use it. Any website the
user visits could otherwise send requests to 127.0.0.1 and read their files.

- The server binds to 127.0.0.1 only (see cli.py).
- The Host header must be a loopback name. A DNS-rebinding page reaches 127.0.0.1
  under its own host name, so this refuses it.
- Every API request carries the launch token: in the Tapis-Token / X-Tapis-Token
  header the client already sends, or (GET only) the tapis-token cookie, which is
  SameSite=Strict so other sites never get it sent. The launcher opens
  /_launch?k=<token>, which sets that cookie.
- Requests that change something must not come from another origin.
"""

import hmac
import json
import urllib.parse

from flask import abort, request

import local.settings as settings

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
COOKIE_NAME = "tapis-token"


def _hostname(host):
    """'127.0.0.1:11112' -> '127.0.0.1', '[::1]:80' -> '[::1]'."""
    host = (host or "").strip().lower()
    if host.startswith("["):
        return host[: host.find("]") + 1]
    return host.rsplit(":", 1)[0] if ":" in host else host


def is_loopback_host(host):
    return _hostname(host) in LOOPBACK_HOSTS


def is_same_origin(origin):
    """True for an Origin header naming this server (any loopback host)."""
    if not origin or origin == "null":
        return False
    parsed = urllib.parse.urlparse(origin)
    return parsed.scheme in ("http", "https") and is_loopback_host(parsed.netloc)


def token_from_cookie(raw):
    """The launch token in the tapis-token cookie, which holds the same JSON shape
    TapisUI writes ({"access_token": ...}), URL-encoded by the browser."""
    if not raw:
        return None
    try:
        value = json.loads(urllib.parse.unquote(raw))
    except ValueError:
        return None
    return value.get("access_token") if isinstance(value, dict) else None


def request_token(req):
    token = req.headers.get("Tapis-Token") or req.headers.get("X-Tapis-Token")
    if not token and req.method in ("GET", "HEAD"):
        token = token_from_cookie(req.cookies.get(COOKIE_NAME))
    return token


def token_ok(token):
    return bool(token) and hmac.compare_digest(token, settings.launch_token())


def check_request(req):
    """Abort unless `req` comes from the user's own Smart Labeler tab."""
    if not is_loopback_host(req.host):
        abort(403, description="Smart Labeler only answers on 127.0.0.1.")
    origin = req.headers.get("Origin")
    if origin and not is_same_origin(origin):
        abort(403, description="Requests from other websites are refused.")
    if req.method == "OPTIONS":
        return
    if not token_ok(request_token(req)):
        abort(401, description="Open Smart Labeler with the link the smart-labeler command printed.")


def get_auth(req):
    """(token, username) like the hosted getAuth, for the single local user."""
    token = request_token(req)
    if not token_ok(token):
        abort(401, description="Open Smart Labeler with the link the smart-labeler command printed.")
    return token, settings.LOCAL_USER


def install(app):
    """Guard every request to `app` (the Flask API)."""

    @app.before_request
    def _guard():
        check_request(request)

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Cache-Control", "no-store")
        return resp
