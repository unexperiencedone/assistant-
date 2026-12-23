# Nova on Linux (Ubuntu 26.04, GNOME 50, Wayland)

Nova moved from Windows 11 to Ubuntu on 2026-11-05. This is the record of what changed
and why. Since 2026-12-23 each system has its own folder at the top of the
repository (`linux/`, `windows/`) behind one switch, `assistant/host.py`; what works on which
is in [docs/platforms.md](../docs/platforms.md). Paths below such as `linux/shell.py` are in
`linux/nova_linux/`.

## The one fact behind most of this

Windows let any program ask almost anything: which window is in front, what was copied,
press a key in another app, put a window on a chosen screen, take a screenshot. **Wayland
refuses all of these to ordinary apps, on purpose.** On GNOME, only the compositor (GNOME
Shell) can do them. So Nova ships its own small GNOME Shell extension
(`linux/gnome-shell/nova-shell@kaiketsu.tech`) that does exactly those things and nothing else,
on the session bus as `org.kaiketsu.NovaShell`. `linux/nova_linux/shell.py` is its client.
Every call fails soft when the extension isn't loaded. A Wayland session loads a newly
installed extension only at login, so **log out and back in once**.

The extension was tested method by method in an isolated headless GNOME Shell (its own
private D-Bus session, nothing touching the real desktop): windows, focus, typing,
clipboard, placement, screenshots, screen recording and pushed focus events all work.

## What replaced what

| Windows | Linux | Why |
|:--|:--|:--|
| UI Automation (pywinauto) | AT-SPI (`linux/a11y.py`, `linux/desktop.py`), same API, roles mapped to UIA names | AT-SPI is Linux's accessibility tree; automations keep working unchanged |
| Foreground window (user32) | extension `Focused()`, pushed `FocusChanged` signal; AT-SPI "active" fallback | Wayland hides it; push means exact activity times and no 2 s polling |
| `GetLastInputInfo` | Mutter `IdleMonitor` over D-Bus | the compositor knows input |
| Clipboard (user32) | extension `St.Clipboard`, honours password-manager marks | Wayland only gives the clipboard to the focused app |
| `keybd_event` / `send_keys` | extension virtual keyboard; same pywinauto key syntax (`linux/keys.py`) | no other way to type into another app on Wayland |
| Media keys | MPRIS over D-Bus (`linux/media.py`), volume via `wpctl` | names the player and the track, better than a keypress |
| SAPI voice | **Fish stays the main voice**; Piper (`en_US-lessac-medium`, local neural) underneath it | Linux has no SAPI; espeak sounds like 1995; the "never silent" rule needs a local voice |
| PyAudio / PortAudio | `pw-record --raw` / `pw-play --raw` (`linux/audio.py`) | PortAudio isn't installed; PipeWire already is. The player is timed per line so the mic doesn't hear Nova's own tail |
| `Get-StartApps`, `shell:AppsFolder` | `.desktop` entries via Gio, stored as `app:<id>`; `settings:<panel>` for GNOME Settings | what the GNOME app grid shows, snaps and flatpaks included |
| `os.startfile`, Explorer `/select` | Gio / `xdg-open`, FileManager1 `ShowItems`; web pages go to Chrome `--profile-directory=Default` | your own Chrome profile, never a blank one |
| Recycle Bin | `gio trash` | same rule: never a permanent delete |
| `RegisterHotKey` | GNOME custom shortcuts that POST to `/api/toggle` and `/api/summon` (`linux/hotkeys.py`) | Wayland lets no app grab keys; GNOME runs the command without moving focus, so the overlay still reads the app you were in |
| pystray tray | StatusNotifierItem over D-Bus (`linux/tray.py`) | no AppIndicator typelib needed, and no second GTK loop |
| WebView2 window | pywebview GTK (WebKitGTK); placement via the extension | a Wayland window can't place or raise itself |
| ffmpeg `gdigrab` | GNOME's own recorder, started by the extension | no permission dialog; GNOME shows its red recording dot while it runs; no audio |
| WinEvent hooks, ReadDirectoryChangesW | a light AT-SPI poll; inotify (`linux/inotify.py`) | AT-SPI events need their own main loop; libatspi isn't thread-safe |
| Word COM | python-docx, opened in LibreOffice Writer | real Word styles, no Word needed |
| Task Scheduler autostart | systemd user service `nova.service` (restart on failure, 20 s delay), installed by `nova linux setup`; it starts in widgets mode when `[ui] mode = "widgets"`, else in the tray | same guarantees as the Windows task; `--tray` alone would have hidden the floating button and monitor at every login |
| AppUserModelID + Start Menu shortcut | Wayland app id `nova` + `~/.local/share/applications/nova.desktop` | the dock shows Nova, not "Python" |
| Named mutex | `flock` in `$XDG_RUNTIME_DIR` | the kernel releases it if Nova dies |

## New on Linux

- **Widgets mode** (`[ui] mode = "widgets"`, now the default here): no dashboard at
  start. A floating Nova button (60 px; click opens the task panel, right-click or M the
  monitor), a small transparent **task panel** that pops up beside the button wherever
  it is (what you asked, its steps, the answers, plus facts: today, this laptop, what's
  playing, what came in), and a **mini monitor** of what Nova is doing and with which
  tools and apps. Both are 300 px wide to start.
  - Moving: drag the button itself or a window's header, or focus it and use the arrow
    keys (Shift: bigger steps). Resizing: any edge, or the corner grip. Where each one
    settles, its size, and whether the monitor is hidden or folded are kept in
    `data/widgets.json` (`ui/widget_layout.py`), so a restart puts them back.
  - The monitor folds to a one-line strip (−/+) or hides (×). Bring it back with
    **Ctrl+Alt+M**, a right-click on the button, the tray menu, the panel's Monitor
    toggle, or by voice ("show the monitor"). The full canvas is still Ctrl+Alt+N.
  - Memory: every window is its own WebKit process holding a whole copy of the canvas
    (~200 MB), seen or not. Only what is on screen at start is built; the panel, the
    monitor and the Ctrl+Alt+H overlay are built when first shown, and anything hidden
    for `[ui] release_hidden_minutes` (10) is closed again, its process ended. The full
    canvas window stays (it keeps the app running) but its page is unloaded. The first
    open after a release takes a moment longer. `0` keeps everything loaded.
  - Why the drag is done this way: a Wayland window may not move itself, and pywebview's
    frameless drag calls `window.move()` on every mouse move, which GNOME ignores, so
    nothing moved. The page asks for GTK's `begin_move_drag` / `begin_resize_drag` on
    mouse-down instead (`shell.widget_drag`), handing the drag to GNOME as a title bar
    does. GNOME then keeps the button's release, so WebKit thought the button was still
    down and swallowed the next press (the resize grip ignored the first try after any
    drag); Nova sends the page that release itself (`_release_into_page`).
  - Views: `canvas/src/widgets/`.
- **System health without a model**: "why is my laptop slow", "laptop battery"
  (`linux/system_status.py`: `/proc`, `/sys`, NetworkManager, power profiles). Also a
  `system_status` tool for the brains.
- **"What did I miss?"**: desktop notifications are watched on a private D-Bus monitor
  connection (`linux/notifications.py`). AfterThought's excluded apps (WhatsApp,
  Instagram) and private list are never stored, one-time codes are blanked, two days are
  kept, nothing leaves the machine.
- **Instant index**: inotify on Downloads, Desktop and Documents, so a new file is
  findable at once.
- **Permissions** (`assistant/permissions.py`, `nova permissions`): one place that says
  what Nova may do (window titles, clipboard, screen text, screenshots, keyboard, app
  control, notifications, system monitor, media, system admin), checked at the point of
  use. No model can change one; there is deliberately no tool for it.
- **Root, safely** (`linux/root.py`, `linux/root_helper.py`): a root-owned helper with
  named, validated actions only (apt install/remove/update/upgrade, dpkg repair, snaps,
  systemctl, journal, a Tailscale-only firewall rule). It is reached only through
  `pkexec`, so every use shows GNOME's password dialog. Agents ask with a
  `[[SYSTEM: apt-install args="htop"]]` marker; Nova asks you first, then GNOME asks for the
  password. Every use is audited (`data/root_audit.jsonl`, `/var/log/nova-root.log`). There
  is no stored sudo password and no passwordless sudo, because an assistant that reads web
  pages and messages can be prompt-injected, and the OS dialog is the one gate a sentence
  can't talk past.

- **Pointing at things on screen** (`assistant/pointing.py`, voice handlers in
  `controller_pointing.py`). "How do I present my screen?" puts a pink ring and a label
  round the Share screen button in the app you're looking at and says where it is; "do it"
  presses it; "click share screen", or a short command that plainly names a button in front
  ("present my screen", "turn on shuffle"), presses it straight away. The ring is drawn by
  Nova's GNOME Shell extension (`Point` / `Unpoint`) in the shell's top layer, over the real
  window, not in a window of Nova's like the Ctrl+Alt+H overlay: it isn't reactive, so clicks
  go straight through to the app. Buttons come from the Chrome extension on web pages
  (`locate`: exact boxes) and from AT-SPI in other apps. Words choose the button first, with a
  small synonym table ("present" is share screen, "hang up" is leave call); only a close call
  goes to a free Groq model, which picks from the numbered list of what is really on screen or
  says none. Anything that sends, pays or deletes is only pointed at until you say "do it".
  Agents use it as `nova ui point "<words>" [--click]` (`--list` shows what's there).
  - *Why the shell draws it:* on Wayland a client window can't place itself or stay above
    another app, and a window over the button would also take its clicks. The compositor can
    draw over everything without taking input.
  - *How exact it is:* web pages, exact (page box × the window's size ÷ Chrome's outer size,
    below the toolbar). GTK 4 apps report boxes relative to their window but sum their parents'
    offsets with a margin counted twice or left out: measured on the Calculator, the keypad
    12 px low and right and the header buttons 7 px high and left. App rings get 8 px of slack
    for that. XWayland apps (Spotify) know their own position, and some report controls in
    device pixels, which is detected from a control wider than the window. A box that doesn't
    land inside the window isn't drawn: Nova names the button and offers to press it instead.
  - Verified in the test GNOME (`gnome-shell --headless`): ring and label drawn round the
    Calculator's Main Menu from a typed "where is the main menu button", then "do it" opened
    the menu. The Chrome path is not yet verified against a real page.

## Bugs found on the way

- **Nova aborted a few seconds after its window opened.** The activity collector's first
  AT-SPI call from a worker thread raced GTK's start-up on the main thread, and libatspi
  calls `g_error` (uncatchable). Fixed by connecting to the accessibility bus on the main
  thread before anything starts, and by keeping GTK's own bridge out of Nova's process
  (`NO_AT_BRIDGE=1`, `GTK_A11Y=none` in `main.py`).
- 164 files had CRLF line endings from the Windows checkout; normalised to match git.
- Records written on Windows (`C:\...` paths in `data/`) broke `Path().name` on Linux;
  `paths.any_path()` reads either style.
- The file index held 1,731 dead Windows paths. It was reindexed for Linux, and usage
  history carried over where a file of the same name exists exactly once. The old index
  is at `data/index.db.windows-backup`.
- `canvas/node_modules` came from Windows (wrong binaries). It was moved aside to
  `node_modules.windows` (safe to delete) and reinstalled.
- **Windows created hidden never appeared** (the task panel, the Ctrl+Alt+H overlay, the
  canvas when Nova starts in the tray). pywebview's GTK `show()` hides the window again
  while its `hidden` flag is set; `ui/shell.py::_reveal` clears the flag first.
- The overlay went under GNOME's top bar, shifting its still of the screen; it now goes
  fullscreen on its monitor, and is activated once more after mapping so GNOME doesn't
  show a "Nova - here is ready" notice.
- **Spotify, VS Code and other Chromium/Electron apps publish no controls** unless started
  with `--force-renderer-accessibility` (Spotify: an empty tree, then 300 controls with the
  flag). `linux setup` writes per-user launchers with the flag (system ones only, never a
  launcher already in your home folder); Nova adds it whenever it starts one of them.
- **Spotify's Linux client ignores `spotify:search:` links** (xdg-open, MPRIS OpenUri and
  `--uri` all tried). The Linux `play_song` therefore types the query into the search box;
  it waits in `automations/pending/play_song.toml` until it has run once (it needs the
  extension). Until then "play ..." falls back to YouTube Music, as it already did whenever
  Spotify failed.
- **The LinkedIn ledger was keyed by Windows paths**, so all five posted projects would have
  looked unposted and been drafted (and their portfolio articles written) again. Each entry
  was moved to its project's Linux path, keeping `windows_path`; backup in
  `data/linkedin_posted.windows-backup.json`. The showcase roots were kept to the same
  projects as on Windows; `nutrisafe-original` (an old copy inside NutriSafe) is ignored.
- `~` in config folders (`[video]`, `[articles]`, `[showcase]`, `[skills]`, `[local] roots`)
  is expanded when the settings load.
- AfterThought was silently falling back to a hashing embedder (no `sentence-transformers`),
  which doesn't match the MiniLM vectors already stored. CPU-only PyTorch and
  sentence-transformers are installed now. (2026-12-05: replaced by the same model on
  onnxruntime, identical vectors, no PyTorch; see docs/decisions.md.)
- A circular import between `automation/desktop.py` and `linux/desktop.py`: the shared
  names live in `automation/controls.py`.
- Every brain was told it was on a Windows PC with PowerShell and UI Automation. The
  prompts now name the machine (`paths.machine()`), `linux/AGENTS.md` and
  `linux/ladders.toml` describe this machine, and the voice prompt teaches the `[[SYSTEM: ...]]` marker.
- The profile still said `C:\Assisstant` and "Start menu: Claude" (backup in
  `data/profile.windows-backup.json`).
- **Nova heard nothing after the first restart.** Ubuntu's default input was the
  headphone-jack "Stereo Microphone", which with nothing plugged in reads pure silence
  (RMS 9); the built-in mic is the "Digital Microphone" beside it. The jack reports its
  plug state as "unknown", so `linux/audio.pick_source` listens instead: a default input
  under RMS 30 is skipped for the loudest live one, and `[speech] microphone` names one
  outright. The system default was also switched to the Digital Microphone (so Meet and
  the rest hear you too), and its gain lowered from 100% (+20 dB, a hiss floor of ~4,200
  RMS that pushed the speech threshold to 5,562) to 46% (0 dB, floor ~400, threshold
  ~600, close to Windows). Settings > Sound > Input changes either back.
- **A restart within a minute came up without its canvas or widgets.** Nova checked
  its port with a bare `bind()`, which Linux refuses for about a minute while the last
  run's connections sit in TIME_WAIT; uvicorn itself binds with `SO_REUSEADDR`. The
  check now does the same (`ui/server.port_free`).
- **"I can't find the Claude Code command 'claude'."** Started at login (systemd) or
  from the app grid, Nova gets the session's PATH, which lacks `~/.local/bin` (where
  `claude` lives) until a login shell adds it. `main.py` now puts `~/.local/bin` and
  `~/bin` on PATH itself.

## One-time setup

```bash
nova linux setup     # accessibility on, extension, `nova` command, app entry, shortcuts, Piper voice
nova linux status    # what's in place and what's left
# then: log out and back in once (loads the extension)
# restart Chrome, VS Code, Claude and Spotify once (they publish their controls only after accessibility is on)
sudo ~/DATA/Projects/Own-Products/Assistant/.venv/bin/python ~/DATA/Projects/Own-Products/Assistant/main.py linux install-root
nova autostart install    # start at login (setup does this; re-run after changing [ui] mode)
```

Python is the venv at `.venv` (system Python 3.14 with `--system-site-packages`, for GNOME's
`gi` bindings). Added: `audioop-lts` (audioop left the stdlib in 3.13), `piper-tts`, `httpx`
for the tests; `python-docx` comes from the system.

## The Nova Chrome extension

1. Open `chrome://extensions` in your normal Chrome window (profile "AAKSHANT KUMAR").
2. Turn on **Developer mode** (top right).
3. **Load unpacked**, and choose `~/DATA/Projects/Own-Products/Assistant/extension`.
4. With Nova running, `nova web status` should say connected. If it asks to pair, open
   the canvas once with `?token=` from `data/nova_token` (see `docs/extension.md`).

## Still to do (needs you, or the next login)

| What | Why it waits | How |
|:--|:--|:--|
| Log out and back in once | a Wayland session loads a new GNOME Shell extension only at login (pointing needs extension version 2) | then `nova linux status` should show the extension running |
| Reload the Nova Chrome extension | `locate` is new in content.js and background.js | chrome://extensions → Nova → reload (or `nova web reload`) |
| Restart Chrome, VS Code and Claude | they publish controls only if started after accessibility was on (Claude also needs Nova to start it, or the flag) | close and reopen them once |
| Install the root helper | it must be root-owned, so it needs sudo once | `sudo ~/DATA/Projects/Own-Products/Assistant/.venv/bin/python ~/DATA/Projects/Own-Products/Assistant/main.py linux install-root` |
| Tailscale | logged out on this laptop, so the phone bridge can't reach the phone | `sudo tailscale up`, then put this PC's new Tailscale IP into the phone's bookmark for the canvas |
| Firewall | `[ui] host = "0.0.0.0"` serves the canvas on every network (token-protected); Windows limited it to private networks | after the root helper: `nova linux root firewall-tailscale 8765`, then enable ufw if it isn't |
| Verify `play_song` | its steps type into Spotify, which needs the extension | `nova macro run "play kishore kumar on spotify"`, then "keep that automation" |
| Antigravity | not installed on Linux | install it; `antigravity_prompt` already calls `antigravity` |
| The Remotion studio | `C:\video-comp` didn't come over | copy it to `~/DATA/Projects/Own-Products/video-comp` or change `[video] folder` |
| The Chrome extension | Chrome extensions are per machine | see above |
