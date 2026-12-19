"""The briefing opens itself only for someone who asked (2026-12-19)."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from assistant.ambient import AmbientService
from assistant.events import EventBus


class Quiet(unittest.TestCase):
    def published(self, **document) -> dict:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ambient.json"
            path.write_text(json.dumps(document))
            bus, seen = EventBus(), []
            bus.subscribe("ambient", lambda event: seen.append(event.data))
            AmbientService(path, bus, SimpleNamespace())._publish()
            return seen[-1]

    def test_the_background_refresh_is_quiet(self):
        self.assertTrue(self.published(updated_at=10, background=10)["quiet"])

    def test_one_that_was_asked_for_is_not(self):
        self.assertFalse(self.published(updated_at=20, background=10)["quiet"])
        self.assertFalse(self.published(updated_at=20)["quiet"])


if __name__ == "__main__":
    unittest.main()
