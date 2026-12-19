"""Nova acting first, from what the owner is really working on (docs/proactive.md).

    directory.py   data/projects.json: every project, which are active, what is left open
    sources.py     mail, calendar, notes and Notion, each saying so when it can't be read
    brief.py       those facts as a short spoken brief, checked against the facts
    objectives.py  long-term goals and what has been done towards them
    severity.py    what a step may do alone, and how everything else is asked
    worker.py      one unattended step on a goal, by a free model with no shell
    service.py     when to look, work, brief and ask
"""

from .service import ProactiveService

__all__ = ["ProactiveService"]
