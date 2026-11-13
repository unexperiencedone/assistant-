# Nova (AssisstantOS): case study

A local voice assistant for Windows that treats calling a model as a cost, and learns to
stop making the calls it has already solved. Written for portfolio and application use.
Every figure below comes from the repo, the git history or `docs/status_report.md`.

| | |
|:--|:--|
| **Built by** | Aakshant Kumar, solo |
| **Timeline** | 15 Sep 2026 to now (117 commits) |
| **Size** | 171 Python modules, about 30.6K lines, 900+ tests |
| **Stack** | Python 3.11, FastAPI + WebSocket, React + Vite + dagre, SQLite FTS5, faster-whisper, Groq, Claude Code CLI, Tailscale, Termux |

## The problem
Most assistants send every request to a model, so they cost the same on day 300 as on
day 1. There is also no API billing on this machine, so Claude is reached by driving the
`claude` CLI as a subprocess. A request costs quota, and the only way to spend less is to
not make the request.

## How it works: a six-tier cascade, cheapest first
1. Regex intents (`intents.py`): microseconds, no model.
2. Saved automations (`automations/*.toml`): microseconds, no model.
3. Loose matching (`matching.py`): filler words, synonyms, word order.
4. Free-model router (`classify.py`): picks which existing script fits.
5. Groq with 25 tools: web search, local file index, UI Automation, status.
6. Claude Code: only for what Groq could not finish, told what Groq already tried.

When Claude solves something it leaves a recipe behind. Three repeats of the same task
shape and it writes a TOML automation, so that task needs no model next time
(`automation/promotion.py`).

## How we built it, in order
| Phase | What was built | What prompted it |
|:--|:--|:--|
| 1 | Speech to CLI, plan parser, first canvas | The original idea |
| 2 | Noise gate on Whisper's average log-probability | The TV got transcribed as commands |
| 3 | Versioned state slices, profile with per-brain visibility, frecency ranking | Review of the first build |
| 4 | Automation promotion, TOML automations | "Teach yourself" |
| 5 | Android bridge over Tailscale (named actions, token auth) | Phone control |
| 6 | Persona layer, classifier, loose matching, route counter | Identity and cost questions |
| 7 | Journal, standing goals, publishing gate | Making it act on its own safely |
| 8 | Groq as the front door, recipes, escalation | Cut Claude usage |
| 9 | Orchestrator over the plan DAG | Many steps, one answer |
| 10 | Watcher: one live source for "what are you doing" | Visibility |
| 11 | Token budgets, disk caps, repaired route metrics | Measuring the cost claim |

## What broke and what it taught
- **It obeyed the television.** Whisper returns something for any audio. Fix: drop a
  phrase when its own average log-probability is below a threshold (`min_avg_logprob`).
- **A 35x token overcharge.** The chat loop resent the full history every round, so a
  ten-round turn carried 182,000 characters where 5,000 were needed. Fixed with a
  regression test. Much of the unreliability that pushed work to Claude was self-inflicted.
- **The cost metric was wrong.** Every model turn was counted twice and the `agent`
  bucket did not record which model ran. After the fix, 61 to 76 percent of requests in
  the latest measured week still reached a model, so the "gets cheaper over time" claim
  is not yet proven. The report says so plainly.
- **Phone commands exited 0 and did nothing.** Android froze Termux and blocked
  background activity starts. Fix: wake-lock, unrestricted battery and the display-over-apps
  permission, now documented in the README.
- **A model must not be able to publish.** `draft_post` stages a draft and sends nothing.
  There is deliberately no tool that approves a draft.

## What I would say in an interview
Built it end to end alone, measured it honestly, found my main claim did not hold yet,
and fixed the measurement before fixing the claim.

## Evidence to link
GitHub: github.com/unexperiencedone/assistant-  |  `README.md`, `EVOLUTION.md`, `docs/status_report.md`
Add a 60 to 90 second screen recording of a spoken command running on the canvas.
