"""Synthetic examples for the Notify receipt decisions embedded in the proposal."""

import pytest

from orchestra.slack_receipt import (
    notify_delivered_role,
    notify_matched_timestamp,
    notify_recovered_role,
)

SOURCE = "1800000001.000002"
REPLY = "1800000003.000004"
THREAD = "1800000000.000001"
CHANNEL = "CFIXTURE001"
ORIGINAL_ROLE = "pm-fixture-original"
REPLAY_ROLE = "pm-fixture-replay"


def test_recovery_requires_a_persisted_id_to_keep_the_role():
    assert notify_recovered_role(
        {"client_msg_id": "id", "actor_role": ORIGINAL_ROLE}
    ) == {"actor_role": ORIGINAL_ROLE}
    assert notify_recovered_role({"actor_role": ORIGINAL_ROLE}) == {"actor_role": None}
    assert notify_recovered_role({"client_msg_id": "id"}) == {"actor_role": None}


def test_only_a_new_post_uses_the_current_role():
    assert notify_delivered_role({}, None, REPLY, ORIGINAL_ROLE) == {
        "actor_role": ORIGINAL_ROLE
    }
    receipt = {"ts": REPLY, "actor_role": ORIGINAL_ROLE}
    assert notify_delivered_role(receipt, REPLY, REPLY, REPLAY_ROLE) == {
        "actor_role": ORIGINAL_ROLE
    }
    assert notify_delivered_role({"ts": REPLY}, REPLY, REPLY, REPLAY_ROLE) == {}
    assert notify_delivered_role(receipt, REPLY, SOURCE, REPLAY_ROLE) == {
        "actor_role": None
    }
    assert notify_delivered_role({}, REPLY, REPLY, REPLAY_ROLE) == {"actor_role": None}


def test_correlated_readback_retains_the_exact_timestamp():
    message = {"ts": REPLY, "thread_ts": THREAD, "actor_role": REPLAY_ROLE}
    assert notify_matched_timestamp(message, CHANNEL, THREAD, SOURCE, None) == REPLY
    assert notify_matched_timestamp(message, CHANNEL, THREAD, SOURCE, REPLY) == REPLY


def test_history_readback_accepts_a_thread_parent_but_not_its_children():
    assert notify_matched_timestamp({"ts": REPLY}, CHANNEL, None, SOURCE, None) == REPLY
    parent = {"ts": REPLY, "thread_ts": REPLY}
    assert notify_matched_timestamp(parent, CHANNEL, None, SOURCE, None) == REPLY
    with pytest.raises(RuntimeError, match="receipt correlation"):
        notify_matched_timestamp(
            {**parent, "thread_ts": THREAD}, CHANNEL, None, SOURCE, None
        )


@pytest.mark.parametrize(
    ("change", "already_found"),
    [
        ({"channel": "CFIXTURE002"}, None),
        ({"thread_ts": SOURCE}, None),
        ({"ts": SOURCE}, None),
        ({"ts": "not a Slack timestamp"}, None),
        ({"ts": "1800000004.000004"}, REPLY),
    ],
)
def test_conflicting_readback_cannot_settle_a_receipt(change, already_found):
    message = {"ts": REPLY, "thread_ts": THREAD, "channel": CHANNEL} | change
    with pytest.raises(RuntimeError, match="receipt correlation"):
        notify_matched_timestamp(message, CHANNEL, THREAD, SOURCE, already_found)
