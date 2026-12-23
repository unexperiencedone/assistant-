# This machine: Linux

How to find, open and click things here, for any coding agent. The rules for the repository
itself are in [AGENTS.md](../AGENTS.md) (sections 10 to 12); this file is sections 1 to 9.
Nova gives the quick reference to every agent it starts (`assistant/agents/rules.py`).
The machine moved from Windows 11 to Ubuntu on 2026-11-05; [NOTES.md](NOTES.md) records what changed and why.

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
  - Output is one `kind<TAB>path` per line. Exit code 1 means not found; fall back to the recipes in linux/AGENTS.md.
- Clicking inside apps: desktop apps via `nova ui ...` (AT-SPI accessibility tree plus Nova's GNOME Shell extension), websites via `nova web ...` (the Nova Chrome extension: the user's own Chrome, profile "Default", logged in; Playwright MCP only when `web status` says not connected), repeatable tasks via `nova macro run "<phrase>"`. Never click by pixel coordinates. There is no xdotool: on Wayland, keys and window moves go through `nova ui`.
- Never use `sudo`: nothing can type a password into it here. Administrator tasks go through Nova's root helper, which shows GNOME's password dialog: `nova linux root <action> [args]` (actions: `nova linux root`), or the `[[SYSTEM: ...]]` marker from a voice turn.
- Never delete, move or overwrite user files without explicit confirmation. Use the Trash (`gio trash`), not `rm`.
- Creating written documents (articles, reports, blogs, Word docs): follow the formatting and diagram placement rules in AGENTS.md section 11 and `docs/document_standards.md`. Always introduce visuals in text, format captions with takeaways, and pace diagrams every 300-500 words.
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
5. **When an approach fails, take the next one, never the same command again.** `linux/ladders.toml` (docs/ladders.md) gives the order per kind of request (click, open, close, find a file, fill a form, mail, message, research, plan, write, app control); a matching request arrives with its ladder, and with what worked last time on that site or app. `web click` already escalates by itself (real mouse click, app link, the desktop's accessibility tree), so a click it reports as unchanged needs a different element, not a retry.
6. **Repeated task:** save it as `automations/<name>.toml` so it runs next time without a model. This is now mostly automatic -- see AGENTS.md section 12: once a kind of request repeats enough, or the user says "remember that", you'll be asked to do this yourself.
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

- Claude Code's Bash tool runs bash. There is no PowerShell here, and `sudo` can't prompt for a password (section 9).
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
