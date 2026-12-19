"""One question to the free Groq model, one answer back: for the small judgements Nova
makes on its own (which song fits "something refreshing", what to ask on a return to a
project). Never Anthropic's API. Any failure is None, so callers keep a rule-based answer."""

from __future__ import annotations

import json
import urllib.request

URL = "https://api.groq.com/openai/v1/chat/completions"


def ask(key: str, model: str, system: str, user: str, *, timeout: float = 6.0, max_tokens: int = 300,
        temperature: float = 0.3) -> str | None:
    if not key or not model:
        return None
    body = json.dumps({"model": model, "temperature": temperature, "max_tokens": max_tokens,
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    request = urllib.request.Request(URL, data=body.encode(), method="POST",
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                              "User-Agent": "Nova/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return (json.loads(response.read())["choices"][0]["message"]["content"] or "").strip() or None
    except Exception:
        return None
