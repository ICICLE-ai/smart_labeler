"""
SSH sessions to the user's clusters, one per profile, kept open and reused.

Host keys: the user's ~/.ssh/known_hosts is read (never written) together with the
app's own known_hosts. A host seen for the first time is NOT trusted silently: the
connection fails with UnknownHostKey, whose fingerprint the UI shows the user to
confirm (POST .../trust). A host whose key changed is refused outright.

Keys: the profile's key file is loaded when connecting. An encrypted key needs
unlock(profile, passphrase) first; the decrypted key is kept in memory for this run
of the app only. ssh-agent keys are used too. Logins that need a password or a
second factor (keyboard-interactive) are not supported.
"""

import base64
import hashlib
import os
import posixpath
import shlex
import threading
from pathlib import Path

import paramiko

import local.netguard as netguard
import local.settings as settings

CONNECT_TIMEOUT = 20


class SSHError(Exception):
    """`status`: 409 unknown host key, 423 key locked, 502 cannot connect/authenticate."""

    def __init__(self, message, status=502, **details):
        super().__init__(message)
        self.message = message
        self.status = status
        self.details = details


class UnknownHostKey(SSHError):
    def __init__(self, host, key):
        self.host = host
        self.key = key
        super().__init__(
            f"{host} has not been used before. Check that its fingerprint is {fingerprint(key)} "
            "(your cluster's documentation lists it) and trust it.", 409,
            unknown_host_key={"host": host, "key_type": key.get_name(), "fingerprint": fingerprint(key)})


def fingerprint(key):
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")


def _known_hosts_file():
    return settings.config_dir() / "known_hosts"


def _host_entry(hostname, port):
    return hostname if int(port) == 22 else f"[{hostname}]:{port}"


class _RefuseUnknown(paramiko.MissingHostKeyPolicy):
    def missing_host_key(self, client, hostname, key):
        raise UnknownHostKey(hostname, key)


# ── Keys ──────────────────────────────────────────────────────────────────────
_keys = {}  # profile id -> decrypted PKey, for this run only
_lock = threading.RLock()


def _load_key(path, passphrase=None):
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        raise SSHError(f"The private key file does not exist: {path}", 400)
    if hasattr(paramiko.PKey, "from_path"):  # paramiko >= 3.2 detects the key type
        attempts = [lambda: paramiko.PKey.from_path(path, passphrase=passphrase)]
    else:
        attempts = [lambda cls=cls: cls.from_private_key_file(path, password=passphrase)
                    for cls in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey)]
    last = None
    for attempt in attempts:
        try:
            return attempt()
        except paramiko.PasswordRequiredException:
            raise SSHError("This private key is protected by a passphrase. Unlock it to connect.", 423,
                           locked=True)
        except (paramiko.SSHException, ValueError, TypeError) as e:
            last = e
    if passphrase:
        raise SSHError(f"Could not unlock the key with this passphrase ({last}).", 423, locked=True)
    raise SSHError(f"Could not read the private key {path}: {last}", 400)


def unlock(profile, passphrase):
    """Decrypt the profile's key and keep it for this run of the app."""
    key = _load_key(profile["key_path"], passphrase or None)
    with _lock:
        _keys[profile["id"]] = key
        _drop(profile["id"])


def _key_for(profile):
    key_id = profile.get("key_id", profile["id"])  # a jump host uses its profile's key
    with _lock:
        if key_id in _keys:
            return _keys[key_id]
    if not profile.get("key_path"):
        return None  # ssh-agent / default keys
    key = _load_key(profile["key_path"])
    with _lock:
        _keys[key_id] = key
    return key


def is_locked(profile):
    try:
        _key_for(profile)
        return False
    except SSHError as e:
        return e.status == 423


# ── Connections ───────────────────────────────────────────────────────────────
_clients = {}  # profile id -> SSHClient


def _drop(profile_id):
    client = _clients.pop(profile_id, None)
    if client is not None:
        try:
            client.close()
        except Exception:
            pass


def _ssh_config(hostname):
    """~/.ssh/config settings for a host alias (HostName, User, Port)."""
    path = Path.home() / ".ssh" / "config"
    if not path.is_file():
        return {}
    try:
        return paramiko.SSHConfig.from_path(str(path)).lookup(hostname)
    except Exception:
        return {}


def _target(profile):
    cfg = _ssh_config(profile["hostname"])
    host = cfg.get("hostname", profile["hostname"])
    port = int(profile.get("port") or cfg.get("port") or 22)
    user = profile.get("username") or cfg.get("user")
    return host, port, user


def _new_client(policy=None):
    client = paramiko.SSHClient()
    try:
        client.load_system_host_keys()
    except (OSError, paramiko.SSHException):
        pass
    kh = _known_hosts_file()
    if kh.is_file():
        client.get_host_keys().load(str(kh))
    client.set_missing_host_key_policy(policy or _RefuseUnknown())
    return client


def _jump_sock(profile):
    """A channel through the profile's jump host (user@host[:port]), or None."""
    jump = (profile.get("jump_host") or "").strip()
    if not jump:
        return None
    user, _, hostport = jump.rpartition("@")
    jhost, _, jport = hostport.partition(":")
    jump_profile = {**profile, "id": profile["id"] + "-jump", "key_id": profile["id"], "hostname": jhost,
                    "port": int(jport or 22), "username": user or profile["username"], "jump_host": ""}
    jclient = _connect(jump_profile)
    host, port, _ = _target(profile)
    return jclient.get_transport().open_channel("direct-tcpip", (host, port), ("127.0.0.1", 0))


def _connect(profile, policy=None):
    host, port, user = _target(profile)
    key = _key_for(profile)  # a locked or unreadable key fails before any network traffic
    # The network guard lets the process reach the cluster from now on (resolved here,
    # just before connecting, so nothing is looked up for profiles that are not used).
    netguard.allow_host(host)
    if profile.get("jump_host"):
        netguard.allow_host(profile["jump_host"].rpartition("@")[2].partition(":")[0])
    client = _new_client(policy)
    try:
        client.connect(
            host, port=port, username=user, pkey=key, sock=_jump_sock(profile),
            allow_agent=True, look_for_keys=key is None, timeout=CONNECT_TIMEOUT,
            banner_timeout=CONNECT_TIMEOUT, auth_timeout=CONNECT_TIMEOUT,
        )
    except SSHError:
        raise
    except paramiko.BadHostKeyException as e:
        raise SSHError(
            f"The host key of {host} has CHANGED since it was trusted (now {fingerprint(e.key)}). "
            "This can mean the connection is being intercepted. Check with your cluster's support "
            "before connecting; if the change is expected, remove the old key from known_hosts.", 409,
            host_key_changed=True)
    except paramiko.AuthenticationException as e:
        raise SSHError(
            f"{user}@{host} refused the key ({e}). Check the user name and key; logins that need a "
            "password or a one-time code are not supported.", 502)
    except (paramiko.SSHException, OSError) as e:
        raise SSHError(f"Could not connect to {host}:{port}: {e}", 502)
    transport = client.get_transport()
    transport.set_keepalive(30)
    with _lock:
        _clients[profile["id"]] = client
    return client


def client(profile):
    """A connected SSHClient for the profile, reusing the open session."""
    with _lock:
        c = _clients.get(profile["id"])
        if c is not None and c.get_transport() is not None and c.get_transport().is_active():
            return c
        _drop(profile["id"])
        return _connect(profile)


def disconnect(profile_id):
    with _lock:
        _drop(profile_id)
        _keys.pop(profile_id, None)


def state(profile):
    with _lock:
        c = _clients.get(profile["id"])
        if c is not None and c.get_transport() is not None and c.get_transport().is_active():
            return "connected"
    return "locked" if is_locked(profile) else "disconnected"


def host_key(profile):
    """The host's key as offered now, read without logging in (for the user to confirm)."""
    host, port, _ = _target(profile)
    netguard.allow_host(host)
    sock = _jump_sock(profile)
    try:
        if sock is None:
            import socket
            sock = socket.create_connection((host, port), timeout=CONNECT_TIMEOUT)
        transport = paramiko.Transport(sock)
        try:
            transport.start_client(timeout=CONNECT_TIMEOUT)
            return transport.get_remote_server_key()
        finally:
            transport.close()
    except (paramiko.SSHException, OSError) as e:
        raise SSHError(f"Could not reach {host}:{port}: {e}", 502)


def trust(profile, expected_fingerprint):
    """Save the host's key, if it still has the fingerprint the user confirmed."""
    host, port, _ = _target(profile)
    key = host_key(profile)
    if fingerprint(key) != expected_fingerprint:
        raise SSHError("The host's key is not the one you confirmed. Try again.", 409)
    kh = _known_hosts_file()
    keys = paramiko.HostKeys()
    if kh.is_file():
        keys.load(str(kh))
    keys.add(_host_entry(host, port), key.get_name(), key)
    keys.save(str(kh))
    if os.name != "nt":
        os.chmod(kh, 0o600)


# ── Commands ──────────────────────────────────────────────────────────────────
def run(profile, command, timeout=120, stdin_data=None):
    """Run a command in a login shell; returns (exit code, stdout, stderr)."""
    c = client(profile)
    try:
        stdin, stdout, stderr = c.exec_command(f"bash -lc {shlex.quote(command)}", timeout=timeout)
        if stdin_data is not None:
            stdin.write(stdin_data)
            stdin.channel.shutdown_write()
        out = stdout.read().decode(errors="replace")
        err = stderr.read().decode(errors="replace")
        return stdout.channel.recv_exit_status(), out, err
    except (paramiko.SSHException, OSError, EOFError) as e:
        with _lock:
            _drop(profile["id"])
        raise SSHError(f"The command failed on {profile['hostname']}: {e}", 502)


def sftp(profile):
    try:
        return client(profile).open_sftp()
    except (paramiko.SSHException, OSError) as e:
        with _lock:
            _drop(profile["id"])
        raise SSHError(f"Could not open SFTP on {profile['hostname']}: {e}", 502)


_homes = {}


def home(profile):
    """The user's home directory on the cluster."""
    if profile["id"] not in _homes:
        rc, out, err = run(profile, 'printf %s "$HOME"', timeout=30)
        if rc != 0 or not out.startswith("/"):
            raise SSHError(f"Could not find your home directory on {profile['hostname']}: {err or out}")
        _homes[profile["id"]] = out.strip()
    return _homes[profile["id"]]


def base_dir(profile):
    """Where Smart Labeler keeps its job folders and uploads on the cluster."""
    scratch = (profile.get("scratch_dir") or "").strip()
    if scratch.startswith("~"):
        scratch = home(profile) + scratch[1:]
    if "$" in scratch:
        rc, out, _ = run(profile, f"printf %s {scratch}", timeout=30)  # expand $SCRATCH etc.
        scratch = out.strip() if rc == 0 else ""
    return posixpath.join(scratch or home(profile), "smart_labeler")
