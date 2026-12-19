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

    def test_adverts_that_use_the_words_are_noise(self):
        """Real ones from the week to 2026-12-19, each called important that week."""
        updates, bulk = ("CATEGORY_UPDATES",), {"List-Unsubscribe": "<x>"}
        for m in (mail("LinkedIn <jobalerts-noreply@linkedin.com>", "You may be a fit for a Senior ML Research Engineer role",
                       "Actively hiring", updates, bulk),
                  mail("Unstop <noreply@unstop.news>", "Paytm is hiring interns!", labels=updates, headers=bulk),
                  mail("Naukri Campus <eventnc@naukri.com>", "Last few days to enroll for Quiz", "AI Skill Assessment",
                       ("CATEGORY_PERSONAL",)),
                  mail("Naukri Campus <eventnc@naukri.com>", "Act Now! You have a quiz waiting.", labels=("CATEGORY_PERSONAL",)),
                  mail("Great Lakes <admissions@greatlakes.edu.in>", "PGDM | App Deadline: 2nd Jan, 2027",
                       labels=("CATEGORY_PROMOTIONS",), headers=bulk),
                  mail("Sarvgyan <news@connect.sarvgyan.com>", "Your UPES Dehradun Application is Pending",
                       "The last date to apply", updates),
                  mail("Railway <hello@news.railway.app>", "The Railway Express release", "now shipped", updates),
                  mail("NetEase <game@service.netease.com>", "Claim Your Free Melody", labels=updates)):
            self.assertEqual(judge(m).kind, "noise", m.subject)

    def test_the_owners_own_business_still_gets_through_from_programs(self):
        updates, bulk = ("CATEGORY_UPDATES",), {"List-Unsubscribe": "<x>"}
        for sender, subject, snippet, kind in (
                ("SBI <alerts@alerts.sbi.bank.in>", "CBSSBI ALERT", "Interest Rate on A/C no XX is changed", "payment"),
                ("Neon <alerts@email.neon.tech>", "You've used 80% of your monthly compute allowance", "", "account"),
                ("Vercel <notifications@vercel.com>", "Build failed for jewellery-store", "", "account"),
                ("Claude <no-reply@mail.anthropic.com>", "Claude Duet was opened with your account", "", "security"),
                ("Namecheap <support@namecheap.com>", "Your domain example.in expires in 7 days", "", "deadline"),
                ("Paytm Careers <no-reply@greenhouse.io>", "Your interview is confirmed for Monday", "", "interview"),
                ("Naukri <noreply@naukri.com>", "You have been shortlisted by Acme", "", "interview"),
                ("Razorpay <no-reply@razorpay.com>", "Payment failed for order 12", "", "payment"),
                ("Amazon <no-reply@amazon.in>", "Your package is arriving today", "", "delivery")):
            self.assertEqual(judge(mail(sender, subject, snippet, updates, bulk)).kind, kind, subject)

    def test_a_person_may_use_any_of_the_words(self):
        for subject, kind in (("Are you hiring?", "interview"), ("Project deadline moved", "deadline"), ("Lunch?", "person")):
            v = judge(mail("Rahul Sharma <rahul@gmail.com>", subject))
            self.assertEqual((v.kind, v.score >= 3), (kind, True), subject)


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
