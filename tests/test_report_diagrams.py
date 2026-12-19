"""A diagram the model wrote is drawn, not shown as a syntax error (2026-12-19)."""

import unittest

from assistant.automation.report import drawable


class Drawable(unittest.TestCase):
    def test_brackets_and_line_breaks_in_a_label_are_quoted(self):
        out = drawable("flowchart LR\n A[Outdoor Coil\\n(Evaporator)] -->|Vapor (low)| B[Plain] --> C{Cold?}\n D(Round one)\n")
        self.assertIn('A["Outdoor Coil<br/>(Evaporator)"]', out)
        self.assertIn('|"Vapor (low)"|', out)
        self.assertIn('B["Plain"] --> C{"Cold?"}', out)
        self.assertIn('D("Round one")', out)

    def test_what_is_already_right_is_left_alone(self):
        for line in (' A["Coil (x)"] --> B', " A((Circle)) --> B", " A[(Store)] --> B", " style A fill:#fff", " A{{Hex}} --> B", " A --> B & C"):
            self.assertIn(line, drawable("flowchart TD\n" + line + "\n"))
        sequence = "sequenceDiagram\n A->>B: ask (now)\n"
        self.assertEqual(drawable(sequence), sequence)


if __name__ == "__main__":
    unittest.main()
