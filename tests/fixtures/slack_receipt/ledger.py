"""Synthetic exporter preimage with an in-memory receipt store and fake transport."""

import re
from contextlib import nullcontext
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5


class ReplyLedger:
    def __init__(self, state):
        self.state = state

    def reconcile(self, app, payload, receipt, key, send, *, on_match=None):
        client_id = receipt.get("client_msg_id") or str(
            uuid5(NAMESPACE_URL, "orchestra-reply:" + key)
        )
        thread = receipt.get("thread_ts", payload.get("thread_ts"))
        bot = receipt.get("governed")
        metadata = {"synthetic_attempt": client_id} if app == "cmo" and bot else None
        method = "conversations.replies" if thread else "conversations.history"
        params = {"channel": payload["channel"]}
        cursors = set()
        found = None
        while True:
            result = send(method, params)
            messages = result.get("messages", [])
            if bot and not isinstance(messages, list):
                raise RuntimeError("expected list")
            for message in messages:
                echoed = message.get("client_msg_id")
                if echoed != client_id and not (
                    echoed is None and metadata and message.get("metadata") == metadata
                ):
                    continue
                ts = message.get("ts")
                if not bot:
                    if ts:
                        if on_match:
                            on_match(message)
                        return ts
                    continue
                if (
                    message.get("bot_id") != bot
                    or message.get("thread_ts") != thread
                    or message.get("channel") != payload["channel"]
                    or message.get("text") != payload["text"]
                    or Decimal(ts) <= Decimal(key.rsplit(":", 1)[1])
                    or (found is not None and found != ts)
                ):
                    raise RuntimeError("synthetic CMO conflict")
                if app != "cmo":
                    return ts
                found = ts
            cursor = result.get("next_cursor")
            if not cursor:
                if result.get("has_more"):
                    raise RuntimeError("incomplete page")
                return found
            if cursor in cursors:
                raise RuntimeError("cursor repeated")
            cursors.add(cursor)
            params["cursor"] = cursor

    def publish(self, app, args, send, *, actor_role=None):
        payload = {"channel": args["channel"], "text": args["text"]}
        source = args["source"]
        if not re.fullmatch(r"[0-9]+\.[0-9]+", source):
            raise ValueError("invalid synthetic source")
        key = f"{app}:{payload['channel']}:{source}"
        digest = payload["text"]
        with nullcontext(self.state) as state:
            receipt = state.get(key, {})
            if receipt.get("pending"):
                try:
                    recovered = self.reconcile(app, payload, receipt, key, send)
                except RuntimeError:
                    return {"ok": False, "error": "reply_reconciliation_failed"}
                receipt = (
                    {
                        "ts": recovered,
                        "digest": receipt.get("digest"),
                    }
                    if recovered
                    else {}
                )
                state[key] = receipt
            previous = args.get("replacement") or receipt.get("ts")
            if previous == receipt.get("ts") and digest == receipt.get("digest"):
                return {"ok": True, "ts": previous, "deduplicated": True}
            if receipt.get("ts") and "replacement" not in args:
                return {"ok": False, "error": "second_reply_blocked"}
            if previous:
                result = send("chat.update", {**payload, "ts": previous})
            else:
                payload["client_msg_id"] = str(
                    uuid5(NAMESPACE_URL, "orchestra-reply:" + key)
                )
                state[key] = {
                    "pending": True,
                    "client_msg_id": payload["client_msg_id"],
                    "digest": digest,
                }
                result = send("chat.postMessage", payload)
            if result.get("ok"):
                delivered_ts = result.get("ts") or previous
                if not delivered_ts:
                    return {"ok": False, "error": "reply_delivery_unknown"}
                state[key] = {
                    "ts": delivered_ts,
                    "actor_role": actor_role or receipt.get("actor_role"),
                    "digest": digest,
                }
            return result
