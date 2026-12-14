"""Which file backend serves a system id."""

import local.settings as settings
from local.files.base import FileError


def is_local_system(system):
    return system == settings.LOCAL_SYSTEM


def is_ssh_system(system):
    return bool(system) and system.startswith(settings.SSH_SYSTEM_PREFIX)


def handles(system):
    """True when local mode serves this system itself (rather than Tapis)."""
    return is_local_system(system) or is_ssh_system(system)


def files_for(system):
    if is_local_system(system):
        from local.files.local_fs import LocalFS
        return LocalFS()
    if is_ssh_system(system):
        from local.files.sftp import SFTPFiles
        return SFTPFiles(system)
    raise FileError(f"Unknown system {system!r}. Use 'This computer' or one of your SSH profiles.", 400)
