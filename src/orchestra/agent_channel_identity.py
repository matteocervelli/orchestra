"""Provision a distinct Slack identity inside the existing channel journal."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from orchestra.agent_channel_contract import (
    PILOT_NAME,
    RECEIPT,
    Agent,
    ApprovedCard,
    ChannelError,
    Workspace,
    slack_id,
)
from orchestra.agent_channel_journal import JournalSession, Operation
from orchestra.agent_channel_slack import NotifySlack, SlackRefusal
from orchestra.slack_api import JsonObject


@dataclass(frozen=True)
class IdentityJob:
    workspace_id: str
    receipt: str
    action: str

    @property
    def key(self) -> str:
        return f"agent-channel:{self.workspace_id}:{self.receipt}:{self.action}"

    def payload(self) -> JsonObject:
        return {
            "workspace_id": self.workspace_id,
            "receipt": self.receipt,
            "action": self.action,
        }

    @classmethod
    def parse(cls, payload: object) -> IdentityJob:
        if isinstance(payload, dict) and payload.keys() == {
            "workspace_id",
            "receipt",
            "action",
        }:
            workspace, receipt, action = (
                payload["workspace_id"],
                payload["receipt"],
                payload["action"],
            )
            if (
                isinstance(workspace, str)
                and slack_id(workspace, "T")
                and isinstance(receipt, str)
                and RECEIPT.fullmatch(receipt)
                and isinstance(action, str)
                and action in ("ensure", "rollback")
            ):
                return cls(workspace, receipt, action)
        raise ChannelError(400, "invalid_request")


class IdentityQueue(Protocol):
    def enqueue(self, job: IdentityJob) -> None:
        """Submit to the host dispatcher under job.key, with at-least-once delivery."""


@dataclass(frozen=True)
class IdentityRequest:
    receipt: str
    workspace_id: str
    channel_id: str
    agent: Agent
    revision: str
    card: ApprovedCard


@dataclass(frozen=True)
class IdentityIds:
    app_id: str = ""
    bot_id: str = ""
    bot_user_id: str = ""


class IdentityEffect(StrEnum):
    CREATE = "create"
    INSTALL = "install"
    INVITE = "invite"
    REMOVE = "remove"
    UNINSTALL = "uninstall"
    DELETE = "delete"


FORWARD = (IdentityEffect.CREATE, IdentityEffect.INSTALL, IdentityEffect.INVITE)
UNDO = {
    IdentityEffect.INVITE: IdentityEffect.REMOVE,
    IdentityEffect.INSTALL: IdentityEffect.UNINSTALL,
    IdentityEffect.CREATE: IdentityEffect.DELETE,
}
REVERSE = tuple(UNDO.values())


@dataclass(frozen=True)
class EffectProof:
    receipt: str
    effect: IdentityEffect
    workspace_id: str
    channel_id: str
    ids: IdentityIds


@dataclass(frozen=True)
class InstalledProfile:
    workspace_id: str
    ids: IdentityIds
    card: ApprovedCard


class IdentityProvider(Protocol):
    """Runtime-owned adapter for an attested, unattended Slack lifecycle."""

    def preflight(
        self, request: IdentityRequest, effects: tuple[IdentityEffect, ...]
    ) -> bool:
        """Attest the required writes and verification reads without mutation."""

    def apply(
        self, effect: IdentityEffect, request: IdentityRequest, ids: IdentityIds
    ) -> EffectProof:
        """Check ownership before an inverse, then perform and attest the write.

        Raise SlackRefusal only when non-execution is definitive.
        """

    def reconcile(
        self, effect: IdentityEffect, request: IdentityRequest, ids: IdentityIds
    ) -> EffectProof | None:
        """Read only. Require provider evidence of this intent and its exact IDs."""

    def installed(
        self, request: IdentityRequest, ids: IdentityIds
    ) -> InstalledProfile | None:
        """Read back workspace, app, bot, display name and published icon digest."""


def identity_receipt(workspace: Workspace, agent: Agent, revision: str) -> str:
    subject = [str(workspace.tenant_id), workspace.team_id, agent, revision]
    return hashlib.sha256(json.dumps(subject).encode()).hexdigest()[:32]


def identity_result(op: Operation) -> JsonObject:
    result: JsonObject = {
        "receipt": op.receipt,
        "revision": op.revision,
        "workspace_id": op.workspace_id,
        "channel_id": op.channel_id,
        "status": {"open": "queued"}.get(op.state, op.state),
        "steps": [*op.identity_steps, *op.identity_undone],
    }
    if op.app_id:
        result["app_id"] = op.app_id
    if op.bot_id:
        result["bot_id"] = op.bot_id
    if op.pending:
        result["pending_step"] = op.pending
    if op.state == "rolled_back":
        result["binding_channel_id"] = op.previous_channel_id
    return result


class IdentityWorkflow:
    def __init__(self, provider: IdentityProvider, roles: Mapping[str, object]) -> None:
        self.provider = provider
        self.roles = roles

    def destination(self, workspace: Workspace, agent: Agent) -> str:
        if agent != Agent.CMO:
            raise ChannelError(403, "pilot_policy")
        roles = self.roles.get("ruoli")
        role = roles.get(agent) if isinstance(roles, Mapping) else None
        entry = role.get("slack_agent_channel") if isinstance(role, Mapping) else None
        channel_id = entry.get("channel_id") if isinstance(entry, Mapping) else None
        if (
            not isinstance(entry, Mapping)
            or entry.get("workspace_id") != workspace.team_id
            or not isinstance(channel_id, str)
            or channel_id != workspace.agents[agent].existing_channel_id
        ):
            raise ChannelError(503, "role_destination_unattested")
        return channel_id

    def run(
        self,
        journal: JournalSession,
        op: Operation,
        workspace: Workspace,
        slack: NotifySlack,
    ) -> JsonObject:
        channel_id = op.channel_id
        if channel_id is None or not slack_id(channel_id, "CG"):
            raise ChannelError(409, "channel_conflict")
        request = IdentityRequest(
            op.receipt,
            workspace.team_id,
            channel_id,
            Agent(op.agent),
            op.revision,
            ApprovedCard(op.display_name, op.icon_sha256),
        )
        effects = _IdentityEffects(journal, op, request, workspace, self.provider)
        if op.state == "reverting":
            effects.recover()
            self._undo(effects, slack)
        else:
            if channel_id != self.destination(workspace, op.agent):
                raise ChannelError(409, "mapping_changed")
            self._verify_channel(effects, slack, forward=True)
            effects.recover()
            self._ensure(effects, slack)
        journal.save(op)
        return identity_result(op)

    def _ensure(self, effects: _IdentityEffects, slack: NotifySlack) -> None:
        op = effects.op
        request = effects.request
        remaining = tuple(step for step in FORWARD if step not in op.identity_steps)
        if remaining:
            effects.preflight((*remaining, *REVERSE))
        for step in remaining:
            if step == IdentityEffect.INVITE:
                effects.verify_profile()
                if op.bot_user_id in slack.members(request.channel_id):
                    raise ChannelError(409, "membership_conflict")
            effects.write(step)
        effects.verify_profile()
        members = slack.members(request.channel_id)
        channel = slack.conversation(effects.workspace, request.channel_id)
        if channel.name != PILOT_NAME or channel.archived:
            raise ChannelError(409, "channel_conflict")
        if not {op.bot_user_id, effects.workspace.notify_user_id} <= members:
            raise ChannelError(409, "membership_conflict")
        op.state = "committed"

    def _undo(self, effects: _IdentityEffects, slack: NotifySlack) -> None:
        op = effects.op
        owned = (UNDO[IdentityEffect(step)] for step in reversed(op.identity_steps))
        remaining = tuple(step for step in owned if step not in op.identity_undone)
        if IdentityEffect.REMOVE in remaining:
            self._verify_channel(effects, slack, forward=False)
        if remaining:
            effects.preflight(remaining)
        for step in remaining:
            effects.write(step)
        op.state = "rolled_back"

    def _verify_channel(
        self, effects: _IdentityEffects, slack: NotifySlack, *, forward: bool
    ) -> None:
        op = effects.op
        workspace, channel_id = effects.workspace, effects.request.channel_id
        notify_bot = slack.verify_identity(workspace)
        if op.notify_bot_id and notify_bot != op.notify_bot_id:
            raise ChannelError(409, "workspace_conflict")
        op.notify_bot_id = notify_bot
        channel = slack.conversation(workspace, channel_id)
        if channel.archived or (forward and channel.name != PILOT_NAME):
            raise ChannelError(409, "channel_conflict")
        if workspace.notify_user_id not in slack.members(channel_id):
            raise ChannelError(409, "membership_conflict")


@dataclass
class _IdentityEffects:
    journal: JournalSession
    op: Operation
    request: IdentityRequest
    workspace: Workspace
    provider: IdentityProvider

    @property
    def ids(self) -> IdentityIds:
        return IdentityIds(self.op.app_id, self.op.bot_id, self.op.bot_user_id)

    def preflight(self, remaining: tuple[IdentityEffect, ...]) -> None:
        try:
            ready = self.provider.preflight(self.request, remaining)
        except Exception:
            ready = False
        if ready is not True:
            raise ChannelError(503, "provider_unattested")

    def verify_profile(self) -> None:
        try:
            profile = self.provider.installed(self.request, self.ids)
        except Exception:
            raise ChannelError(503, "slack_unavailable") from None
        if profile != InstalledProfile(
            self.request.workspace_id, self.ids, self.request.card
        ):
            raise ChannelError(409, "identity_conflict")

    def recover(self) -> None:
        if self.op.pending:
            effect = IdentityEffect(self.op.pending)
            try:
                proof = self.provider.reconcile(effect, self.request, self.ids)
            except Exception:
                raise ChannelError(503, "effect_uncertain") from None
            self._attest(effect, proof)

    def write(self, effect: IdentityEffect) -> None:
        self.op.pending = effect
        self.journal.save(self.op)
        try:
            proof = self.provider.apply(effect, self.request, self.ids)
        except SlackRefusal:
            self.op.pending = ""
            self.journal.save(self.op)
            raise
        except Exception:
            raise ChannelError(503, "effect_uncertain") from None
        self._attest(effect, proof)

    def _attest(self, effect: IdentityEffect, proof: EffectProof | None) -> None:
        request = self.request
        if (
            not isinstance(proof, EffectProof)
            or (proof.receipt, proof.effect, proof.workspace_id, proof.channel_id)
            != (request.receipt, effect, request.workspace_id, request.channel_id)
            or not self._valid_ids(effect, proof.ids)
        ):
            raise ChannelError(503, "effect_uncertain")
        op = self.op
        op.app_id, op.bot_id, op.bot_user_id = (
            proof.ids.app_id,
            proof.ids.bot_id,
            proof.ids.bot_user_id,
        )
        if self.journal.identity_known(op):
            raise ChannelError(503, "effect_uncertain")
        steps = op.identity_steps if effect in FORWARD else op.identity_undone
        steps.append(effect)
        op.pending = ""
        self.journal.save(op)

    def _valid_ids(self, effect: IdentityEffect, ids: IdentityIds) -> bool:
        if not isinstance(ids, IdentityIds):
            return False
        if effect == IdentityEffect.CREATE:
            return self._valid_created_ids(ids)
        if effect == IdentityEffect.INSTALL:
            return self._valid_installed_ids(ids)
        return ids == self.ids

    def _valid_created_ids(self, ids: IdentityIds) -> bool:
        existing_apps = {
            self.workspace.notify_app_id,
            *(target.app_id for target in self.workspace.agents.values()),
        }
        return (
            slack_id(ids.app_id, "A")
            and ids.app_id not in existing_apps
            and ids.bot_id == ids.bot_user_id == ""
        )

    def _valid_installed_ids(self, ids: IdentityIds) -> bool:
        existing_users = {
            self.workspace.notify_user_id,
            self.workspace.operator_user_id,
            *(target.bot_user_id for target in self.workspace.agents.values()),
        }
        return (
            ids.app_id == self.op.app_id
            and slack_id(ids.bot_id, "B")
            and ids.bot_id != self.op.notify_bot_id
            and slack_id(ids.bot_user_id, "UW")
            and ids.bot_user_id not in existing_users
        )
