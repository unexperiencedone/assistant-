"""The popup for a new stable version: what counts as newer, and what its buttons do."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from assistant import host, updates
from assistant.events import EventBus
from assistant.state import AppState


def release(tag="v9.1.0", **more):
    return {"tag_name": tag, "body": "**New**\n\n- One [link](https://x.example) `code`\n- **Two**\n\n**Older**\n- 3",
            "assets": [{"name": host.about.SETUP_FILE}], "html_url": "https://evil.example", **more}


class Reading(unittest.TestCase):
    def test_versions_compare_as_numbers(self):
        self.assertTrue(updates.newer("v0.10.0", "0.9.9"))
        self.assertFalse(updates.newer("0.3.0", "0.3.0"))
        self.assertFalse(updates.newer("v9.0.0-beta1", "0.3.0"))
        self.assertFalse(updates.newer("", "0.3.0"))

    def test_only_novas_own_addresses(self):
        found = updates.read(release())
        self.assertEqual(found["setup"], f"{updates.PAGES}/download/v9.1.0/{host.about.SETUP_FILE}")
        self.assertNotIn("evil", str(found))
        self.assertEqual(found["notes"], ["One link code", "Two"])

    def test_previews_and_drafts_are_not_stable(self):
        self.assertEqual(updates.read(release(prerelease=True)), {})
        self.assertEqual(updates.read(release(draft=True)), {})

    def test_a_release_without_a_setup_opens_its_page(self):
        self.assertEqual(updates.read(release(assets=[]))["setup"], f"{updates.PAGES}/tag/v9.1.0")

    def test_both_systems_name_their_setup(self):
        self.assertEqual(host.module("about", "windows").SETUP_FILE, "Nova-Setup.exe")
        self.assertEqual(host.module("about", "linux").SETUP_FILE, "Nova-Setup.deb")


class ThePopup(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "data" / "update.json"
        self.bus = EventBus()
        self.state = AppState(self.bus, "Nova", "groq", "/")
        self.told = []
        self.reply = release()
        self.service = self.make()

    def make(self):
        return updates.UpdateService(self.bus, self.file, self.told.append, fetch=lambda: self.reply)

    def shown(self):
        return self.state.value("update").get("version")

    def test_a_new_version_shows_and_is_notified_once(self):
        self.service.check()
        self.service.check()
        self.assertEqual(self.shown(), "9.1.0")
        self.assertEqual(len(self.told), 1)

    def test_the_current_version_shows_nothing(self):
        self.reply = release(f"v{updates.__version__}")
        self.assertEqual(self.service.check(), {})
        self.assertIsNone(self.shown())
        self.assertEqual(self.told, [])

    def test_offline_is_quiet(self):
        self.service._fetch = mock.Mock(side_effect=OSError("no network"))
        self.assertIsNone(self.service.check())
        self.assertIsNone(self.shown())

    def test_skip_lasts_until_the_next_version_even_after_a_restart(self):
        self.service.check()
        self.assertTrue(self.service.act("skip")[0])
        self.assertIsNone(self.shown())
        again = self.make()
        again.check()
        self.assertIsNone(self.shown())
        self.reply = release("v9.2.0")
        again.check()
        self.assertEqual(self.shown(), "9.2.0")

    def test_later_comes_back_the_next_day(self):
        self.service.check()
        self.service.act("later")
        self.service.check()
        self.assertIsNone(self.shown())
        with mock.patch.object(updates.time, "time", return_value=time.time() + updates.DAY + 5):
            self.service.check()
        self.assertEqual(self.shown(), "9.1.0")

    def test_get_opens_the_setup_and_whats_new_keeps_the_popup(self):
        self.service.check()
        with mock.patch.object(host.apps, "launch") as launch:
            self.service.act("notes")
            self.assertEqual(self.shown(), "9.1.0")
            self.service.act("get")
        self.assertEqual([call.args[0] for call in launch.call_args_list],
                         [f"{updates.PAGES}/tag/v9.1.0", f"{updates.PAGES}/download/v9.1.0/{host.about.SETUP_FILE}"])
        self.assertIsNone(self.shown())

    def test_unknown_buttons_do_nothing(self):
        self.assertFalse(self.service.act("get")[0])
        self.service.check()
        self.assertFalse(self.service.act("rm")[0])
        self.assertEqual(self.shown(), "9.1.0")


if __name__ == "__main__":
    unittest.main()
