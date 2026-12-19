"""Automations: scripted action sequences in automations/*.toml, run by voice.

    name = "Calculator demo"
    description = "Adds 5 + 3 by clicking Calculator's buttons"
    phrases = ["calculator demo", "search wikipedia for {query}"]   # {name} captures words

    [[steps]]
    do = "open"            # open | wait_window | focus | click | click_best | type | keys | read
                           # title | wait_title | wait | say
    app = "Calculator"     # browser_goto | browser_click | browser_fill | browser_press
                           # browser_wait | browser_read | media
    optional = false       # true: skip this step instead of stopping if it fails
    ...

Running one costs no Claude usage and takes seconds. Each step is published to
the event bus, so the canvas lights steps up as they run and shows exactly which
step failed and why. String fields may use {placeholders} from the phrase,
earlier `save_as` results, and `{name_url}` (URL-encoded) variants.
"""

from __future__ import annotations

import re
import sys
import threading
import time
import tomllib
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from typing import Any, Callable

from ..events import EventBus

import logging

log = logging.getLogger("nova.macros")

STEP_LABELS = {
    "open": "Open {app}{target}",
    "wait_window": "Wait for the {title} window",
    "focus": "Focus {window}",
    "click": "Click '{name}{auto_id}' in {window}",
    "find": "Find the {kind} '{query}'",
    "watch": "Keep an eye on it in the background",
    "click_best": "Click the best match for '{query}' in {window}",
    "wait_value": "Wait for '{name}' to show '{contains}'",
    "title": "Note what {window} is showing",
    "wait_title": "Check {window} changed",
    "minimize": "Minimize {window}",
    "type": "Type '{text}'",
    "keys": "Press {keys}",
    "read": "Read {name}{auto_id} from {window}",
    "wait": "Wait {seconds}s",
    "say": "Say: {text}",
    "phone": "On the phone: {action}",
    "browser_goto": "Open {url}",
    "browser_click": "Click '{text}{name}{selector}' on the page",
    "browser_fill": "Fill '{label}{placeholder}{selector}' with '{value}'",
    "browser_press": "Press {key} on the page",
    "browser_wait": "Wait for '{text}{selector}' on the page",
    "browser_read": "Read '{text}{selector}' from the page",
    "media": "Media key: {key}",
    "expect_window": "Check {window} is {state}",
    "expect_media": "Check the player is {expect}",
    "command": "Run `{command}`",
}
# Windows virtual-key codes. pywinauto's send_keys doesn't know the media keys, so these go through press_vk.
MEDIA_KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2, "play": 0xB3, "pause": 0xB3,
              "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}
# Which media player each song automation plays on, for the files written before the
# `player` key existed. "chromium" is how Chrome's tabs name themselves on MPRIS.
PLAYERS = {"play_song": "spotify", "play_on_youtube": "chromium", "play_on_yt_music": "chromium"}
_FILLER = re.compile(r"^(?:please\s+|can you\s+|could you\s+|hey\s+|ok(?:ay)?\s+|run\s+(?:the\s+)?|do\s+(?:the\s+)?)+", re.I)


from ..normalise import normalise   # the clean-up every matcher shares
from .outcome import FAILED, UNVERIFIED, VERIFIED, Outcome, done_in_words, honest, is_act, is_check, media_settled, media_state


class MacroError(RuntimeError):
    pass


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return ""


@dataclass
class Macro:
    name: str
    description: str
    phrases: list[str]
    steps: list[dict[str, Any]]
    path: Path
    # Words dropped from every captured value ("play perfect music" -> "perfect"). A value
    # left empty means the phrase didn't match: "play the music" is not a search for "the".
    ignore_words: list[str] = field(default_factory=list)
    # Another automation (its file name, without .toml) that gets the same request when
    # this one fails: Spotify that doesn't start playing hands the song to YT Music.
    fallback: str = ""
    # What "finished" looks like, in words, for an agent that has to take over
    # ("Spotify's title shows a track name"). Optional: the check steps are named otherwise.
    done: str = ""
    # Run without taking the screen: pages load in a background tab, and whatever window
    # was in front is put back in front afterwards ("play a song" should not take over the
    # screen, owner, 2026-11-14).
    background: bool = False
    # The media player this automation plays on ("spotify", "chromium" for YouTube and YT
    # Music in Chrome). Every other player that is playing is paused first.
    player: str = ""
    _patterns: list[re.Pattern[str]] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        for phrase in self.phrases + [self.name, self.path.stem.replace("_", " ")]:
            parts = re.split(r"(\{\w+\})", _normalize(normalise(phrase).text))
            regex = "".join(f"(?P<{p[1:-1]}>.+?)" if re.fullmatch(r"\{\w+\}", p) else re.escape(p) for p in parts)
            self._patterns.append(re.compile(rf"^{regex}(?:\s+(?:automation|macro|script|routine))?$", re.I))

    def match(self, utterance: str) -> dict[str, str] | None:
        text = _FILLER.sub("", _normalize(normalise(utterance).text))
        for pattern in self._patterns:
            m = pattern.match(text)
            if m:
                values = {k: self._clean(v) for k, v in m.groupdict().items()}
                if all(values.values()) and not any(_only_filler(v) for v in values.values()):
                    return values
        return None

    def _clean(self, value: str) -> str:
        drop = {w.lower() for w in self.ignore_words}
        return " ".join(w for w in value.split() if w.lower() not in drop)

    def describe(self, step: dict[str, Any], values: dict[str, str]) -> str:
        template = STEP_LABELS.get(step.get("do", ""), step.get("do", "step"))
        fields = _SafeDict({k: _render(str(v), values) for k, v in step.items()})
        fields["target"] = f" {fields['target']}" if fields.get("target") and not fields.get("app") else ""
        if step.get("label"):
            return step["label"]
        label = " ".join(template.format_map(fields).replace("''", "").split())
        # Values saved by earlier steps don't exist yet when the plan is drawn.
        return re.sub(r"\{(\w+)\}", lambda m: m.group(1).replace("_", " "), label)


# Words that fill a slot without naming anything. "pull up some news" matched "pull up
# {topic} news" with the topic "some"; "hide yourself" matched "hide {app}" with the app
# "yourself" (golden set, 2026-11-14). A value made only of these is no value.
_FILLER_VALUES = {"some", "any", "the", "a", "an", "me", "it", "this", "that", "them", "yourself", "itself",
                  "something", "anything", "one"}


def _only_filler(value: str) -> bool:
    return bool(value) and all(word.lower() in _FILLER_VALUES for word in value.split())


def _front_window() -> dict | None:
    """The window in front now (Linux, GNOME Shell), to put back when a background run ends."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        from ..linux import shell

        return shell.focused()
    except Exception:
        return None


def _restore_front(front: dict) -> None:
    try:
        from ..linux import shell

        now = shell.focused() or {}
        if front.get("id") and now.get("id") != front.get("id"):
            shell.activate(int(front["id"]))
    except Exception:
        pass


def _minimized(win: Any) -> bool:
    if getattr(win, "shell_id", None):
        from ..linux import shell

        return any(int(w.get("id") or 0) == int(win.shell_id) and w.get("minimized") for w in shell.windows())
    value = getattr(win, "is_minimized", None)
    try:
        return bool(value()) if callable(value) else bool(value)
    except Exception:
        return False


def _focused(win: Any) -> bool:
    if getattr(win, "shell_id", None):
        # Linux: GNOME Shell knows which window is in front (linux/shell.py).
        from ..linux import shell

        front = shell.focused() or {}
        return int(front.get("id") or 0) == int(win.shell_id)
    for attr in ("has_focus", "is_active", "focused"):
        value = getattr(win, attr, None)
        if callable(value):
            try:
                return bool(value())
            except Exception:
                return False
        if value is not None:
            return bool(value)
    return False


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s{}'-]", " ", text.lower()).split())


def _render(template: str, values: dict[str, str]) -> str:
    """Fill {placeholders} we have values for; leave everything else, e.g. key names like {ENTER}."""
    return re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), template)


def load_macros(folder: Path) -> list[Macro]:
    macros = []
    for path in sorted(folder.glob("*.toml")):
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            steps = data.get("steps", [])
            unknown = [s.get("do") for s in steps if s.get("do") not in STEP_LABELS]
            if unknown:
                raise MacroError(f"unknown step types {unknown}")
            macros.append(Macro(data.get("name", path.stem), data.get("description", ""),
                                list(data.get("phrases", [])), steps, path,
                                list(data.get("ignore_words", [])), str(data.get("fallback", "")),
                                str(data.get("done", "")), bool(data.get("background", False)),
                                str(data.get("player", ""))))
        except (OSError, tomllib.TOMLDecodeError, MacroError) as exc:
            print(f"[automations] skipping {path.name}: {exc}")
    return macros


class MacroRunner:
    """Runs one automation at a time on its own thread (UI Automation and Playwright
    both need a consistent thread), publishing progress for the canvas."""

    def __init__(self, bus: EventBus, open_app: Callable[[str], bool], say: Callable[[str], None],
                 phone: Any = None, watches: Any = None) -> None:
        self.bus = bus
        self.open_app = open_app
        self.say = say
        self.phone = phone  # assistant.phone.PhoneBridge, for do = "phone" steps
        self.watches = watches  # assistant.automation.watch.WatchService, for do = "watch" steps
        self._busy = threading.Lock()
        self._browser = None  # kept between runs: connecting costs a driver process launch
        self._local = None    # the local index, for `find` steps
        # Every run happens on this one thread. Playwright's sync API is bound to the thread
        # that started it, so a kept browser used from a fresh thread per run fails with
        # "cannot switch to a different thread (which happens to have exited)".
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="automation")
        self._worker_ident: int | None = None
        self._background = False    # the automation running now asked not to take the screen
        self._media_before: dict[str, str] = {}   # the player when the run began, for expect_media

    @property
    def running(self) -> bool:
        return self._busy.locked()

    def start(self, macro: Macro, params: dict[str, str], utterance: str = "") -> bool:
        if not self._busy.acquire(blocking=False):
            return False
        self._worker.submit(self._thread_main, macro, params, utterance)
        return True

    def _on_worker(self, fn: Callable[..., Any], *args: Any) -> Any:
        if threading.get_ident() == self._worker_ident:
            return fn(*args)
        return self._worker.submit(fn, *args).result()

    def _thread_main(self, macro: Macro, params: dict[str, str], utterance: str) -> None:
        self._worker_ident = threading.get_ident()
        try:
            import comtypes

            comtypes.CoInitialize()
        except Exception:
            pass
        try:
            self._run(macro, params, utterance)
        finally:
            self._busy.release()

    def run(self, macro: Macro, params: dict[str, str], utterance: str = "") -> tuple[bool, str]:
        return self._on_worker(self._run, macro, params, utterance)

    last_outcome: Outcome | None = None   # how the last run ended (assistant/automation/outcome.py)

    def _run(self, macro: Macro, params: dict[str, str], utterance: str = "",
             fell_from: str = "") -> tuple[bool, str]:
        self._worker_ident = threading.get_ident()
        values: dict[str, str] = {}
        for key, value in params.items():
            values[key] = value
            values[f"{key}_url"] = urllib.parse.quote_plus(value)
        labels = [macro.describe(step, values) for step in macro.steps]
        self.bus.publish("route", utterance=utterance or macro.name, route="macro", name=macro.name, steps=labels)
        started = time.time()
        self._media_before = media_state() if any(s.get("do") == "expect_media" for s in macro.steps) else {}
        self._one_player(macro)
        self._background = macro.background
        front = _front_window() if macro.background else None
        browser = None  # chosen at the first browser step, then kept for the whole run
        said = ""
        completed: list[str] = []
        last_act = ""            # the label of the last step that changed something
        last_act_step: dict[str, Any] | None = None
        checked = False          # a check passed since that step
        try:
            for index, step in enumerate(macro.steps):
                self.bus.publish("macro_step", index=index, status="running", detail="")
                if step["do"] == "say" and last_act and not checked:
                    # A success line after an action nobody looked at would claim what was
                    # not seen: say the honest version instead (outcome.py).
                    line = honest(last_act_step)
                    self.say(line)
                    said = line
                    self.bus.publish("macro_step", index=index, status="done", detail=f"not confirmed: {line}")
                    continue
                try:
                    if step["do"].startswith("browser_") and browser is None:
                        browser = self._pick_browser()
                    detail = self._execute(step, values, browser) or ""
                except Exception as exc:  # report which step failed and why, then stop
                    message = str(exc).splitlines()[0][:200] or exc.__class__.__name__
                    if step.get("optional"):  # e.g. a button that only exists at some window sizes
                        self.bus.publish("macro_step", index=index, status="done", detail=f"skipped: {message}")
                        continue
                    self.bus.publish("macro_step", index=index, status="failed", detail=message)
                    outcome = Outcome(FAILED, macro.name, index + 1, labels[index], message, dict(params),
                                      completed, said, done_in_words(macro))
                    summary = outcome.summary(time.time() - started)
                    backup = self._fallback(macro) if not fell_from else None
                    if backup is not None:
                        # No announcement: the request quietly goes to the other automation,
                        # and only if that fails too does anyone hear about it.
                        self.bus.log(f"{summary}; trying {backup.name} instead", "warn")
                        return self._run(backup, params, utterance, fell_from=macro.name)
                    self.last_outcome = outcome
                    # Structured fields let Controller hand the request to an agent that carries
                    # on from here, then ask it to patch the automation file.
                    self.bus.publish("macro_done", ok=False, state=FAILED, text=summary, name=macro.name,
                                     path=str(macro.path), step=index + 1, error=message, label=labels[index],
                                     completed=list(completed), values=dict(values), done=outcome.done)
                    self.bus.log(summary, "warn")
                    self.say(f"{macro.name} failed at step {index + 1}. The canvas shows why.")
                    return False, summary
                self.bus.publish("macro_step", index=index, status="done", detail=detail)
                completed.append(f"{labels[index]}: {detail}" if detail else labels[index])
                if is_act(step):
                    last_act, checked = labels[index], is_check(step)   # media with expect checks itself
                    last_act_step = {k: _render(v, values) if isinstance(v, str) else v for k, v in step.items()}
                elif is_check(step):
                    checked = True
                if step["do"] == "say":
                    said = detail
            state = VERIFIED if checked or not last_act else UNVERIFIED
            outcome = Outcome(state, macro.name, values=dict(values), completed=completed, said=said,
                              done=done_in_words(macro))
            self.last_outcome = outcome
            summary = outcome.summary(time.time() - started)
            if state == UNVERIFIED:
                self.bus.log(f"{macro.name}: ran, but no step checked the result after '{last_act}'", "warn")
            self.bus.publish("macro_done", ok=True, state=state, text=summary, name=macro.name,
                             completed=list(completed), values=dict(values))
            return True, summary
        finally:
            if front is not None:
                _restore_front(front)
            self._background = False
            if self._browser is not None:
                self._browser.release()  # keep the connection for the next automation

    @staticmethod
    def _one_player(macro: Macro) -> None:
        """Two songs at once is never wanted: before a song starts on one player, any
        other that is playing is paused (owner, 2026-11-14). Works for the live files
        that predate the `player` key through PLAYERS."""
        player = macro.player or PLAYERS.get(macro.path.stem, "")
        if not player or not sys.platform.startswith("linux"):
            return
        try:
            from ..linux import media

            media.pause_others(player)
        except Exception as exc:     # never stop a song for this
            log.debug("couldn't pause the other players: %s", exc)

    @staticmethod
    def _fallback(macro: Macro) -> Macro | None:
        if not macro.fallback:
            return None
        path = macro.path.parent / f"{macro.fallback}.toml"
        found = [m for m in load_macros(macro.path.parent) if m.path == path] if path.exists() else []
        if not found:
            print(f"[automations] {macro.name} names a fallback {path.name} that doesn't load")
        return found[0] if found else None

    def _find(self, query: str, kind: str = "folder") -> str | None:
        """The best indexed match for `query`, opened on first use (the index is local)."""
        if self._local is None:
            from ..config import load_settings
            from ..system import LocalSystem

            settings = load_settings()
            self._local = LocalSystem(settings.local, settings.base_dir)
        hits = self._local.find(query, kind=kind or None, limit=1)
        return str(hits[0].path) if hits else None

    def _pick_browser(self):
        """Your own Chrome through the Nova extension when it's connected; otherwise the
        Playwright browser, kept between runs because connecting costs a driver launch."""
        from .extension import BRIDGE, ExtensionBrowser

        if BRIDGE.usable():
            return ExtensionBrowser()
        if BRIDGE.driver == "extension":
            raise RuntimeError("The Nova extension isn't connected, and [browser] driver says to use only it.")
        if self._browser is None:
            from .browser import Browser

            self._browser = Browser()
        return self._browser

    def close(self) -> None:
        def detach() -> None:
            if self._browser is not None:
                self._browser.detach()
                self._browser = None

        self._on_worker(detach)
        self._worker.shutdown(wait=False)

    def _execute(self, step: dict[str, Any], values: dict[str, str], browser) -> str:
        from . import desktop

        s = {k: _render(v, values) if isinstance(v, str) else v for k, v in step.items()}
        kind = s["do"]
        timeout = float(s.get("timeout", 10))
        if kind == "watch":
            # Hand the rest to the watch service and return: the app does the work in the
            # background, and Nova says when it is done or needs you (automation/watch.py).
            if self.watches is None:
                return "not watched (no watch service in this run)"
            from .watch import WatchSpec

            def listed(key: str) -> list[str]:
                return [_render(str(p), values) for p in s.get(key, [])]

            job = self.watches.start(WatchSpec(
                label=s.get("job") or s.get("window", "the app"),   # how it is named out loud
                window=s["window"], working=listed("working"), done=listed("done"),
                needs_you=listed("needs_you"), review=listed("review"), folder=s.get("folder", ""),
                max_minutes=float(s.get("max_minutes", 45))))
            return f"watching in the background ({job.id})"
        if kind == "find":
            # A folder or file by the name it was called, from the local index: what
            # "open the school website in antigravity" needs before anything opens it.
            path = self._find(s["query"], s.get("kind", "folder"))
            if not path:
                raise MacroError(f"couldn't find a {s.get('kind', 'folder')} called {s['query']}")
            name = s.get("save_as", "found")
            values[name] = path
            from ..paths import any_path

            values[f"{name}_name"] = any_path(path).name
            return path
        if kind == "open" and s.get("program"):
            # A program with arguments ("antigravity-ide -n <folder>"); never a shell, so a
            # slot value can only ever be an argument, not a second command.
            import os
            import subprocess

            program = os.path.expandvars(s["program"])
            args = [_render(str(a), values) for a in s.get("args", [])]
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            from ..paths import child_env

            subprocess.Popen([program, *args], creationflags=flags, stdin=subprocess.DEVNULL, env=child_env(),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return f"started {Path(program).stem} {' '.join(args)}"
        if kind == "open":
            if s.get("app"):
                if not self.open_app(s["app"]):
                    raise MacroError(f"couldn't find an app called {s['app']}")
                return f"opened {s['app']}"
            from ..system.service import launch

            launch(s["target"])
            return f"opened {s['target']}"
        if kind == "phone":
            # The phone, over Tailscale, without a model in the loop. Destructive actions
            # (a text, a call) are not reachable from here: an automation runs unattended,
            # and those are exactly the things that must be asked about first.
            if self.phone is None or not self.phone.configured:
                raise MacroError("the phone bridge isn't set up (phone/README.md)")
            action = s.get("action", "")
            from ..phone import NEEDS_CONFIRMATION, PhoneError

            if action in NEEDS_CONFIRMATION:
                raise MacroError(f"{action} needs confirming, so it cannot run from an automation")
            args = {k: v for k, v in s.items() if k not in ("do", "action", "label", "optional", "timeout")}
            try:
                result = self.phone.call(action, args)
            except PhoneError as exc:
                raise MacroError(str(exc)) from exc
            return " ".join(str(result.get("output", "")).split())[:200]
        if kind == "command":
            # A terminal command from a promoted driver run (driver/promote.py): checked by
            # the driver's policy again, slots passed as environment variables, never asked
            # about -- a command that needs a yes cannot run unattended.
            from ..driver.promote import run_step, spoken

            output = run_step(step["command"], values, s.get("cwd"), float(s.get("timeout", 30)))
            if s.get("contains") and str(s["contains"]).lower() not in output.lower():
                raise MacroError(f"`{s['command'][:60]}` printed '{spoken(output, 60)}', not '{s['contains']}'")
            return self._save(s, values, spoken(output))
        if kind == "wait_window":
            win = desktop.find_window(s["title"], timeout=timeout)
            return win.window_text()
        if kind == "focus":
            return desktop.focus(s["window"]).window_text()
        if kind == "minimize":
            # The compositor's own minimize on Linux (Wayland has no keystroke trick for it);
            # pywinauto's on Windows.
            if not desktop.minimize(s["window"]):
                raise MacroError(f"couldn't minimize {s['window']}")
            return f"minimized {s['window']}"
        if kind == "click":
            label = desktop.click(s["window"], s.get("name", ""), s.get("auto_id", ""), s.get("control_type", ""),
                                  int(s.get("index", 0)), timeout, bool(s.get("exact", False)))
            return f"clicked {label}"
        if kind == "click_best":
            # The control that best matches what was asked for (a search result), never
            # a bare prefix-only one like a player bar's "Play" (desktop.best_match).
            label = desktop.click_best(s["window"], s["query"], s.get("prefix", ""), s.get("control_type", ""),
                                       s.get("exclude", ""), timeout, bool(s.get("fallback_first", False)))
            return f"clicked {label}"
        if kind == "wait_value":
            # Proof the screen shows what was asked for (a search box holding the query),
            # re-sending `reopen` once halfway if it doesn't.
            from ..system.service import launch

            again = (lambda: launch(s["reopen"])) if s.get("reopen") else None
            return desktop.wait_value(s["window"], s["name"], s["contains"], timeout, again)
        if kind == "title":
            return self._save(s, values, desktop.find_window(s["window"], timeout=timeout).window_text())
        if kind == "wait_title":
            # Success is what the window says afterwards, not that a click went through.
            value = desktop.wait_title(s["window"], s.get("changed_from", ""), s.get("ignore", ""), timeout)
            return self._save(s, values, value)
        if kind == "type":
            desktop.type_text(s.get("window", ""), s["text"], s.get("into", ""), s.get("auto_id", ""))
            return ""
        if kind == "keys":
            desktop.send_keys(s.get("window", ""), s["keys"])
            return ""
        if kind == "read":
            value = desktop.read(s["window"], s.get("name", ""), s.get("auto_id", ""))
            if s.get("contains") and str(s["contains"]).lower() not in value.lower():
                raise MacroError(f"{s.get('name') or 'it'} shows '{value[:60]}', not '{s['contains']}'")
            return self._save(s, values, value)
        if kind == "wait":
            time.sleep(float(s.get("seconds", 1)))
            return ""
        if kind == "say":
            self.say(s["text"])
            return s["text"]
        if kind == "media":
            if s["key"] not in MEDIA_KEYS:
                raise MacroError(f"unknown media key {s['key']}; use {', '.join(MEDIA_KEYS)}")
            before = media_state() if s.get("expect") else {}
            if s.get("player") and sys.platform.startswith("linux"):
                # One named player (chromium, spotify), not whichever MPRIS ranks first: a
                # song loaded in a background tab is started this way without taking focus.
                from ..linux import media as mpris

                name = next((n for n in mpris.players() if str(s["player"]).lower() in n.lower()), "")
                if not name or not mpris.send(s["key"], player=name):
                    raise MacroError(f"no {s['player']} player answered")
            else:
                desktop.press_vk(MEDIA_KEYS[s["key"]])
            if s.get("expect"):
                # Proof the player did it, from the player itself (MPRIS), within 3 s.
                try:
                    return media_settled(str(s["expect"]), before, float(s.get("timeout", 3)))
                except RuntimeError as exc:
                    raise MacroError(str(exc)) from exc
            return ""
        if kind == "expect_media":
            # Proof from the player itself, against what it showed when this run began.
            try:
                value = media_settled(str(s.get("expect", "started")), self._media_before, float(s.get("timeout", 8)))
            except RuntimeError as exc:
                raise MacroError(str(exc)) from exc
            return self._save(s, values, value)
        if kind == "expect_window":
            return self._expect_window(s["window"], str(s.get("state", "open")), timeout)
        target = {k: s[k] for k in ("text", "selector", "role", "name", "label", "placeholder") if s.get(k)}
        if kind == "browser_goto":
            background = bool(s.get("background", self._background))
            return browser.goto(s["url"], bool(s.get("new_tab", False)), background=background,
                                reuse_host=bool(s.get("reuse_host", False)))
        if kind == "browser_click":
            if s.get("trusted") and hasattr(browser, "act_click"):
                # A real mouse click through the debugger: a page only starts audio or
                # video for a user gesture, and a scripted click isn't one.
                browser.wait_for(timeout=timeout, **target)
                browser.act_click(trusted=True, guard=False, **target)
                return ""
            browser.click(timeout=timeout, **target)
            return ""
        if kind == "browser_fill":
            browser.fill(s["value"], bool(s.get("press_enter", False)), timeout=timeout, **target)
            return ""
        if kind == "browser_press":
            browser.press(s["key"])
            return ""
        if kind == "browser_wait":
            browser.wait_for(timeout=timeout, **target)
            return ""
        if kind == "browser_read":
            value = browser.read(timeout=timeout, **target)
            if s.get("contains") and str(s["contains"]).lower() not in value.lower():
                raise MacroError(f"the page shows '{value[:60]}', not '{s['contains']}'")
            return self._save(s, values, value)
        raise MacroError(f"unknown step {kind}")

    @staticmethod
    def _expect_window(window: str, state: str, timeout: float) -> str:
        """A window open, closed or in front, polled until `timeout`."""
        from . import desktop

        deadline = time.time() + timeout
        while True:
            try:
                win = desktop.find_window(window, timeout=0)
            except Exception:
                win = None
            if state == "closed" and win is None:
                return f"{window} is closed"
            if state == "open" and win is not None:
                return f"{window} is open"
            if state == "focused" and win is not None and _focused(win):
                return f"{window} is in front"
            if state == "minimized" and win is not None and _minimized(win):
                return f"{window} is minimized"
            if time.time() >= deadline:
                raise MacroError(f"{window} is not {state}")
            time.sleep(0.25)

    def _save(self, step: dict[str, Any], values: dict[str, str], value: str) -> str:
        if step.get("save_as"):
            values[step["save_as"]] = value
        return value[:120]
