# Nova on Windows: run it, and build what is missing

Everything here is for Windows 10 and 11. The shared program is in `../assistant/`; the
Linux half is in `../linux/` and is never needed, or shipped, on Windows.

**State on 2026-12-23:** this folder was split off on Linux and has not been run on Windows
since. Nova itself ran on Windows until 2026-11-05. So the first job is step 1 below, not a
new feature.

## What is in this folder

| Path | What it is |
|:--|:--|
| `nova_windows/` | the Python that calls Windows, one file per job (`apps.py`, `media.py`, `window.py`...) |
| `nova_windows/features.py` | what works here: "yes", "partly" or "no" for each feature |
| `automations/` | automations that only make sense on Windows (Spotify, Calculator, the Claude app, Antigravity), as they last ran there |
| `requirements.txt` | the shared requirements plus the Windows ones |
| `packaging/` | `build.ps1` and `nova.spec`, which build `Nova.exe` |
| `tests/` | tests of the Windows half |

## 1. First run on Windows

```powershell
git clone <this repository> Nova; cd Nova
py -3.11 -m venv .venv
.venv\Scripts\pip install -r windows\requirements.txt

.venv\Scripts\python main.py features             # the list, and proof the two halves connect
.venv\Scripts\python main.py --text --no-browser  # type to it; no microphone, no window
.venv\Scripts\python main.py                      # the real thing
```

Then the tests, in two windows at once:

```powershell
.venv\Scripts\python -m unittest discover -s tests
.venv\Scripts\python -m unittest discover -s windows\tests
```

A shared test that fails only on Windows is either a real fault in `nova_windows/` or a
test that assumed Linux; fix whichever it is. Then go down the "yes" rows of
[docs/platforms.md](../docs/platforms.md) and try each one by hand. Change any that doesn't
work to "no" or "partly" in `features.py` **before** building anything new.

## 2. Rules for building here

1. **Windows code goes in `windows/nova_windows/` only.** Nothing in `assistant/` may check
   the platform or import `nova_windows`; it asks `host`. `tests/test_platforms.py` fails
   otherwise.
2. **Keep the function names and arguments of the Linux file of the same name.** The shared
   code already calls them, so a feature usually starts working once the function does.
3. **Import Windows libraries inside the functions**, not at the top of the file, so the
   tests can load it on Linux too.
4. **Then flip the switch:** change the feature's line in `features.py` to "yes". While it
   says "no" the shared code doesn't even ask.
5. **Never edit `linux/` from here.** If both systems need a change, it belongs in
   `assistant/`, and the Linux tests must still pass.
6. **Say what you saw.** "yes" means it was used on a real Windows desktop.

When a feature is done: run both test commands above, put the output of
`python main.py features --markdown` into `docs/platforms.md`, and add an entry to
`docs/decisions.md`.

## 3. What Linux has and Windows doesn't, in the order to build it

"Fill in" names functions that already exist in `nova_windows/` and return nothing. "New
file" means the module is Linux-only today: write it with the same functions as the one in
`linux/nova_linux/`, and in `assistant/host.py` move its name from `LINUX_ONLY` to `SHARED`.
The Windows APIs named are where to start, not tested code.

### Small: one function each

| Feature | Where | How on Windows | Done when |
|:--|:--|:--|:--|
| `clipboard_write` | fill in `clipboard.write` | `OpenClipboard`, `EmptyClipboard`, `SetClipboardData` with `CF_UNICODETEXT`, in ctypes beside `read` | a drafted social post pastes into Notepad |
| `settings_pages` | fill in `apps.settings` | a table like `SETTINGS_PAGES` in `linux/nova_linux/apps.py`, to `ms-settings:display`, `ms-settings:bluetooth`... and `os.startfile` | "open bluetooth settings" opens that page |
| `web_control` | fill in `apps.start_chrome` and `apps.open_in_chrome` | `chrome.exe --profile-directory=<name>`; the paths are in `BROWSERS`; keep the name given to `use_chrome_profile` | with Chrome closed, `main.py web open example.com` starts it in your own profile |
| `window_commands` | fill in `desktop.open_window`, `close_window`, `activate_window` | `list_windows` finds it; `WM_CLOSE` closes, so unsaved work still gets asked about; `focus` activates | "close notepad" with unsaved text shows Notepad's own question |
| `keep_front` | fill in `desktop.in_front`, `bring_back` | `GetForegroundWindow` before, `SetForegroundWindow` after | playing a song leaves you in the window you were typing in |
| `instant_index` | already written: `watching.watch_folder` | try it, then change the line in `features.py` | a file saved to Downloads is found by name at once |
| `volume` | rewrite `media.volume` | it presses the volume keys now; `IAudioEndpointVolume` through comtypes can set a level and read it back | "mute" mutes, and Nova knows that it did |
| `microphone_choice` | extend `audio.open_microphone` | list the inputs with PyAudio, listen briefly to each, skip a silent one; `_levels` in the Linux file shows the idea | with a dead default input, Nova still hears you |

### Medium: one file each

| Feature | Where | How on Windows | Done when |
|:--|:--|:--|:--|
| `now_playing`, `pause_others`, `media_keys`, `youtube_song` | `media.py` (all but `volume`) | the system media controls: `GlobalSystemMediaTransportControlsSessionManager` in WinRT (needs one new package, a `winrt` binding). It names each player, its track and its state | "what's playing" names the track, and starting YouTube pauses Spotify |
| `laptop_health` | new file `system_status.py` | `GetSystemPowerStatus`, `GlobalMemoryStatusEx`, `GetSystemTimes`, process times; return the same dict from `report()`, and `spoken()` can be copied | "why is my laptop slow" names the busiest program |
| `project_in_front` | new file `places.py` | the parent and children of the terminal's process, their working folder, and `GetExtendedTcpTable` for the program behind a port | time in a terminal counts for the right project in Now |
| `widgets` | `window.py`: `_current`, `_grab`; set `NATIVE_DRAG` | `GetWindowRect`; on mouse-down `ReleaseCapture` then `WM_NCLBUTTONDOWN` with `HTCAPTION` or a resize edge | the button and monitor drag, resize, and come back in place after a restart |
| `release_hidden` | `window.py`: `_end_web_process`; set `RELEASES_HIDDEN` | WebView2 windows share a browser process, so don't kill it: try `TrySuspendAsync`, or closing the hidden window | memory drops after ten minutes hidden, and the window opens again |

### Large: think first

| Feature | Where | How on Windows | Done when |
|:--|:--|:--|:--|
| `pointing` | new file `pointer.py` | controls and their boxes from UI Automation; the ring in a layered, click-through, topmost window (`WS_EX_LAYERED`, `WS_EX_TRANSPARENT`) | "where is the share button" rings it, and a click still goes through |
| `barge_in` | fill in `audio.open_monitor` | WASAPI capture opened as a communications stream, which turns on the driver's echo cancelling; not every driver has one | Nova stops when you talk, and never because it heard itself |
| `notifications` | new file `notifications.py` | `UserNotificationListener` in WinRT; Windows gives it only to an app with a package identity, so the zip build may not qualify. Check that first | "what did I miss" lists them, with the same private apps left out |
| `terminal` | new folder `driver/`, with the names `linux/nova_linux/driver/__init__.py` offers | the loop, the tools and the promotion can be copied; the session, `policy.py`'s command rules and `rules.py`'s wording need a PowerShell version. Already shared: `assistant/agents/brain.py`, `assistant/tomledit.py`, `secrets_guard.mentions_secret`. The safety rules matter most: an unknown command must ask | `nova driver "how big is my Downloads folder"` works, and a delete asks first |
| `system_admin` | new file `root.py` | the same short list of named actions (`winget install`...) through `ShellExecute` with `runas`, so Windows asks each time. Never a general "run this as administrator" | an install shows the Windows prompt, and is written to the audit log |

### The download

`packaged` is "partly" because the 0.1.1 zip can't open its window: Windows marks the files
of a downloaded zip and .NET won't load them. The fix is `unblock.py`, not yet tried on
Windows. Test it with a zip downloaded in a browser, not one copied across.

## 4. Building Nova.exe

```powershell
.venv\Scripts\pip install pyinstaller
powershell -ExecutionPolicy Bypass -File windows\packaging\build.ps1   # -> dist\Nova\
```

The build stops with an error if anything from `linux/` gets into it. GitHub makes the same
build in `.github/workflows/release.yml`, starts it, and checks that the window opens.
