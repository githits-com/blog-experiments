"""The specialist: ticket -> checks with a control -> verdict -> root cause (GitHits) -> route.

Each stage is one function, so the talk can walk through them in order:
  plan()      the model picks Saleor checks, including a control that differs in one way
  judge()     the model reads the API evidence and gives a verdict
  trace()     GitHits Private: search, then read callers/callees until the faulty line is in view
  pick_root() the model picks the function and lines that compute the wrong value
  route       the repo of that function is where the fix goes
It never reads ground_truth.json.
"""

import json
import os
import time

import githits
import model
import saleor

VERDICTS = ("reproduced", "could not reproduce", "not enough information")
CODE_BUDGET = 24000  # characters of code shown to the model at once
MAX_FUNCTIONS = 16


def rounds():
    """QA_SEARCH_ROUNDS: 1 = one search, no tracing. N (default 4) = up to N-1 rounds of reading callers/callees."""
    return max(1, int(os.environ.get("QA_SEARCH_ROUNDS", "4")))


def plan(ticket, shop, meter):
    flows = "\n".join("- " + spec for spec in saleor.FLOWS.values())
    return model.ask(
        "Plan how to verify one support ticket against a Saleor store API. Use only these steps:\n"
        f"{flows}\n"
        "A promo-code or shipping step needs an earlier create_checkout. Add a control that differs in one way so a "
        "defect can be told from a rule: for a rejected code, the same code on a comparable product that is not on sale; "
        "for a wrong total, quantity 1 next to the ticket's quantity; for stock, a stock_check before and after. "
        'Tag every step with "role": "bug" (what the ticket describes) or "control" (the comparison).\n'
        f"Storefront catalog: {json.dumps(shop)}\nTicket:\n{ticket['text']}\n"
        'Return ONLY JSON: {"steps":[...]} or, when the ticket names no code, product, or action to try, '
        '{"verdict":"not enough information","why":"what is missing"}.',
        meter,
    )


def judge(ticket, shop, checks, meter):
    return model.ask(
        "Judge the ticket from the API evidence only. 'reproduced': the evidence shows the reported behaviour and it is "
        "a product defect. 'could not reproduce': the API behaved correctly or something else explains the ticket. "
        "Check the arithmetic against catalog unit price x quantity and what the ticket says was promised. A rejection "
        "is correct when the evidence shows a rule the shopper did not meet (minimum spend, unknown code, unsupported "
        "country). Also say whether the API output matches what the ticket describes (symptom_seen).\n"
        f"Storefront catalog: {json.dumps(shop)}\nTicket:\n{ticket['text']}\nEvidence:\n{saleor.brief(checks)[:6000]}\n"
        'Return ONLY JSON: {"verdict":"reproduced|could not reproduce","symptom_seen":true,"why":"one or two sentences"}.',
        meter,
        max_tokens=500,
    )


def _listing(functions):
    out, used = [], 0
    for i, f in reversed(
        list(enumerate(functions))
    ):  # newest reads first; the oldest are cut at the budget
        block = f"[f{i + 1}] {f['repo']} {f['path']} lines {f['first']}-{f['last']} {f['symbol']}\n{f['code']}"
        out.append(block[: max(0, CODE_BUDGET - used)])
        used += len(block)
        if used >= CODE_BUDGET:
            break
    return "\n\n".join(out)


def _add(functions, hits, limit):
    seen = {(f["repo"], f["path"], f["first"]) for f in functions}
    for hit in hits:
        if len(functions) >= limit or not hit.get("path") or not hit.get("lines"):
            continue
        f = githits.read(hit)
        if (f["repo"], f["path"], f["first"]) not in seen and f["code"]:
            seen.add((f["repo"], f["path"], f["first"]))
            functions.append(f)
    return functions


def trace(ticket, why, checks, meter, log):
    """GitHits Private search, then follow callers/callees. Returns the functions read."""
    asked = model.ask(
        "A support ticket reproduced against a Saleor checkout API. Write 2 or 3 short code-search queries "
        "(identifiers, function names, behaviour words) to find the source that computes the wrong result. "
        "Search covers the Saleor core API repo and the Saleor dashboard repo.\n"
        f"Ticket:\n{ticket['text']}\nWhat the API showed: {why}\n{saleor.brief(checks)[:2500]}\n"
        'Return ONLY JSON: {"queries":["...","..."]}.',
        meter,
        max_tokens=300,
    )
    functions = []
    for query in [str(q) for q in asked.get("queries") or [] if str(q).strip()][:3]:
        hits, lines = githits.search(query)
        log += lines
        functions = _add(functions, hits[:4], 6)
    for _ in range(rounds() - 1):
        if not functions:
            break
        more = model.ask(
            "You are tracing a reproduced Saleor bug to the line that computes the wrong value. Where a symptom shows up "
            "(an error enum, a validation message, a total field) is usually not where the wrong value is decided. "
            "Name up to 4 exact function names to read next: callees or callers that appear in, or are implied by, this "
            "code. Return an empty list only if one function already shows the faulty line.\n"
            f"Ticket:\n{ticket['text']}\nWhat the API showed: {why}\nCode read so far:\n{_listing(functions)}\n"
            'Return ONLY JSON: {"read":["function_name"]}.',
            meter,
            max_tokens=300,
        )
        names = [
            str(n).split("(")[0].split(".")[-1].strip()
            for n in more.get("read") or []
            if str(n).strip()
        ][:4]
        if not names:
            break
        for symbol_name in names:
            hits, lines = githits.symbol(symbol_name)
            log += lines
            functions = _add(functions, hits, MAX_FUNCTIONS)
    return functions


def pick_root(ticket, why, functions, meter):
    picked = model.ask(
        "Pick the one function whose code computes the wrong result. Follow the value back to its source: when a "
        "function rejects or returns a wrong total because an input it received (eligible lines, a price, a quantity) "
        "is already wrong, the root cause is the function that built that input, if it is listed. Within it, pick the "
        "condition, filter, or arithmetic that is wrong. Callers that only report the result, enums, screens, and tests "
        "are not the root cause. Lines must be inside that function's numbered lines, as tight as you can.\n"
        f"Ticket:\n{ticket['text']}\nVerdict: {why}\nFunctions:\n{_listing(functions)}\n"
        "Optionally cite up to 2 related places (the same faulty pattern elsewhere, or the caller that turns it into the "
        "error) with their function and lines.\n"
        "Set defect to false when the code that produced the result is a deliberate rule the shopper did not meet "
        "(a configured minimum spend, an unknown code, an unsupported country, real stock), not a bug.\n"
        'Return ONLY JSON: {"defect":true,"function":"f1","lines":[a,b],"why":"one or two sentences",'
        '"related":[{"function":"f2","lines":[a,b],"note":"short"}]}.',
        meter,
        max_tokens=600,
    )
    main = cite(
        functions, picked.get("function"), picked.get("lines"), str(picked.get("why") or "").strip()
    )
    if not main:
        return None
    related = [
        cite(functions, r.get("function"), r.get("lines"), str(r.get("note") or "").strip())
        for r in (picked.get("related") or [])[:2]
        if isinstance(r, dict)
    ]
    main["defect"] = picked.get("defect") is not False
    main["related"] = [
        r for r in related if r and (r["file"], r["lines"]) != (main["file"], main["lines"])
    ]
    return main


def cite(functions, ref, lines, why):
    """A citation is only kept if its lines are inside source that GitHits actually returned. The excerpt is copied
    from that source, never written by the model. A range outside the read function falls back to the whole function."""
    try:
        f = functions[int(str(ref or "").lstrip("f")) - 1]
    except (ValueError, IndexError):
        return None
    if not (
        isinstance(lines, list)
        and len(lines) == 2
        and all(isinstance(x, int) for x in lines)
        and f["first"] <= lines[0] <= lines[1] <= f["last"]
    ):
        lines = [f["first"], f["last"]]
    numbered = dict(
        line.split(": ", 1) if ": " in line else (line.rstrip(":"), "")
        for line in f["code"].splitlines()
    )
    excerpt = [
        f"{n}: {numbered[str(n)]}" for n in range(lines[0], lines[1] + 1) if str(n) in numbered
    ]
    return {
        "repo": f["repo"],
        "file": f["path"],
        "lines": lines,
        "symbol": f["symbol"],
        "target": f["target"],
        "why": why,
        "excerpt": excerpt,
        "code": f["code"],
    }


def source_check(
    ticket, why, checks, root, meter, first="a first judge called it correct behaviour"
):
    """Two readings disagree (defect vs rule). Read the code that produced the result and decide again."""
    again = model.ask(
        f"The API showed what the ticket describes, and {first}. Below is the code that "
        "produces the result. Is it driven by a merchant setting or a rule the shopper did not meet (a configured "
        "minimum, a code that does not exist, a shipping zone, real stock)? Then it is correct. Is it a hard-coded "
        "condition or arithmetic that no setting asks for and that contradicts what the store shows? Then it is a defect.\n"
        f"Ticket:\n{ticket['text']}\nFirst judge: {why}\nEvidence:\n{saleor.brief(checks)[:3000]}\n"
        f"Code ({root['file']} {root['symbol']}):\n{root['code'][:6000]}\n"
        'Return ONLY JSON: {"verdict":"reproduced|could not reproduce","why":"one or two sentences citing the code"}.',
        meter,
        max_tokens=400,
    )
    return again


def verify(ticket, on_stage=lambda stage, result: None):
    """Run the whole loop on one ticket {"id","text"}. on_stage(stage, result) lets Slack post as it goes."""
    started, meter, log = time.time(), model.Meter(), []
    shop = saleor.catalog()
    result = {
        "ticket": ticket.get("id"),
        "model": model.name(),
        "verdict": None,
        "why": "",
        "checks": [],
        "root_cause": None,
        "fix_repo": None,
        "githits": log,
        "times": {},
    }

    planned = plan(ticket, shop, meter)
    steps = [
        s
        for s in planned.get("steps") or []
        if isinstance(s, dict) and s.get("flow") in saleor.FLOWS
    ]
    if planned.get("verdict") == "not enough information" or not steps:
        result.update(
            verdict="not enough information",
            why=str(planned.get("why") or "the ticket names nothing to run"),
        )
    else:
        result["checks"] = checks = saleor.run_plan(steps, {row["slug"] for row in shop})
        answer = judge(ticket, shop, checks, meter)
        verdict = (
            answer.get("verdict") if answer.get("verdict") in VERDICTS else "not enough information"
        )
        result.update(verdict=verdict, why=str(answer.get("why") or "").strip())
        result["times"]["verdict_s"] = round(time.time() - started, 1)
        on_stage("verdict", result)
        symptom_but_ok = verdict == "could not reproduce" and answer.get("symptom_seen") is True
        if verdict == "reproduced" or symptom_but_ok:
            functions = trace(ticket, result["why"], checks, meter, log)
            root = pick_root(ticket, result["why"], functions, meter) if functions else None
            if (
                root and verdict == "reproduced" and not root["defect"]
            ):  # code reader saw a rule: a second read settles it
                again = source_check(
                    ticket,
                    result["why"],
                    checks,
                    root,
                    meter,
                    first="the judge called it a defect, but a code reader called the code a deliberate rule",
                )
                if again.get("verdict") == "could not reproduce":
                    result.update(
                        verdict="could not reproduce",
                        why=str(again.get("why") or root["why"]),
                        source_check="changed to could not reproduce",
                    )
                    on_stage("verdict", result)
                    root = None
                else:
                    result["source_check"] = "kept reproduced: " + str(again.get("why") or "")
            if (
                root and symptom_but_ok and not root["defect"]
            ):  # judge and code reader agree: a rule
                result["source_check"] = "kept: code reader also saw a rule"
                root = None
            if root and symptom_but_ok:
                again = source_check(ticket, result["why"], checks, root, meter)
                if (
                    again.get("verdict") == "reproduced"
                ):  # overturn only when the code reader also saw a defect
                    result.update(
                        verdict="reproduced",
                        why=str(again.get("why") or result["why"]),
                        source_check="changed to reproduced",
                    )
                    on_stage("verdict", result)
                else:
                    result["source_check"] = "kept: " + str(again.get("why") or "")
                    root = None
            if root and result["verdict"] == "reproduced":
                root.pop("code")
                root.pop("defect", None)
                for r in root["related"]:
                    r.pop("code")
                result["root_cause"], result["fix_repo"] = root, root["repo"]
    result["writeup"] = writeup(ticket, result, meter)
    result["times"]["total_s"] = round(time.time() - started, 1)
    result["usage"] = meter.as_dict()
    on_stage("done", result)
    return result


WRITEUP_SCHEMA = {
    "confidence": ("high", "medium", "low"),
    "summary": str,
    "found": list,
    "next_step": str,
}


def validate_writeup(raw):
    """Schema check for the model's write-up. Returns a clean dict or None. The verdict, checks, citations,
    and issue are never taken from here: code fills those from the evidence."""
    if not isinstance(raw, dict) or raw.get("confidence") not in WRITEUP_SCHEMA["confidence"]:
        return None
    if not isinstance(raw.get("summary"), str) or not raw["summary"].strip():
        return None
    found = []
    for item in raw.get("found") or []:
        if (
            isinstance(item, dict)
            and isinstance(item.get("observed"), str)
            and isinstance(item.get("expected"), str)
        ):
            found.append(
                {
                    "observed": item["observed"].strip()[:300],
                    "expected": item["expected"].strip()[:300],
                }
            )
    if not found:
        return None
    return {
        "confidence": raw["confidence"],
        "summary": raw["summary"].strip()[:300],
        "found": found[:4],
        "next_step": str(raw.get("next_step") or "").strip()[:300],
    }


def writeup(ticket, result, meter):
    """The only free text in the reply: a one-line summary, observed vs expected, and a next step."""
    rc = result.get("root_cause")
    prompt = (
        "Write the short parts of a QA reply. The verdict is fixed: "
        + str(result["verdict"])
        + ". "
        "summary: one sentence a support lead understands. found: 1 to 3 items of observed vs expected, using only "
        "numbers and codes that appear in the evidence. next_step: one sentence (who fixes what, or what support "
        "should tell the customer). confidence: high if a control isolates the cause, medium otherwise, low if checks failed.\n"
        f"Ticket:\n{ticket['text']}\nVerdict reason: {result['why']}\nEvidence:\n{saleor.brief(result['checks'])[:4000]}\n"
        + (
            f"Root cause: {rc['file']} lines {rc['lines'][0]}-{rc['lines'][1]} ({rc['symbol']}): {rc['why']}\n"
            if rc
            else ""
        )
        + 'Return ONLY JSON: {"confidence":"high|medium|low","summary":"...","found":[{"observed":"...","expected":"..."}],"next_step":"..."}.'
    )
    for _ in range(2):
        clean = validate_writeup(model.ask(prompt, meter, max_tokens=500))
        if clean:
            return clean
    return None
