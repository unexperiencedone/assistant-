"""Every social app Nova knows, as one table.

`how` says how a post gets out, honestly:
    api      an official API with a key or a sign-in Nova holds
    chrome   Nova writes it in the app's own composer in the owner's Chrome and presses Post
    finish   Nova opens the composer with the text; the owner picks who or what and presses it
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Platform:
    id: str
    name: str
    read_url: str                 # what is new for the owner; "" when there is nothing to read
    login_url: str
    how: str
    compose: str = ""             # {text} {title} {community}, filled in url-encoded
    button: str = r"post"         # the composer's own button, matched whole
    opens: str = ""               # a control that must be pressed before there is a text box
    limit: int = 0                # characters, 0 for none worth checking
    needs: tuple[str, ...] = ()   # besides the text
    private: bool = False         # other people's messages: only ever the unread count
    env: str = ""                 # api: the .env name, when it is a key
    note: str = ""
    about: str = ""               # only lines that match are news, where the page is mostly suggestions


PLATFORMS: tuple[Platform, ...] = (
    Platform("linkedin", "LinkedIn", "https://www.linkedin.com/notifications/", "https://www.linkedin.com/login", "api", limit=3000),
    Platform("reddit", "Reddit", "https://www.reddit.com/notifications", "https://www.reddit.com/login", "chrome",
             "https://www.reddit.com/r/{community}/submit?type=TEXT&title={title}&text={text}", limit=40000,
             needs=("title", "community"),
             about=r"repl(y|ied)|comment|upvote|mention|message|award|your (post|comment)|follow|moderator|removed"),
    Platform("x", "X", "https://x.com/notifications", "https://x.com/login", "chrome",
             "https://x.com/intent/post?text={text}", limit=280),
    Platform("facebook", "Facebook", "https://www.facebook.com/notifications", "https://www.facebook.com/login", "chrome",
             "https://www.facebook.com/", opens=r"what'?s on your mind.*", limit=60000),
    Platform("instagram", "Instagram", "https://www.instagram.com/notifications/", "https://www.instagram.com/accounts/login/",
             "finish", "https://www.instagram.com/", limit=2200,
             note="Needs a picture, so you finish it in the app. Posts by itself only with a professional account's API token."),
    Platform("threads", "Threads", "https://www.threads.com/activity", "https://www.threads.com/login", "chrome",
             "https://www.threads.com/intent/post?text={text}", limit=500),
    Platform("bluesky", "Bluesky", "https://bsky.app/notifications", "https://bsky.app/", "chrome",
             "https://bsky.app/intent/compose?text={text}", button=r"(publish )?post", limit=300),
    Platform("youtube", "YouTube", "https://studio.youtube.com/", "https://studio.youtube.com/", "api",
             note="Posts finished videos from Studio, not text."),
    Platform("discord", "Discord", "https://discord.com/channels/@me", "https://discord.com/login", "api",
             env="DISCORD_WEBHOOK_URL", limit=2000, private=True,
             note="Posts to one channel of yours through its webhook (channel settings, Integrations)."),
    Platform("whatsapp", "WhatsApp", "https://web.whatsapp.com/", "https://web.whatsapp.com/", "finish",
             "https://web.whatsapp.com/send?text={text}", private=True, note="You pick the chat and press send."),
    Platform("telegram", "Telegram", "https://web.telegram.org/k/", "https://web.telegram.org/k/", "finish",
             "https://t.me/share/url?url={text}", private=True, note="You pick the chat and press send."),
    Platform("medium", "Medium", "https://medium.com/me/notifications", "https://medium.com/m/signin", "finish",
             "https://medium.com/new-story", note="Opens a new story with the text on your clipboard."),
    Platform("devto", "Dev.to", "https://dev.to/notifications", "https://dev.to/enter", "api", env="DEVTO_API_KEY",
             needs=("title",)),
    Platform("quora", "Quora", "https://www.quora.com/notifications", "https://www.quora.com/", "finish",
             "https://www.quora.com/", note="Opens Quora with the text on your clipboard."),
    Platform("pinterest", "Pinterest", "https://www.pinterest.com/notifications/", "https://www.pinterest.com/login/", "finish",
             "https://www.pinterest.com/pin-creation-tool/", note="Needs a picture, so you finish it in the app."),
)
BY_ID = {p.id: p for p in PLATFORMS}

_OUT_URL = re.compile(r"/(log-?in|sign-?in|signin|enter|magic_links|onboarding|accounts/login)\b", re.I)
_OUT_TEXT = re.compile(r"\b(log ?in(to)?|sign in|sign up|create (new )?account|continue with (google|phone)|scan (the |this )?(qr|to log))\b", re.I)


def find(name: str) -> Platform | None:
    wanted = re.sub(r"[^a-z]", "", (name or "").lower())
    wanted = {"twitter": "x", "insta": "instagram", "ig": "instagram", "fb": "facebook", "yt": "youtube", "dev": "devto"}.get(wanted, wanted)
    return BY_ID.get(wanted)


def signed_in(page: dict) -> bool | None:
    """From what the page shows. None when it shows nothing to judge by."""
    text = page.get("text") or ""
    if page.get("login") or _OUT_URL.search(page.get("url") or ""):
        return False
    # A signed-out page is short and opens with its buttons. A long one that mentions
    # "sign in" somewhere is a notification about signing in.
    if len(text) < 1000 and _OUT_TEXT.search(text):
        return False
    return True if len(text) >= 40 and "javascript" not in text[:300].lower() else None
