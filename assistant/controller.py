"""Decides what to do with each thing you say.

Order of handling for every utterance:
  1. wake word / follow-up window (speech only; noise was already dropped by audio/gate.py)
  2. instant local commands (stop, cancel, switch agent, open app, find file...)
     which use none of your Claude usage
  3. everything else goes straight into the live agent session, which does the
     work and replies; its reply is spoken
"""

from __future__ import annotations

import os
import random
import re
import sys
import threading
import time
import zlib
from typing import TYPE_CHECKING, Any, Callable

from .agent_runner import AgentRunner
from .agents import AgentRegistry
from .agents.base import AgentBackend, AgentResult, short  # noqa: F401  (AgentResult used in type hints)
from .audio import fish as fish_tts
from .audio.tts import Speaker
from .config import Settings
from .controller_capture import CaptureCommands
from .controller_pointing import PointingCommands
from .events import EventBus
from .intents import LOCAL_INTENTS, Intent, match_intent, names_wake_word, normalize, strip_wake_word
from . import secrets_guard
from .normalise import Normalised, normalise
from . import addressing, matching, persona, progress, reader, understanding
from pathlib import Path
from .persona import delivery
from .persona import guard as persona_guard
from .classify import classify
from .intents import example_corpus as intent_examples
from .speakable import for_the_ear, only_the_question, without_choices
from .phone import PhoneError, bridge as phone_bridge
from .planning import Plan
from .planning.plan import PLAN_BLOCK, strip_markup
from .system.voice import LocalVoiceCommands
from .automation import promotion
from . import conversation, titles, triage

if TYPE_CHECKING:
    from .automation.promotion import PromotionStore
    from .automation.service import AutomationService
    from .history import HistoryStore
    from .profile import ProfileService

ACKS = ["On it.", "Working on it.", "Okay, give me a moment.", "Sure, one sec."]
CHOICES = re.compile(r"\[\[CHOICES:\s*(.+?)\]\]", re.S | re.I)
URGENT_INTENTS = {"stop_speaking", "cancel_agent", "quit"}
# The only commands heard during a conversation: leaving it, recapping, starting another.
TALK_COMMANDS = URGENT_INTENTS | {"talk_mode_on", "talk_mode_off", "brainstorm_on", "brainstorm_recap"}
MAX_SPOKEN_SENTENCES = 3
# A reply this long or shorter is spoken whole, however many sentences it has. The
# profile's "spoken reply length" sets it (profile/render.py SPOKEN_CHARS).
SPOKEN_WHOLE_CHARS = 1200
SKIPPED_NOTE = "I've skipped some detail; it's on screen."
# A standing goal's "looked, nothing to report" (assistant/goals): logged, never spoken.
QUIET = re.compile(r"\[\[QUIET\]\]\.?")
# A sentence also ends after a closing quote or bracket: `... Brain Freeze." It's a ...`
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|(?<=[.!?][\"'”’)\]])\s+")


# What counts as answering a yes/no question. Anything else is a new request, not an
# answer: a question Nova asked must never eat the next thing you say.
_YES = re.compile(r"^(?:yes|yeah|yep|yup|sure|ok|okay|alright|go ahead|do it|please do|"
                  r"send it|save it|sounds good|why not)\b", re.I)
_NO = re.compile(r"^(?:no|nope|nah|not now|don'?t|do not|skip|cancel|forget it|leave it|"
                 r"never ?mind|no thanks|not really)\b", re.I)


def handover_prompt(utterance: str, macro_name: str, data: dict) -> str:
    """An agent taking over from a failed automation carries on; it does not start again.
    It is told what already happened (with the values saved), where it stopped and why,
    and what "finished" looks like (roadmap B1). Given only the request, a model once ran
    the same automation again and the song was started three times."""
    lines = [utterance, "", f"(My saved automation '{macro_name}' ran first."]
    completed = list(data.get("completed") or [])
    if completed:
        lines.append("These steps already happened:")
        lines += [f"  {i}. {step}" for i, step in enumerate(completed, 1)]
    values = {k: v for k, v in (data.get("values") or {}).items() if not k.endswith("_url") and v}
    if values:
        lines.append("Values it had: " + ", ".join(f"{k} = {v}" for k, v in values.items()))
    failed = data.get("label") or f"step {data.get('step')}"
    lines.append(f"It stopped at step {data.get('step')} ({failed}): {data.get('error') or data.get('text', '')}.")
    if data.get("done"):
        lines.append(f"Finished means: {data['done']}.")
    lines.append("Check the current state first and finish from there; run the automation again only if "
                 "nothing happened. Say what you observed, not what you expect.)")
    return "\n".join(lines)


def yes_or_no(text: str) -> bool | None:
    """True for yes, False for no, None when this is not an answer at all."""
    # Cleaned first ("okay, no" is a no), then as said: the shared clean-up takes a
    # trailing "now" off, and "not now" must not be lost as "not".
    for said in (normalize(text).strip(), " ".join(text.strip(" .!?,\"'").split())):
        if _YES.match(said):
            return True
        if _NO.match(said):
            return False
    return None


class Controller(CaptureCommands, PointingCommands):
    def __init__(
        self,
        settings: Settings,
        bus: EventBus,
        speaker: Speaker,
        registry: AgentRegistry,
        plan: Plan,
        runner: AgentRunner,
        request_quit: Callable[[], None],
        show_canvas: Callable[[], bool],
        local: LocalVoiceCommands | None = None,
        automations: "AutomationService | None" = None,
        profile: "ProfileService | None" = None,
        history: "HistoryStore | None" = None,
        promotion_store: "PromotionStore | None" = None,
        phone: Any = None,
        goals: Any = None,
        recipes: Any = None,
        ladders: Any = None,
        voice_id: Any = None,
        orchestrator: Any = None,
        watcher: Any = None,
        capture: Any = None,
        publisher: Any = None,
        capture_settings: Any = None,
    ) -> None:
        self.profile = profile
        self.goals = goals
        # What today is and what's on it (assistant/today, assistant/schedule); set by the app.
        self.today: Any = None
        self.schedule: Any = None
        self.proactive: Any = None      # assistant.proactive.ProactiveService
        self.afterthought: Any = None   # assistant.afterthought.AfterThoughtService
        # A question Nova asked on its own ("want to plan tomorrow?"): (request on yes, callback).
        self._pending_offer: tuple[str, Callable[[bool], None] | None] | None = None
        self.recipes = recipes
        self.ladders = ladders  # assistant.ladders.LadderService
        self.voice_id = voice_id  # assistant.audio.voiceid.VoiceID
        self.creator_voice = None  # assistant.audio.voiceid.CreatorVoice, set by the app
        self._source = "keyboard"  # how the request being handled arrived (voice, keyboard, canvas...)
        self.orchestrator = orchestrator
        self.watcher = watcher
        self.capture = capture
        self.publisher = publisher
        self.screen_context: tuple[str, str] | None = None   # (question, what was on screen)
        self.overlay_thread: list[tuple[str, str]] = []      # this overlay's earlier (question, answer)
        self.capture_settings = capture_settings
        self.history = history
        self.automations = automations
        self.promotion = promotion_store
        self.phone = phone
        if self.automations is not None:
            bus.subscribe("macro_done", self._on_macro_done)
        bus.subscribe("barge_in", self._on_barge_in)
        self.settings = settings
        self.bus = bus
        self.speaker = speaker
        self.registry = registry
        self.plan = plan
        self.runner = runner
        self.request_quit = request_quit
        self.show_canvas = show_canvas
        self.local = local
        self.plan_mode = False
        # Just talking, or brainstorming (assistant/conversation.py). While set, speech
        # goes to a conversation with its own copy of the free model, not to the scripts.
        self.talk: conversation.TalkMode | None = None
        self._talk_agent: Any = None
        self._talk_turns = 0
        self._recaps: dict[str, tuple[str, bool]] = {}  # task id -> (topic, end the mode after)
        self._talk_tasks: set[str] = set()              # task ids that are conversation turns
        # No talk modes: each turn is judged act or talk (assistant/understanding.py).
        # When the last talk turn was, and whether anything was said since the last
        # agent task, so an action can be handed the conversation it came out of.
        self._last_talk_at = 0.0
        self._prejudged: Any = None   # an unaddressed sentence already judged, not judged twice
        self._talked_since_dispatch = False
        self.waiting: list[str] = []  # said while every task slot was busy
        self.task_labels: dict[str, str] = {}
        self.task_commands: dict[str, str] = {}  # task id -> what you said, recorded once it succeeds
        # Where the request being answered came from, and where each running task's
        # answer will have to go when it finishes ("desktop" | "phone").
        self.reply_to = "desktop"
        self.task_origins: dict[str, str] = {}
        self.awaiting_reply = False  # Nova asked something (or heard just "Hey Nova"): no wake word needed
        self.awaiting_since = 0.0
        # Automation promotion (AGENTS.md section 12): a pending yes/no about saving an
        # automation, the automation currently running (for fallback on failure), fixes
        # queued for a background turn once its fallback succeeds, and what the last
        # successful agent request was (for "remember that").
        self._pending_promotion: tuple[str, str, str] | None = None   # (task type, request, task id)
        # The online brains' terminal (assistant/driver/hand.py), set by the app: a run
        # that worked there is proposed as an automation straight from its commands.
        self.terminal = None
        # A phone action waiting on a yes: (action, args, how to describe it).
        self._pending_phone: tuple[str, dict, str] | None = None
        # An administrator task an agent asked for ([[SYSTEM: ...]]), waiting on your yes
        # (assistant/linux/root.py). GNOME then asks for the password as well.
        self._pending_system: tuple[str, list[str]] | None = None
        # Widgets mode: the shell's show/hide for the orb, panel and monitor (ui/shell.py).
        self.windows = None
        self._pending_guess = None   # a "did you mean ...?" awaiting an answer
        self._phone_queue: list[tuple[str, dict]] = []   # asked for at once, confirmed one by one
        # A text waiting on its words ("send a message to 555"), and the last body sent,
        # so "send the same message to <number>" needs no agent.
        self._pending_sms_number = ""
        self._last_sms_body = ""
        self._pending_macro: dict | None = None
        self._last_question = ""     # the last thing said that ended in a question mark
        self._macro_fixes: dict[str, dict] = {}
        self._proposing: dict[str, tuple[str, bool]] = {}   # task id -> (proposal, already sent back once)
        self._last_command = ""
        self._last_task_type = ""
        self._last_task_id = ""
        # The last few exchanges, so a task that starts its own session can be told
        # what was just said rather than beginning with nothing.
        from collections import deque

        self._recent: deque = deque(maxlen=12)
        # What was said since the last agent turn started, so the next turn can be told
        # about answers it never saw: an instant command's news headlines, a ring on the
        # screen, a song started. Without it "no, open it on Chrome" right after the news
        # went to the notes the brain had last talked about (2026-12-05).
        self._unseen: deque = deque(maxlen=8)
        self._agent_replying = False
        # A question a brain asked in plain words ("Which news site or topic?"): the
        # request it was about, the question, and when. The short reply that follows is
        # its answer, not a new command -- "AI news" after that question read headlines
        # aloud instead of opening AI news in Chrome (2026-12-05).
        self._agent_asked: tuple[str, str, float] | None = None
        self.normalised: Normalised | None = None   # the request being handled, cleaned once
        self._frame_runner = None   # assistant.commands.run.FrameRunner, built with the catalogue
        # Addressing (assistant/addressing.py): the owner talking to someone else, the last
        # sentence not taken as Nova's (for "that was for you"), and the decision log.
        self._side_talk = addressing.SideConversation()
        self._last_unaddressed: tuple[str, float, str] | None = None
        log_path = getattr(settings.assistant, "addressing_log", "")
        base = getattr(settings, "base_dir", None)
        self._addressing_log = addressing.AddressingLog(
            (Path(base) / log_path if base is not None and not Path(log_path).is_absolute() else Path(log_path))
            if log_path else None)

    # -- entry points ---------------------------------------------------------
    def say(self, text: str, spoken: str | None = None) -> None:
        """`text` goes to the canvas whole; `spoken` is the shortened version read aloud.
        Speech has to be brief, but the conversation shouldn't lose the rest of the reply.

        A request that came from the phone is answered on the phone: the reply carries
        its origin so that canvas reads it out, and this PC stays quiet rather than
        talking to an empty room. Opening the desktop microphone for a follow-up would
        be wrong for the same reason.
        """
        heard = only_the_question(text if spoken is None else spoken)
        if heard.rstrip().endswith("?"):
            self._last_question = fish_tts.strip_tags(text)
        self._recent.append(("Nova", fish_tts.strip_tags(text)[:300]))
        if not self._agent_replying:      # a brain already knows its own answer
            self._unseen.append(("Nova", fish_tts.strip_tags(text)[:300]))
        # Delivery tags ([chuckle], [long pause]) are instructions to the voice, not
        # words: they go to the speaker and never to the screen.
        self.bus.publish("transcript", role="assistant", text=fish_tts.shown(text),
                         origin=self.reply_to)
        if self.reply_to == "phone":
            return
        self.speaker.say(heard)
        policy = getattr(self.settings.assistant, "follow_up", "questions")
        # In a conversation every reply is a turn, so the microphone stays open after
        # all of them, the way you'd answer a person without saying their name first.
        if self._conversing() or policy == "always" or (policy == "questions" and heard.rstrip().endswith("?")):
            self._expect_reply()

    def announce(self, text: str) -> None:
        """Something Nova says on its own (a reminder): always out loud on this PC, whoever
        asked last and from wherever, and never opening the microphone after it."""
        self._recent.append(("Nova", fish_tts.strip_tags(text)[:300]))
        self.bus.publish("transcript", role="assistant", text=fish_tts.shown(text), origin="desktop")
        self.speaker.say(only_the_question(text))

    def asking(self) -> dict[str, Any] | None:
        """The question Nova put to the owner that a yes or a no settles, for the buttons in
        Needs you: what it says out loud is only the question. None when there is none."""
        if not self._last_question or not (self._pending_promotion or self._pending_offer or self._pending_guess
                                           or self._pending_system or self._pending_phone):
            return None
        return {"id": f"{zlib.crc32(self._last_question.encode()):08x}", "text": self._last_question}

    def offer(self, question: str, request: str, on_answer: Callable[[bool], Any] | None = None) -> None:
        """Ask something unprompted; a yes runs `request` (if any), and `on_answer` hears
        both. A string it returns is said, so "useful?" can be answered with "noted"."""
        self._pending_offer = (request, on_answer)
        self.reply_to = "desktop"
        self.say(question)   # ends in "?", so the answer needs no wake word

    def try_urgent(self, text: str, source: str = "keyboard", origin: str = "desktop") -> bool:
        """Called straight from the input thread so 'stop' works even mid-task."""
        self.reply_to = origin
        self._source = source
        addressed, text = self._addressed(text, source)
        intent = match_intent(text) if addressed else None
        if intent and intent.name in URGENT_INTENTS:
            self.bus.publish("transcript", role="user", text=text)
            self._handle_intent(intent, text)
            return True
        return False

    def handle(self, text: str, source: str, origin: str = "desktop", brain: str = "",
               addressed_already: bool = False) -> None:
        self.reply_to = origin  # everything this request says goes back to where it came from
        self._source = source
        addressed, text = self._addressed(text, source)  # typed "hey Nova, ..." works too
        rule = "wake word or reply window" if addressed else ""
        if addressed_already:   # "that was for you": the owner has said it was
            addressed, rule = True, "replayed"
        self._prejudged = None
        if source == "voice":
            if not addressed and not self._voice_trusted():
                self.bus.publish("heard", text=text, accepted=False, reason="no wake word")
                self.bus.log(f"(ignored: no wake word) {short(text, 60)}")
                self._log_addressing(text, "rejected", "no wake word")
                return
            if not addressed:
                wake = self.settings.assistant.wake_word
                named, without = names_wake_word(text, wake, getattr(self.settings.assistant, "wake_aliases", ()))
                rule = "name in the sentence"
                if not named:
                    # Only here, with the voice already known to be the owner's: a stranger
                    # saying "Noa" must still say the name properly (addressing.py).
                    named, without = addressing.misheard_name(text, wake)
                    rule = "misheard name"
                if named:
                    addressed, text = True, without
            if not addressed:
                meant, rule = self._meant_for_me(text)
                if not meant:
                    # The owner's voice, but not said to Nova: a phone call, someone in the
                    # room. Never shown as if it were a request, but kept for a moment so
                    # "that was for you" can bring it back.
                    self._side_talk.rejected()
                    entry = self._log_addressing(text, "rejected", "not for me", rule)
                    self._last_unaddressed = (text, time.time(), entry)
                    self.bus.publish("heard", text=text, accepted=False, reason="not for me", recoverable=True)
                    self.bus.log(f"(not for me) {short(text, 60)}")
                    return
            self._log_addressing(text, "accepted", "addressed", rule)
            self.awaiting_reply = False
            if not text.strip():
                self.say("Yes?")  # ends in "?", so the next phrase needs no wake word
                return
        # A key or password never reaches the transcript, the history or a brain.
        secret = secrets_guard.find(text)
        if secret is not None:
            self._on_secret(secret, text, source)
            return
        self.bus.publish("transcript", role="user", text=text, source=source)
        self._recent.append(("You", text[:300]))
        self._unseen.append(("You", text[:300]))

        # A question a job is blocked on comes before everything: "the second one",
        # "say the options again", "never mind". A reply that names no option but is an
        # instant command ("pause the music") is the command, not a free-text answer.
        clarify = getattr(self, "clarify", None)
        if clarify is not None and clarify.live_question() is not None:
            from .clarify import interpret
            from .intents import match_intent as is_command   # not `match_intent`: that name is used below

            kind, answer = interpret(clarify.live_question(), text)
            if not (kind == "answer" and answer is not None and answer.other and is_command(text)):
                reply = clarify.hear(text)
                if reply is not None:
                    if reply:
                        self.say(reply)
                    return

        # A yes/no answer to "want me to save that as an instant command?" — but only if
        # it really is one. "play karan aujla" is a request, not a "no".
        if self._pending_promotion:
            answer = yes_or_no(text)
            if answer is not None:
                self._resolve_pending_promotion(answer)
                return
            self._pending_promotion = None  # you moved on; the question lapses quietly

        # ...or to a question Nova raised by itself, such as the evening "plan tomorrow?".
        if self._pending_offer:
            answer = yes_or_no(text)
            request, on_answer = self._pending_offer
            self._pending_offer = None
            if answer is not None:
                reply = on_answer(answer) if on_answer is not None else None
                if answer and request:
                    self.dispatch(request, label=short(request, 60), brain=brain)
                elif isinstance(reply, str) and reply:
                    self.say(reply)
                elif not answer:
                    self.say(random.choice(["Alright.", "No problem.", "Okay, later then."]))
                return

        # ...or an answer to "did you mean ...?" from the loose matcher.
        if self._pending_guess:
            answer = yes_or_no(text)
            if answer is not None:
                self._resolve_pending_guess(answer)
                return
            self._pending_guess = None   # you moved on; treat this as a fresh request

        # ...or the words for a text whose number we already have.
        if self._pending_sms_number:
            number, self._pending_sms_number = self._pending_sms_number, ""
            self._intent_phone_sms(text, number=number, body=text)
            return

        # ...or to "run that as administrator?". Anything but a clear yes drops it.
        if self._pending_system:
            answer = yes_or_no(text)
            action, args = self._pending_system
            self._pending_system = None
            if answer:
                self._run_system(action, args)
                return
            if answer is False:
                self.say("Okay, I won't.")
                return

        # ...or to "send that text?". Asked on the device that asked for it, answered there.
        if self._pending_phone:
            answer = yes_or_no(text)
            if answer is not None:
                self._resolve_pending_phone(answer)
                return
            # Never send something destructive because the next sentence was ambiguous.
            self._pending_phone = None

        # ...or to a question a brain asked in plain words.
        if self._agent_asked is not None:
            asked, self._agent_asked = self._agent_asked, None
            if self._answer_to_agent(text, *asked, brain=brain):
                return

        if self.talk is not None and self.talk.idle():
            self._end_talk(quiet=True)   # a quiet spell ends the conversation's style, nothing else

        # One clean-up for every matcher below (assistant/normalise.py), so a sentence
        # that matches in one layer is not missed by the next for its "please" or full stop.
        # The words as said still go to the transcript and to any agent.
        self.normalised = normalise(text, self.settings.assistant.wake_word,
                                    getattr(self.settings.assistant, "wake_aliases", ()))
        said = self.normalised.cased

        # What this means because of what came just before: "play it again", "no, I meant
        # youtube", "pause the music and open github.com" (assistant/commands/followup.py).
        # Before the phrases, which would search for a song called "it again".
        if self._follow_up(said, text):
            return

        # Scripted automations first: user-defined phrases, instant, no Claude usage.
        # "No, I didn't mean that" right after an automation: not small talk (2026-12-06).
        if self._rejects_last_automation(said, text):
            return

        found = self.automations.match(said) if self.automations else None
        if found:
            macro, params = found
            params = self._music_for_mood(macro, params, said)
            self._last_started = (macro, dict(params), text, time.time())
            self.bus.publish("route", utterance=text, route="automation", name=macro.name)
            self._saw_command(f"automation:{macro.path.stem}", params)
            if not self.automations.start(macro, params, text):
                self.say("Another automation is still running.")
            else:
                # If a step fails, _on_macro_done falls back to the agent for this request
                # and, once that succeeds, asks it to patch the automation (AGENTS.md section 12).
                self._pending_macro = {"utterance": text, "macro_name": macro.name, "macro_path": str(macro.path)}
                self._remember_command(text)
            return

        intent = match_intent(said)
        # "How's it going?" is a status question while a task runs, and a greeting
        # otherwise; with nothing running, the greeting reading wins.
        if intent is not None and intent.name == "status" and not self.runner.running:
            ruled = understanding.by_rules(text, self._conversing())
            if ruled is not None and ruled.kind == understanding.TALK:
                intent = None
        if intent is None:
            # The same request said another way: an action and its values, by rules, from
            # the command catalogue (assistant/commands). Instant and free, and it runs
            # the same script or handler the phrase would have.
            frame = self._frame_by_rules(said)
            if frame is not None and self.frames.run(frame, text):
                return
            # Nothing matched strictly. Is it something to do, or something said? Talk
            # goes to the conversation (no tools, same thread); only a request goes on to
            # the loose matcher, the classifier and the agent (assistant/understanding.py).
            if self._source == "overlay":
                # Asked over another app: always about that screen, never small talk. The
                # talk route has no tools and no screen, and "point me to the button, don't
                # close it" went there and answered "which window?" (2026-12-05).
                judgement = understanding.Judgement(understanding.ACT, "overlay")
            else:
                judgement = self._prejudged or self._understand(text)
            self._prejudged = None
            if judgement.kind == understanding.TALK:
                self.bus.publish("route", utterance=text, route="talk", name=judgement.source)
                self._talk(text, judgement)
                return
            # The model that judged it also read which command it was.
            if judgement.frame is not None and self.frames.run(judgement.frame, text):
                return
            # A short command that plainly names a button in the app in front ("present
            # my screen" over a meeting) is pressed there and then (controller_pointing.py).
            if self.try_on_screen(text):
                return
            # Before paying for an agent turn, check whether this is something Nova
            # already has a script for, said differently. When the frame model already
            # looked and found no command, asking a second model which script it is
            # would only spend another call to hear the same "none".
            if self._try_loosely(text, ask_model=judgement.source != "model" or not self._frames_by_model()):
                return
        if intent is not None and intent.name == "open_item":
            # "Open the news", "open github.com": a site, not a file called "the news". The
            # file search used to miss and an agent asked "which news site?" (A4).
            frame = self._frame_by_rules(said)
            # Also "open bluetooth settings", "open its folder", "open the orb": anything the
            # catalogue reads more precisely than "a file or app called X".
            if frame is not None and frame.action != "apps.open" and self.frames.run(frame, text):
                return
        if intent and intent.name in LOCAL_INTENTS:
            self.bus.publish("route", utterance=text, route="local", name=intent.name)
            if self.local and self.local.handle(intent.name, intent.args):
                self._remember_command(text)
                self._saw_command(f"local:{intent.name}", intent.args)
            else:
                self.dispatch(text, command=text, brain=brain)
        elif intent:
            self.bus.publish("route", utterance=text, route="intent", name=intent.name)
            self._saw_command(f"intent:{intent.name}", intent.args)
            self._handle_intent(intent, text)
            if intent.name not in URGENT_INTENTS:
                self._remember_command(text)
        else:
            # No route event here: dispatch publishes the real one, naming the backend
            # that took the turn. Publishing an anonymous "agent" first counted every
            # model turn twice, which is why the measured free share read low.
            self.dispatch(text, command=text, brain=brain)

    # -- the loose matcher (assistant/matching.py) ----------------------------------------
    def _script_corpus(self) -> list[tuple[str, str, str]]:
        """Only what already exists: automation phrases and intent examples."""
        corpus = list(intent_examples())
        if self.automations:
            corpus += self.automations.corpus()
        return corpus

    # -- commands by meaning (assistant/commands) -------------------------------------
    def _catalogue(self):
        settings = getattr(self.settings, "commands", None)
        if settings is None or not getattr(settings, "enabled", True):
            return None
        from . import commands

        base = getattr(self.settings, "base_dir", None)
        path = Path(settings.path)
        if base is not None and not path.is_absolute():
            path = Path(base) / path
        try:
            catalogue = commands.load(path)
        except (commands.CatalogueError, OSError, ValueError) as exc:
            self.bus.log(f"commands.toml did not load: {exc}")
            return None
        if self._frame_runner is None or self._frame_runner.catalogue is not catalogue:
            from .commands.run import FrameRunner

            # A reloaded catalogue keeps what was used lately (resolve.RecentValues).
            self._frame_runner = FrameRunner(self, catalogue,
                                             self._frame_runner.recent if self._frame_runner else None)
        return catalogue

    @property
    def frames(self):
        self._catalogue()
        return self._frame_runner

    def command_sites(self) -> dict[str, str]:
        settings = getattr(self.settings, "commands", None)
        return {k.lower(): v for k, v in (getattr(settings, "sites", None) or {}).items()}

    def _frame_by_rules(self, text: str):
        catalogue = self._catalogue()
        if catalogue is None:
            return None
        from .commands.parse import parse

        return parse(text, catalogue, self.command_sites())

    def _follow_up(self, said: str, text: str) -> bool:
        catalogue = self._catalogue()
        if catalogue is None:
            return False
        from .commands.followup import follow_up

        found = follow_up(said, catalogue, self.frames.recent, self.command_sites())
        return bool(found and self.frames.run_follow_up(found, text))

    def _saw_command(self, executor: str, args: dict) -> None:
        """A strict phrase ran: remember it as the frame it stands for, so "play it again"
        and "close it" work after it too."""
        catalogue = self._catalogue()
        action = catalogue.by_executor(executor) if catalogue is not None else None
        if action is None:
            return
        from .commands.parse import Frame

        slots = {**catalogue.implied(executor), **{k: v for k, v in (args or {}).items() if k in action.slots and v}}
        frame = Frame(action.name, slots, 1.0, "phrase")
        self.frames.recent.ran(frame, action.entity_kinds())
        self._played(frame)

    def _played(self, frame) -> None:
        """A song or artist asked for goes into Whisper's hint next start (commands/hotwords.py)."""
        base = getattr(self.settings, "base_dir", None)
        if frame.action == "media.play" and frame.slots.get("query") and base is not None:
            from .commands.hotwords import remember_played

            remember_played(Path(base) / "data" / "played.json", frame.slots["query"])

    def _frames_by_model(self) -> bool:
        settings = getattr(self.settings, "commands", None)
        return bool(settings is not None and getattr(settings, "model", True) and self._catalogue() is not None)

    def _try_loosely(self, text: str, ask_model: bool = True) -> bool:
        """Did they mean a script we already have? Returns True if it was handled."""
        if not getattr(self.settings.assistant, "loose_matching", True):
            return False
        corpus = self._script_corpus()
        guess = matching.best_guess(normalise(text).cased, corpus)
        if guess and guess.score >= matching.CONFIDENT:
            self.bus.publish("route", utterance=text, route="loose", name=guess.name,
                             score=round(guess.score, 2))
            return self._run_guess(guess, text)
        # The rules cannot decide. A free model is very good at "which of these is it?",
        # costs nothing and takes about half a second -- far less than the agent turn
        # this is trying to avoid. It decides between a script and handing over.
        if ask_model and self._classifier_key():
            self._classify_later(text, corpus, guess)
            return True
        if guess:
            return self._ask_about(guess, text)
        return False

    def _classifier_key(self) -> str:
        if not getattr(self.settings.assistant, "loose_classifier", True):
            return ""
        groq = getattr(getattr(self.settings, "agents", None), "groq", None)
        if groq is None:
            return ""          # a Nova built without the chat-model backends at all
        # The background lane of the shared pool: a classifier call never spends the key
        # the conversation is leaning on, and it skips a key that is already cooling.
        from .agents import keypool

        return keypool.pool(getattr(groq, "api_key_env", "") or "").pick("background")

    def _ask_about(self, guess, text: str) -> bool:
        """Close, but not close enough to act on unasked. Returns False (and asks nothing)
        when the guess shares fewer than two content words with what was said.

        The question names what the script does, never the words heard: the log has
        'Did you mean "call of that open website on chrome"?', which echoed a mishearing
        back as if it were a command (A7)."""
        said = {w for w in matching.tokens(text) if len(w) > 2}
        phrase = {w for w in matching.tokens(re.sub(r"\{\w+\}", " ", guess.phrase)) if len(w) > 2}
        shared = said & (phrase | {w for v in guess.args.values() for w in matching.tokens(str(v))})
        if len(shared) < 2:
            return False
        self._pending_guess = (guess, text)
        self.bus.publish("route", utterance=text, route="loose-ask", name=guess.name)
        self.say(f"Did you mean: {self._guess_meaning(guess)}?")
        return True

    def _guess_meaning(self, guess) -> str:
        """ "Opens Google Finance in Chrome." -> "open Google Finance in Chrome"."""
        description = ""
        if guess.route == "automation" and self.automations:
            macro = self.automations.by_name(guess.name)
            description = macro.description if macro else ""
        else:
            catalogue = self._catalogue()
            action = catalogue.by_executor(f"intent:{guess.name}") if catalogue is not None else None
            description = action.describe(guess.args) if action else ""
        description = re.split(r"(?<=[.!?])\s", description.strip(), maxsplit=1)[0].rstrip(".!? ")
        description = re.sub(r"\{(\w+)\}", lambda m: str(guess.args.get(m.group(1), "it")), description)
        if not description:
            return guess.name.replace("_", " ")
        first, _, rest = description.partition(" ")
        verb = first.lower()
        if verb.endswith("ies"):
            verb = verb[:-3] + "y"
        elif re.search(r"(?:ch|sh|ss|x)es$", verb):
            verb = verb[:-2]
        elif verb.endswith("s") and not verb.endswith("ss"):
            verb = verb[:-1]
        return f"{verb} {rest}".strip()

    def _classify_later(self, text: str, corpus: list, fallback) -> None:
        """Ask Groq off the work loop, then either run a script or hand it to the agent."""
        groq = getattr(getattr(self.settings, "agents", None), "groq", None)
        origin = self.reply_to

        def work() -> None:
            self.reply_to = origin
            picked = classify(text, corpus, api_key=self._classifier_key(),
                              model=getattr(groq, "model", ""),
                              timeout=float(getattr(groq, "timeout", 6) or 6))
            if picked is not None:
                self.bus.publish("route", utterance=text, route="classifier",
                                 name=picked.name, score=round(picked.score, 2))
                if self._run_guess(picked, text):
                    return
            if fallback is not None and self._ask_about(fallback, text):
                # The model declined, but the rules had something worth asking about.
                return
            self.dispatch(text, command=text)   # dispatch publishes the route

        threading.Thread(target=work, name="classify", daemon=True).start()

    def _run_guess(self, guess, text: str) -> bool:
        if guess.route == "automation" and self.automations:
            macro = self.automations.by_name(guess.name)
            if not macro:
                return False
            if not self.automations.start(macro, guess.args, text):
                self.say("Another automation is still running.")
            else:
                self._pending_macro = {"utterance": text, "macro_name": macro.name,
                                       "macro_path": str(macro.path)}
                self._remember_command(text)
            return True
        handler = getattr(self, f"_intent_{guess.name}", None)
        if handler is None:
            return False
        handler(text, **guess.args)
        self._remember_command(text)
        return True

    def _resolve_pending_guess(self, yes: bool) -> None:
        (guess, said), self._pending_guess = self._pending_guess, None
        if not yes:
            # Guessed wrong: hand on what they actually said, not what Nova heard in it.
            self.say("Right, I'll pass it on instead.")
            self.dispatch(said, command=said)
            return
        if not self._run_guess(guess, said):
            self.say("I couldn't run that after all.")

    def _addressed(self, text: str, source: str) -> tuple[bool, str]:
        """Was this said to Nova? Typed text always is. Speech needs the wake word at the
        start, unless Nova is waiting for an answer."""
        a = self.settings.assistant
        heard, rest = strip_wake_word(text, a.wake_word, getattr(a, "wake_aliases", ()))
        if source != "voice":
            return True, rest
        return heard or self._reply_window_open(), rest

    def _on_barge_in(self, event) -> None:
        """Someone talked over Nova and the microphone took it as a request (microphone.py).

        Cutting Nova off is itself addressing it, so the words need no "Nova" in front,
        on the same terms a reply to a question doesn't. That holds only when the voice
        is known to be the owner's or the wake word was said: otherwise anyone speaking
        in the room would be giving commands, so Nova takes up its sentence again and
        the words are dropped as any speech without the wake word is."""
        if event.data.get("stage") != "accepted":
            return
        a = self.settings.assistant
        named, _rest = strip_wake_word(event.data.get("text", ""), a.wake_word, getattr(a, "wake_aliases", ()))
        if named or self._voice_trusted() or self._reply_window_open():
            self._expect_reply()
        else:
            self.speaker.resume()

    def _expect_reply(self) -> None:
        self.awaiting_reply = True
        self.awaiting_since = time.time()

    def _reply_window_open(self) -> bool:
        if not self.awaiting_reply:
            return False
        # Count from when Nova stopped talking, not from when the reply was queued.
        finished = max(self.awaiting_since, getattr(self.speaker, "last_active_at", 0.0))
        window = conversation.LISTEN_SECONDS if self._conversing() else \
            getattr(self.settings.assistant, "follow_up_seconds", 8)
        return time.time() - finished < window

    def on_agent_finished(self, backend: AgentBackend, result: AgentResult, task_id: str = "") -> None:
        """Runs on the main loop once an agent turn ends."""
        label = self.task_labels.pop(task_id, "")
        command = self.task_commands.pop(task_id, "")
        # A turn that started on the phone answers on the phone, however long it took
        # and whatever else has been said on the desktop meanwhile.
        self.reply_to = self.task_origins.pop(task_id, "desktop")
        fix_ctx = self._macro_fixes.pop(task_id, None) if task_id else None
        if task_id and self._proposal_sent_back(*self._proposing.pop(task_id, ("", False)), result):
            return
        if result.cancelled:
            if self.orchestrator is not None and self.orchestrator.owns(task_id):
                self.orchestrator.cancel()   # one cancelled step abandons its group
            return
        # A step of an orchestrated group stays silent: the group answers once, at the
        # end. Three tasks each narrating themselves is three voices over each other,
        # and half-duplex speech turns that into a jumble rather than a result.
        if self.orchestrator is not None and self.orchestrator.owns(task_id):
            combined = self.orchestrator.finished(task_id, result.ok, result.summary)
            if not combined:
                self.bus.log("a step finished; waiting for the rest of the group")
                return
            # The group's single answer takes the ordinary path from here: guard, then
            # shortened for speech, so it is treated exactly like any other reply.
            result.summary = combined
        # Strip Claude's own [[TASK: type]] tag (AGENTS.md section 12) before anything
        # below speaks or shows the reply.
        task_type, result.summary = promotion.extract_task(result.summary)
        if not task_type and result.ok and self.terminal is not None and task_id:
            # The free brains seldom tag their work; what they ran through the terminal
            # names the kind of request instead (driver/promote.py), so repeats still count.
            from .driver.promote import task_shape

            task_type = task_shape(self.terminal.steps_for(task_id))
        # Numbered next actions for the overlay ([[CHOICES: a | b | c]]): shown as
        # buttons, never read aloud.
        choices = CHOICES.search(result.summary or "")
        if choices:
            result.summary = CHOICES.sub("", result.summary).strip()
            options = [c.strip() for c in choices.group(1).split("|") if c.strip()][:3]
            if options:
                self.bus.publish("overlay_choices", choices=options)
        # The agent's own progress markers were for narration while it worked; they
        # are not words to read out at the end (assistant/progress.py).
        result.summary = progress.strip_milestones(result.summary).strip()
        # A standing goal that looked and found nothing says so with [[QUIET]]: an hourly
        # "nothing new in your mail" spoken aloud is exactly the interruption goals avoid.
        if result.ok and QUIET.fullmatch(result.summary):
            self.bus.log(f"{label or 'standing goal'}: nothing worth saying")
            self._start_waiting()
            return
        # *laughs*, (smiles), "haha" and emoji become the tags the voice performs
        # (persona/delivery.py), instead of being read out or skipped.
        result.summary = delivery.normalise(result.summary)
        # The agent hands an action back when a phrasing missed the instant command
        # (agents/rules.py). The marker is an instruction to Nova, not words to read out.
        # A brainstorm recap is kept: saved as Markdown, then shown like any long answer.
        recap = self._recaps.pop(task_id, None) if task_id else None
        if recap and result.ok and result.summary.strip():
            topic, end_after = recap
            try:
                path = conversation.save_recap(fish_tts.strip_tags_keep_lines(result.summary), topic)
                result.summary = f"{result.summary.strip()}\n\nSaved to {path}."
            except OSError as exc:
                self.bus.log(f"couldn't save the brainstorm recap: {exc}", "warn")
            if end_after and self.talk is not None:
                self._end_talk(quiet=True)
        asked_for = phone_bridge.parse_markers(result.summary)
        if asked_for:
            result.summary = phone_bridge.strip_markers(result.summary)
        from .linux import root as system_root

        system_asks = system_root.parse_markers(result.summary)
        if system_asks:
            result.summary = system_root.strip_markers(result.summary)
        if result.ok and command:
            self._remember_command(command)  # only requests that worked teach the quick actions
            self._last_command, self._last_task_type, self._last_task_id = command, task_type, task_id
            if self.terminal is not None and task_id:
                self.terminal.note(task_id, brain=backend.label, answer=result.summary)
        # What worked, so the cheap tier can do this one next time (docs/recipes.md).
        # Recorded after the tag is extracted, because the tag is the key it is stored under.
        if self.recipes and task_type and command:
            if result.ok:
                self.recipes.remember(task_type, command, backend=backend.label,
                                      seconds=result.seconds, task_id=task_id)
            else:
                self.recipes.note_failure(task_type, result.detail or result.summary)
        decision = promotion.DECISION_NONE
        if result.ok and fix_ctx:
            # This turn was Claude finishing a request its own automation had just failed on;
            # now ask it to patch that automation using what it just did as the evidence.
            self._queue_automation_fix(fix_ctx)
        elif result.ok and command and task_type and self.promotion and self.settings.promotion.enabled:
            decision = self.promotion.record(task_type, command, result.data.get("cost_usd"),
                                             result.data.get("turns"), result.seconds)
            if decision == promotion.DECISION_AUTO:
                self._queue_automation_write(task_type, command, task_id)
            elif decision == promotion.DECISION_ASK and promotion.taught_itself(result.summary):
                # It just taught Nova something as part of this very turn. Asking to be
                # taught, one sentence later, is the question nobody wants.
                decision = promotion.DECISION_NONE
        # With several tasks in flight, say which one this was: they finish out of order.
        # Named by what the job was (titles.py), never by quoting the transcript back.
        others_running = bool(self.runner.active)
        # A conversation turn is never introduced by a job title: it is the conversation.
        talking = task_id in self._talk_tasks
        self._talk_tasks.discard(task_id)
        cited = titles.cite(command or label, task_type) if others_running and not talking else ""
        prefix = f"{cited} \u2014 " if cited else ""
        # Last line of defence: a backend that introduced itself, or explained a failure
        # by naming plumbing the user cannot act on (persona/guard.py).
        result.summary, tripped = persona_guard.scrub(
            result.summary, persona.identity_line(self._persona_name(), self._maker(), self._register()))
        if tripped:
            self.bus.log(f"persona guard: {tripped} from {backend.label}", "warn")
        spoken = spoken_reply(result.summary, self.profile.reply_sentences if self.profile else MAX_SPOKEN_SENTENCES,
                              whole_chars=getattr(self.profile, "spoken_chars", SPOKEN_WHOLE_CHARS))
        shown = full_reply(result.summary)
        # A document goes to the reader whole, and the voice says a summary of it rather
        # than its first three sentences. Speech was already discarding the rest; the
        # difference is that now the rest is in front of you instead of behind a window.
        if self._open_reader(shown):
            spoken = reader.gist(shown) or spoken
            spoken = f"{spoken} I've put the whole thing on screen." if spoken else                 "I've put that on screen; it was too long to read out."
        if PLAN_BLOCK.search(result.summary) and not self.plan.is_empty and "go ahead" not in spoken.lower():
            ask = "Say go ahead when you want me to run it."
            spoken, shown = f"{spoken} {ask}".strip(), f"{shown}\n\n{ask}".strip()
        if not spoken and not (result.ok and (asked_for or system_asks)):
            # Never a bare "Done.", and never a vague failure: say the actual reason,
            # because a voice user may have no screen in front of them.
            spoken = self._failure_reason(backend, result) if not result.ok else (
                f"{backend.label} finished but didn't report anything. Check the canvas to see what it did.")
            shown = self._failure_reason(backend, result, short=False) if not result.ok else spoken
        self._agent_replying = True
        try:
            self.say(prefix + shown, spoken=prefix + spoken)
        finally:
            self._agent_replying = False
        question = (spoken or "").strip()
        self._agent_asked = ((command or label), question, time.time()) \
            if result.ok and question.endswith("?") and not talking and not self._conversing() \
            and not asked_for and not system_asks else None
        if system_asks:
            self._ask_system(*system_asks[0])   # one at a time; the rest can be asked for again
        if asked_for:
            self._run_phone_markers(asked_for)
        elif decision == promotion.DECISION_ASK:
            self._pending_promotion = (task_type, command, task_id)
            self.say("That one took a bit. Want me to save it as an instant command for next time?")

        self._start_waiting()

    # -- automation promotion (AGENTS.md section 12) --------------------------------------
    _REJECT = re.compile(
        r"(?i)^(?:(?:no|nope|nah|wait|arre|oh)[\s,]+)*(?:.*\b(?:did\s*n[o']?t|do\s*n[o']?t|never)\s+meant?\b.*"
        r"|(?:not|wrong)\s+(?:that|this)(?:\s+(?:one|song))?|that'?s\s+(?:not\s+(?:it|what\s+i\s+(?:meant|wanted|asked))|wrong)"
        r"|wrong\s+(?:song|one|thing)|not\s+what\s+i\s+(?:meant|wanted|asked(?:\s+for)?))[.!]*$")

    def _music_for_mood(self, macro, params: dict, said: str) -> dict:
        """"Play something refreshing" is a kind of music: one fitting song is searched
        for, not the words (automation/mood.py)."""
        query = params.get("query", "")
        if not getattr(macro, "player", "") or not query:
            return params
        from .automation import mood

        kind = mood.mood_of(query, said)
        if not kind:
            return params
        song = mood.pick(kind, self._recent_plays(), self._ask_groq)
        self.bus.log(f"'{query}' is a kind of music, not a title: searching for {song}")
        return {**params, "query": song}

    def _recent_plays(self) -> list[str]:
        try:
            return self.history.recent_plays() if self.history is not None else []
        except Exception:
            return []

    def _ask_groq(self, system: str, user: str) -> str | None:
        from . import groq_once

        groq = getattr(getattr(self.settings, "agents", None), "groq", None)
        key = self._classifier_key()
        return groq_once.ask(key, getattr(groq, "model", ""), system, user, timeout=8, max_tokens=400) if key else None

    def _rejects_last_automation(self, said: str, text: str) -> bool:
        """Within two minutes of an automation, "no, by something refreshing I did not mean
        that" says the automation read the request wrong. A song is picked again as a kind
        of music; anything else goes to the agent with what was done, never to small talk."""
        last = getattr(self, "_last_started", None)
        if not last or time.time() - last[3] > 120 or not self._REJECT.match(said.strip()):
            return False
        macro, params, request, _at = last
        self._last_started = None
        self.bus.publish("route", utterance=text, route="correction", name=macro.name)
        query = params.get("query", "")
        if getattr(macro, "player", "") and query and self.automations:
            from .automation import mood

            kind = mood.mood_of(query, "music") or query
            song = mood.pick(kind, self._recent_plays(), self._ask_groq)
            if song.lower() == query.lower():
                song = f"{query} songs"
            self.say(f"Sorry, I read that as a title. Playing something {kind} instead.")
            again = {**params, "query": song}
            if self.automations.start(macro, again, request):
                self._last_started = (macro, again, request, time.time())
            return True
        self.dispatch(f"Your earlier request was: \"{request}\". Nova ran the '{macro.name}' automation for it. "
                      f"The owner says that was not what they meant: \"{text}\". Work out what they did mean and do that.",
                      label=text, command=request)
        return True

    def _on_macro_done(self, event) -> None:
        """Runs on the automation's own thread (see automation/macros.py), same as the
        existing `say` callback it's given, so it stays lightweight: hand real work to
        dispatch(), which the runner already guards with its own lock."""
        data = event.data
        ctx, self._pending_macro = self._pending_macro, None
        if self._frame_runner is not None:
            # A compound command's next part was waiting on this one (commands/followup.py).
            self._frame_runner.macro_done(bool(data.get("ok", True)), str(data.get("error") or ""))
        if data.get("ok", True) or not ctx or not self.settings.promotion.enabled:
            return
        macro_name = ctx["macro_name"]
        self.bus.log(f"'{macro_name}' failed; letting {self.registry.current.label} finish it, "
                     "then I'll ask it to patch the automation.", "warn")
        # Say what already happened. Given only the request, the model ran the same
        # automation again, then checked in a way that couldn't see the result, then
        # handed over to Claude -- and the song was started three times.
        handover = handover_prompt(ctx["utterance"], macro_name, data)
        task_id = self.dispatch(handover, label=ctx["utterance"], command=ctx["utterance"])
        if task_id:
            self._macro_fixes[task_id] = {**ctx, "step": data.get("step"), "error": data.get("error") or data.get("text", "")}

    def _resolve_pending_promotion(self, yes: bool) -> None:
        task_type, command, *rest = self._pending_promotion
        task_id = rest[0] if rest else ""
        self._pending_promotion = None
        if yes:
            self._queue_automation_write(task_type, command, task_id)
            self.say("Okay, saving it.")
        else:
            if self.promotion:
                self.promotion.mark_asked(task_type)
            self.say("No problem, I'll keep asking each time for now.")

    def _queue_automation_write(self, task_type: str, command: str, task_id: str = "") -> None:
        if self.promotion:
            self.promotion.mark_promoted(task_type)
        if self._propose_from_terminal(task_type, command, task_id):
            return
        made = self.dispatch(promotion.write_prompt(task_type, command), label=f"learning: {task_type}")
        if made:
            self._proposing[made] = (task_type, False)

    def _proposal_sent_back(self, name: str, again: bool, result: AgentResult) -> bool:
        """A proposal is checked the moment it is written. One that can't work goes back once
        with the reasons; still broken, it is thrown away. The owner is never handed an
        automation with "Keep it" greyed out (2026-12-19). True when it was dealt with here."""
        if not name or result.cancelled:
            return False
        from .automation import staging

        folder = self._staging_folder()
        if folder is None:
            return False
        broken = next((p for p in staging.waiting(folder, match_intent) if p.name == name and not p.clean), None)
        if broken is None:
            return False
        if not again:
            self.bus.log(f"the proposal for {name} can't work ({broken.problems[0]}); sending it back once", "warn")
            made = self.dispatch(promotion.redo_prompt(name, broken.problems), label=f"fixing: {name}")
            if made:
                self._proposing[made] = (name, True)
                return True
        staging.reject(folder, name)
        self.bus.log(f"dropped the proposal for {name}: {broken.problems[0]}", "warn")
        self.bus.publish("automation", name=name, action="discard", ok=True)
        return True

    def _propose_from_terminal(self, task_type: str, command: str, task_id: str) -> bool:
        """A request the online brain did through the terminal (roadmap J3): its commands
        are on record, so the proposal is written from them, with no model turn and nothing
        recalled from memory (driver/promote.py). False when there is no such run, or it
        can't be one (it needed a yes, never checked its result, or fails review); the
        request then takes the usual way, a turn asked to write it."""
        if self.terminal is None or not task_id:
            return False
        steps = self.terminal.steps_for(task_id)
        if not any(getattr(s, "tool", "") == "run" for s in steps):
            return False
        from .automation import review, staging
        from .driver import promote

        notes = self.terminal.notes.get(task_id, {})
        proposal, why = promote.propose(task_type, command, steps, answer=notes.get("answer", ""),
                                        brain=notes.get("brain", ""))
        folder = self._staging_folder()
        if proposal is not None and folder is not None:
            why = review.verdict(proposal.text, match_intent)
            target = staging.path_for(folder, task_type) if not why else None
            if target is not None:
                try:
                    target.write_text(proposal.text, encoding="utf-8")
                except OSError as exc:
                    why = f"couldn't write {target.name} ({type(exc).__name__})"
                else:
                    self.bus.log(f"proposed automations/pending/{target.name} from the terminal run: "
                                 + " && ".join(proposal.commands)[:160])
                    self.say(f"I've written that up as an automation from the commands that worked. "
                             f"Say keep that automation to use it.")
                    return True
            elif not why:
                why = f"{task_type!r} isn't a safe file name"
        self.bus.log(f"couldn't propose {task_type} from the terminal run ({why or 'automations are off'}); "
                     "asking for it the usual way", "warn")
        return False

    def _queue_automation_fix(self, ctx: dict) -> None:
        prompt = promotion.fix_prompt(ctx["macro_name"], ctx["macro_path"], ctx["utterance"], ctx.get("step"),
                                      ctx.get("error", ""))
        made = self.dispatch(prompt, label=f"fixing: {ctx['macro_name']}")
        if made:
            self._proposing[made] = (Path(ctx["macro_path"]).stem, False)

    def restore_queue(self, items: list[str]) -> None:
        """Requests still waiting when Nova last closed. Not started on their own: a big job
        restarting by itself after a reboot would be a surprise."""
        if items:
            self.waiting = list(items)
            self.bus.publish("queue", items=list(self.waiting))

    def _start_waiting(self) -> int:
        """Start queued requests, in order, while they fit; the rest keep their place."""
        started = 0
        while self.waiting and self.runner.can_start(triage.weight(self.waiting[0])):
            queued = self.waiting.pop(0)
            self.bus.publish("queue", items=list(self.waiting))
            self.dispatch(queued, command=queued)
            started += 1
        return started

    def _remember_command(self, text: str) -> None:
        """Feed the canvas's quick actions: your automations plus requests that worked."""
        if self.local and self.local.system.settings.enabled:
            try:
                self.local.system.record_command(text)
            except Exception as exc:  # never let bookkeeping break a request
                self.bus.log(f"Couldn't record that command: {exc}", "warn")
        self.publish_quick_actions()

    def publish_quick_actions(self) -> None:
        items: list[dict[str, str]] = []
        for macro in (self.automations.macros if self.automations else [])[:4]:
            phrase = macro.phrases[0] if macro.phrases else macro.name
            if "{" not in phrase:  # phrases with placeholders need words we don't have
                items.append({"label": macro.name, "command": phrase})
        if self.local:
            for command in self.local.system.top_commands(6):
                if not any(i["command"] == command for i in items):
                    items.append({"label": command, "command": command})
        for fallback in ("status", "go ahead", "read the plan", "cancel the task"):
            if len(items) >= 8:
                break
            if not any(i["command"] == fallback for i in items):
                items.append({"label": fallback, "command": fallback})
        self.bus.publish("quick_actions", items=items[:8])

    @staticmethod
    def _failure_reason(backend: AgentBackend, result: AgentResult, short: bool = True) -> str:
        """Why the turn failed. `short` is for speech; the canvas gets the whole detail."""
        denied = result.data.get("denied") or []
        if denied:
            names = ", ".join(sorted(set(denied)))
            return (f"{backend.label} was blocked: it needed permission for {names}, which nobody can approve while "
                    "it runs in the background.")
        if result.detail:
            detail = spoken_reply(result.detail) if short else full_reply(result.detail)
            return f"{backend.label} stopped: {detail}"
        return f"{backend.label} ran into a problem. The canvas shows what happened."

    # -- talking to the agent -------------------------------------------------------
    def dispatch(self, text: str, label: str | None = None, executing_plan: bool = False,
                 command: str | None = None, brain: str = "") -> str | None:
        """Returns the new task's id, or None when it was queued or blocked instead of starting.

        `brain` pins the agent (a standing goal only Claude can do). It runs in its own
        session and leaves the brain you are talking to selected."""
        text = secrets_guard.scrub(text)   # a key never reaches a brain, whatever path it took
        if command:
            command = secrets_guard.scrub(command)
        # A running automation never blocks the agent: separate threads, separate work.
        # Errands run alongside anything; two big jobs at once never do.
        weight = triage.weight(text, executing_plan)
        blocker = self.runner.blocked_by(weight)
        if blocker:
            self.waiting.append(text)
            self.bus.publish("queue", items=list(self.waiting))
            if weight == triage.HEAVY and blocker.weight == triage.HEAVY:
                self.say(f"That's a big one, so I'll start it once {spoken_label(blocker.label)} is done.")
            else:
                self.say(f"Got it. I'll start that when {spoken_label(blocker.label)} finishes.")
            return None
        if executing_plan and self.runner.plan_is_running():
            self.say("The plan is already running.")
            return None
        pinned = self.registry.backends.get(brain) if brain and brain != self.registry.current_name else None
        backend = pinned or self.registry.current
        if not backend.is_available():
            self.say(backend.unavailable_reason())
            return None

        prompt = text
        if self.plan_mode and not executing_plan:
            prompt = f"Plan only, don't change anything yet. {text}"
        if self.profile:
            # Details of any project or person you mention, within what this agent may see.
            prompt = self.profile.with_context(prompt, text, backend.name)
        # The date, the weather, the markets and what's on: one line, so no turn ever
        # has to look up what day it is (assistant/today).
        # Asked straight out of a conversation: the brain doing it may not have been in
        # it (talk runs on the free model), so it is handed the last few turns.
        unseen = self._unseen_since_last_turn(text)
        if self._talked_since_dispatch:
            self._talked_since_dispatch = False
            recent = self._recent_exchange()
            if recent:
                prompt = f"The conversation this request came out of:\n{recent}\n\nRequest: {prompt}"
        elif unseen:
            prompt = (f"Said since your last turn, answered without you (so a short follow-up like \"open it\" "
                      f"or \"not that one\" is most likely about the latest of these):\n{unseen}\n\nRequest: {prompt}")
        # Asked over another app: what was on that screen, for this question only.
        if not executing_plan and not self.plan_mode and understanding.wants_more(text):
            prompt = f"{prompt}\n\n{understanding.GOAL_NOTE}"
        if self.screen_context and self.screen_context[0] == text:
            prompt = f"{self.screen_context[1]}\n\nQuestion: {prompt}"
            self.screen_context = None
        if self.today is not None:
            try:
                prompt = f"{self.today.context()}\n{prompt}"
            except Exception as error:
                self.bus.log(f"today's context unavailable: {error}", "warn")
        if self.proactive is not None:
            active = self.proactive.directory.line()
            if active:
                prompt = f"{active}\n{prompt}"
        # How a job like this went last time. Silent unless a stored request really
        # resembles this one -- a hint about the wrong task is worse than no hint, since
        # a model given a confident irrelevant instruction follows it anyway.
        if self.recipes and getattr(self.settings.recipes, "hint_agents", True):
            hint = self.recipes.hint(text)
            if hint:
                prompt = f"{hint}\n\n{prompt}"
                self.bus.log("recipe: reusing what worked on a request like this")
        # The order to try things in for this kind of request, so a failed approach leads
        # to the next one instead of a retry of the same command (ladders.toml).
        ladder_kinds: list[str] = []
        if self.ladders:
            ladder, ladder_kinds = self.ladders.hint(text, backend.name)
            if ladder:
                prompt = f"{ladder}\n\n{prompt}"
        route ="execute_plan" if executing_plan else ("plan" if self.plan_mode else "task")
        # A task running alongside another gets its own agent session, so the two
        # conversations never mix.
        parallel = bool(self.runner.active)
        session = backend.spawn() if parallel or pinned else backend
        if parallel:
            # A spawned session has no conversation of its own, and while a long job
            # runs every request is a spawned session -- which is how "fill in the form
            # on it" came to be answered with "could you tell me the URL". A chat
            # backend copies its real messages in spawn(); a CLI one cannot share a
            # session id, so it is told in words what was just said.
            session.carry(self._recent_exchange())

        task_label = label or short(text, 60)
        task_id = self.runner.start(session, prompt, task_label, executing_plan, weight)
        if self.ladders:
            self.ladders.track(task_id, ladder_kinds)
        self.task_labels[task_id or ""] = task_label
        self.task_origins[task_id or ""] = self.reply_to  # answered where it was asked, minutes later
        if command and task_id:
            self.task_commands[task_id] = command
        self.bus.publish("route", utterance=label or text, route="agent", name=route,
                         backend=backend.label, task=task_id)
        if parallel:
            self.say(f"Starting that alongside {spoken_label(self.runner.active[0].label)}.")

        def acknowledge() -> None:
            if self.runner.running and not self.speaker.is_busy:
                self.speaker.say(random.choice(ACKS))

        threading.Timer(self.settings.assistant.filler_after_seconds, acknowledge).start()
        return task_id

    # -- local intents ------------------------------------------------------------
    def _handle_intent(self, intent: Intent, text: str) -> None:
        # "Do it" / "go ahead" right after Nova pointed at a button means press it; the
        # plan it would otherwise run was asked for earlier, if at all.
        if intent.name == "execute_plan" and self._pointed is not None and self._pointed.fresh() \
                and len(text.split()) <= 5:
            self._intent_do_pointed(text)
            return
        getattr(self, f"_intent_{intent.name}")(text, **intent.args)

    def _intent_quit(self, _text: str) -> None:
        self.say("Goodbye!")
        self.speaker.wait_idle(5)
        self.request_quit()

    def _intent_stop_speaking(self, _text: str) -> None:
        self.speaker.stop()

    def _intent_cancel_agent(self, text: str) -> None:
        self.waiting.clear()
        self.bus.publish("queue", items=[])
        self.speaker.stop()
        everything = bool(re.search(r"\b(all|both|everything)\b", text, re.I))
        stopped = self.runner.cancel(everything=everything)
        if not stopped:
            self.say("Nothing is running right now.")
        elif stopped == 1:
            self.say("Stopping it.")
        else:
            self.say(f"Stopping all {stopped} tasks.")

    def _intent_switch_backend(self, _text: str, backend: str) -> None:
        name = self.registry.resolve(backend)
        if not name:
            self.say("I don't know that one. I can use NVIDIA, Groq, OpenRouter, Claude or Antigravity.")
            return
        chosen = self.registry.select(name)
        self.bus.publish("backend", name=chosen.label)
        note = "" if chosen.is_available() else f" But {chosen.unavailable_reason()}"
        self.say(f"Switched to {chosen.label}.{note}")

    def _intent_delegate(self, _text: str, backend: str, task: str) -> None:
        name = self.registry.resolve(backend)
        if name and name != self.registry.current_name:
            self.bus.publish("backend", name=self.registry.select(name).label)
        self.dispatch(task)

    # -- whose voice (assistant/audio/voiceid.py) --------------------------------------
    VOICE_SENTENCES = (
        "The quick brown fox jumps over the lazy dog by the river.",
        "Remind me to call the electrician tomorrow afternoon.",
        "I think the new design looks a lot better than the old one.",
        "Play something relaxing while I finish this chapter.",
    )

    def _intent_voice_enrol(self, _text: str) -> None:
        if self.voice_id is None:
            self.say("Voice recognition is turned off. Set enabled under voice_id in the config.")
            return
        self.voice_id.start_enrolment()
        lines = "\n".join(f"{n}. {s}" for n, s in enumerate(self.VOICE_SENTENCES, 1))
        self.say(f"Let's learn your voice. Say these four sentences, one at a time, in your normal voice:\n{lines}",
                 spoken="Okay, let's learn your voice. Read me the four sentences on screen, one at a time, "
                        "in your normal voice. No need to say my name.")

    def _intent_voice_forget(self, _text: str) -> None:
        if self.voice_id is None or not (self.voice_id.enrolled or self.voice_id.enrolling):
            self.say("I don't have your voice stored.")
            return
        self.voice_id.forget()
        self.say("Done. I've deleted your voiceprint, so I'll listen to any voice again.")

    def _intent_voice_report(self, _text: str) -> None:
        if self.voice_id is None:
            self.say("Voice recognition is turned off.")
            return
        lines = self.voice_id.report().split("\n")
        # The whole report on screen; aloud, the counts (or the only line there is).
        self.say("\n".join(lines), spoken=lines[1] if len(lines) > 1 else lines[0])

    def voice_progress(self, done: int, total: int) -> None:
        self.say(f"Got it. {total - done} to go." if total - done > 1 else "Got it. One more.")

    # -- talk modes (assistant/conversation.py) ---------------------------------------
    def _intent_talk_mode_on(self, text: str, topic: str = "") -> None:
        # There is no mode to enter: "let's chat" is just the first talk turn.
        self._talk(text, understanding.Judgement(understanding.TALK, "rule", topic=topic))

    def _intent_brainstorm_on(self, text: str, topic: str = "") -> None:
        self._talk(text, understanding.Judgement(understanding.TALK, "rule", style="brainstorm", topic=topic))

    def _intent_talk_mode_off(self, _text: str) -> None:
        if self.talk is not None and self.talk.kind == "brainstorm" and self._talk_turns >= 2:
            self._recap(end_after=True)   # leaving a brainstorm keeps what it made
        elif self.talk is not None:
            self._end_talk()
        else:
            self.say("Sure. What do you need?")

    def _intent_brainstorm_recap(self, text: str) -> None:
        if self.talk is None or self.talk.kind != "brainstorm":
            # "What have we got" outside a brainstorm is an ordinary question.
            self.dispatch(text, command=text)
            return
        self._recap(end_after=normalize(text).startswith(("wrap", "sum it up", "sum this up")))

    def _talk_backend(self):
        """A copy of the free model for the conversation: it keeps what was said so far,
        but changing its instructions can never touch a task running on the original."""
        backends = getattr(self.registry, "backends", {}) or {}
        for name in ("groq", "openrouter", "nvidia"):
            found = backends.get(name)
            if found is not None and found.is_available():
                return found.spawn()
        return self.registry.current

    def _start_talk(self, kind: str, topic: str = "") -> None:
        if self.talk is not None and self._talk_agent is not None:
            self._talk_agent.talk = ""
        self.talk = conversation.start(kind, topic)
        self._talk_turns = 0
        self._talk_agent = self._talk_backend()
        owner = self.profile.preferred_name if self.profile else ""
        if hasattr(self._talk_agent, "talk"):
            self._talk_agent.talk = self.talk.instructions(owner)
        self.plan_mode = False
        self.bus.publish("talk_mode", **self.talk.to_dict())
        if self.talk.lead:
            # "talk to me about anything": asking "what's on your mind?" hands it straight back.
            self._converse("you pick", prompt=conversation.LEAD_PROMPT, label="Picking a topic")
        else:
            self.say(conversation.opening(self.talk))

    def _end_talk(self, quiet: bool = False) -> None:
        if self._talk_agent is not None and hasattr(self._talk_agent, "talk"):
            self._talk_agent.talk = ""
        self.talk, self._talk_agent, self._talk_turns = None, None, 0
        if quiet:
            self.bus.log("the conversation went quiet")
        else:
            self.say("Sure.")

    # -- one conversation, no modes (assistant/understanding.py) -----------------------
    CONVERSING_SECONDS = 180
    # The owner speaking this soon after Nova finished is reacting to it ("you didn't
    # point it, you opened it"); that was dropped as "not for me" when the classifier
    # called it talk rather than a request.
    REACTION_SECONDS = 20

    def _voice_trusted(self) -> bool:
        """Is the voice itself proof that the owner is speaking? Then the wake word is optional."""
        vid = self.voice_id
        return bool(getattr(self.settings.assistant, "wake_word_optional", False) and vid is not None
                    and getattr(vid, "enrolled", False) and getattr(vid, "enforce", False))

    def _meant_for_me(self, text: str) -> tuple[bool, str]:
        """Owner speech without the wake word: a command, a clear request, or the next
        line of a conversation already going. Anything else is not for Nova.
        Returns (meant for Nova, the rule that decided), the rule for data/addressing.jsonl."""
        if self._conversing():
            return True, "conversation"
        if self._reacting():
            return True, "reacting to Nova"
        if self.automations and self.automations.match(text):
            return True, "automation phrase"
        if match_intent(text):
            return True, "intent"
        frame = self._frame_by_rules(normalise(text).cased)
        if frame is not None:
            action = self._catalogue().get(frame.action)
            # A call or a text is not evidence it was said to Nova: "tell rahul that I'm on
            # my way" is what someone on a call says.
            if action is not None and not action.risky and action.executor(frame.slots) != "agent":
                return True, "command frame"
        judgement = self._understand(text)
        self._prejudged = judgement
        if understanding.DIRECT in judgement.notes and self._side_talk.under_way():
            # "Are you coming?" in the middle of a phone call is for the caller.
            return False, "direct address during another conversation"
        meant = judgement.kind == understanding.ACT and judgement.source != "lean" and judgement.confidence >= 0.75
        rule = judgement.notes[0] if judgement.notes else f"{judgement.kind} ({judgement.source})"
        return meant, rule

    def _log_addressing(self, text: str, verdict: str, reason: str, rule: str = "") -> str:
        score = getattr(self.voice_id, "last_score", None)
        if score is not None and time.time() - getattr(self.voice_id, "last_at", 0.0) > 30:
            score = None   # a score from an earlier sentence says nothing about this one
        return self._addressing_log.record(text, verdict, reason, rule, score)

    # How long "that was for you" can bring back a sentence Nova did not take.
    REPLAY_SECONDS = 30

    def _intent_that_was_for_you(self, _text: str) -> None:
        kept, self._last_unaddressed = self._last_unaddressed, None
        if kept is None or time.time() - kept[1] > self.REPLAY_SECONDS:
            self.say("Sorry, I didn't catch anything to go back to. Say it again?")
            return
        said, _at, entry = kept
        self._addressing_log.replayed(entry)
        self.bus.log(f"replaying what was for me after all: {short(said, 60)}")
        self.handle(said, self._source, origin=self.reply_to, addressed_already=True)

    def _reacting(self) -> bool:
        """Did Nova just finish saying something? Then the owner is most likely answering it."""
        spoke = getattr(self.speaker, "last_active_at", 0.0) or 0.0
        return bool(spoke) and time.time() - spoke < self.REACTION_SECONDS

    def _conversing(self) -> bool:
        """Was the last thing a talk turn, recently? Then a fragment is a reply."""
        return time.time() - self._last_talk_at < self.CONVERSING_SECONDS

    def _understand(self, text: str) -> "understanding.Judgement":
        groq = getattr(getattr(self.settings, "agents", None), "groq", None)
        key = self._classifier_key()

        catalogue = self._catalogue() if self._frames_by_model() else None

        def ask(said: str, recent: list) -> "understanding.Judgement | None":
            timeout = float(getattr(groq, "timeout", 6) or 6) / 2
            if catalogue is not None:
                # One call for both questions: act or talk, and which command (commands/model.py).
                from .commands.model import parse_by_model

                reading = parse_by_model(said, recent, catalogue, api_key=key, model=getattr(groq, "model", ""),
                                         timeout=timeout)
                if reading is None or reading.kind == "unknown":
                    return None
                return understanding.Judgement(reading.kind, "model", confidence=reading.confidence,
                                               frame=reading.frame)
            return understanding.by_model(said, recent, api_key=key, model=getattr(groq, "model", ""),
                                          timeout=timeout)

        judgement = understanding.judge(text, list(self._recent), self._conversing(), ask if key else None)
        self.bus.log(f"understood as {judgement.kind} ({judgement.source})")
        return judgement

    def _talk(self, text: str, judgement: "understanding.Judgement") -> None:
        """One talk turn on the free model, in the conversation's current style."""
        style = judgement.style or (self.talk.kind if self.talk is not None else "chat")
        if self.talk is None or self.talk.kind != style:
            self._open_talk(style, judgement.topic)
        self._last_talk_at = time.time()
        self._talked_since_dispatch = True
        self._expect_reply()   # a conversation: the next sentence needs no wake word
        if self.talk.lead and self._talk_turns == 0:
            self._converse(text, prompt=conversation.LEAD_PROMPT, label="Picking a topic")
            return
        self._converse(text)

    def _open_talk(self, kind: str, topic: str = "") -> None:
        """The conversation's style and its free-model session. No mode, no opening line."""
        if self._talk_agent is not None and hasattr(self._talk_agent, "talk"):
            self._talk_agent.talk = ""
        self.talk = conversation.start(kind, topic)
        self._talk_turns = 0
        self._talk_agent = self._talk_backend()
        # It joins a thread already in progress: what was just said, whoever said it.
        recent = self._recent_exchange()
        if recent and hasattr(self._talk_agent, "carry"):
            self._talk_agent.carry(recent)
        owner = self.profile.preferred_name if self.profile else ""
        if hasattr(self._talk_agent, "talk"):
            self._talk_agent.talk = self.talk.instructions(owner)

    def _converse(self, text: str, prompt: str | None = None, label: str = "") -> str | None:
        """One turn of the conversation, on the talk agent, as a light task."""
        assert self.talk is not None
        self.talk.touch()
        agent = self._talk_agent or self.registry.current
        if not hasattr(agent, "talk"):
            # A CLI brain has no talk switch, so it is told the mode in words each turn.
            owner = self.profile.preferred_name if self.profile else ""
            prompt = f"{self.talk.instructions(owner)}\n\n{prompt or text}"
        if self.runner.active and any(t.backend is agent for t in self.runner.active):
            agent = agent.spawn()   # still answering the last turn: never share one history
            if hasattr(agent, "talk") and self._talk_agent is not None:
                agent.talk = self._talk_agent.talk
        task_label = label or short(text, 60)
        task_id = self.runner.start(agent, prompt or text, task_label, False, triage.LIGHT)
        if task_id is None:
            self.say("Give me a second, I'm still thinking about the last thing.")
            return None
        self._talk_turns += 1
        self._talk_tasks.add(task_id)
        self.task_labels[task_id] = task_label
        self.task_origins[task_id] = self.reply_to
        self.bus.publish("route", utterance=text, route="agent", name=self.talk.kind,
                         backend=agent.label, task=task_id)
        return task_id

    def _recap(self, end_after: bool) -> None:
        assert self.talk is not None
        task_id = self._converse("recap the brainstorm", prompt=conversation.RECAP, label="Brainstorm recap")
        if task_id:
            self._recaps[task_id] = (self.talk.topic or "brainstorm", end_after)

    def _intent_new_plan(self, _text: str, topic: str = "") -> None:
        self.plan.clear()
        self.plan_mode = True
        self.bus.publish("plan", **self.plan.to_dict())
        if topic:
            self.dispatch(f"Make a plan for: {topic}", label=f"plan: {short(topic, 50)}")
        else:
            self.say("Okay, planning mode. Describe what you want and I'll draft a plan without changing anything.")

    def _intent_clear_plan(self, _text: str) -> None:
        self.plan.clear()
        self.plan_mode = False
        self.bus.publish("plan", **self.plan.to_dict())
        self.say("Plan cleared.")

    def _intent_remove_step(self, _text: str, number: str) -> None:
        removed = self.plan.remove_step(int(number))
        if removed:
            self.bus.publish("plan", **self.plan.to_dict())
            self.say(f"Removed step {number}, {removed.text}.")
        else:
            self.say(f"There's no step {number}.")

    def _intent_move_step(self, _text: str, number: str, to: str = "", direction: str = "") -> None:
        position = int(number)
        count = len(self.plan.steps)
        target = {"up": position - 1, "down": position + 1, "first": 1, "to the top": 1,
                  "last": count, "to the end": count}.get(direction, int(to) if to else position)
        moved = self.plan.move_step(position, max(1, min(count, target)))
        if not moved:
            self.say(f"I couldn't move step {number} there.")
            return
        self.bus.publish("plan", **self.plan.to_dict())
        new_position = next(i for i, s in enumerate(self.plan.steps, 1) if s is moved)
        self.say(f"Moved {moved.text} to step {new_position}.")

    def _intent_read_plan(self, _text: str) -> None:
        self.bus.publish("plan", **self.plan.to_dict())  # also bring it back onto the canvas
        self.say(self.plan.to_speech())

    def _intent_execute_plan(self, text: str) -> None:
        unfinished = any(s.status != "done" for s in self.plan.steps)
        if self.plan.is_empty or not unfinished:
            self.dispatch(text)  # "go ahead" as a reply to whatever Claude just asked
            return
        self.plan_mode = False
        self.dispatch(self.plan.to_prompt(), label=self.plan.title or "the plan", executing_plan=True)

    def _intent_resume_queue(self, _text: str) -> None:
        if not self.waiting:
            self.say("Nothing is waiting.")
            return
        if not self._start_waiting():
            self.say(f"They'll start once {self.runner.active[0].label} is done." if self.runner.active
                     else "I couldn't start them.")

    def _intent_clear_queue(self, _text: str) -> None:
        count = len(self.waiting)
        self.waiting.clear()
        self.bus.publish("queue", items=[])
        self.say(f"Cleared {count} waiting request{'s' if count != 1 else ''}." if count else "Nothing was waiting.")

    @staticmethod
    def _window_name(which: str) -> str:
        which = (which or "").lower()
        if "monitor" in which:
            return "monitor"
        if "button" in which or "orb" in which:
            return "orb"
        return "panel"

    def _intent_window_show(self, _text: str, which: str = "") -> None:
        if self.windows is None or not self.windows(self._window_name(which), "show"):
            self.say("That window is part of widgets mode, which isn't on right now.")

    def _intent_window_hide(self, _text: str, which: str = "") -> None:
        if self.windows is None or not self.windows(self._window_name(which), "hide"):
            self.say("That window isn't open.")

    def _intent_laptop_health(self, _text: str) -> None:
        """Battery, load, memory and what's busy, from the kernel. No model, under a second."""
        if not sys.platform.startswith("linux"):
            self.dispatch(_text)
            return
        from .linux import system_status

        self.say(system_status.spoken(system_status.report()))

    def _intent_what_did_i_miss(self, _text: str) -> None:
        watcher = getattr(self, "notifications", None)
        if watcher is None:
            self.dispatch(_text)   # no local record: a brain can still look (Gmail, the phone)
            return
        self.say(watcher.spoken())

    def _intent_now_playing(self, _text: str) -> None:
        if not sys.platform.startswith("linux"):
            self.dispatch(_text)
            return
        from .linux import media

        found = media.now_playing()
        if not found:
            self.say("Nothing's playing right now.")
            return
        by = f" by {found['artist']}" if found.get("artist") else ""
        paused = " It's paused." if found.get("status") == "Paused" else ""
        self.say(f"That's {found['title']}{by}, on {found['player'].split('.')[0].title()}.{paused}")

    def _intent_status(self, _text: str) -> None:
        if self.runner.running:
            queued = f" {len(self.waiting)} more message{'s' if len(self.waiting) != 1 else ''} queued." if self.waiting else ""
            # The watcher names the command being run, which status_sentence could not:
            # it only had the category, so "running things" was the whole answer.
            live = self.watcher.spoken() if self.watcher is not None else self.runner.status_sentence()
            self.say(live + queued)
        else:
            steps = len(self.plan.steps)
            mode = " We're in planning mode." if self.plan_mode else ""
            plan = f" The plan has {steps} step{'s' if steps != 1 else ''}." if steps else ""
            # "Nothing's running" on its own is not much of an answer to "what are you
            # doing"; what just finished usually is.
            last = ""
            if self.watcher is not None:
                said = self.watcher.last_sentence()
                last = f" {said}" if said else ""
            self.say(f"Nothing's running, and I'm using {self.registry.current.label}."
                     f"{last}{plan}{mode}")

    def _intent_open_dashboard(self, _text: str) -> None:
        self.say("Opening the canvas." if self.show_canvas() else "The canvas is turned off in the config.")

    def _intent_hide_self(self, _text: str) -> None:
        hide = getattr(self, "hide_canvas", None)
        if hide is None or not hide():
            self.say("My window isn't open.")

    def _intent_new_session(self, _text: str) -> None:
        if self.runner.running:
            self.say("Wait for the current task to finish, or say cancel the task first.")
            return
        self.registry.current.reset_session()
        self.plan_mode = False
        self.say(f"Started a fresh {self.registry.current.label} conversation.")

    def _intent_list_automations(self, _text: str) -> None:
        macros = self.automations.macros if self.automations else []
        if not macros:
            self.say("There are no automations yet. Add TOML files to the automations folder.")
            return
        examples = "; ".join(re.sub(r"\{\w+\}", "something", m.phrases[0] if m.phrases else m.name) for m in macros[:5])
        self.say(f"You have {len(macros)} automations. You can say: {examples}.")

    def _intent_remember_automation(self, _text: str) -> None:
        if not self._last_command:
            self.say("I haven't finished a request yet that I can turn into an automation.")
            return
        # The user is asking explicitly, so proceed even without a [[TASK]] tag (Claude may
        # not have thought this one was repeatable); fall back to a slug of the request itself.
        task_type = self._last_task_type or re.sub(r"[^a-z0-9]+", "_", self._last_command.lower()).strip("_")[:40]
        self._queue_automation_write(task_type or "remembered_task", self._last_command)
        self.say("On it, saving that as an instant command.")

    # -- the phone (assistant/phone/bridge.py) -------------------------------------------
    def _phone_do(self, action: str, args: dict | None = None, confirmed: bool = False) -> None:
        """Ask the phone, off the work loop: a phone on a slow link must not hold up
        everything else Nova is doing. The answer goes back to whoever asked."""
        origin = self.reply_to

        def work() -> None:
            self.reply_to = origin
            try:
                result = self.phone.call(action, args, confirmed=confirmed)
            except PhoneError as exc:
                self.bus.log(f"[{origin}] phone {action} failed: {exc}", "warn")
                self.say(str(exc))
                return
            detail = " ".join(str(result.get("output", "")).split())[:160]
            self.bus.log(f"[{origin}] phone {action}: {detail or 'ok'}")
            self.say(self.phone.phrase(action, result))

        threading.Thread(target=work, name=f"phone-{action}", daemon=True).start()

    def _phone_ready(self) -> bool:
        if self.phone is not None and self.phone.configured:
            return True
        self.say("My phone bridge isn't set up yet. See phone slash README for the steps.")
        return False

    def _intent_phone_torch(self, _text: str, state: str = "", state2: str = "") -> None:
        if not self._phone_ready():
            return
        self._phone_do("torch_on" if (state or state2) == "on" else "torch_off")

    def _intent_identity(self, _text: str) -> None:
        """Answered here so no model ever gets the chance to introduce itself as itself.

        Every backend carries its own identity from training, and a system prompt only
        argues with that. A fixed question with a fixed answer belongs in an intent.
        """
        self.say(persona.about(_text, self._persona_name(), self._maker(), self._register()))

    def _intent_creator_claim(self, _text: str) -> None:
        """"I created you" / "am I your creator?": answered from the speaker's voice.

        Only speech at this machine can be a yes. Typed text and the phone carry no voice,
        and a copy of Nova without the creator's voiceprint has nothing to compare with
        (audio/voiceid.py: CreatorVoice). Fixed sentences, no model: persona/creator.py.
        """
        from .persona import creator

        name = getattr(self.settings.assistant, "creator", "")
        known = self.creator_voice is not None and self.creator_voice.known
        if not known:
            verdict = creator.NOWHERE
        elif self._source != "voice" or self.reply_to != "desktop":
            verdict = creator.UNHEARD
        else:
            # Three bands, because a short sentence is a weak sample: on 2026-11-13 the
            # creator's own accepted speech scored 0.50 or better 63% of the time, and
            # only 25% of the time under two seconds. At or above the creator's bar is a
            # yes; under the everyday bar is someone else; in between is "say more".
            score = self.creator_voice.recent_score(self.voice_id)
            everyday = float(getattr(self.voice_id, "threshold", 0.4) or 0.4)
            verdict = (creator.UNHEARD if score is None else
                       creator.YES if score >= self.creator_voice.threshold else
                       creator.NO if score < everyday else creator.UNSURE)
            self.bus.log(f"creator claim: {verdict} (voice {score if score is None else round(score, 2)})")
            self.say(creator.answer(verdict, name))
            return
        self.bus.log(f"creator claim: {verdict}")
        self.say(creator.answer(verdict, name))

    def _persona_name(self) -> str:
        return getattr(self.settings.assistant, "name", "Nova")

    def _maker(self) -> str:
        return getattr(self.settings.assistant, "maker", "")

    def _register(self) -> str:
        """Who is being spoken to. Only the formality changes, never the character."""
        return persona.CUSTOMER if self.reply_to == "customer" else persona.OWNER

    def _intent_phone_find(self, _text: str) -> None:
        """Lost in the room: the phone says where it is, which beats a ringtone."""
        if self._phone_ready():
            self._phone_do("find_phone")

    def _intent_phone_battery(self, _text: str) -> None:
        if self._phone_ready():
            self._phone_do("battery")

    def _intent_phone_buzz(self, _text: str) -> None:
        """"Buzz my phone" asks for a buzz. Finding it is a different request."""
        if self._phone_ready():
            self._phone_do("vibrate")

    def _intent_phone_open(self, _text: str, target: str = "") -> None:
        if self._phone_ready():
            self._phone_do("open", {"target": target.strip()})

    def _intent_phone_notify(self, _text: str, body: str = "") -> None:
        if self._phone_ready():
            self._phone_do("notify", {"title": "Nova", "text": body.strip()})

    def _intent_phone_status(self, _text: str) -> None:
        if not self._phone_ready():
            return

        def work() -> None:
            self.say("Your phone is there." if self.phone.reachable()
                     else "I can't reach your phone. Is Tailscale on and the bridge running?")

        threading.Thread(target=work, name="phone-status", daemon=True).start()

    def _intent_phone_sms(self, _text: str, number: str = "", body: str = "") -> None:
        """Sending a message is the one thing here that cannot be taken back, so it is
        always asked about first — on the device the request came from."""
        if not self._phone_ready():
            return
        number, body = number.strip(), body.strip() or self._last_sms_body
        if not body:
            self._pending_sms_number = number
            self.awaiting_reply = True
            self.say("What should the message say?")
            return
        self._last_sms_body = body
        if not getattr(self.settings, "phone", None) or getattr(self.settings.phone, "confirm_destructive", True):
            self._pending_phone = ("sms_send", {"number": number, "text": body}, f"text {number}")
            self.say(f"Send \"{body}\" to {number}?")
            return
        self._phone_do("sms_send", {"number": number, "text": body}, confirmed=True)

    def _phone_may_read(self, action: str) -> bool:
        """Reading anything off the phone is gated by the Phone section of the profile."""
        data = self.profile.get() if self.profile else None
        if phone_bridge.sensing_allowed(data, action):
            return True
        self.say("Reading that from your phone is switched off in your profile, under Phone.")
        return False

    def _phone_lookup(self, name: str, then) -> None:
        """Resolve a contact name to a number, off the work loop, then hand it on."""
        origin = self.reply_to

        def work() -> None:
            self.reply_to = origin
            try:
                # The phone filters by name where it can, so the reply is a few
                # lines rather than the whole address book (older bridges ignore it).
                result = self.phone.call("contacts", {"match": name})
            except PhoneError as exc:
                self.say(str(exc))
                return
            matched, number = phone_bridge.find_number(result.get("output", ""), name)
            if not number:
                self.say(f"I couldn't find exactly one {name} in your contacts. Give me the number instead.")
                return
            then(matched, number)

        threading.Thread(target=work, name="phone-contacts", daemon=True).start()

    def _intent_phone_call_name(self, _text: str, name: str = "") -> None:
        if not self._phone_ready() or not self._phone_may_read("contacts"):
            return

        def ask(matched: str, number: str) -> None:
            self._pending_phone = ("call_dial", {"number": number}, f"call {matched}")
            self.say(f"Call {matched} on {number}?")

        self._phone_lookup(name.strip(), ask)

    def _intent_phone_sms_name(self, _text: str, name: str = "", body: str = "") -> None:
        if not self._phone_ready() or not self._phone_may_read("contacts"):
            return

        def ask(matched: str, number: str) -> None:
            self._pending_phone = ("sms_send", {"number": number, "text": body.strip()},
                                   f"text {matched}")
            self.say(f"Send \"{body.strip()}\" to {matched} on {number}?")

        self._phone_lookup(name.strip(), ask)

    def _intent_phone_call(self, _text: str, number: str = "") -> None:
        """Dialling is louder than a text and just as final: same confirmation, asked
        wherever the request came from."""
        if not self._phone_ready():
            return
        number = number.strip()
        if getattr(self.settings, "phone", None) and not getattr(self.settings.phone, "confirm_destructive", True):
            self._phone_do("call_dial", {"number": number}, confirmed=True)
            return
        self._pending_phone = ("call_dial", {"number": number}, f"call {number}")
        self.say(f"Call {number}?")

    # -- what the agent hands back (AGENTS.md section 12) ---------------------------------
    def _run_phone_markers(self, actions: list[tuple[str, dict]]) -> None:
        """Do the harmless ones now; queue anything that needs a yes.

        This is the same path a spoken command takes -- same profile gate, same
        confirmation -- so an unrecognised phrasing costs a second, not a rebuild.
        """
        if not self._phone_ready():
            return
        for action, args in actions:
            if action in phone_bridge.SENSING:
                # A read: the profile already decides, and nothing leaves the phone.
                if self._phone_may_read(action):
                    self._phone_do(action, args)
            elif action in phone_bridge.MARKER_DIRECT:
                self._phone_do(action, args)
            else:
                # Everything else asks. A marker is text Nova found, not a thing you said.
                self._phone_queue.append((action, args))
        self._ask_next_phone()

    def _ask_next_phone(self) -> None:
        """Ask about the next queued action, resolving a name to a number first."""
        if self._pending_phone or not self._phone_queue:
            return
        action, args = self._phone_queue.pop(0)
        number = str(args.get("number", "")).strip()
        name = str(args.get("name", "")).strip()
        body = str(args.get("text", "")).strip()

        if action not in ("sms_send", "call_dial"):
            # Opening a URL, writing the clipboard, changing the volume: say what it is
            # and wait, because this may have come from a message somebody else wrote.
            detail = ", ".join(f"{key}={value}" for key, value in sorted(args.items()))
            described = f"{action.replace('_', ' ')}{' (' + detail + ')' if detail else ''}"
            self._pending_phone = (action, args, described)
            self.say(f"May I {described} on your phone?", spoken=f"May I {action.replace('_', ' ')} on your phone?")
            return

        def ask(who: str, dial: str) -> None:
            if action == "sms_send":
                self._pending_phone = ("sms_send", {"number": dial, "text": body}, f"text {who}")
                self.say(f'Send "{body}" to {who} on {dial}?')
            else:
                self._pending_phone = ("call_dial", {"number": dial}, f"call {who}")
                self.say(f"Call {who} on {dial}?")

        if number:
            ask(number, number)
        elif name and self._phone_may_read("contacts"):
            self._phone_lookup(name, ask)   # its thread calls ask() when it has a number
        else:
            self.say(f"I need a number for {name or 'that'}.")
            self._ask_next_phone()

    def _ask_system(self, action: str, args: list[str]) -> None:
        """An agent wants something done as root. Say exactly what, and wait for a yes."""
        from . import permissions
        from .linux import root as system_root

        if permissions.state("system_admin") == "off":
            self.say("That needs administrator rights, and system admin is switched off in my permissions.")
            return
        self._pending_system = (action, args)
        self.awaiting_reply = True
        what = system_root.describe(action, args)
        what = what[:1].lower() + what[1:]
        self.say(f"May I {what}? It needs administrator rights, so your password will be asked on screen.",
                 spoken="May I " + re.sub(r"\s*\([^)]*\)", "", what) + "?")

    def _run_system(self, action: str, args: list[str]) -> None:
        from .linux import root as system_root

        def work() -> None:
            ok, message = system_root.run(action, args)
            self.bus.log(f"system task {action} {' '.join(args)}: {'ok' if ok else message}",
                         "info" if ok else "warn")
            self.say(message if not ok else (message if action in system_root.READ_ONLY
                                             else f"Done: {system_root.describe(action, args)}."))

        self.say("Asking for your password now.")
        threading.Thread(target=work, name="system-task", daemon=True).start()

    def _resolve_pending_phone(self, yes: bool) -> None:
        action, args, description = self._pending_phone
        self._pending_phone = None
        if yes:
            self._phone_do(action, args, confirmed=True)
        else:
            self.say(f"Okay, I won't {description}.")
        self._ask_next_phone()   # "text Aadidev and Anant" is two questions, not one

    def _open_reader(self, text: str) -> bool:
        """Put a long answer in the always-on-top window. True when it went there.

        Publishing is all this does: the window itself is opened by the shell, which is
        the only part of the app allowed to touch a window. When the reader is disabled
        the answer is still shown in full on the canvas, exactly as before.
        """
        settings = getattr(self.settings, "reader", None)
        if settings is None or not getattr(settings, "enabled", True):
            return False
        if not reader.is_document(text, settings.strong_chars, settings.min_chars,
                                  settings.long_chars, settings.unspeakable_chars):
            return False
        self.bus.publish("document", title=reader.title_of(text, self._persona_name()),
                         markdown=text, auto_open=bool(getattr(settings, "auto_open", True)))
        return True

    def _intent_show_reader(self, _text: str) -> None:
        """"Show me that" / "open the reader": re-open the window on the last document."""
        self.bus.publish("reader", action="show")
        self.say("On screen.")

    def _intent_hide_reader(self, _text: str) -> None:
        self.bus.publish("reader", action="hide")
        self.say("Closed it.")

    # -- reviewing what Nova wrote for itself (automation/staging.py) ------------------
    def _on_secret(self, secret, text: str, source: str) -> None:
        """Shown and remembered with the key blanked; offered a place in .env; sent nowhere."""
        shown = secrets_guard.scrub(text)
        self.bus.publish("transcript", role="user", text=shown, source=source)
        self._recent.append(("You", shown[:300]))
        self.bus.log("a secret was given: kept out of the transcript, the history and every brain")
        if not secret.env_name:
            self.say("That looks like a key or password, so I haven't sent it anywhere or kept it. "
                     "If a job needs it, put it in the .env file and ask me again.")
            return
        value, name, service = secret.value, secret.env_name, secret.service

        def on_answer(yes: bool) -> str:
            if not yes:
                return "Okay, I've dropped it."
            try:
                secrets_guard.save_to_env(self._env_file(), name, value)
            except (OSError, ValueError) as error:
                return f"I couldn't save it: {error}."
            return f"Saved as {name} in the .env file. Ask me again for what needed it."

        self._pending_offer = ("", on_answer)
        self.say(f"That's a {service} key. I haven't sent it anywhere. Save it in the .env file as {name}?")

    def _env_file(self) -> Path:
        from .paths import APP_DIR

        return APP_DIR / ".env"

    AGENT_ANSWER_SECONDS = 120
    AGENT_ANSWER_WORDS = 8
    # Said right after a question, these still mean themselves: "pause", "stop", "louder".
    _STILL_COMMANDS = ("stop", "cancel", "pause", "resume", "volume", "mute", "skip", "next", "previous",
                       "media", "status", "repeat")

    def _answer_to_agent(self, text: str, request: str, question: str, at: float, brain: str | None = None) -> bool:
        """A short reply soon after a brain's question goes back to it, with the request."""
        if time.time() - at > self.AGENT_ANSWER_SECONDS or len(text.split()) > self.AGENT_ANSWER_WORDS:
            return False
        said = normalise(text, self.settings.assistant.wake_word,
                         getattr(self.settings.assistant, "wake_aliases", ())).cased
        if re.match(r"^(?:never\s*mind|forget\s+(?:it|that)|leave\s+it|cancel(?:\s+that)?|nothing)[.!]*$", said, re.I):
            self.say(random.choice(["Okay, leaving it.", "Alright, never mind."]))
            return True
        intent = match_intent(said)
        if intent is not None and any(word in intent.name for word in self._STILL_COMMANDS):
            return False
        frame = self._frame_by_rules(said)
        if frame is not None and frame.action.startswith(("media.", "nova.", "apps.close", "apps.minimise")):
            return False
        self.bus.log(f"answer to the question '{short(question, 60)}'")
        self.dispatch(f"Your earlier request was: {request}\nYou asked: {question}\nMy answer: {text}\n"
                      f"Now do the request with that answer; don't ask again.",
                      command=request, label=short(f"{request} — {text}", 60), brain=brain)
        return True

    def _unseen_since_last_turn(self, text: str) -> str:
        """The lines said since the last agent turn began, when at least one of them is an
        answer no agent gave (an instant command, an automation, a ring on the screen).
        Cleared each time, so each turn hears about them once."""
        lines = list(self._unseen)
        self._unseen.clear()
        if lines and lines[-1] == ("You", text[:300]):
            lines = lines[:-1]                     # the request itself is said below
        if not any(who == "Nova" for who, _ in lines):
            return ""
        return "\n".join(f"{who}: {what}" for who, what in lines[-6:])

    def _recent_exchange(self, turns: int = 4) -> str:
        """The last few things said, for a session that is about to start from nothing."""
        lines = [f"{who}: {what}" for who, what in list(self._recent)[-turns * 2:]]
        return "\n".join(lines)

    def _staging_folder(self):
        """Where proposals wait, or None when automations are off."""
        if self.automations is None:
            return None
        return getattr(self.automations, "folder", None)

    def _intent_pending_automations(self, _text: str) -> None:
        folder = self._staging_folder()
        if folder is None:
            self.say("Automations are turned off in the config.")
            return
        from .automation import staging

        said = staging.spoken(folder, match_intent)
        self.say(said or "Nothing is waiting. I only propose an automation after a "
                         "request has come up a few times.")

    def _intent_approve_automation(self, _text: str) -> None:
        """Put a proposal into service. It does not run until this happens."""
        folder = self._staging_folder()
        if folder is None:
            self.say("Automations are turned off in the config.")
            return
        from .automation import staging

        _ok, said = staging.approve(folder, matches_intent=match_intent)
        self.say(said)

    def _intent_reject_automation(self, _text: str) -> None:
        folder = self._staging_folder()
        if folder is None:
            self.say("Automations are turned off in the config.")
            return
        from .automation import staging

        _ok, said = staging.reject(folder)
        self.say(said)

    # -- AfterThought (assistant/afterthought) --------------------------------------------
    def _memory(self) -> Any:
        if self.afterthought is None:
            self.say("AfterThought is turned off in the config.")
        return self.afterthought

    def _intent_memory_remember(self, _text: str, note: str = "", note2: str = "") -> None:
        if self._memory():
            self.say(self.afterthought.remember_now(note or note2))

    def _intent_memory_recall(self, _text: str, query: str = "") -> None:
        if self._memory():
            self.say(self.afterthought.spoken_recall(query))

    def _intent_memory_accept(self, _text: str) -> None:
        if self._memory():
            self._pending_offer = None
            self.say(self.afterthought.answer(True))

    def _intent_memory_dismiss(self, _text: str) -> None:
        if self._memory():
            self._pending_offer = None
            self.say(self.afterthought.answer(False))

    def _intent_memory_forget(self, _text: str) -> None:
        if self._memory():
            self._pending_offer = None
            self.say(self.afterthought.forget())

    def _intent_memory_watch(self, _text: str, app: str = "") -> None:
        if self._memory():
            name = self.afterthought.set_consent(app, True)
            self.say(f"Okay, I'll remember what you do in {name}. Private windows and passwords stay out.")

    def _intent_memory_unwatch(self, _text: str, app: str = "", app2: str = "") -> None:
        if self._memory():
            name = self.afterthought.set_consent(app or app2, False)
            self.say(f"Stopped. Nothing more from {name}.")

    def _intent_memory_pause(self, _text: str, span: str = "") -> None:
        if not self._memory():
            return
        span = (span or "an hour").lower()
        seconds = 86400.0 if span in ("the day", "today") else 3600.0
        match = re.search(r"(\d+)\s*(hour|min)", span)
        if match:
            seconds = int(match.group(1)) * (3600 if match.group(2) == "hour" else 60)
        self.afterthought.pause(seconds)
        self.say(f"Suggestions paused for {span}. I'm still remembering, just quietly.")

    def _intent_memory_resume(self, _text: str) -> None:
        if self._memory():
            self.afterthought.resume()
            self.say("Suggestions are back on.")

    def _intent_memory_status(self, _text: str) -> None:
        if self._memory():
            self.say(self.afterthought.spoken_status())

    def _intent_schedule_list(self, _text: str, day: str = "") -> None:
        if self.schedule is None:
            self.say("The schedule is turned off in the config.")
            return
        from .schedule import parse_day

        try:
            when = parse_day(day or "today")
        except ValueError:
            when = parse_day("today")
        self.say(self.schedule.spoken(when))

    def _intent_goals_list(self, _text: str) -> None:
        if self.goals is None:
            self.say("Standing goals are turned off in the config.")
            return
        self.say(self.goals.spoken())

    def _intent_goal_add(self, _text: str, cadence: str = "", what: str = "",
                         cadence2: str = "", what2: str = "") -> None:
        """"Every morning, tell me what changed in my repos." -- stored as a request in
        your words, fired on its own schedule, and run through the ordinary pipeline."""
        if self.goals is None:
            self.say("Standing goals are turned off in the config.")
            return
        spoken, what = (cadence or cadence2).lower(), (what or what2).strip()
        every = {"hour": "hourly", "week": "weekly", "monday": "weekly"}.get(spoken, "daily")
        goal = self.goals.add(what, every, next_due=_next_due(spoken))
        if goal is None:
            self.say("I didn't catch what you want me to do.")
            return
        when = {"hourly": "every hour", "weekly": "once a week"}.get(every, "every morning"
                if spoken in ("morning", "monday") else "every day")
        self.say(f"Right. {when}, I'll {what}. Say what are your standing goals to hear them back.")

    # -- acting first (assistant/proactive) ------------------------------------------------
    def _proactive_off(self) -> bool:
        if self.proactive is None:
            self.say("Working on projects by myself is turned off in the config.")
        return self.proactive is None

    def _intent_work_brief(self, _text: str) -> None:
        if not self._proactive_off():
            self.speaker.say("Let me look.")
            threading.Thread(target=self._brief, name="work-brief", daemon=True).start()

    def _brief(self) -> None:
        try:
            self.proactive.brief_now()
        except Exception as error:
            self.bus.log(f"brief failed: {error}", "warn")
            self.announce("I couldn't put the brief together. The log says why.")

    def _intent_objective_add(self, _text: str, what: str = "") -> None:
        if self._proactive_off():
            return
        goal = self.proactive.take_on(what)
        if goal is None:
            self.say("I didn't catch what you want done.")
            return
        place = f" in {goal['project'].replace('_', ' ')}" if goal["project"] else ""
        self.say(f"Taken on{place}. I'll research and draft by myself, and ask before I change anything.")

    def _intent_objectives_list(self, _text: str) -> None:
        if not self._proactive_off():
            self.say(self.proactive.goals.spoken())

    def _intent_objective_stop(self, _text: str, what: str = "", finished: str = "") -> None:
        if self._proactive_off():
            return
        goal = self.proactive.finish(finished) if finished else self.proactive.drop(what)
        self.say((f"Marked done: {goal['title']}." if finished else f"Stopped working on {goal['title']}.")
                 if goal else "I don't have a long-term goal like that.")

    def _intent_recap(self, _text: str, when: str = "") -> None:
        if self.history is None:
            self.say("The work history is turned off in the config.")
            return
        from .history import recap

        self.say(recap(self.history, when))

    def _intent_news_briefing(self, _text: str, topic: str = "") -> None:
        """Headlines straight from the news feeds: instant, and no agent turn.
        The rest of the briefing (weather, markets, written summaries) still goes
        through the agent, which is what the canvas's refresh button asks for."""
        from .ambient import news

        settings = self.settings.ambient
        topics = [topic] if topic else list(settings.topics)
        headlines, read = news.fetch(settings.headlines, topics, strict=bool(topic))
        if not headlines and topic:
            headlines, read = news.fetch(settings.headlines, [])
            if headlines:
                self.say(f"Nothing on {topic} in the feeds right now, so here's the top news. "
                         + news.to_speech(headlines))
                self._write_briefing(settings, headlines, read)
                return
        self.say(news.to_speech(headlines))
        if headlines:
            self._write_briefing(settings, headlines, read)

    def _intent_open_news(self, _text: str, topic: str = "", topic2: str = "", topic3: str = "",
                          topic4: str = "") -> None:
        """News in Chrome without a question: a named topic is a Google News search, no
        topic is the owner's usual news site (`[commands.sites] news`)."""
        import urllib.parse

        topic = re.sub(r"\b(?:the|some|latest|current|today'?s|recent|one)\b", " ",
                       (topic or topic2 or topic3 or topic4)).strip(" .")
        topic = re.sub(r"\s+", " ", topic)
        if topic:
            url = "https://news.google.com/search?q=" + urllib.parse.quote(topic) + "&hl=en-IN&gl=IN&ceid=IN:en"
        else:
            url = self.command_sites().get("news") or "https://news.google.com/?hl=en-IN&gl=IN&ceid=IN:en"
        if not self.frames._open_url(url):
            self.say("I couldn't open the browser.")
            return
        self.say(f"Opening {topic} news in Chrome." if topic else "Opening the news in Chrome.")

    def _write_briefing(self, settings, headlines: list, read: list) -> None:
        import os
        from pathlib import Path

        from .ambient import news

        cache = Path(os.path.expandvars(settings.cache_path)).expanduser()
        path = cache if cache.is_absolute() else self.settings.base_dir / cache
        try:
            news.write_cache(path, headlines, read)
        except OSError as exc:
            self.bus.log(f"[news] couldn't write the briefing cache: {exc}", level="warn")

    def _intent_time(self, _text: str) -> None:
        self.say(time.strftime("It's %I:%M %p.").replace(" 0", " "))

    def _intent_date(self, _text: str) -> None:
        """The date, locally. A clock and a calendar are the two things a model cannot
        know and this machine always can."""
        stamp = time.strftime("It's %A the %d of %B.").replace(" 0", " ")
        self.say(stamp)


def spoken_label(label: str) -> str:
    """How to refer to a running task out loud.

    The label is the request truncated to sixty characters, which is right for the
    canvas and unreadable in speech: every turn of one session began "Starting that
    alongside compile a list of all potential customers that can possibly...". A long
    or truncated label is referred to rather than read, since the canvas is already
    showing the whole thing.
    """
    title = titles.short_title(label, max_words=4)
    if not title or len(title) > 30 or title.endswith("\u2026"):
        return "the job already running"
    return title[:1].lower() + title[1:]


def full_reply(text: str) -> str:
    """The agent's reply exactly as it wrote it, for the canvas and the history. Nothing is
    cut or stripped here: only speech is shortened (`spoken_reply`)."""
    return text.strip()


def spoken_reply(text: str, max_sentences: int = MAX_SPOKEN_SENTENCES,
                 max_chars: int = 450, whole_chars: int = SPOKEN_WHOLE_CHARS) -> str:
    """The reply as it should be spoken. `full_reply` is what the canvas shows.

    A reply that fits `whole_chars` (about 80 seconds) is spoken whole, summaries and
    news included, whatever the profile's reply length. The
    sentence cap used to apply to everything: a 527-character news summary lost its
    middle sentence -- "Chronic pain, stress, smoking and a bad diet all make it worse"
    -- and what was left ran "Pain is your body's alarm system. It also covers...",
    with "also" pointing at the sentence that was gone. Cutting a reply that short
    saved eight seconds and cost the sense.

    Only a reply too long to listen to is shortened. Then the opening and the closing
    sentence are kept (the end is where a conclusion, an offer or a question lives; see
    tests/test_spoken_reply.py) and the gap is said out loud rather than spliced over.
    """
    text = re.sub(r"```.*?```", " ", strip_markup(text), flags=re.S)
    text = without_choices(text)  # a question's options are on the screen
    text = for_the_ear(text)      # no commands, paths, links or raw output read aloud (speakable.py)
    text = re.sub(r"[*`#]+", "", text)
    lines = [ln.strip(" -*#>") for ln in text.splitlines() if ln.strip()]
    whole = " ".join(lines).strip()
    sentences = [s for s in (part.strip() for part in _SENTENCE_END.split(whole)) if s]
    if not sentences:
        return ""
    if len(whole) <= whole_chars:
        return whole

    kept = sentences if len(sentences) <= max_sentences else (
        sentences[:max(1, max_sentences - 1)] + [sentences[-1]])
    # Fit the character budget by dropping whole sentences from the middle rather than
    # cutting a word in half, and never the first or the last.
    while len(" ".join(kept)) + len(SKIPPED_NOTE) + 1 > max_chars and len(kept) > 2:
        del kept[1]
    if len(kept) < len(sentences) and len(kept) >= 2:
        # Said where the gap is, so a closing question is still the last thing heard
        # (that is what opens the microphone for the answer).
        kept = kept[:-1] + [SKIPPED_NOTE, kept[-1]]
    spoken = " ".join(kept).strip()
    if len(spoken) <= max_chars:
        return spoken
    # One enormous sentence, so there is nothing left to drop.
    return spoken[:max_chars - 3].rsplit(" ", 1)[0] + "..."


def _next_due(spoken: str) -> float:
    """When a spoken cadence should first fire. "Morning" means tomorrow morning, not now."""
    import time as _time

    hours = {"morning": 8, "evening": 19, "night": 21}
    if spoken not in hours:
        return _time.time()
    local = _time.localtime()
    due = _time.mktime((local.tm_year, local.tm_mon, local.tm_mday, hours[spoken], 0, 0, 0, 0, -1))
    return due if due > _time.time() else due + 86400
