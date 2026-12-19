"""When Nova looks, works, briefs and asks.

Once a minute, and each only when its own conditions hold:

    look    rebuild the project directory when it is older than `refresh_minutes`
    work    one step on the goal that has waited longest, when nothing else is running
    brief   once a day, when the owner is at the laptop and free to hear it
    tell    that a goal is finished, offering the document it made
    ask     a step's question, once, spoken; it stays in Needs you until answered

Everything Nova says by itself counts against `spoken_per_day`, and nothing is said in quiet
hours, during a call, or over anything else. The rest waits in Needs you.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ..events import EventBus
from . import brief as briefing
from . import severity, sources, worker
from .directory import ProjectDirectory
from .objectives import DONE, PAUSED, Objectives

_CALL = re.compile(r"\bgoogle meet\b|^meet\b|\bmeet [-–—]|\bzoom (?:meeting|workplace)\b|microsoft teams|\bhuddle\b|"
                   r"\b(?:voice|video) call\b", re.I)


class ProactiveService:
    def __init__(self, settings: Any, data: Path, bus: EventBus, *,
                 compose: Callable[[str, str], str] | None = None,
                 brain: Callable[[], Any] | None = None, web: Any = None,
                 offer: Callable[[str, str, Callable[[bool], Any] | None], None] | None = None,
                 announce: Callable[[str], None] | None = None,
                 submit: Callable[[str], None] | None = None,
                 can_speak: Callable[[], bool] = lambda: False, busy: Callable[[], bool] = lambda: False,
                 waking: Callable[[], bool] = lambda: True, present: Callable[[], tuple[bool, str]] = lambda: (True, ""),
                 agenda: Any = None, mail_just_read: Callable[[], bool] = lambda: False,
                 open_file: Callable[[Path], Any] = lambda path: None,
                 clock: Callable[[], float] = time.time) -> None:
        self.open_file = open_file
        self.social: Any = None      # assistant.social.SocialService, set by the app
        self.settings, self.bus, self.clock = settings, bus, clock
        self.compose, self.brain, self.web = compose, brain, web
        self.offer, self.announce, self.submit = offer, announce, submit
        self.can_speak, self.busy, self.waking, self.present = can_speak, busy, waking, present
        self.agenda, self.mail_just_read = agenda, mail_just_read
        self.directory = ProjectDirectory(data / "projects.json", list(settings.roots), list(settings.ignore),
                                          settings.active_days, clock, activity=data / "awareness.db")
        self.goals = Objectives(data / "objectives.json", clock)
        self.state_path = data / "proactive.json"
        self._state_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._job = threading.Lock()         # one step or brief at a time
        self._started = clock()

    # -- lifecycle ------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is None and self.settings.enabled:
            self._thread = threading.Thread(target=self._loop, name="proactive", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as error:      # acting first must never take Nova down
                self.bus.log(f"Proactive: {error}", "warn")
            self._stop.wait(60)

    # -- memory ---------------------------------------------------------------------------
    def state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _remember(self, **changes: Any) -> None:
        with self._state_lock:
            data = {**self.state(), **changes}
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.state_path.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            temporary.replace(self.state_path)

    def _today(self) -> str:
        return datetime.fromtimestamp(self.clock()).date().isoformat()

    def _count(self, what: str) -> int:
        counted = self.state().get(what) or {}
        return int(counted.get("n", 0)) if counted.get("day") == self._today() else 0

    def _counted(self, what: str) -> None:
        self._remember(**{what: {"day": self._today(), "n": self._count(what) + 1}})

    # -- the minute -----------------------------------------------------------------------
    def tick(self) -> str:
        """Do at most one thing. Returns what it was, for tests and the log."""
        if self.directory.age() > self.settings.refresh_minutes * 60:
            self.directory.refresh()
        if self._may_speak():
            if self._ask_next():
                return "asked"
            if self._tell_finished():
                return "told"
            if self._brief_due():
                self._in_background(self.brief_now, True)
                return "brief"
        goal = self.goals.due(self.settings.work_every_hours)
        if goal and self.settings.work and self.brain and not self.busy() \
                and self._count("steps") < self.settings.steps_per_day:
            self._in_background(self.work_on, goal["id"])
            return "work"
        return ""

    def _in_background(self, what: Callable[..., Any], *args: Any) -> None:
        def run() -> None:
            try:
                what(*args)
            except Exception as error:
                self.bus.log(f"Proactive: {error}", "warn")

        threading.Thread(target=run, name="proactive-job", daemon=True).start()

    def _may_speak(self) -> bool:
        if self.offer is None or not self.waking() or self._count("spoken") >= self.settings.spoken_per_day:
            return False
        here, window = self.present()
        return here and not _CALL.search(window or "") and self.can_speak()

    # -- briefing -------------------------------------------------------------------------
    def _brief_due(self) -> bool:
        # Two minutes after starting: the greeting comes first.
        return bool(self.settings.brief_daily and self.state().get("brief_day") != self._today()
                    and self.clock() - self._started > 120)

    def gather(self, with_mail: bool = True) -> tuple[dict[str, Any], list[str]]:
        now = self.clock()
        if self.directory.age() > 300:
            self.directory.refresh()
        read = sources.collect(now, self.agenda, list(self.settings.notes_folders), with_mail,
                               self.social)
        last = float(self.state().get("brief_at") or now - 86400)
        return briefing.facts(now, self.directory.active(), read, self.goals.open(), self.goals.since(last)), \
            briefing.unread(read)

    def make_brief(self, with_mail: bool = True) -> tuple[dict[str, Any], list[str]]:
        known, missing = self.gather(with_mail)
        made = None
        if self.compose and (known["active_projects"] or len(known) > 4):
            reply = self.compose(briefing.INSTRUCTIONS, "Facts:\n" + json.dumps(known, ensure_ascii=False, indent=1))
            made = briefing.parse(reply, known)
            if reply and made is None:
                self.bus.log("brief: the model's wording didn't match the facts; using the plain one", "warn")
        return made or {"say": briefing.plain(known), "goal": None}, missing

    def brief_now(self, unasked: bool = False) -> None:
        """Say the brief, and offer the one piece of work Nova could take on."""
        if not self._job.acquire(blocking=not unasked):
            return
        try:
            made, missing = self.make_brief(with_mail=not (unasked and self.mail_just_read()))
        finally:
            self._job.release()
        if unasked and not self._may_speak():
            return                           # the moment passed; the next tick tries again
        self._remember(brief_day=self._today(), brief_at=self.clock())
        if unasked:
            self._counted("spoken")
        if missing:
            self.bus.log("brief: couldn't read " + "; ".join(missing), "warn")
        said = made["say"]
        # Notes and Notion may simply not be set up; mail that fails is said, whatever the reason.
        mail = next((m for m in missing if m.startswith("mail:")), "")
        if mail:
            said += " I couldn't read your mail; " + ("it needs you to sign in again." if "sign" in mail
                                                      else "the log says why.")
        goal = made["goal"]
        titles = {g["title"].lower() for g in self.goals.all()}
        if goal and goal["title"].lower() not in titles and len(self.goals.open()) < self.settings.max_goals:
            def answered(yes: bool) -> str:
                if not yes:
                    return "Okay, I'll leave it."
                self.goals.add(goal["title"], goal["project"], goal["done_when"])
                return "I'm on it. I'll work on it in the background and ask before changing anything."

            title = goal["title"][:1].lower() + goal["title"][1:]
            self.offer(f"{said} Want me to take this on by myself: {title.rstrip('.')}?", "", answered)
        else:
            self.announce(said)

    # -- working --------------------------------------------------------------------------
    def work_on(self, goal_id: int) -> worker.StepResult | None:
        goal = self.goals.get(goal_id)
        if goal is None or not self._job.acquire(blocking=False):
            return None
        try:
            self._counted("steps")
            project = self.directory.find(goal["project"]) if goal["project"] else None
            if goal["project"] and project is None:
                self.goals.worked(goal_id, f"I couldn't find the project {goal['project']}.", [], ok=False)
                return None
            self.bus.log(f"Working on the goal: {goal['title']}")
            result = worker.run_step(self.brain(), goal, project, self.goals.home(goal_id), self.web,
                                     self.settings.calls_per_step, self._stop.is_set)
            question = None
            if result.needs:
                level = severity.grade(f"{result.needs['say']} {result.needs['request']}")
                question = {**result.needs, "level": level, "asked": False, "at": self.clock()}
            if (current := self.goals.get(goal_id)) is None or current["status"] != goal["status"]:
                return result                # stopped or paused while it ran
            self.goals.worked(goal_id, result.did, result.files, result.next_step, result.finished, question, result.ok)
            self.bus.log(f"Goal '{goal['title']}': {result.did}", "info" if result.ok else "warn")
            self.bus.publish("goal", id=f"objective:{goal_id}", text=goal["title"], did=result.did)
            return result
        finally:
            self._job.release()

    # -- asking ---------------------------------------------------------------------------
    def _ask_next(self) -> bool:
        for goal in self.goals.questions():
            question = goal["question"]
            # A delete, a payment, an account: never one spoken "yes" away.
            if question["asked"] or question["level"] >= severity.FINAL:
                continue
            self.goals.update(goal["id"], question={**question, "asked": True})
            self._counted("spoken")
            self.offer(f"About {goal['title'][:1].lower()}{goal['title'][1:]}: "
                       f"{severity.question(question['say'], question['level'])}".rstrip(".") +
                       (" Shall I?" if question["level"] == severity.OUTWARD else ""), "",
                       lambda yes, goal_id=goal["id"]: self.answer(goal_id, yes)[1])
            return True
        return False

    def _tell_finished(self) -> bool:
        goal = self.goals.untold()
        if goal is None:
            return False
        self.goals.update(goal["id"], told=True)
        self._counted("spoken")
        did = goal["steps"][-1]["did"].rstrip(".")
        files = [f for step in goal["steps"] for f in step["files"]]
        said = f"I finished a goal of yours, {goal['title'][:1].lower()}{goal['title'][1:]}. {did}."
        if not files:
            self.announce(said)
            return True
        document = self.goals.home(goal["id"]) / files[-1]

        def answered(yes: bool) -> str:
            if not yes:
                return "Okay, it's kept with the goal."
            self.open_file(document)
            return "Opening it."

        self.offer(f"{said} Want to see it?", "", answered)
        return True

    def answer(self, goal_id: int, yes: bool) -> tuple[bool, str]:
        goal = self.goals.get(goal_id)
        question = (goal or {}).get("question")
        if not question:
            return False, "That question is already settled."
        self.goals.update(goal_id, question=None, answer=f"{'yes' if yes else 'no'} to: {question['say']}")
        if not yes:
            return True, "Okay, I won't."
        project = self.directory.find(goal["project"]) if goal["project"] else None
        where = f" (Project folder: {project['path']}. " if project else " ("
        if self.submit:      # the ordinary pipeline: its own checks on deletes, code and sending still ask
            self.submit(f"{question['request']}{where}Drafts and notes for this: {self.goals.home(goal_id)}.)")
        return True, "On it."

    def needs(self) -> list[dict[str, Any]]:
        """Rows for the Needs you list."""
        out = []
        for goal in self.goals.questions():
            q = goal["question"]
            out.append({"id": f"objective:{goal['id']}", "kind": "goal", "title": q["say"], "when": q["at"],
                        "tag": "Goal", "detail": f"{goal['title']} · {severity.NAMES[q['level']]}",
                        "text": q["request"][:600], "media": []})
        return out

    # -- managing -------------------------------------------------------------------------
    def take_on(self, text: str) -> dict[str, Any] | None:
        """"Take this on: ..." The project is the active one its words name, if any."""
        if not self.directory.projects():
            self.directory.refresh()
        words = re.sub(r"[^a-z0-9]+", " ", text.lower())
        for project in sorted(self.directory.projects(), key=lambda p: -float(p.get("touched_at") or 0)):
            name = re.sub(r"[^a-z0-9]+", " ", project["name"].lower()).strip()
            if len(name) >= 4 and re.search(rf"\b{re.escape(name)}\b", words):
                return self.goals.add(text, project["name"])
        return self.goals.add(text)

    def drop(self, words: str, status: str = PAUSED) -> dict[str, Any] | None:
        goal = self.goals.find(words)
        return self.goals.update(goal["id"], status=status, question=None) if goal else None

    def finish(self, words: str) -> dict[str, Any] | None:
        return self.drop(words, DONE)
