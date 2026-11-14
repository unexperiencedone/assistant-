"""When the rules cannot tell: one free-model call for "act or talk" and "which action".

Before 2026-11-14 a sentence the rules could not place could cost two model calls: one
to decide act or talk (understanding.by_model) and one to pick a script
(classify.classify). This asks both at once, grounded in the catalogue's action names,
their one-line `say` and their slots, and returns

    {"kind": "act" | "talk" | "unknown", "action": "...", "slots": {...}, "confidence": 0..1}

Everything is checked in code, as classify.py does: an action not in the catalogue, a
slot it does not declare, a choice that is not one of its values, or a text value whose
words were not said makes the answer `unknown` for that action (the kind still counts).
A risky action (call, text, post) or a person slot also needs one of the action's own
verbs in the sentence, so "rahul" said mid-chat can never become a phone call.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from ..normalise import normalise
from .catalogue import Action, Catalogue
from .parse import Frame, finish

URL = "https://api.groq.com/openai/v1/chat/completions"
USER_AGENT = "Nova/1.0 (+https://github.com/)"
MIN_CONFIDENCE = 0.6

SYSTEM = """You read one thing a person said to their voice assistant and decide what they meant.

First, the kind:
- "act": they want something done, found out, opened, played, sent, written or answered.
- "talk": conversation. Chatting, reacting, sharing a thought or feeling, asking your opinion,
  or carrying on the recent turns. A short fragment in the middle of a conversation is talk.

If it is "act", pick the ONE action below whose meaning matches, and fill its slots from the
person's own words. The wording will differ from the action's name; meaning is what matters.
If no action fits, or you are unsure, use "action": "none" (an agent with tools will handle it).

Actions (name: what it does [slots]):
{actions}

Reply with JSON only:
{{"kind": "act" or "talk", "action": "<name or none>", "slots": {{"<slot>": "<value>"}}, "confidence": 0 to 1}}

Never invent an action or a slot. A slot value must be words the person said, except a choice,
which must be one of its listed values."""


@dataclass
class ModelReading:
    kind: str                     # "act" | "talk" | "unknown"
    frame: Frame | None = None
    confidence: float = 0.0


def describe(catalogue: Catalogue) -> str:
    lines = []
    for action in catalogue.actions.values():
        slots = []
        for slot in action.slots.values():
            mark = "" if slot.required else "?"
            values = f"={'|'.join(slot.values)}" if slot.type == "choice" else f":{slot.type}"
            slots.append(f"{slot.name}{mark}{values}")
        lines.append(f"- {action.name}: {action.describe()}" + (f" [{', '.join(slots)}]" if slots else ""))
    return "\n".join(lines)


def _verbs_said(action: Action, said: str) -> bool:
    words = [*action.verbs, *action.verbs_after]
    for form in action.forms:
        text = form.get("form", "") if isinstance(form, dict) else form
        literal = re.split(r"\{\w+\}", text)[0].strip()
        if literal:
            words.append(literal)
    return any(re.search(rf"(?:^|\s){re.escape(w.lower())}(?:\s|$)", said) for w in words if w)


def _said_it(value: str, said: str) -> bool:
    words = [w for w in re.findall(r"[a-z0-9']+", value.lower()) if len(w) > 1]
    if not words:
        return False
    heard = set(re.findall(r"[a-z0-9']+", said))
    return sum(w in heard for w in words) / len(words) >= 0.6


def validate(answer: dict, text: str, catalogue: Catalogue) -> ModelReading:
    kind = str(answer.get("kind", "")).lower()
    if kind not in ("act", "talk"):
        return ModelReading("unknown")
    try:
        confidence = float(answer.get("confidence", 0.5))
    except (TypeError, ValueError):
        confidence = 0.5
    if kind == "talk":
        return ModelReading("talk", None, confidence)
    name = str(answer.get("action", "") or "").strip()
    action = catalogue.get(name)
    if action is None or confidence < MIN_CONFIDENCE:
        return ModelReading("act", None, confidence)
    said = normalise(text).text
    raw = answer.get("slots") or {}
    if not isinstance(raw, dict):
        return ModelReading("act", None, confidence)
    slots: dict[str, str] = {}
    for key, value in raw.items():
        slot = action.slots.get(str(key))
        value = " ".join(str(value or "").split())
        if not value:
            continue
        if slot is None:
            return ModelReading("act", None, confidence)       # a slot that does not exist
        if slot.type == "choice":
            canonical = slot.canonical(value)
            if canonical is None:
                return ModelReading("act", None, confidence)
            value = canonical
        elif not _said_it(value, said):
            return ModelReading("act", None, confidence)       # words nobody said
        slots[slot.name] = value
    needs_verb = action.risky or any(s.type == "person" for s in action.slots.values())
    if needs_verb and not _verbs_said(action, said):
        return ModelReading("act", None, confidence)
    # A required value the model could not find is asked about (resolve.py), not guessed.
    finished = finish(action, slots, catalogue, allow_missing=True)
    if finished is None:
        return ModelReading("act", None, confidence)
    action, slots = finished
    return ModelReading("act", Frame(action.name, slots, confidence, "model", 0.0, text), confidence)


def _json(content: str) -> dict:
    found = re.search(r"\{.*\}", content or "", re.S)
    try:
        return json.loads(found.group(0)) if found else {}
    except ValueError:
        return {}


def parse_by_model(text: str, recent: list[tuple[str, str]], catalogue: Catalogue, *, api_key: str,
                   model: str, timeout: float = 4.0, url: str = URL) -> ModelReading | None:
    """None when the model could not be asked; otherwise its checked reading."""
    if not api_key or not text.strip() or not catalogue.actions:
        return None
    turns = "\n".join(f"{who}: {what}" for who, what in recent[-6:]) or "(none)"
    body = json.dumps({
        "model": model, "temperature": 0, "max_tokens": 500, "reasoning_effort": "low",
        "messages": [{"role": "system", "content": SYSTEM.format(actions=describe(catalogue))},
                     {"role": "user", "content": f"Recent turns:\n{turns}\n\nThey just said: {text}"}],
    }).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content = json.loads(response.read())["choices"][0]["message"]["content"] or ""
    except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError, TypeError):
        return None
    return validate(_json(content), text, catalogue)
