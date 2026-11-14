"""Who created Nova, and who may be told "yes, you did".

The name is public. The yes is not: it is said only to a voice that matches the creator's
voiceprint, on the one machine that has it.
"""

import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from assistant import persona
from assistant.audio.voiceid import CreatorVoice
from assistant.controller import Controller
from assistant.intents import match_intent
from assistant.persona import creator


def unit(*values):
    vec = np.zeros(256, np.float32)
    vec[:len(values)] = values
    return vec / np.linalg.norm(vec)


CREATOR, STRANGER = unit(1.0), unit(0.0, 1.0)


class TestWhatCountsAsAClaim(unittest.TestCase):
    def test_the_ways_people_say_it(self):
        for said in ("I created you", "i made you", "I'm your creator", "I am the one who built you",
                     "am I your creator", "did I create you", "hey, I built Nova", "who am I",
                     "do you know who I am", "I'm your developer"):
            intent = match_intent(said)
            self.assertIsNotNone(intent, said)
            self.assertEqual(intent.name, "creator_claim", said)
            self.assertTrue(creator.is_claim(said), said)

    def test_asking_who_did_is_a_different_question(self):
        for said in ("who created you", "who made you", "who are you"):
            self.assertEqual(match_intent(said).name, "identity", said)

    def test_ordinary_requests_are_not_claims(self):
        for said in ("I made a list for you to read", "create a folder", "play something"):
            intent = match_intent(said)
            self.assertFalse(intent is not None and intent.name == "creator_claim", said)


class TestTheName(unittest.TestCase):
    def setUp(self):
        persona.configure("Nova", "Kaiketsu Tech", "Aakshant Kumar")
        self.addCleanup(persona.configure, "Nova", "Kaiketsu Tech")

    def test_anyone_who_asks_is_told_who_created_it(self):
        for register in (persona.OWNER, persona.CUSTOMER):
            self.assertIn("Aakshant Kumar created me", persona.about("who created you", register=register))

    def test_every_brain_is_told_not_to_settle_a_claim_itself(self):
        for text in (persona.seed(), persona.character()):
            self.assertIn("Aakshant Kumar created you", text)
            self.assertIn("check that by voice", text)

    def test_only_one_answer_says_yes(self):
        answers = {v: creator.answer(v, "Aakshant Kumar") for v in
                   (creator.YES, creator.NO, creator.UNSURE, creator.UNHEARD, creator.NOWHERE)}
        self.assertTrue(answers[creator.YES].startswith("Yes"))
        for verdict in (creator.NO, creator.UNSURE, creator.UNHEARD, creator.NOWHERE):
            self.assertNotIn("yes", answers[verdict].lower())
            self.assertIn("Aakshant Kumar created me", answers[verdict])


class TestTheVoiceprint(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "creator_voice.json"

    def voice(self, vec, age=1.0):
        return SimpleNamespace(last_vec=vec, last_at=time.time() - age, enrolled=True,
                               profile={"embedding": CREATOR.tolist()})

    def test_a_copy_without_the_file_knows_no_creator(self):
        voiceprint = CreatorVoice(self.path)
        self.assertFalse(voiceprint.known)
        self.assertIsNone(voiceprint.matches(self.voice(CREATOR)))

    def test_the_creators_voice_matches_and_another_does_not(self):
        voiceprint = CreatorVoice(self.path, 0.5)
        voiceprint.enrol_from(self.voice(CREATOR), "Aakshant Kumar")
        self.assertEqual(json.loads(self.path.read_text())["name"], "Aakshant Kumar")
        self.assertIs(voiceprint.matches(self.voice(CREATOR)), True)
        self.assertIs(voiceprint.matches(self.voice(STRANGER)), False)

    def test_an_old_utterance_proves_nothing(self):
        voiceprint = CreatorVoice(self.path, 0.5)
        voiceprint.enrol_from(self.voice(CREATOR), "Aakshant Kumar")
        self.assertIsNone(voiceprint.matches(self.voice(CREATOR, age=120)))


class TestWhatNovaSays(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.voiceprint = CreatorVoice(Path(self.folder.name) / "creator_voice.json", 0.5)

    def ask(self, source="voice", origin="desktop", vec=CREATOR, enrolled=True):
        nova = Controller.__new__(Controller)
        nova.settings = SimpleNamespace(assistant=SimpleNamespace(creator="Aakshant Kumar"))
        nova.bus = mock.Mock()
        nova.say = mock.Mock()
        nova.voice_id = SimpleNamespace(last_vec=vec, last_at=time.time(), enrolled=True,
                                        profile={"embedding": CREATOR.tolist()})
        if enrolled:
            self.voiceprint.enrol_from(nova.voice_id, "Aakshant Kumar")
        nova.creator_voice = self.voiceprint
        nova._source, nova.reply_to = source, origin
        nova._intent_creator_claim("I created you")
        return nova.say.call_args[0][0]

    def test_his_voice_at_his_machine_is_a_yes(self):
        self.assertTrue(self.ask().startswith("Yes. You're Aakshant Kumar"))

    def test_another_voice_is_told_no(self):
        said = self.ask(vec=STRANGER)
        self.assertTrue(said.startswith("No."))
        self.assertIn("isn't his voice", said)

    def test_a_near_match_asks_for_more_instead_of_guessing(self):
        said = self.ask(vec=unit(0.45, 0.893))        # scores 0.45: above the everyday bar, below the creator's
        self.assertNotIn("Yes", said)
        self.assertFalse(said.startswith("No"))
        self.assertIn("Say a full sentence", said)

    def test_typing_it_is_never_a_yes(self):
        self.assertIn("can't tell who is typing", self.ask(source="keyboard"))

    def test_the_phone_is_never_a_yes(self):
        self.assertNotIn("Yes", self.ask(origin="phone"))

    def test_another_installation_can_never_say_yes(self):
        said = self.ask(enrolled=False)
        self.assertNotIn("Yes", said)
        self.assertIn("doesn't have the creator's voice", said)


if __name__ == "__main__":
    unittest.main()
