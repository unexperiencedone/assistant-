"""One approved post, sent. Called by the publishing gate and from nowhere else.

In Chrome the rule is: never press what can't be read back. The text must be on the page and
the app's own button must be there, enabled, under its exact name. Otherwise the composer is
left open and the owner is told to finish it. After pressing, a post that can't be seen to
have gone is reported as unconfirmed, and nothing is ever pressed twice.
"""

from __future__ import annotations

import os
import re
import time
import urllib.parse
from typing import Any

import requests

from .platforms import Platform, signed_in

_LINE = re.compile(r'\[(\d+)\] button "([^"]*)"([^\n]*)')


def _squeezed(text: str) -> str:
    return re.sub(r"\W+", "", text).lower()


def _button(page: str, name: str) -> int | None:
    for number, label, rest in _LINE.findall(page):
        if re.fullmatch(name, label.strip(), re.I) and "disabled" not in rest:
            return int(number)
    return None


def by_api(p: Platform, text: str, extra: dict[str, Any]) -> tuple[bool, str]:
    key = os.environ.get(p.env, "").strip()
    if not key:
        return False, f"{p.name} isn't set up for posting: add {p.env} on the Connections screen."
    if p.id == "discord":
        if not key.startswith("https://discord.com/api/webhooks/"):
            return False, "DISCORD_WEBHOOK_URL isn't a Discord webhook address."
        # No pings: a drafted "@everyone" must not wake a whole server.
        reply = requests.post(key, json={"content": text, "allowed_mentions": {"parse": []}}, timeout=20)
    elif p.id == "devto":
        reply = requests.post("https://dev.to/api/articles", headers={"api-key": key}, timeout=20,
                              json={"article": {"title": extra.get("title", ""), "body_markdown": text, "published": True}})
    else:
        return False, f"There is no API road to {p.name}."
    if reply.status_code >= 300:
        return False, f"{p.name} answered {reply.status_code}."
    return True, f"Posted on {p.name}."


def in_chrome(browser: Any, p: Platform, text: str, extra: dict[str, Any], copy: Any = None,
              wait: Any = None) -> tuple[bool, str]:
    wait = wait or time.sleep
    quoted = {k: urllib.parse.quote(str(v), safe="") for k, v in
              {"text": text, "title": extra.get("title", ""), "community": extra.get("community", "")}.items()}
    if "{text}" not in p.compose and copy is not None:
        copy(text)
    browser.open_page(p.compose.format(**quoted), new_tab=True)
    wait(4)
    page = browser.snapshot(all_elements=True)
    lines = page.splitlines()
    if signed_in({"url": lines[1] if len(lines) > 1 else "", "text": browser.read_text(1500)}) is False:
        return False, f"You're signed out of {p.name} in Chrome. Sign in there, then ask me to write it again."
    if p.how == "finish":
        where = "the text is on your clipboard" if "{text}" not in p.compose else "it's written in"
        return False, f"{p.name} is open and {where}: finish it there."
    if p.opens:
        for number, label, _rest in _LINE.findall(page):
            if re.fullmatch(p.opens, label.strip(), re.I):
                browser.act_click(ref=number)
                wait(2)
                box = re.search(r'\[(\d+)\] textbox[^\n]*', browser.snapshot(all_elements=True).split("dialog", 1)[-1])
                if box:
                    browser.act_fill(text, ref=box.group(1))
                break
        wait(1)
        page = browser.snapshot(all_elements=True)
    start = _squeezed(text)[:40]
    if start not in _squeezed(page) and start not in _squeezed(browser.read_text(12000)):
        return False, f"I opened {p.name}, but the text didn't go in. Nothing was posted."
    number = _button(page, p.button)
    if number is None:
        return False, f"It's written in the {p.name} tab, but I can't find its Post button. Press it there to finish."
    browser.act_click(ref=number, guard=False)     # the owner's yes came through the gate
    wait(5)
    after = browser.snapshot(all_elements=True)
    if _button(after, p.button) is not None and start in _squeezed(after + browser.read_text(12000)):
        return False, f"I pressed Post on {p.name} but couldn't see it go out. Look at the tab before trying again."
    return True, f"Posted on {p.name}."
