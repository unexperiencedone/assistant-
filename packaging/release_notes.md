Nova is a voice assistant that lives on your own computer.

**Windows 11:** download `Nova-Setup.exe` and open it. It isn't signed yet, so Windows may show a blue "unknown publisher" box: choose *More info*, then *Run anyway*. No administrator rights are needed.

**Ubuntu (GNOME, Wayland):** download `Nova-Setup.deb` and open it. Install it, then open **Set up Nova** from your apps. Log out and back in once at the end.

**New in 0.3.0**

- A real setup on both systems: open it, press Install, done. The same file updates Nova later and keeps your settings, keys and history.
- Nova tells you when a new stable version is out, with what changed and a button to get it. It asks GitHub once a day, sends nothing about you, and never installs by itself.
- `nova update` checks from a terminal.

**Coming from the 0.2 zip on Windows?** Quit Nova from the tray, run the setup, then copy `.env`, `config.toml` and the `data` folder from your old Nova folder into `%LOCALAPPDATA%\Programs\Nova`.

`Nova-Windows.zip` and `Nova-Linux.tar.gz` hold the same program without a setup.

**New since 0.2.0: Windows catches up**

Everything Nova does on Ubuntu now works on Windows too, tried on a Windows 11 laptop:

- "Where is the share button?" draws a ring around it on screen, and "do it" presses it.
- "What did I miss?" reads your Windows notifications, with private apps left out.
- "Close Spotify", "switch to VS Code", "open Bluetooth settings", "louder" and "mute" work without waiting for a model.
- Nova knows what is playing, and pauses one player before starting another.
- The floating button, task panel and mini monitor drag, resize, remember their places and are see-through.
- "Why is my laptop slow?" names the busiest programs, and project hours count time in a terminal.
- The free brains can work in a checked PowerShell window. Anything risky, or anything Nova doesn't know, is asked first.
- Installing apps and other administrator tasks go through Windows' own permission prompt.
- A muted or silent microphone is named, instead of Nova just not hearing you.
- The download clears Windows' "from the internet" mark on its own files, so the window opens.

Still settling on Windows: talking over Nova to interrupt it, and switching to a second microphone.

There's a [full guide](https://unexperiencedone.github.io/assistant-/docs/) with every feature.

**First start:** open Connections and add a free [Groq](https://console.groq.com/keys) or [NVIDIA](https://build.nvidia.com/settings/api-keys) key. Your keys stay in a file on your computer.

**Off until you turn it on:** activity history, memory, phone control, and anything that posts for you.

This is an early release, developed on Ubuntu 26.04. The Windows version was tried feature by feature on Windows 11 for this release, but has had less everyday use. Free for noncommercial use (PolyForm Noncommercial 1.0.0).

Questions or problems: {{CONTACT}}
