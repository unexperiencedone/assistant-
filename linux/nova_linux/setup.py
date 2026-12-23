"""`python main.py linux setup|status`: the one-time wiring Nova needs on GNOME.

    setup    everything that needs no root, done in one go and safe to re-run:
             - accessibility on (Chromium/Electron apps then publish their controls)
             - Nova's GNOME Shell extension installed and marked enabled
             - the `nova` command in ~/.local/bin
             - nova.desktop (Activities, dock icon)
             - starting at login (a systemd user service, in widgets or tray mode)
             - Ctrl+Alt+N / Ctrl+Alt+H as GNOME shortcuts
             - the local Piper voice
    status   what is in place and what is still missing, one line each

What it cannot do itself is print as "Still to do": logging out and back in once (a
Wayland session only loads a newly installed extension at login), restarting apps that
were open before accessibility was on, and the root helper, which needs sudo once.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from assistant.paths import APP_DIR
from .about import LAUNCHER
from . import a11y, bus, shell

EXTENSION_SRC = APP_DIR / "linux" / "gnome-shell" / shell.UUID


def extension_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "gnome-shell" / "extensions" / shell.UUID


def _gsettings(*args: str) -> str:
    try:
        return subprocess.run(["gsettings", *args], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def accessibility_on() -> bool:
    return _gsettings("get", "org.gnome.desktop.interface", "toolkit-accessibility") == "true"


def enable_accessibility() -> None:
    _gsettings("set", "org.gnome.desktop.interface", "toolkit-accessibility", "true")


def install_extension() -> str:
    """Link the extension from the repo (so a `git pull` updates it) and mark it enabled.
    Enabling through gsettings works before GNOME has seen it; `gnome-extensions enable`
    would refuse until the next login."""
    target = extension_dir()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() or target.exists():
        if target.resolve() != EXTENSION_SRC.resolve():
            if target.is_symlink():
                target.unlink()
            else:
                shutil.rmtree(target)   # an older copy of our own extension, never anyone else's
    if not target.exists():
        target.symlink_to(EXTENSION_SRC, target_is_directory=True)
    raw = _gsettings("get", "org.gnome.shell", "enabled-extensions")
    raw = raw[3:].strip() if raw.startswith("@as") else raw
    try:
        import ast

        enabled = list(ast.literal_eval(raw or "[]"))
    except (ValueError, SyntaxError):
        enabled = []
    if shell.UUID not in enabled:
        _gsettings("set", "org.gnome.shell", "enabled-extensions", repr(enabled + [shell.UUID]))
    subprocess.run(["gnome-extensions", "enable", shell.UUID], capture_output=True, timeout=10)
    return str(target)


def write_launcher() -> Path:
    LAUNCHER.parent.mkdir(parents=True, exist_ok=True)
    LAUNCHER.write_text(f'#!/bin/sh\n# Nova ({APP_DIR}): written by `main.py linux setup`.\n'
                        f'exec "{sys.executable}" "{APP_DIR / "main.py"}" "$@"\n', encoding="utf-8")
    LAUNCHER.chmod(0o755)
    return LAUNCHER


def setup(settings) -> int:
    from . import hotkeys, identity, voices

    print("Setting Nova up on this desktop...")
    enable_accessibility()
    print("  accessibility: on (restart Chrome, VS Code, Claude and Spotify once so they publish their controls)")
    print(f"  GNOME Shell extension: {install_extension()}")
    print(f"  command: {write_launcher()}  (try: nova sysindex stats)")
    if str(LAUNCHER.parent) not in os.environ.get("PATH", "").split(":"):
        print(f"    note: {LAUNCHER.parent} isn't on PATH in this shell; it is after the next login on Ubuntu")
    print(f"  app entry: {identity.desktop_path() if identity.ensure_entry() else 'could not be written'}")
    from .apps import write_a11y_overrides

    for note in write_a11y_overrides():
        print(f"  automatable launcher: {note}")
    ok, message = identity.autostart_install()
    print(f"  start at login: {message}")
    token_file = APP_DIR / getattr(settings.ui, "token_file", "data/nova_token")
    for note in hotkeys.install(settings, int(settings.ui.web_port), token_file):
        print(f"  shortcut {note}")
    try:
        model = voices.download_piper(getattr(settings.voice, "local_voice", "") or voices.DEFAULT_PIPER,
                                      APP_DIR / "data" / "models" / "piper")
        print(f"  local voice: {model.name}")
    except Exception as error:
        print(f"  local voice: not downloaded ({error}); speech-dispatcher will be used")
    print()
    return status(settings)


def status(settings) -> int:
    from . import identity, root

    rows: list[tuple[bool, str, str]] = []
    rows.append((os.environ.get("XDG_SESSION_TYPE") == "wayland",
                 "GNOME on Wayland", os.environ.get("XDG_CURRENT_DESKTOP", "?") + " / " + os.environ.get("XDG_SESSION_TYPE", "?")))
    rows.append((accessibility_on(), "accessibility on", "nova linux setup"))
    rows.append((a11y.atspi() is not None, "AT-SPI (controls in apps)", "sudo apt install gir1.2-atspi-2.0"))
    installed = extension_dir().exists()
    running = shell.available()
    rows.append((running, "Nova Shell extension running",
                 "log out and back in once" if installed else "nova linux setup, then log out and back in"))
    rows.append((bus.has_name("org.kde.StatusNotifierWatcher"), "tray area (AppIndicator extension)",
                 "gnome-extensions enable ubuntu-appindicators@ubuntu.com"))
    rows.append((shutil.which("pw-record") is not None, "PipeWire microphone/speaker", "sudo apt install pipewire-bin"))
    rows.append((LAUNCHER.exists(), "`nova` command", "nova linux setup"))
    rows.append((identity.desktop_path().exists(), "nova.desktop", "nova linux setup"))
    rows.append((identity.unit_path().exists(), "starts at login (nova.service)", "nova autostart install"))
    from . import hotkeys

    rows.append((len(hotkeys.registered()) >= 1, "GNOME shortcuts", "nova linux setup"))
    piper = APP_DIR / "data" / "models" / "piper" / f"{getattr(settings.voice, 'local_voice', '') or 'en_US-lessac-medium'}.onnx"
    rows.append((piper.exists(), "local voice (Piper)", "nova linux setup"))
    rows.append((root.installed(), "root helper (polkit)", f"sudo {sys.executable} {APP_DIR / 'main.py'} linux install-root"))
    rows.append((shutil.which("ffmpeg") is not None, "ffmpeg (video editing)", "sudo apt install ffmpeg"))
    rows.append((shutil.which("claude") is not None, "claude CLI", "npm i -g @anthropic-ai/claude-code"))
    rows.append((shutil.which("agy") is not None, "Antigravity CLI (optional)", "install Antigravity for Linux"))
    rows.append((shutil.which("tailscale") is not None, "Tailscale (phone)", "curl -fsSL https://tailscale.com/install.sh | sh"))
    width = max(len(name) for _ok, name, _fix in rows)
    todo = 0
    for ok, name, fix in rows:
        print(f"  {'ok ' if ok else '-- '} {name.ljust(width)}  {'' if ok else '-> ' + fix}")
        todo += 0 if ok else 1
    print(f"\n{todo} thing{'s' if todo != 1 else ''} still to do." if todo else "\nEverything is in place.")
    return 0


def main(argv: list[str]) -> int:
    from assistant.config import load_settings

    settings = load_settings()
    command = argv[0] if argv else "status"
    if command == "setup":
        return setup(settings)
    if command == "status":
        return status(settings)
    if command == "install-root":
        from . import root

        return root.install_cli()
    if command == "root":
        from . import root

        return root.cli(argv[1:])
    print("usage: nova linux setup | status | install-root | root <action> [args]")
    return 2
