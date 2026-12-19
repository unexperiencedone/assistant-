"""Notion, read-only, through its API: recent pages, dated or unfinished items, open to-dos,
and the text of one page when asked. The owner's notes live here too (2026-12-19).

The key is NOTION_TOKEN in .env (an internal integration from notion.so/my-integrations);
`nova proactive connect-notion` takes it in a hidden box. Notion shows an integration only
the pages the owner connected to it. Nothing here writes. A page whose title sounds like
passwords or banking is never opened or named, even when it is connected: what is read here
goes to a free cloud model.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import requests

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"
TIMEOUT = 15
DONE = {"done", "complete", "completed", "cancelled", "canceled", "archived", "shipped"}


ENV_FILE: Path | None = None      # set by the running app, so a key added later needs no restart
PRIVATE = re.compile(r"(?i)pass(?:word|code|phrase)|\bpass(?:es)?\b|(?-i:(?<=[a-z])Pass\b)|credential|\blogins\b|\blogin (?:details|info)|\b(?:pins?|otp|cvv|upi|sbi|aadhaar)\b"
                     r"|\bbank|seed phrase|secret|api keys?")
DEADLINE = re.compile(r"(?i)\bdue\b|deadline|\bby\b|target|finish|\bend")
LISTS = re.compile(r"(?i)\bto-?\s?dos?\b|\btasks?\b|\bpending\b|\bon-?going|\bongoning\b|\bbacklog\b")


class NotionError(RuntimeError):
    pass


def _token() -> str:
    if not os.environ.get("NOTION_TOKEN", "").strip() and ENV_FILE is not None:
        from ..config import load_env_file

        load_env_file(ENV_FILE)
    return os.environ.get("NOTION_TOKEN", "").strip()


def available() -> bool:
    return bool(_token())


def _call(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
    token = _token()
    if not token:
        raise NotionError("no NOTION_TOKEN in .env")
    response = requests.request(method, f"{API}{path}", timeout=TIMEOUT, headers={
        "Authorization": f"Bearer {token}", "Notion-Version": VERSION}, **kwargs)
    if response.status_code == 401:
        raise NotionError("Notion refused the key (NOTION_TOKEN)")
    if response.status_code >= 400:
        raise NotionError(f"Notion said {response.status_code}")
    return response.json()


def _plain(rich: Any) -> str:
    return "".join(part.get("plain_text", "") for part in rich or []).strip()


def page_row(page: dict[str, Any]) -> dict[str, Any]:
    """Title, status, due date and whether it is finished, from a page's own properties."""
    row = {"id": page.get("id", ""), "title": "", "status": "", "due": "", "done": False,
           "top": (page.get("parent") or {}).get("type") == "workspace",
           "edited": page.get("last_edited_time", ""), "url": page.get("url", "")}
    dated = False
    for name, prop in (page.get("properties") or {}).items():
        kind = prop.get("type")
        if kind == "title":
            row["title"] = _plain(prop.get("title"))
        elif kind == "status" or (kind == "select" and "status" in name.lower()):
            row["status"] = (prop.get(kind) or {}).get("name", "")
            row["done"] = row["done"] or row["status"].lower() in DONE
        elif kind == "checkbox" and name.lower() in ("done", "complete", "completed"):
            row["done"] = row["done"] or bool(prop.get("checkbox"))
        elif kind == "date" and prop.get("date") and (DEADLINE.search(name) or not dated):
            dated = bool(DEADLINE.search(name))
            row["due"] = prop["date"].get("start") or ""
    # A plain "Date" is a deadline on something with a status; on a journal entry it is the day
    # it was written, and the brief called three of those overdue (2026-12-19).
    if not (dated or row["status"]):
        row["due"] = ""
    return row


def pages(query: str = "", limit: int = 50) -> tuple[list[dict[str, Any]], int]:
    """Pages this key can see, last edited first, and how many were held back as private.
    Notion's search looks at titles only."""
    body: dict[str, Any] = {"page_size": min(limit, 100), "filter": {"property": "object", "value": "page"}}
    if query:
        body["query"] = query
    else:
        body["sort"] = {"direction": "descending", "timestamp": "last_edited_time"}
    rows = [row for row in map(page_row, _call("POST", "/search", json=body).get("results") or []) if row["title"]]
    shown = [row for row in rows if not PRIVATE.search(row["title"])]
    return shown, len(rows) - len(shown)


def _blocks(row: dict[str, Any]) -> list[dict[str, Any]]:
    if "blocks" not in row:
        row["blocks"] = _call("GET", f"/blocks/{row['id']}/children", params={"page_size": 100}).get("results") or []
    return row["blocks"]


def true_dates(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sharing pages with the integration stamps each one as edited in that minute: on
    2026-12-19 a to-do list from January 2025 came back as edited today, with 18 others. Top
    pages stamped together take the date of their newest block instead. Newest first."""
    minutes = Counter(row["edited"][:16] for row in rows if row["top"])
    stamped = [row for row in rows if row["top"] and minutes[row["edited"][:16]] >= 4][:40]
    if stamped:
        with ThreadPoolExecutor(max_workers=3) as pool:      # Notion allows about three a second
            for row, blocks in zip(stamped, pool.map(_blocks, stamped)):
                row["edited"] = max((b.get("last_edited_time", "") for b in blocks), default=row["edited"])
    return sorted(rows, key=lambda row: row["edited"], reverse=True)


def recent(limit: int = 50, todos_from: int = 5) -> list[dict[str, Any]]:
    """The latest pages, with the open to-dos of the newest few and of any page that is a list."""
    rows = true_dates(pages(limit=limit)[0])
    lists = [row for row in rows[todos_from:] if LISTS.search(row["title"])][:4]
    for row in rows[:todos_from] + lists:
        blocks = _blocks(row)
        row["todos"] = [text for b in blocks if b.get("type") == "to_do" and not b["to_do"].get("checked")
                        and (text := _plain(b["to_do"].get("rich_text")))][:8]
    return rows


def text(page_id: str, limit: int = 5000, calls: int = 8) -> str:
    """A page as plain lines, with what is nested in it, within a few requests."""
    left = [calls]

    def walk(block_id: str, depth: int) -> list[str]:
        out: list[str] = []
        cursor = None
        while left[0] > 0:
            left[0] -= 1
            params = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
            found = _call("GET", f"/blocks/{block_id}/children", params=params)
            for block in found.get("results") or []:
                kind = block.get("type", "")
                body = block.get(kind) or {}
                if kind in ("child_page", "child_database"):
                    if not PRIVATE.search(body.get("title", "")):
                        out.append(f"{'  ' * depth}(page: {body.get('title', '')})")
                    continue
                line = _plain(body.get("rich_text")) or " | ".join(_plain(c) for c in body.get("cells") or [])
                mark = ("[x] " if body.get("checked") else "[ ] ") if kind == "to_do" else \
                    "# " if kind.startswith("heading") else "- " if kind.endswith("list_item") else ""
                if line:
                    out.append("  " * depth + mark + line)
                if block.get("has_children") and depth < 2:
                    out += walk(block["id"], depth + 1)
            cursor = found.get("next_cursor")
            if not cursor or sum(map(len, out)) > limit:
                break
        return out

    return "\n".join(walk(page_id, 0))[:limit]


def whoami(token: str) -> str:
    """The integration's name, or NotionError when Notion refuses the key."""
    response = requests.get(f"{API}/users/me", timeout=TIMEOUT,
                            headers={"Authorization": f"Bearer {token}", "Notion-Version": VERSION})
    if response.status_code != 200:
        raise NotionError("Notion refused that key" if response.status_code == 401 else f"Notion said {response.status_code}")
    return response.json().get("name") or "integration"
