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
| File | `Nova-Linux.tar.gz` | `Nova-Windows.zip` |
| Holds | the shared program and `linux/` | the shared program and `windows/` |
| Built by | `linux/packaging/package.sh` | `windows\packaging\build.ps1` |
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

- **Linux** is the system Nova is used on every day, and where the tests run.
- **Windows** was Nova's first system, until 2026-11-05. Its code was moved into `windows/`
  on 2026-12-23 and **has not been run on Windows since**. "yes" for Windows means the code
  for it is there. The tests check that every Windows file loads and offers what the shared
  code asks for; they can't check that Windows then does it.

## On Linux, not on Windows

17 features are missing on Windows. The name on the right is the feature's key in
`features.py`; [windows/README.md](../windows/README.md) says how to build each one.

| Feature | What happens on Windows instead | Key |
|:--|:--|:--|
| Talking over Nova to interrupt it | there is no echo-cancelled stream: press Stop, or wait | `barge_in` |
| Skipping a dead microphone for a live one | always the Windows default input | `microphone_choice` |
| A new download findable the moment it lands | found at the next scan | `instant_index` |
| Opening a settings page by name | say "open settings"; the page is not chosen | `settings_pages` |
| "Close Spotify", "switch to VS Code" without a model | goes to a brain instead | `window_commands` |
| Giving your window back after a background automation | the app it used stays in front | `keep_front` |
| "Where is the share button?": a ring drawn round it | not built | `pointing` |
| Knowing what is playing, and checking it really started | a key press cannot be checked | `now_playing` |
| Pausing the other players before starting one | both would play | `pause_others` |
| "Louder", "mute" without a model | goes to a brain instead | `volume` |
| Giving back a hidden window's memory (about 200 MB each) | hidden windows stay loaded | `release_hidden` |
| Counting hours for a project open in a terminal, or served locally | counts it only when the window title names the project | `project_in_front` |
| "What did I miss?" from desktop notifications | not built | `notifications` |
| "Why is my laptop slow?", battery, busiest programs | goes to a brain instead | `laptop_health` |
| The free brains working in a checked terminal | needs bash; Claude can still run commands | `terminal` |
| Administrator tasks behind the system's password dialog | Nova is told never to elevate | `system_admin` |
| Copying a social post for you to paste | shown on the canvas to copy yourself | `clipboard_write` |

5 more work only partly there:

| Feature | What is missing on Windows | Key |
|:--|:--|:--|
| Working in your own Chrome through Nova's extension | Chrome has to be open already | `web_control` |
| Play, pause, next, previous | presses the media key: whichever player answers it, unchecked | `media_keys` |
| "Play <song>" on YouTube or YouTube Music | through Chrome; cannot check that it plays | `youtube_song` |
| Floating button, task panel and mini monitor | dragged by pywebview: no resizing, places not remembered | `widgets` |
| A download that installs itself | `Nova-Windows.zip`; 0.1.1 cannot open its window until its files are unblocked, and the fix has not run on Windows | `packaged` |

## On Windows, not on Linux

Two features are ahead on Windows: **screen recording with sound** (GNOME's recorder takes the
picture only), and **prompting Antigravity in a folder**, which ran on Windows and has not
been run on Linux yet.

## Everything, side by side

21 of the 45 features are level on both. `nova features` prints this list in a
terminal; `nova features --markdown` writes the tables below.

### Voice

| Feature | Linux | Windows |
|:--|:--|:--|
| Wake word, listening and speech-to-text | **yes**: PipeWire (`pw-record`), Whisper on the CPU | **yes**: PyAudio, Whisper on the CPU |
| Hearing only the owner's voice, once enrolled | **yes**: the same code on both | **yes**: the same code on both |
| Speaking: Fish in the cloud, a local voice when it can't | **yes**: Piper underneath (speech-dispatcher if Piper is missing) | **yes**: SAPI underneath |
| Talking over Nova to interrupt it | **yes**: PipeWire's echo-cancelled microphone | **no**: there is no echo-cancelled stream: press Stop, or wait |
| Skipping a dead microphone for a live one | **yes**: listens to each input and picks one that hears something | **no**: always the Windows default input |

### Apps and files

| Feature | Linux | Windows |
|:--|:--|:--|
| Opening apps, files, folders and links by name | **yes**: `.desktop` entries, `gio` | **yes**: Start menu, `os.startfile` |
| Finding files, folders and duplicates | **yes**: the same index on both | **yes**: the same index on both |
| A new download findable the moment it lands | **yes**: inotify on Downloads, Desktop and Documents | **no**: found at the next scan |
| Showing a file in its folder | **yes**: Files | **yes**: Explorer |
| Opening a settings page by name | **yes**: GNOME Settings | **no**: say "open settings"; the page is not chosen |

### Controlling apps

| Feature | Linux | Windows |
|:--|:--|:--|
| Clicking, typing and reading in apps by control name | **yes**: AT-SPI and Nova's GNOME Shell extension; Chrome, VS Code and Spotify must be started with accessibility on | **yes**: UI Automation |
| "Close Spotify", "switch to VS Code" without a model | **yes**: Nova's GNOME Shell extension | **no**: goes to a brain instead |
| Giving your window back after a background automation | **yes**: Nova's GNOME Shell extension | **no**: the app it used stays in front |
| "Where is the share button?": a ring drawn round it | **yes**: drawn by the GNOME Shell extension | **no**: not built |
| Working in your own Chrome through Nova's extension | **yes**: starts Chrome if it is closed | **partly**: Chrome has to be open already |

### Media

| Feature | Linux | Windows |
|:--|:--|:--|
| Play, pause, next, previous | **yes**: MPRIS, to the player you name | **partly**: presses the media key: whichever player answers it, unchecked |
| Knowing what is playing, and checking it really started | **yes**: MPRIS | **no**: a key press cannot be checked |
| Pausing the other players before starting one | **yes**: MPRIS | **no**: both would play |
| "Louder", "mute" without a model | **yes**: `wpctl` | **no**: goes to a brain instead |
| "Play <song> on Spotify" | **yes**: types into Spotify's search box | **yes**: opens `spotify:search:` and presses the best match |
| "Play <song>" on YouTube or YouTube Music | **yes**: through Chrome | **partly**: through Chrome; cannot check that it plays |

### Screen

| Feature | Linux | Windows |
|:--|:--|:--|
| The canvas (Now, Work, Studio, You) | **yes**: WebKitGTK window, or a browser | **yes**: WebView2 window, or a browser |
| Tray icon with status and menu | **yes**: StatusNotifierItem | **yes**: pystray |
| Ctrl+Alt+N and Ctrl+Alt+H | **yes**: GNOME custom shortcuts, which also give Ctrl+Alt+M | **yes**: RegisterHotKey; no Ctrl+Alt+M |
| Floating button, task panel and mini monitor | **yes**: dragged and resized through GNOME, places remembered | **partly**: dragged by pywebview: no resizing, places not remembered |
| Giving back a hidden window's memory (about 200 MB each) | **yes**: ends its WebKit process | **no**: hidden windows stay loaded |
| Ctrl+Alt+H over any app, with your selection | **yes**: selection from AT-SPI | **yes**: selection from UI Automation |
| Recording the screen | **partly**: GNOME's own recorder: picture only, no sound | **yes**: ffmpeg `gdigrab`; sound needs the virtual-audio-capturer device |

### Memory

| Feature | Linux | Windows |
|:--|:--|:--|
| Activity history, AfterThought, clipboard memory | **yes**: told the moment the window changes | **yes**: looks every few seconds |
| Counting hours for a project open in a terminal, or served locally | **yes**: the shell's folder, the port's program | **no**: counts it only when the window title names the project |
| "What did I miss?" from desktop notifications | **yes**: watched on D-Bus | **no**: not built |

### System

| Feature | Linux | Windows |
|:--|:--|:--|
| "Why is my laptop slow?", battery, busiest programs | **yes**: `/proc`, `/sys`, NetworkManager | **no**: goes to a brain instead |
| The free brains working in a checked terminal | **yes**: one bash session, every command checked | **no**: needs bash; Claude can still run commands |
| Administrator tasks behind the system's password dialog | **yes**: named actions through polkit, audited | **no**: Nova is told never to elevate |
| Starting at login | **yes**: systemd user service | **yes**: Task Scheduler |
| Saying when a job in another app is done | **yes**: a light poll, and inotify | **yes**: window events, and folder changes |

### Writing and brains

| Feature | Linux | Windows |
|:--|:--|:--|
| Word documents | **yes**: python-docx, opened in LibreOffice Writer | **yes**: Word itself, which must be installed |
| Copying a social post for you to paste | **yes**: Nova's GNOME Shell extension | **no**: shown on the canvas to copy yourself |
| Claude, Antigravity, NVIDIA, Groq and OpenRouter | **yes**: the same code on both | **yes**: the same code on both |
| Schedule, reminders, goals, briefings, research, mail, history, journal, usage, talk modes | **yes**: the same code on both | **yes**: the same code on both |
| The canvas on a phone, and phone control | **yes**: over Tailscale | **yes**: over Tailscale |
| GitHub, LinkedIn, Instagram and YouTube, after your yes | **yes**: the same code on both | **yes**: the same code on both |
| "Open <folder> in Antigravity and ask it to ..." | **partly**: needs the `antigravity` launcher; not run on Linux yet | **yes**: calls the IDE's own launcher |
| "Ask the Claude app to ..." | **yes**: through its window | **yes**: through its window |

### Installing

| Feature | Linux | Windows |
|:--|:--|:--|
| A download that installs itself | **yes**: `Nova-Linux.tar.gz` with `install.sh` | **partly**: `Nova-Windows.zip`; 0.1.1 cannot open its window until its files are unblocked, and the fix has not run on Windows |


macOS is not supported: Nova stops at start and says so.
