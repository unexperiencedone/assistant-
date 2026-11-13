"""Common interface for agent CLIs (Claude Code, Antigravity, ...)."""

from __future__ import annotations

import shutil
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .process import NdjsonProcess


@dataclass
class AgentEvent:
    kind: str  # text | tool | result | error
    text: str = ""
    tool: str = ""
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentResult:
    ok: bool
    summary: str
    session_id: str | None = None
    seconds: float = 0.0
    cancelled: bool = False
    detail: str = ""                                   # why it failed, when the summary doesn't say
    data: dict[str, Any] = field(default_factory=dict)  # cost, denied tools, exit status


class AgentBackend(ABC):
    name: str = ""
    label: str = ""

    def __init__(self, executable: str, workspace: Path, continue_session: bool) -> None:
        self.executable = executable
        self.workspace = workspace
        self.continue_session = continue_session
        self.session_id: str | None = None
        self.recorder = None  # assistant.sessions.SessionRecorder, set by the app

    def start_turn_log(self, prompt: str):
        """A per-turn JSON-lines file holding this turn's full, untruncated stream."""
        from ..sessions import SessionRecorder, _NULL_TURN

        recorder: SessionRecorder | None = self.recorder
        return recorder.start_turn(self.name, prompt, self.session_id) if recorder else _NULL_TURN

    def resolve_executable(self) -> str | None:
        return shutil.which(self.executable)

    def is_available(self) -> bool:
        return self.resolve_executable() is not None

    def unavailable_reason(self) -> str:
        return f"I can't find the {self.label} command '{self.executable}' on this machine."

    def reset_session(self) -> None:
        self.session_id = None

    def start(self) -> bool:
        """Optional: pay start-up cost before the first message."""
        return self.is_available()

    def set_profile(self, standing: str) -> None:
        """The user's profile summary changed (see assistant/profile). Backends that put it
        in their instructions override this; the default ignores it."""

    def spawn(self) -> "AgentBackend":
        """A second, independent instance for a task running in parallel.

        The clone gets its own session (its own `claude -p --resume` process, its own
        conversation id), so two tasks never write into each other's context. Subclasses
        that hold per-session state must override this.
        """
        return self

    def carry(self, recent: str) -> None:
        """Tell a fresh session what was just said, before its first request.

        A session id cannot be shared -- two processes writing one conversation would
        corrupt it -- so a spawned CLI agent starts with nothing, and while a long job
        runs *every* new request is a spawned agent. That produced a session where
        "open this site" worked and "fill in the form on it" was answered with "could
        you tell me the URL": each turn was a mind that had never seen the one before.

        A chat backend copies its plain turns in `spawn` instead, so it overrides this
        with nothing.
        """
        self._carried = " ".join((recent or "").split())[:1200]

    def _with_carried(self, prompt: str) -> str:
        """The prompt with the carried conversation in front of it, once."""
        carried = getattr(self, "_carried", "")
        if not carried:
            return prompt
        self._carried = ""
        return ("For context, this is what was just said in the conversation you are "
                f"joining:\n{carried}\n\nNow, the request:\n{prompt}")

    def close(self) -> None:
        """Optional: stop any long-lived process."""

    def process_env(self) -> dict[str, str] | None:
        """The environment for the CLI process; None inherits Nova's own."""
        return None

    @abstractmethod
    def build_command(self, exe: str, task: str) -> list[str]: ...

    @abstractmethod
    def parse(self, obj: dict[str, Any]) -> Iterable[AgentEvent]:
        """Translate one JSON line from the CLI into zero or more AgentEvents."""

    def run(
        self, task: str, on_event: Callable[[AgentEvent], None], cancel: threading.Event
    ) -> AgentResult:
        exe = self.resolve_executable()
        if not exe:
            return AgentResult(False, f"I can't find the {self.label} command '{self.executable}'.")

        # A spawned session starts with no conversation, so anything it was told to
        # carry goes in front of its first request (`carry` above).
        task = self._with_carried(task)
        started = time.time()
        turn = self.start_turn_log(task)
        process = NdjsonProcess(self.build_command(exe, task), self.workspace, env=self.process_env())
        final: AgentEvent | None = None
        try:
            for obj in process.lines(cancel):
                turn.raw(obj)
                for event in self.parse(obj):
                    on_event(event)
                    if event.kind == "result":
                        final = event
        except OSError as exc:
            return AgentResult(False, f"{self.label} failed to start: {exc}")

        seconds = time.time() - started
        if cancel.is_set():
            turn.close("cancelled", False, seconds)
            return AgentResult(False, "Cancelled.", self.session_id, seconds, cancelled=True)
        if final is None:
            detail = " ".join(list(process.stderr_tail)[-3:]) or f"exit code {process.returncode}"
            turn.write("meta", {"stderr_tail": list(process.stderr_tail), "returncode": process.returncode})
            turn.close(detail, False, seconds)
            return AgentResult(False, f"{self.label} stopped without a result: {detail}", self.session_id, seconds,
                               detail=detail)
        result = AgentResult(
            ok=not final.data.get("is_error", False),
            summary=final.text.strip(),
            session_id=self.session_id,
            seconds=seconds,
            data=final.data,
        )
        turn.close(result.summary, result.ok, seconds)
        return result


def short(value: Any, limit: int = 90) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
