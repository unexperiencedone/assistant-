"""Important mail by rules (assistant/mail/triage.py) and the goal that runs it without a model."""

import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from assistant.events import EventBus
from assistant.goals.service import GoalsService
from assistant.mail.gmail import Message
from assistant.mail.triage import QUIET, important, judge, summary


def mail(sender, subject, snippet="", labels=("INBOX",), headers=None, received=0.0):
    return Message(id=subject, sender=sender, subject=subject, snippet=snippet, labels=list(labels),
                   headers=dict(headers or {}), received=received)


class Judging(unittest.TestCase):
    def test_a_person_is_important(self):
        v = judge(mail("Rahul Sharma <rahul@gmail.com>", "Can we move the review?"))
        self.assertEqual((v.kind, v.score >= 3), ("person", True))

    def test_promotions_and_newsletters_are_noise(self):
        self.assertEqual(judge(mail("Myntra <offers@myntra.com>", "Flat 60% off", labels=("CATEGORY_PROMOTIONS",))).kind, "noise")
        self.assertEqual(judge(mail("Medium Daily Digest <noreply@medium.com>", "Stories for you",
                                    headers={"List-Unsubscribe": "<x>"})).kind, "noise")

    def test_alerts_beat_their_sender_being_automated(self):
        self.assertEqual(judge(mail("Google <no-reply@accounts.google.com>", "Security alert",
                                    "New sign-in on Linux")).kind, "security")
        self.assertEqual(judge(mail("HDFC Bank <alerts@hdfcbank.net>", "Rs 2,000 debited from your account")).kind, "payment")
        self.assertEqual(judge(mail("Amazon <shipment-tracking@amazon.in>", "Out for delivery: your order")).kind, "delivery")

    def test_a_security_alert_counts_even_in_promotions(self):
        self.assertEqual(judge(mail("X <no-reply@x.com>", "Suspicious login attempt",
                                    labels=("CATEGORY_UPDATES", "CATEGORY_SOCIAL"))).kind, "security")

    def test_a_promotion_saying_delivered_is_still_a_promotion(self):
        self.assertEqual(judge(mail("Shop <deals@shop.com>", "Free delivery on everything",
                                    labels=("CATEGORY_PROMOTIONS",))).kind, "noise")

    def test_one_time_codes_are_noise(self):
        self.assertEqual(judge(mail("Bank <no-reply@bank.com>", "Your OTP is 123456")).kind, "noise")

    def test_calendar_invitations_are_meetings(self):
        self.assertEqual(judge(mail("Priya <calendar-notification@google.com>", "Invitation: Standup @ Mon 10am")).kind, "meeting")


class Speaking(unittest.TestCase):
    def test_quiet_when_nothing_matters(self):
        self.assertEqual(summary([]), QUIET)
        self.assertIn("Nothing important", summary([], quiet=False))

    def test_most_urgent_first_and_only_real_fields(self):
        msgs = [mail("Rahul Sharma <rahul@gmail.com>", "Re: Project review", received=2),
                mail("Google <no-reply@accounts.google.com>", "Security alert", "New sign-in", received=1)]
        said = summary(important(msgs))
        self.assertTrue(said.startswith("[emphasis] Two important emails."))
        self.assertLess(said.index("security alert"), said.index("Rahul Sharma"))
        self.assertIn('"Project review"', said)          # Re: dropped, the subject as written

    def test_at_most_three_spoken(self):
        msgs = [mail(f"Person {i} <p{i}@gmail.com>", f"Question {i}") for i in range(5)]
        said = summary(important(msgs))
        self.assertIn("Five important emails", said)
        self.assertIn("And 2 more on the screen.", said)


class TheGoal(unittest.TestCase):
    def test_a_script_goal_runs_the_script_not_an_agent(self):
        with tempfile.TemporaryDirectory() as d:
            ran, submitted = threading.Event(), []
            seen = {}

            def script(since):
                seen["since"] = since
                ran.set()

            settings = SimpleNamespace(enabled=True, quiet_from=0, quiet_to=0, one_at_a_time=True)
            goals = GoalsService(Path(d) / "g.db", EventBus(), settings,
                                 submit=lambda *a, **k: submitted.append(a), clock=lambda: 1_000_000.0,
                                 scripts={"mail": script})
            goals.add("Go through my Gmail after:{since}", "hourly", next_due=0, brain="mail")
            goals.tick()
            self.assertTrue(ran.wait(2))
            self.assertEqual(submitted, [])
            self.assertEqual(seen["since"], 1_000_000.0 - 86400)
            goals.stop()


if __name__ == "__main__":
    unittest.main()
