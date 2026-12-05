# How Nova got here

Eighty-three days, 170 commits, 91 files to 664. This is the causal history: what was
asked, what broke, and what each thing led to. It is reconstructed from the git log and the session
transcripts rather than from memory, so the quotes are what was actually said.

Not a changelog. A changelog says what changed; this says *why*, because almost every
design decision in this repo is downstream of something that went wrong once.

| | |
|:--|:--|
| **Started** | 15 September 2026 |
| **Now** | 6 December 2026 |
| **Then** | 91 files · 5,758 lines of Python · **0 tests** |
| **23 September** | 241 files · 16,488 lines of Python · 420 tests |
| **Now** | 664 files · 247 Python modules · 47,713 lines · 1,357 tests |
| **Commits** | 170: 84 in September, 33 in October, 29 in November, 24 in December so far |
| **Measured** | 70 % of 185 requests never reached a paid model (30 days, [preprint](paper/)) |

---

## The constraint that shaped everything

Day one, after a first attempt at calling a model API directly:

> *"no well we can't actually use api for that i need billing i wanted to connect claude
> code so that anything we say it executes which is the only possib[le]"*

That is the founding constraint, and the whole architecture is a consequence of it.
**There is no Anthropic API billing on this machine**, so Claude is reached by driving
the `claude` CLI as a subprocess, not by an SDK call. Which means:

- A turn costs a *subscription* turn, not cents — so the cost of a request is measured
  in seconds and quota, not dollars, and the only way to reduce it is to **not make the
  request**.
- Everything cheap had to be built: local speech, a local index, regex intents, a free
  chat tier. Not as optimisations. As the primary path.
- Speech is local SAPI on purpose — the free cloud voices rate-limit mid-reply, which
  leaves the assistant silent halfway through a sentence.

Every tier in the cascade exists because of that sentence.

---

## Phase 1 · A voice that runs a CLI (15 September)

One commit: `version-1 working fantabulously`. 91 files, no tests.

What already worked on day one is more than it sounds: microphone, Whisper transcription,
SAPI speech, the `claude` and `agy` CLI backends, a plan DAG, desktop UI automation,
TOML automations, a tray icon and autostart.

The first real requests were not toys:

> *"Plan a 3 hours lecture on theory of computer."* → then executing that plan
> *"Play perfect on Spotify."*
> *"open aakshan't kumar resume"* — the transcription of a name, already mangled
> *"draft and proper article soft word for the air gated project"*

So planning, app control and document writing were all day-one features. What was
missing was everything that makes it survivable.

---

## Phase 2 · The day it listened to the television (16 September)

This is the most useful day in the history, because almost nothing was built and a whole
category of bug revealed itself. These are real requests, as recorded:

> *"I will show you how to use the hand space for matting karmino tea with script
> silica lega."*
> *"These daughter got the car I've got to go."*
> *"Keep on tingling."*
> *"We are on a seat type of a day. We are on a seat line car."*
> *"and we'll see you in a few more. Bye-bye. And here, who can wear?"*

None of that was said. Whisper will always return *something*, confidently, and every
one of those strings was accepted as a request and acted on. An assistant that acts on
noise is worse than one that mishears, because mishearing is visible and noise is not.

That day produced no code. It produced the requirement.

---

## Phase 3 · The review that set the direction (17 September)

> *"okay now understand the project we are building and if possible get context from
> previous convo and i suggest some improvements like state management..."*

Then, in the same session:

> *"well i agree with your deductions so please start the fixes and also one more
> sometimes it takes totally garbage input so improvise a strategy to avoi[d]"*

That second clause is `assistant/audio/gate.py`. The strategy chosen was to use
Whisper's own average log-probability for the phrase: below a threshold it was guessing
at background audio, and the phrase is dropped before it becomes a request. Config key
`min_avg_logprob`, default `-1.0`.

The same day, a profile was pasted in wholesale — identity, projects, people, working
hours — which became `assistant/profile/`. And with it the question the profile system
is actually about: not *what does Nova know about you*, but **which brain is allowed to
see which part of it**. A free cloud model does not get the same context as the local
CLI session. That is why every profile section carries a visibility.

Also that day, this, after a failed restaurant lookup:

> *"can't you just use the location module and allow the browser to use my location do i
> need to spell it out for you"*

Irritation is a design signal. It says the assistant made the user do routing work that
it should have done itself — a theme that comes back in phase 8 and gets fixed properly
there.

---

## Phase 4 · Teach yourself (18 September)

The single most consequential request in the project:

> *"teach yourself to pause or play a song in spotify change tracks go previous or next
> how to search the song and pplay it or any genre for that matter"*

"Teach yourself" is the whole thesis. It became **automation promotion** — AGENTS.md
section 12 and `assistant/automation/promotion.py`. The mechanism:

1. Every agent turn tags itself with a hidden `[[TASK: task_type]]` naming the *shape*
   of the request, not its words.
2. A counter tracks how often each shape goes through a model instead of an automation.
3. At three repeats, Claude is asked — in a background turn — to write the steps as
   `automations/<task_type>.toml`. From then on it needs no model at all.

The same day, the interface. First:

> *"Now i want you to seperately build a full blown aethetic jarvis like but futuristic
> and unique ui for our system untill we finalize i dont want any ch[anges]"*

then, bluntly, a course correction with an image attached:

> *"okay drop that i have work for you and this is the actual design the i want ot be
> used and implemented [image] in simple tasks do not hide activity"*

That produced the canvas's one design direction — "Living Ink": ink-black ground,
Fraunces for anything Nova says, IBM Plex Mono for anything a machine measured, coral
and violet. And the rule in that last clause survives in the code: the blob in
`NovaEntity.jsx` is driven by the real status slice, never a decorative loop, and simple
tasks still show their working.

---

## Phase 5 · The phone, and the loop closing by itself (19 September)

> *"can you control my phone"*

Which became `phone/nova_bridge.py`, a Termux listener reached over Tailscale, and the
rule that matters most in it: **the phone speaks named actions, never shell.** There is
no code path that runs an arbitrary command on the phone. A fixed dictionary of actions
— torch, battery, open, notify, sms, call — is a categorically different risk from a
model choosing a command string.

Then the iteration, which is all real-failure driven:

> *"send a sms from my phone on [number]"*
> *"call through my phone on [number]"*
> *"yes both phone and calls should use sim 1"*
> *"and always use sim 1 for it"*

Dual-SIM turned out to be unfixable in code: Termux cannot choose a slot to dial on, so
it is documented as an Android setting instead of pretended around. Sending a text and
placing a call both became confirmation-gated, and the confirmation appears wherever you
asked from — ask on the phone, the phone asks; ask at the desk, the desk asks.

And on the same day, the promotion loop fired in production, unprompted:

> *"You've now handled requests shaped like 'can you pull up some finance news?' (task
> type: news_briefing) as full turns several times. Per AGENTS.md's a[utomation
> promotion]..."*

That is the system asking *itself* to write the automation that would stop it being
needed. `ambient/news.py` is the result: headlines from RSS feeds, no model at all.

---

## Phase 6 · "What exactly am I talking to?" (20 September)

46 commits landed on this day — the harvest of everything built since the 17th. Real use
alongside it: DBMS study notes compiled from a site, messages sent to people, a recap of
the previous day.

Then one question:

> *"so what exactly am I talking to here?"*

Three commits answer it, and the reasoning behind them is the most careful thing in the
repo. A character in a system prompt is *not trained in*; it is argued for, every turn,
against a model with its own habits. So identity is defended in three layers, cheapest
first:

| Layer | Where | Why |
|:--|:--|:--|
| An instant intent | `intents.py` | "Who are you" is a fixed question with a fixed answer, so no backend gets the chance to introduce itself |
| A system prompt | `persona/character.md`, `seed.md` | The full document for CLI agents, a compressed version where context costs |
| A guard on the way out | `persona/guard.py` | For the phrasings that slip past both |

With one deliberate exception, stated in the code: an honest answer about what Nova runs
on is **not** scrubbed. Someone who sincerely asks what it is built on gets a true
answer, because the first thing this character is for is not lying.

---

## Phase 7 · A self (22 September, committed 23rd)

Five subsystems, built as a block. The unifying idea: an assistant that only reacts has
no continuity and no initiative.

| Built | The problem it solves |
|:--|:--|
| **Journal** (`journal/`) | A persona re-read from scratch each session gives the same *manner* and no *memory*. One short entry per finished day, written from the work history as arithmetic — never invented — and fed back into every brain's instructions. |
| **Standing goals** (`goals/`) | The one place Nova starts something itself. A goal is a *request in Nova's own words*, submitted through the same pipeline you speak into, so every confirmation that guards a text still guards a goal. |
| **Capture** (`capture/`) | Screen recording via ffmpeg `gdigrab`. Stopping mattered more than starting: a recording killed with `terminate()` leaves an unplayable file, so a stop sends `q` on stdin. |
| **Publishing** (`publish/`) | Three arms, one gate. Drafts are SQLite rows so "I'll approve that in the morning" survives a sleep; approval is per draft and never a mode. |
| **Voice drift** (`persona/drift.py`) | Fixed probes, scored by regex against what the character commits to. "The voice has slipped" becomes a number with a date rather than a feeling. |

The camera is the clearest example of the repo's instincts. It is a **sensor**, not an
action: gated by the profile like the clipboard and location, off until switched on, and
Nova says it took a picture every single time. A camera that can be triggered quietly is
a different and much worse product.

---

## Phase 8 · Groq first (22–23 September)

The largest architectural change, and it started as a critique of someone else's
proposal — one that suggested a generic `run_shell` tool, one mandatory model call per
utterance, and polling a JSON file for task state. All three were declined: `run_shell`
undoes the phone rule above, a per-turn model call is the exact thing the cascade exists
to avoid, and the EventBus already does better than polling.

What the request actually turned out to be:

> *"i want to place the groq model for state and status handling basic tool calling by
> making our own tools"*
> *"i want most of the work done by groq be it even fetching browsers so that we use
> less and less of claude"*
> *"so that we can use claude for best and most complex tasks"*

The diagnosis: the cascade's README always described six tiers, but the fifth one
couldn't finish anything. Groq could talk and click, but had **no web access at all** —
so every question about anything current was forced to Claude. And `DELEGATE_RULE` said
so out loud: *"web research → delegate_to_claude"*.

Three things fixed it:

1. **Web reach** (`agents/web.py`) — keyless DuckDuckGo search and a page reader, stdlib
   only. Four bugs found by running it rather than reading it: the search endpoints
   answer a GET with their home page and need a POST; `<b>` tags around matched words
   truncated every snippet to a few words; `<head>` in the skip set left every page
   title empty; pages read back as pure navigation until `<main>` was preferred.
2. **Skills** (`agents/skills.py`) — the same `SKILL.md` folders Claude Code reads,
   indexed by name (~50 tokens for all 18) and loaded on demand.
3. **Escalation** (`agents/chat_api.py`) — because the cascade is only honest if its
   bottom tier failing means the work *rises*. Running out of tool rounds used to end
   the turn with *"say use claude for the harder parts"* — making the user do the
   routing, which is the one decision they should never have to make.

Then a question that exposed a gap:

> *"okay so now even in groq defualt if something it tries or fails or is too complex
> for it it will hand it over to claude right"*

Half true at the time. Upfront routing by *kind* worked; failure escalation did not
exist. Three paths now hand up automatically — out of steps, provider unreachable, a
tool failing — and Claude is told what was already tried so it doesn't repeat dead work.

### Recipes — the loop that makes it compound

> *"whatever it does we can recird how it does a task successfuly which will help other
> small agents or llms even bigger ones to avoid bug traps and do the job more
> efficiently even if it is not identical they are smart enough to recognize what works
> and what doesn't"*

Before this, the cascade only got cheaper when a task became rigid enough to be a TOML
automation — and most work never does. A recipe is the softer half: after a successful
turn, record which tools in what order, how long, which brain, and **what failed on the
way**. Next similar request, that account goes in front of the model as evidence, not a
script.

Successes overwrite; failures accumulate. The dead ends are the valuable half — a clean
transcript shows the path that worked and cannot show the three that didn't, which are
exactly what the next model will try.

---

## Phase 9 · An orchestrator (23 September)

> *"so can now we have an orchestrator"* → *"all 3"*

Three shapes were on the table: non-blocking handover, a sequential planner, and a
parallel dispatcher. They collapsed into **one** mechanism, because `planning.Plan`
already gave every step an `after` list. Sequential and parallel are not different
orchestrators; they are whether the steps declare dependencies. A chain of `after`s runs
one at a time, their absence runs everything at once, and one DAG walker handles both.

Three rules, each because breaking it makes this worse than not having it: one request
one answer (three tasks narrating themselves is three voices over each other, and speech
here is half-duplex); fan-out capped at three (a small model asked to decompose will
decompose anything, and four background tasks for "what time is it" would quietly undo
the whole cascade); and a blocked step named rather than dropped.

---

## Phase 10 · A proposal, not a patch (23–24 September)

The day the first version of this document was written, three more rules landed, each
cutting what a model may do on its own:

- **The router points at a script; it does not write the arguments.** The free-model
  tier (`classify.py`) may only choose among scripts that already exist. Letting it fill
  in the values meant a small model inventing a song title or a path, and the script
  then acted on the invention.
- **A narrator whose output is checked rather than trusted.** Same lesson as the
  fabricated handover in phase 8: what a model says it did is compared against what
  happened.
- **An automation is proposed, never applied.** Promotion now writes to
  `automations/pending/`, which nothing loads. `automation/review.py` checks a proposal
  before it is offered, and the owner keeps it by saying so. A wrong automation is worse
  than none: it fails silently, every time, until someone notices.

So the loop that makes Nova cheaper became a loop with a gate in it. Work still moves down
the cascade, but only through a door the owner opens.

---

## Phase 11 · Measuring it (7 October – 9 November)

The first ledger row of this document used to read *"the cost claim is unmeasured"*. A
30-day instrumented window, 7 October to 6 November, measured it. The result was published
on 9 November as a Zenodo preprint ([`paper/`](paper/)).

As Table 1 below shows, most of the saving came from the free tool-using model, not from
saved automations. That was not what the design expected.

| Of the owner's 185 requests | Share | What answered |
|:--|--:|:--|
| Scripts: intents, automations, loose match, router | **24 %** | no model at all |
| The free model alone | **46 %** | Groq with Nova's tools |
| Handed up by the free model | 28 % | Claude, told what was tried |
| Straight to a paid agent | 2.7 % | asked for by name |
| **Never reached a paid model** | **70 %** | |

*Table 1: Where 30 days of requests ended — 70 % never reached a paid model, and the free
model with tools, not the automations, did most of that. Source: the paper, §6.*

Three findings changed what was built next:

1. **The long tail is real.** 33 of 42 task types happened once. Promotion can only ever
   cover the head of the distribution. The tail needs a cheap brain that can *do* things,
   which is what the free tier with tools is.
2. **Nova's own background work spent 55 % of the $22.39.** It started 83 requests of
   its own, and most went straight to, or were handed to, a subscription agent. It cost
   more than everything the owner asked for. A cost-aware assistant has to count what it
   starts by itself.
3. **The meter was wrong three times.** Claude's per-process running total was read as a
   per-turn cost ($47.78 recorded against $10.13 used). A handoff counted as two answers.
   Every model turn was counted twice. The lesson, kept in the code since: one request is
   one record, and cost comes from the provider, per turn.

A median free-model turn took 8 s and 4.6 k tokens; a median Claude turn took 24 s and
204 k tokens. That ratio is why the next three phases all push work towards the free tier.

---

## Phase 12 · Two agents for one job, and "act or talk" (13–16 October)

A month of work arrived on 13 October in one commit: AfterThought (a proactive memory of
what was on screen), the usage ledger, the Today panel, the schedule, and the Manga × HUD
canvas with its *Needs you* list. Three routing changes followed within three days:

- **Every turn is judged act or talk** (`understanding.py`), by rules first and a free
  model only when the rules can't tell. Chat goes to a tool-less conversation, and only a
  request goes down the cascade. Talking no longer needs a talk mode switched on first.
- **Claude Code and Antigravity stand in for each other** (`agents/failover.py`). No check
  runs before a turn. A turn that comes back empty (signed out, out of usage, crashed) goes
  to the other agent once, which is told to check what was already done.
- **An automation has its own fallback.** Spotify falls back to YT Music inside the
  automation, with no model involved.

The pattern: failure handling moved *into* each tier, so a failure in one tier no longer
meant a jump to the most expensive one.

---

## Phase 13 · A new machine (5–13 November)

On 5 November the machine moved from Windows 11 to Ubuntu on GNOME Wayland. Wayland forbids
what the Windows version relied on: reading other windows, sending keys, drawing over
apps. A small GNOME Shell extension of Nova's own gives those back, one named call at a
time ([`docs/linux.md`](docs/linux.md)).

The brains changed in the same week:

- **NVIDIA Nemotron became the front door**, with Groq taking the turn if NVIDIA is down,
  and only then Claude. It has no step cap. Instead a *stall watch* stops a loop after three
  rounds with no progress and says why. The first live research run had been cut off at
  sixteen steps while it was still reading new sources (10 November).
- **Research became a fixed pipeline** (`research/`): plan, gather, notes with verbatim
  quotes checked against the source, a draft from verified facts only, then a fact check
  with numbers checked by code. A model writing a report freely invents figures. A
  pipeline that checks every number before saving can't let one through.

---

## Phase 14 · Understanding by meaning (14 November)

Seven packages in one day (A1–A7, B1–B2 in [`docs/decisions.md`](docs/decisions.md)),
all about what a phrase *means* before any model sees it:

| Package | What it does |
|:--|:--|
| One normaliser | Every matcher sees the same cleaned text, so "pull up" and "open" stop disagreeing |
| Command frames | `commands.toml`: an action and its values, not a phrase. "Open the news" is a site, not a file called "the news" |
| Values filled like a person would | One question with options at most, never three in a row |
| Follow-ups | "Play it again", "no, I meant YouTube", "pause the music and open github" |
| A golden utterance set | Real phrases with their expected reading; it found eight misreadings on its first run |
| Every automation ends verified, unverified or failed | A run proves what happened from the app itself, e.g. Spotify's window title |
| `nova macro doctor` | Checks every automation against this machine, and allows one music player at a time |

This tier is free and instant, and it answers requests that used to reach a model only
because they were phrased a little differently.

---

## Phase 15 · Hands for the free brains (5 December)

The paper's long tail meant the free tier had to *do* more, not just talk. So the online
brains got a terminal ([`docs/driver.md`](docs/driver.md)):

- **One bash session, every command checked** before it runs: run, ask by voice, or
  refuse. In auto mode only deletes, code writes, sending, logging out and scripts are
  asked.
- **A terminal run that worked becomes an automation.** The proposal is written *from
  the commands that actually ran* (`driver/promote.py`), not from a model's memory of
  them, and it still goes through the pending door from phase 10.

The same day showed the risk of that power. The owner asked to open a repository the
brain had just cloned. The index hadn't seen the folder yet, so the brain spent eight
minutes on `find | grep` over every Markdown file in DATA. The owner:

> *"make sure open items open the items and its tool is also used insted of using
> terminal they should be able to call tools direcctly"*

The fix was not a longer prompt. Nova now records what it makes and opens
(`agents/items.py`), and `open_item` checks there, then the usual folders, before
anything else. The prompt says *tools before the terminal*, and searches stay bounded.
The same log showed the brain asking ten questions in a row and asking for a token to be
pasted. The token then went to a cloud model. Now a key is blanked before anything leaves
the machine (`secrets_guard.py`), and a job may ask at most two questions.

---

## Phase 16 · Reacting to what the owner is doing (5–6 December)

AfterThought had been watching the screen since October and suggesting related memories.
Replayed over its 359 real suggestions, nearly all were noise: the window already in front,
a menu bar, a copy, Nova's own words. After seven rules, 13 of 215 survive
(roadmap L3). The owner was clear that this missed the point:

> *"no the suggestion is not the problem like i am developing assistant so the next time
> i open it shpould ask that the last time this was done will you like to work on that
> subject more"*

and then, more precisely:

> *"No whenver i open it should ask relevant questions or answers not just read the
> memory"*

So, on returning to a project after 45 minutes or more, Nova reads how the last Claude Code
session there ended, plus recent commits. The free model writes one question about the
next step, and a yes starts that step (`afterthought/resume.py`, L4).

The last fix in this record is the same lesson at the smallest scale:

> *"i said play something refreshing and it took the it as plain fact which is wrong and
> then went to open yt music and played the song it did it because it was a failover
> fallback which is okay but got triggered wrongly"*

Three tiers each did their job and the result was still wrong. The phrase matcher took a
mood as a title. The typing step trusted an AT-SPI call that reported focus it didn't
have, so the keys reached Spotify's window, where the space is play/pause. The fallback
then repeated the misreading in another app. The fixes:

- a mood becomes one real song, picked by the free model from what was played lately
  (`automation/mood.py`);
- typing proves the cursor is in the field before a key is sent;
- "no, I didn't mean that" is a correction, not small talk.

---

## From finishing a task to routing by what has been learned

Read end to end, the phases above are one change. On 15 September Nova finished tasks:
whatever was said went to a model, and the model did it. By 6 December no single place
decides where a request goes. The route comes out of what Nova has learned and recorded:

- the automations it has saved;
- the recipes and fallback ladders it keeps;
- the command catalogue;
- what it made or opened in the last day;
- how the last session on a project ended.

The same sentence takes a cheaper path in December than it did in September, and nobody
rewrote a router to make that happen. That is what *emergent* means here.

As Figure 1 below shows, the cascade the code runs today has three bands, and each tier
only passes on what it can't do itself.

```mermaid
flowchart TD
    IN([Said or typed]) --> SEC[Keys blanked<br/>before anything else]
    SEC --> CTX{A reply to a question,<br/>a correction, a follow-up?}
    CTX -->|yes| DONE
    CTX -->|no| AUTO{Saved automation?<br/>a mood becomes a song}
    AUTO -->|match| DONE([Done, said, recorded])
    AUTO -->|no| INT{Instant intent or<br/>command frame?}
    INT -->|match| DONE
    INT -->|no| JUDGE{Act or talk?}
    JUDGE -->|talk| TALK[Conversation<br/>free model, no tools]
    JUDGE -->|act| LOOSE{Loose match /<br/>which script?}
    LOOSE -->|a script| DONE
    LOOSE -->|none| FRONT[NVIDIA Nemotron, Groq if down<br/>Nova's tools + a checked terminal<br/>+ recipe, ladder, recent items]
    FRONT -->|finished| DONE
    FRONT -->|stalled, failed,<br/>or too big| PAID[Claude Code ⇄ Antigravity<br/>told what was tried]
    PAID --> DONE
    DONE -.->|repeats| PEND[Pending automation<br/>reviewed, then kept by the owner]
    PEND -.-> AUTO
    DONE -.->|how it went| REC[Recipe · ladder · items]
    REC -.-> FRONT

    style AUTO fill:#0d1117,stroke:#3fb950,color:#e6edf3
    style INT fill:#0d1117,stroke:#3fb950,color:#e6edf3
    style CTX fill:#0d1117,stroke:#3fb950,color:#e6edf3
    style LOOSE fill:#0d1117,stroke:#3fb950,color:#e6edf3
    style JUDGE fill:#0d1117,stroke:#d29922,color:#e6edf3
    style FRONT fill:#0d1117,stroke:#d29922,color:#e6edf3
    style TALK fill:#0d1117,stroke:#d29922,color:#e6edf3
    style PAID fill:#0d1117,stroke:#f85149,color:#e6edf3
    style PEND fill:#0d1117,stroke:#8957e5,color:#e6edf3
    style REC fill:#0d1117,stroke:#8957e5,color:#e6edf3
```

*Figure 1: The cascade on 6 December 2026 — green tiers cost nothing, amber ones a free
model, red a subscription turn. The dotted arrows are how a request answered at the top
today is answered lower down next time.*

Table 2 sets the same cascade against time. Each row is a tier, and when it arrived.

| When | Tier or loop added | What it took off the paid agents |
|:--|:--|:--|
| 15 Sep | Voice → `claude` CLI, regex intents, TOML automations | Nothing yet: everything else went to Claude |
| 16–17 Sep | Noise gate | Requests that were never said |
| 18 Sep | Automation promotion | Anything repeated three times |
| 22 Sep | A free tool-using model with web search, escalation, recipes | Questions about anything current, lookups, app control |
| 23 Sep | Orchestrator; a router that only picks scripts | Parallel errands; phrasings near a script |
| 24 Sep | Proposals reviewed before they run | Nothing directly; it keeps the loop safe |
| 14 Oct | Act or talk | Chat that used to start tasks |
| 16 Oct | Claude ⇄ Antigravity; fallbacks inside automations | Failed turns no longer climb to the top |
| 13 Nov | NVIDIA front door, stall watch, research pipeline | Long jobs that used to need Claude |
| 14 Nov | Normaliser, command frames, follow-ups, golden set | Rephrasings, corrections, compound commands |
| 5 Dec | A checked terminal; terminal runs become automations; items | Shell work, and opening what was just made |
| 6 Dec | Moods, focus-proved typing, rejections | A wrong reading no longer escalates |

*Table 2: Twelve steps from "send it to Claude" to "send it only where nothing cheaper
can" — each tier was added because a real request showed the gap below it.*

---

## What led to what

```mermaid
flowchart TD
    NOAPI[No API billing<br/>15 Sep] --> CLI[Drive the claude CLI]
    CLI --> COST[A turn costs quota,<br/>so don't make the turn]
    COST --> CASCADE[The routing cascade]

    NOISE[A day of garbage<br/>transcripts, 16 Sep] --> GATE[Noise gate<br/>Whisper log-prob]
    TEACH["teach yourself…"<br/>18 Sep] --> PROMO[Automation promotion<br/>AGENTS.md §12]
    PROMO --> TAG[The TASK tag]
    TAG --> RECIPES[Recipes<br/>23 Sep]
    COST --> RECIPES

    PHONE["can you control<br/>my phone", 19 Sep] --> NAMED[Named actions,<br/>never shell]
    NAMED --> REFUSE[run_shell declined<br/>22 Sep]

    WHO["what exactly am I<br/>talking to?", 20 Sep] --> PERSONA[Three-layer persona]
    PERSONA --> DRIFT[voice-check]
    PERSONA --> CONFLICT[Guard would corrupt<br/>a proxy post — open]

    LESSGROQ["use less and less<br/>of claude", 22 Sep] --> WEB[Web reach]
    LESSGROQ --> ESC[Escalation]
    CASCADE --> LESSGROQ
    RECIPES --> ORCH[Orchestrator<br/>23 Sep]
    PLANDAG[Plan DAG, day 1] --> ORCH

    PROMO --> PENDING[Proposals reviewed,<br/>never applied, 24 Sep]
    LESSGROQ --> MEASURE[30-day measurement<br/>70% never paid, Nov]
    MEASURE --> TAIL[Long tail: 33 of 42<br/>task types once]
    TAIL --> FRONT[NVIDIA front door<br/>+ stall watch, 13 Nov]
    TAIL --> DRIVER[A checked terminal<br/>for free brains, 5 Dec]
    DRIVER --> PENDING
    DRIVER --> ITEMS[Tools before terminal<br/>items, secrets, 5 Dec]
    FRAMES[Command frames,<br/>follow-ups, 14 Nov] --> MOOD[A mood is music;<br/>rejections, 6 Dec]
    AT[AfterThought, Oct] --> RESUME[Back on a project:<br/>ask the next step, 5 Dec]

    style NOAPI fill:#0d1117,stroke:#f85149,color:#e6edf3
    style NOISE fill:#0d1117,stroke:#f85149,color:#e6edf3
    style TEACH fill:#0d1117,stroke:#d29922,color:#e6edf3
    style WHO fill:#0d1117,stroke:#d29922,color:#e6edf3
    style LESSGROQ fill:#0d1117,stroke:#d29922,color:#e6edf3
    style PHONE fill:#0d1117,stroke:#d29922,color:#e6edf3
    style CASCADE fill:#0d1117,stroke:#3fb950,color:#e6edf3
    style RECIPES fill:#0d1117,stroke:#3fb950,color:#e6edf3
    style ORCH fill:#0d1117,stroke:#8957e5,color:#e6edf3
    style MEASURE fill:#0d1117,stroke:#3fb950,color:#e6edf3
    style DRIVER fill:#0d1117,stroke:#8957e5,color:#e6edf3
    style RESUME fill:#0d1117,stroke:#8957e5,color:#e6edf3
```

*Figure 2: What led to what, 15 September to 6 December — nearly every arrow starts at a
real failure or a request in the owner's words, and the measurement in November redirected
everything after it.*

---

## Patterns that emerged

**Three times, the fix was to stop trusting a model's judgement.** Told "read a skill if
one fits", Groq answered from memory and never opened the skill whose own description
quoted the exact question. Told "delegate what you can't do", it replied *"I've handed
that to Claude"* **without calling the tool** — a fabricated action, the one failure a
user cannot detect for themselves. Told to reuse what worked, it needed the recipe
matched and handed to it. In all three the answer was the same: match locally,
deterministically, then tell the model what was found. Instruct-and-hope does not hold.

**Testing found what reading could not.** Every one of the search bugs, the skill
non-loading and the fabricated handover looked fine in source and failed live. Several
would have shipped silently — a search that always returns nothing raises no error.

**Documentation is where the design gets decided.** `AGENTS.md`, `docs/recipes.md`,
`docs/publishing.md` are not write-ups of finished code; the constraints get argued out
in them first. The rule about the camera being a sensor, the reason approval is per
draft and never a mode, the note that a persona guard would corrupt a proxy post — each
was written before or instead of code.

**The meter has to be built as carefully as the thing it measures.** Three counting errors
inflated the savings before anyone looked, and each looked fine in isolation. A number
that only goes in the direction you hoped deserves the most suspicion.

**A tier that trusts the one above it repeats its mistakes.** The YT Music fallback
searched for the same misread mood that Spotify had, and the typing step trusted a
focus call that lied. Each tier now checks its own input, its own result, or both.

**Irritation is a signal.** *"do i need to spell it out for you"* and *"say use claude
for the harder parts"* are the same complaint two phases apart: the assistant made the
user do work it should have done. Both got fixed by removing a decision from the user.

---

## The honest ledger

Things believed but not demonstrated, recorded so they aren't mistaken for results:

| | |
|:--|:--|
| **The cost claim was measured once, not tracked.** | 70 % of 185 owner requests over 30 days never reached a paid model (the preprint). There is no measurement since: the NVIDIA front door, command frames and the terminal driver all came after the window closed. |
| **The quality trade is unmeasured too.** | Groq is weaker than Claude. Some answers will be worse, and escalation only catches hard failures — not "answered confidently and mediocrely". |
| **`camera_photo` has never run against the phone.** | `nova_bridge.py` needs re-copying to the phone first. Committed and documented as untested. |
| **Chrome's default-profile CDP restriction is unverified.** | Proving it needs every Chrome window closed. What *was* verified: a dedicated profile works on Chrome 153. |
| **A narrator layer was agreed and never built.** | Making Groq the front door removed most of its justification — Groq already speaks in Nova's voice from its own prompt. Still buildable for the Claude minority and ambient events. |
| **Two identities are designed, not built.** | Nova on its own accounts and as a proxy on the owner's. See the last section of `docs/publishing.md`, including the guard conflict. |
| **Background work is still the biggest spender.** | 55 % of the measured cost. Nothing since has capped it. |
| **The talk route can invent.** | It has no tools, and on 6 December, asked about the owner's work, it listed things that may not be true. Not fixed. |
| **L3 and L4 are unproven in use.** | The AfterThought filters and the return question pass their tests and a replay. The three-day check and the first real return are open. |

---

## Reading further

| Document | What it covers |
|:--|:--|
| [`README.md`](README.md) | What Nova is and how to run it, with the user flow |
| [`AGENTS.md`](AGENTS.md) | The rules any coding agent follows here, including promotion |
| [`docs/recipes.md`](docs/recipes.md) | How a job that worked is recorded and fed back |
| [`docs/journal.md`](docs/journal.md) | The day-by-day record behind Nova's continuity |
| [`docs/standing_agent.md`](docs/standing_agent.md) | Standing goals, capture and editing |
| [`docs/publishing.md`](docs/publishing.md) | The gate, the three arms, and the two-identity design |
| [`docs/overview.md`](docs/overview.md) | The whole system, with its limits stated |
| [`docs/decisions.md`](docs/decisions.md) | Every behaviour change since November: why, evidence, how to undo |
| [`docs/jarvis_roadmap.md`](docs/jarvis_roadmap.md) | What is next, one package per session |
| [`paper/`](paper/) | The 30-day measurement, with its three counting errors |

<div align="center">
<br>
<sub>Eighty-three days. The next measurement that matters is a second window, after the front door, the frames and the driver: does the paid share keep falling?</sub>
</div>
