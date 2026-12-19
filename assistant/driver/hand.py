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
- What each task ran is kept in memory by task id (the agent thread is named
  `agent-<task id>`), so a run that worked can become a proposed automation
  (driver/promote.py), and each result is published on the bus as a `terminal` event,
  so the live view shows the command, its exit status, and a wait for the owner's yes.
"""

from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from .policy import Policy
from .session import Session
from .summary import one_line
from .tools import Toolbox

YES, NO = "Yes, run it", "No"
KEEP_RUNS = 20          # tasks whose steps are kept for promotion


def current_task() -> str:
    """The task this thread is working on: the task pool names its threads agent-<id>."""
    name = threading.current_thread().name
    return name[len("agent-"):] if name.startswith("agent-") else ""


class Terminal:
    def __init__(self, cwd: str | Path, write_roots: list[str | Path] | None = None, clarify: Any = None,
                 log_dir: str | Path | None = None, step_timeout: float = 60.0, output_chars: int = 4000,
                 auto: bool = False) -> None:
        self.cwd = Path(cwd).expanduser()
        # Unlike `nova driver`, the working folder is not writable by default: Nova starts in
        # home, and a write anywhere there is asked first (only /tmp and write_roots are free).
        self.policy = Policy([*(write_roots or [])] + ([log_dir] if log_dir else []), auto=auto)
        self.clarify = clarify
        self.log_dir = Path(log_dir) if log_dir else None
        self.step_timeout = step_timeout
        self.output_chars = output_chars
        self._boxes: dict[int, Toolbox] = {}
        self._lock = threading.Lock()
        self.bus: Any = None                      # assistant.events.EventBus, for the live view
        self.runs: OrderedDict[str, list] = OrderedDict()   # task id -> its Steps, oldest first
        self.notes: dict[str, dict[str, str]] = {}           # task id -> the brain and its answer

    # -- the owner's yes ---------------------------------------------------------------
    def ask(self, what: str, why: str) -> bool:
        if self.clarify is None:
            return False
        self._phase(f"waiting for your yes to {one_line(what, why)}")
        try:
            # The panel shows the whole command and why; out loud it is one line, the action
            # in plain words ("May I delete notes.txt?"), never the command (driver/summary.py).
            question, answer = self.clarify.ask(f"May I {what}? It {why}.", [YES, NO], risky=True,
                                                allow_other=False, source="driver",
                                                said=f"May I {one_line(what, why)}?")
        except Exception:
            return False
        finally:
            self._phase("")
        return answer.choices == [YES] and not answer.by_default and not answer.stopped

    # -- the live view -------------------------------------------------------------------
    def _publish(self, topic: str, **data: Any) -> None:
        task = current_task()
        if self.bus is None or not task:
            return
        try:
            self.bus.publish(topic, task=task, **data)
        except Exception:
            pass          # the live view must never cost a command

    def _phase(self, phase: str) -> None:
        self._publish("phase", phase=phase[:90])

    def note(self, task: str, brain: str = "", answer: str = "") -> None:
        """How a task that ran commands ended, for the header of a proposal made from it."""
        with self._lock:
            if task in self.runs:
                self.notes[task] = {"brain": brain, "answer": answer}

    def steps_for(self, task: str) -> list:
        """What this task ran, in order (driver.tools.Step), for promotion."""
        with self._lock:
            return list(self.runs.get(task or "", []))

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
        before = len(box.steps)
        result = box.call(tool, arguments)
        step = box.steps[-1] if len(box.steps) > before else None
        task = current_task()
        if task and step is not None:
            with self._lock:
                self.runs.setdefault(task, []).append(step)
                self.runs.move_to_end(task)
                while len(self.runs) > KEEP_RUNS:
                    gone, _ = self.runs.popitem(last=False)
                    self.notes.pop(gone, None)
        if step is not None and tool == "run" and step.exit_code == 0 and step.decision in ("run", "asked-yes"):
            from ..agents import items

            for verb, path in items.from_command(str(arguments.get("command", "")), step.cwd or str(self.cwd)):
                items.note(verb, path, "terminal")
        if step is not None:
            self._publish("terminal", tool=tool, decision=step.decision, exit_code=step.exit_code,
                          reason=step.reason)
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
