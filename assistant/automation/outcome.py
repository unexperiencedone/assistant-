"""How an automation ended: verified, unverified, or failed.

Before 2026-11-14 an automation "succeeded" when its last click did not raise. Of the 20
live files only four had any check step, and only play_song checked the real outcome
(the window title changed to a track). So "Spotify is open, just pick a song" and a
pressed key that changed nothing both counted as done.

The contract now (docs/jarvis_roadmap.md, Figure 3):

- **verified**: at least one check step ran and passed *after the last acting step*.
  The automation's `say` lines are spoken: what they claim was observed.
- **unverified**: everything ran, but nothing looked afterwards. A `say` line would
  claim something nobody saw, so it is replaced by the honest version ("I pressed next,
  but I couldn't confirm it worked"). An automation with no `say` stays quiet, as it did
  before, and the canvas and the log show it as unverified.
- **failed**: a step raised. The fallback automation runs, then an agent, which is told
  what already happened and what "finished" would look like.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from typing import Any

VERIFIED, UNVERIFIED, FAILED = "verified", "unverified", "failed"

# Steps that change something in the world.
ACTS = {"open", "click", "click_best", "type", "keys", "minimize", "phone", "media", "focus",
        "browser_goto", "browser_click", "browser_fill", "browser_press"}


def _reads(step: dict[str, Any]) -> bool:
    from ..driver.policy import reads_only

    return reads_only(str(step.get("command", "")))


def is_act(step: dict[str, Any]) -> bool:
    """Does this step change something? A `command` step does unless every part of it
    only reads (driver/policy.py `reads_only`)."""
    kind = step.get("do", "") if isinstance(step, dict) else ""
    if kind == "command":
        return not _reads(step)
    return kind in ACTS


def is_check(step: dict[str, Any]) -> bool:
    """Does this step look at the result, and fail when it is not there?"""
    kind = step.get("do", "")
    if kind == "command":
        # Its exit status is always checked; it is a look at the result when it compares
        # (`contains`), or when it only reads and keeps what it saw (`save_as`).
        return bool(step.get("contains")) or (bool(step.get("save_as")) and _reads(step))
    if kind == "wait_title":
        return bool(step.get("changed_from"))
    if kind in ("wait_value", "browser_wait", "wait_window", "expect_window"):
        return True
    if kind in ("read", "browser_read"):
        # A value read off the screen is something seen: "Top story: {top}" is grounded.
        return bool(step.get("contains") or step.get("save_as"))
    if kind == "media":
        return bool(step.get("expect"))
    if kind == "expect_media":
        return True
    if kind == "phone":
        return True       # the bridge answers with the phone's own result, or raises
    return False


def proves_itself(steps: list[dict[str, Any]]) -> bool:
    """A non-optional check after the last acting step: can this automation ever be verified?"""
    last_act = max((i for i, s in enumerate(steps) if is_act(s)), default=-1)
    # A media step with `expect` acts and checks itself, so it counts from where it stands.
    start = last_act if last_act >= 0 and is_check(steps[last_act]) else last_act + 1
    return any(is_check(s) and not s.get("optional") for s in steps[start:] if isinstance(s, dict))


@dataclass
class Outcome:
    state: str
    name: str
    step: int = 0                      # 1-based index of the failing step, 0 when none failed
    label: str = ""                    # that step's label
    reason: str = ""
    values: dict[str, str] = field(default_factory=dict)
    completed: list[str] = field(default_factory=list)   # "label: what it reported", in order
    said: str = ""
    done: str = ""                     # what finished looks like, in words

    @property
    def ok(self) -> bool:
        return self.state != FAILED

    def summary(self, seconds: float) -> str:
        if self.state == FAILED:
            return f"{self.name} stopped at step {self.step}: {self.reason}"
        text = f"{self.name} finished in {seconds:.1f}s"
        text += "." if self.state == VERIFIED else ", but nothing checked the result afterwards."
        # What it ended up saying is the proof of what happened ("Playing Pritam - Tera
        # Deedar Hua"). Without it, a model that ran this as a tool went looking for a
        # "Spotify" window, found none -- the title is the song -- and played it again.
        if self.said:
            text += f' It said: "{self.said}". That is done; don\'t repeat it.'
        return text


def done_in_words(macro) -> str:
    """The automation's own `done` line, or its check steps named."""
    if getattr(macro, "done", ""):
        return macro.done
    checks = [macro.describe(s, {}) for s in macro.steps if isinstance(s, dict) and is_check(s)]
    return "; ".join(checks)


def _plain(value: str) -> str:
    return " ".join(str(value or "").replace("_", " ").replace("exe:", "").split())


def honest(step: dict[str, Any] | None) -> str:
    """What to say instead of a success line nobody checked: what was done, in plain words,
    and that it was not confirmed ("I pressed next, but I couldn't check that it worked")."""
    step = step or {}
    kind = step.get("do", "")
    what = {
        "click": lambda: f"pressed {_plain(step.get('name') or step.get('auto_id') or 'the button')}",
        "click_best": lambda: f"picked {_plain(step.get('query', 'the best match'))}",
        "media": lambda: f"pressed {_plain(step.get('key', 'the media key')).replace('play pause', 'play/pause')}",
        "keys": lambda: "pressed the keys",
        "type": lambda: "typed it in",
        "open": lambda: f"opened {_plain(step.get('app') or step.get('target') or step.get('program') or 'it')}",
        "minimize": lambda: f"minimised {_plain(step.get('window', 'the window'))}",
        "focus": lambda: f"switched to {_plain(step.get('window', 'the window'))}",
        "browser_goto": lambda: "opened the page",
        "browser_click": lambda: f"clicked {_plain(step.get('text') or step.get('name') or 'it')} on the page",
        "browser_fill": lambda: "filled it in on the page",
        "browser_press": lambda: "pressed the key on the page",
        "phone": lambda: "sent that to the phone",
        "command": lambda: f"ran {_plain(step.get('command', 'the command'))[:60]}",
    }.get(kind, lambda: "did that")()
    return f"I {what}, but I couldn't check that it worked."


# -- the media check (MPRIS) ---------------------------------------------------------------------
def media_state() -> dict[str, str]:
    if not sys.platform.startswith("linux"):
        return {}
    from ..linux import media

    try:
        playing = media.now_playing() or {}
    except Exception:
        return {}
    return {"status": str(playing.get("status", "")), "title": str(playing.get("title", "")),
            "artist": str(playing.get("artist", ""))}


def media_settled(expect: str, before: dict[str, str], timeout: float = 3.0) -> str:
    """Wait for the player to reach `expect` (playing | paused | changed | toggled). Returns what it
    shows; raises RuntimeError when it never does. Off Linux there is no way to look, so it
    reports that instead of pretending."""
    if not sys.platform.startswith("linux"):
        raise RuntimeError("this computer can't report what the media player is doing")
    deadline = time.time() + timeout
    now: dict[str, str] = {}
    while time.time() < deadline:
        now = media_state()
        status = now.get("status", "").lower()
        if expect == "playing" and status == "playing":
            return f"playing {now.get('title', '')}".strip()
        if expect == "paused" and status in ("paused", "stopped"):
            return "paused"
        if expect == "changed" and now.get("title") and now.get("title") != before.get("title"):
            return f"now {now.get('title', '')}".strip()
        # A new song: playing, and not what was playing (or paused) when the run began.
        if expect == "started" and status == "playing" and (
                now.get("title") != before.get("title") or before.get("status", "").lower() != "playing"):
            return now.get("title", "") or "playing"
        # The play/pause key: whichever way it went, it went ("pause music" when paused plays).
        if expect == "toggled" and status and status != before.get("status", "").lower():
            return status
        time.sleep(0.25)
    shown = now.get("status") or "nothing"
    raise RuntimeError(f"the player did not become {expect} (it shows {shown})")
