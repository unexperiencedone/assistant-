"""Tables and rules in a document Nova writes: a table, not a line of bars (2026-12-19)."""

import unittest

from assistant.automation.office import parse_markdown

TEXT = "# Plan\nBefore\n| Day | Subject |\n|---|:--:|\n| 1 | **DBMS** |\n| 2 | Networks |\nAfter\n\n---\n\n#### Notes\n- one"


class Tables(unittest.TestCase):
    def test_parsed_as_rows_with_text_around_it_kept(self):
        self.assertEqual(parse_markdown(TEXT), [
            ("h1", "Plan"), ("normal", "Before"), ("table", "Day\tSubject\n1\tDBMS\n2\tNetworks"),
            ("normal", "After"), ("h3", "Notes"), ("bullet", "one")])



if __name__ == "__main__":
    unittest.main()
