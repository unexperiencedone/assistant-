"""Keys never reach a brain or the history; brains don't ask for them, or ask ten questions."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant import secrets_guard as guard
from assistant.agents import tools
from assistant.controller import Controller

TOKEN = "ntn_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v2W3"   # made up, the right shape


def setUpModule():
    # A guard for the guard's own tests: they must never write the real .env.
    from assistant.paths import APP_DIR

    real = (APP_DIR / ".env").resolve()
    original = guard.save_to_env

    def checked(path, name, value):
        if Path(path).resolve() == real:
            raise AssertionError("a test tried to write the real .env")
        return original(path, name, value)

    patcher = mock.patch.object(guard, "save_to_env", checked)
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


class Recognise(unittest.TestCase):
    def test_known_prefixes_name_their_env_variable(self):
        self.assertEqual(guard.find(f"here: {TOKEN}").env_name, "NOTION_TOKEN")
        self.assertEqual(guard.find("gsk_" + "a1" * 20).env_name, "GROQ_API_KEY")

    def test_ordinary_text_hashes_and_links_are_not_secrets(self):
        for text in ("play karan aujla", "commit 3f786850e387550fdab836ed7e6dc881de23001b",
                     "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abc/edit"):
            self.assertIsNone(guard.find(text), text)

    def test_scrub_blanks_the_value_only(self):
        self.assertEqual(guard.scrub(f"token {TOKEN} ok"), f"token {guard.REMOVED} ok")
        self.assertEqual(guard.scrub("my password is hunter22"), f"my password {guard.REMOVED}")

    def test_save_to_env_replaces_and_locks_the_file(self):
        env = Path(tempfile.mkdtemp()) / ".env"
        env.write_text("GROQ_API_KEY=x\nNOTION_TOKEN=old\n")
        with mock.patch.dict(os.environ, {}):
            guard.save_to_env(env, "NOTION_TOKEN", TOKEN)
        self.assertEqual(env.read_text(), f"GROQ_API_KEY=x\nNOTION_TOKEN={TOKEN}\n")
        if os.name == "posix":   # Windows keeps no Unix mode: there the folder's access list decides
            self.assertEqual(stat.S_IMODE(env.stat().st_mode), 0o600)


class TheController(unittest.TestCase):
    def controller(self):
        c = Controller.__new__(Controller)
        c.published, c.said = [], []
        c.bus = SimpleNamespace(publish=lambda topic, **kw: c.published.append((topic, kw)),
                                log=lambda *a, **k: None)
        c._recent, c._pending_offer = deque(maxlen=12), None
        c.say = c.said.append
        return c

    def test_a_pasted_key_is_blanked_offered_for_env_and_sent_nowhere(self):
        c = self.controller()
        c._on_secret(guard.find(TOKEN), TOKEN, "keyboard")
        shown = [kw["text"] for topic, kw in c.published if topic == "transcript"]
        self.assertEqual(shown, [guard.REMOVED])
        self.assertNotIn(TOKEN, str(list(c._recent)) + " ".join(c.said))
        self.assertIn("NOTION_TOKEN", c.said[0])
        _request, on_answer = c._pending_offer
        env = Path(tempfile.mkdtemp()) / ".env"
        c._env_file = lambda: env          # never the real .env
        with mock.patch.dict(os.environ, {}):
            self.assertIn("Saved as NOTION_TOKEN", on_answer(True))
        self.assertIn(TOKEN, env.read_text())


class AskUser(unittest.TestCase):
    def context(self):
        asked = []
        clarify = SimpleNamespace(ask=lambda q, opts, **kw: (asked.append(q) or q,
                                                             SimpleNamespace(for_model=lambda a: "first")))
        return SimpleNamespace(clarify=clarify, asked={}), asked

    def test_never_asks_for_a_key(self):
        ctx, asked = self.context()
        said = tools.ask_user(ctx, "When you have the integration token, paste it here.", ["Ready", "Later"])
        self.assertIn("Not asked", said)
        self.assertEqual(asked, [])

    def test_at_most_two_questions_per_job(self):
        ctx, asked = self.context()
        with mock.patch("assistant.agents.current.current_task", return_value="t1"):
            for _ in range(4):
                tools.ask_user(ctx, "Which platform?", ["LeetCode", "Codeforces"])
            third = tools.ask_user(ctx, "Which language?", ["Python", "C++"])
        self.assertEqual(len(asked), 2)
        self.assertIn("recommended", third)


if __name__ == "__main__":
    unittest.main()
