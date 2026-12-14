"""A cluster's files over SFTP, for an SSH profile's system id (ssh-<id>).

Paths are absolute paths on the cluster ("/home/me/images"); what may be read is up
to the cluster's own permissions, as when browsing it in a terminal.
"""

import io
import posixpath
import stat as stat_mod

from local.files.base import FileBackend, FileError, entry, tapis_path
from local.ssh import pool, profiles


def _errno_status(e):
    code = getattr(e, "errno", None)
    return {2: 404, 13: 403}.get(code, 502)


class SFTPFiles(FileBackend):

    def __init__(self, system):
        self.system = system
        self.profile = profiles.get_by_system(system)
        if self.profile is None:
            raise FileError(f"There is no SSH profile {system!r}. Add it under Settings.", 404)

    def _sftp(self):
        try:
            return pool.sftp(self.profile)
        except pool.SSHError as e:
            raise FileError(e.message, 409 if e.status in (409, 423) else 502)

    def _run(self, fn, path):
        sftp = self._sftp()
        try:
            return fn(sftp)
        except FileNotFoundError:
            raise FileError(f"{path} does not exist on {self.profile['name']}.", 404)
        except PermissionError:
            raise FileError(f"You may not read {path} on {self.profile['name']}.", 403)
        except OSError as e:
            raise FileError(f"{path} on {self.profile['name']}: {e}", _errno_status(e))
        finally:
            sftp.close()

    def list(self, path, offset=0, limit=1000, hidden=False):
        path = tapis_path(path)

        def go(sftp):
            st = sftp.stat(path)
            if not stat_mod.S_ISDIR(st.st_mode):
                return [entry(posixpath.basename(path), path, False, st.st_size, st.st_mtime)]
            items = []
            for a in sftp.listdir_attr(path):
                if not hidden and a.filename.startswith("."):
                    continue
                full = posixpath.join(path, a.filename)
                is_dir = stat_mod.S_ISDIR(a.st_mode or 0)
                if stat_mod.S_ISLNK(a.st_mode or 0):
                    try:
                        is_dir = stat_mod.S_ISDIR(sftp.stat(full).st_mode)
                    except OSError:
                        continue
                items.append(entry(a.filename, full, is_dir, a.st_size, a.st_mtime))
            items.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
            return items[offset:offset + limit]

        return self._run(go, path)

    def stat(self, path):
        path = tapis_path(path)
        try:
            return self._run(lambda sftp: _stat_entry(sftp, path), path)
        except FileError as e:
            if e.status == 404:
                return None
            raise

    def read_bytes(self, path):
        path = tapis_path(path)

        def go(sftp):
            buf = io.BytesIO()
            sftp.getfo(path, buf)
            return buf.getvalue()

        return self._run(go, path)

    def download(self, path, dest):
        """Copy a file to this computer."""
        path = tapis_path(path)
        self._run(lambda sftp: sftp.get(path, str(dest)), path)

    def write_bytes(self, path, data):
        path = tapis_path(path)

        def go(sftp):
            _mkdirs(sftp, posixpath.dirname(path))
            tmp = posixpath.join(posixpath.dirname(path), f".{posixpath.basename(path)}.partial")
            sftp.putfo(io.BytesIO(data), tmp)
            sftp.posix_rename(tmp, path)

        self._run(go, path)

    def mkdir(self, path):
        path = tapis_path(path)
        self._run(lambda sftp: _mkdirs(sftp, path), path)


def _stat_entry(sftp, path):
    st = sftp.stat(path)
    return entry(posixpath.basename(path) or "/", path, stat_mod.S_ISDIR(st.st_mode), st.st_size, st.st_mtime)


def _mkdirs(sftp, path):
    """mkdir -p over SFTP."""
    parts = [p for p in path.split("/") if p]
    current = "/"
    for part in parts:
        current = posixpath.join(current, part)
        try:
            sftp.stat(current)
        except FileNotFoundError:
            sftp.mkdir(current)
