# Nova on Windows: run it, and build what is missing

Everything here is for Windows 10 and 11. The shared program is in `../assistant/`; the
Linux half is in `../linux/` and is never needed, or shipped, on Windows.

**State on 2026-12-25:** run on a Windows 11 laptop, and every feature Linux had is built
here except one, `release_hidden`, which crashed in the real app and is off again. Six more are "partly": built,
but one part of each was not seen working (section 3). The
shared tests and `windows/tests` pass on Windows.

## What is in this folder

| Path | What it is |
|:--|:--|
| `nova_windows/` | the Python that calls Windows, one file per job (`apps.py`, `media.py`, `window.py`...) |
| `nova_windows/features.py` | what works here: "yes", "partly" or "no" for each feature |
| `automations/` | automations that only make sense on Windows (Spotify, Calculator, the Claude app, Antigravity), as they last ran there |
| `requirements.txt` | the shared requirements plus the Windows ones |
| `packaging/` | `build.ps1` and `nova.spec`, which build `Nova.exe`; `setup.iss`, which makes `Nova-Setup.exe` from it |
| `tests/` | tests of the Windows half |

## 1. First run on Windows

```powershell
git clone <this repository> Nova; cd Nova
py -m venv .venv                                   # 3.11 to 3.14 all work; PyAudio is no longer needed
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

## 3. What was built, and what is left

Built and tried on 2026-12-25. Each was used on the real desktop unless the row says otherwise.

| Feature | Where | How it works on Windows |
|:--|:--|:--|
| `clipboard_write`, `settings_pages`, `window_commands`, `keep_front` | `clipboard.py`, `apps.py`, `desktop.py` | `SetClipboardData`; `ms-settings:` pages; the taskbar's windows (cloaked and tool windows skipped), `WM_CLOSE` so unsaved work still asks, `SetForegroundWindow` with input attached |
| `now_playing`, `pause_others`, `media_keys`, `volume` | `media.py` | the system media controls (WinRT `GlobalSystemMediaTransportControlsSessionManager`); Core Audio `IAudioEndpointVolume`, read back after every change |
| `instant_index` | `watching.py` | `ReadDirectoryChangesW`, with the handle types declared |
| `laptop_health`, `project_in_front` | `system_status.py`, `places.py` | `GetSystemPowerStatus`, memory and processor times, one `NtQuerySystemInformation` call for every process; the terminal's shell and its folder, the program behind a local port |
| `microphone_choice` | `audio.py` | sounddevice (PortAudio inside its wheel) instead of PyAudio; a silent default input is skipped, and a microphone muted in Windows is named as the reason |
| `widgets` | `window.py`, `canvas/src/widgets/Widgets.jsx` | Nova follows the mouse while the button is down and remembers where a widget landed; widgets are sized after their frame is gone and see-through by a colour key |
| `pointing` | `pointer.py` | controls and their boxes from UI Automation in real pixels; the ring in a layered, click-through, topmost window; pressing by invoke, toggle, select or expand |
| `notifications` | `notifications.py` | WinRT `UserNotificationListener`, allowed here without a package identity; read every few seconds, kept once, with Linux's privacy rules |
| `terminal` | `driver/` | one PowerShell session per task; `policy.py` reads PowerShell (aliases, script blocks, `$( )`) and asks anything unknown in every mode |
| `system_admin` | `root.py` | named actions (winget, services, firewall, event log, sfc), each argument checked, run through the UAC prompt and audited; `nova root <action>` |
| `barge_in` | `echo.py` | the Voice Capture DSP (`CLSID_CWMAudioAEC`) in source mode, kept running by a silent speaker stream |

### What is left

| Feature | What was not seen working | To finish it |
|:--|:--|:--|
| `barge_in` | how much of Nova's voice the DSP takes out | unmute the microphone, play Nova's cached lines, compare the plain and the cancelled RMS as docs/linux.md did |
| `microphone_choice` | switching to a live input | plug in a second microphone with the default one silent |
| `web_control` | starting Chrome when it is closed | close Chrome, run `nova web open example.com`, check it opened in your own profile |
| `youtube_song` | a song played end to end | "play <song> on YouTube" with the extension connected; the media controls then say whether it plays |
| `system_admin` | an answered UAC prompt | `nova root winget-install <id>` with someone there to say yes; then check `data/root_audit.jsonl` |
| `release_hidden` | switched off (`RELEASES_HIDDEN = False`) | `_end_web_process` blanks, lowers and suspends a hidden page: alone it freed 441 MB to 153 MB and reloaded fine, but in the real app (widgets mode) the shared browser process freed only 1095 to 1086 MB, the canvas came back blank and Nova then exited natively. Reproduce that with the widgets open before switching it back on |
| `packaged` | the setup, run by a person on a real PC | download `Nova-Setup.exe` in a browser, open it, start Nova, then run a newer setup over it |

Change a row to "yes" in `features.py` only after seeing it work, then paste
`nova features --markdown` into docs/platforms.md.

## 4. Building Nova.exe

```powershell
.venv\Scripts\pip install pyinstaller
powershell -ExecutionPolicy Bypass -File windows\packaging\build.ps1   # -> dist\Nova\
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" /DVersion=0.3.0 windows\packaging\setup.iss   # -> Nova-Setup.exe
```

The build stops with an error if anything from `linux/` gets into it. GitHub makes the same
build in `.github/workflows/release.yml`, starts it, and checks that the window opens.
