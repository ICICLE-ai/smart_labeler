"""Where the bundled pieces are, in a source checkout and in the installed package alike.

Both keep the same layout next to each other:
    <root>/server/            this Flask app
    <root>/jobs/protorcd/     the detect, embed and triage code
    <root>/client/build/client or <root>/web   the built browser app
"""

from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parents[1]
ROOT = SERVER_DIR.parent


def jobs_root():
    return ROOT / "jobs" / "protorcd"


def detect_script():
    return jobs_root() / "detect" / "run_detect.py"


def embed_script():
    return jobs_root() / "embed" / "run_embed.py"


def triage_root():
    return jobs_root() / "triage"


def web_dir():
    """The built SPA (index.html and assets), or None if the client was not built."""
    for candidate in (ROOT / "web", ROOT / "client" / "build" / "client"):
        if (candidate / "index.html").is_file():
            return candidate
    return None
