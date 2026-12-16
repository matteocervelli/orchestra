"""Portable receipt decisions used by the hash-bound Notify ledger proposal."""

import re
from decimal import Decimal


def notify_matched_timestamp(
    message: dict[str, object],
    channel: str,
    thread: str | None,
    source: str,
    already_found: str | None,
) -> str:
    """Check the scope of a message whose client ID already matches."""
    delivery = message.get("ts")
    observed_thread = message.get("thread_ts")
    if thread is None and observed_thread == delivery:
        observed_thread = None
    if (
        not isinstance(delivery, str)
        or not re.fullmatch(r"[0-9]{10}\.[0-9]{6}", delivery)
        or message.get("channel", channel) != channel
        or observed_thread != thread
        or Decimal(delivery) <= Decimal(source)
        or (already_found is not None and delivery != already_found)
    ):
        raise RuntimeError("Notify receipt correlation conflict")
    return delivery


def notify_recovered_role(receipt: dict[str, object]) -> dict[str, object]:
    """Recover attribution only with the correlation ID saved at publication."""
    saved_id = receipt.get("client_msg_id")
    role = receipt.get("actor_role") if isinstance(saved_id, str) and saved_id else None
    return {"actor_role": role}


def notify_delivered_role(
    receipt: dict[str, object],
    previous: str | None,
    delivered: str,
    actor_role: str | None,
) -> dict[str, object]:
    """Attribute a first post, or preserve a receipt's attribution on its own edit."""
    if previous is None:
        return {"actor_role": actor_role}
    if previous != delivered or previous != receipt.get("ts"):
        return {"actor_role": None}
    if "actor_role" not in receipt:
        return {}
    return {"actor_role": receipt["actor_role"]}
