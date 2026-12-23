"""What is on the screen right now, captured the moment Nova is summoned over an app.

Called by the overlay hotkey *before* Nova's own window takes focus, so it describes
the app the owner was in, not Nova:

    app / title         the foreground window (awareness.collector's own lookup)
    selection           the selected text, through the accessibility tree
    rects               where that selection is on screen, for the ink lock brackets
    focus_rect          the focused control's box, when nothing is selected
    excerpt             visible text around the focus (AfterThought's reader), bounded
    monitor / frame     the monitor it is on, and a still of it for the overlay to draw on

Privacy is AfterThought's: a denied app or title (password managers, banking, private
windows, WhatsApp, Instagram) yields the app name and nothing read from it, and every
piece of text kept goes through the same secret stripping.

The probes are the system's (host.screens). Every one is bounded and wrapped: a slow or
hostile app costs at most a second and never the overlay.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from . import host

SELECTION_LIMIT = 4000
EXCERPT_LIMIT = 2500


def _bounded(fn, timeout: float = 1.2) -> Any:
    """Run a probe of another app on its own thread, giving up after `timeout`."""
    result: dict[str, Any] = {}

    def probe() -> None:
        try:
            with host.screens.probing(), physical_pixels():   # selection boxes in the monitor's pixels
                result["value"] = fn()
        except Exception:
            result["value"] = None

    worker = threading.Thread(target=probe, name="screen-context", daemon=True)
    worker.start()
    worker.join(timeout)
    return result.get("value")


def physical_pixels():
    """Measure and place in the same pixels as the monitor rectangle, on this thread."""
    return host.screens.physical_pixels()


def _selection() -> dict[str, Any] | None:
    return host.screens.selection(SELECTION_LIMIT)


def _foreground_rects() -> tuple[list[int] | None, list[int] | None]:
    return host.screens.foreground_rects()


def _grab(frame_path: Path, monitor: list[int], out: dict[str, str]) -> None:
    """A still of one monitor, as JPEG: a 2880x1800 PNG took half a second to encode,
    the JPEG takes about fifty milliseconds and looks the same under the overlay's dim."""
    try:
        with physical_pixels():
            host.screens.grab(frame_path, monitor, out)
    except Exception:
        pass


def capture(frame_path: Path | None = None, deny_apps: set[str] | None = None,
            deny_titles: list[str] | None = None) -> dict[str, Any]:
    """Everything the overlay and the agent need about the screen, right now."""
    from .afterthought import privacy
    from .afterthought.capture import window_text

    started = time.monotonic()
    front = host.screens.front_app() or ("", "")   # never Nova itself, where that can be told
    process, title = front
    with physical_pixels():
        window, monitor = _foreground_rects()
    # The still is grabbed beside the UI Automation probes rather than after them: the
    # two don't touch each other and the overlay waits for both.
    grabbed: dict[str, str] = {}
    grabber = None
    from . import permissions

    if frame_path is not None and monitor and permissions.allowed("screenshots"):
        grabber = threading.Thread(target=_grab, args=(frame_path, monitor, grabbed), name="screen-grab", daemon=True)
        grabber.start()
    context: dict[str, Any] = {"process": process, "title": title, "window": window, "monitor": monitor,
                               "selection": "", "rects": [], "focus_rect": None, "excerpt": "",
                               "private": False, "frame": "", "at": time.time()}
    from . import permissions

    if privacy.denied(process, title, deny_apps or set(), deny_titles or []):
        context["private"] = True   # the name only: nothing is read from a private window
    elif not permissions.allowed("screen_text"):
        pass   # the owner switched reading off: the overlay still opens, knowing only the app
    else:
        found = _bounded(_selection) or {}
        context.update({k: v for k, v in found.items() if v})
        context["selection"] = privacy.redact(context.get("selection", ""))
        if not context["selection"]:
            context["excerpt"] = privacy.redact(window_text(EXCERPT_LIMIT, timeout=1.0) or "")
    if grabber is not None:
        grabber.join(3.0)
        context["frame"] = grabbed.get("path", "")
    context["took_ms"] = int((time.monotonic() - started) * 1000)
    return context


def describe(context: dict[str, Any]) -> str:
    """The context line an agent gets in front of the question."""
    from .awareness.collapse import app_name

    app = app_name(context.get("process", "")) if context.get("process") else "an app"
    lines = [f"The user summoned you over {app}, window titled “{context.get('title', '')}”, "
             "and is asking about what is on their screen."]
    if context.get("private"):
        lines.append("That window is private (a password manager, banking or similar): nothing was read from it.")
    if context.get("selection"):
        lines.append(f"They have this selected:\n'''\n{context['selection']}\n'''")
    elif context.get("excerpt"):
        lines.append(f"Visible text around the cursor:\n'''\n{context['excerpt']}\n'''")
    lines.append("If they ask how to do something in that app, where a control is, or where to click, call "
                 "point_at to ring the control on their real screen instead of describing it; it never presses "
                 "anything. Only press something when they plainly ask you to.")
    lines.append("Answer about that, briefly. Then ALWAYS end with one line "
                 "[[CHOICES: first | second | third]]: two or three short, imperative next steps the user "
                 "could take from here (for a pure explanation, follow-ups such as 'Explain it simpler' or "
                 "'Show an example'). It is shown as numbered buttons and never read aloud.")
    return "\n".join(lines)
