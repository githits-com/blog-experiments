"""OpenAI-compatible chat client. Stdlib only.

Environment:
  OPENROUTER_API_KEY or OPENAI_API_KEY     required to call a model
  OPENAI_BASE_URL or LLM_BASE_URL           default https://openrouter.ai/api/v1
  MODEL or SMALL_MODEL                      default deepseek/deepseek-v4.1-flash
  FRONTIER_MODEL                            default openai/gpt-6.1-sol
  LLM_EXTRA_JSON                            optional JSON object merged into the request

On OpenRouter, reasoning is turned off for the cheap models that were measured
that way, and set to low effort for the frontier model. Other endpoints receive
a plain chat-completions body.
"""

import json
import os
import re
import time
import urllib.error
import urllib.request

DEFAULT_BASE = "https://openrouter.ai/api/v1"
DEFAULT_SMALL = "deepseek/deepseek-v4.1-flash"
DEFAULT_FRONTIER = "openai/gpt-6.1-sol"

# OpenRouter-only request fields used in the measurements.
_OPENROUTER_EXTRA = {
    "deepseek/deepseek-v4.1-flash": {"reasoning": {"enabled": False}},
    "moonshotai/kimi-k2.6": {"reasoning": {"enabled": False}},
    "openai/gpt-oss-120b": {"reasoning": {"effort": "low"}},
    "qwen/qwen3.5-122b-a10b": {"reasoning": {"effort": "low"}},
    "qwen/qwen3.8-27b": {"reasoning": {"enabled": False}},
    "openai/gpt-6.1-sol": {"reasoning": {"effort": "low"}},
}


def base_url():
    return (
        os.environ.get("OPENAI_BASE_URL") or os.environ.get("LLM_BASE_URL") or DEFAULT_BASE
    ).rstrip("/")


def api_key():
    key = os.environ.get("OPENROUTER_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("Set OPENROUTER_API_KEY (or OPENAI_API_KEY)")
    return key


def small_model():
    return os.environ.get("MODEL") or os.environ.get("SMALL_MODEL") or DEFAULT_SMALL


def frontier_model():
    return os.environ.get("FRONTIER_MODEL") or DEFAULT_FRONTIER


def _strip_think(text):
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL).strip()


def chat(model, messages, max_tokens=4000, temperature=0, timeout=300):
    """Return {text, cost, s, in, out, error?}. text has thinking tags removed."""
    url = base_url() + "/chat/completions"
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if "openrouter.ai" in url:
        body["usage"] = {"include": True}
        body.update(_OPENROUTER_EXTRA.get(model, {}))
    extra = os.environ.get("LLM_EXTRA_JSON")
    if extra:
        body.update(json.loads(extra))
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + api_key(), "Content-Type": "application/json"},
    )
    started = time.time()
    try:
        payload = json.loads(urllib.request.urlopen(req, timeout=timeout).read())
        text = payload["choices"][0]["message"].get("content") or ""
        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        return {
            "text": _strip_think(text),
            "cost": usage.get("cost") or 0,
            "s": round(time.time() - started, 2),
            "in": usage.get("prompt_tokens") or 0,
            "out": usage.get("completion_tokens") or 0,
            "usage": usage,
        }
    except Exception as err:  # noqa: BLE001  # a failed call returns an error dict
        return {
            "text": "",
            "cost": 0,
            "s": round(time.time() - started, 2),
            "in": 0,
            "out": 0,
            "usage": {},
            "error": str(err),
        }


def first_json(text):
    """Parse the first JSON object or array in a model reply. None if there is none."""
    cleaned = _strip_think(text)
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.MULTILINE).strip()
    if not cleaned:
        return None
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        return _json_slice(cleaned)


def _json_slice(cleaned):
    """First {...} or [...] value in cleaned, or None."""
    start = min((i for i in (cleaned.find("{"), cleaned.find("[")) if i >= 0), default=-1)
    if start < 0:
        return None
    opener = cleaned[start]
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_str = False
    esc = False
    for index in range(start, len(cleaned)):
        ch = cleaned[index]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(cleaned[start : index + 1])
                except json.JSONDecodeError:
                    return None
    return None
