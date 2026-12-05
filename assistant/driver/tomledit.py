"""Read and change one value in a TOML file without losing a single comment.

Nova's config.toml and its automations are mostly comments, so rewriting a file through
a parser (which drops them) is not an option, and a new dependency (tomlkit) was not
worth it for what the driver needs: one `key = value` line, changed in place, its
trailing comment kept. The result is parsed again with tomllib before it is written,
and must read back the value that was set, or nothing is written.

Values the line editor won't touch: one that spans several lines (a long array, a
triple-quoted string). Those go through edit_file with the exact text instead.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Any


class TomlEditError(ValueError):
    pass


_BARE = re.compile(r"^[A-Za-z0-9_-]+$")
_HEADER = re.compile(r"^\s*\[\s*([^\[\]]+?)\s*\]\s*(?:#.*)?$")
_ARRAY_HEADER = re.compile(r"^\s*\[\[")


def _split_key(dotted: str) -> list[str]:
    parts = [p.strip() for p in dotted.split(".")]
    if not parts or any(not p for p in parts):
        raise TomlEditError(f"not a key: {dotted!r}")
    return parts


def _header_parts(header: str) -> list[str]:
    return [p.strip().strip('"').strip("'") for p in header.split(".")]


def get(path: str | Path, dotted: str) -> Any:
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    node: Any = data
    for part in _split_key(dotted):
        if not isinstance(node, dict) or part not in node:
            raise TomlEditError(f"{dotted} is not set in {Path(path).name}")
        node = node[part]
    return node


def render(value: Any) -> str:
    """A TOML literal for a plain value: string, number, boolean, or a flat list of them."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)   # a JSON string is a valid TOML basic string
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(render(v) for v in value) + "]"
    raise TomlEditError(f"can't write a {type(value).__name__} as one TOML line")


def parse_value(text: str) -> Any:
    """What the brain passed: a TOML literal ("15", "true", '"sonnet"', "[1, 2]"), else
    taken as a plain string."""
    try:
        return tomllib.loads(f"v = {text}")["v"]
    except tomllib.TOMLDecodeError:
        return text


def _value_end(line: str, start: int) -> int:
    """Where the value that starts at `start` ends: before a trailing comment, outside quotes."""
    quote = ""
    i = start
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            break
        i += 1
    end = i
    while end > start and line[end - 1] in " \t":
        end -= 1
    return end


def set_value(path: str | Path, dotted: str, value: Any) -> str:
    """Set one key. Returns a one-line description of the change."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    *table, key = _split_key(dotted)
    lines = text.splitlines(keepends=True)
    current: list[str] = []
    in_table = not table
    table_found = not table
    last_key_line = None
    key_line = re.compile(rf"^(\s*)({re.escape(key)}|\"{re.escape(key)}\")(\s*=\s*)")
    for index, line in enumerate(lines):
        if _ARRAY_HEADER.match(line):
            in_table = False
            continue
        header = _HEADER.match(line)
        if header:
            current = _header_parts(header.group(1))
            in_table = current == table
            table_found = table_found or in_table
            if in_table:
                last_key_line = index
            continue
        if not in_table:
            continue
        if line.strip() and not line.lstrip().startswith("#"):
            last_key_line = index
        found = key_line.match(line)
        if found:
            start = found.end()
            end = _value_end(line.rstrip("\n"), start)
            old = line[start:end]
            if old.count("[") != old.count("]") or old.startswith(('"""', "'''")):
                raise TomlEditError(f"{dotted} spans several lines; change it with edit_file")
            lines[index] = line[:start] + render(value) + line[end:]
            return _write(path, "".join(lines), dotted, value, f"{dotted}: {old.strip()} -> {render(value)}")
    new_line = f"{key} = {render(value)}\n"
    if not table_found:
        block = ("" if text.endswith("\n\n") or not text else "\n") + f"[{'.'.join(table)}]\n{new_line}"
        updated = text + ("" if text.endswith("\n") or not text else "\n") + block
    elif last_key_line is None:
        updated = new_line + text
    else:
        lines.insert(last_key_line + 1, new_line)
        updated = "".join(lines)
    return _write(path, updated, dotted, value, f"{dotted}: added {render(value)}")


def _write(path: Path, updated: str, dotted: str, value: Any, summary: str) -> str:
    try:
        data = tomllib.loads(updated)
    except tomllib.TOMLDecodeError as exc:
        raise TomlEditError(f"the change would break {path.name} ({exc}); nothing written") from exc
    node: Any = data
    for part in _split_key(dotted):
        node = node.get(part) if isinstance(node, dict) else None
    if node != (list(value) if isinstance(value, tuple) else value):
        raise TomlEditError(f"{dotted} would not read back as {render(value)}; nothing written")
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(updated)
        os.chmod(tmp, path.stat().st_mode & 0o777)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return summary
