"""One model call with retries. Swap the model with one env var: QA_MODEL."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from githits_agents import llm  # OpenRouter client shipped next to this package

DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash"


def _use_dedicated_key():
    """If QA_VERIFIER_OPENROUTER_API_KEY is set, this process uses that value.
    The value is never printed and is never read from a file."""
    key = os.environ.get("QA_VERIFIER_OPENROUTER_API_KEY", "").strip()
    if key:
        os.environ["OPENROUTER_API_KEY"] = key


_use_dedicated_key()
ATTEMPTS = 5


def name():
    return os.environ.get("QA_MODEL") or DEFAULT_MODEL


class Meter:
    """Adds up tokens, cost, and calls for one ticket."""

    def __init__(self):
        self.input = self.cached = self.output = self.calls = self.errors = 0
        self.cost = 0.0

    def add(self, usage):
        details = usage.get("prompt_tokens_details") or {}
        self.input += usage.get("prompt_tokens") or 0
        self.cached += details.get("cached_tokens") or 0
        self.output += usage.get("completion_tokens") or 0
        self.cost += float(usage.get("cost") or 0)
        self.calls += 1

    def as_dict(self):
        return {
            "total": self.input + self.output,
            "input": self.input,
            "cached": self.cached,
            "output": self.output,
            "cost_usd": round(self.cost, 6),
            "calls": self.calls,
            "errors": self.errors,
        }


def ask(prompt, meter, max_tokens=700):
    """Send one prompt, return the first JSON object in the reply ({} if none after retries)."""
    for attempt in range(ATTEMPTS):
        reply = llm.chat(
            name(), [{"role": "user", "content": prompt}], max_tokens=max_tokens, temperature=0
        )
        meter.add(reply.get("usage") or {})
        parsed = llm.first_json(reply.get("text") or "")
        if isinstance(parsed, dict):
            return parsed
        if reply.get("error"):  # provider error or timeout: back off and retry
            meter.errors += 1
            sys.stderr.write(f"model error ({name()}): {str(reply['error'])[:160]}\n")
        time.sleep(2**attempt)
    return {}


def dumps(value, limit):
    return json.dumps(value)[:limit]
