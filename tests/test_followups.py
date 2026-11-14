"""Follow-ups, corrections and compound commands (A5): what a sentence means because of the last one."""

import time
import unittest
from unittest import mock

from assistant import commands
from assistant.commands.followup import compound, correction, reference
from assistant.commands.parse import Frame
from assistant.commands.resolve import RecentValues
from tests.test_command_frames import SITES, controller

CAT = commands.load()


def ran(recent, action, **slots):
    a = CAT.get(action)
    recent.ran(Frame(action, slots), a.entity_kinds())


class References(unittest.TestCase):
    def test_play_it_again_reruns_the_last_song(self):
        recent = RecentValues()
        ran(recent, "media.play", query="tum hi ho", service="spotify")
        found = reference("play it again", CAT, recent, SITES)
        self.assertEqual((found.frames[0].action, found.frames[0].slots["query"]), ("media.play", "tum hi ho"))

    def test_close_it_closes_the_last_app(self):
        recent = RecentValues()
        ran(recent, "apps.open", target="spotify")
        found = reference("close it", CAT, recent, SITES)
        self.assertEqual((found.frames[0].action, found.frames[0].slots), ("apps.close", {"app": "spotify"}))

    def test_do_that_again_repeats_the_last_command(self):
        recent = RecentValues()
        ran(recent, "media.volume", direction="up")
        self.assertEqual(reference("do that again", CAT, recent, SITES).frames[0].slots, {"direction": "up"})

    def test_nothing_named_lately_means_no_reference(self):
        now = [1000.0]
        recent = RecentValues(clock=lambda: now[0])
        ran(recent, "apps.open", target="spotify")
        now[0] += 601
        self.assertIsNone(reference("close it", CAT, recent, SITES))
        self.assertIsNone(reference("what is that", CAT, RecentValues(), SITES))


class Corrections(unittest.TestCase):
    def test_no_i_meant_replaces_the_value_it_fits(self):
        recent = RecentValues()
        ran(recent, "media.play", query="kesariya", service="spotify")
        found = correction("no, I meant youtube", CAT, recent, SITES)
        self.assertEqual(found.frames[0].slots, {"query": "kesariya", "service": "youtube"})
        found = correction("actually, tum hi ho", CAT, recent, SITES)
        self.assertEqual(found.frames[0].slots["query"], "tum hi ho")

    def test_a_wrongly_opened_app_is_closed_first(self):
        recent = RecentValues()
        ran(recent, "apps.open", target="spotify")
        found = correction("no I meant firefox", CAT, recent, SITES)
        self.assertEqual(found.undo[0].action, "apps.close")
        self.assertEqual(found.undo[0].slots, {"app": "spotify"})
        self.assertEqual(found.frames[0].slots["target"], "firefox")

    def test_after_a_minute_it_is_a_new_request(self):
        now = [1000.0]
        recent = RecentValues(clock=lambda: now[0])
        ran(recent, "media.play", query="kesariya", service="spotify")
        now[0] += 60
        self.assertIsNone(correction("no, I meant youtube", CAT, recent, SITES))

    def test_a_reaction_is_not_a_correction(self):
        recent = RecentValues()
        ran(recent, "media.play", query="kesariya", service="spotify")
        self.assertIsNone(correction("actually, that's great", CAT, recent, SITES))
        self.assertIsNone(correction("actually I think we should talk about the budget later", CAT, recent, SITES))


class Compound(unittest.TestCase):
    def test_two_commands_are_split_and_kept_in_order(self):
        frames = compound("pause the music and open github.com", CAT, SITES)
        self.assertEqual([f.action for f in frames], ["media.pause", "web.open"])
        frames = compound("turn the volume down and then switch to spotify", CAT, SITES)
        self.assertEqual([f.action for f in frames], ["media.volume", "apps.switch"])

    def test_salt_and_pepper_is_not_split(self):
        self.assertIsNone(compound("salt and pepper", CAT, SITES))
        self.assertIsNone(compound("play tum hi ho and kesariya", CAT, SITES))

    def test_a_sentence_heard_twice_splits_once(self):
        frames = compound("Open YouTube and play something random Nova, Open YouTube and play something random", CAT,
                          {"youtube": "https://www.youtube.com"})
        self.assertEqual([f.action for f in frames], ["web.open", "media.play"])

    def test_a_part_that_needs_an_agent_keeps_the_sentence_whole(self):
        self.assertIsNone(compound("pause the music and research vector databases", CAT, SITES))

    def test_the_second_part_waits_for_the_first_automation(self):
        c, _routes, said, automations = controller()
        volume = []
        c.frames._local_volume = lambda slots, text: volume.append(slots["direction"]) or True

        def start(macro, params, text):
            c._pending_macro = {"utterance": text, "macro_name": macro.name, "macro_path": str(macro.path)}
            return True

        automations.start.side_effect = start
        c.handle("play tum hi ho and then turn the volume up", "keyboard")
        self.assertEqual(automations.start.call_args[0][1]["query"], "tum hi ho")
        self.assertEqual(volume, [])                       # still waiting on the song
        c._on_macro_done(mock.Mock(data={"ok": True}))
        self.assertEqual(volume, ["up"])

    def test_a_failed_first_part_stops_the_rest(self):
        c, _routes, said, automations = controller()
        volume = []
        c.frames._local_volume = lambda slots, text: volume.append(slots["direction"]) or True
        automations.start.side_effect = lambda m, p, t: setattr(c, "_pending_macro", {"utterance": t, "macro_name": "x", "macro_path": "x"}) or True
        c.settings.promotion = mock.Mock(enabled=False)
        c.handle("play tum hi ho and then turn the volume up", "keyboard")
        c._on_macro_done(mock.Mock(data={"ok": False, "error": "Spotify didn't start"}))
        self.assertEqual(volume, [])
        self.assertIn("stopped before the rest", said[-1])


class InTheController(unittest.TestCase):
    def test_play_it_again_after_a_strict_phrase(self):
        c, _routes, _said, automations = controller()
        automations.match.side_effect = lambda text: (automations.macros[0], {"query": "tum hi ho"}) \
            if text == "play tum hi ho" else None
        c.handle("play tum hi ho", "keyboard")
        automations.start.reset_mock()
        c.handle("play it again", "keyboard")
        self.assertEqual(automations.start.call_args[0][1]["query"], "tum hi ho")


if __name__ == "__main__":
    unittest.main()
