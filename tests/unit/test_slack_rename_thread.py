from __future__ import annotations

import copy
from pathlib import Path

import pytest

from orchestra.slack_rename_thread import (
    BotIdentity,
    RenameThreadHandler,
    TitleError,
    prepare_title,
    replace_legacy_title,
    route_interaction_after_ack,
)

WORKSPACE = "TEXPECTED"
MATTEO = "U0CAE3R24TV"
ORCHESTRA = "U0CALB08KK4"
LIMEN = "U0CAF8A2C93"


class FakeSlack:
    def __init__(self, root: dict[str, object]) -> None:
        self.root = copy.deepcopy(root)
        self.calls: list[tuple[str, str, dict[str, object], bool]] = []
        self.fail_method: str | None = None
        self.events: list[str] | None = None
        self.channel_info: dict[str, object] | None = None

    def call(
        self,
        app: str,
        method: str,
        args: dict[str, object] | None,
        form: bool,
    ) -> dict[str, object]:
        payload = copy.deepcopy(args or {})
        self.calls.append((app, method, payload, form))
        if self.events is not None:
            self.events.append(method)
        if self.fail_method == method:
            return {"ok": False, "error": "synthetic_error"}
        if method == "conversations.info":
            channel = self.channel_info
            if channel is None and self.root.get("subtype") == "assistant_app_thread":
                channel = {
                    "id": "C1",
                    "is_im": True,
                    "is_org_shared": False,
                    "user": MATTEO,
                }
            if channel is None:
                channel = {"id": "C1", "is_ext_shared": False}
            return {"ok": True, "channel": copy.deepcopy(channel)}
        if method == "conversations.replies":
            return {"ok": True, "messages": [copy.deepcopy(self.root)]}
        if method == "views.open":
            return {"ok": True, "view": {"id": "V1"}}
        if method == "chat.update":
            self.root["text"] = payload["text"]
        if method == "assistant.threads.setTitle":
            assistant = self.root.setdefault("assistant_app_thread", {})
            assert isinstance(assistant, dict)
            assistant["title"] = payload["title"]
        return {"ok": True}


def root_message(**overrides: object) -> dict[str, object]:
    return {
        "type": "message",
        "user": ORCHESTRA,
        "ts": "100.000001",
        "text": "*Titolo iniziale*\nCorpo\nbyte per byte",
        "blocks": [{"type": "section", "block_id": "opaque"}],
        "attachments": [{"fallback": "opaque"}],
        **overrides,
    }


def shortcut_payload(**overrides: object) -> dict[str, object]:
    return {
        "type": "message_action",
        "callback_id": "orchestra_rename_thread_v1",
        "trigger_id": "trigger-1",
        "team": {"id": WORKSPACE},
        "user": {"id": MATTEO, "team_id": WORKSPACE},
        "channel": {"id": "C1"},
        "message": {
            "ts": "100.000001",
            "user": ORCHESTRA,
            "text": "*Titolo iniziale*\nCorpo\nbyte per byte",
        },
        **overrides,
    }


def submission(metadata: str, title: str, **overrides: object) -> dict[str, object]:
    return {
        "type": "view_submission",
        "team": {"id": WORKSPACE},
        "user": {"id": MATTEO, "team_id": WORKSPACE},
        "view": {
            "id": "V1",
            "callback_id": "orchestra_rename_thread_modal_v1",
            "private_metadata": metadata,
            "state": {
                "values": {
                    "title": {"value": {"type": "plain_text_input", "value": title}}
                }
            },
        },
        **overrides,
    }


def handler(
    fake: FakeSlack,
    audit: list[str] | None = None,
    now: list[float] | None = None,
) -> RenameThreadHandler:
    clock = now or [100.0]
    return RenameThreadHandler(
        api_call=fake.call,
        expected_workspace=WORKSPACE,
        identities=(
            BotIdentity(app="notify", user_id=ORCHESTRA),
            BotIdentity(app="limen", user_id=LIMEN, assistant=True),
        ),
        audit=(audit if audit is not None else []).append,
        now=lambda: clock[0],
        nonce=lambda: "nonce-1",
    )


def opened_metadata(
    fake: FakeSlack,
    service: RenameThreadHandler,
    payload: dict[str, object] | None = None,
) -> str:
    assert service.handle(payload or shortcut_payload())
    view_call = next(call for call in fake.calls if call[1] == "views.open")
    view = view_call[2]["view"]
    assert isinstance(view, dict)
    metadata = view["private_metadata"]
    assert isinstance(metadata, str)
    return metadata


def methods(fake: FakeSlack) -> list[str]:
    return [method for _, method, _, _ in fake.calls]


def test_title_validation_and_exact_legacy_replacement() -> None:
    title = prepare_title("  Piano & rischi  ")
    assert title.plain == "Piano & rischi"
    assert title.mrkdwn == "Piano &amp; rischi"
    assert replace_legacy_title("*Prima*\r\nresto\n", title.mrkdwn) == (
        "*Piano &amp; rischi*\r\nresto\n"
    )
    with pytest.raises(TitleError):
        prepare_title("riga\nnuova")
    with pytest.raises(TitleError):
        prepare_title("*formattato*")
    with pytest.raises(TitleError):
        prepare_title("x" * 81)
    with pytest.raises(TitleError):
        replace_legacy_title("Titolo senza grassetto\ncorpo", "Nuovo")


def test_legacy_initial_value_is_bounded_and_decodes_only_slack_entities() -> None:
    text = f"*A&amp;&NewLine;{'x' * 90}*\nCorpo invariato"
    fake = FakeSlack(root_message(text=text))
    service = handler(fake)
    opened_metadata(
        fake,
        service,
        shortcut_payload(message={"ts": "100.000001", "user": ORCHESTRA, "text": text}),
    )
    view_call = next(call for call in fake.calls if call[1] == "views.open")
    view = view_call[2]["view"]
    assert isinstance(view, dict)
    blocks = view["blocks"]
    assert isinstance(blocks, list)
    element = blocks[0]["element"]
    assert isinstance(element, dict)
    initial = element["initial_value"]
    assert isinstance(initial, str)
    assert len(initial) == 80
    assert "&NewLine;" in initial
    assert "\n" not in initial


def test_end_to_end_ack_precedes_calls_and_preserves_body_blocks_attachments() -> None:
    fake = FakeSlack(root_message())
    service = handler(fake)
    events: list[str] = []
    fake.events = events

    events.append("ack")
    route_interaction_after_ack(shortcut_payload(), lambda: service, pytest.fail)
    assert events[0:4] == [
        "ack",
        "views.open",
        "conversations.info",
        "conversations.replies",
    ]
    view_call = next(call for call in fake.calls if call[1] == "views.open")
    view = view_call[2]["view"]
    assert isinstance(view, dict)
    metadata = view["private_metadata"]
    assert isinstance(metadata, str)

    original_blocks = copy.deepcopy(fake.root["blocks"])
    original_attachments = copy.deepcopy(fake.root["attachments"])
    assert service.handle(submission(metadata, "Titolo nuovo"))

    update = next(call for call in fake.calls if call[1] == "chat.update")
    assert update == (
        "notify",
        "chat.update",
        {
            "channel": "C1",
            "ts": "100.000001",
            "text": "*Titolo nuovo*\nCorpo\nbyte per byte",
            "blocks": original_blocks,
            "attachments": original_attachments,
        },
        False,
    )
    assert methods(fake).count("conversations.replies") == 2
    assert methods(fake).count("conversations.info") == 2
    assert methods(fake)[-1] == "chat.postEphemeral"


def test_unrelated_interaction_routes_to_fallback_without_loading_config() -> None:
    events = ["ack"]

    def forbidden_factory() -> RenameThreadHandler:
        events.append("factory")
        raise AssertionError("handler configuration must stay lazy")

    payload = {"type": "block_actions", "actions": []}
    route_interaction_after_ack(
        payload, forbidden_factory, lambda value: events.append("fallback")
    )
    assert events == ["ack", "fallback"]


def test_shortcut_accepts_missing_optional_user_team_id() -> None:
    fake = FakeSlack(root_message())
    service = handler(fake)
    payload = shortcut_payload(user={"id": MATTEO})
    assert service.handle(payload)
    assert methods(fake)[0] == "views.open"


def test_rollout_patch_prewarms_notify_token_before_socket_connect() -> None:
    patch = (
        Path(__file__).resolve().parents[2]
        / "deploy/adapters/sentinella-slack-rename-thread-listener.patch"
    ).read_text()
    create = patch.index(" def create_client()")
    warm = patch.index('+    token("notify")', create)
    connect = patch.index("     client = SocketModeClient", warm)
    assert create < warm < connect


def test_assistant_thread_uses_owner_app_without_chat_update_fallback() -> None:
    fake = FakeSlack(
        root_message(
            user=LIMEN,
            subtype="assistant_app_thread",
            text="assistant fallback",
            assistant_app_thread={"title": "Prima"},
        )
    )
    service = handler(fake)
    assistant_message = {
        "ts": "100.000001",
        "user": LIMEN,
        "subtype": "assistant_app_thread",
        "text": "assistant fallback",
        "assistant_app_thread": {"title": "Prima"},
    }
    assert service.handle(shortcut_payload(message=assistant_message))
    view_call = next(call for call in fake.calls if call[1] == "views.open")
    view = view_call[2]["view"]
    assert isinstance(view, dict)
    metadata = view["private_metadata"]
    assert isinstance(metadata, str)
    assert service.handle(submission(metadata, "Titolo agente"))
    title_call = next(
        call for call in fake.calls if call[1] == "assistant.threads.setTitle"
    )
    assert title_call == (
        "limen",
        "assistant.threads.setTitle",
        {"channel_id": "C1", "thread_ts": "100.000001", "title": "Titolo agente"},
        False,
    )
    assert "chat.update" not in methods(fake)
    reads = [call for call in fake.calls if call[1] == "conversations.replies"]
    assert all(call[0] == "limen" for call in reads)


def test_assistant_permission_error_has_no_chat_update_fallback() -> None:
    fake = FakeSlack(
        root_message(
            user=LIMEN,
            subtype="assistant_app_thread",
            assistant_app_thread={"title": "Prima"},
        )
    )
    service = handler(fake)
    assistant_message = {
        "ts": "100.000001",
        "user": LIMEN,
        "subtype": "assistant_app_thread",
        "assistant_app_thread": {"title": "Prima"},
    }
    assert service.handle(shortcut_payload(message=assistant_message))
    view_call = next(call for call in fake.calls if call[1] == "views.open")
    view = view_call[2]["view"]
    assert isinstance(view, dict)
    metadata = view["private_metadata"]
    assert isinstance(metadata, str)
    fake.fail_method = "assistant.threads.setTitle"
    assert service.handle(submission(metadata, "Titolo agente"))
    assert methods(fake).count("assistant.threads.setTitle") == 1
    assert "chat.update" not in methods(fake)


@pytest.mark.parametrize(
    ("payload", "root", "expected"),
    [
        (
            shortcut_payload(user={"id": "UOTHER", "team_id": WORKSPACE}),
            root_message(),
            "unauthorized_actor",
        ),
        (
            shortcut_payload(
                message={
                    "ts": "100.000001",
                    "user": "UUNKNOWN",
                    "text": "*Titolo*\nCorpo",
                }
            ),
            root_message(user="UUNKNOWN"),
            "unknown_author",
        ),
        (
            shortcut_payload(
                message={
                    "ts": "101.000001",
                    "thread_ts": "100.000001",
                    "user": ORCHESTRA,
                    "text": "*Titolo*\nCorpo",
                }
            ),
            root_message(),
            "not_root",
        ),
        (
            shortcut_payload(team={"id": "TOTHER"}),
            root_message(),
            "wrong_workspace",
        ),
    ],
)
def test_opening_rejects_unauthorized_unknown_reply_and_workspace(
    payload: dict[str, object], root: dict[str, object], expected: str
) -> None:
    fake = FakeSlack(root)
    audit: list[str] = []
    service = handler(fake, audit)
    assert service.handle(payload)
    assert "views.open" not in methods(fake)
    assert any(f"outcome={expected}" in row for row in audit)


def test_legacy_root_without_bold_title_has_explicit_non_destructive_outcome() -> None:
    fake = FakeSlack(root_message(text="Corpo legacy senza titolo"))
    audit: list[str] = []
    service = handler(fake, audit)
    assert service.handle(
        shortcut_payload(
            message={
                "ts": "100.000001",
                "user": ORCHESTRA,
                "text": "Corpo legacy senza titolo",
            }
        )
    )
    assert "views.open" not in methods(fake)
    assert "chat.update" not in methods(fake)
    assert "chat.postEphemeral" in methods(fake)
    assert any("outcome=unsupported_legacy" in row for row in audit)


@pytest.mark.parametrize(
    "channel_info",
    [
        {"id": "C1", "is_ext_shared": True},
        {"id": "C1"},
    ],
)
def test_external_or_unattested_channel_fails_closed(
    channel_info: dict[str, object],
) -> None:
    fake = FakeSlack(root_message())
    fake.channel_info = channel_info
    audit: list[str] = []
    service = handler(fake, audit)
    assert service.handle(shortcut_payload())
    assert "conversations.replies" not in methods(fake)
    assert methods(fake)[0] == "views.open"
    assert any("outcome=external_context" in row for row in audit)


def test_channel_externality_is_rechecked_before_write() -> None:
    fake = FakeSlack(root_message())
    audit: list[str] = []
    service = handler(fake, audit)
    metadata = opened_metadata(fake, service)
    fake.channel_info = {"id": "C1", "is_ext_shared": True}
    assert service.handle(submission(metadata, "Non applicare"))
    assert "chat.update" not in methods(fake)
    assert any("outcome=external_context" in row for row in audit)


def test_submit_revalidates_actor_workspace_provenance_and_opening_snapshot() -> None:
    fake = FakeSlack(root_message())
    audit: list[str] = []
    service = handler(fake, audit)
    metadata = opened_metadata(fake, service)
    fake.root["text"] = "*Titolo concorrente*\nCorpo"
    assert service.handle(submission(metadata, "Non applicare"))
    assert "chat.update" not in methods(fake)
    assert any("outcome=concurrent_update" in row for row in audit)

    fake2 = FakeSlack(root_message())
    service2 = handler(fake2, audit)
    metadata2 = opened_metadata(fake2, service2)
    fake2.root["user"] = "UUNKNOWN"
    assert service2.handle(submission(metadata2, "Non applicare"))
    assert "chat.update" not in methods(fake2)
    assert any("outcome=provenance_changed" in row for row in audit)


def test_slack_error_and_duplicate_submit_never_double_write_or_log_title() -> None:
    fake = FakeSlack(root_message())
    audit: list[str] = []
    service = handler(fake, audit)
    metadata = opened_metadata(fake, service)
    fake.fail_method = "chat.update"
    payload = submission(metadata, "Segreto da non loggare")
    assert service.handle(payload)
    assert service.handle(payload)
    assert methods(fake).count("chat.update") == 1
    assert any("outcome=slack_error" in row for row in audit)
    assert any("outcome=duplicate_submit" in row for row in audit)
    assert all("Segreto" not in row for row in audit)
    assert all("token" not in row.lower() for row in audit)


def test_expired_modal_and_wrong_submit_actor_do_not_write() -> None:
    fake = FakeSlack(root_message())
    clock = [100.0]
    audit: list[str] = []
    service = handler(fake, audit, clock)
    metadata = opened_metadata(fake, service)
    clock[0] = 1000.0
    assert service.handle(submission(metadata, "Scaduto"))
    assert "chat.update" not in methods(fake)
    assert any("outcome=expired_modal" in row for row in audit)

    fake2 = FakeSlack(root_message())
    service2 = handler(fake2, audit)
    metadata2 = opened_metadata(fake2, service2)
    payload = submission(metadata2, "Negato", user={"id": "UOTHER"})
    assert service2.handle(payload)
    assert "chat.update" not in methods(fake2)
    assert any("outcome=unauthorized_actor" in row for row in audit)
