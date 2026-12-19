"""Tables and rules in a document Nova writes: a table, not a line of bars (2026-12-19)."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

from assistant.automation.office import parse_markdown, write_docx

TEXT = "# Plan\nBefore\n| Day | Subject |\n|---|:--:|\n| 1 | **DBMS** |\n| 2 | Networks |\nAfter\n\n---\n\n#### Notes\n- one"


class Tables(unittest.TestCase):
    def test_parsed_as_rows_with_text_around_it_kept(self):
        self.assertEqual(parse_markdown(TEXT), [
            ("h1", "Plan"), ("normal", "Before"), ("table", "Day\tSubject\n1\tDBMS\n2\tNetworks"),
            ("normal", "After"), ("h3", "Notes"), ("bullet", "one")])

    @unittest.skipUnless(sys.platform != "win32" and importlib.util.find_spec("docx"), "needs python-docx")
    def test_written_as_a_real_table(self):
        import docx

        out = write_docx(TEXT, out=Path(tempfile.mkdtemp()) / "a.docx", visible=False)
        table = docx.Document(str(out)).tables[0]
        self.assertEqual([[c.text for c in row.cells] for row in table.rows], [["Day", "Subject"], ["1", "DBMS"], ["2", "Networks"]])
        self.assertTrue(table.rows[0].cells[0].paragraphs[0].runs[0].bold)


if __name__ == "__main__":
    unittest.main()
