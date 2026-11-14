"""Important mail without a model: Gmail API (gmail.py) + rules (triage.py).

`check(since)` is what the hourly standing goal and the day's first digest run instead
of a Claude turn; `python main.py mail auth|check [hours]` from a shell.
"""

from __future__ import annotations

import time

from . import gmail, triage
from .gmail import MailError, NotSignedIn

__all__ = ["check", "available", "MailError", "NotSignedIn", "main"]


def available() -> bool:
    return gmail.signed_in()


def check(since: float, quiet: bool = True, period: str = "") -> tuple[str, list[triage.Verdict]]:
    """(what to say, the important messages). Raises MailError / NotSignedIn."""
    verdicts = triage.important(gmail.since(since))
    return triage.summary(verdicts, quiet=quiet, period=period), verdicts


def main(argv: list[str]) -> int:
    from ..config import load_env_file
    from ..paths import APP_DIR

    load_env_file(APP_DIR / ".env")
    if argv[:1] == ["auth"]:
        ok, message = gmail.sign_in()
        print(message)
        return 0 if ok else 1
    if argv[:1] == ["check"]:
        hours = float(argv[1]) if len(argv) > 1 else 24
        try:
            messages = gmail.since(time.time() - hours * 3600)
        except MailError as error:
            print(error)
            return 1
        for m in messages:
            v = triage.judge(m)
            print(f"{v.score}  {v.kind:9} {m.name[:24]:24} {triage._subject(m, 10)[:60]}   ({v.why})")
        verdicts = triage.important(messages)
        print("\nNova would say:", triage.summary(verdicts, quiet=False, period=f" in the last {hours:g} hours"))
        return 0
    print("usage: python main.py mail auth | mail check [hours]")
    return 2
