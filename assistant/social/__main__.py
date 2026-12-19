"""`nova social [check [app] | new [app] | on|off <app> read|post]`: what is connected, and what is new there."""

from __future__ import annotations

import time

from ..config import load_settings
from ..paths import APP_DIR
from .platforms import PLATFORMS, find
from .service import SocialService


def main(argv: list[str]) -> int:
    load_settings()
    service = SocialService(APP_DIR / "data/social.json")
    command, rest = (argv[0] if argv else "list"), argv[1:]
    if command == "check":
        for p in ([find(rest[0])] if rest else PLATFORMS):
            if p is None:
                print("I don't know that app.")
                return 1
            row = service.check(p.id)
            if row["why"]:
                print(f"{p.name}: {row['why']}")
                return 1
            state = {True: "signed in", False: "signed out", None: "unclear"}[row["signed_in"]]
            print(f"{p.name:10} {state:10} {row['unread']:3} unread  {len(row['lines'])} lines kept")
    elif command == "new":
        print(service.whats_new(rest[0] if rest else ""))
    elif command in ("on", "off") and len(rest) == 2 and find(rest[0]):
        print(service.switch(find(rest[0]).id, rest[1], command == "on")[1])
    elif command == "list":
        for row in service.rows():
            state = {True: "signed in", False: "signed out", None: "not checked"}[row["signed_in"]]
            seen = time.strftime("%d %b %H:%M", time.localtime(row["at"])) if row["at"] else "never"
            print(f"{row['name']:10} {state:11} read {'on ' if row['read'] else 'off'} post {'on ' if row['post'] else 'off'} "
                  f"last read {seen:12} {row['how']}")
    else:
        print(__doc__)
        return 2
    return 0
