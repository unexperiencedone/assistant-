"""What Nova may do by itself on a goal, and how it asks for the rest (roadmap F3).

    0 look    read the goal's project, search the web              done, not announced
    1 draft   write files in the goal's own folder                 done, mentioned afterwards
    2 change  edit the project, run its code, install              asked once
    3 outward anything another person or service sees              asked once, said as such
    4 final   delete, pay, change an account                       never offered for a quick yes

Levels 0 and 1 are not judged: the worker (worker.py) has no tool that does more. This
module only grades what it *asks* for. It can make a question stricter, never skip it, and
a yes still goes through Nova's ordinary pipeline with its own checks on deletes, code
writes and sending. So a wrong grade here costs a clumsy question, not an action.
"""

from __future__ import annotations

import re

LOOK, DRAFT, CHANGE, OUTWARD, FINAL = range(5)
NAMES = {LOOK: "look", DRAFT: "draft", CHANGE: "change", OUTWARD: "outward", FINAL: "final"}

_FINAL = re.compile(
    r"\b(delet\w*|remov(?:e|es|ing)\s+(?:the\s+)?(?:file|folder|repo\w*|branch|data\w*|account|user)|eras\w+|wip(?:e|ing)|"
    r"drop(?:s|ping)?\s+(?:the\s+)?(?:table|database|collection)|pay(?:ing|ment)?s?\b(?!\s+(?:route|page|flow|code|bug))|"
    r"purchas\w+|buy(?:ing)?|subscrib\w+|upgrade\s+(?:the\s+)?plan|refund\w*|transfer\w*\s+money|"
    r"clos(?:e|ing)\s+(?:the\s+|my\s+)?account|(?:chang|reset|rotat)\w*\s+(?:\w+\s+){0,3}(?:password|key|token|credential)s?|"
    r"force[- ]push|reset\s+--hard|rm\s+-)\b", re.I)
_OUTWARD = re.compile(
    r"\b(push(?:es|ing)?|deploy\w*|publish\w*|releas(?:e|ing)|merg(?:e|ing)|post(?:s|ing)?\s+(?:it|to|on|this|about)|send(?:s|ing)?|"
    r"e?mail(?:s|ing)?\s+\w+|repl(?:y|ies|ying)|messag(?:e|ing)\s+\w+|whatsapp|submit\w*|appl(?:y|ying)\s+(?:for|to\s+the\s+(?:job|role|internship))|"
    r"open(?:ing)?\s+a\s+(?:pull\s+request|pr|issue)|comment(?:ing)?\s+on|call(?:ing)?\s+(?:them|him|her|the\s+client)|tweet\w*)\b", re.I)


def grade(request: str) -> int:
    """How serious a requested action is. Whatever isn't recognised is a change."""
    if _FINAL.search(request or ""):
        return FINAL
    if _OUTWARD.search(request or ""):
        return OUTWARD
    return CHANGE


def question(say: str, level: int) -> str:
    """The question as spoken: what it wants, and what kind of thing that is."""
    say = " ".join((say or "").split()).rstrip(" .?")
    if level == OUTWARD:
        return f"{say}? Other people will see this one."
    return f"{say}?"
