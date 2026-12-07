"""
/local/ssh-profiles routes: add, edit, test and unlock the user's cluster connections.

    GET    /local/ssh-profiles                 list (with connection state)
    POST   /local/ssh-profiles                 create
    PUT    /local/ssh-profiles/<id>            edit
    DELETE /local/ssh-profiles/<id>            delete (and disconnect)
    POST   /local/ssh-profiles/<id>/test       connect and run `sinfo`; 409 + fingerprint for an unknown host
    POST   /local/ssh-profiles/<id>/trust      {"fingerprint"}: trust the host key the user confirmed
    POST   /local/ssh-profiles/<id>/unlock     {"passphrase"}: decrypt the key for this run of the app
    POST   /local/ssh-profiles/<id>/disconnect forget the session and the unlocked key
"""

import os
import re
from typing import Optional

from flask import Blueprint, abort, jsonify, request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from local.ssh import pool, profiles
from schemas import ProtoRCDClusterSettings

bp = Blueprint("local_ssh", __name__, url_prefix="/local/ssh-profiles")


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    username: str = Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")
    hostname: str = Field(pattern=r"^[A-Za-z0-9.-]{1,253}$")
    port: int = Field(22, ge=1, le=65535)
    key_path: str = Field("", description="Private key file on this computer; empty to use ssh-agent")
    jump_host: str = Field("", pattern=r"^([A-Za-z0-9._-]+@)?[A-Za-z0-9.-]+(:\d{1,5})?$|^$")
    scratch_dir: str = Field("", pattern=r"^[A-Za-z0-9_./~${}-]*$",
                             description="Where uploads and job folders go on the cluster; default $HOME")
    default_mode: str = Field("batch", pattern=r"^(batch|interactive)$")
    cluster: ProtoRCDClusterSettings = Field(default_factory=ProtoRCDClusterSettings)
    send_hf_token: bool = False

    model_config = ConfigDict(extra="ignore")

    @field_validator("key_path")
    @classmethod
    def _key(cls, v):
        v = os.path.expanduser(v.strip())
        if v and not os.path.isfile(v):
            raise ValueError(f"No such key file on this computer: {v}")
        return v


def _body(partial=False):
    data = request.get_json(silent=True) or {}
    if partial:
        current = profiles.get(request.view_args["profile_id"])
        data = {**{k: current[k] for k in profiles.FIELDS}, **data}
    try:
        return ProfileIn.model_validate(data).model_dump()
    except ValidationError as e:
        abort(400, description="; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()))


def _profile(profile_id):
    if not re.fullmatch(r"[a-z0-9]{4,32}", profile_id):
        abort(404, description="No such SSH profile.")
    profile = profiles.get(profile_id)
    if profile is None:
        abort(404, description="No such SSH profile.")
    return profile


def _ssh_error(e):
    return jsonify({"status": "error", "message": e.message, "description": e.message, **e.details}), e.status


@bp.errorhandler(pool.SSHError)
def _handle(e):
    return _ssh_error(e)


@bp.get("")
def list_profiles():
    return jsonify([profiles.public(p) for p in profiles.list_all()])


@bp.post("")
def create_profile():
    profile = profiles.create(_body())
    return jsonify(profiles.public(profile)), 201


@bp.put("/<profile_id>")
def update_profile(profile_id):
    _profile(profile_id)
    profile = profiles.update(profile_id, _body(partial=True))
    pool.disconnect(profile_id)
    return jsonify(profiles.public(profile))


@bp.delete("/<profile_id>")
def delete_profile(profile_id):
    _profile(profile_id)
    pool.disconnect(profile_id)
    profiles.delete(profile_id)
    return jsonify({"message": "Profile deleted."})


@bp.post("/<profile_id>/test")
def test_profile(profile_id):
    profile = _profile(profile_id)
    rc, out, err = pool.run(profile, "hostname; command -v sbatch >/dev/null && echo slurm=yes || echo slurm=no; "
                                     "command -v apptainer singularity | head -1; command -v tmux || true",
                            timeout=60)
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    return jsonify({
        "ok": rc == 0,
        "host": lines[0] if lines else "",
        "slurm": "slurm=yes" in lines,
        "container_runtime": next((l for l in lines if l.endswith(("apptainer", "singularity"))), None),
        "tmux": any(l.endswith("/tmux") for l in lines),
        "home": pool.home(profile),
        "error": err.strip()[-500:] if rc else None,
    })


@bp.post("/<profile_id>/host-key")
def get_host_key(profile_id):
    profile = _profile(profile_id)
    key = pool.host_key(profile)
    return jsonify({"host": profile["hostname"], "key_type": key.get_name(), "fingerprint": pool.fingerprint(key)})


@bp.post("/<profile_id>/trust")
def trust_profile(profile_id):
    profile = _profile(profile_id)
    fingerprint = (request.get_json(silent=True) or {}).get("fingerprint", "")
    if not fingerprint.startswith("SHA256:"):
        abort(400, description="Send the SHA256 fingerprint you confirmed.")
    pool.trust(profile, fingerprint)
    return jsonify({"message": f"{profile['hostname']} is now trusted."})


@bp.post("/<profile_id>/unlock")
def unlock_profile(profile_id):
    profile = _profile(profile_id)
    passphrase: Optional[str] = (request.get_json(silent=True) or {}).get("passphrase")
    pool.unlock(profile, passphrase)
    return jsonify(profiles.public(profile))


@bp.post("/<profile_id>/disconnect")
def disconnect_profile(profile_id):
    profile = _profile(profile_id)
    pool.disconnect(profile_id)
    return jsonify(profiles.public(profile))
