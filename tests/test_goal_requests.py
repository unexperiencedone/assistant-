"""A request that says what it is for, and the PDF it is usually about (2026-12-19)."""

import unittest
from types import SimpleNamespace
from unittest import mock

from assistant.agents import pdf, tools, web
from assistant.commands.parse import Frame
from assistant.commands.run import FrameRunner
from assistant.understanding import wants_more

ASKED = ("okay now that you hvae opened the syllabus can you check for the 3rd year 6th sem subjects and their "
         "syllabus so that i can complete the syllabus in 10 days")
SYLLABUS = ("Semester \u2013 V\nTheory of Computation\n" + "x " * 2000 + "\nSemester \u2013 VI\nComputer Networks\n"
            "Software Engineering\n" + "y " * 2000 + "\nSemester \u2013 VII\nComputer Vision\n")


class TheGoal(unittest.TestCase):
    def test_a_reason_or_a_deadline_is_more_than_a_lookup(self):
        for said in (ASKED, "find my resume and summarise it", "search for flights and compare them",
                     "look up the dbms topics and help me finish them before the exam"):
            self.assertTrue(wants_more(said), said)
        for said in ("google best biryani in delhi", "look up rust lifetimes on youtube", "find the lease agreement",
                     "search for how to do a backflip", "google the weather in 10 cities"):
            self.assertFalse(wants_more(said), said)

    def test_the_search_shortcut_hands_it_to_an_agent(self):
        action = SimpleNamespace(name="web.search")
        runner = FrameRunner(SimpleNamespace(), SimpleNamespace(get=lambda _n: action))
        with mock.patch("assistant.commands.run.resolve", side_effect=AssertionError("the shortcut ran")):
            self.assertFalse(runner.run(Frame("web.search", {"query": "6th sem"}, 1.0, "model"), ASKED))


class LongPdfs(unittest.TestCase):
    def test_a_semester_is_found_however_it_is_numbered(self):
        for find in ("6th semester", "semester VI", "sixth sem", "3rd year 6th sem subjects"):
            found = pdf.excerpts(SYLLABUS, find, 1500)
            self.assertIn("Computer Networks", found, find)
            self.assertNotIn("Theory of Computation", found, find)
        self.assertEqual(pdf.excerpts(SYLLABUS, "hostel fees", 1500), "")

    def test_read_page_reads_a_pdf(self):
        with mock.patch.object(web, "read_pdf", return_value=SYLLABUS):
            self.assertIn("Software Engineering", tools.read_page(None, "https://u.example/s.pdf", find="6th semester"))
            self.assertIn("start=500", tools.read_page(None, "https://u.example/s.pdf", limit=500))
        with mock.patch.object(web, "read_pdf", return_value=""):
            self.assertIn("don't guess", tools.read_page(None, "https://u.example/s.pdf"))

    def test_a_private_address_is_not_fetched(self):
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("fetched")):
            self.assertIsNone(web.read_pdf("http://192.168.1.1/a.pdf"))


if __name__ == "__main__":
    unittest.main()
