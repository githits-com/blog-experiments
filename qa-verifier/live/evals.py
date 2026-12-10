#!/usr/bin/env python3
"""Evals against a ground-truth file supplied by the caller. Offline: no Slack, no GitHub.

  QA_GROUND_TRUTH=/path/to/ground_truth.json python3 qa-verifier/live/evals.py --n 3 --out /tmp/evals-flash
  QA_MODEL=qwen/qwen3.8-27b QA_SEARCH_ROUNDS=1 python3 qa-verifier/live/evals.py --n 3 --out /tmp/evals-qwen-r1

QA_RESET_CMD runs before every pass when you point it at your own reseed command.
"""

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import model
import run
import verifier

TRUTH = os.environ.get("QA_GROUND_TRUTH", "")


def reset():
    cmd = os.environ.get("QA_RESET_CMD")
    if cmd:
        subprocess.run(
            cmd,
            shell=True,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=180,
        )


def score(result, truth):
    """verdict, routing, root-cause file, lines hit (chosen range contains a key line), and the issue decision."""
    rc = result.get("root_cause") or {}
    row = {
        "ticket": truth["id"],
        "verdict": result["verdict"],
        "expected": truth["verdict"],
        "verdict_ok": result["verdict"] == truth["verdict"],
        "issue_ok": bool(result["verdict"] == "reproduced" and rc)
        == bool(truth.get("opening_an_issue_is_correct")),
        "usage": result["usage"],
        "seconds": result["times"]["total_s"],
        "root_cause": rc or None,
        "why": result.get("why"),
        "source_check": result.get("source_check"),
    }
    if truth.get("fix_repo"):
        lines = rc.get("lines") or [0, -1]
        row.update(
            route_ok=result.get("fix_repo") == truth["fix_repo"],
            file_ok=rc.get("file") == truth.get("file"),
            lines_ok=rc.get("file") == truth.get("file")
            and any(lines[0] <= n <= lines[1] for n in truth.get("lines") or []),
        )
    return row


def summarize(rows, n):
    keyed = [r for r in rows if "route_ok" in r]
    count = lambda rs, k: sum(1 for r in rs if r.get(k))
    total = lambda k: sum(r["usage"][k] for r in rows)
    return {
        "model": model.name(),
        "rounds": verifier.rounds(),
        "n": n,
        "verdict": f"{count(rows, 'verdict_ok')}/{len(rows)}",
        "route": f"{count(keyed, 'route_ok')}/{len(keyed)}",
        "file": f"{count(keyed, 'file_ok')}/{len(keyed)}",
        "lines": f"{count(keyed, 'lines_ok')}/{len(keyed)}",
        "issue_decision": f"{count(rows, 'issue_ok')}/{len(rows)}",
        "tokens": {k: total(k) for k in ("total", "input", "cached", "output")},
        "cost_usd": round(total("cost_usd"), 6),
        "seconds": round(sum(r["seconds"] for r in rows), 1),
        "model_errors": sum(r["usage"].get("errors", 0) for r in rows),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=3)
    parser.add_argument("--out", required=True)
    parser.add_argument("--only", default="", help="comma-separated ticket prefixes, e.g. s1,s3")
    args = parser.parse_args()
    if not TRUTH:
        raise SystemExit("Set QA_GROUND_TRUTH to the answer-key JSON. The agent never reads it.")
    with open(TRUTH, encoding="utf-8") as handle:
        truth = {item["id"]: item for item in json.load(handle)["reports"]}
    wanted = [
        t for t in truth if not args.only or any(t.startswith(p) for p in args.only.split(","))
    ]
    rows = []
    for index in range(args.n):
        reset()
        for ticket_id in wanted:
            try:
                result = verifier.verify(run.load_ticket(ticket_id))
            except Exception as err:  # noqa: BLE001  # a failed run scores as wrong, it is not dropped
                result = {
                    "verdict": f"error: {str(err)[:80]}",
                    "times": {"total_s": 0},
                    "usage": model.Meter().as_dict(),
                    "root_cause": None,
                }
            row = score(result, truth[ticket_id])
            row["run"] = index + 1
            rows.append(row)
            print(
                json.dumps(
                    {
                        k: row.get(k)
                        for k in ("run", "ticket", "verdict", "verdict_ok", "file_ok", "lines_ok")
                    }
                ),
                flush=True,
            )
    summary = summarize(rows, args.n)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "results.json"), "w", encoding="utf-8") as handle:
        json.dump({"summary": summary, "rows": rows}, handle, indent=2)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
