"""
ProtoRCD stages on an HPC cluster, submitted to Slurm over SSH.

The job script is the same one "Run it yourself" gives users (protorcd_scripts.render):
it pulls the stage's container image on the cluster and runs it with Apptainer or
Singularity. This executor writes it into a job folder on the cluster and either

- batch: submits it with `sbatch`, then polls `squeue`/`sacct`; or
- interactive: runs it (it calls `srun --pty` itself) inside a tmux session on the
  login node, so it survives the app being closed; without tmux, over an SSH channel
  that this app keeps open (the job stops if the connection drops).

Data can already be on the cluster (system = the profile) or on this computer
(system = local): then the images and input files are uploaded first (STAGING_INPUTS)
and the outputs are copied back into the local output folder when the job finishes
(ARCHIVING), so triage runs on this computer either way.

Launching (upload + submit) runs in a worker thread per job; the monitor polls Slurm
every `tick_seconds` with one squeue call per profile.
"""

import hashlib
import json
import os
import posixpath
import re
import shlex
import tarfile
import threading
import time
from pathlib import Path

import local.settings as settings
import local.secret_store as secret_store
import protorcd_scripts
from local.files.base import FileError
from local.files.local_fs import LocalFS
from local.jobs import store
from local.jobs.base import Executor, JobError, tail_file
from local.ssh import pool, profiles
from schemas import ProtoRCDClusterSettings

# Slurm job states -> statuses the client knows.
_SLURM_STATES = {
    "PENDING": store.QUEUED, "CONFIGURING": store.QUEUED, "REQUEUED": store.QUEUED,
    "RESIZING": store.QUEUED, "SUSPENDED": store.QUEUED,
    "RUNNING": store.RUNNING, "COMPLETING": store.RUNNING, "STAGE_OUT": store.RUNNING,
    "COMPLETED": store.FINISHED,
    "CANCELLED": store.CANCELLED,
    "FAILED": store.FAILED, "TIMEOUT": store.FAILED, "OUT_OF_MEMORY": store.FAILED, "NODE_FAIL": store.FAILED,
    "PREEMPTED": store.FAILED, "BOOT_FAIL": store.FAILED, "DEADLINE": store.FAILED,
}
_LAUNCHING = (store.PENDING, store.STAGING_INPUTS, store.SUBMITTING_JOB)
_EXIT_MARK = "__SMART_LABELER_EXIT__:"


def slurm_status(state):
    """'CANCELLED by 123' -> CANCELLED; unknown states count as running."""
    return _SLURM_STATES.get((state or "").split()[0].rstrip("+"), store.RUNNING)


def parse_sbatch(out):
    """Job id from `sbatch --parsable` ("12345" or "12345;cluster")."""
    m = re.match(r"\s*(\d+)", out or "")
    return m.group(1) if m else None


def parse_srun_job_id(text):
    """Slurm job id from an interactive run's console output."""
    for pattern in (r"srun: job (\d+)", r"Slurm job (\d+)", r"salloc: Granted job allocation (\d+)"):
        m = re.search(pattern, text or "")
        if m:
            return m.group(1)
    return None


def _q(value):
    return shlex.quote(str(value))


class SSHSlurmExecutor(Executor):
    name = "ssh"
    tick_seconds = 30.0

    def __init__(self):
        self._workers = {}   # job id -> launching thread
        self._channels = {}  # job id -> paramiko channel of an interactive run without tmux
        self._cancel = set()
        self._lock = threading.Lock()

    # ── Submit ────────────────────────────────────────────────────────────────
    def submit(self, job_id, stage, pipeline, body):
        profile = profiles.get_by_system(body["run_on"])
        if profile is None:
            raise JobError(f"There is no SSH profile {body['run_on']!r}. Add it under Settings.", 404)
        upload = body["system"] == settings.LOCAL_SYSTEM
        mode = (body.get("execution") or {}).get("mode") or profile["default_mode"] or "batch"
        cluster = (body.get("execution") or {}).get("cluster") or profile["cluster"] or {}
        try:
            cluster = ProtoRCDClusterSettings.model_validate(cluster).model_dump()
        except Exception as e:
            raise JobError(f"The cluster settings are not valid: {e}", 400)

        extra = {"mode": mode, "upload": upload, "cluster": cluster, "profile": profile["id"]}
        if upload:
            extra["local"] = self._check_local_inputs(stage, body)
        try:
            pool.client(profile)  # fail now (locked key, unknown host) rather than in the background
        except pool.SSHError as e:
            raise JobError(e.message, e.status)

        workdir = settings.jobs_dir() / job_id
        workdir.mkdir(parents=True, exist_ok=True)
        job = store.create(
            job_id, pipeline=pipeline, stage=stage, executor=self.name, system=body["system"],
            run_on=body["run_on"], status=store.PENDING, message=f"Connecting to {profile['name']}",
            workdir=str(workdir), log_path=str(workdir / "job.log"),
            output_dir=extra["local"]["output_dir"] if upload else body["outputDir"],
            config=body, extra=extra,
        )
        self._launch_async(job)
        return job

    def _check_local_inputs(self, stage, body):
        """Local paths of the inputs to upload, checked now so mistakes show at once."""
        fs = LocalFS()

        def real(path, what, kind):
            try:
                p = fs.resolve(path)
            except FileError as e:
                raise JobError(f"{what}: {e.message}", e.status)
            if kind == "dir" and not p.is_dir() or kind == "file" and not p.is_file():
                raise JobError(f"{what} does not exist on this computer: {path}", 400)
            return str(p)

        out = {"images": real(body["imageDir"], "Image folder", "dir")}
        if stage == "detect" and body.get("config_path"):
            out["config"] = real(body["config_path"], "Detector config", "file")
        if stage == "embed":
            out["coco"] = real(body["cocoPath"], "Proposals file", "file")
            if body.get("dinov3_weights"):
                out["weights"] = real(body["dinov3_weights"], "DINOv3 weights", "file")
        try:
            output = fs._writable(body["outputDir"])
            output.mkdir(parents=True, exist_ok=True)
        except (FileError, OSError) as e:
            raise JobError(f"Output folder: {getattr(e, 'message', e)}", 400)
        out["output_dir"] = str(output)
        return out

    # ── Launch (worker thread) ────────────────────────────────────────────────
    def _launch_async(self, job):
        with self._lock:
            worker = self._workers.get(job["id"])
            if worker and worker.is_alive():
                return
            worker = threading.Thread(target=self._launch, args=(job["id"],), daemon=True,
                                      name=f"launch-{job['id'][:10]}")
            self._workers[job["id"]] = worker
        worker.start()

    def _log(self, job, text):
        with open(job["log_path"], "a", encoding="utf-8") as f:
            f.write(f"[smart-labeler {time.strftime('%H:%M:%S')}] {text}\n")

    def _cancelled(self, job_id):
        with self._lock:
            return job_id in self._cancel

    def _launch(self, job_id):
        job = store.get(job_id)
        try:
            self._do_launch(job)
        except (JobError, pool.SSHError, FileError) as e:
            self._log(job, f"ERROR: {e.message}")
            self.fail(job, e.message)
        except Exception as e:  # anything else is a bug, but the job must not hang in PENDING
            self._log(job, f"ERROR: {e!r}")
            self.fail(job, f"Could not start the job on the cluster: {e}")
        finally:
            with self._lock:
                self._workers.pop(job_id, None)

    def _do_launch(self, job):
        extra = job["extra"]
        profile = profiles.get(extra["profile"])
        if profile is None:
            raise JobError("The SSH profile of this job was deleted.")
        body = dict(job["config"])
        remote_dir = extra.get("remote_dir") or posixpath.join(pool.base_dir(profile), "jobs", job["id"])
        store.update_extra(job["id"], remote_dir=remote_dir)
        self._log(job, f"Job folder on {profile['name']}: {remote_dir}")
        rc, _, err = pool.run(profile, f"mkdir -p {_q(remote_dir)}")
        if rc != 0:
            raise JobError(f"Could not create {remote_dir} on {profile['name']}: {err.strip()}")

        if extra["upload"]:
            store.update(job["id"], status=store.STAGING_INPUTS, message="Uploading inputs")
            body = self._upload_inputs(job, profile, body, remote_dir)
            store.update_extra(job["id"], remote_body=body)
        if self._cancelled(job["id"]):
            return

        store.update(job["id"], status=store.SUBMITTING_JOB, message="Submitting to Slurm")
        script_name = f"protorcd-{job['stage']}.{'sbatch' if extra['mode'] == 'batch' else 'sh'}"
        script = protorcd_scripts.render(job["stage"], body, extra["cluster"], root="",
                                         pipeline_id=job["pipeline"], mode=extra["mode"], script_id=job["id"])
        _write_remote(profile, posixpath.join(remote_dir, script_name), script.encode(), mode=0o700)
        self._log(job, f"Wrote {script_name}")
        token = secret_store.hf_token() if profile["send_hf_token"] else None

        if extra["mode"] == "batch":
            # The token goes through stdin, so it is never in a file or a command line.
            prefix = 'IFS= read -r HF_TOKEN && export HF_TOKEN && ' if token else ""
            rc, out, err = pool.run(profile, f"cd {_q(remote_dir)} && {prefix}sbatch --parsable {script_name}",
                                    stdin_data=(token + "\n") if token else None)
            slurm_id = parse_sbatch(out)
            if rc != 0 or not slurm_id:
                raise JobError(f"sbatch refused the job: {(err or out).strip()[-500:]}")
            self._log(job, f"Submitted Slurm job {slurm_id}")
            store.update(job["id"], status=store.QUEUED, remote_job_id=slurm_id, started=store.now(),
                         message=f"Slurm job {slurm_id} queued on {profile['name']}")
            store.update_extra(job["id"], remote_log=posixpath.join(remote_dir, f"protorcd-{job['stage']}-{slurm_id}.log"))
            return
        self._start_interactive(job, profile, remote_dir, script_name, token)

    def _start_interactive(self, job, profile, remote_dir, script_name, token):
        console = posixpath.join(remote_dir, "console.log")
        if token:
            _write_remote(profile, posixpath.join(remote_dir, ".hf_token"), token.encode(), mode=0o600)
        token_setup = 'export HF_TOKEN="$(cat .hf_token)"; rm -f .hf_token; ' if token else ""
        run = f"{token_setup}bash {script_name}; echo {_EXIT_MARK}$?"
        rc, out, _ = pool.run(profile, "command -v tmux", timeout=30)
        if rc == 0 and out.strip():
            session = f"sl-{job['id'][2:14]}"
            cmd = (f"cd {_q(remote_dir)} && tmux new-session -d -s {session} -x 220 -y 50 && "
                   f"tmux pipe-pane -t {session} -o {_q('cat >> ' + console)} && "
                   f"tmux send-keys -t {session} {_q(f'cd {_q(remote_dir)} && {run}; exit')} Enter")
            rc, out, err = pool.run(profile, cmd, timeout=60)
            if rc != 0:
                raise JobError(f"Could not start the interactive session: {(err or out).strip()[-500:]}")
            self._log(job, f"Started in tmux session {session} on the login node")
            store.update_extra(job["id"], tmux=session, remote_log=console)
        else:
            self._log(job, "tmux is not available; running over this app's SSH connection "
                           "(the job stops if the connection drops)")
            self._run_over_channel(job, profile, remote_dir, run, console)
        store.update(job["id"], status=store.QUEUED, started=store.now(),
                     message=f"Waiting for a node on {profile['name']} (interactive)")

    def _run_over_channel(self, job, profile, remote_dir, run, console):
        chan = pool.client(profile).get_transport().open_session()
        chan.get_pty(width=220, height=50)
        chan.exec_command(f"cd {_q(remote_dir)} && bash -lc {_q(run)} 2>&1 | tee -a {_q(console)}")
        with self._lock:
            self._channels[job["id"]] = chan
        store.update_extra(job["id"], remote_log=console)

        def drain():
            while not chan.exit_status_ready() or chan.recv_ready():
                if chan.recv_ready():
                    chan.recv(65536)  # the output is in console.log; just keep the pipe moving
                else:
                    time.sleep(0.5)

        threading.Thread(target=drain, daemon=True, name=f"chan-{job['id'][:10]}").start()

    # ── Upload ────────────────────────────────────────────────────────────────
    def _upload_inputs(self, job, profile, body, remote_dir):
        local = job["extra"]["local"]
        base = pool.base_dir(profile)
        images_remote = posixpath.join(base, "data", hashlib.sha1(local["images"].encode()).hexdigest()[:16],
                                       "images")
        self._log(job, f"Uploading images from {local['images']} to {images_remote}")
        sync_dir(profile, local["images"], images_remote,
                 progress=lambda done, total: store.update(job["id"], message=f"Uploading images: {done}/{total}"),
                 cancelled=lambda: self._cancelled(job["id"]))
        body = {**body, "imageDir": images_remote, "outputDir": posixpath.join(remote_dir, "output")}
        inputs = posixpath.join(remote_dir, "inputs")
        for key, field in (("config", "config_path"), ("coco", "cocoPath")):
            if key in local:
                dest = posixpath.join(inputs, os.path.basename(local[key]))
                self._log(job, f"Uploading {local[key]}")
                _put_file(profile, local[key], dest)
                body[field] = dest
        if "weights" in local:
            st = os.stat(local["weights"])
            key = hashlib.sha1(f"{local['weights']}:{st.st_size}:{st.st_mtime}".encode()).hexdigest()[:16]
            dest = posixpath.join(base, "data", "weights", key, os.path.basename(local["weights"]))
            if not _remote_size_is(profile, dest, st.st_size):
                self._log(job, f"Uploading DINOv3 weights ({st.st_size >> 20} MB)")
                _put_file(profile, local["weights"], dest)
            body["dinov3_weights"] = dest
        return body

    # ── Monitor ───────────────────────────────────────────────────────────────
    def tick(self, jobs):
        by_profile = {}
        for job in jobs:
            if job["status"] in _LAUNCHING:
                with self._lock:
                    launching = job["id"] in self._workers
                if not launching:  # the app restarted while launching: carry on
                    self._launch_async(job)
                continue
            if job["status"] == store.ARCHIVING:
                self._finish(job)
                continue
            by_profile.setdefault(job["extra"]["profile"], []).append(job)
        for profile_id, group in by_profile.items():
            profile = profiles.get(profile_id)
            if profile is None:
                for job in group:
                    self.fail(job, "The SSH profile of this job was deleted.")
                continue
            if pool.state(profile) == "locked":
                continue  # wait until the user unlocks the key
            try:
                self._poll(profile, group)
            except pool.SSHError as e:
                print(f"[jobs] could not poll {profile['name']}: {e.message}")

    def _poll(self, profile, jobs):
        batch = [j for j in jobs if j["extra"]["mode"] == "batch" and j["remote_job_id"]]
        if batch:
            ids = ",".join(j["remote_job_id"] for j in batch)
            rc, out, _ = pool.run(profile, f"squeue -h -j {ids} -o '%i %T' 2>/dev/null || true", timeout=60)
            queued = dict(line.split()[:2] for line in out.splitlines() if len(line.split()) >= 2)
            for job in batch:
                state = queued.get(job["remote_job_id"])
                if state is None:
                    state = self._sacct(profile, job)
                self._apply(job, slurm_status(state) if state else None, state)
        for job in jobs:
            if job["extra"]["mode"] == "interactive":
                self._poll_interactive(profile, job)

    def _sacct(self, profile, job):
        rc, out, _ = pool.run(profile, f"sacct -n -X -P -j {job['remote_job_id']} -o State 2>/dev/null || true",
                              timeout=60)
        states = [l.strip() for l in out.splitlines() if l.strip()]
        if states:
            return states[0]
        # No accounting on this cluster: judge by the outputs.
        return "COMPLETED" if self._outputs_present(profile, job) else "FAILED"

    def _poll_interactive(self, profile, job):
        console = _read_remote(profile, job["extra"].get("remote_log"), tail_bytes=65536) or ""
        if not job["remote_job_id"]:
            slurm_id = parse_srun_job_id(console)
            if slurm_id:
                store.update(job["id"], remote_job_id=slurm_id)
        m = re.search(re.escape(_EXIT_MARK) + r"(\d+)", console)
        if m:
            code = int(m.group(1))
            self._apply(job, store.FINISHED if code == 0 else store.FAILED, f"exit code {code}")
            return
        running = "Container runtime:" in console or "GPU:" in console or "ProtoRCD " in console
        alive = True
        if job["extra"].get("tmux"):
            rc, _, _ = pool.run(profile, f"tmux has-session -t {job['extra']['tmux']} 2>/dev/null", timeout=30)
            alive = rc == 0
        else:
            with self._lock:
                chan = self._channels.get(job["id"])
            alive = chan is not None and not chan.exit_status_ready()
        if not alive:
            self._apply(job, store.FAILED, "The interactive session ended without finishing "
                                           "(was the connection lost?)")
        elif running and job["status"] != store.RUNNING:
            store.update(job["id"], status=store.RUNNING, message=f"Running on {profile['name']} (interactive)")

    def _apply(self, job, status, detail):
        if status is None:
            return
        if status == store.FINISHED:
            store.update(job["id"], status=store.ARCHIVING, message="Finished on the cluster; checking outputs")
            self._finish(store.get(job["id"]))
        elif status in (store.FAILED, store.CANCELLED):
            store.update(job["id"], status=status, message=f"Slurm: {detail}")
        elif status != job["status"]:
            store.update(job["id"], status=status, message=f"Slurm: {detail}")

    def _outputs_present(self, profile, job):
        body = job["extra"].get("remote_body") or job["config"]
        return all(_remote_size_is(profile, p, None) for p in protorcd_scripts.outputs(job["stage"], body))

    def _finish(self, job):
        """Check the outputs exist and, for uploaded jobs, copy them back."""
        profile = profiles.get(job["extra"]["profile"])
        if profile is None:
            return self.fail(job, "The SSH profile of this job was deleted.")
        body = job["extra"].get("remote_body") or job["config"]
        outputs = protorcd_scripts.outputs(job["stage"], body)
        missing = [p for p in outputs if not _remote_size_is(profile, p, None)]
        if missing:
            return self.fail(job, f"The job ended without writing {', '.join(missing)}")
        if job["extra"]["upload"]:
            dest = Path(job["extra"]["local"]["output_dir"])
            for remote in outputs:
                self._log(job, f"Downloading {remote}")
                _get_file(profile, remote, dest / posixpath.basename(remote))
        return store.update(job["id"], status=store.FINISHED, message="Finished")

    # ── Control ───────────────────────────────────────────────────────────────
    def cancel(self, job):
        if job["status"] in store.TERMINAL:
            return job
        with self._lock:
            self._cancel.add(job["id"])
        profile = profiles.get(job["extra"]["profile"])
        if profile is not None:
            try:
                if job["remote_job_id"]:
                    pool.run(profile, f"scancel {job['remote_job_id']}", timeout=60)
                if job["extra"].get("tmux"):
                    pool.run(profile, f"tmux kill-session -t {job['extra']['tmux']} 2>/dev/null || true", timeout=30)
            except pool.SSHError as e:
                self._log(job, f"Could not reach the cluster to cancel: {e.message}")
        with self._lock:
            chan = self._channels.pop(job["id"], None)
        if chan is not None:
            chan.close()
        self._log(job, "Cancelled by the user")
        return store.update(job["id"], status=store.CANCELLED, message="Cancelled")

    def logs(self, job, tail=None):
        local = tail_file(job["log_path"], lines=tail) or ""
        remote = ""
        remote_log = (job["extra"] or {}).get("remote_log")
        profile = profiles.get(job["extra"]["profile"]) if job["extra"].get("profile") else None
        if remote_log and profile and pool.state(profile) != "locked":
            try:
                remote = _read_remote(profile, remote_log, tail_bytes=256 * 1024 if tail else 4 << 20) or ""
            except pool.SSHError as e:
                remote = f"(could not read the cluster log: {e.message})"
            remote = "\n".join(line.rsplit("\r", 1)[-1] for line in remote.split("\n"))
            if tail:
                remote = "\n".join(remote.split("\n")[-tail:])
        return local + (f"\n── {remote_log} ──\n{remote}" if remote else "")


# ── Remote file helpers ───────────────────────────────────────────────────────
def _write_remote(profile, path, data, mode=0o644):
    sftp = pool.sftp(profile)
    try:
        with sftp.open(path, "wb") as f:
            f.chmod(mode)  # before the content, so a secret is never readable by others
            f.write(data)
    finally:
        sftp.close()


def _read_remote(profile, path, tail_bytes=None):
    if not path:
        return None
    sftp = pool.sftp(profile)
    try:
        with sftp.open(path, "rb") as f:
            if tail_bytes:
                size = f.stat().st_size
                f.seek(max(0, size - tail_bytes))
            return f.read().decode("utf-8", errors="replace")
    except FileNotFoundError:
        return None
    finally:
        sftp.close()


def _remote_size_is(profile, path, size):
    """True if the remote file exists (and has `size` bytes, when given)."""
    sftp = pool.sftp(profile)
    try:
        st = sftp.stat(path)
        return size is None or st.st_size == size
    except FileNotFoundError:
        return False
    finally:
        sftp.close()


def _put_file(profile, local_path, remote_path):
    rc, _, err = pool.run(profile, f"mkdir -p {_q(posixpath.dirname(remote_path))}")
    if rc != 0:
        raise JobError(f"Could not create {posixpath.dirname(remote_path)}: {err.strip()}")
    sftp = pool.sftp(profile)
    try:
        tmp = remote_path + ".partial"
        sftp.put(local_path, tmp)
        sftp.posix_rename(tmp, remote_path)
    finally:
        sftp.close()


def _get_file(profile, remote_path, local_path):
    local_path = Path(local_path)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = local_path.with_name(f".{local_path.name}.partial")
    sftp = pool.sftp(profile)
    try:
        sftp.get(remote_path, str(tmp))
    finally:
        sftp.close()
    os.replace(tmp, local_path)


def _scan(local_dir):
    """{relative posix path: [size, mtime]} for the files under local_dir (no dot-files)."""
    files = {}
    root = Path(local_dir)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            if name.startswith("."):
                continue
            full = Path(dirpath) / name
            st = full.stat()
            files[full.relative_to(root).as_posix()] = [st.st_size, int(st.st_mtime)]
    return files


MANIFEST = ".smart_labeler_manifest.json"


def sync_dir(profile, local_dir, remote_dir, progress=None, cancelled=None, batch_bytes=256 << 20):
    """Make remote_dir hold local_dir's files, sending only new or changed ones.

    Files go through `tar -x` on an exec channel, which is far faster than one SFTP
    transfer per image. A manifest of what was sent lets a later run skip the rest.
    """
    local_files = _scan(local_dir)
    try:
        sent = json.loads(_read_remote(profile, posixpath.join(remote_dir, MANIFEST)) or "{}")
    except ValueError:
        sent = {}
    todo = [rel for rel, meta in local_files.items() if sent.get(rel) != meta]
    total = len(local_files)
    done = total - len(todo)
    if progress:
        progress(done, total)
    rc, _, err = pool.run(profile, f"mkdir -p {_q(remote_dir)}")
    if rc != 0:
        raise JobError(f"Could not create {remote_dir}: {err.strip()}")

    while todo:
        if cancelled and cancelled():
            return
        chunk, size = [], 0
        while todo and (not chunk or size < batch_bytes):
            rel = todo.pop(0)
            chunk.append(rel)
            size += local_files[rel][0]
        _send_tar(profile, local_dir, remote_dir, chunk)
        for rel in chunk:
            sent[rel] = local_files[rel]
        done += len(chunk)
        _write_remote(profile, posixpath.join(remote_dir, MANIFEST), json.dumps(sent).encode())
        if progress:
            progress(done, total)


def _send_tar(profile, local_dir, remote_dir, rels):
    client = pool.client(profile)
    stdin, stdout, stderr = client.exec_command(f"tar -xf - -C {_q(remote_dir)}")
    try:
        with tarfile.open(fileobj=stdin, mode="w|") as tar:
            for rel in rels:
                tar.add(os.path.join(local_dir, *rel.split("/")), arcname=rel, recursive=False)
        stdin.channel.shutdown_write()
        code = stdout.channel.recv_exit_status()
    except (OSError, EOFError) as e:
        raise JobError(f"The upload was interrupted: {e}")
    if code != 0:
        raise JobError(f"Unpacking the upload on the cluster failed: {stderr.read().decode(errors='replace')[-500:]}")
