"""Instant, offline command matching. Runs before anything is sent to the agent,
so control phrases ("stop", "cancel", "use antigravity", "open spotify")
respond in milliseconds and use none of your Claude usage. Anything that
doesn't match goes straight to the agent session.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Lead-ins that carry no instruction of their own ("okay do one thing, clear all the
# plans" must reach the rule that "clear the plans" matches) are taken off by the shared
# normaliser, assistant/normalise.py, which every matcher now uses.


@dataclass
class Intent:
    name: str
    args: dict[str, str] = field(default_factory=dict)


# (intent name, pattern). First match wins, so order matters: specific first.
_RULES: list[tuple[str, re.Pattern[str]]] = [
    (name, re.compile(pattern, re.I))
    for name, pattern in [
        ("quit", r"^(?:goodbye|good ?bye|exit|quit|shut ?down)(?: assistant)?[.!]?$"),
        # -- whose voice (assistant/audio/voiceid.py) -----------------------------------
        ("voice_forget", r"^(?:forget|delete|reset|clear|remove)\s+my\s+voice(?:\s*print)?\b"),
        # "Okay, now I'll re-learn my voice" was dropped as not-for-me and then answered by a
        # model as a question about voice cloning (2026-11-13): said as a statement, and
        # "re-learn" was not a verb here.
        ("voice_enrol", r"^(?:(?:ok(?:ay)?|so|now|and|alright)[\s,]+)*"
                        r"(?:(?:i(?:'ll| will| want to| wanna| need to| am going to|'m going to)|let me|let'?s|please|can you|could you)\s+)?"
                        r"(?:re-?\s?)?(?:learn|remember|recogni[sz]e|enrol+|register|memori[sz]e|train(?: on)?|update|redo)\s+my\s+voice\b"
                        r"|^(?:set ?up|start)\s+voice\s*(?:id|print|recognition)\b"),
        ("voice_report", r"^(?:how(?:'s| is)|check)\s+(?:the\s+)?voice\s*(?:id|print|check|recognition)\b"
                         r"|^do you (?:know|recogni[sz]e) my voice\b"),
        # -- the phone (assistant/phone, bridged through Termux over Tailscale) --------
        # "text 555 saying hi", "send a message to 555", "send the same message on 555":
        # the number is the only required part -- an empty body reuses the last one, and
        # if there is no last one the handler asks what to say.
        ("phone_sms", r"^(?:text|sms|send)\s+(?:(?:a|an|the|another|same)\s+)*(?:text|sms|message)?\s*"
                      r"(?:from\s+(?:my\s+)?phone\s+)?(?:to|on|at)?\s*(?P<number>\+?[\d][\d ()-]{2,19})"
                      r"(?:[,:]?\s+(?:saying|that says|that|with)?\s*(?P<body>.+))?$"),
        # By name, resolved against your contacts before anything is dialled or sent.
        ("phone_sms_name", r"^(?:text|message|sms)\s+(?P<name>(?!it\b|its\b|the\b|a\b|an\b|this\b|that\b|them\b|him\b|her\b|his\b|us\b|me\b|my\b|you\b|your\b|back\b|off\b|out\b|in\b|up\b|on\b|for\b|about\b|later\b|now\b|again\b|someone\b|somebody\b|everyone\b)[a-z][a-z.'-]{1,20}(?:\s+[a-z][a-z.'-]{1,20}){0,2})\s+"
                           r"(?:saying|that|with)\s+(?P<body>.+)$"),
        # "That was for you": the last sentence dropped as not-for-me was Nova's after all
        # (controller._intent_that_was_for_you replays it). Anchored at both ends so
        # "yes you can" and "I was talking to you about the budget" stay what they are.
        ("that_was_for_you", r"^(?:(?:no|yes|yeah|but|hey|nova|oh)[\s,]+)*"
                             r"(?:that\s+was\s+for\s+you|i\s+was\s+talking\s+to\s+you|i(?:'m|\s+am)\s+talking\s+to\s+you"
                             r"|(?:yes|yeah)[\s,]+you|i\s+meant\s+you|that\s+was\s+to\s+you|i\s+asked\s+you)"
                             r"(?:[\s,]+nova)?[\s.!]*$"),
        # A claim about the speaker, settled by voice and never by a model (persona/creator.py).
        ("creator_claim", r"^(?:(?:hey|so|well|listen|look|you\s+know|but|and|no|yes|actually)[\s,]+)*"
                          r"(?:i(?:\s+am|'m|\s+have|'ve)?\s+(?:the\s+one\s+(?:who|that)\s+)?"
                          r"(?:created?|made|make|built|build|wrote|designed?|developed?|coded?|programmed|invented)\s+(?:you|u|nova)\b"
                          r"|i(?:\s+am|'m)\s+(?:your|ur|nova'?s|the)\s+(?:creator|maker|developer|inventor|author|father|dad|founder)\b"
                          r"|am\s+i\s+(?:your|ur|nova'?s|the)\s+(?:creator|maker|developer|inventor|author|father|dad|founder)\b"
                          r"|did\s+i\s+(?:create|make|build|write|design|develop|code|program|invent)\s+(?:you|u|nova)\b"
                          r"|(?:do\s+you\s+know\s+)?who\s+(?:am\s+i|i\s+am)\b)"),
        # Not "what are you working on?": that asks about the work and got "I'm Nova" (2026-12-19).
        ("identity", r"^(?:so\s+)?(?:who|what)\s+(?:are|r)\s+(?:you|u)\b(?!\s+(?:working|doing|up\s+to|busy|running)\b)"
                     r"|^what(?:.?s| is)\s+your\s+name\b"
                     r"|^(?:introduce|describe|explain)\s+yourself\b"
                     r"|^tell\s+me\s+about\s+(?:yourself|you)\b"
                     r"|^are\s+you\s+(?:an?\s+)?(?:ai|bot|robot|human|real|claude|chatgpt|gemini|llm|program|machine)\b"
                     r"|^(?:who|what)\s+(?:built|made|created|wrote|designed|owns)\s+(?:you|u|nova)\b"
                     r"|^how\s+(?:do|does|did|were|was|are)\s+(?:you|u|nova)\s+(?:work|made|built|created|run)\b"
                     r"|^what\s+(?:ai|model|llm|engine|tech|technology|stack)\b"
                     r"|^(?:what|which)\s+(?:ai|model)\s+(?:do|are)\s+you\b"
                     r"|^(?:so\s+)?(?:what|who)\s+(?:exactly\s+)?am\s+i\s+(?:talking|speaking|dealing)\s+(?:to|with)\b"
                     r"|^are\s+you\s+(?:built|based|running|powered)\s+on\b"),
        ("phone_find", r"^(?:find|locate|ping|ring|where.s|where\s+is)\s+(?:my\s+)?phone\b"),
        # The excluded words matter more than the rule: "phone battery" was reaching
        # this one first and capturing "battery" as a person to ring. Every noun that
        # follows "phone" in one of the rules below has to be listed here, or asking
        # about the phone dials somebody.
        ("phone_call_name", r"^(?:call|ring|dial|phone)\s+(?P<name>(?!it\b|its\b|the\b|a\b|an\b|this\b|that\b|them\b|him\b|her\b|his\b|us\b|me\b|my\b|you\b|your\b|back\b|off\b|out\b|in\b|up\b|on\b|for\b|about\b|later\b|now\b|again\b|someone\b|somebody\b|everyone\b|battery\b|torch\b|flashlight\b|status\b|notifications?\b|clipboard\b|location\b|volume\b|settings\b|camera\b)[a-z][a-z.'-]{1,20}(?:\s+[a-z][a-z.'-]{1,20}){0,2})\s*$"),
        # A number, never a bare word: "call it a day" must not reach the dialler. The
        # phone can be named either side of the number ("call through my phone on 555",
        # "dial 555 on my phone") because that is how people actually say it out loud.
        ("phone_call", r"^(?:call|ring|dial|phone)\s+"
                       r"(?:(?:through|from|on|using|via|with)\s+)?(?:(?:my|the)\s+)?(?:phone\s+)?"
                       r"(?:(?:to|on|at)\s+)?(?P<number>\+?[\d][\d ()-]{5,19})"
                       r"(?:\s+(?:on|from|through|using|via|with)\s+(?:my\s+)?phone)?\s*$"),
        ("phone_torch", r"^(?:turn\s+)?(?:(?P<state>on|off)\s+(?:the\s+)?(?:torch|flashlight)"
                        r"|(?:the\s+)?(?:torch|flashlight)\s+(?P<state2>on|off))\b"),
        ("phone_battery", r"^(?:what'?s|how'?s|check)?\s*(?:my |the )?phone(?:'s)?\s*battery\b"
                          r"|^battery\s+(?:on|of)\s+(?:my\s+)?phone\b"),
        ("phone_buzz", r"^(?:buzz|vibrate)\s+my\s+phone\b"),
        ("phone_open", r"^open\s+(?P<target>.+?)\s+on\s+(?:my\s+)?phone\b"),
        ("phone_notify", r"^(?:notify|ping)\s+my\s+phone\s+(?:saying|with|that)?\s*(?P<body>.+)$"),
        ("phone_status", r"^(?:is\s+)?my\s+phone\s+(?:there|on(?:line)?|connected|reachable)\b"),
        ("cancel_agent", r"^(?:cancel|abort|kill|stop)(?:\s+(?:the|all|both|every))*\s*(?:task|tasks|job|jobs|agent|work|run|execution|everything|it all)\b"),
        # "Ok, stop now!" said over a long reply matched nothing (2026-11-13). The tail is a
        # closed list so "stop the music" and "stop the task" stay what they are.
        ("stop_speaking", r"^(?:(?:ok(?:ay)?|hey|please|nova|alright)[\s,]+)*"
                          r"(?:stop|quiet|shush|shut up|be quiet|enough|that's enough|never ?mind|hold on|bas|ruko|chup)"
                          r"(?:[\s,]+(?:now|it|please|talking|speaking|nova|there|karo|ho ja))*[.!]?$"),
        ("switch_backend", r"^(?:use|switch to|change to|swap to|go with)\s+(?:the\s+)?(?P<backend>claude(?: code)?|cloud|clod|anti[- ]?gravity|gravity|agy|gemini|open ?router|router|free models?|groq|gro[ck]k?|rock|llama|lama|fast model)\b"),
        ("delegate", r"^(?:tell|ask|have|get)\s+(?P<backend>claude(?: code)?|cloud|anti[- ]?gravity|gravity|agy|groq|gro[ck]k?|llama)\s+(?:to\s+)?(?P<task>.+)$"),
        # -- talk modes (assistant/conversation.py) -----------------------------------
        ("talk_mode_off", r"^(?:ok(?:ay)?\s+)?(?:back to work|let'?s get back to work|stop (?:chatting|talking|brainstorming)"
                          r"|(?:end|exit|leave|quit)(?: the)? (?:chat|conversation|brainstorm(?:ing)?|talk)(?: mode)?"
                          r"|(?:normal|work) mode|that'?s all for now)\b"),
        ("brainstorm_recap", r"^(?:what(?:'?ve| have) we got|what do we have)(?: so far)?\b"
                             r"|^(?:recap|sum up|summari[sz]e)(?: it| that| this| the ideas| everything| what we have)?(?: so far)?[.!?]?$"
                             r"|^(?:wrap|sum) (?:it|this|that) up\b|^give me (?:a|the) recap\b"),
        ("brainstorm_on", r"^(?:let'?s|can we|could we|help me|i (?:want|wanna) to|wanna)\s+(?:do (?:a|some) )?brainstorm(?:ing)?\b"
                          r"[\s,:]*(?:(?:about|on|for|some ideas for|ideas for)\s+)?(?P<topic>.*)$"),
        ("brainstorm_on", r"^brainstorm(?:ing)?(?: mode)?\b[\s,:]*(?:(?:about|on|for)\s+)?(?P<topic>.*)$"),
        # Talking *with you*, never "talk to the client": the only one it may be with is me/you.
        ("talk_mode_on", r"^(?:let'?s|can we|could we|(?:i\s+)?(?:just\s+)?(?:want|wanna)(?:\s+to)?|wanna)\s+(?:just\s+)?"
                         r"(?:chat|talk|have a (?:little\s+)?(?:chat|talk|conversation)|hang out)"
                         r"(?:\s+(?:with|to)\s+(?:me|you))?(?:\s+(?:for a bit|for a while|a bit))?"
                         r"(?:\s+about\s+(?P<topic>.+))?[.!?]?$"
                         r"|^(?:chat|conversation|talk(?:ing)?) mode\b"),
        # normalize() has already taken "let's" off the front: "let's chat" arrives as "chat".
        ("talk_mode_on", r"^(?:just\s+)?(?:chat|talk|have a (?:little\s+)?(?:chat|talk|conversation)|hang out)"
                         r"(?:\s+(?:with|to)\s+(?:me|you))?(?:\s+(?:for a bit|for a while|a bit))?"
                         r"(?:\s+about\s+(?P<topic>.+))?[.!?]?$"),
        ("new_plan", r"^(?:let'?s|start|begin|new|make)(?: a)? (?:new )?plan(?:ning)?\b[\s,:]*(?:(?:for|to|about|out)\s+)?(?P<topic>.*)$"),
        # "drop that plan", "clear all the plans that were made". A plan is the thing
        # drafted in this conversation; a saved automation is not one, and the two must
        # never be answered for each other.
        ("clear_plan", r"^(?:clear|scrap|reset|delete|drop|forget|throw away|remove|wipe)"
                       r"(?:\s+all)?(?:\s+(?:the|that|this|these|those|my|our))?\s+plans?\b"),
        ("remove_step", r"^(?:remove|delete|drop)(?: step)? (?:number )?(?P<number>\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b"),
        ("move_step", r"^(?:move|shift)(?: step)? (?:number )?(?P<number>\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:to (?:position |step )?(?P<to>\d+|one|two|three|four|five|six|seven|eight|nine|ten)|(?P<direction>up|down|first|last|to the top|to the end))\b"),
        ("read_plan", r"^(?:read|repeat|what'?s|what is|show|tell me|list)(?: me)?(?: back)?"
                      r"(?:\s+(?:the|that|my|our))?\s+plans?\b|^read it back\b"),
        ("resume_queue", r"^resume(?: the)?(?: (?:queue|queued|waiting)(?: (?:requests|tasks|ones))?)?[.!]?$|^(?:start|run|continue)(?: the)? (?:queue|(?:queued|waiting) (?:requests|tasks|ones))[.!]?$"),
        ("clear_queue", r"^(?:clear|empty|forget|drop|cancel)(?: the)? (?:queue|queued (?:requests|tasks)|waiting (?:requests|tasks))\b"),
        ("execute_plan", r"^(?:go ahead|execute|run|start|kick off|ship|do)(?: it| the plan| this| that| work(?:ing)?)?[.!]?$|^(?:execute|run|start)(?: the)? plan\b|^let'?s do it\b"),
        # A question about progress must never be queued behind the task it asks about,
        # which is what happened to "so how much part of the research is done".
        # Widgets mode's small windows (ui/shell.py): the mini monitor, the task panel, the orb.
        ("window_show", r"^(?:show|open|bring up|bring back)\s+(?:me\s+)?(?:the\s+|my\s+)?(?P<which>mini\s+monitor|monitor|task\s+panel|panel|tasks|widgets|nova\s+button|button|orb)\b"),
        ("window_hide", r"^(?:hide|close|dismiss|put away)\s+(?:the\s+|my\s+)?(?P<which>mini\s+monitor|monitor|task\s+panel|panel|tasks|widgets|nova\s+button|button|orb)\b"),
        # This laptop, read from the kernel without a model (linux/nova_linux/system_status.py).
        ("laptop_health", r"^why\s+is\s+(?:my\s+|the\s+|this\s+)?(?:laptop|computer|pc|system|machine)\s+(?:so\s+|running\s+)?(?:slow|laggy|lagging|hot|loud|hanging|stuck)\b"
                          r"|^what'?s?\s+(?:is\s+)?(?:using|eating|hogging)\s+(?:all\s+)?(?:my\s+|the\s+)?(?:cpu|processor|memory|ram)\b"
                          r"|^(?:how'?s|how\s+is)\s+(?:my\s+|the\s+|this\s+)?(?:laptop|computer|pc|system|machine)(?:\s+doing)?\s*\??$"
                          r"|^(?:system|laptop|computer)\s+(?:health|status|check)\b"
                          r"|^(?:laptop|computer)(?:'s)?\s+battery\b"
                          r"|^how\s+much\s+battery\s+(?:do\s+i\s+have|is\s+left|(?:is\s+)?(?:left\s+)?on\s+(?:my|the|this)\s+(?:laptop|computer))\b"),
        # The desktop's notifications, kept locally (linux/nova_linux/notifications.py).
        ("what_did_i_miss", r"^what\s+did\s+i\s+miss\b"
                            r"|^(?:any|read(?:\s+me)?|show(?:\s+me)?|check|what\s+are)\s+(?:my\s+|the\s+|new\s+|recent\s+)*notifications\b(?!.*\bphone\b)"
                            r"|^(?:did\s+)?anything\s+(?:new\s+)?come\s+in\b"),
        ("now_playing", r"^(?:what'?s|what\s+is)\s+(?:playing|this\s+song|the\s+song|on\s+spotify)\b"
                        r"|^(?:what|which)\s+song\s+(?:is\s+)?(?:this|playing|on)\b"),
        ("status", r"^(?:status|progress)\b"
                   r"|^what'?s\s+(?:the\s+)?(?:status|progress)\b"
                   r"|^what(?:'?s|s| is)? (?:it|the agent|claude|antigravity|groq|nova) doing\b"
                   r"|^what\s+(?:are|r)\s+(?:you|u)\s+(?:working\s+on|doing|up\s+to|busy\s+with|running)\b(?:\s+(?:now|right\s+now|at\s+the\s+moment))?[.!?]*$"
                   r"|^how'?s it going\b"
                   r"|^are you (?:done|finished|still (?:working|on it|going))\b"
                   r"|\bhow (?:much|far|many)\b[^?]{0,40}\b(?:done|left|along|finished|complete[d]?|remaining)\b"
                   r"|^(?:how|where)\s+(?:far|much)\s+(?:are\s+you|have\s+you\s+got)\b"
                   r"|^(?:any|what)\s+progress\b"
                   r"|^what'?s? (?:the )?(?:latest|update) on (?:it|that|the task)\b"),
        ("open_dashboard", r"^(?:open|show)(?: me)?(?: the)? (?:dashboard|visuali[sz]ation|board|canvas|flow ?chart|graph)\b|^visuali[sz]e(?: it| the plan)?\b"),
        ("new_session", r"^(?:new|fresh|reset)(?: agent)? (?:session|conversation|context)\b"),
        # The quick-action chip in the canvas sends the bare word "time", and the rule
        # here matched only two full sentences -- so pressing Nova's own button sent the
        # question to Groq, which has no clock and answered "I'm not able to get the
        # current time right now". A local answer that costs nothing was being missed by
        # punctuation: "whats the time" without the apostrophe missed it too.
        # Careful with the boundaries: "what time does the post office open" is a
        # lookup, not this, and must still reach a brain.
        ("time", r"^(?:the\s+)?time(?:\s+(?:now|please))?[.!?]*$"
                 r"|^what(?:'?s|s| is)\s+the\s+time\b"
                 r"|^what\s+time\s+is\s+it\b"
                 r"|^(?:tell|give)\s+me\s+the\s+time\b"
                 r"|^(?:the\s+)?current\s+time\b"
                 r"|^do\s+you\s+(?:have|know)\s+the\s+time\b"),
        # Same class, same reason: a question with a fixed local answer.
        # Anchored to the end on purpose: "what is the date of the next release" is a
        # question about a project, not about the calendar, and an unanchored \b here
        # swallowed it.
        ("date", r"^(?:the\s+)?date(?:\s+today)?[.!?]*$"
                 r"|^what(?:'?s|s| is)\s+(?:the\s+|today'?s\s+)?date(?:\s+today)?[.!?]*$"
                 r"|^what\s+day\s+is\s+it(?:\s+today)?[.!?]*$"
                 r"|^what'?s?\s+today'?s?\s+date[.!?]*$"),
        # "brief me on recent news" reached the free-model router, which filled the
        # automation's {topic} with "brief me on recent" and said it back out loud.
        # Catching the phrasing here keeps it instant, free and offline instead.
        ("news_briefing", r"^(?:brief\s+me(?:\s+(?:on|about|with))?|what'?s|what is|pull|get|give|read|run|fetch|show|any)?"
                          r"\s*(?:me)?\s*(?:up)?\s*(?:a|the|my|some|any)?\s*(?:recent|latest|today'?s)?\s*"
                          r"(?:news(?:\s+(?:briefing|headlines|update|summary))?|headlines|briefing)"
                          r"(?:\s+(?:briefing|update))?(?:\s+(?:for|on|about)\s+(?P<topic>.+?))?"
                          r"(?:\s+(?:today|now|right now|this morning|please))?[.!?]*$"),
        ("recap", r"^(?:what did (?:we|i|you) (?:do|work on|get done)|(?:give me a |quick )?recap|summari[sz]e (?:the |this |my |our )?(?:session|work|day))(?:\s+(?:in |for |from |of )?(?P<when>today|yesterday|this session|(?:the )?(?:last|previous) session))?\b"),
        # -- the reader window (assistant/reader.py) ---------------------------------
        ("hide_reader", r"^(?:close|hide|dismiss|get rid of)\s+(?:the\s+)?(?:reader|document|report|that window|the window)"),
        # Anchored at the end: "open the documents", "put this song on repeat", "show it in
        # files" and "open its folder" all opened the reader before (golden set, 2026-11-14).
        ("show_reader", r"^(?:show|open|bring up|put)\s+(?:me\s+)?(?:that|this|it|the\s+(?:reader|document|report|last answer))"
                        r"(?:\s+(?:on|up|on\s+screen|back|again))?[.!?]*$"
                        r"|^(?:let me )?read\s+(?:that|it|the\s+(?:document|report))"
                        r"|^on\s+screen"),
        # -- AfterThought, the proactive memory (assistant/afterthought) -------------------
        # Before the publish rules: "forget that memory" is not "forget that draft". "Remember
        # this" is memory; "remember that" / "remember how you did it" stays automation.
        ("memory_remember", r"^(?:remember|memori[sz]e|keep|save|note)\s+this(?:\s+(?:page|window|one))?"
                            r"(?:\s+(?:to|in)\s+(?:your\s+)?memory)?(?:\s*[,:-]?\s*(?:as|about|:)\s+(?P<note>.{2,200}))?\s*[.!]*$"
                            r"|^make\s+a\s+note\s+of\s+this\b(?:\s*[,:-]?\s*(?P<note2>.{2,200}))?$"),
        ("memory_recall", r"^(?:what\s+do\s+(?:you|we)\s+(?:remember|know)\s+about|do\s+you\s+remember"
                          r"|what\s+did\s+(?:i|we)\s+(?:say|decide|note|read|write|find|agree)\s+(?:about|on)"
                          r"|recall|remind\s+me\s+what\s+(?:i|we)\s+(?:said|decided|found|noted)\s+about"
                          r"|search\s+(?:your\s+|my\s+)?memor(?:y|ies)\s+for)\s+(?P<query>.{2,160}?)\s*[?.!]*$"),
        ("memory_accept", r"^(?:that'?s|that\s+was|very|really)\s+(?:useful|helpful|handy|relevant|good\s+to\s+know)\b"
                          r"|^good\s+(?:catch|call|memory)\b|^thanks?,?\s+that\s+helps\b"),
        ("memory_dismiss", r"^(?:that'?s\s+|that\s+was\s+)?not\s+(?:useful|helpful|relevant)\b"
                           r"|^(?:wrong|irrelevant|useless)\s+(?:memory|suggestion)\b|^don'?t\s+need\s+that\b"),
        ("memory_forget", r"^(?:forget|delete|drop)\s+(?:that|this|the\s+last)\s+memory\b"
                          r"|^forget\s+what\s+you\s+(?:just\s+)?(?:suggested|brought\s+up|reminded\s+me\s+of)\b"),
        ("memory_watch", r"^(?:start\s+)?(?:remember(?:ing)?|learn(?:ing)?\s+from|watch(?:ing)?)\s+what\s+i\s+do\s+in\s+(?P<app>.{2,60}?)\s*[.!]*$"),
        ("memory_unwatch", r"^(?:stop|don'?t)\s+(?:remember(?:ing)?|learn(?:ing)?\s+from|watch(?:ing)?)\s+"
                           r"what\s+i\s+do\s+in\s+(?P<app>.{2,60}?)\s*[.!]*$"
                           r"|^(?:stop|don'?t)\s+(?:remember(?:ing)?|learn(?:ing)?\s+from)\s+(?P<app2>[a-z0-9 .+-]{2,40}?)\s*[.!]*$"),
        ("memory_pause", r"^(?:pause|mute|hold|quiet)\s+(?:afterthought|(?:the\s+)?suggestions|(?:the\s+)?memories)"
                         r"(?:\s+for\s+(?P<span>an?\s+hour|one\s+hour|the\s+day|today|\d+\s*(?:hours?|minutes?|mins?)))?\b"),
        ("memory_resume", r"^(?:resume|unpause|unmute|turn\s+on)\s+(?:afterthought|(?:the\s+)?suggestions|(?:the\s+)?memories)\b"),
        ("memory_status", r"^(?:what\s+(?:apps\s+)?are\s+you\s+(?:watching|remembering)|what\s+do\s+you\s+watch"
                          r"|(?:afterthought|memory)\s+status)\b"),
        # -- capture and publishing (assistant/capture, assistant/publish) -----------
        ("stop_recording", r"^(?:stop|end|finish)\s+(?:the\s+)?(?:screen\s+)?record(?:ing)?\b"
                           r"|^(?:that'?s\s+it|cut)[,.!]?\s*(?:stop\s+recording)?$"),
        ("record_screen", r"^(?:start\s+)?record(?:ing)?\s+(?:my\s+|the\s+)?(?:screen|desktop|display)\b"
                          r"|^(?:screen[\s-]?record|capture\s+my\s+screen)\b"
                          r"|^record\s+(?:this|what\s+i'?m\s+doing)\b"),
        ("phone_photo", r"^take\s+(?:a\s+)?(?:photo|picture|pic|snap|shot)\s*"
                        r"(?:(?:with|on|using|from)\s+(?:my\s+)?(?:phone|camera))?\s*"
                        r"(?:with\s+the\s+)?(?P<which>front|back|selfie)?\s*(?:camera)?[.!]?$"),
        # Your projects -> LinkedIn (assistant/publish/showcase.py). Before publish_approve,
        # which owns the bare "post it": these always name a project.
        ("showcase_unposted", r"^(?:which|what)\s+(?:of\s+my\s+)?projects?\s+(?:have(?:n'?t|\s+not)\s+i"
                              r"|are(?:n'?t|\s+not))\s+(?:been\s+|yet\s+)?(?:posted|shared|on\s+linkedin)\b"
                              r"|^(?:list\s+|show\s+)?(?:my\s+)?unposted\s+projects\b"),
        ("showcase_draft", r"^(?:post|share|draft)\s+(?:a\s+(?:linkedin\s+)?post\s+(?:about|for)\s+)?(?:about\s+)?"
                           r"(?:my\s+)?(?:new|newest|latest|next|recent)\s+project"
                           r"(?:\s+(?:on|to)\s+linkedin)?[.!]?$"
                           r"|^(?:post|share)\s+(?:a\s+)?project\s+(?:on|to)\s+linkedin[.!]?$"),
        ("showcase_project", r"^(?:post|share)\s+(?:about\s+)?(?:my\s+)?(?:project\s+)?(?P<project>[\w .'-]{2,40}?)"
                             r"\s+(?:on|to)\s+linkedin[.!]?$"
                             r"|^(?:draft\s+)?(?:a\s+)?linkedin\s+post\s+(?:about|for)\s+(?:my\s+)?(?:project\s+)?"
                             r"(?P<name>[\w .'-]{2,40}?)[.!]?$"),
        # The Story and Technical pieces on the portfolio (assistant/publish/articles.py).
        ("portfolio_articles", r"^(?:write|redo|rewrite|update|make)\s+(?:the\s+|my\s+)?(?:portfolio\s+)?"
                               r"(?:articles?|write-?ups?|story\s+and\s+technical(?:\s+(?:pieces?|posts?|articles?))?)\s+"
                               r"(?:about|on|for|of)\s+(?:the\s+)?(?:my\s+)?(?:project\s+)?(?P<project>[\w .'-]{2,40}?)"
                               r"(?:\s+project)?(?:\s+(?:on|for)\s+(?:my\s+)?portfolio)?[.!]?$"),
        # An explainer video of a project, for YouTube (assistant/publish/video.py).
        ("video_project", r"^(?:make|create|build|do|render)\s+(?:me\s+)?(?:a\s+|an\s+)?(?:new\s+)?"
                          r"(?:youtube\s+|explainer\s+|informative\s+|short\s+)*video\s+"
                          r"(?:about|on|for|explaining|of)\s+(?:the\s+)?(?:my\s+)?(?:project\s+)?(?P<project>[\w .'-]{2,40}?)"
                          r"(?:\s+(?:project))?(?:\s+(?:for|on|to)\s+youtube)?[.!]?$"),
        ("publish_waiting", r"^(?:what'?s|what\s+is|anything)\s+(?:waiting|pending|queued)"
                            r"(?:\s+to\s+(?:go\s+out|post|publish|be\s+posted))?\b"
                            r"|^(?:show|list)\s+(?:my\s+|the\s+)?drafts?\b"),
        ("publish_approve", r"^(?:post|publish|send)\s+it\b(?:\s+now)?[.!]?$"
                            r"|^(?:yes[,.]?\s+)?(?:go\s+ahead\s+and\s+)?send\s+(?:the|that|this)\s+(?:e-?mail|mail|reply)(?:\s+now)?[.!]?$"
                            r"|^(?:yes[,.]?\s+)?(?:go\s+ahead\s+and\s+)?(?:post|publish)\s+(?:it|that|the\s+draft)\b"),
        # "drop that" is a draft; "drop that plan" is the plan. The lookahead is what
        # keeps this rule from stealing every plan and step phrasing that starts the
        # same way -- it did, and the answer came back about drafts.
        ("publish_discard", r"^(?:drop|discard|bin|delete|scrap|forget)\s+"
                            r"(?:the\s+(?:draft|post)(?!\s+(?:e-?mail|mail|reply)s\b)|(?:it|that|this)(?!\s+(?:plan|step|task|goal|automation|e-?mail|mail|message)))\b"
                            r"|^(?:drop|discard|scrap)\s+(?:the|that|this)\s+(?:e-?mail|mail|reply)\s+draft\b"
                            r"|^don'?t\s+(?:post|publish|send)\s+(?:it|that)\b"),
        # -- your schedule (assistant/schedule): read back instantly, no agent turn -----
        ("schedule_list", r"^(?:what(?:'s|\s+is)\s+(?:on\s+)?my\s+(?:schedule|calendar|agenda|day)"
                          r"|what\s+do\s+i\s+have(?:\s+on)?|(?:read|tell)\s+(?:me\s+)?my\s+(?:schedule|agenda)"
                          r"|what(?:'s|\s+is)\s+(?:on\s+)?(?:the\s+)?(?:schedule|plan))"
                          r"(?:\s+(?:for|on))?\s*(?P<day>today|tonight|tomorrow|day after tomorrow"
                          r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day)?\s*[?.!]*$"),
        # -- acting first (assistant/proactive): the work brief and long-term goals ------
        ("work_brief", r"^(?:brief me|catch me up|fill me in)(?:\s+(?:on|about)\s+(?:my|the)\s+(?:work|projects?|day))?[.!?]*$"
                       r"|^what(?:'?s| is)\s+on\s+my\s+plate(?:\s+today)?[.!?]*$"
                       r"|^what\s+(?:should|do)\s+i\s+(?:need\s+to\s+)?(?:work\s+on|do|get\s+done)(?:\s+(?:today|now|next|first))?[.!?]*$"
                       r"|^what\s+needs\s+(?:doing|to\s+be\s+done)(?:\s+today)?[.!?]*$"),
        ("objectives_list", r"^(?:what\s+are|list|show(?:\s+me)?)\s+(?:my|your|our|the)\s+long[- ]term\s+goals\b"
                            r"|^how\s+are\s+(?:my|your|our|the)\s+long[- ]term\s+goals\b"),
        ("objective_stop", r"^(?:stop|drop|pause|cancel)\s+(?:the\s+|my\s+)?long[- ]term\s+goal\s+(?:to\s+|of\s+|about\s+|on\s+)?(?P<what>.{3,200})$"
                           r"|^(?:the\s+|my\s+)?long[- ]term\s+goal\s+(?:to\s+|of\s+|about\s+|on\s+)?(?P<finished>.{3,200}?)\s+is\s+(?:done|finished|complete)[.!]*$"),
        ("objective_add", r"^(?:take\s+this\s+on|(?:add|set|new)\s+(?:a\s+|as\s+a\s+)?long[- ]term\s+goal|(?:my|a|our)\s+long[- ]term\s+goal\s+is)"
                          r"\s*[:,]?\s*(?:to\s+)?(?P<what>.{4,300})$"),
        # -- standing goals (assistant/goals): the things Nova starts by itself ------
        ("goals_list", r"^(?:what|which)\s+(?:are\s+)?(?:your|the|my)?\s*standing\s+goals?\b"
                       r"|^what\s+(?:are\s+you|do\s+you)\s+do(?:ing)?\s+(?:on\s+your\s+own|by\s+yourself|without\s+me)\b"
                       r"|^list\s+(?:your\s+|my\s+)?(?:standing\s+)?goals\b"),
        # "every morning tell me what changed in my repos" -> a daily goal whose text is the rest.
        ("goal_add", r"^every\s+(?P<cadence>morning|day|hour|week|monday|evening|night)[,:]?\s+(?P<what>.{4,200})$"
                     r"|^(?:each|each\s+and\s+every)\s+(?P<cadence2>morning|day|hour|week)[,:]?\s+(?P<what2>.{4,200})$"),
        # -- reviewing what the assistant wrote for itself (automation/staging.py) ---
        ("pending_automations", r"^(?:what|which|any)\s+(?:automations?|patches?|changes?)\s+"
                                r"(?:are\s+)?(?:waiting|pending|for\s+(?:me|review))\b"
                                r"|^(?:show|list)\s+(?:me\s+)?(?:the\s+)?(?:pending|waiting|proposed)\s+automations?\b"),
        # Deliberately not claiming "anything waiting for me": publish_waiting answers
        # that about drafts, and two rules competing for one sentence is a coin toss.
        # "automation" is often heard as "optimization", and a proposal may be called a fix.
        ("approve_automation", r"^(?:keep|approve|accept|save|use)\s+(?:that|the|this)\s+"
                               r"(?:automation|optimi[sz]ation|fix|change|patch)s?\b"
                               r"|^(?:keep|approve|accept)\s+(?:it|that)\s+automation\b"
                               r"|^(?:put|move)\s+(?:that|it)\s+(?:automation\s+)?in(?:to\s+service)?\b"
                               # The answer to "it won't run until you tell me to keep it":
                               # "keep it" went to a model, which grepped the code to approve it.
                               r"|^(?:yes,?\s+)?(?:keep|save|approve)\s+(?:it|that|this(?:\s+one)?)[.!]?$"),
        ("reject_automation", r"^(?:drop|discard|bin|delete|reject|scrap|forget)\s+(?:that|the|this)\s+automation\b"
                              r"|^don'?t\s+(?:keep|save|use)\s+(?:that|it)\s+automation\b"),
        ("list_automations", r"^(?:list|show|what are)(?: me)?(?: my| the)? (?:automations|macros|routines|scripts)\b"),
        ("remember_automation", r"^(?:remember|teach yourself|learn from)\s+(?:how you (?:did|do)\s+)?(?:that|this|it)\b.*$"
                                 r"|^(?:save|turn)\s+(?:that|this|it)(?:\s+one)?\s+(?:as|into)\s+(?:an?\s+)?(?:automation|instant\s+command|macro|script)\b.*$"),
        # -- pointing at things on screen (assistant/pointing.py, controller_pointing.py) --
        # Each falls through to the agent when nothing on screen fits, so "how do I cook
        # rice" still gets an answer. Before find_item, which would take "where is the
        # mute button" for a file search.
        ("do_pointed", r"^(?:(?:yes|yeah|yep|sure|ok(?:ay)?)[,\s]+)?(?:do\s+it|do\s+that|click\s+(?:it|that)|press\s+(?:it|that)"
                       r"|tap\s+(?:it|that)|go\s+ahead(?:\s+and\s+(?:click|press)\s+it)?)(?:\s+(?:for\s+me|now|please))?[.!]*$"),
        ("point_at", r"^(?:(?:no|nah)[,.!]?\s+)?(?:not\s+that[,.!]?\s+)?(?:i\s+(?:want|need)\s+to\s+know\s+|tell\s+me\s+)?"
                     r"(?:how\s+(?:do|can|could|would|should)\s+i|how\s+to)\s+(?P<what>.{2,80}?)[?.!]*$"
                     r"|^where(?:'s|\s+is|\s+are|\s+do\s+i\s+find|\s+can\s+i\s+find)\s+(?:the\s+)?(?P<what2>.{2,60}?)\s+"
                     r"(?:button|option|icon|setting|menu|tab|toggle|switch|control)s?(?:\s+(?:here|on\s+(?:this|the)\s+screen))?[?.!]*$"
                     r"|^show\s+me\s+(?:where\s+(?:is\s+|to\s+)?|how\s+to\s+|which\s+button\s+)(?P<what3>.{2,60}?)[?.!]*$"
                     r"|^(?:just\s+)?point\s+(?:me\s+)?(?:at|to|out)\s+(?:the\s+)?(?P<what4>.{2,90}?)[?.!]*$"
                     r"|^(?:just\s+)?(?:draw|mark|ring|circle|highlight|show\s+me)\s+(?:me\s+)?where\s+(?:to|i\s+(?:should|can))\s+"
                     r"(?:click|press|tap)(?:\s+(?:to|for)\s+(?P<what5>.{2,60}?))?[?.!]*$"
                     r"|^show\s+me\s+the\s+(?P<what6>.{2,60}?)\s+(?:button|option|icon|setting|menu|tab|toggle|switch|control)[?.!]*$"
                     # "ring the maximize button" was a phone call to "maximize", and "show
                     # me maximize" went to a brain that pressed it (2026-12-05). Showing is
                     # never pressing.
                     r"|^(?:(?:no|nah|just)[,.!]?\s+)*(?:show|highlight|circle|mark|ring)\s+(?:me\s+)?(?:the\s+)?(?P<what7>.{2,60}?)\s+"
                     r"(?:button|option|icon|menu|tab|toggle|switch|control)[?.!]*$"
                     r"|^(?:(?:no|nah|just)[,.!]?\s+)*(?:highlight|circle)\s+(?:the\s+)?(?P<what8>.{2,60}?)[?.!]*$"
                     r"|^(?:(?:no|nah|just)[,.!]?\s+)*show\s+me\s+(?:the\s+)?(?P<what9>minimi[sz]e|maximi[sz]e|close|settings|menu|"
                     r"share(?:\s+screen)?|mute|unmute|back|search|send|download|upload|save|print)(?:\s+one)?[?.!]*$"),
        ("click_on_screen", r"^(?:click|press|tap|hit)\s+(?:on\s+)?(?:the\s+)?(?P<what>(?!it\b|that\b).{2,60}?)(?:\s+button)?[.!]*$"),
        # Local computer commands (handled by assistant/system/voice.py; they fall
        # through to the agent when nothing on disk matches confidently).
        ("wrong_result", r"^(?:no[,.!]?\s+)?(?:(?:not|wrong)\s+(?:that|this|the)?\s*(?:one|file|folder|app)|(?:(?:open|i meant|i mean)\s+)?the other (?:one|file|folder|app)|that'?s (?:the )?wrong(?: one| file| folder| app)?)[.!]?$"),
        ("open_result", r"^open (?:the )?(?:number |result |item )?(?P<number>\d+|one|two|three|four|five|first|second|third|fourth|fifth)(?: one| result)?$"),
        ("reveal_result", r"^(?:show|reveal|open) (?:it|that|this) in (?:the )?(?:file )?(?:explorer|folder)\b"),
        ("find_duplicates", r"^(?:find|show|look for|check for|scan for|any) (?:the |me )?duplicates?(?: files)?(?:\s+in\s+(?:my\s+|the\s+)?(?P<where>.+?))?(?: folder)?$"),
        ("reindex", r"^(?:re-?index|rebuild (?:the )?index|refresh (?:the )?index|update (?:the )?index|rescan (?:my )?files)\b"),
        ("most_used", r"^(?:what are |show )?(?:me )?my (?:most used|top|favou?rite) (?P<kind>apps|files|folders)\b"),
        ("find_item", r"^(?:find|search for|locate|where(?:'s| is| are))\s+(?:my\s+|the\s+|a\s+|an\s+)?(?:(?P<kind>file|folder|directory|app|application|program)\s+(?:called\s+|named\s+)?)?(?P<target>.+?)(?:\s+(?P<kind2>file|folder|directory|app))?$"),
        # Not "open X and prompt it to ..." or "open X in antigravity": opening is only the
        # first half of those, and the target came out as "claude and prompt it to write a poem".
        # Nor "open X and open Y in it": a second command after "and" needs more than a file search.
        # "open news in chrome" was a file search for "news in chrome", which failed and
        # went to a brain that asked "which news site or topic?" (2026-12-05). Opening
        # news needs no question: a topic is a news search, no topic is the usual site.
        ("open_news", r"^(?:(?:no|okay|ok|now|just|then)[,\s]+)*(?:open|launch|bring\s+up|pull\s+up|show(?:\s+me)?)\s+(?:up\s+)?"
                      r"(?:the\s+|some\s+|me\s+)?(?:(?:latest|current|today'?s|recent)\s+)?(?:(?P<topic>[\w.'&-]+(?:\s+[\w.'&-]+){0,3}?)\s+)?"
                      r"news(?:\s+(?:about|on|for|of)\s+(?P<topic2>.{2,40}?))?"
                      r"(?:\s+(?:in|on)\s+(?:chrome|the\s+browser|browser|google))(?:\s+(?:please|now))?[.!]*$"
                      r"|^(?:(?:no|okay|ok|now|just|then)[,\s]+)*(?:open|launch)\s+(?:the\s+|some\s+)?(?:(?:latest|current|today'?s)\s+)?"
                      r"(?:(?P<topic3>(?!the\b|some\b)[\w.'&-]+(?:\s+[\w.'&-]+){0,3}?)\s+news|news\s+(?:about|on|for|of)\s+(?P<topic4>.{2,40}?))"
                      r"(?:\s+(?:please|now))?[.!]*$"),
        ("open_item", r"^(?!.*\band\s+(?:prompt|ask|tell|get|have|make)\s+(?:it|him|her|them)\b)"
                      r"(?!.*\band\s+(?:then\s+)?(?:open|play|close|search|find|go|create|make|write|run|start|fill|book)\b)"
                      r"(?!.*\bin\s+anti[- ]?gravity\b)(?:open|launch)\s+(?:up\s+)?(?:my\s+|the\s+|a\s+)?(?:(?P<kind>file|folder|directory|app|application|program)\s+(?:called\s+|named\s+)?)?(?P<target>.+?)(?:\s+(?P<kind2>file|folder|directory|app))?$"),
    ]
]

LOCAL_INTENTS = {"wrong_result", "open_result", "reveal_result", "find_duplicates", "reindex", "most_used", "find_item", "open_item"}

_NUMBERS = {w: str(i) for i, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}


def normalize(text: str) -> str:
    """The shared clean-up (assistant/normalise.py), in the speaker's case: intent
    arguments such as a text message's body keep their capitals."""
    from .normalise import normalise

    return normalise(text).cased


def match_intent(text: str) -> Intent | None:
    clean = normalize(text)
    for name, pattern in _RULES:
        m = pattern.search(clean)
        if m:
            args = {k: v.strip(" .?!") for k, v in m.groupdict().items() if v}
            for key in ("number", "to"):
                if key in args:
                    args[key] = _NUMBERS.get(args[key].lower(), args[key])
            return Intent(name, args)
    return None


# How speech recognition tends to spell a short name it doesn't know.
_WAKE_MISHEARINGS = {
    "nova": ["novah", "nover", "novo", "nava", "noba", "nuova", "noah", "noaa", "no va"],
}
# Only greetings and fillers may come before the wake word: "okay, hey Nova, ..."
# Openers people say before a name -- "Yeah, Nova, ..." was ignored as having no wake word.
# Only interjections: a sentence that merely mentions Nova ("I told Nova") must still not count.
_WAKE_LEAD = (r"(?:(?:hey|hi|hello|okay|ok|yo|oh|so|um+|uh+|alright|and|yeah|yes|yep|yup|well|right"
              r"|hmm+|now|but|listen|look|wait|please)\b[\s,.!]*)*")
_wake_patterns: dict[tuple[str, tuple[str, ...]], re.Pattern[str]] = {}


def _wake_pattern(wake_word: str, aliases: tuple[str, ...]) -> re.Pattern[str]:
    key = (wake_word.lower(), aliases)
    if key not in _wake_patterns:
        names = {key[0], *(a.lower() for a in aliases), *_WAKE_MISHEARINGS.get(key[0], [])}
        spelled = (re.escape(n).replace(r"\ ", r"[\s-]?") for n in sorted(names, key=len, reverse=True))
        _wake_patterns[key] = re.compile(rf"^\W*{_WAKE_LEAD}(?:{'|'.join(spelled)})(?:'s)?\b[\s,.!?:;-]*", re.I)
    return _wake_patterns[key]


def strip_wake_word(text: str, wake_word: str, aliases: list[str] | tuple[str, ...] = ()) -> tuple[bool, str]:
    """Return (heard_wake_word, remaining_text). The wake word has to open the sentence,
    after at most a greeting or filler, so "I told Nova..." on a video doesn't count."""
    if not wake_word:
        return True, text
    m = _wake_pattern(wake_word, tuple(aliases)).match(text)
    return (True, text[m.end():]) if m else (False, text)



def names_wake_word(text: str, wake_word: str, aliases: list[str] | tuple[str, ...] = ()) -> tuple[bool, str]:
    """(said the name anywhere, text without a closing ", Nova").

    strip_wake_word only accepts the name at the start, which is right for a stranger's
    voice ("I told Nova" on a video must not count). For the owner's verified voice it
    dropped real requests as "not for me": "Okay, goodbye Nova", "I couldn't point this
    time Nova- no, I meant the home folder". Only the name itself and configured
    aliases count here, not the looser mishearings ("no va", "noah") used at the start.
    """
    if not wake_word:
        return False, text
    names = sorted({wake_word.lower(), *(a.lower() for a in aliases)}, key=len, reverse=True)
    alt = "|".join(re.escape(n).replace(r"\ ", r"[\s-]?") for n in names)
    if not re.search(rf"\b(?:{alt})\b", text, re.I):
        return False, text
    rest = re.sub(rf"[\s,.;:-]*\b(?:{alt})\b[\s.!?]*$", "", text, flags=re.I).strip()
    return True, rest or text

# One plain phrasing per intent worth catching loosely, for assistant/matching.py. The
# strict rules above stay the only fast path; these are what a near miss is compared
# against before a request is given to an agent. Slot names must match the handler's
# keyword arguments, because that is how the guess is called.
EXAMPLES: tuple[tuple[str, str], ...] = (
    ("phone_find", "find my phone"),
    ("phone_find", "where is my phone"),
    ("phone_torch", "turn on the torch"),
    ("phone_torch_off", "turn off the torch"),
    ("phone_battery", "how much battery is on my phone"),
    ("phone_call_name", "call {name}"),
    ("phone_sms_name", "text {name} saying {body}"),
    ("phone_notify", "send a note to my phone saying {body}"),
)


def example_corpus() -> list[tuple[str, str, str]]:
    return [("intent", name, phrase) for name, phrase in EXAMPLES]
