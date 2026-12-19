"""`nova proactive projects [--all] | brief [--facts] | goals | add "<goal>" | step [id] | pause|done "<words>"`"""

from __future__ import annotations

import json
import time


def build(settings=None):
    from ..agents import web
    from ..config import load_settings
    from ..driver.loop import ChatBrain
    from ..events import EventBus
    from ..paths import APP_DIR
    from ..today import ical, sources as today_sources
    from .service import ProactiveService

    settings = settings or load_settings()

    def brain():
        return ChatBrain(settings.proactive.brain, settings)

    def compose(instructions: str, prompt: str) -> str:
        message = brain().chat([{"role": "system", "content": instructions}, {"role": "user", "content": prompt}], [])
        return message.get("content") or ""

    def agenda(start, end):
        import os

        out = []
        for url in os.environ.get(settings.today.calendar_env, "").split(","):
            if url.strip().startswith("http"):
                text = today_sources.calendar_text(url.strip())
                if text is None:
                    raise RuntimeError("the calendar address didn't answer")
                out += [f"{e['start']:%a %H:%M}: {e['title']}" for e in
                        ical.occurrences(ical.parse(text, "calendar"), start, end)]
        return out

    bus = EventBus()
    bus.subscribe("log", lambda event: print("  ·", event.data.get("text", "")))
    return ProactiveService(settings.proactive, APP_DIR / "data", bus, compose=compose, brain=brain, web=web,
                            agenda=agenda)


def main(argv: list[str]) -> int:
    command, rest = (argv[0] if argv else ""), argv[1:]
    service = build()
    if command == "projects":
        service.directory.refresh()
        print(service.directory.table("--all" in rest))
    elif command == "brief":
        if "--facts" in rest:
            known, missing = service.gather()
            print(json.dumps(known, indent=1, ensure_ascii=False))
        else:
            made, missing = service.make_brief()
            print(made["say"])
            if made["goal"]:
                print("Would offer:", json.dumps(made["goal"], ensure_ascii=False))
        for line in missing:
            print("couldn't read", line)
    elif command == "goals":
        for goal in service.goals.all():
            print(f"{goal['id']}  {goal['status']:7} {goal['title']}" + (f"  [{goal['project']}]" if goal["project"] else ""))
            for step in goal["steps"][-3:]:
                print(f"     {time.strftime('%d %b %H:%M', time.localtime(step['at']))}  {step['did']}")
            if goal.get("question"):
                print(f"     needs you: {goal['question']['say']}")
    elif command == "add" and rest:
        goal = service.take_on(" ".join(rest))
        print(f"{goal['id']}  {goal['title']}" + (f"  [{goal['project']}]" if goal["project"] else "") if goal else "Say what you want done.")
    elif command == "step":
        goal = service.goals.get(int(rest[0])) if rest else service.goals.due(0)
        if goal is None:
            print("No goal to work on.")
            return 1
        result = service.work_on(goal["id"])
        if result:
            print(f"{result.did}\nfiles: {', '.join(result.files) or '-'}\nnext: {result.next_step or '-'}"
                  f"\nneeds: {json.dumps(result.needs) if result.needs else '-'}")
        return 0 if result and result.ok else 1
    elif command in ("pause", "done") and rest:
        goal = service.drop(" ".join(rest)) if command == "pause" else service.finish(" ".join(rest))
        print(f"{command}: {goal['title']}" if goal else "No goal like that.")
    else:
        print(__doc__)
        return 2
    return 0
