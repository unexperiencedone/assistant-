# Automations

Each `.toml` file here is a scripted action Nova runs when you say one of its phrases. Automations run instantly, use no model, and light up step by step on the canvas; if a step fails, its box turns red and says why. Nova picks up new or edited files without restarting.

This folder holds the automations both systems share, and every one you keep yourself. Those that only make sense on one system are in `linux/automations/` and `windows/automations/`; Nova loads its own system's as well, and a file here with the same name wins.

This machine is Ubuntu (GNOME on Wayland) since 2026-11-05. Desktop apps are driven through the accessibility tree (AT-SPI) and Nova's GNOME Shell extension; web pages through the Nova extension in your own Chrome. The Windows notes this file used to carry are gone; `linux/NOTES.md` records the move.

Try one from a terminal:

```
nova macro list
nova macro run "calculator demo"
nova macro doctor                 # is each automation fit to run here?
nova macro doctor play_song --pending --live
```

## How an automation ends: verified, unverified, failed

An automation is not done because its last click went through. Every run ends in one of three states (`assistant/automation/outcome.py`):

- **verified**: a check step passed after the last step that changed something. Its `say` lines are spoken; they report what was seen.
- **unverified**: everything ran, but nothing looked afterwards. A `say` line would claim what nobody saw, so Nova says the plain version instead ("I pressed next, but I couldn't check that it worked"). The canvas and the log show it as unverified.
- **failed**: a step raised. The `fallback` automation runs, then an agent, which is told the steps already done, the values they produced, where it stopped, and what finished looks like (the `done` line).

Check steps: `wait_title` with `changed_from`, `wait_value`, `wait_window`, `expect_window`, `expect_media`, `browser_wait`, `media` with `expect`, `read` / `browser_read` that compares (`contains`) or saves what it read, and a `command` that compares (`contains`) or only reads and saves (`save_as`). A new automation without one is refused by the review before it is offered (`automation/review.py`).

## Top-level keys

| Key | Meaning |
|---|---|
| `name`, `description` | Shown on the canvas; `description`'s first sentence is how Nova asks "Did you mean: ...?" |
| `phrases` | What you say. `{slot}` captures words; a value made only of filler ("some", "it", "yourself") does not count |
| `ignore_words` | Dropped from every captured value ("play some music" -> "") |
| `fallback` | Another file (no `.toml`) that gets the same request when this one fails |
| `done` | What finished looks like, in words, for an agent that has to take over |
| `background` | Run without taking the screen: pages open in a new background tab, and the window that was in front is put back afterwards |
| `player` | The media player it plays on (`spotify`, or `chromium` for YouTube and YT Music in Chrome). Every other player that is playing is paused first, so two songs never play together |

When several automations match a sentence, the one whose phrase says most of it in its own words wins; file order decides only a tie.

## Desktop app steps (AT-SPI and the GNOME Shell extension)

| `do` | Fields | Notes |
|---|---|---|
| `open` | `app` (its name in the app index) or `target` (a path, URL, `app:<desktop id>` such as `app:org.gnome.Calculator.desktop`, or `settings:<panel>`) | Apps Nova starts get accessibility back on (`paths.child_env`) |
| `open` with `program` | `program`, `args` (a list; slots allowed) | Never through a shell, so a slot value is only ever one argument |
| `wait_window` | `title` | Waits until a matching window exists. A check |
| `expect_window` | `window`, `state` = `open`, `closed`, `focused` or `minimized` | A check |
| `focus` | `window` | Brings it to the front |
| `click` | `window`, `name` or `auto_id`, optional `control_type`, `index`, `exact` | `exact = true` stops "Play" matching "Play Album - Ed Sheeran" |
| `click_best` | `window`, `query`, optional `prefix`, `control_type`, `exclude` (regex), `fallback_first` | The first control whose name contains a word of `query` (close spellings count). `fallback_first` takes the first result when none matches: fine for song titles, a guess for moods |
| `type` | `window`, `text`, optional `into` (field name) | Typing into another app on Wayland goes through Nova's GNOME Shell extension |
| `keys` | `window` (optional), `keys` | `^` Ctrl, `%` Alt, `+` Shift, `{ENTER}`, `{TAB}`, `{ESC}`; parsed by `linux/nova_linux/keys.py` |
| `read` | `window`, `name` or `auto_id`, `save_as`, optional `contains` | A row with no text of its own reads its child labels (GNOME Calculator's history entry reads "5+3 = 8") |
| `wait_value` | `window`, `name`, `contains`, optional `reopen` | Waits until a control (a search box) shows `contains`. A check |
| `title` | `window`, `save_as` | Saves the title so a later `wait_title` can tell it changed |
| `wait_title` | `window`, `changed_from`, optional `ignore` (regex), `save_as` | The usual proof for a player: its title becomes what is playing |
| `minimize` | `window` | The compositor minimizes it; Wayland has no keystroke for that |
| `watch` | `job`, `window`, `working`, `done`, optional `needs_you`, `review`, `folder`, `max_minutes` | Hands a long job in another app to the background watch service (`automation/watch.py`) |
| `find` | `query`, optional `kind`, `save_as` | A file or folder from the local index, saved as `{save_as}` and `{save_as_name}` |

`window` is matched against the title: exact, then prefix, then substring, then regex. `window = "exe:spotify"` matches by program instead, for apps that retitle themselves.

To find control names, open the app and run:

```
nova ui controls "Calculator" --filter 5
```

It prints `Type<TAB>Name<TAB>AutomationId`. GNOME apps name buttons by what they show ("5", "+", "=") and give AT-SPI ids (`calc_5_button`); prefer `auto_id` when there is one. Chromium and Electron apps (Spotify, the Claude app, VS Code) publish controls only when started with `--force-renderer-accessibility`, which Nova adds when it launches them; an empty list means the app needs a restart, not a different approach.

## Media steps (MPRIS)

| `do` | Fields | Notes |
|---|---|---|
| `media` | `key` = `play_pause`, `play`, `pause`, `next`, `previous`, `stop`, `volume_up`, `volume_down`, `mute`; optional `player` (`spotify`, `chromium`), `expect` = `playing`, `paused`, `changed`, `toggled` | With `expect`, the player itself must report the change within `timeout` (3 s): the step checks itself |
| `expect_media` | `expect` = `started` (a new title is playing), `playing`, `paused`; optional `save_as` | Compared with the player as it was when the run began. A check |

Chrome shows one media session for all its tabs, the one that last had media, so `media` with `player = "chromium"` can reach a paused video in another tab; `expect_media` after a click is the safer proof. On the free tiers of YouTube and YT Music an advert can play first, and its title is what gets reported.

## Web steps (your own Chrome, through the Nova extension)

| `do` | Fields |
|---|---|
| `browser_goto` | `url`, optional `new_tab`, `background` (a new tab, Chrome not raised), `reuse_host` (your own tab for that site, YT Music's) |
| `browser_click` | one of `text`, `selector`, `role` + `name`, `label`, `placeholder`; `trusted = true` for a real mouse click (sound and video start only for one, and only in a tab that is showing) |
| `browser_fill` | a target as above, `value`, optional `press_enter` |
| `browser_press` | `key` (e.g. `Enter`, `Control+L`) |
| `browser_wait` | a target as above. A check |
| `browser_read` | a target as above, `save_as`, optional `contains` |

The pages open in your Chrome profile with your logins (`[browser] chrome_profile`). When the extension is not connected, Nova falls back to a Playwright browser of its own; `nova web status` says which. A background open never reuses an existing tab, so a paused lecture is never navigated away from.

## Terminal steps (from a driver run)

| `do` | Fields | Notes |
|---|---|---|
| `command` | `command`, optional `cwd`, `save_as`, `contains`, `timeout` (30 s) | One bash command, checked by the driver's policy (`linux/nova_linux/driver/policy.py`) with the values filled in. Anything it would ask about or refuse stops the step. Exit status other than 0 fails the step |

Written by Nova from a run that worked (`linux/nova_linux/driver/promote.py`, docs/driver.md).
A slot's value is passed as an environment variable, never pasted into the command, so
keep slots inside double quotes: `mkdir -p ~/Desktop/"{what}"`. A command that only
reads (`wpctl get-volume`, `nmcli … show`, `ls`) with `save_as` is a check; one that
changes something is an action and needs a check after it.

## Other steps

| `do` | Fields |
|---|---|
| `say` | `text` (spoken, may use saved values) |
| `wait` | `seconds` |

## Checking them: `nova macro doctor`

- `nova macro doctor` checks every file: steps the runner knows, slots a phrase provides, a check after the last action, the fallback exists, programs installed, keys that parse, no Windows paths, no `spotify:search:` links (Spotify's Linux client ignores them). Phrase-shape advice from the review ("nearly all placeholders") is shown as advice, not a problem.
- It also looks up the controls each step names, if the app is running now.
- `--live` runs each once with its first phrase and reports verified, unverified or failed. Anything that acts on the phone, or types a prompt or message into another app and presses Enter, is skipped and says so.
- `--pending` does the same for the proposals in `pending/`.

## Proposals: `pending/`

Nothing in `pending/` fires. A proposal (written by an agent, or by a promotion turn) waits there until you say "keep that automation", and the review refuses one that would misbehave. Each proposal says at the top what changed, why, and what was verified live and how. Never edit a live file here by hand from an agent session; propose instead.

## Automations vs asking a model

Use an automation for things you repeat and that always work the same way: it's instant and free. For one-off requests, just say it. Nova tags each agent turn with a hidden `[[TASK: type]]` marker, counts them by the command they stand for (`commands.toml` aliases, `data/task_frequency.json`), and once the same kind of request has gone through a model often enough, asks one in the background to propose the automation from what it actually did (AGENTS.md section 12). Say "remember that" right after a request to skip the wait.

## Driving the phone

`do = "phone"` runs one action on your phone through the Termux bridge (phone/README.md), with no model in the loop.

```toml
[[steps]]
do = "phone"
action = "torch_off"

[[steps]]
do = "phone"
action = "notify"
title = "Nova"
text = "Goodnight."
```

Every key other than `do`, `action`, `label`, `optional` and `timeout` is passed to the action. Actions: `battery`, `torch_on`, `torch_off`, `vibrate`, `notify`, `open`, `clipboard_get`, `clipboard_set`, `volume`, `location`, and the reading ones (`contacts`, `sms_list`, `call_log`, `notifications`) where your profile allows them.

**Not** `sms_send` or `call_dial`: an automation runs unattended, and those two have to be asked about first. The runner refuses them, and so does the phone.
