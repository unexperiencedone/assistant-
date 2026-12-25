"""A command, said as one short line: what asking for a yes sounds like.

The question panel shows the whole command. Out loud, Nova says what it would do in a
few plain words ("May I delete notes.txt?"), never the command itself: the owner
(2026-12-05) "it must not read the whole equation, just a summary of one line".
The line is read by the policy's own PowerShell reader, so the two agree on what it does.
"""

from __future__ import annotations

import re

from .policy import Command, _named, _plain_args, commands

MAX_NAMES = 2
MAX_CHARS = 70


def _names(paths: list[str]) -> str:
    """Up to two short names, the rest counted: "a.txt, b.txt and 3 more"."""
    # A variable ($_, $file) is no name to say: those count as "some files".
    names = [re.split(r"[\\/]", p.rstrip("\\/"))[-1] or p for p in paths if p and not p.startswith("$")]
    if not names:
        return "some files"
    shown = " and ".join(names[:MAX_NAMES]) if len(names) <= MAX_NAMES else ", ".join(names[:MAX_NAMES])
    more = len(names) - MAX_NAMES
    return f"{shown} and {more} more" if more > 0 else shown


def _part(cmd: Command) -> str:
    """The plain-words action for one command, or ""."""
    name, plain = cmd.name, _plain_args(cmd)
    program = name.rsplit("\\", 1)[-1].removesuffix(".exe")
    if name == "remove-item":
        return f"delete {_names(plain or [_named(cmd, '-path', '-literalpath')])}"
    if name == "move-item":
        dest = _named(cmd, "-destination") or (plain[-1] if len(plain) > 1 else "")
        source = [p for p in plain if p != dest] or [_named(cmd, "-path", "-literalpath")]
        return f"move {_names(source)} to {_names([dest])}" if dest else f"move {_names(source)}"
    if name == "rename-item":
        return f"rename {_names(plain[:1] or [_named(cmd, '-path')])}"
    if name == "copy-item":
        dest = _named(cmd, "-destination") or (plain[-1] if len(plain) > 1 else "")
        source = [p for p in plain if p != dest] or [_named(cmd, "-path", "-literalpath")]
        return f"copy {_names(source)} to {_names([dest])}" if dest else f"copy {_names(source)}"
    if name == "new-item":
        return f"create {_names(plain[:1] or [_named(cmd, '-path', '-name')])}"
    if name in ("set-content", "add-content", "out-file", "clear-content", "export-csv", "tee-object"):
        target = _named(cmd, "-path", "-filepath", "-literalpath") or (plain[0] if plain else "")
        return f"{'empty' if name == 'clear-content' else 'write to'} {_names([target])}"
    if "sendtorecyclebin" in cmd.text.lower():
        found = re.findall(r"(?:deletefile|deletedirectory)\(\s*['\"]([^'\"]+)", cmd.text, re.I)
        return f"move {_names(found)} to the Recycle Bin"
    if name in ("stop-process", "taskkill"):
        target = _named(cmd, "-name", "/im") or (plain[0] if plain else "")
        return f"stop {_names([target])}" if target and not target.isdigit() else "stop a running program"
    if program == "git" and cmd.args:
        return f"run git {cmd.args[0]}"
    if name in ("invoke-webrequest", "invoke-restmethod") or program in ("curl", "wget"):
        url = next((a for a in cmd.args if "://" in a), "")
        host = re.sub(r"^\w+://([^/]+).*$", r"\1", url) if url else "the internet"
        return f"send data to {host}"
    if name == "send-mailmessage":
        return "send an email"
    if name == "stop-computer" or program == "shutdown":
        return "shut the laptop down"
    if name == "restart-computer":
        return "restart the laptop"
    if re.fullmatch(r"(?:start|stop|restart|set)-service", name):
        target = _named(cmd, "-name") or (plain[0] if plain else "a service")
        return f"{name.split('-')[0]} the {target} service"
    if program in ("python", "python3", "py", "node", "powershell", "pwsh", "cmd", "wscript", "cscript"):
        script = next((a for a in plain if not a.startswith("/")), "")
        kind = {"python": "Python", "python3": "Python", "py": "Python", "node": "JavaScript",
                "powershell": "PowerShell", "pwsh": "PowerShell", "cmd": "command prompt"}.get(program, program)
        return f"run the {kind} script {_names([script])}" if script and "-c" not in cmd.args and "/c" not in cmd.args \
            else f"run a short {kind} script"
    if program == "nova" and cmd.args[:1] == ["root"]:
        return f"do {' '.join(cmd.args[1:2]) or 'an administrator task'} as administrator"
    if program in ("winget", "choco", "scoop", "pip", "npm", "msiexec") or name.startswith(("install-", "uninstall-")):
        verb = (cmd.args[:1] or [""])[0].lower()
        what = [a for a in plain[1:] if not a.startswith("-")][:2] or [_named(cmd, "--id", "-name")]
        said = "install" if verb == "install" or name.startswith("install-") else \
            "remove" if verb in ("uninstall", "remove") or name.startswith("uninstall-") else "change"
        return f"{said} {_names([w for w in what if w]) if any(what) else 'software'}"
    if re.search(r"-itemproperty$|^reg$", name) or (program == "reg" and cmd.args):
        return "change a registry setting"
    if name in ("invoke-expression", "invoke-command"):
        return "run code built from text"
    if name == "start-process":
        target = _named(cmd, "-filepath") or (plain[0] if plain else "")
        return f"open {_names([target])}"
    if cmd.redirects:
        return f"write to {_names(cmd.redirects)}"
    return f"run {cmd.raw or name}"


def one_line(what: str, why: str = "") -> str:
    """What Nova would do, in plain words, short enough to say in one breath."""
    match = re.fullmatch(r"run `(.*)`", what or "", re.S)
    if not match:
        # "edit C:\long\path\app.py", "set ui.hide in C:\x\config.toml": names, not paths.
        said = re.sub(r"(?:[A-Za-z]:)?[\\/][^\s,]+|~[\\/][^\s,]+",
                      lambda m: re.split(r"[\\/]", m.group(0).rstrip("\\/"))[-1], what or "")
        return said[:MAX_CHARS]
    actions: list[str] = []
    for cmd in commands(match.group(1)):
        action = _part(cmd)
        if cmd.redirects and (not action or action.startswith("run ")):
            action = f"write to {_names(cmd.redirects)}"
        if action and action not in actions:
            actions.append(action)
    gits = [a[len("run git "):] for a in actions if a.startswith("run git ")]
    if len(gits) > 1:
        first = actions.index(f"run git {gits[0]}")
        actions = [a for a in actions if not a.startswith("run git ")]
        actions.insert(first, "run git " + ", ".join(gits[:-1]) + f" and {gits[-1]}")
    # The risky part first: "delete notes.txt", not "run Get-ChildItem and delete notes.txt".
    risky = [a for a in actions if not a.startswith(("run ", "create ", "open "))] or actions
    said = risky[0] if risky else "run a command"
    if len(risky) > 1:
        said += " and more"
    return said[:MAX_CHARS]
