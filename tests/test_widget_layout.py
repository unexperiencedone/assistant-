import json
import tempfile
import unittest
from pathlib import Path

from assistant.ui.widget_layout import COLLAPSED_HEIGHT, SIZES, TOP_BAR, Layout, beside_orb, clamp

SCREEN = (0, 0, 1440, 900)


class WidgetLayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "widgets.json"

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_defaults_are_small_and_on_screen(self) -> None:
        layout = Layout(self.path)
        for name in ("orb", "monitor", "panel"):
            x, y, w, h = layout.rect(name, SCREEN)
            self.assertEqual((w, h), SIZES[name])
            self.assertTrue(0 <= x and x + w <= 1440 and TOP_BAR <= y and y + h <= 900, name)
        self.assertLessEqual(SIZES["panel"][0], 300)
        self.assertLessEqual(SIZES["monitor"][0], 300)

    def test_a_drag_is_remembered_across_runs(self) -> None:
        Layout(self.path).moved("monitor", [100, 200, 320, 180])
        again = Layout(self.path)
        self.assertEqual(again.rect("monitor", SCREEN), [100, 200, 320, 180])

    def test_the_panel_follows_the_orb(self) -> None:
        layout = Layout(self.path)
        orb = [60, 700, 60, 60]                   # dragged to the bottom left
        x, y, w, h = layout.rect("panel", SCREEN, orb=orb)
        self.assertEqual(x, 60)                   # left edges aligned on the left half
        self.assertEqual(y + h, 700 - 8)          # just above it
        top = beside_orb([1300, 60, 60, 60], (300, 420), SCREEN)
        self.assertEqual(top[1], 60 + 60 + 8)     # no room above: below it
        self.assertEqual(top[0] + top[2], 1360)   # right edges aligned on the right half

    def test_moving_the_orb_lets_a_dragged_panel_follow_it_again(self) -> None:
        layout = Layout(self.path)
        layout.moved("panel", [500, 300, 300, 420])
        self.assertEqual(layout.rect("panel", SCREEN, orb=[1300, 800, 60, 60])[:2], [500, 300])
        layout.moved("orb", [100, 800, 60, 60])
        self.assertEqual(layout.rect("panel", SCREEN, orb=[100, 800, 60, 60])[0], 100)

    def test_folding_keeps_the_open_height(self) -> None:
        layout = Layout(self.path)
        layout.moved("monitor", [900, 60, 300, 200])
        layout.remember("monitor", collapsed=True)
        self.assertEqual(layout.rect("monitor", SCREEN)[3], COLLAPSED_HEIGHT)
        layout.moved("monitor", [880, 70, 300, COLLAPSED_HEIGHT])   # dragged while folded
        layout.remember("monitor", collapsed=False)
        self.assertEqual(layout.rect("monitor", SCREEN), [880, 70, 300, 200])

    def test_hidden_monitor_stays_hidden(self) -> None:
        Layout(self.path).remember("monitor", shown=False)
        self.assertFalse(Layout(self.path).shown("monitor", True))
        self.assertTrue(Layout(self.path).shown("orb", True))

    def test_off_screen_places_come_back(self) -> None:
        Layout(self.path).moved("monitor", [3000, 100, 300, 156])   # a monitor since unplugged
        x, _y, w, _h = Layout(self.path).rect("monitor", SCREEN)
        self.assertLessEqual(x + w, 1440)
        self.assertEqual(clamp([-50, -50, 300, 156], SCREEN)[:2], [0, TOP_BAR])

    def test_a_broken_file_is_ignored(self) -> None:
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(Layout(self.path).rect("orb", SCREEN)[2:], list(SIZES["orb"]))
        self.path.write_text(json.dumps({"monitor": "nope"}), encoding="utf-8")
        self.assertEqual(Layout(self.path).get("monitor"), {})


if __name__ == "__main__":
    unittest.main()
