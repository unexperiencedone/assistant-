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

# kind -> (score, how it is spoken, pattern, pattern for bulk mail). First match wins, so the
# order is the order of urgency. The plain pattern is for mail a person wrote. Bulk mail uses
# the same words to sell ("Paytm is hiring interns!", "App Deadline: 2nd Jan"), so there the
# words must be about the owner: their interview, their payment, their parcel. In the week to
# 2026-12-19, 23 of the 24 emails called important were adverts and job alerts.
KINDS: tuple[tuple[str, int, str, str, str], ...] = (
    ("security", 5, "a security alert",
     r"security alert|new sign-?in|signed in from|suspicious|password (was )?(changed|reset)|unusual activity|"
     r"account (is |has been |was )?(locked|suspended|compromised)|2-step|recovery (email|phone)",
     r"security alert|new sign-?in|signed in from|suspicious (log|sign|activity)|password (was )?(changed|reset)|unusual activity|"
     r"your (\w+ )?account (is |has been |was )?(locked|suspended|compromised)|2-step|recovery (email|phone)|"
     r"(opened|accessed|used) (with|from|on) your account"),
    ("payment", 4, "a payment",
     r"payment (failed|declined|due|overdue|reminder)|overdue|invoice|bill (is )?(due|generated|ready)|"
     r"debited|credited|refund|emi\b|due (date|on|by)|autopay|transaction (alert|of)",
     r"payment (failed|declined|due|overdue|received|of (rs|inr|\u20b9|\$))|overdue|your (\w+ ){0,2}(invoice|receipt)|invoice (#|no|for|from)|"
     r"bill (is )?(due|generated|ready)|debited|credited (to|with)|your refund|refund (of|has|is)|"
     r"emi (is )?(due|of|payment)|transaction (alert|of)|interest rate on a/c"),
    ("interview", 4, "an interview",
     r"interview|offer letter|shortlisted|assessment|hiring|application (status|update)|next round|onboarding",
     r"your interview|interview (is |has been )?(scheduled|confirmed|invitation|invite|slot|on|at|with)|invit\w+ (you )?(to|for) (an |the |your )?interview|"
     r"offer letter|(you (are|were)|you['\u2019]ve been|you have been) (shortlisted|selected)|your application (to|for|was|has been|status|update)|"
     r"your (online )?assessment|assessment link"),
    ("deadline", 4, "a deadline",
     r"deadline|last date|due (today|tomorrow)|submit by|expires? (today|tomorrow|on)|final reminder",
     r"your (\w+ ){0,2}(assignment|submission|project|coursework|exam|fees?|form)\b.{0,40}(due|deadline|last date|closes)|"
     r"(assignment|submission)\b.{0,30}\bdue|admit card|hall ticket|"
     r"your (\w+ ){0,3}(domain|certificate|subscription|plan|trial|token|key)\b.{0,30}(expir|ends|renew)"),
    ("account", 3, "an account notice",
     r"used \d+% of your|(quota|limit|allowance) (reached|exceeded)",
     r"used \d+% of your|you['\u2019]ve (reached|exceeded|hit) your|(quota|limit|allowance) (reached|exceeded)|"
     r"(build|deploy(ment)?|workflow|run) failed"),
    ("meeting", 3, "a meeting", r"^invitation:|updated invitation|meeting|calendar|scheduled|reschedul|join (us|the call)",
     r"^(updated )?invitation:|^(accepted|declined|cancell?ed( event)?):|meeting (with|at|on|has been|invitation)|reschedul"),
    ("delivery", 2, "a delivery", r"out for delivery|delivered|shipped|dispatched|order (#|no|number)|arriving|tracking",
     r"out for delivery|(order|package|parcel|shipment)\b.{0,40}(delivered|shipped|dispatched|arriving|on its way)|"
     r"(delivered|shipped|dispatched|arriving)\b.{0,30}(order|package|parcel|shipment)|tracking (number|id)"),
)

NOISE_LABELS = {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS", "SPAM", "TRASH"}
_AUTOMATED_SENDER = re.compile(
    r"no-?reply|do-?not-?reply|notifications?@|notify@|alerts?@|mailer|newsletter|digest|updates?@|"
    r"news@|info@|marketing|hello@|team@|support@|bounce|admissions?@|offers?@|"
    # Campaign subdomains: news.railway.app, mail.adobe.com, connect.sarvgyan.com
    r"@(?:.*\.)?(?:news|mail|e?mails?|e|m|connect|aware|info|notify|marketing|communications|campaigns?|updates)\.[\w-]+\.", re.I)
# Job and college boards write as if to one person and label it personal. From them only an
# answer about the owner's own application counts.
_BOARDS = re.compile(r"[@.](?:naukri|unstop|sarvgyan|indeed|internshala|glassdoor|foundit|shine|monsterindia|timesjobs|"
                     r"shiksha|collegedunia|careers360|getmyuni)\.|jobalerts|jobs-(?:listings|noreply)|greatlakes", re.I)
# The invisible padding marketing tools put after the preview line; nobody types it.
_PADDING = re.compile("[\u200b\u200c\u200d\u034f\u00ad\u2007\ufeff]")
# One-time codes are urgent for about a minute and useless an hour later.
_OTP = re.compile(r"\b(otp|one[- ]time (pass(word|code)|code)|verification code|login code)\b", re.I)
_PREFIX = re.compile(r"^\s*((re|fw|fwd|aw)\s*:\s*)+", re.I)


@dataclass
class Verdict:
    message: Message
    kind: str          # security | payment | interview | deadline | account | meeting | delivery | person | noise
    score: int
    why: str


def automated(m: Message) -> bool:
    h = {k.lower(): v.lower() for k, v in m.headers.items()}
    return bool(_AUTOMATED_SENDER.search(m.address) or "list-unsubscribe" in h or "list-id" in h
                or "feedback-id" in h or _BOARDS.search(m.address) or _PADDING.search(m.snippet)
                # Gmail files what programs send under Updates; a person's mail lands in Primary.
                or "CATEGORY_UPDATES" in m.labels
                or h.get("precedence") in ("bulk", "list", "junk")
                or h.get("auto-submitted", "no") not in ("", "no"))


def judge(m: Message) -> Verdict:
    text = f"{m.subject} {m.snippet}"
    if _OTP.search(text):
        return Verdict(m, "noise", 0, "a one-time code")
    promoted, board, bulk = bool(set(m.labels) & NOISE_LABELS), bool(_BOARDS.search(m.address)), automated(m)
    for kind, score, _spoken, by_person, by_program in KINDS:
        # A promotion is a promotion whatever it says, except for the alert nobody should miss.
        if (promoted and kind != "security") or (board and kind not in ("security", "interview")):
            continue
        pattern = by_program if bulk or promoted else by_person
        if re.search(pattern, m.subject, re.I) or re.search(pattern, m.snippet, re.I):
            return Verdict(m, kind, score, f"{kind} words")
    if promoted:
        return Verdict(m, "noise", 0, "promotions/social/forums")
    if not bulk:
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
    spoken = next(row[2] for row in KINDS if row[0] == v.kind)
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
