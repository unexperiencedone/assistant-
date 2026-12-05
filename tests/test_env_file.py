"""load_env_file: real environment variables win over .env, empty ones do not.

On 2026-12-05 every terminal here had GROQ_API_KEY="" and OPENROUTER_API_KEY="" (the
placeholders in opencode's keys.env, loaded by .zshrc). With setdefault those empty
strings beat the keys in .env, so Nova started from a terminal had no Groq or
OpenRouter, and 15 tests failed with "No Groq key".
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant.config import load_env_file


class EnvFile(unittest.TestCase):
    def load(self, text: str, env: dict) -> dict:
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, env, clear=True):
            path = Path(folder) / ".env"
            path.write_text(text, encoding="utf-8")
            load_env_file(path)
            return dict(os.environ)

    def test_fills_what_is_missing(self):
        self.assertEqual(self.load('GROQ_API_KEY="from-file"\n', {})["GROQ_API_KEY"], "from-file")

    def test_a_set_but_empty_variable_counts_as_unset(self):
        env = self.load("GROQ_API_KEY=from-file\nOPENROUTER_API_KEY='or-file'\n",
                        {"GROQ_API_KEY": "", "OPENROUTER_API_KEY": ""})
        self.assertEqual(env["GROQ_API_KEY"], "from-file")
        self.assertEqual(env["OPENROUTER_API_KEY"], "or-file")

    def test_a_real_variable_still_wins(self):
        self.assertEqual(self.load("NVIDIA_API_KEY=from-file\n", {"NVIDIA_API_KEY": "from-shell"})["NVIDIA_API_KEY"],
                         "from-shell")

    def test_comments_and_blank_lines_are_skipped(self):
        env = self.load("# GROQ_API_KEY=commented\n\nNOT_A_LINE\n", {})
        self.assertNotIn("GROQ_API_KEY", env)


if __name__ == "__main__":
    unittest.main()
