# This machine: Windows

How to find, open and click things here, for any coding agent. The rules for the repository
itself are in [AGENTS.md](../AGENTS.md) (sections 10 to 12); this file is sections 1 to 9.
Nova gives the quick reference to every agent it starts (`assistant/agents/rules.py`).
Written on the Windows 11 laptop Nova started on, before the move to Linux; check a command before
relying on it. To build Nova here, read [README.md](README.md).

<!-- quickref:start -->
## Local quick reference (read before running any search or launch command)

- Machine: Windows 11. Shells: PowerShell 5.1 and Git Bash.
- `nova` in this file is Nova's own command: `nova-cli.exe` in a download, `.venv\Scripts\python main.py` in a checkout.
- Desktop and Documents are often redirected to OneDrive. Ask Windows, never guess `$HOME\Desktop`: `[Environment]::GetFolderPath('Desktop')`.
- Not installed: `rg`, `fd`, `es` (Everything), `fzf`. Don't try them.
- A SQLite index of apps, files and folders, ranked by how often and how recently they're used, answers in about 0.5 s. Use it first:
  - `nova sysindex find "<name>" [--kind app|file|folder] [--ext pdf] [--under <dir>] [--limit 5]`
  - `nova sysindex open "<name>" [--kind app|file|folder]` (opens the best match and remembers it)
  - `nova sysindex dupes "<folder>" [--min-size 1MB]` (duplicate report, never deletes)
  - `nova sysindex reveal "<path>"` · `used "<path>"` · `top --kind app` · `stats` · `index`
  - Output is one `kind<TAB>path` per line. Exit code 1 means not found; fall back to the recipes in windows/AGENTS.md.
- Clicking inside apps: desktop apps via `nova ui ...` (UI Automation), websites via `nova web ...` (the Nova Chrome extension, your real logged-in Chrome; Playwright MCP only when `web status` says not connected), repeatable tasks via `nova macro run "<phrase>"`. Never click by pixel coordinates.
- Never delete, move or overwrite user files without explicit confirmation. Use the Recycle Bin, not permanent delete.
- Creating written documents (articles, reports, blogs, Word docs): follow the formatting and diagram placement rules in AGENTS.md section 11 and `docs/document_standards.md`. Always introduce visuals in text, format captions with takeaways, and pace diagrams every 300-500 words.
<!-- quickref:end -->

## 1. Decision order for "find / open / where is"

1. **Index**: `nova sysindex find` or `nova sysindex open`. Covers Start Menu apps (including Store apps), Desktop, Documents, Downloads, Pictures, Music, Videos and OneDrive.
2. **Known location**: if the user named a folder, search only that folder with a bounded command (section 3).
3. **Widen one level at a time**: Downloads, then OneDrive, then other user folders. Never the whole drive unless the user asks.
4. If a lookup fails twice, stop and ask the user for a hint. Don't loop through variations.

After opening something by any other route, run `nova sysindex used "<path>"` so its ranking learns.

## 2. Opening things

| Target | Command |
|---|---|
| App by name | `nova sysindex open "spotify" --kind app` |
| App not in index | `Get-StartApps \| Where-Object Name -like '*spot*' \| Select-Object -First 5` then `explorer.exe "shell:AppsFolder\<AppID>"` |
| Executable on PATH | `where.exe code` then `Start-Process code` |
| File (default app) | `Start-Process "C:\path\file.pdf"` or `Invoke-Item "C:\path\file.pdf"` |
| Folder | `explorer.exe "C:\path\folder"` |
| Select a file in Explorer | `explorer.exe /select,"C:\path\file.txt"` (no space after the comma) |
| Settings page | `Start-Process ms-settings:display` (or `bluetooth`, `sound`, `network-wifi`, `windowsupdate`, `startupapps`) |
| URL | `Start-Process "https://example.com"` |
| Project in VS Code | `code "C:\path\project"` |

Don't search `Program Files` for .exe files. `Get-StartApps` already knows every installed app.

## 3. Finding files and folders (when the index misses)

PowerShell 5.1, fastest first:

```powershell
# By name in one folder tree. -Filter runs in the file system provider: much faster than -Include or Where-Object.
Get-ChildItem -Path "$HOME\Downloads" -Recurse -File -Filter '*invoice*' -ErrorAction SilentlyContinue |
  Select-Object -First 20 -ExpandProperty FullName

# Fastest raw name listing for big trees (cmd's dir, names only)
cmd /c 'dir /s /b /a-d "$env:OneDrive\*invoice*.pdf" 2>nul' | Select-Object -First 20

# Folders, depth-limited, without dependency noise
Get-ChildItem -Path "$env:OneDrive" -Recurse -Directory -Depth 4 -Filter '*python*' -ErrorAction SilentlyContinue |
  Where-Object FullName -notmatch '\\(node_modules|\.git|\.venv|__pycache__)\\' |
  Select-Object -First 20 -ExpandProperty FullName

# Recently changed / largest files (swap the Sort-Object key)
Get-ChildItem "$HOME\Downloads" -File | Sort-Object LastWriteTime -Descending | Select-Object -First 10 Name, LastWriteTime
```

Git Bash equivalent: `find ~/Downloads -iname '*invoice*' -not -path '*/node_modules/*' 2>/dev/null | head -20`

Searching inside files:
- Claude Code: use the built-in Grep and Glob tools, not shell grep.
- PowerShell: `Select-String -Path "C:\proj\src\*.py" -Pattern 'def main' -List | Select-Object -First 20 Path, LineNumber`
- Git repos: `git grep -n "pattern" -- '*.py' | head -20` is fast and respects .gitignore.

## 4. Duplicate files

1. `nova sysindex dupes "$HOME\Downloads" --min-size 100KB`. It groups by size, compares the first and last 64 KB, then hashes (BLAKE2b, cached in SQLite), so repeat runs are nearly instant. Don't hand-roll a duplicate scan.
2. Report first. Delete only the copies the user confirms, and send them to the Recycle Bin:
```powershell
Add-Type -AssemblyName Microsoft.VisualBasic
[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile("<path>", 'OnlyErrorDialogs', 'SendToRecycleBin')
```

## 5. Other common system questions

| Question | Command |
|---|---|
| Known folder path | `[Environment]::GetFolderPath('Desktop')` (also `MyDocuments`, `MyPictures`, `MyMusic`, `MyVideos`) |
| Folder size | `"{0:N1} MB" -f ((Get-ChildItem "<dir>" -Recurse -File -EA SilentlyContinue \| Measure-Object Length -Sum).Sum / 1MB)` |
| What's on a port | `Get-NetTCPConnection -LocalPort 8000 -State Listen \| Select-Object OwningProcess` then `Get-Process -Id <pid>` |
| Stop a process | `Stop-Process -Id <pid>` (ask before killing anything you didn't start) |
| Install an app | `winget search <name>` (ask first), then `nova root winget-install <Id>`: Windows' own prompt asks |
| Other administrator tasks | `nova root` lists them: services, the firewall, the event log, sfc |

## 6. Clicking buttons in apps and web pages

1. **Existing automation?** `nova macro list`, then `macro run "<phrase>"`. Steps live in `automations/*.toml` (format: `automations/README.md`).
2. **Websites:** `nova web` first (docs/extension.md): `web open <url>` prints a numbered element map, then `web click 7`, `web fill 3 "text"`, `web form 1=Ada 2=a@b.c 4=India --submit 9`, `web find "price"`. Each action prints only what changed, so never re-read the whole page to check. `web read` only when you need the text. It is the user's own Chrome with real logins, so ask before anything that pays, sends or submits. If `web status` says not connected, use the Playwright MCP tools. Don't write Selenium or Playwright scripts for one-off tasks.
3. **Desktop apps** (Calculator, Spotify, Notepad, Settings): UI Automation by control name.
   - `nova ui controls "<window title>" --filter <word>` prints `Type<TAB>Name<TAB>AutomationId`
   - `nova ui click "<window>" "<Name>"` (or `--auto-id <id>`) · `ui type "<window>" "<text>" [--into "<field>"]` · `ui keys "<window>" "^l"` · `ui read "<window>" --auto-id <id>`
   - List once with `--filter`, then act by exact name. No pixel clicks or blind keystrokes.
4. **Word documents:** write the content as Markdown to a .md file, then `nova word write --file x.md --title "..."` (Word's COM API: opens the doc in Word, saves to Documents). Never type an article through Word's UI.
5. **When an approach fails, take the next one, never the same command again.** `windows/ladders.toml` (docs/ladders.md) gives the order per kind of request (click, open, close, find a file, fill a form, mail, message, research, plan, write, app control); a matching request arrives with its ladder, and with what worked last time on that site or app. `web click` already escalates by itself (real mouse click, app link through Windows, Windows accessibility), so a click it reports as unchanged needs a different element, not a retry.
6. **Repeated task:** save it as `automations/<name>.toml` so it runs next time without a model. This is now mostly automatic -- see AGENTS.md section 12: once a kind of request repeats enough, or the user says "remember that", you'll be asked to do this yourself.
7. Ask before anything that buys, sends messages or submits forms for the user.

## 7. Token-saving rules

- **Cap every listing.** Use `Select-Object -First N`, `| head -N`, `--limit N`, or `-List` on Select-String. Ask for names only (`-ExpandProperty FullName`, `dir /b`), not full tables.
- **Scope before recursing.** Narrow the folder and add `-Depth`, `-File` or `-Directory`, and `-Filter`. `-ErrorAction SilentlyContinue` hides access-denied noise.
- **Don't re-run to re-read.** Store results in a variable (`$r = ...`) in the same command, or write them to a file and read that.
- **One attempt per approach.** If a command errors, read the message and fix the cause. Don't retry it unchanged, and don't cycle through shells.
- **Check a tool exists** (`where.exe x`) before relying on it.
- **Don't read what you don't need.** Check file size first, never print binaries, and use `-TotalCount` or `-Tail` for logs.
- **Batch independent reads** into one command instead of many round trips.

## 8. Shell pitfalls on this machine

- Claude Code's Bash tool runs Git Bash and its PowerShell tool runs Windows PowerShell 5.1. Pick one per command and use that shell's path style.
- PowerShell 5.1 has no `&&`, `||`, ternary or `??`. Chain with `A; if ($?) { B }`.
- Quote paths with spaces. PowerShell uses `C:\...`, Git Bash uses `/c/...`. Don't mix them in one command.
- In PowerShell, `curl` and `wget` are aliases for Invoke-WebRequest. Use `curl.exe` for real curl.
- Native tools called from PowerShell 5.1 can mangle embedded double quotes in arguments. Pass JSON through a file or call from Python.
- `Set-Content` defaults to ANSI. Use `-Encoding utf8` when writing files other tools will read.
- `explorer.exe` returns exit code 1 even on success. That's normal.

## 9. Safety

- Ask before deleting, moving, renaming or bulk-editing user files, before killing processes you didn't start, and before installing software.
- Never modify `C:\Windows`, `C:\Program Files*` or registry keys unless explicitly asked.
- Don't open or upload files containing secrets (`.env`, key files, password exports). Mention them without printing their contents.
- Never start anything as administrator yourself (no `Start-Process -Verb RunAs`, no `runas`, no `sudo`). Administrator tasks go through `nova root <action> [args]`, named and checked actions that show Windows' UAC prompt and are audited, or the `[[SYSTEM: ...]]` marker from a voice turn.
- Nova's permissions (`nova permissions`) say what it may do; never change one unless the user asked in this turn.
