"""Commands, paths, links and raw output are not read aloud (owner, 2026-12-05)."""

import unittest

from assistant.controller import spoken_reply
from assistant.speakable import for_the_ear


class ForTheEar(unittest.TestCase):
    def test_a_command_is_that_command(self):
        said = spoken_reply("Done, I ran `wpctl set-volume @DEFAULT_AUDIO_SINK@ 60%` and it reads 60 percent.")
        self.assertEqual(said, "Done, I ran that command and it reads 60 percent.")

    def test_a_path_is_its_name(self):
        self.assertIn("saved at plan notes.md", spoken_reply("It's saved at `~/Documents/Reports/plan notes.md`."))
        self.assertIn("checked config.toml", spoken_reply("I checked /home/u/DATA/Projects/x/config.toml just now."))

    def test_a_link_is_its_site(self):
        self.assertIn("See example.com", spoken_reply("See https://www.example.com/docs/a?b=1 for more."))

    def test_a_short_code_word_stays(self):
        self.assertEqual(for_the_ear("The `file` is open."), "The file is open.")

    def test_raw_output_lines_are_not_read(self):
        said = spoken_reply("Here's what I found:\n[exit 0] (cwd /home/u)\n2026-11-04: 6.4 hours\n"
                            "2026-11-06: 93.2 hours\nYou averaged about six hours a day.")
        self.assertEqual(said, "Here's what I found: You averaged about six hours a day.")

    def test_plain_language_is_untouched(self):
        text = "It's 22 degrees and clear, and you have a free evening."
        self.assertEqual(spoken_reply(text), text)


if __name__ == "__main__":
    unittest.main()
