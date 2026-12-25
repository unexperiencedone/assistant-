"""Windows parts that can be checked without a desktop: widget drags, administrator actions,
the notification list's privacy, and the ring's pixel units."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from assistant import host  # noqa: F401  (makes nova_windows importable)


class Dragging(unittest.TestCase):
    def test_a_move_keeps_the_size_and_an_edge_moves_only_itself(self):
        from nova_windows.window import MIN_SIZE, dragged

        start = [100, 100, 400, 300]
        self.assertEqual(dragged(start, 30, -20, None), [130, 80, 400, 300])
        self.assertEqual(dragged(start, 50, 40, "se"), [100, 100, 450, 340])
        self.assertEqual(dragged(start, -50, 0, "w"), [50, 100, 450, 300])
        self.assertEqual(dragged(start, 0, -30, "n"), [100, 70, 400, 330])
        tiny = dragged(start, -1000, -1000, "se")
        self.assertEqual(tiny[2:], list(MIN_SIZE))


class AdministratorActions(unittest.TestCase):
    def test_only_checked_arguments_become_a_command(self):
        from nova_windows import root

        self.assertEqual(root.command("winget-install", ["VideoLAN.VLC"])[:6],
                         ["winget", "install", "--exact", "--silent", "--id", "VideoLAN.VLC"])
        for action, args in [("winget-install", ["x; del C:"]), ("winget-install", ["a&b"]),
                             ("service", ["restart", "x' ; rm"]), ("firewall-tailscale", ["99999"]),
                             ("eventlog", ["security", "10"]), ("anything", [])]:
            with self.subTest(action=action, args=args), self.assertRaises(ValueError):
                root.command(action, args)

    def test_several_packages_ask_once(self):
        from nova_windows import root

        line = root.command("winget-install", ["VideoLAN.VLC", "7zip.7zip"])
        self.assertEqual(line[:3], ["cmd", "/d", "/c"])
        self.assertEqual(line[3].count("winget install"), 2)

    def test_markers_name_only_known_actions(self):
        from nova_windows import root

        text = 'ok [[SYSTEM: winget-install args="VideoLAN.VLC 7zip.7zip"]] and [[SYSTEM: rm-rf args="C:"]]'
        self.assertEqual(root.parse_markers(text), [("winget-install", ["VideoLAN.VLC", "7zip.7zip"])])
        self.assertNotIn("SYSTEM", root.strip_markers(text))

    def test_switched_off_means_nothing_runs(self):
        from nova_windows import root

        with mock.patch("assistant.permissions.state", return_value="off"), \
                mock.patch.object(root, "_elevated") as elevated:
            ok, said = root.run("winget-upgrade", [])
        self.assertFalse(ok)
        self.assertIn("switched off", said)
        elevated.assert_not_called()


class Notifications(unittest.TestCase):
    def watcher(self, folder):
        from nova_windows.notifications import NotificationWatcher

        return NotificationWatcher(Path(folder) / "n.json", deny_apps={"whatsapp"}, own_name="Nova")

    def test_private_and_own_ones_are_never_kept_and_codes_are_hidden(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("assistant.permissions.allowed", return_value=True):
            watch = self.watcher(folder)
            self.assertFalse(watch.add("WhatsApp", "Mum", "call me"))
            self.assertFalse(watch.add("Nova", "Done", "it worked"))
            watch.add("Alerts", "Your login code", "Use 482913 to sign in")   # kept or dropped: never the code
            self.assertTrue(watch.add("Outlook", "Standup moved", "now at 11"))
            for row in watch.recent(10, 10):
                self.assertNotIn("482913", row["body"])
            self.assertIn("Outlook", watch.spoken(10))
            time.sleep(0.3)                              # let the saves on their threads finish

    def test_a_restart_keeps_none_twice(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as folder, mock.patch("assistant.permissions.allowed", return_value=True):
            first = self.watcher(folder)
            note = SimpleNamespace(id=7)
            with mock.patch("nova_windows.notifications._texts", return_value=["Build done", "all green"]), \
                    mock.patch("nova_windows.notifications._app", return_value="GitHub"), \
                    mock.patch("nova_windows.notifications._when", return_value=time.time() - 60):
                self.assertEqual(first.take([note]), 1)
                self.assertEqual(first.take([note]), 0)
                time.sleep(0.3)                          # the save runs on a thread
                again = self.watcher(folder)
                self.assertEqual(again.take([SimpleNamespace(id=99)]), 0)


if __name__ == "__main__":
    unittest.main()
