"""Offline agent channel contract tests. All identifiers and effects are synthetic."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from io import StringIO
from uuid import UUID

import pytest

from orchestra.agent_channel_adapters import API_PATH, AgentChannelAdapters, cli
from orchestra.agent_channel_contract import (
    Agent,
    AgentTarget,
    Command,
    Credentials,
    Mode,
    VerifiedClick,
    Workspace,
)
from orchestra.agent_channel_journal import ChannelJournal
from orchestra.agent_channel_service import AgentChannelService
from orchestra.agent_channel_slack import NotifySlack
from orchestra.slack_api import CredentialUnavailable

TENANT = UUID(int=5)
WORKSPACE = Workspace(
    team_id="TTEST",
    tenant_id=TENANT,
    notify_app_id="ANOTIFY",
    notify_user_id="UNOTIFY",
    operator_subject="synthetic-matteo",
    operator_user_id="UMATTEO",
    agents={
        Agent.CMO: AgentTarget("ACMO", "UCMO", "CMARKETING"),
        Agent.CFO: AgentTarget("ACFO", "UCFO", "CFINANCE"),
        Agent.DOCS: AgentTarget("ADOCS", "UDOCS"),
        Agent.BRIDGE: AgentTarget("ABRIDGE", "UBRIDGE"),
    },
)
CMO = {"agent": "cmo", "name": "marketing", "mode": "bind-existing"}
CFO = {"agent": "cfo", "name": "finance", "mode": "bind-existing"}
DOCS = {"agent": "docs", "name": "docs-synthetic", "mode": "create-private"}


def conversation(channel_id, name, private=False, **changes):
    return {
        "id": channel_id,
        "name": name,
        "context_team_id": "TTEST",
        "is_private": private,
        "is_archived": False,
        "is_ext_shared": False,
        "is_pending_ext_shared": False,
        "is_shared": False,
        "is_org_shared": False,
        "is_im": False,
        "is_mpim": False,
        "creator": "UNOTIFY",
        **changes,
    }


class Slack:
    def __init__(self):
        self.channels = {
            "CMARKETING": conversation("CMARKETING", "marketing"),
            "CFINANCE": conversation("CFINANCE", "finance"),
        }
        self.members = {
            "CMARKETING": {"UNOTIFY", "UMATTEO"},
            "CFINANCE": {"UNOTIFY", "UMATTEO"},
        }
        self.calls = []
        self.effects = []
        self.reject = None
        self.timeout = None
        self.unavailable = None
        self.identity = {"team_id": "TTEST", "user_id": "UNOTIFY", "bot_id": "BTEST"}

    def __call__(self, app, method, args, form):
        assert app == "notify"
        self.calls.append((method, dict(args)))
        if method == "auth.test":
            return {"ok": True, **self.identity}
        channel_id = args.get("channel")
        if method == "conversations.info":
            if channel_id in self.channels:
                return {"ok": True, "channel": self.channels[channel_id]}
            return {"ok": False, "error": "channel_not_found"}
        if method == "conversations.members":
            return {"ok": True, "members": sorted(self.members[channel_id])}
        if self.unavailable == method:
            raise CredentialUnavailable("synthetic transport failed before dispatch")
        if (method, args.get("users")) == self.reject:
            return {"ok": False, "error": "missing_scope"}
        if method == "conversations.create":
            if any(row["name"] == args["name"] for row in self.channels.values()):
                return {"ok": False, "error": "name_taken"}
            assert args["is_private"] is True
            channel_id = f"CNEW{len(self.channels)}"
            self.channels[channel_id] = conversation(channel_id, args["name"], True)
            self.members[channel_id] = {"UNOTIFY"}
            self.effects.append(("create", channel_id))
        elif method == "conversations.invite":
            self.members[channel_id].add(args["users"])
            self.effects.append(("invite", channel_id, args["users"]))
        elif method == "conversations.kick":
            self.members[channel_id].remove(args["user"])
            self.effects.append(("kick", channel_id, args["user"]))
        elif method == "conversations.archive":
            self.channels[channel_id]["is_archived"] = True
            self.effects.append(("archive", channel_id))
        else:
            raise AssertionError(method)
        if self.timeout == method:
            self.timeout = None
            raise TimeoutError
        return {"ok": True, "channel": self.channels[channel_id]}


class Tessera:
    def __init__(self):
        self.claims = {
            "token_use": "service",
            "aud": "orchestra",
            "sub": "atrium",
            "client_id": "atrium",
            "tenant_id": str(TENANT),
            "scope": "agent-channel.bind agent-channel.create-private "
            "agent-channel.rollback",
        }
        self.contexts = []

    def verify_service(self, bearer, *, audience, tenant_id, scope):
        if bearer != "synthetic-atr":
            raise ValueError
        self.contexts.append((audience, tenant_id, scope))
        return self.claims


class Atrium:
    def __init__(self):
        self.clicks = {}

    def verify_click(self, proof):
        try:
            return self.clicks[proof]
        except KeyError:
            raise ValueError from None


class Lane:
    def __init__(self, path):
        self.path = path
        self.workspace = WORKSPACE
        self.slack = Slack()
        self.tessera = Tessera()
        self.atrium = Atrium()
        self.restart()

    def restart(self):
        self.journal = ChannelJournal(self.path)
        self.service = AgentChannelService(
            self.workspace,
            self.tessera,
            self.atrium,
            NotifySlack(self.slack),
            self.journal,
        )
        self.adapters = AgentChannelAdapters(self.service)

    def proof(self, verb, args, event, **claims):
        self.atrium.clicks[event] = replace(
            VerifiedClick(
                event,
                "synthetic-matteo",
                "atrium",
                "orchestra",
                TENANT,
                "TTEST",
                Command.parse(verb, args),
            ),
            **claims,
        )
        return event

    def execute(self, verb, args, event="click-one"):
        proof = self.proof(verb, args, event)
        return self.adapters.invoke(
            verb, args, Credentials("Bearer synthetic-atr", proof)
        )

    def undo(self, agent, receipt, event="click-undo"):
        return self.execute("rollback", {"agent": agent, "receipt": receipt}, event)

    def binding(self, agent):
        with self.journal.session("TTEST") as state:
            return state.binding(Agent(agent))


@pytest.fixture
def lane(tmp_path):
    return Lane(tmp_path)


def test_concurrent_clicks_create_and_invite_once(lane):
    with ThreadPoolExecutor(4) as pool:
        results = list(
            pool.map(
                lambda index: lane.execute("ensure", DOCS, f"click-{index}"), range(4)
            )
        )
    assert all(
        result.status == 200 and result.body == results[0].body for result in results
    )
    channel = results[0].body["channel_id"]
    assert lane.slack.effects == [
        ("create", channel),
        ("invite", channel, "UDOCS"),
        ("invite", channel, "UMATTEO"),
    ]
    lane.restart()
    assert lane.binding("docs") == channel
    assert lane.execute("ensure", DOCS, "click-five").body == results[0].body
    assert len(lane.slack.effects) == 3


def test_name_collision_does_not_adopt_channel(lane):
    lane.slack.channels["CEXISTING"] = conversation("CEXISTING", DOCS["name"], True)
    attempt = lane.execute("ensure", DOCS)
    assert attempt.status == 409 and attempt.body["error"] == "channel_conflict"
    assert lane.binding("docs") is None
    assert lane.slack.effects == []


@pytest.mark.parametrize(
    "change",
    [
        {"name": "other"},
        {"context_team_id": "TELSE"},
        {"is_archived": True},
        {"is_ext_shared": True},
        {"is_pending_ext_shared": True},
        {"id": "COTHER"},
        None,
    ],
)
def test_cmo_never_falls_back_to_create(lane, change):
    if change is None:
        del lane.slack.channels["CMARKETING"]
    else:
        lane.slack.channels["CMARKETING"].update(change)
    assert lane.execute("ensure", CMO).body["error"] == "channel_conflict"
    assert lane.binding("cmo") is None
    assert all(method != "conversations.create" for method, _ in lane.slack.calls)


def test_cmo_cannot_request_create_even_with_scope(lane):
    response = lane.execute("ensure", {**CMO, "mode": Mode.CREATE_PRIVATE})
    assert response.status == 403
    assert lane.slack.calls == []


def test_confirmed_partial_failure_resumes_from_journal(lane):
    lane.slack.members["CFINANCE"].remove("UMATTEO")
    lane.slack.reject = ("conversations.invite", "UMATTEO")
    failed = lane.execute("ensure", CFO)
    assert failed.body["error"] == "slack_rejected"
    assert lane.binding("cfo") is None
    assert lane.slack.effects == [("invite", "CFINANCE", "UCFO")]
    lane.restart()
    lane.slack.reject = None
    retried = lane.execute("ensure", CFO, "click-two")
    assert retried.body["receipt"] == failed.body["receipt"]
    assert lane.slack.effects == [
        ("invite", "CFINANCE", "UCFO"),
        ("invite", "CFINANCE", "UMATTEO"),
    ]


def test_changed_mapping_for_another_agent_stops_created_channel_resume(lane):
    lane.slack.reject = ("conversations.invite", "UDOCS")
    failed = lane.execute("ensure", DOCS)
    assert failed.body["error"] == "slack_rejected"
    [effect] = lane.slack.effects
    _, created_id = effect
    lane.workspace = replace(
        WORKSPACE,
        agents={
            **WORKSPACE.agents,
            Agent.BRIDGE: AgentTarget("ABRIDGE", "UBRIDGE", created_id),
        },
    )
    lane.restart()
    lane.slack.reject = None
    calls = len(lane.slack.calls)
    retry = lane.execute("ensure", DOCS, "click-two")
    assert retry.body == {"error": "mapping_changed", "receipt": failed.body["receipt"]}
    assert lane.binding("docs") is None
    assert len(lane.slack.calls) == calls


def test_write_credential_failure_is_unavailable_and_can_retry(lane):
    lane.slack.unavailable = "conversations.invite"
    failed = lane.execute("ensure", CMO)
    assert failed.status == 503
    assert failed.body["error"] == "slack_unavailable"
    assert lane.binding("cmo") is None
    assert lane.slack.effects == []
    lane.restart()
    lane.slack.unavailable = None
    retry = lane.execute("ensure", CMO, "click-two")
    assert retry.status == 200 and retry.body["receipt"] == failed.body["receipt"]
    assert lane.slack.effects == [("invite", "CMARKETING", "UCMO")]


@pytest.mark.parametrize("effect", ["conversations.create", "conversations.invite"])
def test_uncertain_write_is_never_retried_or_adopted(lane, effect):
    lane.slack.timeout = effect
    failed = lane.execute("ensure", DOCS)
    assert failed.body["error"] == "effect_uncertain"
    assert lane.binding("docs") is None
    effects = lane.slack.effects[:]
    lane.restart()
    retried = lane.execute("ensure", DOCS, "click-two")
    assert retried.body == failed.body
    assert lane.undo("docs", failed.body["receipt"]).body == failed.body
    assert lane.slack.effects == effects


def test_rollback_existing_only_removes_added_members(lane):
    ensured = lane.execute("ensure", CMO)
    receipt = ensured.body["receipt"]
    result = lane.undo("cmo", receipt)
    assert result.body["binding_channel_id"] is None
    assert lane.undo("cmo", receipt).body == result.body
    assert lane.slack.members["CMARKETING"] == {"UNOTIFY", "UMATTEO"}
    assert lane.slack.effects == [
        ("invite", "CMARKETING", "UCMO"),
        ("kick", "CMARKETING", "UCMO"),
    ]
    assert lane.execute("ensure", CMO).status == 409


def test_rollback_new_archives_confirmed_id_and_restores_prior_binding(lane):
    original = lane.execute("ensure", CFO)
    created = lane.execute(
        "ensure",
        {"agent": "cfo", "name": "private-finance", "mode": "create-private"},
        "click-create",
    )
    channel = created.body["channel_id"]
    assert lane.binding("cfo") == channel
    assert lane.undo("cfo", original.body["receipt"], "stale").status == 409
    lane.slack.timeout = "conversations.archive"
    assert lane.undo("cfo", created.body["receipt"]).body["error"] == "effect_uncertain"
    assert lane.binding("cfo") == channel
    lane.restart()
    assert lane.undo("cfo", created.body["receipt"], "undo-again").body == {
        "receipt": created.body["receipt"],
        "binding_channel_id": "CFINANCE",
    }
    assert lane.binding("cfo") == "CFINANCE"
    assert lane.slack.effects.count(("archive", channel)) == 1
    assert not lane.slack.channels["CMARKETING"]["is_archived"]


@pytest.mark.parametrize(
    "changes,proof_changes,authorization,status",
    [
        ({}, {}, "Bearer invalid", 401),
        ({"token_use": "access"}, {}, "Bearer synthetic-atr", 403),
        ({"aud": "other"}, {}, "Bearer synthetic-atr", 403),
        ({"sub": "other", "client_id": "other"}, {}, "Bearer synthetic-atr", 403),
        ({"tenant_id": str(UUID(int=20))}, {}, "Bearer synthetic-atr", 403),
        ({"scope": "agent-channel.rollback"}, {}, "Bearer synthetic-atr", 403),
        ({}, {"actor_subject": "other"}, "Bearer synthetic-atr", 403),
        ({}, {"service_subject": "other"}, "Bearer synthetic-atr", 403),
        ({}, {"workspace_id": "TELSE"}, "Bearer synthetic-atr", 403),
        ({}, {"command": Command.parse("ensure", CFO)}, "Bearer synthetic-atr", 403),
        ({}, {}, "Bearer synthetic-atr", 200),
    ],
)
def test_api_cli_mcp_share_security(
    lane, changes, proof_changes, authorization, status
):
    import json

    lane.tessera.claims.update(changes)
    proof = lane.proof("ensure", CMO, "surface-click", **proof_changes)
    headers = {"Authorization": authorization, "X-Atrium-Action-Proof": proof}
    api = lane.adapters.api(
        "POST", f"{API_PATH}/ensure", headers, json.dumps(CMO).encode()
    )
    mcp = lane.adapters.mcp(
        "agent_channel_ensure", CMO, Credentials(authorization, proof)
    )
    output = StringIO()
    exit_code = cli(
        ["ensure"],
        StringIO(
            json.dumps(
                {
                    "authorization": authorization,
                    "action_proof": proof,
                    "arguments": CMO,
                }
            )
        ),
        output,
        lane.adapters,
    )
    assert api.status == mcp.status == status
    assert json.loads(output.getvalue()) == api.body == mcp.body
    assert exit_code == (0 if status == 200 else 1)
    if status != 200:
        assert lane.slack.calls == []
    else:
        assert set(lane.tessera.contexts) == {
            ("orchestra", TENANT, "agent-channel.bind")
        }


def test_default_surfaces_disabled():
    adapters = AgentChannelAdapters()
    assert adapters.api("POST", f"{API_PATH}/ensure", {}, b"{}").status == 503
    assert adapters.mcp("agent_channel_ensure", CMO, Credentials("", "")).status == 503
    output = StringIO()
    assert cli(["ensure"], StringIO(), output) == 1
    assert "disabled" in output.getvalue()


def test_identity_click_is_disabled_in_legacy_composition(lane):
    payload = {"agent": "cmo", "mode": "provision-identity", "revision": "card-v1"}
    result = lane.adapters.invoke(
        "ensure", payload, Credentials("Bearer synthetic-atr", "unused")
    )
    assert (result.status, result.body) == (503, {"error": "disabled"})
    assert lane.slack.calls == []
