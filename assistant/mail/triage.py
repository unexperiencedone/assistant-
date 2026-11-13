"""Which mail matters, and the sentence Nova says about it. Rules, not a model.

The standing goal asked a model for: mail from a real person that needs a reply or a
decision, deadlines, interviews, meetings and invitations, payments, bills, bank or
security alerts, deliveries, and anything about projects, studies or work; and to skip
newsletters, promotions, social notifications and automated noise. Every one of those
is visible in a message's labels, headers, sender and subject. So each message gets a
kind and a score from rules a person can read and correct, and the spoken summary is
built only from the messages' own fields: it can be terse, but it cannot invent mail.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .gmail import Message

QUIET = "[[QUIET]]"
SPEAK_AT_MOST = 3

# kind -> (score, how it is spoken, subject/snippet pattern). First match wins, so the
# order is the order of urgency.
KINDS: tuple[tuple[str, int, str, str], ...] = (
    ("security", 5, "a security alert",
     r"security alert|new sign-?in|signed in from|suspicious|password (was )?(changed|reset)|unusual activity|"
     r"account (is )?(locked|suspended|compromised)|2-step|recovery (email|phone)"),
    ("payment", 4, "a payment",
     r"payment (failed|declined|due|overdue|reminder)|overdue|invoice|bill (is )?(due|generated|ready)|"
     r"debited|credited|refund|emi\b|due (date|on|by)|autopay|transaction (alert|of)"),
    ("interview", 4, "an interview",
     r"interview|offer letter|shortlisted|assessment|hiring|application (status|update)|next round|onboarding"),
    ("deadline", 4, "a deadline", r"deadline|last date|due (today|tomorrow)|submit by|expires? (today|tomorrow|on)|final reminder"),
    ("meeting", 3, "a meeting", r"^invitation:|updated invitation|meeting|calendar|scheduled|reschedul|webinar starts|join (us|the call)"),
    ("delivery", 2, "a delivery", r"out for delivery|delivered|shipped|dispatched|order (#|no|number)|arriving|tracking"),
)

NOISE_LABELS = {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS", "SPAM", "TRASH"}
_AUTOMATED_SENDER = re.compile(
    r"no-?reply|do-?not-?reply|notifications?@|notify@|alerts?@|mailer|newsletter|digest|updates?@|"
    r"news@|info@|marketing|hello@|team@|support@|bounce", re.I)
# One-time codes are urgent for about a minute and useless an hour later.
_OTP = re.compile(r"\b(otp|one[- ]time (pass(word|code)|code)|verification code|login code)\b", re.I)
_PREFIX = re.compile(r"^\s*((re|fw|fwd|aw)\s*:\s*)+", re.I)


@dataclass
class Verdict:
    message: Message
    kind: str          # security | payment | interview | deadline | meeting | delivery | person | noise
    score: int
    why: str


def automated(m: Message) -> bool:
    h = {k.lower(): v.lower() for k, v in m.headers.items()}
    return bool(_AUTOMATED_SENDER.search(m.address) or "list-unsubscribe" in h
                or h.get("precedence") in ("bulk", "list", "junk")
                or h.get("auto-submitted", "no") not in ("", "no"))


def judge(m: Message) -> Verdict:
    text = f"{m.subject} {m.snippet}"
    if _OTP.search(text):
        return Verdict(m, "noise", 0, "a one-time code")
    for kind, score, _spoken, pattern in KINDS:
        if re.search(pattern, m.subject, re.I) or re.search(pattern, m.snippet, re.I):
            # A promotion that says "delivered" or "deadline" is still a promotion,
            # except for the alerts nobody should miss.
            if set(m.labels) & NOISE_LABELS and score < 4:
                break
            return Verdict(m, kind, score, f"{kind} words")
    if set(m.labels) & NOISE_LABELS:
        return Verdict(m, "noise", 0, "promotions/social/forums")
    if not automated(m):
        # A real person writing: what the goal calls "needs a reply or a decision".
        return Verdict(m, "person", 3 + ("IMPORTANT" in m.labels), "from a person")
    return Verdict(m, "noise", 0, "automated")


def important(messages: list[Message]) -> list[Verdict]:
    """The ones worth saying, most urgent first (then newest)."""
    kept = [v for v in map(judge, messages) if v.score >= 2]
    return sorted(kept, key=lambda v: (-v.score, -v.message.received))


def _subject(m: Message, words: int = 9) -> str:
    subject = _PREFIX.sub("", m.subject or "").strip() or (m.snippet[:60] if m.snippet else "no subject")
    parts = subject.split()
    return " ".join(parts[:words]) + ("..." if len(parts) > words else "")


def _line(v: Verdict) -> str:
    m = v.message
    if v.kind == "person":
        return f"{m.name} wrote about \"{_subject(m)}\"."
    spoken = next(s for k, _sc, s, _p in KINDS if k == v.kind)
    return f"{spoken[0].upper()}{spoken[1:]} from {m.name}: \"{_subject(m)}\"."


def summary(verdicts: list[Verdict], quiet: bool = True, period: str = "") -> str:
    """What Nova says. QUIET (say nothing) when nothing matters, unless asked for a digest."""
    if not verdicts:
        return QUIET if quiet else f"[warmly] Nothing important in your mail{period}."
    lines = [_line(v) for v in verdicts[:SPEAK_AT_MOST]]
    more = len(verdicts) - SPEAK_AT_MOST
    head = "One important email" if len(verdicts) == 1 else f"{_count(len(verdicts))} important emails"
    tail = f" And {more} more on the screen." if more > 0 else ""
    lead = "[emphasis] " if verdicts[0].kind == "security" else ""
    return f"{lead}{head}{period}. " + " ".join(lines) + tail


def screen(verdicts: list[Verdict]) -> str:
    """The full list, for the canvas: every important message, one per line."""
    return "\n".join(f"- {v.kind}: {v.message.name}: {_subject(v.message, 16)}" for v in verdicts)


def _count(n: int) -> str:
    return ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"][n] if n <= 10 else str(n)
