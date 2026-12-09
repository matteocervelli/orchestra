"""Synthetic Atrium click, dispatcher and Slack effect lifecycle."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from io import StringIO
from pathlib import Path
from uuid import UUID

import pytest
from test_agent_channel import CMO, Lane

from orchestra.agent_channel_adapters import AgentChannelAdapters, cli
from orchestra.agent_channel_contract import ApprovedCard, ChannelError, Credentials
from orchestra.agent_channel_identity import (
    EffectProof,
    IdentityEffect,
    IdentityIds,
    IdentityWorkflow,
    InstalledProfile,
)
from orchestra.agent_channel_service import AgentChannelService
from orchestra.agent_channel_slack import NotifySlack, SlackRefusal

WIRE = json.loads(
    (Path(__file__).parents[1] / "fixtures/agent_channel/atrium-cmo.json").read_text()
)
BODY = WIRE["body"]
CLICK = WIRE["verified_click"]
CARD = ApprovedCard(**CLICK["approved_card"])
ICON = b"synthetic icon fixture"
NEW_IDS = IdentityIds("ASYNTHETIC", "BSYNTHETIC", "USYNTHETIC")
OLD_MEMBERS = {"UNOTIFY", "UMATTEO", "UCMO"}


class Dispatch:
    def __init__(self):
        self.items = {}
        self.unavailable = False

    def enqueue(self, job):
        if self.unavailable:
            raise TimeoutError("synthetic transport failed before dispatch")
        self.items.setdefault(job.key, job.payload())


class FakeProvider:
    def __init__(self, slack):
        self.slack = NotifySlack(slack)
        self.ready = True
        self.unavailable_effect = None
        self.timeout = None
        self.reject = None
        self.writes = []
        self.evidence = {}
        self.tampered_proof = None
        self.app = None
        self.profile = None
        self.icon = ICON
        self.ids = NEW_IDS
        self.read_profile = True

    def preflight(self, request, effects):
        return (
            self.ready
            and self.unavailable_effect not in effects
            and (
                IdentityEffect.INSTALL not in effects
                or hashlib.sha256(self.icon).hexdigest() == request.card.icon_sha256
            )
        )

    def apply(self, effect, request, ids):
        self.writes.append(effect)
        if self.reject == effect:
            raise SlackRefusal("missing_scope")
        if effect == IdentityEffect.CREATE:
            assert self.app is None
            self.app = request.card.display_name
            ids = IdentityIds(self.ids.app_id)
        elif effect == IdentityEffect.INSTALL:
            assert ids == IdentityIds(self.ids.app_id)
            assert self.app == request.card.display_name
            ids = self.ids
            self.profile = InstalledProfile(
                request.workspace_id,
                ids,
                ApprovedCard(self.app, hashlib.sha256(self.icon).hexdigest()),
            )
        elif effect == IdentityEffect.INVITE:
            self.slack.invite(request.channel_id, ids.bot_user_id)
        elif effect == IdentityEffect.REMOVE:
            self.slack.kick(request.channel_id, ids.bot_user_id)
        elif effect == IdentityEffect.UNINSTALL:
            assert self.profile.ids == ids
            self.profile = None
        elif effect == IdentityEffect.DELETE:
            assert self.profile is None and ids.app_id == self.ids.app_id
            self.app = None
        else:
            raise AssertionError(effect)
        proof = EffectProof(
            request.receipt, effect, request.workspace_id, request.channel_id, ids
        )
        self.evidence[request.receipt, effect] = proof
        if self.timeout == effect:
            raise TimeoutError("sensitive provider diagnostic")
        return proof

    def reconcile(self, effect, request, ids):
        return self.tampered_proof or self.evidence.get((request.receipt, effect))

    def installed(self, request, ids):
        return self.profile if self.read_profile else None


class IdentityLane(Lane):
    def __init__(self, path):
        super().__init__(path)
        self.roles = json.loads(json.dumps(WIRE["role_config"]))
        self.dispatch = Dispatch()
        self.provider = FakeProvider(self.slack)
        self.slack.members["CMARKETING"].update(OLD_MEMBERS)
        self.restart()

    def restart(self):
        super().restart()
        if hasattr(self, "dispatch"):
            self.service = AgentChannelService(
                self.workspace,
                self.tessera,
                self.atrium,
                NotifySlack(self.slack),
                self.journal,
                identity=IdentityWorkflow(self.provider, self.roles),
                queue=self.dispatch,
            )
            self.adapters = AgentChannelAdapters(self.service)

    def click(self, body=BODY, event=CLICK["event_id"], card=CARD, **claims):
        proof = self.proof(
            "ensure",
            body,
            event,
            card=card,
            actor_subject=CLICK["actor_subject"],
            service_subject=CLICK["service_subject"],
            audience=CLICK["audience"],
            tenant_id=UUID(CLICK["tenant_id"]),
            workspace_id=CLICK["workspace_id"],
        )
        if claims:
            self.atrium.clicks[event] = replace(self.atrium.clicks[event], **claims)
        return self.adapters.api(
            "POST",
            WIRE["target"],
            {
                "Authorization": "Bearer synthetic-atr",
                "X-Atrium-Action-Proof": proof,
            },
            json.dumps(body).encode(),
        )

    def run_job(self, action="ensure"):
        job = next(
            item for item in self.dispatch.items.values() if item["action"] == action
        )
        return self.service.process_identity(json.loads(json.dumps(job)))

    def change_destination(self):
        del self.roles["ruoli"]["cmo"]
        targets = {**self.workspace.agents}
        targets["cmo"] = replace(targets["cmo"], existing_channel_id="CNEWMARKETING")
        self.workspace = replace(self.workspace, agents=targets)


@pytest.fixture
def lane(tmp_path):
    return IdentityLane(tmp_path)


def test_authenticated_event_to_receipt_and_reverse_binding(lane):
    accepted = lane.click()
    assert accepted.status == 202
    receipt = accepted.body["receipt"]
    assert lane.dispatch.items == {
        f"agent-channel:TTEST:{receipt}:ensure": {
            "workspace_id": "TTEST",
            "receipt": receipt,
            "action": "ensure",
        }
    }
    assert lane.provider.writes == lane.slack.calls == []
    assert lane.binding("cmo") is None
    lane.restart()
    committed = lane.run_job()
    assert committed == {
        "receipt": receipt,
        "revision": BODY["revision"],
        "workspace_id": "TTEST",
        "channel_id": "CMARKETING",
        "status": "committed",
        "steps": ["create", "install", "invite"],
        "app_id": "ASYNTHETIC",
        "bot_id": "BSYNTHETIC",
    }
    assert lane.provider.profile.card == CARD
    assert lane.slack.members["CMARKETING"] == OLD_MEMBERS | {NEW_IDS.bot_user_id}
    assert lane.binding("cmo") == "CMARKETING"
    assert lane.click().body == committed

    assert lane.undo("cmo", receipt).status == 202
    assert lane.binding("cmo") is None
    assert lane.run_job() == {**committed, "status": "reverting"}
    lane.restart()
    rolled = lane.run_job("rollback")
    assert rolled == {
        **committed,
        "status": "rolled_back",
        "binding_channel_id": None,
        "steps": ["create", "install", "invite", "remove", "uninstall", "delete"],
    }
    assert lane.undo("cmo", receipt).body == rolled
    assert lane.click().body == rolled
    assert lane.slack.members["CMARKETING"] == OLD_MEMBERS
    assert lane.slack.channels["CMARKETING"]["is_archived"] is False
    assert lane.provider.profile is lane.provider.app is None


def test_double_click_concurrent_mutations_and_collisions(lane):
    first = lane.click()
    assert lane.click(event="second-click").body == first.body
    assert (
        lane.click(event="second-click", body={**BODY, "revision": "card-v2"}).status
        == 409
    )
    assert (
        lane.click(
            event="new-proof", card=replace(CARD, display_name="Collision")
        ).status
        == 409
    )
    assert (
        lane.click(event="new-revision", body={**BODY, "revision": "card-v2"}).status
        == 409
    )
    assert len(lane.dispatch.items) == 1
    with ThreadPoolExecutor(max_workers=2) as executor:
        one = executor.submit(lane.run_job)
        two = executor.submit(lane.run_job)
        assert one.result() == two.result()
    assert lane.provider.writes == ["create", "install", "invite"]


@pytest.mark.parametrize("effect", ["create", "install", "invite"])
def test_unknown_forward_effect_requires_correlated_evidence_after_restart(
    lane, effect
):
    receipt = lane.click().body["receipt"]
    lane.provider.timeout = effect
    with pytest.raises(ChannelError) as lost:
        lane.run_job()
    assert (lost.value.code, lost.value.receipt) == ("effect_uncertain", receipt)
    assert lane.binding("cmo") is None
    proof = lane.provider.evidence.pop((receipt, effect))
    lane.restart()
    lane.provider.tampered_proof = replace(proof, channel_id="COTHER")
    with pytest.raises(ChannelError, match="effect_uncertain"):
        lane.run_job()
    lane.provider.tampered_proof = None
    with pytest.raises(ChannelError, match="effect_uncertain"):
        lane.run_job()
    assert lane.provider.writes.count(effect) == 1
    assert lane.click().body["pending_step"] == effect
    assert lane.binding("cmo") is None
    lane.provider.evidence[receipt, effect] = proof
    assert lane.run_job()["status"] == "committed"
    assert lane.provider.writes == ["create", "install", "invite"]


def test_partial_refusal_and_interrupted_rollback_reconcile_in_reverse(lane):
    receipt = lane.click().body["receipt"]
    lane.provider.reject = "invite"
    with pytest.raises(ChannelError) as rejected:
        lane.run_job()
    assert (rejected.value.code, rejected.value.receipt) == ("slack_rejected", receipt)
    assert lane.click().body["steps"] == ["create", "install"]
    assert lane.binding("cmo") is None
    assert lane.undo("cmo", receipt).status == 202
    lane.provider.timeout = "uninstall"
    with pytest.raises(ChannelError, match="effect_uncertain"):
        lane.run_job("rollback")
    assert lane.provider.app == CARD.display_name
    lane.restart()
    rolled = lane.run_job("rollback")
    assert rolled["status"] == "rolled_back"
    assert rolled["steps"] == ["create", "install", "uninstall", "delete"]
    assert lane.provider.writes == [
        "create",
        "install",
        "invite",
        "uninstall",
        "delete",
    ]
    assert lane.slack.members["CMARKETING"] == OLD_MEMBERS


def test_rollback_of_unknown_invite_preserves_unattributed_membership(lane):
    receipt = lane.click().body["receipt"]
    lane.provider.timeout = "invite"
    with pytest.raises(ChannelError, match="effect_uncertain"):
        lane.run_job()
    proof = lane.provider.evidence.pop((receipt, "invite"))
    assert lane.undo("cmo", receipt).status == 202
    with pytest.raises(ChannelError, match="effect_uncertain"):
        lane.run_job("rollback")
    assert lane.slack.members["CMARKETING"] == OLD_MEMBERS | {NEW_IDS.bot_user_id}
    assert lane.provider.writes == ["create", "install", "invite"]
    lane.provider.evidence[receipt, "invite"] = proof
    assert lane.run_job("rollback")["status"] == "rolled_back"
    assert lane.slack.members["CMARKETING"] == OLD_MEMBERS


def test_dispatch_failure_replays_durable_admission(lane):
    lane.dispatch.unavailable = True
    failed = lane.click()
    assert failed.status == 503
    assert failed.body["error"] == "dispatch_unavailable"
    assert lane.dispatch.items == {}
    lane.restart()
    lane.dispatch.unavailable = False
    lane.service.resume_identity_dispatch()
    assert lane.run_job()["receipt"] == failed.body["receipt"]


def test_role_and_full_provider_preflight_gate_every_effect(lane):
    role = lane.roles["ruoli"]["cmo"]
    entry = role.pop("slack_agent_channel")
    assert lane.click().body == {"error": "role_destination_unattested"}
    assert lane.dispatch.items == {}
    role["slack_agent_channel"] = {**entry, "channel_id": "COTHER"}
    assert lane.click().body == {"error": "role_destination_unattested"}
    role["slack_agent_channel"] = entry
    assert lane.click().status == 202
    lane.provider.ready = False
    with pytest.raises(ChannelError, match="provider_unattested"):
        lane.run_job()
    lane.provider.ready = True
    lane.provider.icon = b"wrong bytes"
    with pytest.raises(ChannelError, match="provider_unattested"):
        lane.run_job()
    assert lane.provider.writes == []
    assert lane.binding("cmo") is None


def test_open_replay_after_role_drift_keeps_registered_receipt(lane):
    accepted = lane.click()
    receipt = accepted.body["receipt"]
    lane.change_destination()
    replay = lane.click()
    assert replay.status == 503
    assert replay.body == {
        "error": "role_destination_unattested",
        "receipt": receipt,
    }


def test_postconditions_and_preexisting_id_guard(lane):
    lane.provider.ids = IdentityIds("ACMO", "BCMO", "UCMO")
    assert lane.click().status == 202
    with pytest.raises(ChannelError, match="effect_uncertain"):
        lane.run_job()
    assert lane.provider.writes == ["create"]
    assert lane.binding("cmo") is None
    assert lane.slack.members["CMARKETING"] == OLD_MEMBERS


def test_unverified_profile_cannot_invite_or_publish_binding(lane):
    lane.provider.read_profile = False
    assert lane.click().status == 202
    with pytest.raises(ChannelError, match="identity_conflict"):
        lane.run_job()
    assert lane.provider.writes == ["create", "install"]
    assert lane.binding("cmo") is None
    lane.restart()
    lane.provider.read_profile = True
    assert lane.run_job()["status"] == "committed"


def test_authenticated_adapters_accept_only_authoritative_card_and_roles(lane):
    assert lane.click(card=None).status == 403
    assert lane.click(actor_subject="someone-else").status == 403
    assert lane.click(body={**BODY, "agent": "cfo"}).body == {"error": "pilot_policy"}
    assert lane.execute("ensure", CMO).body == {"error": "identity_revision_required"}
    proof = lane.proof("ensure", BODY, "synthetic-valid", card=CARD)
    creds = Credentials("Bearer synthetic-atr", proof)
    assert (
        lane.adapters.invoke("ensure", {**BODY, "name": "injected"}, creds).status
        == 400
    )
    assert (
        lane.adapters.invoke("ensure", {**BODY, "revision": "forged"}, creds).status
        == 403
    )
    assert lane.dispatch.items == {}
    result = lane.adapters.mcp("agent_channel_ensure", BODY, creds)
    stdin = StringIO(
        json.dumps(
            {
                "arguments": BODY,
                "authorization": creds.authorization,
                "action_proof": proof,
            }
        )
    )
    stdout = StringIO()
    assert cli(["ensure"], stdin, stdout, lane.adapters) == 0
    assert result.status == 202
    assert json.loads(stdout.getvalue()) == result.body
    assert lane.tessera.contexts[-1][-1] == "agent-channel.bind"


def test_worker_job_requires_admission_and_authorized_rollback(lane):
    with pytest.raises(ChannelError, match="receipt_not_found"):
        lane.service.process_identity(
            {"workspace_id": "TTEST", "receipt": "0" * 32, "action": "ensure"}
        )
    receipt = lane.click().body["receipt"]
    rollback = {"workspace_id": "TTEST", "receipt": receipt, "action": "rollback"}
    assert lane.service.process_identity(rollback)["status"] == "queued"
    assert lane.provider.writes == lane.slack.calls == []
    assert lane.undo("cmo", receipt).status == 202
    lane.restart()
    assert lane.run_job("rollback")["status"] == "rolled_back"
    assert lane.run_job()["status"] == "rolled_back"
    assert lane.provider.writes == lane.slack.calls == []


def test_binding_waits_for_membership_read_even_after_invite_attestation(lane):
    lane.click()
    real_members = lane.slack.members["CMARKETING"]
    lane.provider.timeout = "invite"
    with pytest.raises(ChannelError, match="effect_uncertain"):
        lane.run_job()
    real_members.remove(NEW_IDS.bot_user_id)
    lane.restart()
    with pytest.raises(ChannelError, match="membership_conflict"):
        lane.run_job()
    assert lane.binding("cmo") is None
    assert lane.provider.writes == ["create", "install", "invite"]
    real_members.add(NEW_IDS.bot_user_id)
    assert lane.run_job()["status"] == "committed"


def test_repeated_revision_does_not_replace_an_existing_identity(lane):
    first = lane.click().body["receipt"]
    lane.run_job()
    lane.undo("cmo", first)
    lane.run_job("rollback")
    second = lane.click(body={**BODY, "revision": "card-v2"}, event="new-revision")
    assert second.status == 202
    assert second.body["receipt"] != first
    job = list(lane.dispatch.items.values())[-1]
    with pytest.raises(ChannelError, match="effect_uncertain"):
        lane.service.process_identity(job)
    assert lane.binding("cmo") is None
    assert lane.click().body["status"] == "rolled_back"


def test_rollback_rechecks_all_required_provider_capabilities_before_removal(lane):
    receipt = lane.click().body["receipt"]
    lane.run_job()
    lane.provider.unavailable_effect = IdentityEffect.DELETE
    assert lane.undo("cmo", receipt).status == 202
    with pytest.raises(ChannelError, match="provider_unattested"):
        lane.run_job("rollback")
    assert lane.provider.writes == ["create", "install", "invite"]
    assert lane.slack.members["CMARKETING"] == OLD_MEMBERS | {NEW_IDS.bot_user_id}
    lane.provider.unavailable_effect = None
    assert lane.run_job("rollback")["status"] == "rolled_back"


def test_owned_install_can_be_undone_after_role_and_channel_drift(lane):
    receipt = lane.click().body["receipt"]
    lane.provider.read_profile = False
    with pytest.raises(ChannelError, match="identity_conflict"):
        lane.run_job()
    lane.slack.channels["CMARKETING"]["is_archived"] = True
    lane.slack.members["CMARKETING"].remove("UNOTIFY")
    lane.change_destination()
    lane.restart()
    assert lane.undo("cmo", receipt).status == 202
    assert lane.run_job("rollback")["status"] == "rolled_back"
    assert lane.provider.writes == ["create", "install", "uninstall", "delete"]


def test_rollback_keeps_the_prior_legacy_binding_after_restart(lane):
    Lane.restart(lane)
    legacy = lane.execute("ensure", CMO, event="legacy-binding")
    assert legacy.body["channel_id"] == "CMARKETING"
    lane.restart()
    receipt = lane.click().body["receipt"]
    lane.run_job()
    assert lane.undo("cmo", receipt).status == 202
    assert lane.binding("cmo") is None
    lane.restart()
    rolled_back = lane.run_job("rollback")
    assert rolled_back["binding_channel_id"] == lane.binding("cmo") == "CMARKETING"
    with lane.journal.session("TTEST") as state:
        assert state.get(legacy.body["receipt"]).state == "committed"
    assert lane.slack.members["CMARKETING"] == OLD_MEMBERS


@pytest.mark.parametrize("rolled_back", [False, True])
def test_terminal_replay_preserves_receipt_after_policy_and_role_drift(
    lane, rolled_back
):
    receipt = lane.click().body["receipt"]
    terminal = lane.run_job()
    if rolled_back:
        lane.undo("cmo", receipt)
        terminal = lane.run_job("rollback")
    lane.change_destination()
    lane.restart()
    before = len(lane.slack.calls), len(lane.provider.writes)
    assert lane.click().body == terminal
    assert lane.click(event="repeated-terminal-click").body == terminal
    assert (len(lane.slack.calls), len(lane.provider.writes)) == before
