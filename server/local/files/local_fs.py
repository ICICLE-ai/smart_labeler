"""
This computer's files, limited to the folders the user allowed.

Paths are Tapis-style so the existing client code works unchanged:
"/Users/me/images" on macOS and Linux, "/C:/Users/me/images" on Windows (the
first segment is the drive). Every access is resolved with realpath and must land
inside an allowed root, so neither ".." nor a symlink can reach anything else.

Listing a folder above the allowed roots (e.g. "/" or "/Users" when only the home
folder is allowed) shows just the way down to them, so the browser can start at "/".
"""

import ntpath
import os
import re
import sys
from pathlib import Path, PurePosixPath

import local.settings as settings
from local.files.base import FileBackend, FileError, entry, tapis_path

_DRIVE = re.compile(r"^[A-Za-z]:$")


def _windows():
    return sys.platform.startswith("win")


def to_native(path):
    """Tapis-style path -> path on this computer (not yet checked against the roots)."""
    path = tapis_path(path)
    if _windows():
        parts = path.strip("/").split("/")
        if not parts or not _DRIVE.match(parts[0]):
            raise FileError("Windows paths start with a drive, e.g. /C:/Users.", 400)
        return parts[0].upper() + "\\" + "\\".join(parts[1:])
    return path


def to_tapis(native):
    """Path on this computer -> Tapis-style path."""
    native = str(native)
    if _windows():
        drive, rest = ntpath.splitdrive(native)
        return tapis_path(drive.upper() + "/" + rest.replace("\\", "/"))
    return tapis_path(native)


class LocalFS(FileBackend):
    system = settings.LOCAL_SYSTEM

    def __init__(self, roots=None, show_hidden=None):
        cfg = settings.load() if roots is None or show_hidden is None else {}
        roots = roots if roots is not None else cfg["allowed_roots"]
        self.roots = [Path(os.path.realpath(os.path.expanduser(r))) for r in roots if r]
        self.show_hidden = show_hidden if show_hidden is not None else cfg["show_hidden"]

    # ── Access checks ─────────────────────────────────────────────────────────
    def _allowed(self, real):
        return any(real == root or root in real.parents for root in self.roots)

    def resolve(self, path):
        """The real path on this computer, if it is inside an allowed root."""
        real = Path(os.path.realpath(to_native(path)))
        if not self._allowed(real):
            raise FileError(f"{path} is outside the folders Smart Labeler may use. "
                            "Add its folder under Settings → Allowed folders.", 403)
        return real

    def local_path(self, path):
        return str(self.resolve(path))

    def _virtual_children(self, path):
        """For a folder above the allowed roots: the next folder down towards each
        root, or None when `path` is not above any root."""
        here = PurePosixPath(tapis_path(path))
        children = {}
        for root in self.roots:
            root_t = PurePosixPath(to_tapis(root))
            if root_t == here or here not in root_t.parents:
                continue
            child = root_t.parts[len(here.parts)]
            children[child] = str(here / child)
        return children or None

    # ── FileBackend ───────────────────────────────────────────────────────────
    def list(self, path, offset=0, limit=1000, hidden=False):
        virtual = self._virtual_children(path)
        if virtual is not None:
            items = [entry(name, p, True) for name, p in sorted(virtual.items())]
            return items[offset:offset + limit]

        real = self.resolve(path)
        if not real.exists():
            raise FileError(f"{path} does not exist.", 404)
        if real.is_file():
            st = real.stat()
            return [entry(real.name, to_tapis(real), False, st.st_size, st.st_mtime)]
        show_hidden = hidden or self.show_hidden
        items = []
        try:
            with os.scandir(real) as it:
                for d in it:
                    if not show_hidden and (d.name.startswith(".") or d.name in ("$RECYCLE.BIN",)):
                        continue
                    try:
                        is_dir = d.is_dir()
                        st = d.stat()
                    except OSError:
                        continue  # broken symlink or vanished file
                    items.append(entry(d.name, to_tapis(real / d.name), is_dir, st.st_size, st.st_mtime))
        except PermissionError:
            raise FileError(f"This computer does not let Smart Labeler read {path}.", 403)
        items.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
        return items[offset:offset + limit]

    def stat(self, path):
        if self._virtual_children(path) is not None:
            return entry(PurePosixPath(tapis_path(path)).name or "/", tapis_path(path), True)
        try:
            real = self.resolve(path)
        except FileError as e:
            if e.status == 403:
                raise
            return None
        if not real.exists():
            return None
        st = real.stat()
        return entry(real.name, to_tapis(real), real.is_dir(), st.st_size, st.st_mtime)

    def read_bytes(self, path):
        real = self.resolve(path)
        if not real.is_file():
            raise FileError(f"{path} is not a file.", 404 if not real.exists() else 400)
        return real.read_bytes()

    def write_bytes(self, path, data):
        real = self._writable(path)
        real.parent.mkdir(parents=True, exist_ok=True)
        tmp = real.with_name(f".{real.name}.partial")
        tmp.write_bytes(data)
        os.replace(tmp, real)

    def mkdir(self, path):
        self._writable(path).mkdir(parents=True, exist_ok=True)

    def _writable(self, path):
        """Like resolve(), for a path that may not exist yet: its nearest existing
        ancestor must resolve inside a root, so a symlinked parent cannot escape."""
        native = Path(to_native(path))
        existing = native
        while not existing.exists() and existing.parent != existing:
            existing = existing.parent
        real = Path(os.path.realpath(existing)) / native.relative_to(existing)
        if not self._allowed(real):
            raise FileError(f"{path} is outside the folders Smart Labeler may use.", 403)
        return real
