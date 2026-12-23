"""automation/desktop.py's primitives, on Linux: windows from the shell extension,
controls from AT-SPI, keystrokes through the extension's virtual keyboard.

The names, arguments and errors match the Windows module on purpose. Automations,
the agents' tools and `main.py ui ...` call desktop.click("Calculator", "Five") the same
way on both, and the generic parts (best_match, click_best, wait_value, wait_title) are
shared rather than written twice. automation/desktop.py takes these from host.desktop;
windows/nova_windows/desktop.py is the other half.

Control types are given Windows' names ("Button", "Edit", "ListItem"), so a filter or a
saved automation written against UI Automation still means the same thing here.
"""

from __future__ import annotations

import logging
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from assistant.automation.controls import INTERACTIVE_TYPES, MAX_WALK, AutomationError, ControlInfo
from . import a11y, keys, shell

log = logging.getLogger("nova.linux.desktop")

# AT-SPI role name -> the UI Automation control type the rest of Nova speaks.
ROLE_TYPES = {
    "push button": "Button", "toggle button": "Button", "button": "Button",
    "menu item": "MenuItem", "check menu item": "MenuItem", "radio menu item": "MenuItem",
    "list item": "ListItem", "link": "Hyperlink",
    "entry": "Edit", "text": "Edit", "password text": "Edit", "editbar": "Edit", "spin button": "Edit",
    "check box": "CheckBox", "radio button": "RadioButton", "page tab": "TabItem",
    "combo box": "ComboBox", "tree item": "TreeItem", "table cell": "TreeItem",
    "slider": "Slider", "document web": "Document", "document frame": "Document", "document text": "Document",
    "menu": "Menu", "menu bar": "MenuBar", "tool bar": "ToolBar", "list": "List", "tree": "Tree",
    "frame": "Window", "dialog": "Window", "label": "Text", "static": "Text", "heading": "Text",
    "paragraph": "Text", "section": "Group", "panel": "Pane", "filler": "Pane", "image": "Image",
    "scroll bar": "ScrollBar", "status bar": "StatusBar", "progress bar": "ProgressBar",
}
_PRESS_ACTIONS = ("click", "press", "activate", "jump", "toggle", "select", "open")


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


# -- windows --------------------------------------------------------------------------------
class Window:
    """One top-level window: what pywinauto's wrapper was to the Windows code."""

    def __init__(self, title: str, pid: int, process: str = "", wm_class: str = "", app_id: str = "",
                 shell_id: int | None = None, accessible: Any = None) -> None:
        self.title = title
        self.pid = pid
        self.process = process or a11y.process_name(pid)
        self.wm_class = wm_class
        self.app_id = app_id
        self.shell_id = shell_id
        self._accessible = accessible

    def window_text(self) -> str:
        """The title now, not when it was found: players put the track in it."""
        if self.shell_id is not None:
            for row in shell.windows():
                if row.get("id") == self.shell_id:
                    self.title = row.get("title", "") or self.title
                    return self.title
        if self._accessible is not None:
            live = a11y.name(self._accessible)
            if live:
                self.title = live
        return self.title

    def process_id(self) -> int:
        return self.pid

    def is_visible(self) -> bool:
        if self.shell_id is not None:
            return any(row.get("id") == self.shell_id for row in shell.windows())
        return self._accessible is not None and bool(a11y.role(self._accessible))

    @property
    def accessible(self) -> Any:
        """The window's AT-SPI frame, matched by process and title the first time it's needed."""
        if self._accessible is None or not a11y.role(self._accessible):
            self._accessible = _frame_for(self.pid, self.title)
        return self._accessible

    def matches_exe(self, wanted: str) -> bool:
        wanted = wanted.lower().removesuffix(".exe")
        names = {self.process, self.wm_class.lower(), self.app_id.lower().removesuffix(".desktop")}
        if wanted in names:
            return True
        # "claude" is claude-desktop here, "spotify" is spotify_spotify.desktop (a snap).
        return any(n and (n.startswith(wanted + "-") or n.startswith(wanted + "_") or n.endswith("." + wanted)
                          or n.split(".")[-1] == wanted) for n in names)


def _frame_for(pid: int, title: str) -> Any:
    same_pid = [frame for _app, frame in a11y.frames() if a11y.pid_of(frame) == pid]
    for frame in same_pid:
        if a11y.name(frame) == title:
            return frame
    active = [f for f in same_pid if a11y.has_state(f, "ACTIVE")]
    return (active or same_pid or [None])[0]


def _all_windows() -> list[Window]:
    """Every window: the extension's list when it is there (it sees all of them, XWayland
    and apps with no accessibility tree included), AT-SPI's frames otherwise."""
    rows = shell.windows()
    if rows:
        return [Window(r.get("title", ""), int(r.get("pid") or 0), wm_class=r.get("wm_class", ""),
                       app_id=r.get("app_id", ""), shell_id=r.get("id")) for r in rows]
    found = []
    for app, frame in a11y.frames():
        title = a11y.name(frame)
        if a11y.name(app) == "gnome-shell" or title.startswith("Desktop Icons"):
            continue   # the shell's own stage and the desktop-icons surface are not windows
        if title and a11y.role(frame) in ("frame", "dialog", "window"):
            found.append(Window(title, a11y.pid_of(app), accessible=frame))
    return found


def list_windows(filter_text: str = "") -> list[tuple[str, int]]:
    wanted = _norm(filter_text)
    return [(w.title, w.pid) for w in _all_windows()
            if w.title and (not wanted or wanted in _norm(w.title))]


WINDOW_CACHE_SIZE = 32
TREE_GRACE = 3.0   # seconds a new window may take to publish its accessibility tree
_window_cache: OrderedDict[str, Window] = OrderedDict()


def find_window(title: str, timeout: float = 0) -> Window:
    """Best window for `title`: exact, then prefix, then substring, then regex.
    "exe:spotify" matches by program instead, for apps that retitle themselves."""
    cached = _window_cache.get(title)
    if cached is not None and cached.is_visible():
        _window_cache.move_to_end(title)
        return cached
    _window_cache.pop(title, None)
    win = _search_window(title, timeout)
    _window_cache[title] = win
    while len(_window_cache) > WINDOW_CACHE_SIZE:
        _window_cache.popitem(last=False)
    return win


def _safe_regex(pattern: str, text: str) -> bool:
    try:
        return re.search(pattern, text, re.I) is not None
    except re.error:
        return False


def _search_window(title: str, timeout: float) -> Window:
    deadline = time.time() + timeout
    wanted = _norm(title)
    exe = wanted[4:].strip() if wanted.startswith("exe:") else ""
    while True:
        candidates = []
        for win in _all_windows():
            text = win.title
            t = _norm(text)
            if exe:
                if not win.matches_exe(exe):
                    continue
                rank = 0
            elif not t:
                continue
            elif t == wanted:
                rank = 0
            elif t.startswith(wanted):
                rank = 1
            elif wanted in t:
                rank = 2
            elif _safe_regex(title, text):
                rank = 3
            else:
                continue
            candidates.append((rank, len(text), win))
        if candidates:
            return min(candidates, key=lambda c: (c[0], c[1]))[2]
        if time.time() >= deadline:
            raise AutomationError(f"No window matching '{title}'.")
        time.sleep(0.3)


def focus(title: str) -> Window:
    win = find_window(title)
    if win.shell_id is not None and shell.activate(win.shell_id):
        return win
    # Without the extension a Wayland app cannot raise another one; asking the window to
    # take focus through AT-SPI works for some toolkits and is harmless for the rest.
    frame = win.accessible
    try:
        with a11y.LOCK:
            component = frame.get_component_iface() if frame is not None else None
            if component is not None:
                component.grab_focus()
    except Exception as exc:
        log.warning("couldn't focus %r: %s", title, exc)
    return win


def minimize(title: str) -> bool:
    win = find_window(title)
    return win.shell_id is not None and shell.minimize(win.shell_id)


# -- controls -------------------------------------------------------------------------------
@dataclass
class _Element:
    raw: Any
    control_type: str
    name: str
    auto_id: str


_truncated_walk = False


def _control_type(element: Any) -> str:
    role = a11y.role(element)
    if role not in ("entry", "text", "password text") and a11y.has_state(element, "EDITABLE") \
            and role in ("section", "paragraph", "document web", "panel", "generic", ""):
        return "Edit"   # a contenteditable box: Chromium's prompt fields are these
    return ROLE_TYPES.get(role, role.title().replace(" ", ""))


def _auto_id(element: Any) -> str:
    with a11y.LOCK:
        try:
            ident = element.get_accessible_id() or ""
            if ident:
                return ident
        except Exception:
            pass
        try:
            return (element.get_attributes() or {}).get("id", "")
        except Exception:
            return ""


def snapshot(win: Window) -> list[_Element]:
    global _truncated_walk
    _permit("app_control", "Reading and clicking controls in other apps")
    frame = win.accessible
    # A GTK app shows its window a moment before it publishes the tree: GNOME Calculator,
    # started by an automation, failed its first click this way (2026-11-14).
    deadline = time.time() + TREE_GRACE
    while frame is None and time.time() < deadline:
        time.sleep(0.2)
        frame = win.accessible
    if frame is None:
        raise AutomationError(
            f"'{win.title}' has no accessibility tree. Electron and Chromium apps publish one "
            "only when accessibility is on: run `python main.py linux setup`, then restart the app.")
    elements = []
    count = 0
    for node in a11y.walk(frame, limit=MAX_WALK + 1):
        count += 1
        if count > MAX_WALK:
            break
        elements.append(_Element(node, _control_type(node), a11y.name(node), _auto_id(node)))
    _truncated_walk = count > MAX_WALK
    return elements


def list_controls(title: str, filter_text: str = "", control_type: str = "", limit: int = 60,
                  interactive_only: bool = True) -> list[ControlInfo]:
    win = find_window(title)
    wanted = _norm(filter_text)
    rows: list[ControlInfo] = []
    seen: set[tuple[str, str, str]] = set()
    for el in snapshot(win):
        ctype, name, auto_id = el.control_type, el.name, el.auto_id
        if control_type and ctype.lower() != control_type.lower():
            continue
        if interactive_only and not control_type and ctype not in INTERACTIVE_TYPES:
            continue
        if not (name or auto_id):
            continue
        if wanted and wanted not in _norm(name) and wanted not in auto_id.lower():
            continue
        key = (ctype, name, auto_id)
        if key in seen:
            continue
        seen.add(key)
        rows.append(ControlInfo(ctype, name, auto_id))
        if len(rows) >= limit:
            break
    return rows


class Control:
    def __init__(self, element: _Element, window: Window) -> None:
        self.raw = element.raw
        self.name = element.name
        self.control_type = element.control_type
        self.window = window


def find_control(title: str, name: str = "", auto_id: str = "", control_type: str = "",
                 index: int = 0, timeout: float = 5, exact: bool = False) -> Control:
    if not (name or auto_id):
        raise AutomationError("Give a control name or auto_id.")
    deadline = time.time() + timeout
    wanted = _norm(name)
    exact_only = exact
    while True:
        win = find_window(title)
        exact_hits, prefix, contains = [], [], []
        for el in snapshot(win):
            if control_type and el.control_type.lower() != control_type.lower():
                continue
            if auto_id:
                if el.auto_id == auto_id:
                    exact_hits.append(el)
                continue
            n = _norm(el.name)
            if not n:
                continue
            if n == wanted:
                exact_hits.append(el)
            elif exact_only:
                continue
            elif n.startswith(wanted):
                prefix.append(el)
            elif wanted in n:
                contains.append(el)
        matches = exact_hits or prefix or contains
        if len(matches) > index:
            return Control(matches[index], win)
        if time.time() >= deadline:
            what = f"auto_id '{auto_id}'" if auto_id else f"'{name}'"
            limit = (f" This window has more than {MAX_WALK} elements, so the search was incomplete."
                     if _truncated_walk else "")
            raise AutomationError(f"No control {what} in '{win.window_text()}'.{limit} "
                                  f"Try: python main.py ui controls \"{title}\"")
        time.sleep(0.3)


def _press(control: Control) -> bool:
    """Press it the way a screen reader would: its own action, no mouse involved."""
    with a11y.LOCK:
        try:
            action = control.raw.get_action_iface()
        except Exception:
            action = None
        if action is not None:
            try:
                names = [(action.get_action_name(i) or "").lower() for i in range(action.get_n_actions())]
            except Exception:
                names = []
            order = sorted(range(len(names)),
                           key=lambda i: next((rank for rank, word in enumerate(_PRESS_ACTIONS) if word in names[i]),
                                              len(_PRESS_ACTIONS)))
            for i in order:
                try:
                    if action.do_action(i):
                        return True
                except Exception as exc:
                    log.debug("action %s failed on %r: %s", names[i], control.name, exc)
        try:
            selection = control.raw.get_parent().get_selection_iface()
            if selection is not None and selection.select_child(control.raw.get_index_in_parent()):
                return True
        except Exception:
            pass
    return False


def click(title: str, name: str = "", auto_id: str = "", control_type: str = "", index: int = 0,
          timeout: float = 5, exact: bool = False) -> str:
    control = find_control(title, name, auto_id, control_type, index, timeout, exact)
    label = control.name or auto_id
    if _press(control):
        return label
    # Last resort: focus it and press Enter, which is what a keyboard user would do.
    focus(title)
    with a11y.LOCK:
        try:
            component = control.raw.get_component_iface()
            if component is not None:
                component.grab_focus()
        except Exception:
            pass
    if shell.keys(keys.tap(keys.NAMED["ENTER"])):
        return label
    raise AutomationError(f"'{label}' in {title} offers no way to press it.")


def _set_text(control: Control, text: str) -> bool:
    with a11y.LOCK:
        try:
            editable = control.raw.get_editable_text_iface()
        except Exception:
            editable = None
        if editable is None:
            return False
        try:
            if not editable.set_text_contents(text):
                return False
        except Exception:
            return False
    # Chromium accepts the call and may still ignore it for a rich editor: check.
    return _norm(text) in _norm(a11y.text_of(control.raw, len(text) + 200))


def _permit(name: str, what: str) -> None:
    from assistant import permissions

    if not permissions.allowed(name):
        raise AutomationError(f"{what} is switched off in Nova's permissions (nova permissions on {name}).")


def _type(text: str) -> None:
    _permit("keyboard", "Typing into other apps")
    if not shell.keys(keys.text_events(text)):
        raise AutomationError("Typing into another app needs the Nova Shell extension on Wayland "
                              "(python main.py linux setup).")


def _focus_field(title: str, control: Control, what: str) -> None:
    """Put the cursor in the field, and prove it, before a single key is typed.

    On 2026-12-06 grab_focus() on Spotify's search box returned True and the box never got
    focus (checked over AT-SPI). "something refreshing" went to Spotify's window, where the
    space is play/pause, and Enter played the row that had focus. The box's own "activate"
    action does focus it. A field that still has no focus types nothing: no stray keys."""
    focus(title)

    def focused() -> bool:
        return a11y.has_state(control.raw, "FOCUSED")

    with a11y.LOCK:
        try:
            component = control.raw.get_component_iface()
            if component is not None:
                component.grab_focus()
        except Exception:
            pass
    time.sleep(0.15)

    def settle(seconds: float) -> bool:
        # A window just brought forward takes a moment to accept focus (the second run
        # of 2026-12-06 failed at 0.3 s and the box was focused a moment later).
        deadline = time.time() + seconds
        while time.time() < deadline:
            if focused():
                return True
            time.sleep(0.15)
        return focused()

    for _attempt in range(2):
        if focused():
            break
        _press(control)
        if settle(0.9):
            break
    if not focused() and a11y.has_state(control.raw, "FOCUSABLE"):
        raise AutomationError(f"couldn't put the cursor in '{what}' in {title}, so nothing was typed")
    if focused():
        # Whatever an earlier search left in the box goes; the new text replaces it.
        _permit("keyboard", "Typing into other apps")
        shell.keys(keys.parse("^a"))


def type_text(title: str, text: str, into: str = "", auto_id: str = "") -> None:
    if into or auto_id:
        try:
            control = find_control(title, into, auto_id, control_type="Edit", timeout=2)
        except AutomationError:
            # Chromium draws a search box as a combo box (Spotify's "What do you want to
            # play?"), not an entry; the text still goes in once it has focus.
            control = find_control(title, into, auto_id, control_type="ComboBox")
        if _set_text(control, text):
            return
        _focus_field(title, control, into or auto_id)
        _type(text)
        return
    if title:
        focus(title)
        time.sleep(0.15)
    _type(text)


def send_keys(title: str, spec: str) -> None:
    """pywinauto key syntax (^ Ctrl, % Alt, + Shift, {ENTER}...), same as on Windows."""
    _permit("keyboard", "Pressing keys in other apps")
    events = keys.parse(spec)
    if title:
        focus(title)
        time.sleep(0.15)
    if not shell.keys(events):
        raise AutomationError("Pressing keys in another app needs the Nova Shell extension on Wayland "
                              "(python main.py linux setup).")


def press_vk(code: int) -> None:
    """Media and volume keys: through MPRIS when a player is there, else the key itself."""
    from . import media

    name = {0xB3: "play_pause", 0xB0: "next", 0xB1: "previous", 0xB2: "stop",
            0xAF: "volume_up", 0xAE: "volume_down", 0xAD: "mute"}.get(code)
    if name and media.send(name):
        return
    value = keys.VK_CODES.get(code)
    if value is None or not shell.keys(keys.tap(value)):
        raise AutomationError(f"couldn't press key 0x{code:02X} (no media player answered, no Nova Shell extension)")


def read(title: str, name: str = "", auto_id: str = "") -> str:
    control = find_control(title, name, auto_id)
    return a11y.text_of(control.raw) or control.name or _labels_under(control.raw)


def _labels_under(accessible, depth: int = 3) -> str:
    """A row with no text of its own shows its children's labels: GNOME Calculator's
    history entry is a list item holding "5+3", "=" and "8" (2026-11-14)."""
    words: list[str] = []

    def walk(node, level: int) -> None:
        if level > depth or len(words) > 40:
            return
        try:
            count = node.get_child_count()
        except Exception:
            return
        for index in range(min(count, 40)):
            try:
                child = node.get_child_at_index(index)
                label = child.get_name() or a11y.text_of(child)
            except Exception:
                continue
            if label:
                words.append(label)
            walk(child, level + 1)

    walk(accessible, 1)
    return " ".join(words)


def keys_problem(spec: str) -> str:
    """Why these keys couldn't be pressed (the automation doctor asks), or ""."""
    try:
        keys.parse(spec)
        return ""
    except Exception as exc:
        return str(exc)


# -- the window in front, and putting it back ------------------------------------------------
def is_minimized(win: Window) -> bool:
    if not win.shell_id:
        return False
    return any(int(w.get("id") or 0) == int(win.shell_id) and w.get("minimized") for w in shell.windows())


def is_focused(win: Window) -> bool:
    """GNOME Shell knows which window is in front."""
    front = shell.focused() or {}
    return bool(win.shell_id) and int(front.get("id") or 0) == int(win.shell_id)


def in_front() -> dict | None:
    """The window in front now, to put back when a background automation ends."""
    try:
        return shell.focused()
    except Exception:
        return None


def bring_back(front: dict) -> None:
    try:
        now = shell.focused() or {}
        if front.get("id") and now.get("id") != front.get("id"):
            shell.activate(int(front["id"]))
    except Exception:
        pass


# -- open windows by what they are called ("close spotify") -----------------------------------
def open_window(app: str) -> dict | None:
    """The open window of an app, by title or program: the one in front first."""
    name = re.sub(r"^(?:the|my)\s+", "", " ".join(app.lower().split()))
    if not name:
        return None
    found = [w for w in shell.windows()
             if name in f"{w.get('title', '')} {w.get('wm_class', '')} {w.get('app_id', '')}".lower()
             and "nova" not in str(w.get("wm_class", "")).lower()]
    # The one in front first, then the one shown, then any.
    found.sort(key=lambda w: (not w.get("focused"), bool(w.get("minimized"))))
    return found[0] if found else None


def close_window(window: dict) -> bool:
    return shell.close(int(window["id"]))


def activate_window(window: dict) -> bool:
    return shell.activate(int(window["id"]))
