# The terminal driver

`nova driver "<task>"` hands a task to one of Nova's online brains (NVIDIA, Groq or
OpenRouter, keys in `.env`). The brain works through bash, one command at a time, and
every command is checked before it runs. There is no screen and no TUI: the driver is
the hand the cheap brains were missing. Claude Code and Antigravity keep their own
paths; they are not used here. Roadmap Part J; this page covers J1, the core.

```
┌──────────┐  tool call  ┌──────────┐  run / ask / refuse  ┌──────────────┐
│  brain   │ ──────────▶ │  policy  │ ───────────────────▶ │ bash session │
│ (online) │ ◀────────── │ policy.py│ ◀─────────────────── │  session.py  │
└──────────┘   result    └──────────┘   exit code, output  └──────────────┘
      │ done(answer)                                         one per task,
      ▼                                                      cd carries over
  answer + data/driver/<id>.jsonl
```

## Inside Nova (J3)

Nova's online brains (NVIDIA by default, Groq, OpenRouter) have `run_command` in their
core tools, plus `toml_get` and `toml_set` when a request mentions config or settings.
Their rules say: anything on the machine that no specific tool covers, do it yourself
with `run_command` and check it; Claude is for writing code and for what the terminal
couldn't finish. Claude and agy are unchanged.

- One shell per task thread (`driver/hand.py`), so tasks running side by side never
  share a `cd`.
- The same policy as below. A command that needs a yes is asked through Nova's question
  panel and by voice ("May I ...? It deletes files."), marked risky: silence is a no.
- Unlike `nova driver`, home is not writable without asking: only `/tmp` and
  `[driver] write_roots` are.
- Every command is logged to `data/driver/nova-<date>.jsonl`.
- Off switch: `[driver] enabled = false`.

## Use

```bash
nova driver "how much free space is in Downloads"
nova driver --brain groq "set ui.release_hidden_minutes in config.toml to 15" --cwd ~/DATA/Projects/Own-Products/Assistant
nova driver --dry-run "clear the .tmp files out of Downloads"   # plans, runs nothing
nova driver --json "..."                                       # one JSON object: ok, status, answer, steps, commands
nova driver --check "rm -rf ~"                                  # the policy's verdict, no brain
```

Settings: `[driver]` in `config.toml` (brain, max_steps, step_timeout, output_chars).

## Tools the brain gets

| Tool | What it does |
|---|---|
| `run(command)` | one bash command; output capped to its last 4,000 characters |
| `read_file(path, start, lines)` | a slice of a text file |
| `edit_file(path, old, new)` | exact replacement; refused unless `old` occurs once |
| `toml_get(path, key)` / `toml_set(path, key, value)` | one value by dotted key; `toml_set` changes the line in place and keeps every comment |
| `done(answer)` | finished: what was done and how it was checked |

## The policy (`driver/policy.py`)

| Verdict | Examples |
|---|---|
| run | read-only programs, `nova sysindex/ui/web/macro`, `wpctl`, `nmcli` queries, `xdg-open`, `setsid app &`, writes inside the task's folder or `/tmp` |
| ask | `rm`, `gio trash`, `mv`, `kill`, installs, `git commit/push`, `systemctl start/stop`, `nova linux root`, POSTing data, `find -delete`, writes elsewhere, any program it doesn't know |
| refuse | `sudo`/`pkexec`, `rm -rf` of `/`, `~`, `.` or `*`, `curl … \| sh`, writes to `/etc` `/usr` …, `git push --force`, `git reset --hard`, `dd of=/dev/…`, and anything naming `.env`, `nova_token`, SSH or key files |

A compound command is as strict as its strictest part. The shell's environment has
every variable that looks like a secret removed, so `env` shows no key. This is a
seatbelt, not a sandbox: `permissions.py` stays the authority.

Questions go to the terminal for now (`--yes-to-nothing` answers no to all); J3 asks
them by voice.

## When a run goes wrong

- **No progress:** the stall watch (`agents/stall.py`) ends the run after 3 rounds that
  got nowhere, and says which tool, doing what.
- **A malformed tool call:** the provider rejects the model's own call (Groq with
  gpt-oss: `400 Failed to parse tool call arguments as JSON`). The brain is told once
  and tries again. If the work is done but the call still fails, it is asked for the
  answer in plain words, with no tools offered.
- **Stuck for good:** the result's status is `stalled` or `max_steps`, with the
  transcript. Handing over to Claude or Antigravity is the caller's choice (J3).

Every run's transcript is in `data/driver/<id>.jsonl`: the task, each step, the
policy's verdict and reason, the capped output, and the result.
