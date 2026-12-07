"""
Secrets in local mode (the Hugging Face token), in place of the Tapis vault.

Kept in the operating system's keychain through `keyring` when one is available
(macOS Keychain, Windows Credential Manager, Secret Service on Linux desktops), and
otherwise in a file only the user can read under the config directory. Secrets
never leave this computer except where the user explicitly opts in (an SSH profile's
"send Hugging Face token").
"""

import json
import threading

import local.settings as settings

SERVICE = "smart-labeler"
_lock = threading.Lock()


def _keyring():
    """The OS keychain, or None when there is none (headless Linux) or it is the
    null backend (PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring, used by tests)."""
    try:
        import keyring
        from keyring.backends import fail, null
        if isinstance(keyring.get_keyring(), (fail.Keyring, null.Keyring)):
            return None
        return keyring
    except Exception:
        return None


def _file():
    return settings.config_dir() / "secrets.json"


def _read_file():
    try:
        with open(_file(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get(name):
    kr = _keyring()
    if kr is not None:
        try:
            value = kr.get_password(SERVICE, name)
            if value is not None:
                return value
        except Exception:
            pass
    return _read_file().get(name)


def set(name, value):  # noqa: A001 - mirrors keyring's API
    kr = _keyring()
    if kr is not None:
        try:
            kr.set_password(SERVICE, name, value)
            _delete_from_file(name)
            return
        except Exception:
            pass
    with _lock:
        data = _read_file()
        data[name] = value
        settings.write_private(_file(), json.dumps(data))


def delete(name):
    kr = _keyring()
    if kr is not None:
        try:
            kr.delete_password(SERVICE, name)
        except Exception:
            pass
    _delete_from_file(name)


def _delete_from_file(name):
    with _lock:
        data = _read_file()
        if name in data:
            data.pop(name)
            settings.write_private(_file(), json.dumps(data))


# The vault routes store {"HF_TOKEN": ...} under the secret name "hftoken".
def hf_token():
    return get("hftoken")
