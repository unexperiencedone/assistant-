"""The driver loop: the brain decides, the driver runs it, reads the result, loops.

    brain call -> tool calls -> results -> ... -> done(answer) | max_steps | stalled

The brain is one of Nova's own online models (Groq, NVIDIA, OpenRouter) through the keys
already in .env, by way of the same `ChatAgent._chat` the chat brains use, so key
rotation, fallback models and usage accounting are shared. Claude and Antigravity are
not used here; when the driver is stuck, the caller decides whether they take over (J3).

Every step goes to data/driver/<id>.jsonl: the command, the policy's decision and the
capped output, so a run can be read back, and a run that worked can become an
automation (AGENTS.md section 12).
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

import re

from ..agents.stall import StallWatch
from .policy import Policy
from .session import Session
from .tools import SCHEMAS, Toolbox

COMMAND_CARD = """You are Nova's terminal driver on the owner's own laptop: Ubuntu 26.04, GNOME 50 on
Wayland, bash. You act only through the tools. Work in small, checked steps.

How things are done here:
- Find apps, files, folders first with the index (about 0.5 s):
  nova sysindex find "<name>" [--kind app|file|folder] [--limit 5]
  nova sysindex open "<name>" [--kind app|file|folder]
- Open: xdg-open "<file or folder or URL>"; apps: gtk-launch <id>; anything with a window
  started from here must be detached: setsid <app> >/dev/null 2>&1 &
- Buttons inside apps: nova ui controls "<window>" --filter <word>, then
  nova ui click "<window>" "<Name>". Web pages: nova web open <url>, nova web click <n>.
- Saved automations: nova macro list, nova macro run "<phrase>".
- Volume: wpctl get-volume @DEFAULT_AUDIO_SINK@ / wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%+
- Wi-Fi: nmcli -t -f NAME,TYPE,DEVICE connection show --active
- Known folders: xdg-user-dir DOWNLOAD (also DESKTOP, DOCUMENTS, PICTURES, MUSIC, VIDEOS)
- Settings pages: gnome-control-center <display|sound|wifi|bluetooth|power|apps>
- TOML files: toml_get / toml_set (comments are kept); other text files: read_file, edit_file.

Not available: sudo (administrator work is `nova linux root <action>`, which shows GNOME's
password dialog), xdotool, wmctrl, fd, locate, tree, wl-copy, system `python` (Nova's
Python is .venv/bin/python). Deleting is `gio trash <path>`, never rm -rf.

Rules:
- One command per run call. Read its output before the next step. Never repeat a failed
  command unchanged; change something or try another way.
- Cap long output: | head -20, --limit N, rg -m N.
- Some commands need the owner's yes, and some are refused; a refusal is final.
- Check the result before you claim it (re-read the value, list the window, query the
  player). Then call done() with one to three plain sentences: what you did and how you
  know it worked, or exactly what stopped you."""


# The provider refused the model's own tool call as malformed (Groq: 400 tool_use_failed,
# "Failed to parse tool call arguments as JSON"). Not an outage: told so, the model
# usually gets it right the next time (2026-12-05, the first live Groq run).
_BAD_CALL = re.compile(r"tool_use_failed|parse tool call|tool call validation|invalid tool call", re.I)
BAD_CALL_RETRIES = 1   # then the answer is asked for in plain words, with no tools offered


class Brain(Protocol):
    label: str

    def chat(self, messages: list[dict[str, Any]], tools: list[dict]) -> dict[str, Any]: ...


class ChatBrain:
    """One of Nova's online brains, driven with the driver's tools instead of its own."""

    def __init__(self, name: str, settings: Any = None) -> None:
        from ..agents.chat_api import GroqAgent, NvidiaAgent, OpenRouterAgent
        from ..config import load_settings

        kinds = {"groq": GroqAgent, "nvidia": NvidiaAgent, "openrouter": OpenRouterAgent}
        if name not in kinds:
            raise ValueError(f"unknown brain {name!r}; one of: {', '.join(kinds)}")
        settings = settings or load_settings()
        self.agent = kinds[name](getattr(settings.agents, name), workspace=None, continue_session=False,
                                 assistant_name=settings.assistant.name)
        self.label = self.agent.label
        if not self.agent.api_key:
            raise RuntimeError(f"No {self.label} key: set {self.agent.settings.api_key_env} in .env")
        self.cancel = threading.Event()

    def chat(self, messages: list[dict[str, Any]], tools: list[dict]) -> dict[str, Any]:
        self.agent._offered = tools
        message = self.agent._chat(messages, self.cancel, with_tools=bool(tools))
        return self.agent._clean(message)


@dataclass
class Result:
    ok: bool
    answer: str
    status: str                  # done | max_steps | stalled | error
    steps: int
    transcript: str
    seconds: float
    commands: list[str] = field(default_factory=list)


class Driver:
    def __init__(self, brain: Brain, cwd: str | Path, ask: Callable[[str, str], bool],
                 write_roots: list[str | Path] | None = None, max_steps: int = 25, step_timeout: float = 60.0,
                 output_chars: int = 4000, transcript_dir: str | Path | None = None, dry_run: bool = False,
                 on_step: Callable[[str, dict, str], None] | None = None, stall_rounds: int = 3) -> None:
        self.brain = brain
        self.cwd = Path(cwd).expanduser().resolve()
        roots = [self.cwd, *(write_roots or [])]
        if transcript_dir:
            roots.append(Path(transcript_dir))
        self.policy = Policy(roots)
        self.ask = ask
        self.max_steps = max_steps
        self.step_timeout = step_timeout
        self.output_chars = output_chars
        self.transcript_dir = Path(transcript_dir) if transcript_dir else None
        self.dry_run = dry_run
        self.on_step = on_step
        self.stall_rounds = stall_rounds
        self.id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]

    def _log(self, kind: str, **data: Any) -> None:
        if self.transcript_dir is None:
            return
        self.transcript_dir.mkdir(parents=True, exist_ok=True)
        with (self.transcript_dir / f"{self.id}.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": round(time.time(), 3), "kind": kind, **data}, ensure_ascii=False) + "\n")

    def run(self, task: str) -> Result:
        started = time.monotonic()
        transcript = str(self.transcript_dir / f"{self.id}.jsonl") if self.transcript_dir else ""
        self._log("task", task=task, brain=getattr(self.brain, "label", "?"), cwd=str(self.cwd), dry_run=self.dry_run)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": COMMAND_CARD},
            {"role": "user", "content": f"Working folder: {self.cwd}\n\nTask: {task}"},
        ]
        watch = StallWatch(self.stall_rounds)
        nudged = False
        bad_calls = 0
        with Session(self.cwd, self.step_timeout, self.output_chars) as session:
            box = Toolbox(session, self.policy, self.ask, self.dry_run)

            def finish(ok: bool, answer: str, status: str, steps: int) -> Result:
                self._log("result", ok=ok, status=status, answer=answer, steps=steps)
                return Result(ok, answer, status, steps, transcript, round(time.monotonic() - started, 1),
                              [s.arguments.get("command", "") for s in box.steps if s.tool == "run"])

            for step in range(1, self.max_steps + 1):
                try:
                    message = self.brain.chat(messages, SCHEMAS)
                except Exception as exc:
                    if _BAD_CALL.search(str(exc)) and bad_calls < BAD_CALL_RETRIES:
                        bad_calls += 1
                        self._log("bad_call", n=step, error=str(exc)[:300])
                        messages.append({"role": "user", "content": "Your last tool call was malformed and "
                                         "was rejected. Call the tool again with arguments as one valid JSON "
                                         "object; keep strings short and escape quotes."})
                        continue
                    if _BAD_CALL.search(str(exc)) and box.steps:
                        return finish(*self._plain_answer(messages), step)
                    return finish(False, f"The brain could not be reached: {exc}", "error", step - 1)
                calls = message.get("tool_calls") or []
                messages.append({k: v for k, v in message.items() if k in ("role", "content", "tool_calls")}
                                | {"role": "assistant"})
                if not calls:
                    content = (message.get("content") or "").strip()
                    if not nudged:
                        nudged = True
                        messages.append({"role": "user", "content": "Use the tools. If the task is finished, "
                                         "call done(answer) with what you did and how you checked it."})
                        continue
                    return finish(bool(content), content or "The brain stopped without an answer.", "done", step)
                for call in calls:
                    function = call.get("function") or {}
                    name = function.get("name", "")
                    try:
                        arguments = json.loads(function.get("arguments") or "{}")
                    except json.JSONDecodeError:
                        arguments = {}
                        result = "Arguments were not valid JSON; call the tool again with a JSON object."
                    else:
                        result = box.call(name, arguments if isinstance(arguments, dict) else {})
                    last = box.steps[-1] if box.steps else None
                    self._log("step", n=step, tool=name, arguments=arguments,
                              decision=last.decision if last else "", reason=last.reason if last else "",
                              result=result[:self.output_chars])
                    if self.on_step:
                        self.on_step(name, arguments, result)
                    watch.call(name, arguments, result)
                    messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": result})
                    if box.answer is not None:
                        return finish(True, box.answer, "done", step)
                if watch.end_round():
                    return finish(False, f"Stopped: {watch.explain()}", "stalled", step)
            return finish(False, f"Stopped after {self.max_steps} steps without finishing.", "max_steps",
                          self.max_steps)

    def _plain_answer(self, messages: list[dict[str, Any]]) -> tuple[bool, str, str]:
        """The model keeps sending tool calls its provider rejects: what it found so far is
        in the conversation, so ask for the answer in words, with no tools to call."""
        asked = messages + [{"role": "user", "content": "Tool calls are failing. Do not call any tool. In one "
                             "to three plain sentences: what did you do, what did the results show, and is "
                             "the task finished?"}]
        try:
            content = (self.brain.chat(asked, []).get("content") or "").strip()
        except Exception as exc:
            return False, f"The brain could not answer: {exc}", "error"
        self._log("plain_answer", answer=content)
        return bool(content), content or "The brain stopped without an answer.", "done"
