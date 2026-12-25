"""The setup window follows install.sh by what it prints; these keep the two in step."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

PACKAGING = Path(__file__).resolve().parent.parent / "packaging"
spec = importlib.util.spec_from_file_location("setup_window", PACKAGING / "setup_window.py")
setup_window = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup_window)


class TheSteps(unittest.TestCase):
    def test_every_step_is_something_the_installer_says(self):
        installer = (PACKAGING / "install.sh").read_text(encoding="utf-8")
        for start, _name in setup_window.STEPS:
            self.assertIn(f'say "{start}', installer)

    def test_lines_find_their_step(self):
        self.assertEqual(setup_window.step_of("Copying Nova to /home/x"), 0)
        self.assertEqual(setup_window.step_of("Setting up the desktop"), 2)
        self.assertEqual(setup_window.step_of("  accessibility: on"), -1)

    def test_the_installed_version_is_read_from_the_program(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(setup_window.version_in(Path(folder)), "")
            (Path(folder) / "assistant").mkdir()
            (Path(folder) / "assistant" / "__init__.py").write_text('__version__ = "1.2.3"\n')
            self.assertEqual(setup_window.version_in(Path(folder)), "1.2.3")


if __name__ == "__main__":
    unittest.main()
