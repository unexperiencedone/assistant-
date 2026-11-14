import unittest

from assistant import pointing
from assistant.intents import match_intent
from assistant.pointing import Scene, Target, app_geometry, choose, drawable, rank, wanted

MEET = ["Turn off microphone (ctrl + d)", "Turn off camera (ctrl + e)", "Share screen", "Send a reaction",
        "Turn on captions (c)", "Raise hand (ctrl + alt + h)", "More options", "Leave call", "Chat with everyone",
        "Meeting details", "People", "Settings"]
SPOTIFY = ["Play", "Next", "Previous", "Enable shuffle", "Lyrics", "Queue", "Add to Liked Songs", "Full screen"]


def targets(names):
    return [Target(n, "button", [0, 0, 10, 10], "web") for n in names]


def pick(said, names):
    found = choose(wanted(said), Scene({}, targets(names)))
    return found.name if found else None


class PointingWordsTests(unittest.TestCase):
    def test_the_lead_in_is_not_the_request(self) -> None:
        self.assertEqual(wanted("How do I present my screen?"), "present my screen")
        self.assertEqual(wanted("where is the mute button"), "the mute button")
        self.assertEqual(wanted("show me where to share my screen"), "share my screen")

    def test_meeting_buttons_by_what_they_do(self) -> None:
        self.assertEqual(pick("how do I present my screen", MEET), "Share screen")
        self.assertEqual(pick("where is the mute button", MEET), "Turn off microphone (ctrl + d)")
        self.assertEqual(pick("how do I leave the meeting", MEET), "Leave call")
        self.assertEqual(pick("hang up", MEET), "Leave call")
        self.assertEqual(pick("turn on subtitles", MEET), "Turn on captions (c)")
        self.assertEqual(pick("show me the participants", MEET), "People")

    def test_player_buttons(self) -> None:
        self.assertEqual(pick("turn on shuffle", SPOTIFY), "Enable shuffle")
        self.assertEqual(pick("show the lyrics", SPOTIFY), "Lyrics")
        self.assertEqual(pick("like this song", SPOTIFY), "Add to Liked Songs")

    def test_nothing_on_screen_means_none(self) -> None:
        self.assertIsNone(pick("how do I cook rice", MEET))
        self.assertIsNone(pick("turn on the lights", SPOTIFY))

    def test_a_tie_is_not_guessed_but_can_go_to_the_model(self) -> None:
        scene = Scene({}, targets(["Back", "Previous", "Other"]))
        self.assertIsNone(choose("go back", scene))
        asked = []

        def model(query, ranked):
            asked.append([t.name for t in ranked])
            return ranked[0]

        self.assertEqual(choose("go back", scene, model).name, "Back")
        self.assertEqual(asked[0][:2], ["Back", "Previous"])   # best guesses first

    def test_same_name_twice_becomes_one_target_with_a_twin(self) -> None:
        wrapper = Target("Main Menu", "button", [0, 0, 34, 34], "app")
        toggle = Target("Main Menu", "toggle button", [0, 0, 34, 34], "app")
        ranked = rank("main menu", [wrapper, toggle])
        self.assertEqual(len(ranked), 1)
        self.assertEqual(len(ranked[0].twins), 1)


class PointingGeometryTests(unittest.TestCase):
    def test_gtk4_boxes_are_relative_to_the_window(self) -> None:
        window = {"x": 540, "y": 158, "width": 360, "height": 616}
        self.assertEqual(app_geometry(window, [0, 0, 360, 616], [0, 0, 360, 616], None), (540, 158, 1.0))

    def test_xwayland_apps_know_where_they_are_and_may_use_device_pixels(self) -> None:
        window = {"x": 435, "y": 135, "width": 876, "height": 695}
        ox, oy, scale = app_geometry(window, [0, 0, 876, 659], [435, 171, 876, 659], [0, 0, 1752, 1318])
        self.assertEqual((ox, oy), (435, 171))
        self.assertAlmostEqual(scale, 0.5)

    def test_only_draw_inside_the_window(self) -> None:
        window = {"x": 100, "y": 100, "width": 400, "height": 300}
        self.assertTrue(drawable(Target("Ok", "button", [150, 150, 40, 20], "app"), window))
        self.assertFalse(drawable(Target("Ok", "button", [900, 150, 40, 20], "app"), window))
        self.assertFalse(drawable(Target("Ok", "button", [150, 150, 800, 20], "app"), window))

    def test_where_in_words(self) -> None:
        window = {"x": 0, "y": 0, "width": 1000, "height": 800}
        bottom_middle = Target("Share screen", "button", [480, 740, 40, 40], "web")
        self.assertEqual(pointing.where(bottom_middle, window), "at the bottom of the window, in the middle")
        self.assertEqual(pointing.where(Target("Menu", "button", [940, 10, 40, 40], "app"), window),
                         "at the top on the right")


class PointingIntentTests(unittest.TestCase):
    def test_questions_and_commands_reach_pointing(self) -> None:
        self.assertEqual(match_intent("how do I present my screen").name, "point_at")
        self.assertEqual(match_intent("where is the mute button").name, "point_at")
        self.assertEqual(match_intent("click share screen").name, "click_on_screen")
        self.assertEqual(match_intent("click it").name, "do_pointed")
        self.assertEqual(match_intent("yes do it").name, "do_pointed")

    def test_file_searches_stay_file_searches(self) -> None:
        self.assertEqual(match_intent("where is my resume").name, "find_item")
        self.assertEqual(match_intent("open spotify").name, "open_item")


if __name__ == "__main__":
    unittest.main()
