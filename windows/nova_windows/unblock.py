"""Clear Windows' "downloaded from the internet" mark from Nova's own .NET files.

Explorer copies the mark from Nova-Windows.zip onto every file it extracts (an NTFS stream
called Zone.Identifier), and .NET Framework refuses to load a marked DLL. pywebview's
window needs three sets of them, so a downloaded Nova stopped at start with "Failed to
resolve Python.Runtime.Loader.Initialize" (0.1.1, 2026-12-21).

Only Nova's own bundled folders are touched: the person already chose to run Nova.exe.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger("nova.shell")

DOTNET_FOLDERS = ("pythonnet", "clr_loader", "webview")
MARK = ":Zone.Identifier"


def unblock_dotnet(root: Path) -> int:
    """Unmark the .NET DLLs under `root` (PyInstaller's _internal). Returns how many were marked."""
    cleared = 0
    for folder in DOTNET_FOLDERS:
        for dll in (root / folder).rglob("*.dll"):
            try:
                os.remove(f"{dll}{MARK}")
                cleared += 1
            except FileNotFoundError:
                pass   # not marked: the usual case after the first start
            except OSError as error:
                log.warning("Windows still blocks %s: %s", dll, error)
    if cleared:
        log.info("cleared the download mark from %d of Nova's own files", cleared)
    return cleared
