"""
Runs one local job and records how it ended:  python jobwrap.py <job dir> -- <command...>

The server starts this detached from itself, so a job keeps running if Smart Labeler
is closed, and finds out afterwards how it went from the files written here:

    <job dir>/job.log     the command's output (stdout and stderr)
    <job dir>/child.pid   the command's process id
    <job dir>/exit_code   written once the command has exited

Stopping this wrapper (SIGTERM, or CTRL_BREAK on Windows) stops the command too.
Standard library only: it runs with whatever Python started the server.
"""

import os
import signal
import subprocess
import sys


def _write(path, text):
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def main(argv):
    if "--" not in argv or argv.index("--") != 2:
        print("usage: jobwrap.py <job dir> -- <command...>", file=sys.stderr)
        return 2
    jobdir, cmd = argv[1], argv[3:]
    log = open(os.path.join(jobdir, "job.log"), "ab", buffering=0)
    try:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=jobdir)
    except OSError as e:
        log.write(f"Could not start the job: {e}\n".encode())
        _write(os.path.join(jobdir, "exit_code"), "127")
        return 127
    _write(os.path.join(jobdir, "child.pid"), str(proc.pid))

    def stop(signum, frame):
        log.write(b"\n[smart-labeler] Cancel requested; stopping the job.\n")
        proc.terminate()

    for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)

    code = proc.wait()
    _write(os.path.join(jobdir, "exit_code"), str(code))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
