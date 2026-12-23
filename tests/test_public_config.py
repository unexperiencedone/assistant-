"""What ships in a download: the owner's settings with the owner taken out."""

import importlib.util
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("public_config", ROOT / "packaging" / "public_config.py")
public_config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(public_config)


class Shipped(unittest.TestCase):
    def setUp(self):
        self.text = public_config.public((ROOT / "config.toml").read_text(encoding="utf-8"))
        self.read = tomllib.loads(self.text)

    def test_nothing_is_recorded_or_reachable_until_switched_on(self):
        self.assertEqual(self.read["ui"]["host"], "127.0.0.1")
        self.assertTrue(self.read["ui"]["require_token"])
        self.assertFalse(self.read["driver"]["auto"])
        self.assertFalse(self.read["awareness"]["watch_on_start"])
        for name in ("afterthought", "phone", "showcase", "articles", "video"):
            self.assertFalse(self.read[name]["enabled"], name)

    def test_no_folder_login_or_address_of_the_owners_is_left(self):
        for private in ("~/DATA", "100.88.", "VedCode", "Kanpur"):
            self.assertNotIn(private, self.text)

    def test_the_agent_notes_do_not_describe_the_owners_machine(self):
        for system in ("linux", "windows"):
            notes = public_config.public_notes((ROOT / system / "AGENTS.md").read_text(encoding="utf-8"))
            self.assertNotRegex(notes, r"/home/\w|Client-Work|\\Users\\\w|\n- Machine: ")
            self.assertIn("## 9. Safety", notes)

    def test_the_release_only_cleans_files_that_are_there(self):
        text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        text += (ROOT / "linux" / "packaging" / "package.sh").read_text(encoding="utf-8").replace("$app/", "")
        sources = re.findall(r'public_config\.py "?([\w./]+)', text)
        self.assertEqual(len(sources), 4)
        for source in sources:
            clean = public_config.public_notes if source.endswith("AGENTS.md") else public_config.public
            self.assertTrue(clean((ROOT / source).read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
