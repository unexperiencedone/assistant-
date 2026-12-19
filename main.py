"""Voice assistant that sends what you say to Claude Code (or Antigravity).

    python main.py                      # talk to it: canvas in the browser + terminal dashboard
    python main.py --mode window        # canvas in a native window, with a tray icon
    python main.py --tray               # start hidden in the tray (what autostart uses)
    python main.py --text               # type instead of talking
    python main.py demo                 # scripted canvas demo: no mic, no Claude usage
    python main.py ui controls "Calculator"     # list / click / type into desktop app controls
    python main.py macro run "calculator demo"  # run an automation from automations/
    python main.py web open https://example.com # drive your Chrome through the Nova extension
    python main.py usage [--days 7|--all]       # tokens spent and saved (assistant/usage)
    python main.py linkedin auth|status|scan|draft|seed|mark|ledger   # projects -> LinkedIn
    python main.py youtube make|brief|stage|pending                   # project explainer videos -> YouTube
    python main.py sysindex find "invoice"      # local index CLI
    python main.py mail auth|check [hours] # important mail, no model (assistant/mail)
    python main.py delivery [days]       # are delivery tags used and performed? (persona/tagcheck.py)
    python main.py voice-check          # is this still the same Nova? (assistant/persona/drift.py)
    python main.py autostart install|remove|status
    python main.py linux setup|status|install-root|root <action>   # GNOME wiring (docs/linux.md)
    python main.py permissions [list] | on|ask|off <name>          # what Nova may do here

Works from any folder, from `python -m assistant`, and as the packaged Nova.exe / nova-cli.exe.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importable from any working directory

if sys.platform.startswith("linux"):
    # Nova reads other apps' accessibility trees (assistant/linux/a11y.py) from worker
    # threads. GTK's own bridge, loaded for Nova's window, would use the same libatspi
    # connection from the main thread, and libatspi is not thread-safe: the overlay's first
    # probe aborted the process ("dbind-ERROR: Couldn't connect to accessibility bus").
    # Nothing needs to read Nova's own windows that way, so GTK's bridge stays out.
    # Only for Nova itself: every app Nova starts must get these back off, or it starts
    # with accessibility switched off and Nova cannot click inside it (assistant/paths.py
    # child_env; GNOME Calculator opened by an automation had no tree, 2026-11-14).
    _hidden = [name for name, value in (("NO_AT_BRIDGE", "1"), ("GTK_A11Y", "none")) if name not in os.environ]
    for _name, _value in (("NO_AT_BRIDGE", "1"), ("GTK_A11Y", "none")):
        os.environ.setdefault(_name, _value)
    os.environ["NOVA_SELF_ONLY_ENV"] = ",".join(_hidden)
    # Started at login by systemd, or from the app grid, Nova gets the session's PATH,
    # which lacks ~/.local/bin until a login shell adds it: `claude` lives there, so every
    # Claude turn failed with "I can't find the Claude Code command 'claude'".
    _path = os.environ.get("PATH", "").split(os.pathsep)
    for _extra in (Path.home() / ".local" / "bin", Path.home() / "bin"):
        if _extra.is_dir() and str(_extra) not in _path:
            _path.insert(0, str(_extra))
    os.environ["PATH"] = os.pathsep.join(p for p in _path if p)

# Numpy's OpenBLAS starts one thread per core (20 here) on its first matrix product and
# keeps them spinning between calls. The voiceprint's filterbank does one per piece of
# audio, so a room with a TV in it held Nova at 350-460 % CPU and the laptop at 92 °C
# (2026-12-05). Two threads are plenty for Nova's small products. Set before numpy is
# imported anywhere, and only for Nova: programs it starts get them taken back off.
_limits = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "RAYON_NUM_THREADS")
_mine = [name for name in _limits if name not in os.environ]
for _name in _mine:
    os.environ[_name] = "2"
if _mine:
    os.environ["NOVA_SELF_ONLY_ENV"] = ",".join(
        filter(None, os.environ.get("NOVA_SELF_ONLY_ENV", "").split(",") + _mine))


def _ensure_output_streams() -> Path | None:
    """A windowed .exe (or pythonw) has no console: send output to a log file instead."""
    if sys.stdout is not None and sys.stderr is not None:
        if sys.platform == "win32":
            sys.stdout.reconfigure(encoding="utf-8")  # rich symbols on older consoles
        return None
    if sys.platform.startswith("linux"):   # the XDG state dir: ~/.local/state/nova/nova.log
        log_dir = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "nova"
    else:
        log_dir = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Nova"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "nova.log"
    stream = open(log_path, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or stream
    sys.stderr = sys.stderr or stream
    return log_path


def parse_args(argv: list[str]) -> argparse.Namespace:
    from assistant.config import DEFAULT_CONFIG

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="path to the settings file")
    parser.add_argument("--text", action="store_true", help="type commands instead of using the microphone")
    parser.add_argument("--mode", choices=["browser", "window", "tray", "widgets"],
                        help="canvas in the browser, a native window, start hidden in the tray, "
                             "or the floating button + panel + mini monitor (widgets)")
    parser.add_argument("--tray", action="store_const", const="tray", dest="mode", help="shortcut for --mode tray")
    parser.add_argument("--backend", choices=["claude", "antigravity"], help="agent CLI to start with")
    parser.add_argument("--workspace", help="folder the agent CLI works in")
    parser.add_argument("--no-web", action="store_true", help="disable the canvas server (browser mode only)")
    parser.add_argument("--no-browser", action="store_true", help="don't open the browser automatically")
    parser.add_argument("--no-dashboard", action="store_true", help="plain terminal output instead of the live dashboard")
    return parser.parse_args(argv)


def _bring_existing_instance_forward(port: int) -> None:
    """A second launch asks the first one to show itself. That is a request like any
    other now, so it carries the same shared secret."""
    import urllib.request

    from assistant.paths import APP_DIR
    from assistant.ui import auth

    token = auth.read(APP_DIR / "data" / "nova_token")
    headers = {auth.HEADER_NAME: token} if token else {}
    try:
        urllib.request.urlopen(
            urllib.request.Request(f"http://127.0.0.1:{port}/api/show", method="POST", headers=headers),
            timeout=3)
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    log_path = _ensure_output_streams()

    # Sub-commands shared by `python main.py ...` and nova-cli.exe.
    if argv and argv[0] == "sysindex":
        from assistant.system.__main__ import main as sysindex_main

        return sysindex_main(argv[1:])
    if argv and argv[0] in ("ui", "macro", "word", "web"):
        from assistant.automation.__main__ import macro_main, ui_main, web_main, word_main

        return {"ui": ui_main, "macro": macro_main, "word": word_main, "web": web_main}[argv[0]](argv[1:])
    if argv and argv[0] == "models":
        from assistant.agents.chat_api import GroqAgent, OpenRouterAgent, list_models
        from assistant.config import load_settings

        settings = load_settings()
        which = (argv[1] if len(argv) > 1 else "groq").lower()
        agent_type = OpenRouterAgent if which.startswith("open") else GroqAgent
        config = settings.agents.openrouter if agent_type is OpenRouterAgent else settings.agents.groq
        print(list_models(agent_type(config, settings.workspace, False, settings.assistant.name)))
        return 0
    if argv and argv[0] == "ask":
        from assistant.clarify.__main__ import main as ask_main

        return ask_main(argv[1:])
    if argv and argv[0] == "commands":
        from assistant.commands.__main__ import main as commands_main

        return commands_main(argv[1:])
    if argv and argv[0] == "usage":
        from assistant.usage.__main__ import main as usage_main

        return usage_main(argv[1:])
    if argv and argv[0] == "youtube":
        from assistant.publish.video_cli import main as youtube_main

        return youtube_main(argv[1:])
    if argv and argv[0] == "linkedin":
        from assistant.publish.__main__ import main as linkedin_main

        return linkedin_main(argv[1:])
    if argv and argv[0] == "memory":
        from assistant.afterthought.__main__ import main as memory_main

        return memory_main(argv[1:])
    if argv and argv[0] == "driver":
        from assistant.driver.__main__ import main as driver_main

        return driver_main(argv[1:])
    if argv and argv[0] == "schedule":
        from assistant.schedule.__main__ import main as schedule_main

        return schedule_main(argv[1:])
    if argv and argv[0] == "linux":
        from assistant.linux.setup import main as linux_main

        return linux_main(argv[1:])
    if argv and argv[0] == "permissions":
        from assistant.permissions import main as permissions_main

        return permissions_main(argv[1:])
    if argv and argv[0] == "stats":
        from assistant.stats import main as stats_main

        return stats_main(argv[1:])
    if argv and argv[0] == "creator":
        # Shell only, on purpose: nothing said to Nova and no tool can make a voice the
        # creator's (assistant/audio/voiceid.py: CreatorVoice).
        from pathlib import Path

        from assistant.audio.voiceid import CreatorVoice, VoiceID
        from assistant.config import load_settings

        settings = load_settings()

        def from_data(value: str) -> Path:
            path = Path(value).expanduser()
            return path if path.is_absolute() else settings.base_dir / path

        vid = settings.voice_id
        creator = CreatorVoice(from_data(vid.creator_profile), vid.creator_threshold)
        action = argv[1] if len(argv) > 1 else "status"
        if action == "enrol":
            voice = VoiceID(from_data(vid.model), from_data(vid.profile), from_data(vid.log))
            print(creator.enrol_from(voice, settings.assistant.creator))
        elif action == "status":
            print(creator.status())
        else:
            print("usage: nova creator [status|enrol]   (to remove: move the creator_profile file to the Trash)")
            return 2
        return 0
    if argv and argv[0] in ("voice-check", "voicecheck"):
        from assistant.persona.__main__ import main as drift_main

        return drift_main(argv[1:])
    if argv and argv[0] == "social":
        from assistant.social.__main__ import main as social_main

        return social_main(argv[1:])
    if argv and argv[0] == "proactive":
        from assistant.proactive.__main__ import main as proactive_main

        return proactive_main(argv[1:])
    if argv and argv[0] == "mail":
        from assistant.mail import main as mail_main

        return mail_main(argv[1:])
    if argv and argv[0] == "delivery":
        from assistant.paths import APP_DIR
        from assistant.persona.tagcheck import report

        print(report(APP_DIR / "data" / "delivery.jsonl", float(argv[1]) if len(argv) > 1 else 7))
        return 0
    if argv and argv[0] == "voices":
        from assistant.audio.tts import list_installed_voices

        print(list_installed_voices())
        return 0
    if argv and argv[0] == "demo":
        from assistant.ui.demo import main as demo_main

        return demo_main(argv[1:])
    if argv and argv[0] == "autostart":
        from assistant.autostart import main as autostart_main

        return autostart_main(argv[1:])

    args = parse_args(argv)
    from assistant.config import load_settings
    from assistant.ui.win32 import acquire_single_instance

    settings = load_settings(args.config)
    if args.mode:
        settings.ui.mode = args.mode
    if args.backend:
        settings.agents.default = args.backend
    if args.workspace:
        settings.agents.workspace = args.workspace
    if args.no_web:
        settings.ui.web_dashboard = False
    if args.no_browser:
        settings.ui.open_browser = False
    if args.no_dashboard or log_path:
        settings.ui.terminal_dashboard = False

    if not args.text and not acquire_single_instance():
        # Nova is already running (e.g. started at logon): show it instead of starting a second copy.
        _bring_existing_instance_forward(settings.ui.web_port)
        print("Nova is already running; brought its window forward.")
        return 0

    if sys.platform.startswith("linux"):
        # Connect to the accessibility bus here, on the main thread, before any worker thread
        # or GTK starts. The activity collector's first probe from its own thread, racing
        # GTK's start-up on the main thread, aborted the whole process (a libatspi g_error
        # can't be caught) a few seconds after the window opened.
        from assistant.linux import a11y

        a11y.atspi()

    from assistant.app import VoiceAssistant
    from assistant.ui import identity

    # Before any window: the taskbar and notifications say Nova, not Python 3.11.
    identity.set_app_id()
    identity.ensure_shortcut()

    assistant = VoiceAssistant(settings, text_mode=args.text)
    assistant.run()
    if assistant.shell:
        # Nova's own cleanup is done (window closed, agent stopped, index committed). Normal
        # interpreter teardown then spends ~15 s finalizing the .NET runtime pywebview loads
        # for WebView2, so skip it.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
