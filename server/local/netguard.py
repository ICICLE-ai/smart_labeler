"""
Refuse network connections that would leave this computer.

Local mode promises that nothing goes to an online service. The code paths that
call Tapis, PATRA and the hosted triage service are switched off, and this guard
makes sure nothing was missed: an audit hook sees every socket connection the
process makes (requests, urllib, paramiko alike) and raises for any destination
other than loopback or the host of a configured SSH profile.

The same hook goes into the job environments (as sitecustomize.py, see
jobs_setup.py) when offline mode is on.
"""

import ipaddress
import socket
import sys
import threading

_allowed_hosts = set()
_allowed_ips = set()
_installed = False
_lock = threading.Lock()
_blocked = []  # (host, port) attempts, for tests and `smart-labeler doctor`


class OutboundBlocked(PermissionError):
    pass


def _is_loopback(host):
    if host in ("localhost", "localhost.localdomain"):
        return True
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def allow_host(host):
    """Permit connections to `host` (an SSH profile's host name or jump host)."""
    if not host:
        return
    with _lock:
        _allowed_hosts.add(host.lower())
    try:
        for info in socket.getaddrinfo(host, None):
            with _lock:
                _allowed_ips.add(info[4][0])
    except OSError:
        pass  # resolved again when the connection is made


def allowed(host):
    if host is None:
        return True
    host = str(host).lower()
    with _lock:
        return _is_loopback(host) or host in _allowed_hosts or host in _allowed_ips


def blocked_attempts():
    return list(_blocked)


def _hook(event, args):
    if event == "socket.connect":
        sock, address = args
        if sock.family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, tuple):
            return  # Unix sockets and the like
        host = address[0]
    elif event == "socket.getaddrinfo":
        host = args[0]
        if isinstance(host, bytes):
            host = host.decode(errors="replace")
    else:
        return
    if not allowed(host):
        port = args[1][1] if event == "socket.connect" else args[1]
        _blocked.append((host, port))
        raise OutboundBlocked(
            f"Blocked a network connection to {host}: Smart Labeler Local does not contact online services. "
            "(SSH profiles' hosts are allowed.)")


def install(extra_hosts=()):
    """Install the guard once for this process; audit hooks cannot be removed."""
    global _installed
    for host in extra_hosts:
        allow_host(host)
    with _lock:
        if _installed:
            return
        _installed = True
    sys.addaudithook(_hook)


def sitecustomize_source():
    """A standalone copy of the guard for the job environments (loopback only)."""
    return '''\
# Installed by smart-labeler setup-jobs. Blocks network access from job processes
# when SMART_LABELER_OFFLINE=1, so no model or code is fetched from the internet.
import os, sys
if os.environ.get("SMART_LABELER_OFFLINE") == "1":
    import ipaddress, socket
    def _loop(h):
        if h in ("localhost", None):
            return True
        try:
            return ipaddress.ip_address(str(h).split("%", 1)[0]).is_loopback
        except ValueError:
            return False
    def _hook(event, args):
        if event == "socket.connect":
            sock, addr = args
            if sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(addr, tuple) and not _loop(addr[0]):
                raise PermissionError(f"Offline mode: blocked a connection to {addr[0]}")
        elif event == "socket.getaddrinfo":
            h = args[0].decode() if isinstance(args[0], bytes) else args[0]
            if not _loop(h):
                raise PermissionError(f"Offline mode: blocked a lookup of {h}")
    sys.addaudithook(_hook)
'''
