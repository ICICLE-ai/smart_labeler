"""
Wheel build check for Smart Labeler Local (see pyproject.toml).

The wheel ships client/build/client as the browser app. That folder also holds the
hosted build's assets, which have no index.html and need a Remix server, so a wheel
built after a plain `npm run build` would install an app with no pages. Refuse to
build unless the single-page app (SL_TARGET=local) is there.
"""

from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class LocalAppCheck(BuildHookInterface):
    def initialize(self, version, build_data):
        if self.target_name != "wheel":
            return
        index = Path(self.root) / "client" / "build" / "client" / "index.html"
        if not index.is_file():
            raise RuntimeError(
                "The browser app is not built for Smart Labeler Local "
                f"({index} is missing). Build it first:\n"
                "    cd client && npm ci && SL_TARGET=local npm run build")
