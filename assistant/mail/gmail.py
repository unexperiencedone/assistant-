"""Gmail, read-only, through the Gmail API: no model, no browser, no connector.

The hourly important-mail check used to be a Claude turn through the claude.ai Gmail
connector. That cost about half of all Claude usage, it stopped whenever the connector
signed itself out ("needs you to sign in again"), and once, with the connector down,
the turn described three emails it had never read. Reading the mail is not a job for a
model. This fetches it; assistant/mail/triage.py decides what matters.

Sign-in is the same Google client as YouTube (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET in
.env) with its own token, data/gmail_token.json, and only the gmail.readonly scope: this
code cannot send, delete or change anything, whatever calls it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests

from ..paths import APP_DIR
from ..publish import youtube_api as google

TOKEN_FILE = APP_DIR / "data" / "gmail_token.json"
SCOPES = "https://www.googleapis.com/auth/gmail.readonly"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
TIMEOUT = 20
MAX_MESSAGES = 60          # an hour of mail is far less; a first run over a day can be more
HEADERS = ("From", "Subject", "Date", "List-Unsubscribe", "Precedence", "Auto-Submitted")


class MailError(RuntimeError):
    pass


class NotSignedIn(MailError):
    pass


@dataclass
class Message:
    id: str
    sender: str            # "Rahul Sharma <rahul@x.com>"
    subject: str
    snippet: str
    labels: list[str] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)
    received: float = 0.0

    @property
    def name(self) -> str:
        """The sender as a person would say it: the display name, else the address's local part."""
        raw = self.sender.strip()
        if "<" in raw:
            name = raw.split("<", 1)[0].strip().strip('"').strip()
            if name:
                return name
            raw = raw.split("<", 1)[1].rstrip(">")
        return raw.split("@", 1)[0]

    @property
    def address(self) -> str:
        raw = self.sender
        return (raw.split("<", 1)[1].rstrip(">") if "<" in raw else raw).strip().lower()


def signed_in(path: Path = TOKEN_FILE) -> bool:
    return google.signed_in(path)


def sign_in(open_browser: bool = True) -> tuple[bool, str]:
    return google.sign_in(TOKEN_FILE, open_browser=open_browser, scopes=SCOPES, label="Gmail (read-only)")


def access_token(path: Path = TOKEN_FILE) -> str:
    data = google.load(path)
    if not data.get("refresh_token"):
        raise NotSignedIn("Gmail isn't signed in: run  nova mail auth")
    if data.get("access_token") and float(data.get("expires_at", 0)) > time.time():
        return data["access_token"]
    cid, secret = google.client()
    response = requests.post(google.TOKEN_URL, data={"client_id": cid, "client_secret": secret,
                                                     "refresh_token": data["refresh_token"],
                                                     "grant_type": "refresh_token"}, timeout=TIMEOUT)
    fresh = response.json()
    if response.status_code != 200:
        raise NotSignedIn(f"Gmail sign-in has lapsed ({fresh.get('error')}): run  nova mail auth")
    data.update(access_token=fresh["access_token"], expires_at=time.time() + float(fresh.get("expires_in", 0)) - 60)
    google._save(data, path)
    return data["access_token"]


def _get(url: str, params: Any = None) -> dict[str, Any]:
    response = requests.get(url, headers={"Authorization": f"Bearer {access_token()}"}, params=params,
                            timeout=TIMEOUT)
    if response.status_code >= 400:
        try:
            why = response.json().get("error", {}).get("message", "")
        except ValueError:
            why = response.text[:200]
        raise MailError(f"Gmail said {response.status_code}: {why}")
    return response.json()


def since(after: float, limit: int = MAX_MESSAGES) -> list[Message]:
    """Messages received after a Unix time, newest first: metadata and snippet only.

    The body is never fetched; the subject, the sender and Gmail's ~200-character
    snippet are enough to tell what a message is about, and nothing more leaves Gmail."""
    query = f"after:{int(after)} -in:sent -in:chats -in:drafts"
    listing = _get(f"{API}/messages", params={"q": query, "maxResults": min(limit, 100)})
    out: list[Message] = []
    for ref in (listing.get("messages") or [])[:limit]:
        data = _get(f"{API}/messages/{ref['id']}",
                    params=[("format", "metadata"), *(("metadataHeaders", h) for h in HEADERS)])
        headers = {h["name"]: h["value"] for h in (data.get("payload") or {}).get("headers", [])}
        out.append(Message(id=data["id"], sender=headers.get("From", ""), subject=headers.get("Subject", ""),
                           snippet=_unescape(data.get("snippet", "")), labels=list(data.get("labelIds") or []),
                           headers=headers, received=int(data.get("internalDate", 0)) / 1000))
    return out


def _unescape(text: str) -> str:
    import html

    return " ".join(html.unescape(text or "").split())
