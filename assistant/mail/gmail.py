"""Gmail through the Gmail API: no model, no browser, no connector.

The hourly important-mail check used to be a Claude turn through the claude.ai Gmail
connector. That cost about half of all Claude usage, it stopped whenever the connector
signed itself out ("needs you to sign in again"), and once, with the connector down,
the turn described three emails it had never read. Reading the mail is not a job for a
model. This fetches it; assistant/mail/triage.py decides what matters.

Sign-in is the same Google client as YouTube (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET in
.env) with its own token, data/gmail_token.json. It was read-only until 2026-12-19, when the
owner asked for read and write. The scope is gmail.modify: read, send, label, archive and
trash, but never delete for good; Google refuses that whatever calls it. What protects the
rest is who may call it: `send` runs only from the publishing gate after the owner's yes
(publish/service.py), trashing is asked (agents/tools.py), and the unattended worker
(proactive/worker.py) has no mail tool at all.
"""

from __future__ import annotations

import base64
import re
import time
from dataclasses import dataclass, field
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from typing import Any

import requests

from ..paths import APP_DIR
from ..publish import youtube_api as google

TOKEN_FILE = APP_DIR / "data" / "gmail_token.json"
SCOPES = "https://www.googleapis.com/auth/gmail.modify"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
TIMEOUT = 20
MAX_MESSAGES = 60          # an hour of mail is far less; a first run over a day can be more
HEADERS = ("From", "Subject", "Date", "List-Unsubscribe", "Precedence", "Auto-Submitted", "List-Id", "Feedback-ID")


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
    return google.sign_in(TOKEN_FILE, open_browser=open_browser, scopes=SCOPES, label="Gmail (read and write)")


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


# Reads keep their connections open: a new one costs over a second here (2026-12-19), and a
# sweep is a hundred reads. Writes open their own, so none is lost on one that went stale.
_READS = requests.Session()
_READS.mount("https://", requests.adapters.HTTPAdapter(pool_connections=2, pool_maxsize=8))


def _get(url: str, params: Any = None) -> dict[str, Any]:
    return _call("GET", url, params=params)


def _call(method: str, url: str, **kwargs: Any) -> dict[str, Any]:
    ask = _READS.request if method == "GET" else requests.request
    response = ask(method, url, headers={"Authorization": f"Bearer {access_token()}"},
                                timeout=TIMEOUT, **kwargs)
    if response.status_code >= 400:
        try:
            why = response.json().get("error", {}).get("message", "")
        except ValueError:
            why = response.text[:200]
        if "has not been used" in why or "is disabled" in why:
            raise MailError("the Gmail API is off in your Google Cloud project: turn it on at "
                            "https://console.cloud.google.com/apis/library/gmail.googleapis.com")
        if "insufficient" in why.lower():
            raise NotSignedIn("Gmail is signed in for reading only: run  nova mail auth  again")
        raise MailError(f"Gmail said {response.status_code}: {why}")
    return response.json() if response.content else {}


def since(after: float, limit: int = MAX_MESSAGES) -> list[Message]:
    """Messages received after a Unix time, newest first: metadata and snippet only.

    The body is never fetched; the subject, the sender and Gmail's ~200-character
    snippet are enough to tell what a message is about, and nothing more leaves Gmail."""
    return search(f"after:{int(after)} -in:sent -in:chats -in:drafts", limit)


def search(query: str, limit: int = 10) -> list[Message]:
    """Gmail's own search syntax ("from:rahul newer_than:7d"), newest first, no bodies."""
    listing = _get(f"{API}/messages", params={"q": query, "maxResults": min(limit, 100)})

    def one(ref: dict[str, Any]) -> Message:
        data = _get(f"{API}/messages/{ref['id']}",
                    params=[("format", "metadata"), *(("metadataHeaders", h) for h in HEADERS)])
        headers = {h["name"]: h["value"] for h in (data.get("payload") or {}).get("headers", [])}
        return Message(id=data["id"], sender=headers.get("From", ""), subject=headers.get("Subject", ""),
                       snippet=_unescape(data.get("snippet", "")), labels=list(data.get("labelIds") or []),
                       headers=headers, received=int(data.get("internalDate", 0)) / 1000)

    # One after another, on new connections, this took 223 s for 100 messages (2026-12-19).
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(one, (listing.get("messages") or [])[:limit]))


def _text_of(part: dict[str, Any], kind: str) -> str:
    """The first readable part of that type, however deep the message nests it."""
    if part.get("mimeType") == kind and (part.get("body") or {}).get("data") and not part.get("filename"):
        return base64.urlsafe_b64decode(part["body"]["data"] + "==").decode("utf-8", "replace")
    return next((found for child in part.get("parts") or [] if (found := _text_of(child, kind))), "")


def read(message_id: str, limit: int = 5000) -> dict[str, str]:
    """One message with its text."""
    data = _get(f"{API}/messages/{_id(message_id)}", params={"format": "full"})
    payload = data.get("payload") or {}
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    body = _text_of(payload, "text/plain")
    if not body:
        from ..agents.web import to_text

        html = _text_of(payload, "text/html")
        body = to_text(html)[1] if html else _unescape(data.get("snippet", ""))
    return {"from": headers.get("from", ""), "to": headers.get("to", ""), "subject": headers.get("subject", ""),
            "date": headers.get("date", ""), "body": body.strip()[:limit], "thread": data.get("threadId", ""),
            "message_id": headers.get("message-id", ""), "references": headers.get("references", ""),
            "reply_to": headers.get("reply-to", "") or headers.get("from", "")}


# -- writing ------------------------------------------------------------------------------
CHANGES: dict[str, dict[str, list[str]]] = {
    "read": {"removeLabelIds": ["UNREAD"]}, "unread": {"addLabelIds": ["UNREAD"]},
    "archive": {"removeLabelIds": ["INBOX"]}, "inbox": {"addLabelIds": ["INBOX"]},
    "star": {"addLabelIds": ["STARRED"]}, "unstar": {"removeLabelIds": ["STARRED"]},
    "spam": {"addLabelIds": ["SPAM"], "removeLabelIds": ["INBOX"]},
}


def _id(message_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", message_id or ""):
        raise MailError(f"'{message_id}' is not a Gmail message id")
    return message_id


def address_of(text: str) -> str:
    """The bare address in "Rahul <rahul@x.com>", or "" when there isn't a usable one."""
    address = parseaddr(text or "")[1]
    return address if re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[A-Za-z]{2,}", address) else ""


def send(to: str, subject: str, body: str, reply_to_id: str = "") -> str:
    """Send one message, in the original's thread when it is a reply. Called by the
    publishing gate once the owner has approved that draft, and from nowhere else."""
    address = address_of(to)
    if not address:
        raise MailError(f"'{to}' is not an email address")
    message = EmailMessage()
    message["To"], message["Subject"] = address, " ".join((subject or "").split())
    message.set_content(body)
    request: dict[str, Any] = {}
    if reply_to_id:
        original = read(reply_to_id, 0)
        request["threadId"] = original["thread"]
        if original["message_id"]:
            message["In-Reply-To"] = original["message_id"]
            message["References"] = " ".join(f"{original['references']} {original['message_id']}".split())
    request["raw"] = base64.urlsafe_b64encode(message.as_bytes()).decode()
    return _call("POST", f"{API}/messages/send", json=request).get("id", "")


def change(message_ids: list[str], action: str) -> int:
    """Mark, archive, star or report messages. All of it can be undone."""
    ids = [_id(i) for i in message_ids]
    _call("POST", f"{API}/messages/batchModify", json={"ids": ids, **CHANGES[action]})
    return len(ids)


def trash(message_ids: list[str]) -> int:
    """To Gmail's Trash, where Google keeps them 30 days."""
    for message_id in [_id(i) for i in message_ids]:
        _call("POST", f"{API}/messages/{message_id}/trash")
    return len(message_ids)


def _unescape(text: str) -> str:
    import html

    return " ".join(html.unescape(text or "").split())
