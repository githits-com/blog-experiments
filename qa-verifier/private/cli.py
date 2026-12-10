"""Calls the GitHits Private CLI. Never an unscoped search.

  githits-private --config <demo.toml> <subcommand> ... --json

GITHITS_PRIVATE_BIN defaults to githits-private.
GITHITS_PRIVATE_CONFIG is the demo.toml path.
GITHITS_PRIVATE_STATE_DIR and GITHITS_PRIVATE_STORE_ROOT are passed through
when they are already set. The GitHub token is not an argument.
"""

import json
import os
import subprocess
import time

import githits_lookup

ATTEMPTS = 3
BACKOFF_S = (0.2, 0.4)
TIMEOUT_S = 30
ALIASES = {
    "saleor": "githits-com/saleor-demo",
    "saleor-dashboard": "githits-com/saleor-dashboard-demo",
}


def binary():
    return os.environ.get("GITHITS_PRIVATE_BIN") or "githits-private"


def config_path():
    return os.environ.get("GITHITS_PRIVATE_CONFIG") or ""


def child_env():
    """Current environment, so state dir and store root pass through when set."""
    return dict(os.environ)


def repo_of_alias(name):
    """owner/name for a configured alias, or None."""
    return ALIASES.get(str(name or "").strip())


def alias_for(repo):
    for alias, name in ALIASES.items():
        if name == repo:
            return alias
    return None


def explicit_repo(value):
    """(owner/name, --repo argument). --repo is an alias or the caller's target, never omitted."""
    raw = str(value or "").strip()
    if not raw:
        return None, None
    if raw in ALIASES:
        return ALIASES[raw], raw
    repo = githits_lookup.repo_of_target(raw)
    if not repo and raw.count("/") == 1 and ":" not in raw:
        repo = raw.strip("/")
    if repo and alias_for(repo):
        return repo, alias_for(repo)
    return repo, raw


def _refused(repo, detail):
    refused = githits_lookup.refuse_target("github:" + repo + "@HEAD" if repo else detail)
    return refused


def run_json(args, timeout_s=TIMEOUT_S, attempts=ATTEMPTS, sleep=None):
    """Run one subcommand. Retry non-zero exit and bad JSON. A parsed refusal is returned once."""
    sleep = sleep or time.sleep
    config = config_path()
    if not config:
        return {"status": "skipped", "called": False, "reason": "Set GITHITS_PRIVATE_CONFIG"}
    command = [binary(), "--config", config, *list(args)]
    if "--json" not in command:
        command.append("--json")
    last = {"status": "error", "called": False, "reason": "no attempt", "attempts": 0}
    for attempt in range(attempts):
        try:
            proc = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                env=child_env(),
                check=False,
            )
        except FileNotFoundError:
            return {
                "status": "error",
                "called": False,
                "reason": "githits-private was not found",
                "attempts": attempt + 1,
            }
        except subprocess.TimeoutExpired:
            last = {"status": "error", "called": True, "reason": "timeout", "attempts": attempt + 1}
        else:
            text = (proc.stdout or "").strip()
            try:
                payload = json.loads(text) if text else None
            except json.JSONDecodeError:
                payload = None
            if isinstance(payload, dict) and payload.get("code") == "OUTSIDE_PRIVATE_SCOPE":
                return {
                    "status": "outside_private_scope",
                    "called": True,
                    "payload": payload,
                    "attempts": attempt + 1,
                }
            if proc.returncode == 0 and isinstance(payload, (dict, list)):
                return {"status": "ok", "called": True, "payload": payload, "attempts": attempt + 1}
            if isinstance(payload, dict) and payload.get("retryable") is False:
                return {
                    "status": "error",
                    "called": True,
                    "payload": payload,
                    "reason": str(payload.get("error") or "")[:300],
                    "attempts": attempt + 1,
                }
            last = {
                "status": "error",
                "called": True,
                "returncode": proc.returncode,
                "reason": "bad json" if payload is None else "nonzero",
                "attempts": attempt + 1,
            }
        if attempt + 1 < attempts:
            sleep(BACKOFF_S[attempt] if attempt < len(BACKOFF_S) else BACKOFF_S[-1])
    return last


def _guard(value):
    repo, flag = explicit_repo(value)
    if not repo or not flag:
        return {"status": "skipped", "called": False, "reason": "A --repo value is required."}, None
    refused = _refused(repo, flag)
    if refused:
        return refused, None
    return None, flag


def search(query, repo):
    """search <query> --repo <alias> --source code --json"""
    blocked, flag = _guard(repo)
    if blocked:
        return blocked
    result = run_json(["search", str(query or ""), "--repo", flag, "--source", "code"])
    if result.get("status") == "ok":
        result["results"] = githits_lookup.filter_results(normalize_hits(result.get("payload")))
        result["repo"] = flag
    return result


def symbol(name, repo):
    """search <name> --repo <alias> --source symbol --json: declarations with that exact name."""
    blocked, flag = _guard(repo)
    if blocked:
        return blocked
    result = run_json(
        ["search", str(name or ""), "--repo", flag, "--source", "symbol", "--limit", "3"]
    )
    if result.get("status") == "ok":
        result["results"] = githits_lookup.filter_results(normalize_hits(result.get("payload")))
        result["repo"] = flag
    return result


def read(target, path, lines):
    """read github:owner/repo@sha <path> --lines A-B --json"""
    repo = githits_lookup.repo_of_target(target)
    refused = _refused(repo, target)
    if refused:
        return refused
    if not path or not lines:
        return {
            "status": "skipped",
            "called": False,
            "reason": "read needs a path and a line range",
        }
    result = run_json(["read", str(target), str(path), "--lines", str(lines)])
    result["target"] = target
    return result


def grep(pattern, repo):
    blocked, flag = _guard(repo)
    if blocked:
        return blocked
    result = run_json(["grep", str(pattern or ""), "--repo", flag, "--corpus", "source"])
    if result.get("status") == "ok":
        result["results"] = githits_lookup.filter_results(normalize_hits(result.get("payload")))
    return result


def list_files(repo, path=""):
    """list --repo <alias> browses files in one repository."""
    blocked, flag = _guard(repo)
    if blocked:
        return blocked
    args = ["list", "--repo", flag]
    if path:
        args.append(str(path))
    return run_json(args)


def repositories():
    """Inventory of the repositories the config selects.

    The real githits-private binary has no `repositories` subcommand. A search with no
    scope runs on every configured repository and lists each one in sourceStatus, so
    the inventory is read from there. The probe query matches nothing on purpose.
    """
    result = run_json(["search", "qa-verifier-inventory", "--source", "code", "--limit", "1"])
    if result.get("status") == "ok" and isinstance(result.get("payload"), dict):
        names = []
        for row in result["payload"].get("sourceStatus") or []:
            repo = githits_lookup.repo_of_target(row.get("targetLabel"))
            if repo and repo not in names:
                names.append(repo)
        result["payload"] = {"repositories": names}
    return result


def _span(start, end):
    """A-B from the CLI's startLine/endLine, or None."""
    if isinstance(start, int) and isinstance(end, int):
        return f"{start}-{end}"
    return None


def normalize_hits(payload):
    """Pull follow-up read targets when the CLI included them. Other fields pass through."""
    rows = []
    if isinstance(payload, dict):
        rows = payload.get("results") or []
    elif isinstance(payload, list):
        rows = payload
    hits = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        follow = row.get("followUp") if isinstance(row.get("followUp"), dict) else {}
        read_action = follow.get("read") if isinstance(follow.get("read"), dict) else {}
        target = read_action.get("target") or row.get("target")
        evidence = (
            row.get("repositoryEvidence") if isinstance(row.get("repositoryEvidence"), dict) else {}
        )
        context = (
            evidence.get("semanticContext")
            if isinstance(evidence.get("semanticContext"), dict)
            else {}
        )
        preferred = (
            context.get("preferredRead") if isinstance(context.get("preferredRead"), dict) else {}
        )
        item = {
            "title": row.get("title"),
            "decl_lines": _span(preferred.get("startLine"), preferred.get("endLine")),
            "target": target,
            "path": read_action.get("path") or row.get("path"),
            "lines": read_action.get("lines")
            or _span(read_action.get("startLine"), read_action.get("endLine")),
            "repo": githits_lookup.repo_of_target(target) if target else None,
        }
        if row.get("repo_url"):
            item["repo_url"] = row["repo_url"]
        if row.get("url"):
            item["url"] = row["url"]
        hits.append(item)
    return hits


def repository_names(payload):
    """owner/name values from a repositories payload. Unknown shapes return []."""
    rows = []
    if isinstance(payload, dict):
        rows = payload.get("repositories") or payload.get("results") or []
    elif isinstance(payload, list):
        rows = payload
    names = []
    for row in rows:
        if isinstance(row, str):
            repo = githits_lookup.repo_of_target(row) or (row if row.count("/") == 1 else None)
        elif isinstance(row, dict):
            repo = githits_lookup.repo_of_target(
                row.get("target")
            ) or githits_lookup.repo_of_result(row)
        else:
            repo = None
        if repo:
            names.append(repo)
    return names


def lookup(query, target=None):
    """One scoped search for lookup_source. Refuses before the process starts."""
    if not target:
        return {
            "status": "skipped",
            "called": False,
            "reason": "Set GITHITS_TARGET to an allowed repo. Search is not unscoped.",
        }
    return search(query, target)
