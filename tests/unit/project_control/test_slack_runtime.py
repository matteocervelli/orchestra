"""Exercise copied-shape ingress, sweep, poll and ledger on synthetic objects."""

from __future__ import annotations

import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_slack_bridge import BINDING, EVENT, OUTPUT, Ports

from orchestra.project_control.slack_bridge import BridgeError, Delivery, Reply
from orchestra.project_control.slack_runtime import (
    install,
    ledger_publisher,
    load_config,
)


def config_text(*, enabled=True):
    return f"""
enabled = {str(enabled).lower()}
project = "ratio"
channel = "{BINDING.channel}"
thread_ts = "{BINDING.thread_ts}"
user = "{BINDING.user}"
command_revision = "{BINDING.command_revision}"
config_sha256 = "{BINDING.config_sha256}"
executable = "/opt/example/bin/controllo"
collector_config = "/etc/example/ratio.toml"
"""


def test_missing_and_disabled_config_never_connect(tmp_path: Path) -> None:
    path = tmp_path / "project-control-binding.toml"
    assert load_config(path) is None
    path.write_text("enabled = false\n")
    assert load_config(path) is None
    path.write_text('project = "ratio"\n')
    assert load_config(path) is None


@pytest.mark.parametrize(
    "replacement",
    [
        ("enabled = true", 'enabled = "true"'),
        ('project = "ratio"', 'project = "other"'),
        ('executable = "/opt/example/bin/controllo"', 'executable = "controllo"'),
        ('collector_config = "/etc/example/ratio.toml"', 'collector_config = ""'),
        ("config_sha256 =", "new_key = true\nconfig_sha256 ="),
    ],
)
def test_invalid_enabled_config_rejected(tmp_path: Path, replacement) -> None:
    path = tmp_path / "project-control-binding.toml"
    path.write_text(config_text().replace(*replacement))
    with pytest.raises(ValueError, match="project control binding"):
        load_config(path)


def test_config_exposes_only_server_binding_and_command(tmp_path: Path) -> None:
    path = tmp_path / "project-control-binding.toml"
    path.write_text(config_text())
    config = load_config(path)
    assert config is not None and config.binding == BINDING
    assert config.executable == Path("/opt/example/bin/controllo")
    assert config.collector_config == Path("/etc/example/ratio.toml")


class Caller:
    def __init__(self):
        self.acks = []
        self.legacy_live = []
        self.legacy_sweep = []
        self.marks = []
        self.other_processing = []
        self.polls = 0
        self.listener = SimpleNamespace(
            process_message=self.process_message,
            poll_dm=self.poll_dm,
        )
        self.queue = SimpleNamespace(sweep_row=self.sweep_row)

    def process_message(self, event, call):
        self.other_processing.append(event)
        return event["text"] == "voice command"

    def handle(self, request_type, envelope_id, event):
        self.acks.append(envelope_id)
        if request_type != "events_api":
            return
        if self.listener.process_message(event, None):
            return
        self.legacy_live.append(event)

    def sweep_row(self, event, channel, name):
        self.legacy_sweep.append((event, channel, name))
        return {"text": event["text"]}

    def sweep(self, event, channel):
        row = self.queue.sweep_row(event, channel, "ratio")
        self.marks.append(event["ts"])
        return row

    def poll_dm(self):
        self.polls += 1


def test_callbacks_claim_only_matching_paths_and_retain_ack() -> None:
    caller, ports = Caller(), Ports()
    reports = []
    install(caller.listener, caller.queue, ports.bridge(), reports.append)
    caller.handle("events_api", "ack-1", EVENT)
    assert caller.acks == ["ack-1"]
    assert ports.calls == [EVENT]
    assert not caller.legacy_live and not caller.other_processing

    unrelated = {**EVENT, "text": "other"}
    caller.handle("events_api", "ack-2", unrelated)
    assert caller.legacy_live == [unrelated]
    assert caller.other_processing == [unrelated]

    # History supplies channel metadata even when the item itself omits it.
    from_history = {k: v for k, v in EVENT.items() if k != "channel"}
    assert caller.sweep(from_history, BINDING.channel) is None
    assert ports.calls == [EVENT, EVENT]
    assert not caller.legacy_sweep
    assert caller.sweep(from_history, "C012SYNTH99") == {"text": EVENT["text"]}

    ports.persisted()
    caller.listener.poll_dm()
    assert caller.polls == 1
    assert reports[0].confirmed == 1


def test_uncertain_match_acknowledges_socket_but_prevents_sweep_mark() -> None:
    caller, ports = Caller(), Ports()
    install(caller.listener, caller.queue, ports.bridge(), lambda _: None)
    ports.enqueue_error = True
    with pytest.raises(BridgeError, match="admission"):
        caller.handle("events_api", "early-ack", EVENT)
    with pytest.raises(BridgeError, match="admission"):
        caller.sweep(EVENT, BINDING.channel)
    assert caller.acks == ["early-ack"]
    assert not caller.legacy_live and not caller.legacy_sweep and not caller.marks
    ports.enqueue_error = False
    assert caller.sweep(EVENT, BINDING.channel) is None
    assert caller.marks == [EVENT["ts"]]
    assert ports.calls == [EVENT, EVENT, EVENT]


def test_existing_ledger_reconciles_across_restart() -> None:
    calls = []
    reply = Reply(BINDING.channel, BINDING.thread_ts, EVENT["ts"], OUTPUT)

    def api(app, method, args):
        calls.append((app, method, args))
        if len(calls) == 1:
            return {"ok": False, "error": "reply_delivery_unknown"}
        return {"ok": True, "ts": "1000000000.000999"}

    assert ledger_publisher(api)(reply) is Delivery.UNCONFIRMED
    assert ledger_publisher(api)(reply) is Delivery.CONFIRMED
    assert len(calls) == 2 and calls[0] == calls[1]
    assert calls[0] == (
        "notify",
        "chat.postMessage",
        {
            "channel": BINDING.channel,
            "thread_ts": BINDING.thread_ts,
            "reply_to_ts": EVENT["ts"],
            "text": OUTPUT,
        },
    )


def test_service_publisher_routes_through_reply_ledger_and_second_call_is_inert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from orchestra.project_control import slack_runtime

    reply = Reply(BINDING.channel, BINDING.thread_ts, EVENT["ts"], OUTPUT)
    ledger_path = tmp_path / "reply-ledger.json"
    disabled = tmp_path / "thread-voice.disabled"
    disabled.touch()
    raw_calls = []
    ledger_calls = []
    now = 1000000030.0

    class Api:
        def call(self, app, method, args):
            assert "reply_to_ts" not in args
            raw_calls.append((app, method, args))
            return {"ok": True, "ts": "1000000000.000999"}

        def _tmux_session(self):
            return None

    class Ledger:
        path = ledger_path

        def publish(self, app, args, send, *, actor_role=None):
            ledger_calls.append((app, dict(args), actor_role))
            payload = {
                key: value for key, value in args.items() if key != "reply_to_ts"
            }
            response = send(app, "chat.postMessage", payload)
            key = f"notify:{reply.channel}:{reply.reply_to_ts}"
            ledger_path.write_text(
                json.dumps(
                    {
                        key: {
                            "ts": response["ts"],
                            "digest": slack_runtime._reply_digest(reply),
                            "updated_at": now,
                        }
                    }
                )
            )
            return response

    modules = {
        "slack_api": Api(),
        "thread_voice": SimpleNamespace(
            DISABLED=disabled,
            CHANNELS=tmp_path / "channels.json",
            REGISTRY=SimpleNamespace(allowed=lambda *_: []),
            SESSION_ROLES={None: "cto"},
            locked=lambda *_, **__: nullcontext(),
        ),
        "slack_replies": SimpleNamespace(
            RECEIPT_SECONDS=7 * 86400,
            LEDGER=Ledger(),
        ),
    }
    monkeypatch.setattr(slack_runtime, "import_module", modules.__getitem__)
    monkeypatch.setattr(slack_runtime.time, "time", lambda: now)

    publisher = slack_runtime._service_publisher()
    assert publisher(reply) is Delivery.CONFIRMED
    assert publisher(reply) is Delivery.CONFIRMED
    assert len(ledger_calls) == len(raw_calls) == 1


@pytest.mark.parametrize("response", [{}, {"ok": True}, {"ok": True, "ts": 123}])
def test_publisher_requires_a_confirmed_timestamp(response) -> None:
    reply = Reply(BINDING.channel, BINDING.thread_ts, EVENT["ts"], OUTPUT)
    assert ledger_publisher(lambda *_: response)(reply) is Delivery.UNCONFIRMED


def test_concrete_ports_use_nexus_public_contract_and_supported_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_slack_bridge import ITEM_ID, receipt

    from orchestra.project_control import nexus_port

    path = tmp_path / "project-control-binding.toml"
    path.write_text(config_text())
    config = load_config(path)
    assert config is not None
    ports = Ports()
    ports.persisted()
    calls = []
    enabled = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return raw_rows

    class Client:
        def get(self, path, *, params):
            calls.append((path, params))
            return Response()

    client = Client()

    class NexusAPI:
        @staticmethod
        def ControlBinding(**kwargs):
            return SimpleNamespace(**kwargs)

        @staticmethod
        def ControlConfig(**kwargs):
            return SimpleNamespace(**kwargs)

        @staticmethod
        def enqueue_control(auth_client, event, trusted_config):
            assert auth_client is client
            assert event == EVENT
            enabled.append(trusted_config.enabled)
            assert trusted_config.binding.channel == EVENT["channel"]
            assert trusted_config.binding.thread_ts == EVENT["thread_ts"]
            assert trusted_config.binding.user == EVENT["user"]
            assert trusted_config.binding.project == "ratio"
            assert trusted_config.executable == config.executable
            assert trusted_config.collector_config == config.collector_config
            assert trusted_config.command_revision == BINDING.command_revision
            assert trusted_config.config_sha256 == BINDING.config_sha256
            return receipt()

        @staticmethod
        def read_control_result(auth_client, item_id, trusted_config):
            assert auth_client is client
            assert item_id == ITEM_ID
            assert trusted_config.binding.channel == EVENT["channel"]
            return ports.observed

    def load(module):
        assert module == "nexus.project_control"
        return NexusAPI

    monkeypatch.setattr(nexus_port, "import_module", load)
    raw_rows = [*ports.rows, {"source_id": "other"}]
    connected = nexus_port.connect(client, config)
    assert connected.enqueue(EVENT) == receipt()
    assert enabled == [True]
    assert connected.read(ITEM_ID) == ports.observed
    page = connected.scan(2)
    assert page.items == tuple(ports.rows) and page.incomplete
    assert not connected.scan(3).incomplete
    assert calls == [
        ("/api/work_items", {"agent_role": "project-control", "limit": 2}),
        ("/api/work_items", {"agent_role": "project-control", "limit": 3}),
    ]
    raw_rows = {"rows": []}
    with pytest.raises(BridgeError, match="scan"):
        connected.scan(2)
    raw_rows = [*ports.rows, {}, {}]
    with pytest.raises(BridgeError, match="scan"):
        connected.scan(2)


def test_ledger_precheck_preserves_existing_receipts_and_voice(
    tmp_path: Path,
) -> None:
    import hashlib
    import json
    from contextlib import contextmanager

    from orchestra.project_control.slack_runtime import ledger_preflight

    reply = Reply(BINDING.channel, BINDING.thread_ts, EVENT["ts"], OUTPUT)
    key = f"notify:{reply.channel}:{reply.reply_to_ts}"
    path = tmp_path / "existing-replies.json"
    digest = hashlib.sha256(
        json.dumps(
            {"channel": reply.channel, "thread_ts": reply.thread_ts, "text": OUTPUT},
            ensure_ascii=False,
            sort_keys=True,
        ).encode()
    ).hexdigest()
    seconds = 7 * 86400
    now = 1000000030.0
    roles_allow = False
    locked = []
    called = []

    @contextmanager
    def lock(lock_path, *, shared):
        assert lock_path == path.with_suffix(".lock") and shared
        locked.append(lock_path)
        yield

    def api(*args):
        called.append(args)
        return {"ok": True, "ts": "1000000000.000999"}

    publisher = ledger_publisher(
        api,
        preflight=ledger_preflight(
            path,
            lock,
            lambda _: roles_allow,
            receipt_seconds=seconds,
            clock=lambda: now,
        ),
    )
    assert publisher(reply) is Delivery.UNCONFIRMED
    assert not called and not path.exists()

    roles_allow = True
    assert publisher(reply) is Delivery.CONFIRMED
    assert len(called) == 1
    calls_before = len(called)
    path.write_text(
        json.dumps(
            {key: {"ts": "1000000000.000999", "digest": digest, "updated_at": now}}
        )
    )
    content = path.read_bytes()
    roles_allow = False
    assert publisher(reply) is Delivery.CONFIRMED
    assert len(called) == calls_before and path.read_bytes() == content

    roles_allow = True
    path.write_text(
        json.dumps(
            {key: {"ts": "1000000000.000999", "digest": "different", "updated_at": now}}
        )
    )
    assert publisher(reply) is Delivery.UNCONFIRMED
    assert len(called) == calls_before

    path.write_text(
        json.dumps(
            {
                key: {
                    "pending": True,
                    "digest": digest,
                    "expires_at": now + 30,
                    "updated_at": now,
                }
            }
        )
    )
    assert publisher(reply) is Delivery.UNCONFIRMED
    assert len(called) == calls_before
    now += 31
    assert publisher(reply) is Delivery.CONFIRMED
    assert len(called) == calls_before + 1

    now += seconds
    path.write_text("{}")
    assert publisher(reply) is Delivery.UNCONFIRMED
    assert len(called) == calls_before + 1
    path.write_text("invalid state")
    assert publisher(reply) is Delivery.UNCONFIRMED
    assert path.read_text() == "invalid state"
    assert locked


def test_configuration_never_imports_runtime_or_auth_when_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from orchestra.project_control import slack_runtime

    caller = Caller()
    original = caller.listener.process_message

    def unavailable(*_):
        pytest.fail("disabled configuration accessed a runtime dependency")

    monkeypatch.setattr(slack_runtime, "import_module", unavailable)
    slack_runtime.configure_service(
        caller.listener, caller.queue, tmp_path, unavailable, client_factory=unavailable
    )
    assert caller.listener.process_message is original


def test_enabled_setup_requires_provisioned_client_and_keeps_callbacks_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from orchestra.project_control import slack_runtime

    caller = Caller()
    original = caller.listener.process_message
    settings = tmp_path / "scratch" / "slack"
    settings.mkdir(parents=True)
    (settings / "project-control-binding.toml").write_text(config_text())

    def unavailable():
        raise RuntimeError("private configuration diagnostic")

    monkeypatch.setattr(
        slack_runtime, "import_module", lambda _: pytest.fail("unprovisioned")
    )
    with pytest.raises(
        BridgeError, match="project control runtime unavailable"
    ) as error:
        slack_runtime.configure_service(
            caller.listener,
            caller.queue,
            tmp_path,
            lambda _: None,
            client_factory=unavailable,
        )
    assert "private" not in str(error.value)
    assert caller.listener.process_message is original


def test_configure_service_composes_callbacks_with_existing_runtime_ports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from contextlib import nullcontext

    from orchestra.project_control import nexus_port, slack_runtime

    caller, ports = Caller(), Ports()
    settings = tmp_path / "scratch" / "slack"
    settings.mkdir(parents=True)
    (settings / "project-control-binding.toml").write_text(config_text())
    channels = settings / "channels.json"
    channels.write_text("{}")
    service_client = object()
    voice = []

    def allow(channel, thread, mapping):
        voice.append((channel, thread, mapping))
        return []

    modules = {
        "thread_voice": SimpleNamespace(
            CHANNELS=channels,
            DISABLED=settings / "thread-voice.disabled",
            REGISTRY=SimpleNamespace(allowed=allow),
            SESSION_ROLES={},
            locked=lambda *_, **__: nullcontext(),
        ),
        "slack_api": SimpleNamespace(
            call=lambda *_: pytest.fail("blocked voice reached the existing publisher"),
            _tmux_session=lambda: None,
        ),
        "slack_replies": SimpleNamespace(
            RECEIPT_SECONDS=7 * 86400,
            LEDGER=SimpleNamespace(path=settings / "reply-ledger.json"),
        ),
    }

    def connect(client, config):
        assert client is service_client and config.binding == BINDING
        return nexus_port.NexusPorts(ports.enqueue, ports.scan, ports.read)

    monkeypatch.setattr(nexus_port, "connect", connect)
    monkeypatch.setattr(slack_runtime, "import_module", modules.__getitem__)
    monkeypatch.setattr(slack_runtime.time, "time", lambda: 1000000030.0)
    messages = []
    slack_runtime.configure_service(
        caller.listener,
        caller.queue,
        tmp_path,
        messages.append,
        client_factory=lambda: service_client,
    )
    caller.handle("events_api", "envelope", EVENT)
    assert ports.calls == [EVENT]
    ports.persisted()
    caller.listener.poll_dm()
    assert voice == [(BINDING.channel, BINDING.thread_ts, {})]
    assert "deferred=1" in messages[0]
    assert caller.polls == 1


def test_builtin_client_factory_is_fixed_to_existing_nexus_factory(monkeypatch) -> None:
    from orchestra.project_control import slack_runtime

    calls = []
    client = object()

    def load(name):
        calls.append(name)
        return SimpleNamespace(_client=lambda: client)

    monkeypatch.setattr(slack_runtime, "import_module", load)
    assert slack_runtime._existing_client() is client
    assert calls == ["nexus.project_status"]
