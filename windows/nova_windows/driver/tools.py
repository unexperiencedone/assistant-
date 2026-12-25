"""The driver's tools: what a brain can ask for, each checked by the policy first.

    run(command)                  one PowerShell command in the task's session
    read_file(path, start, lines) a slice of a text file
    edit_file(path, old, new)     an exact replacement; refused unless `old` occurs once
    toml_get(path, key)           a value from a TOML file
    toml_set(path, key, value)    one value changed in place, comments kept (tomledit.py)
    done(answer)                  finished: what was done and how it was checked

Every result is plain text for the brain. A refusal says why; an action that needs the
owner's yes goes through `ask` (the terminal for `nova driver`, a spoken question in J3).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from assistant import tomledit

from .policy import ASK, REFUSE, Decision, Policy
from .session import Session

READ_LINES = 200
STRING = {"type": "string"}


def _schema(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": {"type": "object", "properties": properties,
                                                            "required": required}}}


SCHEMAS = [
    _schema("run", "Run ONE PowerShell command on this Windows PC and get its output and exit code. The "
            "session persists between calls (Set-Location and variables carry over). Open apps, files and "
            "links with Start-Process; it returns at once.", {"command": STRING}, ["command"]),
    _schema("read_file", "Read lines of a text file (1-based start).",
            {"path": STRING, "start": {"type": "integer"}, "lines": {"type": "integer"}}, ["path"]),
    _schema("edit_file", "Replace an exact piece of text in a file. `old` must occur exactly once; include "
            "enough surrounding text to make it unique.", {"path": STRING, "old": STRING, "new": STRING},
            ["path", "old", "new"]),
    _schema("toml_get", "Read one value from a TOML file by dotted key, e.g. ui.release_hidden_minutes.",
            {"path": STRING, "key": STRING}, ["path", "key"]),
    _schema("toml_set", "Set one value in a TOML file by dotted key, keeping every comment. `value` is a "
            "TOML literal: 15, true, \"text\", [1, 2].", {"path": STRING, "key": STRING, "value": STRING},
            ["path", "key", "value"]),
    _schema("done", "Finish. `answer`: one to three sentences on what was done and how you checked it, or "
            "why it could not be done.", {"answer": STRING}, ["answer"]),
]


@dataclass
class Step:
    tool: str
    arguments: dict[str, Any]
    result: str
    decision: str = "run"        # run | asked-yes | asked-no | refused | dry-run
    reason: str = ""
    exit_code: int | None = None # a run's exit status (None: not run, or timed out)
    cwd: str = ""                # the folder a run started in


@dataclass
class Toolbox:
    session: Session
    policy: Policy
    ask: Callable[[str, str], bool]          # (what, why) -> the owner's yes
    dry_run: bool = False
    steps: list[Step] = field(default_factory=list)
    answer: str | None = None

    # -- the gate --------------------------------------------------------------------
    def _allowed(self, decision: Decision, what: str) -> tuple[bool, str]:
        if decision.kind == REFUSE:
            return False, "refused"
        if decision.kind == ASK:
            if self.dry_run:
                return False, "dry-run"
            return (True, "asked-yes") if self.ask(what, decision.reason) else (False, "asked-no")
        return (not self.dry_run), ("dry-run" if self.dry_run else "run")

    def _blocked(self, how: str, decision: Decision, what: str) -> str:
        if how == "refused":
            return f"Refused: {decision.reason}. Do not try to get around this; choose another way or explain in done()."
        if how == "asked-no":
            return f"The owner said no to: {what}. Do not retry it."
        return f"(dry run, not executed{': would ask first, ' + decision.reason if decision.kind == ASK else ''})"

    def _path(self, path: str) -> Path:
        target = Path(os.path.expanduser(path))
        return target if target.is_absolute() else Path(self.session.cwd) / target

    # -- tools -------------------------------------------------------------------------
    def call(self, name: str, arguments: dict[str, Any]) -> str:
        handler = getattr(self, f"t_{name}", None)
        if handler is None:
            return f"No tool named {name}. Tools: run, read_file, edit_file, toml_get, toml_set, done."
        try:
            return handler(**arguments)
        except TypeError as exc:
            return f"Bad arguments for {name}: {exc}"
        except Exception as exc:   # a tool that throws must not end the task
            return f"{name} failed: {exc}"

    def _record(self, tool: str, arguments: dict, result: str, how: str = "run", reason: str = "",
                exit_code: int | None = None, cwd: str = "") -> str:
        self.steps.append(Step(tool, arguments, result, how, reason, exit_code, cwd))
        return result

    def t_run(self, command: str = "") -> str:
        decision = self.policy.check(command, self.session.cwd)
        ok, how = self._allowed(decision, f"run `{command}`")
        if not ok:
            return self._record("run", {"command": command}, self._blocked(how, decision, command), how, decision.reason)
        started_in = self.session.cwd
        ran = self.session.run(command)
        return self._record("run", {"command": command}, ran.text(), how, decision.reason, ran.exit_code, started_in)

    def t_read_file(self, path: str = "", start: int = 1, lines: int = READ_LINES) -> str:
        decision = self.policy.reading(path)
        if decision.kind == REFUSE:
            return self._record("read_file", {"path": path}, self._blocked("refused", decision, path), "refused",
                                decision.reason)
        target = self._path(path)
        try:
            with target.open(encoding="utf-8", errors="replace") as fh:
                all_lines = fh.readlines()
        except OSError as exc:
            return self._record("read_file", {"path": path}, f"Can't read {target}: {exc.strerror or exc}")
        start = max(1, int(start or 1))
        count = max(1, min(int(lines or READ_LINES), 1000))
        chunk = all_lines[start - 1:start - 1 + count]
        body = "".join(f"{start + i:>5}  {line}" for i, line in enumerate(chunk))
        more = f"\n[{len(all_lines) - (start - 1 + len(chunk))} more lines]" if start - 1 + len(chunk) < len(all_lines) else ""
        return self._record("read_file", {"path": path, "start": start}, (body or "(empty)") + more)

    def t_edit_file(self, path: str = "", old: str = "", new: str = "") -> str:
        target = self._path(path)
        decision = self.policy.writing(str(target), self.session.cwd)
        ok, how = self._allowed(decision, f"edit {target}")
        if not ok:
            return self._record("edit_file", {"path": path}, self._blocked(how, decision, f"edit {target}"), how,
                                decision.reason)
        try:
            text = target.read_text(encoding="utf-8")
        except OSError as exc:
            return self._record("edit_file", {"path": path}, f"Can't read {target}: {exc.strerror or exc}")
        count = text.count(old) if old else 0
        if count != 1:
            return self._record("edit_file", {"path": path},
                                f"`old` occurs {count} times in {target.name}; it must occur exactly once. "
                                "Read the file and include more surrounding text.")
        target.write_text(text.replace(old, new, 1), encoding="utf-8")
        return self._record("edit_file", {"path": path}, f"Edited {target}: replaced {len(old)} characters "
                            f"with {len(new)}.", how)

    def t_toml_get(self, path: str = "", key: str = "") -> str:
        decision = self.policy.reading(path)
        if decision.kind == REFUSE:
            return self._record("toml_get", {"path": path, "key": key},
                                self._blocked("refused", decision, path), "refused", decision.reason)
        try:
            value = tomledit.get(self._path(path), key)
        except (OSError, tomledit.TomlEditError, ValueError) as exc:
            return self._record("toml_get", {"path": path, "key": key}, f"Can't read {key}: {exc}")
        return self._record("toml_get", {"path": path, "key": key}, f"{key} = {tomledit.render(value) if not isinstance(value, dict) else value}")

    def t_toml_set(self, path: str = "", key: str = "", value: str = "") -> str:
        target = self._path(path)
        decision = self.policy.writing(str(target), self.session.cwd)
        ok, how = self._allowed(decision, f"set {key} in {target}")
        if not ok:
            return self._record("toml_set", {"path": path, "key": key, "value": value},
                                self._blocked(how, decision, f"set {key}"), how, decision.reason)
        try:
            summary = tomledit.set_value(target, key, tomledit.parse_value(str(value)))
        except (OSError, tomledit.TomlEditError) as exc:
            return self._record("toml_set", {"path": path, "key": key, "value": value}, f"Not changed: {exc}")
        return self._record("toml_set", {"path": path, "key": key, "value": value},
                            f"Set in {target.name}. {summary}", how)

    def t_done(self, answer: str = "") -> str:
        self.answer = (answer or "").strip() or "Done."
        return self._record("done", {"answer": self.answer}, "ok")
