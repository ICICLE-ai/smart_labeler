"""
Background threads that move local-mode jobs along: start queued jobs, notice when
running ones end, and (for SSH profiles) poll Slurm and fetch the outputs.

One thread per executor, so a slow SSH round trip never delays local jobs. Each
pass is wrapped so an unexpected error is logged and retried on the next one.
"""

import threading
import traceback

from local.jobs import dispatch

_started = False
_stop = threading.Event()


def _loop(name):
    ex = dispatch.executor(name)
    while not _stop.is_set():
        try:
            dispatch.tick(name)
        except Exception:
            print(f"[jobs] {name} monitor pass failed:\n{traceback.format_exc()}")
        _stop.wait(ex.tick_seconds)


def start(executors=("local", "ssh")):
    global _started
    if _started:
        return
    _started = True
    for name in executors:
        threading.Thread(target=_loop, args=(name,), name=f"jobs-{name}", daemon=True).start()


def stop():
    _stop.set()
