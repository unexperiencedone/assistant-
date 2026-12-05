"""The driver inside Nova: the online brains get a terminal as one of their own tools (J3).

`nova driver` runs a whole task in its own loop; inside Nova that loop already exists
(the chat brain's tool loop, with its stall watch), so the brain gets the driver's tools
directly instead of a second brain behind a `use_terminal(task)` call: one model, one
loop, no extra round trip per step.

- One bash session per worker thread, so two tasks running side by side never share
  a `cd`; a session whose thread has finished is closed on the next call.
- Every command goes through driver/policy.py exactly as in `nova driver`.
- "Ask" is a spoken question through Nova's question service (clarify), marked risky:
  silence is a no, never a yes.
- Every command, verdict and result is appended to data/driver/nova-<date>.jsonl.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from .policy import Policy
from .session import Session
from .tools import Toolbox

YES, NO = "Yes, run it", "No"


class Terminal:
    def __init__(self, cwd: str | Path, write_roots: list[str | Path] | None = None, clarify: Any = None,
                 log_dir: str | Path | None = None, step_timeout: float = 60.0, output_chars: int = 4000) -> None:
        self.cwd = Path(cwd).expanduser()
        # Unlike `nova driver`, the working folder is not writable by default: Nova starts in
        # home, and a write anywhere there is asked first (only /tmp and write_roots are free).
        self.policy = Policy([*(write_roots or [])] + ([log_dir] if log_dir else []))
        self.clarify = clarify
        self.log_dir = Path(log_dir) if log_dir else None
        self.step_timeout = step_timeout
        self.output_chars = output_chars
        self._boxes: dict[int, Toolbox] = {}
        self._lock = threading.Lock()

    # -- the owner's yes ---------------------------------------------------------------
    def ask(self, what: str, why: str) -> bool:
        if self.clarify is None:
            return False
        try:
            question, answer = self.clarify.ask(f"May I {what}? It {why}.", [YES, NO], risky=True,
                                                allow_other=False, source="driver")
        except Exception:
            return False
        return answer.choices == [YES] and not answer.by_default and not answer.stopped

    # -- sessions ------------------------------------------------------------------------
    def _box(self) -> Toolbox:
        me = threading.get_ident()
        with self._lock:
            alive = {t.ident for t in threading.enumerate()}
            for ident in [i for i in self._boxes if i not in alive]:
                self._boxes.pop(ident).session.close()
            box = self._boxes.get(me)
            if box is None:
                session = Session(self.cwd, self.step_timeout, self.output_chars)
                box = self._boxes[me] = Toolbox(session, self.policy, self.ask)
            return box

    def close(self) -> None:
        with self._lock:
            for box in self._boxes.values():
                box.session.close()
            self._boxes.clear()

    def call(self, tool: str, **arguments: Any) -> str:
        box = self._box()
        result = box.call(tool, arguments)
        step = box.steps[-1] if box.steps else None
        if self.log_dir is not None:
            try:
                self.log_dir.mkdir(parents=True, exist_ok=True)
                row = {"at": round(time.time(), 3), "tool": tool, "arguments": arguments,
                       "decision": step.decision if step else "", "reason": step.reason if step else "",
                       "result": result[:self.output_chars]}
                with (self.log_dir / f"nova-{time.strftime('%Y-%m-%d')}.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            except OSError:
                pass
        return result
