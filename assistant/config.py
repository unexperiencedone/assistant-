"""Typed settings loaded from config.toml, with defaults for every key."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

from .paths import APP_DIR

DEFAULT_CONFIG = APP_DIR / "config.toml"


@dataclass
class AssistantSettings:
    name: str = "Nova"
    # Who the assistant says made it. Whatever runs underneath is an implementation
    # detail; this is the answer to "who are you" (assistant/persona/).
    maker: str = "Kaiketsu Tech"
    # The person who created the assistant: the fixed answer to "who created you". A claim
    # to be that person is settled by voice, never by this name (persona/creator.py).
    creator: str = ""
    # Catch a known script said a different way (assistant/matching.py), and when the
    # rules cannot decide, let a free Groq model choose between a script and the agent.
    loose_matching: bool = True
    loose_classifier: bool = True
    # Point at buttons on the real screen ("how do I present my screen?") and press them
    # ("do it", "present my screen"): assistant/pointing.py. GNOME only.
    pointing: bool = True
    wake_word: str = "nova"
    wake_aliases: list[str] = field(default_factory=list)  # extra spellings Whisper produces for the wake word
    # Every "was that said to Nova?" decision on speech, one JSON line each
    # (assistant/addressing.py). "" turns the log off.
    addressing_log: str = "data/addressing.jsonl"
    # Speak without "Nova" -- only while voice ID is enrolled and enforcing, so it is
    # always the owner speaking. Without the wake word Nova acts on commands and clear
    # requests and keeps an ongoing conversation going; side chatter is ignored.
    wake_word_optional: bool = False
    # When you may answer without the wake word: "questions" (after "Hey Nova" on its own,
    # or when Nova asked you something), "always" (after every reply), or "off".
    follow_up: str = "questions"
    follow_up_seconds: float = 8
    filler_after_seconds: float = 1.5


@dataclass
class CommandSettings:
    """Commands by meaning (assistant/commands, commands.toml at the repo root)."""
    enabled: bool = True
    path: str = "commands.toml"
    # Ask the free model for a frame when the rules cannot tell. Off: rules only.
    model: bool = True
    # The owner's usual sites, by the name he says: "open the news" opens the first.
    sites: dict[str, str] = field(default_factory=dict)


@dataclass
class SpeechSettings:
    enabled: bool = True  # false: no microphone (type in the canvas instead)
    engine: str = "whisper"
    whisper_model: str = "base.en"
    whisper_device: str = "auto"
    whisper_compute_type: str = "int8"
    language: str = "en"
    energy_threshold: int = 300
    pause_threshold: float = 1.0          # silence that ends a phrase
    continuation_seconds: float = 0.7     # after a phrase, keep listening this long for more
    incomplete_wait_seconds: float = 4.0  # total wait when the sentence sounds unfinished
    phrase_time_limit: float = 30
    min_avg_logprob: float = -1.0         # Whisper confidence below this is treated as noise (see audio/gate.py)
    microphone: str = ""                  # Linux: part of an input's name ("Digital Microphone"); "" = the default, unless it hears nothing
    barge_in: bool = True                 # talk over Nova and it stops to listen (Linux, PipeWire echo cancellation)
    barge_in_ms: int = 250                # how much continuous speech counts as an interruption


@dataclass
class VoiceSettings:
    """How Nova sounds. Local by default; a neural voice when one is configured.

    The long-standing rule here was local-only, because a free cloud voice that
    rate-limits mid-reply leaves the assistant silent halfway through a sentence. The
    rule was about that failure rather than about the cloud, so `fish` is allowed on one
    condition: every sentence it cannot deliver is spoken by SAPI instead, immediately.
    A voice that changes partway through is odd for a moment; silence is a bug."""
    engine: str = "auto"  # auto | sapi (Windows) | local (Piper/speech-dispatcher on Linux) | pyttsx3 | fish
    rate: int = 0
    volume: int = 100
    voice_contains: str = ""
    # Linux's local voice (linux/nova_linux/voices.py): a Piper model name, downloaded once
    # into data/models/piper, or "spd" for speech-dispatcher. SAPI plays this part on Windows.
    local_voice: str = "en_US-lessac-medium"
    # Fish Audio S2.1 (assistant/audio/fish.py). The key lives in .env, never here.
    fish_key_env: str = "FISH_AUDIO_S2.1_PRO"
    fish_model: str = "s2.1-pro-free"
    fish_voice: str = ""        # a reference_id from fish.audio; empty = Fish picks one per request
    fish_temperature: float = 0.6   # 0..1: lower keeps one voice steadier across lines
    fish_top_p: float = 0.7
    fish_timeout: float = 20
    # Repeated lines are synthesised once and read off disk afterwards: instant, and it
    # leaves the free allowance for sentences that are actually new.
    fish_cache: str = "data/tts-cache"
    # Every distinct sentence Nova has ever spoken, kept forever, was 33 MB and climbing
    # with nothing to stop it. Least-recently-played clips go first (see FishSpeaker._sweep).
    fish_cache_mb: int = 200


@dataclass
class ClaudeAgentSettings:
    executable: str = "claude"
    permission_mode: str = "auto"
    allowed_tools: list[str] = field(default_factory=list)
    model: str = ""


@dataclass
class AntigravityAgentSettings:
    executable: str = "agy"
    mode: str = "accept-edits"
    skip_permissions: bool = False
    model: str = ""
    print_timeout: str = "30m"


@dataclass
class ChatAgentSettings:
    """Any OpenAI-compatible chat provider. The model must support tool calling."""

    model: str = ""
    api_key_env: str = ""       # read from the environment or .env
    max_tool_calls: int = 6     # model/tool rounds per request
    max_tokens: int = 1200
    temperature: float = 0.3
    timeout: float = 120
    history_messages: int = 24
    # Three budgets, because a message count alone doesn't bound a turn: the loop resends
    # the whole history every round, so ten 4 KB tool results cost ten times what ten
    # short ones do while trimming identically. See ChatAgent._fit and _digest_stale_tools.
    tool_result_chars: int = 2000    # a fresh tool result entering the history
    stale_tool_chars: int = 240      # an older one, once a newer round has superseded it
    stale_read_chars: int = 0        # ...and an older page or file it read (0: the same as above)
    history_chars: int = 12000       # the whole history, trimmed oldest-first
    # When this tier runs out of steps, or can't be reached at all, pass the whole job
    # to Claude Code instead of handing the user a dead end and asking them to re-route
    # it themselves. Off means a failure is reported as a failure.
    escalate_to_claude: bool = True
    # Rounds in a row that got nowhere (a repeated call, a repeated result, a failure)
    # before the loop stops and says why. With max_tool_calls = 0 it is the only limit.
    stall_rounds: int = 3


@dataclass
class GroqAgentSettings(ChatAgentSettings):
    # Groq answers in about a second. This key's models are listed by `python main.py models`;
    # Llama chat models aren't offered on it, and the Llama-based groq/compound ones refuse
    # tool calls, so the default is the strongest model here that can use Nova's tools.
    model: str = "openai/gpt-oss-120b"
    api_key_env: str = "GROQ_API_KEY"


@dataclass
class OpenRouterAgentSettings(ChatAgentSettings):
    # "openrouter/free" routes to whatever free model is up;
    # "nvidia/nemotron-3.5-lightning:free" is a fixed alternative.
    model: str = "openrouter/free"
    api_key_env: str = "OPENROUTER_API_KEY"


@dataclass
class NvidiaAgentSettings(ChatAgentSettings):
    # NVIDIA's own hosted endpoints (build.nvidia.com). Nemotron 3 Ultra answered a tool
    # call in about a second with thinking off, and its long context is what lets it do a
    # research job itself: search, read several sources, write the report. The budgets
    # below are bigger than Groq's on purpose -- Groq's are sized to its 8,000-token
    # per-minute free tier, which this endpoint doesn't share.
    model: str = "nvidia/nemotron-3-ultra-550b-a55b"
    api_key_env: str = "NVIDIA_API_KEY"
    # chat_template_kwargs.enable_thinking. "research": on for turns that may write a
    # report (accuracy), off for quick commands (1.1 s a round instead of 2.7 s). "on" | "off".
    thinking: str = "research"
    fallback: str = "groq"        # a free brain to try when this one is down, before Claude
    # When a reply comes back garbled (a broken server: scrambled tokens, loops, bad tool
    # JSON -- agents/garble.py), the same request goes to the next model in
    # fallback_models, and the broken one is skipped for degrade_minutes before it is
    # tried again. If they are all garbled, the turn goes to `fallback` (Groq): a
    # different provider entirely.
    # The 550B model broke on its own one day (Nov 2026) while Lightning and Mistral on
    # the same endpoint were fine, so the fallback is per model, in this order.
    fallback_models: list[str] = field(default_factory=lambda: ["nvidia/nemotron-3.5-lightning-30b-a3b"])
    degrade_minutes: float = 10
    max_tool_calls: int = 0       # no cap: the stall watch ends a loop that stops progressing
    max_tokens: int = 16000       # the reasoning plus a whole report in one write_report argument
    timeout: float = 180
    tool_result_chars: int = 6000
    stale_tool_chars: int = 600
    # What it read stays whole while the job lasts: cut to 600, five subjects of a syllabus were
    # each forgotten by the time the next was open, and it read them in circles (2026-12-19).
    stale_read_chars: int = 6000
    history_chars: int = 60000


@dataclass
class OpencodeAgentSettings:
    # opencode (open-source coding agent) driving Nemotron on NVIDIA's endpoint: Claude
    # Code's kind of tools on a free model. Its shell is limited by `policy`.
    executable: str = "opencode"
    model: str = "nvidia/nvidia/nemotron-3-ultra-550b-a55b"
    api_key_env: str = "NVIDIA_API_KEY"   # opencode reads it from the environment itself
    agent: str = ""                       # opencode's own agent ("" = its default, build)
    policy: str = ""                      # "" = assistant/agents/opencode_policy.json


@dataclass
class ResearchSettings:
    # The research_report tool (assistant/research): plan, gather, notes, draft, standard,
    # fact check, save -- fixed steps, each checked before the next. Runs on `brain`.
    enabled: bool = True
    brain: str = "nvidia"
    max_sources: int = 8
    judge_batch: int = 10            # claims per fact-check call
    trace_dir: str = "data/research"  # every run's plan, sources, facts and verdicts


@dataclass
class AgentSettings:
    default: str = "claude"
    # How many agent tasks may run at once. Each extra task opens its own agent session,
    # gets its own canvas lane, and stays silent except when it finishes (one voice only).
    max_parallel: int = 2
    workspace: str = "."
    continue_session: bool = True
    claude: ClaudeAgentSettings = field(default_factory=ClaudeAgentSettings)
    antigravity: AntigravityAgentSettings = field(default_factory=AntigravityAgentSettings)
    openrouter: OpenRouterAgentSettings = field(default_factory=OpenRouterAgentSettings)
    groq: GroqAgentSettings = field(default_factory=GroqAgentSettings)
    nvidia: NvidiaAgentSettings = field(default_factory=NvidiaAgentSettings)
    opencode: OpencodeAgentSettings = field(default_factory=OpencodeAgentSettings)


@dataclass
class UISettings:
    # browser: canvas in your browser | window: native app window | tray: start hidden in the tray
    # widgets: no dashboard at start -- a floating Nova button, a small panel it opens with
    #          your requests and the facts that go with them, and a mini monitor of what Nova
    #          is doing; the full canvas stays one shortcut away (ui/shell.py, linux/NOTES.md)
    mode: str = "browser"
    orb: bool = True        # widgets mode: the floating Nova button
    monitor: bool = True    # widgets mode: the mini monitor, shown at start (hide it any time)
    hotkey: str = "ctrl+alt+n"  # toggles the canvas window in window/tray mode
    # Summons Nova over whatever app is in front: it reads the selection and the screen
    # first, then answers in place (assistant/screen_context.py). Empty turns it off.
    overlay_hotkey: str = "ctrl+alt+h"
    monitor_hotkey: str = "ctrl+alt+m"   # widgets mode: show or hide the mini monitor ("" = none)
    # Linux: a window that stays hidden this long gives its memory back (about 200 MB each):
    # the panel, monitor and overlay are closed and the canvas drops to an empty page. Each
    # is built again the next time it is shown. 0 keeps every window loaded, as before.
    release_hidden_minutes: float = 10
    terminal_dashboard: bool = True
    web_dashboard: bool = True  # the canvas server; needed by every mode
    web_port: int = 8765
    open_browser: bool = True
    # Which interface the canvas server binds to. Loopback keeps it on this PC; widening
    # it is what lets a phone reach Nova, and is only safe with require_token on.
    host: str = "127.0.0.1"
    require_token: bool = True          # a shared secret on every request; see ui/auth.py
    token_file: str = "data/nova_token"  # generated on first start, git-ignored


@dataclass
class LocalSettings:
    enabled: bool = True
    db_path: str = "data/index.db"
    roots: list[str] = field(default_factory=list)
    exclude_dirs: list[str] = field(default_factory=list)
    max_depth: int = 10
    index_hidden: bool = False
    reindex_minutes: float = 30
    full_rescan_hours: float = 24
    half_life_days: float = 14  # for any kind not listed below
    # Apps are habits (slow to fade), files belong to this week's project, commands in between.
    half_life_by_kind: dict[str, float] = field(
        default_factory=lambda: {"app": 30, "file": 7, "folder": 14, "command": 10})


@dataclass
class VoiceIdSettings:
    """Only your voice can speak to Nova (assistant/audio/voiceid.py). Inactive until you
    say "learn my voice"; typed input is never checked."""
    enabled: bool = True
    enforce: bool = True        # false: score and log every utterance, drop nothing
    threshold: float = 0.0      # 0 = the bar measured from your own samples when you enrolled
    model: str = "data/models/wespeaker_en_voxceleb_resnet34.onnx"
    profile: str = "data/voiceprint.json"
    log: str = "data/voice_scores.jsonl"
    # The creator's voiceprint. Present only on the creator's own machine (data/ is never
    # committed or shipped), which is why only that copy of Nova can answer "yes, you
    # created me". Made from a shell with `nova creator enrol`, never by voice or a tool.
    creator_profile: str = "data/creator_voice.json"
    creator_threshold: float = 0.5   # stricter than the everyday bar: a wrong yes here is the whole failure


@dataclass
class LadderSettings:
    """Fallback ladders (linux/ladders.toml or windows/ladders.toml): the order to try things in, per kind of request,
    added to a matching request with what has worked before (data/ladders.json)."""
    enabled: bool = True
    file: str = ""               # empty: this system's own
    memory: str = "data/ladders.json"


@dataclass
class UsageSettings:
    """Token and cost analytics (assistant/usage): what each brain spent, measured from
    the providers' own counts, and what the cheaper routes saved, estimated from what
    Claude turns cost here. Backfilled from the session logs on first start."""
    enabled: bool = True
    db_path: str = "data/usage.db"


@dataclass
class UpdatesSettings:
    """Asking GitHub once a day whether a newer stable Nova is out (assistant/updates.py)."""
    check: bool = True


@dataclass
class SessionSettings:
    """Raw per-turn agent logs: the complete record behind the canvas summaries."""
    enabled: bool = True
    folder: str = "data/sessions"
    keep_days: int = 14


@dataclass
class HistorySettings:
    """Timed work sessions: everything said and done, browsable in the canvas."""
    enabled: bool = True
    db_path: str = "data/history.db"
    idle_minutes: float = 30   # a session ends after this long with no activity (never mid-task)
    keep_days: int = 365


@dataclass
class AutomationSettings:
    enabled: bool = True
    folder: str = "automations"  # TOML automation files; relative to config.toml


@dataclass
class PromotionSettings:
    """Turning requests that keep going through the agent into instant automations, so
    routine tasks stop costing tokens over the life of the assistant. See AGENTS.md
    section 12 and assistant/automation/promotion.py."""
    enabled: bool = True
    store_path: str = "data/task_frequency.json"
    # How many times a [[TASK: type]] shows up before Nova writes the automation itself,
    # no confirmation needed.
    auto_after: int = 3
    # Below auto_after, ask once by voice before writing anything if a turn used at
    # least this many tool calls, or cost at least this much (whichever comes first).
    ask_min_turns: int = 4
    ask_min_cost_usd: float = 0.01
    # ...or if it simply took a long time. Two minutes of waiting is worth never
    # waiting through again, whatever it cost; anything quicker is not worth a question.
    ask_min_seconds: float = 123


@dataclass
class AmbientSettings:
    """The briefing panel: weather, markets and headlines, compiled on request.

    Nothing is polled. Asking costs one agent turn; the result is cached in
    `cache_path` and shown until you ask again."""
    enabled: bool = True
    cache_path: str = "data/ambient.json"
    place: str = ""                     # where "the weather" means; empty asks the agent to work it out
    markets: list[str] = field(default_factory=lambda: ["NIFTY 50", "S&P 500"])
    headlines: int = 3
    topics: list[str] = field(default_factory=list)   # what to prefer when picking headlines


@dataclass
class AwarenessSettings:
    """What you were doing on this PC: app names and window titles, nothing else.

    Off by default, and even when enabled it only starts watching when you say so
    (or when watch_on_start is true). Raw events are short-lived; the collapsed
    sessions are what questions are answered from."""
    enabled: bool = False
    watch_on_start: bool = False
    db_path: str = "data/awareness.db"
    poll_seconds: float = 2
    dwell_seconds: float = 12      # shorter than this is Alt-Tabbing past, not working
    idle_seconds: float = 120      # no input for this long ends the stretch
    merge_gap_seconds: float = 120  # back within this = the same stretch of work
    raw_days: float = 7
    session_days: float = 19


@dataclass
class CaptureSettings:
    """Screen recordings and phone photos, and where they land.

    Nothing in the inbox is ever deleted automatically: footage is the one thing that
    cannot be re-shot. Editing is local ffmpeg on the CPU (there is no GPU here), so a
    long render takes minutes. See docs/standing_agent.md."""
    enabled: bool = True
    inbox: str = "data/inbox"
    fps: int = 25
    monitor: int = 1      # which screen to record; 0 records the whole desktop, both screens
    audio: bool = False   # system audio needs a loopback device; off until one is set up


@dataclass
class PublishSettings:
    """The publishing arms, and the gate in front of them.

    Nothing here sends by itself. Everything is staged as a draft, said back to you, and
    goes out only when you approve that specific draft. Credentials for LinkedIn and
    Instagram live in .env, never here."""
    enabled: bool = True
    db_path: str = "data/publish.db"


@dataclass
class VideoSettings:
    """Explainer videos of your projects, made by Claude Code in a Remotion studio
    (assistant/publish/video.py), staged as YouTube drafts, uploaded through YouTube
    Studio in your Chrome only when you approve one."""
    enabled: bool = True
    folder: str = "C:/video-comp"     # the Remotion studio with the remotion-* skills
    render_concurrency: int = 3          # Remotion threads; this laptop has ~16 GB of RAM


@dataclass
class ArticleSettings:
    """Every project posted on LinkedIn also gets a Story and a Technical article on the
    portfolio (assistant/publish/articles.py), written by Claude Code in the portfolio repo
    and pushed only when you approve."""
    enabled: bool = True
    portfolio: str = "C:/commercial folder/my_portfolio"
    auto: bool = True      # start the articles whenever a project post is drafted


@dataclass
class ShowcaseSettings:
    """Unposted projects turned into LinkedIn drafts (assistant/publish/showcase.py).

    Only folders under `roots` are ever read, and nothing under `ignore`. Drafts still go
    through the publishing gate: this decides what to write about, never whether to send."""
    enabled: bool = True
    roots: list = field(default_factory=list)
    ignore: list = field(default_factory=list)
    depth: int = 2
    ledger_path: str = "data/linkedin_posted.json"
    auto_draft: bool = True
    check_hours: float = 12.0
    min_gap_days: float = 4.0
    max_images: int = 4
    hashtags: bool = True
    capture: bool = True          # screenshot the running project when the repo has no images
    demos: dict = field(default_factory=dict)   # project name -> live URL, when it can't be found
    logins: dict = field(default_factory=dict)  # project name -> "email:password" of a PUBLIC demo account
    run_locally: bool = True      # no live site: start it here (npm run dev / streamlit) and shoot that
    install_deps: bool = True     # npm install first when node_modules is missing


@dataclass
class AfterThoughtSettings:
    """The proactive memory layer: remembers what you work on in the apps you opt in,
    and brings a past memory up when what's in front of you connects to it.
    On-device: capture, embedding and retrieval make no network calls. docs/afterthought.md"""
    enabled: bool = True
    db_path: str = "data/afterthought.db"
    model: str = "sentence-transformers/all-MiniLM-L6-v2"   # "hashing" = no model, much weaker
    apps: list[str] = field(default_factory=list)  # opted in at first run; afterwards voice/canvas decide
    # Watch every app (and every browser tab) except the denied ones, instead of an opt-in list.
    # The built-in denials in privacy.py (password managers, private windows, banking,
    # payments, sign-in pages) always apply; deny_apps / deny_titles add to them.
    watch_all: bool = False
    poll_seconds: float = 2
    idle_boundary_seconds: float = 30    # a chunk ends after this long without input...
    min_dwell_seconds: float = 20        # ...or on a switch, once the context lasted this long
    min_chars: int = 40                  # less readable text than this (and no long dwell) is noise
    text_chars: int = 4000               # how much of a window's text is read
    capture_clipboard: bool = True
    capture_text: bool = True            # the window's text through UI Automation
    remember_conversations: bool = True  # what you ask Nova, and its answers
    deny_apps: list[str] = field(default_factory=list)    # on top of the built-in list (privacy.py)
    deny_titles: list[str] = field(default_factory=list)  # regexes, on top of the built-in list
    suggest: bool = True
    threshold: float = 0.55              # cosine that gates every suggestion (calibrated for MiniLM, rank.py)
    voice_threshold: float = 0.75        # a match this strong is also said out loud, if you're free
    voice_per_day: int = 3               # spoken suggestions a day, at most (roadmap L3)
    voice_unanswered_stop: int = 3       # spoken in a row with no answer: no more spoken that day
    resume: bool = True                  # back on a project: a question about the next step (afterthought/resume.py)
    voice: bool = True
    recall_threshold: float = 0.35       # when you ask, the bar is lower
    cooldown_seconds: float = 180        # at most one suggestion per this many seconds
    same_memory_hours: float = 6         # the same memory isn't brought up again within this
    short_term_days: float = 7
    promote_refs: int = 2                # referenced this often: promoted to long-term early
    consolidate_hour: int = 3            # the nightly pass (or on the next start, if the PC was off)


@dataclass
class SocialSettings:
    """Social apps, read and posted to through the owner's own Chrome (docs/social.md)."""
    enabled: bool = True
    read_every_hours: float = 4      # each switched-on app, in a background tab that closes itself


@dataclass
class ProactiveSettings:
    """Acting first, from the projects that are really active (docs/proactive.md)."""
    enabled: bool = True
    roots: list[str] = field(default_factory=lambda: ["~/DATA/Projects"])
    ignore: list[str] = field(default_factory=list)   # folder names or paths never looked at
    active_days: float = 7           # opened or altered this recently: active
    refresh_minutes: float = 30
    notes_folders: list[str] = field(default_factory=list)
    brief_daily: bool = True         # the day's brief, said once when you are there and free
    work: bool = True                # take steps on long-term goals unasked (look and draft only)
    brain: str = "nvidia"            # a free model: groq | nvidia | openrouter
    work_every_hours: float = 3      # per goal
    steps_per_day: int = 8           # all goals together
    calls_per_step: int = 18
    spoken_per_day: int = 4          # briefs and questions said unasked; the rest waits in Needs you
    max_goals: int = 5


@dataclass
class TodaySettings:
    """What today is: date, weather, markets, news, holidays and your calendar.

    Fetched over plain HTTP every few minutes (no agent turn, no key), handed to every
    agent as one short line, and spoken as a fresh, model-written greeting when Nova
    opens. Weather is MSN's, the same as the Windows Widgets board. See docs/today.md."""
    enabled: bool = True
    cache_path: str = "data/today.json"
    state_path: str = "data/today_state.json"
    place: str = "Delhi"
    lat: float = 28.61
    lon: float = 77.21
    markets: dict = field(default_factory=lambda: {
        "Nifty": "^NSEI", "Sensex": "^BSESN", "Nifty Bank": "^NSEBANK",
        "Nifty Midcap 100": "NIFTY_MIDCAP_100.NS"})
    india_headlines: int = 3
    finance_headlines: int = 3
    topics: list[str] = field(default_factory=list)
    holidays: bool = True                    # the public Indian holidays calendar
    calendar_env: str = "NOVA_CALENDAR_ICS"  # .env: private iCal address(es), comma-separated
    refresh_minutes: float = 15
    greet: bool = True                       # a spoken greeting when Nova opens
    greet_again_hours: float = 3             # showing the window after this long greets again
    mail_on_first_open: bool = True          # the day's first greeting also goes through Gmail (Claude)
    feed_briefing: bool = True               # keep the canvas briefing panel's weather/markets/news fresh


@dataclass
class ScheduleSettings:
    """Your schedule and the reminders Nova gives unasked. See docs/today.md."""
    enabled: bool = True
    db_path: str = "data/schedule.db"
    remind_minutes: list[int] = field(default_factory=lambda: [60, 30, 15])
    check_seconds: float = 20
    calendar_reminders: bool = True     # timed events from your iCal calendars get reminders too
    plan_nudge_hour: int = 21           # in the evening, offer to plan an empty tomorrow (-1: never)
    phone: bool = True                  # also send each reminder to the phone, when it is reachable


@dataclass
class GoalsSettings:
    """Standing goals: the things Nova starts on its own, without being asked each time.

    A goal is a request in Nova's own words, submitted through the same pipeline you
    speak into -- so every confirmation that guards a text, a call or a post still
    guards a goal. Nothing fires while you are mid-conversation, and nothing fires
    during quiet hours. See docs/standing_agent.md."""
    enabled: bool = True
    db_path: str = "data/goals.db"
    check_seconds: float = 120   # how often it looks for something due
    quiet_from: int = 22         # no goal fires between these hours (set equal to disable quiet hours)
    quiet_to: int = 8
    one_at_a_time: bool = True   # a backlog goes out one per tick, never in a burst


@dataclass
class JournalSettings:
    """Nova's own record of its days: one short entry per finished day.

    Written from the work history (and the activity record, when that is on), never
    from nothing. The last few entries go into every agent's instructions, which is
    what gives Nova continuity across sessions rather than a fresh introduction each
    time. See docs/journal.md."""
    enabled: bool = True
    db_path: str = "data/journal.db"
    check_minutes: float = 30   # how often it looks for a finished day that has no entry
    backfill_days: int = 3      # how far back it will still write an entry (after the laptop was off)
    context_days: int = 3       # entries put in front of the agents
    keep_days: float = 730
    narrate: bool = True        # let a free chat model phrase the entry; the facts still come from the rows


@dataclass
class BrowserSettings:
    """Letting a model drive the real browser (assistant/automation/browser.py).

    Separate from the keyless `read_page`, which is the first choice: this costs seconds
    and a visible window, and is for pages that need JavaScript, a login, or that refuse
    a scripted fetch.

    Two drivers: the Nova Chrome extension (assistant/automation/extension.py), which
    works in your own profile with your logins and hands the model numbered element maps
    instead of page text; and Playwright in a dedicated Nova profile, the fallback."""
    enabled: bool = True
    driver: str = "auto"   # auto: the extension when it's connected, else Playwright | extension | playwright
    # Which of your Chrome profiles a page Nova opens goes to (Linux: --profile-directory).
    # Never a blank one: anything you are meant to see or act on needs your logins.
    chrome_profile: str = "Default"


@dataclass
class ReaderSettings:
    """The always-on-top window a long answer is read in.

    Speech throws away everything past the first few sentences, which is right for "the
    torch is on" and destructive for a piece of research. When an answer is a document,
    the whole thing goes here and the voice says a short true summary of it instead, so
    the two channels stop competing. Resizable, because how much of the screen a report
    deserves is not a thing code can know."""
    enabled: bool = True
    auto_open: bool = True     # open by itself when an answer qualifies; false = on request
    width: int = 560           # opening size only; it is resizable and remembers nothing
    height: int = 760
    # A table or a diagram cannot be spoken at all, so it goes on screen at almost any
    # size; the other thresholds rise as the structure gets weaker.
    unspeakable_chars: int = 120   # has a table or a mermaid diagram
    strong_chars: int = 400    # has numbered figure captions
    min_chars: int = 700       # with headings
    long_chars: int = 1800     # with no structure at all


@dataclass
class NarratorSettings:
    """Turning several raw results into one thing Nova would actually say.

    Only where the text reaching you was never written in one voice by anything: a
    finished group of parallel tasks, whose answer is two or three backends' replies
    stapled together. Never on an instant intent -- those answer offline in
    microseconds, and a network call to sound marginally warmer is the exact trade the
    cascade exists to refuse. Every narration is checked against the source and thrown
    away if it lost a number or a name, so this cannot make an answer less accurate."""
    enabled: bool = True
    groups: bool = True         # narrate a finished multi-step group
    max_chars: int = 600


@dataclass
class OrchestrateSettings:
    """Running several pieces of work for one request, and answering once.

    The fan-out cap is the important number. A small model asked to decompose will
    decompose anything, and four background tasks for "what time is it" would undo the
    cost cascade this sits on top of. Three is enough for a real multi-part request."""
    enabled: bool = True
    max_fanout: int = 3          # most steps one request may spawn; extras are dropped
    backend: str = "claude"      # which brain runs a step; falls back to the current one


@dataclass
class DriverSettings:
    """The terminal driver (host.driver, roadmap J1): an online brain running shell
    commands, each one checked by its policy first."""
    enabled: bool = True         # the online brains get run_command / toml_get / toml_set inside Nova
    write_roots: list[str] = field(default_factory=list)  # folders Nova's brains may write without asking (/tmp always)
    auto: bool = True            # inside Nova: run everything except deletes and code writes (its policy)
    brain: str = "nvidia"        # `nova driver`'s brain; Groq's server rejects some of gpt-oss's tool calls
    max_steps: int = 25          # brain calls per task
    step_timeout: float = 60.0   # seconds one command may run; past it the shell is restarted
    output_chars: int = 4000     # end of a command's output the brain sees


@dataclass
class RecipeSettings:
    """What worked last time, recorded and fed back (docs/recipes.md).

    Not a script: a recipe is evidence that a route worked, so a model reading one is
    expected to adapt it. This is what lets the cheap tier take over a job the
    expensive tier solved once, which is the only way the running cost actually falls."""
    enabled: bool = True
    db_path: str = "data/recipes.db"
    hint_agents: bool = True     # put a matching recipe in front of the agent for the turn


@dataclass
class SkillsSettings:
    """Agent skills: folders holding a SKILL.md that teaches a model one kind of job.

    Shared with Claude Code rather than duplicated -- the same folder serves both, so a
    skill written once improves every brain Nova has. Only the names go in the system
    prompt (about fifty tokens); a document is loaded only when a model asks for it."""
    enabled: bool = True
    paths: list[str] = field(default_factory=lambda: ["C:/claude_skills", ".claude/skills"])
    read_limit: int = 6000   # characters of one skill handed over at a time


@dataclass
class PhoneSettings:
    """Nova's control of your phone through the Termux bridge (phone/README.md).

    Reachable over Tailscale only, and only for the named actions the bridge knows;
    the token is a credential, so it comes from .env rather than this file."""
    enabled: bool = False
    host: str = ""                        # the phone's Tailscale address (100.x.x.x)
    port: int = 8766
    token_env: str = "NOVA_PHONE_TOKEN"   # put the value in .env next to config.toml
    timeout: float = 12
    confirm_destructive: bool = True      # a text message is always asked about first
    sim_slot: int = 0                     # dual-SIM: 0 is SIM 1, 1 is SIM 2 (texts)


@dataclass
class Settings:
    assistant: AssistantSettings = field(default_factory=AssistantSettings)
    speech: SpeechSettings = field(default_factory=SpeechSettings)
    voice: VoiceSettings = field(default_factory=VoiceSettings)
    agents: AgentSettings = field(default_factory=AgentSettings)
    research: ResearchSettings = field(default_factory=ResearchSettings)
    ui: UISettings = field(default_factory=UISettings)
    local: LocalSettings = field(default_factory=LocalSettings)
    automations: AutomationSettings = field(default_factory=AutomationSettings)
    promotion: PromotionSettings = field(default_factory=PromotionSettings)
    sessions: SessionSettings = field(default_factory=SessionSettings)
    usage: UsageSettings = field(default_factory=UsageSettings)
    updates: UpdatesSettings = field(default_factory=UpdatesSettings)
    ladders: LadderSettings = field(default_factory=LadderSettings)
    voice_id: VoiceIdSettings = field(default_factory=VoiceIdSettings)
    history: HistorySettings = field(default_factory=HistorySettings)
    ambient: AmbientSettings = field(default_factory=AmbientSettings)
    phone: PhoneSettings = field(default_factory=PhoneSettings)
    awareness: AwarenessSettings = field(default_factory=AwarenessSettings)
    journal: JournalSettings = field(default_factory=JournalSettings)
    goals: GoalsSettings = field(default_factory=GoalsSettings)
    today: TodaySettings = field(default_factory=TodaySettings)
    afterthought: AfterThoughtSettings = field(default_factory=AfterThoughtSettings)
    schedule: ScheduleSettings = field(default_factory=ScheduleSettings)
    capture: CaptureSettings = field(default_factory=CaptureSettings)
    publish: PublishSettings = field(default_factory=PublishSettings)
    showcase: ShowcaseSettings = field(default_factory=ShowcaseSettings)
    video: VideoSettings = field(default_factory=VideoSettings)
    articles: ArticleSettings = field(default_factory=ArticleSettings)
    skills: SkillsSettings = field(default_factory=SkillsSettings)
    recipes: RecipeSettings = field(default_factory=RecipeSettings)
    orchestrate: OrchestrateSettings = field(default_factory=OrchestrateSettings)
    narrator: NarratorSettings = field(default_factory=NarratorSettings)
    reader: ReaderSettings = field(default_factory=ReaderSettings)
    browser: BrowserSettings = field(default_factory=BrowserSettings)
    commands: CommandSettings = field(default_factory=CommandSettings)
    driver: DriverSettings = field(default_factory=DriverSettings)
    proactive: ProactiveSettings = field(default_factory=ProactiveSettings)
    social: SocialSettings = field(default_factory=SocialSettings)
    # Folder containing config.toml; relative paths in the config resolve against it.
    base_dir: Path = field(default_factory=lambda: APP_DIR)

    @property
    def workspace(self) -> Path:
        path = Path(os.path.expandvars(self.agents.workspace)).expanduser()
        return (path if path.is_absolute() else self.base_dir / path).resolve()


def _merge(target: Any, values: dict[str, Any]) -> None:
    """Copy known keys from a TOML table onto a dataclass, recursing into sub-tables."""
    known = {f.name for f in fields(target)}
    for key, value in values.items():
        if key not in known:
            print(f"[config] ignoring unknown key: {key}")
            continue
        current = getattr(target, key)
        if is_dataclass(current) and isinstance(value, dict):
            _merge(current, value)
        else:
            setattr(target, key, value)


def load_env_file(path: Path) -> None:
    """Read KEY=value lines from .env into the environment (real env vars win).

    Keeps API keys out of config.toml, which is tracked by git. A variable that is set
    but empty does not count as real: opencode's keys.env exports GROQ_API_KEY="" and
    OPENROUTER_API_KEY="" as placeholders, and with setdefault those empty strings beat
    the keys in .env, so every Nova started from a terminal had no Groq or OpenRouter.
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not os.environ.get(key):
            os.environ[key] = value.strip().strip('"').strip("'")


def load_settings(path: str | Path = DEFAULT_CONFIG) -> Settings:
    """Load settings; works the same no matter which folder you launch from."""
    settings = Settings()
    path = Path(path).expanduser().resolve()
    for folder in {path.parent, APP_DIR}:  # next to the config, and next to Nova itself
        load_env_file(folder / ".env")
    if path.exists():
        with path.open("rb") as fh:
            _merge(settings, tomllib.load(fh))
        settings.base_dir = path.parent
    else:
        print(f"[config] {path} not found, using defaults")
    _expand_paths(settings)
    return settings


def _expand(value: str) -> str:
    """~ and $VARS in a configured folder. Only a value that looks like a path changes:
    an [showcase] ignore entry can also be a bare folder name ("github_profile")."""
    if not isinstance(value, str) or not value.strip() or not (value.startswith(("~", "$", "/")) or "/" in value):
        return value
    return os.path.expanduser(os.path.expandvars(value))


def _expand_paths(settings: Settings) -> None:
    """The folders that point outside Nova (projects, the video studio, the portfolio),
    so config.toml can say ~/DATA/... on Linux. Several modules read these directly, so
    they are expanded once here rather than in each reader."""
    for section, key in (("video", "folder"), ("articles", "portfolio"), ("local", "roots"),
                         ("showcase", "roots"), ("showcase", "ignore"), ("skills", "paths")):
        part = getattr(settings, section, None)
        if part is None or not hasattr(part, key):
            continue
        value = getattr(part, key)
        if isinstance(value, list):
            setattr(part, key, [_expand(v) for v in value])
        else:
            setattr(part, key, _expand(value))
