"""Who created Nova, and whether the person claiming it is that person.

Two different questions, kept apart on purpose:

- "Who created you?" has one fixed answer, the name in `[assistant] creator`. Anyone may
  hear it.
- "I created you" / "am I your creator?" is a claim about the speaker. Words cannot
  settle it: anyone can say the sentence. It is settled by voice, against a voiceprint
  of the creator that exists only on the creator's own machine
  (`audio/voiceid.py: CreatorVoice`, `[voice_id] creator_profile`).

So there are five honest answers and only one of them is "yes":

    yes        spoken, and the voice matches the creator's voiceprint on this machine
    no         spoken, the voiceprint is here, and the voice does not match it
    unsure     spoken, close but not close enough (a short sentence is a weak sample):
               asks for a full sentence rather than guessing either way
    unheard    typed, or sent from the phone: there is no voice to check
    nowhere    this copy of Nova has no creator voiceprint, so it can never confirm one

The last one is what every other installation says. A copy of Nova on someone else's
laptop knows its owner's voice, but its owner is not its creator, and it has nothing to
compare a claim against.

No model takes part. A model asked "am I your creator?" agrees with whoever is typing;
the character prompt tells every brain to leave the question to this check (persona
`_compose`), and the sentences below are fixed so the answer cannot drift.
"""

from __future__ import annotations

import re

YES, NO, UNSURE, UNHEARD, NOWHERE = "yes", "no", "unsure", "unheard", "nowhere"

_MADE = r"(?:created?|made|make|built|build|wrote|write|designed?|developed?|coded?|programmed|invented)"
_ROLE = r"(?:creator|maker|developer|inventor|author|father|dad|founder)"

CLAIMS = re.compile(
    rf"\bi(?:\s+am|'m|\s+have|'ve)?\s+(?:the\s+one\s+(?:who|that)\s+)?{_MADE}\s+(?:you|u|nova)\b"
    rf"|\bi(?:\s+am|'m)\s+(?:your|ur|nova'?s|the)\s+{_ROLE}\b"
    rf"|\bam\s+i\s+(?:your|ur|nova'?s|the)\s+{_ROLE}\b"
    rf"|\bdid\s+i\s+{_MADE}\s+(?:you|u|nova)\b"
    rf"|\b(?:it\s+was|it's)\s+me\s+who\s+{_MADE}\s+(?:you|u|nova)\b"
    rf"|\b(?:do\s+you\s+know\s+)?who\s+(?:am\s+i|i\s+am)\b", re.I)


def is_claim(text: str) -> bool:
    return bool(CLAIMS.search(text or ""))


def answer(verdict: str, creator: str) -> str:
    """What Nova says to a claim. `creator` is the configured name ("" when none is set)."""
    who = creator or "the person who built me"
    if verdict == YES:
        return (f"Yes. You're {creator}, and you created me. I know your voice." if creator
                else "Yes, you created me. I know your voice.")
    if verdict == NO:
        return (f"No. {who} created me, and that isn't his voice." if creator
                else "No. That isn't the voice of the person who created me.")
    if verdict == UNSURE:
        return (f"{who} created me. That sounded like it could be him, but I'm not sure enough "
                "from so few words. Say a full sentence and I'll check your voice properly.")
    if verdict == UNHEARD:
        return (f"{who} created me. I can't tell who is typing, only who is speaking, "
                "so say it out loud and I'll know.")
    return (f"{who} created me. This copy of me doesn't have the creator's voice to check "
            "against, so I can't confirm that for anyone here.")
