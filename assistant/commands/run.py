"""Hand a frame to the code that already does it.

`run` in commands.toml names the executor:

    automation:<file stem>   a saved automation, with the frame's slots as its values
    intent:<name>            the controller's `_intent_<name>` handler
    local:<name>             a local command (system/voice.py), or one of the few below
    agent                    an agent turn, labelled with what the frame understood

Nothing here may skip a confirmation the old path had. Calls, texts and posts run
through the same intent handlers that ask first, and the agent path is unchanged.
"""

from __future__ import annotations

import inspect
import re
import sys
import threading
import urllib.parse
from typing import TYPE_CHECKING, Any

from .catalogue import Action, Catalogue
from .parse import Frame
from ..understanding import wants_more
from .resolve import Question, RecentValues, resolve, site_url, top_result

if TYPE_CHECKING:
    from ..controller import Controller

# Local commands that system/voice.py already has: they return False when nothing on disk
# matched, and the request then goes to an agent, as it did before frames.
VOICE_LOCALS = {"open_item", "find_item", "find_duplicates", "reveal_result"}
# Shortcuts that only find something. Asked for a reason ("...so that I can finish it in 10
# days"), the finding is an agent's first step, not the answer (understanding.wants_more).
LOOKUPS = {"web.search", "files.find", "web.read_page"}
SETTINGS_PAGES = {"wifi": "wifi", "network": "network", "bluetooth": "bluetooth", "display": "display",
                  "sound": "sound", "power": "power", "apps": "applications", "keyboard": "keyboard",
                  "mouse": "mouse", "printers": "printers", "privacy": "privacy", "users": "system",
                  "background": "background", "notifications": "notifications"}


def _accepts(handler: Any, slots: dict[str, str]) -> dict[str, str]:
    """Only the values the handler takes: a frame's slot names are not always its keywords."""
    try:
        params = inspect.signature(handler).parameters
    except (TypeError, ValueError):
        return {}
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(slots)
    return {k: v for k, v in slots.items() if k in params}


class FrameRunner:
    """Runs frames for one controller. Every method returns True when the frame was handled."""

    def __init__(self, controller: "Controller", catalogue: Catalogue, recent: RecentValues | None = None) -> None:
        self.c = controller
        self.catalogue = catalogue
        self.recent = recent or RecentValues()

    def run(self, frame: Frame, text: str) -> bool:
        """Resolve the frame's values (resolve.py), ask about a missing one, or run it.
        False hands the request on (to an agent), as if no frame had been read."""
        action = self.catalogue.get(frame.action)
        if action is None:
            return False
        if frame.action in LOOKUPS and wants_more(text):
            return False           # finding it is only the first step of what was asked
        resolution = resolve(frame, self.catalogue, self.recent)
        if resolution is None:
            return False
        if resolution.question is not None:
            return self._ask(action, resolution.frame, resolution.question, text)
        return self._execute(action, resolution.frame, text)

    def _ask(self, action: Action, frame: Frame, question: Question, text: str) -> bool:
        """One question with concrete options, off the work loop; the answer runs the frame."""
        clarify = getattr(self.c, "clarify", None)
        if clarify is None:
            return False
        from ..clarify.question import Option

        slot = action.slots[question.slot]
        values = {label.lower(): value for label, value in question.options}
        origin = self.c.reply_to
        self.c.bus.publish("route", utterance=text, route="frame-ask", name=frame.action)

        def wait() -> None:
            _q, answer = clarify.ask(question.text, [Option(label) for label, _v in question.options],
                                     source="nova", timeout=60)
            value = ""
            if answer.choices:
                value = values.get(answer.choices[0].lower(), "")
            elif answer.other:
                value = (slot.canonical(answer.other) or "") if slot.type == "choice" else answer.other.strip()
            self.c.reply_to = origin
            if not value:
                if not answer.stopped and answer.how != "cancel":
                    self.c.say("I didn't get which, so I've left it.")
                return
            filled = Frame(frame.action, {**frame.slots, question.slot: value}, frame.confidence, frame.source,
                           frame.score, frame.text)
            self._execute(action, filled, text)

        threading.Thread(target=wait, name="frame-ask", daemon=True).start()
        return True

    def _execute(self, action: Action, frame: Frame, text: str) -> bool:
        target = action.executor(frame.slots)
        kind, _, name = target.partition(":")
        if kind == "agent":
            return self._agent(action, frame, text)
        self.c.bus.publish("route", utterance=text, route="frame", name=frame.action,
                           source=frame.source, executor=target)
        handled = getattr(self, f"_{kind}")(name, action, frame, text)
        if handled:
            self.recent.ran(frame, action.entity_kinds())
            self.c._remember_command(text)
            self.c._played(frame)
        return handled

    # -- follow-ups and compound commands (followup.py) ------------------------------------
    def run_follow_up(self, follow, text: str) -> bool:
        """Undo what a correction replaces, then run the frames in order. A frame that
        started an automation holds the rest until that automation reports done."""
        for frame in follow.undo:
            action = self.catalogue.get(frame.action)
            if action is not None:
                self._execute(action, frame, text)
        self.c.bus.publish("route", utterance=text, route="frame", name=follow.kind)
        return self._run_in_order(list(follow.frames), text)

    def _run_in_order(self, frames: list, text: str) -> bool:
        while frames:
            frame = frames.pop(0)
            started = self.c._pending_macro
            if not self.run(frame, text):
                if frames:
                    self.c.say("I stopped there: I couldn't do the first part.")
                return True
            if frames and self.c._pending_macro is not None and self.c._pending_macro is not started:
                self._after_macro = (frames, text)    # the rest waits for macro_done
                return True
        return True

    _after_macro: tuple[list, str] | None = None

    def macro_done(self, ok: bool, error: str = "") -> None:
        """Called by the controller when an automation finishes: run what was waiting on it."""
        waiting, self._after_macro = self._after_macro, None
        if not waiting:
            return
        frames, text = waiting
        if not ok:
            self.c.say(f"I stopped before the rest, because that part didn't work{': ' + error if error else ''}.")
            return
        self._run_in_order(frames, text)

    # -- executors ---------------------------------------------------------------------
    def _automation(self, stem: str, action: Action, frame: Frame, text: str) -> bool:
        automations = self.c.automations
        macro = next((m for m in automations.macros if m.path.stem == stem), None) if automations else None
        if macro is None:
            return False
        params = {k: macro._clean(v) for k, v in frame.slots.items()}
        if not automations.start(macro, params, text):
            self.c.say("Another automation is still running.")
            return True
        self.c._pending_macro = {"utterance": text, "macro_name": macro.name, "macro_path": str(macro.path)}
        return True

    def _intent(self, name: str, action: Action, frame: Frame, text: str) -> bool:
        handler = getattr(self.c, f"_intent_{name}", None)
        if handler is None:
            return False
        handler(text, **_accepts(handler, frame.slots))
        return True

    def _local(self, name: str, action: Action, frame: Frame, text: str) -> bool:
        if name in VOICE_LOCALS:
            local = self.c.local
            if local is None:
                return False
            handler = getattr(local, f"_{name}", None)
            args = _accepts(handler, frame.slots) if handler else {}
            if local.handle(name, args):
                return True
            self.c.dispatch(text, command=text)   # nothing on disk matched: as before frames
            return True
        own = getattr(self, f"_local_{name}", None)
        return bool(own and own(frame.slots, text))

    def _agent(self, action: Action, frame: Frame, text: str) -> bool:
        # dispatch publishes the route, naming the brain that took the turn.
        self.recent.ran(frame, action.entity_kinds())
        self.c.dispatch(text, command=text, label=action.describe(frame.slots)[:60])
        return True

    # -- the few local commands that live here ---------------------------------------------
    def _local_media_play(self, slots: dict[str, str], text: str) -> bool:
        return self._media("play", "Resuming.")

    def _local_media_pause(self, slots: dict[str, str], text: str) -> bool:
        return self._media("pause", "Paused.")

    def _media(self, action: str, said: str) -> bool:
        if sys.platform.startswith("linux"):
            from ..linux import media

            if media.send(action):
                self.c.say(said)
                return True
            self.c.say("Nothing is playing that I can control.")
            return True
        return self._automation("media_keys", None, Frame("media." + action), "")   # Windows: the media key

    def _local_volume(self, slots: dict[str, str], text: str) -> bool:
        direction = slots.get("direction", "")
        if not sys.platform.startswith("linux"):
            return False
        from ..linux import media

        key = {"up": "volume_up", "down": "volume_down", "mute": "mute_on", "unmute": "unmute"}.get(direction)
        if key and media.volume(key):
            self.c.say({"up": "Louder.", "down": "Quieter.", "mute": "Muted.", "unmute": "Sound's back on."}[direction])
            return True
        self.c.say("I couldn't change the volume.")
        return True

    def _local_open_site(self, slots: dict[str, str], text: str) -> bool:
        site = slots.get("site", "")
        if not site:
            return False
        sites = self.c.command_sites()
        origin = self.c.reply_to

        def go() -> None:
            # A name with no address may need a web search: never on the work loop.
            url = site_url(site, sites, self.search)
            self.c.reply_to = origin
            if not self._open_url(url):
                self.c.say("I couldn't open the browser.")
                return
            self.c.say(f"Opening {site}.")

        if site.lower() in sites or "." in site:
            go()
        else:
            threading.Thread(target=go, name="open-site", daemon=True).start()
        return True

    # The top web result for a site named without its address; swapped out in tests.
    search = staticmethod(top_result)

    def _local_web_search(self, slots: dict[str, str], text: str) -> bool:
        query = slots.get("query", "")
        if not query:
            return False
        if not self._open_url("https://www.google.com/search?q=" + urllib.parse.quote(query)):
            self.c.say("I couldn't open the browser.")
            return True
        self.c.say(f"Searching for {query}.")
        return True

    def _open_url(self, url: str) -> bool:
        if sys.platform.startswith("linux"):
            from ..linux.apps import open_in_chrome

            if open_in_chrome(url):
                return True
        try:
            from ..system.service import launch

            launch(url)
            return True
        except Exception:
            return False

    def _local_settings(self, slots: dict[str, str], text: str) -> bool:
        page = SETTINGS_PAGES.get(slots.get("page", ""))
        if not page or not sys.platform.startswith("linux"):
            return False
        from ..system.service import launch

        launch(f"settings:{page}")
        self.c.say(f"Opening {slots['page']} settings.")
        return True

    # -- windows, through Nova's GNOME Shell extension (linux/shell.py) --------------------
    def _window_for(self, app: str) -> dict | None:
        if not sys.platform.startswith("linux"):
            return None
        from ..linux import shell

        name = " ".join(app.lower().split())
        name = re.sub(r"^(?:the|my)\s+", "", name)
        if not name:
            return None
        found = [w for w in shell.windows()
                 if name in f"{w.get('title', '')} {w.get('wm_class', '')} {w.get('app_id', '')}".lower()
                 and "nova" not in str(w.get("wm_class", "")).lower()]
        # The one in front first, then the one shown, then any.
        found.sort(key=lambda w: (not w.get("focused"), bool(w.get("minimized"))))
        return found[0] if found else None

    def _local_close_window(self, slots: dict[str, str], text: str) -> bool:
        app = slots.get("app", "")
        window = self._window_for(app)
        if window is None:
            return False          # nothing open by that name: an agent can look further
        from ..linux import shell

        if shell.close(int(window["id"])):
            self.c.say(f"Closed {app}.")
        else:
            self.c.say(f"I couldn't close {app}.")
        return True

    def _local_focus_window(self, slots: dict[str, str], text: str) -> bool:
        app = slots.get("app", "")
        window = self._window_for(app)
        if window is None:
            return False
        from ..linux import shell

        if not shell.activate(int(window["id"])):
            self.c.say(f"I couldn't bring up {app}.")
        return True
