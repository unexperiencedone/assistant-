"""Start Nova automatically when you sign in: a Task Scheduler task on Windows, a systemd
user service on Linux (host.identity). Both wait for the desktop to settle, restart Nova
after a crash, and start it out of the way.

    nova autostart install [delay_seconds]
    nova autostart status
    nova autostart remove
"""

from __future__ import annotations

from . import host


def main(argv: list[str]) -> int:
    command = argv[0] if argv else "status"
    if command == "install":
        delay = int(argv[1]) if len(argv) > 1 and argv[1].isdigit() else 20
        ok, message = host.identity.autostart_install(delay)
    elif command == "remove":
        ok, message = host.identity.autostart_remove()
    elif command == "status":
        _installed, message = host.identity.autostart_status()
        ok = True
    else:
        print("usage: autostart install [delay_seconds] | remove | status")
        return 2
    print(message)
    return 0 if ok else 1
