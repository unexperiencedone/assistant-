"""Notion, read-only, through its API: recent pages, dated or unfinished items, open to-dos.

The key is NOTION_TOKEN in .env (an internal integration from notion.so/my-integrations).
Notion shows an integration only the pages the owner connected to it. Nothing here writes.
"""

from __future__ import annotations

import os
from typing import Any

import requests

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"
TIMEOUT = 15
DONE = {"done", "complete", "completed", "cancelled", "canceled", "archived", "shipped"}


class NotionError(RuntimeError):
    pass


def available() -> bool:
    return bool(os.environ.get("NOTION_TOKEN", "").strip())


def _call(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
    token = os.environ.get("NOTION_TOKEN", "").strip()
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
           "edited": page.get("last_edited_time", ""), "url": page.get("url", "")}
    for name, prop in (page.get("properties") or {}).items():
        kind = prop.get("type")
        if kind == "title":
            row["title"] = _plain(prop.get("title"))
        elif kind == "status" or (kind == "select" and "status" in name.lower()):
            row["status"] = (prop.get(kind) or {}).get("name", "")
            row["done"] = row["done"] or row["status"].lower() in DONE
        elif kind == "checkbox" and name.lower() in ("done", "complete", "completed"):
            row["done"] = row["done"] or bool(prop.get("checkbox"))
        elif kind == "date" and prop.get("date") and not row["due"]:
            row["due"] = prop["date"].get("start") or ""
    return row


def recent(limit: int = 30, todos_from: int = 5) -> list[dict[str, Any]]:
    found = _call("POST", "/search", json={
        "page_size": min(limit, 100), "filter": {"property": "object", "value": "page"},
        "sort": {"direction": "descending", "timestamp": "last_edited_time"}})
    rows = [row for row in map(page_row, found.get("results") or []) if row["title"]]
    for row in rows[:todos_from]:
        blocks = _call("GET", f"/blocks/{row['id']}/children", params={"page_size": 100}).get("results") or []
        row["todos"] = [text for b in blocks if b.get("type") == "to_do" and not b["to_do"].get("checked")
                        and (text := _plain(b["to_do"].get("rich_text")))][:8]
    return rows
