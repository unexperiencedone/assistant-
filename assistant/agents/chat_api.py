"""Chat-API backends: a chat model as the brain, Nova's tools as its hands.

A provider here supplies only a model behind an OpenAI-compatible chat API, so
this agent supplies the loop: the model answers or asks for tool calls, Nova runs
them and feeds the results back, until the model replies with text. Anything
needing a terminal, file edits or multi-step coding goes to Claude Code through
the delegate_to_claude tool instead of being reinvented here.

Two providers, same loop:

- **Groq** (`groq`) runs open models on its own hardware and is very fast; free
  tier, key in `GROQ_API_KEY`. Llama 3.3 70B is the default and supports tool
  calling, which is what makes the tools usable.
- **OpenRouter** (`openrouter`) routes to many models; `openrouter/free` takes
  whatever free model is up, key in `OPENROUTER_API_KEY`.
- **NVIDIA** (`nvidia`) runs Nemotron on NVIDIA's own endpoints, key in
  `NVIDIA_API_KEY`. It has the budget to research a topic itself and write the report
  (RESEARCH_RULE), where the other two hand that job to an agent.

Whichever model you pick must support tool calling, or it can only talk.

No new dependency: the API is plain HTTPS over urllib.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Iterable

from ..research import reply_of
from ..understanding import GOAL_NOTE
from ..config import ChatAgentSettings
from . import keypool
from . import tools as tool_registry
from .garble import garbled
from .stall import StallWatch

log = logging.getLogger("nova.agents.chat")

# model -> until when it is skipped. Module-level so every twin of a brain (the front
# door, parallel tasks, the research pipeline) sees a broken model at once.
_DEGRADED: dict[str, float] = {}
from .base import AgentBackend, AgentEvent, AgentResult, short

USER_AGENT = "Nova-voice-assistant/1.0"
# With every key in the pool rate limited, a wait this short is better than handing
# the job to Claude; anything longer escalates as before.
# Groq's free tier counts tokens per minute, so a refused key is free again within a
# minute. Waiting up to this long is cheaper than escalating, and no slower: a Claude
# handover took 12 to 76 seconds on the night this was measured.
MAX_KEY_WAIT = 30.0
SYSTEM_PROMPT = """{persona}

You are {name}, a voice assistant on the user's {pc}. The user speaks; your reply is read aloud.

- Reply in one to three short spoken sentences. No markdown, lists, code or long file paths.
- Write for the ear: commas where a person would pause, a full stop at the end of every sentence, and symbols as words ("50 percent", "and").
- {delivery}
- Act with your tools instead of explaining what could be done. Never claim you did something a tool didn't do.
- When you ask something, say only the question. Never add "yes or no" and never list the options in the sentence: ask_user shows them on the screen.
- Chat, questions and quick reasoning: just answer, no tools.
- Opening apps or files, clicking inside apps, saved automations, Word documents: use the matching tool.
- Transcripts can contain misheard words ("cloud" for Claude). Interpret them sensibly.
- If a tool reports an error, say what failed in one sentence; don't retry the same call twice.
- These are the only tools you have: {tools}. Never call anything else; if a job needs something that isn't there, say so in one sentence.{delegate}{skills}"""

# Only the names, never the descriptions: all of them together cost about fifty tokens,
# while the descriptions would cost more every single turn than loading one costs once.
SKILLS_RULE = ("\n- Skills you can load with read_skill, each a document on how to do one kind of job well: "
               "{names}. When a skill's name covers the subject you were asked about, read it before "
               "answering, even if you think you already know -- this overrides the rule about answering "
               "questions without tools, because the skill is more specific and more current than you are. "
               "Call list_skills if the names alone don't say which fits.")

DELEGATE_RULE = (
    "\n- Anything you need to look up, including news, prices and current events: search the web yourself "
    "with web_search, and read_page only if the snippets weren't enough. Do not delegate a lookup."
    "\n- Reading around a subject, gathering material from several pages, scraping a site, comparing "
    "options, or thinking through how something might work: call delegate_to_agy. Research and writing "
    "prose is what it is for, and it is the cheaper of the two agents."
    "\n- Coding, editing or creating files, running commands, git, or a job that needs several careful steps: "
    "call delegate_to_claude with the whole request. Then tell the user what it did. It is the slowest and "
    "costliest thing you can do, so it is the last resort -- your own tools first, then agy for reading and "
    "writing, and Claude only for work on the machine itself."
    "\n- If a tool fails in a way that leaves you unable to finish at all, hand the whole request to "
    "delegate_to_claude rather than reporting a dead end. Only say you couldn't do it when the reason is "
    "something the user can fix in a word, like a name you need them to confirm.")

# The research half of DELEGATE_RULE, for a brain with the context to do it itself.
# Groq's 8,000-token minute can't hold five read pages and a report, so it hands
# research to agy; a long-context brain doing it in place is cheaper and faster.
RESEARCH_RULE = (
    "\n- Anything you need to look up, including news, prices and current events: search the web yourself "
    "with web_search, and read_page only if the snippets weren't enough."
    "\n- Researching a topic, investigating a site, comparing options, or compiling a report: call "
    "research_report with the user's whole request. It runs the checked research steps itself (plan, "
    "sources, notes, draft, fact check) and saves the report. Don't research by hand first. Then tell the "
    "user in one or two sentences what it says, without file paths."
    "\n- write_report only saves a report whose content you were given; it is not for research."
    "\n- Coding, editing or creating files, running commands, git, or a job that needs several careful "
    "steps on the machine itself: call delegate_to_claude with the whole request, then tell the user what "
    "it did. It is the slowest and costliest thing you can do, so it is the last resort."
    "\n- If a tool fails in a way that leaves you unable to finish at all, hand the whole request to "
    "delegate_to_claude rather than reporting a dead end.")

# With a terminal (assistant/driver), work on the machine is the brain's own job; Claude is
# kept for code and for what the terminal could not finish (roadmap J3).
TERMINAL_RULE = (
    "\n- A tool that does the job comes before run_command: open_item opens any app, file or folder (by name "
    "or full path; never xdg-open), find_items finds files and folders, browse_open opens a web page or a "
    "local file in Chrome. One answer from a tool is the answer; don't redo it with a command."
    "\n- A detail with an obvious default is not a question: \"open the news\" opens the owner's usual news "
    "site or a Google News search for the topic, \"in the browser\" means Chrome. Do it and say which you "
    "used; ask only when no choice is sensible."
    "\n- Looking for something of the owner's: find_items first, then at most two bounded `find` commands "
    "(a named folder, -maxdepth 3). Not found: say so and ask where it is, never sweep the whole disk. Never run "
    "the same command again with only a number or path changed; write one command that covers them all."
    "\n- Anything on this machine that no specific tool covers (media, volume, settings, network, apps, "
    "windows, files, services, a config value, git status): do it yourself with run_command, one command "
    "at a time, reading each result, and check that it worked before you say so. It is fast and free. "
    "If the owner says no to a command, don't retry it; say what you didn't do."
    "\n- When run_command finished a general, repeatable kind of request (not a one-off, not small talk), end "
    "your reply with a hidden tag on its own line: [[TASK: task_type]], a short snake_case name for the kind "
    "of request (\"set_volume\", \"wifi_status\"), not its details. It is stripped before anything is said; "
    "once a kind repeats, the commands that worked become an instant automation.")


def with_terminal(rule: str) -> str:
    """The delegate rule for a brain that has run_command: commands are no longer Claude's."""
    return TERMINAL_RULE + rule.replace("Coding, editing or creating files, running commands, git, or a job "
                                        "that needs several careful steps", "Writing or changing code, or a "
                                        "job run_command could not finish").replace(
        "Coding, editing or creating files, running commands, git, or a job that needs several careful "
        "steps on the machine itself", "Writing or changing code, or a job run_command could not finish")


from ..automation.report import STANDARD as REPORT_STANDARD  # noqa: E402  (shared with the research pipeline)


# A reply that says the job went to Claude, written by a model that never called the
# tool. Small models do this readily: describing the handover reads, to them, like
# performing it. Caught rather than trusted, because "I've passed that to Claude" when
# nothing was passed is the one failure the user cannot detect for themselves.
CLAIMED_HANDOVER = re.compile(
    r"\b(?:handed|handing|passed|passing|sent|sending|forwarded|delegated|delegating)\b[^.]{0,40}\bclaude\b"
    r"|\bclaude\s+(?:will|is going to|is now|has been asked|should)\b"
    r"|\bI(?:'| a|’)?(?:ll|m going to| will)\s+(?:have|get|ask|hand)\s+[^.]{0,20}claude\b"
    r"|\basked\s+claude\s+to\b",
    re.IGNORECASE,
)

ESCALATION_NOTE = (
    "Nova's fast model was asked this and could not finish it: {reason}. "
    "It already tried these tools, so don't just repeat them: {tried}. "
    "Do the job properly and answer the user directly."
)

# Roughly four characters to a token for English prose and paths. Only ever used to
# decide what to shorten, never reported as a token count -- the provider's own `usage`
# figures are the measurement (see ChatAgent._usage).
CHARS_PER_TOKEN = 4


def _fit(text: str, limit: int) -> str:
    """Shorten a tool result to `limit` characters, keeping both ends.

    The head of a result says what kind of thing came back and the tail usually carries
    the answer (the last line of a listing, the total, the error). Cutting only the tail
    loses the second one, so this keeps two thirds from the front and a third from the
    back and says in between how much went missing -- a model that needs the rest can
    call the tool again more narrowly, which is cheaper than resending all of it every
    round for the remainder of the turn.
    """
    if limit <= 0 or len(text) <= limit:
        return text
    marker = f"\n... [{len(text) - limit} characters cut; ask for less at a time] ...\n"
    room = max(0, limit - len(marker))
    head = room * 2 // 3
    return text[:head] + marker + (text[len(text) - (room - head):] if room - head else "")


# Tools whose result is a source being worked from, not a step that is over.
READING = {"read_page", "read_file", "browse_read", "mail_read", "read_notes"}


class ChatAgent(AgentBackend):
    """The shared loop. A provider subclass sets the three class attributes below."""

    name = "chat"
    label = "Chat model"
    api_url = ""
    headers: dict[str, str] = {}
    delegate_rule = DELEGATE_RULE   # what to do itself and what to hand on (see RESEARCH_RULE)

    def __init__(self, settings: ChatAgentSettings, workspace, continue_session: bool, assistant_name: str) -> None:
        super().__init__("", workspace, continue_session)
        self.settings = settings
        self.assistant_name = assistant_name
        self.context = tool_registry.ToolContext(workspace=workspace)
        self.history: list[dict[str, Any]] = []
        self.profile = ""  # the user's profile summary, visible to every agent
        self._offered: list[dict] = []   # schemas chosen for the current turn
        # Set while a talk mode is on (assistant/conversation.py): the mode's instructions
        # replace the task prompt, and no tools are sent -- a conversation needs none, and
        # every schema costs tokens on every turn.
        self.talk = ""
        self._usage: dict[str, int] = {}  # the provider's own token counts for this turn
        # Which key lane this conversation leans on (agents/keypool.py). The front-door
        # session is "chat"; spawn() moves a twin to "parallel", and background callers
        # (the narrator) set "background" themselves.
        self.key_lane = "chat"
        # Another free brain to run the turn on when this one can't be reached, before the
        # job goes to Claude (the registry wires it from `fallback` in config).
        self.fallback_agent: "ChatAgent | None" = None
        self._research = False   # this turn was offered write_report (see NvidiaAgent._extra_body)
        self._anchor: dict | None = None   # this turn's request: trimming never drops it

    # -- availability ------------------------------------------------------------------
    @property
    def keys(self) -> keypool.KeyPool:
        return keypool.pool(self.settings.api_key_env)

    @property
    def api_key(self) -> str:
        """This lane's key right now (any key when all are cooling): for availability
        checks and one-off calls. Turns go through `_chat`, which rotates on 429."""
        keys = self.keys
        return keys.pick(self.key_lane) or next(iter(keys.keys), "")

    def resolve_executable(self) -> str | None:
        return self.name if self.api_key else None

    def is_available(self) -> bool:
        return bool(self.api_key)

    def unavailable_reason(self) -> str:
        return f"{self.label} needs an API key: put {self.settings.api_key_env} in the .env file next to config.toml."

    def reset_session(self) -> None:
        self.history.clear()
        super().reset_session()

    # Plain turns carried into a parallel task, so a follow-up still knows what was
    # just discussed. Tool messages are deliberately left behind: each one belongs to a
    # specific assistant tool_calls message, and a copied tail that starts mid-exchange
    # is rejected by the API outright.
    CARRIED_TURNS = 6

    def spawn(self) -> "ChatAgent":
        """An independent conversation, but not an amnesiac one.

        A parallel task used to start with nothing at all. That is right for its tool
        history -- two tasks interleaving tool results would confuse both -- and wrong
        for the conversation, because while a long job runs *every* new request becomes
        a parallel task. Asked to open a site, then to fill in the form on it, Nova
        answered "could you tell me the website URL": the second request was a fresh
        mind that had never seen the first.
        """
        twin = type(self)(self.settings, self.workspace, self.continue_session, self.assistant_name)
        twin.context = self.context
        twin.profile = self.profile
        twin.recorder = self.recorder
        twin.key_lane = "parallel" if self.key_lane == "chat" else self.key_lane
        twin.fallback_agent = self.fallback_agent
        twin.history = [dict(message) for message in self.history
                        if message.get("role") in ("user", "assistant")
                        and not message.get("tool_calls")][-self.CARRIED_TURNS:]
        return twin

    def carry(self, recent: str) -> None:
        """Nothing to do: `spawn` copies the real messages, which is better than a
        summary pasted into the prompt."""

    def build_command(self, exe: str, task: str) -> list[str]:  # not a subprocess backend
        return []

    def parse(self, obj: dict[str, Any]) -> Iterable[AgentEvent]:
        return ()

    def _system_prompt(self, said: str = "") -> str:
        """Name the tools that exist right now. A model told about a tool it wasn't given
        will try to call it, and Groq rejects the whole turn when it does."""
        # Only the tools worth sending for this request, so the schemas do not eat a
        # fifth of the free tier per-minute budget before the request is even in.
        from .. import persona
        from ..persona import delivery

        if self.talk:
            self._offered = []
            prompt = f"{persona.seed(self.assistant_name)}\n\n{self.talk}"
            return f"{prompt}\n\n{self.profile}" if self.profile else prompt
        self._offered = tool_registry.relevant(self.context, said)
        names = [schema["function"]["name"] for schema in self._offered]

        from . import skills as skill_registry

        installed = getattr(self.context, "skills", None) or {}
        from ..paths import machine

        prompt = SYSTEM_PROMPT.format(
            pc=machine()["pc"],
            persona=persona.seed(self.assistant_name),
            name=self.assistant_name,
            delivery=delivery.TASK_GUIDE,
            tools=", ".join(names) or "none",
            delegate=(with_terminal(self.delegate_rule) if "run_command" in names else self.delegate_rule)
            if "delegate_to_claude" in names else "",
            skills=SKILLS_RULE.format(names=skill_registry.names(installed))
            if installed and "read_skill" in names else "")
        # Naming the one skill that fits, rather than leaving the model to notice it.
        # Without this the rule above is simply ignored on questions it feels sure of.
        if installed and "read_skill" in names:
            fits = skill_registry.suggest(installed, said)
            if fits:
                prompt += (f"\n\nFor this request in particular: the '{fits}' skill covers it. "
                           f"Call read_skill with name='{fits}' and follow it before you answer, "
                           "even if you believe you already know the answer.")
        if "research_report" in names and self.delegate_rule is not RESEARCH_RULE:
            prompt += ("\n\nResearching a topic or compiling a report: call research_report with the user's whole "
                       "request instead of delegating it; it is fact-checked and costs nothing. Then say in one or "
                       "two sentences what it found.")
        if "write_report" in names:
            prompt += REPORT_STANDARD.replace("{today}", time.strftime("%Y-%m-%d"))
        from . import items

        from .. import secrets_guard

        prompt += secrets_guard.ASK_RULE
        prompt += ("\n- Deliver what was asked for in this turn. A choice you could ask about has a recommended "
                   "answer: use it and say so. Setup that needs the owner (a key, a sign-in) comes after the thing "
                   "itself, as one line of what to do next.")
        made = items.spoken_list()
        if made:
            prompt += "\n\n" + made
        return f"{prompt}\n\n{self.profile}" if self.profile else prompt

    def set_profile(self, standing: str) -> None:
        self.profile = standing  # the system prompt is rebuilt every turn

    # -- escalation ---------------------------------------------------------------------
    def _tried_so_far(self) -> str:
        """The tools already called this turn, so Claude doesn't redo dead work."""
        names = [str(m.get("name") or "") for m in self.history if m.get("role") == "tool"]
        return ", ".join(dict.fromkeys(n for n in names if n)) or "nothing that worked"

    def _escalate(self, prompt: str, reason: str, on_event: Callable[[AgentEvent], None],
                  started: float, turn: Any) -> AgentResult | None:
        """Hand the whole request to Claude when the fast tier cannot finish it.

        The cascade is only honest if its bottom tier failing means the job moves up,
        not that the job stops. Before this, running out of tool rounds ended the turn
        with "say use claude" -- asking the user to do the routing by hand, which is the
        one decision they should never have to make.

        Returns None when escalation isn't possible or didn't help, and the caller then
        reports the original failure rather than inventing a second one.
        """
        delegate = getattr(self.context, "delegate", None)
        if not delegate or not getattr(self.settings, "escalate_to_claude", True):
            return None
        # Reported as a tool call so the canvas shows the handover and the recipe store
        # records that this kind of request needed Claude (assistant/recipes).
        on_event(AgentEvent("tool", tool="delegate_to_claude", text=f"handing over: {reason}"))
        task = f"{prompt}\n\n({ESCALATION_NOTE.format(reason=reason, tried=self._tried_so_far())})"
        try:
            answer = (delegate(task) or "").strip()
        except Exception as exc:          # a failed handover must not replace the real reason
            turn.raw({"escalation_failed": str(exc)})
            return None
        if not answer:
            return None
        turn.close(answer, True, time.time() - started)
        return AgentResult(True, answer, None, time.time() - started,
                           data={"escalated": reason, "backend_finished": "claude",
                                 "usage": dict(self._usage), "model": self.settings.model})

    def _fall_back(self, prompt: str, reason: str, on_event: Callable[[AgentEvent], None],
                   cancel: threading.Event, turn: Any) -> AgentResult | None:
        """Run the turn on the fallback brain when this one is down or rate limited.

        A free brain failing should cost nothing: the next free one takes the request with
        this conversation's plain turns, and only if that fails too does it reach Claude
        (through the fallback's own escalation). None when there is no usable fallback.
        """
        other = self.fallback_agent
        if other is None or other is self or not other.is_available():
            return None
        twin = other.spawn()
        twin.key_lane = self.key_lane
        twin.fallback_agent = None      # one hop, never a loop between two brains
        twin.history = [dict(m) for m in self.history[:-1]
                        if m.get("role") in ("user", "assistant") and not m.get("tool_calls")][-self.CARRIED_TURNS:]
        turn.raw({"fell_back_to": other.name, "reason": reason})
        on_event(AgentEvent("text", text=f"{self.label} unavailable ({reason}); {other.label} took it."))
        result = twin.run(prompt, on_event, cancel)
        if result.ok:
            # Keep this conversation whole, so the next turn here knows what was answered.
            self.history.append({"role": "assistant", "content": result.summary})
            data = dict(result.data or {})
            data.setdefault("backend_finished", other.name)
            result.data = data
        turn.close(result.summary, result.ok, 0.0)
        return result

    def _extra_body(self) -> dict[str, Any]:
        """Provider-specific request fields; none for a plain OpenAI-compatible API."""
        return {}

    def _clean(self, message: dict[str, Any]) -> dict[str, Any]:
        """The assistant message as it goes back into the history."""
        return message

    # -- one turn -----------------------------------------------------------------------
    def run(self, prompt: str, on_event: Callable[[AgentEvent], None], cancel: threading.Event) -> AgentResult:
        if not self.api_key:
            return AgentResult(False, f"No {self.label} key: set {self.settings.api_key_env} in your .env file.")
        started = time.time()
        turn = self.start_turn_log(prompt)
        system = self._system_prompt(prompt)
        self._usage = {}
        self._anchor = {"role": "user", "content": prompt}
        self.history.append(self._anchor)
        self._trim_history()

        retried = False
        delegated = False   # did a real handover actually happen this turn?
        report = ""         # a finished research report's own reply: said as it is, never retold
        # A cap of 0 means none: the stall watch alone decides when the loop is going
        # nowhere (agents/stall.py). A positive cap still applies, for a provider whose
        # per-minute budget makes a long loop a rate limit (Groq's free tier).
        cap = int(self.settings.max_tool_calls or 0)
        watch = StallWatch(getattr(self.settings, "stall_rounds", 3))
        self._research = "write_report" in {schema["function"]["name"] for schema in self._offered}
        self._research = self._research or GOAL_NOTE in prompt   # a plan made from a source is worth the thought
        step = 0
        while cap <= 0 or step < cap:
            step += 1
            if cancel.is_set():
                turn.close("cancelled", False, time.time() - started)
                return AgentResult(False, "Cancelled.", None, time.time() - started, cancelled=True)
            # Both budgets are applied before the history is sent, not after it grew:
            # the round about to run is the one paying for whatever the last one left.
            self._digest_stale_tools()
            self._trim_history()
            messages = [{"role": "system", "content": system}, *self.history]
            try:
                message = self._chat(messages, cancel, with_tools=not self.talk)
            except Cancelled:
                turn.close("cancelled", False, time.time() - started)
                return AgentResult(False, "Cancelled.", None, time.time() - started, cancelled=True)
            except ChatApiError as exc:
                if not (exc.retry_without_tools and not retried):
                    # Groq being down or rate-limited is not a reason for the user to get
                    # nothing: the job moves up a tier instead. Said as what it is, and the
                    # provider's own words kept: "couldn't be reached" hid a per-minute token
                    # limit on a single free key for a whole evening.
                    turn.raw({"error": str(exc)[:400], "status": getattr(exc, "status", None)})
                    reason = ("the free model's per-minute limit was used up" if getattr(exc, "status", None) == 429
                              else "its replies came back garbled" if getattr(exc, "garbled", False)
                              else "the fast model couldn't be reached")
                    moved = self._fall_back(prompt, reason, on_event, cancel, turn)
                    if moved is not None:
                        return moved
                    moved = self._escalate(prompt, reason, on_event, started, turn)
                    if moved is not None:
                        return moved
                    turn.close(str(exc), False, time.time() - started)
                    return AgentResult(False, str(exc), None, time.time() - started, detail=str(exc))
                retried = True  # the model garbled a tool call: let it answer in words instead
                try:
                    message = self._chat(messages, cancel, with_tools=False)
                except (Cancelled, ChatApiError) as second:
                    if isinstance(second, ChatApiError):
                        # Told to answer without tools, it called one anyway ("Tool choice is
                        # none, but model called a tool"): the job moves up, not to an error.
                        turn.raw({"error": str(second)[:400]})
                        moved = self._escalate(prompt, "the free model garbled its tool calls twice",
                                               on_event, started, turn)
                        if moved is not None:
                            return moved
                    detail = "Cancelled." if isinstance(second, Cancelled) else str(second)
                    turn.close(detail, False, time.time() - started)
                    return AgentResult(False, detail, None, time.time() - started, detail=detail,
                                       cancelled=isinstance(second, Cancelled))

            turn.raw({"assistant": message})
            message = self._clean(message)
            self.history.append(message)
            calls = message.get("tool_calls") or []
            text = (message.get("content") or "").strip()
            if text and calls:
                on_event(AgentEvent("text", text=text))
            if not calls:
                # It described a handover instead of making one. Make it true rather
                # than letting the user be told work started that never did.
                if not delegated and text and CLAIMED_HANDOVER.search(text):
                    turn.raw({"claimed_handover_without_calling": text})
                    moved = self._escalate(prompt, "the fast model said it would pass this to Claude",
                                           on_event, started, turn)
                    if moved is not None:
                        return moved
                # What the turn actually cost, from the provider rather than an estimate.
                # docs/overview.md's "gets cheaper the longer you use it" is only a claim
                # until something records the number it is about (assistant/routes.py).
                if report:
                    text = report
                    self.history[-1] = {"role": "assistant", "content": text}
                turn.raw({"usage": dict(self._usage)})
                turn.close(text, True, time.time() - started)
                return AgentResult(True, text or "", None, time.time() - started,
                                   data={"usage": dict(self._usage), "model": self.settings.model})

            for call in calls:
                if cancel.is_set():
                    turn.close("cancelled", False, time.time() - started)
                    return AgentResult(False, "Cancelled.", None, time.time() - started, cancelled=True)
                name = call.get("function", {}).get("name", "")
                arguments = _parse_arguments(call.get("function", {}).get("arguments"))
                on_event(AgentEvent("tool", tool=name, text=tool_registry.describe_call(name, arguments)))
                if name == "delegate_to_claude":
                    delegated = True
                result = tool_registry.call(self.context, name, arguments)
                watch.call(name, arguments, result)
                if name == "research_report":
                    report = reply_of(result)
                elif report:
                    report = ""      # it went on to do something with the report: that is its to tell
                # The log and the canvas get the whole result; only the copy that will be
                # resent on every remaining round is capped.
                turn.raw({"tool": name, "arguments": arguments, "result": result})
                on_event(AgentEvent("text", text=result))
                self.history.append({"role": "tool", "tool_call_id": call.get("id", name), "name": name,
                                     "content": _fit(result, self.settings.tool_result_chars)})

            if watch.end_round():
                # Going nowhere: stop and say why, in the loop's own terms. Not handed on --
                # the reason is what the user needs to decide what to try instead.
                reason = watch.explain()
                turn.raw({"stalled": watch.reasons, "usage": dict(self._usage)})
                self.history.append({"role": "assistant", "content": reason})
                turn.close(reason, False, time.time() - started)
                return AgentResult(False, reason, None, time.time() - started, detail=reason,
                                   data={"usage": dict(self._usage), "model": self.settings.model,
                                         "stalled": list(watch.reasons)})

        # Out of tool rounds. This is the commonest "too complex for the fast tier"
        # signal there is, so it is the one that most needs to move up rather than come
        # back as a request for the user to re-route the job themselves.
        turn.raw({"usage": dict(self._usage)})
        moved = self._escalate(prompt, f"it used all {self.settings.max_tool_calls} of its steps "
                               "without finishing", on_event, started, turn)
        if moved is not None:
            return moved
        summary = (f"I worked through {self.settings.max_tool_calls} steps without finishing. Say it again with more "
                   "detail, or say use claude for the harder parts.")
        turn.close(summary, True, time.time() - started)
        return AgentResult(True, summary, None, time.time() - started,
                           detail=f"hit max_tool_calls ({self.settings.max_tool_calls})")

    # -- HTTP ----------------------------------------------------------------------------
    def _chat(self, messages: list[dict[str, Any]], cancel: threading.Event | None = None,
              with_tools: bool = True) -> dict[str, Any]:
        body = {
            "model": self.settings.model,
            "messages": messages,
            "max_tokens": self.settings.max_tokens,
            "temperature": self.settings.temperature,
        }
        if with_tools:
            body["tools"] = getattr(self, "_offered", None) or tool_registry.schemas(self.context)
        body.update(self._extra_body())
        chain = self._model_chain()
        offered = {schema["function"]["name"] for schema in body.get("tools") or []}
        problems: list[str] = []
        for model in chain:
            body["model"] = model
            try:
                payload = self._post_pooled(json.dumps(body).encode("utf-8"), cancel)
            except ChatApiError as exc:
                # This model is out of service; the next one on the same key may be fine.
                if not exc.model_down or model == chain[-1]:
                    raise
                self._sit_out(model)
                log.warning("%s is out of service (%s); trying the next model", model, exc)
                continue
            self._note_usage(payload)
            if "error" in payload and not payload.get("choices"):
                raise ChatApiError(f"{self.label} error: {payload['error'].get('message', payload['error'])}")
            choices = payload.get("choices") or []
            if not choices:
                raise ChatApiError(f"{self.label} returned no answer.")
            message = choices[0].get("message") or {}
            if len(chain) == 1 and model == self.settings.model and not self._fallback_models():
                return message                      # no fallback configured: nothing to switch to
            problem = garbled(message, offered, str(choices[0].get("finish_reason") or ""))
            if not problem:
                if model != self.settings.model:
                    self._usage["model_used"] = model
                return message
            # A broken server, not a bad answer: the next model gets the same request, and
            # this one sits out for a while so every request doesn't pay for it first.
            problems.append(f"{model.rsplit('/', 1)[-1]}: {problem}")
            self._usage["garbled"] = self._usage.get("garbled", 0) + 1
            self._sit_out(model)
            log.warning("%s gave a garbled reply (%s); %s", model, problem,
                        "trying the next model" if model != chain[-1] else "no NVIDIA model left")
        error = ChatApiError(f"{self.label}'s replies came back garbled ({'; '.join(problems)}).")
        error.status, error.garbled = 502, True
        raise error

    def _sit_out(self, model: str) -> None:
        _DEGRADED[model] = time.time() + 60 * float(getattr(self.settings, "degrade_minutes", 10) or 10)

    def _fallback_models(self) -> list[str]:
        return [m for m in getattr(self.settings, "fallback_models", None) or [] if m and m != self.settings.model]

    def _model_chain(self) -> list[str]:
        """The main model, then the fallbacks -- minus any sitting out after a garbled reply
        or while the provider has it out of service.
        When every one is sitting out, the main model is tried anyway: a stale mark must
        not leave a brain with nothing to ask."""
        now = time.time()
        chain = [self.settings.model, *self._fallback_models()]
        live = [m for m in chain if _DEGRADED.get(m, 0) <= now]
        return live or chain[:1]

    def _post_pooled(self, data: bytes, cancel: threading.Event | None) -> dict[str, Any]:
        """Send once per key until one isn't rate limited.

        A 429 cools that key for everyone sharing the pool (for as long as the provider
        asked), and the same request goes straight out on the next free key -- the user
        never hears "rate limiting me" while another key has room. Only when every key
        is cooling does this wait (briefly) or give up with the provider's own message.
        """
        pool, tried, waited = self.keys, set(), False
        last: ChatApiError | None = None
        while True:
            key = pool.pick(self.key_lane, exclude=tried)
            if not key:
                wait = pool.wait_seconds()
                if last is None or waited or wait > MAX_KEY_WAIT:
                    raise last or ChatApiError(f"No {self.label} key: set {self.settings.api_key_env} in your .env file.")
                if (cancel or threading.Event()).wait(wait + 0.2):
                    raise Cancelled()
                tried, waited = set(), True   # one wait per request, then the real error
                continue
            tried.add(key)
            request = urllib.request.Request(self.api_url, data=data, headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                # Groq's edge blocks the default "Python-urllib/3.x" agent with a bare
                # Cloudflare 403 (error code 1010), so every request names itself.
                "User-Agent": USER_AGENT,
                **self.headers,
            })
            try:
                return self._send(request, cancel)
            except ChatApiError as error:
                if error.status != 429:
                    raise
                pool.cool(key, error.retry_after)
                last = error

    def _send(self, request: urllib.request.Request, cancel: threading.Event | None) -> dict[str, Any]:
        """Run the request on a worker thread so "cancel the task" doesn't have to wait
        out a reply that can take a minute. The abandoned request is closed in the
        background; nothing further is done with its answer."""
        holder: dict[str, Any] = {}

        def call() -> None:
            try:
                with urllib.request.urlopen(request, timeout=self.settings.timeout) as response:
                    holder["payload"] = json.load(response)
            except BaseException as exc:  # re-raised on the caller's thread below
                holder["error"] = exc

        worker = threading.Thread(target=call, name=f"{self.name}-request", daemon=True)
        worker.start()
        while worker.is_alive():
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            worker.join(0.1)

        error = holder.get("error")
        if isinstance(error, urllib.error.HTTPError):
            raise self._http_error(error) from error
        if isinstance(error, (urllib.error.URLError, TimeoutError, OSError)):
            raise ChatApiError(f"Couldn't reach {self.label}: {error}") from error
        if isinstance(error, json.JSONDecodeError):
            raise ChatApiError(f"{self.label} sent a reply I couldn't read.") from error
        if error is not None:
            raise ChatApiError(f"{self.label} request failed: {error}") from error
        return holder.get("payload") or {}

    def _http_error(self, exc: urllib.error.HTTPError) -> "ChatApiError":
        """Turn an HTTP failure into one sentence a listener can act on."""
        detail = ""
        try:
            reply = json.loads(exc.read().decode("utf-8", "replace"))
            # NVIDIA's gateway puts its reason in "detail", not in "error".
            detail = str((reply.get("error") or {}).get("message") or reply.get("detail") or "")
        except Exception:
            pass
        error = ChatApiError(self._http_message(exc.code, detail))
        error.status = exc.code
        # Gone, missing, broken, or NVIDIA's own 400: "DEGRADED function cannot be invoked".
        error.model_down = exc.code in (404, 410) or exc.code >= 500 or (exc.code == 400 and "degraded" in detail.lower())
        if exc.code == 429:
            error.retry_after = keypool.retry_seconds(detail, exc.headers.get("Retry-After") if exc.headers else None)
        # Some models now and then emit a tool call the provider won't accept (bad JSON,
        # or a tool that isn't in the list). That's the model's slip, not the user's, so
        # the turn is retried once without tools rather than lost.
        error.retry_without_tools = exc.code == 400 and "tool call" in detail.lower()
        return error

    def _http_message(self, code: int, detail: str) -> str:
        if code == 401:
            return f"{self.label} rejected the API key."
        if code == 402:
            return f"That {self.label} model needs credit. Pick a free model in config.toml."
        if code == 429:
            return f"{self.label} is rate limiting me right now. {detail}".strip()
        if code == 403:
            return f"{self.label} refused that model. {detail}".strip()
        if code == 404:
            return f"{self.label} doesn't have the model {self.settings.model}. {detail}".strip()
        return f"{self.label} error {code}. {detail}".strip()

    def _trim_history(self) -> None:
        """Keep the history under both budgets: a message count and a character count.

        The count alone was never enough. This loop resends the whole history on every
        round, so a turn's cost is quadratic in the size of what tool calls put there:
        ten rounds of full-size results is ten times the last round's history, and on an
        8,000-tokens-per-minute free tier that is the rate limit, not the model.

        Dropping from the front is safe; dropping a tool message on its own is not, so a
        head that begins mid-exchange is dropped as far as the next real user turn.

        Never past this turn's own request, though. With no step cap a long research turn
        outgrew both budgets, the front-first trim took the request with it, and the model
        -- left with only the system prompt -- wrote a document about its own instructions
        (2026-11-10). Inside the turn only tool results shrink, never the question.
        """
        anchor = getattr(self, "_anchor", None)
        floor = next((i for i, m in enumerate(self.history) if m is anchor), len(self.history))
        limit = max(4, self.settings.history_messages)
        if len(self.history) > limit:
            cut = min(len(self.history) - limit, floor)
            self.history = self.history[cut:]
        budget = max(1000, self.settings.history_chars)
        while len(self.history) > 2 and self._size() > budget and self.history[0] is not anchor:
            self.history.pop(0)
        # A tool result with no assistant message asking for it, or an assistant message
        # whose tool results were just dropped, is rejected by the API outright.
        while self.history and self.history[0] is not anchor and \
                self.history[0].get("role") in ("tool", "assistant"):
            self.history.pop(0)
        if self._size() > budget:
            self._digest_stale_tools(tight=True)

    def _size(self) -> int:
        return sum(len(str(m.get("content") or "")) + len(json.dumps(m.get("tool_calls") or []))
                   for m in self.history)

    def _digest_stale_tools(self, tight: bool = False) -> None:
        """Shorten every tool result except the round just run.

        A result matters in full while the model is reacting to it. One round later it has
        already been used, and resending it whole for the rest of the turn buys nothing --
        but deleting it breaks the tool_call_id pairing the API requires, so the message
        stays and only its content shrinks. This is what stops the history growing by a
        full result per round.
        """
        fresh = 0
        for i in range(len(self.history) - 1, -1, -1):
            if self.history[i].get("tool_calls"):
                fresh = i
                break
        # Tight: the turn alone is over budget, so older results keep only their gist.
        limit = 120 if tight else max(40, self.settings.stale_tool_chars)
        kept = limit if tight else max(limit, int(getattr(self.settings, "stale_read_chars", 0) or 0))
        reads = {call.get("id") for message in self.history[:fresh] for call in (message.get("tool_calls") or [])
                 if (call.get("function") or {}).get("name") in READING}
        # Only this turn's reading: what the last request read is stale like anything else.
        anchor = next((i for i, m in enumerate(self.history) if m is getattr(self, "_anchor", None)), fresh)
        for i, message in enumerate(self.history[:fresh]):
            if message.get("role") == "tool":
                whole = i > anchor and message.get("tool_call_id") in reads
                message["content"] = _fit(str(message.get("content") or ""), kept if whole else limit)

    def _note_usage(self, payload: dict[str, Any]) -> None:
        """Accumulate the provider's own token counts across a turn's rounds."""
        usage = payload.get("usage") or {}
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = usage.get(key)
            if isinstance(value, int):
                self._usage[key] = self._usage.get(key, 0) + value
        self._usage["rounds"] = self._usage.get("rounds", 0) + 1


class GroqAgent(ChatAgent):
    """Groq: open models (Llama by default) on very fast hardware, free tier."""

    name = "groq"
    label = "Groq"
    api_url = "https://api.groq.com/openai/v1/chat/completions"

    def _extra_body(self) -> dict[str, Any]:
        # gpt-oss thinks out of the same allowance it answers from: a brainstorm recap spent
        # 1,000 of its 1,200 tokens deciding and stopped mid-sentence. Talk needs little thought.
        if self.talk and "gpt-oss" in self.settings.model:
            return {"reasoning_effort": "low", "max_tokens": max(self.settings.max_tokens, 2000)}
        return {}


class OpenRouterAgent(ChatAgent):
    """OpenRouter: one key, many models, including free ones."""

    name = "openrouter"
    label = "OpenRouter"
    api_url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {  # OpenRouter asks apps to identify themselves
        "HTTP-Referer": "https://github.com/nova-assistant",
        "X-Title": "Nova voice assistant",
    }


class NvidiaAgent(ChatAgent):
    """NVIDIA's hosted Nemotron: fast tool calls, and context enough to research in place."""

    name = "nvidia"
    label = "NVIDIA"
    api_url = "https://integrate.api.nvidia.com/v1/chat/completions"
    delegate_rule = RESEARCH_RULE

    def _extra_body(self) -> dict[str, Any]:
        # Nemotron 3's reasoning pass. Off, a tool call took 1.1 s instead of 2.7 s -- right
        # for "open Spotify", wrong for a report: the first report written without it got
        # a fact wrong (Genoa's memory channels). So "research" turns it on exactly when
        # write_report is offered; "on" and "off" force it.
        mode = str(getattr(self.settings, "thinking", "research")).lower()
        think = mode in ("on", "true", "always") or (mode == "research" and getattr(self, "_research", False))
        return {"chat_template_kwargs": {"enable_thinking": think}}

    def _clean(self, message: dict[str, Any]) -> dict[str, Any]:
        # The reasoning is for this round only; resending it every round is pure cost.
        return {k: v for k, v in message.items() if k not in ("reasoning_content", "reasoning")}


def list_models(agent: ChatAgent) -> str:
    """`python main.py models`: what this key can actually run, newest first."""
    if not agent.api_key:
        return f"No {agent.label} key: set {agent.settings.api_key_env} in your .env file."
    url = agent.api_url.rsplit("/chat/completions", 1)[0] + "/models"
    request = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {agent.api_key}", "User-Agent": USER_AGENT, **agent.headers})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            models = json.load(response)["data"]
    except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
        return f"Couldn't list {agent.label} models: {exc}"
    rows = sorted(m.get("id", "") for m in models)
    current = f"\n\nSet one as model under [agents.{agent.name}] in config.toml (now: {agent.settings.model})."
    return "\n".join(rows) + current


class ChatApiError(RuntimeError):
    retry_without_tools = False
    garbled = False             # every model in the chain answered with noise (garble.py)
    model_down = False          # this model is out of service; another on the same key may not be
    status = 0                  # the HTTP status, when there was one
    retry_after = 0.0           # seconds the provider asked us to wait (429 only)


class Cancelled(RuntimeError):
    """The user cancelled while a request was in flight."""


def _parse_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}
