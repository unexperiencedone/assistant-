"""Is there a newer stable Nova? Asked of GitHub's public release list once a day.

    UpdateService   checks in the background, publishes the "update" topic (the popup in the
                    canvas and the task panel), and does what its buttons say
    main()          `nova update`: the same check, printed

Only the newest *stable* release counts: GitHub's "latest" leaves out drafts and previews.
The request says nothing about the owner or this machine. Nova never installs anything by
itself: "Get it" opens the setup's download in the browser. `[updates] check = false` stops it.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from . import __version__, host
from .events import EventBus

log = logging.getLogger("nova.updates")

REPO = "unexperiencedone/assistant-"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGES = f"https://github.com/{REPO}/releases"
DAY = 24 * 3600
FIRST_CHECK = 45          # seconds after start: the network may still be waking up
NOTES = 4                 # lines of "what's new" the popup shows
_STABLE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def numbers(version: str) -> tuple[int, ...]:
    """(0, 3, 0) for "v0.3.0"; empty for anything that isn't a stable version number."""
    match = _STABLE.match((version or "").strip())
    return tuple(int(part) for part in match.groups()) if match else ()


def newer(version: str, than: str) -> bool:
    return bool(numbers(version)) and numbers(version) > numbers(than)


def plain_notes(body: str) -> list[str]:
    """The first list in the release notes (this version's news), without Markdown."""
    found = []
    for line in (body or "").splitlines():
        if line.startswith(("- ", "* ")):
            text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line[2:])
            found.append(re.sub(r"[*`]", "", text).strip()[:200])
        elif found and line.strip():
            break
    return found[:NOTES]


def fetch() -> dict[str, Any]:
    request = urllib.request.Request(LATEST, headers={"User-Agent": "Nova", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=15) as reply:
        return json.loads(reply.read(1_000_000))


def read(release: dict[str, Any]) -> dict[str, Any]:
    """What the popup needs. The addresses are built here from the version, never taken from
    the reply, so nothing but Nova's own release page can be opened."""
    version = ".".join(str(n) for n in numbers(str(release.get("tag_name", ""))))
    if not version or release.get("draft") or release.get("prerelease"):
        return {}
    names = {str(asset.get("name")) for asset in release.get("assets") or []}
    setup = host.about.SETUP_FILE
    page = f"{PAGES}/tag/v{version}"
    return {"version": version, "current": __version__, "notes": plain_notes(str(release.get("body") or "")),
            "page": page, "setup": f"{PAGES}/download/v{version}/{setup}" if setup in names else page}


class UpdateService:
    def __init__(self, bus: EventBus, state_file: Path, notify: Callable[[str], None] | None = None,
                 fetch: Callable[[], dict[str, Any]] = fetch) -> None:
        self.bus = bus
        self.state_file = state_file
        self.notify = notify
        self._fetch = fetch
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.found: dict[str, Any] = {}

    # -- what was said about earlier versions -------------------------------------------
    def _load(self) -> dict[str, Any]:
        try:
            saved = json.loads(self.state_file.read_text(encoding="utf-8"))
            return saved if isinstance(saved, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, **values: Any) -> None:
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps({**self._load(), **values}), encoding="utf-8")
        except OSError as error:
            log.warning("couldn't save %s: %s", self.state_file, error)

    # -- checking -----------------------------------------------------------------------
    def start(self) -> None:
        threading.Thread(target=self._loop, name="updates", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        wait = FIRST_CHECK
        while not self._stop.wait(wait):
            wait = DAY if self.check() is not None else 3600   # offline: try again in an hour

    def check(self) -> dict[str, Any] | None:
        """The newer version, {} when this one is current, None when GitHub didn't answer."""
        try:
            release = read(self._fetch())
        except Exception as error:   # offline, rate-limited, an unexpected reply
            log.info("couldn't check for a new version: %s", error)
            return None
        with self._lock:
            saved = self._load()
            if not release or not newer(release["version"], __version__):
                self._show({})
                return {}
            if saved.get("skip") == release["version"] or time.time() < float(saved.get("later") or 0):
                self._show({})
                return release
            self._show(release)
            if self.notify and saved.get("told") != release["version"]:
                self._save(told=release["version"])
                self.notify(f"Nova {release['version']} is ready. Open Nova to get it.")
        return release

    def _show(self, release: dict[str, Any]) -> None:
        self.found = release
        self.bus.publish("update", release=release)

    # -- the popup's buttons ------------------------------------------------------------
    def act(self, action: str) -> tuple[bool, str]:
        with self._lock:
            release = self.found
            if not release:
                return False, "There's no new version waiting."
            if action in ("get", "notes"):
                try:
                    host.apps.launch(release["setup" if action == "get" else "page"])
                except Exception as error:
                    return False, f"I couldn't open the browser: {error}"
                if action == "notes":
                    return True, "Opened."
                self._save(later=time.time() + DAY)
                self._show({})
                return True, "Downloading. Open the file when it's done."
            if action == "later":
                self._save(later=time.time() + DAY)
            elif action == "skip":
                self._save(skip=release["version"])
            else:
                return False, "I don't know that button."
            self._show({})
            return True, "All right."


def main() -> int:
    try:
        release = read(fetch())
    except Exception as error:
        print(f"Couldn't reach GitHub: {error}")
        return 1
    if release and newer(release["version"], __version__):
        print(f"Nova {release['version']} is out. You have {__version__}.")
        for note in release["notes"]:
            print(f"  - {note}")
        print(f"Setup: {release['setup']}")
    else:
        print(f"Nova {__version__} is the newest version.")
    return 0
