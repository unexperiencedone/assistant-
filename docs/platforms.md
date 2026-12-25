# Nova on Linux and on Windows

One program, two systems. This page says how the two are kept apart, what works on each,
and what Windows still lacks. To run or build it, open the guide for your system:

- **[windows/README.md](../windows/README.md)**: first run on Windows, and how to build each missing feature
- **[linux/README.md](../linux/README.md)**: run, test and package on Ubuntu

## How they are kept apart

Each system has its own folder at the top of the repository, as Figure 1 shows.

```text
Nova/
├── assistant/              shared: the same on both, never checks the system
│   └── host.py             the one switch: hands over nova_linux or nova_windows
├── automations/            shared automations, and the ones you keep yourself
├── canvas/ extension/ phone/ packaging/ tests/      shared
│
├── linux/                  ONLY Linux
│   ├── nova_linux/         Python: GNOME, D-Bus, PipeWire, /proc, the bash terminal
│   ├── gnome-shell/        the GNOME Shell extension
│   ├── automations/  packaging/  tests/
│   ├── ladders.toml        the order to try things in, with Linux commands
│   ├── AGENTS.md           how agents find, open and click things here
│   └── requirements.txt  README.md  NOTES.md
│
└── windows/                ONLY Windows
    ├── nova_windows/       Python: user32, UI Automation, SAPI, Word, WebView2
    ├── automations/  packaging/  tests/
    ├── ladders.toml  AGENTS.md
    └── requirements.txt  README.md
```

*Figure 1: The folders. Deleting `windows/` leaves a complete Linux Nova, and the other way
round.*

| | Linux download | Windows download |
|:--|:--|:--|
| Setup | `Nova-Setup.deb` | `Nova-Setup.exe` |
| The same without a setup | `Nova-Linux.tar.gz` | `Nova-Windows.zip` |
| Holds | the shared program and `linux/` | the shared program and `windows/` |
| Built by | `linux/packaging/package.sh` | `windows\packaging\build.ps1`, then `setup.iss` |
| Installs | `linux/requirements.txt` | `windows\requirements.txt`, built into `Nova.exe` |
| The other system's files | the build stops if it finds any | the build stops if it finds any |

`nova_linux` and `nova_windows` have the same files with the same functions. Shared code says
`host.apps.launch(path)` and gets the right one, and asks `host.has("now_playing")` before
using something only one system does.

**What stays shared** is what doesn't depend on the system: the assistant's own logic, the
screens, the Chrome extension, the phone listener, the automations that work through either
half, and the settings. A few shared lists still name programs from both systems, only to
recognise them (that `code.exe` and `code` are both VS Code, for the activity history).

## How far each side has been checked

- **Linux** is the system Nova is used on every day, and where most of the tests run.
- **Windows** was Nova's first system, until 2026-11-05. Its code was moved into `windows/`
  on 2026-12-23, and on 2026-12-25 every missing feature was built and tried on a Windows 11
  laptop (125% scaling, Python 3.14). "yes" for Windows now means it was used on that desktop;
  "partly" says which part was not seen working. Not tried there: a brain with real API keys
  (none were on that laptop; the driver ran with a scripted brain), and talking into the
  microphone, which was muted in Windows.

## On Linux, not all the way on Windows

1 feature is switched off on Windows. It was built, but it failed in the real app:

| Feature | What happens on Windows instead | Key |
|:--|:--|:--|
| Giving back a hidden window's memory (about 200 MB each) | hidden windows stay loaded: releasing one crashed Nova when it was shown again | `release_hidden` |

6 more are built but not yet seen working end to end:

| Feature | What is not yet seen on Windows | Key |
|:--|:--|:--|
| Talking over Nova to interrupt it | Windows' Voice Capture DSP takes the speakers out of the microphone; it streams here, how well it removes Nova's voice is not yet measured | `barge_in` |
| Skipping a dead microphone for a live one | listens to the default input and skips a silent one; seen catching a silent default, not yet switching to a live one | `microphone_choice` |
| Working in your own Chrome through Nova's extension | opens pages in your own Chrome profile, and starts it; not yet tried with Chrome closed | `web_control` |
| "Play <song>" on YouTube or YouTube Music | through Chrome, checked by what the media controls say; not yet played end to end here | `youtube_song` |
| Administrator tasks behind the system's password dialog | named actions (winget, services, firewall) behind the UAC prompt, audited; the prompt not yet answered here | `system_admin` |
| A download that installs itself | `Nova-Setup.exe`, no administrator rights; built, installed, opened, updated and removed on GitHub's Windows machine, not yet by hand on a real PC | `packaged` |

The name on the right is the feature's key in `features.py`;
[windows/README.md](../windows/README.md) says what is left for each.

## On Windows, not on Linux

Two features are ahead on Windows: **screen recording with sound** (GNOME's recorder takes the
picture only), and **prompting Antigravity in a folder**, which ran on Windows and has not
been run on Linux yet.

## Everything, side by side

36 of the 45 features are level on both. `nova features` prints this list in a
terminal; `nova features --markdown` writes the tables below.

### Voice

| Feature | Linux | Windows |
|:--|:--|:--|
| Wake word, listening and speech-to-text | **yes**: PipeWire (`pw-record`), Whisper on the CPU | **yes**: sounddevice (PortAudio inside it), Whisper on the CPU |
| Hearing only the owner's voice, once enrolled | **yes**: the same code on both | **yes**: the same code on both |
| Speaking: Fish in the cloud, a local voice when it can't | **yes**: Piper underneath (speech-dispatcher if Piper is missing) | **yes**: SAPI underneath |
| Talking over Nova to interrupt it | **yes**: PipeWire's echo-cancelled microphone | **partly**: Windows' Voice Capture DSP takes the speakers out of the microphone; it streams here, how well it removes Nova's voice is not yet measured |
| Skipping a dead microphone for a live one | **yes**: listens to each input and picks one that hears something | **partly**: listens to the default input and skips a silent one; seen catching a silent default, not yet switching to a live one |

### Apps and files

| Feature | Linux | Windows |
|:--|:--|:--|
| Opening apps, files, folders and links by name | **yes**: `.desktop` entries, `gio` | **yes**: Start menu, `os.startfile` |
| Finding files, folders and duplicates | **yes**: the same index on both | **yes**: the same index on both |
| A new download findable the moment it lands | **yes**: inotify on Downloads, Desktop and Documents | **yes**: ReadDirectoryChangesW on Downloads, Desktop and Documents |
| Showing a file in its folder | **yes**: Files | **yes**: Explorer |
| Opening a settings page by name | **yes**: GNOME Settings | **yes**: `ms-settings:` pages by name |

### Controlling apps

| Feature | Linux | Windows |
|:--|:--|:--|
| Clicking, typing and reading in apps by control name | **yes**: AT-SPI and Nova's GNOME Shell extension; Chrome, VS Code and Spotify must be started with accessibility on | **yes**: UI Automation |
| "Close Spotify", "switch to VS Code" without a model | **yes**: Nova's GNOME Shell extension | **yes**: the taskbar's windows; WM_CLOSE, so unsaved work still asks |
| Giving your window back after a background automation | **yes**: Nova's GNOME Shell extension | **yes**: the window in front before, given back after |
| "Where is the share button?": a ring drawn round it | **yes**: drawn by the GNOME Shell extension | **yes**: controls from UI Automation, the ring in a click-through window of Nova's own |
| Working in your own Chrome through Nova's extension | **yes**: starts Chrome if it is closed | **partly**: opens pages in your own Chrome profile, and starts it; not yet tried with Chrome closed |

### Media

| Feature | Linux | Windows |
|:--|:--|:--|
| Play, pause, next, previous | **yes**: MPRIS, to the player you name | **yes**: the system media controls (WinRT), to the named player |
| Knowing what is playing, and checking it really started | **yes**: MPRIS | **yes**: the system media controls: player, track and state |
| Pausing the other players before starting one | **yes**: MPRIS | **yes**: the system media controls pause every other player |
| "Louder", "mute" without a model | **yes**: `wpctl` | **yes**: Core Audio (IAudioEndpointVolume): set, mute and read back |
| "Play <song> on Spotify" | **yes**: types into Spotify's search box | **yes**: opens `spotify:search:` and presses the best match |
| "Play <song>" on YouTube or YouTube Music | **yes**: through Chrome | **partly**: through Chrome, checked by what the media controls say; not yet played end to end here |

### Screen

| Feature | Linux | Windows |
|:--|:--|:--|
| The canvas (Now, Work, Studio, You) | **yes**: WebKitGTK window, or a browser | **yes**: WebView2 window, or a browser |
| Tray icon with status and menu | **yes**: StatusNotifierItem | **yes**: pystray |
| Ctrl+Alt+N and Ctrl+Alt+H | **yes**: GNOME custom shortcuts, which also give Ctrl+Alt+M | **yes**: RegisterHotKey; no Ctrl+Alt+M |
| Floating button, task panel and mini monitor | **yes**: dragged and resized through GNOME, places remembered | **yes**: dragged and resized by Nova following the mouse, see-through, places remembered |
| Giving back a hidden window's memory (about 200 MB each) | **yes**: ends its WebKit process | **no**: hidden windows stay loaded: releasing one crashed Nova when it was shown again |
| Ctrl+Alt+H over any app, with your selection | **yes**: selection from AT-SPI | **yes**: selection from UI Automation |
| Recording the screen | **partly**: GNOME's own recorder: picture only, no sound | **yes**: ffmpeg `gdigrab`; sound needs the virtual-audio-capturer device |

### Memory

| Feature | Linux | Windows |
|:--|:--|:--|
| Activity history, AfterThought, clipboard memory | **yes**: told the moment the window changes | **yes**: looks every few seconds |
| Counting hours for a project open in a terminal, or served locally | **yes**: the shell's folder, the port's program | **yes**: the terminal's shell and its folder, and the program behind a local port (psutil) |
| "What did I miss?" from desktop notifications | **yes**: watched on D-Bus | **yes**: the Action Center through WinRT, read every few seconds |

### System

| Feature | Linux | Windows |
|:--|:--|:--|
| "Why is my laptop slow?", battery, busiest programs | **yes**: `/proc`, `/sys`, NetworkManager | **yes**: battery, processor, memory, disk, network and the busiest programs |
| The free brains working in a checked terminal | **yes**: one bash session, every command checked | **yes**: one PowerShell session, every command checked; anything unknown is asked |
| Administrator tasks behind the system's password dialog | **yes**: named actions through polkit, audited | **partly**: named actions (winget, services, firewall) behind the UAC prompt, audited; the prompt not yet answered here |
| Starting at login | **yes**: systemd user service | **yes**: Task Scheduler |
| Saying when a job in another app is done | **yes**: a light poll, and inotify | **yes**: window events, and folder changes |

### Writing and brains

| Feature | Linux | Windows |
|:--|:--|:--|
| Word documents | **yes**: python-docx, opened in LibreOffice Writer | **yes**: Word itself, which must be installed |
| Copying a social post for you to paste | **yes**: Nova's GNOME Shell extension | **yes**: CF_UNICODETEXT on the clipboard |
| Claude, Antigravity, NVIDIA, Groq and OpenRouter | **yes**: the same code on both | **yes**: the same code on both |
| Schedule, reminders, goals, briefings, research, mail, history, journal, usage, talk modes | **yes**: the same code on both | **yes**: the same code on both |
| The canvas on a phone, and phone control | **yes**: over Tailscale | **yes**: over Tailscale |
| GitHub, LinkedIn, Instagram and YouTube, after your yes | **yes**: the same code on both | **yes**: the same code on both |
| "Open <folder> in Antigravity and ask it to ..." | **partly**: needs the `antigravity` launcher; not run on Linux yet | **yes**: calls the IDE's own launcher |
| "Ask the Claude app to ..." | **yes**: through its window | **yes**: through its window |

### Installing

| Feature | Linux | Windows |
|:--|:--|:--|
| A download that installs itself | **yes**: `Nova-Setup.deb` with a setup window, or `Nova-Linux.tar.gz` with `install.sh` | **partly**: `Nova-Setup.exe`, no administrator rights; built, installed, opened, updated and removed on GitHub's Windows machine, not yet by hand on a real PC |


macOS is not supported: Nova stops at start and says so.
