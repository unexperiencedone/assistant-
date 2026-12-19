Nova is a voice assistant that lives on your own computer.

**Windows 11:** download `Nova-Windows.zip`, unzip it, and run `Nova.exe`. It isn't signed yet, so Windows may show a blue "unknown publisher" box: choose *More info*, then *Run anyway*.

**Ubuntu (GNOME, Wayland):** download `Nova-Linux.tar.gz`, then:

```bash
tar -xzf Nova-Linux.tar.gz
./nova-linux/install.sh
```

Log out and back in once, then run `nova`.

**New in 0.1.1**

- The Windows download now includes the Chrome add-on and the phone helper.
- If one NVIDIA model is out of service, Nova moves to the next one.
- Brainstorm recaps are no longer cut off.
- Opening Nova over an app no longer flashes the screen dark.
- "What are you working on?" is answered with the work in progress.

There's a [full guide](https://unexperiencedone.github.io/assistant-/docs/) with every feature.

**First start:** open Connections and add a free [Groq](https://console.groq.com/keys) or [NVIDIA](https://build.nvidia.com/settings/api-keys) key. Your keys stay in a file on your computer.

**Off until you turn it on:** activity history, memory, phone control, and anything that posts for you.

This is an early release, developed on Ubuntu 26.04. The Windows version is built and started automatically, but has had less real use lately. Free for noncommercial use (PolyForm Noncommercial 1.0.0).

Questions or problems: {{CONTACT}}
