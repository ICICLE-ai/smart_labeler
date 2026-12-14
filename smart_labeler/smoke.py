"""
A quick check that an installed Smart Labeler starts and serves its app:

    python -m smart_labeler.smoke [smart-labeler command ...]

Starts `smart-labeler serve --no-browser` with a throwaway data folder, follows the
launch link it prints, and checks that the page, /config.json and an API call answer.
The release workflow runs it against the freshly installed wheel on each OS.
"""

import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.cookiejar import CookieJar

TIMEOUT = 90


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _check(opener, url, expect):
    with opener.open(url, timeout=15) as resp:
        body = resp.read().decode("utf-8", "replace")
        if resp.status != 200 or expect not in body:
            raise AssertionError(f"{url}: HTTP {resp.status}, expected {expect!r} in {body[:300]!r}")
    print(f"ok  {url.split('?')[0]}")


def main(argv=None):
    command = (argv if argv is not None else sys.argv[1:]) or [shutil.which("smart-labeler") or "smart-labeler"]
    data = tempfile.mkdtemp(prefix="sl-smoke-")
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(command + ["--data-dir", data, "serve", "--no-browser", "--port", str(_free_port())],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", env=env)
    output, found = [], threading.Event()
    launch = []

    def read():
        for line in proc.stdout:
            output.append(line)
            m = re.search(r"(http://127\.0\.0\.1:\d+/_launch\?k=\S+)", line)
            if m and not launch:
                launch.append(m.group(1))
                found.set()

    threading.Thread(target=read, daemon=True).start()
    try:
        if not found.wait(TIMEOUT):
            raise AssertionError("no launch link within %ss" % TIMEOUT)
        base = launch[0].split("/_launch")[0]
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        deadline = time.time() + TIMEOUT
        while True:
            try:
                _check(opener, launch[0], "<html")  # signs in, then redirects to the app
                break
            except OSError:
                if time.time() > deadline:
                    raise
                time.sleep(1)
        _check(opener, base + "/config.json", '"local"')
        _check(opener, base + "/api/pipes", "[")
        print("Smart Labeler started and served its app.")
        return 0
    except Exception as e:
        print(f"FAILED: {e}\n--- smart-labeler output ---\n{''.join(output)}", file=sys.stderr)
        return 1
    finally:
        proc.terminate()
        try:
            proc.wait(15)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(data, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
