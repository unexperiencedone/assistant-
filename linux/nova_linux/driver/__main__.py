"""`nova driver "<task>"`: run one task through the terminal driver, headless.

    nova driver "what's the volume, and turn it down 10%"
    nova driver --brain nvidia --cwd ~/DATA/Projects/x "run the tests and tell me what failed"
    nova driver --dry-run "clear my Downloads of .tmp files"   (plans; runs nothing)
    nova driver --check "rm -rf ~/Downloads"                    (the policy's verdict, no brain)

Commands that need a yes are asked here, on the terminal; with --yes-to-nothing (or no
terminal) every such command is answered no.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from assistant.paths import APP_DIR


def _ask_on_terminal(enabled: bool):
    def ask(what: str, why: str) -> bool:
        if not enabled or not sys.stdin.isatty():
            print(f"  ? {what} ({why}) -> no (nobody to ask)")
            return False
        try:
            answer = input(f"  ? {what}\n    {why}. Allow? [y/N] ")
        except EOFError:
            return False
        return answer.strip().lower() in ("y", "yes")
    return ask


def _show_step(name: str, arguments: dict, result: str) -> None:
    shown = arguments.get("command") or arguments.get("path") or arguments.get("answer") or ""
    first = result.splitlines()[0] if result else ""
    print(f"  · {name} {shown}".rstrip()[:160])
    if name != "done":
        print(f"    {first[:160]}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nova driver", description="Run one task through Nova's terminal driver.")
    parser.add_argument("task", nargs="*", help="what to do, in plain words")
    parser.add_argument("--brain", default=None, choices=["groq", "nvidia", "openrouter"],
                        help="default: [driver] brain in config.toml")
    parser.add_argument("--cwd", default=str(Path.home()), help="working folder (writes allowed under it)")
    parser.add_argument("--write", action="append", default=[], help="another folder writes are allowed in")
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--timeout", type=float, default=None, help="seconds per command")
    parser.add_argument("--dry-run", action="store_true", help="plan only: nothing is run")
    parser.add_argument("--yes-to-nothing", action="store_true", help="answer no to every question")
    parser.add_argument("--json", action="store_true", help="print the result as one JSON object")
    parser.add_argument("--check", metavar="COMMAND", help="print the policy's verdict on a command and exit")
    parser.add_argument("--config", default=None, help="config.toml to read (its .env holds the keys)")
    args = parser.parse_args(argv)

    if args.check is not None:
        from .policy import Policy

        verdict = Policy([args.cwd, *args.write]).check(args.check, args.cwd)
        print(f"{verdict.kind}\t{verdict.reason}")
        return 0 if verdict.kind != "refuse" else 2
    task = " ".join(args.task).strip()
    if not task:
        parser.error("say what to do")

    from assistant.config import DEFAULT_CONFIG, load_settings
    from .loop import ChatBrain, Driver

    settings = load_settings(args.config or DEFAULT_CONFIG)
    conf = settings.driver
    try:
        brain = ChatBrain(args.brain or conf.brain, settings)
    except (RuntimeError, ValueError) as exc:
        print(json.dumps({"ok": False, "status": "error", "answer": str(exc)}) if args.json else exc)
        return 1
    driver = Driver(brain, args.cwd, _ask_on_terminal(not args.yes_to_nothing and not args.json),
                    write_roots=args.write, max_steps=args.max_steps or conf.max_steps,
                    step_timeout=args.timeout or conf.step_timeout, output_chars=conf.output_chars,
                    dry_run=args.dry_run, transcript_dir=APP_DIR / "data" / "driver",
                    on_step=None if args.json else _show_step)
    if not args.json:
        print(f"driver · {brain.label} · {driver.cwd}{' · dry run' if args.dry_run else ''}")
    result = driver.run(task)
    if args.json:
        print(json.dumps(asdict(result), ensure_ascii=False))
    else:
        print(f"\n{result.answer}\n\n[{result.status}, {result.steps} steps, {result.seconds}s · {result.transcript}]")
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
