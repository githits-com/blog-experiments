"""Find source for a reported flow.

This copy calls the GitHits Private CLI. It does not call a remote endpoint and
it does not embed an internal URL. Every lookup uses the GitHits API only for
the repos in QA_VERIFIER_ALLOWED_REPOS. A target outside that list is refused
before any request. A result whose repo is outside the list is dropped.
"""

import json
import os
import sys

DEFAULT_ALLOWED_REPOS = "githits-com/saleor-demo,githits-com/saleor-dashboard-demo"
_KEEP = ("path", "file_path", "snippet", "text", "content", "url", "repo_url", "lines")


def github_repo(repo):
    """Normalize owner/name. Rejects anything that is not a single GitHub repo slug."""
    name = str(repo or "").strip().strip("/")
    name = name.removeprefix("https://github.com/")
    name = name.removesuffix(".git")
    parts = name.split("/")
    if len(parts) != 2 or not all(parts) or any(part in (".", "..") for part in parts):
        raise ValueError(f"repo must look like owner/name, got {repo!r}")
    return name


def parse_target(target):
    """github:owner/repo@ref, https://github.com/owner/repo@ref, or owner/repo@ref."""
    raw = str(target or "").strip()
    raw = raw.removeprefix("github:")
    raw = raw.removeprefix("https://github.com/")
    ref = "HEAD"
    if "@" in raw:
        raw, ref = raw.rsplit("@", 1)
    return github_repo(raw), ref or "HEAD"


def allowed_repos():
    """Repos the live hour may search. Default is the two approved demo repos."""
    raw = os.environ.get("QA_VERIFIER_ALLOWED_REPOS")
    if raw is None:
        raw = DEFAULT_ALLOWED_REPOS
    return {item.strip().strip("/") for item in raw.split(",") if item.strip()}


def repo_of_target(target):
    """owner/name from a GitHits target, or None when it is not a repo target."""
    if not target:
        return None
    try:
        repo, _ref = parse_target(target)
    except ValueError:
        return None
    return repo


def repo_of_result(item):
    """owner/name from a search hit, or None when the hit names no repository."""
    if not isinstance(item, dict):
        return None
    for key in ("repo", "repository", "full_name"):
        value = item.get(key)
        if isinstance(value, str) and value.count("/") == 1:
            return value.strip().strip("/")
    for key in ("repo_url", "repository_url", "url"):
        value = item.get(key)
        if not isinstance(value, str):
            continue
        marker = "github.com/"
        if marker not in value:
            continue
        tail = value.split(marker, 1)[1].split("?", 1)[0].split("#", 1)[0].strip("/")
        parts = [part for part in tail.split("/") if part]
        if len(parts) >= 2:
            name = parts[1]
            name = name.removesuffix(".git")
            return parts[0] + "/" + name
    return None


def log_refusal(kind, repo, detail):
    """Append one refusal line. Stderr always; QA_VERIFIER_ALLOWLIST_LOG when set."""
    record = {
        "event": "githits_repo_refused",
        "kind": kind,
        "repo": repo,
        "detail": str(detail)[:300],
    }
    line = json.dumps(record)
    sys.stderr.write(line + "\n")
    path = os.environ.get("QA_VERIFIER_ALLOWLIST_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def refuse_target(target):
    if not target:
        return None
    repo = repo_of_target(target) or str(target)
    allowed = allowed_repos()
    if repo in allowed:
        return None
    log_refusal("target", repo, "target is not on QA_VERIFIER_ALLOWED_REPOS")
    return {
        "status": "refused",
        "called": False,
        "target": target,
        "repo": repo,
        "allowed": sorted(allowed),
        "reason": "refused before send: repo is not on QA_VERIFIER_ALLOWED_REPOS",
    }


def filter_results(results):
    """Drop hits whose repository is outside the allowlist. Hits with no repo stay."""
    allowed = allowed_repos()
    kept = []
    for item in results or []:
        repo = repo_of_result(item)
        if repo and repo not in allowed:
            log_refusal("result", repo, "result repo is not on QA_VERIFIER_ALLOWED_REPOS")
            continue
        kept.append(item)
    return kept


def _brief(item):
    if not isinstance(item, dict):
        return {"text": str(item)[:300]}
    kept = {}
    for key in _KEEP:
        if key not in item:
            continue
        value = item[key]
        if isinstance(value, str):
            value = value[:500]
        kept[key] = value
    return kept or {"keys": list(item)[:12]}


def lookup_private(query, target=None):
    """Calls the GitHits Private CLI. Off unless selected. Refuses before the process starts."""
    selected = (
        os.environ.get("GITHITS_PRIVATE") == "1"
        or os.environ.get("QA_VERIFIER_SOURCE") == "private"
    )
    if not selected:
        return {"status": "off", "called": False, "reason": "GitHits Private is off."}
    chosen = target or os.environ.get("GITHITS_TARGET")
    refused = refuse_target(chosen)
    if chosen and refused:
        return refused
    import private.cli as private_cli

    return private_cli.lookup(query, target=chosen)


def lookup_source(query, target=None):
    """Return a small result, or a skipped / stub status. Does not raise for a missing token."""
    mode = os.environ.get("QA_VERIFIER_SOURCE", "public")
    if mode == "off":
        return {"status": "skipped", "reason": "QA_VERIFIER_SOURCE=off"}
    if mode == "private":
        return lookup_private(query, target=target or os.environ.get("GITHITS_TARGET"))
    if mode != "public":
        return {"status": "skipped", "reason": "QA_VERIFIER_SOURCE must be public, off, or private"}
    chosen = target or os.environ.get("GITHITS_TARGET")
    if not chosen:
        return {
            "status": "skipped",
            "reason": "Set GITHITS_TARGET to an allowed github:owner/repo@ref.",
        }
    refused = refuse_target(chosen)
    if refused:
        return refused
    repo, ref = parse_target(chosen)
    return {
        "status": "skipped",
        "called": False,
        "target": f"github:{repo}@{ref}",
        "reason": "This export calls the GitHits Private CLI. Set GITHITS_PRIVATE=1 or QA_VERIFIER_SOURCE=private.",
    }


def source_bundle(query, target=None):
    """Public lookup, plus the private CLI when GITHITS_PRIVATE=1 and the mode is not already private."""
    mode = os.environ.get("QA_VERIFIER_SOURCE", "public")
    rows = [lookup_source(query, target=target)]
    if os.environ.get("GITHITS_PRIVATE") == "1" and mode != "private":
        rows.append(lookup_private(query, target=target))
    return rows
