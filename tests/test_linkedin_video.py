"""A LinkedIn post with a video: every byte goes up in order, and nothing is posted until
LinkedIn can play it. And a lapsed YouTube sign-in hands the upload to Chrome."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant.publish import linkedin, youtube, youtube_api


class Reply:
    def __init__(self, tag: str) -> None:
        self.headers = {"ETag": f'"{tag}"'}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class LinkedInVideo(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.film = Path(folder.name) / "demo.mp4"
        self.film.write_bytes(b"abcdefgh")
        self.states = ["PROCESSING", "AVAILABLE"]
        self.calls: list[tuple[str, dict]] = []
        self.sent: list[bytes] = []
        for patch in (mock.patch.object(linkedin, "_call", self.call),
                      mock.patch.object(linkedin, "member_urn", lambda: (True, "urn:li:person:x")),
                      mock.patch.object(linkedin.time, "sleep", lambda _s: None),
                      mock.patch.object(linkedin.urllib.request, "urlopen", self.put)):
            patch.start()
            self.addCleanup(patch.stop)

    def call(self, path, payload=None, **_):
        self.calls.append((path, payload or {}))
        if "initializeUpload" in path:
            return True, {"value": {"video": "urn:li:video:1", "uploadToken": "", "uploadInstructions": [
                {"uploadUrl": "https://up/1", "firstByte": 0, "lastByte": 4},
                {"uploadUrl": "https://up/2", "firstByte": 5, "lastByte": 7}]}}
        if path.startswith("/rest/videos/"):
            return True, {"status": self.states.pop(0)}
        return True, {"id": "urn:li:share:9"}

    def put(self, request, timeout=0):
        self.sent.append(request.data)
        return Reply(f"part{len(self.sent)}")

    def send(self, *media):
        return linkedin.sender({"text": "Look", "media": [str(m) for m in media], "extra": {"title": "Demo"}})

    def test_the_video_goes_up_whole_then_the_post(self) -> None:
        ok, said = self.send(self.film)
        self.assertTrue(ok, said)
        self.assertEqual(self.sent, [b"abcde", b"fgh"])
        final = next(p for path, p in self.calls if "finalizeUpload" in path)["finalizeUploadRequest"]
        self.assertEqual(final["uploadedPartIds"], ["part1", "part2"])
        self.assertEqual(self.calls[-1][0], "/rest/posts")
        self.assertEqual(self.calls[-1][1]["content"], {"media": {"id": "urn:li:video:1", "title": "Demo"}})

    def test_a_video_linkedin_cannot_play_is_not_posted(self) -> None:
        self.states = ["PROCESSING_FAILED"]
        ok, said = self.send(self.film)
        self.assertFalse(ok)
        self.assertIn("Nothing was posted", said)
        self.assertNotIn("/rest/posts", [path for path, _ in self.calls])

    def test_a_video_and_a_picture_are_refused(self) -> None:
        self.assertFalse(self.send(self.film, "shot.png")[0])
        self.assertEqual(self.calls, [])


class YouTubeFallsBackToChrome(unittest.TestCase):
    def test_lapsed_sign_in(self) -> None:
        draft = {"extra": {"video": __file__, "title": "t", "description": "d", "tags": []}}
        with mock.patch.object(youtube_api, "signed_in", lambda: True), \
                mock.patch.object(youtube_api, "publish", side_effect=youtube_api.SignInLapsed("lapsed")), \
                mock.patch.object(youtube, "_studio_sender", return_value=(True, "through Studio")) as studio:
            self.assertEqual(youtube.sender(draft), (True, "through Studio"))
            studio.assert_called_once()


if __name__ == "__main__":
    unittest.main()
