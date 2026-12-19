"""Back on a project: a relevant question about the next step, from the last session."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from assistant.afterthought import resume

NOW = 1_800_000_000.0


def write_session(root: Path, cwd: str, sid: str, entry: str, ended: float, title: str = "",
                  asks=("fix the afterthought suggestions please",), reply: str = "") -> Path:
    folder = root / "".join(c if c.isalnum() else "-" for c in cwd)
    folder.mkdir(parents=True, exist_ok=True)
    lines = [{"type": "user", "entrypoint": entry, "cwd": cwd, "message": {"role": "user", "content": a}}
             for a in asks]
    if reply:
        lines.append({"type": "assistant", "message": {"content": [{"type": "text", "text": reply}]}})
    if title:
        lines.append({"type": "ai-title", "aiTitle": title})
    path = folder / f"{sid}.jsonl"
    path.write_text("\n".join(json.dumps(l, separators=(",", ":")) for l in lines) + "\n")
    os.utime(path, (ended, ended))
    return path


class Resume(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cwd = "/home/u/DATA/Projects/Own-Products/Assistant"
        self.offers, self.inputs, self.opened = [], [], []
        self.answer = {"say": "Last time you made AfterThought quieter; the three-day check is open. Look at "
                              "this week's numbers?", "on_yes": "Show AfterThought's numbers for this week."}

        def think(text):
            self.inputs.append(text)
            return self.answer

        self.watcher = resume.ResumeWatcher(lambda q, r, a: self.offers.append((q, r, a)), lambda: True,
                                            self.root / "state.json", root=self.root, clock=lambda: NOW,
                                            launch=self.opened.append, think=think)
        self.watcher.threaded = False

    def test_nova_background_sessions_are_never_last_time(self):
        write_session(self.root, self.cwd, "mine", "cli", NOW - 7200, "AfterThought fixes")
        write_session(self.root, self.cwd, "novas", "sdk-cli", NOW - 3600)
        self.assertEqual(self.watcher.last_session(self.cwd).session_id, "mine")

    def test_a_return_asks_the_models_question_and_yes_runs_its_request(self):
        write_session(self.root, self.cwd, "mine", "cli", NOW - 7200, "AfterThought fixes",
                      reply="Done: AfterThought skips the window in front. Left: the three-day check.")
        self.assertTrue(self.watcher.on_return(self.cwd))
        question, request, _ = self.offers[0]
        self.assertEqual(question, self.answer["say"])
        self.assertIn("Show AfterThought's numbers", request)
        self.assertIn(self.cwd, request)
        self.assertIn("three-day check", self.inputs[0])

    def test_keys_never_reach_the_model(self):
        token = "ntn_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        write_session(self.root, self.cwd, "mine", "cli", NOW - 7200, asks=(f"here is the token {token} ok",))
        self.watcher.on_return(self.cwd)
        self.assertNotIn(token, self.inputs[0])

    def test_without_a_model_it_offers_to_reopen_the_session(self):
        self.watcher.think = lambda text: None
        write_session(self.root, self.cwd, "mine", "cli", NOW - 7200, "AfterThought fixes")
        self.watcher.on_return(self.cwd)
        question, request, answered = self.offers[0]
        self.assertIn("AfterThought fixes", question)
        self.assertEqual(request, "")
        answered(True)
        self.assertEqual(self.opened[0].session_id, "mine")

    def test_not_after_a_short_break_and_once_per_cooldown(self):
        write_session(self.root, self.cwd, "recent", "cli", NOW - 600)
        self.assertFalse(self.watcher.on_return(self.cwd))
        write_session(self.root, self.cwd, "recent", "cli", NOW - 7200)
        self.assertTrue(self.watcher.on_return(self.cwd))
        self.assertFalse(self.watcher.on_return(self.cwd))

    def test_editor_window_and_a_new_cli_session_both_count(self):
        write_session(self.root, self.cwd, "old", "cli", NOW - 7200, "AfterThought fixes")
        self.watcher.on_window("VS Code", "service.py — Assistant — Visual Studio Code")
        self.assertEqual(len(self.offers), 1)
        (self.root / "state.json").unlink()
        self.watcher.poll()                       # primes: what exists is not new
        write_session(self.root, self.cwd, "new", "cli", NOW)
        self.watcher.poll()
        self.assertEqual(len(self.offers), 2)
        self.watcher.on_window("Chrome", "Assistant — GitHub")     # not an editor
        self.assertEqual(len(self.offers), 2)


if __name__ == "__main__":
    unittest.main()
