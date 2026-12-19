# Agent rules: Nova voice assistant (~/DATA/Projects/Own-Products/Assistant)

These rules are for any coding agent working on this machine (Claude Code, Antigravity, Codex).
Goal: get the answer with the fewest, cheapest commands. Every command and every line of output costs tokens.
The machine moved from Windows 11 to Ubuntu on 2026-11-05; docs/linux.md records what changed and why.

<!-- quickref:start -->
## Local quick reference (read before running any search or launch command)

- Machine: Ubuntu 26.04, GNOME 50 on Wayland. Shell: bash. Nova's Python is the venv; the `nova` command runs it (`~/.local/bin/nova`). System `python3` lacks Nova's dependencies.
- Home is `/home/aakshant-kumar`. Projects live under `~/DATA/Projects/` (`Own-Products`, `Client-Work`, `Hackathons-Events`, `Open-Source`); learning material under `~/DATA/Learning`; skills in `~/DATA/AI-Tooling/claude_skills`. The usual folders: `~/Desktop`, `~/Documents`, `~/Downloads` (`xdg-user-dir DOWNLOAD` if unsure).
- Installed: `rg`, `fzf`, `jq`, `gio`, `xdg-open`, `nmcli`, `wpctl`. Not installed: `fd`, `locate`, `tree`, `xdotool`, `wmctrl`, `wl-copy`. Don't try them.
- A SQLite index of apps, files and folders, ranked by how often and how recently they're used, answers in about 0.5 s. Use it first:
  - `nova sysindex find "<name>" [--kind app|file|folder] [--ext pdf] [--under <dir>] [--limit 5]`
  - `nova sysindex open "<name>" [--kind app|file|folder]` (opens the best match and remembers it)
  - `nova sysindex dupes "<folder>" [--min-size 1MB]` (duplicate report, never deletes)
  - `nova sysindex reveal "<path>"` · `used "<path>"` · `top --kind app` · `stats` · `index`
  - Output is one `kind<TAB>path` per line. Exit code 1 means not found; fall back to the recipes in AGENTS.md.
- Clicking inside apps: desktop apps via `nova ui ...` (AT-SPI accessibility tree plus Nova's GNOME Shell extension), websites via `nova web ...` (the Nova Chrome extension: the user's own Chrome, profile "Default", logged in; Playwright MCP only when `web status` says not connected), repeatable tasks via `nova macro run "<phrase>"`. Never click by pixel coordinates. There is no xdotool: on Wayland, keys and window moves go through `nova ui`.
- Never use `sudo`: nothing can type a password into it here. Administrator tasks go through Nova's root helper, which shows GNOME's password dialog: `nova linux root <action> [args]` (actions: `nova linux root`), or the `[[SYSTEM: ...]]` marker from a voice turn.
- Never delete, move or overwrite user files without explicit confirmation. Use the Trash (`gio trash`), not `rm`.
- Building toward the Jarvis vision: `docs/jarvis_roadmap.md` is the plan (work packages in order, each with files, tests and done checks; one package per session), and `docs/decisions.md` records why each past change was made. Add a decision entry with every behaviour change.
- Creating written documents (articles, reports, blogs, Word docs): follow the formatting and diagram placement rules in section 11 and `docs/document_standards.md`. Always introduce visuals in text, format captions with takeaways, and pace diagrams every 300-500 words.
<!-- quickref:end -->

## 1. Decision order for "find / open / where is"

1. **Index**: `nova sysindex find` or `nova sysindex open`. Covers the installed apps (the GNOME app grid, snaps and flatpaks included), Desktop, Documents, Downloads, Pictures, Music, Videos and `~/DATA`.
2. **Known location**: if the user named a folder, search only that folder with a bounded command (section 3).
3. **Widen one level at a time**: Downloads, then `~/DATA`, then the rest of home. Never `/` unless the user asks.
4. If a lookup fails twice, stop and ask the user for a hint. Don't loop through variations.

After opening something by any other route, run `nova sysindex used "<path>"` so its ranking learns.

## 2. Opening things

| Target | Command |
|---|---|
| App by name | `nova sysindex open "spotify" --kind app` |
| App not in index | `ls /usr/share/applications ~/.local/share/applications /var/lib/snapd/desktop/applications \| grep -i spot`, then `gtk-launch spotify_spotify` |
| Executable on PATH | `command -v code`, then `setsid code >/dev/null 2>&1 &` |
| File (default app) | `xdg-open "/path/file.pdf"` |
| Folder | `xdg-open "/path/folder"` |
| Select a file in Files | `nova sysindex reveal "/path/file.txt"` |
| Settings page | `gnome-control-center display` (or `bluetooth`, `sound`, `wifi`, `network`, `power`, `apps`) |
| URL (the user's Chrome profile) | `google-chrome --profile-directory=Default "https://example.com"` (never a blank profile; `Profile 1` is someone else's) |
| Project in VS Code | `code "/path/project"` |

## 3. Finding files and folders (when the index misses)

```bash
# By name in one folder tree (case-insensitive), skipping dependency folders
find ~/Downloads -iname '*invoice*' -not -path '*/node_modules/*' -not -path '*/.git/*' 2>/dev/null | head -20

# ripgrep can list files by name too, respecting .gitignore: fastest in big trees
rg --files ~/DATA/Projects 2>/dev/null | rg -i 'invoice.*\.pdf$' | head -20

# Folders, depth-limited
find ~/DATA -maxdepth 4 -type d -iname '*python*' -not -path '*/node_modules/*' -not -path '*/.venv/*' 2>/dev/null | head -20

# Recently changed (swap -t for -S to sort by size)
ls -lt ~/Downloads | head -11
```

Searching inside files:
- Claude Code: use the built-in Grep and Glob tools, not shell grep.
- Shell: `rg -n 'def main' ~/proj/src -g '*.py' | head -20`
- Git repos: `git grep -n "pattern" -- '*.py' | head -20` is fast and respects .gitignore.

## 4. Duplicate files

1. `nova sysindex dupes ~/Downloads --min-size 100KB`. It groups by size, compares the first and last 64 KB, then hashes (BLAKE2b, cached in SQLite), so repeat runs are nearly instant. Don't hand-roll a duplicate scan.
2. Report first. Delete only the copies the user confirms, and send them to the Trash: `gio trash -- "<path>"`.

## 5. Other common system questions

| Question | Command |
|---|---|
| Laptop health (battery, CPU, memory, busiest programs) | ask Nova ("why is my laptop slow"), or `nova` tool `system_status` |
| Known folder path | `xdg-user-dir DESKTOP` (also `DOCUMENTS`, `DOWNLOAD`, `PICTURES`, `MUSIC`, `VIDEOS`) |
| Folder size | `du -sh "<dir>"` |
| What's on a port | `ss -ltnp \| grep :8000` |
| Stop a process | `kill <pid>` (ask before killing anything you didn't start) |
| Wi-Fi / network | `nmcli -t -f NAME,TYPE,DEVICE connection show --active` |
| Volume | `wpctl get-volume @DEFAULT_AUDIO_SINK@` · `wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%+` |
| Install an app | ask first, then `nova linux root apt-install <name>` or `nova linux root snap-install <name>` |
| A service's log | `journalctl --user -u nova.service -n 50` (user services); system ones: `nova linux root journal <unit> 80` |

## 6. Clicking buttons in apps and web pages

1. **Existing automation?** `nova macro list`, then `nova macro run "<phrase>"`. Steps live in `automations/*.toml` (format: `automations/README.md`).
2. **Websites:** `nova web` first (docs/extension.md): `web open <url>` prints a numbered element map, then `web click 7`, `web fill 3 "text"`, `web form 1=Ada 2=a@b.c 4=India --submit 9`, `web find "price"`. Each action prints only what changed, so never re-read the whole page to check. `web read` only when you need the text. It is the user's own Chrome with real logins, so ask before anything that pays, sends or submits. If `web status` says not connected, use the Playwright MCP tools. Don't write Selenium or Playwright scripts for one-off tasks.
3. **Desktop apps** (Calculator, Spotify, Files, Settings, the Claude app): the accessibility tree (AT-SPI) by control name.
   - `nova ui controls "<window title>" --filter <word>` prints `Type<TAB>Name<TAB>AutomationId`
   - `nova ui click "<window>" "<Name>"` (or `--auto-id <id>`) · `ui type "<window>" "<text>" [--into "<field>"]` · `ui keys "<window>" "^l"` · `ui read "<window>" --auto-id <id>`
   - `"exe:spotify"` as the window matches by program (`claude` matches `claude-desktop`).
   - List once with `--filter`, then act by exact name. No pixel clicks or blind keystrokes.
   - Showing the user where something is: `nova ui point "share screen"` rings it on the real screen (the window in front, web page or app) and prints where it is; `--click` also presses it (refused for anything that sends, pays or deletes); `--list` shows what's there.
   - Chromium and Electron apps (Chrome, VS Code, Claude, Spotify) publish controls only if they started after accessibility was turned on; an empty list means the app needs a restart, not a different approach.
4. **Word documents:** write the content as Markdown to a .md file, then `nova word write --file x.md --title "..."` (python-docx: real Word styles, saved to Documents, opened in LibreOffice Writer). Never type an article through an app's UI.
5. **When an approach fails, take the next one, never the same command again.** `ladders.toml` (docs/ladders.md) gives the order per kind of request (click, open, close, find a file, fill a form, mail, message, research, plan, write, app control); a matching request arrives with its ladder, and with what worked last time on that site or app. `web click` already escalates by itself (real mouse click, app link, the desktop's accessibility tree), so a click it reports as unchanged needs a different element, not a retry.
6. **Repeated task:** save it as `automations/<name>.toml` so it runs next time without a model. This is now mostly automatic -- see section 12: once a kind of request repeats enough, or the user says "remember that", you'll be asked to do this yourself.
7. Ask before anything that buys, sends messages or submits forms for the user.

## 7. Token-saving rules

- **Cap every listing.** Use `| head -N`, `--limit N`, `rg -m N`. Ask for names only (`rg --files`, `ls -1`), not full tables.
- **Scope before recursing.** Narrow the folder and add `-maxdepth`, `-type f` or `-type d`, and a name pattern. `2>/dev/null` hides permission noise.
- **Don't re-run to re-read.** Store results in a variable (`r=$(...)`) in the same command, or write them to a file and read that.
- **One attempt per approach.** If a command errors, read the message and fix the cause. Don't retry it unchanged.
- **Check a tool exists** (`command -v x`) before relying on it.
- **Don't read what you don't need.** Check file size first, never print binaries, and use `head` / `tail -n` for logs.
- **Batch independent reads** into one command instead of many round trips.

## 8. Shell pitfalls on this machine

- `python` doesn't exist; `python3` is the system one, without Nova's packages. Use `nova ...` or `.venv/bin/python`.
- Quote paths with spaces (`~/DATA/Projects/Own-Products/form-filling ai`). `~` doesn't expand inside quotes: write `"$HOME/..."`.
- A GUI app started from a command dies with it unless detached: `setsid <app> >/dev/null 2>&1 &`.
- Wayland: no program may read another window, the clipboard or the screen, or send keys. `xdotool`, `wmctrl`, `xclip` and screenshot tools won't work; Nova's `nova ui` and its GNOME Shell extension do.
- Files copied from Windows may have CRLF endings; a script with them fails with `^M` errors (`sed -i 's/\r$//' file`).

## 9. Safety

- Ask before deleting, moving, renaming or bulk-editing user files, before killing processes you didn't start, and before installing software.
- Never use `sudo`, never edit `/etc`, `/usr` or system services by hand; administrator work goes through `nova linux root` (named, validated actions behind GNOME's password dialog, audited).
- Don't open or upload files containing secrets (`.env`, key files, password exports, `data/nova_token`). Mention them without printing their contents.
- Nova's permissions (`nova permissions`) say what it may do; never change one unless the user asked in this turn.

## 10. Working on this repository

Python 3.11 voice assistant. Entry point `main.py`, settings in `config.toml` → `assistant/config.py`.

| Area | Where (under `assistant/`) |
|---|---|
| Event bus, UI state (versioned slices, patched to the canvas) | `events.py`, `state.py` |
| Mic, speech-to-text, TTS, noise gate | `audio/` (`gate.py` drops garbage transcripts) |
| Instant commands (regex) | `intents.py`, handled in `controller.py` (`_intent_<name>`) |
| Agents: live `claude -p`, `agy -p`, Groq + OpenRouter (`chat_api.py` + `tools.py`); Claude and Antigravity stand in for each other, no check first: a turn that comes back without an answer goes to the other (`failover.py`) | `agents/` |
| Task pool (parallel tasks, errand/big-job triage), plan DAG, live graph (per-task lanes) | `agent_runner.py`, `triage.py`, `planning/` |
| Raw per-turn agent logs, restart persistence | `sessions.py`, `store.py` |
| Live activity: what is running and what ran last, one answer for the voice, the `nova_status` tool, the canvas and the phone | `watcher.py`; the `live` state slice (not `activity`, which is the append-only log feed) |
| Work history: timed sessions (idle close, never mid-task), search, recap (docs/history.md) | `history/`; screen `canvas/src/History.jsx` |
| User profile: schema, visibility per agent, prompt context, speech hints (docs/personalization.md) | `profile/`; editor `canvas/src/Profile.jsx` |
| Briefing panel: the on-ask weather/markets/headlines cache (`data/ambient.json`) | `ambient/service.py`; headlines alone are instant and agent-free via `ambient/news.py` ("news briefing") |
| Today: date, MSN weather, markets, Indian/finance news, holidays and iCal calendars, fetched without an agent turn; one context line on every agent turn; the generated greeting on open (docs/today.md) | `today/` (`sources.py`, `ical.py`, `service.py`, `greeting.py`) |
| AfterThought, the proactive memory: opted-in apps' titles, accessible text and clipboard, chunked, secret-stripped, embedded locally (MiniLM), 7-day short-term + nightly consolidation into a long-term KB; suggests a past memory when the current window connects, never the window in front, boilerplate, a copy or Nova's own words (tray, Memory screen; spoken at most 3 a day); back on a project after a break, asks about the next step from the last Claude Code session there (`resume.py`, a Groq briefing, yes runs the request). From a shell: `python main.py memory search "..."` · `memory remember "..."` · `memory status` (docs/afterthought.md) | `afterthought/` (`capture.py`, `privacy.py`, `chunker.py`, `embed.py`, `store.py`, `rank.py`, `consolidate.py`, `service.py`, `resume.py`); screen `canvas/src/Memory.jsx`; tools `recall_memory` / `remember_note` |
| Acting first: the project directory (`data/projects.json`; active = opened or altered in 7 days), the checked daily brief, long-term goals worked on by a free model with no shell, questions graded by severity (docs/proactive.md). `nova proactive projects\|brief\|goals\|add\|step\|connect-notion` | `proactive/` (`directory.py`, `sources.py`, `notion.py`, `brief.py`, `objectives.py`, `severity.py`, `worker.py`, `service.py`); tools `active_projects` / `take_on_goal` / `read_notes` |
| Social apps (Reddit, LinkedIn, X, Facebook, Instagram...): read for the brief and posted to after a yes, through the owner's own Chrome and never another browser (docs/social.md). `nova social [check\|new <app>]` | `social/` (`platforms.py`, `post.py`, `service.py`); tools `social_news` / `draft_post`; switches on `canvas/src/spaces/Connections.jsx` |
| Schedule and proactive reminders (60/30/15 min, spoken + tray + phone, never held back), evening offer to plan an empty tomorrow. From a shell: `python main.py schedule add "Standup" --at "tomorrow 10am"` · `schedule list tomorrow` · `schedule remove <id>` | `schedule/` (`service.py`, `store.py`, `when.py`); tools `schedule_add` / `schedule_list` / `schedule_remove` |
| Standing goals: the queue Nova acts on unprompted, quiet hours, one-at-a-time firing (docs/standing_agent.md) | `goals/` (`store.py`, `service.py`) |
| Capture and edit: screen recording (ffmpeg gdigrab), phone camera, local cut/caption/reframe | `capture/` (`screen.py`, `phone.py`, `edit.py`, `inbox.py`) |
| Publishing: GitHub (gh CLI), LinkedIn, Instagram, YouTube (explainer videos made by Claude in the Remotion studio (`[video] folder`; not on this Linux machine yet), uploaded through YouTube Studio in Chrome), and the approval gate in front of all of them (docs/publishing.md) | `publish/` (`gate.py` stages and sends, `service.py` wires the arms); unposted projects -> LinkedIn drafts: `showcase.py` + `projects.py` + `ledger.py`, sign-in `linkedin_auth.py`, CLI `python main.py linkedin scan\|draft\|auth` |
| Voice drift check: fixed probes scored against the character, `python main.py voice-check` | `persona/drift.py`, `persona/__main__.py` |
| Journal: one entry per finished day, written from history + awareness, fed back as continuity (docs/journal.md) | `journal/` (`writer.py` builds the facts, `service.py` writes and serves `context()`) |
| Activity awareness: window-title probe, folding into sessions, retention, questions | `awareness/` (`collector.py`, `collapse.py`, `store.py`); screen `canvas/src/Awareness.jsx` |
| Phone control: torch, battery, open, notify, calls and SMS (both confirmed first) over Tailscale (phone/README.md) | `phone/bridge.py`; the listener is `phone/nova_bridge.py`, run on the phone; automations reach it with `do = "phone"`; reading contacts/SMS/call log is gated by the Phone section of the profile |
| Web reach for the chat models: keyless search and a page reader, so a lookup never needs Claude | `agents/web.py`; tools `web_search` / `read_page` in `agents/tools.py` |
| NVIDIA brain (Nemotron, `NVIDIA_API_KEY`): no step cap, the stall watch stops a loop after 3 rounds with no progress and says why; Groq takes the turn if NVIDIA is down | `agents/chat_api.py` (`NvidiaAgent`), `agents/stall.py`; `[agents.nvidia]` |
| Research reports as fixed, checked steps: plan, gather (web + local files), notes with verbatim quotes checked against the source, draft from verified facts, document standard, fact check (numbers by code, claims by a judge, one correction pass, the rest marked *(unverified)*), save with a Fact check appendix; trace per run in `data/research/` | `research/` (`pipeline.py`, `grounding.py`); tool `research_report`; `automation/report.py` (`write_report`, `check`, `STANDARD`); `automation/documents.py` (`read_file`'s guarded reader); `[research]` |
| Agent skills: the same `SKILL.md` folders Claude Code reads, indexed by name and loaded on demand (`[skills]` paths) | `agents/skills.py`; tools `list_skills` / `read_skill`; `suggest()` names the fitting skill because models won't notice one themselves |
| Recipes: how a job went when it went well, fed back on the next similar request (docs/recipes.md) | `recipes/` (`store.py`, `service.py`); recorded in `controller.on_agent_finished`, injected in `controller.dispatch` |
| Terminal driver: an online brain (NVIDIA/Groq/OpenRouter) works through one bash session, each command checked (run / ask / refuse), TOML edits that keep comments, a transcript per task; `nova driver "<task>"`. Inside Nova the brains call `run_command` (`hand.py`); a run that worked becomes `automations/pending/<type>.toml` with `do = "command"` steps, written from the commands themselves (docs/driver.md) | `driver/` (`session.py`, `policy.py`, `tools.py`, `tomledit.py`, `loop.py`, `hand.py`, `promote.py`, `summary.py`: a command said as one line); `[driver]` |
| What is spoken: commands, paths, links and raw output never read aloud; questions in one breath | `speakable.py` (`for_the_ear`, applied in `controller.spoken_reply`), `clarify/question.py` (`said`, `one_breath`) |
| Keys and passwords: recognised in anything heard or typed, blanked before the transcript, history or any brain; offered a place in `.env`; brains may not ask for one, and ask at most two questions a job | `secrets_guard.py`; `controller._on_secret`; `agents/tools.py ask_user` |
| What Nova made or opened lately (tools, terminal clones, reports), so "open it" and "the one you just made" resolve, and `open_item` finds unindexed folders | `agents/items.py` |
| Local index (SQLite, per-kind frecency, corrections, command chips) | `system/` (`ranking.py`, `commands.py`) |
| UI automation + TOML automations; a mood ("play something refreshing") becomes one real song before a player automation runs | `automation/` (`desktop.py`, `browser.py`, `macros.py`, `mood.py`); files in `automations/`; one-shot Groq questions `groq_once.py` |
| Background watching of jobs handed to other apps (Antigravity IDE, Claude app): WinEvent hooks + folder changes, a look only when events settle, spoken when done / waiting for you / overdue; shown in the live view | `automation/watch.py`; the `watch` automation step; `Watcher.start_external` |
| Voice recognition, phase 1: only the owner's voice is heard once enrolled ("learn my voice"); WeSpeaker ONNX voiceprint computed beside Whisper; scores logged for phase 2 (docs/voice_id.md) | `audio/voiceid.py`; hooks in `audio/microphone.py`; `[voice_id]` settings |
| Talk modes: "let's chat" / "let's brainstorm about X"; no wake word between turns, speech never becomes an action, free model with no tools, delivery tags for the voice, brainstorm recaps saved (docs/conversation.md) | `conversation.py`; `controller._converse` / `_start_talk`; `ChatAgent.talk`; state slice `talk` |
| Fallback ladders: the order to try things in per kind of request, injected at dispatch, learned per site/app (docs/ladders.md) | `ladders.py`, `ladders.toml` at the repo root, memory `data/ladders.json`; the click fallback is `finish_click` in `automation/extension.py` |
| Usage analytics: tokens spent per brain (providers' own counts, Claude list price), savings estimated from this machine's Claude turns, where to save next (docs/usage.md) | `usage/` (`ledger.py`, `backfill.py`, `report.py`); `python main.py usage`; screen `canvas/src/Usage.jsx`. Claude's `total_cost_usd` is a per-process running total: use the per-turn `cost_usd` claude_cli reports |
| Chrome extension: drives the user's own Chrome, numbered element maps + diffs, `main.py web` (docs/extension.md) | `extension/` (MV3: `content.js`, `background.js`); `automation/extension.py` (`BRIDGE`, `ExtensionBrowser`, `active_browser`); `/ext` in `ui/server.py` |
| Canvas server / frontend | `ui/server.py`; React source in `canvas/` (`npm run build`) |
| Reaching Nova from a phone: shared-secret token on every request, bind address, Tailscale (docs/phone.md) | `ui/auth.py`; `[ui] host` / `require_token` / `token_file` |
| Pointing on screen: "how do I present my screen?" rings the button over the real app (GNOME Shell top layer), "do it" presses it; Chrome extension boxes for pages, AT-SPI for apps; `nova ui point` | `pointing.py`, `controller_pointing.py`; drawing is `Point`/`Unpoint` in the GNOME Shell extension |
| Window, tray, hotkey; widgets mode (floating orb, task panel, mini monitor: dragged and resized through GNOME, places kept in `data/widgets.json`) | `ui/shell.py`, `ui/widget_layout.py`, `ui/win32.py` (Windows); views `canvas/src/widgets/` |
| Linux desktop layer: AT-SPI, Nova's GNOME Shell extension client, PipeWire audio, Piper voice, MPRIS, tray (StatusNotifierItem), GNOME shortcuts, inotify, system health, notifications, setup (docs/linux.md) | `linux/`; the extension itself is `gnome-shell/nova-shell@kaiketsu.tech/` (GNOME 50 JS, reload by logging out) |
| Permissions: what Nova may do here, checked at the point of use; `nova permissions` | `permissions.py`; no tool may change one |
| Root: named actions through pkexec + polkit, audited; `[[SYSTEM: ...]]` markers confirmed in `controller._ask_system` | `linux/root.py` (client, installer), `linux/root_helper.py` (installed root-owned to /usr/local/libexec) |
| Paths, packaging, autostart | `paths.py`, `autostart.py`, `packaging/` |

Nova is the assistant; the models it thinks with are parts. On screen and out loud it speaks as "I" or "Nova" and never names the model doing the work. Names appear only where they are the fact needed: Connections, the per-model table in Usage, who may see a profile section, and an honest answer to "what are you built on".
Conventions: small modules with one responsibility each; modules talk through `EventBus` topics, never through each other's UI; type hints; no new dependencies without a reason.
Never add Anthropic API calls: the user has no API billing. Claude work goes through the `claude` CLI session; the other brains are Groq and OpenRouter (free models, keys in `.env`, never in `config.toml`).
Speech is local (SAPI) on purpose: free cloud voices rate-limit mid-reply. Don't reintroduce a cloud TTS.
Adding a voice command: add a rule to `_RULES` in `intents.py` (specific patterns before general ones), then add `_intent_<name>` to `controller.py`, or add it to `LOCAL_INTENTS` with a handler in `system/voice.py`.
Canvas changes: edit `canvas/src/`, then `npm run build` in `canvas/`.
The canvas follows one design direction, "Survey Sheet" (chosen 2026-12-19; contract in `.impeccable/surfaces/canvas-src-app-jsx.md`, system in `DESIGN.md`): sage paper `#f2f5ee`, deep green ink `#24382f`, shell `#2f4a3e`, frames `#6d8a7d`, clay-brown contours, one spot clay `#e6ab8c` for the next action and live state (never text on paper; `--focus` `#a8573a` for outlines). Alegreya Sans and Hind, self-hosted in `canvas/public/fonts`; 1–1.5px rules, 3px corners, no shadows, no capitals for labels. The side menu is `spaces/Rail.jsx`; Now is `spaces/Now.jsx` with the project map (`Projects.jsx`, traced by `relief.js` from `/api/projects`; hours from `proactive/directory.py`, which counts every program a project is in front in, spotted by `proactive/presence.py`). Keys 1–4 open Now, Work, Studio, You; F1–F3 press the first three Needs-you actions. Tokens and parts live in `canvas/src/survey.css` (it re-points the old `styles.css` tokens). The over-any-app overlay is `spaces/Overlay.jsx` (Ctrl+Alt+H, `assistant/screen_context.py`). Nova's orb is driven by the real status slice (idle/listening/transcribing/thinking/speaking, plus working from `agent_running`) — never a decorative loop.
New UI state: add a slice in `AppState.__init__` and set it in `_on_event`; the server sends only changed slices (and only new rows for `LIST_LIMITS` lists), so never rebuild or resend the whole snapshot.
Personal details belong in the profile (`data/profile.json`, git-ignored), never in `config.toml`, AGENTS.md or code; respect each section's visibility (free cloud models only see "all").
Speech must start with the wake word (`[assistant] wake_word`); typed input never needs it. Record a command for the quick actions only after it succeeded.
Bus events for agent work carry `task=<id>`; the graph keeps one lane per task, so anything new that reports agent progress must pass the task id through or it will land in the wrong lane.
Checks: `python -m unittest discover -s tests`, `python -m compileall -q assistant`, and `python main.py --text --no-browser` for a manual run.

## 11. Document writing, diagramming and formatting standards

Full specification: `docs/document_standards.md`. When asked to produce articles, reports, whitepapers, blogs or Word documents:

1. **Structure by archetype:**
   - **Technical Articles:** Abstract/Hook -> Problem Statement -> System Architecture (block diagram) -> Component deep dive -> Data flow / sequence -> Trade-offs & performance -> Conclusion.
   - **Formal Reports:** Metadata block -> Executive Summary (callout) -> Scope & Methodology -> Numbered Findings with referenced figures -> Risk matrix -> Action plan.
   - **Blog Posts:** Hook -> TL;DR box -> Hero conceptual diagram (within first 2-3 paragraphs) -> Walkthrough with code -> Comparison table -> Actionable CTA.
   - **Executive Briefs:** Strategic challenge -> Solution -> 1 high-impact diagram / ROI table -> Decision roadmap.
2. **Diagram placement (The Golden Rules):**
   - **Proximity:** Always introduce the visual in the text immediately before it appears (`As shown in Figure 1 below, ...`). Never leave an orphaned diagram.
   - **Standalone comprehension:** A reader must understand the visual and its caption without reading the body text.
   - **Captions with takeaways:** Format as `Figure [N]: [Title] — [1-2 sentence takeaway]`. Never use a bare title.
   - **Visual rhythm:** Provide a visual cognitive break (diagram, table, or callout) every 300 to 500 words.
3. **Diagram types:**
   - Architecture / Flow: Mermaid `flowchart TD` or `flowchart LR`.
   - Protocols / Interactions: Mermaid `sequenceDiagram`.
   - State transitions: Mermaid `stateDiagram-v2`.
   - Data schemas: Mermaid `erDiagram`.
   - Comparisons: Formatted Markdown tables.
   - Terminal / CLI: Clean Unicode box-drawing characters (`┌─┐│└─┘`).
4. **Word Documents (`.docx`):**
   - Write content to `.md` first, then run `nova word write --file doc.md --title "..."`.
   - Embed diagrams using `![Figure N: Title — Caption](path/to/image.png)`. The Word engine embeds the picture inline and centers the caption below.

## 12. Automation promotion: write yourself out of the job

The goal over time is to spend pennies on tokens, not dollars: the default should shift from "ask Claude" to "run a saved automation" for anything general enough to repeat. Ask Claude directly only when there's no automation yet, the existing one just failed, or the request has genuinely changed.

- **Tag your own replies.** When a request is a general, repeatable *kind* of task (not one-off, not personal small talk), end your final reply with a hidden `[[TASK: task_type]]` line, e.g. `[[TASK: play_song]]` or `[[TASK: search_wikipedia]]`. Use a short snake_case name for the *shape* of the request, not its specific words. Leave the tag off anything you can't picture doing the same way again. This is instructed to you automatically on every voice turn (`assistant/agents/rules.py`); it's stripped before anything is spoken or shown, so it costs a few tokens and nothing else.
- **Nova tracks the tag, not you.** `assistant/automation/promotion.py` counts how often each `task_type` goes through you instead of an existing automation (`data/task_frequency.json`, `[promotion]` in `config.toml`). What happens next depends on how often and how expensive it's been:
  - **Frequent and general** (`auto_after` repeats, default 3): Nova asks you directly, in a background turn, to propose the steps as `automations/pending/<task_type>.toml` -- see section 6 and `automations/README.md` for the format. Base the steps on how you actually did it earlier in the same conversation. Write the file yourself; don't just describe it.
  - **Expensive but not frequent yet** (a turn used several tool calls or real cost, below the auto threshold): Nova asks the user once by voice before saving anything. Only write the automation if a fresh request comes back asking you to.
  - **The user says "remember that" / "teach yourself that" / "save that as an automation"**: write it immediately, regardless of count.
- **When a saved automation fails** a step for some case it didn't expect, Nova runs the request through you instead so the user still gets an answer, then fires a second background turn telling you what failed, where, and the fact that you just did the same request successfully. Open the automation file and patch the one thing that broke (a selector, a control name, a phrase pattern); keep the change minimal and don't break its other phrases.
- **A proposal is not live, and you never edit what is running.** Write to
  `automations/pending/<name>.toml`; `macros.py` globs `automations/*.toml` at the top
  level only, so nothing in `pending/` can fire until the user says "keep that
  automation". Never edit a file under `automations/` directly and never edit a source
  file from a promotion turn. `automation/review.py` checks a proposal before it is
  offered and refuses one that would misbehave, so writing something it rejects wastes
  the turn: no phrase built from a complaint ("you haven't told me proper news" fires
  exactly when the user says it went wrong), no phrase an instant intent already
  answers, no step that repeats the one before it unconditionally, no slot no phrase
  provides. All four are patches this loop actually produced and shipped unreviewed.
- **Never write an automation for a step you haven't actually verified once.** If you're not sure a selector or control name is right, do the request live first (Playwright tools / `main.py ui`), then write the file from what really worked -- a wrong automation is worse than none: it fails silently for the user until it's tried.
- This loop is how the assistant is meant to get cheaper and faster over its lifetime: the first time something is asked, it goes through you; by the fifth time, it shouldn't.

