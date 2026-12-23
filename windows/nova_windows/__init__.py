"""Nova on Windows 10 and 11. The twin of assistant/linux: same module names, same
functions, reached only through assistant/host.py.

    about.py      what the prompts call this machine, log folder, command spelling
    apps.py       Start Menu and Store apps; launching, revealing, links, terminals
    audio.py      microphone and speaker through PortAudio
    clipboard.py  the clipboard, honouring password managers' marks
    desktop.py    list/click/type/read controls through UI Automation (pywinauto)
    features.py   what works here, and what doesn't
    identity.py   taskbar name and icon, Start Menu entry, start at logon (Task Scheduler)
    media.py      media keys (Windows doesn't tell us what is playing)
    office.py     Word documents through Word itself (COM)
    process.py    console windows, process groups, ending a whole tree
    recorder.py   screen recording with ffmpeg's gdigrab
    screens.py    the window in front, monitors, selection, screenshots
    session.py    one Nova at a time, dark mode, idle time, user folders, global hotkeys
    unblock.py    clears the download mark from a packaged Nova's own .NET files
    voices.py     the local voice: SAPI
    watching.py   WinEvent hooks and folder changes, for jobs handed to other apps
    window.py     the app window (WebView2), tray icon and hotkeys

Every Windows library is imported inside the function that needs it, so these modules can
be imported (and their pure parts tested) on Linux.
"""
