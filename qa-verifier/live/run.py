#!/usr/bin/env python3
"""QA verifier, live. One entrypoint.

  QA_TICKET_DIR=/path/to/tickets python3 qa-verifier/live/run.py ticket s1   # one ticket JSON, printed step by step
  python3 qa-verifier/live/run.py ticket s1 --issue    # same, then open or link the GitHub issue
  python3 qa-verifier/live/run.py slack                # join the channel, pick up new Support Desk tickets, reply in thread

Model: QA_MODEL (default deepseek/deepseek-v4.1-flash). Store: SALEOR_API_URL (the script's own Saleor).
"""

import json
import os
import queue
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import issues
import report
import verifier

REPORTS = os.environ.get("QA_TICKET_DIR", "")
LOG = os.environ.get("QA_SLACK_LOG", os.path.join(HERE, "slack-runs.jsonl"))


def load_ticket(short):
    if not REPORTS:
        raise SystemExit("Set QA_TICKET_DIR to a directory of ticket JSON files")
    for name in sorted(os.listdir(REPORTS)):
        if name.startswith(short):
            with open(os.path.join(REPORTS, name), encoding="utf-8") as handle:
                data = json.load(handle)
            return {"id": data.get("id", name[:-5]), "text": data["text"]}
    raise SystemExit(f"no report starting with {short}")


def show(stage, result):
    if stage == "verdict":
        print(f"\n[verdict] {result['verdict']}: {result['why']}")
        for check in result["checks"]:
            print(f"  ran {check['call']} -> {json.dumps(check['saw'], sort_keys=True)}")
    if stage == "done":
        for line in result["githits"]:
            print("  " + line)
        rc = result.get("root_cause")
        if rc:
            print(
                f"\n[root cause] {rc['repo']} {rc['file']}:{rc['lines'][0]}-{rc['lines'][1]} ({rc['symbol']})\n  {rc['why']}"
            )
        print(f"\n[route] {result.get('fix_repo') or 'nothing to route'}")
        print(f"[usage] {json.dumps(result['usage'])} in {result['times']['total_s']}s")


def cmd_ticket(short, open_issue):
    ticket = load_ticket(short)
    print(f"[ticket] {ticket['id']}: {ticket['text']}")
    result = verifier.verify(ticket, on_stage=show)
    issue = (
        issues.file_issue(ticket, result)
        if open_issue
        else {"action": "none", "why": "pass --issue to file"}
    )
    print("\n" + report.final(ticket, result, issue).replace("*", ""))


def handle(slack, ticket):
    """One Slack ticket: ack, verdict, final Ran/Found/Did/Result. Logs every ts for timing."""
    record = {"ticket": ticket["id"], "ticket_ts": ticket["ts"], "picked_up_at": time.time()}
    record["ack_ts"] = slack.reply(ticket["ts"], report.ack(ticket))
    posted = set()

    def on_stage(stage, result):
        if stage == "verdict" and result["verdict"] not in posted:
            posted.add(result["verdict"])
            record.setdefault("verdict_ts", slack.reply(ticket["ts"], report.verdict_line(result)))

    try:
        result = verifier.verify(ticket, on_stage=on_stage)
        if "verdict_ts" not in record:
            record["verdict_ts"] = slack.reply(ticket["ts"], report.verdict_line(result))
        issue = issues.file_issue(ticket, result)
        record["final_ts"] = slack.reply(ticket["ts"], report.final(ticket, result, issue))
        record.update(
            verdict=result["verdict"],
            root_cause=result.get("root_cause"),
            fix_repo=result.get("fix_repo"),
            issue=issue,
            usage=result["usage"],
            model=result["model"],
        )
    except Exception as err:  # noqa: BLE001  # tell the thread, keep listening
        record["error"] = str(err)[:300]
        slack.reply(ticket["ts"], f"Could not finish this one: {record['error']}")
    with open(LOG, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")
    print(
        json.dumps({k: record.get(k) for k in ("ticket", "verdict", "fix_repo", "issue")}),
        flush=True,
    )


def cmd_slack():
    import slack as slack_api

    slack = slack_api.Slack()
    slack.join()
    print(
        f"listening on {slack_api.CHANNEL} for Support Desk tickets, model {verifier.model.name()}",
        flush=True,
    )
    work = (
        queue.Queue()
    )  # one ticket at a time, in arrival order; the socket keeps acking meanwhile
    threading.Thread(
        target=lambda: [handle(slack, work.get()) for _ in iter(int, 1)], daemon=True
    ).start()
    slack_api.listen(work.put, slack)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["ticket"] and len(args) >= 2:
        cmd_ticket(args[1], "--issue" in args)
    elif args[:1] == ["slack"]:
        cmd_slack()
    else:
        raise SystemExit(__doc__)
