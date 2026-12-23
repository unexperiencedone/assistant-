"""The config.toml that ships in a download: the owner's file with the owner taken out.

A stranger's first start must not read their windows, answer on their network, or look for
folders that only exist on one laptop. Everything here can be switched on again in the file
itself. Run by the release workflow:

    python packaging/public_config.py <config.toml or a system's AGENTS.md> <where to write it>
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

OFF = {
    "showcase": {"enabled": False, "roots": [], "ignore": []},   # drafts posts from one person's projects
    "articles": {"enabled": False, "portfolio": ""},
    "video": {"enabled": False, "folder": ""},
    "skills": {"paths": ["~/.claude/skills", ".claude/skills"]},
    "phone": {"enabled": False, "host": ""},
    "afterthought": {"enabled": False, "watch_all": False},                          # reads window text and the clipboard
    "awareness": {"watch_on_start": False},                      # records window titles; a button starts it
    "proactive": {"roots": [], "brief_daily": False, "work": False},
    "today": {"mail_on_first_open": False, "place": "Delhi", "lat": 28.61, "lon": 77.21},
    "ambient": {"place": "Delhi"},
    "driver": {"auto": False},                                   # installs and unknown commands are asked first
    "ui": {"host": "127.0.0.1"},
    "assistant": {"wake_word_optional": False},                  # needs an enrolled voice
}
EMPTIED = ("showcase.demos", "showcase.logins")


def _toml(value: object) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml(item) for item in value) + "]"
    return f'"{value}"'


def public(text: str) -> str:
    def body(name: str) -> re.Match[str]:
        found = re.search(rf"(?ms)^\[{re.escape(name)}\]\n(.*?)(?=^\[|\Z)", text)
        if found is None:
            raise SystemExit(f"config.toml has no [{name}] section any more: fix packaging/public_config.py")
        return found

    for name, values in OFF.items():
        match = body(name)
        block = match.group(1)
        for key, value in values.items():
            # A list may run over several lines; its closing bracket starts one of its own.
            block, count = re.subn(rf"(?ms)^{key}\s*=\s*(?:\[\n.*?^\]|[^\n]*)", f"{key} = {_toml(value)}", block, count=1)
            if not count:
                block = f"{key} = {_toml(value)}\n{block}"
        text = text[: match.start(1)] + block + text[match.end(1):]
    for name in EMPTIED:
        match = body(name)
        text = text[: match.start(1)] + "\n" + text[match.end(1):]
    read = tomllib.loads(text)
    for name, values in OFF.items():
        for key, value in values.items():
            if read[name][key] != value:
                raise SystemExit(f"[{name}] {key} didn't change")
    return text


def public_notes(text: str) -> str:
    """A system's AGENTS.md for someone else's computer: the lines describing the owner's machine
    and folders go, so an agent there doesn't look for a home that isn't its own."""
    kept = [line for line in text.splitlines(keepends=True)
            if not line.startswith(("- Machine: ", "- Home is "))]
    if len(kept) == len(text.splitlines()):
        raise SystemExit("AGENTS.md no longer has its Machine line: fix packaging/public_config.py")
    return "".join(kept)


if __name__ == "__main__":
    source, target = Path(sys.argv[1]), Path(sys.argv[2])
    clean = public_notes if source.name == "AGENTS.md" else public
    target.write_text(clean(source.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    print(f"public copy: {target}")
