"""What the driver may run: every command is classified before it reaches bash.

    run      read-only, a desktop action, or a write inside the task's own folders
    ask      deletes or moves files, stops a process, installs, pushes, sends, needs
             root, writes elsewhere, or a program the policy doesn't know
    refuse   sudo and friends, recursive deletes of big trees, piping the network into
             a shell, writing system folders, force-pushing, wiping disks, and reading
             secrets (.env, Nova's token, SSH keys, key files)

A compound command (`a && b | c`, `$(d)`) is as strict as its strictest part. This is a
seatbelt, not a sandbox: `permissions.py` stays the authority, nothing here changes a
permission, and anything unclear is asked rather than guessed.
"""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

RUN, ASK, REFUSE = "run", "ask", "refuse"
_ORDER = {RUN: 0, ASK: 1, REFUSE: 2}


@dataclass
class Decision:
    kind: str
    reason: str = ""

    def __bool__(self) -> bool:
        return self.kind == RUN


# Files no command may read or touch, whatever else it does.
SECRET_PATH = re.compile(
    r"(?:^|[/\s'\"=])(?:\.env(?:\.[\w.-]+)?|nova_token|keys\.env|\.git-credentials|credentials(?:\.json)?|"
    r"id_(?:rsa|ed25519|ecdsa|dsa)(?:\.pub)?|\.netrc|\.pgpass|[\w.-]*\.(?:pem|key|p12|pfx|kdbx)|"
    r"\.ssh(?:/|$)|\.gnupg(?:/|$)|secrets?\.(?:json|ya?ml|toml))(?=$|[\s'\";|&)])", re.I)
_SAFE_ENV_EXAMPLE = re.compile(r"\.env\.(?:example|sample|template)\b", re.I)

_REFUSE = [
    (re.compile(r"(?:^|\s)(?:sudo|su|doas|pkexec)(?:\s|$)"), "root goes through `nova linux root <action>`, never sudo"),
    (re.compile(r"\b(?:curl|wget|fetch)\b[^|]*\|\s*(?:sudo\s+)?(?:ba|z|da|k)?sh\b"), "piping a download into a shell"),
    (re.compile(r"\bmkfs(?:\.\w+)?\b|\bdd\b[^|;&]*\bof=/dev/|\bwipefs\b|\bshred\b"), "wipes a disk or a file for good"),
    (re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}"), "a fork bomb"),
    (re.compile(r"\bgit\s+push\b[^;&|]*(?:\s--force(?:-with-lease)?\b|\s-f\b)"), "force-pushing rewrites history"),
    (re.compile(r"\bgit\s+(?:reset\s+--hard|clean\s+-[a-z]*f|checkout\s+(?:--\s+)?\.)(?:\s|$)"), "throws away uncommitted work"),
    (re.compile(r"\bchmod\s+(?:-R\s+)?[0-7]*777\s+/(?:\s|$)|\bchown\s+-R\b[^;&|]*\s/(?:\s|$)"), "changes the whole system"),
]
_SYSTEM_WRITE = re.compile(r"(?:>>?|\btee\s+(?:-a\s+)?|\b(?:cp|mv|install|ln)\b[^;&|]*\s)\s*/(?:etc|usr|boot|sys|proc|bin|sbin|lib|lib64|opt|var)/")
_RM = re.compile(r"(?:^|[\s;&|(])rm\s")
_RM_RECURSIVE_BIG = re.compile(r"(?:^|[\s;&|(])rm\s+(?:-[a-zA-Z]*[rR][a-zA-Z]*\s+|--recursive\s+)+(?:[^;&|]*?\s)?"
                               r"(?:/|~|\$HOME|/home/[^/\s]+|\.\.?|\*)(?:/)?(?:\s|$)")

# Programs that only read or report.
READ_ONLY = {
    "ls", "cat", "head", "tail", "less", "wc", "grep", "rg", "find", "file", "stat", "du", "df", "free", "pwd",
    "echo", "printf", "date", "whoami", "id", "uname", "uptime", "which", "command", "type", "env", "printenv",
    "ps", "pgrep", "ss", "lsblk", "lscpu", "lsusb", "lspci", "ip", "jq", "sort", "uniq", "cut", "tr", "awk",
    "sed", "diff", "cmp", "md5sum", "sha256sum", "basename", "dirname", "realpath", "readlink", "test", "true",
    "false", "sleep", "xdg-user-dir", "journalctl", "systemctl", "loginctl", "hostnamectl", "timedatectl",
    "seq", "column", "nl", "tac", "tree", "fzf", "base64", "xargs", "cd", "export", "set", "[", "time",
    # inspectors that only report (owner's test, 2026-12-05: five questions in a row for these)
    "last", "lastb", "lastlog", "who", "w", "users", "utmpdump", "strings", "xxd", "hexdump", "od", "getent",
    "hostname", "nproc", "locale", "lsb_release", "lsmod", "lsof", "dmesg", "sensors", "upower", "inxi",
    "apt-cache", "dpkg-query", "whereis", "vmstat", "iostat", "mpstat", "nvidia-smi", "findmnt", "lsattr",
    "top", "tail", "zcat", "zgrep", "bc", "cal", "ncal", "uname", "groups", "stty", "tput",
}
# Where a program may live and still count by its name: `/tmp/x/ls` is not the ls.
_SYSTEM_BIN = ("/usr/bin/", "/bin/", "/usr/sbin/", "/sbin/", "/usr/local/bin/")
# Files that are code: writing one is asked in auto mode, like a delete (owner, 2026-12-05:
# "run commands until they are delete or write to some code").
CODE_SUFFIXES = {
    ".py", ".pyw", ".ipynb", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".vue", ".svelte", ".sh", ".bash",
    ".zsh", ".fish", ".c", ".h", ".cc", ".cpp", ".hpp", ".rs", ".go", ".java", ".kt", ".swift", ".rb", ".php",
    ".cs", ".lua", ".pl", ".r", ".sql", ".html", ".css", ".scss", ".dart", ".scala", ".ex", ".exs", ".zig",
}
# Programs that act on the desktop: the reason the driver exists.
DESKTOP = {
    "xdg-open", "gtk-launch", "gio", "wpctl", "pactl", "playerctl", "gsettings", "notify-send", "nmcli",
    "gnome-control-center", "gnome-extensions", "setsid", "nohup", "code", "google-chrome", "spotify",
    "nautilus", "gnome-text-editor", "loupe", "evince", "totem", "mkdir", "touch", "cp", "ln",
}
# Sub-commands that are read-only even though the program can change things.
_READ_SUBCOMMANDS = {
    "git": {"status", "log", "diff", "show", "branch", "remote", "rev-parse", "ls-files", "grep", "blame", "config"},
    "systemctl": {"status", "show", "is-active", "is-enabled", "list-units", "list-timers", "cat"},
    "gio": {"info", "list", "mime", "open"},
    "gsettings": {"get", "list-keys", "list-schemas", "list-recursively", "range", "describe", "set", "reset"},
    "nmcli": {"device", "general", "radio", "-t", "-f", "connection"},
    "nova": {"sysindex", "ui", "web", "macro", "media", "memory", "schedule", "usage", "stats", "permissions",
             "--help", "-h", "help", "voice-check", "models", "driver"},
    "apt": {"list", "show", "search", "policy", "depends", "rdepends"},
    "dpkg": {"-l", "-L", "-s", "-S", "-p", "--list", "--listfiles", "--status", "--search", "--get-selections"},
    "snap": {"list", "info", "find", "version", "connections", "services"},
    "flatpak": {"list", "info", "search", "remotes"},
    "dconf": {"read", "list", "dump"},
    "bluetoothctl": {"show", "devices", "info", "list", "paired-devices"},
    "xdg-mime": {"query"},
    "resolvectl": {"status", "query", "dns"},
}
# Git sub-commands that rewrite files in the working tree: writing code.
_GIT_WRITES_CODE = {"checkout", "restore", "switch", "reset", "pull", "apply", "am", "cherry-pick", "revert", "clean",
                    "mv", "rm", "stash", "merge", "rebase", "commit", "push", "tag", "init", "clone"}
# (pattern, reason, still asked in auto mode). Auto asks only what deletes or writes code,
# plus what AGENTS.md says to ask about whatever the mode (sending, ending the session).
_ASK_WORDS = [
    (re.compile(r"(?:^|\s)(?:mv|rmdir|unlink|trash-put)\s|\bgio\s+(?:trash|remove|move|rename)\b"), "moves or deletes files", True),
    (re.compile(r"\b(?:kill|pkill|killall|xkill)\b"), "stops a process", False),
    (re.compile(r"\b(?:apt|apt-get|dpkg|snap|flatpak|pip3?|pipx|npm|pnpm|yarn|cargo|gem)\s+(?:install|remove|uninstall|purge|i|add)\b"), "installs or removes software", False),
    (re.compile(r"\bnova\s+linux\s+root\b"), "needs administrator rights (GNOME will ask for the password)", False),
    (re.compile(r"\bgit\s+(?:push|commit|merge|rebase|tag|stash\s+drop)\b"), "changes a git repository's history", True),
    (re.compile(r"\b(?:curl|wget|http)\b[^;&|]*(?:\s-X\s*(?:POST|PUT|PATCH|DELETE)|\s--data|\s-d\s|\s-F\s|--upload-file)"), "sends data to the internet", True),
    (re.compile(r"\b(?:mail|sendmail|mutt|msmtp)\b"), "sends mail", True),
    (re.compile(r"\b(?:shutdown|reboot|poweroff|halt)\b|\bsystemctl\s+(?:suspend|hibernate|poweroff|reboot)\b|\bloginctl\s+(?:terminate|kill)"), "ends the session", True),
    (re.compile(r"\bsystemctl\s+(?:--user\s+)?(?:start|stop|restart|enable|disable|mask|kill)\b"), "starts or stops a service", False),
    (re.compile(r"\bnmcli\b[^;&|]*\b(?:up|down|delete|modify|add)\b|\bnmcli\s+radio\b[^;&|]*\boff\b"), "changes the network", False),
    (re.compile(r"\bcrontab\s+-[er]\b"), "changes scheduled jobs", False),
    (re.compile(r"\bfind\b[^;&|]*\s-(?:delete|exec|execdir|ok)\b"), "deletes or runs commands through find", True),
    (re.compile(r"\bnova\s+web\b[^;&|]*--submit\b"), "submits a form on a web page", True),
]
_SPLIT = re.compile(r"\|\||&&|;|\||\n|(?<![>&])&(?![>&])")
_SUBST = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")


def split_outside_quotes(command: str) -> list[str]:
    """The simple commands in a line, split at ; && || | & and newlines outside quotes.
    A regex split broke `grep "dsa\\|data"` in two, the halves failed to parse, and every
    such search was asked about (20 questions in eight minutes, 2026-12-05)."""
    parts: list[str] = []
    start = index = 0
    quote = ""
    while index < len(command):
        ch = command[index]
        if quote:
            if ch == "\\" and quote == '"':
                index += 2
                continue
            if ch == quote:
                quote = ""
            index += 1
            continue
        if ch == "\\":
            index += 2
            continue
        if ch in "'\"":
            quote = ch
            index += 1
            continue
        found = _SPLIT.match(command, index)
        if found and found.end() > index:
            parts.append(command[start:index])
            start = index = found.end()
            continue
        index += 1
    parts.append(command[start:])
    return [p.strip() for p in parts if p.strip()]


_REDIRECT = re.compile(r"(?<![<&0-9])(?:\d?>>?|&>)\s*([^\s;&|]+)")


def _strictest(*decisions: Decision) -> Decision:
    return max(decisions, key=lambda d: _ORDER[d.kind]) if decisions else Decision(RUN)


def mentions_secret(text: str) -> bool:
    cleaned = _SAFE_ENV_EXAMPLE.sub(" ", text)
    return bool(SECRET_PATH.search(cleaned))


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


class Policy:
    """`auto` (inside Nova, `[driver] auto`): run everything except deleting, writing code,
    and the few things asked whatever the mode. Not auto (`nova driver`): ask anything
    unknown or written outside the task's folders."""

    def __init__(self, write_roots: list[str | Path] | None = None, auto: bool = False) -> None:
        roots = write_roots or []
        self.write_roots = [Path(os.path.expanduser(str(r))).resolve() for r in roots]
        self.free_tmp = True   # /tmp is scratch space: writes there are never asked
        self.auto = auto

    # -- paths ---------------------------------------------------------------------------
    def writable(self, path: str | Path, cwd: str | Path = ".") -> bool:
        target = Path(os.path.expanduser(str(path)))
        if not target.is_absolute():
            target = Path(cwd) / target
        try:
            target = target.resolve()
        except OSError:
            return False
        if str(target) == "/dev/null" or (self.free_tmp and target.parts[:2] == ("/", "tmp")):
            return True
        return any(target == root or root in target.parents for root in self.write_roots)

    def reading(self, path: str) -> Decision:
        if mentions_secret(f" {path} "):
            return Decision(REFUSE, f"{path} holds secrets (keys, tokens, passwords)")
        return Decision(RUN)

    def writing(self, path: str, cwd: str | Path = ".") -> Decision:
        if mentions_secret(f" {path} "):
            return Decision(REFUSE, f"{path} holds secrets")
        if _SYSTEM_WRITE.search(f"> {path}") or str(path).startswith(("/etc/", "/usr/", "/boot/", "/sys/")):
            return Decision(REFUSE, "system folders are changed only through `nova linux root`")
        if self.auto:
            target = Path(os.path.expanduser(str(path)))
            target = target if target.is_absolute() else Path(cwd) / target
            try:
                target = target.resolve()
            except OSError:
                return Decision(ASK, f"writes {path}, which I can't place")
            if str(target) == "/dev/null":
                return Decision(RUN)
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
        if mentions_secret(command):
            return Decision(REFUSE, "it touches a file that holds secrets (.env, a token, a key)")
        for pattern, reason in _REFUSE:
            if pattern.search(command):
                return Decision(REFUSE, reason)
        if _SYSTEM_WRITE.search(command):
            return Decision(REFUSE, "system folders are changed only through `nova linux root`")
        if _RM_RECURSIVE_BIG.search(command):
            return Decision(REFUSE, "a recursive delete of a whole tree; use `gio trash` on the exact paths")
        decisions = [Decision(ASK, reason) for pattern, reason, always in _ASK_WORDS
                     if pattern.search(command) and (always or not self.auto)]
        if _RM.search(command):
            decisions.append(Decision(ASK, "deletes files (the Trash is `gio trash <path>`)"))
        decisions += [self._part(part, cwd) for part in self._parts(command)]
        for target in _REDIRECT.findall(command):
            decisions.append(self.writing(target, cwd))
        return _strictest(*decisions)

    def _parts(self, command: str) -> list[str]:
        inner = [a or b for a, b in _SUBST.findall(command)]
        outer = _SUBST.sub(" ", command)
        parts = split_outside_quotes(outer)
        for piece in inner:
            parts.extend(split_outside_quotes(piece))
        return parts

    def _part(self, part: str, cwd: str | Path) -> Decision:
        try:
            words = shlex.split(part, comments=True)
        except ValueError:
            return Decision(ASK, "uses quoting I can't read")
        while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
            words = words[1:]   # FOO=bar cmd
        if not words:
            return Decision(RUN)
        program = os.path.basename(words[0])
        if "/" in words[0] and not words[0].startswith(_SYSTEM_BIN):
            # A program by path is judged as itself, not by its name: `/tmp/x/ls` is not ls.
            return Decision(ASK, f"runs {words[0]}, a program outside the system folders")
        if program in ("setsid", "nohup", "time", "env", "timeout", "nice", "xargs") and len(words) > 1:
            rest = words[1:]
            if program == "timeout" and rest and re.match(r"^\d", rest[0]):
                rest = rest[1:]
            while rest and rest[0].startswith("-"):
                rest = rest[1:]
            if rest and program != "env":
                return self._part(shlex.join(rest), cwd)
        if program == "sed" and any(w == "-i" or w.startswith("-i") for w in words[1:]):
            files = [w for w in words[1:] if not w.startswith("-") and not re.match(r"^s.|^/|^\d", w)]
            return _strictest(*(self.writing(f, cwd) for f in files[-1:])) if files else Decision(ASK, "edits files in place")
        if program in ("cp", "ln", "install") and len(words) > 2:
            return self.writing(words[-1], cwd)
        if program in ("mkdir", "touch") and len(words) > 1:
            return _strictest(*(self.writing(w, cwd) for w in words[1:] if not w.startswith("-")))
        if program == "tee":
            return _strictest(*(self.writing(w, cwd) for w in words[1:] if not w.startswith("-")))
        if program in _READ_SUBCOMMANDS and len(words) > 1:
            sub = words[1]
            if sub in _READ_SUBCOMMANDS[program] or program in ("nmcli",):
                return Decision(RUN)
            if program == "git" and (sub in _GIT_WRITES_CODE or not self.auto):
                return Decision(ASK, f"runs git {sub}, which changes code in a repository")
            if program in ("nova", "systemctl") and not self.auto:
                return Decision(ASK, f"runs {program} {sub}, which may change something")
        if program in READ_ONLY or program in DESKTOP:
            return Decision(RUN)
        if program in ("python", "python3", "node", "bash", "sh", "zsh", "perl", "ruby") and len(words) > 1:
            # Asked in every mode: a script can delete or write code where the policy can't see it.
            return Decision(ASK, f"runs a {program} script, which could change anything")
        if self.auto:
            return Decision(RUN)
        return Decision(ASK, f"uses {program}, which I don't know to be safe")


# -- does a command only look? -------------------------------------------------------------
# For saved automations (driver/promote.py): a command that only reads is a check, one that
# changes anything is an action, and an automation must check after its last action.
_READ_VERBS = {
    "wpctl": {"get-volume", "status", "inspect"},
    "pactl": {"list", "info", "get-default-sink", "get-default-source", "get-sink-volume", "get-sink-mute"},
    "playerctl": {"status", "metadata", "position", "-l", "--list-all"},
    "gsettings": {"get", "list-keys", "list-schemas", "list-recursively", "range", "describe", "writable"},
    "gio": {"info", "list", "mime"},
    "git": _READ_SUBCOMMANDS["git"] - {"branch", "remote", "config"},
    "systemctl": _READ_SUBCOMMANDS["systemctl"],
}
_NOVA_READS = {("sysindex", "find"), ("sysindex", "stats"), ("sysindex", "top"), ("sysindex", "dupes"),
               ("ui", "controls"), ("ui", "read"), ("macro", "list"), ("web", "status"), ("usage", ""),
               ("stats", ""), ("permissions", ""), ("models", "")}
_NMCLI_ACTS = {"up", "down", "connect", "disconnect", "delete", "modify", "add", "on", "off", "rescan", "reload",
               "edit", "import", "reapply", "set"}


def _part_reads(part: str) -> bool:
    try:
        words = shlex.split(part, comments=True)
    except ValueError:
        return False
    while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
        words = words[1:]
    if not words:
        return True
    program = os.path.basename(words[0])
    if program in ("time", "timeout", "nice", "env", "xargs") and len(words) > 1:
        rest = words[1:]
        if program == "timeout" and re.match(r"^\d", rest[0]):
            rest = rest[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[1:]
        return _part_reads(shlex.join(rest)) if rest else True
    args = [w for w in words[1:] if not w.startswith("-")]
    if program == "nova":
        first, second = (args + ["", ""])[:2]
        return (first, second) in _NOVA_READS or (first, "") in _NOVA_READS
    if program == "nmcli":
        return not any(w in _NMCLI_ACTS for w in words[1:])
    if program in _READ_VERBS:
        verbs = _READ_VERBS[program]
        return words[1] in verbs if len(words) > 1 and words[1] in verbs else bool(args and args[0] in verbs)
    if program == "sed":
        return not any(w.startswith("-i") for w in words[1:])
    return program in READ_ONLY and program not in ("xargs", "env", "time")


def reads_only(command: str) -> bool:
    """True when nothing in the command changes anything: every part of it only looks.
    Unknown programs, redirects into files and anything the policy would ask about all
    count as changing something."""
    command = (command or "").strip()
    if not command or any(p.search(command) for p, _, _ in _ASK_WORDS) or _RM.search(command):
        return False
    if any(target != "/dev/null" for target in _REDIRECT.findall(command)):
        return False
    return all(_part_reads(part) for part in Policy()._parts(command))
