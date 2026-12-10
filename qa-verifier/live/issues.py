"""Open a GitHub issue only for Reproduced + root cause, on the routed demo repo, deduped against open issues.

The token is read from QA_GITHUB_TOKEN and is never printed. Without it the agent writes a local
draft instead and says so.
"""

import json
import os
import urllib.request

import report

ALLOWED = ("githits-com/saleor-demo", "githits-com/saleor-dashboard-demo")
DRAFTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "drafts")


def _token():
    return os.environ.get("QA_GITHUB_TOKEN", "").strip() or None


def _api(method, path, token, body=None):
    request = urllib.request.Request(
        "https://api.github.com" + path,
        method=method,
        data=json.dumps(body).encode() if body else None,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "User-Agent": "qa-verifier",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def title_and_body(ticket, result):
    rc = result["root_cause"]
    title = f"{ticket.get('id')}: {result['why'][:110]}"
    checks = "\n".join(line.replace("• ", "- ", 1) for line in report.ran_lines(result["checks"]))
    excerpt = "\n".join(rc["excerpt"])
    body = (
        f"**Ticket:** {ticket.get('id')}\n\n> {ticket['text']}\n\n**Verdict:** Reproduced on the Saleor API.\n\n"
        f"### Checks (with control)\n{checks}\n\n### Root cause (GitHits Private)\n"
        f"[`{rc['file']}` L{rc['lines'][0]}-{rc['lines'][1]}]({report.permalink(rc)}) in `{rc['symbol']}`\n\n"
        f"```python\n{excerpt}\n```\n\n{rc['why']}\n\n"
        f"_Opened by the QA verifier ({result['model']})._"
    )
    return title, body


def find_duplicate(open_issues, ticket, result):
    """Same ticket id in the title, or the same root-cause file named in the body."""
    rc_file = result["root_cause"]["file"]
    for issue in open_issues:
        if "pull_request" in issue:
            continue
        if (
            ticket.get("id") and str(issue.get("title", "")).startswith(str(ticket["id"]) + ":")
        ) or rc_file in (issue.get("body") or ""):
            return issue
    return None


def file_issue(ticket, result):
    """Returns {"action": opened|linked|draft|none, "url", "number", "why"}."""
    if result.get("verdict") != "reproduced" or not report.backed(result.get("root_cause")):
        return {"action": "none", "why": "no issue: not reproduced with a root cause"}
    repo = result["fix_repo"]
    if repo not in ALLOWED:
        return {"action": "none", "why": f"no issue: {repo} is not an allowed demo repo"}
    title, body = title_and_body(ticket, result)
    token = _token()
    if not token:
        os.makedirs(DRAFTS, exist_ok=True)
        path = os.path.join(DRAFTS, f"{ticket.get('id')}-{repo.split('/')[1]}.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"# {title}\n\nRepo: {repo}\n\n{body}\n")
        return {"action": "draft", "path": path, "why": "no GitHub token file, wrote a local draft"}
    open_issues = _api("GET", f"/repos/{repo}/issues?state=open&per_page=100", token)
    duplicate = find_duplicate(open_issues, ticket, result)
    if duplicate:
        return {
            "action": "linked",
            "url": duplicate["html_url"],
            "number": duplicate["number"],
            "why": "already open",
        }
    created = _api("POST", f"/repos/{repo}/issues", token, {"title": title, "body": body})
    return {"action": "opened", "url": created["html_url"], "number": created["number"]}
