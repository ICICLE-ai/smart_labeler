"""Bind job inputs into the container instead of having Tapis copy them.

A job's fileInputs make Tapis COPY every input into the job's exec dir before
the job can start; for an image directory that is often most of the job's wall
time, even when the data already sits on the filesystem the job runs on. So
before submission, each fileInput whose source is on the exec system's own
filesystem is dropped from fileInputs and handed to the container as a
read-only `--bind <host path>:<container path>:ro` instead. Only inputs on a
different filesystem are still staged.

Ported from workflow-orchestrator's engine/bind_inputs.py, with two differences:

- No mount points. The reference creates the bind destination in the exec dir
  through the Files API, which needs the exec dir before Tapis assigns a job
  UUID. ProtoRCD binds each input at its own top-level container dir (/images,
  /coco, ...), which Apptainer creates itself, and the jobs don't set an exec
  dir. An input whose destination would need a mount point (inside another
  bind's destination, or under the container's cwd) is staged as before.
- The job's own `--bind $PWD/<targetPath>:...` is removed for a bound input:
  with nothing staged there, Apptainer would refuse the missing source. If the
  APP binds it, the input is staged.

An input the app definition also declares is staged too: Tapis merges the app's
declaration back in and stages it whatever the job sends.

Anything this can't verify (a non-Singularity app, a rootDir with macros, a
path --bind can't express, a missing source, a Tapis error) leaves that input
staged exactly as before: binding is an optimization, never a reason for a job
to fail.
"""
import copy

import requests

from utils import TAPIS_BASE_URL

# Systems that mount the same filesystems (/fs/ess, /fs/scratch), so a path on
# one is reachable as-is from a job on another.
_SHARED_FS_GROUPS = [{"pitzer-tapis", "cardinal-tapis", "ascend-tapis"}]

_BIND_FLAGS = ("--bind", "-B")

# System and app definitions are shared and rarely change; cache per process.
_root_dir_cache = {}
_app_cache = {}


def same_filesystem(a, b):
    return a == b or any(a in g and b in g for g in _SHARED_FS_GROUPS)


def split_tapis_url(url):
    """("system", "/path") for a tapis:// URL, else (None, None)."""
    if not url.startswith("tapis://"):
        return None, None
    sys_id, _, path = url[len("tapis://"):].partition("/")
    return sys_id, "/" + path


def _bind_specs(arg):
    """(index of the spec token, spec) for each --bind/-B in one containerArgs string."""
    tokens = arg.split()
    specs = []
    for i, tok in enumerate(tokens):
        if tok in _BIND_FLAGS and i + 1 < len(tokens):
            specs.append((i + 1, tokens[i + 1]))
        elif tok.startswith("--bind="):
            specs.append((i, tok[len("--bind="):]))
    return tokens, specs


def _split_pair(pair):
    parts = pair.replace("${PWD}", "$PWD").split(":")
    src = parts[0].rstrip("/") or "/"
    dst = (parts[1] if len(parts) > 1 else parts[0]).rstrip("/") or "/"
    return src, dst


def _arg_text(item):
    return item.get("arg", "") if isinstance(item, dict) else str(item)


def parse_binds(container_args):
    """(source, destination) pairs from every --bind/-B in a containerArgs list,
    in either `--bind a:b,c:d` or `--bind=a:b` form. ${PWD} is normalized to $PWD."""
    pairs = []
    for item in container_args or []:
        for _, spec in _bind_specs(_arg_text(item))[1]:
            pairs.extend(_split_pair(p) for p in spec.split(","))
    return pairs


def container_path(target_path, binds):
    """Where the container sees <exec dir>/<target_path>: mapped through the
    longest $PWD bind covering it, else $PWD/<target_path> (the cwd mount)."""
    staged = "$PWD/" + target_path.strip("/")
    best = None
    for src, dst in binds:
        if not src.startswith("$PWD"):
            continue
        if staged == src or staged.startswith(src + "/"):
            if best is None or len(src) > len(best[0]):
                best = (src, dst)
    if best is None:
        return staged
    src, dst = best
    return dst.rstrip("/") + staged[len(src):]


def _covers(src, staged):
    """Whether bind source `src` is the staged input or inside it."""
    return src == staged or src.startswith(staged + "/")


def drop_binds(container_args, staged):
    """containerArgs without the bind pairs whose source is a staged input path
    (or inside one); a --bind left with no pairs, and an arg left empty, go too."""
    result = []
    for item in container_args:
        tokens, specs = _bind_specs(_arg_text(item))
        if not specs:
            result.append(item)
            continue
        drop = set()
        for index, spec in specs:
            kept = [p for p in spec.split(",") if not any(_covers(_split_pair(p)[0], s) for s in staged)]
            if kept:
                prefix = "--bind=" if tokens[index].startswith("--bind=") else ""
                tokens[index] = prefix + ",".join(kept)
            else:
                drop.add(index)
                if not tokens[index].startswith("--bind="):
                    drop.add(index - 1)
        arg = " ".join(t for i, t in enumerate(tokens) if i not in drop)
        if arg:
            result.append({**item, "arg": arg} if isinstance(item, dict) else arg)
    return result


def _get_result(path, token, params=None):
    try:
        r = requests.get(f"{TAPIS_BASE_URL}{path}", params=params,
                         headers={"X-Tapis-Token": token}, timeout=30)
    except requests.exceptions.RequestException as e:
        print(f"[bind_inputs] GET {path} failed: {e}")
        return None
    if r.status_code != 200:
        print(f"[bind_inputs] GET {path} -> HTTP {r.status_code}")
        return None
    return r.json().get("result")


def _root_dir(sys_id, token):
    """The system's rootDir (Tapis paths are relative to it), or None when it
    can't be read or isn't a plain absolute path (e.g. a ${HOST_EVAL(...)} macro)."""
    if sys_id not in _root_dir_cache:
        result = _get_result(f"/v3/systems/{sys_id}", token, {"select": "rootDir"})
        if result is None:
            return None
        _root_dir_cache[sys_id] = result.get("rootDir") or "/"
    root = _root_dir_cache[sys_id]
    if not root.startswith("/") or "$" in root:
        return None
    return root.rstrip("/")


def _app_def(app_id, version, token):
    key = (app_id, version)
    if key not in _app_cache:
        result = _get_result(f"/v3/apps/{app_id}/{version}", token)
        if result is None:
            return None
        _app_cache[key] = result
    return _app_cache[key]


def _exists(sys_id, path, token):
    return _get_result(f"/v3/files/ops/{sys_id}{path}", token, {"limit": 1}) is not None


def _bindable_host_path(path):
    # --bind splits on ',' and ':'; whitespace would split the containerArgs string.
    return not any(c in path for c in ",: \t\n")


def localize_file_inputs(data, token):
    """Return the job `data` with same-filesystem fileInputs turned into read-only
    container binds (see the module docstring); `data` itself is not changed."""
    if not data.get("fileInputs"):
        return data
    try:
        return _localize(copy.deepcopy(data), token)
    except Exception as e:
        print(f"[bind_inputs] {type(e).__name__}: {e} - staging every input as before")
        return data


def _localize(data, token):
    exec_system = data.get("execSystemId") or ""
    candidates = []
    for fi in data["fileInputs"]:
        if not isinstance(fi, dict) or not fi.get("targetPath"):
            continue
        sys_id, path = split_tapis_url(fi.get("sourceUrl") or "")
        if sys_id and same_filesystem(sys_id, exec_system):
            candidates.append((fi, sys_id, path))
    if not candidates:
        return data

    app = _app_def(data.get("appId", ""), data.get("appVersion", ""), token)
    if not app or str(app.get("runtime", "")).upper() != "SINGULARITY":
        print(f"[bind_inputs] app runtime is {(app or {}).get('runtime')!r}, not SINGULARITY - staging inputs")
        return data
    app_attrs = app.get("jobAttributes") or {}
    app_params = app_attrs.get("parameterSet") or {}
    app_inputs = {i.get("name"): i for i in app_attrs.get("fileInputs") or []}
    app_binds = parse_binds(app_params.get("containerArgs"))
    parameter_set = data.setdefault("parameterSet", {})
    binds = app_binds + parse_binds(parameter_set.get("containerArgs"))
    dests = {dst for _, dst in binds if dst != "/"}

    bound = []
    for fi, sys_id, path in candidates:
        name = fi.get("name")
        if name in app_inputs:
            print(f"[bind_inputs] '{name}': declared by the app too, so Tapis stages it - staging")
            continue
        target = fi["targetPath"].strip("/")
        staged = "$PWD/" + target
        if any(_covers(src, staged) for src, _ in app_binds):
            print(f"[bind_inputs] '{name}': the app binds {staged} - staging")
            continue
        dest = container_path(target, binds)
        if dest.startswith("$PWD") or any(dest.startswith(d + "/") for d in dests):
            print(f"[bind_inputs] '{name}': {dest} would need a mount point inside another bind - staging")
            continue
        root = _root_dir(sys_id, token)
        if root is None:
            print(f"[bind_inputs] '{name}': rootDir of {sys_id} unknown or not a plain path - staging")
            continue
        host_src = f"{root}{path}".rstrip("/") or "/"
        if not _bindable_host_path(host_src):
            print(f"[bind_inputs] '{name}': {host_src!r} can't be expressed in --bind - staging")
            continue
        if not _exists(sys_id, path, token):
            print(f"[bind_inputs] '{name}': {fi['sourceUrl']} not found - staging (Tapis will report it)")
            continue
        bound.append((fi, host_src, staged, dest))

    if not bound:
        return data

    bound_ids = {id(fi) for fi, _, _, _ in bound}
    data["fileInputs"] = [fi for fi in data["fileInputs"] if id(fi) not in bound_ids]
    container_args = drop_binds(parameter_set.get("containerArgs") or [], [s for _, _, s, _ in bound])
    env_vars = parameter_set.setdefault("envVariables", [])
    # Tapis rejects a key set twice: by the job, the app, or another input.
    env_keys = {e.get("key") for e in env_vars + (app_params.get("envVariables") or []) if isinstance(e, dict)}
    env_keys |= {fi.get("envKey") for fi in data["fileInputs"] if isinstance(fi, dict)}
    env_keys |= {i.get("envKey") for i in app_inputs.values()}
    for fi, host_src, _, dest in bound:
        arg = f"--bind {host_src}:{dest}:ro"
        container_args.append({"name": f"bind-{fi.get('name')}", "arg": arg})
        # A staged input's envKey hands the program its path; a bound one has
        # no staging to set it, so set it to where the bind puts the input.
        if fi.get("envKey") and fi["envKey"] not in env_keys:
            env_vars.append({"key": fi["envKey"], "value": dest})
        print(f"[bind_inputs] '{fi.get('name')}': {fi['sourceUrl']} -> {arg}")
    parameter_set["containerArgs"] = container_args
    if not env_vars:
        parameter_set.pop("envVariables", None)
    return data
