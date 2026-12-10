#!/usr/bin/env python3
"""Canary: before swapping QA_MODEL, run the candidate in shadow next to the current model on the same tickets.

  python3 qa-verifier/live/canary.py --current deepseek/deepseek-v4.1-flash --candidate qwen/qwen3.8-27b --n 1

Promote only if the candidate is at least as good on verdicts and root-cause lines, opens no issue the
current model would not, and stays under --max-cost per ticket. Exit code 0 = promote, 1 = keep current.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def evaluate(model_name, n, out):
    env = dict(os.environ, QA_MODEL=model_name)
    subprocess.run(
        [sys.executable, os.path.join(HERE, "evals.py"), "--n", str(n), "--out", out],
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    with open(os.path.join(out, "results.json"), encoding="utf-8") as handle:
        return json.load(handle)


def ok(fraction):
    hit, total = fraction.split("/")
    return int(hit), int(total)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--current", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--n", type=int, default=1)
    parser.add_argument("--max-cost", type=float, default=0.01, help="mean USD per ticket")
    args = parser.parse_args()
    tmp = tempfile.mkdtemp(prefix="canary-")
    cur = evaluate(args.current, args.n, os.path.join(tmp, "current"))
    cand = evaluate(args.candidate, args.n, os.path.join(tmp, "candidate"))
    disagree = [
        (a["ticket"], a["run"], a["verdict"], b["verdict"])
        for a, b in zip(cur["rows"], cand["rows"])
        if a["verdict"] != b["verdict"]
    ]
    extra_issues = [
        b["ticket"]
        for a, b in zip(cur["rows"], cand["rows"])
        if b["root_cause"] and b["verdict"] == "reproduced" and not b["issue_ok"] and a["issue_ok"]
    ]
    s1, s2 = cur["summary"], cand["summary"]
    per_ticket = s2["cost_usd"] / max(1, len(cand["rows"]))
    promote = (
        ok(s2["verdict"])[0] >= ok(s1["verdict"])[0]
        and ok(s2["lines"])[0] >= ok(s1["lines"])[0]
        and not extra_issues
        and per_ticket <= args.max_cost
    )
    print(
        json.dumps(
            {
                "current": s1,
                "candidate": s2,
                "disagreements": disagree,
                "candidate_false_issues": extra_issues,
                "decision": "promote" if promote else "keep current",
            },
            indent=2,
        )
    )
    sys.exit(0 if promote else 1)


if __name__ == "__main__":
    main()
