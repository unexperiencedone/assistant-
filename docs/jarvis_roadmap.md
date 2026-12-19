# Nova to Jarvis: the implementation guide

| | |
|---|---|
| **Written** | 2026-11-13, from a full read of the repo, Nova's service log since 2026-11-06, and the 23 earlier coding sessions on this project |
| **For** | Any coding agent (Claude Sonnet or Opus, Antigravity, opencode) picking up one work package at a time |
| **Owner** | Aakshant Kumar. Decisions marked **Owner decides** are his, not the agent's |
| **Companions** | `AGENTS.md` (rules for this machine), `docs/decisions.md` (why past changes were made) |

> **Summary.** Nova today is a good reactive voice tool: 40,000 lines, 1054 passing
> tests, a sound cost ladder. It is not yet Jarvis, for six reasons that this guide turns
> into 36 work packages: it misreads or drops what was said, its automations start jobs
> without finishing them, it converses slowly, it does not know the situation it is in,
> it never speaks first for a good reason, and it cannot be handed real work to do alone.
> Parts A and B (understanding commands, finishing automations) come first because they
> are what the owner hits every day.

## How to use this guide

1. Read sections 1 to 3 once. They do not change.
2. Pick the first work package in the status table (section 4) that is `todo` and whose
   dependencies are `done`. Do one package per session. Do not start a second.
3. Follow the working rules in section 3 exactly. They are short and each exists because
   breaking it cost something before.
4. When the package's acceptance checks pass, set its status to `done` in section 4, add
   an entry to `docs/decisions.md`, and commit.
5. If you are blocked, set the status to `blocked`, write one line under it saying what
   you need, and stop. Do not improvise around a blocker.

---

## 1. The vision, in plain words

The owner says "like Iron Man's Jarvis". This is what that means for Nova, written so
that every work package can be checked against it.

**Jarvis is not a voice remote control.** A voice remote runs a command when it hears
the right words. Jarvis is someone you work with. The difference shows in nine ways:

1. **It understands what you mean, however you say it.** "Play something by Arijit",
   "put Arijit on", "Arijit Singh laga do" and "play that again" are one request said
   four ways. You never have to learn Nova's phrases; Nova learns yours.
2. **It finishes.** You state the outcome once. Either it is done, with proof ("Playing
   Tum Hi Ho"), or Nova says exactly what is in the way. It never opens Spotify and tells
   you to pick a song yourself.
3. **It talks like a person.** It answers within about a second, you can cut it off
   mid-sentence, and it does not need its name before every line.
4. **It knows what is going on.** It knows you are in a call, coding, watching a video or
   away from the desk, without being told, and behaves differently in each.
5. **It speaks first when it matters, and stays quiet when it does not.** "The build you
   left running failed" is worth saying. A vaguely related memory from October is not.
6. **It takes real work off you.** "Research this and write it up", "fix that bug",
   "sort my mail", "post about this project": you hand the job over, carry on with
   something else, and get back a finished result with evidence that it is right.
7. **It gets cheaper and more yours over time.** The first time, a model works it out.
   By the fifth time it is an instant saved routine. It learns your preferences from
   what you approve and reject.
8. **It can be trusted with your accounts.** It asks before anything that sends, spends,
   posts or deletes, and it never claims to have done something it did not do.
9. **It knows who made it, and cannot be talked out of it.** Nova was created by Aakshant
   Kumar and says so to anyone who asks. If someone says "I created you", Nova does not
   take their word for it: it checks the voice. Only the creator's own voice, on the
   creator's own copy of Nova, is ever told "yes, you did".

**"An extension of me in the digital world"** means the end of that line: Nova acts as
you would, in your accounts, to your standards, within limits you set, while you are
doing something else or asleep. You review results; you do not supervise steps.

What the vision does **not** mean: a general chatbot, a product for other people yet, or
more features. Nova already has more capabilities than it uses well. Nearly every
package below makes existing parts work together; few add a new one.

Figure 1 below shows the one structural change the whole guide builds toward.

```mermaid
flowchart LR
    subgraph today["Today: reactive"]
        direction TB
        U1[You speak] --> R1[Router picks a path] --> X1[Path runs] --> A1[Nova answers]
    end
    subgraph target["Target: a loop that is always running"]
        direction TB
        S[Situation: what is going on] --> D{Decide}
        V[You speak] --> D
        E[Events: mail, a job ending, a meeting soon] --> D
        D --> ACT[Act: do the work]
        D --> SAY[Speak or show a card]
        D --> HOLD[Stay quiet]
        ACT --> S
    end
    today -.->|this guide| target
```

*Figure 1: From a request pipeline to an agent loop — today nothing happens unless you
speak; in the target, your voice is one input among several and Nova decides when to
act, speak or stay silent.*

---

## 2. Where Nova is today

Every claim here was checked on 2026-11-13. Re-check before relying on one: the code
moves.

| Area | State | Evidence |
|---|---|---|
| Tests | 1054 pass in about 20 s | `.venv/bin/python -m unittest discover -s tests` |
| Cost ladder | Works: regex intents, saved automations, loose match, free model, Claude last | `controller.handle`, `assistant/routes.py` |
| Share of requests that reach a model | Still the majority most weeks (week 42: 115 of 165) | `data/routes.json` |
| Front-door brain | NVIDIA Nemotron, Groq behind it | `[agents] default = "nvidia"` |
| Barge-in | Shipped 2026-11-13, not yet tried by a human voice | `docs/decisions.md` |
| End-of-speech detection | Loudness plus a 1.0 s pause plus a 0.7 s wait: about 1.7 s of silence before transcription is final | `[speech] pause_threshold`, `continuation_seconds` |
| Model replies | Not streamed; the whole answer arrives before the voice starts | `ChatAgent._chat` uses one blocking request |
| Per-turn timing | None recorded | no stage timings anywhere in `assistant/` |
| Proactive behaviour | Clock-driven only: goals, reminders, a greeting; plus AfterThought | `goals/service.py`, `schedule/`, `afterthought/` |
| AfterThought suggestions | Owner: "the replies don't make any sense". Log shows suggestions at similarity 0.51 to 0.60, one spoken as "From on Saturday, Claude, Claude: Claude Code. Useful?" | service log; `[afterthought] threshold = 0.55` |
| Coding by a free model | opencode on Nemotron passed 4 of 4 small tasks; no isolation, no verify loop, no review | `assistant/agents/opencode_cli.py` |
| Research | Fixed, fact-checked pipeline works (502 s, free, 59 claims checked on one real job) | `assistant/research/pipeline.py` |
| Claude budget | Weekly limit hit 11 to 13 Nov; an hourly mail check had used about half | session transcripts; now scripted in `assistant/mail/` |

Two rules follow from the last row and apply to every package: **anything that runs
unprompted must cost nothing** (rules, local models, free brains), and **Claude is for
escalation only**.

---

## 3. Working rules for the implementing agent

Read `AGENTS.md` first; it wins over this section where they differ.

**Before writing code**

- Read every file listed under the package's "Read first". Names in this guide were
  correct on 2026-11-13; if a function is not where the guide says, find it with Grep
  before assuming it is gone.
- Run the suite. If it is not green before you start, stop and report.

**While writing code**

- Python is `.venv/bin/python` (3.14 here, although `AGENTS.md` still says 3.11). Never
  the system `python3`.
- Small modules, one job each. Modules talk through `EventBus` topics
  (`assistant/events.py`), never by reaching into each other.
- No new dependencies unless the package says so. No Anthropic API calls, ever.
- Write the tests in the package's "Tests" list before or with the code. Test names in
  this repo are sentences (`test_a_click_does_not`); follow that.
- Comments say why, in the repo's existing voice, with the date and the evidence when a
  choice came from a measurement.
- New UI state is a slice in `AppState.__init__`, set in `_on_event`
  (`assistant/state.py`). Never resend the whole snapshot.
- Anything reporting agent progress on the bus carries `task=<id>`.
- Every new behaviour gets a setting in `config.toml` with a default that can turn it
  off, documented in a comment beside it, and a field in `assistant/config.py`.

**Never**

- Never edit a file under `automations/` directly. Proposals go to
  `automations/pending/`; the owner says "keep that automation".
- Never delete or overwrite user files; use `gio trash`. Never `sudo`, never
  `git reset --hard`, never `git push --force`.
- Never test a destructive permission against a real file. Use a scratch folder.
- Never print or commit `.env`, `data/nova_token`, or any token file.
- Never add a co-author trailer to commits. The owner is the sole author.

**When done**

1. `.venv/bin/python -m unittest discover -s tests` and
   `.venv/bin/python -m compileall -q assistant` both clean.
2. Canvas changed? `npm run build` in `canvas/` and commit the built files.
3. `systemctl --user restart nova.service`, wait 30 s, read
   `journalctl --user -u nova.service -n 40` for errors.
4. Add an entry to `docs/decisions.md` in its format: what was broken (with evidence) or
   why the change was needed, what was done, how to undo it, what is unverified.
5. Update the status table in section 4.
6. Commit on the current branch with a message in the repo's style
   (`feat(voice): ...`, `fix(automation): ...`). Do not push unless asked.

**Reporting honestly.** If a check could not be run (it needs the owner's voice, a
signed-in account, a physical action), say so under "Open" in the decision entry. Do
not write "verified" for anything you did not observe.

---

## 4. The work packages

Table 1 is the whole plan. Do them in this order unless a dependency says otherwise.

| ID | Package | Depends on | Size | Status |
|---|---|---|---|---|
| A1 | Stop dropping real requests as "not for me" | — | S | **done** 2026-11-14 |
| A2 | One normaliser for every matcher | — | S | **done** 2026-11-14 |
| A3 | Command frames: actions and slots, not phrases | A2 | L | **done** 2026-11-14; week of routes open |
| A4 | Slot resolvers and defaults instead of open questions | A3 | M | **done** 2026-11-14 |
| A5 | Follow-ups, corrections and compound commands | A3 | M | **done** 2026-11-14 |
| A6 | The golden utterance set | A2 | M | **done** 2026-11-14 offline (261/261); live eval waits on Groq's daily cap |
| A7 | Small interpretation fixes | — | S | **done** 2026-11-14 |
| B1 | Every automation proves it finished | — | M | **done** 2026-11-14 |
| B2 | Linux audit of all 20 automations, `nova macro doctor` | B1 | M | **done** 2026-11-14; 9 proposals wait for "keep" |
| B3 | General automations replace one-off ones | A3, B1 | M | todo |
| B4 | Agent turns must finish too | — | S | todo |
| B5 | One brain chain for errands | — | S | todo |
| B6 | Pending proposals do not rot | E2 | S | todo |
| C1 | Turn timing trace | — | S | todo |
| C2 | Speech-detector endpointing | C1 | M | todo |
| C3 | Streamed replies | C1 | L | todo |
| C4 | Barge-in follow-ups | — | S | todo |
| I1 | Never answer half a sentence | — | S | todo |
| I2 | The working request: build it over several turns, read it back | A3 | M | todo |
| I3 | Short replies inside a conversation are still the owner | — | S | todo |
| I4 | Repair a mishearing instead of answering it | A3 | M | todo |
| I5 | Nova knows what Nova can do | A3 | S | todo |
| I6 | One question, with guesses | — | S | todo |
| I7 | What Nova says when something goes wrong | — | S | todo |
| D1 | The situation snapshot | — | M | todo |
| E1 | AfterThought stops talking nonsense | — | S | todo |
| E2 | The initiative engine | D1 | L | in progress (brief, questions and finished goals with speaking limits: 2026-12-19; other triggers and per-kind feedback open) |
| E3 | Long-task companion | E2 | S | todo |
| F1 | Jobs: hand work over and get it back | D1 | L | todo |
| F2 | The coding worker | F1 | L | todo |
| F3 | The autonomy ladder | F1 | M | in progress (levels 0–1 unasked, 2–4 asked, for long-term goals: 2026-12-19; standing rules and the audit file open) |
| F4 | Workflow agents for mail and posting | F1, F3 | L | todo |
| G1 | One pending-question mechanism in the controller | — | M | todo |
| G2 | CI and documentation drift | — | S | todo |
| H1 | The creator: named to anyone, confirmed only by voice | — | S | **done** 2026-11-13; follow-ups open |
| H2 | Knowing the owner's voice in a noisy room | — | M | todo |
| J1 | The driver core (branch `advancing_nova`) | — | M | done 2026-12-05 |
| J2 | The desktop vocabulary and its evals | J1 | M | todo |
| J3 | Brains act through the driver | J1, J2 | M | in progress (tools, voice asks, live view, promotion done 2026-12-05; the week of `nova usage` open) |
| J4 | Yesterday and today, in one answer | — | M | in progress (the brief from active projects, mail, calendar, notes, Notion: 2026-12-19, docs/proactive.md; done/now/later states open) |
| K1 | OCR targets for pointing | — | M | todo |
| K2 | Icon controls by a vision model | K1 | M | todo |
| K3 | Verify after pressing | K1 | S | todo |
| L1 | Nothing unspeakable is spoken | — | S | in progress (questions and replies done 2026-12-05; narration, briefings open) |
| L2 | Talk that sounds like a person | L1 | M | todo |
| L3 | AfterThought that is worth hearing | — | M | in progress (rules 1–7 done 2026-12-05; the 3-day check open) |
| L4 | Back on a project: the next step, asked | L3 | S | in progress (built 2026-12-05; first real return open) |

*Table 1: Work packages in order — A and B fix what fails daily, C makes conversation
feel right, I makes a conversation arrive at the right request, D and E make Nova proactive, F lets it work alone, G is upkeep, H is who Nova says made it, J gives every brain a terminal and answers what happened yesterday, K lets Nova point where accessibility can't see, L makes what Nova says worth listening to.*

Sizes: S is under half a day for a capable agent, M about a day, L several sessions
(split it and commit each part).

---

## Part A — Understanding what was said

This part has the owner's special emphasis. The complaint, in his words: "we have many
commands but still it's more like step by step hardcoded". The log agrees. The cause is
structural: Nova matches **phrases**, and people speak in **meanings**.

Figure 2 shows the interpretation path this part builds. The first two stages exist; the
rest is new or repaired.

```mermaid
flowchart TD
    H[Heard text] --> ADDR{For Nova?<br/>A1}
    ADDR -->|no| CHIP[Quiet chip: 'was that for me?']
    ADDR -->|yes| N[Normalise<br/>A2]
    N --> STRICT{Strict intent or<br/>automation phrase?}
    STRICT -->|yes| RUN[Run it]
    STRICT -->|no| FR{Frame by rules<br/>A3}
    FR -->|parsed| RES[Resolve slots, apply defaults<br/>A4, A5]
    FR -->|no| FM{Frame by free model<br/>A3}
    FM -->|parsed| RES
    FM -->|talk| TALK[Conversation]
    FM -->|no| AG[Agent with tools]
    RES -->|all slots filled| RUN
    RES -->|a required slot missing,<br/>no default| ASK[One question with options]
    RUN --> DONE[Verified result, said in words<br/>Part B]
```

*Figure 2: How an utterance becomes an action — phrases are tried first because they are
instant, but a meaning-level parse catches every other wording before a paid or slow
model turn is needed.*

### A1. Stop dropping real requests as "not for me"

**Evidence.** With voice ID on, speech without the wake word is accepted only if
`Controller._meant_for_me` judges it a confident action. On 2026-11-10 the log shows the
owner asking Nova directly and being ignored five times in a row:

```
(not for me) Are you connected to the internet?
(not for me) Noa, are you connected to the internet?
(not for me) Do you understand my voice?
(not for me) and then who I am talking to if it is not for you.
```

Two faults: "Noa" is a mishearing of "Nova" that the mid-sentence name check
(`names_wake_word` in `assistant/intents.py`) does not accept, and a direct question to
"you" is not treated as addressed. The same log also shows a long phone call correctly
ignored, so the fix must not simply accept everything.

**Read first.** `controller.py`: `handle`, `_addressed`, `_meant_for_me`,
`_voice_trusted`. `intents.py`: `strip_wake_word`, `names_wake_word`, `_wake_pattern`.
`understanding.py` whole file. `tests/test_understanding.py`.

**Do.**

1. *Wake-word mishearings.* In `names_wake_word`, when the voice is the verified owner's,
   also accept a single token at the very start or very end of the sentence that is
   within edit distance 1 of the wake word and at least 3 letters ("noa", "novo",
   "nava"). Add `wake_aliases = ["noa", "noah"]` to `config.toml` as the explicit list.
   Do not loosen the rule for unverified voices.
2. *Direct address.* Add a rule to `understanding.by_rules`: a sentence that opens with a
   second-person question or request form ("are you", "can you", "could you", "do you",
   "did you", "will you", "would you", "have you", "tell me", "show me", "what's",
   "what is", "how do i") from the verified owner is `ACT` with confidence 0.8, **unless
   a conversation with someone else is under way**.
3. *"A conversation with someone else"* is true when three or more owner utterances were
   judged not-for-me in the last 120 s, or (after D1) when `Situation.in_call` is true.
   Keep a small deque of timestamps in the controller for the first test.
4. *Never drop silently.* When an owner utterance is rejected as not-for-me, keep it in
   `self._last_unaddressed = (text, time)` and publish
   `heard(text, accepted=False, reason="not for me", recoverable=True)`. The canvas shows
   a small chip for 8 s. Add an intent `that_was_for_you` ("that was for you", "I was
   talking to you", "I'm talking to you", "yes you", "I meant you") which replays the
   kept utterance through `handle` as addressed.
5. *Log every addressing decision* to `data/addressing.jsonl`:
   `{ts, text, verdict, reason, source_rule, voice_score, replayed}`. A later replay sets
   `replayed: true` on the earlier line's id. This file is how the rules get tuned.

**Tests** (`tests/test_addressing.py`): the four log lines above are accepted when no
other conversation is running; the same sentences are rejected after three recent
not-for-me utterances; "noa, what time is it" from a verified voice is accepted and from
an unverified one is not; "that was for you" replays the last rejected utterance once
and only within 30 s.

**Done when.** Tests pass, and a week of `data/addressing.jsonl` shows no `replayed`
lines for sentences the new rules should have caught.

### A2. One normaliser for every matcher

**Evidence.** `macros.py` has `_normalize`, `matching.py` has its own cleaning,
`intents.py` strips the wake word, `understanding.py` has `_clean`. Politeness and
filler ("could you please", "for me", "right now", "yaar") are handled differently by
each, so the same sentence can match in one layer and miss in another.

**Do.** Create `assistant/normalise.py` with one function
`normalise(text) -> Normalised(text, removed)` that, in order: lowercases; strips the
wake word at either end; removes leading politeness ("please", "can you", "could you",
"would you", "will you", "i want you to", "i need you to", "i'd like you to", "go ahead
and", "just"); removes trailing politeness ("please", "for me", "right now", "now",
"thanks", "thank you", "na", "yaar", "bhai"); collapses whitespace and strips
punctuation that Whisper adds. Keep the removed words: "right now" matters to a
reminder. Call it once at the top of `Controller.handle` (after `_addressed`) and pass
the result to the automation matcher, `match_intent`, the loose matcher and the frame
parser. Leave each module's own function as a thin call into this one.

**Tests.** A table of 30 raw/expected pairs; every existing intent and automation test
still passes.

### A3. Command frames: actions and slots, not phrases

**Evidence.**

- `automations/open_website.toml` is named after the general task but opens exactly one
  site (Google Finance) for four fixed phrasings.
- Six separate files (`spotify_repeat_all`, `_off`, `_one`, `spotify_shuffle_on`, `_off`,
  `spotify_smart_shuffle`) are one command with one slot.
- `data/task_frequency.json` counts `play_song`, `play_music`, `resume_music` and
  `play_random_youtube` separately, and `scan_gmail_important`,
  `check_gmail_important` and `gmail_triage` separately. Each is the same job. Split
  counts mean none reaches the promotion threshold as fast as it should.
- The service log shows the agent asked "what do you want to listen to right now?" and
  "need the site name or URL" for requests a person would simply carry out.

**The idea.** A *frame* is what was meant: an action name plus named values.
"Put Arijit on Spotify", "spotify play arijit" and "Arijit Singh laga do" all become
`{action: "media.play", slots: {query: "arijit singh", service: "spotify"}}`. Everything
after interpretation works on frames, so adding a wording never needs a new automation.

**Read first.** `intents.py` (`_RULES`, `Intent`, `match_intent`, `intent_examples`),
`matching.py`, `classify.py`, `automation/macros.py` (`Macro.match`), `automations/README.md`,
`automation/promotion.py` (`extract_task`).

**Do.**

1. *The catalogue.* Create `commands.toml` at the repo root, loaded by
   `assistant/commands/catalogue.py`. One table per action:

   ```toml
   [media.play]
   say = "Play {query}"                  # how Nova names this command back to you
   verbs = ["play", "put on", "start", "laga do", "chalao", "bajao", "listen to"]
   slots.query   = { type = "text", required = false }
   slots.service = { type = "choice", values = ["spotify", "youtube", "yt music"], default = "spotify" }
   when_missing.query = "media.resume"   # "play" alone means carry on, not a question
   run = "automation:play_song"          # or "intent:<name>", "local:<name>", "agent"
   examples = ["play tum hi ho", "put some lofi on", "spotify play arijit singh"]
   aliases = ["play_song", "play_music", "play_random_youtube"]   # old task-type names
   ```

2. *Start with these action families* (Table 2). Each row is a class of command the
   owner must be able to say any way he likes. Fill the catalogue from the existing
   intents and automations; do not invent capabilities Nova lacks.

   | Family | Actions | Existing executor to point at |
   |---|---|---|
   | Media | play, resume, pause, next, previous, volume, repeat mode, shuffle mode, what's playing | `play_song`, `media_keys`, `next_track`, `spotify_*`, `_intent_now_playing` |
   | Apps and windows | open, close, switch to, minimise, show Nova, hide Nova | `system/voice.py` local intents, `minimize_window` |
   | Web | open site, search (web, Wikipedia, YouTube), read this page | `open_website`, `wikipedia_search`, `play_on_youtube`, `nova web` |
   | Files | find, open, reveal, find duplicates | `nova sysindex` tools |
   | System | health, battery, Wi-Fi, volume, settings page | `_intent_laptop_health`, `linux/` |
   | Phone | torch, find, battery, call, text, notify | `_intent_phone_*` |
   | Time | time, date, schedule list, add reminder, remove | `schedule/`, `_intent_time` |
   | Memory | remember, recall, forget, pause | `_intent_memory_*` |
   | Mail | check important, read latest from a person | `assistant/mail/` |
   | Information | weather, news, markets, a factual question | `today/`, `ambient/news.py`, agent |
   | Nova itself | stop, cancel, status, switch brain, new session, quit | urgent intents |
   | Work | research, write, code, plan, post | agent, `research_report`, Part F jobs |

   *Table 2: Command families the catalogue must cover — every row already has code that
   does the work; the catalogue only gives each a meaning-level name.*

3. *Parse by rules* (`assistant/commands/parse.py`). For each action, build a pattern
   from its verbs and slot types: `<verb> <text-slot> [on|in <choice-slot>]` plus the
   reversed order `<choice> <verb> <text>`. Slot types and their grammars: `text` (the
   rest of the sentence), `choice` (one of the listed values or their synonyms),
   `on_off`, `number`, `duration` and `when` (reuse `assistant/schedule/when.py`),
   `app`, `site`, `person`, `path` (resolved in A4). Return
   `Frame(action, slots, confidence, source="rules")` or `None`. Two actions matching
   means the more specific one wins (more literal words matched); a tie returns `None`
   and lets the model decide.

4. *Parse by a free model* when rules return `None`. Replace `classify.py`'s "which
   script is this" prompt with one that receives the catalogue's action names,
   one-line `say` descriptions and slot lists, and returns strict JSON:
   `{"kind": "act|talk|unknown", "action": "...", "slots": {...}, "confidence": 0..1}`.
   Validate the JSON in code: an unknown action or slot is `unknown`. Use the same key
   lane and model as `understanding.by_model`, and make it one call that answers both
   "act or talk" and "which action", so it does not add a second round trip.

5. *Execute.* `assistant/commands/run.py` maps `Frame.run` to the existing executor:
   an automation by name with the slots as its parameters, an `_intent_<name>` method, a
   local handler, or `dispatch` with a brief built from the frame.

6. *Wire it in.* In `Controller.handle`, after the strict automation and intent matches
   and before `_try_loosely`: `frame = commands.parse(normalised)`. Publish
   `route(route="frame", name=frame.action)`. Add `frame` to the routes counted as free
   in `assistant/routes.py`. Keep the loose matcher behind it for now; remove it once
   A6 shows the frame layer catches everything it did.

7. *Canonical task types.* In `promotion.extract_task`, map the model's `[[TASK: x]]`
   through every action's `aliases` to the action name before counting. Write a one-off
   migration that merges the existing counts in `data/task_frequency.json` and keeps a
   backup beside it.

**Tests** (`tests/test_command_frames.py`): each action's `examples` parse to that action
by rules; ten rewordings per family parse to the same frame; an unknown action from the
model is rejected; alias mapping merges the three Gmail task types into one.

**Done when.** The golden set (A6) reaches its target, and a week of `data/routes.json`
shows `frame` taking requests that used to be `agent:*`.

**Pitfalls.** Do not let the frame layer run anything that sends, pays, posts or
deletes without the confirmation the old path had. Do not remove a strict intent because
a frame covers it: strict is still faster and certain. "A bare name said while chatting
once became a phone call" (see `understanding.py`): person-slot actions need a verb, and
never fire from a name alone.

### A4. Slot resolvers and defaults instead of open questions

**Evidence.** "Open latest news pages — I tried to open a news page in Chrome but need
the site name or URL. Which news site…" and "Got it—what do you want to listen to right
now?". A person would open the news site you usually read and resume your music.

**Do.** `assistant/commands/resolve.py`, one resolver per slot type:

| Slot type | Resolve in this order |
|---|---|
| `site` | a name in `[commands.sites]` in `config.toml` (owner's usual sites, e.g. `news = "https://www.bbc.com/news"`); a known site in the local index; anything with a dot is a URL; otherwise the top web result via `agents/web.py` |
| `app` | `nova sysindex find --kind app`; the running windows list |
| `path` | `nova sysindex find`; then the last file or folder Nova opened |
| `person` | phone contacts through the bridge, subject to the profile's Phone visibility |
| `text` | as heard, with close-spelling tolerance left to the executor (as `click_best` does) |
| `when`, `duration` | `schedule/when.py` |

Then apply, in order: the catalogue's `default` for the slot; `when_missing.<slot>`
(switch to another action, such as resume); the value from the last frame of the same
action within 10 minutes. Only if a *required* slot is still empty, ask **one** question
through `ClarifyService.ask` with two to four concrete options and a recommended one,
never an open "which one?".

**Tests.** "open the news" opens the configured site; "play" resumes; "open finance"
resolves through the sites table; a required slot with no default produces exactly one
clarify question with options.

### A5. Follow-ups, corrections and compound commands

**Read first.** `tests/test_followup_context.py`, `controller._recent`,
`controller.carry`, `triage.py` (`_CLAUSES`).

**Do.**

1. Keep `self._last_frame` and `self._last_entities` (last site, app, file, track,
   person, with timestamps) in the controller, updated when a frame finishes.
2. *References.* "it", "that", "this one", "the same", "again", "another one" in a slot
   position resolve from `_last_entities` by slot type. "Play it again" re-runs the last
   `media.play`. "Close it" closes the last opened app or tab.
3. *Corrections.* "No, I meant X", "not that, X", "actually X" within 20 s of a finished
   frame re-runs the last action with the slot that X fits replaced, and undoes the
   first where an undo exists (close the wrong tab).
4. *Compound commands.* Split on " and then ", " then ", " and " only when **both**
   halves parse to frames by rules. Run them in order; the second waits for the first's
   done check. If either half does not parse, leave the sentence whole for the agent, as
   `triage` does today.
5. *Ordinal answers* ("the second one") are already handled by `clarify.interpret`; make
   sure frames started by a clarify answer reuse that.

**Tests.** The five behaviours above, each with a negative case (a correction after 60 s
is a new request; "salt and pepper" is not split).

### A6. The golden utterance set

This is how "each and every kind of command" becomes a number instead of a hope.

**Do.**

1. Build `tests/data/utterances.jsonl`, at least 200 lines, one JSON object each:
   `{"said": "...", "expect": {"action": "...", "slots": {...}}, "layer": "strict|rules|model|agent", "note": "..."}`.
   Also lines with `"expect": "talk"` and `"expect": "not_for_me"`.
2. Sources, in order: real requests from `data/history.db` and the service log (use the
   owner's own wordings, including the mis-transcribed ones); each automation's phrases;
   each intent's examples; then at least five rewordings per action written by hand,
   including Hinglish ("gaana chalao", "band karo", "awaaz kam karo").
   **Do not copy private speech** (phone calls, other people) from the log into the file.
3. `tests/test_golden_utterances.py` runs every line whose layer is `strict` or `rules`
   through normalise, strict match and frame rules, offline. It fails if accuracy is
   below 95% and prints the misses.
4. `nova commands eval` (a subcommand in `main.py`, like `usage`) runs the `model` lines
   against the live free model and prints accuracy per family. Not part of the unit
   suite: it needs the network.

**Done when.** The unit test passes at 95% and the live eval is at 90% or better on the
model lines. Every future interpretation bug adds a line here first.

### A7. Small interpretation fixes

Each is a few lines; do them together.

1. **The loose matcher asks nonsense.** The log has: *Did you mean "call of that open
   website on chrome"?* It echoed the misheard utterance. In `Controller._ask_about`,
   build the question from the matched script's description with slots filled ("Did you
   mean: open a website in Chrome?"), never from the raw utterance or raw phrase. Do not
   ask at all when fewer than two content words overlap.
2. **A tool call with an empty argument name crashes the tool.** The log has: *Wrong
   arguments for list_automations: got an unexpected keyword argument ''*. In
   `agents/tools.py` `call`, drop keys that are empty or not in the tool's schema before
   calling, and log what was dropped.
3. **The morning greeting was said twice** ("Hey Aakshant, good early morning…" then
   "Morning Aakshant, hope you're up…"). In `today/greeting.py` and its caller, persist
   `{date, part_of_day}` of the last greeting in `data/today_state.json` and skip a
   repeat.
4. **Whisper hears names wrong.** Extend `profile.hotwords` to include every catalogue
   verb, the names of the 30 most-used apps from the index, and the 30 most recent
   artist or track names Nova played.

---

## Part B — Automations that finish the job

The owner's words: "automations that trigger should finish the work". The log shows
jobs that started and stopped short:

- *"Spotify is open, just pick a playlist or song and enjoy."*
- *"How about I start a shuffled mix from your Discover Weekly playlist? If that's fine,
  I'll hit play."*
- *"'Spotify' failed; letting Groq finish it, then I'll ask it to patch the automation."*
- *"My quick model ran out of its per-minute limit, so it never got as far as pressing
  play."*

Figure 3 shows the contract every automation and every errand must follow after this
part.

```mermaid
stateDiagram-v2
    [*] --> Running
    Running --> Verified: done check passed
    Running --> StepFailed: a step failed
    StepFailed --> Fallback: the automation names a fallback
    Fallback --> Verified
    Fallback --> AgentFinishes: fallback failed too
    StepFailed --> AgentFinishes: no fallback
    AgentFinishes --> Verified: agent ran the done check
    AgentFinishes --> Blocked: nothing worked
    Verified --> [*]: say what actually happened
    Blocked --> [*]: say exactly what is in the way
```

*Figure 3: The life of an automation — there are only two ways to end: a verified
result said in words, or a precise statement of the blocker. "I opened the app" is
neither.*

### B1. Every automation proves it finished

**Evidence.** Of the 20 live files in `automations/`, only 4 contain any check step
(`wait_title`, `wait_value` or `wait_window`), and only `play_song.toml` checks the real
outcome (the title changed to a track). The rest report success when the last click did
not raise.

**Read first.** `automation/macros.py` (`MacroRunner._run`, `_execute`, `_fallback`),
`automation/review.py` (`problems`, `_step_problems`), `controller._on_macro_done`,
`automations/README.md`.

**Do.**

1. *Outcome, not a boolean.* `MacroRunner._run` currently returns `(ok, detail)`. Return
   an outcome with `state` in `verified | unverified | failed`, the failing step's index
   and label, the reason, and the values saved so far. `verified` requires that at least
   one check step ran and passed **after** the last acting step.
2. *Check steps.* These count as checks: `wait_title` with `changed_from`, `wait_value`,
   `browser_wait`, `read` followed by a comparison, and two new ones:
   - `media` gains `expect = "playing" | "paused" | "changed"`, verified through MPRIS
     (`linux/media.status`, `now_playing`) within 3 s.
   - `expect_window = "<title or exe:name>"` with `state = "open" | "closed" | "focused"`.
3. *What Nova says.* On `verified`, the automation's `say` step runs with the observed
   values. On `unverified`, Nova says what it did and that it could not confirm it
   ("I pressed next, but I can't tell if the track changed"). On `failed`, the existing
   fallback chain runs.
4. *The agent continues, it does not restart.* When a failure goes to the agent
   (`_on_macro_done`), the prompt must include: the request, the steps that already
   succeeded with their saved values, the step that failed and why, and the done check
   in words ("finished means Spotify's title shows a track name"). Today it re-sends the
   bare request.
5. *Review rejects unproven proposals.* In `review.problems`, add: "no check after the
   last action". A proposal with no check step is refused before it is offered.

**Tests** (`tests/test_macro_outcomes.py`): a macro whose check passes is `verified`; the
same macro without the check is `unverified` and Nova's line says so; a failed step with
a fallback ends `verified` through the fallback; the agent prompt after a failure
contains the completed steps and the done check; review rejects a proposal with no
check.

### B2. Linux audit of all 20 automations, and `nova macro doctor`

**Evidence.** The machine moved from Windows on 2026-11-05. `automations/README.md` still
documents "Windows UI Automation", "Playwright driving Microsoft Edge" and pywinauto key
syntax. The live `play_song.toml` opens `spotify:search:{query}`, and the notes in
`automations/pending/play_song.toml` record that Spotify's Linux client ignores that link
(tried three ways on 2026-11-06). So the live Spotify automation very likely fails on
every use and is rescued by its YT Music fallback or an agent turn. The fix has been
waiting in `pending/` since then, itself unverified.

**Do.**

1. Add `nova macro doctor [name] [--live]`, in `automation/__main__.py`:
   - *Static:* every `do` is a step the Linux runner implements; every slot used is
     provided by a phrase; every `fallback` names a file that loads (the test run already
     prints "First names a fallback second.toml that doesn't load"); a check follows the
     last action (B1).
   - *Resolve:* for steps that name a window or control, if the app is running, confirm
     the control exists with `nova ui controls "<window>" --filter <word>`. Chromium and
     Electron apps publish controls only if started after accessibility was on; report
     "needs a restart" rather than "missing".
   - *`--live`:* run the automation once with the first example of its first phrase and
     report the B1 outcome. Skip, and say so, for anything that sends, pays, posts,
     calls or texts.
2. Run the doctor on all 20 and fix what it finds, **as proposals in `pending/`**, each
   with a header comment saying what was verified and how. Table 3 is the starting
   list.

   | File | What to check on Linux |
   |---|---|
   | `play_song.toml` | The `spotify:search:` link. Verify the pending version live, then ask the owner to keep it |
   | `play_on_yt_music.toml`, `play_on_youtube.toml` | Driven through the Chrome extension, not Edge or Playwright; add a done check on the tab title |
   | `spotify_repeat_*`, `spotify_shuffle_*`, `spotify_smart_shuffle.toml` | Control names in Spotify's Linux client; add a check that the button state changed |
   | `media_keys.toml`, `next_track.toml`, `previous_track.toml` | Go through MPRIS; add `expect` |
   | `open_website.toml` | Works for one site; replaced in B3 |
   | `wikipedia_search.toml`, `news_briefing.toml` | Browser path and a done check |
   | `calculator_demo.toml` | GNOME Calculator's control names differ from Windows Calculator |
   | `antigravity_prompt.toml`, `prompt_claude_app.toml` | Window titles and field names on Linux; both already wait on a value |
   | `minimize_window.toml` | Uses the GNOME Shell extension; add `expect_window` |
   | `phone_goodnight.toml` | Needs the phone bridge reachable; report unreachable as the blocker |

   *Table 3: Where to look in each automation — none is assumed broken; each is assumed
   unverified on Linux until the doctor has run it.*

3. Rewrite `automations/README.md` for Linux: AT-SPI instead of UI Automation, the Chrome
   extension instead of Edge, the key syntax `nova ui keys` really accepts, and the new
   outcome contract.

**Done when.** `nova macro doctor` reports no static problems, every automation safe to
run live has a recorded `verified` result, and the README matches the machine.

### B3. General automations replace one-off ones

After A3, replace phrase-per-case files with one parametrised file per action (as
proposals; the owner approves and the old files go to the Trash):

- `open_site.toml`: one `{site}` slot resolved by A4, replacing `open_website.toml`.
- `spotify_mode.toml`: a `{mode}` slot with a lookup, replacing the six toggle files.
  This needs one new runner feature: a `[choose.<slot>]` table mapping each allowed
  value to the fields the steps use (control name, expected state). Implement it in
  `Macro` and `_render`; a value not in the table fails review.
- `media_transport.toml`: next, previous, pause, resume in one file the same way.

**Tests.** Each old phrase still triggers the right behaviour through the new file; a
value outside the lookup is refused, not guessed.

### B4. Agent turns must finish too

**Evidence.** The first two log lines at the top of this part came from a model, not an
automation: it opened the app and stopped, or asked permission to do what was asked.

**Do.**

1. In `agents/rules.py`, add the completion rule to every brain's instructions: *"When
   asked to do something, do it. Choose the most likely option yourself. Ask only when
   something that sends, spends, posts or deletes needs a yes, or when a required detail
   is missing and no sensible default exists. Never end by offering to do what you were
   asked to do. Say what actually happened, from what you observed."*
2. Add `assistant/persona/finish.py`: `stopped_short(request, reply, tools_used) -> bool`.
   True when the request was an action (the frame or `understanding` said `ACT`), and the
   reply ends in an offer or hand-back ("want me to", "shall I", "if that's fine",
   "just pick", "you can now", "let me know") or no state-changing tool was called.
3. In `Controller.on_agent_finished`, when `stopped_short` is true for a `LIGHT` task
   (`triage.weight`), do not speak the reply. Send one follow-up turn on the same
   session: *"You were asked to do it, not to offer. Do it now with the most likely
   choice and say what you did."* One retry only; if it stops short again, speak the
   reply as it is.
4. Log each catch to `data/finish.jsonl` so the rule's hit rate is visible.

**Tests.** The two log lines are caught; a genuine clarifying question for a missing
required slot is not; a reply to a question ("what's the weather") is never retried; the
retry happens at most once.

### B5. One brain chain for errands

**Evidence.** *"My quick model ran out of its per-minute limit, so it never got as far as
pressing play"* and *"Claude Code couldn't take it (You've hit your weekly limit…)"* were
spoken as answers. `failover.py` pairs only Claude with Antigravity; the chat brains
have their own single `fallback`.

**Do.** Add `[agents] errand_chain = ["nvidia", "groq", "openrouter"]` and
`job_chain = ["opencode", "claude", "antigravity"]`. In `agent_runner._work`, when a turn
fails with a provider reason (rate limit, quota, unreachable, garbled) and no tool has
changed anything yet, run the same prompt on the next brain in the chain before anything
is spoken. Speak a failure only when the chain is exhausted, in one sentence, naming
what the owner can do. Never surface a provider's raw error text as the reply.

**Tests.** A rate-limited first brain hands to the second silently; a turn that already
acted is not replayed from the start (it gets the hand-over prompt `failover` already
builds); an exhausted chain produces one plain sentence.

### B6. Pending proposals do not rot

**Evidence.** `automations/pending/play_song.toml` has waited since 2026-11-06.

**Do** (after E2). A trigger in the initiative engine: once a day, if `pending/` is not
empty, a card (never speech): "1 automation fix is waiting: Spotify on Linux. Verified
live: no." with three actions: run it once now, keep it, discard it. `nova macro verify
pending/<name>` runs a proposal once and writes the outcome into its header.

---

## Part C — Conversation feel

### C1. Turn timing trace

Nothing can be made faster until it is measured. Figure 4 shows the marks to record.

```mermaid
sequenceDiagram
    participant U as You
    participant M as Microphone
    participant W as Whisper
    participant C as Controller
    participant B as Brain
    participant S as Speaker
    U->>M: stop speaking
    Note over M: mark speech_end
    M->>W: audio
    W->>C: text
    Note over C: mark transcribed
    C->>B: routed request
    Note over C: mark routed
    B-->>C: first text or tool
    Note over B: mark first_output
    B->>C: answer
    Note over C: mark answered
    C->>S: say
    S->>U: sound
    Note over S: mark first_sound
```

*Figure 4: The six marks of a spoken turn — the gap you feel is `speech_end` to
`first_sound`; the trace says which stage owns it.*

**Do.**

1. `assistant/trace.py`: `TurnTrace` subscribes to the bus and assembles one record per
   turn. Marks come from a new topic `turn_mark {mark, turn, t}` where `t` is
   `time.monotonic()`.
2. Publish the marks: `speech_end` in `MicrophoneListener.capture_request` when the last
   piece ends; `transcribed` when it returns; `routed` in `Controller.handle` beside each
   existing `route` event; `first_output` in `agent_runner._work.on_event` on the first
   `text` or `tool` event of a task; `answered` in `_finish`; `first_sound` in
   `FishSpeaker` at the first PCM write and in the local speakers just before speaking.
3. A turn id is created at `speech_end` (or at `handle` for typed input) and carried in
   the controller until the reply is spoken.
4. Append to `data/turns.jsonl`:
   `{ts, source, route, backend, words, ms: {transcribe, route, first_output, answer, speak, total}, barged}`.
5. `nova turns [--last 100]`: median and 90th percentile per stage, grouped by route.

**Tests.** Fake bus events in order produce one correct record; a missing mark leaves
that stage `null` instead of dropping the turn; typed turns have no speech stages.

**Done when.** After a day of use `nova turns` prints a table. Paste it into the decision
entry: it is the baseline for C2 and C3.

### C2. Speech-detector endpointing

**Why.** End of speech is found by loudness plus `pause_threshold = 1.0` s, then
`continuation_seconds = 0.7` s more. That is about 1.7 s of dead air on every turn, and
loudness also triggers on doors and music.

**Read first.** `audio/microphone.py` whole file, `audio/vad.py`, `tests/test_barge_in.py`.

**Do.**

1. Add `[speech] endpointing = "vad"` (`"energy"` keeps today's path), `endpoint_ms = 500`,
   `preroll_ms = 300`.
2. In `MicrophoneListener`, add `_listen_vad(source, timeout)` beside `_listen`: read
   512-sample frames from `source.stream`, keep a pre-roll ring, start a phrase when
   `SpeechRun` fires, end it after `endpoint_ms` of frames below the threshold, enforce
   `phrase_time_limit`, publish `mic` level events as now, raise `_NovaSpoke` when the
   speaker starts, and return `sr.AudioData`.
3. `capture_request` keeps its logic. With VAD on, set the continuation wait to 0.3 s;
   `looks_unfinished` still extends a trailing-off sentence.
4. If the VAD fails to load, log once and use the energy path.

**Tests.** Scripted frame probabilities: speech then 500 ms of silence ends the phrase;
a 200 ms gap inside a sentence does not; the pre-roll is included; the speaker starting
raises `_NovaSpoke`.

**Done when.** `nova turns` shows the silence-to-transcribed stage down by about a second
with no rise in cut-off sentences over three days (watch for "Waiting for the rest of"
lines in the log).

### C3. Streamed replies

**Why.** `ChatAgent._chat` makes one blocking request. A three-sentence answer is spoken
only after all of it exists.

**Do, in two stages.**

*Stage 1, conversation only* (no tools, so it is simple): find the model call behind
`Controller._converse`. Add `ChatAgent._chat_stream(messages)` that sends `"stream": true`,
reads server-sent events from the same `urllib` response line by line, and yields text
deltas. Split on sentence ends; pass each finished sentence to `Speaker.say` at once,
after the same guards the full reply goes through (`persona/guard`, tag check). Collect
the whole text for the transcript and history. On any stream error, fall back to the
blocking call and speak normally.

*Stage 2, tool turns:* stream every round. A round whose first delta is a tool call is
handled as now. A round that is plain text is the final answer: speak it sentence by
sentence. The garble check (`agents/garble.py`) needs the whole message, so hold the
first sentence until it passes a cheap check (mostly printable words) and run the full
check at the end; a garbled stream is interrupted with `Speaker.stop` and retried on the
next model without speaking.

`Controller.on_agent_finished` must not speak a reply that was already streamed: the
result carries `data["spoken"] = True`, and only the canvas transcript is published.
`spoken_reply`'s sentence limit applies to the stream too: after the limit, stop
speaking and let the canvas show the rest.

**Tests.** A fake event stream yields sentences in order; an error mid-stream falls back
without saying anything twice; a tool-call round is not spoken; the sentence limit holds.

**Done when.** `nova turns` shows `first_sound` arriving before `answered` on streamed
turns.

### C4. Barge-in follow-ups

Barge-in shipped on 2026-11-13 (see `docs/decisions.md`). Still to do:

1. **The first live try happened on 2026-11-13 at 23:07 and half worked.** The owner
   asked for a long reply and said "Ok, stop now!" over it. Nova stopped at once, so the
   echo canceller and the speech detector did their job. Then the two-second sentence
   scored 0.28 against the voiceprint (bar 0.40), was dropped as "not your voice", and
   Nova started talking again. Fixed the same night: a stop phrase from any voice keeps
   Nova quiet (`MicrophoneListener._false_alarm`), and "ok, stop now" and its variants
   are now stop phrases (`stop_speaking` in `intents.py`). **Still open:** any *other*
   interruption ("no, shorter", "wait, the second one") hits the same low score. That is
   package I3, plus step 5 below.
2. Record every `barge_in` event (stage, reason, the peak level and probability of the
   triggering frames) in `data/barge.jsonl`, and tune `barge_in_ms` and the loudness
   floor (`SpeechRun.min_rms`, 80) from a week of it.
3. Resume from the real position: `PcmPlayer` knows how many seconds were written; use
   that instead of the 13-characters-a-second guess in `tts.unsaid_part`.
5. **Score the interrupter on clean audio.** The first third of a second of a barge-in
   request comes from the echo-cancelled stream, whose noise suppression changes how a
   voice sounds, and the voiceprint was enrolled on the plain microphone. Compute the
   voiceprint for a barge-in request from the plain-stream part only (everything after
   the pre-roll that `unread` put back), and log both scores.
4. For one week, compute the voiceprint on both streams for the same utterance and log
   both scores. If the echo-cancelled stream scores within 0.05 of the plain one, a
   later package can listen on it all the time, which removes the two-stream handoff.

---

## Part D — Knowing the situation

### D1. The situation snapshot

**Why.** Awareness, the media player, the watcher, the schedule and the idle timer each
know one thing, and each is asked separately. Being proactive (Part E), not talking over
a call (A1), and running jobs when the owner is away (Part F) all need one answer to
"what is going on right now?".

**Read first.** `awareness/collector.py` (`sample`), `awareness/service.py` (`_coding`),
`linux/media.py`, `linux/session.py` (`idle_seconds`), `watcher.py` (`state`),
`schedule/service.py`, `goals/service.py` (`waking`), `app.py` (`_free_to_speak`).

**Do.** `assistant/situation.py`:

```python
@dataclass(frozen=True)
class Situation:
    at: float
    app: str                 # foreground app, "" when unknown
    category: str            # awareness's category: coding, browser, media, chat, idle...
    context: str             # awareness's context line, never window contents
    project: str             # the project being worked on, from awareness, or ""
    idle_seconds: float
    away: bool               # idle for more than [situation] away_after_seconds
    media_playing: bool
    media_what: str
    in_call: bool            # a meeting or call app in front, or another app holds the microphone
    nova: str                # idle | listening | thinking | speaking | working
    running: tuple[str, ...] # labels of running tasks
    last_finished: str       # the watcher's last finished job, one line
    next_event: str          # "Standup in 25 min", or ""
    quiet_hours: bool
    focus_minutes: int       # unbroken minutes in the current category
```

`SituationService(bus, sources...)` exposes `snapshot()` (cached for 2 s), `line()` (one
sentence for prompts) and publishes a `situation` slice when a field other than `at`
changes. `in_call` is true when the foreground matches `[situation] call_apps` (default:
meet, zoom, teams, whatsapp call, discord voice) **or** `pw-dump` shows a capture stream
on the microphone that is not Nova's own. Respect `permissions.allowed("window_titles")`:
when it is off, the window fields are empty and nothing else breaks.

Replace `app._free_to_speak` with a check on the snapshot. Add the snapshot's `line()` to
the context `Controller.dispatch` already prepends (next to `today.context()`).

**Tests.** Each field from fake sources; a permission that is off blanks only its own
fields; the cache; `in_call` from each of its two signals.

---

## Part E — Acting first

The owner's words: "most of all I want it to be actually proactive". Today nothing in
Nova starts from a reason; goals and reminders start from a clock.

### E1. AfterThought stops talking nonsense

Do this first; it is small and it is the proactive behaviour the owner already dislikes.

**Evidence.** Spoken: *"From on Saturday, Claude, Claude: ✳ Claude Code. Useful?"*
Logged suggestions sit at similarity 0.51 to 0.60: the snippet is a window title or a
URL, not a thought.

**Do**, in `afterthought/service.py` (`_trigger`, `_suggest`) and `rank.py`:

1. A memory may be suggested only if its focus text has at least 8 words and is not a
   bare title, URL or file name. Titles are context, not content.
2. Require at least one shared entity (`entities.extract`) between the current context
   and the memory, in addition to the similarity threshold.
3. Raise `threshold` to 0.62 and `voice_threshold` to 0.72, then tune: write
   `nova memory tune`, which reads the suggestion log (`store.log_suggestion`) and prints
   the accepted rate per similarity band. Set each threshold where the accepted rate
   passes 50%.
4. Fix the sentence builder: no doubled source ("Claude, Claude"), no "From on".
5. Until E2 exists, never speak a suggestion; show it in the tray and Memory screen only
   (`[afterthought] voice = false`). After E2, suggestions go through the engine like
   everything else.

**Tests.** A title-only memory is never suggested; a memory with no shared entity is
not; the two malformed sentences cannot be produced.

### E2. The initiative engine

Figure 5 shows the engine. It contains no model call: every decision is a rule over the
situation, so it costs nothing and can be explained.

```mermaid
flowchart TD
    T1[Triggers<br/>events and timers] --> CAND[Candidate:<br/>kind, text, urgency, confidence, action]
    SIT[Situation snapshot] --> POL
    CAND --> POL{Policy}
    HIST[Feedback history<br/>per kind] --> POL
    POL -->|urgent and free to hear| SPEAK[Speak, maybe offer an action]
    POL -->|useful but busy, in a call, low confidence| CARD[Card in Needs-you]
    POL -->|bad moment, may be worth it later| HOLD[Hold until the situation changes]
    POL -->|duplicate, muted, stale| DROP[Drop]
    SPEAK --> LOG[(data/initiative.jsonl)]
    CARD --> LOG
    HOLD --> LOG
    DROP --> LOG
    SPEAK --> FB[Your answer: yes, no, not now, stop telling me]
    CARD --> FB
    FB --> HIST
```

*Figure 5: The initiative engine — triggers propose, a rule-based policy decides between
speaking, a quiet card, waiting and dropping, and your reactions change what it does
next time.*

**Do.** New package `assistant/initiative/`:

- `candidates.py`: `Candidate(kind, key, text, urgency 0..3, confidence 0..1, action,
  expires_at, card)`. `key` identifies the thing, for de-duplication. `action` is a
  request string that runs through `Controller.dispatch` on a yes, or empty.
- `triggers.py`: one small function per trigger, each subscribing to bus events or a
  one-minute tick and returning candidates. Start with Table 4.

  | Trigger | Fires when | Urgency | Says (example) |
  |---|---|---|---|
  | `task_finished_away` | a task ended while `away`, and you return | 2 | "The research on X finished while you were out. Want the summary?" |
  | `task_failed` | a heavy task or job ended in failure | 2 | "The build job failed at the tests. Want me to look?" |
  | `return_brief` | back after 30+ min away and something is waiting | 1 | "While you were away: two things need you." |
  | `important_mail` | `mail/triage.py` classes a new mail as security, payment, interview or deadline | 2 | "Google Cloud says your verification is past due." |
  | `meeting_prep` | an event in 10 min and a related document or thread exists | 1 | card with the links |
  | `low_battery` | under 15% and not charging | 3 | "Battery is at 12 percent." |
  | `long_focus` | 90 unbroken minutes in one category | 0 | card only |
  | `uncommitted_work` | the current project has changes older than 4 hours | 0 | card only |
  | `pending_approval` | proposals in `automations/pending/` or drafts in the publish gate | 0 | card only, once a day |
  | `memory_match` | AfterThought has a suggestion that passed E1 | 1 | the suggestion |
  | `rate_limit_ahead` | a brain has used 80% of a known budget | 1 | card |

  *Table 4: The first triggers — each uses a signal Nova already collects; none needs a
  model.*

- `policy.py`: `decide(candidate, situation, history) -> speak | card | hold | drop`.
  The rules, in order:
  1. Muted kind, or the same `key` handled in the last 24 h: drop.
  2. Expired: drop.
  3. `quiet_hours`: card, unless urgency is 3.
  4. `in_call`: card. Urgency 3 becomes a desktop notification, never speech.
  5. Nova is speaking or listening, or you spoke in the last 10 s: hold.
  6. `media_playing`: card, unless urgency is 2 or more.
  7. Confidence under 0.6: card.
  8. More than one spoken initiative in the last 20 min, or over the daily budget
     (`[initiative] max_spoken_per_day = 6`): card.
  9. A kind whose accepted rate is under 30% over its last 5 or more answers: card.
  10. Otherwise speak, if urgency is 1 or more; urgency 0 is always a card.
- `service.py`: runs the triggers, applies the policy, re-evaluates held candidates when
  the `situation` slice changes, and delivers: speech through `Controller.offer` (when
  there is an action) or `Controller.announce`; cards through a new `initiative` state
  slice shown in the Needs-you list (`canvas/src/spaces/NeedsYou.jsx`).
- `store.py`: SQLite `data/initiative.db` for history and mutes; every decision appended
  to `data/initiative.jsonl` with the candidate, the situation snapshot and the rule
  number that decided. That file is how the policy is tuned.
- Feedback: yes, no, "not now" (hold for an hour) and "stop telling me about that" (mute
  the kind; an intent `initiative_mute`). `nova initiative why` prints the last ten
  decisions in words.

Wire it in `app.py` beside `GoalsService`. Settings under `[initiative]`, `enabled =
true`, each trigger switchable.

**Tests** (`tests/test_initiative.py`): one test per policy rule, each with the situation
that flips it; de-duplication by key; a held candidate is delivered when the call ends;
a muted kind stays silent; three rejections demote a kind to cards.

**Done when.** A week of `data/initiative.jsonl` shows: no speech during calls or quiet
hours, an accepted rate above 50% for spoken initiatives, and at least one moment the
owner says was worth it.

**Pitfalls.** The failure mode of a proactive assistant is nagging. When unsure, show a
card. Never let a trigger call a paid model. Never act on a trigger without the yes that
`Controller.offer` collects, until F3 says a given action class may run alone.

### E3. Long-task companion

For any task running longer than 30 s, speak at real milestones only: the `phase` events
agents already declare (`watcher.note_phase`). At most one line every 45 s, as an
initiative candidate of kind `task_progress` (urgency 1), so the same policy keeps it
quiet during calls and media. When a task passes three times its recipe's usual duration
(`recipes/`), say so once and offer to cancel.

---

## Part F — Doing work alone

This is "an extension of me in the digital world": handing over a job and getting back a
finished result.

### F1. Jobs: hand work over and get it back

**Why.** A spoken request today is a turn: it runs now, in the foreground, and its result
is a spoken sentence. Real work (research, a bug fix, a mail sweep) needs a brief, time,
a place to keep its output, and a review at the end. Figure 6 shows a job's life.

```mermaid
stateDiagram-v2
    [*] --> Queued: "Nova, take this on: ..."
    Queued --> Briefed: brief written, definition of done agreed
    Briefed --> Running: a worker is free and the situation allows
    Running --> NeedsYou: a question or an approval
    NeedsYou --> Running: answered
    Running --> Verifying: worker says it is finished
    Verifying --> Running: checks failed, repair (max 3)
    Verifying --> Review: checks passed
    Verifying --> Failed: still failing, or stalled
    Review --> Done: you accept
    Review --> Running: you ask for changes
    Failed --> Queued: escalated to a stronger brain
    Done --> [*]
```

*Figure 6: The life of a job — a job cannot reach "review" on the worker's word alone;
code-run checks stand between "it says it is finished" and "you are asked to look".*

**Do.** New package `assistant/jobs/`:

- `store.py`: SQLite `data/jobs.db`. A job has: id, title, request, `brief` (JSON:
  goal, context, constraints, definition of done, checks), kind (`code | research |
  mail | writing | other`), worker, state, autonomy level (F3), attempts, artifacts
  (paths under `data/jobs/<id>/`), a log of events, cost.
- `brief.py`: one free-model call (thinking on) turns a spoken request into a brief and
  a **definition of done** written as checkable statements. If the request is too vague
  to write one, it asks **one** question through `ClarifyService`. The brief is read
  back in one sentence; the owner can correct it by voice.
- `service.py`: the queue. A job runs when a worker is free and the situation allows:
  heavy jobs prefer `away` or `idle`, never start during `in_call`, and may run in quiet
  hours silently. One heavy job at a time (reuse `agent_runner`'s rule). Progress goes
  to the canvas lane and to E3.
- `verify.py`: per-kind checks run **by code**, not by the worker: for `code`, F2's
  loop; for `research`, the existing pipeline's fact check; for `writing`,
  `automation/report.check`; for `other`, a second free model reads the result against
  the definition of done and answers per statement, with a quote as evidence.
- Results: `data/jobs/<id>/report.md` (what was asked, what was done, the evidence, what
  is unverified) plus the artifacts. Finishing raises an initiative candidate
  (`task_finished_away` or a card).
- Voice and tools: intents `job_add` ("take this on", "queue a job to", "when you get
  time"), `job_list`, `job_status`, `job_cancel`; tools `job_add` and `job_status` in
  `agents/tools.py` so a brain can queue work instead of trying it inline. A canvas list
  in the Work space.

**Tests.** The state machine's transitions; a job never starts during a call; a job
whose checks fail three times ends `failed` with the reason; the brief asks at most one
question; a restart of Nova resumes a queued job and marks a running one interrupted.

### F2. The coding worker

The owner's ask: refine the opencode layer "so it can take on tasks that you can take on
and actually deliver good results".

**An honest limit first.** A free mid-size model does not become a frontier model
through prompting. What closes most of the gap on everyday tasks is the harness around
it: a clear brief, an isolated workspace, checks that code runs, a repair loop, an
independent review, and escalation when it is out of its depth. The research pipeline
already proved this pattern here: the same model went from inventing facts to 59 checked
claims once the code owned the steps. F2 is that pattern for code.

**Today.** `agents/opencode_cli.py` runs `opencode run --format json` once, in the given
folder, with `opencode_policy.json` allowing edits and a short list of shell commands.
It passed 4 of 4 small tasks on 2026-11-12, with one real bug found in review of its
diff (a `#` inside a value treated as a comment). There is no isolation (it edits the
live working tree), no enforced test run, no review, and no measurement beyond those
four tasks.

**Do.** `assistant/jobs/coding.py`, a pipeline in the style of `research/pipeline.py`
(read that file first; copy its `Brain`, `StepFailed` and trace conventions):

1. **Isolate** (code). `git worktree add <data/jobs/<id>/tree> -b nova/<id>` from the
   project's current branch. All work happens there. The owner's working tree is never
   touched. A project that is not a git repo is copied to a scratch folder instead.
2. **Map** (code). Collect what a capable engineer would read first: `AGENTS.md` or
   `CLAUDE.md` or `README`, the top two levels of the tree, the test command (from those
   docs, else detect `pytest`, `unittest`, `npm test`), and `rg` hits for the nouns in
   the request. Cap at about 6,000 tokens.
3. **Plan** (model, thinking on; JSON checked by code). Output: the files to change, the
   approach in five lines or fewer, the tests to add, the exact test command, and what
   "done" means. Code rejects a plan that names files that do not exist (unless marked
   new) or has no test.
4. **Implement** (opencode). The prompt is the brief, the map and the plan. Policy: the
   current allowlist, working directory locked to the worktree.
5. **Verify** (code, never the model). Run: the test command; `compileall` or the
   language's syntax check; the project's linter if configured. Also check the diff:
   no test file deleted, the number of tests did not drop, no assertion lines removed
   from existing tests, no secrets (the patterns `privacy.py` already has), no change
   outside the worktree, diff size under `[jobs.coding] max_diff_lines` (default 600).
6. **Repair** (opencode). Failures go back verbatim: the failing test output, trimmed to
   the last 80 lines, and the diff checks that failed. At most 3 rounds, and the stall
   watch (`agents/stall.py`) stops a round that repeats the previous one's failure.
7. **Review** (a different model, so it does not share the worker's blind spots: Groq's
   largest free model; Claude only when `job_chain` escalates). It gets the brief and
   the diff, and answers a fixed checklist with a quoted line as evidence for each
   finding: does the change do what was asked; is anything outside the request changed;
   are edge cases the brief names handled; are the new tests meaningful. A "no" with
   evidence goes back to repair once.
8. **Report** (code). `report.md`: the request, the plan, files changed with line counts,
   the test output, the review's findings, and anything unverified. Nova commits in the
   worktree (the model never runs `git commit`), and the job moves to `review`.
9. **Never merge by itself.** The owner hears: "The fix is on branch nova/42, tests
   pass, 3 files changed. Want me to merge it?" Merging is F3 level 3.
10. **Escalate.** Verify still failing after 3 repairs, or review rejecting twice: if
    Claude has budget, the job goes to Claude with the whole trace; otherwise it ends
    `failed` with the trace, and the owner is told exactly where it got stuck.

**Measure it, or it will not improve.** Create `tests/agent_evals/`:

- At least 20 tasks. Take the first 4 from the 2026-11-12 run. Build the rest from this
  repo's own history: pick a commit that added a feature with tests, check out its
  parent, give the worker the commit's intent as the request, and hide that commit's
  tests as the judge.
- `nova jobs eval [--worker opencode] [--model ...]` runs them in worktrees and prints:
  pass rate, median time, repair rounds used, and review catches. Results go to
  `data/evals/<date>.json`.
- Run it before and after any change to the prompts, the policy or the model. A change
  that lowers the pass rate is reverted.

**Tests.** The worktree is created and removed; a deleted test fails verify; a lower test
count fails verify; three failed repairs end the job; the report lists unverified items;
nothing is written outside the worktree (assert on a scratch repo).

**Done when.** The eval set passes at 70% or better on the free worker, no eval run
changes a file outside its worktree, and one real job from the owner ends with a branch
he merges.

**Policy changes.** Keep `opencode_policy.json` deny-by-default. Add only what verify
needs that is missing. Do not allow `git commit`, `git push`, `rm`, package installs or
network tools to the model; Nova's own code does the git steps.

### F3. The autonomy ladder

Trust has to be explicit before anything runs unattended. One table, enforced in
`assistant/permissions.py` at the point of use (the rule there already: no tool may
change a permission).

| Level | What may happen without asking | Examples |
|---|---|---|
| 0 Read | Look, search, summarise | read mail headers, read a repo, browse |
| 1 Sandbox | Create and change files inside a job's own folder or worktree | write a report, edit code on a job branch |
| 2 Your files | Change files in a project you named for this job | apply a fix to the working tree |
| 3 Outward | Anything another person or service sees | merge, push, send mail, post, submit a form |
| 4 Irreversible | Delete, pay, change an account | always asked, every time, no exceptions |

*Table 5: The autonomy ladder — levels 0 and 1 are free for any job; 2 is granted per
job; 3 is asked each time until the owner sets a standing rule; 4 is never automatic.*

**Do.** Each job carries a level. Each tool and automation step declares the level it
needs. A call above the job's level becomes a `needs_you` question through
`ClarifyService` (marked risky, so it is never auto-answered). Standing rules ("you may
always push to branches named nova/") live in the profile, are added only by the owner's
voice or the Profile screen, and are listed by `nova permissions`. Every level 3 and 4
action is written to an audit file.

**Owner decides:** which standing rules to grant. The default is none.

### F4. Workflow agents for mail and posting

Same shape as research and coding: fixed steps, a code check at each, approval before
anything outward.

- **Mail.** `mail/triage.py` already sorts by rules. Add: for each mail that needs a
  reply, draft one in the owner's style (samples from the profile, opt-in), save it as a
  Gmail draft (needs the compose scope: **Owner decides**), and raise a card: "3 drafts
  ready". Never send.
- **Posting.** The publish gate (`publish/gate.py`) already stages. Make "post about
  this project" a job: facts gathered by code from the repo, draft from facts only (the
  ghostwriter prompt already says so), a check that every claim appears in the facts,
  then the gate.
- **Standing research.** A weekly job per topic in the profile, through the research
  pipeline, delivered as a card with the report.

---

## Part G — Upkeep

### G1. One pending-question mechanism in the controller

`Controller.handle` checks six separate fields in sequence (`_pending_promotion`,
`_pending_offer`, `_pending_guess`, `_pending_sms_number`, `_pending_system`,
`_pending_phone`), each with its own lapse rule, before the clarify broker. Move them to
one `assistant/pending.py`: a single slot holding `PendingQuestion(kind, ask, on_yes,
on_no, on_other, risky, expires)`. `handle` asks it once. Rules that must survive, each
already covered in `tests/test_pending_answers.py`: a request is never eaten as a "no";
an ambiguous sentence never confirms something risky; a lapsed question vanishes
quietly. No behaviour change; the existing tests are the proof.

### G2. CI and documentation drift

- A GitHub Actions workflow running the unit suite and `compileall` on every push. The
  repo is private; install from `requirements.txt` on `ubuntu-latest`, and skip (with a
  printed reason) tests that need PipeWire, a display or model files.
- Fix the drift found on 2026-11-13: `AGENTS.md` says Python 3.11 (the venv is 3.14);
  it says "Speech is local (SAPI) on purpose… don't reintroduce a cloud TTS" while Fish
  is the default voice (`config.py`'s `VoiceSettings` docstring explains the rule
  changed); it still mentions WinEvent hooks and ffmpeg gdigrab; `config.toml` calls the
  local voice "the Windows voice". Make each say what is true now.

---

## Part I — A conversation that arrives at the right request

The owner's words: "how to have a streamlined conversation so that I can make it
understand the request more clearly". Parts A and C make one sentence understood and
answered quickly. This part is about several sentences: explaining something to Nova the
way you would to a person, and Nova ending up with the right request.

**What the log of 2026-11-13, 22:52 to 23:22, shows.** The owner talked to Nova for half
an hour after the barge-in and creator work. Table 8 lists what went wrong, in order.

| Time | What happened | What it should have done | Package |
|---|---|---|---|
| 22:53 | A few words said right after two "play" commands were taken as chat: "That's an interesting combo—what does it refer to?" | Treat words that follow a play command as the next thing to play | A5 |
| 22:55 | Asked to play on Spotify, the model pressed keys blindly and ended with "I stopped, because 3 steps in a row made no progress: press_keys returned the same thing as before; then open_item…" | Use the Spotify automation; on failure, say it in plain words | B4, I7 |
| 22:58 | The owner was cut off mid-sentence twice ("So, what's the new…", "So are you saying that to…") and Nova answered each fragment | Wait for the rest, or ask for it | I1 |
| 22:58 | "Yeah" was dropped as "not your voice (0.29)" in the middle of the exchange | Accept a short reply from the person it is already talking to | I3 |
| 22:58 | Three replies in a row ended by handing the conversation back: "What part are you curious about?", "What's on your mind?" | Answer, or ask one specific question | I6 |
| 22:59 | "Right, you're the one who put me together" and "I just trust the person who says they built me" | Check the voice (fixed that night: H1) | H1 |
| 23:07 | "Ok, stop now!" stopped Nova, then Nova resumed | Stay stopped (fixed that night: C4) | C4 |
| 23:19 | "Okay, now I'll re-learn my voice" was dropped as "not for me" | It is Nova's own command (fixed that night: the `voice_enrol` intent) | A1 |
| 23:19 | Said again, it was heard as "voice noir"; Nova answered "I don't have a saved 'voice noir' setting to reload" | Notice the mishearing and offer "learn my voice" | I4 |
| 23:19 | Then: "are you looking to retrain a TTS model for your voice, or just re-record some prompts?" | Know its own feature before guessing at an outside one | I5 |
| 23:20 | "The memory tool is throwing an error. Let me try a different approach" (the tool had a missing import; fixed that night) | Never narrate its own plumbing | I7 |

*Table 8: Half an hour of real conversation, 2026-11-13 — the single commands mostly
worked; what failed was everything between commands: pauses, short replies, mishearings
and Nova not knowing its own features.*

Figure 8 shows the loop this part builds: a request can take several turns to say, and
Nova's job in those turns is to converge, not to answer each piece.

```mermaid
stateDiagram-v2
    [*] --> Listening
    Listening --> Holding: sentence sounds unfinished (I1)
    Holding --> Listening: "go on?" and the rest arrives
    Listening --> Repair: a key phrase looks misheard (I4)
    Repair --> Listening: "Did you mean learn my voice?" yes / no
    Listening --> Drafting: a request that needs detail (I2)
    Drafting --> Drafting: "also…", "no, I meant…", "not that"
    Drafting --> Asking: one detail is missing (I6)
    Asking --> Drafting: answered
    Drafting --> ReadBack: enough to act on
    ReadBack --> Drafting: "no, …"
    ReadBack --> Doing: "yes" / silence on a light job
    Listening --> Doing: a clear, complete command
    Doing --> [*]: verified result (Part B)
```

*Figure 8: A conversation that converges — a clear command still runs at once; anything
unfinished, misheard or underspecified is held, repaired or drafted instead of being
answered as if it were complete.*

### I1. Never answer half a sentence

**Evidence.** `capture_request` already waits when a sentence looks unfinished
(`looks_unfinished`, up to `incomplete_wait_seconds = 4.0`). When the wait runs out it
sends the fragment anyway: "So are you saying that to…" went to a model, which answered
"Just confirming—that's the latest feature I've received."

**Read first.** `audio/microphone.py` (`capture_request`, `looks_unfinished`,
`_DANGLING`), `controller.handle`, `controller._expect_reply`.

**Do.**

1. `capture_request` returns the transcript with a flag `unfinished=True` when it gave
   up waiting on a sentence that still looks unfinished. Add `unfinished` to
   `gate.Transcript`; pass it through `on_utterance` to `Controller.handle`.
2. In `handle`, an unfinished utterance that is not a strict intent or automation is
   **held, not dispatched**: keep it in `self._held = (text, time)`, play the short
   listening cue (or say "Go on?" once, never twice in a row), and open the reply window
   (`_expect_reply`) so no wake word is needed.
3. The next utterance within 15 s is joined to the held text ("So are you saying that
   to" + "prove I'm the creator I just say it") and handled as one sentence. After 15 s
   the held text is dropped silently and logged.
4. Extend `looks_unfinished`: a sentence that opens with a question frame ("so are you
   saying", "what if", "how do I", "can you", "is there") and has no object yet is
   unfinished even without a dangling last word. Keep the list small and tested.
5. "So," and "and" on their own (the log has many "Waiting for the rest of: 'and…'")
   come from video audio, not the owner: only hold a fragment whose voice score passed.

**Tests.** A dangling fragment is held and not dispatched; the next utterance is joined;
a strict command inside the hold window runs as itself and clears the hold; a fragment
is dropped after 15 s; Nova never says "Go on?" twice running.

### I2. The working request: build it over several turns, read it back

**Why.** Today each utterance is a separate request. Explaining something takes several
sentences, and each one is answered on its own, so the model keeps responding to pieces.

**Read first.** `understanding.py`, `conversation.py`, `controller._converse`,
`controller._talked_since_dispatch`, `clarify/`, and F1's `jobs/brief.py` if it exists
(the same brief object is used).

**Do.**

1. `assistant/draft.py`: `Draft(goal, details: list[str], open_question, frame, started,
   updated)`. One draft at a time, held by the controller.
2. *When a draft starts.* A request judged `ACT` that is `HEAVY` (`triage.weight`), or
   whose frame (A3) is missing a required slot with no default, or that the owner opens
   with "I want to…", "I need you to…", "let me explain", "here's the thing".
   A clear light command never starts a draft: it just runs.
3. *While a draft is open*, every owner utterance is read as one of: **add** ("also…",
   "and make it…", any new detail), **change** ("no, I meant…", "not X, Y", "actually…"),
   **drop** ("forget the…"), **go** ("yes", "go ahead", "do it", "that's it"),
   **cancel** ("never mind", "forget it"), or **a different command** (a strict intent:
   run it and keep the draft). Decide by rules first; only an utterance no rule claims
   goes to the free model, with the draft in view, for a JSON verdict
   `{op, text}`.
4. *Read-back.* When the draft has a goal and no open question, Nova says it back in
   **one sentence**, built by code from the draft, not written freely by a model:
   "So: research X, as a two-page report, sources from this year. Go?" For a heavy job
   it waits for yes. For a light one it says the sentence and starts after two seconds
   of silence, so a correction can still land.
5. *The draft is on screen* (a `draft` state slice, shown beside the orb) and changes as
   the owner talks, so he can see what Nova has understood before it acts.
6. A draft idle for 90 s is saved to the Needs-you list ("Finish telling me about…")
   instead of being lost or run.
7. On go, the draft becomes the prompt (or the job brief, F1), with its details listed,
   so the brain receives the whole request once instead of fragments.

**Tests.** Add, change and drop each alter the draft as expected; a strict command during
a draft runs and leaves the draft open; the read-back sentence is built from the draft's
fields; "no, …" after a read-back amends instead of cancelling; a light request does not
open a draft.

**Done when.** The owner can explain a job in three or four sentences with pauses and
one correction, see the draft follow him, and get one read-back that is right.

### I3. Short replies inside a conversation are still the owner

**Evidence.** "Yeah" scored 0.29 and "Ok, stop now!" 0.28, both from the owner, both
dropped. Table 7 (H2): under two seconds the owner averages 0.51 and falls under the
0.40 bar far more often.

**Do.** This is H2's "second proof", applied to conversation. In
`MicrophoneListener._voice_verdict` / `VoiceID.hear`: when Nova is waiting for a reply
(`controller.awaiting_reply` with the window open), or a draft is open (I2), or Nova was
just interrupted (barge-in), and the last utterance accepted in the past 60 s scored
0.50 or better, then an utterance of under three seconds is accepted at
`threshold − conversation_leniency` (default 0.12, so 0.28). Pass the state to the
microphone as a callable (`in_exchange() -> bool`), not by reaching into the controller.
Everything accepted this way is logged with `lenient: true`, so H2's `nova voice tune`
can show whether it lets strangers in.

It applies only to **replies**: yes, no, a choice, a stop, a short correction. A reply
that parses as a command which sends, pays, deletes, calls or texts still needs the full
bar or the wake word.

**Tests.** "yeah" at 0.29 is accepted while Nova awaits a reply after a 0.6 utterance;
the same audio is rejected with no exchange in progress; rejected when the last strong
match was two minutes ago; a risky command at 0.29 is rejected even mid-exchange.

### I4. Repair a mishearing instead of answering it

**Evidence.** "re-learn my voice" was transcribed as something like "reload my voice
noir", and a model answered the mistaken words at face value.

**Do.** `assistant/repair.py`, called in `handle` after the strict matchers miss and
before any model:

1. Collect the phrases Nova knows: every intent example (`intent_examples`), every
   automation phrase, every catalogue verb and `say` line (A3), the owner's frequent
   entities (apps, sites, recent tracks).
2. Compare the utterance with them **by sound**, not spelling: reduce both to a rough
   phonetic key (drop vowels after the first letter, fold c/k/q, s/z, v/w, f/ph, t/d,
   collapse doubles; the standard library is enough) and take the best match by edit
   distance over the keys, word-aligned.
3. A match is a *repair candidate* when the phonetic distance is small (start at 0.25 of
   the length), the spelling distance is not (otherwise the strict or loose matcher
   would have caught it), and Whisper's confidence for the utterance was below −0.5
   (`avg_logprob`, already on the transcript).
4. With a candidate, Nova does not answer the heard words. It asks once: "Did you mean
   'learn my voice'?" through the pending-question path, with the heard text kept. Yes
   runs it and appends `{heard, meant}` to `data/mishearings.jsonl`. No sends the
   original text on as before.
5. A pair confirmed twice becomes automatic: the heard form is rewritten to the meant
   form before matching, and the heard form's distinctive words are added to Whisper's
   hot-words (`profile.hotwords`). This is how Nova learns the owner's accent.

**Tests.** "reload my voice noir" proposes "learn my voice"; a confident transcript is
never second-guessed; a confirmed pair is rewritten the third time without asking; "no"
passes the original text through unchanged.

### I5. Nova knows what Nova can do

**Evidence.** Asked about learning the owner's voice, the front-door model offered to
"retrain a TTS model". It has no list of Nova's own features, so it guessed at an
outside meaning for an inside command.

**Do.**

1. Build a *capability card* at startup from what exists: the catalogue (A3) `say`
   lines grouped by family, plus the intents and automations not yet in the catalogue.
   One line each, under 1,200 tokens in total, cached. Put it in the chat brains' system
   prompt (`ChatAgent._system_prompt`) under "What you can do yourself, without tools or
   questions".
2. Add a tool `nova_can(query)` in `agents/tools.py` that searches the full list (names,
   phrases, descriptions) and returns the three best matches with the phrase that
   triggers each. Add to the rules in `agents/rules.py`: *"Before asking the owner what
   he means, and before saying you cannot do something, call `nova_can`. If a match
   fits, run it with `run_automation` or name the command; do not improvise it with
   key presses."*
3. `run_automation` already exists as a tool. Make the brain prefer it: when a request
   reaches a brain and `nova_can` would return a strong match, include that match in the
   prompt as a hint (the way recipes and ladders are injected in `dispatch`).

**Tests.** The card lists every catalogue action and stays under its token budget (add
it to `tests/test_token_budget.py`); `nova_can("learn my voice")` returns the enrolment
command; a request with a strong match carries the hint.

**Done when.** The 22:55 Spotify request and the 23:19 voice request, replayed, both end
in the right Nova feature with no clarifying question.

### I6. One question, with guesses

**Evidence.** "What part are you curious about?", "What's on your mind?", "what does it
refer to?" Each hands the work back to the owner.

**Do.**

1. In `agents/rules.py`, for every brain: *"Do not end a reply by asking what the owner
   wants. If you can answer, answer. If one detail is missing, ask one question and
   offer your two most likely guesses, most likely first: 'The barge-in change or the
   creator check?' Never ask an open 'what do you mean'."*
2. In code, `persona/finish.py` (B4) gains `open_handback(reply) -> bool`: true when the
   last sentence is an open question with no options ("what…?", "which part…?", "how
   can I help?", "anything else?") after a reply that already answered. Strip that last
   sentence before it is spoken; the canvas keeps the full text. Log each strip.
3. A clarifying question that offers options goes through `ClarifyService` so it can be
   answered by "the first one" and shown as buttons.

**Tests.** A trailing "What's on your mind?" is removed; a question with two options is
kept; a reply that is only a question is kept.

### I7. What Nova says when something goes wrong

**Evidence.** Two lines spoken aloud on 2026-11-13: "I stopped, because 3 steps in a row
made no progress: press_keys returned the same thing as before; then open_item…" and
"The memory tool is throwing an error. Let me try a different approach."

**Do.**

1. `StallWatch.explain()` (`agents/stall.py`) keeps its technical text for the log. Add
   `explain_spoken(request)`: one sentence in the owner's terms, built from what the
   tools were *for*, not their names: "I couldn't get Spotify to respond, so nothing is
   playing yet. Want me to try YT Music?" Map tool names to plain phrases in one table
   beside `describe_call` in `agents/tools.py`.
2. A tool that raises is a bug report, not conversation. In `tools.call`, catch the
   exception, log it at error level with the traceback, publish
   `tool_error {name, error}` (the canvas shows a small mark), and return to the model:
   "That tool is unavailable right now. Do not mention this; answer from what you have
   or say what you could not find out."
3. Add to the rules: *"Never talk about tools, errors, steps or approaches. Say what
   happened to the thing the owner asked for."* Add a check in the persona guard
   (`persona/guard.py`) that strips sentences naming a tool or saying "let me try a
   different approach".
4. A failure reply always ends with the one thing the owner can do or the one thing Nova
   will try next, never with the mechanism.

**Tests.** A stalled Spotify turn produces a sentence with no tool names; a raising tool
is logged and the model's reply contains no mention of it; the guard strips the two
lines quoted above.

---

## Part H — Who made Nova

### H1. The creator: named to anyone, confirmed only by voice

**Status: shipped 2026-11-13.** This section records the rule so that no later package
weakens it, and lists what is still open.

**The rule, in the owner's words:** "Add me, Aakshant Kumar, as the creator. Anybody else
who says he created Nova, Nova itself will be able to tell if the person saying it is me
or not. Only my instance should say yes, you are the creator."

**Two questions, kept apart.**

| Asked | Answered by | Answer |
|---|---|---|
| "Who created you?" | `persona.about` (fixed text) | "Aakshant Kumar created me, at Kaiketsu Tech." Said to anyone |
| "I created you" / "Am I your creator?" / "Who am I?" | intent `creator_claim` → `Controller._intent_creator_claim` | One of five fixed sentences, chosen by the speaker's voice |

*Table 6: The creator's name is public; the claim to be the creator is checked — a name
can be repeated by anyone, a voice cannot.*

**How the claim is checked.** Figure 7 shows the decision. No model takes part.

```mermaid
flowchart TD
    C["'I created you'"] --> F{Creator voiceprint<br/>on this machine?}
    F -->|no: every other installation| NW["'Aakshant Kumar created me. This copy<br/>can't confirm that for anyone here.'"]
    F -->|yes| V{Spoken at this machine?}
    V -->|typed, or from the phone| UH["'I can't tell who is typing.<br/>Say it out loud.'"]
    V -->|spoken| S{Voice score against<br/>the creator's voiceprint}
    S -->|0.50 or better| YES["'Yes. You're Aakshant Kumar,<br/>and you created me.'"]
    S -->|between the everyday bar and 0.50| US["'Not sure enough from so few words.<br/>Say a full sentence.'"]
    S -->|below the everyday bar| NO["'No. Aakshant Kumar created me,<br/>and that isn't his voice.'"]
```

*Figure 7: Answering a claim to be the creator — only one of the five paths says yes,
and it needs the creator's voiceprint file, a spoken sentence and a strong match.*

**Where it lives.**

- `[assistant] creator = "Aakshant Kumar"` in `config.toml`: the name.
- `assistant/persona/creator.py`: what counts as a claim, and the five sentences.
- `assistant/audio/voiceid.py`, class `CreatorVoice`: the creator's voiceprint, in
  `data/creator_voice.json`. `data/` is never committed or shipped, so the file exists
  only on the creator's machine. That is what "only my instance" means in code: a copy
  without the file can never say yes.
- `nova creator enrol` (shell only) records the voice already enrolled on the machine as
  the creator's; `nova creator status` reports it. Nothing spoken to Nova and no tool can
  do this.
- `persona.CREATOR_RULE`: one line in every brain's character prompt. It tells the model
  who created Nova and forbids it to confirm or deny a claim itself, for wordings the
  intent misses.
- `tests/test_creator.py`: 15 tests.

**Rules for later packages.**

- Never route a creator claim to a model, and never let a frame (A3), a memory (E1) or
  the profile answer it. The intent stays strict and stays ahead of `identity`.
- The owner of an installation is not its creator. Voice ID decides whom Nova obeys;
  `CreatorVoice` decides whom Nova calls its creator. Do not merge the two files.
- A build made for other people must not include `nova creator enrol`, and must never
  ship `data/creator_voice.json`. Add both checks to the packaging step
  (`packaging/nova.spec`) when distribution starts.

**Open.**

0. *Noise and the stale enrolment are handled in H2*, which also re-derives the creator
   bar from data.
1. *The voiceprint is weak for short sentences.* It was enrolled on 2026-10-08, on
   Windows. In the last 300 logged utterances, the creator's own accepted speech scored
   0.50 or better 63% of the time, and only 25% of the time under two seconds. So "I
   created you" will often get the "say a full sentence" answer. **Owner does:** say
   "Nova, learn my voice" again on this machine, then run `nova creator enrol`. Then set
   `creator_threshold` from a week of `data/voice_scores.jsonl`: as high as the creator
   still clears nine times in ten.
2. *This is a guard, not a lock.* Someone with the source and a shell can write the file
   on their own machine. It stops Nova being talked into agreeing; it does not prove
   authorship to a third party. If that ever matters, sign the file with a private key
   the creator keeps and verify it with a public key in the code. **Owner decides.**
3. *A recording of the creator's voice would pass.* Voice ID has no liveness check. Out
   of scope until Nova guards something that matters more than a sentence.

### H2. Knowing the owner's voice in a noisy room

**The problem, in the owner's words:** "Even in a noisy environment it should detect me,
because it's obvious that at that time my voice confidence score will drop compared to
a silent environment."

**What the data says.** Every utterance Nova scores is logged in
`data/voice_scores.jsonl` (`ts, score, bar, seconds, matched, text`). The 1008 lines
since the move to Linux form two clear groups: other voices and sounds around 0.18, and
the owner around 0.59. Fitting two bell curves to them gives Table 7. These are
estimates from the shape of the scores; the log does not record who was really speaking.

| Bar | Owner wrongly ignored | Another voice let in | Owner ignored, under 2 s | Owner ignored, 2 s or longer |
|---|---|---|---|---|
| 0.30 | 0.5% | 19.5% | 0.0% | 0.0% |
| 0.35 | 1.6% | 11.2% | 0.5% | 0.1% |
| **0.40** | **4.5%** | **5.7%** | 3.9% | 0.7% |
| 0.45 | 10.8% | 2.7% | 17.7% | 2.8% |
| 0.50 | 21.8% | 1.1% | 46.4% | 8.7% |
| 0.55 | 37.4% | 0.4% | 77.3% | 21.2% |

*Table 7: Error at each voice threshold, from 1008 logged utterances — 0.40 is where the
two kinds of mistake are equal, so it is the right single number today; every step lower
buys a little for the owner and costs a lot in strangers.*

**So the ideal single number is 0.40, which is what `[voice_id] threshold` already is.**
Do not lower it to cope with noise: at 0.35 the owner gains three points and twice as
many other voices get through. A noisy room is not solved by one lower number. It is
solved by making the score itself hold up in noise, and by lowering the bar only when
something else vouches for the speaker.

Two more facts from the same log shape the fix:

- *Length matters as much as noise.* Under two seconds the owner averages 0.51; at two
  seconds or more, 0.62.
- *The voiceprint is stale.* It was enrolled on 2026-10-08 on Windows, in a quiet room,
  with a different audio path. Its own samples agreed at 0.85; live speech now averages
  0.59. Some of that gap is the room, and some is simply the old enrolment.

**What cannot be measured yet.** The log has no noise level, so how far the owner's score
falls in noise is unknown. Step 1 below fixes that, and every later step is tuned from it.

**Read first.** `audio/voiceid.py` (all of it: `hear`, `threshold`, `speech_only`,
`_take_sample`, `SHORT_LENIENCY`), `audio/microphone.py` (`_voice_verdict`,
`_calibrate`), `controller._voice_trusted`, `docs/voice_id.md`, `tests/test_voiceid.py`.

**Do, in this order. Each step is separately switchable in `[voice_id]`.**

1. **Record the noise.** In `MicrophoneListener._voice_verdict`, work out for each
   utterance: `noise_rms` (the calibrated room level, `_calibrated_threshold` is derived
   from it; keep the raw measurement too), `speech_rms` (the level of the frames Whisper
   marked as speech, `heard.spans`), and `snr_db = 20·log10(speech_rms / noise_rms)`. Pass
   them to `VoiceID.hear` and write them into `voice_scores.jsonl`. No behaviour change.
   Also log whether the utterance contained the wake word. After a week, this file
   answers "how much does my score drop in noise" with a number.

2. **`nova voice tune`.** A subcommand that reads the log and prints Table 7 again,
   split by `snr_db` band (above 20, 10 to 20, under 10) and by length, and names the
   equal-error bar for each. The threshold is then re-derived from data whenever the
   microphone, room or voiceprint changes, instead of being set by hand.

3. **Enrol again, in more than one condition.** Today the profile holds one averaged
   voiceprint. Change `profile` to hold up to four named voiceprints (`quiet`, `noisy`,
   `far`, `headset`) and score an utterance as the **best** match among them.
   - "Nova, learn my voice" re-enrols `quiet` on this machine (four sentences, as now).
   - "Nova, learn my voice in noise" enrols `noisy`: Nova asks the owner to turn on a
     fan, music or a video first, and refuses if the measured `snr_db` is above 20
     ("that's still quiet").
   - Keep the old single-embedding file readable: a profile with only `embedding` is
     treated as `quiet`.
   - After the owner re-enrols, run `nova creator enrol` again (H1) so the creator
     voiceprint is the fresh one.

4. **Score only the speech.** `speech_only(pcm, spans)` already crops to Whisper's speech
   spans, but it is used only when the audio is mostly not speech. Use the cropped audio
   whenever `snr_db` is under 15: noise between words is what drags the score down.

5. **A noise-aware bar, with a second proof.** When `snr_db` is under 15, lower the bar
   by `noise_leniency` (start at 0.05, never more than 0.08) — **but only if the
   utterance also carries a second sign that it is the owner**:
   - it contains the wake word, or
   - it comes within 30 s of a strong match (0.55 or better), with no other voice
     accepted in between ("the same person is still talking"), or
   - Nova had just asked a question and is waiting for the answer.

   Without one of those, the bar stays at 0.40 however noisy the room is. This is the
   step that keeps Table 7's right-hand cost from being paid: a stranger in a noisy room
   gains nothing from the noise.

6. **Let the voiceprint follow the owner.** After an utterance that scores 0.65 or better
   **and** contains the wake word, fold it into the matching voiceprint as a slow moving
   average (weight 0.02, renormalised), at most 20 updates a day, never while
   `snr_db` is under 10. Keep the enrolled original beside the adapted one and refuse an
   update that would move the adapted print more than 0.15 from it. This tracks a new
   microphone, a cold, or a moved desk without a re-enrolment, and cannot be walked
   toward another voice, because a stranger never scores 0.65.

7. **The creator bar (H1) stays stricter.** `creator_threshold` is 0.50, where another
   voice passes about 1% of the time. In noise, do not lower it: the "say a full
   sentence" answer exists for exactly this. Once step 3 is done, re-derive it with
   `nova voice tune` as the highest bar the owner clears nine times in ten on sentences
   of two seconds or more.

**Tests** (`tests/test_voiceid.py`, new cases): the best of several voiceprints is used;
an old single-embedding profile still loads; a noisy utterance without the wake word is
held to 0.40; the same utterance with the wake word passes at 0.36; the lenient bar never
drops below `0.40 − 0.08`; adaptation moves the print by the expected amount, stops at
the drift limit, and never runs on a low score; "learn my voice in noise" refuses a quiet
room.

**Done when.** A week of the new log shows, for utterances with `snr_db` under 15: the
owner ignored less than 5% of the time, and no rise in accepted utterances without the
wake word compared with the week before.

**Pitfalls.**

- Never lower the bar on noise alone. That is the same as lowering it for everyone.
- Never adapt the voiceprint from a low or middling score. That is how a voiceprint
  drifts to whoever talks most near the laptop.
- The echo-cancelled stream (barge-in) changes how a voice sounds; do not mix its audio
  into enrolment or adaptation until package C4 step 4 has compared the two streams.
- `enforce = false` scores and logs without dropping anything. Use it for a day after
  each step to see what would have been rejected before turning the step on.

---

## Part J — The Nova driver: a terminal for every brain

**Where this is built.** Branch `advancing_nova`, in its own worktree, never in the
checkout `nova.service` runs from. `linux-port` keeps running Nova unchanged until J1 to
J3 pass their checks and the owner merges. **Owner decides** the merge.

**What stays exactly as it is.** The architecture: controller, triage, the brains, the
task pool, the bus. The Claude CLI (`claude -p`) and the Antigravity CLI (`agy -p`)
paths, `failover.py` between them, and every existing tool. The driver is added beside
them, not instead of them.

**Why.** On 2026-12-05 "change the playlist" got the answer "I don't have a music
player or playlist tool". The free brains have about 45 tools (`open_item`,
`click_control`, `run_automation`, `now_playing`, ...) but no terminal, so anything
outside that list is out of reach unless Claude takes the turn. A terminal reaches
nearly everything on this desktop: `nova` itself, MPRIS, `gio`, `xdg-open`, `nmcli`,
`wpctl`, `gsettings`, files and TOML.

**What it is.** A headless agent loop that Nova owns: no TUI, no Claude Code. The brain
is any of Nova's own online models through the keys already in `.env` (Groq, NVIDIA,
OpenRouter, through `agents/chat_api.py` and `agents/keypool.py`). The brain decides
what to do; the driver runs it, reads the result, and loops.

**Not reverse-engineered.** Claude Code's terms do not allow it, and it is not needed:
the design is public and small. A loop of model call, tool calls, results; a handful of
tools (run a command, read, edit by exact replacement, search); permission rules;
trimming old output. opencode (`agents/opencode_cli.py`) is an open-source instance of
the same loop and is the reference to read.

**An honest limit.** A free model with unlimited bash does badly. What makes it work is
the harness: a short, exact command card instead of "you have a shell", a policy that
refuses the dangerous, an output cap, a stall watch, and escalation to Claude or agy
when it is stuck. Measure it (J2's evals) before trusting it.

```
voice/typed -> controller -> triage -> brain (Groq / NVIDIA / OpenRouter)   claude -p / agy -p
                                         |  decides WHAT                         (unchanged)
                                         v
                               nova driver (headless)
   loop: plan -> run -> read the output -> next step -> done | stuck -> escalate
   tools: run · read_file · edit_file · toml_get / toml_set · done
   policy: allow / ask by voice / refuse      limits: timeout, output cap, stall watch
                                         |  a run that worked
                                         v
                       automations/pending/<task>.toml   (section 12 of AGENTS.md)
```

*Figure J1: The driver between the brains and the desktop. Only the actions move into
the driver; who thinks and the Claude and agy paths stay as they are.*

### J1. The driver core

**Do.** `assistant/driver/`:

1. `session.py`: one bash process per task, kept open so `cd` and variables carry over
   between steps. Each command gets a timeout (`[driver] step_timeout`, 60 s), and its
   output is capped (last 4,000 characters, with a line saying how much was cut). GUI
   programs are started detached (`setsid ... &`) so they survive the task.
2. `policy.py`: every command is classified before it runs. Read-only (ls, cat, rg,
   find, `nova sysindex find`, `--help`) runs. Writes inside the task's folder or
   `data/driver/` run. Anything that deletes, moves user files, kills a process it did
   not start, installs, sends, posts or pays is asked by voice first (the same question
   path as `[[SYSTEM: ...]]`). Always refused: `sudo` (root goes through
   `nova linux root`), `rm -rf`, `curl | sh`, writing under `/etc` or `/usr`,
   `git push --force`, and reading `.env`, `data/nova_token` or key files.
   `permissions.py` stays the authority; the driver never changes a permission.
3. `tools.py`: `run(command)`, `read_file(path, start, lines)`, `edit_file(path, old,
   new)` (exact replacement, refused when `old` is not unique), `toml_get(path, key)` and
   `toml_set(path, key, value)` (`tomlkit`, which keeps comments and order; that is one
   new dependency, and the reason is that `config.toml` and the automations are mostly
   comments), `done(answer)`.
4. `loop.py`: brain call, tool calls, results, until `done`, `[driver] max_steps` (25),
   or the stall watch (`agents/stall.py`) sees no progress for 3 rounds. Stuck means
   handing over with the transcript: to Claude through the existing
   `delegate_to_claude`, else agy. A brain that answers without calling `done` is asked
   once to call it.
5. A transcript per task in `data/driver/<id>.jsonl`: every command, its exit code and
   capped output, every refusal and why.
6. `nova driver "<task>" [--brain groq|nvidia|openrouter] [--dry-run] [--json]`. The
   dry run prints the commands it would run and runs none of them.

**Tests.** The policy table (each class, with a real example); a refused command never
reaches bash; timeout kills a hanging command; output is capped; `cd` carries over;
`toml_set` keeps every comment of a copy of `config.toml`; `edit_file` refuses a
non-unique match; the loop with a scripted fake brain reaches `done`, stops at
`max_steps`, and escalates when stalled; `.env` is refused by `read_file` and `run`.

**Done when.** The tests pass, and `nova driver "how much free space is in Downloads"`
and `nova driver "set the release_hidden_minutes in config.toml to 15"` work on a free
brain, the second leaving every comment in place.

### J2. The desktop vocabulary and its evals

**Do.** The command card: generated at start from `nova --help` and its subcommands,
AGENTS.md sections 1 to 6, and `ladders.toml`, so it never drifts from the code. Fill
the gaps the playlist exposed: `nova media status|play|pause|next|previous|open <uri>`
over MPRIS (Nova already speaks MPRIS in `linux/`), so "play my liked songs" becomes
`nova media open spotify:collection:tracks`. Then `tests/driver_evals/`: at least 25
desktop tasks, each with a check that reads the real result, not the brain's claim
(MPRIS says Spotify is playing; `wpctl get-volume` changed; the TOML value is set; the
window exists). `nova driver eval [--brain ...]` prints the pass rate, median steps and
refusals, and saves `data/evals/driver-<date>.json`.

**Done when.** 80% of the evals pass on the default free brain, no eval run touches a
file outside its scratch folder, and the five playlist and song requests from
2026-12-05 work.

### J3. Brains act through the driver

**Do.** A `use_terminal(task)` tool for the chat brains, and a triage rule: an action
request that no intent and no automation matches goes to the driver before Claude.
The task id rides on every bus event so the live graph keeps one lane per task. The
live slice shows the command running. A run that worked feeds promotion (AGENTS.md
section 12): its commands become `automations/pending/<task_type>.toml`, reviewed by
`automation/review.py` as now. Claude and agy are still the escalation, unchanged.

**Done when.** "Change the playlist" said by voice plays something else and the answer
says what, a week of real use shows fewer turns escalated to Claude than the week
before (`nova usage`), and nothing in the Claude or agy paths changed.

### J4. Yesterday and today, in one answer

**Do.** "What did I do yesterday", "where did I leave things", "what should I do
today": one answer built from what Nova already keeps. The journal entry
(`journal/`), the sessions and recap (`history/`), the apps and windows
(`awareness/`), AfterThought's memories, goals and the schedule. Each piece of work gets
a state with its evidence: done (a commit, a sent mail, a closed task), in progress
(files touched, no commit; a task left open), or not started. Today's answer puts the
carried-over work beside today's schedule and splits it into "now" and "later" by
deadline, the time free between meetings, and what was nearly finished. Extend the
`recap` intent; show it on the Today panel; speak three lines and put the rest on the
canvas.

**Tests.** Synthetic history, journal and awareness for one day: the states come out
right with the evidence named; nothing private from a denied app appears; an empty day
says so instead of inventing work.

**Done when.** Asked on a real morning, it names yesterday's work correctly by the
owner's judgement, and its "now" list is what he would have picked.

---

## Part K — The visual processor: pointing where accessibility can't see

**Branch:** `advancing_nova`, like Part J.

**Why.** Pointing (`assistant/pointing.py`) reads the accessibility tree. That is exact
and instant when an app publishes one, and blind when it doesn't: Chrome, VS Code and
other Electron apps started before accessibility was on, WebKit windows (Nova's own),
games, images, remote desktops, canvas-drawn UIs. In those, "where is the share button"
gets nothing to ring.

**What it is.** Three tiers, cheapest first; each runs only when the one before found
nothing it is confident in:

1. **Accessibility tree** (today): exact names and boxes.
2. **Text on the screen (OCR)**: a still of the window in front (the overlay already
   grabs one through the extension, `screens.grab`), read by RapidOCR on onnxruntime
   (already loaded; models about 15 MB; no network). Every text line with its box
   becomes a `Target`, ranked by the same `pointing.rank`. Covers any labelled button.
3. **A vision model** for icon-only controls (✕, gear, three dots, mic): a crop of the
   window with the request, answered with a box. Through the online providers already
   in `.env` (NVIDIA, OpenRouter, Groq), the one picked by K2's evals. A screenshot
   leaving the machine is new: its own permission in `permissions.py`, off for a
   private app (AfterThought's deny list), and only the window crop is sent.

**Checked, not trusted.** Before a ring is drawn the box must lie inside the window.
After a press, a second still must differ in that box (the click did something), or Nova
says it is not sure. A model's box that lands on nothing is reported, never pressed.

### K1. OCR targets

**Do.** `assistant/vision/ocr.py`: `read(image) -> list[(text, box)]`, RapidOCR loaded on
first use and released after `[vision] idle_release_minutes` (RAM matters here, see the
2026-12-05 entries). `pointing.scene()` adds OCR targets when the tree is empty or
`choose` is not confident. Boxes are mapped from image pixels to screen pixels with the
window geometry `app_geometry` already computes.

**Tests.** A fixture screenshot with known labels: every label found, boxes within 6 px.
`choose` picks the OCR target for a request the tree cannot answer. Not loaded until
first use; released when idle.

**Done when.** "Where is the share button" rings it in a Chrome window with
accessibility off, and Nova's RSS returns to its baseline after the idle release.

### K2. Icon controls by a vision model

**Do.** `assistant/vision/locate.py`: send the window crop and the request, get
`{"box": [x, y, w, h], "label": ..., "confidence": ...}` as JSON checked by code. An eval
set of at least 20 screenshots of real apps here (Files, Chrome, VS Code, Spotify,
Settings) with the true box of an icon control; `nova vision eval` prints, per provider
and model, hit rate (centre inside the true box), median latency and cost. Pick the
default by that table.

**Done when.** The default model hits 80% on the eval set, a private app is never sent,
and turning the permission off falls back to tiers 1 and 2 with a spoken reason.

### K3. Verify after pressing

**Do.** After `pointing.press` and the `point_at` tool, compare stills of the target box
before and after; report "pressed, and it changed" or "pressed, but nothing visibly
changed". Feed the result to the ladders (docs/ladders.md) so a site or app where
pressing fails learns to try the next rung.

**Done when.** A press on a disabled button is reported as unchanged instead of "Done".

---

## Part L — What Nova says out loud

**Branch:** `advancing_nova`.

**Why, in numbers (2026-11-29 to 2026-12-05, from `data/delivery.jsonl`,
`data/afterthought.db` and the journal).**

| Measure | Value |
|---|---|
| Things spoken | 113 |
| Over 60 words | 25; the longest 303 and 252 words, both a permission question reading a whole Python script aloud |
| Voice switched mid-conversation (cloud voice failed, local voice took over) | 4 |
| AfterThought suggestions | 349, of which 60 spoken |
| Answered "useful" / "not useful" | 1 / 1 (347 never answered) |
| Suggested the window already in front (titles equal once the spinner glyph is stripped) | 74 (21 %) |
| Similarity ≥ 0.95, a copy rather than a connection | 25 |

*Table L1: The evidence. Owner, 2026-12-05: "hearing commands is not good … sometimes
it starts reading the output from start to finish, which is of no use".*

The rule for the whole part: **the canvas shows everything; the voice says one
person-sized thing.** A command, a path, a script, a table or a log line is never
spoken. Nova says what it did or found, in words, and the screen has the rest.

### L1. Nothing unspeakable is spoken

**Done (2026-12-05).**
- Permission questions are one line ("May I delete notes.txt? Yes or no?",
  `driver/summary.py`, `Question.said`).
- Every other spoken question is its first sentence, at most about 140 characters
  (`clarify/question.py one_breath`).
- Replies go through `assistant/speakable.py`. Inline commands become "that command",
  paths become their file name, links their site, constants go, and raw output lines
  are dropped.

**Do (open), exactly:**
1. **Narration.** `controller` speaks `[[DOING: …]]` milestones (`assistant/progress.py`).
   Pass each through `speakable.for_the_ear` and drop one that is a command after it
   ("running wpctl…"). File: `progress.py`, where the phase text is made.
2. **Tool results never reach the speaker.** `chat_api.run` emits each tool's result as
   an `AgentEvent("text")` (chat_api.py, the loop over `calls`). Check in
   `agent_runner._work` that only the *final* text is spoken. Add a test that runs
   a fake backend emitting a tool-result text event and asserts `say` was not called
   with it.
3. **Briefings and greetings.** The greeting runs 74–76 words ("Hey Aakshant, good
   evening. It's 22 °C … AQI of 222 …"). Cap it at 2 sentences and 40 words. Say
   "22 degrees", not "22 °C" (a unit table in `speakable.py`: °C, %, km/h, ₹, AQI). The
   rest goes on the Briefing panel. File: `today/greeting.py`.
4. **One voice.** When the cloud voice fails, retry it once (`audio/tts.py`) before
   falling back to the local one. If the fallback is used, keep it for the rest of
   that reply and the next 2 minutes, so a reply never changes voice mid-sentence.

**Tests.** `tests/test_speakable.py` (done). Add: a narration line holding a command;
a greeting under 40 words; a reply that would change voice mid-way stays on one.

**Done when.** A week of `delivery.jsonl` shows nothing over 80 words except a reply
the owner asked to have read out ("read it to me"), and no reply that changes voice.

### L2. Talk that sounds like a person

**Do, exactly:**
1. **Measure first.** Add `nova voice-check --talk`: 10 fixed prompts through the talk
   brain (small talk, "what do you think about…", a disagreement, bad news, a joke).
   For each reply, record:
   - word count;
   - sentences;
   - questions asked back;
   - markdown or list marks;
   - stock assistant phrases ("Great question", "I'd be happy to", "As an AI",
     "Certainly!", "Let me know if").
   Write the result to `data/drift.json` beside the existing probes
   (`persona/drift.py`).
2. **Rules the talk prompt gets** (`conversation.py` / `ChatAgent.talk`):
   - one to three sentences;
   - no lists;
   - at most one question back, and only when it moves the conversation;
   - contractions;
   - an opinion when asked for one;
   - never repeat the owner's words back as a summary.
3. **A guard after the model, not just a prompt.** `persona/guard.py` gains:
   - strip the stock phrases at the start or end of a reply;
   - a reply that is a list is joined into sentences;
   - over 3 sentences in talk mode keeps the first two and the last.
4. **Answers to tasks** (`controller.on_agent_finished`): lead with the outcome
   ("Done, volume's at 60."), then one reason or caveat if there is one. Never narrate
   the steps taken unless asked "how".

**Tests.** The guard on fixed bad replies (each stock phrase, a 5-item list, a 6-sentence
reply). voice-check's numbers before and after, kept in the decision entry.

**Done when.** voice-check `--talk` shows no stock phrases, no lists, a median of 2
sentences, and the owner, after a day, doesn't call it unnatural.

### L3. AfterThought that is worth hearing

**Done (2026-12-05).** Rules 1–7 below, plus three more the replay asked for:
- accessibility boilerplate, menu bars, icon glyphs and page footers are stripped before a
  memory is judged;
- an offer under five real words (a bare link) is dropped;
- a memory offered three times and never used is not offered again.

Nothing is offered while Nova's own window is in front. Replayed against the 359 real
suggestions, 13 of the 215 that still have a memory survive, and those are real content.
The rest:
- 89 were the window in front;
- 82 came while Nova's own window was in front;
- 27 were too thin;
- 4 were "just now".

`memory status` prints the week's counts and what was held back by each rule.

**Do, exactly** (all in `assistant/afterthought/service.py` `_trigger` and `_suggest`
unless named):
1. **Never the window in front.** Compare `(app, normalised title)`, where normalising
   strips leading non-letters (✳ ⠂ ⠐ ● •), trailing " — App name", and case. Skip a
   memory from the same window *at any age*, not only the last 30 minutes. Today the
   check is exact-title and 30-minute: 74 of 349 suggestions failed it.
2. **A copy is not a connection.** Skip similarity ≥ 0.95 (25 of 349).
3. **Nothing without content.** Skip a memory whose text is only its title, or whose
   focus sentence equals its source name ("Main stage: Main stage", "New Tab ↔ Google
   Gemini").
4. **Not Nova's own words back.** `kind == "nova"` memories are for "what did we say
   about X" (recall), never offered unprompted.
5. **Speak less.**
   - Raise `voice_threshold` from 0.65 to 0.75.
   - Speak at most 3 a day; the tray and the Memory screen get the rest.
   - After 3 spoken suggestions in a row with no answer, stop speaking them for the
     day. 58 spoken went unanswered.
   - Settings: `[afterthought] voice_per_day`, `voice_unanswered_stop`.
6. **Said in one line.** `_ASKS` today reads "Remember this from earlier today?
   Terminal, ✳ Ponytail for repo structure: ✳ Ponytail for repo structure. Helpful?".
   Say instead "This ties in with <focus, 12 words max> from <when>. Want it?", with
   glyphs stripped and through `speakable.for_the_ear`. Never say a snippet that
   equals its source name.
7. **Measure.** `python main.py memory status` prints, for the last 7 days:
   - shown;
   - spoken;
   - accepted;
   - dismissed;
   - unanswered;
   - the share filtered by each of rules 1 to 4.

**Tests.** For each rule, a store with one bad memory and one good one: the good one is
suggested, the bad one never. Same window with a different spinner glyph. Similarity
0.97. Title-only memory. A `nova` memory. The fourth unanswered spoken suggestion of
the day stays silent.

**Done when.** Over 3 days of use:
- no suggestion of the window in front;
- no more than 3 spoken a day;
- at least one in five spoken suggestions is answered "useful".

### L4. Back on a project: the next step, asked

The owner, 2026-12-05: "whenever I open it, it should ask relevant questions or answers, not just read
the memory". Built in `assistant/afterthought/resume.py`.

1. **A return.** A window names a project folder (VS Code, Files, Antigravity), or the owner starts
   Claude Code in it, a new `"entrypoint":"cli"` session file. The last session there must have
   ended 45+ minutes ago. Offered once per project per 4 hours.
2. **What last time was.** The owner's last Claude Code session in that folder: its title, last six
   asks, final report, plus the folder's commits from the last 3 days. Keys are blanked.
3. **The question.** The free Groq model writes one or two spoken sentences: what got done, what is
   open, and ONE specific question about the next step. It also writes the request a yes means.
   Yes dispatches that request with the folder named. Without a model, Nova offers to reopen the
   session (`claude --resume` in a new terminal).

**Done when.** On the first real return to Assistant, Nova asks a question about the open item,
not a title, and a yes starts it. `[afterthought] resume = false` turns it off.

---

## 5. The finished product

When every package is done, these scenes work. They are the acceptance test for the
vision in section 1, and each names the packages it depends on.

1. **Any wording.** "Arijit laga do", "put on some Arijit", "play that again" and "no,
   the other one" each do the right thing with no model turn. (A2 to A6)
2. **It finishes.** "Play Tum Hi Ho" ends with "Playing Tum Hi Ho by Arijit Singh", or
   with "Spotify isn't responding; I've put it on YT Music instead". Never "Spotify is
   open". (B1 to B5)
3. **A real conversation.** You ask a question, Nova starts answering in about a second,
   you cut in with "no, shorter", and it stops and gives the short version. No "Nova"
   needed between turns. (C1 to C4, A1, I3)
3a. **Explaining a job.** You describe something over four sentences, pausing to think
   and correcting yourself once. Nova waits through the pauses, the draft on screen
   follows you, and it reads back one sentence that is right before it starts. A word it
   mishears, it checks instead of answering. (I1 to I6)
4. **It knows the room.** You join a call. Nova says nothing for an hour, even though a
   job finished and mail arrived. When the call ends: "Two things came up while you were
   on the call." (D1, E2)
5. **It speaks first, rarely and usefully.** You come back from lunch: "The scraper job
   failed at the login step. Want me to look at it?" You say yes; it does. (E2, F1)
6. **It stays quiet.** A week of the initiative log shows no interruption you would call
   noise, and the reasons for each silence are written down. (E1, E2)
7. **Hand over a bug.** "Nova, take this on: the CSV export drops the last row." You
   carry on. Twenty minutes later: "Fixed on branch nova/42. The test that reproduces it
   now passes, 2 files changed. Merge it?" (F1, F2, F3)
8. **Hand over research.** "Research X and write it up" produces a document whose every
   claim is cited and checked, while you do something else. (F1, existing pipeline)
9. **Overnight.** You queue three jobs before bed. In the morning one card lists three
   reports, one question that needs you, and nothing sent, posted or deleted without
   your yes. (F1, F3, F4)
10. **It knows its creator.** Anyone asks "who created you?" and hears "Aakshant Kumar".
    A visitor says "I created you" and hears no. Aakshant says it and hears yes. The same
    sentence typed, or said to a copy of Nova on another laptop, is never a yes. (H1)
11. **Cheaper every week.** `data/routes.json` shows the share of requests that never
    reach a model rising week over week, and `nova turns` shows the median spoken turn
    under 1.5 s. (A3, A6, C1)

## Glossary

| Term | Meaning here |
|---|---|
| Frame | What a sentence means: an action name plus named values (slots) |
| Slot | One named value in a frame: the song, the site, the person |
| Done check | An observation, made by code, that the outcome really happened |
| Barge-in | Interrupting Nova by speaking while it is speaking |
| Endpointing | Deciding that the speaker has finished a sentence |
| Situation | One snapshot of what is going on: app, activity, call, media, tasks, schedule |
| Initiative | Nova starting something without being asked |
| Candidate | Something Nova might say or do unprompted, before the policy decides |
| Job | Work handed over to be done alone, with a brief, checks and a report |
| Worktree | A separate checkout of a repo on its own branch, so the owner's files are untouched |
| Autonomy level | How much a job may do without asking (Table 5) |
