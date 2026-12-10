"""Offline tests for the live agent: Slack filtering, ticket parsing, issue dedupe, scoring. No network."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import copy

import evals
import golden_cases
import issues
import report
import slack

ME = {"user_id": "UQA", "bot_id": "BQA"}
TICKET_EVENT = {
    "type": "message",
    "subtype": "bot_message",
    "channel": slack.CHANNEL,
    "bot_id": slack.DESK_BOT,
    "ts": "TS_EXAMPLE",
    "text": "SD-2401 · Hi",
    "blocks": [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "New conversation · Support Desk"},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": "Hi, I put HOODIE10 on the sale hoodie."},
        },
        {"type": "context", "elements": [{"type": "mrkdwn", "text": "SD-2401 · chat"}]},
    ],
}
RESULT = golden_cases.REPRODUCED["result"]


class LiveTest(unittest.TestCase):
    def test_only_new_desk_tickets(self):
        self.assertTrue(slack.is_new_ticket(TICKET_EVENT, ME))
        self.assertFalse(
            slack.is_new_ticket(dict(TICKET_EVENT, thread_ts="TS_THREAD"), ME)
        )  # thread reply
        self.assertFalse(
            slack.is_new_ticket(dict(TICKET_EVENT, bot_id="BQA"), ME)
        )  # our own message
        self.assertFalse(slack.is_new_ticket(dict(TICKET_EVENT, subtype="message_changed"), ME))
        self.assertFalse(slack.is_new_ticket(dict(TICKET_EVENT, channel="COTHER"), ME))
        self.assertFalse(
            slack.is_new_ticket(dict(TICKET_EVENT, bot_id=None, user="U123"), ME)
        )  # a person

    def test_ticket_parsing(self):
        ticket = slack.ticket_from(TICKET_EVENT)
        self.assertEqual(ticket["id"], "SD-2401")
        self.assertIn("HOODIE10", ticket["text"])
        self.assertEqual(ticket["ts"], "TS_EXAMPLE")

    def test_dedupe_links_the_open_issue(self):
        open_issues = [
            {"number": 16, "title": "SD-2401: voucher rejected", "body": "", "html_url": "u16"},
            {
                "number": 3,
                "title": "PR",
                "body": "saleor/discount/utils/voucher.py",
                "pull_request": {},
            },
        ]
        self.assertEqual(
            issues.find_duplicate(open_issues, {"id": "SD-2401"}, RESULT)["number"], 16
        )
        by_file = [
            {
                "number": 9,
                "title": "other",
                "body": "see saleor/discount/utils/voucher.py",
                "html_url": "u9",
            }
        ]
        self.assertEqual(issues.find_duplicate(by_file, {"id": "SD-9"}, RESULT)["number"], 9)
        self.assertIsNone(issues.find_duplicate([], {"id": "SD-2401"}, RESULT))

    def test_no_issue_without_root_cause(self):
        self.assertEqual(
            issues.file_issue({"id": "x", "text": ""}, dict(RESULT, root_cause=None))["action"],
            "none",
        )
        self.assertEqual(
            issues.file_issue({"id": "x", "text": ""}, dict(RESULT, verdict="could not reproduce"))[
                "action"
            ],
            "none",
        )

    def test_score_lines_need_the_right_file(self):
        truth = {
            "id": "s1",
            "verdict": "reproduced",
            "fix_repo": "githits-com/saleor-demo",
            "opening_an_issue_is_correct": True,
            "file": "saleor/discount/utils/voucher.py",
            "lines": [335, 358],
        }
        result = dict(RESULT)
        row = evals.score(result, truth)
        self.assertTrue(
            row["verdict_ok"]
            and row["route_ok"]
            and row["file_ok"]
            and row["lines_ok"]
            and row["issue_ok"]
        )
        wrong = dict(result, root_cause=dict(RESULT["root_cause"], file="other.py"))
        self.assertFalse(evals.score(wrong, truth)["lines_ok"])


class ReplyFormatTest(unittest.TestCase):
    """The reply is rendered by code. Golden files pin the format for each verdict type."""

    def test_golden_replies(self):
        for name, case in golden_cases.CASES.items():
            with open(os.path.join(HERE, "golden", name + ".txt"), encoding="utf-8") as handle:
                self.assertEqual(
                    report.final(case["ticket"], case["result"], case["issue"]) + "\n",
                    handle.read(),
                    name,
                )

    def test_permalink_from_the_githits_target(self):
        self.assertEqual(
            report.permalink(RESULT["root_cause"]),
            "https://github.com/githits-com/saleor-demo/blob/9464e2c99f2c6b4612a53e542ae48f8fbad41543/"
            "saleor/discount/utils/voucher.py#L335-L336",
        )

    def test_unbacked_citations_are_dropped(self):
        case = copy.deepcopy(golden_cases.REPRODUCED)
        case["result"]["root_cause"]["related"][0]["excerpt"].pop()  # line 571 was never retrieved
        text = report.final(case["ticket"], case["result"], case["issue"])
        self.assertNotIn("checkout/utils.py", text)
        case["result"]["root_cause"][
            "excerpt"
        ] = []  # main citation not backed: no root cause, no routing
        text = report.final(case["ticket"], case["result"], case["issue"])
        self.assertNotIn("*Root cause*", text)
        self.assertIn("nothing to route", text)
        self.assertEqual(issues.file_issue(case["ticket"], case["result"])["action"], "none")

    def test_writeup_schema(self):
        import verifier

        self.assertIsNone(
            verifier.validate_writeup(
                {
                    "confidence": "sure",
                    "summary": "x",
                    "found": [{"observed": "a", "expected": "b"}],
                }
            )
        )
        self.assertIsNone(
            verifier.validate_writeup({"confidence": "high", "summary": "x", "found": []})
        )
        ok = verifier.validate_writeup(
            {
                "confidence": "low",
                "summary": " x ",
                "found": [{"observed": "a", "expected": "b"}, "junk"],
            }
        )
        self.assertEqual(
            ok,
            {
                "confidence": "low",
                "summary": "x",
                "found": [{"observed": "a", "expected": "b"}],
                "next_step": "",
            },
        )


if __name__ == "__main__":
    unittest.main()
