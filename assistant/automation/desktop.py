"""Click buttons and type into desktop apps, by the control's name.

The primitives (find a window, list its controls, click, type, read) belong to the system
and come from host.desktop: UI Automation on Windows, AT-SPI and Nova's GNOME Shell
extension on Linux. What is here is the same on both: choosing the right search result,
waiting for a page to show it, and checking a title changed.
"""

from __future__ import annotations

import re
import time
from typing import Callable

from .. import host
from .controls import INTERACTIVE_TYPES, MAX_WALK, AutomationError, ControlInfo  # noqa: F401  (re-exported)

_system = host.desktop
list_windows = _system.list_windows
find_window = _system.find_window
focus = _system.focus
minimize = _system.minimize
list_controls = _system.list_controls
find_control = _system.find_control
click = _system.click
type_text = _system.type_text
send_keys = _system.send_keys
press_vk = _system.press_vk
read = _system.read
snapshot = _system.snapshot   # every control of a window (automation/watch.py)


# Words that say what kind of thing was asked for, not which one.
_KIND_WORDS = {"song", "songs", "music", "track", "tracks", "playlist", "album", "by", "the", "of", "some",
               "a", "an", "and", "on", "spotify", "latest", "best", "top", "all", "hits"}


def _sounds_like(word: str, words: set[str]) -> bool:
    """A spoken, transliterated name is spelt differently every time: "didarva" is
    Spotify's "didarwa", "deedar" its "didar". Close enough counts."""
    from difflib import SequenceMatcher

    return word in words or any(len(w) > 3 and SequenceMatcher(None, word, w).ratio() >= 0.8 for w in words)


def best_match(names: list[str], query: str, prefix: str = "", exclude: str = "",
               fallback_first: bool = False) -> str | None:
    """The first result that has something to do with what was asked for, or None.

    A results list is already ranked by the app, which knows far more about relevance
    and misheard names than counting words does: for "gulzar ali songs", most shared
    words picked "Zindagi Gulzar Hai - Written by Ali Zafar", a TV soundtrack, over
    Spotify's own top result. So the order is the app's, and the words only rule out
    what is not a result at all. A name that is only the prefix ("Play" -- a player
    bar) or matches `exclude` (a sidebar entry) never wins.
    """
    wanted = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if w not in _KIND_WORDS]
    if not wanted:
        # Nothing to go on ("play the song": both words only say what kind of thing).
        return None
    eligible = [name for name in names
                if not (prefix and (not name.startswith(prefix) or not name[len(prefix):].strip()))
                and not (exclude and re.search(exclude, name))]
    # At least half the words asked for. One was enough before, and a common one ("hai",
    # "tu", "love") matched the previous search's list: "play tu hai kahan" started
    # "Arz Kiya Hai" from the results still on screen for "arz kiya hai".
    need = max(1, (len(wanted) + 1) // 2)
    for name in eligible:
        words = set(re.findall(r"[a-z0-9]+", name[len(prefix):].lower()))
        if sum(1 for w in wanted if _sounds_like(w, words)) >= need:
            return name
    # Only safe once the page is known to show *this* search (wait_value): then the app's
    # own top result is its best guess at a name we heard, which beats failing.
    return eligible[0] if fallback_first and eligible else None


def wait_value(title: str, name: str, contains: str, timeout: float = 8,
               reopen: Callable[[], None] | None = None) -> str:
    """Wait for a control (a search box) to show `contains`, re-sending once if it doesn't.

    Spotify sometimes ignores a spotify:search: link when it's already open, and keeps
    showing the previous search: "play tera didarva" then looked through the results for
    "didarwa", found nothing, and failed. Reading the box says which search is on screen.
    """
    want = " ".join(contains.lower().split())
    deadline = time.time() + timeout
    halfway = time.time() + timeout / 2
    value = ""
    while time.time() <= deadline:
        try:
            value = read(title, name)
        except Exception:
            value = ""
        if want in " ".join(value.lower().split()):
            return value
        # Spotify's Linux search box never exposes what is typed in it (AT-SPI gives only
        # its label, "What do you want to play?"), so the box can't prove which search is
        # showing there. Results naming the query can: "Play Kishore Kumar".
        if value.strip().lower() == name.strip().lower():
            hits = []
            for probe in search_probes(contains):
                try:
                    hits = list_controls(title, probe, limit=3)
                except Exception:
                    hits = []
                if hits:
                    break
            if hits:
                return f"results for {contains}"
        if reopen is not None and time.time() >= halfway:
            reopen()
            reopen = None
        time.sleep(0.4)
    raise AutomationError(f"'{name}' in {title} still shows '{value}', not '{contains}'")


def search_probes(query: str) -> list[str]:
    """What a result for `query` would be named: the whole query, then for "Title – Artist"
    (a song Nova picked for a mood, automation/mood.py) the title alone, since a result
    button says "Play Title" whatever else follows."""
    probes = [query]
    parts = [p.strip() for p in re.split(r"\s+[–—-]\s+|\s+by\s+", query) if p.strip()]
    if len(parts) > 1 and len(parts[0]) >= 4:
        probes.append(parts[0])
    # Said without the dash ("ilahi arijit singh", as the phrase matcher leaves it): the
    # opening words, shortest last, down to one word of five letters or more.
    words = query.split()
    for n in range(len(words) - 1, 0, -1):
        lead = " ".join(words[:n])
        if lead not in probes and (n > 1 or len(lead) >= 5):
            probes.append(lead)
    return probes


def click_best(title: str, query: str, prefix: str = "", control_type: str = "", exclude: str = "",
               timeout: float = 5, fallback_first: bool = False) -> str:
    """Click the control that best matches `query`: the search result someone asked for,
    rather than the first control with the right word in it.

    Spotify's "click the button named Play" pressed the player bar whenever playback was
    paused, which resumed the old track; the results are named "Play <title>".
    """
    deadline = time.time() + timeout
    # The app's top result is only trusted once the list has had time to show this
    # search: "play tu hai kahan" clicked "Pal Pal", the top of a list still being
    # redrawn, while "Tu hai kahan (feat. ZAYN)" arrived a moment later.
    trust_first_at = time.time() + min(3.5, timeout * 0.6)
    missed = ""
    while True:
        names = [c.name for c in list_controls(title, prefix.strip(), control_type, limit=200)]
        name = best_match(names, query, prefix, exclude, fallback_first and time.time() >= trust_first_at)
        if name:
            try:
                return click(title, name, control_type=control_type, timeout=1.5, exact=True)
            except AutomationError as exc:
                # Gone between the listing and the click: the results were being redrawn
                # (a new search replacing the last one). List again rather than fail.
                missed = f" ('{name}' disappeared: {exc})"
        if time.time() > deadline:
            break
        time.sleep(0.4)
    raise AutomationError(f"nothing in {title} matches '{query}'{missed}")


def wait_title(title: str, changed_from: str = "", ignore: str = "", timeout: float = 10) -> str:
    """Wait for a window's title to become something new, and return it.

    Players put what is playing in their title ("Ghulam Ali - Chupke Chupke"), so this is
    how an automation checks it worked instead of announcing success it never saw.
    """
    deadline = time.time() + timeout
    current = ""
    while time.time() <= deadline:
        try:
            current = find_window(title).window_text()
        except Exception:
            current = ""
        if current and current != changed_from and not (ignore and re.search(ignore, current)):
            return current
        time.sleep(0.4)
    raise AutomationError(f"{title} still says '{current}' after {timeout:.0f}s")
