"""The voice handlers for pointing at things on screen (assistant/pointing.py).

    "how do I present my screen?"   rings the Share screen button, says where it is
    "do it" / "click it"            presses what was just pointed at
    "click share screen"            rings it for a moment, then presses it
    "present my screen"             the same, when a short command plainly names a
                                    button in the app in front (`try_on_screen`)

Mixed into the controller as `PointingCommands`, like `CaptureCommands`. Every handler
runs its look off the work loop (the accessibility tree can take a second), and when
nothing on screen fits, the request goes on to the agent exactly as it would have.
"""

from __future__ import annotations

import re
import threading
from typing import Any

from . import host, pointing

_VERBS = re.compile(
    r"^(?:present|share|mute|unmute|turn|switch|toggle|start|stop|end|leave|hang|join|raise|lower|record|"
    r"enable|disable|show|hide|open|close|play|pause|resume|skip|shuffle|repeat|like|search|go|"
    r"refresh|reload|zoom|expand|collapse|download|upload|attach|bookmark|maximi[sz]e|minimi[sz]e)\b", re.I)


class PointingCommands:
    settings: Any
    bus: Any
    reply_to: str

    _pointed: "pointing.Pointed | None" = None

    # -- the free model, for when words alone are unsure -----------------------------------
    def _pointing_model(self):
        key = self._classifier_key()
        groq = getattr(getattr(self.settings, "agents", None), "groq", None)
        if not key or groq is None:
            return None
        model = getattr(groq, "model", "")
        return lambda query, targets: pointing.pick_with_model(query, targets, key, model)

    def _pointing_on(self) -> bool:
        return host.has("pointing") and bool(getattr(self.settings.assistant, "pointing", True))

    def _in_background(self, name: str, work) -> None:
        origin = self.reply_to

        def run() -> None:
            self.reply_to = origin
            try:
                work()
            except Exception as exc:   # a probe that throws must never cost the request
                self.bus.log(f"[pointing] {exc}", level="warn")

        threading.Thread(target=run, name=name, daemon=True).start()

    _last_point_query: str = ""

    def _pointing_subject(self) -> str:
        """What "it" is: the last thing pointed at, else the overlay's previous question."""
        pointed = self._pointed
        if pointed is not None and pointed.fresh():
            return pointed.target.name
        thread = getattr(self, "overlay_thread", None) or []
        for question, _answer in reversed(thread):
            subject = pointing.wanted(question)
            if pointing._terms(subject):
                return subject
        return self._last_point_query

    def _remember_pointed(self, target: "pointing.Target", window: dict) -> None:
        self._pointed = pointing.Pointed(target, window)

    # -- "how do I ...", "where is the ... button" -------------------------------------------
    def _intent_point_at(self, text: str, what: str = "", what2: str = "", what3: str = "", what4: str = "",
                         what5: str = "", what6: str = "", what7: str = "", what8: str = "",
                         what9: str = "") -> None:
        if not self._pointing_on():
            self.dispatch(text, command=text)
            return
        query = what or what2 or what3 or what4 or what5 or what6 or what7 or what8 or what9 or text
        if not pointing._terms(query):
            query = pointing.wanted(text)   # "where are the settings": the rule kept only "the"
        if not pointing._terms(pointing.without_app(query, None)):
            # "just draw where to click", "point me to it": the thing is the one being
            # talked about, the last thing pointed at or asked about in the overlay.
            query = self._pointing_subject() or query
        self._last_point_query = query

        def work() -> None:
            target, found = pointing.find(query, self._pointing_model())
            if target is None:
                # Not a button on this screen (or no screen to look at): a real question.
                self.dispatch(text, command=text)
                return
            label = f"“{target.name}”" + (" · say “do it” and I'll press it" if not target.risky else "")
            drawn = pointing.show([target], label, window=found.window)
            spot = pointing.where(target, found.window) if drawn else "in this window (I can't see exactly where)"
            self._remember_pointed(target, found.window)
            self.bus.publish("route", utterance=text, route="pointing", name="point",
                             score=round(target.score, 2))
            if target.risky:
                self.say(f"It's “{target.name}”, {spot}. That one sends or changes something, so I'll only "
                         "press it if you say “do it”.")
            else:
                self.say(f"There: “{target.name}”, {spot}. Click it, or say “do it” and I will.")

        self._in_background("point-at", work)

    # -- "click share screen" ------------------------------------------------------------------
    def _intent_click_on_screen(self, text: str, what: str = "") -> None:
        if not self._pointing_on():
            self.dispatch(text, command=text)
            return

        def work() -> None:
            target, found = pointing.find(what or text, self._pointing_model())
            if target is None:
                self.dispatch(text, command=text)
                return
            self.bus.publish("route", utterance=text, route="pointing", name="click", score=round(target.score, 2))
            self._press_target(target, found.window)

        self._in_background("click-on-screen", work)

    # -- "do it" -----------------------------------------------------------------------------------
    def _intent_do_pointed(self, text: str) -> None:
        pointed = self._pointed
        if pointed is None or not pointed.fresh():
            self.dispatch(text, command=text)   # nothing pointed at lately: "do it" means something else
            return
        self._pointed = None
        self.bus.publish("route", utterance=text, route="pointing", name="do")
        # Saying "do it" after being told it sends something is the yes.
        self._in_background("do-pointed", lambda: self._press_target(pointed.target, pointed.window, confirmed=True))

    def _press_target(self, target: "pointing.Target", window: dict, confirmed: bool = False) -> None:
        if target.risky and not confirmed:
            pointing.show([target], f"“{target.name}” · say “do it” to press it", window=window)
            self._remember_pointed(target, window)
            self.say(f"“{target.name}” sends or changes something. Say “do it” if you're sure.")
            return
        pointing.show([target], f"Pressing “{target.name}”", seconds=2, window=window)
        try:
            pointing.press(target)
        except pointing.PressError as exc:
            self.say(f"I found “{target.name}” but couldn't press it: {exc}.")
            return
        self.say(f"Done, pressed “{target.name}”.")

    # -- "present my screen": a short command that names a button in front --------------------
    def try_on_screen(self, text: str) -> bool:
        """Called before the loose matcher. True if a button on screen plainly is the request
        and it was pressed (or, when risky, pointed at). Strict on purpose: anything less
        than a clear match goes on its usual way, and nothing is ever guessed."""
        if not self._pointing_on() or len(text.split()) > 6 or not _VERBS.match(text.strip()):
            return False
        try:
            found = pointing.scene()
        except Exception:
            return False
        ranked = pointing.rank(pointing.wanted(text), found.targets)
        if not ranked or ranked[0].score < pointing.FAST_CLICK:
            return False
        if len(ranked) > 1 and ranked[0].score - ranked[1].score < 0.08 \
                and ranked[0].name.lower() != ranked[1].name.lower():
            return False
        target = ranked[0]
        self.bus.publish("route", utterance=text, route="pointing", name="fast", score=round(target.score, 2))
        self._in_background("press-on-screen", lambda: self._press_target(target, found.window))
        return True
