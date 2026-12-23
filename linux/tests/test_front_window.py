"""The overlay reads the app the owner is in, never Nova's own orb (linux/screens.py).

2026-12-05: Ctrl+Alt+H over Files answered about "Nova - orb", because GNOME gives focus
to the always-on-top orb whenever another Nova window hides.
"""

import os
import unittest
from unittest import mock

from assistant import host  # noqa: F401  (makes this system's package importable)
from nova_linux import screens

ME = os.getpid()
FILES = {"title": "31 GB Volume", "pid": 1111, "wm_class": "org.gnome.Nautilus", "minimized": False}
CODE = {"title": "shell.py - Visual Studio Code", "pid": 2222, "wm_class": "code", "minimized": False}
ORB = {"title": "Nova - orb", "pid": ME, "wm_class": "nova", "minimized": False}
HIDDEN = {"title": "Spotify", "pid": 3333, "wm_class": "Spotify", "minimized": True}


def front(focused, stack):
    with mock.patch.object(screens.shell, "focused", return_value=focused), \
         mock.patch.object(screens.shell, "windows", return_value=stack):
        return screens.front_window()


class FrontWindow(unittest.TestCase):
    def test_the_focused_app_when_it_is_not_nova(self):
        self.assertIs(front(CODE, [FILES, CODE, ORB]), CODE)

    def test_the_orb_focused_means_the_topmost_other_window(self):
        self.assertIs(front(ORB, [CODE, FILES, ORB]), FILES)   # bottom first: Files was on top

    def test_minimized_windows_are_skipped(self):
        self.assertIs(front(ORB, [CODE, HIDDEN, ORB]), CODE)

    def test_nothing_else_open_reads_nothing_rather_than_nova(self):
        self.assertIsNone(front(ORB, [ORB]))

    def test_no_focus_at_all_still_finds_the_top_app(self):
        self.assertIs(front(None, [FILES, CODE]), CODE)

    def test_front_app_names_the_program_and_title(self):
        with mock.patch.object(screens.shell, "focused", return_value=ORB), \
             mock.patch.object(screens.shell, "windows", return_value=[CODE, FILES, ORB]), \
             mock.patch.object(screens.a11y, "process_name", return_value="nautilus"):
            self.assertEqual(screens.front_app(), ("nautilus", "31 GB Volume"))


if __name__ == "__main__":
    unittest.main()
