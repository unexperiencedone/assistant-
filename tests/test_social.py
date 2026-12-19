"""Social apps: what is kept from a page, what waits for a yes, and what is never pressed."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant.publish import PublishService
from assistant.social import SocialService, post
from assistant.social.platforms import BY_ID, PLATFORMS, find, signed_in

LONG = "Rahul Sharma commented on your post about Nova\n2h ago\nMark all as read\n" + "More text here to fill the page. " * 3


class Chrome:
    """The owner's Chrome: peeks answer from a table, a composer is a page that may change."""

    def __init__(self, pages=None, composer="", after=None):
        self.pages, self.composer, self.after = pages or {}, composer, after
        self.opened, self.clicked = [], []

    def peek(self, url, **_):
        self.opened.append(url)
        return self.pages.get(url, {"title": "", "url": url, "text": LONG, "login": False})

    def open_page(self, url, new_tab=False):
        self.opened.append(url)
        return ""

    def snapshot(self, all_elements=False):
        return self.after if self.clicked and self.after is not None else self.composer

    def read_text(self, limit=0):
        return "Create post. " * 20

    def act_click(self, ref=None, guard=True, **_):
        self.clicked.append((ref, guard))


class Base(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.tmp = Path(held.name)
        self.pub = PublishService(self.tmp / "p.db")
        self.addCleanup(self.pub.close)
        self.chrome = Chrome()
        self.social = SocialService(self.tmp / "social.json", gate=self.pub.gate, browser=lambda: self.chrome)
        sleeping = mock.patch.object(post.time, "sleep")
        sleeping.start()
        self.addCleanup(sleeping.stop)


class Reading(Base):
    def test_what_is_kept_is_news_not_furniture(self):
        row = self.social.check("reddit")
        self.assertTrue(row["signed_in"])
        self.assertIn("Rahul Sharma commented on your post about Nova", row["lines"])
        self.assertFalse([x for x in row["lines"] if "ago" in x or "Mark all" in x])

    def test_suggestions_and_other_peoples_posts_are_not_news(self):
        url = BY_ID["linkedin"].read_url
        self.chrome.pages[url] = {"title": "(8) Notifications", "url": url, "login": False, "text": "\n".join((
            "Owner Name", "Student at a university in Kanpur", "All", "Mentions", "Matt Gray posted: five lessons about money",
            "I approached a girl in the mall", "5h ago", "Because you visited this before",

            "Priya Shah and 3 others liked your post"))}
        row = self.social.check("linkedin")
        self.assertEqual((row["unread"], row["lines"]), (8, ["Priya Shah and 3 others liked your post"]))
        url = BY_ID["reddit"].read_url
        self.chrome.pages[url] = {"title": "Inbox", "url": url, "login": False, "text": "\n".join((
            "r/cofounderhunt", "Looking for a co-founder in Pune", "9h ago", "u/ana replied to your comment in r/python"))}
        self.assertEqual(self.social.check("reddit")["lines"], ["u/ana replied to your comment in r/python"])

    def test_private_messages_are_never_kept_only_counted(self):
        for pid in ("whatsapp", "telegram", "discord"):
            url = BY_ID[pid].read_url
            self.chrome.pages[url] = {"title": "(4) Chats", "url": url, "text": "Priya: the flat number is 12\n" * 5, "login": False}
            row = self.social.check(pid)
            self.assertEqual((row["unread"], row["lines"]), (4, []), pid)
        self.assertNotIn("Priya", (self.tmp / "social.json").read_text())

    def test_a_login_page_is_signed_out_and_never_news(self):
        for page in ({"url": "https://x.com/i/onboarding/web", "text": "See what's happening"},
                     {"url": "https://bsky.app/notifications", "text": "What's up?\nCreate account\nSign in"},
                     {"url": "https://www.instagram.com/", "text": "Log into Instagram " * 5},
                     {"url": "https://e.com/", "text": LONG, "login": True}):
            self.assertIs(signed_in(page), False, page["url"])
        self.assertIsNone(signed_in({"url": "https://web.telegram.org/k/", "text": ""}))

    def test_switched_off_reads_nothing_and_forgets(self):
        self.social.check("reddit")
        self.social.switch("reddit", "read", False)
        self.assertEqual(self.social.row(BY_ID["reddit"])["lines"], [])
        self.chrome.opened.clear()
        self.assertIn("switched off", self.social.whats_new("reddit"))
        self.social.refresh(everything=True)
        self.assertNotIn(BY_ID["reddit"].read_url, self.chrome.opened)

    def test_a_closed_chrome_stops_the_round_and_is_not_a_sign_out(self):
        self.social.check("reddit")

        def closed():
            raise RuntimeError("your Chrome isn't open")

        self.social.browser = closed
        self.assertEqual(self.social.refresh(everything=True), 0)
        self.assertTrue(self.social.row(BY_ID["reddit"])["signed_in"])

    def test_the_brief_gets_only_apps_with_something_new(self):
        self.social.check("linkedin")
        self.assertEqual([i["app"] for i in self.social.context()], ["LinkedIn"])


class Posting(Base):
    FULL = 'Submit\nhttps://www.reddit.com/r/test/submit\n[11] textbox "Title" ="Hi"\n[15] textbox "Body" ="Hello from me"\n[33] button "Post"'

    def draft(self, name="reddit", text="Hello from me", **extra):
        return self.social.draft(name, text, **{"title": "Hi", "community": "r/test", **extra})

    def test_a_draft_waits_and_opens_nothing(self):
        self.assertIn("NOT posted", self.draft())
        self.assertEqual(self.chrome.opened, [])
        self.assertEqual(len(self.pub.gate.pending()), 1)

    def test_after_a_yes_it_is_written_and_pressed_once(self):
        self.draft()
        self.chrome.composer, self.chrome.after = self.FULL, "Hi : r/test\nhttps://www.reddit.com/r/test/comments/1"
        self.assertEqual(self.pub.approve(), "Posted on Reddit.")
        self.assertIn("/r/test/submit", self.chrome.opened[0])
        self.assertEqual(self.chrome.clicked, [(33, False)])

    def test_nothing_is_pressed_when_the_text_is_not_there_or_the_button_is_off(self):
        for composer, why in ((self.FULL.replace("Hello from me", ""), "didn't go in"),
                              (self.FULL + " (disabled)", "can't find its Post button")):
            self.draft()
            self.chrome.composer = composer
            self.assertIn(why, self.pub.approve())
            self.assertEqual(self.chrome.clicked, [])

    def test_a_post_that_cannot_be_seen_to_go_is_not_called_posted(self):
        self.draft()
        self.chrome.composer = self.chrome.after = self.FULL
        said = self.pub.approve()
        self.assertIn("couldn't see it go out", said)
        self.assertEqual(len(self.chrome.clicked), 1)

    def test_what_a_draft_is_refused_for(self):
        self.assertIn("Too long for X: 281", self.social.draft("twitter", "a" * 281))
        self.assertIn("needs the community", self.draft(community=""))
        self.assertIn("needs the community", self.draft(community="a/../b"))
        self.assertIn("needs a title", self.draft(title=""))
        self.social.switch("reddit", "post", False)
        self.assertIn("switched off", self.draft())
        self.assertEqual(self.pub.gate.pending(), [])

    def test_a_post_approved_after_posting_was_switched_off_stays_in(self):
        self.draft()
        self.social.switch("reddit", "post", False)
        self.assertIn("switched off", self.pub.approve())
        self.assertEqual(self.chrome.opened, [])

    def test_a_chat_app_is_opened_for_the_owner_to_finish(self):
        self.social.draft("whatsapp", "See you at six")
        self.assertIn("finish it there", self.pub.approve())
        self.assertEqual(self.chrome.clicked, [])

    def test_a_webhook_post_pings_nobody(self):
        self.social.draft("discord", "@everyone Nova is out")
        with mock.patch.dict(os.environ, DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/1/x"), \
                mock.patch.object(post.requests, "post", return_value=mock.Mock(status_code=204)) as sent:
            self.assertEqual(self.pub.approve(), "Posted on Discord.")
        self.assertEqual(sent.call_args.kwargs["json"]["allowed_mentions"], {"parse": []})

    def test_every_app_has_both_switches_and_a_known_road(self):
        self.assertEqual(len(self.social.rows()), len(PLATFORMS))
        for p in PLATFORMS:
            self.assertIn(p.how, ("api", "chrome", "finish"), p.id)
            self.assertTrue(p.read_url and p.login_url, p.id)
        self.assertEqual((find("Twitter").id, find("Insta").id, find("dev.to").id), ("x", "instagram", "devto"))


class OwnChrome(unittest.TestCase):
    def test_it_never_falls_back_to_another_browser(self):
        from assistant.automation import extension
        from assistant.social import service

        remote = mock.Mock(connected=False)
        with mock.patch.object(extension, "RemoteBridge", return_value=remote), \
                mock.patch("assistant.automation.browser.thread_browser") as other:
            with self.assertRaises(RuntimeError):
                service.own_chrome()
        other.assert_not_called()


if __name__ == "__main__":
    unittest.main()
