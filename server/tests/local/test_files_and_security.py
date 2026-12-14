"""Local file access (allowed folders, path forms) and who may call the API."""

import io
import os

import pytest

from local.files.base import FileError, tapis_path
from local.files.local_fs import LocalFS
import local.security as security


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "allowed" / "imgs" / "sub").mkdir(parents=True)
    (tmp_path / "allowed" / "imgs" / "a.jpg").write_bytes(b"jpg")
    (tmp_path / "allowed" / ".hidden").write_text("h")
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "key").write_text("k")
    os.symlink(tmp_path / "secret", tmp_path / "allowed" / "escape")
    return tmp_path


def test_tapis_path_forms():
    assert tapis_path("Users/me/") == "/Users/me"
    assert tapis_path("/") == "/"
    assert tapis_path("tapis://x/y") == "/x/y"
    with pytest.raises(FileError):
        tapis_path("/a/../b")


def test_windows_paths(monkeypatch):
    from local.files import local_fs
    monkeypatch.setattr(local_fs, "_windows", lambda: True)
    assert local_fs.to_native("/c:/Users/me/imgs") == "C:\\Users\\me\\imgs"
    assert local_fs.to_native("D:") == "D:\\"
    assert local_fs.to_tapis("C:\\Users\\me\\imgs") == "/C:/Users/me/imgs"
    assert local_fs.to_tapis("d:\\") == "/D:"
    with pytest.raises(FileError):
        local_fs.to_native("/Users/me")  # no drive


def test_listing_is_limited_to_allowed_roots(tree):
    fs = LocalFS(roots=[str(tree / "allowed")], show_hidden=False)
    root = os.path.realpath(tree / "allowed")
    names = [e["name"] for e in fs.list(root)]
    assert names == ["imgs", "escape"] or names == ["escape", "imgs"]
    assert ".hidden" not in names
    with pytest.raises(FileError) as e:
        fs.list(os.path.realpath(tree / "secret"))
    assert e.value.status == 403
    # A symlink inside an allowed folder cannot reach outside it.
    with pytest.raises(FileError) as e:
        fs.read_bytes(root + "/escape/key")
    assert e.value.status == 403


def test_folders_above_a_root_show_only_the_way_down(tree):
    fs = LocalFS(roots=[str(tree / "allowed")], show_hidden=False)
    root = os.path.realpath(tree / "allowed")
    listing = fs.list("/")
    assert len(listing) == 1 and listing[0]["type"] == "dir"
    assert root.startswith(listing[0]["path"])


def test_write_stays_inside_roots(tree):
    fs = LocalFS(roots=[str(tree / "allowed")], show_hidden=False)
    root = os.path.realpath(tree / "allowed")
    fs.write_bytes(root + "/out/new/file.json", b"{}")
    assert (tree / "allowed" / "out" / "new" / "file.json").read_bytes() == b"{}"
    with pytest.raises(FileError):
        fs.write_bytes(root + "/escape/planted", b"x")
    assert not (tree / "secret" / "planted").exists()


def test_cookie_token_parsing():
    assert security.token_from_cookie("%7B%22access_token%22%3A%20%22abc%22%7D") == "abc"
    assert security.token_from_cookie("garbage") is None


def test_loopback_host_check():
    assert security.is_loopback_host("127.0.0.1:11112")
    assert security.is_loopback_host("localhost")
    assert security.is_loopback_host("[::1]:80")
    assert not security.is_loopback_host("evil.example:11112")
    assert not security.is_loopback_host("127.0.0.1.evil.example")


def test_api_refuses_strangers(client, auth):
    assert client.get("/api/pipes").status_code == 401
    assert client.get("/api/pipes", headers={"Tapis-Token": "wrong"}).status_code == 401
    assert client.get("/api/pipes", headers={**auth, "Host": "rebind.example"}).status_code == 403
    assert client.post("/api/pipe/create", json={"name": "x", "type": "PROTORCD"},
                       headers={**auth, "Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/pipes", headers=auth).status_code == 200


def test_launch_link_sets_cookie(client):
    import local.settings as settings
    assert client.get("/_launch?k=nope").status_code == 401
    resp = client.get("/_launch?k=" + settings.launch_token())
    assert resp.status_code == 302
    cookie = resp.headers["Set-Cookie"]
    assert cookie.startswith("tapis-token=") and "SameSite=Strict" in cookie
    # GETs may use the cookie; writes must send the header.
    assert client.get("/api/pipes").status_code == 200
    assert client.post("/api/pipe/create", json={"name": "x", "type": "PROTORCD"}).status_code == 401


def test_tapis_files_emulation(client, auth, home):
    (home / "pics").mkdir(exist_ok=True)
    (home / "pics" / "x.png").write_bytes(b"png")
    real_home = os.path.realpath(home)
    r = client.get(f"/api/v3/files/ops/local{real_home}/pics?offset=0&limit=1000", headers=auth)
    assert r.status_code == 200
    assert [(e["name"], e["type"], e["path"]) for e in r.get_json()["result"]] == \
        [("x.png", "file", f"{real_home}/pics/x.png")]
    r = client.get(f"/api/v3/files/content/local{real_home}/pics/x.png", headers=auth)
    assert r.data == b"png" and r.mimetype == "image/png"
    r = client.post(f"/api/v3/files/ops/local{real_home}/up/f.txt",
                    data={"file": (io.BytesIO(b"hi"), "f.txt")}, headers=auth)
    assert r.status_code == 200 and (home / "up" / "f.txt").read_bytes() == b"hi"
    assert client.get(f"/api/v3/files/ops/local{real_home}/missing", headers=auth).status_code == 404
    assert client.get("/api/v3/files/ops/local/etc", headers=auth).status_code in (403, 404)
    assert client.get("/api/v3/files/ops/expanse-tapis/x", headers=auth).status_code == 400


def test_html_has_strict_csp(client):
    csp = client.get("/").headers.get("Content-Security-Policy", "")
    assert "default-src 'self'" in csp and "frame-src 'none'" in csp


def test_hosted_only_routes_are_gone(client, auth):
    assert client.get("/api/patra/list", headers=auth).status_code == 404
    assert client.get("/api/login", headers=auth).status_code == 404
    assert client.get("/api/openapi", headers=auth).status_code == 404
