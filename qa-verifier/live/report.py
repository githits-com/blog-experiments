"""The Slack replies, rendered by code from structured data. The model only supplies the write-up fields
(confidence, summary, observed vs expected, next step); checks, citations, excerpts, issue, and usage come from
the evidence. A citation is dropped unless every line in its range was returned by GitHits."""

import re

LABEL = {
    "reproduced": "Reproduced",
    "could not reproduce": "Could not reproduce",
    "not enough information": "Not enough information",
}


def ack(ticket):
    return f"Picked up {ticket.get('id')}. Checking it against the store API now."


def verdict_line(result):
    return f"*Verdict: {LABEL.get(result['verdict'], result['verdict'])}.* {result['why']}"


def _value(value):
    if isinstance(value, list):
        return "[" + ", ".join(_value(v) for v in value) + "]" if value else "none"
    if isinstance(value, dict):
        return " ".join(f"{k}={_value(v)}" for k, v in value.items() if v not in (None, [], ""))
    return f"{value:g}" if isinstance(value, float) else str(value)


def ran_lines(checks):
    out = []
    for check in checks:
        role = check["step"].get("role")
        tag = f"[{role}] " if role in ("bug", "control") else ""
        saw = ", ".join(
            f"{k} {_value(v)}" for k, v in check["saw"].items() if v not in (None, [], "")
        )
        out.append(f"• {tag}`{check['call']}` → {saw or 'no data'}")
    return out


def permalink(citation):
    """github.com/<owner>/<repo>/blob/<commit>/<path>#Lx-Ly, from the GitHits target (github:owner/repo@sha)."""
    match = re.match(
        r"github:([\w.-]+/[\w.-]+)@([0-9a-f]{7,40})$", str(citation.get("target") or "")
    )
    if not match:
        return None
    a, b = citation["lines"]
    return f"https://github.com/{match.group(1)}/blob/{match.group(2)}/{citation['file']}#L{a}-L{b}"


def backed(citation):
    """True only if the excerpt covers every line of the range, i.e. the range came from retrieved source."""
    if not citation or not isinstance(citation.get("lines"), list) or len(citation["lines"]) != 2:
        return False
    a, b = citation["lines"]
    numbers = [line.split(":", 1)[0] for line in citation.get("excerpt") or []]
    return (
        0 < b - a + 1 <= 40
        and numbers == [str(n) for n in range(a, b + 1)]
        and permalink(citation) is not None
    )


def cite_lines(citation, note):
    a, b = citation["lines"]
    shown = citation["excerpt"][:12] + (["…"] if len(citation["excerpt"]) > 12 else [])
    return [
        f"• <{permalink(citation)}|{citation['file']} L{a}-{b}> in `{citation['symbol']}`: {note}",
        "```",
        *shown,
        "```",
    ]


def final(ticket, result, issue):
    w = result.get("writeup") or {}
    verdict = LABEL.get(result["verdict"], result["verdict"])
    head = f"*{ticket.get('id')} · Verdict: {verdict}*" + (
        f" (confidence: {w['confidence']})" if w.get("confidence") else ""
    )
    lines = [head, w.get("summary") or result["why"], "", "*Ran*"]
    lines += ran_lines(result["checks"]) or [
        "• No API calls: the ticket names no code, product, or order to try."
    ]
    lines += ["", "*Found*"]
    lines += [
        f"• Observed: {f['observed']}. Expected: {f['expected']}." for f in w.get("found") or []
    ] or [f"• {result['why']}"]
    rc = result.get("root_cause")
    if rc and backed(rc):
        lines += ["", f"*Root cause* ({rc['repo']})"] + cite_lines(rc, rc["why"])
        for rel in rc.get("related") or []:
            if backed(rel):
                lines += cite_lines(rel, rel["why"])
        snapshot = str(rc["target"]).rsplit("@", 1)[-1][:7]
        lines.append(
            f"_Read with GitHits Private (snapshot `{snapshot}`): {len(result.get('githits') or [])} searches and symbol lookups._"
        )
    lines += ["", "*Did*"]
    if issue["action"] == "opened":
        lines.append(f"• Opened {issue['url']}")
    elif issue["action"] == "linked":
        lines.append(f"• Already tracked in {issue['url']}, so no new issue")
    elif issue["action"] == "draft":
        lines.append("• Wrote a local issue draft (no GitHub token on this machine)")
    else:
        lines.append(
            f"• No issue: {issue.get('why', 'not reproduced with a root cause').removeprefix('no issue: ')}"
        )
    route = (
        f"fix goes to `{result['fix_repo']}`"
        if result.get("fix_repo") and rc and backed(rc)
        else "nothing to route"
    )
    lines += [
        "",
        "*Result*",
        f"{verdict}; {route}." + (f" {w['next_step']}" if w.get("next_step") else ""),
    ]
    u = result["usage"]
    lines += [
        "",
        (
            f"_{result['model']} · {u['total']:,} tokens (input {u['input']:,}, cached {u['cached']:,}, output {u['output']:,})"
            f" · ${u['cost_usd']:.4f} · {result['times']['total_s']}s_"
        ),
    ]
    return "\n".join(lines)
