"""The directory of the owner's projects, kept in data/projects.json.

A project is *active* when it was opened or altered in the last 7 days (the owner's
definition, 2026-12-19). Both are read from what other programs already record, never
guessed from window titles:

    opened    VS Code's and Antigravity's workspace history; the owner's own Claude Code
              sessions (Nova's background `claude -p` runs don't count)
    altered   the last commit, and the newest changed or untracked file git reports. Ignored
              files are left out: Nova's own data/ folder changes every minute.

The hours are the time a project was open in front of the owner in any program (the activity
record, read through presence.py), joined with the moments other records hold: coding sessions,
files saved, and what git did. One minute counts once, however many of them saw it.

Two checkouts of one repository (a git worktree) are one project with two branches.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse

from ..publish.projects import SKIP_DIRS, discover
from ..secrets_guard import scrub
from . import presence

DAY = 86400.0
EDITOR_STORES = ("~/.config/Code/User/workspaceStorage", "~/.config/Antigravity/User/workspaceStorage")
EDITOR_HISTORY = ("~/.config/Code/User/History", "~/.config/Antigravity/User/History")
NOTE_FILES = ("TODO.md", "todo.md", "NOTES.md", "notes.md", "ROADMAP.md", "docs/TODO.md")
_OPEN_BOX = re.compile(r"^\s*[-*]\s+\[ \]\s+(.+)$", re.M)


def _git(folder: str | Path, *args: str) -> str:
    try:
        out = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout.rstrip("\n") if out.returncode == 0 else ""


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def editor_opens(stores: tuple[str, ...] = EDITOR_STORES) -> dict[str, float]:
    """Folder -> when an editor last had it open."""
    found: dict[str, float] = {}
    for store in stores:
        root = Path(store).expanduser()
        for note in root.glob("*/workspace.json") if root.is_dir() else ():
            try:
                uri = json.loads(note.read_text(encoding="utf-8")).get("folder", "")
            except (OSError, ValueError):
                continue
            if not str(uri).startswith("file://"):
                continue
            folder = _from_uri(uri)
            when = max(_mtime(note), _mtime(note.parent / "state.vscdb"))
            found[folder] = max(found.get(folder, 0.0), when)
    return found


def claude_sessions(since: float, root: Path | None = None) -> dict[str, tuple[float, Path]]:
    """Folder -> (when, file) of the owner's newest Claude Code session there."""
    from ..afterthought import resume

    found: dict[str, tuple[float, Path]] = {}
    base = root or resume.ROOT
    for path in base.glob("*/*.jsonl") if base.is_dir() else ():
        when = _mtime(path)
        if when < since or not resume.interactive(path):
            continue
        cwd = resume.cwd_of(path)
        if cwd and when > found.get(cwd, (0.0, path))[0]:
            found[cwd] = (when, path)
    return found


_STAMP = re.compile(rb'"timestamp":"(\d{4}-\d\d-\d\dT[\d:.]+)Z"')
PAUSE = 15 * 60.0         # a longer silence than this is not work
LONE = 5 * 60.0           # what a commit or a message on its own counts for


def session_times(since: float, root: Path | None = None) -> dict[str, list[float]]:
    """Folder -> when anything happened in the owner's own Claude Code sessions there."""
    from ..afterthought import resume

    found: dict[str, list[float]] = {}
    base = root or resume.ROOT
    for path in base.glob("*/*.jsonl") if base.is_dir() else ():
        if _mtime(path) < since or not resume.interactive(path):
            continue
        cwd = resume.cwd_of(path)
        if not cwd:
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        times = found.setdefault(cwd, [])
        for stamp in _STAMP.findall(raw):
            try:
                at = datetime.fromisoformat(stamp.decode() + "+00:00").timestamp()
            except ValueError:
                continue
            if at >= since:
                times.append(at)
    return found


def stretches(times: list[float]) -> list[tuple[float, float]]:
    """The stretches of work a set of moments stands for, pauses left out."""
    out: list[tuple[float, float]] = []
    for at in sorted(times):
        if out and at - out[-1][1] <= PAUSE:
            out[-1] = (out[-1][0], at)
        else:
            out.append((at - LONE, at))
    return out


def covered(spans: list[tuple[float, float]]) -> float:
    """Seconds covered by spans that may overlap: the same minute is never counted twice."""
    total, until = 0.0, float("-inf")
    for start, end in sorted(spans):
        total += max(0.0, end - max(start, until))
        until = max(until, end)
    return total


def worked(times: list[float]) -> float:
    return covered(stretches(times))


def editor_saves(since: float, stores: tuple[str, ...] = EDITOR_HISTORY) -> dict[str, list[float]]:
    """File -> when an editor saved it, from the editor's own local history."""
    found: dict[str, list[float]] = {}
    for store in stores:
        root = Path(store).expanduser()
        for note in root.glob("*/entries.json") if root.is_dir() else ():
            if _mtime(note) < since:
                continue
            try:
                data = json.loads(note.read_text(encoding="utf-8"))
                uri = str(data.get("resource") or "")
                times = [float(e.get("timestamp") or 0) / 1000 for e in data.get("entries") or []]
            except (OSError, ValueError, AttributeError, TypeError):
                continue
            if uri.startswith("file://"):
                found.setdefault(_from_uri(uri), []).extend(t for t in times if t >= since)
    return found


def git_moments(folder: str | Path, since: float) -> list[float]:
    """When git did something here: a commit, a switch, a merge, a pull. The reflog is this
    machine's own, so somebody else's commits never count as the owner's time."""
    if not (Path(folder) / ".git").exists():
        return []
    out = _git(folder, "reflog", "--date=unix", "--format=%gd", "-400")
    return [at for at in map(float, re.findall(r"@\{(\d+)\}", out)) if at >= since]


def in_front(activity: Path | None, since: float) -> list[dict[str, Any]]:
    """The stretches the activity record holds. Opened read-only: the running Nova owns it."""
    if activity is None or not activity.is_file():
        return []
    try:
        db = sqlite3.connect(f"{activity.resolve().as_uri()}?mode=ro", uri=True, timeout=2)
        db.row_factory = sqlite3.Row
        try:
            rows = db.execute("SELECT * FROM sessions WHERE ended_at >= ? AND category != 'idle'", (since,)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return []
    return [dict(row) for row in rows]


def _from_uri(uri: str) -> str:
    """A file:// link as this system writes the path (on Windows, drive letter and backslashes)."""
    from urllib.request import url2pathname

    return os.path.normpath(url2pathname(unquote(urlparse(uri).path)))


def _same(folder: str) -> str:
    """One spelling per folder: the system's separators, and its case rules."""
    return os.path.normcase(os.path.normpath(folder)) if folder else ""


def _under(folder: str, project: str) -> bool:
    folder, project = _same(folder), _same(project)
    return folder == project or folder.startswith(project.rstrip(os.sep) + os.sep)


def _owner_of(folder: str, projects: list[str]) -> str:
    """The innermost project holding a folder ("Assistant/docs" is Assistant)."""
    held = [p for p in projects if _under(folder, p)]
    return max(held, key=len) if held else ""


def _newest_file(folder: Path, limit: int = 3000) -> float:
    newest, seen = 0.0, 0
    for base, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith(".")]
        for name in files:
            newest = max(newest, _mtime(Path(base) / name))
            seen += 1
            if seen >= limit:
                return newest
    return newest


def _about(folder: Path) -> str:
    for name in ("README.md", "readme.md", "README.MD"):
        try:
            text = (folder / name).read_text(encoding="utf-8", errors="replace")[:4000]
        except OSError:
            continue
        for line in text.splitlines():
            line = re.sub(r"[*_`]|<[^>]+>", "", line).strip()
            if len(line) > 30 and not line.startswith(("#", "!", "[", "|", ">", "-", "```")):
                return scrub(line)[:200]
    return ""


def open_boxes(folder: Path, limit: int = 8) -> list[str]:
    """Unticked boxes in the project's own to-do files."""
    out: list[str] = []
    for name in NOTE_FILES:
        try:
            text = (folder / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        out += [scrub(item.strip())[:160] for item in _OPEN_BOX.findall(text)]
    return list(dict.fromkeys(out))[:limit]


def read_project(folder: Path, now: float) -> dict[str, Any]:
    """What git and the folder say. No model, nothing guessed."""
    row: dict[str, Any] = {"name": folder.name, "path": str(folder), "group": folder.parent.name,
                           "about": _about(folder), "open_items": open_boxes(folder)}
    common = _git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir") \
        if (folder / ".git").exists() else ""
    if not common:
        row["altered_at"] = _newest_file(folder)
        return row
    row["repo"] = common
    row["branch"] = _git(folder, "rev-parse", "--abbrev-ref", "HEAD")
    remote = re.search(r"[/:]([^/:]+/[^/]+?)(?:\.git)?/?$", _git(folder, "remote", "get-url", "origin"))
    row["remote"] = remote.group(1) if remote else ""
    row["saved"] = []
    stamp, _, subject = _git(folder, "log", "-1", "--format=%ct%x09%s").partition("\t")
    committed = float(stamp) if stamp.isdigit() else 0.0
    row["last_commit"] = {"at": committed, "subject": scrub(subject)[:160]} if committed else None
    row["commits_7d"] = [scrub(line)[:140] for line in
                         _git(folder, "log", "--since=7 days ago", "-12", "--format=%s").splitlines()]
    changed = []
    for line in _git(folder, "status", "--porcelain", "--untracked-files=normal").splitlines():
        name = line[3:].split(" -> ")[-1].strip('"')
        changed.append((name, _mtime(folder / name)))
    row["uncommitted"] = len(changed)
    row["changed_files"] = [name for name, _ in sorted(changed, key=lambda c: -c[1])[:8]]
    ahead = _git(folder, "rev-list", "--count", "@{upstream}..HEAD")
    row["unpushed"] = int(ahead) if ahead.isdigit() else 0
    row["altered_at"] = max([committed, *(when for _, when in changed)])
    row["saved"] = [when for _, when in changed]
    return row


def _merge_worktrees(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for row in sorted(rows, key=lambda r: not (Path(r["path"]) / ".git").is_dir()):   # the main checkout first
        key = row.get("repo") or row["path"]
        main = merged.get(key)
        if main is None:
            merged[key] = row
            continue
        main.setdefault("other_checkouts", []).append(
            {k: row.get(k) for k in ("path", "branch", "uncommitted", "unpushed", "last_commit", "commits_7d")})
        main["altered_at"] = max(main["altered_at"], row["altered_at"])
        main["opened_at"] = max(main.get("opened_at", 0.0), row.get("opened_at", 0.0))
    return list(merged.values())


def plain_subject(subject: str) -> str:
    """"feat(canvas): a side menu" -> "A side menu"."""
    text = re.sub(r"^[a-z]+(?:\([^)]*\))?!?:\s*", "", subject or "").strip()
    return text[:1].upper() + text[1:]


class ProjectDirectory:
    def __init__(self, path: Path, roots: list[str], ignore: list[str] | None = None, active_days: float = 7,
                 clock: Callable[[], float] = time.time, sessions_root: Path | None = None,
                 stores: tuple[str, ...] = EDITOR_STORES, history: tuple[str, ...] = EDITOR_HISTORY,
                 activity: Path | None = None) -> None:
        self.path, self.roots, self.ignore = path, roots, list(ignore or [])
        self.active_days, self.clock = active_days, clock
        self.sessions_root, self.stores = sessions_root, stores
        self.history, self.activity = history, activity       # editor saves; the activity record's file
        self.data = self._load()

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def refresh(self) -> dict[str, Any]:
        from ..afterthought import resume

        now = self.clock()
        since = now - self.active_days * DAY
        folders = discover(self.roots, self.ignore, depth=3)
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(lambda folder: read_project(folder, now), folders))
        paths = [row["path"] for row in rows]
        by_path = {row["path"]: row for row in rows}
        for folder, when in editor_opens(self.stores).items():
            row = by_path.get(_owner_of(folder, paths))
            if row:
                row["opened_at"] = max(row.get("opened_at", 0.0), when)
                if Path(folder).name != row["name"]:      # the editor's title will say this folder's name
                    row["aliases"] = sorted({*row.get("aliases", []), Path(folder).name})
        newest: dict[str, tuple[float, Path]] = {}
        for cwd, (when, file) in claude_sessions(now - 30 * DAY, self.sessions_root).items():
            owner = _owner_of(cwd, paths)
            if owner:
                by_path[owner]["opened_at"] = max(by_path[owner].get("opened_at", 0.0), when)
                if when > newest.get(owner, (0.0, file))[0]:
                    newest[owner] = (when, file)
        for owner, (when, file) in newest.items():
            session = resume.read_session(file)
            if session:
                by_path[owner]["last_session"] = {
                    "title": scrub(session.title)[:120], "ended": when,
                    "asks": [scrub(a)[:240] for a in session.asks[-3:]],
                    "report": scrub(session.last_reply)[-1400:]}
        times: dict[str, list[float]] = {}
        for cwd, stamps in session_times(since, self.sessions_root).items():
            times.setdefault(_owner_of(cwd, paths), []).extend(stamps)
        for file, stamps in editor_saves(since, self.history).items():
            times.setdefault(_owner_of(file, paths), []).extend(stamps)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for path, stamps in zip(paths, pool.map(lambda p: git_moments(p, since), paths)):
                saved = [at for at in by_path[path].pop("saved", []) if since <= at <= now]
                times.setdefault(path, []).extend([*stamps, *saved])
        rows = _merge_worktrees(rows)
        for row in rows:
            row["touched_at"] = max(row.get("opened_at", 0.0), row["altered_at"])   # settles two of one name
        fronts: dict[str, list[tuple[float, float]]] = {}
        programs: dict[str, dict[str, float]] = {}
        main = {f: row["path"] for row in rows for f in presence._folders(row)}
        for seen in in_front(self.activity, since):
            path = main.get(seen.get("project") or "") or \
                presence.by_title(seen["category"], seen["app"], seen["context"], rows)
            if path:
                start = max(since, seen["started_at"])
                fronts.setdefault(path, []).append((start, seen["ended_at"]))
                used = programs.setdefault(path, {})
                used[seen["app"]] = used.get(seen["app"], 0.0) + seen["ended_at"] - start
        for row in rows:
            own = [row["path"], *(c["path"] for c in row.get("other_checkouts", []))]
            moments = stretches(list({at for path in own for at in times.get(path, [])}))
            front = fronts.get(row["path"], [])
            row["seconds"] = round(covered([(max(since, a), b) for a, b in moments] + front))
            row["programs"] = {app: round(s) for app, s in
                               sorted(programs.get(row["path"], {}).items(), key=lambda kv: -kv[1]) if s >= 60}
            row["opened_at"] = max([row.get("opened_at", 0.0), *(end for _, end in front)])
            row["touched_at"] = max(row["opened_at"], row["altered_at"])
            row["active"] = row["touched_at"] >= since
        rows.sort(key=lambda r: -r["touched_at"])
        self.data = {"updated_at": now, "active_days": self.active_days, "projects": rows}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path)
        return self.data

    # -- reading --------------------------------------------------------------------------
    def age(self) -> float:
        return self.clock() - float(self.data.get("updated_at") or 0)

    def projects(self) -> list[dict[str, Any]]:
        return list(self.data.get("projects") or [])

    def active(self) -> list[dict[str, Any]]:
        since = self.clock() - self.active_days * DAY      # judged now, not when it was written
        return [p for p in self.projects() if float(p.get("touched_at") or 0) >= since]

    def hills(self, limit: int = 6, days: float = 30) -> list[dict[str, Any]]:
        """For the map on the Now screen: the projects touched lately, and the time each took."""
        if self.age() > 300 or any("programs" not in p for p in self.projects()):
            self.refresh()                                # under a second; the hours must be this week's
        since, out = self.clock() - days * DAY, []
        for p in self.projects():
            if float(p.get("touched_at") or 0) < since or len(out) == limit:
                break                                     # newest first
            session, commit = p.get("last_session") or {}, p.get("last_commit") or {}
            # The last thing finished says where you were better than what a session was called.
            fresh = commit.get("at", 0) >= session.get("ended", 0) - DAY / 2
            left = plain_subject(commit.get("subject", "")) if fresh else session.get("title")
            out.append({"name": p["name"], "seconds": int(p.get("seconds") or 0),
                        "programs": list((p.get("programs") or {}).items())[:3], "touched": p["touched_at"],
                        "left": left or p.get("about", ""), "branch": p.get("branch") or "",
                        "uncommitted": int(p.get("uncommitted") or 0), "unpushed": int(p.get("unpushed") or 0),
                        "open": list(p.get("open_items") or [])[:3]})
        return out

    def find(self, name: str) -> dict[str, Any] | None:
        def norm(text: str) -> str:
            return re.sub(r"[^a-z0-9]+", "", (text or "").lower())

        wanted = norm(name)
        if not wanted:
            return None
        rows = self.projects()
        return next((p for p in rows if norm(p["name"]) == wanted), None) or \
            next((p for p in rows if len(wanted) >= 4 and (wanted in norm(p["name"]) or
                                                           (len(norm(p["name"])) >= 4 and norm(p["name"]) in wanted))), None)

    def line(self, limit: int = 5) -> str:
        """One line for every agent turn, so "that project" and "what I'm on" mean something."""
        parts = []
        for p in self.active()[:limit]:
            bits = [b for b in (p.get("branch") and f"on {p['branch']}",
                                p.get("uncommitted") and f"{p['uncommitted']} uncommitted",
                                p.get("unpushed") and f"{p['unpushed']} unpushed") if b]
            parts.append(p["name"] + (f" ({', '.join(bits)})" if bits else ""))
        return f"[Projects opened or changed in the last {self.active_days:g} days: {'; '.join(parts)}]" if parts else ""

    def table(self, everything: bool = False) -> str:
        lines = []
        for p in self.projects() if everything else self.active():
            def day(ts: float) -> str:
                return datetime.fromtimestamp(ts).strftime("%d %b") if ts else "-"
            lines.append(f"{'*' if p.get('active') else ' '} {p['name'][:34]:34} opened {day(p['opened_at']):7} "
                         f"changed {day(p['altered_at']):7} uncommitted {p.get('uncommitted', 0):<3} "
                         f"unpushed {p.get('unpushed', 0):<3} open items {len(p.get('open_items') or [])}")
        return "\n".join(lines) or "No projects found."
