"""Knowing that another app or a folder changed, pushed by Windows (automation/watch.py)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import threading
from pathlib import Path
from typing import Callable


def hook_events(pid: int, on_event: Callable[[], None]) -> Callable[[], None]:
    """Call `on_event` whenever the process's accessibility tree changes. Returns stop()."""
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    proc_type = ctypes.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)
    callback = proc_type(lambda *args: on_event())
    started = threading.Event()
    holder: dict[str, int] = {}

    def pump() -> None:
        holder["thread"] = kernel32.GetCurrentThreadId()
        # EVENT_OBJECT_CREATE .. EVENT_OBJECT_END: create, destroy, show, hide, name change...
        hook = user32.SetWinEventHook(0x8000, 0x80FF, 0, callback, pid, 0, 0)  # out of context
        started.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWinEvent(hook)

    thread = threading.Thread(target=pump, name=f"winevents-{pid}", daemon=True)
    thread.start()
    started.wait(2)

    def stop() -> None:
        if "thread" in holder:
            user32.PostThreadMessageW(holder["thread"], 0x0012, 0, 0)  # WM_QUIT
        _ = callback  # kept alive until the hook is gone

    return stop


def watch_folder(path: str, on_change: Callable[[str], None], ignored: set[str]) -> Callable[[], None]:
    """Call `on_change(relative path)` for each file changed under `path`. Returns stop()."""
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateFileW.restype = wt.HANDLE
    handle = kernel32.CreateFileW(str(path), 0x0001, 0x7, None, 3, 0x02000000, None)
    if handle in (None, wt.HANDLE(-1).value):
        return lambda: None
    stopping = threading.Event()

    def loop() -> None:
        buffer = ctypes.create_string_buffer(64 * 1024)
        returned = wt.DWORD()
        flags = 0x1 | 0x2 | 0x8 | 0x10   # file name, dir name, size, last write
        while not stopping.is_set():
            ok = kernel32.ReadDirectoryChangesW(handle, buffer, len(buffer), True, flags,
                                                ctypes.byref(returned), None, None)
            if not ok or stopping.is_set():
                break
            offset = 0
            while returned.value:
                next_offset, _action, length = (int.from_bytes(buffer.raw[offset + i:offset + i + 4], "little")
                                                for i in (0, 4, 8))
                name = buffer.raw[offset + 12:offset + 12 + length].decode("utf-16-le", "replace")
                if not (set(Path(name).parts) & ignored):
                    on_change(name)
                if not next_offset:
                    break
                offset += next_offset
        kernel32.CloseHandle(handle)

    threading.Thread(target=loop, name="folder-watch", daemon=True).start()

    def stop() -> None:
        stopping.set()
        kernel32.CancelIoEx(handle, None)

    return stop
