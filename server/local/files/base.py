"""The interface every local-mode file backend implements, and its errors."""

import mimetypes
import posixpath
from datetime import datetime, timezone


class FileError(Exception):
    """A file operation that failed, with the HTTP status to answer with and a
    message fit to show the user."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def tapis_path(path):
    """A path as Tapis-style clients send it ("Users/me", "/Users/me/", "") -> "/Users/me"."""
    path = (path or "").replace("\\", "/").replace("tapis://", "")
    parts = [p for p in path.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise FileError("Paths may not contain '..'.", 400)
    return "/" + "/".join(parts)


def entry(name, path, is_dir, size=0, mtime=None):
    """One item of a listing, shaped like a Tapis Files listing item."""
    return {
        "name": name,
        "path": path,
        "type": "dir" if is_dir else "file",
        "size": 0 if is_dir else int(size or 0),
        "lastModified": (datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()
                         if mtime is not None else None),
        "mimeType": None if is_dir else (mimetypes.guess_type(name)[0] or "application/octet-stream"),
    }


class FileBackend:
    """Paths are Tapis-style (see tapis_path). Every method raises FileError."""

    system = ""

    def list(self, path, offset=0, limit=1000, hidden=False):
        """Entries of a directory; a file lists as itself."""
        raise NotImplementedError

    def stat(self, path):
        """The entry for `path`, or None if it does not exist."""
        raise NotImplementedError

    def read_bytes(self, path):
        raise NotImplementedError

    def write_bytes(self, path, data):
        """Write a file, creating its directory."""
        raise NotImplementedError

    def mkdir(self, path):
        raise NotImplementedError

    def exists(self, path):
        return self.stat(path) is not None

    def local_path(self, path):
        """The path on this computer when the file is local (None over SSH)."""
        return None

    @staticmethod
    def basename(path):
        return posixpath.basename(tapis_path(path))
