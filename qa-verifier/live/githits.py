"""Calls the GitHits Private CLI for code search, symbol lookup, and reads.

Lookups use the GitHits API and are limited to githits-com/saleor-demo and
githits-com/saleor-dashboard-demo.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import githits_lookup  # allowlist: githits-com/saleor-demo, githits-com/saleor-dashboard-demo
from private import cli  # calls the GitHits Private CLI

FUNCTION_LINES = 120


def repos():
    return [alias for alias, repo in cli.ALIASES.items() if repo in githits_lookup.allowed_repos()]


def search(query):
    """Code search across both repos. Returns (hits, log lines)."""
    hits, log = [], []
    for alias in repos():
        res = cli.search(query, alias)
        log.append(
            f"githits-private search {query!r} --repo {alias} --source code -> {len(res.get('results') or [])} hits"
        )
        hits += res.get("results") or []
    return hits, log


def symbol(name):
    """Exact function or method by name: its whole body."""
    hits, log = [], []
    for alias in repos():
        res = cli.symbol(name, alias)
        log.append(
            f"githits-private search {name!r} --repo {alias} --source symbol -> {len(res.get('results') or [])} hits"
        )
        hits += (res.get("results") or [])[:2]
    return hits, log


def read(hit):
    """Read the enclosing function when it is short enough, else the hit range. Returns numbered code."""
    lines = hit["lines"]
    if hit.get("decl_lines"):
        lo, hi = (int(x) for x in hit["decl_lines"].split("-"))
        if hi - lo < FUNCTION_LINES:
            lines = hit["decl_lines"]
    res = cli.read(hit["target"], hit["path"], lines)
    text = ((res.get("payload") or {}).get("content") or "") if res.get("status") == "ok" else ""
    start = int(lines.split("-")[0])
    body = text.splitlines()[:FUNCTION_LINES]
    return {
        "repo": hit.get("repo"),
        "path": hit["path"],
        "symbol": hit.get("title"),
        "target": hit["target"],
        "first": start,
        "last": start + max(len(body), 1) - 1,
        "code": "\n".join(f"{start + i}: {line}" for i, line in enumerate(body)),
    }
