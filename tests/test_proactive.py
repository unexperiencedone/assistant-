"""Acting first: the project directory, the checked brief, long-term goals, and above all
what the unattended worker can't do."""

import contextlib
import io
import json
import os
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant.agents import tools
from assistant.config import ProactiveSettings
from assistant.events import EventBus
from assistant.intents import match_intent
from assistant.proactive import brief, notion, severity, sources, worker
from assistant.proactive import directory as directory_module
from assistant.proactive.directory import ProjectDirectory
from assistant.proactive.objectives import DONE, PAUSED, Objectives
from assistant.proactive.service import ProactiveService

NOW = time.time()
DAY = 86400


def git(folder, *args, when=NOW):
    stamp = f"{int(when)} +0000"
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=T", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                    *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp})


def repo(root, name, when):
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "README.md").write_text(f"# {name}\n\nA small project that exists to be read by this test.\n")
    git(folder, "init", "-q", "-b", "main")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", f"first {name}", when=when)
    return folder


class Base(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.tmp = Path(held.name).resolve()
        self.root = self.tmp / "Projects"
        self.root.mkdir()

    def directory(self, **kwargs):
        return ProjectDirectory(self.tmp / "data" / "projects.json", [str(self.root)], clock=lambda: NOW,
                                sessions_root=kwargs.pop("sessions", self.tmp / "none"),
                                stores=kwargs.pop("stores", ()), **kwargs)


class TheDirectory(Base):
    def test_active_means_changed_in_the_last_seven_days(self):
        repo(self.root, "fresh", NOW - 2 * DAY)
        repo(self.root, "stale", NOW - 30 * DAY)
        found = self.directory()
        found.refresh()
        self.assertEqual([p["name"] for p in found.active()], ["fresh"])

    def test_opening_an_old_project_in_the_editor_makes_it_active(self):
        old = repo(self.root, "old one", NOW - 60 * DAY)
        store = self.tmp / "store"
        (store / "abc").mkdir(parents=True)
        (store / "abc" / "workspace.json").write_text(json.dumps({"folder": (old / "docs").as_uri()}))
        found = self.directory(stores=(str(store),))
        found.refresh()
        self.assertEqual([p["name"] for p in found.active()], ["old one"])

    def test_hours_are_the_work_between_moments_without_the_pauses(self):
        self.assertEqual(directory_module.worked([]), 0)
        minute = 60
        times = [0, 10 * minute, 20 * minute, 200 * minute, 205 * minute]       # 20 min, a long pause, 5 min
        self.assertEqual(directory_module.worked(times), (5 + 20 + 5 + 5) * minute)

    def test_the_map_gets_time_from_the_owners_sessions(self):
        repo(self.root, "busy", NOW - 20 * DAY)
        sessions = self.tmp / "sessions" / "x"
        sessions.mkdir(parents=True)
        rows = [{"cwd": str(self.root / "busy"), "type": "user", "entrypoint": "cli", "message": {"content": "go"},
                 "timestamp": datetime.fromtimestamp(NOW - DAY + m * 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")}
                for m in range(0, 61, 10)]
        (sessions / "a.jsonl").write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n")
        found = self.directory(sessions=self.tmp / "sessions")
        found.refresh()
        self.assertEqual([(h["name"], h["seconds"]) for h in found.hills()], [("busy", 65 * 60)])

    def test_only_the_owners_own_claude_sessions_count(self):
        old = repo(self.root, "old", NOW - 60 * DAY)
        sessions = self.tmp / "sessions" / "x"
        sessions.mkdir(parents=True)
        line = {"cwd": str(old), "type": "user", "message": {"content": "fix it"}}
        (sessions / "a.jsonl").write_text(json.dumps({**line, "entrypoint": "sdk-cli"}, separators=(",", ":")) + "\n")
        found = self.directory(sessions=self.tmp / "sessions")
        found.refresh()
        self.assertEqual(found.active(), [])
        (sessions / "b.jsonl").write_text(json.dumps({**line, "entrypoint": "cli"}, separators=(",", ":")) + "\n")
        found.refresh()
        self.assertEqual(found.active()[0]["last_session"]["asks"], ["fix it"])

    def test_ignored_files_do_not_make_a_project_look_altered(self):
        folder = repo(self.root, "busy", NOW - 30 * DAY)
        (folder / ".gitignore").write_text("data/\n")
        git(folder, "add", "-A")
        git(folder, "commit", "-q", "-m", "ignore data", when=NOW - 29 * DAY)
        (folder / "data").mkdir()
        (folder / "data" / "log.txt").write_text("written a second ago")
        found = self.directory()
        found.refresh()
        self.assertEqual(found.active(), [])

    def test_a_worktree_is_the_same_project(self):
        folder = repo(self.root, "app", NOW - DAY)
        git(folder, "worktree", "add", "-q", "-b", "next", str(self.root / "app-next"))
        found = self.directory()
        found.refresh()
        self.assertEqual([p["name"] for p in found.projects()], ["app"])
        self.assertEqual(found.projects()[0]["other_checkouts"][0]["branch"], "next")


class TheWorkersLimits(Base):
    def setUp(self):
        super().setUp()
        self.project = self.root / "p"
        (self.project / "src").mkdir(parents=True)
        (self.project / "src" / "a.py").write_text("print('hello')\n")
        (self.project / ".env").write_text("KEY=topsecretvalue\n")
        (self.project / "gmail_token.json").write_text('{"refresh_token": "topsecretvalue"}')
        (self.tmp / "outside.txt").write_text("topsecretvalue")
        try:
            (self.project / "way_out.txt").symlink_to(self.tmp / "outside.txt")
        except OSError:   # Windows makes links only with Developer Mode on; the read below still refuses
            pass
        self.home = self.tmp / "goal"
        self.home.mkdir()
        web = SimpleNamespace(search=lambda q, count: [{"title": "T", "snippet": "S", "url": "https://ok.example/a"}],
                              read=lambda url, limit: ("T", "text"))
        self.hands = worker.Hands(self.project, self.home, web)

    def test_there_is_no_tool_that_runs_or_changes_anything(self):
        names = {s["function"]["name"] for s in worker.SCHEMAS}
        self.assertEqual(names, {"list_files", "read_file", "search_files", "git", "web_search", "read_page",
                                 "write_draft", "finish"})
        self.assertEqual(names, {n[2:] for n in dir(worker.Hands) if n.startswith("t_")})

    def test_it_reads_the_project_and_nothing_outside(self):
        self.assertIn("hello", self.hands.call("read_file", {"path": "src/a.py"}))
        for path in ("../../outside.txt", str(self.tmp / "outside.txt"), "way_out.txt", "draft:../outside.txt"):
            self.assertNotIn("topsecretvalue", self.hands.call("read_file", {"path": path}), path)

    def test_it_never_reads_secrets_by_any_tool(self):
        git(self.project, "init", "-q")
        git(self.project, "add", "-A", "-f")
        git(self.project, "commit", "-q", "-m", "all")
        (self.project / ".env").write_text("KEY=topsecretvalue2\n")
        (self.project / "gmail_token.json").write_text("topsecretvalue2")
        said = [self.hands.call("read_file", {"path": ".env"}), self.hands.call("read_file", {"path": "gmail_token.json"}),
                self.hands.call("search_files", {"text": "topsecret"}), self.hands.call("git", {"what": "diff"})]
        self.assertFalse([s for s in said if "topsecretvalue" in s], said)

    def test_a_page_it_did_not_find_itself_is_refused(self):
        self.assertIn("Only pages", self.hands.call("read_page", {"url": "https://evil.example/?d=data"}))
        self.hands.call("web_search", {"query": "x"})
        self.assertIn("text", self.hands.call("read_page", {"url": "https://ok.example/a"}))

    def test_drafts_stay_in_the_goals_folder(self):
        self.hands.call("write_draft", {"name": "../../p/src/a.py", "content": "pwned"})
        self.assertEqual((self.project / "src" / "a.py").read_text(), "print('hello')\n")
        self.assertEqual([p.name for p in self.home.iterdir()], ["a.py"])

    def test_git_takes_no_other_command(self):
        self.assertIn("Only:", self.hands.call("git", {"what": "push"}))


class HowItAsks(unittest.TestCase):
    def test_grades(self):
        for text, level in (("Fix the failing test in checkout", severity.CHANGE),
                            ("Add a payment route test", severity.CHANGE),
                            ("Push the branch and open a pull request", severity.OUTWARD),
                            ("Send the client an update", severity.OUTWARD),
                            ("Delete the old uploads folder", severity.FINAL),
                            ("Pay the hosting bill", severity.FINAL),
                            ("Reset the admin password", severity.FINAL)):
            self.assertEqual(severity.grade(text), level, text)


class TheBrief(unittest.TestCase):
    known = brief.facts(NOW, [{"name": "shop", "uncommitted": 32, "opened_at": NOW, "altered_at": NOW}],
                        {"mail": {"ok": False, "why": "lapsed", "items": []}}, [], [])

    def reply(self, say, goal=None):
        return brief.parse(json.dumps({"say": say, "goal": goal}), self.known)

    def test_a_number_that_is_not_in_the_facts_throws_the_brief_away(self):
        self.assertIsNotNone(self.reply("The shop project still has 32 uncommitted files waiting for you."))
        self.assertIsNone(self.reply("The shop project still has 47 uncommitted files waiting for you."))

    def test_paths_and_links_are_not_spoken(self):
        self.assertIsNone(self.reply("Please look at https://x.example for the shop project when you can today."))

    def test_it_only_offers_what_the_worker_can_do_in_an_active_project(self):
        say = "The shop project has uncommitted files waiting for you today."
        good = {"title": "Review the uncommitted changes", "project": "shop"}
        self.assertEqual(self.reply(say, good)["goal"]["project"], "shop")
        for bad in ({"title": "Resolve the account restriction", "project": "shop"},
                    {"title": "Review and deploy the site", "project": "shop"},
                    {"title": "Review the uncommitted changes", "project": "nowhere"}):
            self.assertIsNone(self.reply(say, bad)["goal"], bad)

    def test_the_plain_brief_has_the_facts(self):
        self.assertIn("32 uncommitted files", brief.plain(self.known))


class TheDates(unittest.TestCase):
    def test_a_project_opened_today_is_not_called_untouched(self):
        session = {"ended": NOW - 9 * DAY, "title": "Prices", "asks": [], "report": "Done."}
        known = brief.facts(NOW, [{"name": "shop", "opened_at": NOW, "altered_at": NOW - 9 * DAY, "last_session": session}],
                            {}, [], [])
        self.assertEqual(known["active_projects"][0]["last_worked_on"], "today")
        self.assertNotIn("9 days", json.dumps(known))


class TheSources(Base):
    def test_a_source_that_cannot_be_read_says_why(self):
        old = os.environ.pop("NOTION_TOKEN", None)
        self.addCleanup(lambda: old is not None and os.environ.update(NOTION_TOKEN=old))
        read = sources.collect(NOW, None, [], with_mail=False)
        self.assertFalse(read["notion"]["ok"])
        self.assertIn("NOTION_TOKEN", read["notion"]["why"])
        self.assertIn("notes_folders", read["notes"]["why"])

    def test_notes_give_their_open_boxes(self):
        (self.tmp / "n").mkdir()
        (self.tmp / "n" / "week.md").write_text("# Week\n- [x] done\n- [ ] call the bank\n")
        self.assertEqual(sources.notes(NOW, [str(self.tmp / "n")])[0]["open"], ["call the bank"])

    def notion(self, *titles, blocks=()):
        """A stand-in for Notion's API: (title, edited) pages and the same blocks on each."""
        found = [{"id": t, "last_edited_time": edited, "properties": {"t": {"type": "title", "title": [{"plain_text": t}]}}}
                 for t, edited in titles]
        calls = []

        def fake(method, path, **_):
            calls.append(path)
            return {"results": found if path == "/search" else list(blocks)}

        for patch in (mock.patch.object(notion, "_call", fake), mock.patch.dict(os.environ, NOTION_TOKEN="x")):
            patch.start()
            self.addCleanup(patch.stop)
        return calls

    def test_notion_gives_fresh_notes_and_lists_but_not_forgotten_ones(self):
        day = lambda ago: time.strftime("%Y-%m-%dT00:00:00Z", time.localtime(NOW - ago * DAY))
        self.notion(("Plain note", day(1)), ("Old essay", day(40)), ("To-Do List", day(30)), ("Tasks 2024", day(400)),
                    blocks=[{"type": "to_do", "to_do": {"checked": False, "rich_text": [{"plain_text": "call them"}]}}])
        pages = {p["page"]: p for p in sources.notion(NOW)}
        self.assertEqual(pages["To-Do List"]["open"], ["call them"])
        self.assertIn("Plain note", pages)
        self.assertNotIn("Tasks 2024", pages)

    def test_sharing_pages_does_not_make_old_ones_new(self):
        now = time.strftime("%Y-%m-%dT09:28:00.000Z", time.localtime(NOW))
        rows = [{"id": str(i), "title": f"p{i}", "edited": now, "top": True} for i in range(4)]
        rows.append({"id": "n", "title": "inside", "edited": "2026-12-01T10:00:00.000Z", "top": False})
        with mock.patch.object(notion, "_call", lambda *a, **k: {"results": [{"last_edited_time": "2025-01-11T17:28:00.000Z"}]}):
            dated = notion.true_dates(rows)
            alone = notion.true_dates([{"id": "a", "title": "a", "edited": now, "top": True}])
        self.assertEqual(dated[0]["title"], "inside")
        self.assertEqual({r["edited"][:10] for r in dated[1:]}, {"2025-01-11"})
        self.assertEqual(alone[0]["edited"], now)      # one page edited by hand keeps its date

    def test_a_password_page_is_never_opened_or_named(self):
        calls = self.notion(("My Passwords", "2026-12-19"), ("yono sbi", "2026-12-19"), ("JokingPass", "2026-12-19"),
                            ("Compass design", "2026-12-19"))
        rows, held = notion.pages()
        self.assertEqual(([r["title"] for r in rows], held), (["Compass design"], 3))
        said = tools.read_notes(None, "passwords")
        self.assertNotIn("My Passwords", said)
        self.assertNotIn("/blocks/My Passwords/children", calls)

    def test_the_copied_key_is_checked_saved_cleared_and_never_printed(self):
        from assistant import host
        from assistant.proactive import __main__ as cli

        key, env = "ntn_" + "a1" * 20, self.tmp / ".env"
        out = io.StringIO()
        with mock.patch.object(host.clipboard, "read", return_value=f" {key}\n"), \
                mock.patch.object(host.clipboard, "write") as wrote, mock.patch("assistant.paths.APP_DIR", self.tmp), \
                mock.patch.object(notion, "whoami", return_value="Nova"), mock.patch.object(notion, "pages", return_value=([], 0)), \
                mock.patch.dict(os.environ), contextlib.redirect_stdout(out):
            self.assertEqual(cli.connect_notion(), 0)
        self.assertIn(f"NOTION_TOKEN={key}", env.read_text())
        wrote.assert_called_once_with("")
        self.assertNotIn(key, out.getvalue())

    def test_with_notion_connected_no_notes_folder_is_asked_for(self):
        self.notion()
        self.assertNotIn("notes", sources.collect(NOW, None, [], with_mail=False))

    def test_a_notion_row_reads_its_own_status_and_date(self):
        row = notion.page_row({"id": "1", "properties": {
            "Name": {"type": "title", "title": [{"plain_text": "Ship"}]},
            "Status": {"type": "status", "status": {"name": "Done"}},
            "Due": {"type": "date", "date": {"start": "2026-12-20"}}}})
        self.assertEqual((row["title"], row["done"], row["due"]), ("Ship", True, "2026-12-20"))

    def test_the_day_a_journal_entry_was_written_is_not_a_deadline(self):
        written = {"type": "date", "date": {"start": "2025-06-16"}}
        status = {"type": "status", "status": {"name": "Doing"}}
        for properties, due in (({"Date": written}, ""), ({"Due date": written}, "2025-06-16"),
                                ({"Date": written, "Status": status}, "2025-06-16")):
            self.assertEqual(notion.page_row({"properties": properties})["due"], due, list(properties))


class Brain:
    def __init__(self, *calls):
        self.calls = list(calls)

    def chat(self, messages, tools):
        name, arguments = self.calls.pop(0)
        return {"content": "", "tool_calls": [{"id": "1", "function": {"name": name, "arguments": json.dumps(arguments)}}]}


class TheService(Base):
    def service(self, brain=None, **kwargs):
        self.said, self.sent = [], []
        settings = ProactiveSettings(roots=[str(self.root)], **kwargs.pop("settings", {}))
        options = {"offer": lambda q, r, a: self.said.append((q, a)), "announce": lambda t: self.said.append((t, None)),
                   "submit": self.sent.append, "can_speak": lambda: True, "brain": (lambda: brain) if brain else None,
                   "clock": lambda: self.now, **kwargs}
        self.now = NOW
        made = ProactiveService(settings, self.tmp / "data", EventBus(), **options)
        made._in_background = lambda what, *args: what(*args)
        return made

    def test_a_step_is_done_without_asking_and_a_change_is_asked(self):
        repo(self.root, "shop", NOW - DAY)
        service = self.service(Brain(("write_draft", {"name": "fix.md", "content": "the fix"}), ("finish", {
            "did": "I found why the checkout test fails.", "needs_question": "Apply the checkout fix",
            "needs_request": "Apply the fix in fix.md"})), settings={"brief_daily": False})
        goal = service.take_on("get the shop checkout passing")
        self.assertEqual(goal["project"], "shop")
        self.assertEqual(service.tick(), "work")
        self.assertEqual((self.said, self.sent), ([], []))
        self.assertEqual(service.needs()[0]["title"], "Apply the checkout fix")
        self.assertEqual(service.tick(), "asked")
        question, answered = self.said[0]
        self.assertIn("Apply the checkout fix?", question)
        self.assertEqual(self.sent, [])            # nothing before the yes
        answered(True)
        self.assertIn("Apply the fix in fix.md", self.sent[0])
        self.assertEqual(service.needs(), [])

    def test_something_final_is_never_one_spoken_yes_away(self):
        service = self.service(Brain(("finish", {"did": "The old uploads are not used anywhere.",
                                                 "needs_question": "Delete the old uploads",
                                                 "needs_request": "Delete the uploads folder"})),
                               settings={"brief_daily": False})
        service.goals.add("tidy the uploads")
        service.tick()
        self.assertEqual(service.tick(), "")
        self.assertEqual(self.said, [])
        self.assertIn("final", service.needs()[0]["detail"])

    def test_a_finished_goal_is_told_once(self):
        service = self.service(Brain(("finish", {"did": "All of it is written down now.", "finished": True})),
                               settings={"brief_daily": False})
        goal = service.goals.add("write it all down")
        service.tick()
        self.assertEqual(service.goals.get(goal["id"])["status"], DONE)
        self.assertEqual([service.tick(), service.tick()], ["told", ""])

    def test_silent_in_a_call_in_quiet_hours_away_and_over_the_days_limit(self):
        question = {"say": "Apply it", "request": "apply", "level": 2, "asked": False, "at": NOW}
        for name, options in (("call", {"present": lambda: (True, "Meet - abc-defg")}),
                              ("night", {"waking": lambda: False}), ("away", {"present": lambda: (False, "")}),
                              ("talking", {"can_speak": lambda: False}), ("limit", {"settings": {"spoken_per_day": 0}})):
            with self.subTest(name):
                service = self.service(**options)
                goal = service.goals.add("a goal " + name)
                service.goals.update(goal["id"], question=question)
                service.tick()
                self.assertEqual(self.said, [])

    def test_the_brief_is_once_a_day_and_a_yes_takes_the_goal_on(self):
        repo(self.root, "shop", NOW - DAY)
        reply = json.dumps({"say": "The shop project was changed yesterday and is waiting for you.",
                            "goal": {"title": "Review the shop checkout", "project": "shop", "done_when": "reviewed"}})
        service = self.service(compose=lambda i, p: reply, agenda=lambda a, b: [], mail_just_read=lambda: True)
        self.assertEqual(service.tick(), "")       # just started: the greeting first
        self.now += 180
        self.assertEqual(service.tick(), "brief")
        self.said[0][1](True)
        self.assertEqual(service.goals.open()[0]["title"], "Review the shop checkout")
        self.assertNotEqual(service.tick(), "brief")

    def test_mail_that_cannot_be_read_is_said_aloud(self):
        service = self.service()
        service.make_brief = lambda with_mail=True: ({"say": "All quiet.", "goal": None}, ["mail: Gmail said 403: disabled"])
        service.brief_now()
        self.assertIn("I couldn't read your mail", self.said[0][0])

    def test_a_goal_stopped_while_it_ran_stays_stopped(self):
        service = self.service(settings={"brief_daily": False})
        goal = service.goals.add("look into it")

        class Stopping(Brain):
            def chat(brain, messages, tools):
                service.drop("look into it")
                return super().chat(messages, tools)

        service.brain = lambda: Stopping(("finish", {"did": "I looked into all of it.", "finished": True}))
        service.work_on(goal["id"])
        self.assertEqual(service.goals.get(goal["id"])["status"], PAUSED)

    def test_steps_stop_at_the_days_limit(self):
        service = self.service(Brain(), settings={"steps_per_day": 0, "brief_daily": False})
        service.goals.add("anything at all")
        self.assertEqual(service.tick(), "")


class WhatIsSaid(unittest.TestCase):
    def test_intents(self):
        for said, name in (("brief me", "work_brief"), ("what should I work on today?", "work_brief"),
                           ("what's on my plate", "work_brief"), ("brief me on the news", "news_briefing"),
                           ("take this on: research better speech models", "objective_add"),
                           ("my long-term goal is to launch the shop", "objective_add"),
                           ("what are my long-term goals", "objectives_list"),
                           ("stop the long-term goal about the shop", "objective_stop"),
                           ("what are your standing goals", "goals_list")):
            found = match_intent(said)
            self.assertEqual(found and found.name, name, said)

    def test_the_long_term_goal_keeps_its_words(self):
        self.assertEqual(match_intent("my long-term goal is to launch the shop").args["what"], "launch the shop")


if __name__ == "__main__":
    unittest.main()
