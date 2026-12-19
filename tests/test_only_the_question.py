"""What Nova says when it asks: the question, with the choices left on the screen."""

import tempfile
import os
import unittest
from pathlib import Path
from types import SimpleNamespace

from assistant.controller import Controller, spoken_reply
from assistant.events import EventBus
from assistant.inbox import InboxService
from assistant.speakable import only_the_question


class Speech(unittest.TestCase):
    def test_yes_or_no_is_never_said(self):
        for said, heard in (
            ("May I delete notes.txt? Yes or no?", "May I delete notes.txt?"),
            ("Delete it, yes or no?", "Delete it?"),
            ("Should I send it? (yes/no)", "Should I send it?"),
            ("Shall I restart it? Please say yes or no.", "Shall I restart it?"),
            ("Run it \u2014 yes or no?", "Run it?"),
        ):
            self.assertEqual(only_the_question(said), heard)

    def test_choices_are_not_read(self):
        self.assertEqual(only_the_question("Which database: Postgres, SQLite or MySQL?"), "Which database?")
        self.assertEqual(only_the_question("Nothing has gone out. Say post it, or drop it."), "Nothing has gone out.")
        self.assertEqual(spoken_reply("I found two. Which one?\n- The blue one\n- The red one"), "I found two. Which one?")
        self.assertEqual(spoken_reply("Which one?\n1. The blue one\n2. The red one"), "Which one?")

    def test_ordinary_speech_is_left_alone(self):
        for line in ("It rained today.", "There was no yes or no answer in the paper.", "The time is 10:30, or near it.",
                     "Say open 1 to open it.", "Is it blue or red?"):
            self.assertEqual(only_the_question(line), line)
        listed = spoken_reply("Three things changed.\n- The icon\n- The name")
        self.assertIn("The icon", listed)


class Buttons(unittest.TestCase):
    def test_a_question_said_out_loud_has_its_buttons_in_needs_you(self):
        asked = {"id": "abc", "text": "May I restart Bluetooth?"}
        state, typed = {"now": asked}, []
        inbox = InboxService(EventBus(), signin=lambda: {})
        inbox.asking, inbox.reply = (lambda: state["now"]), typed.append
        item = inbox.items()[0]
        self.assertEqual((item["title"], [a["label"] for a in item["actions"]]), (asked["text"], ["Yes", "No"]))
        self.assertEqual(inbox.act("asking:abc", "yes"), (True, ""))
        self.assertEqual(typed, ["yes"])
        state["now"] = None
        self.assertFalse(inbox.act("asking:abc", "yes")[0])      # a late click on an old question does nothing
        self.assertEqual(typed, ["yes"])


class Proposals(unittest.TestCase):
    def check(self, again):
        folder = Path(tempfile.mkdtemp())
        (folder / "pending").mkdir()
        path = folder / "pending" / "play_song.toml"
        path.write_text('phrases = []\n[[steps]]\ndo = "made_up"\n', encoding="utf-8")
        sent = []
        me = SimpleNamespace(_staging_folder=lambda: folder, bus=EventBus(), _proposing={},
                             dispatch=lambda prompt, label: sent.append(prompt) or "t2")
        done = Controller._proposal_sent_back(me, "play_song", again, SimpleNamespace(cancelled=False))
        return done, path.exists(), sent, me._proposing

    def test_a_broken_one_goes_back_once_then_is_dropped(self):
        done, there, sent, waiting = self.check(False)
        self.assertTrue(done and there)
        self.assertIn("no phrases", sent[0])
        self.assertEqual(waiting, {"t2": ("play_song", True)})
        done, there, sent, _ = self.check(True)
        self.assertTrue(done)
        self.assertFalse(there or sent)


class TheCard(unittest.TestCase):
    """The permission card: the sentence as its heading, the exact command under it."""

    def test_a_command_is_headed_by_the_sentence_and_still_shown_in_full(self):
        from assistant.inbox import _plain_and_exact
        home = os.path.expanduser("~")
        title, exact = _plain_and_exact({"text": f'May I run `gio trash "{home}/Downloads/a.txt"`? It moves or deletes files.',
                                         "said": "May I move a.txt to the Trash?"})
        self.assertEqual(title, "May I move a.txt to the Trash?")
        self.assertEqual(exact, 'gio trash "~/Downloads/a.txt"')

    def test_an_ordinary_question_has_nothing_to_expand(self):
        from assistant.inbox import _plain_and_exact
        self.assertEqual(_plain_and_exact({"text": "Which database?", "said": ""}), ("Which database?", ""))


if __name__ == "__main__":
    unittest.main()
