"""Back on a project after a while: "Last time in Assistant you were on X. Carry on?"

The owner (2026-12-05): "I am developing the assistant, so the next time I open it, it
should say what was done last time and ask if I'd like to work on that more." Suggesting
a similar page was never the point; picking up the thread is.

What "last time" means comes from Claude Code's own record: every session it runs is a
JSON-lines file under ~/.claude/projects/<folder>/, with the folder it ran in (`cwd`),
its title (`ai-title`) and everything asked. The owner's sessions say
`"entrypoint":"cli"`; Nova's own background `claude -p` turns say "sdk-cli" and are
never "last time".

You are back on a project when either
- a window names it: VS Code's "file — Assistant — Visual Studio Code", the Files
  window, Antigravity (`on_window`, called from AfterThought's poll); or
- you start Claude Code in its folder: a new "cli" session file appears (`poll`).

and your last session there ended at least RETURN_GAP ago. Each project is offered at
most once per COOLDOWN. Yes reopens that very session (`claude --resume <id>` in a new
terminal window, in the project's folder); no is quiet.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

ROOT = Path.home() / ".claude" / "projects"
RETURN_GAP = 45 * 60          # away at least this long: a return, not a switch
COOLDOWN = 4 * 3600           # offered once per project per this
TAIL_BYTES = 400_000          # the end of a session file holds its title and last asks
EDITORS = ("vs code", "code", "antigravity", "files", "nautilus", "zed", "cursor", "pycharm", "sublime")


@dataclass
class Session:
    project: str              # the folder's own name, as said: "Assistant"
    cwd: str
    session_id: str
    ended: float
    title: str = ""
    asks: list[str] = field(default_factory=list)
    last_reply: str = ""      # the session's final answer: what was done, what is left


def _lines_tail(path: Path, size: int = TAIL_BYTES) -> list[dict[str, Any]]:
    try:
        with path.open("rb") as fh:
            fh.seek(max(0, path.stat().st_size - size))
            raw = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    out = []
    for line in raw[1:] if path.stat().st_size > size else raw:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _head(path: Path, size: int = 60_000) -> str:
    try:
        with path.open("rb") as fh:
            return fh.read(size).decode("utf-8", "replace")
    except OSError:
        return ""


def interactive(path: Path) -> bool:
    """The owner's own session, not Nova's `claude -p`."""
    return '"entrypoint":"cli"' in _head(path)


def cwd_of(path: Path) -> str:
    found = re.search(r'"cwd":"([^"]+)"', _head(path))
    return found.group(1) if found else ""


def _ask(record: dict[str, Any]) -> str:
    message = record.get("message") or {}
    content = message.get("content")
    if record.get("type") != "user" or not isinstance(content, str):
        return ""
    text = content.strip()
    if not text or text.startswith(("<", "[", "Caveat:")):
        return ""
    return re.sub(r"\s+", " ", text)


def read_session(path: Path) -> Session | None:
    cwd = cwd_of(path)
    if not cwd:
        return None
    records = _lines_tail(path)
    title = ""
    for record in records:
        if record.get("type") == "ai-title" and record.get("aiTitle"):
            title = str(record["aiTitle"])
        if record.get("type") == "custom-title" and record.get("customTitle"):
            title = str(record["customTitle"])
    asks = [a for a in (_ask(r) for r in records) if a]
    reply = ""
    for record in reversed(records):
        message = record.get("message") or {}
        if record.get("type") == "assistant" and isinstance(message.get("content"), list):
            text = "\n".join(b.get("text", "") for b in message["content"] if b.get("type") == "text").strip()
            if len(text) > 40:
                reply = text
                break
    return Session(Path(cwd).name, cwd, path.stem, path.stat().st_mtime, title, asks[-6:], reply[-3000:])


def commits(cwd: str, days: int = 3, limit: int = 8) -> list[str]:
    """What was committed in that folder lately, newest first."""
    try:
        out = subprocess.run(["git", "-C", cwd, "log", f"--since={days} days ago", f"-{limit}", "--format=%cr: %s"],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line for line in out.stdout.splitlines() if line.strip()] if out.returncode == 0 else []


BRIEF = """You help the owner pick up their work when they come back to a project. You get the end of
their last working session there: what they asked, the last report they got, and recent commits.

Write what a sharp colleague would say on seeing them open the project again: one or two spoken
sentences, at most 40 words. Say what got done and what was left open or still to check, then ask
ONE specific, useful question about the next step (not "want to continue?"). Never read out
commands, paths, code or links. Then give the request that a yes to your question means, written as
the owner would ask it, complete enough to act on alone.

Reply with JSON only: {"say": "...", "on_yes": "..."}"""


def brief_input(session: Session, recent: list[str]) -> str:
    from ..secrets_guard import scrub

    parts = [f"Project: {session.project}", f"Session title: {session.title or '(none)'}",
             "Their last asks, oldest first:", *[f"- {a[:400]}" for a in session.asks],
             "The last report they got:", session.last_reply[-2500:] or "(none)"]
    if recent:
        parts += ["Recent commits, newest first:", *[f"- {c}" for c in recent]]
    return scrub("\n".join(parts))


def groq_brief(key: str, model: str, timeout: float = 12.0) -> Callable[[str], dict[str, str] | None]:
    """One Groq call (a free model; never Anthropic's API) that returns {"say", "on_yes"}."""
    import urllib.request

    def ask(text: str) -> dict[str, str] | None:
        if not key or not model:
            return None
        body = json.dumps({"model": model, "temperature": 0.3, "max_tokens": 700,
                           "messages": [{"role": "system", "content": BRIEF}, {"role": "user", "content": text}]})
        request = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions", data=body.encode(),
                                         method="POST", headers={"Authorization": f"Bearer {key}",
                                                                 "Content-Type": "application/json",
                                                                 "User-Agent": "Nova/1.0 (+https://github.com/)"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                content = json.loads(response.read())["choices"][0]["message"]["content"] or ""
            found = re.search(r"\{.*\}", content, re.S)
            answer = json.loads(found.group(0)) if found else {}
        except Exception:
            return None
        say, on_yes = str(answer.get("say", "")).strip(), str(answer.get("on_yes", "")).strip()
        return {"say": say, "on_yes": on_yes} if say.endswith("?") and on_yes else None

    return ask


def _norm(name: str) -> str:
    return re.sub(r"[\s_\-.]+", "", name.lower())


def _when(ts: float, now: float) -> str:
    then, today = datetime.fromtimestamp(ts), datetime.fromtimestamp(now).date()
    part = "morning" if then.hour < 12 else "afternoon" if then.hour < 17 else "evening"
    days = (today - then.date()).days
    if days == 0:
        return f"this {part}" if (now - ts) > 3 * 3600 else "a little earlier"
    if days == 1:
        return f"yesterday {part}"
    if days < 7:
        return f"on {then:%A}"
    return f"on {then:%d %B}".replace(" 0", " ")


def topic(session: Session) -> str:
    """What it was about, in a few words: the session's title, else the last real ask."""
    if session.title:
        return session.title
    for ask in reversed(session.asks):
        words = ask.split()
        if len(words) >= 4:
            return " ".join(words[:12]) + ("…" if len(words) > 12 else "")
    return "the last thing you were on"


class ResumeWatcher:
    def __init__(self, offer: Callable[[str, str, Callable[[bool], Any] | None], None], can_speak: Callable[[], bool],
                 state_path: Path, root: Path = ROOT, clock: Callable[[], float] = time.time,
                 launch: Callable[[Session], None] | None = None, note: Callable[[str], None] | None = None,
                 log: Callable[[str], None] | None = None,
                 think: Callable[[str], dict[str, str] | None] | None = None) -> None:
        self.think = think
        self.threaded = True
        self.offer, self.can_speak, self.state_path, self.root, self.clock = offer, can_speak, state_path, root, clock
        self.launch = launch or open_session
        self.note = note
        self.log = log or (lambda _text: None)
        self._known: dict[str, set[str]] = {}      # project folder dir -> session files seen
        self._projects: dict[str, str] = {}        # normalised name -> cwd
        self._indexed_at = 0.0
        self._primed = False

    # -- what exists ------------------------------------------------------------------
    def _dirs(self) -> list[Path]:
        try:
            return [d for d in self.root.iterdir() if d.is_dir()]
        except OSError:
            return []

    def _index(self) -> None:
        """Project names, from the newest session file of each folder."""
        if self.clock() - self._indexed_at < 600 and self._projects:
            return
        self._indexed_at = self.clock()
        for folder in self._dirs():
            files = sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
            if files:
                cwd = cwd_of(files[0])
                if cwd and Path(cwd) != Path.home():
                    self._projects[_norm(Path(cwd).name)] = cwd

    def last_session(self, cwd: str, exclude: str = "") -> Session | None:
        """The owner's newest session in that folder, other than `exclude`. Claude Code
        names a project's folder after its path, every other character a "-"."""
        folder = self.root / re.sub(r"[^A-Za-z0-9]", "-", cwd)
        try:
            files = sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            return None
        for path in files[:60]:
            if path.stem == exclude or not interactive(path):
                continue
            session = read_session(path)
            if session and session.cwd == cwd:
                return session
        return None

    # -- the two ways back ----------------------------------------------------------------
    def on_window(self, app: str, title: str) -> None:
        if not any(editor in (app or "").lower() for editor in EDITORS):
            return
        self._index()
        for piece in re.split(r"\s+[—–|-]\s+|/", title or ""):
            cwd = self._projects.get(_norm(piece.strip(" ●•*")))
            if cwd:
                self.on_return(cwd)
                return

    def poll(self) -> None:
        """A new session of the owner's started in some project folder."""
        for folder in self._dirs():
            try:
                files = {p.name: p for p in folder.glob("*.jsonl")}
            except OSError:
                continue
            seen = self._known.get(str(folder))
            self._known[str(folder)] = set(files)
            if seen is None or not self._primed:
                continue        # what existed before Nova started is not new
            for name in set(files) - seen:
                path = files[name]
                if interactive(path):
                    cwd = cwd_of(path)
                    if cwd:
                        self.on_return(cwd, exclude=path.stem)
        self._primed = True

    # -- asking ---------------------------------------------------------------------------
    def _state(self) -> dict[str, float]:
        try:
            return json.loads(self.state_path.read_text())
        except (OSError, ValueError):
            return {}

    def on_return(self, cwd: str, exclude: str = "") -> bool:
        now = self.clock()
        state = self._state()
        if now - float(state.get(cwd, 0)) < COOLDOWN:
            return False
        session = self.last_session(cwd, exclude)
        if session is None or now - session.ended < RETURN_GAP:
            return False         # nothing before, or you never really left
        if not self.can_speak():
            return False         # try again on the next window or poll
        state[cwd] = now
        try:
            self.state_path.write_text(json.dumps(state))
        except OSError:
            pass
        if self.threaded:   # the model call takes seconds: never on AfterThought's poll
            threading.Thread(target=self._ask_about, args=(session, now), name="resume-brief", daemon=True).start()
        else:
            self._ask_about(session, now)
        return True

    def _ask_about(self, session: Session, now: float) -> None:
        """A relevant question about the next step when a model can write one; otherwise
        the plain offer to reopen the session."""
        self.log(f"resume: back in {session.project} (last session {session.session_id[:8]})")
        brief = None
        if self.think is not None:
            try:
                brief = self.think(brief_input(session, commits(session.cwd)))
            except Exception as error:
                self.log(f"resume: no briefing ({error})")
        if brief:
            request = f"{brief['on_yes']} (Project folder: {session.cwd}.)"
            self.offer(brief["say"], request, None)
            return

        def answered(yes: bool, chosen: Session = session) -> str:
            if not yes:
                return "Okay, something new then."
            try:
                self.launch(chosen)
            except OSError as error:
                return f"I couldn't open it: {error}"
            return f"Opening that session in {chosen.project}, right where you left it."

        self.offer(f"Last time in {session.project}, {_when(session.ended, now)}, you were on {topic(session)}. "
                   f"Want me to reopen that session?", "", answered)


def open_session(session: Session) -> None:
    """`claude --resume <id>` in a new terminal window, in the project's folder."""
    from ..paths import child_env

    terminal = "ptyxis" if subprocess.run(["sh", "-c", "command -v ptyxis"], capture_output=True).returncode == 0 \
        else "gnome-terminal"
    if terminal == "ptyxis":
        command = ["ptyxis", "--new-window", "-d", session.cwd, "--", "claude", "--resume", session.session_id]
    else:
        command = ["gnome-terminal", f"--working-directory={session.cwd}", "--", "claude", "--resume",
                   session.session_id]
    subprocess.Popen(command, env=child_env(), cwd=session.cwd, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
