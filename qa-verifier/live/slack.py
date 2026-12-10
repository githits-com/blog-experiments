"""Slack adapter: Web API calls plus Socket Mode for instant pickup.

Credentials and ids come from the environment and are never printed:
  QA_SLACK_BOT_TOKEN   chat.postMessage, conversations.join, conversations.history
  QA_SLACK_APP_TOKEN   apps.connections.open for Socket Mode
  QA_SLACK_CHANNEL     support channel id
  QA_DESK_BOT_ID       bot id that posts Support Desk tickets
Socket Mode needs the websocket-client package.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

CHANNEL = os.environ.get("QA_SLACK_CHANNEL", "CHANNEL_EXAMPLE")
DESK_BOT = os.environ.get("QA_DESK_BOT_ID", "BOT_DESK_EXAMPLE")


def read_token(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Set {name}")
    return value


def call(method, token, **params):
    """One Web API call. Retries on HTTP 429 and error ratelimited. Raises on ok=false."""
    data = urllib.parse.urlencode(
        {k: v if isinstance(v, str) else json.dumps(v) for k, v in params.items()}
    ).encode()
    for attempt in range(4):
        request = urllib.request.Request(
            f"https://slack.com/api/{method}",
            data=data,
            method="POST",
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = json.load(response)
        except urllib.error.HTTPError as err:
            if err.code == 429:
                time.sleep(int(err.headers.get("Retry-After", "2")))
                continue
            raise
        if body.get("ok"):
            return body
        if body.get("error") == "ratelimited":
            time.sleep(2 + attempt)
            continue
        raise RuntimeError(f"slack {method}: {body.get('error')}")
    raise RuntimeError(f"slack {method}: too many requests")


class Slack:
    def __init__(self):
        self.bot = read_token("QA_SLACK_BOT_TOKEN")
        self.me = call(
            "auth.test", self.bot
        )  # user_id and bot_id of this app, to ignore our own messages

    def join(self, channel=CHANNEL):
        return call("conversations.join", self.bot, channel=channel)

    def reply(self, thread_ts, text, channel=CHANNEL):
        return call(
            "chat.postMessage",
            self.bot,
            channel=channel,
            thread_ts=thread_ts,
            text=text,
            unfurl_links="false",
        )["ts"]

    def history(self, channel=CHANNEL, oldest=None, limit=50):
        params = {"channel": channel, "limit": str(limit)}
        if oldest:
            params["oldest"] = oldest
        return call("conversations.history", self.bot, **params)["messages"]

    def replies(self, ts, channel=CHANNEL):
        return call("conversations.replies", self.bot, channel=channel, ts=ts)["messages"]


def is_new_ticket(event, me):
    """A new top-level Support Desk post in our channel. Not ours, not a thread reply, not an edit."""
    return (
        event.get("type") == "message"
        and event.get("channel", CHANNEL) == CHANNEL
        and event.get("bot_id") == DESK_BOT
        and event.get("bot_id") != me.get("bot_id")
        and event.get("user") != me.get("user_id")
        and not event.get("thread_ts")
        and event.get("subtype") in (None, "bot_message")
    )


def ticket_from(event):
    """Support Desk posts carry the label in the context block and the customer text in a section."""
    label, text = None, event.get("text") or ""
    for block in event.get("blocks") or []:
        if block.get("type") == "section" and block.get("text"):
            text = block["text"].get("text") or text
        if block.get("type") == "context":
            for element in block.get("elements") or []:
                label = (element.get("text") or "").split(" ")[0] or label
    return {
        "id": label or event.get("ts"),
        "text": text,
        "ts": event["ts"],
        "channel": event.get("channel", CHANNEL),
    }


def listen(on_ticket, slack):
    """Socket Mode: open a websocket, ack every envelope at once, hand new tickets to on_ticket(ticket)."""
    import websocket  # pip install websocket-client

    app = read_token("QA_SLACK_APP_TOKEN")
    while True:
        url = call("apps.connections.open", app)["url"]
        ws = websocket.create_connection(url, timeout=600)
        try:
            while True:
                envelope = json.loads(ws.recv() or "{}")
                if envelope.get("envelope_id"):
                    ws.send(
                        json.dumps({"envelope_id": envelope["envelope_id"]})
                    )  # ack first, then work
                if envelope.get("type") == "disconnect":
                    break
                event = (envelope.get("payload") or {}).get("event") or {}
                if envelope.get("type") == "events_api" and is_new_ticket(event, slack.me):
                    on_ticket(ticket_from(event))
        except (websocket.WebSocketException, OSError):
            time.sleep(2)
        finally:
            ws.close()
