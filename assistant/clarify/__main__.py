"""`nova ask`: a headless job asks the owner a question and waits for the answer.

    nova ask "Which database?" -o "Postgres: the one we already run" -o "SQLite: one file, no server"
    nova ask "Delete the old build folder?" -o "Yes: delete it" -o "No: keep it" --risky --timeout 300

Prints what the job should be told (exactly what an in-process brain gets from ask_user),
and exits 0 when there is an answer to act on -- chosen, typed, or the recommended option
after the timeout -- 3 when the job should stop (cancelled, or a risky question nobody
answered), 1 when Nova isn't reachable. This is how an opencode template becomes
interactive: its policy allows `nova ask`, and the command blocks until you answer.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="nova ask", description="Ask the owner a question and wait.")
    parser.add_argument("question")
    parser.add_argument("-o", "--option", action="append", default=[],
                        help="'Label: description', recommended first (up to 4)")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--risky", action="store_true", help="never decided by the timeout")
    parser.add_argument("--multi", action="store_true", help="more than one option may be chosen")
    parser.add_argument("--no-other", action="store_true", help="only the options, no free answer")
    parser.add_argument("--task", default=None)
    args = parser.parse_args(argv)

    from ..config import load_settings
    from ..ui import auth

    settings = load_settings()
    token_path = Path(os.path.expandvars(settings.ui.token_file)).expanduser()
    token = auth.read(token_path if token_path.is_absolute() else settings.base_dir / token_path)
    body = {"text": args.question, "options": args.option, "timeout": args.timeout, "risky": args.risky,
            "multi": args.multi, "allow_other": not args.no_other, "task": args.task, "source": "cli"}
    request = urllib.request.Request(f"http://127.0.0.1:{settings.ui.web_port}/api/clarify/ask",
                                     data=json.dumps(body).encode(), method="POST",
                                     headers={auth.HEADER_NAME: token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=args.timeout + 60) as response:
            reply = json.loads(response.read())
    except urllib.error.HTTPError as error:
        reply = json.loads(error.read() or b"{}")
    except (OSError, ValueError) as error:
        print(f"Nova isn't reachable on port {settings.ui.web_port} ({error}). Is it running?")
        return 1
    if not reply.get("ok"):
        print(f"Couldn't ask: {reply.get('said', reply)}")
        return 1
    print(reply.get("for_model", ""))
    return 3 if reply.get("stopped") or reply.get("how") == "cancel" else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
