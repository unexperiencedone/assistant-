"""Which files change under a folder, from the kernel (inotify), through ctypes.

Windows' ReadDirectoryChangesW watches a whole tree with one handle; inotify watches one
directory per descriptor, so every folder under the root gets its own watch, and new
folders are added as they appear. Folders like .git and node_modules are never watched:
an agent's npm install would otherwise be thousands of events about nothing.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import select
import struct
import threading
from pathlib import Path
from typing import Callable, Iterable

IN_MODIFY, IN_CLOSE_WRITE, IN_MOVED_FROM, IN_MOVED_TO = 0x2, 0x8, 0x40, 0x80
IN_CREATE, IN_DELETE, IN_ISDIR, IN_Q_OVERFLOW = 0x100, 0x200, 0x40000000, 0x4000
MASK = IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO | IN_CREATE | IN_DELETE | IN_MODIFY
MAX_WATCHES = 4000
_EVENT = struct.Struct("iIII")

_libc = None


def _lib():
    global _libc
    if _libc is None:
        _libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
    return _libc


def watch_tree(root: str, on_change: Callable[[str], None], ignored: Iterable[str] = ()) -> Callable[[], None]:
    """Call on_change(path relative to root) for every file changed below root. Returns stop()."""
    libc = _lib()
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    if fd < 0:
        return lambda: None
    skip = set(ignored)
    base = Path(root)
    dirs: dict[int, Path] = {}

    def add(folder: Path) -> None:
        for current, subdirs, _files in os.walk(folder):
            subdirs[:] = [d for d in subdirs if d not in skip]
            if len(dirs) >= MAX_WATCHES:
                return
            wd = libc.inotify_add_watch(fd, os.fsencode(current), MASK)
            if wd >= 0:
                dirs[wd] = Path(current)

    add(base)
    stopping = threading.Event()

    def loop() -> None:
        try:
            while not stopping.is_set():
                ready, _, _ = select.select([fd], [], [], 0.5)
                if not ready:
                    continue
                try:
                    data = os.read(fd, 64 * 1024)
                except BlockingIOError:
                    continue
                offset = 0
                while offset + _EVENT.size <= len(data):
                    wd, mask, _cookie, length = _EVENT.unpack_from(data, offset)
                    name = data[offset + _EVENT.size:offset + _EVENT.size + length].rstrip(b"\0").decode("utf-8", "replace")
                    offset += _EVENT.size + length
                    folder = dirs.get(wd)
                    if folder is None or not name:
                        continue
                    path = folder / name
                    if set(path.relative_to(base).parts) & skip:
                        continue
                    if mask & IN_ISDIR:
                        if mask & (IN_CREATE | IN_MOVED_TO):
                            add(path)
                        continue
                    on_change(str(path.relative_to(base)))
        finally:
            os.close(fd)

    threading.Thread(target=loop, name="inotify", daemon=True).start()
    return stopping.set
