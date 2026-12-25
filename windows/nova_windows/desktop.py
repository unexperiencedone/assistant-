"""automation/desktop.py's primitives on Windows: UI Automation through pywinauto.

Controls are found by their accessible name (what a screen reader says, e.g.
Calculator's "Five" or "Equals") or AutomationId, the same way for classic
Win32, WinUI/Store apps and most Chromium/Electron apps.

Clicks prefer the Invoke pattern, which presses the control without moving the
mouse; real mouse clicks are only used when a control doesn't support it.
"""

from __future__ import annotations

import logging
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from assistant.automation.controls import INTERACTIVE_TYPES, MAX_WALK, AutomationError, ControlInfo

log = logging.getLogger("nova.windows.desktop")


def _attach_default_desktop() -> None:
    try:
        import ctypes
        u = ctypes.windll.user32
        hdesk = u.OpenDesktopW("default", 0, False, 0x01FF)
        if hdesk:
            u.SetThreadDesktop(hdesk)
    except Exception:
        pass


def _desktop():
    from pywinauto import Desktop

    _attach_default_desktop()
    return Desktop(backend="uia")


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


# -- windows ----------------------------------------------------------------------------
def list_windows(filter_text: str = "") -> list[tuple[str, int]]:
    rows = []
    for win in _desktop().windows():
        try:
            title = win.window_text()
            if title and win.is_visible() and (not filter_text or _norm(filter_text) in _norm(title)):
                rows.append((title, win.process_id()))
        except Exception:
            continue
    return rows


WINDOW_CACHE_SIZE = 32  # Nova runs for days: this cache must not grow without limit
_window_cache: OrderedDict[str, Any] = OrderedDict()


def find_window(title: str, timeout: float = 0):
    """Best visible top-level window for `title`: exact, then prefix, then substring, then regex."""
    cached = _window_cache.get(title)
    if cached is not None:
        try:
            if cached.is_visible():  # still open: skip re-scanning every window on the desktop
                _window_cache.move_to_end(title)
                return cached
        except Exception as exc:
            log.debug("cached window %r no longer usable: %s", title, exc)
        _window_cache.pop(title, None)
    win = _search_window(title, timeout)
    _window_cache[title] = win
    _window_cache.move_to_end(title)
    while len(_window_cache) > WINDOW_CACHE_SIZE:
        _window_cache.popitem(last=False)
    return win


def _exe_name(win) -> str:
    """Basename of the window's process, lowercased and without .exe ("" if it can't be read)."""
    try:
        from pywinauto.application import process_module

        return process_module(win.element_info.process_id).rsplit("\\", 1)[-1].lower().removesuffix(".exe")
    except Exception:
        return ""


def _search_window(title: str, timeout: float):
    deadline = time.time() + timeout
    wanted = _norm(title)
    # "exe:spotify" matches by process instead of title, for apps that rename their window constantly.
    exe = wanted[4:].strip().removesuffix(".exe") if wanted.startswith("exe:") else ""
    while True:
        candidates = []
        for win in _desktop().windows():
            try:
                text = win.window_text()
                if not text or not win.is_visible():
                    continue
            except Exception:
                continue
            t = _norm(text)
            if exe:
                if _exe_name(win) != exe:
                    continue
                rank = 0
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


def _safe_regex(pattern: str, text: str) -> bool:
    try:
        return re.search(pattern, text, re.I) is not None
    except re.error:
        return False


def focus(title: str):
    win = find_window(title)
    try:
        if win.get_show_state() == 2:  # minimized
            win.restore()
        win.set_focus()
    except Exception as exc:
        # Windows refuses focus changes in some states; the action often still works.
        log.warning("couldn't focus %r: %s", title, exc)
    return win


def minimize(title: str) -> bool:
    win = find_window(title)
    try:
        win.minimize()
        return True
    except Exception as exc:
        log.warning("couldn't minimize %r: %s", title, exc)
        return False


# -- controls ---------------------------------------------------------------------------
_NAME, _CONTROL_TYPE, _AUTOMATION_ID = 30005, 30003, 30011  # UIA property ids
_TREE_SCOPE_DESCENDANTS = 4


@dataclass
class _Element:
    raw: Any  # IUIAutomationElement with cached properties
    control_type: str
    name: str
    auto_id: str


_truncated_walk = False  # set when a window has more elements than MAX_WALK


def snapshot(win) -> list[_Element]:
    """Every descendant with name/type/id fetched in ONE cross-process call.

    Reading properties element by element costs a round trip each (Calculator: ~8 s);
    a UIA cache request returns them all at once (~0.1 s).
    """
    from pywinauto.uia_defines import IUIA

    uia = IUIA()
    type_names = _control_type_names(uia)
    request = uia.iuia.CreateCacheRequest()
    for prop in (_NAME, _CONTROL_TYPE, _AUTOMATION_ID):
        request.AddProperty(prop)
    found = win.element_info.element.FindAllBuildCache(_TREE_SCOPE_DESCENDANTS, uia.true_condition, request)
    global _truncated_walk
    _truncated_walk = found.Length > MAX_WALK
    if _truncated_walk:
        log.warning("%r has %d elements; only the first %d were searched", win.window_text(), found.Length, MAX_WALK)
    elements = []
    for i in range(min(found.Length, MAX_WALK)):
        raw = found.GetElement(i)
        try:
            elements.append(_Element(raw, type_names.get(raw.CachedControlType, ""),
                                     (raw.CachedName or "").strip(), raw.CachedAutomationId or ""))
        except Exception as exc:
            log.debug("skipped an element: %s", exc)
            continue
    return elements


_TYPE_NAMES: dict[int, str] = {}


def _control_type_names(uia) -> dict[int, str]:
    if not _TYPE_NAMES:
        _TYPE_NAMES.update({v: k for k, v in uia.known_control_types.items()})
    return _TYPE_NAMES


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


def find_control(title: str, name: str = "", auto_id: str = "", control_type: str = "",
                 index: int = 0, timeout: float = 5, exact: bool = False):
    """A control by exact name or AutomationId, falling back to case-insensitive prefix/substring.

    `exact` turns that fallback off, for names like "Play" that would otherwise match a longer
    button ("Play Album - Ed Sheeran") once the one you meant is gone.
    """
    from pywinauto.controls.uiawrapper import UIAWrapper
    from pywinauto.uia_element_info import UIAElementInfo

    if not (name or auto_id):
        raise AutomationError("Give a control name or auto_id.")
    deadline = time.time() + timeout
    wanted = _norm(name)
    exact_only = exact
    while True:
        win = find_window(title)
        exact, prefix, contains = [], [], []
        for el in snapshot(win):
            if control_type and el.control_type.lower() != control_type.lower():
                continue
            if auto_id:
                if el.auto_id == auto_id:
                    exact.append(el)
                continue
            n = _norm(el.name)
            if not n:
                continue
            if n == wanted:
                exact.append(el)
            elif exact_only:
                continue
            elif n.startswith(wanted):
                prefix.append(el)
            elif wanted in n:
                contains.append(el)
        matches = exact or prefix or contains
        if len(matches) > index:
            return UIAWrapper(UIAElementInfo(matches[index].raw))
        if time.time() >= deadline:
            what = f"auto_id '{auto_id}'" if auto_id else f"'{name}'"
            # "Not found" and "didn't look at all of it" are different answers.
            limit = (f" This window has more than {MAX_WALK} elements, so the search was incomplete."
                     if _truncated_walk else "")
            raise AutomationError(f"No control {what} in '{win.window_text()}'.{limit} "
                                  f"Try: nova-cli ui controls \"{title}\"")
        time.sleep(0.3)


def click(title: str, name: str = "", auto_id: str = "", control_type: str = "", index: int = 0,
          timeout: float = 5, exact: bool = False) -> str:
    control = find_control(title, name, auto_id, control_type, index, timeout, exact)
    label = control.element_info.name or auto_id
    for pattern in ("invoke", "toggle", "select"):
        method = getattr(control, pattern, None)
        if method is None:
            continue
        try:
            method()
            return label
        except Exception as exc:
            log.debug("%s() failed on %r, trying the next way to press it: %s", pattern, label, exc)
            continue
    focus(title)
    control.click_input()  # last resort: a real mouse click at the control's position
    return label


def type_text(title: str, text: str, into: str = "", auto_id: str = "") -> None:
    if into or auto_id:
        control = find_control(title, into, auto_id, control_type="Edit")
        try:
            control.set_edit_text(text)
            return
        except Exception:
            control.set_focus()
            control.type_keys(text, with_spaces=True, with_newlines=True, pause=0.01)
            return
    win = focus(title)
    win.type_keys(text, with_spaces=True, with_newlines=True, pause=0.01)


def send_keys(title: str, spec: str) -> None:
    """pywinauto key syntax: ^ Ctrl, % Alt, + Shift, {ENTER}, {TAB}... (media keys: use press_vk)."""
    from pywinauto.keyboard import send_keys as _send

    if title:
        focus(title)
        time.sleep(0.15)
    _send(spec, pause=0.02)


def press_vk(code: int) -> None:
    """Tap a virtual key system-wide (media and volume keys go to whatever is playing, no focus needed)."""
    import ctypes

    _attach_default_desktop()
    keyup = 0x0002
    ctypes.windll.user32.keybd_event(code, 0, 0, 0)
    ctypes.windll.user32.keybd_event(code, 0, keyup, 0)


def read(title: str, name: str = "", auto_id: str = "") -> str:
    control = find_control(title, name, auto_id)
    for getter in ("get_value", "window_text"):
        try:
            value = getattr(control, getter)()
            if value:
                return str(value)
        except Exception:
            continue
    return control.element_info.name or ""


def keys_problem(spec: str) -> str:
    """Why these keys couldn't be pressed (the automation doctor asks), or ""."""
    try:
        from pywinauto.keyboard import parse_keys

        parse_keys(spec)
        return ""
    except Exception as exc:
        return str(exc)


# -- the window in front, and putting it back ------------------------------------------------
def is_minimized(win) -> bool:
    try:
        return bool(win.is_minimized())
    except Exception:
        return False


def is_focused(win) -> bool:
    for name in ("has_focus", "is_active"):
        method = getattr(win, name, None)
        if callable(method):
            try:
                return bool(method())
            except Exception:
                return False
    return False


def _user32():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    return user32


def _title(user32, hwnd) -> str:
    import ctypes

    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def _pid(user32, hwnd) -> int:
    from ctypes import byref, wintypes

    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, byref(pid))
    return int(pid.value)


def _program(pid: int) -> str:
    """The window's program, lowercased, without .exe ("" if it can't be read)."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(1024)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return ""
        return buffer.value.rsplit("\\", 1)[-1].lower().removesuffix(".exe")
    finally:
        kernel32.CloseHandle(handle)


def _describe(user32, hwnd, front=None) -> dict:
    pid = _pid(user32, hwnd)
    return {"id": int(hwnd), "title": _title(user32, hwnd), "pid": pid, "app_id": _program(pid),
            "focused": bool(front and int(front) == int(hwnd)), "minimized": bool(user32.IsIconic(hwnd))}


def _cloaked(hwnd) -> bool:
    """Visible to Windows but not on screen: a suspended Store app's frame, a closed Settings
    window kept for its next start. Such a window must not match "close settings"."""
    import ctypes
    from ctypes import wintypes

    try:
        value = wintypes.DWORD(0)
        ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(value), 4)  # DWMWA_CLOAKED
        return bool(value.value)
    except OSError:
        return False


def _top_windows(user32) -> list[int]:
    """Visible, titled, unowned top-level windows: the ones on the taskbar."""
    import ctypes
    from ctypes import wintypes

    found: list[int] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        # GW_OWNER: dialogs are owned. WS_EX_TOOLWINDOW: overlays (NVIDIA, the input host).
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0 \
                and not user32.GetWindow(hwnd, 4) \
                and not user32.GetWindowLongW(hwnd, -20) & 0x00000080 and not _cloaked(hwnd):
            found.append(int(hwnd))
        return True

    user32.EnumWindows(proc(each), 0)
    return found


def _activate(user32, hwnd) -> bool:
    """SetForegroundWindow, which Windows refuses to a background process unless it
    shares input with the window in front for a moment."""
    import ctypes

    if not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)   # SW_RESTORE
    if user32.SetForegroundWindow(hwnd):
        return True
    front = user32.GetForegroundWindow()
    mine = ctypes.windll.kernel32.GetCurrentThreadId()
    theirs = user32.GetWindowThreadProcessId(front, None) if front else 0
    attached = bool(theirs and theirs != mine and user32.AttachThreadInput(mine, theirs, True))
    try:
        user32.BringWindowToTop(hwnd)
        ok = bool(user32.SetForegroundWindow(hwnd))
    finally:
        if attached:
            user32.AttachThreadInput(mine, theirs, False)
    return ok


def in_front() -> dict | None:
    """The window in front now, to put back when a background automation ends."""
    try:
        user32 = _user32()
        hwnd = user32.GetForegroundWindow()
        return _describe(user32, hwnd, hwnd) if hwnd else None
    except Exception:
        return None


def bring_back(front: dict) -> None:
    """The other half of in_front(): only if something else took the front meanwhile."""
    try:
        user32 = _user32()
        wanted = int(front.get("id") or 0)
        now = user32.GetForegroundWindow()
        if wanted and int(now or 0) != wanted:
            _activate(user32, wanted)
    except Exception:
        pass


# -- open windows by what they are called ("close spotify") -----------------------------------
def open_window(app: str) -> dict | None:
    """The open window of an app, by title or program: the one in front first."""
    name = re.sub(r"^(?:the|my)\s+", "", _norm(app or ""))
    if not name:
        return None
    try:
        user32 = _user32()
        front = user32.GetForegroundWindow()
        found = []
        for hwnd in _top_windows(user32):
            row = _describe(user32, hwnd, front)
            if "nova" in row["title"].lower() and row["app_id"] in ("python", "pythonw", "nova", "msedgewebview2"):
                continue
            if name in f"{row['title']} {row['app_id']}".lower():
                found.append(row)
    except Exception as exc:
        log.warning("couldn't list windows: %s", exc)
        return None
    found.sort(key=lambda w: (not w["focused"], w["minimized"]))
    return found[0] if found else None


def close_window(window: dict) -> bool:
    """WM_CLOSE: the app closes itself, so unsaved work still gets its own question."""
    try:
        user32 = _user32()
        hwnd = int(window["id"])
        return bool(user32.IsWindow(hwnd) and user32.PostMessageW(hwnd, 0x0010, 0, 0))
    except Exception:
        return False


def activate_window(window: dict) -> bool:
    try:
        return _activate(_user32(), int(window["id"]))
    except Exception:
        return False
