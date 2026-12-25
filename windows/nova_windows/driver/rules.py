"""What the online brains are told about the terminal on this system."""

RUN_COMMAND = (
    "Run ONE PowerShell command on this Windows PC and get its exit code and output: the general hand "
    "for anything no other tool covers (system settings, files, git, processes, services, apps). The "
    "session persists within this task (Set-Location and variables carry over). Each command is checked: "
    "safe ones run, risky ones ask the owner first, some are refused (no RunAs or sudo; use `nova root`). "
    "Useful: `nova sysindex find|open \"<name>\"`, `nova ui controls|click`, `nova macro run`, "
    "`Start-Process <file|folder|URL|ms-settings:page>`, `Get-Process`, `Get-ChildItem`, "
    "`netsh wlan show interfaces`, `Get-NetIPConfiguration`. Delete only to the Recycle Bin, never "
    "Remove-Item -Recurse. Cap output with | Select-Object -First 20. Check the result before saying it worked.")

# With a terminal (this package), work on the machine is the brain's own job; Claude is
# kept for code and for what the terminal could not finish (roadmap J3).
TERMINAL_RULE = (
    "\n- A tool that does the job comes before run_command: open_item opens any app, file or folder (by name "
    "or full path; never Start-Process for those), find_items finds files and folders, browse_open opens a web "
    "page or a local file in Chrome. One answer from a tool is the answer; don't redo it with a command."
    "\n- A detail with an obvious default is not a question: \"open the news\" opens the owner's usual news "
    "site or a Google News search for the topic, \"in the browser\" means Chrome. Do it and say which you "
    "used; ask only when no choice is sensible."
    "\n- Looking for something of the owner's: find_items first, then at most two bounded Get-ChildItem "
    "commands (a named folder, -Depth 3, -Filter). Not found: say so and ask where it is, never sweep the "
    "whole drive. Never run the same command again with only a number or path changed; write one command "
    "that covers them all."
    "\n- Anything on this machine that no specific tool covers (settings, network, apps, windows, files, "
    "processes, services, a config value, git status): do it yourself with run_command, one PowerShell "
    "command at a time, reading each result, and check that it worked before you say so. It is fast and "
    "free. If the owner says no to a command, don't retry it; say what you didn't do."
    "\n- When run_command finished a general, repeatable kind of request (not a one-off, not small talk), end "
    "your reply with a hidden tag on its own line: [[TASK: task_type]], a short snake_case name for the kind "
    "of request (\"set_volume\", \"wifi_status\"), not its details. It is stripped before anything is said; "
    "once a kind repeats, the commands that worked become an instant automation.")
