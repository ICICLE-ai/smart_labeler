"""
A pretend Slurm cluster on this machine, for testing the SSH executor without SSH.

`install(monkeypatch, root)` replaces local.ssh.pool's transport functions:
commands run with bash locally, SFTP is the local filesystem, and fake `sbatch`,
`squeue`, `sacct`, `scancel` and `apptainer` commands are first on PATH. The fake
apptainer translates its --bind mounts back to host paths and runs the stub job
(stub_job.py), so the real job scripts from protorcd_scripts.render run end to end.
"""

import os
import shutil
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

from local.ssh import pool

STUB = Path(__file__).with_name("stub_job.py")


def _write_exe(path, text):
    path.write_text(textwrap.dedent(text).lstrip())
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _make_bin(root):
    bin_dir = root / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    state = root / "slurm"
    state.mkdir(exist_ok=True)
    py = sys.executable
    _write_exe(bin_dir / "sbatch", f"""
        #!/bin/bash
        # sbatch --parsable <script>: run it in the background as job N.
        script="${{@: -1}}"
        id=$(( $(cat {state}/next 2>/dev/null || echo 1000) + 1 )); echo $id > {state}/next
        name=$(grep -m1 '^#SBATCH --job-name=' "$script" | cut -d= -f2)
        # Detached from sbatch's own output, as real sbatch returns at once.
        ( SLURM_JOB_ID=$id bash "$script" > "$name-$id.log" 2>&1; echo $? > {state}/$id.exit ) \
            > /dev/null 2>&1 < /dev/null &
        echo $! > {state}/$id.pid
        echo $id
    """)
    _write_exe(bin_dir / "squeue", f"""
        #!/bin/bash
        # squeue -h -j a,b -o '%i %T': running jobs only.
        ids=$(echo "$@" | sed -E 's/.*-j ([0-9,]+).*/\\1/' | tr , ' ')
        for id in $ids; do
            [ -f {state}/$id.exit ] && continue
            [ -f {state}/$id.cancelled ] && continue
            echo "$id RUNNING"
        done
    """)
    _write_exe(bin_dir / "sacct", f"""
        #!/bin/bash
        id=$(echo "$@" | sed -E 's/.*-j ([0-9]+).*/\\1/')
        if [ -f {state}/$id.cancelled ]; then echo "CANCELLED by 1"
        elif [ "$(cat {state}/$id.exit 2>/dev/null)" = "0" ]; then echo COMPLETED
        elif [ -f {state}/$id.exit ]; then echo FAILED
        else echo RUNNING; fi
    """)
    _write_exe(bin_dir / "scancel", f"""
        #!/bin/bash
        touch {state}/$1.cancelled
        pkill -P "$(cat {state}/$1.pid)" 2>/dev/null; kill "$(cat {state}/$1.pid)" 2>/dev/null; true
    """)
    _write_exe(bin_dir / "apptainer", f"""
        #!{py}
        import os, subprocess, sys
        args = sys.argv[1:]
        if args[:1] == ["--version"]:
            print("apptainer version fake-1.0"); sys.exit(0)
        if args[:1] == ["pull"]:
            open(args[1], "w").write("sif"); sys.exit(0)
        assert args[0] == "run", args
        args = args[1:]
        binds = []
        while args and args[0].startswith("--"):
            flag = args.pop(0)
            if flag == "--bind":
                src, dst = args.pop(0).split(":")[:2]
                binds.append((dst, src))
        args.pop(0)  # the image
        def host(a):
            for dst, src in binds:
                if a == dst or a.startswith(dst + "/"):
                    return src + a[len(dst):]
            return a
        script = "run_detect.py" if "--image_dir" in args and "--coco" not in args else "run_embed.py"
        sys.exit(subprocess.call([sys.executable, "{STUB}", script] + [host(a) for a in args]))
    """)
    return bin_dir


class _Stream:
    def __init__(self, proc, which):
        self.proc = proc
        self.which = which
        self.channel = self

    def write(self, data):
        self.proc.stdin.write(data.encode() if isinstance(data, str) else data)

    def flush(self):
        self.proc.stdin.flush()

    def shutdown_write(self):
        self.proc.stdin.close()

    def read(self):
        return getattr(self.proc, self.which).read()

    def recv_exit_status(self):
        return self.proc.wait()


class _Channel:
    """An exec channel with a pty, run locally."""

    def __init__(self, env):
        self.env = env
        self.proc = None
        self._buf = b""

    def get_pty(self, **kw):
        pass

    def exec_command(self, cmd):
        self.proc = subprocess.Popen(["bash", "-c", cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     env=self.env)
        os.set_blocking(self.proc.stdout.fileno(), False)

    def exit_status_ready(self):
        return self.proc.poll() is not None

    def recv_ready(self):
        try:
            chunk = self.proc.stdout.read()
        except (BlockingIOError, ValueError):
            chunk = None
        if chunk:
            self._buf += chunk
        return bool(self._buf)

    def recv(self, n):
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()


class _Transport:
    def __init__(self, env):
        self.env = env

    def open_session(self):
        return _Channel(self.env)

    def is_active(self):
        return True


class _Client:
    def __init__(self, env):
        self.env = env

    def exec_command(self, cmd, timeout=None):
        proc = subprocess.Popen(["bash", "-c", cmd], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=self.env)
        return _Stream(proc, "stdin"), _Stream(proc, "stdout"), _Stream(proc, "stderr")

    def get_transport(self):
        return _Transport(self.env)


class _File:
    def __init__(self, path, mode):
        self.f = open(path, mode)
        self.path = path

    def chmod(self, mode):
        os.chmod(self.path, mode)

    def stat(self):
        return os.stat(self.path)

    def __getattr__(self, name):
        return getattr(self.f, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.f.close()


class _SFTP:
    """The SFTP calls the code makes, on the local filesystem."""

    def open(self, path, mode="r"):
        return _File(path, mode)

    def stat(self, path):
        return os.stat(path)

    def listdir_attr(self, path):
        out = []
        for name in os.listdir(path):
            st = os.lstat(os.path.join(path, name))
            a = type("A", (), {})()
            a.filename, a.st_mode, a.st_size, a.st_mtime = name, st.st_mode, st.st_size, st.st_mtime
            out.append(a)
        return out

    def mkdir(self, path):
        os.mkdir(path)

    def get(self, remote, local):
        shutil.copyfile(remote, local)

    def put(self, local, remote):
        shutil.copyfile(local, remote)

    def getfo(self, path, fo):
        with open(path, "rb") as f:
            fo.write(f.read())

    def putfo(self, fo, path):
        with open(path, "wb") as f:
            f.write(fo.read())

    def posix_rename(self, a, b):
        os.replace(a, b)

    def close(self):
        pass


def install(monkeypatch, root, home):
    root = Path(root)
    bin_dir = _make_bin(root)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(home)}
    env.pop("SL_STUB_SLEEP", None)

    def run(profile, command, timeout=120, stdin_data=None):
        p = subprocess.run(["bash", "-c", command], input=stdin_data, capture_output=True, text=True,
                           env=env, timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    monkeypatch.setattr(pool, "run", run)
    monkeypatch.setattr(pool, "client", lambda profile: _Client(env))
    monkeypatch.setattr(pool, "sftp", lambda profile: _SFTP())
    monkeypatch.setattr(pool, "state", lambda profile: "connected")
    monkeypatch.setattr(pool, "home", lambda profile: str(home))
    return env
