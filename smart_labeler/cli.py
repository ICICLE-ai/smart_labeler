"""
smart-labeler: run Smart Labeler on this computer.

    smart-labeler [serve]       start the app and open it in the browser (the default)
    smart-labeler setup-jobs    build the Python environments that run the ProtoRCD jobs
    smart-labeler download-models   cache the model weights, then switch jobs to offline mode
    smart-labeler doctor        show the installation's state

Everything stays on this computer: the server listens on 127.0.0.1 only, keeps its
data in the user's data folder, and refuses network connections other than to the
SSH clusters the user adds. Only setup-jobs and download-models use the internet, and
only when run.
"""

import argparse
import json
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

DEFAULT_PORT = 11112


def _bundle_root():
    """The directory holding server/ and jobs/: inside the installed package, or the
    repository when running from a checkout."""
    here = Path(__file__).resolve().parent
    installed = here / "_app"
    return installed if (installed / "server").is_dir() else here.parent


def _prepare(data_dir=None):
    """Switch the server to local mode and make its modules importable. Must run
    before anything from server/ is imported: they configure themselves on import."""
    os.environ["SMART_LABELER_MODE"] = "local"
    if data_dir:
        os.environ["SMART_LABELER_DATA_DIR"] = str(Path(data_dir).expanduser().resolve())
    server_dir = str(_bundle_root() / "server")
    if server_dir not in sys.path:
        sys.path.insert(0, server_dir)


def _port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _running_instance(state_file):
    """The port of a Smart Labeler already running for this data folder, if any."""
    try:
        info = json.loads(state_file.read_text())
        import psutil
        if psutil.pid_exists(info["pid"]) and not _port_free(info["port"]):
            return info["port"]
    except (OSError, ValueError, KeyError, ImportError):
        pass
    return None


def serve(args):
    _prepare(args.data_dir)
    import local.netguard as netguard
    import local.settings as settings

    netguard.install()
    token = settings.launch_token(rotate=args.rotate_token)
    state_file = settings.data_dir() / "server.json"

    running = _running_instance(state_file)
    if running and not args.rotate_token:
        url = f"http://127.0.0.1:{running}/_launch?k={token}"
        print(f"Smart Labeler is already running: {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    port = args.port
    if not _port_free(port):
        if args.port != DEFAULT_PORT:
            print(f"Port {port} is in use. Pick another with --port.", file=sys.stderr)
            return 1
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

    print(f"Smart Labeler Local — data in {settings.data_dir()}")
    from local import webapp
    from local.jobs import monitor

    app = webapp.create_app()
    monitor.start()
    try:
        from local import triage_runner
        triage_runner.start(app_origin=f"http://127.0.0.1:{port}")
    except ImportError as e:
        print(f"Triage is not available ({e}). Install it with: pip install 'smart-labeler[triage]'")

    state_file.write_text(json.dumps({"pid": os.getpid(), "port": port}))
    url = f"http://127.0.0.1:{port}/_launch?k={token}"
    print(f"\n  Open Smart Labeler: {url}\n  (this link logs the browser in; keep it private)\n")
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()

    from waitress import serve as waitress_serve
    try:
        waitress_serve(app, host="127.0.0.1", port=port, threads=16, channel_timeout=600,
                       max_request_body_size=8 << 30, ident="smart-labeler")
    finally:
        try:
            state_file.unlink()
        except OSError:
            pass
    return 0


def setup_jobs(args):
    _prepare(args.data_dir)
    from local import jobs_setup
    stages = [s.strip() for s in args.stages.split(",") if s.strip()]
    try:
        jobs_setup.setup(stages=stages, accelerator=args.accelerator, envs_dir=args.envs_dir)
    except jobs_setup.SetupError as e:
        print(f"\nsetup-jobs failed: {e}", file=sys.stderr)
        return 1
    print("\nDone. Next: `smart-labeler download-models` to cache the models and go offline.")
    return 0


def download_models(args):
    _prepare(args.data_dir)
    from local import jobs_setup
    stages = [s.strip() for s in args.stages.split(",") if s.strip()]
    try:
        jobs_setup.download_models(stages=stages)
    except jobs_setup.SetupError as e:
        print(f"\ndownload-models failed: {e}", file=sys.stderr)
        return 1
    return 0


def doctor(args):
    _prepare(args.data_dir)
    import local.settings as settings
    from local import paths
    from local.settings_api import probe

    cfg = settings.load()
    print(f"Data folder:     {settings.data_dir()}")
    print(f"Config folder:   {settings.config_dir()}")
    print(f"Browser app:     {paths.web_dir() or 'NOT BUILT (cd client && SL_TARGET=local npm run build)'}")
    print(f"Allowed folders: {', '.join(cfg['allowed_roots'])}")
    print(f"Offline jobs:    {'on' if cfg['offline'] else 'off'}")
    print(f"DINOv3 weights:  {cfg['dinov3_weights'] or '(not set)'}")
    for stage in ("detect", "embed"):
        print(f"{stage:>6} env:      {json.dumps(probe(stage, max_age=0))}")
    try:
        import fastapi, uvicorn, sklearn  # noqa: F401
        print("Triage:          available")
    except ImportError as e:
        print(f"Triage:          missing ({e}); pip install 'smart-labeler[triage]'")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="smart-labeler", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", help="Keep all data here instead of the user data folder")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("serve", help="Start the app (default)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--no-browser", action="store_true", help="Do not open a browser")
    p.add_argument("--rotate-token", action="store_true", help="Issue a new launch link (logs out old tabs)")
    p.set_defaults(func=serve)

    p = sub.add_parser("setup-jobs", help="Build the job environments (needs the internet once)")
    p.add_argument("--accelerator", default="auto", choices=("auto", "cu126", "cu128", "cpu", "mac"),
                   help="PyTorch build: auto-detect, a CUDA version, CPU only, or macOS")
    p.add_argument("--stages", default="detect,embed")
    p.add_argument("--envs-dir", help="Where to put the environments (several GB); default: data folder")
    p.set_defaults(func=setup_jobs)

    p = sub.add_parser("download-models", help="Cache SAM3 and BioCLIP, then go offline")
    p.add_argument("--stages", default="detect,embed")
    p.set_defaults(func=download_models)

    p = sub.add_parser("doctor", help="Show the installation's state")
    p.set_defaults(func=doctor)

    args = parser.parse_args(argv)
    if args.command is None:
        args = parser.parse_args((["--data-dir", args.data_dir] if args.data_dir else []) + ["serve"])
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
