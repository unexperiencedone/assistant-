"""The clarification broker: a job asks, the owner answers by voice, click or key.

Anything can ask -- a chat brain through the ask_user tool, a headless opencode
template through `nova ask`, the research pipeline -- and every answer takes the
same path whichever way it was given, the rule inbox.py set for decisions.

One question is live at a time; the rest wait their turn, each still blocking only
the job that asked it. Live means: in the state slice (the panel beside the orb shows
it and opens itself), in Needs-you, and said aloud when someone is at the machine and
nothing is playing. Unanswered, it takes its recommended option when its time runs
out and says so -- except a risky question (sends, deletes, spends), which is never
decided for the owner: the job is told to stop and say what it was waiting on.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

from ..events import EventBus
from .question import _CHOICES, Answer, Question, interpret, spoken, spoken_choices

ATTENDED_IDLE = 300.0     # seconds without keyboard or mouse before nobody is "here"


class _Pending:
    def __init__(self, question: Question) -> None:
        self.question = question
        self.done = threading.Event()
        self.answer: Answer | None = None


class ClarifyService:
    def __init__(self, bus: EventBus, say: Callable[[str], None] | None = None,
                 attended: Callable[[], bool] | None = None, media_playing: Callable[[], bool] | None = None,
                 show: Callable[[], None] | None = None, default_timeout: float = 120.0) -> None:
        self.bus = bus
        self.say = say or (lambda text: None)
        self.attended = attended or (lambda: True)
        self.media_playing = media_playing or (lambda: False)
        self.show = show or (lambda: None)
        self.default_timeout = default_timeout
        self._lock = threading.Lock()
        self._queue: list[_Pending] = []

    # -- asking (any thread; blocks the caller only) ----------------------------------
    def ask(self, text: str, options: list[Any], *, task: str | None = None, allow_other: bool = True,
            multi: bool = False, risky: bool = False, timeout: float | None = None, source: str = "agent",
            said: str = "") -> tuple[Question, Answer]:
        question = Question(text, list(options), task=task, allow_other=allow_other, multi=multi, risky=risky,
                            timeout=float(timeout or self.default_timeout), source=source, said=said)
        pending = _Pending(question)
        with self._lock:
            self._queue.append(pending)
            first = len(self._queue) == 1
        if first:
            self._present(pending)
        else:
            self._publish()
        # The clock starts when the question is live, not while it waits behind another.
        while not pending.done.is_set():
            if self._live() is pending:
                if not pending.done.wait(max(0.0, question.asked_at + question.timeout - time.time())):
                    self._expire(pending)
                break
            pending.done.wait(0.5)
        pending.done.wait()
        return question, pending.answer or Answer(how="cancel")

    def _live(self) -> _Pending | None:
        with self._lock:
            return self._queue[0] if self._queue else None

    def _present(self, pending: _Pending) -> None:
        pending.question.asked_at = time.time()
        self._publish()
        try:
            self.show()
        except Exception:      # a window that won't open must not lose the question
            pass
        if self._may_speak():
            self.say(spoken(pending.question))

    def _may_speak(self) -> bool:
        try:
            return bool(self.attended()) and not bool(self.media_playing())
        except Exception:
            return True

    def _expire(self, pending: _Pending) -> None:
        question = pending.question
        if question.risky or not question.options:
            answer = Answer(how="timeout", stopped=True)
            note = f"No answer, so I stopped: {question.text}"
        else:
            answer = Answer([question.options[0].label], how="timeout", by_default=True)
            note = f"No answer, so I went with {question.options[0].label}."
        if self._finish(pending, answer):
            self.bus.log(f"Question: {note}")
            if self._may_speak():
                self.say(note)

    def _finish(self, pending: _Pending, answer: Answer) -> bool:
        with self._lock:
            if pending.done.is_set() or pending not in self._queue:
                return False
            self._queue.remove(pending)
            pending.answer = answer
            pending.done.set()
            following = self._queue[0] if self._queue else None
        self.bus.publish("clarify_answered", id=pending.question.id, task=pending.question.task,
                         how=answer.how, choices=answer.choices, other=answer.other)
        if following is not None:
            self._present(following)
        else:
            self._publish()
        return True

    # -- answering -----------------------------------------------------------------------
    def answer(self, question_id: str, choice: list[int] | None = None, other: str = "", how: str = "click") -> tuple[bool, str]:
        """By number (1-based) or in the owner's own words, from the panel or Needs-you."""
        pending = self._live()
        if pending is None or pending.question.id != question_id:
            return False, "That question has already been answered."
        question = pending.question
        if other.strip():
            if not question.allow_other:
                return False, "This one needs one of the options."
            answer = Answer(other=other.strip(), how=how)
        else:
            picked = [n for n in (choice or []) if isinstance(n, int) and 1 <= n <= len(question.options)]
            if not picked:
                return False, "Pick one of the options."
            picked = picked if question.multi else picked[:1]
            answer = Answer([question.options[n - 1].label for n in picked], how=how)
        self._finish(pending, answer)
        return True, _confirm(answer)

    def cancel(self, question_id: str) -> tuple[bool, str]:
        pending = self._live()
        if pending is None or pending.question.id != question_id:
            return False, "That question has already been answered."
        self._finish(pending, Answer(how="cancel"))
        return True, "Okay, I won't ask."

    def repeat(self) -> bool:
        pending = self._live()
        if pending is None:
            return False
        self.say(spoken(pending.question))
        return True

    def hear(self, said: str) -> str | None:
        """A spoken or typed line while a question is live: None when it isn't about the
        question (no question live), else what to say back ("" when nothing)."""
        pending = self._live()
        if pending is None:
            return None
        kind, answer = interpret(pending.question, said)
        if kind == "repeat":
            self.say(spoken_choices(pending.question) if _CHOICES.search(said) else spoken(pending.question))
            return ""
        if kind == "unclear" or answer is None:
            return "I didn't get that. Which one on the screen?"
        answer.how = "cancel" if kind == "cancel" else "voice"
        self._finish(pending, answer)
        return "Okay, I won't ask." if kind == "cancel" else _confirm(answer)

    # -- what the canvas and Needs-you see ---------------------------------------------
    def live_question(self) -> Question | None:
        pending = self._live()
        return pending.question if pending else None

    def current(self) -> dict[str, Any] | None:
        pending = self._live()
        return pending.question.public() if pending else None

    def waiting(self) -> int:
        with self._lock:
            return max(0, len(self._queue) - 1)

    def _publish(self) -> None:
        self.bus.publish("clarify", question=self.current(), queued=self.waiting())


def _confirm(answer: Answer) -> str:
    if answer.other:
        return "Got it."
    return f"Got it: {', '.join(answer.choices)}."
