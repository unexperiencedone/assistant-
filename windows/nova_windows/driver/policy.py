"""What the driver may run on Windows: every PowerShell command is classified before it runs.

    run      read-only, a desktop action, or a write inside the task's own folders
    ask      deletes or moves files, stops a process, installs, pushes, sends, runs a
             script, changes a service, the network, the registry or scheduled tasks,
             writes elsewhere, or a command the policy doesn't know (in every mode)
    refuse   elevation (RunAs, sudo), download-and-run, wiping disks, writing Windows'
             own folders or the machine's registry, turning security off, deleting
             shadow copies, force-pushing, recursive deletes of whole trees, and
             reading secrets (.env, Nova's token, SSH keys, key files)

The line is read the way PowerShell reads it: statements split at ; | && || and newlines
outside quotes, aliases (rm, del, iex, iwr...) resolved to their cmdlets, and the inside
of $( ), @( ), ( ) and { } script blocks checked like any other command, so
`ls | % { Remove-Item $_ }` is a delete. A compound line is as strict as its strictest
part. This is a seatbelt, not a sandbox: permissions.py stays the authority, nothing here
changes a permission, and anything unclear is asked rather than guessed.

Unlike Linux's auto mode, a command this policy doesn't know is asked about in every
mode (windows/README.md): PowerShell can reach almost anything through .NET and COM, and
the list of what is known to be safe is long enough that a question should be rare.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from assistant.secrets_guard import mentions_secret

RUN, ASK, REFUSE = "run", "ask", "refuse"
_ORDER = {RUN: 0, ASK: 1, REFUSE: 2}


@dataclass
class Decision:
    kind: str
    reason: str = ""

    def __bool__(self) -> bool:
        return self.kind == RUN


def _secret(text: str) -> bool:
    """The shared secret check knows paths written with forward slashes: ask it both ways."""
    return mentions_secret(text) or mentions_secret(text.replace("\\", "/"))


def _strictest(*decisions: Decision) -> Decision:
    return max(decisions, key=lambda d: _ORDER[d.kind]) if decisions else Decision(RUN)


# -- reading a line the way PowerShell does ----------------------------------------------------
@dataclass
class Command:
    name: str                      # lower case, alias resolved ("remove-item"), or the program
    raw: str                       # as written
    args: list[str]                # words and strings after it, quotes removed
    text: str                      # the statement as written, for patterns
    redirects: list[str]           # files written by > and >>


_ALIASES = {
    "ls": "get-childitem", "dir": "get-childitem", "gci": "get-childitem",
    "cat": "get-content", "gc": "get-content", "type": "get-content",
    "rm": "remove-item", "del": "remove-item", "erase": "remove-item", "ri": "remove-item", "rd": "remove-item",
    "rmdir": "remove-item",
    "mv": "move-item", "move": "move-item", "mi": "move-item",
    "cp": "copy-item", "copy": "copy-item", "cpi": "copy-item",
    "ren": "rename-item", "rni": "rename-item",
    "echo": "write-output", "write": "write-output",
    "cd": "set-location", "chdir": "set-location", "sl": "set-location", "pushd": "push-location",
    "popd": "pop-location", "pwd": "get-location", "gl": "get-location",
    "ps": "get-process", "gps": "get-process", "kill": "stop-process", "spps": "stop-process",
    "start": "start-process", "saps": "start-process", "ii": "invoke-item",
    "iex": "invoke-expression", "icm": "invoke-command",
    "iwr": "invoke-webrequest", "wget": "invoke-webrequest", "curl": "invoke-webrequest", "irm": "invoke-restmethod",
    "select": "select-object", "where": "where-object", "?": "where-object", "%": "foreach-object",
    "foreach": "foreach-object", "sort": "sort-object", "ft": "format-table", "fl": "format-list",
    "fw": "format-wide", "measure": "measure-object", "group": "group-object", "tee": "tee-object",
    "ni": "new-item", "md": "new-item", "mkdir": "new-item", "sc": "set-content", "ac": "add-content",
    "clc": "clear-content", "cls": "clear-host", "clear": "clear-host", "gal": "get-alias", "gcm": "get-command",
    "gm": "get-member", "gp": "get-itemproperty", "gi": "get-item", "rvpa": "resolve-path", "sleep": "start-sleep",
    "h": "get-history", "history": "get-history", "man": "get-help", "help": "get-help", "gsv": "get-service",
    "sasv": "start-service", "spsv": "stop-service", "ipmo": "import-module", "sp": "set-itemproperty",
    "si": "set-item", "rp": "remove-itemproperty", "ihy": "invoke-history", "r": "invoke-history",
    "set": "set-variable", "sv": "set-variable", "gv": "get-variable", "diff": "compare-object",
    "compare": "compare-object", "ogv": "out-gridview", "oh": "out-host", "epcsv": "export-csv",
    "ipcsv": "import-csv", "sls": "select-string",
}
# Cmdlet verbs that only look or shape what they were given.
_READ_VERBS = {"get", "test", "measure", "select", "where", "sort", "format", "convertto", "convertfrom",
               "compare", "find", "search", "resolve", "group", "join", "split", "show", "trace", "read",
               "wait", "watch", "confirm", "debug", "use", "ping", "limit"}
_READ_CMDLETS = {"write-output", "write-host", "write-verbose", "write-information", "write-warning",
                 "write-error", "write-progress", "write-debug", "out-string", "out-host", "out-null",
                 "set-location", "push-location", "pop-location", "start-sleep", "clear-host", "foreach-object",
                 "where-object", "tee-object", "select-string", "import-csv", "get-content", "new-object",
                 "set-variable", "remove-variable", "clear-variable", "import-module", "new-timespan",
                 "add-type", "exit", "return", "break", "continue", "if", "else", "elseif", "for", "while",
                 "do", "switch", "try", "catch", "finally", "param", "begin", "process", "end", "throw",
                 "until", "trap", "function", "filter"}
# Ordinary Windows programs that only look or report.
READ_ONLY = {
    "ipconfig", "systeminfo", "tasklist", "whoami", "hostname", "where.exe", "netstat", "ping", "tracert",
    "pathping", "nslookup", "getmac", "driverquery", "findstr", "more", "tree", "fc", "comp", "ver", "vol",
    "chcp", "date", "time", "echo", "set", "path", "arp", "route", "nbtstat", "query", "quser", "qwinsta",
    "wmic", "powercfg", "fsutil", "rg", "jq", "fzf", "nvidia-smi", "winver", "msinfo32", "dxdiag", "certutil",
    "clip", "sort.exe", "find.exe", "ssh-keygen", "w32tm", "manage-bde", "bcdedit",
}
# Programs that act on the desktop: the reason the driver exists.
DESKTOP = {
    "explorer", "explorer.exe", "notepad", "notepad.exe", "code", "code.cmd", "chrome", "chrome.exe", "msedge",
    "spotify", "spotify.exe", "calc", "calc.exe", "mspaint", "snippingtool", "wt", "wt.exe", "control",
    "control.exe", "taskmgr", "mstsc",
}
# Sub-commands (or first switches) that are read-only though the program can change things.
_READ_SUBCOMMANDS = {
    "git": {"status", "log", "diff", "show", "branch", "remote", "rev-parse", "ls-files", "grep", "blame", "config"},
    "nova": {"sysindex", "ui", "web", "macro", "memory", "schedule", "usage", "stats", "permissions", "--help",
             "-h", "help", "voice-check", "models", "driver", "features"},
    "winget": {"list", "search", "show", "source", "--version", "--info", "features", "export"},
    "sc.exe": {"query", "queryex", "qc", "qdescription", "getdisplayname", "getkeyname", "enumdepend"},
    "netsh": {"show", "wlan", "interface", "advfirewall"},       # checked for changing words below
    "reg": {"query", "export", "compare"},
    "schtasks": {"/query"},
    "pip": {"list", "show", "freeze", "--version", "check"},
    "npm": {"ls", "list", "view", "outdated", "--version", "-v", "config"},
    "powercfg": {"/list", "/l", "/query", "/q", "/batteryreport", "/energy", "/a", "/requests", "/getactivescheme"},
    "certutil": {"-hashfile"},
    "wmic": {"get", "list"},
    "bcdedit": {"/enum", "/v"},
    "manage-bde": {"-status"},
    "fsutil": {"fsinfo", "volume", "file"},
}
_GIT_WRITES_CODE = {"checkout", "restore", "switch", "reset", "pull", "apply", "am", "cherry-pick", "revert", "clean",
                    "mv", "rm", "stash", "merge", "rebase", "commit", "push", "tag", "init", "clone"}
# Files that are code: writing one is asked in auto mode, like a delete.
CODE_SUFFIXES = {
    ".py", ".pyw", ".ipynb", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".vue", ".svelte", ".sh", ".bash",
    ".ps1", ".psm1", ".psd1", ".bat", ".cmd", ".vbs", ".c", ".h", ".cc", ".cpp", ".hpp", ".rs", ".go", ".java",
    ".kt", ".swift", ".rb", ".php", ".cs", ".lua", ".pl", ".r", ".sql", ".html", ".css", ".scss", ".dart",
    ".scala", ".ex", ".exs", ".zig",
}
_SCRIPTS = {"python", "python.exe", "python3", "py", "py.exe", "pythonw", "node", "node.exe", "powershell",
            "powershell.exe", "pwsh", "pwsh.exe", "cmd", "cmd.exe", "wscript", "cscript", "mshta", "rundll32",
            "regsvr32", "bash", "bash.exe", "wsl", "wsl.exe", "perl", "ruby", "deno", "bun"}
# Where a program may live and still count by its name: C:\temp\x\ping.exe is not ping.
_SYSTEM_BIN = re.compile(r"^(?:[a-z]:\\windows\\(?:system32|syswow64)\\|%systemroot%\\)", re.I)

# -- whole-line patterns -----------------------------------------------------------------------
_REFUSE = [
    (re.compile(r"-verb\s+['\"]?runas\b|\brunas(?:\.exe)?\s|(?:^|[\s;|&({])(?:sudo|gsudo)(?:\.exe)?(?:\s|$)", re.I),
     "administrator work goes through `nova root <action>`, which shows Windows' own prompt"),
    (re.compile(r"\b(?:invoke-webrequest|iwr|invoke-restmethod|irm|curl|wget|start-bitstransfer|downloadstring|"
                r"downloadfile|downloaddata|net\.webclient)\b[^\n]*(?:\|\s*(?:invoke-expression|iex)\b|\biex\b|"
                r"invoke-expression)|\b(?:invoke-expression|iex)\b[^\n]*\b(?:downloadstring|invoke-webrequest|iwr|"
                r"invoke-restmethod|irm|net\.webclient|https?://)", re.I), "running something straight off the internet"),
    (re.compile(r"\b(?:format-volume|clear-disk|initialize-disk|remove-partition|diskpart)\b|"
                r"(?:^|[\s;|&])format(?:\.com)?\s+[a-z]:|\bcipher(?:\.exe)?\s+/w\b", re.I),
     "wipes a disk or a file for good"),
    (re.compile(r"\b(?:set-mppreference\b[^\n]*-disable|add-mppreference\b[^\n]*-exclusion|"
                r"set-netfirewallprofile\b[^\n]*-enabled\s+(?:\$false|false|0)|netsh\s+advfirewall\s+set\s+\w+\s+"
                r"state\s+off)", re.I), "turns Windows security off"),
    (re.compile(r"\bvssadmin\b[^\n]*\bdelete\b|\bwbadmin\b[^\n]*\bdelete\b|\bwevtutil(?:\.exe)?\s+(?:cl|clear-log)\b|"
                r"\bclear-eventlog\b|\bbcdedit(?:\.exe)?\s+/(?:set|delete|deletevalue|import|create)\b", re.I),
     "removes the system's backups, logs or start-up settings"),
    (re.compile(r"\bgit\s+push\b[^;&|\n]*(?:\s--force(?:-with-lease)?\b|\s-f\b)", re.I), "force-pushing rewrites history"),
    (re.compile(r"\bgit\s+(?:reset\s+--hard|clean\s+-[a-z]*f|checkout\s+(?:--\s+)?\.)(?:\s|$)", re.I),
     "throws away uncommitted work"),
    (re.compile(r"\b(?:set|new|remove|rename|clear|copy|move)-item(?:property)?\b[^\n]*(?:hklm:|hkey_local_machine)|"
                r"\breg(?:\.exe)?\s+(?:add|delete|import|restore|load|unload|copy)\s+['\"]?(?:hklm|hkey_local_machine)",
                re.I), "the machine's registry is changed only through `nova root`"),
    (re.compile(r"\b(?:takeown|icacls)\b[^\n]*(?:[a-z]:\\windows|[a-z]:\\program files|/grant\s+everyone)", re.I),
     "changes who owns the system's files"),
]
_SYSTEM_PATH = re.compile(r"(?:^|['\"\s=(])(?:[a-z]:\\(?:windows|program files(?: \(x86\))?|programdata\\microsoft|"
                          r"boot|recovery)(?:\\|['\"\s]|$)|\$env:(?:windir|systemroot|programfiles(?:\(x86\))?)\b|"
                          r"hklm:|hkey_local_machine|registry::hkey_local_machine)", re.I)
_BIG_TREE = re.compile(r"^(?:[a-z]:\\?|\\|/|~|\$home|\$env:userprofile|\$env:homedrive\\?|\$env:systemdrive\\?|"
                       r"[a-z]:\\users(?:\\[^\\]+)?|\.\.?|\*|[a-z]:\\users\\[^\\]+\\(?:documents|desktop|downloads|"
                       r"pictures|music|videos|onedrive)|~[\\/](?:documents|desktop|downloads|pictures|music|videos))"
                       r"[\\/]?$", re.I)
# (pattern, reason, still asked in auto mode). Auto asks only what deletes, writes code, runs
# a script, or what AGENTS.md says to ask whatever the mode (sending, ending the session).
_ASK_WORDS = [
    (re.compile(r"\b(?:remove-item|move-item|rename-item|clear-recyclebin|clear-content)\b|"
                r"sendtorecyclebin|\.delete(?:file|directory)?\s*\(|\bfilesystem\]::(?:delete|move)", re.I),
     "moves or deletes files", True),
    (re.compile(r"\b(?:stop-process|taskkill(?:\.exe)?)\b", re.I), "stops a process", False),
    (re.compile(r"\b(?:winget|choco|scoop)\s+(?:install|uninstall|remove|upgrade|update|add|import)\b|"
                r"\b(?:pip3?|pipx|npm|pnpm|yarn|cargo|gem|dotnet)\s+(?:install|uninstall|remove|add|i|tool\s+install)\b|"
                r"\b(?:install|uninstall|update)-(?:module|package|script)\b|\bmsiexec\b|\badd-appxpackage\b|"
                r"\bremove-appxpackage\b", re.I), "installs or removes software", False),
    (re.compile(r"\bnova(?:\.exe|-cli\.exe)?\s+root\b", re.I), "needs administrator rights (Windows will ask)", False),
    (re.compile(r"\bgit\s+(?:push|commit|merge|rebase|tag|stash\s+drop)\b", re.I), "changes a git repository's history", True),
    (re.compile(r"\b(?:invoke-webrequest|iwr|invoke-restmethod|irm|curl(?:\.exe)?|wget)\b[^;|\n]*"
                r"(?:-method\s+['\"]?(?:post|put|patch|delete)|\s-body\b|\s-infile\b|\s-X\s*(?:POST|PUT|PATCH|DELETE)|"
                r"\s--data|\s-d\s|\s-F\s|--upload-file)|\bsend-mailmessage\b", re.I), "sends data to the internet", True),
    (re.compile(r"\b(?:stop-computer|restart-computer|shutdown(?:\.exe)?|logoff)\b|\brundll32\b[^\n]*\b"
                r"(?:lockworkstation|setsuspendstate)\b", re.I), "ends the session", True),
    (re.compile(r"\b(?:start|stop|restart|set|suspend|resume|new|remove)-service\b|\bsc(?:\.exe)\s+"
                r"(?:start|stop|config|delete|create|pause|continue|failure)\b|\bnet\s+(?:start|stop)\b", re.I),
     "starts or stops a service", False),
    (re.compile(r"\bnetsh\b[^\n]*\b(?:set|add|delete|reset|connect|disconnect)\b|\b(?:enable|disable|set|new|remove|"
                r"rename|restart)-net\w+\b", re.I), "changes the network", False),
    (re.compile(r"\b(?:register|unregister|set|enable|disable|start|stop)-scheduledtask\b|\bschtasks(?:\.exe)?\s+"
                r"/(?:create|delete|change|run|end)\b", re.I), "changes scheduled jobs", False),
    (re.compile(r"\b(?:set|new|remove|rename|clear)-itemproperty\b|\b(?:new|remove|set)-item\b[^\n]*\bhk(?:cu|cr|u):|"
                r"\breg(?:\.exe)?\s+(?:add|delete|import|load|unload|restore|copy)\b", re.I),
     "changes the registry", False),
    (re.compile(r"\[environment\]::setenvironmentvariable|\bsetx(?:\.exe)?\b|\bset-executionpolicy\b", re.I),
     "changes settings for every program", False),
    (re.compile(r"\bnova\s+web\b[^;|\n]*--submit\b", re.I), "submits a form on a web page", True),
    (re.compile(r"\b(?:invoke-expression|iex|invoke-command|icm|start-job|start-threadjob|register-objectevent|"
                r"add-type\b[^\n]*-(?:typedefinition|memberdefinition))\b", re.I), "runs code built at run time", True),
    (re.compile(r"-comobject\b", re.I), "uses a COM object, which can do almost anything", True),
]
# Changing cmdlets and programs an _ASK_WORDS pattern already judges: known, so in auto mode
# they run when their pattern lets them, rather than being asked about as unknown.
_COVERED = re.compile(r"^(?:(?:start|stop|restart|set|suspend|resume|new|remove)-service|(?:register|unregister|set|"
                      r"enable|disable|start|stop)-scheduledtask|(?:set|new|remove|rename|clear)-itemproperty|"
                      r"(?:enable|disable|set|new|remove|rename|restart)-net\w+|stop-process|taskkill(?:\.exe)?|"
                      r"setx(?:\.exe)?|set-executionpolicy|stop-computer|restart-computer|send-mailmessage|"
                      r"shutdown(?:\.exe)?|logoff|clear-recyclebin|(?:install|update)-(?:module|package|script)|"
                      r"uninstall-\w+|msiexec(?:\.exe)?|net|net\.exe|schtasks(?:\.exe)?|reg(?:\.exe)?|"
                      r"choco|scoop|add-appxpackage|remove-appxpackage)$", re.I)
# The one COM use allowed without asking: a volume or media key, alone on its line.
_MEDIA_KEY = re.compile(r"\(\s*new-object\s+-comobject\s+wscript\.shell\s*\)\.sendkeys\(\s*\[char\]\s*17[3-9]\s*\)\s*;?",
                        re.I)


def _tokens(text: str):
    """(kind, value) pairs: "word", "string", "sep" (; | && || newline & and the openings
    and closings of blocks), "redirect" (its target follows), "sub" (the inside of a
    $( ) in a double-quoted string, as text to read again)."""
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r":
            i += 1
            continue
        if text.startswith("<#", i):
            end = text.find("#>", i + 2)
            i = n if end < 0 else end + 2
            continue
        if ch == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "\n" or ch == ";":
            yield "sep", ch
            i += 1
            continue
        if text.startswith("&&", i) or text.startswith("||", i):
            yield "sep", text[i:i + 2]
            i += 2
            continue
        if ch == "|":
            yield "sep", "|"
            i += 1
            continue
        if text.startswith("$(", i) or text.startswith("@(", i) or text.startswith("@{", i):
            yield "sep", text[i:i + 2]
            i += 2
            continue
        if ch in "(){}":
            yield "sep", ch
            i += 1
            continue
        if ch == "&" :
            yield "sep", "&"
            i += 1
            continue
        m = re.match(r"(?:[1-6*]?>>?)(?:&[12])?", text[i:])
        if ch in ">*123456" and m and m.group(0) and ">" in m.group(0):
            spec = m.group(0)
            i += len(spec)
            if "&" not in spec:
                yield "redirect", spec
            continue
        if ch == "'":
            j, out = i + 1, []
            while j < n:
                if text[j] == "'" and j + 1 < n and text[j + 1] == "'":
                    out.append("'")
                    j += 2
                    continue
                if text[j] == "'":
                    break
                out.append(text[j])
                j += 1
            yield "string", "".join(out)
            i = j + 1
            continue
        if ch == '"':
            j, out = i + 1, []
            while j < n and text[j] != '"':
                if text[j] == "`" and j + 1 < n:
                    out.append(text[j + 1])
                    j += 2
                    continue
                if text.startswith("$(", j):
                    depth, k = 1, j + 2
                    while k < n and depth:
                        depth += {"(": 1, ")": -1}.get(text[k], 0)
                        k += 1
                    yield "sub", text[j + 2:k - 1]
                    out.append(text[j:k])
                    j = k
                    continue
                out.append(text[j])
                j += 1
            yield "string", "".join(out)
            i = j + 1
            continue
        j = i
        while j < n and text[j] not in " \t\r\n;|&(){}'\"" and not (text[j] == ">" or text.startswith("#", j) and j == i):
            if text[j] == "`" and j + 1 < n:
                j += 2
                continue
            j += 1
        if j == i:
            j = i + 1
        yield "word", text[i:j].replace("`", "")
        i = j


# `%` is not here: at the start of a command it is ForEach-Object.
_EXPRESSION = re.compile(r"^(?:\$|\[|-?\d|@|\.\.?$|\.\w|::|[-+*/]$|-(?:eq|ne|gt|lt|ge|le|and|or|not|like|match|in|"
                         r"contains|f|join|split|replace)\b)", re.I)


def code_view(text: str, keep_prose: bool = True) -> str:
    """The line without comments. Without prose, quoted text with spaces in it is blanked
    too ('Remove-Item is a cmdlet' deletes nothing); a short quoted word such as 'POST' or
    'RunAs' stays, and the code inside "$( )" stays code. Whatever runs a string (iex,
    cmd /c, powershell -Command) is asked about by itself."""
    out = []
    for kind, value in _tokens(text):
        if kind == "string":
            out.append(f"'{value}'" if keep_prose or not re.search(r"\s", value) else "''")
        elif kind == "sub":
            out.append(f"$({value})")
        else:
            out.append(value)
    return " ".join(out)


def commands(text: str) -> list[Command]:
    """Every command in the line, wherever it sits: after a pipe, inside a script block,
    inside $( ) in a string. Expressions ($x = 1, [int]"3", 2 + 2) are not commands, but
    what an assignment's right-hand side calls is."""
    found: list[Command] = []
    current: Command | None = None
    at_start = True
    called = False                 # after & or a dot-source: even a quoted string is a command
    expect_target = False
    pieces: list[str] = []
    for kind, value in _tokens(text):
        if kind == "sub":
            found.extend(commands(value))
            continue
        if kind == "sep":
            current, at_start, expect_target = None, True, False
            called = value == "&"
            pieces = []
            continue
        if kind == "redirect":
            expect_target = True
            continue
        if expect_target:
            expect_target = False
            if current is not None and value.lower() not in ("$null", "nul"):
                current.redirects.append(value)
            elif current is None and value.lower() not in ("$null", "nul"):
                found.append(Command("", "", [], value, [value]))
            continue
        pieces.append(value)
        if at_start:
            at_start = False
            if value == "." and kind == "word":
                at_start = called = True         # `. .\script.ps1`: dot-sourcing runs it
                continue
            if not called and (kind == "string" or _EXPRESSION.match(value) or value in ("=", "+=", "-=")):
                continue                         # an expression: $x = ..., [int]"3", 2 + 2
            called = False
            raw = value
            name = raw.lower()
            base = name.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]
            current = Command(_ALIASES.get(name, name), raw, [], text, [])
            if base != name and _ALIASES.get(base) is None:
                current.name = name   # a program by path is judged as itself
            found.append(current)
            continue
        if current is None:
            if value in ("=", "+=", "-=", "*=", "/="):
                at_start = True          # $x = <command>
            continue
        current.args.append(value)
    return found


def _named(cmd: Command, *names: str) -> str:
    """The value of a parameter (-Path x), case-insensitive, by any of its names."""
    for i, arg in enumerate(cmd.args):
        low = arg.lower().rstrip(":")
        if low in names and i + 1 < len(cmd.args):
            return cmd.args[i + 1]
        for name in names:
            if low.startswith(name + ":"):
                return arg.split(":", 1)[1]
    return ""


def _plain_args(cmd: Command) -> list[str]:
    """Positional arguments: not switches, and not a switch's value."""
    out, skip = [], False
    for arg in cmd.args:
        if skip:
            skip = False
            continue
        if arg.startswith("-") and len(arg) > 1 and not re.match(r"^-\d", arg):
            skip = arg.lower() not in ("-recurse", "-force", "-confirm", "-whatif", "-file", "-directory",
                                       "-wait", "-passthru", "-raw", "-nonewline", "-append", "-noprofile",
                                       "-nologo", "-noninteractive", "-detailed", "-full", "-a", "-r", "-s", "-q")
            continue
        out.append(arg)
    return out


def is_code(target: Path) -> bool:
    """A source file, or anything inside a git repository."""
    if target.suffix.lower() in CODE_SUFFIXES:
        return True
    for folder in [target, *target.parents]:
        if folder == Path(folder.anchor) or folder == Path.home():
            break
        try:
            if (folder / ".git").exists():
                return True
        except OSError:
            return False
    return False


def _expand(path: str, cwd: str | Path) -> Path:
    text = re.sub(r"^\$(?:home|env:userprofile)\b", str(Path.home()).replace("\\", "\\\\"), path.strip(), flags=re.I)
    text = re.sub(r"\$env:(\w+)", lambda m: os.environ.get(m.group(1), m.group(0)), text, flags=re.I)
    target = Path(os.path.expanduser(text))
    return target if target.is_absolute() else Path(cwd) / target


class Policy:
    """`auto` (inside Nova, `[driver] auto`): run everything known except deleting, writing
    code, running scripts and the few things asked whatever the mode. Not auto (`nova
    driver`): also ask what is written outside the task's folders. Unknown: asked, always."""

    def __init__(self, write_roots: list[str | Path] | None = None, auto: bool = False) -> None:
        roots = write_roots or []
        self.write_roots = [Path(os.path.expanduser(str(r))).resolve() for r in roots]
        self.free_tmp = True   # %TEMP% is scratch space: writes there are never asked
        self.auto = auto

    # -- paths ---------------------------------------------------------------------------
    def _temp(self) -> Path | None:
        temp = os.environ.get("TEMP") or os.environ.get("TMP")
        try:
            return Path(temp).resolve() if temp else None
        except OSError:
            return None

    def writable(self, path: str | Path, cwd: str | Path = ".") -> bool:
        if str(path).lower() in ("$null", "nul", "nul:"):
            return True
        try:
            target = _expand(str(path), cwd).resolve()
        except OSError:
            return False
        temp = self._temp()
        if self.free_tmp and temp is not None and (target == temp or temp in target.parents):
            return True
        return any(target == root or root in target.parents for root in self.write_roots)

    def reading(self, path: str) -> Decision:
        if _secret(f" {path} "):
            return Decision(REFUSE, f"{path} holds secrets (keys, tokens, passwords)")
        return Decision(RUN)

    def writing(self, path: str, cwd: str | Path = ".") -> Decision:
        if _secret(f" {path} "):
            return Decision(REFUSE, f"{path} holds secrets")
        if _SYSTEM_PATH.search(f" {path}"):
            return Decision(REFUSE, "Windows' own folders and settings are changed only through `nova root`")
        if str(path).lower() in ("$null", "nul", "nul:"):
            return Decision(RUN)
        if self.auto:
            try:
                target = _expand(str(path), cwd).resolve()
            except OSError:
                return Decision(ASK, f"writes {path}, which I can't place")
            if is_code(target):
                return Decision(ASK, f"writes code: {path}")
            return Decision(RUN)
        if self.writable(path, cwd):
            return Decision(RUN)
        return Decision(ASK, f"writes {path}, outside this task's folders")

    # -- commands ------------------------------------------------------------------------
    def check(self, command: str, cwd: str | Path = ".") -> Decision:
        command = command.strip()
        if not command:
            return Decision(REFUSE, "an empty command")
        if _secret(command):
            return Decision(REFUSE, "it touches a file that holds secrets (.env, a token, a key)")
        if _MEDIA_KEY.fullmatch(command):
            return Decision(RUN)                         # a volume or media key, and nothing else
        bare, plain = code_view(command), code_view(command, keep_prose=False)
        for pattern, reason in _REFUSE:
            if pattern.search(bare):
                return Decision(REFUSE, reason)
        decisions = [Decision(ASK, reason) for pattern, reason, always in _ASK_WORDS
                     if pattern.search(plain) and (always or not self.auto)]
        for cmd in commands(command):
            decisions.append(self._command(cmd, cwd))
            decisions += [self.writing(target, cwd) for target in cmd.redirects]
        return _strictest(*decisions)

    def _command(self, cmd: Command, cwd: str | Path) -> Decision:
        name, args = cmd.name, cmd.args
        if not name:                                     # a bare redirect: `> file`
            return Decision(RUN)
        if name == "remove-item":
            targets = _plain_args(cmd) or [_named(cmd, "-path", "-literalpath")]
            recursive = any(a.lower() in ("-recurse", "-r", "/s") for a in args)
            for target in targets:
                if _SYSTEM_PATH.search(f" {target}"):
                    return Decision(REFUSE, "deletes from Windows' own folders")
                if recursive and _BIG_TREE.match(target.strip("'\" ")):
                    return Decision(REFUSE, "a recursive delete of a whole tree; send the exact items to the "
                                            "Recycle Bin instead")
            return Decision(ASK, "deletes files (the Recycle Bin is the safe way)")
        if name in ("move-item", "rename-item", "copy-item", "new-item", "set-content", "add-content",
                    "out-file", "tee-object", "export-csv", "export-clixml", "expand-archive", "compress-archive",
                    "clear-content", "set-item"):
            dest = (_named(cmd, "-destination", "-destinationpath", "-filepath", "-outfile", "-literalpath", "-path")
                    if name not in ("move-item", "copy-item", "rename-item") else
                    _named(cmd, "-destination", "-newname"))
            plain = _plain_args(cmd)
            if not dest and plain:
                dest = plain[-1] if name in ("move-item", "copy-item", "rename-item", "expand-archive",
                                             "compress-archive") else plain[0]
            if name == "tee-object" and not _named(cmd, "-filepath", "-literalpath", "-path") and not plain:
                return Decision(RUN)                     # -Variable only
            if name == "new-item" and not dest:
                return Decision(ASK, "creates something I can't place")
            if name == "rename-item" and dest and not re.search(r"[\\/]", dest):
                source = _named(cmd, "-path", "-literalpath") or (plain[0] if plain else "")
                dest = str(Path(source).parent / dest) if source else dest
            decision = self.writing(dest, cwd) if dest else Decision(ASK, f"runs {cmd.raw}, writing I can't place")
            if name in ("move-item", "rename-item", "clear-content") and decision.kind == RUN:
                return Decision(ASK, "moves or empties files")
            return decision
        if name in ("start-process", "invoke-item"):
            target = (_named(cmd, "-filepath") or next(iter(_plain_args(cmd)), "")).strip("'\"")
            base = target.lower().rsplit("\\", 1)[-1]
            if base in _SCRIPTS or base.rsplit(".", 1)[-1] in ("ps1", "bat", "cmd", "vbs", "js", "py", "msi", "reg"):
                return Decision(ASK, f"starts {target}, which runs a script")
            return Decision(RUN)
        if name == "set-location" or name in _READ_CMDLETS:
            return Decision(RUN)
        if name in ("invoke-webrequest", "invoke-restmethod", "curl.exe", "wget.exe"):
            dest = _named(cmd, "-outfile", "-o", "--output")
            return self.writing(dest, cwd) if dest else Decision(RUN)    # sending is an _ASK_WORDS pattern
        if _COVERED.match(name):
            return Decision(RUN)                                          # its _ASK_WORDS pattern decides
        if name == "new-object":
            return Decision(RUN if not any(a.lower().startswith("-com") for a in args) else ASK,
                            "uses a COM object, which can do almost anything")
        verb = name.split("-", 1)[0] if "-" in name and not name.endswith((".exe", ".cmd", ".bat")) else ""
        if verb and verb in _READ_VERBS:
            return Decision(RUN)
        if name.startswith("out-string") or name in ("out-null", "out-host", "out-default"):
            return Decision(RUN)
        program = name.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]
        if ("\\" in cmd.raw or "/" in cmd.raw) and not _SYSTEM_BIN.match(cmd.raw):
            return Decision(ASK, f"runs {cmd.raw}, a program outside the system folders")
        short = program.removesuffix(".exe") if program.endswith(".exe") and program not in _READ_SUBCOMMANDS else program
        if short in _SCRIPTS or program in _SCRIPTS:
            if short in ("python", "python3", "py", "node", "pwsh", "powershell") and not _plain_args(cmd) \
                    and any(a.lower() in ("--version", "-v", "-version") for a in args):
                return Decision(RUN)
            return Decision(ASK, f"runs a {short} script, which could change anything")
        for key in (program, short, f"{short}.exe"):
            if key in _READ_SUBCOMMANDS and args:
                sub = args[0].lower()
                if sub in _READ_SUBCOMMANDS[key]:
                    return Decision(RUN)
                if key == "git" and (sub in _GIT_WRITES_CODE or not self.auto):
                    return Decision(ASK, f"runs git {sub}, which changes code in a repository")
                if key in ("nova", "winget", "pip", "npm") and not self.auto:
                    return Decision(ASK, f"runs {short} {sub}, which may change something")
                if key in ("nova", "winget", "pip", "npm"):
                    return Decision(RUN)
                return Decision(ASK, f"runs {short} {sub}, which may change something")
        if short in READ_ONLY or program in READ_ONLY or short in DESKTOP or program in DESKTOP:
            return Decision(RUN)
        if program.endswith((".ps1", ".bat", ".cmd", ".vbs")):
            return Decision(ASK, f"runs the script {cmd.raw}")
        return Decision(ASK, f"uses {cmd.raw}, which I don't know to be safe")


# -- does a command only look? -------------------------------------------------------------
# For saved automations (driver/promote.py): a command that only reads is a check, one that
# changes anything is an action, and an automation must check after its last action.
_NOVA_READS = {("sysindex", "find"), ("sysindex", "stats"), ("sysindex", "top"), ("sysindex", "dupes"),
               ("ui", "controls"), ("ui", "read"), ("macro", "list"), ("web", "status"), ("usage", ""),
               ("stats", ""), ("permissions", ""), ("models", ""), ("features", "")}


def _reads(cmd: Command) -> bool:
    name, args = cmd.name, cmd.args
    if cmd.redirects:
        return False
    if name in ("set-location", "push-location", "pop-location"):
        return True
    if name in _READ_CMDLETS and name not in ("tee-object", "set-variable", "remove-variable", "clear-variable",
                                              "import-module", "add-type", "new-object"):
        return True
    verb = name.split("-", 1)[0] if "-" in name and not name.endswith(".exe") else ""
    if verb in _READ_VERBS:
        return True
    program = name.rsplit("\\", 1)[-1].removesuffix(".exe")
    plain = [a for a in args if not a.startswith("-")]
    if program == "nova":
        first, second = (plain + ["", ""])[:2]
        return (first, second) in _NOVA_READS or (first, "") in _NOVA_READS
    if program == "git":
        return bool(args) and args[0].lower() in _READ_SUBCOMMANDS["git"] - {"branch", "remote", "config"}
    for key in (program, f"{program}.exe"):
        if key in _READ_SUBCOMMANDS and args and key not in ("netsh",):
            return args[0].lower() in _READ_SUBCOMMANDS[key]
    if program == "netsh":
        return not re.search(r"\b(?:set|add|delete|reset|connect|disconnect)\b", " ".join(args), re.I)
    return program in READ_ONLY


def reads_only(command: str) -> bool:
    """True when nothing in the command changes anything: every part of it only looks.
    Unknown programs, redirects into files and anything the policy would ask about all
    count as changing something."""
    command = (command or "").strip()
    if not command or any(p.search(command) for p, _, _ in _ASK_WORDS):
        return False
    found = commands(command)
    return bool(found) and all(_reads(c) for c in found)
