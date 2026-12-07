"""
ProtoRCD stages run as processes on this computer.

A job is queued when submitted and started by the monitor once a GPU slot is free
(settings gpu_slots, default 1), so a detect job and the embed job that reads its
output run one after the other. Each runs in the Python environment that
`smart-labeler setup-jobs` built for its stage, under jobwrap.py, detached from the
server: closing Smart Labeler does not stop it, and the result is read back from
the job folder (<data>/jobs/<id>/) when the app starts again.
"""

import os
import subprocess
import sys
import threading
from pathlib import Path

import local.settings as settings
import local.secret_store as secret_store
import protorcd_scripts
from local import paths
from local.files.base import FileError
from local.files.local_fs import LocalFS
from local.jobs import store
from local.jobs.base import Executor, JobError, tail_file

PROPOSALS_FILE = protorcd_scripts.PROPOSALS_FILE
_JOBWRAP = Path(__file__).with_name("jobwrap.py")


def stage_python(stage):
    """The interpreter of the stage's environment. SMART_LABELER_<STAGE>_PYTHON
    overrides it (tests use a stub)."""
    python = os.getenv(f"SMART_LABELER_{stage.upper()}_PYTHON") or settings.get(f"{stage}_python")
    if not python or not Path(python).is_file():
        raise JobError(
            f"The {stage} environment is not set up on this computer. Run `smart-labeler setup-jobs` "
            "in a terminal (it installs PyTorch and the models' code), then submit again.", 409)
    return python


def _resolve(fs, path, what, want_dir=None):
    try:
        real = fs.resolve(path)
    except FileError as e:
        raise JobError(f"{what}: {e.message}", e.status)
    if want_dir is True and not real.is_dir():
        raise JobError(f"{what} is not a folder on this computer: {path}", 400)
    if want_dir is False and not real.is_file():
        raise JobError(f"{what} does not exist on this computer: {path}", 400)
    return real


def _output_dir(fs, path):
    try:
        real = fs._writable(path)
        real.mkdir(parents=True, exist_ok=True)
    except FileError as e:
        raise JobError(f"Output folder: {e.message}", e.status)
    except OSError as e:
        raise JobError(f"Could not create the output folder {path}: {e}", 400)
    return real


def build_command(stage, body, pending_files=()):
    """The command line for one stage, with every path checked against the allowed
    folders. `pending_files` are inputs another queued job will write."""
    fs = LocalFS()
    if stage == "detect":
        images = _resolve(fs, body["imageDir"], "Image folder", want_dir=True)
        out = _output_dir(fs, body["outputDir"])
        p = {"images": str(images), "output_file": str(out / PROPOSALS_FILE)}
        if body.get("config_path"):
            p["config"] = str(_resolve(fs, body["config_path"], "Detector config", want_dir=False))
        return [stage_python("detect"), str(paths.detect_script()),
                *map(str, protorcd_scripts.detect_args(body, p))], str(out)

    images = _resolve(fs, body["imageDir"], "Image folder", want_dir=True)
    coco = _resolve(fs, body["cocoPath"], "Proposals file")
    if not coco.is_file() and str(coco) not in pending_files:
        raise JobError(f"The proposals file does not exist yet: {body['cocoPath']}. "
                       "Run the proposal job first, or pick an existing proposals.coco.json.", 400)
    out = _output_dir(fs, body["outputDir"])
    p = {"coco": str(coco), "images": str(images), "output_dir": str(out)}
    if body.get("dinov3_weights"):
        p["weights"] = str(_resolve(fs, body["dinov3_weights"], "DINOv3 weights", want_dir=False))
    elif any(m.startswith("dinov3") for m in body["models"]) and settings.get("dinov3_weights"):
        # The checkpoint set once under Settings, wherever the user keeps it.
        body = {**body, "dinov3_weights": settings.get("dinov3_weights")}
        p["weights"] = body["dinov3_weights"]
    return [stage_python("embed"), str(paths.embed_script()),
            *map(str, protorcd_scripts.embed_args(body, p))], str(out)


def job_env():
    """The job's environment: the server's, plus tokens and the offline switches."""
    cfg = settings.load()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SMART_LABELER_", "SQLITE_", "DB_"))}
    env.update(PYTHONUNBUFFERED="1", PYTHONNOUSERSITE="1", PYTORCH_ENABLE_MPS_FALLBACK="1",
               HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1")
    hf = secret_store.hf_token()
    if hf:
        env["HF_TOKEN"] = hf
    if cfg["offline"]:
        env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", SMART_LABELER_OFFLINE="1")
    if cfg["dinov3_repo"]:
        env["PROTORCD_DINOV3_REPO"] = cfg["dinov3_repo"]
    return env


def _alive(pid, ctime):
    import psutil
    try:
        proc = psutil.Process(pid)
        if ctime and abs(proc.create_time() - ctime) > 1.0:
            return False  # the pid was reused
        return proc.status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def _kill_tree(pid, ctime, timeout=10):
    import psutil
    if not _alive(pid, ctime):
        return
    try:
        root = psutil.Process(pid)
        procs = root.children(recursive=True) + [root]
    except psutil.Error:
        return
    for p in procs:
        try:
            p.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(procs, timeout=timeout)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass


class LocalProcessExecutor(Executor):
    name = "local"
    tick_seconds = 2.0

    def __init__(self):
        self._procs = {}  # job id -> Popen, so finished wrappers are reaped
        self._lock = threading.Lock()

    # ── Submit ────────────────────────────────────────────────────────────────
    def submit(self, job_id, stage, pipeline, body):
        if body["system"] != settings.LOCAL_SYSTEM:
            raise JobError("Jobs on this computer read files on this computer; pick 'This computer' "
                           "as the data location.", 400)
        pending = {os.path.join(j["output_dir"], PROPOSALS_FILE): j["id"]
                   for j in store.active(self.name) if j["stage"] == "detect"}
        cmd, out = build_command(stage, body, pending_files=pending)
        workdir = settings.jobs_dir() / job_id
        workdir.mkdir(parents=True, exist_ok=True)
        extra = {"device": body.get("device")}
        if stage == "embed":
            coco = str(LocalFS().resolve(body["cocoPath"]))
            if coco in pending:
                extra["after"] = pending[coco]  # wait for the proposal job that writes it
        return store.create(
            job_id, pipeline=pipeline, stage=stage, executor=self.name, system=body["system"],
            run_on=settings.LOCAL_SYSTEM, status=store.QUEUED, message="Waiting for a free GPU slot",
            workdir=str(workdir), log_path=str(workdir / "job.log"), output_dir=out, cmd=cmd,
            config=body, extra=extra,
        )

    # ── Monitor ───────────────────────────────────────────────────────────────
    def tick(self, jobs):
        running = 0
        for job in jobs:
            if job["status"] == store.RUNNING:
                job = self._poll(job)
                running += job["status"] == store.RUNNING
        slots = max(1, int(settings.get("gpu_slots") or 1))
        for job in jobs:
            if job["status"] != store.QUEUED or running >= slots:
                continue
            after = (job["extra"] or {}).get("after")
            if after:
                dep = store.get(after)
                if dep and dep["status"] not in store.TERMINAL:
                    continue
                if dep and dep["status"] != store.FINISHED:
                    self.fail(job, f"The proposal job it needs ({after}) did not finish ({dep['status'].lower()}).")
                    continue
            if self._start(job)["status"] == store.RUNNING:
                running += 1

    def _start(self, job):
        try:
            cmd = job["cmd"]
            if job["stage"] == "embed":
                coco = cmd[cmd.index("--coco") + 1]
                if not os.path.isfile(coco):
                    return self.fail(job, f"The proposals file does not exist: {coco}")
            env = job_env()
        except JobError as e:
            return self.fail(job, e.message)
        args = [sys.executable, str(_JOBWRAP), job["workdir"], "--", *cmd]
        kwargs = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                  "env": env, "cwd": job["workdir"], "close_fds": True}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        else:
            kwargs["start_new_session"] = True
        with open(job["log_path"], "ab") as log:
            log.write(f"[smart-labeler] {store.now()} starting: {' '.join(cmd)}\n".encode())
        try:
            proc = subprocess.Popen(args, **kwargs)
        except OSError as e:
            return self.fail(job, f"Could not start the job: {e}")
        import psutil
        try:
            ctime = psutil.Process(proc.pid).create_time()
        except psutil.Error:
            ctime = None
        with self._lock:
            self._procs[job["id"]] = proc
        return store.update(job["id"], status=store.RUNNING, message="Running on this computer",
                            pid=proc.pid, pid_ctime=ctime, started=store.now())

    def _poll(self, job):
        with self._lock:
            proc = self._procs.get(job["id"])
        if proc is not None and proc.poll() is not None:
            with self._lock:
                self._procs.pop(job["id"], None)
        exit_file = Path(job["workdir"]) / "exit_code"
        if not exit_file.exists() and job["pid"] and _alive(job["pid"], job["pid_ctime"]):
            return job
        try:
            code = int(exit_file.read_text().strip())
        except (OSError, ValueError):
            return self.fail(job, "The job stopped without finishing (was the computer restarted?). "
                                  "Submit it again; the proposal job resumes where it stopped.")
        if code != 0:
            last = (tail_file(job["log_path"], lines=1) or "").strip()
            return store.update(job["id"], status=store.FAILED, exit_code=code,
                                message=f"Exited with code {code}" + (f": {last[:300]}" if last else ""))
        missing = [p for p in protorcd_scripts.outputs(job["stage"], job["config"])
                   if not _local_file_exists(p)]
        if missing:
            return store.update(job["id"], status=store.FAILED, exit_code=code,
                                message=f"The job ended without writing {', '.join(missing)}")
        return store.update(job["id"], status=store.FINISHED, exit_code=0, message="Finished")

    # ── Control ───────────────────────────────────────────────────────────────
    def cancel(self, job):
        if job["status"] in store.TERMINAL:
            return job
        if job["status"] == store.RUNNING and job["pid"]:
            _kill_tree(job["pid"], job["pid_ctime"])
        with open(job["log_path"], "ab") as log:
            log.write(f"\n[smart-labeler] {store.now()} cancelled by the user\n".encode())
        return store.update(job["id"], status=store.CANCELLED, message="Cancelled")

    def logs(self, job, tail=None):
        return tail_file(job["log_path"], lines=tail)


def _local_file_exists(path):
    try:
        return LocalFS().resolve(path).is_file()
    except FileError:
        return False
