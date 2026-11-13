"""opencode backend: `opencode run --format json` on Nemotron, for coding jobs.

opencode is an open-source coding agent harness (read, edit, write, search, shell),
pointed here at NVIDIA's endpoint, so Nemotron gets the tools Claude Code has. Like
Antigravity, each request is one process that continues the conversation by id
(`--session`), so this mirrors antigravity_cli rather than claude_cli's long-lived
stream-json process.

Headless, it cannot ask for approval. What it may do is the policy in
opencode_policy.json, handed over through OPENCODE_CONFIG so nothing is written into
the user's projects: edits allowed, the shell only for tests, builds, read-only git and
search; everything else denied, and a denial is reported, not hidden.

Two things learned running it (2026-11-11): with stdin open it waits forever for input
(NdjsonProcess already passes DEVNULL), and its JSON stream has no result event -- a
step_finish with reason "stop" ends the turn.

Stream shape:
    {"type": "tool_use", "sessionID": "ses_...", "part": {"tool": "edit", "state": {"status": "completed", "title": "stats.py"}}}
    {"type": "text", "part": {"text": "All tests pass. ..."}}
    {"type": "step_finish", "part": {"reason": "stop", "tokens": {"input": 2564, "output": 36, ...}}}
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Iterable

from .base import AgentBackend, AgentEvent

POLICY = Path(__file__).with_name("opencode_policy.json")
_DENIED = "rule which prevents"


class OpencodeCliAgent(AgentBackend):
    name = "opencode"
    label = "opencode"

    def __init__(self, settings: Any, workspace: Path, continue_session: bool, instructions: str) -> None:
        super().__init__(settings.executable, workspace, continue_session)
        self.settings = settings
        self.base_instructions = instructions
        self.instructions = instructions
        self._reset_turn()

    def spawn(self) -> "OpencodeCliAgent":
        twin = OpencodeCliAgent(self.settings, self.workspace, self.continue_session, self.base_instructions)
        twin.instructions = self.instructions
        twin.recorder = self.recorder
        return twin

    def set_profile(self, standing: str) -> None:
        self.instructions = f"{self.base_instructions}\n\n{standing}" if standing else self.base_instructions

    def is_available(self) -> bool:
        key = getattr(self.settings, "api_key_env", "")
        return super().is_available() and (not key or bool(os.environ.get(key)))

    def process_env(self) -> dict[str, str]:
        policy = Path(getattr(self.settings, "policy", "") or POLICY)
        # opencode takes the project from $PWD before the real working directory, and
        # Nova's own PWD is its repo: the first live run fixed "stats.py" in Nova's tree
        # instead of the project it was given (2026-11-11). So both are set.
        return {**os.environ, "OPENCODE_CONFIG": str(policy), "PWD": str(Path(self.workspace).resolve())}

    def _reset_turn(self) -> None:
        self._texts: list[str] = []
        self._errors: list[str] = []
        self._denied: list[str] = []
        self._seen: set[str] = set()
        self._tokens = {"prompt_tokens": 0, "completion_tokens": 0, "rounds": 0}

    def build_command(self, exe: str, task: str) -> list[str]:
        self._reset_turn()
        if self.instructions and not (self.continue_session and self.session_id):
            task = f"{self.instructions}\n\n---\n\n{task}"
        cmd = [exe, "run", "--format", "json", "--dir", str(Path(self.workspace).resolve())]
        if self.settings.model:
            cmd += ["-m", self.settings.model]
        if getattr(self.settings, "agent", ""):
            cmd += ["--agent", self.settings.agent]
        if self.continue_session and self.session_id:
            cmd += ["--session", self.session_id]
        return cmd + [task]

    def parse(self, obj: dict[str, Any]) -> Iterable[AgentEvent]:
        self.session_id = obj.get("sessionID") or self.session_id
        kind = obj.get("type")
        part = obj.get("part") or {}
        if kind == "tool_use":
            yield from self._tool(part)
        elif kind == "text":
            text = str(part.get("text") or "").strip()
            if text:
                self._texts.append(text)
                yield AgentEvent("text", text=text)
        elif kind == "step_finish":
            tokens = part.get("tokens") or {}
            self._tokens["prompt_tokens"] += int(tokens.get("input") or 0) + int((tokens.get("cache") or {}).get("read") or 0)
            self._tokens["completion_tokens"] += int(tokens.get("output") or 0) + int(tokens.get("reasoning") or 0)
            self._tokens["rounds"] += 1
            if part.get("reason") == "stop":
                yield self._result()
        elif kind == "error":
            error = obj.get("error") or part.get("error") or obj
            message = str(error.get("message") if isinstance(error, dict) else error)
            self._errors.append(" ".join(message.split())[:300])
            yield self._result(failed=True)
        elif "raw" in obj and str(obj["raw"]).strip():
            yield AgentEvent("text", text=str(obj["raw"]).strip())

    def _tool(self, part: dict[str, Any]) -> Iterable[AgentEvent]:
        state = part.get("state") or {}
        tool = str(part.get("tool") or "tool")
        ident = str(part.get("id") or part.get("callID") or len(self._seen))
        target = state.get("title") or _describe(state.get("input") or {})
        if ident not in self._seen:
            self._seen.add(ident)
            self._texts = []     # the answer is what it says after its last tool call
            yield AgentEvent("tool", tool=tool, text=str(target or ""))
        if state.get("status") == "error":
            message = " ".join(str(state.get("error") or "failed").split())
            if _DENIED in message:
                self._denied.append(f"{tool}: {_describe(state.get('input') or {}) or target}")
                yield AgentEvent("tool", tool="blocked", text=f"{tool} denied by Nova's policy")
            else:
                self._errors.append(f"{tool}: {message[:200]}")
                yield AgentEvent("tool", tool="error", text=message[:200])

    def _result(self, failed: bool = False) -> AgentEvent:
        response = " ".join(self._texts).strip()
        if not response:
            failed = True
            response = (f"opencode stopped after an error: {self._errors[-1]}" if self._errors
                        else "opencode finished without saying anything.")
        if self._denied:
            response += (f" (Blocked by Nova's policy: {'; '.join(dict.fromkeys(self._denied))}. "
                         f"The allowed commands are in {POLICY.name}.)")
        return AgentEvent("result", text=response,
                          data={"is_error": failed, "errors": list(self._errors), "denied": list(self._denied),
                                "usage": dict(self._tokens), "model": self.settings.model})


def _describe(arguments: dict[str, Any]) -> str:
    for key in ("command", "filePath", "path", "pattern", "url", "description"):
        if arguments.get(key):
            return " ".join(str(arguments[key]).split())[:200]
    return ""
