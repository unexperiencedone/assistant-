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
import sys
import urllib.parse
from typing import TYPE_CHECKING, Any

from .catalogue import Action, Catalogue
from .parse import Frame

if TYPE_CHECKING:
    from ..controller import Controller

# Local commands that system/voice.py already has: they return False when nothing on disk
# matched, and the request then goes to an agent, as it did before frames.
VOICE_LOCALS = {"open_item", "find_item", "find_duplicates", "reveal_result"}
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

    def __init__(self, controller: "Controller", catalogue: Catalogue) -> None:
        self.c = controller
        self.catalogue = catalogue

    def run(self, frame: Frame, text: str) -> bool:
        action = self.catalogue.get(frame.action)
        if action is None:
            return False
        target = action.executor(frame.slots)
        kind, _, name = target.partition(":")
        if kind == "agent":
            return self._agent(action, frame, text)
        self.c.bus.publish("route", utterance=text, route="frame", name=frame.action,
                           source=frame.source, executor=target)
        handled = getattr(self, f"_{kind}")(name, action, frame, text)
        if handled:
            self.c._remember_command(text)
        return handled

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
        url = self._site_url(site)
        if not url:
            return False
        if not self._open_url(url):
            self.c.say("I couldn't open the browser.")
            return True
        self.c.say(f"Opening {site}.")
        return True

    def _site_url(self, site: str) -> str:
        sites = self.c.command_sites()
        if site.lower() in sites:
            return sites[site.lower()]
        if "." in site and " " not in site:
            return site if "://" in site else f"https://{site}"
        # A name with no address: the first result for it (A4 resolves this properly).
        return "https://duckduckgo.com/?q=" + urllib.parse.quote("! " + site)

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
