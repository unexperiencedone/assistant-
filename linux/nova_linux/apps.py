"""Installed apps, launching anything, and showing a file in Files.

Windows' `Get-StartApps` + `shell:AppsFolder\\<AppID>` becomes the freedesktop menu: every
.desktop entry in the XDG data dirs, which already includes snaps
(/var/lib/snapd/desktop) and flatpaks (/var/lib/flatpak/exports, ~/.local/share/flatpak)
because the session puts those directories on XDG_DATA_DIRS. Gio reads them the same way
the GNOME app grid does, so "what's installed" means what the user sees in Activities.

An app is stored in the index as `app:<desktop id>` (app:spotify_spotify.desktop) and
launched through Gio, which starts it the way the dock would: its own process, its own
systemd scope, nothing tied to Nova's lifetime.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

log = logging.getLogger("nova.linux.apps")

# Things people say that aren't app-grid entries (Windows' BUILTIN_APPS, the GNOME way).
BUILTIN = {
    "Bluetooth Settings": "settings:bluetooth",
    "Display Settings": "settings:display",
    "Sound Settings": "settings:sound",
    "Wi-Fi Settings": "settings:wifi",
    "Network Settings": "settings:network",
    "Power Settings": "settings:power",
    "Keyboard Shortcuts": "settings:keyboard",
    "Startup Apps": "settings:apps",
    "Privacy Settings": "settings:privacy",
    "Accessibility Settings": "settings:universal-access",
    "Software Updates": "app:update-manager.desktop",
    "Trash": "trash:///",
    "Recycle Bin": "trash:///",
    "Downloads": "folder:DOWNLOAD",
    "Home Folder": "folder:HOME",
}

# The Windows targets an old index or automation may still carry, and what they mean here.
_MS_SETTINGS = {"display": "display", "bluetooth": "bluetooth", "sound": "sound", "network-wifi": "wifi",
                "windowsupdate": "", "startupapps": "apps", "": ""}

# The names people say -> GNOME Settings panels.
SETTINGS_PAGES = {"wifi": "wifi", "network": "network", "bluetooth": "bluetooth", "display": "display",
                  "sound": "sound", "power": "power", "apps": "applications", "keyboard": "keyboard",
                  "mouse": "mouse", "printers": "printers", "privacy": "privacy", "users": "system",
                  "background": "background", "notifications": "notifications"}


@dataclass(frozen=True)
class App:
    name: str
    target: str


def discover() -> list[App]:
    """Every app the user could open from Activities, plus the built-in names above."""
    found: dict[str, App] = {}
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio

        for info in Gio.AppInfo.get_all():
            try:
                if not info.should_show():
                    continue
                app_id = info.get_id() or ""
                name = (info.get_display_name() or info.get_name() or "").strip()
            except Exception:
                continue
            if app_id and name:
                found.setdefault(name.lower(), App(name, f"app:{app_id}"))
    except Exception as error:
        log.warning("couldn't list apps: %s", error)
    for name, target in BUILTIN.items():
        found.setdefault(name.lower(), App(name, target))
    return list(found.values())


def _detached(args: list[str]) -> None:
    """Started in its own session with nothing inherited, so closing Nova closes none of it."""
    from assistant.paths import child_env

    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True, env=child_env())


# Chromium and Electron apps Nova clicks inside. They publish their controls to AT-SPI only
# when started with this flag (Spotify showed an empty tree without it, 300 controls with it).
A11Y_FLAG = "--force-renderer-accessibility"
A11Y_APPS = {"spotify_spotify.desktop", "com.anthropic.Claude.desktop", "com.microsoft.VSCode.desktop", "code.desktop"}


def with_a11y_flag(command: str) -> str:
    """'/snap/bin/spotify %U' -> '/snap/bin/spotify --force-renderer-accessibility %U'.
    Leading `env VAR=value` words are skipped, so the flag lands after the program itself."""
    if A11Y_FLAG in command:
        return command
    words = command.split(" ")
    i = 0
    if words and words[0] == "env":
        i = 1
        while i < len(words) and "=" in words[i]:
            i += 1
    return " ".join(words[:i + 1] + [A11Y_FLAG] + words[i + 1:])


def _desktop_info(app_id: str):
    import gi

    try:
        gi.require_version("GioUnix", "2.0")
        from gi.repository import GioUnix

        return GioUnix.DesktopAppInfo.new(app_id)
    except (ValueError, ImportError, TypeError):
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio

        return Gio.DesktopAppInfo.new(app_id)


def launch_app(app_id: str, uris: list[str] | None = None) -> None:
    try:
        from gi.repository import Gio

        info = _desktop_info(app_id)
        if info is not None:
            if app_id in A11Y_APPS and info.get_commandline():
                # The same command the dock would run, plus the flag that makes it automatable.
                info = Gio.AppInfo.create_from_commandline(with_a11y_flag(info.get_commandline()),
                                                           info.get_name(), Gio.AppInfoCreateFlags.SUPPORTS_URIS)
            from assistant.paths import self_only_env

            context = Gio.AppLaunchContext()
            for name in [*self_only_env(), "NOVA_SELF_ONLY_ENV"]:
                context.unsetenv(name)      # Nova's own settings, not the app's (paths.child_env)
            if uris:
                info.launch_uris(uris, context)
            else:
                info.launch([], context)
            return
    except Exception as error:
        log.debug("Gio couldn't launch %s: %s", app_id, error)
    _detached(["gtk-launch", app_id.removesuffix(".desktop"), *(uris or [])])


def write_a11y_overrides() -> list[str]:
    """Per-user copies of the system launchers for A11Y_APPS with the flag added, so the
    dock, Activities and xdg-open (spotify: links) start them automatable too. A launcher
    that already lives in ~/.local/share/applications is the user's (or its installer's)
    and is left alone; Nova adds the flag itself when it starts those."""
    home_apps = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "applications"
    notes = []
    for app_id in sorted(A11Y_APPS):
        try:
            info = _desktop_info(app_id)
        except Exception:
            info = None
        source = Path(info.get_filename()) if info is not None and info.get_filename() else None
        if source is None:
            continue
        target = home_apps / app_id
        if source.parent == home_apps:
            ours = "X-Nova-Override=true" in source.read_text(encoding="utf-8", errors="replace")
            notes.append(f"{app_id}: {'already has the flag' if ours else 'left alone (your own launcher); Nova adds the flag when it starts it'}")
            continue
        lines = []
        for line in source.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("Exec="):
                line = "Exec=" + with_a11y_flag(line[5:])
            lines.append(line)
            if line.strip() == "[Desktop Entry]":
                lines.append("X-Nova-Override=true")
                lines.append(f"# Copied from {source} by `nova linux setup` with {A11Y_FLAG} added, so Nova can")
                lines.append("# read and click this app's controls. Delete this file to undo it.")
        home_apps.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        notes.append(f"{app_id}: {target}")
    if notes:
        subprocess.run(["update-desktop-database", str(home_apps)], capture_output=True, timeout=10)
    return notes


def _spotify_link(uri: str) -> None:
    """A spotify: link (spotify:search:..., spotify:track:...) handed to Spotify itself.

    The Linux client ignores these links through xdg-open and `spotify --uri` when it is
    already running: the window comes up and the search box stays empty, so "play X"
    timed out and went to Claude every time (~47 s a song). Its MPRIS OpenUri does
    follow them (tried 2026-11-06). Not running yet: start it, then send the link once
    its MPRIS name appears.
    """
    import threading
    import time

    from .media import open_uri

    if open_uri(uri):
        return
    launch_app("spotify_spotify.desktop")   # with the accessibility flag (A11Y_APPS), so its buttons can be clicked

    def follow() -> None:
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            time.sleep(0.5)
            if open_uri(uri):
                time.sleep(1.5)        # a cold start drops a link sent in its first moments
                open_uri(uri)
                return

    threading.Thread(target=follow, name="spotify-link", daemon=True).start()


def launch(target: str) -> None:
    """Open anything: an app, a settings page, a file, a folder, a URL or an app link.
    Raises OSError for a target that only meant something on Windows."""
    if target.startswith("app:"):
        launch_app(target[4:])
        return
    if target.lower().startswith("spotify:"):
        _spotify_link(target)
        return
    if target.startswith("settings:"):
        panel = target[9:]
        _detached(["gnome-control-center", *([panel] if panel else [])])
        return
    if target.startswith("folder:"):
        from .session import folder

        where = Path.home() if target[7:] == "HOME" else folder(target[7:])
        _detached(["xdg-open", str(where)])
        return
    if target.lower().startswith("ms-settings:"):
        panel = _MS_SETTINGS.get(target.split(":", 1)[1].lower(), "")
        _detached(["gnome-control-center", *([panel] if panel else [])])
        return
    if target.lower().startswith("shell:") or target.lower().endswith((".exe", ".lnk", ".msc", ".cmd")):
        raise OSError(f"{target} is a Windows target; this is Linux now (re-index with `nova sysindex index --full`)")
    expanded = os.path.expanduser(os.path.expandvars(target))
    if expanded.lower().startswith(("http://", "https://")) and open_in_chrome(expanded):
        return
    _detached(["xdg-open", expanded])


CHROME_PROFILE = {"name": "Default"}   # set from [browser] chrome_profile at start-up


def _chrome() -> str:
    return shutil.which("google-chrome") or shutil.which("google-chrome-stable") or ""


def open_in_chrome(url: str, profile: str = "") -> bool:
    """A web page in the owner's own Chrome profile, never a blank one. xdg-open would
    pick whichever profile was used last, which on a shared Chrome is someone else's."""
    chrome = _chrome()
    if not chrome:
        return False
    _detached([chrome, f"--profile-directory={profile or CHROME_PROFILE['name']}", url])
    return True


def start_chrome() -> bool:
    """The owner's own Chrome with no page named, so Nova's extension can check in."""
    chrome = _chrome()
    if chrome:
        _detached([chrome, f"--profile-directory={CHROME_PROFILE['name']}"])
    return bool(chrome)


def use_chrome_profile(name: str) -> None:
    """Which profile is the owner's: [browser] chrome_profile, at start-up."""
    CHROME_PROFILE["name"] = name or "Default"


FILE_MANAGER = "Files"
EXAMPLE_APP = "gnome-calculator"
INSTALL_GITHUB_CLI = "nova linux root apt-install gh"
_FOREIGN = re.compile(r"^(?:shell:|ms-settings:|ms-|%\w+%)|\\\\|\.exe\b|\.cmd\b", re.I)


def foreign_target(value: str) -> str:
    """Why this app, path or link can't open here because it belongs to the other system; "" if it can."""
    return "is a Windows path or link" if _FOREIGN.search(value) else ""


SPOTIFY_SEARCH_LINKS = False   # Spotify's Linux client ignores spotify:search:
# For Playwright: a separate profile, so it never fights the owner's running Chrome.
BROWSERS = [Path("/usr/bin/google-chrome"), Path("/usr/bin/google-chrome-stable"),
            Path("/usr/bin/chromium"), Path("/snap/bin/chromium")]
BROWSER_PROFILE = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "nova" / "browser-profile"


def settings(page: str) -> bool:
    """Open one page of GNOME's Settings, by the name a person says."""
    panel = SETTINGS_PAGES.get(page)
    if not panel:
        return False
    launch(f"settings:{panel}")
    return True


def terminal(folder: str, command: list[str]) -> None:
    """Run a command in a new terminal window, in a folder."""
    if shutil.which("ptyxis"):
        _detached(["ptyxis", "--new-window", "-d", folder, "--", *command])
    else:
        _detached(["gnome-terminal", f"--working-directory={folder}", "--", *command])


def extra_roots() -> list[Path]:
    """The user folders can be renamed or localised (xdg-user-dirs): index them by kind."""
    from .session import folder

    return [folder(kind) for kind in ("DESKTOP", "DOCUMENTS", "DOWNLOAD", "PICTURES", "MUSIC", "VIDEOS")]


def reveal(path: str) -> None:
    """Open the folder with the file selected, as Explorer's /select did."""
    from . import bus

    uri = "file://" + quote(str(Path(path).resolve()))
    try:
        bus.call("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                 "org.freedesktop.FileManager1", "ShowItems", "ass", ([uri], ""), 3000)
        return
    except bus.BusError:
        pass
    _detached(["nautilus", "--select", str(path)])


def trash(path: str) -> bool:
    """Into the Trash, never a permanent delete (the Recycle Bin rule, kept)."""
    try:
        return subprocess.run(["gio", "trash", "--", str(path)], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
