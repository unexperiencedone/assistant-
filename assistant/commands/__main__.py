"""`nova commands ...`: look at how Nova understands a sentence, from a shell.

    nova commands parse "arijit singh laga do"   the frame the rules read (offline)
    nova commands list                           every action, with its executor
    nova commands migrate                        merge task counts under action names (once)
"""

from __future__ import annotations

import json
import sys

from ..config import load_settings
from ..paths import APP_DIR
from . import load, parse


def main(argv: list[str]) -> int:
    settings = load_settings()
    catalogue = load(settings.base_dir / settings.commands.path)
    what = argv[0] if argv else "list"
    if what == "parse":
        text = " ".join(argv[1:])
        frame = parse(text, catalogue, settings.commands.sites)
        if frame is None:
            print("no frame by rules (the free model or an agent would decide)")
            return 1
        action = catalogue.get(frame.action)
        print(json.dumps({"action": frame.action, "slots": frame.slots, "score": frame.score,
                          "runs": action.executor(frame.slots), "says": action.describe(frame.slots)}, indent=2))
        return 0
    if what == "list":
        for action in catalogue.actions.values():
            print(f"{action.name:22} {action.run:36} {action.describe()}")
        return 0
    if what == "migrate":
        from .migrate import migrate

        before, after = migrate(APP_DIR / "data" / "task_frequency.json", catalogue)
        print(f"task_frequency.json: {before} task types -> {after}")
        return 0
    if what == "eval":
        from .evaluate import main as eval_main

        return eval_main(argv[1:])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
