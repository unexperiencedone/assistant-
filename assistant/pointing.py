"""Nova points at things on the real screen, and presses them when asked.

"How do I present my screen?" puts a pink ring round the Share screen button in the app
you are looking at, with a label beside it, and says where it is. "Do it" (or "present my
screen" to begin with) presses it. The ring is drawn by Nova's GNOME Shell extension in
the shell's own top layer, over the real window, not in a window of Nova's; clicks pass
straight through it.

Finding the button, cheapest first:

    web page in Chrome   the Nova extension's element boxes (exact, any site)
    any other app        the accessibility tree (AT-SPI), the same one `nova ui` uses

Choosing which button the words mean is done here, with words and a small table of
synonyms ("present" is "share screen", "hang up" is "leave call"). Only when that is
unsure does a free Groq model choose from the numbered list of what is actually on
screen; it can only point at one of them or say none, never invent one.

Nothing that could send, pay or delete is pressed without a yes: a risky target is
pointed at and Nova asks first. Linux only for now (Windows has no shell to draw in).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("nova.pointing")

IS_LINUX = sys.platform.startswith("linux")
CONFIDENT = 0.74          # act (or point) on our own judgement at or above this
FAST_CLICK = 0.86         # a bare imperative ("present my screen") presses only above this
POINT_SECONDS = 9
BROWSERS = ("google-chrome", "chrome", "chromium", "chromium-browser", "brave-browser", "microsoft-edge")
INTERACTIVE_ROLES = {
    "push button", "toggle button", "button", "menu item", "check menu item", "radio menu item",
    "link", "check box", "radio button", "page tab", "combo box", "list item", "tree item",
    "entry", "text", "password text", "spin button", "slider", "switch", "toggle", "menu",
}

# -- words ---------------------------------------------------------------------------------
_LEADS = re.compile(
    r"^(?:(?:hey\s+)?nova[,\s]+)?(?:please\s+)?"
    r"(?:how\s+(?:do|can|could|would|should)\s+(?:i|we|you)|how\s+to|how\s+i\s+can|"
    r"where(?:'s|\s+is|\s+are|\s+do\s+i\s+(?:find|see|click)|\s+can\s+i\s+(?:find|see))|"
    r"show\s+me\s+(?:how\s+(?:do\s+i|to)|where(?:\s+(?:is|to|i\s+can))?|the)?|"
    r"point\s+(?:me\s+)?(?:at|to|out)|(?:just\s+)?(?:draw|mark|ring|circle|highlight)\s+(?:me\s+)?(?:where|the)?|which\s+(?:button|one)\s+(?:do\s+i\s+(?:press|click)\s+to|is)|"
    r"(?:click|press|tap|hit|select)(?:\s+on)?|i\s+(?:want|need)\s+to|let\s+me)\s+", re.I)
_STOP = {"the", "a", "an", "my", "this", "that", "button", "buttons", "option", "icon", "here", "it", "in", "on",
         "just", "dont", "don't", "where",
         "for", "to", "i", "me", "please", "can", "you", "do", "is", "of", "now", "thing", "one", "and",
         "app", "page", "window", "screen's", "your", "our", "we", "with", "from", "at", "up"}
# Words that say how, not what: "turn on shuffle" is about shuffle. They count a little
# when a name has them ("Turn off camera") and cost little when it doesn't ("Enable shuffle").
_SOFT = {"turn", "on", "off", "open", "show", "go", "get", "use", "enable", "disable", "switch", "toggle", "make",
         "put", "see", "view", "song", "track", "video", "current", "start"}
# Each group means one thing; a word or phrase in it stands for any other.
SYNONYMS: list[set[str]] = [
    {"present", "presentation", "share screen", "share my screen", "screen share", "share", "present now",
     "presenting", "cast", "screen sharing"},
    {"mute", "unmute", "microphone", "mic", "turn off microphone", "turn on microphone", "audio"},
    {"camera", "video", "webcam", "cam", "turn off camera", "turn on camera"},
    {"leave", "hang up", "end call", "leave call", "exit call", "end meeting", "leave meeting", "disconnect"},
    {"meeting", "call"},
    {"chat", "message", "messages", "chat with everyone", "conversation"},
    {"participants", "people", "members", "attendees", "show everyone"},
    {"raise hand", "hand", "raise my hand", "lower hand"},
    {"captions", "subtitles", "cc", "closed captions", "transcript"},
    {"reaction", "reactions", "emoji", "react"},
    {"record", "recording", "start recording"},
    {"settings", "preferences", "options", "gear", "configure", "configuration"},
    {"more", "more options", "more actions", "menu", "main menu", "kebab", "three dots", "overflow"},
    {"search", "find", "look up", "lookup"},
    {"new", "create", "add", "plus", "compose", "new chat", "new tab"},
    {"back", "previous", "go back", "return"},
    {"forward", "next", "skip", "next track"},
    {"play", "resume", "start"},
    {"pause", "stop"},
    {"close", "dismiss", "exit"},
    {"download", "save"},
    {"upload", "attach", "attachment", "attach file"},
    {"fullscreen", "full screen", "maximize", "expand"},
    {"volume", "sound", "speaker"},
    {"refresh", "reload"},
    {"bookmark", "star", "favorite", "favourite"},
    {"like", "heart", "love", "add to liked songs"},
    {"shuffle", "random"},
    {"repeat", "loop"},
    {"lyrics", "words"},
    {"queue", "up next"},
    {"zoom in", "enlarge", "bigger"},
    {"zoom out", "smaller", "shrink"},
    {"delete", "remove", "trash", "bin"},
    {"send", "submit", "post"},
    {"sign in", "log in", "login"},
    {"sign out", "log out", "logout"},
    {"help", "support"},
    {"copy", "duplicate"},
    {"edit", "rename", "modify"},
    {"home", "start page"},
    {"notifications", "alerts", "bell"},
    {"profile", "account", "avatar"},
]


_SHORTCUT = re.compile(r"\((?:ctrl|alt|shift|cmd|super|[a-z0-9])(?:\s*[+-][^)]*)?\)", re.I)


def _stem(word: str) -> str:
    word = word.lower().strip("'’\"")
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", (text or "").lower())


_INNER_LEAD = re.compile(r"\b(?:how\s+(?:do|can|could|would|should)\s+i|how\s+to|where(?:'s|\s+is)|"
                         r"point\s+(?:me\s+)?(?:at|to)|show\s+me\s+where)\s+", re.I)


def wanted(utterance: str) -> str:
    """What the request names, without its lead-in: "how do I present my screen" -> "present my screen"."""
    text = utterance.strip().rstrip("?.!")
    # "no, not that, I want to know how do I close it": the lead can come mid-sentence.
    inner = list(_INNER_LEAD.finditer(text))
    if inner and not _LEADS.match(text):
        text = text[inner[-1].start():]
    for _ in range(2):
        text = _LEADS.sub("", text).strip()
    return text


# "point me to the button, don't close it, just draw where to click": how to show it,
# not what it is.
_HOW_TO_SHOW = re.compile(r"\b(?:just\s+)?(?:draw|show|mark|ring|circle|highlight)\s+(?:me\s+)?where\s+(?:to|i\s+(?:should|can))\s+"
                          r"(?:click|press|tap)\b|\bwhere\s+to\s+(?:click|press|tap)\b", re.I)

# What people call the app they are already in. Words naming it say nothing about which
# control they mean: "close the files" is the Close button of Files, and with "files"
# left in, Close scored 0.64 and missed (2026-12-05).
APP_WORDS = {
    "nautilus": ("file manager", "file explorer", "files", "file", "nautilus"),
    "ptyxis": ("terminal", "console", "ptyxis"),
    "gnome-terminal": ("terminal", "console"),
    "code": ("vs code", "vscode", "visual studio code", "editor", "code"),
    "google-chrome": ("google chrome", "chrome", "browser"),
    "chrome": ("chrome", "browser"),
    "firefox": ("firefox", "browser"),
    "spotify": ("spotify", "music player", "player"),
    "nova": ("nova",),
}


def app_words(window: dict[str, Any] | None) -> list[str]:
    """Phrases that name the app this window belongs to, longest first."""
    if not window:
        return []
    keys = set()
    for raw in (window.get("wm_class"), window.get("app_id")):
        for part in re.split(r"[.\s]+", str(raw or "").lower()):
            if part and part not in ("org", "com", "gnome", "desktop", "microsoft", "google", "mozilla"):
                keys.add(part)
    raw_class = str(window.get("wm_class") or "").lower()
    if raw_class:
        keys.add(raw_class)
    phrases = {p for key in keys for p in APP_WORDS.get(key, ())} | {k for k in keys if len(k) > 2}
    return sorted(phrases, key=len, reverse=True)


def without_app(query: str, window: dict[str, Any] | None) -> str:
    """The request without the words that only name the app in front, unless that would
    leave nothing to look for ("open files" in Files still means something)."""
    text = _HOW_TO_SHOW.sub(" ", query)
    for phrase in app_words(window):
        text = re.sub(rf"\b(?:the\s+|this\s+)?{re.escape(phrase)}(?:\s+(?:app|window))?\b", " ", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip()
    return text if _terms(text) else (query if _terms(query) else text)


def _terms(text: str) -> list[str]:
    return [w for w in _words(text) if w not in _STOP]


def _group_of(phrase: str) -> set[str]:
    p = " ".join(phrase.lower().split())
    for group in SYNONYMS:
        if p in group:
            return group
    return set()


def _concepts(query: str) -> list[tuple[set[str], float]]:
    """The query as (concept, weight): each concept the set of stems that would satisfy
    it. A synonym phrase ("share my screen", "hang up") is one concept, taken before its
    words, and matched with the little words left out ("leave the meeting")."""
    words = _terms(query)
    raw = " ".join(_words(query))
    bare = " ".join(words)
    concepts: list[tuple[set[str], float]] = []
    used: set[str] = set()
    for group in SYNONYMS:
        for phrase in sorted(group, key=len, reverse=True):
            if " " in phrase and (re.search(rf"\b{re.escape(phrase)}\b", raw)
                                  or re.search(rf"\b{re.escape(phrase)}\b", bare)):
                concepts.append(({" ".join(_stem(w) for w in p.split()) for p in group}, 1.0))
                used.update(phrase.split())
                break
    for word in words:
        if word in used:
            continue
        group = _group_of(word)
        stems = {" ".join(_stem(w) for w in p.split()) for p in group} | {_stem(word)}
        concepts.append((stems, 0.1 if word in _SOFT else 1.0))
    if concepts and all(weight < 1 for _stems, weight in concepts):
        concepts = [(stems, 1.0) for stems, _weight in concepts]   # "go back": nothing but soft words
    return concepts


def score(query: str, name: str, tip: str = "") -> float:
    """How well a control's name answers the request, 0..1. Coverage of what was asked
    counts most; a short name that is nothing but the answer beats a long one."""
    concepts = _concepts(query)
    direct = {_stem(w) for w in _terms(query)}
    name = _SHORTCUT.sub(" ", name)        # "Turn off camera (ctrl + e)": the keys aren't the name
    name_words = [_stem(w) for w in _words(name)]
    if not concepts or not name_words:
        return 0.0
    name_text = " ".join(name_words)
    tip_text = " ".join(_stem(w) for w in _words(tip))
    hit_words: set[str] = set()
    covered = total = 0.0
    for stems, weight in concepts:
        total += weight
        best = 0.0
        for stem in stems:
            if re.search(rf"\b{re.escape(stem)}\b", name_text):
                best = 1.0 if stem in direct else 0.97   # the word itself beats a synonym of it
                hit_words.update(stem.split())
                break
            if tip_text and re.search(rf"\b{re.escape(stem)}\b", tip_text):
                best = max(best, 0.6)
        covered += best * weight
    coverage = covered / total
    meaningful = [w for w in name_words if w not in _STOP and w not in _SOFT and len(w) > 1] or name_words
    precision = sum(1 for w in meaningful if w in hit_words) / len(meaningful)
    return round(0.72 * coverage + 0.28 * precision, 3)


# -- what is on screen -----------------------------------------------------------------------
@dataclass
class Target:
    name: str
    role: str
    rect: list[int]                 # screen, logical pixels: x, y, width, height
    source: str                     # "web" or "app"
    ref: int | None = None          # the extension's element number, for "web"
    raw: Any = None                 # the AT-SPI accessible, for "app"
    risky: bool = False
    tip: str = ""
    score: float = 0.0
    # Same name, same place: GTK 4 publishes a menu button twice, as a wrapper with no
    # action and the toggle inside it. Pressing tries each until one goes.
    twins: list["Target"] = field(default_factory=list)


@dataclass
class Scene:
    window: dict[str, Any]
    targets: list[Target] = field(default_factory=list)
    source: str = ""
    why: str = ""                   # when there's nothing to point at, the reason


_RISKY = re.compile(r"\b(pay|buy|purchase|place (your )?order|checkout|check out|send|submit|delete|remove|"
                    r"transfer|confirm|book now|subscribe|post|publish|reply all|unsubscribe|sign out|log ?out|"
                    r"deactivate|cancel (my )?(order|subscription|account)|format|erase|uninstall)\b", re.I)


def front_window() -> dict[str, Any] | None:
    """The app the owner is looking at: the focused window, or, when that's Nova itself
    (a typed question), the topmost window that isn't Nova's."""
    from .linux import shell

    me = os.getpid()
    focused = shell.focused()
    if focused and focused.get("pid") != me:
        return focused
    rows = [r for r in shell.windows() if r.get("pid") != me and not r.get("minimized")]
    return rows[-1] if rows else None   # stacking order, bottom to top


def _is_browser(window: dict[str, Any]) -> bool:
    from .linux.a11y import process_name

    names = {str(window.get("wm_class", "")).lower(), str(window.get("app_id", "")).lower().removesuffix(".desktop"),
             process_name(int(window.get("pid") or 0))}
    return any(n in BROWSERS or n.startswith("google-chrome") for n in names if n)


def _ext_call(method: str, params: dict[str, Any], timeout: float = 8) -> dict[str, Any] | None:
    """One Chrome-extension call: straight through the bridge inside Nova, or, from a
    separate process (`nova ui point`), through the running Nova's /api/ext."""
    from .automation.extension import BRIDGE, ExtensionError

    if BRIDGE.connected:
        if not BRIDGE.usable():
            return None
        try:
            return BRIDGE.call(method, params, timeout=timeout)
        except ExtensionError as exc:
            log.info("extension %s failed: %s", method, exc)
            return None
    try:
        from .config import load_settings
        from .ui import auth

        settings = load_settings()
        token_path = Path(os.path.expandvars(settings.ui.token_file)).expanduser()
        token = auth.read(token_path if token_path.is_absolute() else settings.base_dir / token_path)
        request = urllib.request.Request(f"http://127.0.0.1:{settings.ui.web_port}/api/ext",
                                         data=json.dumps({"method": method, "params": params}).encode(),
                                         headers={auth.HEADER_NAME: token, "Content-Type": "application/json"},
                                         method="POST")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read())
    except Exception as exc:
        log.info("no extension through Nova: %s", exc)
        return None
    return body.get("result") if body.get("ok") else None


def _web_scene(window: dict[str, Any]) -> Scene | None:
    found = _ext_call("locate", {}, timeout=6)
    if not found:
        return None
    tab = found.get("tab") or {}
    title = str(window.get("title", ""))
    if tab.get("title") and not title.startswith(str(tab["title"])[:40]):
        return None   # the extension's tab isn't the one in front: let the accessibility tree answer
    view = found.get("view") or {}
    outer_w, outer_h = float(view.get("outerWidth") or 0), float(view.get("outerHeight") or 0)
    inner_w, inner_h = float(view.get("innerWidth") or 0), float(view.get("innerHeight") or 0)
    if outer_w <= 0 or not window.get("width"):
        return None
    factor = float(window["width"]) / outer_w            # screen (logical) pixels per CSS pixel
    left = max(0.0, (outer_w - inner_w) / 2)
    top = max(0.0, outer_h - inner_h)                    # the tab strip and toolbar
    targets = []
    for item in found.get("items") or []:
        x, y, w, h = (float(v) for v in item.get("rect") or (0, 0, 0, 0))
        if w <= 0 or h <= 0 or not item.get("view", True):
            continue
        rect = [round(window["x"] + (left + x) * factor), round(window["y"] + (top + y) * factor),
                round(w * factor), round(h * factor)]
        targets.append(Target(str(item.get("name", "")), str(item.get("role", "")), rect, "web",
                              ref=item.get("ref"), risky=bool(item.get("risky")), tip=str(item.get("tip", ""))))
    return Scene(window, targets, "web")


def app_geometry(window: dict[str, Any], frame_window: list[int] | None, frame_screen: list[int] | None,
                 largest: list[int] | None) -> tuple[float, float, float]:
    """(origin x, origin y, scale) that turn an app's window-relative control boxes into
    screen pixels. Measured on GNOME 50, Wayland:

    - GTK 4 / libadwaita apps report every box relative to their own window and nothing on
      screen (SCREEN boxes are all at 0,0): origin = where the shell says the window is.
    - X11 apps under XWayland (Spotify, Electron without Wayland) know where they are:
      the frame's SCREEN box is the client area. Some report their controls in device
      pixels (twice the logical size at 200%), visible as a control box wider than the
      window: the scale brings them back.
    """
    wx, wy = float(window.get("x", 0)), float(window.get("y", 0))
    ww = float(window.get("width", 0) or 0)
    origin_x, origin_y = wx, wy
    if frame_screen and (frame_screen[0] or frame_screen[1]):
        origin_x, origin_y = float(frame_screen[0]), float(frame_screen[1])
    elif frame_window and frame_window[2] and ww and frame_window[2] > ww + 1:
        # A client-side-decorated surface larger than its frame: the shadow is the margin.
        origin_x -= (frame_window[2] - ww) / 2
        origin_y -= (frame_window[2] - ww) / 2
    scale = 1.0
    frame_w = float((frame_window or [0, 0, ww])[2] or ww)
    if largest and frame_w and largest[2] > frame_w * 1.3:
        scale = frame_w / float(largest[2])
    return origin_x, origin_y, scale


def _app_scene(window: dict[str, Any], limit: int = 2500) -> Scene:
    from . import permissions
    from .linux import a11y
    from .linux.desktop import Window

    if not permissions.allowed("app_control"):
        return Scene(window, why="reading other apps' controls is switched off (nova permissions)")
    Atspi = a11y.atspi()
    if Atspi is None:
        return Scene(window, why="the accessibility service isn't available")
    win = Window(window.get("title", ""), int(window.get("pid") or 0), wm_class=window.get("wm_class", ""),
                 app_id=window.get("app_id", ""), shell_id=window.get("id"))
    frame = win.accessible
    if frame is None:
        return Scene(window, why=f"{window.get('title') or 'that app'} doesn't publish its controls; "
                                 "if it's a Chromium or Electron app, restart it once")

    def box(node: Any, kind: Any) -> list[int] | None:
        with a11y.LOCK:
            try:
                comp = node.get_component_iface()
                if comp is None:
                    return None
                b = comp.get_extents(kind)
                return [b.x, b.y, b.width, b.height] if b.width > 0 and b.height > 0 else None
            except Exception:
                return None

    rows: list[tuple[Any, str, str, list[int]]] = []
    largest: list[int] | None = None
    for node in a11y.walk(frame, limit=limit, showing_only=True):
        role = a11y.role(node)
        if role in ("document web", "document frame", "panel", "filler", "scroll pane") and largest is None:
            largest = box(node, Atspi.CoordType.WINDOW)
        if role not in INTERACTIVE_ROLES:
            continue
        name = a11y.name(node)
        if not name:
            with a11y.LOCK:
                try:
                    name = (node.get_description() or "").strip()
                except Exception:
                    name = ""
        if not name:
            continue
        rect = box(node, Atspi.CoordType.WINDOW)
        if rect:
            rows.append((node, name, role, rect))
    ox, oy, scale = app_geometry(window, box(frame, Atspi.CoordType.WINDOW), box(frame, Atspi.CoordType.SCREEN),
                                 largest)
    right, bottom = window.get("x", 0) + window.get("width", 0), window.get("y", 0) + window.get("height", 0)
    targets = []
    for node, name, role, (x, y, w, h) in rows:
        rect = [round(ox + x * scale), round(oy + y * scale), max(1, round(w * scale)), max(1, round(h * scale))]
        if rect[0] >= right or rect[1] >= bottom or rect[0] + rect[2] <= window.get("x", 0) \
                or rect[1] + rect[3] <= window.get("y", 0):
            continue   # scrolled out of the window
        targets.append(Target(name, role, rect, "app", raw=node, risky=bool(_RISKY.search(name))))
    return Scene(window, targets, "app")


def scene() -> Scene:
    """Everything on screen Nova could point at, in the window the owner is looking at."""
    if not IS_LINUX:
        return Scene({}, why="pointing on screen needs GNOME (Linux)")
    window = front_window()
    if not window:
        return Scene({}, why="I can't tell which window you're looking at")
    if _is_browser(window):
        web = _web_scene(window)
        if web is not None:
            return web
    return _app_scene(window)


# -- choosing --------------------------------------------------------------------------------
def rank(query: str, targets: list[Target]) -> list[Target]:
    """Targets by how well they answer the request, best first; one per name."""
    seen: dict[str, Target] = {}
    for target in targets:
        s = score(query, target.name, target.tip)
        if s <= 0:
            continue
        key = target.name.lower()
        target.score = s
        if key not in seen:
            seen[key] = target
        elif s > seen[key].score:
            target.twins = [seen[key], *seen[key].twins]
            seen[key].twins = []
            seen[key] = target
        else:
            seen[key].twins.append(target)
    return sorted(seen.values(), key=lambda t: (-t.score, len(t.name)))


PICK_SYSTEM = """You help a person use the app on their screen. You get a numbered list of the
controls visible in it, and what the person said. Choose the ONE control they would press to
do what they asked (for a question like "how do I share my screen", the control that does it).
Reply with JSON only: {"index": <number or null>, "confidence": <0 to 1>}.
Use null when no control in the list does it, or when unsure. Never guess."""


def pick_with_model(query: str, targets: list[Target], api_key: str, model: str,
                    timeout: float = 5.0) -> Target | None:
    """The free model chooses among what is really on screen; anything else is "none"."""
    from .classify import API_URL, USER_AGENT, _extract_json

    shown = targets[:150]
    if not (api_key and model and shown):
        return None
    lines = "\n".join(f"{i}. {t.role}: {t.name[:70]}" + (f" ({t.tip[:50]})" if t.tip else "")
                      for i, t in enumerate(shown, start=1))
    body = {"model": model, "temperature": 0, "max_tokens": 60, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": PICK_SYSTEM},
                         {"role": "user", "content": f"Controls:\n{lines}\n\nThey said: {query}"}]}
    request = urllib.request.Request(API_URL, data=json.dumps(body).encode("utf-8"),
                                     headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
                                              "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            reply = json.loads(response.read().decode("utf-8"))
        answer = _extract_json(reply["choices"][0]["message"]["content"])
        index, confidence = answer.get("index"), float(answer.get("confidence") or 0)
    except Exception as exc:
        log.info("pointing: the model couldn't choose: %s", exc)
        return None
    if not isinstance(index, int) or not 1 <= index <= len(shown) or confidence < 0.6:
        return None
    chosen = shown[index - 1]
    chosen.score = min(confidence, 0.85)
    return chosen


def choose(query: str, found: Scene, model: Callable[[str, list[Target]], Target | None] | None = None
           ) -> Target | None:
    ranked = rank(query, found.targets)
    if ranked and ranked[0].score >= CONFIDENT and (len(ranked) == 1 or ranked[0].score - ranked[1].score >= 0.05
                                                     or ranked[0].name.lower() == ranked[1].name.lower()):
        return ranked[0]
    if model is not None and found.targets:
        # Words were unsure: let the model choose, best guesses first so they survive the cut.
        order = ranked + [t for t in found.targets if t not in ranked]
        return model(query, order)
    return None


# -- saying where, drawing, pressing ---------------------------------------------------------
def where(target: Target, window: dict[str, Any]) -> str:
    """"at the bottom of the window, in the middle" from the box and the window."""
    x, y, w, h = target.rect
    wx, wy = window.get("x", 0), window.get("y", 0)
    ww, wh = max(1, window.get("width", 1)), max(1, window.get("height", 1))
    cx, cy = (x + w / 2 - wx) / ww, (y + h / 2 - wy) / wh
    vertical = "at the top" if cy < 0.22 else "at the bottom" if cy > 0.78 else "in the middle"
    side = "on the left" if cx < 0.3 else "on the right" if cx > 0.7 else "in the middle"
    if vertical == side == "in the middle":
        return "in the middle of the window"
    if side == "in the middle":
        return f"{vertical} of the window, in the middle"
    if vertical == "in the middle":
        return f"{side} of the window"
    return f"{vertical} {side}"


# GTK 4 sums each control's offset from its parent and miscounts a margin here and there
# (measured on GNOME 50: the Calculator keypad 12 px low and right, its header buttons 7 px
# high and left). Web pages are exact. So app rings get room to be a little wrong in.
APP_SLACK = 8


def drawable(target: Target, window: dict[str, Any]) -> bool:
    """Only draw where the box really is in the window: an app that reports nonsense
    (some XWayland ones do) gets its button named and offered, not a ring in the wrong place."""
    x, y, w, h = target.rect
    wx, wy, ww, wh = (window.get(k, 0) for k in ("x", "y", "width", "height"))
    if not ww or not wh or w <= 0 or h <= 0 or w > ww or h > wh:
        return False
    cx, cy = x + w / 2, y + h / 2
    return wx <= cx <= wx + ww and wy <= cy <= wy + wh


def show(targets: list[Target], label: str = "", seconds: float = POINT_SECONDS,
         window: dict[str, Any] | None = None) -> bool:
    """Ring the targets on the real screen. False if nothing could honestly be drawn."""
    from .linux import shell

    marks = []
    for i, t in enumerate(targets):
        if window is not None and not drawable(t, window):
            continue
        slack = APP_SLACK if t.source == "app" else 0
        marks.append({"x": t.rect[0] - slack, "y": t.rect[1] - slack, "width": t.rect[2] + 2 * slack,
                      "height": t.rect[3] + 2 * slack, "label": label if i == 0 else ""})
    return bool(marks) and shell.point(marks, seconds)


def hide() -> bool:
    from .linux import shell

    return shell.unpoint()


class PressError(RuntimeError):
    pass


def press(target: Target) -> str:
    """Press it: the extension's click ladder for a page, the control's own action for an app."""
    if target.source == "web":
        from .automation.extension import BRIDGE, ExtensionBrowser, ExtensionError

        if BRIDGE.connected:
            try:
                return ExtensionBrowser().act_click(ref=target.ref, guard=False) or f"Pressed {target.name}"
            except ExtensionError as exc:
                raise PressError(str(exc)) from exc
        result = _ext_call("click", {"target": {"ref": target.ref}}, timeout=30)
        if result is None:
            raise PressError("the Nova extension didn't answer")
        return str(result.get("page") or f"Pressed {target.name}")
    from .linux import a11y, keys, shell
    from .linux.desktop import _press

    class _Control:
        def __init__(self, raw: Any, name: str) -> None:
            self.raw, self.name = raw, name

    tries = [target, *target.twins]
    for one in tries:
        if _press(_Control(one.raw, one.name)):
            return f"Pressed {target.name}"
    for one in tries:   # a keyboard user's way: focus it, press Enter
        with a11y.LOCK:
            try:
                component = one.raw.get_component_iface()
                if component is not None and component.grab_focus() and shell.keys(keys.tap(keys.NAMED["ENTER"])):
                    return f"Pressed {target.name}"
            except Exception:
                pass
    raise PressError(f"“{target.name}” offers no way to press it")


@dataclass
class Pointed:
    target: Target
    window: dict[str, Any]
    at: float = field(default_factory=time.monotonic)

    def fresh(self, seconds: float = 120) -> bool:
        return time.monotonic() - self.at < seconds


def find(utterance: str, model: Callable[[str, list[Target]], Target | None] | None = None
         ) -> tuple[Target | None, Scene]:
    """The control the words mean in the window in front, or None and why."""
    query = wanted(utterance) or utterance
    found = scene()
    if not found.targets:
        return None, found
    return choose(without_app(query, found.window), found, model), found


