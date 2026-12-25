# The terminal driver

On both systems, with the same file names: `linux/nova_linux/driver/` works through bash,
`windows/nova_windows/driver/` through PowerShell. Shared code reaches either as `host.driver`
after asking `host.has("terminal")`. This page describes the Linux one; the Windows
differences are listed at the end.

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
- **Auto mode** (`[driver] auto = true`, the default inside Nova; the owner's rule:
  "run commands until they are delete or write to some code"). Everything runs without
  a question except:
  - deleting or moving (`rm`, `gio trash`, `mv`, `find -delete`);
  - writing code: any file inside a git repository or with a source suffix (`.py`,
    `.js`, `.sh`, ...), `sed -i` on one, and git commit, push, checkout, reset, pull, merge;
  - three things asked whatever the mode: sending (mail, a web form, POSTing data;
    linux/AGENTS.md section 6), ending the session (unsaved work is lost), and scripts
    (`python -c`, `./tool`, a program outside the system bin folders), because a script
    can delete or write code where the policy can't see it.

  Nova's own `config.toml` is inside its repository, so `toml_set` on it is asked.
  `auto = false` gives the careful mode below: anything unknown, and writes outside
  `/tmp` and `[driver] write_roots`, are asked. `nova driver` always uses careful mode.
- Every command is logged to `data/driver/nova-<date>.jsonl`.
- Off switch: `[driver] enabled = false`.

### The live view

Each command shows in the live view (orb panel, monitor, `nova_status`) as it runs,
by its own text (`wpctl get-volume @DEFAULT_AUDIO_SINK@`, not "run command"). When it
ends, the line says how: `exit 0`, `exit 1`, `timed out`, `you said no`, `refused: …`.
While Nova waits for a yes, the line reads "waiting for your yes to run `…`". The
terminal knows which task a command belongs to from its thread (`agent-<task id>`) and
publishes a `terminal` bus event with that id, so the live graph keeps one lane per task.

### From a run to an automation (`driver/promote.py`)

When a request done through the terminal repeats (`[promotion] auto_after`, default 3)
or the owner says "remember that", the proposal is written from the commands that
actually ran, with no model turn:

| Kept | Dropped |
|---|---|
| commands that ran without asking and exited 0 | failed commands, probes (`which`, `--help`, a bare `cd`), repeats |
| every action, and the reads after the last one (the check) | reads before the last action (the brain finding its way) |

- **Not proposed** (the request goes the usual way, a turn asked to write it): a run
  that needed a yes (an automation runs unattended), an action nothing checked
  afterwards, a file changed with `edit_file`/`toml_set`, more than 6 commands, or a
  proposal the review (`automation/review.py`) refuses. The log says which.
- **The slot.** The part of the request that varies becomes `{what}` when the commands
  use it as data: a number (`set-volume … "{what}"%`), several words, a path piece
  (`~/Desktop/"{what}"`), or quoted text. A lone plain word is not (it is as often the
  command's own vocabulary: `nmcli dev wifi`), and case must match, because speech
  arrives lower case.
- **The kind of request.** The free brains seldom add the `[[TASK: …]]` tag. Without it,
  the commands name the kind (`terminal_wpctl_set_volume`), so "volume to 40" and
  "volume to 60" count as repeats of one thing.
- **Running it.** A `command` step goes through the same policy again with the values
  filled in. Anything it would ask about or refuse stops the step, because nobody is
  there to say yes. A slot's value reaches bash only as an environment variable
  (`${NOVA_SLOT_what}`), so what was said can never become a second command.

The proposal lands in `automations/pending/<task_type>.toml` with a header saying when
it ran, on which brain, and what the answer was. "Keep that automation" puts it in
service.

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
| ask (careful mode) | `rm`, `gio trash`, `mv`, `kill`, installs, `git commit/push`, `systemctl start/stop`, `nova linux root`, POSTing data, `find -delete`, writes elsewhere, any program it doesn't know |
| refuse | `sudo`/`pkexec`, `rm -rf` of `/`, `~`, `.` or `*`, `curl … \| sh`, writes to `/etc` `/usr` …, `git push --force`, `git reset --hard`, `dd of=/dev/…`, and anything naming `.env`, `nova_token`, SSH or key files |

A compound command is as strict as its strictest part. The shell's environment has
every variable that looks like a secret removed, so `env` shows no key. This is a
seatbelt, not a sandbox: `permissions.py` stays the authority.

Under `nova driver`, questions go to the terminal (`--yes-to-nothing` answers no to
all); inside Nova they are asked by voice.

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

## On Windows

The Windows driver (2026-12-25) has the same loop, tools, hand and promotion. What differs:

| Part | Windows |
|:--|:--|
| `session.py` | one PowerShell process per task (PowerShell 7 if installed, else 5.1), `-NonInteractive`, so a prompt fails at once instead of waiting. Each command goes as one base64 line, dot-sourced at the top level so variables and functions carry over. `nova` is defined in the session as this copy's own command |
| Exit code | a program's own exit code, else 1 when the command wrote an error, else 0 |
| `policy.py` | reads PowerShell itself: statements split outside quotes, aliases resolved (`rm`, `del`, `iex`, `%`...), and what runs inside `{ }`, `( )` and `"$( )"` judged like any other command. Comments and quoted prose don't trigger it. Refused: RunAs and sudo, download-and-run, disk wipes, Windows' own folders and the machine registry, turning Defender or the firewall off, deleting shadow copies or logs, force-pushing, recursive deletes of whole trees, secrets. **Anything it doesn't know is asked in every mode**, auto included |
| Deleting | the Recycle Bin through `Microsoft.VisualBasic.FileIO.FileSystem`, always asked |
| Volume and media | one key per command, `(New-Object -ComObject WScript.Shell).SendKeys([char]175)`; the only COM use run without asking |
| Saved steps | `run_step` runs PowerShell with the slot as `$env:NOVA_SLOT_what`; a value inside single quotes is never a slot, since PowerShell expands nothing there |

Tests: `windows/tests/test_driver.py`. Not yet run with a real brain on Windows: the laptop it
was built on had no API keys.
