"""Wires the modules together and runs the app.

Inputs (microphone, keyboard, canvas) and agent-finished notifications all feed
a single queue, handled one at a time on a worker thread. The main thread is
left free for the native window and tray icon (window/tray modes), which on
Windows must own the main thread.
"""

from __future__ import annotations

if __name__ == "__main__" and not __package__:
    # Started as a script (`python app.py`): relative imports need the package, so hand off to main.py.
    import runpy
    import sys
    from pathlib import Path

    runpy.run_path(str(Path(__file__).resolve().parent.parent / "main.py"), run_name="__main__")
    sys.exit()

import os
import queue
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

from rich.console import Console

from .agent_runner import AgentRunner
from .agents import AgentRegistry
from .audio.tts import make_speaker
from .config import Settings
from .controller import Controller
from .events import EventBus
from . import logbridge
from . import store
from .planning import Plan
from .planning.plan import PlanStep
from .planning.graph import GraphTracker
from .sessions import SessionRecorder
from .state import AppState

STARTED_AT = time.perf_counter()


OVERLAY_THREAD = 4   # earlier questions an overlay follow-up carries


class VoiceAssistant:
    def __init__(self, settings: Settings, text_mode: bool = False) -> None:
        self.settings = settings
        self.text_mode = text_mode
        self.mode = settings.ui.mode
        # Plain text when writing to a log file (windowed .exe / autostart), even if FORCE_COLOR is set.
        interactive = sys.stdout is not None and sys.stdout.isatty()
        self.console = Console() if interactive else Console(force_terminal=False, no_color=True, width=120)
        self.inbox: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._quit = threading.Event()
        self._saved_queue: list[str] = []
        self.shell = None  # native window + tray, in window/tray modes
        self.mic = None

        # Before anything else: AgentRegistry builds its system prompt in its own
        # constructor, so the character must already know its name and its maker by then.
        from . import persona

        persona.configure(settings.assistant.name, getattr(settings.assistant, "maker", ""),
                          getattr(settings.assistant, "creator", ""))

        self.bus = EventBus()
        logbridge.install(self.bus)  # module warnings (UI automation, browser) reach the activity feed
        self.registry = AgentRegistry(settings)
        self.state = AppState(self.bus, settings.assistant.name, self.registry.current.label, str(settings.workspace))
        from .profile import ProfileService

        self.profile = ProfileService(settings.base_dir / "data" / "profile.json", self.bus)
        self.transcriber = None
        self.history = None
        if settings.history.enabled:
            from .history import HistoryRecorder, HistoryStore

            db = Path(os.path.expandvars(settings.history.db_path)).expanduser()
            store = HistoryStore(db if db.is_absolute() else settings.base_dir / db)
            store.prune(settings.history.keep_days)
            self.history = HistoryRecorder(store, self.bus, settings.history.idle_minutes * 60,
                                           projects_in=self.profile.projects_in)
        self.plan = Plan()
        self.graph = GraphTracker(self.bus, self.plan)  # publishes the live "graph" topic
        self._restore_previous_session(settings)
        self.recorder = SessionRecorder(
            Path(settings.sessions.folder) if Path(settings.sessions.folder).is_absolute()
            else settings.base_dir / settings.sessions.folder,
            settings.sessions.enabled, settings.sessions.keep_days)
        for backend in self.registry.backends.values():
            backend.recorder = self.recorder
        self.speaker = make_speaker(settings.voice, self.bus)
        # Watches the bus and keeps the live answer to "what is running" and "what ran
        # last". Not a store: every command is already written to data/sessions by
        # TurnLog. This is the part that was missing, which is the live view.
        from .watcher import Watcher

        self.watcher = Watcher(self.bus)
        self.runner = AgentRunner(
            self.bus, self.plan, self.speaker,
            on_finished=lambda backend, result, task: self.inbox.put(("agent_done", (backend, result, task), "")),
            max_parallel=settings.agents.max_parallel, backends=self.registry.backends)

        # The briefing panel's cache, and the activity record. Both are opt-in-ish:
        # the briefing never fetches until asked, and awareness never watches until
        # told to (config, or the button on the Activity screen).
        self.ambient = None
        if settings.ambient.enabled:
            from .ambient import AmbientService

            cache = Path(os.path.expandvars(settings.ambient.cache_path)).expanduser()
            self.ambient = AmbientService(cache if cache.is_absolute() else settings.base_dir / cache,
                                          self.bus, settings.ambient,
                                          on_request=lambda text: self.submit(text, "canvas"))
        self.awareness = None
        if settings.awareness.enabled:
            from .awareness import AwarenessService

            db = Path(os.path.expandvars(settings.awareness.db_path)).expanduser()
            self.awareness = AwarenessService(db if db.is_absolute() else settings.base_dir / db,
                                              self.bus, settings.awareness, narrate=self._narrate)

        # Nova's own record of its days. It reads the two stores above and writes one
        # entry per finished day; those entries go back into the agents' instructions,
        # which is where continuity between sessions actually comes from.
        self.journal = None
        if settings.journal.enabled:
            from .journal import JournalService

            db = Path(os.path.expandvars(settings.journal.db_path)).expanduser()
            self.journal = JournalService(db if db.is_absolute() else settings.base_dir / db,
                                          self.bus, settings.journal,
                                          history=self.history.store if self.history else None,
                                          awareness=self.awareness, narrate=self._narrate)
            # A new entry only lands once a day, so refreshing the instructions then is free.
            self.bus.subscribe("journal", lambda event: self._apply_profile(self.profile))

        # The one place Nova starts something itself. A due goal is submitted exactly as
        # if you had said it, so nothing here routes around a confirmation.
        self.goals = None
        if settings.goals.enabled:
            from .goals import GoalsService

            db = Path(os.path.expandvars(settings.goals.db_path)).expanduser()
            self.goals = GoalsService(db if db.is_absolute() else settings.base_dir / db,
                                      self.bus, settings.goals,
                                      submit=lambda text, source, brain="": self.submit(text, source, brain=brain),
                                      busy=lambda: self.runner.running or not self.inbox.empty(),
                                      scripts={"mail": lambda since: self._mail_check(since)})

        # What today is (weather, markets, news, holidays, calendars) and what's on it.
        # Both bring things up unasked: the greeting, the reminders, the evening check-in.
        def data_path(value: str) -> Path:
            path = Path(os.path.expandvars(value)).expanduser()
            return path if path.is_absolute() else settings.base_dir / path

        self.today = None
        if settings.today.enabled:
            from .today import TodayService

            self.today = TodayService(settings.today, data_path(settings.today.cache_path),
                                      data_path(settings.today.state_path), self.bus,
                                      briefing_path=data_path(settings.ambient.cache_path))
        self.schedule = None
        if settings.schedule.enabled:
            from .schedule import ScheduleService

            self.schedule = ScheduleService(
                data_path(settings.schedule.db_path), self.bus, settings.schedule,
                announce=self._remind,
                offer=lambda question, request, answered: self.controller.offer(question, request, answered),
                calendar=self.today.personal_events if self.today else None,
                busy=lambda: self.runner.running or not self.inbox.empty() or self.controller.talk is not None)
            if self.today:
                self.today.agenda = self.schedule.lines

        # AfterThought: remembers what you work on (in the apps you opt in) and brings a past
        # memory up when what's in front of you connects to it. On-device; docs/afterthought.md.
        self.afterthought = None
        if settings.afterthought.enabled:
            from .afterthought import AfterThoughtService

            self.afterthought = AfterThoughtService(
                data_path(settings.afterthought.db_path), self.bus, settings.afterthought,
                notify=self._tray_note,
                offer=lambda question, answered: self.controller.offer(question, "", answered),
                can_speak=self._free_to_speak,
                known=lambda: [w for w in self.profile.hotwords().split(", ") if w],
                resume=self._resume_watcher(settings, data_path("data/resume.json")))

        # Acting first: the active projects, the daily brief, long-term goals (docs/proactive.md).
        self.proactive = self._proactive(settings, data_path("data")) if settings.proactive.enabled else None

        # Linux: the desktop's notifications, for "what did I miss" (assistant/linux/notifications.py).
        # Off with the `notifications` permission; AfterThought's excluded apps are never kept.
        self.notifications = None
        if sys.platform.startswith("linux"):
            from .linux.notifications import NotificationWatcher

            self.notifications = NotificationWatcher(
                data_path("data/notifications.json"),
                set(getattr(settings.afterthought, "deny_apps", []) or []),
                list(getattr(settings.afterthought, "deny_titles", []) or []),
                own_name=settings.assistant.name)

        # Capture and publishing: the hands. The recorder writes into the inbox folder;
        # the publish service stages drafts and sends none of them without your word.
        self.capture = None
        if settings.capture.enabled:
            from .capture import ScreenRecorder

            folder = Path(os.path.expandvars(settings.capture.inbox)).expanduser()
            self.capture = ScreenRecorder(folder if folder.is_absolute() else settings.base_dir / folder)
        self.publisher = None
        if settings.publish.enabled:
            from .publish import PublishService

            db = Path(os.path.expandvars(settings.publish.db_path)).expanduser()
            self.publisher = PublishService(db if db.is_absolute() else settings.base_dir / db,
                                            self.bus, workspace=settings.workspace)
            # Unposted projects -> LinkedIn drafts. Hung off the publisher so the voice
            # handlers and tools reach it the same way they reach the gate.
            if settings.showcase.enabled:
                from .publish.showcase import Showcase, free_writer

                self.publisher.showcase = Showcase(settings.showcase, self.publisher, settings.base_dir,
                                                   self.bus, ask=free_writer(self.registry),
                                                   notify=self._tray_note)

        self.social = None
        if settings.social.enabled:
            from .social import SocialService

            self.social = SocialService(data_path("data/social.json"), self.bus,
                                        getattr(self.publisher, "gate", None), settings.social.read_every_hours)
        self.server = None
        if settings.ui.web_dashboard or self.mode != "browser":
            from .ui import auth
            from .ui.server import DashboardServer

            # The shared secret exists before the server does: there is never a moment
            # when the canvas answers a request without checking it.
            token = ""
            if settings.ui.require_token:
                token_path = Path(os.path.expandvars(settings.ui.token_file)).expanduser()
                token = auth.load_or_create(
                    token_path if token_path.is_absolute() else settings.base_dir / token_path)

            self.server = DashboardServer(self.state, settings.ui.web_port,
                                          on_text=lambda text, origin="desktop": self.submit(text, "canvas", origin),
                                          on_show=self.show_canvas,
                                          graph_tracker=self.graph, profile=self.profile, history=self.history,
                                          ambient=self.ambient, awareness=self.awareness,
                                          host=settings.ui.host, token=token)
            self.server.widgets = self.widget_facts   # the panel's facts (widgets mode)

        # The Chrome extension connects to the server above; this says whether it may drive.
        from .automation.extension import BRIDGE

        BRIDGE.driver = settings.browser.driver
        if sys.platform.startswith("linux"):
            from .linux import apps as linux_apps

            linux_apps.CHROME_PROFILE["name"] = getattr(settings.browser, "chrome_profile", "") or "Default"
        BRIDGE.on_call = lambda line, ok: self.bus.log(f"Chrome extension: {line}", "info" if ok else "warn")

        # The phone, when it is set up: a client for the Termux bridge over Tailscale.
        from .phone import PhoneBridge

        self.phone = PhoneBridge(settings.phone)

        self.local_system = None
        local_commands = None
        if settings.local.enabled:
            from .system import LocalSystem
            from .system.voice import LocalVoiceCommands

            self.local_system = LocalSystem(settings.local, settings.base_dir,
                                            log=lambda text, level="info": self.bus.log(text, level))
            local_commands = LocalVoiceCommands(self.local_system, self.bus, say=lambda text: self.controller.say(text),
                                                profile=self.profile)

        self.automations = automations = None
        if settings.automations.enabled:
            from .automation.service import AutomationService

            folder = Path(os.path.expandvars(settings.automations.folder)).expanduser()
            # Jobs handed to other apps (the Antigravity IDE, the Claude app), watched in the
            # background so they never hold anything up (assistant/automation/watch.py).
            from .automation.watch import WatchService

            self.watches = WatchService(say=lambda text: self.controller.say(text), live=self.watcher)
            self.automations = automations = AutomationService(
                folder if folder.is_absolute() else settings.base_dir / folder, self.bus,
                open_app=lambda name: bool(self.local_system and self.local_system.open(name, kind="app").ok),
                phone=self.phone,
                say=lambda text: self.controller.say(text),
                watches=self.watches,
            )

        # Counts which route answered each request, so the claim that Nova gets cheaper
        # over time is a measurement rather than an intention (assistant/routes.py).
        from .routes import RouteCounter

        self.routes = RouteCounter(settings.base_dir / "data" / "routes.json", self.bus)

        # The order to try things in, per kind of request, and what has worked (ladders.toml).
        self.ladders = None
        if settings.ladders.enabled:
            from .ladders import LadderService
            from .paths import cli_command, main_command

            def from_base(value: str) -> Path:
                path = Path(os.path.expandvars(value)).expanduser()
                return path if path.is_absolute() else settings.base_dir / path

            self.ladders = LadderService(from_base(settings.ladders.file), from_base(settings.ladders.memory),
                                         self.bus, main=main_command(), cli=cli_command())

        # What every brain spent and what the cheaper routes saved (assistant/usage).
        self.usage = None
        if settings.usage.enabled:
            from .usage import UsageService

            def under_base(value: str) -> Path:
                path = Path(os.path.expandvars(value)).expanduser()
                return path if path.is_absolute() else settings.base_dir / path

            self.usage = UsageService(under_base(settings.usage.db_path), self.bus,
                                      under_base(settings.sessions.folder),
                                      settings.base_dir / "data" / "routes.json", automations)
            if self.server:
                self.server.usage = self.usage

        self.promotion = None
        if settings.promotion.enabled:
            from .automation.promotion import PromotionStore

            store_path = Path(os.path.expandvars(settings.promotion.store_path)).expanduser()
            self.promotion = PromotionStore(
                store_path if store_path.is_absolute() else settings.base_dir / store_path,
                auto_after=settings.promotion.auto_after, ask_min_turns=settings.promotion.ask_min_turns,
                ask_min_cost_usd=settings.promotion.ask_min_cost_usd,
                ask_min_seconds=settings.promotion.ask_min_seconds)

        # Model-based agents (Groq, OpenRouter) act through Nova's own abilities.
        from .agents.tools import ToolContext

        # How past jobs went, fed back on the next similar request (docs/recipes.md).
        self.recipes = None
        if settings.recipes.enabled:
            from .recipes import RecipeService

            db = Path(os.path.expandvars(settings.recipes.db_path)).expanduser()
            self.recipes = RecipeService(db if db.is_absolute() else settings.base_dir / db,
                                         self.bus, settings.recipes)

        # Several pieces of work for one request, answered once (assistant/orchestrate).
        # The dispatcher is the one thing it needs from here: a spawned backend per step,
        # started through the existing task pool so each step gets its own canvas lane.
        self.orchestrator = None
        if settings.orchestrate.enabled:
            from .orchestrate import Orchestrator

            def dispatch(prompt: str, label: str) -> str | None:
                backend = self.registry.backends.get(settings.orchestrate.backend)
                if backend is None or not backend.is_available():
                    backend = self.registry.current
                return self.runner.start(backend.spawn(), prompt, label)

            narrator = None
            if settings.narrator.enabled and settings.narrator.groups:
                from .persona.narrator import Narrator

                voice = Narrator(ask=self._narrate, settings=settings.narrator,
                                 log=lambda text: self.bus.log(text))
                narrator = lambda plain: voice.say_it_better(plain, settings.narrator.max_chars)
            self.orchestrator = Orchestrator(dispatch, max_fanout=settings.orchestrate.max_fanout,
                                             narrate=narrator)

        # Skills are read from disk once: only the frontmatter, so eighteen of them cost
        # a few milliseconds. The documents themselves are loaded on demand by read_skill.
        installed_skills: dict = {}
        if settings.skills.enabled:
            from .agents import skills as skill_registry

            roots = [Path(os.path.expandvars(p)).expanduser() for p in settings.skills.paths]
            installed_skills = skill_registry.discover(
                [r if r.is_absolute() else settings.base_dir / r for r in roots])
            if installed_skills:
                self.bus.log(f"{len(installed_skills)} skills available: {skill_registry.names(installed_skills)}")

        self.registry.attach_tools(ToolContext(
            local_system=self.local_system, automations=automations,
            delegate=self._delegate_to_claude, delegate_agy=self._delegate_to_agy,
            workspace=settings.workspace,
            runner=self.runner, capture=self.capture, publisher=self.publisher, goals=self.goals,
            schedule=self.schedule, afterthought=self.afterthought, proactive=self.proactive, social=self.social,
            watcher=self.watcher,
            skills=installed_skills, skill_limit=settings.skills.read_limit,
            capture_settings=settings.capture, orchestrator=self.orchestrator, plan=self.plan,
            profile=self.profile, assistant_name=settings.assistant.name,
            browser=settings.browser.enabled, notifications=self.notifications,
            terminal=self._terminal(settings),
        ))
        # Research reports through fixed, fact-checked steps (assistant/research), on the
        # brain [research] names; without that brain the tool is simply not offered.
        research = getattr(settings, "research", None)
        brain = self.registry.backends.get(getattr(research, "brain", "nvidia")) if research else None
        if research is not None and research.enabled and brain is not None and brain.is_available() \
                and hasattr(brain, "context"):
            from .driver.hand import current_task
            from .research import researcher

            brain.context.researcher = researcher(
                brain, research, settings.base_dir, self.local_system,
                progress=lambda step, text: self.bus.log(f"Research: {step} done ({text})"),
                doing=lambda text: current_task() and self.bus.publish("phase", task=current_task(), phase=text))

        # Whose voice: only yours, once it has learned it (assistant/audio/voiceid.py).
        # Building this loads nothing; the model is only opened for a voiceprint.
        self.voice_id = None
        self.creator_voice = None
        if settings.voice_id.enabled:
            from .audio.voiceid import VoiceID

            def from_data(value: str) -> Path:
                path = Path(os.path.expandvars(value)).expanduser()
                return path if path.is_absolute() else settings.base_dir / path

            self.voice_id = VoiceID(from_data(settings.voice_id.model), from_data(settings.voice_id.profile),
                                    from_data(settings.voice_id.log), threshold=settings.voice_id.threshold,
                                    enforce=settings.voice_id.enforce)
            from .audio.voiceid import CreatorVoice

            # Whose voice created Nova. The file is only on the creator's machine, so on
            # any other this object exists and knows nothing (persona/creator.py).
            self.creator_voice = CreatorVoice(from_data(settings.voice_id.creator_profile),
                                              settings.voice_id.creator_threshold)

        self.controller = Controller(
            settings, self.bus, self.speaker, self.registry, self.plan, self.runner,
            request_quit=self.quit, show_canvas=self.show_canvas, local=local_commands, automations=automations,
            profile=self.profile, history=self.history.store if self.history else None,
            promotion_store=self.promotion,
            phone=self.phone,
            goals=self.goals,
            recipes=self.recipes,
            ladders=self.ladders,
            voice_id=self.voice_id,
            orchestrator=self.orchestrator,
            watcher=self.watcher,
            capture=self.capture,
            publisher=self.publisher,
            capture_settings=settings.capture,
        )
        self.controller.creator_voice = self.creator_voice   # "I created you" is checked by voice
        self.controller.hide_canvas = self.hide_canvas
        self.controller.notifications = self.notifications   # "what did I miss", answered locally
        # The online brains' terminal: its commands show in the live view, and a run that
        # worked becomes a proposed automation (assistant/driver/promote.py).
        self.controller.terminal = getattr(self, "terminal", None)
        if self.controller.terminal is not None:
            self.controller.terminal.bus = self.bus
        # The owner's standing rule: a project posted on LinkedIn also gets its portfolio
        # articles. The showcase calls this right after it stages a project post.
        showcase = getattr(self.publisher, "showcase", None) if self.publisher else None
        if showcase is not None and settings.articles.enabled and settings.articles.auto:
            showcase.on_drafted = lambda project, text: self.bus.log(
                self.controller.start_articles(project.name, project.path, text))
        if self.voice_id is not None:
            self.voice_id.on_enrol_progress = self.controller.voice_progress
            self.voice_id.on_enrolled = self.controller.say
        self.profile.on_change(self._apply_profile)
        self.profile.announce()  # agents, speech words and the canvas get the saved profile
        self.controller.restore_queue(self._saved_queue)
        self.controller.today, self.controller.schedule = self.today, self.schedule
        self.controller.afterthought = self.afterthought
        self.controller.proactive = self.proactive
        if self.server is not None:
            self.server.afterthought = self.afterthought
        # Needs you: one list of every decision waiting on the owner (assistant/inbox.py).
        from .inbox import InboxService
        from .intents import match_intent as _match_intent

        # Not self.inbox: that name is the request queue every input goes through.
        self.needs_you = InboxService(self.bus, publisher=self.publisher,
                                  automations=getattr(self.automations, "folder", None) if self.automations else None,
                                  matches_intent=_match_intent)
        if self.server:
            self.server.inbox = self.needs_you
            self.server.publisher = self.publisher
            self.server.schedule = self.schedule
            self.server.overlay = self
            from .connections import ConnectionsService
            from .paths import APP_DIR

            # Keys go where load_settings reads them from: next to config.toml.
            env_dir = getattr(settings, "base_dir", None) or APP_DIR
            self.server.connections = ConnectionsService(settings, Path(env_dir) / ".env", social=self.social)
            self.server.directory = self.proactive.directory if self.proactive else None
        self._wire_clarify()
        self._greeting = threading.Lock()
        if self.local_system:
            self.controller.publish_quick_actions()  # the chips are there before the first request

    def _wire_clarify(self) -> None:
        """Questions a job is blocked on (assistant/clarify): one service, every channel.
        Spoken only when someone is at the machine and nothing is playing; the panel
        beside the orb opens itself; Needs-you lists it; the tools and `nova ask` ask it."""
        from .clarify import ClarifyService

        def attended() -> bool:
            from .awareness.collector import idle_seconds

            return idle_seconds() < 300

        def media_playing() -> bool:
            import sys

            if not sys.platform.startswith("linux"):
                return False
            from .linux import media

            return any(media.status(p) == "Playing" for p in media.players())

        def show() -> None:
            windows = getattr(self.server, "windows", None) if self.server else None
            if windows is not None:
                windows("panel", "show")

        self.clarify = ClarifyService(self.bus, say=self.controller.say, attended=attended,
                                      media_playing=media_playing, show=show)
        self.controller.clarify = self.clarify
        self.needs_you.clarify = self.clarify
        self.needs_you.asking = self.controller.asking
        self.needs_you.reply = lambda word: self.submit(word, "canvas")
        self.bus.subscribe("clarify", lambda event: self.needs_you.refresh())
        if self.server:
            self.server.clarify = self.clarify
        for backend in self.registry.backends.values():
            context = getattr(backend, "context", None)
            if context is not None:
                context.clarify = self.clarify
                if getattr(context, "terminal", None) is not None:
                    context.terminal.clarify = self.clarify   # "may I delete...?" is asked by voice

    def _restore_previous_session(self, settings: Settings) -> None:
        """Conversation and plan survive a restart (Nova is meant to run for days)."""
        if not settings.sessions.enabled:
            return
        path = settings.base_dir / "data" / "state.json"
        saved = store.load(path)
        if saved:
            self._saved_queue = self.state.restore(saved)
            steps = saved.get("plan", {}).get("steps") or []
            if steps:
                self.plan.title = saved["plan"].get("title", "")
                self.plan.steps = [PlanStep(s["text"], s.get("status", "pending"), s.get("after", []))
                                   for s in steps]
                self.bus.publish("plan", **self.plan.to_dict())  # draw it on the canvas right away
        self.state.saver = store.Saver(path, self.state.persisted)

    def _delegate(self, backend_name: str, task: str, missing: str) -> str:
        """Run a task in one of the CLI agents and return its reply.

        Shared by both delegates, because the only real difference between them is
        which brain is better at the job: Antigravity for reading around a subject and
        pulling content off the web, Claude Code for writing code and automations.
        Splitting the two is what stops every errand costing a Claude turn.
        """
        backend = self.registry.backends.get(backend_name)
        if backend is None:
            return missing

        # A session already in a turn gets no second message: the two would share one
        # reply stream, and one job would wait forever for an answer the other took.
        spawned = getattr(backend, "busy", False)
        if spawned:
            backend = backend.spawn()

        def on_event(event) -> None:
            self.bus.publish("agent", kind=event.kind, backend=backend.label,
                             tool=event.tool, text=event.text[:400])

        from .agents import failover

        answered = backend
        try:
            # No check first: a brain that can't answer hands the job to the other one.
            answered, result = failover.run(
                backend, task, on_event, self.runner.cancel_event, self.registry.backends,
                lambda failed, partner, why: self.bus.log(f"{failed.label} couldn't take it; {partner.label} is doing it"))
        finally:
            if spawned:
                backend.close()   # a one-job session: don't leave its process running
            if answered is not backend:
                answered.close()
        backend = answered
        # Not through the runner, so no result event: say what it cost, or the usage
        # ledger never sees a Claude turn a free model handed over (assistant/usage).
        self.bus.publish("usage", backend=backend.label, data=result.data, request=task,
                         ok=result.ok, text=result.summary or "", seconds=result.seconds)
        if result.cancelled:
            return "Cancelled."
        return result.summary or (f"{backend.label} finished." if result.ok
                                  else f"{backend.label} hit a problem.")

    def _terminal(self, settings):
        """The online brains' terminal (assistant/driver): one checked bash shell per task."""
        conf = getattr(settings, "driver", None)
        if conf is None or not conf.enabled or not sys.platform.startswith("linux"):
            return None
        from .driver.hand import Terminal
        from .paths import APP_DIR

        self.terminal = Terminal(Path.home(), write_roots=[Path(os.path.expanduser(p)) for p in conf.write_roots],
                                 log_dir=APP_DIR / "data" / "driver", step_timeout=conf.step_timeout,
                                 output_chars=conf.output_chars, auto=conf.auto)
        return self.terminal

    def _delegate_to_claude(self, task: str) -> str:
        return self._delegate("claude", task, "Claude Code isn't installed on this machine.")

    def _delegate_to_agy(self, task: str) -> str:
        return self._delegate("antigravity", task, "Antigravity isn't installed on this machine.")

    # -- input ------------------------------------------------------------------
    # -- Nova over another app (assistant/screen_context.py) ---------------------------
    def open_overlay(self, context: dict) -> None:
        """Called by the shell's hotkey with what was on screen, before Nova shows."""
        self.overlay_context = context
        self.controller.overlay_thread = []   # a new summon starts a new thread
        shown = {k: context.get(k) for k in ("process", "title", "rects", "focus_rect", "monitor", "private")}
        shown["has_selection"] = bool(context.get("selection"))
        shown["selection"] = (context.get("selection") or "")[:400]
        self.bus.publish("overlay", open=True, rev=int(time.time() * 1000), context=shown,
                         question="", answer="", choices=[])

    def overlay_ask(self, text: str) -> None:
        from .screen_context import describe

        text = (text or "").strip()
        if not text:
            return
        context = getattr(self, "overlay_context", None) or {}
        # One thread per summon: the last question and its answer join the ones before, so
        # "point me to it" knows what "it" is, whichever brain takes the follow-up.
        thread = self.controller.overlay_thread
        last = self.state.value("overlay", {}) or {}
        if last.get("question") and last.get("answer"):
            thread.append((str(last["question"]), str(last["answer"])))
            del thread[:-OVERLAY_THREAD]
        if context:
            described = describe(context)
            if thread:
                earlier = "\n".join(f"They asked: {q}\nYou answered: {a[:400]}" for q, a in thread)
                described = f"{described}\n\nEarlier in this same overlay, about the same screen:\n{earlier}"
            self.controller.screen_context = (text, described)
        else:
            self.controller.screen_context = None
        self.bus.publish("overlay", question=text, answer="", choices=[])
        self.submit(text, "overlay")

    def close_overlay(self) -> None:
        self.bus.publish("overlay", open=False)
        shell = getattr(self, "shell", None)
        if shell is not None:
            shell.hide_overlay()

    def submit(self, text: str, source: str, origin: str = "desktop", brain: str = "") -> None:
        """`source` is how it arrived (voice, keyboard, canvas); `origin` is which
        machine it came from, so the answer knows where to go back to. `brain` pins
        the agent that takes it, for a standing goal only one of them can do."""
        text = text.strip()
        if not text:
            return
        if self.controller.try_urgent(text, source, origin):
            return
        self.inbox.put((source, text, origin, brain))

    def _keyboard_loop(self) -> None:
        while not self._quit.is_set():
            try:
                line = self.console.input("[bold green]you>[/] ")
            except (EOFError, KeyboardInterrupt):
                self.quit()
                return
            self.submit(line, "keyboard")

    def _work_loop(self) -> None:
        while not self._quit.is_set():
            try:
                source, payload, origin, *pinned = self.inbox.get(timeout=0.25)
            except queue.Empty:
                continue
            try:
                if source == "agent_done":
                    self.controller.on_agent_finished(*payload)
                else:
                    self.controller.handle(payload, source, origin, brain=pinned[0] if pinned else "")
            except Exception as exc:  # one bad request must not stop the assistant
                self.bus.log(f"Error handling '{payload}': {exc}", "error")
            if self.text_mode:
                self.bus.status("idle")

    # -- actions used by the UI shell and voice commands ---------------------------
    def hide_canvas(self) -> bool:
        """ "Hide yourself": the main window goes, Nova keeps listening."""
        if self.shell and not getattr(self.shell, "mini", None):
            self.shell.hide()
            return True
        if self.shell:
            self.shell.window_action("panel", "hide")
            return True
        return False

    def show_canvas(self) -> bool:
        """A second launch (the app grid, the dock) asking the running Nova to show itself.
        In widgets mode that opens the floating button's task panel, not the full window."""
        if self.shell:
            if getattr(self.shell, "mini", None):
                self.shell.window_action("orb", "show")
                self.shell.window_action("panel", "show")
            else:
                self.shell.show()
            return True
        if self.server:
            webbrowser.open(self.server.open_url)
            return True
        return False

    def toggle_mute(self) -> bool:
        """Returns True when the microphone is now muted."""
        if not self.mic:
            return False
        if self.mic.muted.is_set():
            self.mic.muted.clear()
            self.bus.log("Microphone on.")
        else:
            self.mic.muted.set()
            self.bus.status("idle")
            self.bus.log("Microphone muted.")
        return self.mic.muted.is_set()

    def cancel_task(self) -> None:
        self.controller.handle("cancel all tasks" if len(self.runner.active) > 1 else "cancel the task", "canvas")

    def quit(self) -> None:
        self._quit.set()
        if self.shell:
            self.shell.stop()

    # -- lifecycle --------------------------------------------------------------
    def run(self) -> None:
        dashboard = self._start_outputs()
        self._report_environment()
        if self.local_system:
            self.local_system.start_background_indexing()
        if self.notifications is not None:
            threading.Thread(target=self.notifications.start, name="notifications-start", daemon=True).start()

        threading.Thread(target=self._work_loop, name="controller", daemon=True).start()
        # Launch the agent session now so the first request doesn't wait for start-up.
        threading.Thread(target=self.registry.current.start, name="agent-start", daemon=True).start()
        if self.text_mode and sys.stdin is not None:
            threading.Thread(target=self._keyboard_loop, name="keyboard", daemon=True).start()
        if self.text_mode or not self.settings.speech.enabled:
            self._greet()
        else:
            # Loading Whisper takes seconds: do it off the main thread so the UI appears at once.
            threading.Thread(target=self._start_microphone, name="mic-start", daemon=True).start()

        try:
            if self.mode in ("window", "tray", "widgets") and self.server:
                from .ui.shell import AppShell

                self.shell = AppShell(self, self.server.open_url, start_hidden=self.mode in ("tray", "widgets"),
                                      widgets=self.mode == "widgets")
                self.shell.run()  # blocks on the main thread until quit
                self._quit.set()
            else:
                while not self._quit.wait(0.25):
                    pass
        except KeyboardInterrupt:
            pass
        finally:
            self.runner.cancel()
            if self.state.saver:
                self.state.saver.flush()
            if self.history:
                self.history.stop()  # write what's queued and end the session
            self.registry.close()
            if self.automations:
                self.automations.runner.close()  # disconnect from Edge (its window stays open)
            if dashboard:
                dashboard.stop()
            if self.ambient:
                self.ambient.stop()
            if self.awareness:
                self.awareness.stop()
            if self.journal:
                self.journal.stop()
            if self.goals:
                self.goals.stop()
            if self.proactive:
                self.proactive.stop()
            if self.social:
                self.social.stop()
            if self.schedule:
                self.schedule.stop()
            if self.afterthought:
                self.afterthought.stop()
            if self.notifications is not None:
                self.notifications.stop()
            if self.today:
                self.today.stop()
            if self.capture and self.capture.running:
                self.capture.stop()  # a half-written recording is worse than a short one
            if getattr(self, "needs_you", None):
                self.needs_you.stop()
            if self.publisher:
                if self.publisher.showcase is not None:
                    self.publisher.showcase.stop()
                self.publisher.close()
            if self.recipes:
                self.recipes.close()
            if self.server:
                self.server.stop()

    def _narrate(self, prompt: str) -> str:
        """Ask a free chat backend to say an activity summary in plain words.

        It is handed the same compact rows the canvas shows and nothing else. When no
        free backend is configured this returns "" and the factual summary stands.
        """
        for name in ("groq", "openrouter", "nvidia"):
            backend = self.registry.backends.get(name)
            if backend is None or not backend.is_available():
                continue
            twin = backend.spawn()
            twin.key_lane = "background"   # narration never spends the conversation's key
            result = twin.run(prompt, lambda event: None, threading.Event())
            if result.ok and result.summary.strip():
                return result.summary.strip()
        return ""

    def _apply_profile(self, profile) -> None:
        self.registry.apply_profile(profile, self.journal.context() if self.journal else "")
        if self.transcriber is not None and hasattr(self.transcriber, "hotwords"):
            self.transcriber.hotwords = self._hotwords() or None

    def _hotwords(self) -> str:
        """Whisper's hint: the profile's names, then command verbs, apps and recent songs."""
        from .commands import hotwords

        base = self.profile.hotwords(self.settings.assistant.wake_word)
        try:
            apps = [hit.name for hit in self.local_system.top("app", 30)] if self.local_system else []
        except Exception:
            apps = []
        catalogue = self.controller._catalogue() if getattr(self, "controller", None) else None
        return hotwords.combine(base, hotwords.extra_words(catalogue, apps, hotwords.played(self.played_path)))

    @property
    def played_path(self) -> Path:
        return self.settings.base_dir / "data" / "played.json"

    def _greet(self, reason: str = "start") -> None:
        """Say hello the way a person would: today's weather, news, markets and plans,
        written fresh by a free model every time (assistant/today/greeting.py).

        Runs on its own thread: fetching and wording take a second or two, and the
        window and microphone must not wait for them."""
        self.bus.log(f"Ready in {time.perf_counter() - STARTED_AT:.1f}s after launch.")
        threading.Thread(target=self._say_greeting, args=(reason,), name="greeting", daemon=True).start()

    def on_window_shown(self) -> None:
        """The window came up from the tray: greet again if it has been a while."""
        if self.today and self.settings.today.greet:
            last = float(self.today.state().get("greeted_at") or 0)
            if time.time() - last >= self.settings.today.greet_again_hours * 3600:
                self._greet("shown")

    def _say_greeting(self, reason: str) -> None:
        if not self._greeting.acquire(blocking=False):
            return   # one greeting at a time: startup and a window restore can race
        if self.today and self.settings.today.greet and self.today.greeted():
            # Restarted, or shown again, in the same part of the day: one hello is enough.
            self.bus.log("already greeted this part of the day; staying quiet")
            self._greeting.release()
            return
        try:
            text, mail = self._compose_greeting()
            waiting = len(self.controller.waiting)
            if waiting:
                text += (f" {waiting} request{'s were' if waiting != 1 else ' was'} still waiting from last time: "
                         "say resume to start, or clear the queue.")
            self.controller.say(text)
            if mail:
                self._mail_digest()
        except Exception as error:   # a greeting must never stop Nova starting
            self.bus.log(f"greeting failed: {error}", "warn")
            name = f" {self.profile.preferred_name}" if self.profile.preferred_name else ""
            self.controller.say(f"Hi{name}. What do you need?")
        finally:
            self._greeting.release()

    def _compose_greeting(self) -> tuple[str, bool]:
        """(words to say, whether the day's mail check follows)."""
        user = self.profile.preferred_name or ""
        if not (self.today and self.settings.today.greet):
            wake = self.settings.assistant.wake_word
            return (f"Hi{' ' + user if user else ''}, I'm {self.settings.assistant.name}. Tell me what to do."
                    + (f" Say {wake} to get my attention." if wake else "")), False
        from datetime import datetime, timedelta

        from .today import greeting

        self.today.refresh_if_stale(10 * 60)
        state = self.today.state()
        now = datetime.now()
        today = now.date().isoformat()
        claude = self.registry.backends.get("claude")
        mail = bool(self.settings.today.mail_on_first_open and state.get("mail_day") != today
                    and claude is not None and claude.is_available())
        schedule = self.schedule.lines(now, datetime(now.year, now.month, now.day) + timedelta(days=1), 5) \
            if self.schedule else []
        facts = self.today.facts()
        recent = list(state.get("recent", []))
        text = self._compose(greeting.instructions(user, recent, mail), greeting.facts_prompt(facts, schedule))
        if not text:
            text = greeting.fallback(facts, user, schedule, mail)
        self.today.remember(greeted_at=time.time(), recent=(recent + [text])[-6:],
                            **({"mail_day": today} if mail else {}))
        self.today.greeting_said(now)
        return text, mail

    def _compose(self, instructions: str, prompt: str) -> str:
        """One tool-free turn on a free model, on the background key. "" if none answers."""
        for name in ("groq", "openrouter", "nvidia"):
            backend = self.registry.backends.get(name)
            if backend is None or not backend.is_available() or not hasattr(backend, "talk"):
                continue
            twin = backend.spawn()
            twin.key_lane = "background"
            twin.talk = instructions
            result = twin.run(prompt, lambda event: None, threading.Event())
            if result.ok and result.summary.strip():
                return result.summary.strip()
        return ""

    def _mail_check(self, since: float, quiet: bool = True, period: str = "") -> bool:
        """Important mail since a time, read by assistant/mail: the Gmail API and rules,
        no model. Says what matters (or nothing, when quiet and nothing does). False when
        Gmail isn't signed in, so the caller can do it some other way."""
        from . import mail

        if not mail.available():
            # Once a day out loud; otherwise only in the log.
            state = self.today.state() if self.today is not None else {}
            if time.time() - float(state.get("mail_auth_said_at") or 0) > 86400 and self.today is not None:
                self.today.remember(mail_auth_said_at=time.time())
                self.controller.announce("I can't check your mail: Gmail isn't connected. "
                                         "Run nova mail auth once and I'll take it from there.")
            self.bus.log("mail check skipped: Gmail isn't signed in (python main.py mail auth)", "warn")
            return False
        text, verdicts = mail.check(since, quiet=quiet, period=period)
        self.bus.log(f"mail check: {len(verdicts)} important, by script (no model)")
        if verdicts:
            from .mail import triage

            self.bus.log("important mail:\n" + triage.screen(verdicts))
        if text != mail.triage.QUIET:
            self.controller.announce(text)
        return True

    def _mail_digest(self) -> None:
        """The day's first look at the mail: the script when Gmail is signed in, Claude
        otherwise. The hourly mail goal then carries on from here instead of re-reading
        the same mail."""
        state = self.today.state()
        since = int(state.get("mail_digest_at") or time.time() - 86400)
        self.today.remember(mail_digest_at=time.time())
        if self.goals:
            self.goals.defer_matching("Gmail")
        try:
            if self._mail_check(since, quiet=False, period=" since you last looked"):
                return
        except Exception as error:
            self.bus.log(f"mail digest by script failed ({error}); asking Claude", "warn")
        self.submit(
            f"Go through my Gmail for everything that arrived since {since} (search: after:{since}). "
            "Tell me the important ones in two to four spoken sentences: who it's from and what it needs, "
            "most urgent first. Skip newsletters, promotions and automated noise. If nothing important came "
            "in, say so in one relaxed sentence. Only read: don't reply, send, archive, label or delete anything.",
            "goal", brain="claude")

    def widget_facts(self) -> dict:
        """What the widgets panel shows besides your requests: today, this laptop, what's
        playing and what came in. Everything here is local and model-free, so the panel can
        refresh it freely; each part respects its permission."""
        facts: dict = {}
        if self.today is not None:
            try:
                facts["today"] = self.today.card()
            except Exception:
                facts["today"] = ""
        if sys.platform.startswith("linux"):
            from .linux import media, system_status

            try:
                report = system_status.report(include_processes=True)
                busiest = (report.get("busiest") or {}).get("cpu") or []
                facts["laptop"] = {"said": system_status.spoken(report), "battery": report.get("battery"),
                                   "cpu": (report.get("load") or {}).get("busy_percent"),
                                   "temp": (report.get("load") or {}).get("cpu_temp_c"),
                                   "memory": (report.get("memory") or {}).get("used_percent"),
                                   "disk_free_gb": (report.get("disk") or {}).get("free_gb"),
                                   "network": ", ".join(c["name"] for c in (report.get("network") or {}).get("connections", [])),
                                   "busy": [b["name"] for b in busiest[:3]]}
            except Exception:
                pass
            facts["playing"] = media.now_playing()
        if self.notifications is not None:
            rows = self.notifications.recent(240, 6)
            facts["came_in"] = {"count": len(self.notifications.recent(240, 200)),
                                "items": [{"app": r["app"], "title": r["title"], "at": r["at"]} for r in rows[::-1]]}
        return facts

    def _resume_watcher(self, settings, state_path: Path):
        """Back on a project after a while: offer to pick up the last session there."""
        if not getattr(settings.afterthought, "resume", True):
            return None
        from .afterthought.resume import ResumeWatcher

        from .afterthought.resume import groq_brief

        def think(text: str):
            groq = getattr(getattr(settings, "agents", None), "groq", None)
            key = self.controller._classifier_key() if groq is not None else ""
            return groq_brief(key, getattr(groq, "model", ""))(text) if key else None

        return ResumeWatcher(
            offer=lambda question, request, answered: self.controller.offer(question, request, answered),
            can_speak=self._free_to_speak, state_path=state_path,
            log=lambda text: self.bus.log(text), think=think)

    def _proactive(self, settings, data: Path):
        from .agents import web
        from .afterthought import capture
        from .driver.loop import ChatBrain
        from .paths import APP_DIR
        from .proactive import ProactiveService, notion

        notion.ENV_FILE = APP_DIR / ".env"

        def present() -> tuple[bool, str]:
            front = capture.foreground()
            return capture.idle_seconds() < 120, front[1] if front else ""

        return ProactiveService(
            settings.proactive, data, self.bus, compose=self._compose,
            brain=lambda: ChatBrain(settings.proactive.brain, settings), web=web,
            offer=lambda question, request, answered: self.controller.offer(question, request, answered),
            announce=lambda text: self.controller.announce(text),
            submit=lambda text: self.submit(text, "goal"),
            can_speak=self._free_to_speak, busy=lambda: bool(self.runner.running or not self.inbox.empty()),
            waking=lambda: self.goals.waking() if self.goals else True, present=present,
            agenda=self.schedule.lines if self.schedule else None,
            open_file=lambda path: subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL,
                                                    stderr=subprocess.DEVNULL, start_new_session=True),
            mail_just_read=lambda: bool(self.today) and
            time.time() - float(self.today.state().get("mail_digest_at") or 0) < 2 * 3600)

    def _tray_note(self, text: str) -> None:
        tray = getattr(getattr(self, "shell", None), "tray", None)
        if tray is not None:
            try:
                tray.notify(text, self.settings.assistant.name)
            except Exception:
                pass

    def _free_to_speak(self) -> bool:
        """An unprompted memory may only be spoken into silence: not over a reply, a task,
        a conversation, or a question Nova is still waiting on."""
        c = self.controller
        return not (self.speaker.is_busy or self.runner.running or c.talk is not None
                    or c._pending_offer is not None or not self.inbox.empty())

    def _remind(self, text: str) -> None:
        """A reminder goes everywhere at once: out loud, the tray, the phone."""
        self.controller.announce(text)
        tray = getattr(getattr(self, "shell", None), "tray", None)
        if tray is not None:
            try:
                tray.notify(text, self.settings.assistant.name)
            except Exception:
                pass
        if self.settings.schedule.phone and self.phone is not None and self.phone.configured:
            threading.Thread(target=self._remind_phone, args=(text,), daemon=True).start()

    def _remind_phone(self, text: str) -> None:
        try:
            self.phone.call("notify", {"title": self.settings.assistant.name, "text": text})
        except Exception as error:
            self.bus.log(f"reminder didn't reach the phone: {error}", "warn")

    def _start_outputs(self):
        dashboard = None
        if self.text_mode or self.mode != "browser" or not self.settings.ui.terminal_dashboard:
            from .ui.console import LinePrinter

            LinePrinter(self.bus, self.settings.assistant.name, self.console)
        else:
            from .ui.console import TerminalDashboard

            dashboard = TerminalDashboard(self.state, self.console)
            dashboard.start()

        if self.ambient:
            self.ambient.start()
        if self.awareness:
            if self.proactive:
                from .proactive import presence

                self.awareness.collector.spot = presence.Spotter(self.proactive.directory.projects, presence.front_page,
                                                                 presence.front_pid)
            self.awareness.start()
        if self.journal:
            self.journal.start()
        if self.goals:
            self.goals.start()
        if self.today:
            self.today.start()
        self.needs_you.proactive = self.proactive
        self.needs_you.start()
        if self.social:
            self.social.start()
        if self.proactive:
            self.proactive.social = self.social
            self.proactive.start()
        if self.publisher is not None:
            self.publisher.notify = self._tray_note
            self.publisher.start()          # sends scheduled posts when their time comes
            if self.publisher.showcase is not None:
                self.publisher.showcase.start()
        if self.schedule:
            self.schedule.start()
        if self.afterthought:
            self.afterthought.start()
        if self.usage:
            self.usage.start()
        if self.server:
            try:
                self.server.start()
                self.bus.log(f"Canvas: {self.server.url}")
                if self.mode == "browser" and self.settings.ui.open_browser:
                    webbrowser.open(self.server.open_url)
            except OSError as exc:
                self.bus.log(f"Canvas server failed to start on port {self.settings.ui.web_port}: {exc}", "warn")
                self.server = None
        return dashboard

    def _start_microphone(self) -> None:
        from .audio.microphone import MicrophoneListener
        from .audio.transcriber import make_transcriber

        transcriber = make_transcriber(self.settings.speech, self.bus,
                                       hotwords=self._hotwords() or None)
        self.transcriber = transcriber
        self.mic = MicrophoneListener(self.settings.speech, transcriber, self.speaker, self.bus,
                                      on_utterance=lambda t: self.submit(t, "voice"), voice=self.voice_id)
        self.mic.start()
        self._greet()

    def _report_environment(self) -> None:
        available = ", ".join(f"{n} {'✓' if ok else '✗'}" for n, ok in self.registry.availability().items())
        mode = self.settings.agents.claude.permission_mode
        self.bus.log(f"Agent CLIs: {available}. Using {self.registry.current.label} (Claude permission mode: {mode}).")
        self.bus.log(f"Agents work in {self.settings.workspace}")
