"""A command, said as one short line: what asking for a yes sounds like.

The question panel shows the whole command. Out loud, Nova says what it would do in a
few plain words ("May I delete notes.txt?"), never the command itself: the owner
(2026-12-05) "it must not read the whole equation, just a summary of one line".
"""

from __future__ import annotations

import os
import re
import shlex

MAX_NAMES = 2
MAX_CHARS = 70


def _names(paths: list[str]) -> str:
    """Up to two short names, the rest counted: "a.txt, b.txt and 3 more"."""
    names = [os.path.basename(p.rstrip("/")) or p for p in paths if p]
    if not names:
        return "some files"
    shown = " and ".join(names[:MAX_NAMES]) if len(names) <= MAX_NAMES else ", ".join(names[:MAX_NAMES])
    more = len(names) - MAX_NAMES
    return f"{shown} and {more} more" if more > 0 else shown


def _args(words: list[str]) -> list[str]:
    return [w for w in words[1:] if not w.startswith("-")]


def _part(words: list[str]) -> str:
    """The plain-words action for one simple command, or ""."""
    while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
        words = words[1:]
    if not words:
        return ""
    program = os.path.basename(words[0])
    if program in ("sudo", "setsid", "nohup", "time", "env", "nice", "timeout") and len(words) > 1:
        rest = words[1:]
        while rest and (rest[0].startswith("-") or re.match(r"^\d", rest[0])):
            rest = rest[1:]
        return _part(rest)
    args = _args(words)
    if program in ("rm", "rmdir", "unlink", "trash-put"):
        return f"delete {_names(args)}"
    if program == "gio" and args[:1] and args[0] in ("trash", "remove"):
        return f"move {_names(args[1:])} to the Trash" if args[0] == "trash" else f"delete {_names(args[1:])}"
    if program == "mv" and len(args) >= 2:
        return f"move {_names(args[:-1])} to {_names(args[-1:])}"
    if program == "find" and any(w in ("-delete", "-exec", "-execdir") for w in words):
        where = _names(args[:1]) if args and args[0] not in (".", "./") else "this folder"
        return f"delete files found in {where}" if "-delete" in words else f"run a command on files in {where}"
    if program in ("kill", "pkill", "killall"):
        return f"stop {_names(args)}" if program != "kill" else "stop a running program"
    if program == "git" and args:
        return f"run git {args[0]}"
    if program in ("curl", "wget", "http"):
        url = next((a for a in args if "://" in a), "")
        host = re.sub(r"^\w+://([^/]+).*$", r"\1", url) if url else "the internet"
        return f"send data to {host}"
    if program in ("mail", "sendmail", "mutt", "msmtp"):
        return "send an email"
    if program in ("shutdown", "poweroff", "halt"):
        return "shut the laptop down"
    if program == "reboot":
        return "restart the laptop"
    if program in ("python", "python3", "node", "bash", "sh", "zsh", "perl", "ruby"):
        script = next((a for a in args if not a.startswith("-")), "")
        kind = {"python3": "Python", "python": "Python", "node": "JavaScript"}.get(program, program)
        return f"run the {kind} script {os.path.basename(script)}" if script and "-c" not in words \
            else f"run a short {kind} script"
    if program == "sed" and any(w.startswith("-i") for w in words):
        return f"edit {_names(args[-1:])}"
    if program in ("cp", "ln", "install") and len(args) >= 2:
        return f"copy {_names(args[:-1])} to {_names(args[-1:])}"
    if program in ("mkdir", "touch"):
        return f"create {_names(args)}"
    if program == "nova" and args[:2] == ["linux", "root"]:
        return f"do {' '.join(args[2:3]) or 'an administrator task'} as administrator"
    if program in ("apt", "apt-get", "snap", "flatpak", "pip", "pip3", "pipx", "npm"):
        what = [a for a in args[1:]][:2]
        return f"{'install' if args[:1] == ['install'] else 'change'} {_names(what) if what else 'software'}"
    return f"run {program}"


_SEPARATORS = {";", "&&", "||", "&", "|", "\n"}
_REDIRECTS = {">", ">>", "&>", ">|"}


def _commands(command: str) -> list[tuple[list[str], list[str]]]:
    """The simple commands in a line, each with the files it redirects into. Quoted text
    stays whole (a `;` inside `python -c '...'` separates nothing), and what is piped into
    `head` or `grep` after the first command of a pipeline is not an action."""
    try:
        lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=";&|<>")
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError:
        tokens = command.split()
    found: list[tuple[list[str], list[str]]] = []
    words: list[str] = []
    written: list[str] = []
    piped = False
    expect_target = False
    for token in tokens:
        if expect_target:
            expect_target = False
            if token != "/dev/null" and not token.startswith("&"):
                written.append(token)
            continue
        if token in _REDIRECTS or re.fullmatch(r"\d?>>?", token):
            expect_target = True
            continue
        if re.fullmatch(r"\d?>&\d?|<", token):
            continue
        if token in _SEPARATORS or set(token) <= set(";&|"):
            if words and not piped:
                found.append((words, written))
            elif written and found:
                found[-1][1].extend(written)
            piped = token == "|" or (piped and token == "|")
            words, written = [], []
            continue
        words.append(token)
    if words and not piped:
        found.append((words, written))
    elif written and found:
        found[-1][1].extend(written)
    return found


def one_line(what: str, why: str = "") -> str:
    """What Nova would do, in plain words, short enough to say in one breath."""
    match = re.fullmatch(r"run `(.*)`", what or "", re.S)
    if not match:
        # "edit /long/path/app.py", "set ui.hide in /x/config.toml": the names, not the paths.
        said = re.sub(r"(?:~|\.{0,2})?/[^\s,]+", lambda m: os.path.basename(m.group(0).rstrip("/")), what or "")
        return said[:MAX_CHARS]
    command = match.group(1)
    actions: list[str] = []
    for words, written in _commands(command):
        action = _part(words)
        if written and (not action or action.startswith("run ")):
            action = f"write to {_names(written)}"
        if action and action not in actions:
            actions.append(action)
    gits = [a[len("run git "):] for a in actions if a.startswith("run git ")]
    if len(gits) > 1:
        first = actions.index(f"run git {gits[0]}")
        actions = [a for a in actions if not a.startswith("run git ")]
        actions.insert(first, "run git " + ", ".join(gits[:-1]) + f" and {gits[-1]}")
    # The risky part first: "delete notes.txt", not "run ls and delete notes.txt".
    risky = [a for a in actions if not a.startswith(("run ", "create "))] or actions
    said = risky[0] if risky else "run a command"
    if len(risky) > 1:
        said += " and more"
    return said[:MAX_CHARS]
