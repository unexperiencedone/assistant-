"""Which project a window shows, and hours counted from every program it was open in."""

import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant.awareness.collector import Collector, sample
from assistant.awareness.store import AwarenessStore
from assistant.proactive import directory as directory_module
from assistant.proactive import presence
from tests.test_proactive import DAY, NOW, Base, repo

PROJECTS = [
    {"name": "Assistant", "path": "/p/Assistant", "remote": "me/nova", "touched_at": 9, "aliases": ["docs"],
     "other_checkouts": [{"path": "/p/Assistant-next"}], "last_session": {"title": "Fix the mail rules"}},
    {"name": "jewel-store", "path": "/p/jewel-store", "touched_at": 5},
    {"name": "big-jewel-store", "path": "/p/big-jewel-store", "touched_at": 1},
    {"name": "web", "path": "/p/jewel-store/web", "touched_at": 2},
]


class WhatATitleSays(unittest.TestCase):
    def said(self, category, app, title):
        return presence.by_title(category, app, title, PROJECTS)

    def test_an_editor_names_the_folder(self):
        self.assertEqual(self.said("editor", "VS Code", "a.py - Assistant - Visual Studio Code"), "/p/Assistant")
        self.assertEqual(self.said("editor", "VS Code", "a.py · Assistant"), "/p/Assistant")      # as it is stored
        self.assertEqual(self.said("editor", "VS Code", "a.md - docs - Visual Studio Code"), "/p/Assistant")
        self.assertEqual(self.said("editor", "VS Code", "x - Assistant-next (Workspace) - Cursor"), "/p/Assistant")

    def test_a_terminal_names_a_path_or_a_session(self):
        self.assertEqual(self.said("terminal", "Terminal", "me@pc: /p/jewel-store/web/src"), "/p/jewel-store/web")
        self.assertEqual(self.said("terminal", "Terminal", "◐ Fix the mail rules — tool"), "/p/Assistant")

    def test_a_page_needs_more_than_an_ordinary_word(self):
        self.assertEqual(self.said("browser", "Chrome", "The best web Assistant of 2026"), "")
        self.assertEqual(self.said("browser", "Chrome", "me/nova: a voice assistant"), "/p/Assistant")
        self.assertEqual(self.said("browser", "Chrome", "someone/nova-x"), "")
        self.assertEqual(self.said("browser", "Chrome", "jewel-store | Dashboard"), "/p/jewel-store")
        self.assertEqual(self.said("browser", "Chrome", "big-jewel-store | Dashboard"), "/p/big-jewel-store")

    def test_a_local_page_belongs_to_the_folder_its_server_runs_in(self):
        with mock.patch.object(presence, "port_folder", return_value="/p/jewel-store/web/app") as port:
            self.assertEqual(presence.page_folder("http://localhost:3000/cart", PROJECTS), "/p/jewel-store/web")
        port.assert_called_once_with(3000)
        self.assertEqual(presence.page_folder("https://github.com/me/nova/issues", PROJECTS), "/p/Assistant")
        self.assertEqual(presence.page_folder("https://example.com/me/nova", PROJECTS), "")

    def test_an_unchanged_window_is_looked_up_once(self):
        asked = []
        spot = presence.Spotter(lambda: asked.append(1) or PROJECTS, clock=lambda: 100.0)
        for _ in range(3):
            self.assertEqual(spot("editor", "VS Code", "a.py - Assistant - Visual Studio Code"), "/p/Assistant")
        self.assertEqual(len(asked), 1)


class TheRecord(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.file = Path(held.name) / "awareness.db"

    def test_an_older_file_gains_the_column_and_keeps_its_rows(self):
        db = sqlite3.connect(self.file)
        db.execute("CREATE TABLE sessions (id INTEGER PRIMARY KEY, started_at REAL NOT NULL, ended_at REAL NOT NULL,"
                   " app TEXT NOT NULL, category TEXT NOT NULL, context TEXT NOT NULL, seconds REAL NOT NULL)")
        db.execute("INSERT INTO sessions VALUES (1, 10, 20, 'VS Code', 'editor', 'a.py · Assistant', 10)")
        db.commit()
        db.close()
        store = AwarenessStore(self.file)
        self.addCleanup(store.close)
        self.assertEqual([(s["context"], s["project"]) for s in store.sessions_between(0, 99)], [("a.py · Assistant", "")])

    def test_the_same_title_in_another_project_is_another_stretch(self):
        store = AwarenessStore(self.file)
        self.addCleanup(store.close)
        collector = Collector(store, SimpleNamespace(dwell_seconds=12, merge_gap_seconds=120))
        for offset in range(0, 60, 10):
            collector.tick({"ts": time.time() - 60 + offset, "app": "Terminal", "category": "terminal", "context": "Terminal",
                            "project": "/p/a" if offset < 30 else "/p/b"})
        self.assertEqual([s["project"] for s in store.sessions_between(0, time.time())], ["/p/a", "/p/b"])

    def test_a_spotter_that_fails_does_not_cost_the_record(self):
        def broken(*_):
            raise RuntimeError("no")

        with mock.patch("assistant.awareness.collector.foreground", return_value=("code", "a.py - x - Visual Studio Code")), \
                mock.patch("assistant.awareness.collector.idle_seconds", return_value=0), \
                mock.patch("assistant.permissions.allowed", return_value=True):
            seen = sample(120, broken)
        self.assertEqual((seen["app"], seen["project"]), ("VS Code", ""))


class TheHours(Base):
    def test_editor_and_browser_time_count_and_one_minute_counts_once(self):
        shop = repo(self.root, "jewel-store", NOW - 20 * DAY)
        store = AwarenessStore(self.tmp / "awareness.db")
        self.addCleanup(store.close)

        def row(start, end, app, category, context, project=""):
            store.upsert_session(None, {"start": NOW - start * 60, "end": NOW - end * 60, "app": app,
                                        "category": category, "context": context, "project": project})

        row(300, 240, "VS Code", "editor", "cart.ts · jewel-store")                     # 60 min
        row(260, 230, "Chrome", "browser", "Cart", str(shop))                           # 10 of its 30 are new
        row(200, 100, "Chrome", "browser", "Netflix")
        row(90, 60, "idle", "idle", "no input", str(shop))
        found = self.directory(activity=self.tmp / "awareness.db", history=())
        found.refresh()
        hill = found.hills()[0]
        self.assertAlmostEqual(hill["seconds"], 70 * 60, delta=2)
        self.assertEqual([app for app, _ in hill["programs"]], ["VS Code", "Chrome"])
        self.assertEqual([p["name"] for p in found.active()], ["jewel-store"])          # opening it is enough

    def test_somebody_elses_commits_are_not_the_owners_time(self):
        shop = repo(self.root, "shop", NOW - 20 * DAY)
        self.assertEqual(directory_module.git_moments(shop, NOW - 7 * DAY), [])
        self.assertEqual(len(directory_module.git_moments(shop, NOW - 30 * DAY)), 1)

    def test_a_commit_reads_as_a_sentence(self):
        self.assertEqual(directory_module.plain_subject("feat(canvas): a side menu"), "A side menu")
        self.assertEqual(directory_module.plain_subject("Note: keep this"), "Note: keep this")


if __name__ == "__main__":
    unittest.main()
